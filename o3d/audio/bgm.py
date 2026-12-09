"""On-demand ACE-Step-1.5 Local BGM Generation & Millisecond BPM Beat-Alignment (`o3d.audio.bgm`).

Strictly zero `bpy` imports and zero hardcoded drive paths.
Uses the empirically verified `acestep.inference.generate_music(dit, lm, GenerationParams, GenerationConfig, save_dir=...)`
API with mandatory `transformers` monkeypatches (`PretrainedConfig.to_dict` + `AutoModel.from_pretrained`),
explicit `ACESTEP_PROJECT_ROOT` / `ACESTEP_CHECKPOINTS_DIR`, and 12GB-VRAM `offload_to_cpu=True` under `o3d.run_queue("gpu")`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any

import numpy as np

from o3d.config import get_config
from o3d.engines.registry import discover_acestep
from o3d.run_queue import slot as queue_acquire


_ACESTEP_WORKER_CODE = r'''
import json, os, shutil, sys, time
from pathlib import Path

for _pk in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_pk, None)

cfg = json.loads(sys.argv[1])
repo_dir = cfg["repo_dir"]
ckpt_dir = cfg["checkpoints_dir"]
os.environ["ACESTEP_PROJECT_ROOT"] = repo_dir
os.environ["ACESTEP_CHECKPOINTS_DIR"] = ckpt_dir
if repo_dir not in sys.path:
    sys.path.insert(0, repo_dir)

import torch
import transformers
from transformers.configuration_utils import PretrainedConfig

# Mandatory ACE-Step-1.5 compatibility patch 1: stringify torch.dtype in PretrainedConfig.to_dict
_orig_to_dict = PretrainedConfig.to_dict
def _safe_to_dict(self, *args, **kwargs):
    out = _orig_to_dict(self, *args, **kwargs)
    for k, v in list(out.items()):
        if isinstance(v, torch.dtype):
            out[k] = str(v).replace("torch.", "")
    return out
PretrainedConfig.to_dict = _safe_to_dict

# Mandatory ACE-Step-1.5 compatibility patch 2: preserve cls & remap dtype -> torch_dtype
_orig_am_fp = transformers.AutoModel.from_pretrained
@classmethod
def _compat_am_fp(cls, *args, **kwargs):
    if "dtype" in kwargs and "torch_dtype" not in kwargs:
        kwargs["torch_dtype"] = kwargs.pop("dtype")
    return _orig_am_fp.__func__(cls, *args, **kwargs)
transformers.AutoModel.from_pretrained = _compat_am_fp

from acestep.handler import AceStepHandler
from acestep.llm_inference import LLMHandler
from acestep.inference import GenerationConfig, GenerationParams, generate_music

t0 = time.perf_counter()
device = "cuda" if torch.cuda.is_available() else "cpu"
dit = AceStepHandler()
init_msg, init_ok = dit.initialize_service(
    project_root=repo_dir,
    config_path=cfg.get("dit_config", "acestep-v15-turbo"),
    device=device,
    use_flash_attention=False,
    compile_model=False,
    offload_to_cpu=bool(cfg.get("offload_to_cpu", True)),
)
if not init_ok:
    raise RuntimeError(f"ACE-Step DiT init failed: {init_msg}")

lm_ok = False
lm = None
if Path(ckpt_dir).is_dir() and cfg.get("use_lm", True):
    try:
        lm_cand = LLMHandler()
        _, lm_ok = lm_cand.initialize(
            checkpoint_dir=ckpt_dir,
            lm_model_path=cfg.get("lm_model_path", "acestep-5Hz-lm-1.7B"),
            backend="pt",
            device=device,
            offload_to_cpu=bool(cfg.get("offload_to_cpu", True)),
            dtype=torch.bfloat16 if device == "cuda" else torch.float32,
        )
        if lm_ok:
            lm = lm_cand
    except Exception:
        lm_ok = False
        lm = None

out_wav = Path(cfg["out_wav"]).resolve()
out_wav.parent.mkdir(parents=True, exist_ok=True)
gen_dir = Path(cfg["gen_dir"]).resolve()
gen_dir.mkdir(parents=True, exist_ok=True)

lyrics = str(cfg.get("lyrics", "[Instrumental]"))
is_inst = lyrics.strip().lower() in ("", "[instrumental]", "[inst]")
seed = int(cfg.get("seed", 42))
gen_params = GenerationParams(
    task_type="text2music",
    thinking=bool(lm_ok),
    caption=str(cfg["prompt"]),
    lyrics=lyrics,
    instrumental=is_inst,
    bpm=int(cfg["bpm"]) if cfg.get("bpm") else None,
    keyscale=str(cfg.get("keyscale") or ""),
    timesignature="4",
    vocal_language="unknown",
    duration=float(cfg.get("duration_s", 30.0)),
    inference_steps=int(cfg.get("inference_steps", 8)),
    guidance_scale=float(cfg.get("guidance_scale", 1.0)),
    seed=seed,
)
res = generate_music(
    dit,
    lm if lm_ok else None,
    params=gen_params,
    config=GenerationConfig(
        batch_size=1,
        use_random_seed=(seed < 0),
        seeds=[seed] if seed >= 0 else None,
        audio_format="wav",
    ),
    save_dir=str(gen_dir),
)
if not getattr(res, "success", False) or not getattr(res, "audios", None):
    raise RuntimeError(f"ACE-Step generate_music failed: {getattr(res, 'status_message', res)}")

src_wav = Path(str(res.audios[0]["path"]))
shutil.copy2(src_wav, out_wav)
receipt = {
    "ok": out_wav.is_file() and out_wav.stat().st_size > 1024,
    "engine": "ace_step",
    "out_wav": str(out_wav),
    "lm_enabled": bool(lm_ok),
    "duration_s": float(cfg.get("duration_s", 30.0)),
    "bpm": cfg.get("bpm"),
    "elapsed_s": round(time.perf_counter() - t0, 2),
    "init_status": str(init_msg)[:200],
}
Path(cfg["receipt_path"]).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
'''


def generate_acestep_bgm(
    prompt: str,
    out_wav: str | Path,
    *,
    duration_s: float = 30.0,
    bpm: int | None = None,
    keyscale: str = "",
    lyrics: str = "[Instrumental]",
    inference_steps: int = 8,
    offload_to_cpu: bool = True,
    seed: int = 42,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Generate original local BGM via ACE-Step-1.5 with verified API, transformers patches & GPU queue lock."""
    cfg = get_config(probe_blender=False)
    info = discover_acestep(cfg)
    dst = Path(out_wav).expanduser().resolve()
    repo_dir = str(info.get("path") or (cfg.tools_dir / "ACE-Step-1.5"))
    checkpoints_dir = str(info.get("models_dir") or (cfg.home / "models" / "ACE-Step-1.5"))
    payload = {
        "repo_dir": repo_dir,
        "checkpoints_dir": checkpoints_dir,
        "prompt": str(prompt),
        "out_wav": str(dst),
        "duration_s": float(duration_s),
        "bpm": int(bpm) if bpm is not None else None,
        "keyscale": str(keyscale),
        "lyrics": str(lyrics),
        "inference_steps": int(inference_steps),
        "offload_to_cpu": bool(offload_to_cpu),
        "seed": int(seed),
    }
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "engine": "ace_step",
            "installed": bool(info.get("found")),
            "python": info.get("python"),
            "repo_dir": repo_dir,
            "checkpoints_dir": checkpoints_dir,
            "out_wav": str(dst),
        }
    if not info.get("found") or not info.get("python"):
        raise RuntimeError(
            "ACE-Step-1.5 is not installed (`<O3D_HOME>/tools/ACE-Step-1.5`). "
            "Audio/BGM is strictly on-demand; install ACE-Step-1.5 or supply a user BGM file."
        )

    with tempfile.TemporaryDirectory(prefix="o3d_acestep_") as td:
        receipt = Path(td) / "receipt.json"
        payload["receipt_path"] = str(receipt)
        payload["gen_dir"] = str(Path(td) / "gen_out")
        env = dict(os.environ)
        env["HF_HOME"] = str(cfg.hf_home)
        env["ACESTEP_PROJECT_ROOT"] = repo_dir
        env["ACESTEP_CHECKPOINTS_DIR"] = checkpoints_dir
        with queue_acquire("gpu", queue_dir=cfg.queue_dir, label="ace_step_bgm"):
            proc = subprocess.run(
                [str(info["python"]), "-c", _ACESTEP_WORKER_CODE, json.dumps(payload)],
                capture_output=True,
                text=True,
                env=env,
                timeout=600.0,
                check=False,
            )
        if receipt.is_file():
            return json.loads(receipt.read_text(encoding="utf-8"))
        raise RuntimeError(f"ACE-Step-1.5 generation failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")


