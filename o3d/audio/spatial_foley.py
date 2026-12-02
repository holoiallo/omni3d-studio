"""Real-sample layered 3D spatial Foley mixer, convolution reverb, and -14.0 LUFS broadcast masterer."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import shutil
import subprocess
from typing import Any

import numpy as np

try:
    import pyloudnorm as pyln  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    pyln = None  # type: ignore[assignment]

try:
    from scipy import signal  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    signal = None  # type: ignore[assignment]

try:
    import soundfile as sf  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    sf = None  # type: ignore[assignment]

from o3d.audio.sfx_library import (
    ROOM_REVERB_PRESETS,
    SAMPLE_RATE,
    load_audio_file,
    plan_audio_cues,
    resolve_cue_sheet,
)


@dataclass(slots=True)
class SpatialEvent:
    """A single 3D-positioned Foley or impact event in scene world coordinates."""

    kind: str  # impact | tick | servo | rubble | whoosh | chime | splash | rain_gust | bass_drop
    time_s: float
    duration_s: float = 0.5
    position: tuple[float, float, float] = (0.0, 2.0, 0.0)
    velocity: tuple[float, float, float] = (0.0, 0.0, 0.0)
    gain: float = 1.0
    extra: dict[str, Any] = field(default_factory=dict)
    sample_path: str | None = None
    query: str | None = None
    pitch_semitones: float = 0.0
    time_stretch: float = 1.0
    trim_silence: bool = True
    sub_bass_layer: bool = False
    reverb_send: float = 0.24
    asset_meta: dict[str, Any] = field(default_factory=dict)


def _butter_filter(
    samples: np.ndarray,
    sr: int,
    btype: str,
    cutoff_hz: float | tuple[float, float],
    order: int = 4,
) -> np.ndarray:
    nyq = 0.5 * sr
    if isinstance(cutoff_hz, tuple):
        lo = max(10.0, min(nyq * 0.95, cutoff_hz[0]))
        hi = max(lo + 10.0, min(nyq * 0.98, cutoff_hz[1]))
        wn: Any = (lo / nyq, hi / nyq)
    else:
        wn = max(10.0, min(nyq * 0.98, cutoff_hz)) / nyq
    sos = signal.butter(order, wn, btype=btype, output="sos")
    return signal.sosfilt(sos, samples).astype(np.float64)


def _pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    white = rng.standard_normal(n)
    freqs = np.fft.rfftfreq(n, d=1.0 / SAMPLE_RATE)
    spec = np.fft.rfft(white)
    scale = np.ones_like(freqs)
    nz = freqs > 0
    scale[nz] = 1.0 / np.sqrt(freqs[nz])
    scale[0] = 0.0
    out = np.fft.irfft(spec * scale, n=n)
    peak = float(np.max(np.abs(out))) or 1.0
    return (out / peak).astype(np.float64)


def _trim_leading_silence(samples: np.ndarray, sr: int = SAMPLE_RATE, threshold_db: float = -38.0) -> np.ndarray:
    """Trim dead leading silence so Foley transients strike on the exact timeline frame."""
    if samples.size < 64:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak <= 1e-8:
        return samples
    thr = peak * (10.0 ** (threshold_db / 20.0))
    amp = np.abs(samples) if samples.ndim == 1 else np.max(np.abs(samples), axis=1)
    idx = np.flatnonzero(amp >= thr)
    if idx.size == 0:
        return samples
    # Keep 4 ms pre-roll so attack transient is never clipped
    start = max(0, int(idx[0]) - int(0.004 * sr))
    return samples[start:]


def _pitch_shift_resample(samples: np.ndarray, semitones: float) -> np.ndarray:
    """Apply subtle deterministic pitch variation via polyphase/FFT resampling."""
    if abs(semitones) < 1e-3 or samples.shape[0] < 32:
        return samples
    ratio = 2.0 ** (float(semitones) / 12.0)
    new_len = max(32, int(round(samples.shape[0] / ratio)))
    if samples.ndim == 1:
        return signal.resample(samples, new_len).astype(np.float64)
    cols = [signal.resample(samples[:, ch], new_len) for ch in range(samples.shape[1])]
    return np.stack(cols, axis=1).astype(np.float64)


def _stft_phase_vocoder_stretch(mono: np.ndarray, speed_rate: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Pure NumPy/SciPy STFT phase-vocoder time-stretch fallback (preserves pitch while changing tempo)."""
    rate = max(0.25, min(2.5, float(speed_rate)))
    if abs(rate - 1.0) < 0.015 or mono.shape[0] < 256:
        return mono.astype(np.float64)
    n_fft = 1024 if mono.shape[0] >= 1024 else 256
    hop = n_fft // 4
    _, _, stft_mat = signal.stft(mono, fs=sr, nperseg=n_fft, noverlap=n_fft - hop, window="hann")
    n_bins, n_frames = stft_mat.shape
    if n_frames < 2:
        return mono.astype(np.float64)

    time_steps = np.arange(0.0, n_frames - 1, rate, dtype=np.float64)
    out_frames = np.zeros((n_bins, len(time_steps)), dtype=np.complex128)
    omega = 2.0 * math.pi * hop * np.arange(n_bins, dtype=np.float64) / float(n_fft)
    phase_acc = np.angle(stft_mat[:, 0])

    for i, t_step in enumerate(time_steps):
        idx = int(math.floor(t_step))
        frac = t_step - idx
        idx_next = min(n_frames - 1, idx + 1)
        mag = (1.0 - frac) * np.abs(stft_mat[:, idx]) + frac * np.abs(stft_mat[:, idx_next])
        dphi = np.angle(stft_mat[:, idx_next]) - np.angle(stft_mat[:, idx]) - omega
        dphi = dphi - 2.0 * math.pi * np.round(dphi / (2.0 * math.pi))
        phase_acc = phase_acc + omega + dphi
        out_frames[:, i] = mag * np.exp(1j * phase_acc)

    _, stretched = signal.istft(out_frames, fs=sr, nperseg=n_fft, noverlap=n_fft - hop, window="hann")
    target_len = max(32, int(round(mono.shape[0] / rate)))
    if stretched.shape[0] >= target_len:
        return stretched[:target_len].astype(np.float64)
    return np.pad(stretched, (0, target_len - stretched.shape[0])).astype(np.float64)


