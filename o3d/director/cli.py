"""CLI entrypoint for `o3d director` subcommands."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from o3d.config import get_config
from o3d.director.otio_export import read_otio_timeline
from o3d.director.spec import VALID_DOMAINS, VALID_MODES, VALID_TIERS, compile_intent


def _cmd_compile(args: argparse.Namespace) -> int:
    try:
        out_dir = args.out
        if out_dir is None:
            cfg = get_config(probe_blender=False)
            out_dir = cfg.renders_dir / "director_latest"

        result = compile_intent(
            args.prompt,
            domain=args.domain,
            mode=args.mode,
            tier=args.tier,
            director_gate=bool(args.director),
            duration_s=args.duration,
            fps=args.fps,
            resolution=args.res,
            out_dir=out_dir,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        art = result.get("artifacts") or {}
        print(
            f"[o3d director] Compiled domain={result['domain']} mode={result['delivery_mode']} "
            f"tier={result['tier']} duration={result['duration_s']}s ({result['frame_range'][0]}-{result['frame_range'][1]} @ {result['fps']}fps)"
        )
        print(
            f"  shots={result['shot_count']} objects={result['object_count']} "
            f"spatial_constraints={result['constraint_count']} director_gate={result['director_gate']}"
        )
        if art:
            print(f"  spec.json:           {art.get('spec_json')}")
            print(f"  asset_manifest.json: {art.get('asset_manifest_json')}")
            print(f"  timeline.otio:       {art.get('timeline_otio')}")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    target = Path(args.path).expanduser().resolve()
    try:
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {target}")
        if target.suffix.lower() == ".otio":
            payload: dict[str, Any] = {"ok": True, "kind": "otio", "summary": read_otio_timeline(target)}
        else:
            raw = json.loads(target.read_text(encoding="utf-8"))
            payload = {
                "ok": True,
                "kind": "spec_json",
                "path": str(target),
                "project": raw.get("project"),
                "render_profile": raw.get("render_profile"),
                "shot_count": len(raw.get("shots") or []),
                "object_count": len(raw.get("objects") or []),
                "constraint_count": len((raw.get("spatial_graph") or {}).get("constraints") or []),
            }
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def register_cli(subparsers: Any) -> Any:
    """Register `o3d director` subcommand parser."""
    parser = subparsers.add_parser(
        "director",
        help="Compile 1-sentence creative intent into spec.json, asset_manifest.json, and timeline.otio",
    )
    dir_sub = parser.add_subparsers(dest="director_cmd", metavar="<action>")

    p_compile = dir_sub.add_parser("compile", help="Compile a natural-language brief into a structured 3D scene spec")
    p_compile.add_argument("prompt", help="1-sentence natural-language production brief (Chinese or English)")
    p_compile.add_argument("--domain", choices=VALID_DOMAINS, default=None, help="Explicit domain override (D1-D7)")
    p_compile.add_argument("--mode", choices=VALID_MODES, default=None, help="Delivery mode (film, asset, webgpu)")
    p_compile.add_argument("--tier", choices=VALID_TIERS, default="pro", help="Studio quota tier (lite, pro, ultra)")
    p_compile.add_argument("--duration", type=float, default=None, help="Override shot/film duration in seconds")
    p_compile.add_argument("--fps", type=int, default=24, help="Timeline frame rate (default: 24)")
    p_compile.add_argument("--res", default=None, help="Resolution override as WxH (e.g. 1920x1080)")
    p_compile.add_argument(
        "--director",
        action="store_true",
        help="Enable interactive Director approval gate before heavy asset/render stages",
    )
    p_compile.add_argument("--out", default=None, help="Output directory for spec.json, asset_manifest.json, timeline.otio")
    p_compile.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    p_compile.set_defaults(func=_cmd_compile)

    p_inspect = dir_sub.add_parser("inspect", help="Inspect a compiled spec.json or timeline.otio file")
    p_inspect.add_argument("path", help="Path to spec.json or timeline.otio")
    p_inspect.add_argument("--json", action="store_true", help="Emit JSON output")
    p_inspect.set_defaults(func=_cmd_inspect)

    parser.set_defaults(func=lambda ns: (parser.print_help(), 0)[1])
    return parser
