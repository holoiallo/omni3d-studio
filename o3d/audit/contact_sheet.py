"""Labeled 3x3 9-grid contact sheet and luminance/RGB histogram panel generator for `o3d audit`."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from o3d.audit.checks import analyze_agx_highlight_clipping, compute_image_metrics, detect_magenta_ff00ff, load_image_rgb

# Fixed 3x3 9-grid layout in row-major order.
CONTACT_SHEET_LAYOUT: tuple[tuple[str, str], ...] = (
    ("top_ortho", "1. TOP ORTHO"),
    ("front_ortho", "2. FRONT ORTHO"),
    ("right_ortho", "3. RIGHT ORTHO"),
    ("beauty", "4. MAIN CAM BEAUTY"),
    ("clay", "5. CLAY / GEOMETRY"),
    ("normal", "6. WORLD NORMAL"),
    ("depth", "7. DEPTH / MIST"),
    ("lighting", "8. LIGHTING / SPEC"),
    ("histogram", "9. LUMA / RGB HISTOGRAM"),
)


def _load_font(size: int = 16) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in ("DejaVuSansMono.ttf", "DejaVuSans.ttf", "arial.ttf", "consola.ttf"):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_tile(img: Image.Image, tile_size: tuple[int, int]) -> Image.Image:
    tw, th = int(tile_size[0]), int(tile_size[1])
    canvas = Image.new("RGB", (tw, th), (18, 20, 24))
    rgb = img.convert("RGB")
    iw, ih = rgb.size
    if iw <= 0 or ih <= 0:
        return canvas
    scale = min(tw / iw, th / ih)
    nw = max(1, int(round(iw * scale)))
    nh = max(1, int(round(ih * scale)))
    resized = rgb.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas.paste(resized, ((tw - nw) // 2, (th - nh) // 2))
    return canvas


def _placeholder_tile(label: str, tile_size: tuple[int, int]) -> Image.Image:
    tw, th = int(tile_size[0]), int(tile_size[1])
    canvas = Image.new("RGB", (tw, th), (22, 24, 30))
    draw = ImageDraw.Draw(canvas)
    draw.line([(0, 0), (tw - 1, th - 1)], fill=(45, 50, 62), width=2)
    draw.line([(tw - 1, 0), (0, th - 1)], fill=(45, 50, 62), width=2)
    font = _load_font(16)
    msg = f"NO IMAGE: {label}"
    draw.text((24, th // 2 - 10), msg, fill=(165, 174, 192), font=font)
    return canvas


def render_histogram_panel(
    beauty_source: str | Path | Image.Image | np.ndarray | None,
    *,
    size: tuple[int, int] = (640, 360),
    optical_metrics: dict[str, Any] | None = None,
) -> Image.Image:
    """Render an RGB + Rec.709 Luminance histogram diagnostic tile with AgX clip zone readout."""
    w, h = int(size[0]), int(size[1])
    img = Image.new("RGB", (w, h), (14, 16, 22))
    draw = ImageDraw.Draw(img)
    font_sm = _load_font(13)
    font_xs = _load_font(11)

    pad_l, pad_r, pad_t, pad_b = 34, 20, 48, 36
    plot_w = max(64, w - pad_l - pad_r)
    plot_h = max(48, h - pad_t - pad_b)

    # Grid lines at 0%, 25%, 50%, 75%, 100%
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = pad_l + int(round(frac * plot_w))
        draw.line([(x, pad_t), (x, pad_t + plot_h)], fill=(36, 42, 54), width=1)
        draw.text((x - 10, pad_t + plot_h + 6), f"{int(frac * 100)}%", fill=(130, 140, 160), font=font_xs)
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = pad_t + int(round((1.0 - frac) * plot_h))
        draw.line([(pad_l, y), (pad_l + plot_w, y)], fill=(30, 35, 45), width=1)

    # Highlight clipping danger zone (>= 98.5%)
    clip_x0 = pad_l + int(round(0.985 * plot_w))
    draw.rectangle([(clip_x0, pad_t), (pad_l + plot_w, pad_t + plot_h)], fill=(58, 22, 26))

    if beauty_source is None:
        draw.text((pad_l + 16, pad_t + plot_h // 2 - 8), "NO BEAUTY PASS FOR HISTOGRAM", fill=(180, 185, 200), font=font_sm)
        return img

    rgb = np.clip(load_image_rgb(beauty_source), 0.0, 1.0)
    luma = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]

    bins = 128
    hist_r, _ = np.histogram(rgb[:, :, 0], bins=bins, range=(0.0, 1.0))
    hist_g, _ = np.histogram(rgb[:, :, 1], bins=bins, range=(0.0, 1.0))
    hist_b, _ = np.histogram(rgb[:, :, 2], bins=bins, range=(0.0, 1.0))
    hist_y, _ = np.histogram(luma, bins=bins, range=(0.0, 1.0))

    # Log-compressed scaling prevents dark backgrounds from squashing midtone detail.
    def _scale_curve(counts: np.ndarray) -> np.ndarray:
        logged = np.log1p(counts.astype(np.float64))
        mx = float(np.max(logged)) if logged.size else 1.0
        return logged / mx if mx > 0 else logged

    curves = [
        (_scale_curve(hist_r), (235, 78, 78), 1),
        (_scale_curve(hist_g), (78, 215, 118), 1),
        (_scale_curve(hist_b), (82, 152, 245), 1),
        (_scale_curve(hist_y), (242, 245, 250), 2),
    ]

    for norm_vals, color, width in curves:
        pts: list[tuple[int, int]] = []
        for idx, val in enumerate(norm_vals):
            x = pad_l + int(round((idx / (bins - 1)) * plot_w))
            y = pad_t + plot_h - int(round(float(val) * (plot_h - 4)))
            pts.append((x, y))
        if len(pts) >= 2:
            draw.line(pts, fill=color, width=width)

    # Border around plot
    draw.rectangle([(pad_l, pad_t), (pad_l + plot_w, pad_t + plot_h)], outline=(72, 82, 102), width=1)

    clip_info = analyze_agx_highlight_clipping(rgb)
    mag_info = detect_magenta_ff00ff(rgb)
    metrics = compute_image_metrics(rgb)
    if optical_metrics and "agx_highlight_clipping_pct" in optical_metrics:
        clip_pct = float(optical_metrics["agx_highlight_clipping_pct"])
    else:
        clip_pct = float(clip_info["agx_highlight_clipping_pct"])

    clip_color = (245, 86, 86) if clip_pct >= 1.5 else (106, 224, 146)
    mag_count = int(
        (optical_metrics or {}).get("optical_magenta_pixels", mag_info["magenta_pixels"])
    )
    mag_color = (255, 80, 220) if mag_count > 0 else (170, 182, 200)

    draw.text(
        (pad_l, 26),
        f"Y_mean={metrics['luma_mean']:.3f}  Sat={metrics['sat_mean']:.3f}  Blk={metrics['true_black_pct']:.1f}%",
        fill=(210, 218, 232),
        font=font_xs,
    )
    draw.text(
        (w - 235, 26),
        f"CLIP={clip_pct:.2f}%",
        fill=clip_color,
        font=font_xs,
    )
    draw.text(
        (w - 130, 26),
        f"FF00FF={mag_count}",
        fill=mag_color,
        font=font_xs,
    )
    return img


def build_contact_sheet(
    panels: dict[str, str | Path | Image.Image | np.ndarray | None],
    out_path: str | Path,
    *,
    tile_size: tuple[int, int] = (640, 360),
    title: str = "OMNI3D STUDIO AUDIT 9-GRID",
    audit_report: dict[str, Any] | None = None,
) -> Path:
    """Assemble and stamp the labeled 3x3 9-grid `contact_sheet.png`."""
    tw, th = int(tile_size[0]), int(tile_size[1])
    gap = 6
    header_h = 44
    sheet_w = tw * 3 + gap * 4
    sheet_h = header_h + th * 3 + gap * 4

    sheet = Image.new("RGB", (sheet_w, sheet_h), (10, 12, 16))
    draw = ImageDraw.Draw(sheet)
    font_hdr = _load_font(18)
    font_badge = _load_font(14)

    # Header bar
    draw.rectangle([(0, 0), (sheet_w, header_h)], fill=(18, 22, 30))
    draw.text((16, 12), title, fill=(236, 240, 248), font=font_hdr)

    if audit_report is not None:
        passed = bool(audit_report.get("passed", False))
        badge_text = "AUDIT PASSED" if passed else f"AUDIT FAILED ({audit_report.get('hard_failure_count', 1)})"
        badge_bg = (30, 128, 72) if passed else (178, 42, 52)
        bx0 = sheet_w - 220
        draw.rectangle([(bx0, 8), (sheet_w - 14, header_h - 8)], fill=badge_bg)
        draw.text((bx0 + 14, 13), badge_text, fill=(255, 255, 255), font=font_badge)

    beauty_src = panels.get("beauty")
    if isinstance(beauty_src, (str, Path)) and not Path(beauty_src).is_file():
        beauty_src = None

    for idx, (key, label) in enumerate(CONTACT_SHEET_LAYOUT):
        row = idx // 3
        col = idx % 3
        x0 = gap + col * (tw + gap)
        y0 = header_h + gap + row * (th + gap)

        if key == "histogram":
            tile = render_histogram_panel(
                beauty_src,
                size=(tw, th),
                optical_metrics=(audit_report or {}).get("optical"),
            )
        else:
            src = panels.get(key)
            tile_img: Image.Image | None = None
            if isinstance(src, Image.Image):
                tile_img = _fit_tile(src, (tw, th))
            elif isinstance(src, np.ndarray):
                rgb = np.clip(load_image_rgb(src) * 255.0, 0, 255).astype(np.uint8)
                tile_img = _fit_tile(Image.fromarray(rgb, mode="RGB"), (tw, th))
            elif isinstance(src, (str, Path)) and str(src).strip():
                p = Path(src).expanduser()
                if p.is_file():
                    rgb = np.clip(load_image_rgb(p) * 255.0, 0, 255).astype(np.uint8)
                    tile_img = _fit_tile(Image.fromarray(rgb, mode="RGB"), (tw, th))
            tile = tile_img if tile_img is not None else _placeholder_tile(label, (tw, th))

        sheet.paste(tile, (x0, y0))

        # Stamp cell label pill in top-left corner
        pill_w = min(tw - 12, max(165, len(label) * 9 + 20))
        pill_h = 24
        draw.rectangle([(x0 + 6, y0 + 6), (x0 + 6 + pill_w, y0 + 6 + pill_h)], fill=(10, 12, 18))
        draw.rectangle([(x0 + 6, y0 + 6), (x0 + 6 + pill_w, y0 + 6 + pill_h)], outline=(70, 80, 100), width=1)
        draw.text((x0 + 13, y0 + 10), label, fill=(235, 240, 248), font=font_badge)

        # Subtle cell frame
        draw.rectangle([(x0, y0), (x0 + tw - 1, y0 + th - 1)], outline=(44, 50, 64), width=1)

    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.stem}.{os.getpid()}.tmp.png")
    sheet.save(tmp, format="PNG")
    os.replace(tmp, target)
    return target


def build_reference_comparison_sheet(
    ref_image: str | Path | Image.Image | np.ndarray,
    render_image: str | Path | Image.Image | np.ndarray,
    out_path: str | Path,
    *,
    label: str = "2D STYLE FRAME ANCHOR  vs  3D KEYFRAME RENDER",
    tile_size: tuple[int, int] = (960, 540),
) -> dict[str, Any]:
    """Assemble a side-by-side 2D Style Frame vs 3D Render sheet with quantitative tonal deltas.

    Designed for the Gate-V Reference-Critic loop: feed the resulting PNG directly into
    read-only `o3d-supervisor` so the VLM inspects framing, lighting contrast ratio,
    material roughness, VFX scale/visibility, and atmospheric depth to emit Delta JSON fixes.
    """
    tw, th = int(tile_size[0]), int(tile_size[1])
    gap = 10
    header_h = 46
    footer_h = 64
    canvas_w = tw * 2 + gap * 3
    canvas_h = header_h + th + footer_h + gap * 2

    ref_rgb = np.clip(load_image_rgb(ref_image), 0.0, 1.0)
    ren_rgb = np.clip(load_image_rgb(render_image), 0.0, 1.0)
    ref_m = compute_image_metrics(ref_rgb)
    ren_m = compute_image_metrics(ren_rgb)

    deltas = {
        "luma_mean": round(ren_m["luma_mean"] - ref_m["luma_mean"], 4),
        "contrast_p95_p05": round(ren_m["contrast_p95_p05"] - ref_m["contrast_p95_p05"], 4),
        "sat_mean": round(ren_m["sat_mean"] - ref_m["sat_mean"], 4),
        "true_black_pct": round(ren_m["true_black_pct"] - ref_m["true_black_pct"], 3),
    }

    sheet = Image.new("RGB", (canvas_w, canvas_h), (12, 14, 18))
    draw = ImageDraw.Draw(sheet)
    font_hdr = _load_font(18)
    font_badge = _load_font(14)
    font_sm = _load_font(13)

    draw.rectangle([(0, 0), (canvas_w, header_h)], fill=(20, 24, 34))
    draw.text((16, 13), label, fill=(238, 242, 250), font=font_hdr)

    ref_tile = _fit_tile(Image.fromarray((ref_rgb * 255.0).astype(np.uint8), mode="RGB"), (tw, th))
    ren_tile = _fit_tile(Image.fromarray((ren_rgb * 255.0).astype(np.uint8), mode="RGB"), (tw, th))

    x_left = gap
    x_right = gap * 2 + tw
    y_img = header_h + gap
    sheet.paste(ref_tile, (x_left, y_img))
    sheet.paste(ren_tile, (x_right, y_img))

    for x0, tag, accent in (
        (x_left, "LEFT: 2D STYLE FRAME (GROUND TRUTH)", (40, 118, 196)),
        (x_right, "RIGHT: 3D RENDER (CANDIDATE)", (196, 126, 40)),
    ):
        draw.rectangle([(x0 + 8, y_img + 8), (x0 + 340, y_img + 34)], fill=(12, 15, 22), outline=accent, width=2)
        draw.text((x0 + 16, y_img + 13), tag, fill=(242, 246, 252), font=font_badge)
        draw.rectangle([(x0, y_img), (x0 + tw - 1, y_img + th - 1)], outline=(52, 60, 76), width=1)

    y_foot = y_img + th + gap
    draw.rectangle([(gap, y_foot), (canvas_w - gap, canvas_h - 6)], fill=(18, 22, 30), outline=(46, 54, 68), width=1)
    line1 = (
        f"REF: Y={ref_m['luma_mean']:.3f}  Ctr={ref_m['contrast_p95_p05']:.3f}  "
        f"Sat={ref_m['sat_mean']:.3f}  Blk={ref_m['true_black_pct']:.1f}%    |    "
        f"3D: Y={ren_m['luma_mean']:.3f}  Ctr={ren_m['contrast_p95_p05']:.3f}  "
        f"Sat={ren_m['sat_mean']:.3f}  Blk={ren_m['true_black_pct']:.1f}%"
    )
    line2 = (
        f"DELTAS (3D - REF):  dY={deltas['luma_mean']:+.3f}   "
        f"dContrast={deltas['contrast_p95_p05']:+.3f}   "
        f"dSat={deltas['sat_mean']:+.3f}   "
        f"dTrueBlack={deltas['true_black_pct']:+.1f}%"
    )
    draw.text((gap + 14, y_foot + 10), line1, fill=(210, 218, 232), font=font_sm)
    draw.text((gap + 14, y_foot + 34), line2, fill=(248, 206, 118), font=font_sm)

    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.stem}.{os.getpid()}.tmp.png")
    sheet.save(tmp, format="PNG")
    os.replace(tmp, target)

    return {
        "ok": True,
        "out_path": str(target),
        "ref_metrics": ref_m,
        "render_metrics": ren_m,
        "deltas": deltas,
    }