def _time_stretch_audio(samples: np.ndarray, speed_rate: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Time-stretch audio to match slow-motion cadence (`speed_rate` in `0.25..2.0`, e.g. `0.60` = slower).

    Prefers FFmpeg `atempo` (clean WSOLA/phase-preserving stretch for natural water/Foley cadence)
    and falls back deterministically to the built-in SciPy STFT phase vocoder when FFmpeg is absent.
    """
    rate = max(0.25, min(2.0, float(speed_rate)))
    if abs(rate - 1.0) < 0.015 or samples.shape[0] < 128:
        return samples.astype(np.float64)

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        import tempfile as _tempfile

        # Cascade FFmpeg `atempo` stages so any rate in [0.25, 2.0] stays within [0.5, 2.0] per filter
        stages: list[str] = []
        rem = rate
        while rem < 0.5:
            stages.append("atempo=0.5")
            rem /= 0.5
        while rem > 2.0:
            stages.append("atempo=2.0")
            rem /= 2.0
        stages.append(f"atempo={rem:.5f}")
        afilter = ",".join(stages)

        with _tempfile.TemporaryDirectory(prefix="o3d_stretch_") as td:
            in_wav = Path(td) / "in.wav"
            out_wav = Path(td) / "out.wav"
            sf.write(str(in_wav), samples, sr, subtype="FLOAT")
            proc = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(in_wav),
                    "-af",
                    afilter,
                    "-ar",
                    str(sr),
                    str(out_wav),
                ],
                capture_output=True,
                text=True,
                timeout=45,
            )
            if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 64:
                stretched, _ = sf.read(str(out_wav), dtype="float64", always_2d=(samples.ndim > 1))
                if stretched.size >= 32:
                    if samples.ndim == 1 and stretched.ndim > 1:
                        return stretched[:, 0].astype(np.float64)
                    return stretched.astype(np.float64)

    if samples.ndim == 1:
        return _stft_phase_vocoder_stretch(samples, rate, sr=sr)
    cols = [_stft_phase_vocoder_stretch(samples[:, ch], rate, sr=sr) for ch in range(samples.shape[1])]
    min_len = min(c.shape[0] for c in cols)
    return np.stack([c[:min_len] for c in cols], axis=1).astype(np.float64)


def _fit_ambience_loop(
    stereo: np.ndarray,
    target_n: int,
    sr: int = SAMPLE_RATE,
    crossfade_s: float = 0.45,
) -> np.ndarray:
    """Loop or crop a stereo ambience stem to `target_n` samples with equal-power crossfade seams."""
    arr = np.asarray(stereo, dtype=np.float64)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    if arr.shape[0] == 0:
        return np.zeros((target_n, 2), dtype=np.float64)

    # Normalize ambience stem RMS to a consistent reference before applying gain_db
    rms = float(np.sqrt(np.mean(arr * arr)))
    if rms > 1e-7:
        arr = arr * (0.18 / rms)
        peak = float(np.max(np.abs(arr)))
        if peak > 0.95:
            arr = arr * (0.95 / peak)

    if arr.shape[0] >= target_n:
        # Start slightly after 0 if long enough to skip initial fade-in dead air
        offset = min(arr.shape[0] - target_n, int(0.25 * sr))
        return arr[offset : offset + target_n].copy()

    xfade = min(int(crossfade_s * sr), max(16, arr.shape[0] // 4))
    step = max(1, arr.shape[0] - xfade)
    out = np.zeros((target_n, 2), dtype=np.float64)
    pos = 0
    first = True
    while pos < target_n:
        chunk = arr
        take = min(chunk.shape[0], target_n - pos)
        seg = chunk[:take].copy()
        if not first and xfade > 1 and take >= xfade:
            ang = np.linspace(0.0, math.pi * 0.5, xfade)[:, None]
            fade_in = np.sin(ang)
            fade_out = np.cos(ang)
            out[pos : pos + xfade] = out[pos : pos + xfade] * fade_out + seg[:xfade] * fade_in
            if take > xfade:
                out[pos + xfade : pos + take] = seg[xfade:take]
        else:
            out[pos : pos + take] = seg
        first = False
        pos += step
    return out


def _generate_room_ir(
    room_cfg: dict[str, Any] | str | None,
    *,
    sr: int = SAMPLE_RATE,
    seed: int = 42,
) -> tuple[np.ndarray, float]:
    """Generate a deterministic physical stereo room Impulse Response (early reflections + damped tail)."""
    if isinstance(room_cfg, str):
        cfg = dict(ROOM_REVERB_PRESETS.get(room_cfg, ROOM_REVERB_PRESETS["studio_tight"]))
    elif isinstance(room_cfg, dict):
        preset_name = str(room_cfg.get("preset") or "studio_tight")
        base = dict(ROOM_REVERB_PRESETS.get(preset_name, ROOM_REVERB_PRESETS["studio_tight"]))
        base.update(room_cfg)
        cfg = base
    else:
        cfg = dict(ROOM_REVERB_PRESETS["studio_tight"])

    rt60 = max(0.15, min(4.5, float(cfg.get("rt60_s", 0.8))))
    pre_delay_s = max(0.0, min(0.12, float(cfg.get("pre_delay_ms", 12.0)) / 1000.0))
    damping_hz = max(800.0, min(14000.0, float(cfg.get("damping_hz", 4500.0))))
    wet_mix = max(0.0, min(0.75, float(cfg.get("wet_mix", 0.22))))

    ir_len = max(int(0.25 * sr), int(round((pre_delay_s + min(rt60 * 1.1, 3.2)) * sr)))
    rng = np.random.default_rng(seed + 7919)
    t = np.arange(ir_len, dtype=np.float64) / sr
    pre_idx = int(round(pre_delay_s * sr))

    # Decay constant for -60 dB at rt60
    decay = np.zeros(ir_len, dtype=np.float64)
    tail_t = np.maximum(0.0, t - pre_delay_s)
    decay[pre_idx:] = np.exp(-6.907755278982137 * tail_t[pre_idx:] / rt60)

    ir_l = rng.standard_normal(ir_len) * decay
    ir_r = rng.standard_normal(ir_len) * decay

    # Discrete stereo early reflections for spatial width
    for tap_idx in range(10):
        tap_ms = pre_delay_s * 1000.0 + 4.0 + tap_idx * (6.5 + (tap_idx % 3) * 3.1)
        idx_l = int(round((tap_ms / 1000.0) * sr))
        idx_r = int(round(((tap_ms + 1.8 * ((-1) ** tap_idx)) / 1000.0) * sr))
        amp = 0.65 * (0.78 ** tap_idx)
        if 0 <= idx_l < ir_len:
            ir_l[idx_l] += amp
        if 0 <= idx_r < ir_len:
            ir_r[idx_r] += amp * 0.92

    # Frequency damping (high frequencies decay faster in physical air/walls)
    ir_l = _butter_filter(ir_l, sr, "lowpass", damping_hz, order=2)
    ir_r = _butter_filter(ir_r, sr, "lowpass", damping_hz * 0.96, order=2)
    ir_l = _butter_filter(ir_l, sr, "highpass", 65.0, order=1)
    ir_r = _butter_filter(ir_r, sr, "highpass", 65.0, order=1)

    ir = np.stack([ir_l, ir_r], axis=1)
    energy = float(np.sqrt(np.sum(ir * ir))) or 1.0
    ir = ir / energy
    return ir, wet_mix


def _apply_convolution_reverb(
    wet_bus: np.ndarray,
    room_cfg: dict[str, Any] | str | None,
    *,
    sr: int = SAMPLE_RATE,
    seed: int = 42,
    ir_path: str | Path | None = None,
) -> np.ndarray:
    """Convolve stereo reverb send bus against a physical room IR (or custom WAV IR)."""
    n = wet_bus.shape[0]
    if n < 32 or float(np.max(np.abs(wet_bus))) < 1e-8:
        return np.zeros_like(wet_bus)

    if ir_path and Path(ir_path).expanduser().is_file():
        ir, _ = load_audio_file(ir_path, target_sr=sr, mono=False)
        energy = float(np.sqrt(np.sum(ir * ir))) or 1.0
        ir = ir / energy
        wet_mix = float(room_cfg.get("wet_mix", 0.25)) if isinstance(room_cfg, dict) else 0.25
    else:
        ir, wet_mix = _generate_room_ir(room_cfg, sr=sr, seed=seed)

    if wet_mix <= 1e-4:
        return np.zeros_like(wet_bus)

    conv_l = signal.fftconvolve(wet_bus[:, 0], ir[:, 0], mode="full")[:n]
    conv_r = signal.fftconvolve(wet_bus[:, 1], ir[:, 1], mode="full")[:n]
    return np.stack([conv_l, conv_r], axis=1) * wet_mix


def _spatialize_mono(
    mono: np.ndarray,
    position: tuple[float, float, float],
    camera_pos: tuple[float, float, float] = (0.0, 0.0, 1.5),
    sr: int = SAMPLE_RATE,
    velocity: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> np.ndarray:
    """Apply inverse-distance rolloff, air-absorption LPF, radial Doppler, ITD, and constant-power stereo pan."""
    dx = float(position[0]) - float(camera_pos[0])
    dy = float(position[1]) - float(camera_pos[1])
    dz = float(position[2]) - float(camera_pos[2])
    dist = max(0.35, math.sqrt(dx * dx + dy * dy + dz * dz))

    proc = mono.astype(np.float64)
    # Subtle radial velocity Doppler pitch shift (clamped to +-3 semitones)
    vx, vy, vz = float(velocity[0]), float(velocity[1]), float(velocity[2])
    if (vx * vx + vy * vy + vz * vz) > 0.04 and proc.shape[0] > 64:
        v_rad = (dx * vx + dy * vy + dz * vz) / dist
        doppler_ratio = max(0.84, min(1.19, 343.0 / max(180.0, 343.0 + v_rad)))
        doppler_semitones = 12.0 * math.log2(doppler_ratio)
        proc = _pitch_shift_resample(proc, doppler_semitones)

    # Distance attenuation (gentle cinema curve)
    atten = 1.0 / (1.0 + 0.14 * max(0.0, dist - 1.0))
    proc = proc * atten

    # Air absorption low-pass for distant events
    if dist > 4.0 and len(proc) > 32:
        cutoff = max(1800.0, 16000.0 / (1.0 + 0.12 * (dist - 4.0)))
        proc = _butter_filter(proc, sr, "lowpass", cutoff, order=2)

    # Azimuth pan in [-1, 1]
    pan = max(-1.0, min(1.0, dx / max(1.0, math.hypot(dx, dy))))
    angle = (pan + 1.0) * (math.pi / 4.0)
    gain_l = math.cos(angle)
    gain_r = math.sin(angle)

    # Subtle interaural time delay (up to ~0.55 ms)
    itd_samples = int(round(pan * 0.00055 * sr))
    left = proc * gain_l
    right = proc * gain_r
    if itd_samples > 0:
        left = np.pad(left, (itd_samples, 0))[: len(proc)]
    elif itd_samples < 0:
        right = np.pad(right, (-itd_samples, 0))[: len(proc)]
    return np.stack([left, right], axis=1)


def _synth_sub_bass_punch(duration_s: float, sr: int = SAMPLE_RATE, gain: float = 0.55) -> np.ndarray:
    """Gated low-frequency cinema sub-bass reinforcement (35-110 Hz) layered beneath real impact stems."""
    n = max(64, int(round(min(1.6, max(0.25, duration_s)) * sr)))
    t = np.arange(n, dtype=np.float64) / sr
    f_sweep = 96.0 * np.exp(-t * 8.5) + 36.0
    phase = 2.0 * math.pi * np.cumsum(f_sweep) / sr
    sub = np.sin(phase) * np.exp(-t * 3.1) * (1.0 - np.exp(-t * 140.0))
    sub = _butter_filter(sub, sr, "lowpass", 130.0, order=3)
    return sub * float(gain)


def _load_real_event_mono(ev: SpatialEvent, sr: int = SAMPLE_RATE) -> np.ndarray | None:
    """Load and shape a real external CC0 audio sample for a SpatialEvent."""
    if not ev.sample_path:
        return None
    p = Path(ev.sample_path).expanduser()
    if not p.is_file():
        return None
    try:
        stretch = max(0.25, min(2.0, float(ev.time_stretch)))
        needed_src_s = max(2.0, float(ev.duration_s) * max(1.0, stretch) + 1.5)
        mono, _ = load_audio_file(p, target_sr=sr, mono=True, max_duration_s=needed_src_s)
    except Exception:
        return None
    if mono.size < 32:
        return None

    if ev.trim_silence:
        mono = _trim_leading_silence(mono, sr=sr)
    if abs(float(ev.time_stretch) - 1.0) >= 0.015:
        mono = _time_stretch_audio(mono, float(ev.time_stretch), sr=sr)
    if abs(ev.pitch_semitones) >= 0.02:
        mono = _pitch_shift_resample(mono, ev.pitch_semitones)

    # Cap overly long foley clips cleanly with a natural tail fade-out
    max_dur_s = max(0.35, float(ev.duration_s))
    max_n = int(round(max_dur_s * sr))
    if mono.shape[0] > max_n:
        mono = mono[:max_n].copy()
        fade_n = min(mono.shape[0] // 4, int(0.18 * sr))
        if fade_n > 1:
            mono[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)

    # Peak-normalize real clip to consistent mixing headroom before applying event gain
    peak = float(np.max(np.abs(mono)))
    if peak > 1e-7:
        mono = (mono / peak) * 0.72

    if ev.sub_bass_layer:
        sub = _synth_sub_bass_punch(max_dur_s, sr=sr, gain=0.42)
        out_len = max(mono.shape[0], sub.shape[0])
        layered = np.zeros(out_len, dtype=np.float64)
        layered[: mono.shape[0]] += mono
        layered[: sub.shape[0]] += sub
        mono = layered

    return mono * float(ev.gain)


def _synth_event_mono(ev: SpatialEvent, rng: np.random.Generator, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = max(64, int(round(ev.duration_s * sr)))
    t = np.arange(n, dtype=np.float64) / sr
    kind = ev.kind.lower()

    if kind == "tick":
        # Swiss mechanical watch escapement impulse + metallic ring
        click = rng.standard_normal(n) * np.exp(-t * 280.0)
        click = _butter_filter(click, sr, "bandpass", (2400.0, 9500.0), order=3)
        ring = (
            0.35 * np.sin(2 * math.pi * 4320.0 * t) * np.exp(-t * 110.0)
            + 0.20 * np.sin(2 * math.pi * 6890.0 * t) * np.exp(-t * 140.0)
        )
        return (click * 1.4 + ring) * ev.gain

    if kind in ("impact", "bass_drop"):
        # Cinema sub-bass punch + transient crack + low rumble tail
        f_sweep = 115.0 * np.exp(-t * 7.5) + 34.0
        phase = 2 * math.pi * np.cumsum(f_sweep) / sr
        sub = np.sin(phase) * np.exp(-t * 2.6)
        crack = _butter_filter(rng.standard_normal(n) * np.exp(-t * 45.0), sr, "bandpass", (300.0, 5200.0), order=2)
        rumble = _butter_filter(_pink_noise(n, rng), sr, "lowpass", 180.0, order=3) * np.exp(-t * 1.4)
        return (sub * 1.15 + crack * 0.9 + rumble * 0.7) * ev.gain

    if kind == "rubble":
        out = np.zeros(n, dtype=np.float64)
        num_hits = int(ev.extra.get("hits", 14))
        for _ in range(num_hits):
            offset = int(rng.uniform(0, max(1, n - 600)))
            hit_len = min(n - offset, int(rng.uniform(0.015, 0.08) * sr))
            ht = np.arange(hit_len, dtype=np.float64) / sr
            burst = rng.standard_normal(hit_len) * np.exp(-ht * rng.uniform(35.0, 120.0))
            lo = rng.uniform(250.0, 900.0)
            hi = min(sr * 0.45, lo + rng.uniform(900.0, 3200.0))
            burst = _butter_filter(burst, sr, "bandpass", (lo, hi), order=2)
            out[offset : offset + hit_len] += burst * rng.uniform(0.3, 1.0)
        return out * ev.gain

    if kind == "servo":
        f0 = float(ev.extra.get("f0", 160.0))
        f1 = float(ev.extra.get("f1", 420.0))
        freq = np.linspace(f0, f1, n)
        phase = 2 * math.pi * np.cumsum(freq) / sr
        env = np.sin(math.pi * np.clip(t / max(ev.duration_s, 1e-4), 0.0, 1.0)) ** 0.7
        tone = (0.55 * np.sin(phase) + 0.28 * np.sin(2.0 * phase) + 0.14 * np.sin(3.0 * phase)) * env
        whirr = _butter_filter(rng.standard_normal(n), sr, "bandpass", (800.0, 2800.0), order=2) * env * 0.25
        return (tone + whirr) * ev.gain

    if kind == "whoosh":
        env = np.sin(math.pi * np.clip(t / max(ev.duration_s, 1e-4), 0.0, 1.0)) ** 1.4
        noise = _pink_noise(n, rng)
        low = _butter_filter(noise, sr, "bandpass", (140.0, 900.0), order=2)
        high = _butter_filter(noise, sr, "bandpass", (900.0, 4200.0), order=2)
        blend = np.sin(math.pi * t / max(ev.duration_s, 1e-4))
        return (low * (1.0 - 0.5 * blend) + high * 0.8 * blend) * env * ev.gain

    if kind == "splash":
        env = np.exp(-t * 3.8) * (1.0 - np.exp(-t * 80.0))
        noise = _butter_filter(rng.standard_normal(n), sr, "bandpass", (900.0, 7500.0), order=2)
        return noise * env * ev.gain

    if kind == "chime":
        base = float(ev.extra.get("freq", 528.0))
        sig = (
            0.6 * np.sin(2 * math.pi * base * t) * np.exp(-t * 2.2)
            + 0.25 * np.sin(2 * math.pi * base * 2.01 * t) * np.exp(-t * 3.5)
            + 0.15 * np.sin(2 * math.pi * base * 3.03 * t) * np.exp(-t * 5.0)
        )
        return sig * ev.gain

    # Default ambient puff
    env = np.sin(math.pi * np.clip(t / max(ev.duration_s, 1e-4), 0.0, 1.0))
    return _butter_filter(_pink_noise(n, rng), sr, "bandpass", (200.0, 2400.0), order=2) * env * ev.gain


def _build_bed_and_preset_events(
    preset: str,
    duration_s: float,
    rng: np.random.Generator,
    sr: int = SAMPLE_RATE,
) -> tuple[np.ndarray, list[SpatialEvent]]:
    n = max(sr // 2, int(round(duration_s * sr)))
    t = np.arange(n, dtype=np.float64) / sr
    p = preset.lower()
    events: list[SpatialEvent] = []

    if p in ("d1_watch", "d1", "watch", "product"):
        pad_l = (
            0.16 * np.sin(2 * math.pi * 65.41 * t)
            + 0.09 * np.sin(2 * math.pi * 130.81 * t + 0.3)
            + 0.05 * np.sin(2 * math.pi * 196.00 * t)
        ) * (0.7 + 0.3 * np.sin(2 * math.pi * 0.12 * t))
        pad_r = (
            0.16 * np.sin(2 * math.pi * 65.41 * t + 0.15)
            + 0.09 * np.sin(2 * math.pi * 131.10 * t)
            + 0.05 * np.sin(2 * math.pi * 196.00 * t + 0.6)
        ) * (0.7 + 0.3 * np.cos(2 * math.pi * 0.12 * t))
        bed = np.stack([pad_l, pad_r], axis=1)
        step = 0.25
        ts = 0.15
        idx = 0
        while ts < duration_s - 0.1:
            pan_x = 0.35 * math.sin(ts * 0.6)
            events.append(SpatialEvent("tick", ts, 0.09, (pan_x, 0.9, 0.0), gain=0.85 if idx % 2 == 0 else 0.65))
            ts += step
            idx += 1
        events.append(SpatialEvent("servo", duration_s * 0.18, duration_s * 0.32, (-0.5, 1.2, 0.1), gain=0.45, extra={"f0": 140, "f1": 310}))
        events.append(SpatialEvent("servo", duration_s * 0.58, duration_s * 0.30, (0.5, 1.2, 0.1), gain=0.45, extra={"f0": 310, "f1": 140}))
        events.append(SpatialEvent("chime", duration_s * 0.85, 1.4, (0.0, 1.1, 0.2), gain=0.4, extra={"freq": 880.0}))

    elif p in ("d2_ruins", "d2", "environment", "world"):
        wind_l = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (110.0, 720.0), order=3)
        wind_r = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (130.0, 780.0), order=3)
        mod_l = 0.55 + 0.45 * np.sin(2 * math.pi * 0.14 * t)
        mod_r = 0.55 + 0.45 * np.sin(2 * math.pi * 0.17 * t + 1.1)
        air = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (1600.0, 4800.0), order=2) * 0.16
        drone = 0.12 * np.sin(2 * math.pi * 73.42 * t) + 0.06 * np.sin(2 * math.pi * 110.0 * t)
        bed = np.stack([wind_l * mod_l * 0.55 + air + drone, wind_r * mod_r * 0.55 + air * 0.9 + drone], axis=1)
        events.append(SpatialEvent("whoosh", duration_s * 0.22, 2.2, (-2.5, 3.0, 1.5), gain=0.5))
        events.append(SpatialEvent("chime", duration_s * 0.45, 2.0, (2.2, 4.0, 2.0), gain=0.28, extra={"freq": 587.33}))
        events.append(SpatialEvent("whoosh", duration_s * 0.70, 2.4, (2.8, 3.5, 1.2), gain=0.45))

    elif p in ("d3_d4", "d4_mech_drop", "d4", "d3", "mech", "vfx"):
        rain_l = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (700.0, 8800.0), order=2) * 0.38
        rain_r = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (750.0, 9200.0), order=2) * 0.38
        city_low = _butter_filter(_pink_noise(n, rng), sr, "lowpass", 160.0, order=2) * 0.35
        drone = 0.14 * np.sin(2 * math.pi * 55.0 * t) + 0.07 * np.sin(2 * math.pi * 82.41 * t)
        bed = np.stack([rain_l + city_low + drone, rain_r + city_low + drone], axis=1)
        impact_t = min(duration_s * 0.35, max(0.4, duration_s * 0.32))
        events.extend(
            [
                SpatialEvent("whoosh", max(0.05, impact_t - 0.55), 0.65, (0.0, 2.2, 5.0), gain=0.95),
                SpatialEvent("impact", impact_t, 1.8, (0.0, 2.0, 0.0), gain=1.6),
                SpatialEvent("splash", impact_t + 0.03, 0.9, (-1.1, 2.1, 0.2), gain=1.1),
                SpatialEvent("splash", impact_t + 0.06, 0.9, (1.2, 2.1, 0.2), gain=1.0),
                SpatialEvent("rubble", impact_t + 0.08, 1.6, (0.4, 2.3, 0.1), gain=1.0, extra={"hits": 20}),
                SpatialEvent("servo", min(duration_s - 0.6, impact_t + 1.1), 1.1, (-0.4, 2.0, 1.6), gain=0.75, extra={"f0": 110, "f1": 290}),
            ]
        )

    elif p in ("d5_mograph", "d5", "npr", "mograph"):
        beat_s = 0.5
        bed_l = 0.14 * np.sin(2 * math.pi * 98.0 * t) * (0.65 + 0.35 * np.sin(2 * math.pi * 2.0 * t))
        bed_r = 0.14 * np.sin(2 * math.pi * 98.4 * t) * (0.65 + 0.35 * np.cos(2 * math.pi * 2.0 * t))
        bed = np.stack([bed_l, bed_r], axis=1)
        ts = 0.0
        bi = 0
        while ts < duration_s - 0.1:
            if bi % 2 == 0:
                events.append(SpatialEvent("bass_drop", ts, 0.32, (0.0, 1.5, 0.0), gain=0.9))
            else:
                events.append(SpatialEvent("tick", ts, 0.12, ((-1) ** bi * 0.8, 1.5, 0.2), gain=0.8))
            if bi % 4 == 2:
                events.append(SpatialEvent("whoosh", ts, 0.45, ((-1) ** (bi // 4) * 1.4, 1.4, 0.5), gain=0.75))
            ts += beat_s
            bi += 1

    else:
        air_l = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (140.0, 1800.0), order=2) * 0.16
        air_r = _butter_filter(_pink_noise(n, rng), sr, "bandpass", (160.0, 1900.0), order=2) * 0.16
        pad = 0.14 * np.sin(2 * math.pi * 87.31 * t) + 0.07 * np.sin(2 * math.pi * 130.81 * t)
        bed = np.stack([air_l + pad, air_r + pad], axis=1)
        events.append(SpatialEvent("servo", duration_s * 0.25, min(1.5, duration_s * 0.4), (0.0, 1.4, 0.0), gain=0.45))
        events.append(SpatialEvent("chime", duration_s * 0.72, 1.2, (0.4, 1.5, 0.3), gain=0.35, extra={"freq": 660.0}))

    return bed, events


def measure_lufs(audio: np.ndarray, sr: int = SAMPLE_RATE) -> float:
    meter = pyln.Meter(sr)
    if audio.shape[0] < int(0.45 * sr):
        pad = np.zeros((int(0.5 * sr) - audio.shape[0], audio.shape[1]), dtype=np.float64)
        audio = np.vstack([audio, pad])
    return float(meter.integrated_loudness(audio))


def normalize_lufs(
    audio: np.ndarray,
    target_lufs: float = -14.0,
    peak_ceiling_db: float = -1.35,
    sr: int = SAMPLE_RATE,
    anti_aac_overshoot_hz: float = 14800.0,
) -> tuple[np.ndarray, float]:
    """Loudness-normalize stereo float64 audio to target LUFS with soft-knee anti-AAC-overshoot ceiling.

    Uses smooth `tanh` limiting + zero-phase ultrasonic low-pass (default 14.8 kHz) instead of
    hard `np.clip` so high-crest transients (watch clicks, rock fractures) never trigger AAC MDCT
    inter-sample peak overshoot past -0.2 dBFS after `o3d audio mux`.
    """
    data = np.asarray(audio, dtype=np.float64)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    cur = measure_lufs(data, sr=sr)
    if not math.isfinite(cur):
        return data, cur
    gain_db = target_lufs - cur
    scaled = data * (10.0 ** (gain_db / 20.0))

    ceiling = 10.0 ** (peak_ceiling_db / 20.0)
    nyq = 0.5 * sr
    sos_aa = (
        signal.butter(4, anti_aac_overshoot_hz / nyq, btype="lowpass", output="sos")
        if (anti_aac_overshoot_hz > 0.0 and anti_aac_overshoot_hz < nyq * 0.92 and scaled.shape[0] > 64)
        else None
    )

    def _apply_aa(arr: np.ndarray) -> np.ndarray:
        if sos_aa is None:
            return arr
        return np.stack(
            [signal.sosfiltfilt(sos_aa, arr[:, 0]), signal.sosfiltfilt(sos_aa, arr[:, 1])],
            axis=1,
        ).astype(np.float64)

    # Pre-filter ultrasonic energy before LUFS convergence so band-limiting never drops final loudness
    scaled = _apply_aa(scaled)

    # Iterative smooth tanh soft-knee limiting + LUFS makeup + post-tanh anti-aliasing
    for _ in range(5):
        if float(np.max(np.abs(scaled))) > ceiling:
            scaled = _apply_aa(ceiling * np.tanh(scaled / ceiling))
        post = measure_lufs(scaled, sr=sr)
        if not math.isfinite(post) or abs(post - target_lufs) <= 0.20:
            break
        makeup_db = max(-8.0, min(8.0, target_lufs - post))
        scaled = scaled * (10.0 ** (makeup_db / 20.0))

    if float(np.max(np.abs(scaled))) > ceiling:
        scaled = _apply_aa(ceiling * np.tanh(scaled / ceiling))

    # Final true-peak ceiling trim
    final_peak = float(np.max(np.abs(scaled)))
    if final_peak > ceiling:
        scaled = scaled * (ceiling / final_peak)

    final_lufs = measure_lufs(scaled, sr=sr)
    return scaled, final_lufs


def validate_cue_sheet_schema(raw_sheet: dict[str, Any]) -> None:
    """Reject malformed cue sheets loudly instead of silently degrading to synthetic noise."""
    if not isinstance(raw_sheet, dict):
        raise ValueError("Audio cue sheet must be a JSON object.")
    has_beds = "ambience_beds" in raw_sheet
    has_events = "foley_events" in raw_sheet
    legacy_bad_keys = [k for k in ("cues", "tracks", "stems") if k in raw_sheet]
    if legacy_bad_keys and not (has_beds or has_events):
        raise ValueError(
            f"Invalid audio cue sheet schema: found unrecognized key(s) {legacy_bad_keys}. "
            "Use 'ambience_beds' and/or 'foley_events' (each item with 'sample_path' or 'query') "
            "and 'room_reverb'."
        )


def inspect_audio_stem(
    path: str | Path,
    *,
    sr: int = SAMPLE_RATE,
) -> dict[str, Any]:
    """Run acoustic pre-mix triage on an audio file to catch shrill/squeaky stems or early unexpected spikes."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        return {"ok": False, "path": str(p), "error": "file_not_found"}

    data, actual_sr = load_audio_file(p, target_sr=sr, mono=True, max_duration_s=60.0)
    n = int(len(data))
    if n < 32:
        return {"ok": False, "path": str(p), "error": "empty_audio"}

    dur_s = float(n) / float(actual_sr)
    rms = float(np.sqrt(np.mean(data * data)) + 1e-12)
    peak = float(np.max(np.abs(data)) + 1e-12)
    rms_db = float(20.0 * np.log10(rms))
    peak_db = float(20.0 * np.log10(peak))
    crest_db = peak_db - rms_db

    # Spectral centroid & low-frequency (<120 Hz) energy ratio
    win = np.hanning(n)
    spec = np.abs(np.fft.rfft(data * win))
    freqs = np.fft.rfftfreq(n, d=1.0 / float(actual_sr))
    power = spec * spec + 1e-20
    total_power = float(np.sum(power))
    centroid_hz = float(np.sum(freqs * power) / total_power)
    low_rumble_ratio = float(np.sum(power[freqs < 120.0]) / total_power)

    # Check first 2.0s for unexpected transient spike (e.g., door-hinge squeak or premature thunder)
    hop = max(1, int(0.10 * actual_sr))
    frame_rms = []
    for start in range(0, max(1, n - hop + 1), hop):
        seg = data[start : start + hop]
        frame_rms.append(float(np.sqrt(np.mean(seg * seg)) + 1e-12))
    med_rms = float(np.median(frame_rms)) if frame_rms else rms
    early_bins = frame_rms[: min(len(frame_rms), 20)]
    early_max = max(early_bins) if early_bins else rms
    early_2s_spike_db = float(20.0 * np.log10(early_max / max(med_rms, 1e-12)))

    flags: list[str] = []
    if rms_db < -50.0:
        flags.append("near_silent")
    if centroid_hz > 3800.0:
        flags.append("high_centroid_shrill_or_small_scale")
    if early_2s_spike_db > 10.0:
        flags.append("early_2s_transient_spike")
    if low_rumble_ratio > 0.55:
        flags.append("heavy_sub_120hz_rumble")

    return {
        "ok": True,
        "name": p.name,
        "path": str(p),
        "duration_s": round(dur_s, 2),
        "sample_rate": int(actual_sr),
        "rms_dbfs": round(rms_db, 2),
        "peak_dbfs": round(peak_db, 2),
        "crest_factor_db": round(crest_db, 2),
        "spectral_centroid_hz": round(centroid_hz, 1),
        "low_freq_rumble_ratio": round(low_rumble_ratio, 4),
        "early_2s_spike_db": round(early_2s_spike_db, 2),
        "flags": flags,
    }


def render_cue_sheet(
    cue_sheet: dict[str, Any] | str | Path,
    out_wav: str | Path,
    *,
    resolve_hub: bool = True,
    allow_network: bool = True,
    camera_pos: tuple[float, float, float] = (0.0, 0.0, 1.5),
    target_lufs: float | None = None,
    seed: int | None = None,
    sr: int = SAMPLE_RATE,
    ir_path: str | Path | None = None,
    manifest_out: str | Path | None = None,
    hub_runtime: Any | None = None,
    extra_events: list[SpatialEvent] | None = None,
    strict_schema: bool = True,
    allow_synthetic_fallback: bool = True,
) -> dict[str, Any]:
    """Resolve external free CC0 SFX, mix 3D spatial Foley + ambience + convolution reverb, and master to -14 LUFS."""
    if isinstance(cue_sheet, (str, Path)):
        raw_sheet = json.loads(Path(cue_sheet).expanduser().read_text(encoding="utf-8-sig"))
    else:
        raw_sheet = dict(cue_sheet)

    if strict_schema:
        validate_cue_sheet_schema(raw_sheet)

    resolved = (
        resolve_cue_sheet(raw_sheet, hub_runtime=hub_runtime, allow_network=allow_network)
        if resolve_hub
        else json.loads(json.dumps(raw_sheet))
    )

    duration_s = max(0.6, float(resolved.get("duration_s", 4.0)))
    eff_lufs = float(target_lufs if target_lufs is not None else resolved.get("target_lufs", -14.0))
    eff_seed = int(seed if seed is not None else resolved.get("seed", 42))
    preset = str(resolved.get("preset") or "studio_generic")
    room_cfg = resolved.get("room_reverb") or "studio_tight"

    n = max(sr // 2, int(round(duration_s * sr)))
    rng = np.random.default_rng(eff_seed)
    dry_bus = np.zeros((n, 2), dtype=np.float64)
    wet_send = np.zeros((n, 2), dtype=np.float64)

    real_beds_loaded = 0
    real_events_loaded = 0
    synthetic_beds_used = 0
    synthetic_events_used = 0
    used_sources: list[dict[str, Any]] = []

    # 1. Layer stereo ambience beds (real external CC0 recordings first)
    amb_beds = list(resolved.get("ambience_beds") or [])
    for bed in amb_beds:
        sp = bed.get("sample_path")
        gain_lin = 10.0 ** (float(bed.get("gain_db", -10.5)) / 20.0)
        loaded_bed = False
        if sp and Path(str(sp)).expanduser().is_file():
            try:
                stem, _ = load_audio_file(sp, target_sr=sr, mono=False, max_duration_s=duration_s + 2.0)
                if stem.shape[0] >= 64:
                    looped = _fit_ambience_loop(stem, n, sr=sr, crossfade_s=float(bed.get("loop_crossfade_s", 0.45)))
                    dry_bus += looped * gain_lin
                    wet_send += looped * gain_lin * 0.15
                    real_beds_loaded += 1
                    loaded_bed = True
                    used_sources.append(
                        {
                            "id": bed.get("id"),
                            "role": "ambience",
                            "mode": "real_sample",
                            "provider": bed.get("provider"),
                            "asset_id": bed.get("asset_id"),
                            "name": bed.get("name"),
                            "license": bed.get("license", "CC0"),
                            "author": bed.get("author", "Unknown"),
                            "sha256": bed.get("sha256", ""),
                            "path": str(sp),
                        }
                    )
            except Exception:
                loaded_bed = False
        if not loaded_bed:
            synth_bed, _ = _build_bed_and_preset_events(preset, duration_s, rng, sr=sr)
            dry_bus += synth_bed * (gain_lin * 0.7)
            synthetic_beds_used += 1
            used_sources.append({"id": bed.get("id"), "role": "ambience", "mode": "synthetic_fallback", "query": bed.get("query")})

    explicit_empty_ambience = ("ambience_beds" in resolved) and isinstance(resolved.get("ambience_beds"), list) and len(amb_beds) == 0

    # 2. Layer 3D-spatialized Foley events
    cue_events: list[SpatialEvent] = []
    default_time_stretch = float(resolved.get("default_time_stretch") or 1.0)
    if "slow_mo_timescale" in resolved and resolved.get("slow_mo_timescale") is not None:
        ts = float(resolved["slow_mo_timescale"])
        if ts < 0.5 and abs(default_time_stretch - 1.0) < 0.01:
            # Map visual slow-motion timescale (< 0.5x) into natural acoustic stretch [0.55, 0.70]
            default_time_stretch = round(max(0.55, min(0.70, 0.50 + 0.40 * ts)), 3)

    for item in resolved.get("foley_events") or []:
        pos = tuple(float(x) for x in (item.get("position") or [0.0, 2.0, 0.0])[:3])
        vel = tuple(float(x) for x in (item.get("velocity") or [0.0, 0.0, 0.0])[:3])
        cue_events.append(
            SpatialEvent(
                kind=str(item.get("kind", "impact")),
                time_s=float(item.get("time_s", 0.0)),
                duration_s=float(item.get("duration_s", 0.8)),
                position=(pos[0], pos[1], pos[2]),
                velocity=(vel[0], vel[1], vel[2]),
                gain=float(item.get("gain", 1.0)),
                extra=dict(item.get("extra") or {}),
                sample_path=str(item["sample_path"]) if item.get("sample_path") else None,
                query=str(item["query"]) if item.get("query") else None,
                pitch_semitones=float(item.get("pitch_semitones", 0.0)),
                time_stretch=float(item.get("time_stretch", default_time_stretch)),
                trim_silence=bool(item.get("trim_silence", True)),
                sub_bass_layer=bool(item.get("sub_bass_layer", False)),
                reverb_send=float(item.get("reverb_send", 0.24)),
                asset_meta={
                    k: item.get(k)
                    for k in ("id", "provider", "asset_id", "name", "license", "author", "sha256", "url")
                    if item.get(k) is not None
                },
            )
        )
    if extra_events:
        cue_events.extend(extra_events)

    for ev in cue_events:
        start_idx = int(round(max(0.0, ev.time_s) * sr))
        if start_idx >= n:
            continue
        mono = _load_real_event_mono(ev, sr=sr)
        if mono is not None:
            real_events_loaded += 1
            used_sources.append(
                {
                    "id": ev.asset_meta.get("id") or ev.kind,
                    "role": "foley",
                    "mode": "real_sample",
                    "provider": ev.asset_meta.get("provider") or "local",
                    "asset_id": ev.asset_meta.get("asset_id") or Path(ev.sample_path or "").stem,
                    "name": ev.asset_meta.get("name") or Path(ev.sample_path or "").name,
                    "license": ev.asset_meta.get("license") or "CC0",
                    "author": ev.asset_meta.get("author") or "Unknown",
                    "sha256": ev.asset_meta.get("sha256") or "",
                    "path": ev.sample_path,
                    "time_s": ev.time_s,
                    "time_stretch": round(float(ev.time_stretch), 3),
                }
            )
        else:
            mono = _synth_event_mono(ev, rng, sr=sr)
            synthetic_events_used += 1
            used_sources.append(
                {
                    "id": ev.asset_meta.get("id") or ev.kind,
                    "role": "foley",
                    "mode": "synthetic_fallback",
                    "kind": ev.kind,
                    "query": ev.query,
                    "time_s": ev.time_s,
                }
            )

        stereo = _spatialize_mono(mono, ev.position, camera_pos=camera_pos, sr=sr, velocity=ev.velocity)
        end_idx = min(n, start_idx + stereo.shape[0])
        seg = stereo[: end_idx - start_idx]
        dry_bus[start_idx:end_idx] += seg
        wet_send[start_idx:end_idx] += seg * max(0.0, min(1.0, float(ev.reverb_send)))

    # Only inject a synthetic ambience bed when ambience_beds was omitted (not explicitly []) AND no real Foley loaded!
    if not amb_beds and not explicit_empty_ambience and real_events_loaded == 0:
        if not allow_synthetic_fallback:
            raise RuntimeError(
                "Zero real audio stems loaded from cue sheet and allow_synthetic_fallback=False."
            )
        synth_bed, _ = _build_bed_and_preset_events(preset, duration_s, rng, sr=sr)
        dry_bus += synth_bed * 0.35
        synthetic_beds_used += 1
    elif not allow_synthetic_fallback and (real_beds_loaded + real_events_loaded) == 0:
        raise RuntimeError(
            "Zero real audio stems resolved from cue sheet and allow_synthetic_fallback=False."
        )

    # 3. Physical stereo room convolution reverb
    wet_bus = _apply_convolution_reverb(wet_send, room_cfg, sr=sr, seed=eff_seed, ir_path=ir_path)
    mix = dry_bus + wet_bus

    # Gentle sub-rumble / DC high-pass filter before LUFS normalization (prevents quiet mic rumble from being boosted!)
    hp_hz = float(resolved.get("highpass_hz") or 45.0)
    if hp_hz > 10.0 and n > 64:
        mix = np.stack(
            [
                _butter_filter(mix[:, 0], sr, "highpass", hp_hz, order=2),
                _butter_filter(mix[:, 1], sr, "highpass", hp_hz, order=2),
            ],
            axis=1,
        )

    # Gentle 40ms edge fades
    fade = min(n // 8, int(0.04 * sr))
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade)[:, None]
        mix[:fade] *= ramp
        mix[-fade:] *= ramp[::-1]

    mastered, measured_lufs = normalize_lufs(mix, target_lufs=eff_lufs, sr=sr)
    peak_dbfs = 20.0 * math.log10(max(1e-9, float(np.max(np.abs(mastered)))))

    out_path = Path(out_wav).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), mastered, sr, subtype="PCM_24")

    total_cues = real_beds_loaded + real_events_loaded + synthetic_beds_used + synthetic_events_used
    real_total = real_beds_loaded + real_events_loaded
    real_ratio = round(real_total / total_cues, 4) if total_cues > 0 else 0.0
    degraded = bool(real_total == 0)

    credits = list((resolved.get("resolution_summary") or {}).get("credits") or [])
    if not credits:
        seen_c: set[str] = set()
        for src in used_sources:
            if src.get("mode") != "real_sample":
                continue
            ckey = f"{src.get('provider')}:{src.get('asset_id')}:{src.get('path')}"
            if ckey in seen_c:
                continue
            seen_c.add(ckey)
            credits.append(
                {
                    "id": str(src.get("asset_id") or src.get("id") or ""),
                    "name": str(src.get("name") or ""),
                    "source": str(src.get("provider") or "local"),
                    "author": str(src.get("author") or "Unknown"),
                    "license": str(src.get("license") or "CC0"),
                    "sha256": str(src.get("sha256") or ""),
                    "url": str(src.get("path") or ""),
                }
            )

    default_manifest_name = (
        "audio_manifest.json"
        if out_path.stem.lower() in {"master", "audio", "soundtrack", "mix"}
        else f"{out_path.stem}_audio_manifest.json"
    )
    manifest_path = (
        Path(manifest_out).expanduser().resolve()
        if manifest_out
        else out_path.with_name(default_manifest_name)
    )
    manifest_payload: dict[str, Any] = {
        "schema_version": "1.0",
        "wav_path": str(out_path),
        "preset": preset,
        "duration_s": round(n / sr, 3),
        "sample_rate": sr,
        "channels": 2,
        "bit_depth": 24,
        "target_lufs": eff_lufs,
        "measured_lufs": round(measured_lufs, 2),
        "peak_dbfs": round(peak_dbfs, 2),
        "room_reverb": room_cfg,
        "total_cues": total_cues,
        "real_samples_used": real_total,
        "synthetic_fallbacks": synthetic_beds_used + synthetic_events_used,
        "real_sample_ratio": real_ratio,
        "degraded_to_synthetic": degraded,
        "sources": used_sources,
        "credits": credits,
    }
    manifest_path.write_text(json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "wav_path": str(out_path),
        "manifest_path": str(manifest_path),
        "preset": preset,
        "duration_s": round(n / sr, 3),
        "sample_rate": sr,
        "channels": 2,
        "bit_depth": 24,
        "target_lufs": eff_lufs,
        "measured_lufs": round(measured_lufs, 2),
        "peak_dbfs": round(peak_dbfs, 2),
        "event_count": len(cue_events),
        "real_samples_used": real_total,
        "synthetic_fallbacks": synthetic_beds_used + synthetic_events_used,
        "real_sample_ratio": real_ratio,
        "degraded_to_synthetic": degraded,
        "credits_count": len(credits),
    }


