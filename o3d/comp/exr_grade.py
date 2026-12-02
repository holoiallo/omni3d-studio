"""Pure-Python Headless Multi-Layer OpenEXR 2.0 AOV Compositor & Filmic Grader (`o3d comp`).

Enables non-destructive scene-referred linear AOV grading directly on 32-bit Multi-Layer EXRs
(e.g., selective Volume/God-Ray lift, specular boost, soft highlight shoulder, optical vignette,
subtle deterministic film grain, and automatic 6-panel AOV QA breakdown plates) without requiring
a GUI compositor.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont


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
        r_k = next((k for k in channels if pref in k and k.endswith(".R")), None)
        if r_k:
            base = r_k[:-2]
            if f"{base}.G" in channels and f"{base}.B" in channels:
                return np.stack([channels[f"{base}.R"], channels[f"{base}.G"], channels[f"{base}.B"]], axis=-1)
    return None


def _filmic_tonemap_u8(linear_rgb: np.ndarray, *, shoulder: float = 1.0) -> np.ndarray:
    x = np.maximum(0.0, linear_rgb)
    s = max(0.2, float(shoulder))
    y = x / (1.0 + x / s)
    y = y / (1.0 / (1.0 + 1.0 / s)) if False else np.clip(y, 0.0, 1.0)
    y_srgb = np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(np.maximum(y, 1e-8), 1.0 / 2.4) - 0.055)
    return (np.clip(y_srgb, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def grade_multilayer_exr(
    exr_path: str | Path,
    out_png: str | Path,
    *,
    exposure_ev: float = 0.0,
    volume_boost: float = 1.0,
    specular_boost: float = 1.0,
    shoulder: float = 1.6,
    vignette: float = 0.0,
    grain: float = 0.0,
    seed: int = 42,
    aov_plate_out: str | Path | None = None,
) -> dict[str, Any]:
    """Composite and filmic-grade a 32-bit Multi-Layer OpenEXR 2.0 into an sRGB PNG (+ optional 6-panel AOV plate)."""
    src = Path(exr_path).expanduser().resolve()
    dst = Path(out_png).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    channels, (h, w) = _read_exr_channels(src)
    if h == 0 or w == 0:
        raise RuntimeError(f"EXR '{src}' contained no readable image subimages.")

    beauty = _find_rgb(channels, ("ViewLayer.Combined", "Combined", "Beauty", ""))
    if beauty is None:
        # Fall back to first 3 channels
        keys = list(channels.keys())[:3]
        if len(keys) < 3:
            raise RuntimeError(f"EXR '{src}' has fewer than 3 color channels.")
        beauty = np.stack([channels[k] for k in keys], axis=-1)

    vol_d = _find_rgb(channels, ("Volume Direct", "VolumeDir", "VolDir"))
    vol_i = _find_rgb(channels, ("Volume Indirect", "VolumeInd", "VolInd"))
    vol_rgb = None
    if vol_d is not None and vol_i is not None:
        vol_rgb = vol_d + vol_i
    elif vol_d is not None:
        vol_rgb = vol_d
    elif vol_i is not None:
        vol_rgb = vol_i

    gd = _find_rgb(channels, ("Glossy Direct", "GlossDir"))
    gi = _find_rgb(channels, ("Glossy Indirect", "GlossInd"))
    gc = _find_rgb(channels, ("Glossy Color", "GlossCol"))
    spec_rgb = None
    if gd is not None or gi is not None:
        spec_rgb = ((gd if gd is not None else 0.0) + (gi if gi is not None else 0.0)) * (gc if gc is not None else 1.0)

    comp = beauty.astype(np.float32).copy()
    applied: list[str] = []
    if vol_rgb is not None and abs(float(volume_boost) - 1.0) > 1e-4:
        comp += vol_rgb * (float(volume_boost) - 1.0)
        applied.append(f"volume_boost={volume_boost}")
    if spec_rgb is not None and abs(float(specular_boost) - 1.0) > 1e-4:
        comp += spec_rgb * (float(specular_boost) - 1.0)
        applied.append(f"specular_boost={specular_boost}")
    if abs(float(exposure_ev)) > 1e-4:
        comp *= float(2.0 ** float(exposure_ev))
        applied.append(f"exposure_ev={exposure_ev}")

    # Soft radial cinema vignette in linear domain
    if float(vignette) > 1e-4:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        nx = (xx / max(1, w - 1) - 0.5) * 2.0
        ny = (yy / max(1, h - 1) - 0.5) * 2.0
        r2 = nx * nx + ny * ny
        vig_mask = np.clip(1.0 - float(vignette) * np.clip(r2 - 0.35, 0.0, 2.0), 0.25, 1.0)
        comp *= vig_mask[:, :, None]
        applied.append(f"vignette={vignette}")

    u8 = _filmic_tonemap_u8(comp, shoulder=shoulder)

    # Optional subtle monochrome film grain in display space
    if float(grain) > 1e-5:
        rng = np.random.default_rng(int(seed))
        noise = rng.normal(0.0, float(grain) * 255.0, size=(h, w, 1)).astype(np.float32)
        u8 = np.clip(u8.astype(np.float32) + noise, 0.0, 255.0).astype(np.uint8)
        applied.append(f"grain={grain}")

    Image.fromarray(u8, mode="RGB").save(str(dst))

    aov_saved = None
    if aov_plate_out:
        td = _find_rgb(channels, ("Transmission Direct", "TransDir"))
        ti = _find_rgb(channels, ("Transmission Indirect", "TransInd"))
        tc = _find_rgb(channels, ("Transmission Color", "TransCol"))
        trans_rgb = ((td if td is not None else 0.0) + (ti if ti is not None else 0.0)) * (tc if tc is not None else 1.0) if (td is not None or ti is not None) else None

        dd = _find_rgb(channels, ("Diffuse Direct", "DiffDir"))
        di = _find_rgb(channels, ("Diffuse Indirect", "DiffInd"))
        dc = _find_rgb(channels, ("Diffuse Color", "DiffCol"))
        diff_rgb = ((dd if dd is not None else 0.0) + (di if di is not None else 0.0)) * (dc if dc is not None else 1.0) if (dd is not None or di is not None) else None

        z_key = next((k for k in channels if "Depth" in k or k.endswith(".Z")), None)
        if z_key is not None:
            z = channels[z_key]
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
        ap = Path(aov_plate_out).expanduser().resolve()
        ap.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(str(ap))
        aov_saved = str(ap)

    return {
        "ok": True,
        "exr_path": str(src),
        "out_png": str(dst),
        "aov_plate": aov_saved,
        "width": w,
        "height": h,
        "channels_loaded": len(channels),
        "applied_ops": applied,
    }


def _cmd_grade(args: argparse.Namespace) -> int:
    res = grade_multilayer_exr(
        args.exr,
        args.out,
        exposure_ev=args.exposure,
        volume_boost=args.volume_boost,
        specular_boost=args.specular_boost,
        shoulder=args.shoulder,
        vignette=args.vignette,
        grain=args.grain,
        seed=args.seed,
        aov_plate_out=args.aov_plate,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Graded {res['exr_path']} -> {res['out_png']} ({res['width']}x{res['height']}, ops={res['applied_ops']})")
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "comp",
        help="Headless Multi-Layer OpenEXR 2.0 AOV grading, filmic shoulder, grain & AOV plate composer",
    )
    sub = parser.add_subparsers(dest="comp_cmd", metavar="<action>")

    p_g = sub.add_parser("grade", help="Grade a 32-bit Multi-Layer EXR with AOV volume/specular controls")
    p_g.add_argument("exr", help="Input Multi-Layer OpenEXR 2.0 file")
    p_g.add_argument("--out", "-o", required=True, help="Output graded sRGB PNG path")
    p_g.add_argument("--exposure", type=float, default=0.0, help="Linear exposure adjustment in EV stops")
    p_g.add_argument("--volume-boost", type=float, default=1.0, help="Volumetric AOV multiplier (e.g. 1.25)")
    p_g.add_argument("--specular-boost", type=float, default=1.0, help="Glossy/specular AOV multiplier")
    p_g.add_argument("--shoulder", type=float, default=1.6, help="Filmic highlight rolloff shoulder")
    p_g.add_argument("--vignette", type=float, default=0.0, help="Radial cinema vignette strength (0..0.5)")
    p_g.add_argument("--grain", type=float, default=0.0, help="Subtle monochrome film grain sigma (e.g. 0.012)")
    p_g.add_argument("--seed", type=int, default=42)
    p_g.add_argument("--aov-plate", default=None, help="Optional 6-panel AOV breakdown QA plate PNG output")
    p_g.add_argument("--json", action="store_true")
    p_g.set_defaults(func=_cmd_grade)

    return parser
