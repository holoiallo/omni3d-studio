"""CLI subcommand registration for `o3d npr`."""

from __future__ import annotations

import argparse
import json
from typing import Any

from o3d.npr.character_router import route_npr_character_shot
from o3d.npr.pipeline import build_npr_spec, render_npr_shot
from o3d.npr.satsuei import (
    generate_anime_face_sdf,
    run_hurray_style_on_blend,
    run_satsuei_matte_export,
    run_uipc_hair_on_blend,
)

__all__ = ["register_cli"]

_PRESET_CHOICES = ("spiderverse_mograph", "kuwahara_halftone", "popreq_vrm_anime")


def _cmd_build(args: argparse.Namespace) -> int:
    result = build_npr_spec(
        args.prompt or "",
        preset=args.preset,
        out_dir=args.out,
        duration_s=args.duration,
        fps=args.cam_fps,
        char_fps=args.char_fps,
        cam_fps=args.cam_fps,
        bpm=args.bpm,
        audio_wav=args.audio,
        array=args.array,
        tier=args.tier,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Built NPR spec: {result['spec_path']}")
        if result.get("audio"):
            print(f"Audio-reactive: {result['audio']['beats']['count']} beats @ {result['audio']['beats']['bpm']} BPM")
    return 0 if result.get("ok") else 1


def _cmd_render(args: argparse.Namespace) -> int:
    result = render_npr_shot(
        out_dir=args.out,
        prompt=args.prompt or "",
        preset=args.preset,
        duration_s=args.duration,
        fps=args.cam_fps,
        char_fps=args.char_fps,
        cam_fps=args.cam_fps,
        bpm=args.bpm,
        audio_wav=args.audio,
        array=args.array,
        tier=args.tier,
        blender_exe=args.blender,
        timeout=args.timeout,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if result.get("ok"):
            print(f"Rendered NPR shot into {result['out_dir']}")
            for key, value in (result.get("artifacts") or {}).items():
                print(f"  {key}: {value}")
        else:
            print(f"Error: {result.get('message', 'render failed')}", flush=True)
    return 0 if result.get("ok") else 1


def _cmd_char_route(args: argparse.Namespace) -> int:
    plan = route_npr_character_shot(args.prompt or "")
    if args.out:
        from pathlib import Path

        out_p = Path(args.out).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        plan["route_json"] = str(out_p)
    if args.json or not args.out:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
    else:
        print(f"Saved NPR character routing plan: {plan['route_json']}")
    return 0


def _cmd_face_sdf(args: argparse.Namespace) -> int:
    res = generate_anime_face_sdf(args.out, size=args.size, qa_strip_out=args.qa_strip, use_binary=not args.scipy_only)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


def _cmd_satsuei_mattes(args: argparse.Namespace) -> int:
    res = run_satsuei_matte_export(
        args.blend,
        args.out_dir,
        start_frame=args.start,
        end_frame=args.end,
        width=args.width,
        height=args.height,
        taa_samples=args.samples,
        export_mist=bool(args.export_mist),
        mist_near_m=args.mist_near,
        mist_far_m=args.mist_far,
        extra_hide=args.extra_hide,
        silent_ecores=args.silent_ecores,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


def _cmd_apply_hurray(args: argparse.Namespace) -> int:
    res = run_hurray_style_on_blend(
        args.blend,
        args.out,
        quantize_2s=not args.no_2s,
        setup_compositor=not args.no_comp,
        silent_ecores=args.silent_ecores,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


def _cmd_hair_sim(args: argparse.Namespace) -> int:
    res = run_uipc_hair_on_blend(
        args.blend,
        args.out,
        mode=args.mode,
        hair_objects=args.hair_mesh or None,
        head_objects=args.head_mesh or None,
        hand_objects=args.hand_mesh or None,
        armature_name=args.armature,
        wind_amp=args.wind_amp,
        sigma_smooth=args.sigma,
        tuck_start_f=args.tuck_start,
        tuck_end_f=args.tuck_end,
        silent_ecores=args.silent_ecores,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("npr", help="MoGraph cloners, effectors, and stylized NPR pipelines")
    sub = parser.add_subparsers(dest="npr_cmd", metavar="<action>")

    p_cr = sub.add_parser("char-route", help="Route 3D NPR character motion, facial acting & 3-tier physics by empirical benchmarks")
    p_cr.add_argument("prompt", help="Character animation shot brief")
    p_cr.add_argument("--out", default=None, help="Optional JSON output path")
    p_cr.add_argument("--json", action="store_true", help="Print JSON routing plan")
    p_cr.set_defaults(func=_cmd_char_route)

    p_sdf = sub.add_parser("face-sdf", help="Generate 16-bit Japanese anime face SDF shadow threshold map (ShadowThresholdMap + SciPy fallback)")
    p_sdf.add_argument("--out", required=True, help="Output 16-bit grayscale PNG path")
    p_sdf.add_argument("--size", type=int, default=512)
    p_sdf.add_argument("--qa-strip", default=None, help="Optional 6-angle sweep QA preview PNG path")
    p_sdf.add_argument("--scipy-only", action="store_true")
    p_sdf.add_argument("--json", action="store_true")
    p_sdf.set_defaults(func=_cmd_face_sdf)

    p_sm = sub.add_parser("satsuei-mattes", help="Export anti-aliased MaskRGB & optional 16-bit DepthMist from a Blender scene")
    p_sm.add_argument("--blend", required=True)
    p_sm.add_argument("--out-dir", required=True)
    p_sm.add_argument("--start", type=int, default=1)
    p_sm.add_argument("--end", type=int, default=None)
    p_sm.add_argument("--width", type=int, default=1920)
    p_sm.add_argument("--height", type=int, default=1080)
    p_sm.add_argument("--samples", type=int, default=8)
    p_sm.add_argument("--export-mist", action="store_true")
    p_sm.add_argument("--mist-near", type=float, default=6.5)
    p_sm.add_argument("--mist-far", type=float, default=65.0)
    p_sm.add_argument("--extra-hide", nargs="*", default=[])
    p_sm.add_argument("--silent-ecores", type=int, default=4)
    p_sm.add_argument("--json", action="store_true")
    p_sm.set_defaults(func=_cmd_satsuei_mattes)

    p_hu = sub.add_parser("apply-hurray", help="Apply Hurray! subtractive flat 2-tone cel style & 2s quantization to a Blender scene")
    p_hu.add_argument("--blend", required=True)
    p_hu.add_argument("--out", required=True, help="Output styled .blend path")
    p_hu.add_argument("--no-2s", action="store_true")
    p_hu.add_argument("--no-comp", action="store_true")
    p_hu.add_argument("--silent-ecores", type=int, default=4)
    p_hu.add_argument("--json", action="store_true")
    p_hu.set_defaults(func=_cmd_apply_hurray)

    p_hs = sub.add_parser("hair-sim", help="Run full Stages A+B+C libuipc GPU CUDA 192Hz hair collision & Shape Key bake on a .blend")
    p_hs.add_argument("--blend", required=True)
    p_hs.add_argument("--out", required=True, help="Output baked .blend path")
    p_hs.add_argument("--mode", default="breeze", choices=("breeze", "tuck"))
    p_hs.add_argument("--hair-mesh", nargs="*", default=[])
    p_hs.add_argument("--head-mesh", nargs="*", default=[])
    p_hs.add_argument("--hand-mesh", nargs="*", default=[])
    p_hs.add_argument("--armature", default=None)
    p_hs.add_argument("--wind-amp", type=float, default=0.018)
    p_hs.add_argument("--sigma", type=float, default=1.6)
    p_hs.add_argument("--tuck-start", type=float, default=24.0)
    p_hs.add_argument("--tuck-end", type=float, default=48.0)
    p_hs.add_argument("--silent-ecores", type=int, default=4)
    p_hs.add_argument("--json", action="store_true")
    p_hs.set_defaults(func=_cmd_hair_sim)

    for name, help_text, handler in (
        ("build", "Build the D5 MoGraph/NPR scene specification", _cmd_build),
        ("render", "Render the D5 MoGraph/NPR shot via the Blender bridge", _cmd_render),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--preset", default="spiderverse_mograph", choices=list(_PRESET_CHOICES))
        p.add_argument("--out", required=True, help="Output directory")
        p.add_argument("--prompt", default="", help="Creative prompt")
        p.add_argument("--char-fps", type=int, default=12, help="Character animation frame rate")
        p.add_argument("--cam-fps", type=int, default=24, help="Camera/scene frame rate")
        p.add_argument("--duration", type=float, default=8.0, help="Shot duration in seconds")
        p.add_argument("--bpm", type=float, default=120.0, help="Musical tempo for beat locking")
        p.add_argument("--audio", default=None, help="Optional WAV for audio-reactive envelope")
        p.add_argument("--array", default="radial", choices=["linear", "radial", "grid"])
        p.add_argument("--tier", default="pro", choices=["lite", "pro", "ultra"])
        p.add_argument("--json", action="store_true")
        if name == "render":
            p.add_argument("--blender", default=None, help="Explicit Blender executable path")
            p.add_argument("--timeout", type=float, default=900.0, help="Job timeout in seconds")
        p.set_defaults(func=handler)

    return parser
