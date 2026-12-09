"""Open-Source 32-Bit Linear Anime Satsuei Grader, Multi-Cut Stitcher & 16:9/4:3 Cover Builder (`o3d.comp.satsuei_post`).

Strictly zero `bpy` imports and zero hardcoded local drive paths.
Serves as the zero-cost open-source finishing counterpart when commercial After Effects is unavailable,
and productizes theatrical multi-cut editorial assembly + CJK-safe 16:9 & 4:3 cover mastering.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _srgb_to_linear(x: np.ndarray) -> np.ndarray:
    return np.where(x <= 0.04045, x / 12.92, np.power(np.maximum(x + 0.055, 0.0) / 1.055, 2.4))


def _linear_to_srgb(x: np.ndarray) -> np.ndarray:
    x = np.maximum(x, 0.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)


def _gauss_blur_rgb(arr: np.ndarray, radius: float) -> np.ndarray:
    try:
        from scipy.ndimage import gaussian_filter

        return np.stack([gaussian_filter(arr[:, :, c], sigma=radius) for c in range(3)], axis=-1)
    except Exception:
        u8 = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
        im = Image.fromarray(u8, mode="RGB").filter(ImageFilter.GaussianBlur(radius=radius))
        return np.asarray(im, dtype=np.float32) / 255.0


def _grade_single_frame_satsuei(
    in_path: Path,
    out_path: Path,
    *,
    mask_rgb_path: Path | None = None,
    depth_mist_path: Path | None = None,
    bloom_threshold: float = 0.72,
    bloom_strength: float = 0.16,
    light_wrap: float = 0.10,
    micro_ca_px: float = 0.6,
    grain_strength: float = 0.012,
    shadow_tint: tuple[float, float, float] = (0.97, 0.99, 1.05),
    highlight_tint: tuple[float, float, float] = (1.04, 1.01, 0.97),
    protect_gain: float = 0.88,
    mist_opacity: float = 0.14,
    fade_mult: float = 1.0,
    seed: int = 42,
) -> tuple[int, int]:
    im = Image.open(in_path).convert("RGB")
    w, h = im.size
    srgb = np.asarray(im, dtype=np.float32) / 255.0
    lin = _srgb_to_linear(srgb)

    m_r = m_g = m_b = None
    if mask_rgb_path is not None and mask_rgb_path.is_file():
        m_im = Image.open(mask_rgb_path).convert("RGB").resize((w, h), Image.Resampling.BILINEAR)
        m_arr = np.asarray(m_im, dtype=np.float32) / 255.0
        m_r, m_g, m_b = m_arr[:, :, 0], m_arr[:, :, 1], m_arr[:, :, 2]

    # 0. Optional G-Matte Highlight Protection (prevents soda cans / bright props from clipping!)
    if m_g is not None:
        prot_lin = lin * float(protect_gain)
        lin = lin * (1.0 - m_g[:, :, None]) + prot_lin * m_g[:, :, None]

    # 1. Dual-radius exponential linear highlight bloom (isolated strictly to B-Matte when MaskRGB supplied!)
    luma = 0.2126 * lin[:, :, 0] + 0.7152 * lin[:, :, 1] + 0.0722 * lin[:, :, 2]
    hi_mask = np.clip((luma - float(bloom_threshold)) / max(1e-4, 1.0 - float(bloom_threshold)), 0.0, 1.0)
    if m_b is not None:
        hi_mask = hi_mask * m_b
    hi_src = lin * hi_mask[:, :, None]
    if float(bloom_strength) > 1e-4:
        b_tight = _gauss_blur_rgb(hi_src, max(2.0, min(w, h) * 0.008))
        b_wide = _gauss_blur_rgb(hi_src, max(6.0, min(w, h) * 0.028))
        lin = lin + float(bloom_strength) * (0.65 * b_tight + 0.35 * b_wide)

    # 2. Backlit Hero Light-Wrap (R-matte isolated when MaskRGB supplied, else Pro-Mist global soft glow)
    if float(light_wrap) > 1e-4:
        if m_r is not None:
            bg_only = lin * (1.0 - m_r[:, :, None])
            soft = _gauss_blur_rgb(bg_only, max(4.0, min(w, h) * 0.018))
            lin = lin + float(light_wrap) * soft * m_r[:, :, None]
        else:
            soft = _gauss_blur_rgb(lin, max(4.0, min(w, h) * 0.018))
            lin = lin + float(light_wrap) * soft * (1.0 - np.clip(lin, 0.0, 1.0)) * 0.45

    # 2b. Optional 16-bit DepthMist horizon-ramped aerial perspective (clamps upper sky cleanly!)
    if depth_mist_path is not None and depth_mist_path.is_file() and float(mist_opacity) > 1e-4:
        dm_raw = np.asarray(Image.open(depth_mist_path).resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32)
        if dm_raw.ndim == 3:
            dm_raw = dm_raw[:, :, 0]
        dm = np.clip(dm_raw / (65535.0 if dm_raw.max() > 255.0 else 255.0), 0.0, 1.0)
        yy_m = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        horizon_ramp = np.clip((yy_m - 0.36) / 0.56, 0.0, 1.0)
        mist_w = np.clip(dm * horizon_ramp * float(mist_opacity), 0.0, 0.65)[:, :, None]
        mist_col = np.array([0.08, 0.13, 0.35], dtype=np.float32)[None, None, :]
        lin = lin + (1.0 - np.clip(lin, 0.0, 1.0)) * mist_col * mist_w

    # 3. Preserve-luminosity shadow/highlight split-toning
    w_sh = np.clip(1.0 - luma * 1.6, 0.0, 1.0)[:, :, None]
    w_hi = np.clip((luma - 0.45) * 1.8, 0.0, 1.0)[:, :, None]
    sh_t = np.array(shadow_tint, dtype=np.float32)[None, None, :]
    hi_t = np.array(highlight_tint, dtype=np.float32)[None, None, :]
    lin = lin * (1.0 + w_sh * (sh_t - 1.0) + w_hi * (hi_t - 1.0))

    # 4. Corner radial micro-chromatic aberration
    if float(micro_ca_px) >= 0.25 and w >= 32 and h >= 32:
        shift = max(1, int(round(float(micro_ca_px))))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        r2 = ((xx / max(1, w - 1) - 0.5) * 2.0) ** 2 + ((yy / max(1, h - 1) - 0.5) * 2.0) ** 2
        edge_w = np.clip((r2 - 0.45) * 0.85, 0.0, 1.0)
        r_sh = np.roll(lin[:, :, 0], shift, axis=1)
        b_sh = np.roll(lin[:, :, 2], -shift, axis=1)
        lin[:, :, 0] = lin[:, :, 0] * (1.0 - edge_w) + r_sh * edge_w
        lin[:, :, 2] = lin[:, :, 2] * (1.0 - edge_w) + b_sh * edge_w

    if float(fade_mult) < 0.999:
        lin = lin * max(0.0, float(fade_mult))

    out_srgb = np.clip(_linear_to_srgb(lin), 0.0, 1.0)
    if float(grain_strength) > 1e-5:
        rng = np.random.default_rng(int(seed))
        noise = rng.normal(0.0, float(grain_strength), size=(h, w, 1)).astype(np.float32)
        out_srgb = np.clip(out_srgb + noise, 0.0, 1.0)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.round(out_srgb * 255.0).astype(np.uint8), mode="RGB").save(out_path)
    return w, h


def grade_satsuei_linear(
    input_path: str | Path,
    out_path: str | Path,
    *,
    mask_rgb_path: str | Path | None = None,
    depth_mist_path: str | Path | None = None,
    pattern: str = "*.png",
    bloom_threshold: float = 0.72,
    bloom_strength: float = 0.16,
    light_wrap: float = 0.10,
    micro_ca_px: float = 0.6,
    grain_strength: float = 0.012,
    fade_out_frames: int = 0,
    seed: int = 42,
) -> dict[str, Any]:
    """Run open-source 32-bit linear anime Satsuei optical finishing (supports optional MaskRGB + DepthMist)."""
    src = Path(input_path).expanduser().resolve()
    dst = Path(out_path).expanduser().resolve()
    m_src = Path(mask_rgb_path).expanduser().resolve() if mask_rgb_path else None
    d_src = Path(depth_mist_path).expanduser().resolve() if depth_mist_path else None

    if src.is_file():
        w, h = _grade_single_frame_satsuei(
            src,
            dst,
            mask_rgb_path=m_src if (m_src and m_src.is_file()) else None,
            depth_mist_path=d_src if (d_src and d_src.is_file()) else None,
            bloom_threshold=bloom_threshold,
            bloom_strength=bloom_strength,
            light_wrap=light_wrap,
            micro_ca_px=micro_ca_px,
            grain_strength=grain_strength,
            seed=seed,
        )
        return {
            "ok": True,
            "backend": "numpy_linear_satsuei",
            "multipass": bool(m_src and m_src.is_file()),
            "frames": 1,
            "width": w,
            "height": h,
            "out_path": str(dst),
        }

    if src.is_dir():
        files = sorted(src.glob(pattern))
        if not files:
            raise FileNotFoundError(f"No frames matching {pattern!r} in {src}")
        m_files = sorted(m_src.glob("mask_*.png")) if (m_src and m_src.is_dir()) else []
        d_files = sorted(d_src.glob("mist_*.png")) if (d_src and d_src.is_dir()) else []
        dst.mkdir(parents=True, exist_ok=True)
        w = h = 0
        n_tot = len(files)
        for idx, fp in enumerate(files):
            mf = m_files[idx] if idx < len(m_files) else (m_src if (m_src and m_src.is_file()) else None)
            df = d_files[idx] if idx < len(d_files) else (d_src if (d_src and d_src.is_file()) else None)
            fm = 1.0
            if int(fade_out_frames) > 0 and idx >= n_tot - int(fade_out_frames):
                fm = max(0.0, (n_tot - 1 - idx) / float(max(1, int(fade_out_frames))))
            w, h = _grade_single_frame_satsuei(
                fp,
                dst / fp.name,
                mask_rgb_path=mf,
                depth_mist_path=df,
                bloom_threshold=bloom_threshold,
                bloom_strength=bloom_strength,
                light_wrap=light_wrap,
                micro_ca_px=micro_ca_px,
                grain_strength=grain_strength,
                fade_mult=fm,
                seed=seed + idx,
            )
        return {
            "ok": True,
            "backend": "numpy_linear_satsuei",
            "multipass": bool(m_files or (m_src and m_src.is_file())),
            "frames": n_tot,
            "width": w,
            "height": h,
            "out_dir": str(dst),
        }

    raise FileNotFoundError(f"Input path not found: {src}")


def assemble_multi_cut_timeline(
    cuts: list[dict[str, Any]],
    out_video: str | Path,
    *,
    fps: int = 24,
    audio_path: str | Path | None = None,
    crf: int = 14,
) -> dict[str, Any]:
    """Assemble multi-cut clips (`[{path, duration_s, transition='cut'|'fade'|'smoothup', trans_frames=0}]`) into BT.709 H.264."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg executable not found on PATH.")
    if not cuts:
        raise ValueError("cuts must be a non-empty list of clip descriptors.")

    dst = Path(out_video).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd: list[str] = [ffmpeg, "-y"]
    for c in cuts:
        cp = Path(str(c["path"])).expanduser().resolve()
        if not cp.is_file():
            raise FileNotFoundError(f"Cut clip not found: {cp}")
        cmd.extend(["-i", str(cp)])

    has_audio = audio_path is not None and Path(audio_path).expanduser().is_file()
    if has_audio:
        cmd.extend(["-i", str(Path(audio_path).expanduser().resolve())])

    if len(cuts) == 1:
        filter_complex = "[0:v]setpts=PTS-STARTPTS[vout]"
    else:
        chains: list[str] = []
        for idx in range(len(cuts)):
            chains.append(f"[{idx}:v]fps={int(fps)},setpts=PTS-STARTPTS[v{idx}]")
        cur_label = "v0"
        cur_dur = float(cuts[0].get("duration_s") or 2.0)
        for idx in range(1, len(cuts)):
            tr_type = str(cuts[idx - 1].get("transition") or "cut").strip().lower()
            tr_f = int(cuts[idx - 1].get("trans_frames") or 0)
            nxt_dur = float(cuts[idx].get("duration_s") or 2.0)
            out_lbl = f"m{idx}"
            if tr_type != "cut" and tr_f > 0:
                tdur = tr_f / float(fps)
                offset = max(0.0, cur_dur - tdur)
                chains.append(f"[{cur_label}][v{idx}]xfade=transition={tr_type}:duration={tdur:.4f}:offset={offset:.4f}[{out_lbl}]")
                cur_dur = offset + nxt_dur
            else:
                chains.append(f"[{cur_label}][v{idx}]concat=n=2:v=1:a=0[{out_lbl}]")
                cur_dur = cur_dur + nxt_dur
            cur_label = out_lbl
        chains.append(f"[{cur_label}]format=yuv420p[vout]")
        filter_complex = ";".join(chains)

    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", "[vout]",
    ])
    if has_audio:
        cmd.extend(["-map", f"{len(cuts)}:a:0", "-c:a", "aac", "-b:a", "256k", "-shortest"])
    else:
        cmd.append("-an")

    cmd.extend([
        "-c:v", "libx264",
        "-crf", str(int(crf)),
        "-preset", "medium",
        "-pix_fmt", "yuv420p",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-movflags", "+faststart",
        str(dst),
    ])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg multi-cut assembly failed (rc={proc.returncode}): {proc.stderr[-800:]}")
    return {
        "ok": True,
        "out_video": str(dst),
        "cut_count": len(cuts),
        "has_audio": has_audio,
        "fps": int(fps),
        "size_bytes": dst.stat().st_size,
    }