def align_events_to_bpm(
    events_s: list[float],
    bpm: float,
    *,
    beat_offset_s: float = 0.0,
    subdivision: float = 1.0,
    max_shift_s: float = 0.35,
    lead_ms: float = 0.0,
) -> dict[str, Any]:
    """Snap event timestamps (e.g. footsteps, can-pop, cut transitions) to nearest BPM beat subdivision."""
    if bpm <= 1.0:
        raise ValueError(f"BPM must be > 1.0, got {bpm}")
    step_s = (60.0 / float(bpm)) / max(0.125, float(subdivision))
    lead_s = float(lead_ms) / 1000.0

    aligned: list[dict[str, float]] = []
    for raw_t in events_s:
        t = float(raw_t)
        k = round((t - float(beat_offset_s)) / step_s)
        snapped = max(0.0, float(beat_offset_s) + k * step_s - lead_s)
        delta = snapped - t
        if abs(delta) > float(max_shift_s):
            snapped = t
            delta = 0.0
        aligned.append({
            "orig_s": round(t, 4),
            "aligned_s": round(snapped, 4),
            "delta_ms": round(delta * 1000.0, 2),
            "beat_index": float(k) / float(subdivision),
        })
    return {
        "ok": True,
        "bpm": float(bpm),
        "beat_step_s": round(step_s, 4),
        "beat_offset_s": float(beat_offset_s),
        "aligned_events": aligned,
        "aligned_times_s": [e["aligned_s"] for e in aligned],
    }


