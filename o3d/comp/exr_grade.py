"""Headless 32-Bit Multi-Layer OpenEXR 2.0 AOV Node Compositor & Filmic Grader (`o3d comp`).

Supports two linear scene-referred backends:
  1. `gpu` (Blender 4.2-5.3+ Headless 32-bit Float GPU Compositor via `bridges/blender/exr_gpu_compositor.py`):
     Full node-based multi-layer EXR relighting (Light Groups, Cryptomatte object grading, Volume/Glossy/Emission
     AOV multipliers, Mist depth haze, physical HDR Fog Glow/Halation, Z-Depth Defocus, 3-way Lift/Gamma/Gain,
     OCIO AgX/ACES, vignette, chromatic dispersion) for both single EXR frames and entire sequences.
  2. `numpy` (Pure-Python OpenImageIO + NumPy linear 32-bit float engine):
     Zero-DCC ultra-fast single-frame or multi-process sequence grading + automatic 6-panel AOV breakdown QA plate.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from o3d.config import get_config
from o3d.core.blender_runner import run_blender_job


def _read_exr_channels(exr_path: Path) -> tuple[dict[str, np.ndarray], tuple[int, int]]:
    import OpenImageIO as oiio  # type: ignore[import-not-found]

    inp = oiio.ImageInput.open(str(exr_path))
    if inp is None:
        raise RuntimeError(f"Failed to open EXR '{exr_path}': {oiio.geterror()}")
    channels: dict[str, np.ndarray] = {}
    shape = (0, 0)
    sub_idx = 0
    try:
        while inp.seek_subimage(sub_idx, 0):
            spec = inp.spec()
            img = inp.read_image("float")
            if img is not None:
                if shape == (0, 0):
                    shape = (int(spec.height), int(spec.width))
                for ci, cname in enumerate(spec.channelnames):
                    channels[str(cname)] = np.asarray(img[:, :, ci], dtype=np.float32)
            sub_idx += 1
    finally:
        inp.close()
    return channels, shape


def _find_rgb(channels: dict[str, np.ndarray], prefixes: tuple[str, ...]) -> np.ndarray | None:
    for pref in prefixes:
        for suf in ((".R", ".G", ".B"), ("R", "G", "B")):
            k0, k1, k2 = pref + suf[0], pref + suf[1], pref + suf[2]
            if k0 in channels and k1 in channels and k2 in channels:
                return np.stack([channels[k0], channels[k1], channels[k2]], axis=-1)
        r_k = next((k for k in channels if pref.lower() in k.lower() and k.endswith(".R")), None)
        if r_k:
            base = r_k[:-2]
            if f"{base}.G" in channels and f"{base}.B" in channels:
                return np.stack([channels[f"{base}.R"], channels[f"{base}.G"], channels[f"{base}.B"]], axis=-1)
    return None


def _find_scalar(channels: dict[str, np.ndarray], names: tuple[str, ...]) -> np.ndarray | None:
    for name in names:
        if name in channels:
            return channels[name]
    low_map = {k.lower(): k for k in channels}
    for name in names:
        hit = next((orig for lk, orig in low_map.items() if name.lower() in lk), None)
        if hit is not None:
            return channels[hit]
    return None


def _filmic_tonemap_u8(linear_rgb: np.ndarray, *, shoulder: float = 1.6) -> np.ndarray:
    x = np.maximum(0.0, linear_rgb)
    s = max(0.2, float(shoulder))
    y = np.clip(x / (1.0 + x / s), 0.0, 1.0)
    y_srgb = np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(np.maximum(y, 1e-8), 1.0 / 2.4) - 0.055)
    return (np.clip(y_srgb, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def _apply_linear_halation(comp: np.ndarray, *, threshold: float = 1.15, strength: float = 0.25) -> np.ndarray:
    """Fast optical HDR Fog Glow / Halation bloom directly in 32-bit linear light."""
    excess = np.maximum(0.0, comp - float(threshold))
    peak = float(np.max(excess))
    if peak < 1e-4:
        return comp
    norm = np.clip(excess / peak, 0.0, 1.0)
    im = Image.fromarray((norm * 255.0).astype(np.uint8), mode="RGB")
    blur_sm = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=6)), dtype=np.float32) / 255.0
    blur_lg = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=22)), dtype=np.float32) / 255.0
    bloom = (blur_sm * 0.55 + blur_lg * 0.45) * peak
    # Subtle warm cinema halation bias on wide scatter
    bloom[:, :, 0] *= 1.08
    bloom[:, :, 2] *= 0.94
    return comp + bloom * float(strength)


def render_aov_breakdown_plate(
    exr_path: str | Path,
    graded_png_or_u8: str | Path | np.ndarray,
    out_plate: str | Path,
) -> str:
    """Export a 6-panel Multi-Layer OpenEXR AOV QA breakdown plate."""
    src = Path(exr_path).expanduser().resolve()
    channels, (h, w) = _read_exr_channels(src)
    if isinstance(graded_png_or_u8, np.ndarray):
        u8 = graded_png_or_u8
    else:
        with Image.open(graded_png_or_u8) as im:
            u8 = np.asarray(im.convert("RGB"), dtype=np.uint8)

    vol_d = _find_rgb(channels, ("Volume Direct", "VolumeDir", "VolDir"))
    vol_i = _find_rgb(channels, ("Volume Indirect", "VolumeInd", "VolInd"))
    vol_rgb = (vol_d + vol_i) if (vol_d is not None and vol_i is not None) else (vol_d if vol_d is not None else vol_i)

    gd = _find_rgb(channels, ("Glossy Direct", "GlossDir"))
    gi = _find_rgb(channels, ("Glossy Indirect", "GlossInd"))
    gc = _find_rgb(channels, ("Glossy Color", "GlossCol"))
    spec_rgb = (
        ((gd if gd is not None else 0.0) + (gi if gi is not None else 0.0)) * (gc if gc is not None else 1.0)
        if (gd is not None or gi is not None)
        else None
    )

    td = _find_rgb(channels, ("Transmission Direct", "TransDir"))
    ti = _find_rgb(channels, ("Transmission Indirect", "TransInd"))
    tc = _find_rgb(channels, ("Transmission Color", "TransCol"))
    trans_rgb = (
        ((td if td is not None else 0.0) + (ti if ti is not None else 0.0)) * (tc if tc is not None else 1.0)
        if (td is not None or ti is not None)
        else None
    )

    dd = _find_rgb(channels, ("Diffuse Direct", "DiffDir"))
    di = _find_rgb(channels, ("Diffuse Indirect", "DiffInd"))
    dc = _find_rgb(channels, ("Diffuse Color", "DiffCol"))
    diff_rgb = (
        ((dd if dd is not None else 0.0) + (di if di is not None else 0.0)) * (dc if dc is not None else 1.0)
        if (dd is not None or di is not None)
        else None
    )

    z = _find_scalar(channels, ("Depth", "ViewLayer.Depth.Z", ".Z"))
    if z is not None:
        finite = z[np.isfinite(z) & (z < 1e6)]
        zmax = float(np.percentile(finite, 98)) if len(finite) else 20.0
        zmin = float(np.percentile(finite, 2)) if len(finite) else 0.2
        zn = np.clip(1.0 - (z - zmin) / max(1e-4, zmax - zmin), 0.0, 1.0)
        z_u8 = (np.stack([zn, zn * 0.72, np.sqrt(zn) * 0.85], axis=-1) * 255.0).astype(np.uint8)
    else:
        z_u8 = np.zeros((h, w, 3), dtype=np.uint8)

    panels = [
        ("1. GRADED BEAUTY", u8),
        ("2. VOLUME (Direct + Indirect)", _filmic_tonemap_u8(vol_rgb * 2.2) if vol_rgb is not None else np.zeros((h, w, 3), dtype=np.uint8)),
        ("3. SPECULAR (Glossy)", _filmic_tonemap_u8(spec_rgb * 1.8) if spec_rgb is not None else np.zeros((h, w, 3), dtype=np.uint8)),
        ("4. TRANSMISSION", _filmic_tonemap_u8(trans_rgb * 2.0) if trans_rgb is not None else np.zeros((h, w, 3), dtype=np.uint8)),
        ("5. DIFFUSE", _filmic_tonemap_u8(diff_rgb * 1.8) if diff_rgb is not None else np.zeros((h, w, 3), dtype=np.uint8)),
        ("6. Z-DEPTH", z_u8),
    ]
    pw = min(960, w)
    ph = max(120, int(round(pw * h / max(1, w))))
    pad, lbl_h, head_h = 14, 28, 44
    canvas = Image.new("RGB", (pw * 2 + pad * 3, head_h + (ph + lbl_h + pad) * 3 + pad), (12, 14, 18))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    draw.text((pad, 14), f"O3D COMP — MULTI-LAYER OPENEXR AOV BREAKDOWN ({src.name})", fill=(238, 244, 255), font=font)
    for idx, (label, arr) in enumerate(panels):
        r, c = idx // 2, idx % 2
        x = pad + c * (pw + pad)
        y = head_h + r * (ph + lbl_h + pad)
        canvas.paste(Image.fromarray(arr).resize((pw, ph), Image.Resampling.LANCZOS), (x, y + lbl_h))
        draw.text((x + 4, y + 8), label, fill=(210, 224, 240), font=font)
    ap = Path(out_plate).expanduser().resolve()
    ap.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(ap))
    return str(ap)


def grade_multilayer_exr(
    exr_path: str | Path,
    out_png: str | Path,
    *,
    exposure_ev: float = 0.0,
    volume_boost: float = 1.0,
    specular_boost: float = 1.0,
    emission_boost: float = 1.0,
    mist_lift: float = 0.0,
    mist_color: tuple[float, float, float] = (0.14, 0.22, 0.34),
    light_groups: dict[str, Any] | None = None,
    glare_threshold: float = 1.15,
    glare_strength: float = 0.0,
    shoulder: float = 1.6,
    vignette: float = 0.0,
    grain: float = 0.0,
    seed: int = 42,
    aov_plate_out: str | Path | None = None,
) -> dict[str, Any]:
    """Composite and filmic-grade a 32-bit Multi-Layer OpenEXR 2.0 via pure-Python NumPy linear engine."""
    src = Path(exr_path).expanduser().resolve()
    dst = Path(out_png).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    channels, (h, w) = _read_exr_channels(src)
    if h == 0 or w == 0:
        raise RuntimeError(f"EXR '{src}' contained no readable image subimages.")

    beauty = _find_rgb(channels, ("ViewLayer.Combined", "Combined", "Beauty", ""))
    if beauty is None:
        keys = list(channels.keys())[:3]
        if len(keys) < 3:
            raise RuntimeError(f"EXR '{src}' has fewer than 3 color channels.")
        beauty = np.stack([channels[k] for k in keys], axis=-1)

    vol_d = _find_rgb(channels, ("Volume Direct", "VolumeDir", "VolDir"))
    vol_i = _find_rgb(channels, ("Volume Indirect", "VolumeInd", "VolInd"))
    vol_rgb = (vol_d + vol_i) if (vol_d is not None and vol_i is not None) else (vol_d if vol_d is not None else vol_i)

    gd = _find_rgb(channels, ("Glossy Direct", "GlossDir"))
    gi = _find_rgb(channels, ("Glossy Indirect", "GlossInd"))
    gc = _find_rgb(channels, ("Glossy Color", "GlossCol"))
    spec_rgb = (
        ((gd if gd is not None else 0.0) + (gi if gi is not None else 0.0)) * (gc if gc is not None else 1.0)
        if (gd is not None or gi is not None)
        else None
    )
    emit_rgb = _find_rgb(channels, ("ViewLayer.Emit", "Emit", "Emission"))
    mist = _find_scalar(channels, ("ViewLayer.Mist", "Mist"))

    comp = beauty.astype(np.float32).copy()
    applied: list[str] = []

    if isinstance(light_groups, dict):
        for lg_name, cfg in light_groups.items():
            lg_rgb = _find_rgb(channels, (f"Combined_{lg_name}", f"Combined {lg_name}", str(lg_name)))
            if lg_rgb is None:
                continue
            if isinstance(cfg, (int, float)):
                gain, tint = float(cfg), np.array([1.0, 1.0, 1.0], dtype=np.float32)
            elif isinstance(cfg, dict):
                gain = float(cfg.get("gain", 1.0))
                raw_t = cfg.get("tint") or (1.0, 1.0, 1.0)
                tint = np.array([float(raw_t[0]), float(raw_t[1]), float(raw_t[2])], dtype=np.float32)
            else:
                continue
            delta = gain * tint - 1.0
            if float(np.max(np.abs(delta))) > 1e-4:
                comp += lg_rgb * delta[None, None, :]
                applied.append(f"light_group:{lg_name}(gain={gain:.2f})")

    if vol_rgb is not None and abs(float(volume_boost) - 1.0) > 1e-4:
        comp += vol_rgb * (float(volume_boost) - 1.0)
        applied.append(f"volume_boost={volume_boost}")
    if spec_rgb is not None and abs(float(specular_boost) - 1.0) > 1e-4:
        comp += spec_rgb * (float(specular_boost) - 1.0)
        applied.append(f"specular_boost={specular_boost}")
    if emit_rgb is not None and abs(float(emission_boost) - 1.0) > 1e-4:
        comp += emit_rgb * (float(emission_boost) - 1.0)
        applied.append(f"emission_boost={emission_boost}")
    if mist is not None and float(mist_lift) > 1e-4:
        mf = np.clip(mist * float(mist_lift), 0.0, 0.95)[:, :, None]
        mc = np.array(mist_color[:3], dtype=np.float32)[None, None, :]
        comp = comp * (1.0 - mf) + mc * mf
        applied.append(f"mist_lift={mist_lift}")
    if float(glare_strength) > 1e-4:
        comp = _apply_linear_halation(comp, threshold=float(glare_threshold), strength=float(glare_strength))
        applied.append(f"halation(thresh={glare_threshold},str={glare_strength})")
    if abs(float(exposure_ev)) > 1e-4:
        comp *= float(2.0 ** float(exposure_ev))
        applied.append(f"exposure_ev={exposure_ev}")

    if float(vignette) > 1e-4:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        nx = (xx / max(1, w - 1) - 0.5) * 2.0
        ny = (yy / max(1, h - 1) - 0.5) * 2.0
        r2 = nx * nx + ny * ny
        vig_mask = np.clip(1.0 - float(vignette) * np.clip(r2 - 0.35, 0.0, 2.0), 0.25, 1.0)
        comp *= vig_mask[:, :, None]
        applied.append(f"vignette={vignette}")

    u8 = _filmic_tonemap_u8(comp, shoulder=shoulder)

    if float(grain) > 1e-5:
        rng = np.random.default_rng(int(seed))
        noise = rng.normal(0.0, float(grain) * 255.0, size=(h, w, 1)).astype(np.float32)
        u8 = np.clip(u8.astype(np.float32) + noise, 0.0, 255.0).astype(np.uint8)
        applied.append(f"grain={grain}")

    Image.fromarray(u8, mode="RGB").save(str(dst))

    aov_saved = render_aov_breakdown_plate(src, u8, aov_plate_out) if aov_plate_out else None

    return {
        "ok": True,
        "backend": "numpy",
        "exr_path": str(src),
        "out_png": str(dst),
        "aov_plate": aov_saved,
        "width": w,
        "height": h,
        "channels_loaded": len(channels),
        "applied_ops": applied,
    }


def grade_multilayer_exr_gpu(
    exr_inputs: str | Path | list[str | Path],
    out_targets: str | Path | list[str | Path],
    *,
    device: str = "gpu",
    exposure_ev: float = 0.0,
    volume_boost: float = 1.0,
    specular_boost: float = 1.0,
    emission_boost: float = 1.0,
    mist_lift: float = 0.0,
    mist_color: tuple[float, float, float] = (0.14, 0.22, 0.34),
    light_groups: dict[str, Any] | None = None,
    crypto_matte_ids: list[str] | None = None,
    crypto_exposure_ev: float = 0.0,
    crypto_saturation: float = 1.0,
    glare_threshold: float = 1.15,
    glare_mix: float | None = -0.75,
    glare_size: int = 7,
    dof_distance: float = 0.0,
    dof_fstop: float = 2.8,
    lift: tuple[float, float, float] | None = None,
    gamma: tuple[float, float, float] | None = None,
    gain: tuple[float, float, float] | None = None,
    saturation: float = 1.0,
    lens_dispersion: float = 0.0,
    vignette: float = 0.0,
    view_transform: str = "AgX",
    look: str = "AgX - Medium High Contrast",
    output_format: str = "PNG",
    save_comp_blend: str | Path | None = None,
    aov_plate_out: str | Path | None = None,
    blender_exe: str | Path | None = None,
    timeout: float = 900.0,
) -> dict[str, Any]:
    """Composite & re-light single or sequential 32-bit Multi-Layer OpenEXRs in Headless Blender GPU Compositor."""
    in_list = [exr_inputs] if isinstance(exr_inputs, (str, Path)) else list(exr_inputs)
    out_list = [out_targets] if isinstance(out_targets, (str, Path)) else list(out_targets)
    resolved_in = [Path(p).expanduser().resolve() for p in in_list]
    resolved_out = [Path(p).expanduser().resolve() for p in out_list]
    for p in resolved_in:
        if not p.is_file():
            raise FileNotFoundError(f"Input EXR not found: {p}")
    if len(resolved_in) != len(resolved_out):
        raise ValueError(f"Mismatch: {len(resolved_in)} input EXRs vs {len(resolved_out)} output paths.")

    cfg = get_config(probe_blender=False)
    bridge = cfg.repo_root / "bridges" / "blender" / "exr_gpu_compositor.py"
    # Read exact EXR dimensions via OpenImageIO header so Blender 5.x lazy-loaded Multi-Layer EXRs
    # never fall back to default 1920x1080 resolution.
    exr_res: list[int] | None = None
    try:
        import OpenImageIO as oiio  # type: ignore[import-not-found]

        inp = oiio.ImageInput.open(str(resolved_in[0]))
        if inp is not None:
            try:
                sp = inp.spec()
                if sp.width > 0 and sp.height > 0:
                    exr_res = [int(sp.width), int(sp.height)]
            finally:
                inp.close()
    except Exception:
        exr_res = None

    params: dict[str, Any] = {
        "exr_files": [str(p) for p in resolved_in],
        "out_files": [str(p) for p in resolved_out],
        "resolution": exr_res,
        "device": device,
        "exposure_ev": float(exposure_ev),
        "volume_boost": float(volume_boost),
        "specular_boost": float(specular_boost),
        "emission_boost": float(emission_boost),
        "mist_lift": float(mist_lift),
        "mist_color": list(mist_color[:3]),
        "light_groups": light_groups or {},
        "crypto_matte_ids": list(crypto_matte_ids or []),
        "crypto_exposure_ev": float(crypto_exposure_ev),
        "crypto_saturation": float(crypto_saturation),
        "glare_threshold": float(glare_threshold),
        "glare_mix": glare_mix,
        "glare_size": int(glare_size),
        "dof_distance": float(dof_distance),
        "dof_fstop": float(dof_fstop),
        "lift": list(lift[:3]) if lift else None,
        "gamma": list(gamma[:3]) if gamma else None,
        "gain": list(gain[:3]) if gain else None,
        "saturation": float(saturation),
        "lens_dispersion": float(lens_dispersion),
        "vignette": float(vignette),
        "view_transform": view_transform,
        "look": look,
        "output_format": output_format,
        "save_comp_blend": str(Path(save_comp_blend).expanduser().resolve()) if save_comp_blend else None,
    }
    job_res = run_blender_job(
        bridge,
        "exr_gpu_comp",
        params=params,
        output_dir=resolved_out[0].parent / "_o3d_exr_gpu_comp_job",
        blender_exe=blender_exe,
        timeout=timeout,
        label="blender:exr_gpu_comp",
    )
    metrics = dict(job_res.get("metrics") or {})
    aov_saved = None
    if aov_plate_out and resolved_out[0].is_file() and output_format.upper() == "PNG":
        try:
            aov_saved = render_aov_breakdown_plate(resolved_in[0], resolved_out[0], aov_plate_out)
        except Exception:
            aov_saved = None

    return {
        "ok": bool(job_res.get("ok")),
        "backend": "blender_gpu_compositor",
        "exr_count": len(resolved_in),
        "exr_path": str(resolved_in[0]),
        "out_png": str(resolved_out[0]),
        "out_files": [str(p) for p in resolved_out],
        "aov_plate": aov_saved,
        "comp_blend": (job_res.get("artifacts") or {}).get("comp_blend"),
        "width": metrics.get("width", 0),
        "height": metrics.get("height", 0),
        "compositor_device": metrics.get("compositor_device"),
        "applied_ops": metrics.get("applied_ops", []),
        "available_sockets": metrics.get("available_sockets", []),
        "elapsed_s": metrics.get("elapsed_s"),
        "sec_per_frame": metrics.get("sec_per_frame"),
    }


def _numpy_grade_worker(args_tuple: tuple[Path, Path, dict[str, Any], int]) -> dict[str, Any]:
    src, dst, kwargs, frame_seed = args_tuple
    return grade_multilayer_exr(src, dst, seed=frame_seed, **kwargs)


def batch_grade_exr_sequence(
    exr_dir: str | Path,
    out_dir: str | Path,
    *,
    pattern: str = "*.exr",
    backend: str = "gpu",
    device: str = "gpu",
    workers: int = 4,
    mp4_out: str | Path | None = None,
    audio_path: str | Path | None = None,
    fps: int = 24,
    aov_plate_out: str | Path | None = None,
    **grade_kwargs: Any,
) -> dict[str, Any]:
    """Batch-grade an entire Multi-Layer OpenEXR sequence via Headless Blender GPU Compositor or NumPy OIIO."""
    t0 = time.perf_counter()
    src_dir = Path(exr_dir).expanduser().resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"EXR sequence directory not found: {src_dir}")
    exr_files = sorted(p for p in src_dir.glob(pattern) if p.is_file())
    if not exr_files:
        raise FileNotFoundError(f"No EXR files matching {pattern!r} in {src_dir}")

    dst_dir = Path(out_dir).expanduser().resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)
    out_ext = ".exr" if str(grade_kwargs.get("output_format", "PNG")).upper() == "OPEN_EXR" else ".png"
    out_files = [dst_dir / f"{p.stem}{out_ext}" for p in exr_files]

    norm_backend = (backend or "gpu").strip().lower()
    if norm_backend == "auto":
        cfg = get_config(probe_blender=True)
        norm_backend = "gpu" if getattr(cfg, "blender_exe", None) else "numpy"

    if norm_backend == "gpu":
        res = grade_multilayer_exr_gpu(
            exr_files,
            out_files,
            device=device,
            aov_plate_out=aov_plate_out,
            **grade_kwargs,
        )
    elif norm_backend == "numpy":
        np_keys = {
            "exposure_ev", "volume_boost", "specular_boost", "emission_boost",
            "mist_lift", "mist_color", "light_groups", "glare_threshold",
            "glare_strength", "shoulder", "vignette", "grain",
        }
        np_kw = {k: v for k, v in grade_kwargs.items() if k in np_keys}
        base_seed = int(grade_kwargs.get("seed", 42))
        tasks = [(src, dst, np_kw, base_seed + idx) for idx, (src, dst) in enumerate(zip(exr_files, out_files))]
        if int(workers) > 1 and len(tasks) > 1:
            with concurrent.futures.ProcessPoolExecutor(max_workers=min(int(workers), len(tasks))) as ex:
                results = list(ex.map(_numpy_grade_worker, tasks))
        else:
            results = [_numpy_grade_worker(t) for t in tasks]
        aov_saved = None
        if aov_plate_out:
            mid = len(exr_files) // 2
            aov_saved = render_aov_breakdown_plate(exr_files[mid], out_files[mid], aov_plate_out)
        elapsed = round(time.perf_counter() - t0, 3)
        res = {
            "ok": all(r.get("ok") for r in results),
            "backend": "numpy",
            "exr_count": len(exr_files),
            "out_files": [str(p) for p in out_files],
            "aov_plate": aov_saved,
            "width": results[0].get("width", 0),
            "height": results[0].get("height", 0),
            "applied_ops": results[0].get("applied_ops", []),
            "elapsed_s": elapsed,
            "sec_per_frame": round(elapsed / max(1, len(exr_files)), 3),
        }
    else:
        raise ValueError(f"Unsupported comp backend {backend!r}; expected gpu|numpy|auto")

    mp4_info = None
    if mp4_out and out_ext == ".png":
        from o3d.director.render_cli import encode_frames_to_mp4

        mp4_info = encode_frames_to_mp4(out_files, mp4_out, fps=int(fps), audio_path=audio_path)
        res["mp4"] = mp4_info
    return res


def _parse_rgb_tuple(raw: str | None, default: tuple[float, float, float] | None = None) -> tuple[float, float, float] | None:
    if not raw:
        return default
    parts = [float(x.strip()) for x in str(raw).split(",") if x.strip()]
    if len(parts) != 3:
        raise ValueError(f"Expected 3 comma-separated floats for RGB, got {raw!r}")
    return (parts[0], parts[1], parts[2])


def _add_shared_grade_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--backend", choices=("auto", "gpu", "numpy"), default="numpy", help="Compositor backend: gpu (Blender 32-bit GPU node graph) or numpy (OIIO linear)")
    p.add_argument("--device", choices=("gpu", "cpu"), default="gpu", help="Blender compositor device when --backend gpu (default: gpu)")
    p.add_argument("--exposure", type=float, default=0.0, help="Linear exposure adjustment in EV stops")
    p.add_argument("--volume-boost", type=float, default=1.0, help="Volumetric AOV multiplier (e.g. 1.25)")
    p.add_argument("--specular-boost", type=float, default=1.0, help="Glossy/specular AOV multiplier")
    p.add_argument("--emission-boost", type=float, default=1.0, help="Emission AOV multiplier")
    p.add_argument("--mist-lift", type=float, default=0.0, help="Mist pass atmospheric depth fog mix (0..0.6)")
    p.add_argument("--mist-color", default="0.14,0.22,0.34", help="Linear RGB mist fog color (default: 0.14,0.22,0.34)")
    p.add_argument("--light-groups", default=None, help='JSON dict of Light Group relighting, e.g. \'{"Key":{"gain":1.3,"tint":[1,0.95,0.9]}}\'')
    p.add_argument("--crypto-ids", default=None, help="Comma-separated Cryptomatte object names/IDs for selective GPU grading")
    p.add_argument("--crypto-ev", type=float, default=0.0, help="Exposure EV shift applied only to --crypto-ids matte")
    p.add_argument("--crypto-sat", type=float, default=1.0, help="Saturation multiplier applied only to --crypto-ids matte")
    p.add_argument("--glare-threshold", type=float, default=1.15, help="HDR Fog Glow / Halation threshold in linear scene-referred light")
    p.add_argument("--glare-mix", type=float, default=-0.75, help="Blender Fog Glow mix (-1=off, 0=50/50, +1=glow only)")
    p.add_argument("--glare-strength", type=float, default=0.0, help="NumPy backend linear halation strength (0..0.5)")
    p.add_argument("--dof-distance", type=float, default=0.0, help="Optional Z-Depth defocus distance (GPU backend, 0=off)")
    p.add_argument("--dof-fstop", type=float, default=2.8, help="Optional Z-Depth defocus f-stop")
    p.add_argument("--saturation", type=float, default=1.0, help="Global saturation multiplier (GPU backend)")
    p.add_argument("--lens-dispersion", type=float, default=0.0, help="Subtle optical chromatic dispersion (GPU backend, e.g. 0.008)")
    p.add_argument("--shoulder", type=float, default=1.6, help="Filmic highlight rolloff shoulder (NumPy backend)")
    p.add_argument("--vignette", type=float, default=0.0, help="Radial cinema vignette strength (0..0.5)")
    p.add_argument("--grain", type=float, default=0.0, help="Subtle monochrome film grain sigma (NumPy backend, e.g. 0.012)")
    p.add_argument("--view-transform", default="AgX", help="OCIO View Transform for GPU backend (default: AgX)")
    p.add_argument("--look", default="AgX - Medium High Contrast", help="OCIO Look for GPU backend")
    p.add_argument("--save-comp-blend", default=None, help="Optional path to save the generated Blender GPU compositor .blend")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--aov-plate", default=None, help="Optional 6-panel AOV breakdown QA plate PNG output")
    p.add_argument("--json", action="store_true")


def _cmd_grade(args: argparse.Namespace) -> int:
    lg = json.loads(args.light_groups) if args.light_groups else None
    mc = _parse_rgb_tuple(args.mist_color, (0.14, 0.22, 0.34)) or (0.14, 0.22, 0.34)
    crypto_ids = [s.strip() for s in (args.crypto_ids or "").split(",") if s.strip()]
    backend = args.backend
    if backend == "auto":
        backend = "gpu" if (crypto_ids or args.save_comp_blend or args.dof_distance > 0) else "numpy"

    if backend == "gpu":
        res = grade_multilayer_exr_gpu(
            args.exr,
            args.out,
            device=args.device,
            exposure_ev=args.exposure,
            volume_boost=args.volume_boost,
            specular_boost=args.specular_boost,
            emission_boost=args.emission_boost,
            mist_lift=args.mist_lift,
            mist_color=mc,
            light_groups=lg,
            crypto_matte_ids=crypto_ids,
            crypto_exposure_ev=args.crypto_ev,
            crypto_saturation=args.crypto_sat,
            glare_threshold=args.glare_threshold,
            glare_mix=args.glare_mix,
            dof_distance=args.dof_distance,
            dof_fstop=args.dof_fstop,
            saturation=args.saturation,
            lens_dispersion=args.lens_dispersion,
            vignette=args.vignette,
            view_transform=args.view_transform,
            look=args.look,
            save_comp_blend=args.save_comp_blend,
            aov_plate_out=args.aov_plate,
        )
    else:
        res = grade_multilayer_exr(
            args.exr,
            args.out,
            exposure_ev=args.exposure,
            volume_boost=args.volume_boost,
            specular_boost=args.specular_boost,
            emission_boost=args.emission_boost,
            mist_lift=args.mist_lift,
            mist_color=mc,
            light_groups=lg,
            glare_threshold=args.glare_threshold,
            glare_strength=args.glare_strength,
            shoulder=args.shoulder,
            vignette=args.vignette,
            grain=args.grain,
            seed=args.seed,
            aov_plate_out=args.aov_plate,
        )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Graded [{res['backend']}] {res['exr_path']} -> {res['out_png']} ({res['width']}x{res['height']}, ops={res['applied_ops']})")
    return 0


def _cmd_sequence(args: argparse.Namespace) -> int:
    lg = json.loads(args.light_groups) if args.light_groups else None
    mc = _parse_rgb_tuple(args.mist_color, (0.14, 0.22, 0.34)) or (0.14, 0.22, 0.34)
    crypto_ids = [s.strip() for s in (args.crypto_ids or "").split(",") if s.strip()]
    res = batch_grade_exr_sequence(
        args.exr_dir,
        args.out_dir,
        pattern=args.pattern,
        backend=args.backend,
        device=args.device,
        workers=args.workers,
        mp4_out=args.mp4,
        audio_path=args.audio,
        fps=args.fps,
        aov_plate_out=args.aov_plate,
        exposure_ev=args.exposure,
        volume_boost=args.volume_boost,
        specular_boost=args.specular_boost,
        emission_boost=args.emission_boost,
        mist_lift=args.mist_lift,
        mist_color=mc,
        light_groups=lg,
        crypto_matte_ids=crypto_ids,
        crypto_exposure_ev=args.crypto_ev,
        crypto_saturation=args.crypto_sat,
        glare_threshold=args.glare_threshold,
        glare_mix=args.glare_mix,
        glare_strength=args.glare_strength,
        dof_distance=args.dof_distance,
        dof_fstop=args.dof_fstop,
        saturation=args.saturation,
        lens_dispersion=args.lens_dispersion,
        shoulder=args.shoulder,
        vignette=args.vignette,
        grain=args.grain,
        view_transform=args.view_transform,
        look=args.look,
        save_comp_blend=args.save_comp_blend,
        seed=args.seed,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[o3d comp sequence] backend={res['backend']} frames={res['exr_count']} "
            f"elapsed={res.get('elapsed_s')}s ({res.get('sec_per_frame')}s/f)"
        )
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "comp",
        help="Headless 32-bit Multi-Layer OpenEXR 2.0 GPU Node Compositor & AOV Grader",
    )
    sub = parser.add_subparsers(dest="comp_cmd", metavar="<action>")

    p_g = sub.add_parser("grade", help="Grade a single 32-bit Multi-Layer EXR via GPU Node Compositor or NumPy OIIO")
    p_g.add_argument("exr", help="Input Multi-Layer OpenEXR 2.0 file")
    p_g.add_argument("--out", "-o", required=True, help="Output graded sRGB PNG path")
    _add_shared_grade_args(p_g)
    p_g.set_defaults(func=_cmd_grade)

    p_s = sub.add_parser("sequence", help="Batch-grade a Multi-Layer OpenEXR sequence (with optional MP4 assembly)")
    p_s.add_argument("exr_dir", help="Directory containing Multi-Layer OpenEXR sequence frames")
    p_s.add_argument("--out-dir", "-o", required=True, help="Output directory for graded frames")
    p_s.add_argument("--pattern", default="*.exr", help="EXR glob pattern (default: *.exr)")
    p_s.add_argument("--workers", type=int, default=4, help="Parallel workers when --backend numpy (default: 4)")
    p_s.add_argument("--mp4", default=None, help="Optional final MP4 output path assembled via FFmpeg")
    p_s.add_argument("--audio", default=None, help="Optional master WAV audio to mux into --mp4")
    p_s.add_argument("--fps", type=int, default=24, help="Frame rate for --mp4 (default: 24)")
    _add_shared_grade_args(p_s)
    p_s.set_defaults(backend="gpu", func=_cmd_sequence)

    def _cmd_satsuei_grade(args: argparse.Namespace) -> int:
        from o3d.comp.satsuei_post import grade_satsuei_linear

        res = grade_satsuei_linear(
            args.input,
            args.out,
            mask_rgb_path=args.mask_rgb,
            depth_mist_path=args.depth_mist,
            pattern=args.pattern,
            bloom_threshold=args.bloom_threshold,
            bloom_strength=args.bloom_strength,
            light_wrap=args.light_wrap,
            micro_ca_px=args.micro_ca,
            grain_strength=args.grain,
            fade_out_frames=args.fade_out_frames,
            seed=args.seed,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    def _cmd_assemble_cuts(args: argparse.Namespace) -> int:
        from o3d.comp.satsuei_post import assemble_multi_cut_timeline

        cuts = json.loads(Path(args.timeline).read_text(encoding="utf-8-sig"))
        res = assemble_multi_cut_timeline(cuts, args.out, fps=args.fps, audio_path=args.audio, crf=args.crf)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    def _cmd_covers(args: argparse.Namespace) -> int:
        from o3d.comp.satsuei_post import generate_video_covers

        aspects = tuple(a.strip() for a in args.aspects.split(",") if a.strip())
        res = generate_video_covers(
            args.keyframe,
            args.out_dir,
            title=args.title,
            subtitle=args.subtitle,
            badge=args.badge,
            aspects=aspects,
            include_clean=not args.no_clean,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    p_sg = sub.add_parser("satsuei-grade", help="Open-source 32-bit linear anime Satsuei optical grade on PNG or sequence (supports MaskRGB + DepthMist)")
    p_sg.add_argument("input", help="Input PNG image or PNG sequence directory")
    p_sg.add_argument("--out", "-o", required=True, help="Output PNG or directory")
    p_sg.add_argument("--mask-rgb", default=None, help="Optional MaskRGB PNG or directory (R=Hero, G=Protect, B=Lights/Sky)")
    p_sg.add_argument("--depth-mist", default=None, help="Optional 16-bit DepthMist PNG or directory")
    p_sg.add_argument("--pattern", default="*.png")
    p_sg.add_argument("--bloom-threshold", type=float, default=0.72)
    p_sg.add_argument("--bloom-strength", type=float, default=0.16)
    p_sg.add_argument("--light-wrap", type=float, default=0.10)
    p_sg.add_argument("--micro-ca", type=float, default=0.6)
    p_sg.add_argument("--grain", type=float, default=0.012)
    p_sg.add_argument("--fade-out-frames", type=int, default=0)
    p_sg.add_argument("--seed", type=int, default=42)
    p_sg.add_argument("--json", action="store_true")
    p_sg.set_defaults(func=_cmd_satsuei_grade)

    p_ac = sub.add_parser("assemble-cuts", help="Assemble multi-cut timeline JSON with per-cut transitions into BT.709 H.264")
    p_ac.add_argument("--timeline", required=True, help="JSON list of {path, duration_s, transition, trans_frames}")
    p_ac.add_argument("--out", "-o", required=True)
    p_ac.add_argument("--fps", type=int, default=24)
    p_ac.add_argument("--audio", default=None)
    p_ac.add_argument("--crf", type=int, default=14)
    p_ac.add_argument("--json", action="store_true")
    p_ac.set_defaults(func=_cmd_assemble_cuts)

    p_cov = sub.add_parser("covers", help="Generate zero-AI-drift 16:9 (1920x1080) & 4:3 (1440x1080) theatrical video covers")
    p_cov.add_argument("keyframe", help="Rendered master hero keyframe image")
    p_cov.add_argument("--out-dir", "-o", required=True)
    p_cov.add_argument("--title", required=True)
    p_cov.add_argument("--subtitle", default="")
    p_cov.add_argument("--badge", default="")
    p_cov.add_argument("--aspects", default="16:9,4:3")
    p_cov.add_argument("--no-clean", action="store_true")
    p_cov.add_argument("--json", action="store_true")
    p_cov.set_defaults(func=_cmd_covers)

    return parser
