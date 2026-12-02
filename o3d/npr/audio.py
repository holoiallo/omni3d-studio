"""Audio-reactive envelope extraction for Omni3D Studio D5 MoGraph/NPR.

Pure-Python (`soundfile` + `numpy`) analysis of a WAV file into a per-frame
normalized envelope plus transient/beat markers used to lock kinetic motion.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

try:
    import soundfile as sf  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    sf = None  # type: ignore[assignment]

__all__ = [
    "extract_audio_envelope",
    "detect_beats",
    "estimate_bpm",
]


def _read_mono(wav_path: str | Path) -> tuple[np.ndarray, int]:
    path = Path(wav_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"WAV not found: {path}")
    data, sr = sf.read(str(path), always_2d=True, dtype="float32")
    if data.size == 0:
        raise ValueError(f"WAV contains no samples: {path}")
    mono = data.mean(axis=1)
    return mono.astype(np.float64), int(sr)


def extract_audio_envelope(
    wav_path: str | Path,
    *,
    fps: int = 24,
    smooth: float = 0.35,
    normalize: bool = True,
) -> dict[str, Any]:
    """Extract a per-frame audio envelope from a WAV file.

    Returns a dict with the frame rate, duration, the normalized envelope
    (list of floats in ``[0, 1]``), RMS levels, and peak amplitude.
    """
    fps = max(1, int(fps))
    smooth = min(0.95, max(0.0, float(smooth)))
    mono, sr = _read_mono(wav_path)
    duration_s = len(mono) / float(sr)

    frame_count = max(1, int(round(duration_s * fps)))
    edges = np.linspace(0, len(mono), frame_count + 1).astype(int)

    rms = np.zeros(frame_count, dtype=np.float64)
    peak = np.zeros(frame_count, dtype=np.float64)
    for i in range(frame_count):
        a, b = edges[i], max(edges[i] + 1, edges[i + 1])
        seg = mono[a:b]
        if seg.size == 0:
            continue
        rms[i] = float(np.sqrt(np.mean(np.square(seg))))
        peak[i] = float(np.max(np.abs(seg)))

    if smooth > 0.0:
        # Simple one-pole low-pass (attack fast, release slow) for punchy envelopes.
        alpha = 1.0 - smooth
        out = np.empty_like(rms)
        acc = 0.0
        for i, val in enumerate(rms):
            acc = alpha * val + (1.0 - alpha) * acc
            out[i] = acc
        rms = out

    env = rms
    if normalize:
        lo = float(np.min(rms))
        hi = float(np.max(rms))
        env = (rms - lo) / (hi - lo) if hi > lo else np.zeros_like(rms)
        env = np.clip(env, 0.0, 1.0)

    return {
        "wav": str(Path(wav_path).expanduser().resolve()),
        "fps": fps,
        "sample_rate": sr,
        "duration_s": round(duration_s, 4),
        "frame_count": frame_count,
        "envelope": [round(float(v), 5) for v in env],
        "rms": [round(float(v), 6) for v in rms],
        "peak": round(float(np.max(peak)) if peak.size else 0.0, 6),
        "normalized": bool(normalize),
        "smooth": smooth,
    }


def detect_beats(
    wav_path: str | Path,
    *,
    fps: int = 24,
    sensitivity: float = 0.35,
) -> dict[str, Any]:
    """Detect percussive transients via spectral-flux style energy novelty."""
    fps = max(1, int(fps))
    sensitivity = min(0.95, max(0.05, float(sensitivity)))
    mono, sr = _read_mono(wav_path)
    hop = max(1, int(sr / max(1, fps)))
    win = max(hop * 2, 512)

    frames = []
    for start in range(0, max(1, len(mono) - win + 1), hop):
        seg = mono[start : start + win]
        if seg.size < 8:
            break
        spectrum = np.abs(np.fft.rfft(seg * np.hanning(seg.size)))
        frames.append(spectrum)
    if len(frames) < 2:
        return {"frames": [], "bpm": 0.0, "count": 0}

    novelty = np.zeros(len(frames), dtype=np.float64)
    for i in range(1, len(frames)):
        diff = frames[i] - frames[i - 1]
        novelty[i] = float(np.sum(np.clip(diff, 0.0, None)))
    if float(np.max(novelty)) > 0:
        novelty = novelty / float(np.max(novelty))

    threshold = float(np.mean(novelty) + sensitivity * (np.max(novelty) - np.mean(novelty)))
    beat_frames: list[int] = []
    cooldown = max(1, int(round(fps * 0.08)))
    last = -cooldown
    for i in range(1, len(novelty)):
        if novelty[i] >= threshold and novelty[i] >= novelty[i - 1] and (i - last) >= cooldown:
            beat_frames.append(i)
            last = i

    bpm = estimate_bpm(beat_frames, fps=fps)
    return {
        "frames": beat_frames,
        "count": len(beat_frames),
        "bpm": bpm,
        "fps": fps,
        "sensitivity": sensitivity,
    }


def estimate_bpm(beat_frames: list[int], *, fps: int = 24) -> float:
    """Estimate BPM from beat frame indices via inter-onset interval median."""
    if len(beat_frames) < 2:
        return 0.0
    deltas = np.diff(np.asarray(beat_frames, dtype=np.float64))
    deltas = deltas[deltas > 0]
    if deltas.size == 0:
        return 0.0
    median = float(np.median(deltas))
    if median <= 0:
        return 0.0
    return round(float(fps) * 60.0 / median, 2)