def synthesize_soundscape(
    out_wav: str | Path,
    *,
    preset: str = "d1_watch",
    duration_s: float = 4.0,
    events: list[SpatialEvent] | None = None,
    camera_pos: tuple[float, float, float] = (0.0, 0.0, 1.5),
    target_lufs: float = -14.0,
    seed: int = 42,
    sr: int = SAMPLE_RATE,
    prompt: str | None = None,
    use_hub_sfx: bool = False,
    room_reverb: str | None = None,
    allow_network: bool = True,
    manifest_out: str | Path | None = None,
    hub_runtime: Any | None = None,
) -> dict[str, Any]:
    """Synthesize or Hub-SFX-mix a mastered 48kHz 24-bit stereo WAV soundscape at target LUFS."""
    if use_hub_sfx or prompt:
        sheet = plan_audio_cues(
            prompt or "",
            duration_s=duration_s,
            preset=preset,
            target_lufs=target_lufs,
        )
        if room_reverb:
            rcfg = dict(ROOM_REVERB_PRESETS.get(room_reverb, ROOM_REVERB_PRESETS["studio_tight"]))
            sheet["room_reverb"] = {"preset": room_reverb, **rcfg}
        return render_cue_sheet(
            sheet,
            out_wav,
            resolve_hub=True,
            allow_network=allow_network,
            camera_pos=camera_pos,
            target_lufs=target_lufs,
            seed=seed,
            sr=sr,
            manifest_out=manifest_out,
            hub_runtime=hub_runtime,
            extra_events=events,
        )

    duration_s = max(0.6, float(duration_s))
    rng = np.random.default_rng(seed)
    bed, preset_events = _build_bed_and_preset_events(preset, duration_s, rng, sr=sr)
    all_events = list(preset_events) + list(events or [])

    n = bed.shape[0]
    mix = bed.copy()
    wet_send = np.zeros((n, 2), dtype=np.float64)
    real_used = 0
    for ev in all_events:
        start_idx = int(round(max(0.0, ev.time_s) * sr))
        if start_idx >= n:
            continue
        mono = _load_real_event_mono(ev, sr=sr)
        if mono is not None:
            real_used += 1
        else:
            mono = _synth_event_mono(ev, rng, sr=sr)
        stereo = _spatialize_mono(mono, ev.position, camera_pos=camera_pos, sr=sr, velocity=ev.velocity)
        end_idx = min(n, start_idx + stereo.shape[0])
        seg = stereo[: end_idx - start_idx]
        mix[start_idx:end_idx] += seg
        wet_send[start_idx:end_idx] += seg * max(0.0, min(1.0, float(ev.reverb_send)))

    if room_reverb:
        mix = mix + _apply_convolution_reverb(wet_send, room_reverb, sr=sr, seed=seed)

    fade = min(n // 8, int(0.04 * sr))
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade)[:, None]
        mix[:fade] *= ramp
        mix[-fade:] *= ramp[::-1]

    mastered, measured_lufs = normalize_lufs(mix, target_lufs=target_lufs, sr=sr)
    peak_dbfs = 20.0 * math.log10(max(1e-9, float(np.max(np.abs(mastered)))))

    out_path = Path(out_wav).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), mastered, sr, subtype="PCM_24")

    total_cues = len(all_events) + 1
    real_ratio = round(real_used / total_cues, 4) if total_cues > 0 else 0.0
    default_manifest_name = (
        "audio_manifest.json"
        if out_path.stem.lower() in {"master", "audio", "soundtrack", "mix"}
        else f"{out_path.stem}_audio_manifest.json"
    )
    manifest_path = (
        Path(manifest_out).expanduser().resolve()
        if manifest_out
        else out_path.with_name(default_manifest_name)
    )
    manifest_payload = {
        "schema_version": "1.0",
        "wav_path": str(out_path),
        "preset": preset,
        "duration_s": round(n / sr, 3),
        "sample_rate": sr,
        "channels": 2,
        "bit_depth": 24,
        "target_lufs": target_lufs,
        "measured_lufs": round(measured_lufs, 2),
        "peak_dbfs": round(peak_dbfs, 2),
        "room_reverb": room_reverb,
        "total_cues": total_cues,
        "real_samples_used": real_used,
        "synthetic_fallbacks": total_cues - real_used,
        "real_sample_ratio": real_ratio,
        "degraded_to_synthetic": bool(real_used == 0),
        "credits": [],
    }
    manifest_path.write_text(json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "wav_path": str(out_path),
        "manifest_path": str(manifest_path),
        "preset": preset,
        "duration_s": round(n / sr, 3),
        "sample_rate": sr,
        "channels": 2,
        "bit_depth": 24,
        "target_lufs": target_lufs,
        "measured_lufs": round(measured_lufs, 2),
        "peak_dbfs": round(peak_dbfs, 2),
        "event_count": len(all_events),
        "real_samples_used": real_used,
        "real_sample_ratio": real_ratio,
        "degraded_to_synthetic": bool(real_used == 0),
    }


