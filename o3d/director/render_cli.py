"""Render orchestrator (`o3d render`) for local Blender EXR/PNG, HybridRenderCoordinator, and FFmpeg MP4 mux."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

from o3d.cloud_shard import build_shard_bundle, plan_vdb_hybrid_shards, scan_external_caches
from o3d.compute_router import HybridRenderCoordinator, discover_remote_nodes
from o3d.config import get_config
from o3d.core.blender_runner import BlenderJobError, run_blender_job
from o3d.review import check_full_render_allowed


def parse_frame_spec(frames_str: str) -> list[int]:
    """Parse frame specs like `'1-24'`, `'1,5,10'`, `'1-20:2'`, or `'42'` into a sorted unique list."""
    raw = str(frames_str or "1-24").strip()
    frames: list[int] = []
    for token in raw.split(","):
        tok = token.strip()
        if not tok:
            continue
        step = 1
        if ":" in tok:
            tok, step_s = tok.split(":", 1)
            step = max(1, int(step_s.strip()))
        if "-" in tok:
            start_s, end_s = tok.split("-", 1)
            start = int(start_s.strip())
            end = int(end_s.strip())
            if end < start:
                raise ValueError(f"Invalid frame range {token!r}: end < start")
            frames.extend(range(start, end + 1, step))
        else:
            frames.append(int(tok))
    unique = sorted(set(frames))
    if not unique:
        raise ValueError(f"Frame specification {frames_str!r} produced zero frames")
    return unique


def parse_resolution_str(res_str: str) -> tuple[int, int]:
    parts = str(res_str or "1920x1080").lower().replace("*", "x").split("x")
    if len(parts) != 2:
        raise ValueError(f"Invalid resolution {res_str!r}; expected WxH such as 1920x1080")
    w, h = int(parts[0].strip()), int(parts[1].strip())
    if w < 16 or h < 16:
        raise ValueError(f"Resolution too small: {w}x{h}")
    return w, h


def find_ffmpeg() -> str | None:
    """Locate ffmpeg executable on PATH or under O3D bin/tools directories."""
    cfg = get_config(probe_blender=False)
    exts = (".exe", ".cmd", "") if sys.platform == "win32" else ("",)
    for ext in exts:
        for cand in (cfg.bin_dir / f"ffmpeg{ext}", cfg.tools_dir / "ffmpeg" / f"ffmpeg{ext}"):
            if cand.is_file():
                return str(cand)
    return shutil.which("ffmpeg")


def encode_frames_to_mp4(
    frames: list[Path],
    out_mp4: str | Path,
    *,
    fps: int = 24,
    audio_path: str | Path | None = None,
    crf: int = 18,
    scale: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Encode an ordered list of PNG/JPG frame paths into an H.264 `yuv420p` MP4 with optional audio mux."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return {"ok": False, "error": "ffmpeg not found on PATH", "mp4_path": None}

    valid_frames = [Path(p).expanduser().resolve() for p in frames if Path(p).is_file()]
    if not valid_frames:
        return {"ok": False, "error": "No rendered image frames found for MP4 encoding", "mp4_path": None}

    target = Path(out_mp4).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    concat_file = target.parent / f".{target.stem}_ffconcat_{os.getpid()}.txt"

    frame_dur = 1.0 / max(1, int(fps))
    lines = ["ffconcat version 1.0"]
    for fp in valid_frames:
        escaped = str(fp).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
        lines.append(f"duration {frame_dur:.8f}")
    # Repeat last frame path per ffmpeg concat demuxer requirement so final frame holds full duration.
    last_escaped = str(valid_frames[-1]).replace("\\", "/").replace("'", "'\\''")
    lines.append(f"file '{last_escaped}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd: list[str] = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
    ]

    resolved_audio: Path | None = None
    if audio_path:
        resolved_audio = Path(audio_path).expanduser().resolve()
        if not resolved_audio.is_file():
            concat_file.unlink(missing_ok=True)
            raise FileNotFoundError(f"Audio file not found: {resolved_audio}")
        cmd.extend(["-i", str(resolved_audio)])

    vf_parts: list[str] = []
    if scale:
        vf_parts.append(f"scale={int(scale[0])}:{int(scale[1])}:force_original_aspect_ratio=decrease")
        vf_parts.append(f"pad={int(scale[0])}:{int(scale[1])}:(ow-iw)/2:(oh-ih)/2")
    else:
        # Ensure even dimensions required by yuv420p.
        vf_parts.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

    cmd.extend(
        [
            "-vf",
            ",".join(vf_parts),
            "-r",
            str(int(fps)),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            str(int(crf)),
            "-movflags",
            "+faststart",
        ]
    )
    if resolved_audio is not None:
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(target))

    kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "timeout": 300}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.run(cmd, **kwargs)
    finally:
        concat_file.unlink(missing_ok=True)

    if proc.returncode != 0 or not target.is_file():
        return {
            "ok": False,
            "error": (proc.stderr or proc.stdout or f"ffmpeg exited {proc.returncode}")[-600:],
            "mp4_path": None,
        }

    return {
        "ok": True,
        "mp4_path": str(target),
        "frame_count": len(valid_frames),
        "fps": int(fps),
        "audio_muxed": resolved_audio is not None,
        "bytes": target.stat().st_size,
    }


def render_scene(
    scene_path: str | Path,
    *,
    mode: str = "auto",
    engine: str = "cycles",
    frames_spec: str = "1-24",
    res: str = "1920x1080",
    samples: int = 64,
    fps: int = 24,
    output_format: str = "PNG",
    exr_codec: str = "ZIP",
    audio_path: str | Path | None = None,
    auto_audio: bool = False,
    out_dir: str | Path | None = None,
    blender_exe: str | Path | None = None,
    timeout: float = 1800.0,
    encode_mp4: bool = True,
) -> dict[str, Any]:
    """Render frames locally via `bridges/blender/render_exr_comp.py` or hybrid/cloud via `HybridRenderCoordinator`.

    IPC Contract with `bridges/blender/render_exr_comp.py` (`op="render_exr_comp"`):
      Input `job["scene_path"]`: absolute path to `.blend`
      Input `job["params"]`:
        - `engine`: `"cycles"` | `"eevee"`
        - `frames`: sorted list[int]
        - `frame_start`, `frame_end`: int
        - `resolution`: `[width, height]`
        - `samples`: int
        - `fps`: int
        - `output_format`: `"PNG"` | `"OPEN_EXR_MULTILAYER"`
        - `exr_codec`: `"ZIP"` | `"DWAA"` | `"PIZ"`
        - `write_beauty_png`: bool (always emit display-referred AgX PNGs for MP4 & audit)
        - `frames_dir`: absolute path for PNG frames (`frame_000001.png`, ...)
        - `exr_dir`: absolute path for OpenEXR multilayer frames (when requested)
      Expected `result.json`:
        - `ok`: bool
        - `artifacts.frames_dir`, `artifacts.exr_dir`, `artifacts.frames` (list of PNG paths)
        - `metrics`: `rendered_frames`, `engine_used`, `device_used`, `elapsed_s`
    """
    src_blend = Path(scene_path).expanduser().resolve()
    if not src_blend.is_file():
        raise FileNotFoundError(f"Scene .blend file not found: {src_blend}")

    norm_mode = (mode or "auto").strip().lower()
    if norm_mode not in {"auto", "local", "hybrid", "cloud"}:
        raise ValueError(f"Unsupported render mode {mode!r}; expected auto|local|hybrid|cloud")
    norm_engine = (engine or "cycles").strip().lower()
    if norm_engine not in {"cycles", "eevee"}:
        raise ValueError(f"Unsupported engine {engine!r}; expected cycles|eevee")

    frames = parse_frame_spec(frames_spec)
    width, height = parse_resolution_str(res)
    norm_fmt = (output_format or "PNG").strip().upper()

    cfg = get_config(probe_blender=False)
    resolved_out = Path(out_dir).expanduser().resolve() if out_dir else (src_blend.parent / "render_out")
    frames_dir = resolved_out / "frames"
    exr_dir = resolved_out / "exr"
    frames_dir.mkdir(parents=True, exist_ok=True)

    remote = discover_remote_nodes()
    has_colab = int((remote.get("colab") or {}).get("count", 0)) > 0
    use_coordinator = (
        norm_mode in {"hybrid", "cloud"}
        or (norm_mode == "auto" and norm_engine == "cycles" and len(frames) > 60 and has_colab)
    )

    rendered_pngs: list[Path] = []
    render_metrics: dict[str, Any] = {}
    backend_used = "local_bridge"

    if use_coordinator:
        backend_used = "hybrid_coordinator"
        coord_mode = {"cloud": "cloud-only", "hybrid": "on", "auto": "auto", "local": "local-only"}[norm_mode]
        coord = HybridRenderCoordinator(
            out_dir=resolved_out,
            frames=frames,
            blend_path=src_blend,
            mode=coord_mode,
            output_format=norm_fmt,
            exr_codec=exr_codec,
            samples=int(samples),
            res=f"{width}x{height}",
            fps=int(fps),
        )
        render_metrics = coord.execute()
        rendered_pngs = sorted(frames_dir.glob("*.png"))
    else:
        render_bridge = cfg.repo_root / "bridges" / "blender" / "render_exr_comp.py"
        params: dict[str, Any] = {
            "engine": norm_engine,
            "frames": frames,
            "frame_start": frames[0],
            "frame_end": frames[-1],
            "resolution": [width, height],
            "samples": int(samples),
            "fps": int(fps),
            "output_format": norm_fmt,
            "exr_codec": str(exr_codec).upper(),
            "write_beauty_png": True,
            "frames_dir": str(frames_dir),
            "exr_dir": str(exr_dir),
            "color_management": {"view_transform": "AgX", "look": "AgX - Medium High Contrast"},
        }
        job_res = run_blender_job(
            render_bridge,
            "render_exr_comp",
            params=params,
            scene_path=src_blend,
            output_dir=resolved_out / "render_job",
            blender_exe=blender_exe,
            timeout=timeout,
            label=f"blender:render_{norm_engine}",
        )
        render_metrics = job_res.get("metrics") or {}
        art = job_res.get("artifacts") or {}
        if isinstance(art.get("frames"), list) and art["frames"]:
            rendered_pngs = [Path(p) for p in art["frames"] if str(p).lower().endswith(".png") and Path(p).is_file()]
        if not rendered_pngs:
            rendered_pngs = sorted(frames_dir.glob("*.png"))

    resolved_audio_path = audio_path
    audio_mix_receipt: dict[str, Any] | None = None
    if encode_mp4 and rendered_pngs and resolved_audio_path is None and auto_audio:
        from o3d.audio.sfx_library import plan_audio_cues
        from o3d.audio.spatial_foley import render_cue_sheet

        cue_cand = src_blend.parent / "audio_cue_sheet.json"
        spec_cand = src_blend.parent / "spec.json"
        dur_s = max(0.8, len(rendered_pngs) / max(1, int(fps)))
        if cue_cand.is_file():
            sheet_src: Any = cue_cand
        elif spec_cand.is_file():
            sdata = json.loads(spec_cand.read_text(encoding="utf-8"))
            ap = sdata.get("audio_plan")
            if isinstance(ap, dict) and (ap.get("foley_events") or ap.get("ambience_beds")):
                ap["duration_s"] = dur_s
                sheet_src = ap
            else:
                sheet_src = plan_audio_cues(
                    str((sdata.get("project") or {}).get("prompt") or ""),
                    duration_s=dur_s,
                    domain=str((sdata.get("project") or {}).get("domain") or "D1"),
                )
        else:
            sheet_src = plan_audio_cues("", duration_s=dur_s, domain="D1")
        auto_wav = resolved_out / "master.wav"
        audio_mix_receipt = render_cue_sheet(sheet_src, auto_wav, resolve_hub=True)
        resolved_audio_path = auto_wav

    mp4_info: dict[str, Any] = {"ok": False, "mp4_path": None}
    if encode_mp4 and rendered_pngs:
        mp4_info = encode_frames_to_mp4(
            rendered_pngs,
            resolved_out / "render.mp4",
            fps=int(fps),
            audio_path=resolved_audio_path,
        )
        if mp4_info.get("ok") and not mp4_info.get("audio_muxed"):
            mp4_info["audio_missing_warning"] = (
                "Encoded MP4 without audio track. Run `o3d audio plan` -> `o3d audio mix` -> `o3d audio mux` "
                "or pass `--audio <master.wav>` / `--auto-audio` before final delivery."
            )

    return {
        "ok": True,
        "scene_blend": str(src_blend),
        "backend": backend_used,
        "mode": norm_mode,
        "engine": norm_engine,
        "resolution": [width, height],
        "fps": int(fps),
        "frames_requested": len(frames),
        "frames_rendered": len(rendered_pngs),
        "artifacts": {
            "out_dir": str(resolved_out),
            "frames_dir": str(frames_dir),
            "exr_dir": str(exr_dir) if exr_dir.is_dir() else None,
            "mp4": mp4_info.get("mp4_path"),
            "audio_wav": str(resolved_audio_path) if resolved_audio_path else None,
        },
        "mp4": mp4_info,
        "audio_mix": audio_mix_receipt,
        "metrics": render_metrics,
    }


def render_clay_animatic(
    scene_blend: str | Path,
    *,
    frames_spec: str | None = None,
    width: int = 960,
    kind: str = "video",
    engine: str = "eevee",
    fps: int = 24,
    out_dir: str | Path | None = None,
    blender_exe: str | None = None,
    timeout: float = 600.0,
) -> dict[str, Any]:
    """Render standardized color-coded Clay/Blocking Animatic + Slate HUD + Contact Sheet (`o3d render --clay`)."""
    src_blend = Path(scene_blend).expanduser().resolve()
    if not src_blend.is_file():
        raise FileNotFoundError(f"Scene blend file not found: {src_blend}")

    resolved_out = Path(out_dir).expanduser().resolve() if out_dir else (src_blend.parent / "clay_review")
    resolved_out.mkdir(parents=True, exist_ok=True)
    frames = parse_frame_spec(frames_spec) if frames_spec else None

    bridge_script = Path(__file__).resolve().parents[2] / "bridges" / "blender" / "render_clay_animatic.py"
    res = run_blender_job(
        bridge_script,
        op="clay_animatic",
        params={
            "scene_blend": str(src_blend),
            "frames": frames,
            "width": int(width),
            "kind": str(kind).lower(),
            "engine": str(engine).lower(),
        },
        output_dir=resolved_out,
        blender_exe=blender_exe,
        timeout=timeout,
    )

    frame_items = res.get("frames") or []
    hud_dir = resolved_out / "clay_frames_hud"
    hud_dir.mkdir(parents=True, exist_ok=True)
    hud_paths: list[Path] = []

    try:
        from PIL import Image, ImageDraw, ImageFont

        font = None
        font_cands: list[Path] = []
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
        if windir:
            font_cands.extend([Path(windir) / "Fonts" / "consola.ttf", Path(windir) / "Fonts" / "arial.ttf"])
        font_cands.extend(
            [
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
                Path("/System/Library/Fonts/Menlo.ttc"),
            ]
        )
        for fc in font_cands:
            if fc.is_file():
                try:
                    font = ImageFont.truetype(str(fc), 18)
                    break
                except Exception:
                    continue
        if font is None:
            font = ImageFont.load_default()

        total_n = len(frame_items)
        for idx, item in enumerate(frame_items, start=1):
            fp = Path(item["path"])
            if not fp.is_file():
                continue
            im = Image.open(fp).convert("RGB")
            dr = ImageDraw.Draw(im)
            w_im, _ = im.size
            t_s = (int(item.get("frame", idx)) - 1) / max(1, int(fps))
            hud = (
                f"CLAY BLOCKING  {item.get('label', f'F{idx:04d}')}/{total_n} ({t_s:.2f}s) | "
                f"Lens {item.get('lens_mm', 0)}mm | Cam Z={item.get('cam_z', 0)}m"
            )
            dr.rectangle([0, 0, w_im, 28], fill=(12, 16, 24))
            dr.text((12, 5), hud, fill=(130, 230, 255), font=font)
            hp = hud_dir / fp.name
            im.save(hp)
            hud_paths.append(hp)

        # Build 9-panel (or 4-panel for still/cad) Contact Sheet for instant in-chat inspection!
        contact_path = resolved_out / "clay_contact_sheet.png"
        if hud_paths:
            if str(kind).lower() in ("still", "cad") or len(hud_paths) <= 4:
                picks = hud_paths[:4]
                cols, rows = 2, max(1, (len(picks) + 1) // 2)
            else:
                n_tiles = min(9, len(hud_paths))
                idxs = [int(round(i * (len(hud_paths) - 1) / max(1, n_tiles - 1))) for i in range(n_tiles)]
                picks = [hud_paths[i] for i in idxs]
                cols = 3
                rows = max(1, (len(picks) + cols - 1) // cols)
            sample_im = Image.open(picks[0])
            tw, th = min(640, sample_im.width), int(round(min(640, sample_im.width) * sample_im.height / max(1, sample_im.width)))
            sheet = Image.new("RGB", (tw * cols, th * rows), (10, 12, 16))
            for i, p in enumerate(picks):
                r_i, c_i = divmod(i, cols)
                sheet.paste(Image.open(p).convert("RGB").resize((tw, th), Image.LANCZOS), (c_i * tw, r_i * th))
            sheet.save(contact_path)
        else:
            contact_path = None
    except Exception:
        hud_paths = [Path(it["path"]) for it in frame_items if Path(it["path"]).is_file()]
        contact_path = None

    mp4_info: dict[str, Any] = {"ok": False, "mp4_path": None}
    if str(kind).lower() == "video" and hud_paths:
        mp4_info = encode_frames_to_mp4(hud_paths, resolved_out / "clay_animatic.mp4", fps=int(fps))

    return {
        "ok": True,
        "op": "clay_animatic",
        "kind": kind,
        "engine": res.get("engine"),
        "resolution": res.get("resolution"),
        "frames_rendered": len(hud_paths),
        "elapsed_s": res.get("elapsed_s"),
        "artifacts": {
            "clay_mp4": mp4_info.get("mp4_path"),
            "contact_sheet": str(contact_path) if contact_path else None,
            "frames_dir": str(hud_dir),
        },
    }


def _cmd_render(args: argparse.Namespace) -> int:
    try:
        # External-Cache VDB Hybrid Shard Planning / Minimal Bundle Staging mode (zero render cost)
        if getattr(args, "shard_plan", None) or getattr(args, "build_shards", None):
            frames_list = parse_frame_spec(args.frames)
            cache_dirs = [
                d.strip()
                for chunk in (getattr(args, "cache_dir", None) or [])
                for d in str(chunk).split(",")
                if d.strip()
            ]
            raw_cw = getattr(args, "cloud_workers", None)
            if raw_cw:
                cw_str = str(raw_cw).strip()
                if cw_str.isdigit():
                    cloud_workers = [
                        {"id": f"cloud_w{i}", "platform": "cloud", "account": f"acc{i}", "gpu": "gpu_t4x2"}
                        for i in range(1, int(cw_str) + 1)
                    ]
                elif Path(cw_str).is_file():
                    cloud_workers = json.loads(Path(cw_str).read_text(encoding="utf-8-sig"))
                else:
                    cloud_workers = json.loads(cw_str)
            else:
                remote = discover_remote_nodes()
                colab_cnt = int((remote.get("colab") or {}).get("count", 0))
                cloud_workers = [
                    {"id": f"colab_w{i}", "platform": "colab", "account": f"colab_{i}", "gpu": "gpu_t4"}
                    for i in range(1, max(1, colab_cnt) + 1)
                ]
            extra_files = [
                f.strip()
                for chunk in (getattr(args, "extra_file", None) or [])
                for f in str(chunk).split(",")
                if f.strip()
            ]
            plan = plan_vdb_hybrid_shards(
                args.scene_blend,
                frames_list,
                cache_dirs=cache_dirs,
                texture_dir=getattr(args, "texture_dir", None),
                extra_files=extra_files,
                cloud_workers=cloud_workers,
                local_enabled=not bool(getattr(args, "cloud_only", False)),
                local_frame_ratio=float(getattr(args, "local_ratio", 0.28)),
                max_bundle_mb=float(getattr(args, "max_bundle_mb", 480.0)),
            )
            if getattr(args, "build_shards", None):
                stage_dir = Path(args.build_shards).expanduser().resolve()
                stage_dir.mkdir(parents=True, exist_ok=True)
                c_idx = scan_external_caches(cache_dirs)
                staged: list[dict[str, Any]] = []
                for sh in plan.get("cloud_shards") or []:
                    b = build_shard_bundle(
                        sh["shard_id"],
                        sh["frames"],
                        args.scene_blend,
                        stage_dir / f"{sh['shard_id']}_bundle.zip",
                        cache_index=c_idx,
                        texture_dir=getattr(args, "texture_dir", None),
                        extra_files=extra_files,
                    )
                    staged.append(b)
                plan["staged_bundles"] = staged
            if getattr(args, "shard_plan", None):
                sp = Path(args.shard_plan).expanduser().resolve()
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                plan["plan_path"] = str(sp)
            if args.json:
                print(json.dumps(plan, indent=2, ensure_ascii=False))
            else:
                bw = plan["bandwidth"]
                print(
                    f"[o3d render --shard-plan] frames={plan['pending_frames_count']} "
                    f"cloud_shards={len(plan['cloud_shards'])} "
                    f"upload={bw['sharded_upload_mb']}MB vs naive {bw['naive_upload_mb']}MB "
                    f"(saved {bw['saved_pct']}%)"
                )
            return 0

        if bool(getattr(args, "clay", False)):
            res = render_clay_animatic(
                args.scene_blend,
                frames_spec=getattr(args, "frames", None),
                width=int(getattr(args, "clay_width", 960)),
                kind=str(getattr(args, "clay_kind", "video")),
                engine=str(getattr(args, "clay_engine", "eevee")),
                fps=args.fps,
                out_dir=args.out,
                blender_exe=args.blender,
                timeout=args.timeout,
            )
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(
                    f"[o3d render --clay] frames={res['frames_rendered']} "
                    f"mp4={res['artifacts'].get('clay_mp4')} sheet={res['artifacts'].get('contact_sheet')}"
                )
            return 0

        # Direct Review Mode (亲审模式) programmatic gate check before full-sequence render
        frames_list = parse_frame_spec(args.frames)
        if len(frames_list) > 8:
            allowed, msg, _ = check_full_render_allowed(Path(args.scene_blend).expanduser().resolve().parent)
            if not allowed:
                raise PermissionError(msg)

        res = render_scene(
            args.scene_blend,
            mode=args.mode,
            engine=args.engine,
            frames_spec=args.frames,
            res=args.res,
            samples=args.samples,
            fps=args.fps,
            output_format=args.format,
            exr_codec=args.exr_codec,
            audio_path=args.audio,
            auto_audio=bool(getattr(args, "auto_audio", False)),
            out_dir=args.out,
            blender_exe=args.blender,
            timeout=args.timeout,
            encode_mp4=not bool(args.no_mp4),
        )
    except (FileNotFoundError, ValueError, PermissionError, BlenderJobError, OSError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"[o3d render] backend={res['backend']} frames={res['frames_rendered']}/{res['frames_requested']} "
            f"mp4={res['artifacts'].get('mp4')}"
        )
    return 0


def register_cli(subparsers: Any) -> Any:
    """Register `o3d render` subcommand parser."""
    parser = subparsers.add_parser(
        "render",
        help="Render a Blender .blend scene locally or hybrid/cloud and encode final MP4 via FFmpeg",
    )
    parser.add_argument("scene_blend", help="Path to input .blend scene file")
    parser.add_argument("--mode", choices=("auto", "local", "hybrid", "cloud"), default="auto", help="Compute routing mode")
    parser.add_argument("--engine", choices=("cycles", "eevee"), default="cycles", help="Render engine (cycles or eevee)")
    parser.add_argument("--frames", default="1-24", help="Frame range/list (e.g. '1-24', '1,12,24', '1-48:2')")
    parser.add_argument("--res", default="1920x1080", help="Output resolution WxH (default: 1920x1080)")
    parser.add_argument("--samples", type=int, default=64, help="Cycles/EEVEE sample count (default: 64)")
    parser.add_argument("--fps", type=int, default=24, help="Frame rate for MP4 encoding (default: 24)")
    parser.add_argument(
        "--format",
        choices=("PNG", "OPEN_EXR_MULTILAYER"),
        default="PNG",
        help="Primary image output format (default: PNG)",
    )
    parser.add_argument("--exr-codec", default="ZIP", help="OpenEXR compression codec (default: ZIP)")
    parser.add_argument("--audio", default=None, help="Optional WAV/audio track to mux into the output MP4")
    parser.add_argument(
        "--auto-audio",
        action="store_true",
        help="Automatically mix external CC0 SFX from sibling audio_cue_sheet.json/spec.json and mux into MP4",
    )
    parser.add_argument("--out", default=None, help="Output directory for frames, EXRs, and render.mp4")
    parser.add_argument("--blender", default=None, help="Explicit Blender executable path override")
    parser.add_argument("--timeout", type=float, default=1800.0, help="Render job timeout in seconds (default: 1800)")
    parser.add_argument("--no-mp4", action="store_true", help="Skip FFmpeg MP4 assembly")
    parser.add_argument("--clay", action="store_true", help="Render fast color-coded Clay/Blocking Animatic + Slate HUD + Contact Sheet (亲审 2)")
    parser.add_argument("--clay-width", type=int, default=960, help="Clay animatic width in pixels (default: 960)")
    parser.add_argument("--clay-kind", choices=("video", "still", "cad"), default="video", help="Clay mode: video animatic or 4-angle still/CAD turnaround")
    parser.add_argument("--clay-engine", choices=("eevee", "cycles"), default="eevee", help="Clay render engine (default: eevee)")
    parser.add_argument("--cache-dir", action="append", default=None, help="External per-frame VDB/POP/Alembic cache dir(s) for hybrid sharding")
    parser.add_argument("--texture-dir", default=None, help="External texture directory included in cloud shard bundles")
    parser.add_argument("--extra-file", action="append", default=None, help="Extra script/JSON files bundled with cloud shards (e.g. dynamics.json)")
    parser.add_argument("--cloud-workers", default=None, help="Cloud worker count (e.g. '6') or JSON/path worker spec list for VDB sharding")
    parser.add_argument("--local-ratio", type=float, default=0.28, help="Heaviest cache frame ratio pinned to local GPU with zero upload (default: 0.28)")
    parser.add_argument("--max-bundle-mb", type=float, default=480.0, help="Max per-slice cloud zip budget in MB before auto-chunking (default: 480)")
    parser.add_argument("--cloud-only", action="store_true", help="Disable local GPU pinning in hybrid VDB shard plan")
    parser.add_argument("--shard-plan", default=None, help="Compute external-cache VDB hybrid sharding plan and save JSON to this path")
    parser.add_argument("--build-shards", default=None, help="Stage minimal per-slice cloud ZIP bundles into this directory")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    parser.set_defaults(func=_cmd_render)
    return parser
