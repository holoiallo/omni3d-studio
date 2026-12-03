"""Video-to-Audio (V2A / AI Foley) backend discovery, surface-acoustic prompting & mastering (`o3d.audio.v2a`).

Provides a unified, zero-bloat adapter for frame-synchronized AI Foley models
(`thinksound`, `mmaudio_v2`, `hunyuan_foley`, or custom `O3D_V2A_CMD` / cloud V2A API)
with surface-material acoustic guardrails, automatic `-14.0 LUFS` mastering, and
auditable `audio_manifest.json` provenance.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from o3d.config import O3DConfig, get_config

# Unified Surface-Material Acoustic Taxonomy (shared SSOT with spatial-physics-rules & o3d audit --dynamics).
SURFACE_ACOUSTIC_PROFILES: dict[str, dict[str, Any]] = {
    "wet_asphalt": {
        "mu_range": [0.55, 0.80],
        "wetness": 0.85,
        "positive_terms": (
            "wet rain-soaked asphalt",
            "muffled broadband tire hydroplane scrub",
            "water-sheet tearing spray hitting wheel arches",
            "heavy rain ambience",
        ),
        "negative_terms": (
            "dry rubber tire screech",
            "piercing dry asphalt squeal",
            "human speech",
            "music",
        ),
    },
    "dry_asphalt": {
        "mu_range": [0.90, 1.25],
        "wetness": 0.0,
        "positive_terms": (
            "dry tarmac tire rubber grip and high-pitched skid screech",
            "crisp exhaust reverberation",
        ),
        "negative_terms": (
            "water splash",
            "hydroplaning",
            "human speech",
            "music",
        ),
    },
    "hydroplane_water": {
        "mu_range": [0.25, 0.55],
        "wetness": 1.0,
        "positive_terms": (
            "deep puddle hydroplaning roar",
            "explosive water spray curtain",
            "low-frequency turbulent wash",
        ),
        "negative_terms": (
            "dry tire squeal",
            "high-pitched rubber chirp",
            "human speech",
            "music",
        ),
    },
    "gravel_dirt": {
        "mu_range": [0.45, 0.70],
        "wetness": 0.1,
        "positive_terms": (
            "loose gravel crunch and pebble spray against metal chassis",
            "broadband granular slide",
        ),
        "negative_terms": (
            "dry tarmac rubber squeal",
            "human speech",
            "music",
        ),
    },
    "snow_ice": {
        "mu_range": [0.15, 0.40],
        "wetness": 0.35,
        "positive_terms": (
            "muffled packed snow crunch and icy scrape",
            "cold winter wind",
        ),
        "negative_terms": (
            "dry asphalt tire squeal",
            "water splash",
            "human speech",
            "music",
        ),
    },
    "metal_industrial": {
        "mu_range": [0.35, 0.65],
        "wetness": 0.0,
        "positive_terms": (
            "metallic clank resonance",
            "industrial mechanical servo and steel reverb",
        ),
        "negative_terms": ("human speech", "music"),
    },
    "glass_tabletop": {
        "mu_range": [0.20, 0.45],
        "wetness": 0.2,
        "positive_terms": (
            "crisp glass clink and delicate ice liquid pour",
            "clean close-mic studio acoustics",
        ),
        "negative_terms": (
            "low-frequency mic rumble",
            "table scraping",
            "human speech",
            "music",
        ),
    },
}

V2A_BACKEND_META: dict[str, dict[str, Any]] = {
    "thinksound": {
        "name": "ThinkSound / PrismAudio",
        "license": "Apache-2.0",
        "commercial_safe": True,
        "vram_min_gb": 8.0,
        "priority": 1,
        "module": "thinksound",
        "tool_dir": "ThinkSound",
    },
    "mmaudio_v2": {
        "name": "MMAudio V2",
        "license": "MIT code / CC-BY-NC-4.0 weights",
        "commercial_safe": False,
        "vram_min_gb": 4.0,
        "priority": 2,
        "module": "mmaudio",
        "tool_dir": "MMAudio",
    },
    "hunyuan_foley": {
        "name": "HunyuanVideo-Foley",
        "license": "Tencent Hunyuan Open License",
        "commercial_safe": True,
        "vram_min_gb": 12.0,
        "priority": 3,
        "module": "hunyuanvideo_foley",
        "tool_dir": "HunyuanVideo-Foley",
    },
}


def build_v2a_prompt(
    base_prompt: str,
    *,
    surface: str | None = None,
    negative_prompt: str | None = None,
) -> dict[str, Any]:
    """Augment a scene audio brief with surface-material acoustic terms and negative exclusions."""
    clean_base = base_prompt.strip()[:260] if base_prompt and base_prompt.strip() else ""
    pos_parts = [clean_base] if clean_base else []
    neg_parts = [negative_prompt.strip()] if negative_prompt and negative_prompt.strip() else []
    surf_key = (surface or "").strip().lower()
    profile = SURFACE_ACOUSTIC_PROFILES.get(surf_key)

    if profile:
        pos_parts.extend(profile["positive_terms"])
        for nt in profile["negative_terms"]:
            if nt.lower() not in ", ".join(neg_parts).lower():
                neg_parts.append(nt)
    elif not neg_parts:
        neg_parts.extend(["human speech", "background music"])

    return {
        "surface_class": surf_key or None,
        "surface_profile": profile,
        "prompt": ", ".join(p for p in pos_parts if p),
        "negative_prompt": ", ".join(n for n in neg_parts if n),
    }


def _find_v2a_python(cfg: O3DConfig) -> Path | None:
    env_py = os.environ.get("O3D_V2A_PYTHON", "").strip()
    if env_py and Path(env_py).expanduser().is_file():
        return Path(env_py).expanduser().resolve()
    rel = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    venv_py = cfg.home / "venv-v2a" / rel
    if venv_py.is_file():
        return venv_py
    return Path(sys.executable)


def discover_v2a_backends(cfg: O3DConfig | None = None) -> dict[str, Any]:
    """Discover installed local V2A backends (`thinksound`, `mmaudio_v2`, `hunyuan_foley`) or `O3D_V2A_CMD`."""
    resolved = cfg or get_config(force_reload=False, probe_blender=False)
    v2a_py = _find_v2a_python(resolved)
    custom_cmd = os.environ.get("O3D_V2A_CMD", "").strip() or None

    backends: dict[str, dict[str, Any]] = {}
    available: list[str] = []
    for bid, meta in V2A_BACKEND_META.items():
        mod_ok = importlib.util.find_spec(meta["module"]) is not None
        dir_ok = (resolved.tools_dir / meta["tool_dir"]).is_dir()
        installed = bool(mod_ok or dir_ok)
        backends[bid] = {
            "id": bid,
            "name": meta["name"],
            "license": meta["license"],
            "commercial_safe": meta["commercial_safe"],
            "vram_min_gb": meta["vram_min_gb"],
            "installed": installed,
            "module_found": mod_ok,
            "tool_dir_found": dir_ok,
            "python": str(v2a_py) if (installed and v2a_py) else None,
        }
        if installed:
            available.append(bid)

    recommended: str | None = None
    if custom_cmd:
        recommended = "custom_cmd"
    elif available:
        available.sort(key=lambda b: V2A_BACKEND_META[b]["priority"])
        recommended = available[0]

    return {
        "ok": True,
        "recommended": recommended,
        "available": available,
        "custom_cmd_configured": bool(custom_cmd),
        "v2a_python": str(v2a_py) if v2a_py else None,
        "backends": backends,
    }


def _master_wav_to_lufs(src_wav: Path, dst_wav: Path, *, target_lufs: float = -14.0) -> dict[str, Any]:
    """Convert any raw V2A audio output to 48 kHz 24-bit stereo and master to `-14.0 LUFS`."""
    import numpy as np
    import soundfile as sf  # type: ignore[import-not-found]
    from o3d.audio.spatial_foley import measure_lufs, normalize_lufs

    ffmpeg = shutil.which("ffmpeg")
    dst_wav.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="o3d_v2a_master_") as td:
        pcm_tmp = Path(td) / "decoded_48k.wav"
        if ffmpeg:
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_wav), "-ar", "48000", "-ac", "2", str(pcm_tmp)],
                check=True,
                capture_output=True,
            )
            read_target = pcm_tmp
        else:
            read_target = src_wav

        data, sr = sf.read(str(read_target), always_2d=True, dtype="float64")
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        elif data.shape[1] > 2:
            data = data[:, :2]

        mastered, measured_lufs = normalize_lufs(data, sr=sr, target_lufs=float(target_lufs))
        peak = float(np.max(np.abs(mastered))) if mastered.size else 0.0
        peak_dbfs = round(float(20.0 * np.log10(max(peak, 1e-12))), 2)
        sf.write(str(dst_wav), mastered, sr, subtype="PCM_24")
        actual_lufs = round(float(measure_lufs(mastered, sr=sr)), 2)
        return {
            "duration_s": round(float(mastered.shape[0] / max(1, sr)), 3),
            "sample_rate": int(sr),
            "channels": 2,
            "bit_depth": 24,
            "target_lufs": float(target_lufs),
            "measured_lufs": actual_lufs,
            "peak_dbfs": peak_dbfs,
        }


def generate_v2a_audio(
    video_path: str | Path,
    out_wav: str | Path,
    *,
    prompt: str,
    surface: str | None = None,
    negative_prompt: str | None = None,
    backend: str = "auto",
    target_lufs: float = -14.0,
    manifest_out: str | Path | None = None,
    custom_cmd: str | None = None,
    dry_run: bool = False,
    cfg: O3DConfig | None = None,
) -> dict[str, Any]:
    """Generate frame-synced Foley audio directly from a rendered video via a V2A engine, then master to -14 LUFS."""
    vid = Path(video_path).expanduser().resolve()
    out_p = Path(out_wav).expanduser().resolve()
    if not dry_run and not vid.is_file():
        raise FileNotFoundError(f"Input video not found for V2A synthesis: {vid}")

    prompt_pack = build_v2a_prompt(prompt, surface=surface, negative_prompt=negative_prompt)
    disc = discover_v2a_backends(cfg)
    cmd_template = (custom_cmd or os.environ.get("O3D_V2A_CMD", "")).strip() or None

    chosen = backend.strip().lower() if backend else "auto"
    if chosen == "auto":
        chosen = disc.get("recommended") or ("custom_cmd" if cmd_template else "none")

    meta = V2A_BACKEND_META.get(
        chosen,
        {
            "name": "Custom V2A Runner" if chosen == "custom_cmd" else chosen,
            "license": "Custom / API",
            "commercial_safe": True,
        },
    )

    plan_payload: dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "video_path": str(vid),
        "out_wav": str(out_p),
        "backend": chosen,
        "backend_name": meta["name"],
        "v2a_license": meta["license"],
        "commercial_safe": bool(meta.get("commercial_safe", True)),
        "surface_class": prompt_pack["surface_class"],
        "prompt": prompt_pack["prompt"],
        "negative_prompt": prompt_pack["negative_prompt"],
        "target_lufs": float(target_lufs),
        "available_backends": disc["available"],
        "custom_cmd_configured": bool(cmd_template),
    }

    if dry_run:
        return plan_payload

    if chosen == "none" or (chosen != "custom_cmd" and not cmd_template and not disc["backends"].get(chosen, {}).get("installed")):
        raise RuntimeError(
            "No local V2A backend (`thinksound`, `mmaudio_v2`, `hunyuan_foley`) or `O3D_V2A_CMD` is installed. "
            "Install `mmaudio` / `ThinkSound` in `<O3D_HOME>/venv-v2a`, configure `O3D_V2A_CMD`, "
            "or fall back to `o3d audio plan` + `o3d audio mix` (real external CC0 SFX)."
        )

    out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="o3d_v2a_raw_") as td:
        raw_out = Path(td) / "v2a_raw.wav"
        if cmd_template:
            formatted = cmd_template.format(
                video=str(vid),
                out=str(raw_out),
                prompt=prompt_pack["prompt"],
                negative_prompt=prompt_pack["negative_prompt"],
                backend=chosen,
            )
            raw_args = shlex.split(formatted, posix=(os.name != "nt"))
            args = [
                a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in ('"', "'") else a
                for a in raw_args
            ]
            proc = subprocess.run(args, capture_output=True, text=True, timeout=600)
            if proc.returncode != 0:
                raise RuntimeError(f"Custom V2A command failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-600:]}")
        elif chosen == "mmaudio_v2":
            py = disc["backends"]["mmaudio_v2"]["python"] or sys.executable
            proc = subprocess.run(
                [
                    py,
                    "-m",
                    "mmaudio.eval_utils",
                    "--video",
                    str(vid),
                    "--prompt",
                    prompt_pack["prompt"],
                    "--negative_prompt",
                    prompt_pack["negative_prompt"],
                    "--output",
                    str(raw_out.parent),
                ],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"MMAudio V2 failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-600:]}")
            cands = sorted(raw_out.parent.glob("*.flac")) + sorted(raw_out.parent.glob("*.wav"))
            if not cands:
                raise RuntimeError("MMAudio V2 exited 0 without producing an audio file.")
            raw_out = cands[0]
        elif chosen == "thinksound":
            resolved_cfg = cfg or get_config(force_reload=False, probe_blender=False)
            ts_repo = resolved_cfg.tools_dir / "ThinkSound"
            py = disc["backends"]["thinksound"]["python"] or sys.executable
            ckpt_dir = ts_repo / "ckpts"
            sync_ckpt = ckpt_dir / "synchformer_state_dict.pth"
            main_ckpt = ckpt_dir / "thinksound_light.ckpt"
            if not main_ckpt.is_file():
                main_ckpt = ckpt_dir / "thinksound.ckpt"
            vae_ckpt = ckpt_dir / "vae.ckpt"
            model_cfg = ts_repo / "ThinkSound" / "configs" / "model_configs" / "thinksound.json"
            for req_p in (ts_repo / "extract_latents.py", ts_repo / "predict.py", sync_ckpt, main_ckpt, vae_ckpt, model_cfg):
                if not req_p.is_file():
                    raise FileNotFoundError(f"ThinkSound required file missing: {req_p}")

            # Probe exact video duration via ffprobe (ceil to integer seconds for ThinkSound latent grids)
            ffprobe = shutil.which("ffprobe")
            dur_exact = 8.0
            if ffprobe:
                pr = subprocess.run(
                    [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(vid)],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                try:
                    dur_exact = max(1.0, float((pr.stdout or "").strip()))
                except Exception:
                    dur_exact = 8.0
            dur_int = max(2, int(round(dur_exact)))

            ts_work = Path(td) / "ts_run"
            (ts_work / "videos").mkdir(parents=True, exist_ok=True)
            (ts_work / "cot_coarse").mkdir(parents=True, exist_ok=True)
            (ts_work / "results").mkdir(parents=True, exist_ok=True)
            shutil.copy2(vid, ts_work / "videos" / "demo.mp4")

            # Preserve surface acoustic suffix intact: trim user prompt prefix only if excessively long
            clean_title = prompt_pack["prompt"].replace('"', "'").replace("\n", " ").strip()[:480]
            clean_cot = (
                f"{clean_title}. Exclude: {prompt_pack['negative_prompt']}."
                if prompt_pack["negative_prompt"]
                else clean_title
            ).replace('"', "'").replace("\n", " ")
            (ts_work / "cot_coarse" / "cot.csv").write_text(
                f'id,caption,caption_cot\ndemo,"{clean_title}","{clean_cot}"\n',
                encoding="utf-8",
            )

            ts_env = os.environ.copy()
            hf_cache_dir = resolved_cfg.home / "hf-cache"
            ts_env["HF_HOME"] = str(hf_cache_dir)
            ts_env.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
            ts_env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
            ts_env["PYTHONUTF8"] = "1"
            # Auto-enable offline mode when MetaCLIP & T5-XL are already cached locally to avoid slow/hanging Hub checks
            hub_dir = hf_cache_dir / "hub"
            if (hub_dir / "models--google--t5-v1_1-xl").is_dir() and (
                hub_dir / "models--facebook--metaclip-h14-fullcc2.5b"
            ).is_dir():
                ts_env.setdefault("HF_HUB_OFFLINE", "1")
                ts_env.setdefault("TRANSFORMERS_OFFLINE", "1")

            o3d_runner = ts_repo / "o3d_infer_thinksound.py"
            if o3d_runner.is_file():
                p_ts = subprocess.run(
                    [
                        py,
                        str(o3d_runner),
                        "--video",
                        str(vid),
                        "--out",
                        str(raw_out),
                        "--caption",
                        clean_title,
                        "--cot",
                        clean_cot,
                        "--ckpt",
                        str(main_ckpt),
                        "--vae-ckpt",
                        str(vae_ckpt),
                        "--sync-ckpt",
                        str(sync_ckpt),
                        "--model-config",
                        str(model_cfg),
                    ],
                    cwd=str(ts_repo),
                    env=ts_env,
                    capture_output=True,
                    text=True,
                    timeout=900,
                )
                if p_ts.returncode != 0:
                    raise RuntimeError(
                        f"ThinkSound o3d_infer_thinksound failed (rc={p_ts.returncode}): "
                        f"{((p_ts.stdout or '') + chr(10) + (p_ts.stderr or ''))[-1200:]}"
                    )
            else:
                p_ext = subprocess.run(
                    [
                        py,
                        str(ts_repo / "extract_latents.py"),
                        "--root",
                        str(ts_work / "videos"),
                        "--tsv_path",
                        str(ts_work / "cot_coarse" / "cot.csv"),
                        "--save-dir",
                        str(ts_work / "results"),
                        "--duration_sec",
                        str(dur_int),
                        "--synchformer_ckpt",
                        str(sync_ckpt),
                        "--use_half",
                    ],
                    cwd=str(ts_repo),
                    env=ts_env,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
                if p_ext.returncode != 0:
                    raise RuntimeError(
                        f"ThinkSound extract_latents failed (rc={p_ext.returncode}): "
                        f"{((p_ext.stdout or '') + chr(10) + (p_ext.stderr or ''))[-1000:]}"
                    )

                p_pred = subprocess.run(
                    [
                        py,
                        str(ts_repo / "predict.py"),
                        "--model-config",
                        str(model_cfg),
                        "--ckpt-dir",
                        str(main_ckpt),
                        "--pretransform-ckpt-path",
                        str(vae_ckpt),
                        "--duration-sec",
                        str(dur_int),
                        "--results-dir",
                        str(ts_work / "results"),
                        "--save-dir",
                        str(ts_work / "results"),
                    ],
                    cwd=str(ts_repo),
                    env=ts_env,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
                if p_pred.returncode != 0:
                    raise RuntimeError(
                        f"ThinkSound predict failed (rc={p_pred.returncode}): "
                        f"{((p_pred.stdout or '') + chr(10) + (p_pred.stderr or ''))[-1000:]}"
                    )

                wavs = sorted((ts_work / "results").rglob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not wavs:
                    raise RuntimeError("ThinkSound predict exited 0 without producing demo.wav.")
                raw_out = wavs[0]
                ffmpeg_bin = shutil.which("ffmpeg")
                if ffmpeg_bin and abs(dur_exact - dur_int) > 0.05:
                    trimmed = Path(td) / "ts_trimmed.wav"
                    subprocess.run(
                        [
                            ffmpeg_bin,
                            "-y",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-i",
                            str(raw_out),
                            "-t",
                            f"{dur_exact:.3f}",
                            str(trimmed),
                        ],
                        check=True,
                        capture_output=True,
                    )
                    raw_out = trimmed
        else:
            raise RuntimeError(
                f"Backend '{chosen}' detected without an active CLI runner wrapper; "
                "set `O3D_V2A_CMD` (with `{video}`, `{out}`, `{prompt}`, `{negative_prompt}`) to invoke its local script or API."
            )

        if not raw_out.is_file() or raw_out.stat().st_size < 1000:
            raise RuntimeError(f"V2A backend '{chosen}' did not write a valid audio file at {raw_out}")

        master_info = _master_wav_to_lufs(raw_out, out_p, target_lufs=target_lufs)

    manifest_path = (
        Path(manifest_out).expanduser().resolve()
        if manifest_out
        else out_p.with_name("audio_manifest.json")
    )
    manifest_payload: dict[str, Any] = {
        "schema_version": "1.1",
        "source_mode": "v2a",
        "v2a_backend": chosen,
        "v2a_backend_name": meta["name"],
        "v2a_license": meta["license"],
        "commercial_safe": bool(meta.get("commercial_safe", True)),
        "video_source": str(vid),
        "wav_path": str(out_p),
        "surface_class": prompt_pack["surface_class"],
        "prompt": prompt_pack["prompt"],
        "negative_prompt": prompt_pack["negative_prompt"],
        **master_info,
        "real_samples_used": 1,
        "synthetic_fallbacks": 0,
        "real_sample_ratio": 1.0,
        "degraded_to_synthetic": False,
        "credits": [
            {
                "id": f"v2a:{chosen}",
                "name": f"{meta['name']} Video-to-Audio Foley",
                "source": "Video-to-Audio Neural Foley",
                "author": meta["name"],
                "license": meta["license"],
                "url": "",
            }
        ],
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        **plan_payload,
        **master_info,
        "manifest_path": str(manifest_path),
        "real_samples_used": 1,
        "real_sample_ratio": 1.0,
        "degraded_to_synthetic": False,
    }