def mux_audio_video(
    video_path: str | Path,
    audio_path: str | Path,
    out_mp4: str | Path,
) -> dict[str, Any]:
    """Mux video stream with mastered audio into broadcast-compatible H.264/AAC MP4."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("ffmpeg executable not found on PATH")
    vp = Path(video_path).expanduser().resolve()
    ap = Path(audio_path).expanduser().resolve()
    op = Path(out_mp4).expanduser().resolve()
    op.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(vp),
        "-i",
        str(ap),
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-ar",
        "48000",
        "-shortest",
        "-movflags",
        "+faststart",
        str(op),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg mux failed (rc={proc.returncode}): {proc.stderr[-400:]}")
    return {
        "ok": True,
        "output_mp4": str(op),
        "size_bytes": op.stat().st_size,
    }


def load_events_json(path: str | Path) -> list[SpatialEvent]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("events", raw.get("foley_events", []))
    out: list[SpatialEvent] = []
    for item in items:
        pos = tuple(float(x) for x in item.get("position", [0.0, 2.0, 0.0])[:3])
        vel = tuple(float(x) for x in item.get("velocity", [0.0, 0.0, 0.0])[:3])
        out.append(
            SpatialEvent(
                kind=str(item.get("kind", "impact")),
                time_s=float(item.get("time_s", 0.0)),
                duration_s=float(item.get("duration_s", 0.5)),
                position=(pos[0], pos[1], pos[2]),
                velocity=(vel[0], vel[1], vel[2]),
                gain=float(item.get("gain", 1.0)),
                extra=dict(item.get("extra", {})),
                sample_path=str(item["sample_path"]) if item.get("sample_path") else None,
                query=str(item["query"]) if item.get("query") else None,
                pitch_semitones=float(item.get("pitch_semitones", 0.0)),
                time_stretch=float(item.get("time_stretch", 1.0)),
                trim_silence=bool(item.get("trim_silence", True)),
                sub_bass_layer=bool(item.get("sub_bass_layer", False)),
                reverb_send=float(item.get("reverb_send", 0.24)),
            )
        )
    return out