def detect_bgm_drop_and_beats(wav_path: str | Path, *, bpm_hint: float | None = None) -> dict[str, Any]:
    """Analyze a BGM WAV file to detect strongest energy drop timestamp and estimated BPM (with stdlib wave fallback)."""
    src = Path(wav_path).expanduser().resolve()
    try:
        import soundfile as sf

        audio, sr = sf.read(str(src), always_2d=True)
        mono = audio.mean(axis=1).astype(np.float64)
    except ImportError:
        import wave

        with wave.open(str(src), "rb") as wf:
            sr = wf.getframerate()
            n_ch = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float64) / 2147483648.0
        else:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
        mono = arr.reshape(-1, n_ch).mean(axis=1) if n_ch > 1 else arr
    duration_s = len(mono) / float(sr)

    hop = max(256, int(sr * 0.02))
    n_hops = max(1, len(mono) // hop)
    rms = np.array([float(np.sqrt(np.mean(mono[i * hop : (i + 1) * hop] ** 2))) for i in range(n_hops)])
    diff = np.maximum(0.0, np.diff(rms, prepend=rms[0]))

    win = max(1, int(0.5 / (hop / float(sr))))
    best_drop_i = 0
    best_gain = -1.0
    for i in range(win, len(rms) - win):
        gain = float(np.mean(rms[i : i + win]) - np.mean(rms[i - win : i]))
        if gain > best_gain:
            best_gain = gain
            best_drop_i = i
    drop_s = best_drop_i * hop / float(sr)

    est_bpm = float(bpm_hint) if bpm_hint else 90.0
    if bpm_hint is None and len(diff) > 32:
        hop_s = hop / float(sr)
        lo_lag = max(1, int(round((60.0 / 180.0) / hop_s)))
        hi_lag = min(len(diff) - 1, int(round((60.0 / 60.0) / hop_s)))
        if hi_lag > lo_lag:
            d0 = diff - np.mean(diff)
            ac = np.correlate(d0, d0, mode="full")[len(d0) - 1 :]
            lag = lo_lag + int(np.argmax(ac[lo_lag : hi_lag + 1]))
            est_bpm = round(60.0 / (lag * hop_s), 2)

    return {
        "ok": True,
        "wav_path": str(src),
        "duration_s": round(duration_s, 3),
        "estimated_bpm": est_bpm,
        "drop_time_s": round(drop_s, 3),
        "drop_energy_gain": round(best_gain, 5),
    }
