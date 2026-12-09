"""Productized NPR / Anime Satsuei, Face SDF, Hurray! Style & libuipc Hair Runners (`o3d.npr.satsuei`).

Strictly zero `bpy` imports and zero hardcoded local drive paths.
"""

from __future__ import annotations

import math
from pathlib import Path
import subprocess
import tempfile
from typing import Any

import numpy as np
from PIL import Image

from o3d.config import get_config
from o3d.engines.registry import discover_sdf_shadow
from o3d.engines.runners import exec_engine_script


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _synthesize_face_shadow_masks(size: int, mask_dir: Path, steps: int = 9) -> list[np.ndarray]:
    """Generate 9 canonical anime face cheek-S-curve + nose-wedge shadow sweep masks (0..180 deg)."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = xx / max(1, size - 1)
    y = yy / max(1, size - 1)

    masks: list[np.ndarray] = []
    for idx in range(steps):
        t = idx / float(max(1, steps - 1))
        if t <= 0.001:
            mask = np.full((size, size), 255, dtype=np.uint8)
        elif t >= 0.999:
            mask = np.zeros((size, size), dtype=np.uint8)
        else:
            x_base = 1.06 - 1.12 * t
            forehead_push = 0.055 * np.exp(-((y - 0.30) / 0.16) ** 2) * math.sin(math.pi * t)
            eye_recess = -0.045 * np.exp(-((y - 0.52) / 0.075) ** 2) * math.sin(math.pi * t)
            cheek_bulge = 0.095 * np.exp(-((y - 0.68) / 0.115) ** 2) * (math.sin(math.pi * t) ** 0.85)
            chin_tuck = -0.040 * np.exp(-((y - 0.84) / 0.075) ** 2) * math.sin(math.pi * t)
            lit = u < (x_base + forehead_push + eye_recess + cheek_bulge + chin_tuck)
            if 0.20 < t < 0.75:
                nt = math.sin(math.pi * (t - 0.20) / 0.55)
                nose_w = 0.036 * nt * np.clip((y - 0.585) / 0.075, 0.0, 1.0) * np.clip((0.685 - y) / 0.028, 0.0, 1.0)
                in_nose = (u > 0.502) & (u < 0.502 + nose_w) & (y > 0.585) & (y < 0.685)
                lit = lit & (~in_nose)
            mask = lit.astype(np.uint8) * 255
        Image.fromarray(mask, mode="L").save(mask_dir / f"mask_{idx:02d}.png")
        masks.append(mask)
    return masks


def _fallback_scipy_sdf_16bit(masks: list[np.ndarray]) -> np.ndarray:
    """Pure-SciPy/NumPy signed-distance interpolation producing a full-range [0..65535] 16-bit anime SDF map."""
    try:
        from scipy.ndimage import distance_transform_edt, gaussian_filter

        accum = np.zeros(masks[0].shape, dtype=np.float64)
        n = len(masks)
        for idx in range(n - 1):
            b0 = masks[idx] > 127
            b1 = masks[idx + 1] > 127
            d0 = distance_transform_edt(b0) - distance_transform_edt(~b0)
            d1 = distance_transform_edt(b1) - distance_transform_edt(~b1)
            denom = np.maximum(1e-6, np.abs(d0) + np.abs(d1))
            # Only transition band (lit in b0, shadowed in b1) interpolates via EDT; both-lit = 1.0, both-shadow = 0.0!
            frac = np.where(b0 & b1, 1.0, np.where((~b0) & (~b1), 0.0, np.clip(np.abs(d0) / denom, 0.0, 1.0)))
            accum += frac
        sdf = gaussian_filter(accum / max(1, n - 1), sigma=1.6)
        lo, hi = float(sdf.min()), float(sdf.max())
        if hi - lo > 1e-6:
            sdf = (sdf - lo) / (hi - lo)
    except Exception:
        sdf = np.mean([m.astype(np.float64) / 255.0 for m in masks], axis=0)
    return np.clip(np.round(sdf * 65535.0), 0, 65535).astype(np.uint16)


def generate_anime_face_sdf(
    out_png: str | Path,
    *,
    size: int = 512,
    qa_strip_out: str | Path | None = None,
    use_binary: bool = True,
) -> dict[str, Any]:
    """Generate a true 16-bit grayscale Anime Face SDF Shadow Threshold Map via ShadowThresholdMap (or SciPy fallback)."""
    dst = Path(out_png).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    cfg = get_config(probe_blender=False)
    sdf_info = discover_sdf_shadow(cfg) if use_binary else {"found": False, "path": None}

    backend = "scipy_edt_fallback"
    with tempfile.TemporaryDirectory(prefix="o3d_face_sdf_") as td:
        td_p = Path(td)
        mask_dir = td_p / "masks"
        mask_dir.mkdir(parents=True, exist_ok=True)
        masks = _synthesize_face_shadow_masks(int(size), mask_dir, steps=9)

        if sdf_info.get("found") and sdf_info.get("path"):
            cmd = [
                str(sdf_info["path"]),
                "-i", str(mask_dir),
                "-o", str(td_p),
                "-n", "face_sdf_16bit",
                "-b", "16",
                "-c", "gray",
                "-f", "gaussian",
                "-k", "5",
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=45, check=False)
            gen_png = td_p / "face_sdf_16bit.png"
            if proc.returncode == 0 and gen_png.is_file() and gen_png.stat().st_size > 256:
                dst.write_bytes(gen_png.read_bytes())
                backend = "shadow_threshold_map_cli"
            else:
                arr16 = _fallback_scipy_sdf_16bit(masks)
                Image.fromarray(arr16).save(dst)
        else:
            arr16 = _fallback_scipy_sdf_16bit(masks)
            Image.fromarray(arr16).save(dst)

    strip_saved = None
    if qa_strip_out:
        arr_f = np.array(Image.open(dst), dtype=np.float32)
        arr_f = arr_f / (65535.0 if arr_f.max() > 255.0 else 255.0)
        panels = []
        for thr in (0.15, 0.30, 0.45, 0.60, 0.75, 0.90):
            lit = (arr_f >= thr).astype(np.uint8) * 235 + 20
            panels.append(lit)
        strip = np.concatenate(panels, axis=1)
        sp = Path(qa_strip_out).expanduser().resolve()
        sp.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(strip, mode="L").save(sp)
        strip_saved = str(sp)

    return {
        "ok": True,
        "backend": backend,
        "out_png": str(dst),
        "size": int(size),
        "bit_depth": 16,
        "qa_strip": strip_saved,
    }


def run_satsuei_matte_export(
    blend_path: str | Path,
    out_dir: str | Path,
    *,
    start_frame: int = 1,
    end_frame: int | None = None,
    width: int = 1920,
    height: int = 1080,
    taa_samples: int = 8,
    export_mist: bool = False,
    mist_near_m: float = 6.5,
    mist_far_m: float = 65.0,
    extra_hide: list[str] | None = None,
    silent_ecores: int = 4,
) -> dict[str, Any]:
    """Export anti-aliased MaskRGB + optional 16-bit DepthMist from a Blender scene via `export_satsuei_mattes.py`."""
    script = _repo_root() / "bridges" / "blender" / "export_satsuei_mattes.py"
    params: dict[str, Any] = {
        "out_dir": str(Path(out_dir).expanduser().resolve()),
        "start_frame": int(start_frame),
        "end_frame": int(end_frame) if end_frame is not None else None,
        "width": int(width),
        "height": int(height),
        "taa_samples": int(taa_samples),
        "export_mist": bool(export_mist),
        "mist_near_m": float(mist_near_m),
        "mist_far_m": float(mist_far_m),
        "extra_hide": list(extra_hide or []),
    }
    return exec_engine_script("blender", script, params=params, blend_path=blend_path, silent_ecores=silent_ecores)


def run_bvh_penetration_audit(
    blend_path: str | Path,
    *,
    pairs: list[list[str]] | None = None,
    frame_step: int = 4,
    silent_ecores: int = 4,
) -> dict[str, Any]:
    """Run exact Solidify-muted BVHTree.overlap mesh-vs-mesh penetration audit across animation frames."""
    script = _repo_root() / "bridges" / "blender" / "audit_bvh_penetration.py"
    params = {"pairs": pairs or [], "frame_step": max(1, int(frame_step))}
    raw = exec_engine_script("blender", script, params=params, blend_path=blend_path, silent_ecores=silent_ecores)
    sr = raw.get("script_result") if isinstance(raw.get("script_result"), dict) else {}
    passed = bool(raw.get("ok")) and bool(sr.get("passed", False))
    out: dict[str, Any] = {
        **raw,
        "passed": passed,
        "pairs_checked": int(sr.get("pairs_checked", 0)),
        "max_overlap_tris": int(sr.get("max_overlap_tris", 0)),
        "auto_discovered": bool(sr.get("auto_discovered", False)),
        "results": list(sr.get("results", [])),
    }
    for extra_key in (
        "candidate_pairs_considered",
        "bbox_cleared_pairs",
        "characters_found",
        "props_found",
        "warning",
    ):
        if extra_key in sr:
            out[extra_key] = sr[extra_key]
    return out


def run_hurray_style_on_blend(
    blend_path: str | Path,
    out_blend: str | Path,
    *,
    quantize_2s: bool = True,
    setup_compositor: bool = True,
    silent_ecores: int = 4,
) -> dict[str, Any]:
    """Apply the Hurray! flat-illustration subtractive 2-tone style + 2s quantization to a Blender scene."""
    script = _repo_root() / "bridges" / "blender" / "npr_hurray_style.py"
    params = {
        "out_blend": str(Path(out_blend).expanduser().resolve()),
        "quantize_2s": bool(quantize_2s),
        "setup_compositor": bool(setup_compositor),
    }
    return exec_engine_script("blender", script, params=params, blend_path=blend_path, silent_ecores=silent_ecores)


def run_uipc_hair_on_blend(
    blend_path: str | Path,
    out_blend: str | Path,
    *,
    mode: str = "breeze",
    hair_objects: list[str] | None = None,
    head_objects: list[str] | None = None,
    hand_objects: list[str] | None = None,
    armature_name: str | None = None,
    wind_amp: float = 0.018,
    sigma_smooth: float = 1.6,
    tuck_start_f: float = 24.0,
    tuck_end_f: float = 48.0,
    silent_ecores: int = 4,
) -> dict[str, Any]:
    """Run complete Stages A+B+C libuipc GPU CUDA 192Hz hair collision & Shape-Key baking on a `.blend`."""
    script = _repo_root() / "bridges" / "blender" / "npr_secondary_phys.py"
    params = {
        "op": "uipc_hair_pipeline",
        "out_blend": str(Path(out_blend).expanduser().resolve()),
        "mode": str(mode),
        "hair_objects": list(hair_objects or []),
        "head_objects": list(head_objects or []),
        "hand_objects": list(hand_objects or []),
        "armature_name": armature_name,
        "wind_amp": float(wind_amp),
        "sigma_smooth": float(sigma_smooth),
        "tuck_start_f": float(tuck_start_f),
        "tuck_end_f": float(tuck_end_f),
    }
    return exec_engine_script("blender", script, params=params, blend_path=blend_path, silent_ecores=silent_ecores)