def _find_portable_cjk_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Resolve an OS-portable CJK-capable sans/serif font without hardcoding any drive letter."""
    candidates: list[Path] = []
    win_dir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if win_dir:
        fdir = Path(win_dir) / "Fonts"
        for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "SourceHanSansCN-Bold.otf", "NotoSansCJK-Bold.ttc"):
            candidates.append(fdir / name)
    for unix_dir in (Path("/usr/share/fonts"), Path("/System/Library/Fonts"), Path.home() / ".local" / "share" / "fonts"):
        if unix_dir.is_dir():
            for pat in ("*NotoSansCJK*", "*SourceHan*", "*PingFang*", "*DejaVuSans-Bold*"):
                candidates.extend(sorted(unix_dir.rglob(pat))[:2])
    for cand in candidates:
        if cand.is_file():
            try:
                return ImageFont.truetype(str(cand), int(size))
            except Exception:
                continue
    return ImageFont.load_default()


def _fit_cover_crop(im: Image.Image, target_w: int, target_h: int) -> Image.Image:
    sw, sh = im.size
    scale = max(target_w / float(sw), target_h / float(sh))
    nw, nh = int(round(sw * scale)), int(round(sh * scale))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = max(0, (nw - target_w) // 2)
    y0 = max(0, (nh - target_h) // 2)
    return resized.crop((x0, y0, x0 + target_w, y0 + target_h))


def generate_video_covers(
    keyframe_path: str | Path,
    out_dir: str | Path,
    *,
    title: str,
    subtitle: str = "",
    badge: str = "",
    aspects: tuple[str, ...] = ("16:9", "4:3"),
    include_clean: bool = True,
) -> dict[str, Any]:
    """Generate zero-AI-drift 16:9 (1920x1080) and/or 4:3 (1440x1080) theatrical video covers."""
    src = Path(keyframe_path).expanduser().resolve()
    dst = Path(out_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)
    base_im = Image.open(src).convert("RGBA")

    aspect_dims = {"16:9": (1920, 1080, "16x9"), "4:3": (1440, 1080, "4x3")}
    outputs: list[str] = []

    for asp in aspects:
        if asp not in aspect_dims:
            continue
        tw, th, tag = aspect_dims[asp]
        canvas = _fit_cover_crop(base_im, tw, th)
        if include_clean:
            clean_p = dst / f"cover_{tag}_clean_{tw}x{th}.png"
            canvas.convert("RGB").save(clean_p)
            outputs.append(str(clean_p))

        # Subtle bottom gradient scrim for legible theatrical typography
        scrim = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        for y in range(int(th * 0.58), th):
            frac = max(0.0, (y - th * 0.58) / max(1.0, th * 0.42))
            alpha = int(round(165 * (frac ** 1.4)))
            sd.line([(0, y), (tw, y)], fill=(8, 12, 32, alpha))
        poster = Image.alpha_composite(canvas, scrim)

        title_font = _find_portable_cjk_font(int(th * 0.088))
        sub_font = _find_portable_cjk_font(int(th * 0.032))
        badge_font = _find_portable_cjk_font(int(th * 0.026))
        pad_x = int(tw * 0.055)
        y_title = int(th * 0.74)

        # Glow + drop shadow + crisp title
        sh = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((pad_x, y_title + 6), title, font=title_font, fill=(6, 10, 28, 220))
        poster = Image.alpha_composite(poster, sh.filter(ImageFilter.GaussianBlur(radius=10)))
        dr = ImageDraw.Draw(poster)
        dr.text((pad_x, y_title), title, font=title_font, fill=(255, 255, 255, 255))

        if subtitle:
            dr.text((pad_x + 4, y_title + int(th * 0.115)), subtitle, font=sub_font, fill=(215, 232, 255, 235))

        if badge:
            bx, by = pad_x, int(th * 0.06)
            bbox = dr.textbbox((0, 0), badge, font=badge_font)
            bw = (bbox[2] - bbox[0]) + 36
            bh = (bbox[3] - bbox[1]) + 18
            pill = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            pdr = ImageDraw.Draw(pill)
            pdr.rounded_rectangle([bx, by, bx + bw, by + bh], radius=bh // 2, fill=(18, 28, 62, 165), outline=(180, 218, 255, 190), width=2)
            poster = Image.alpha_composite(poster, pill)
            ImageDraw.Draw(poster).text((bx + 18, by + 7), badge, font=badge_font, fill=(240, 248, 255, 255))

        poster_p = dst / f"cover_{tag}_poster_{tw}x{th}.png"
        poster.convert("RGB").save(poster_p)
        outputs.append(str(poster_p))

    return {"ok": True, "out_dir": str(dst), "covers": outputs, "count": len(outputs)}
