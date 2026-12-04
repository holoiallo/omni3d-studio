"""CLI subcommand registration for `o3d npr`."""

from __future__ import annotations

import argparse
import json
from typing import Any

from o3d.npr.pipeline import build_npr_spec, render_npr_shot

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


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("npr", help="MoGraph cloners, effectors, and stylized NPR pipelines")
    sub = parser.add_subparsers(dest="npr_cmd", metavar="<action>")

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
