"""CLI subcommand registration for `o3d gs3d`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from o3d.gs3d.pipeline import (
    build_webgpu_showroom,
    generate_procedural_splat_ply,
    verify_webgpu_first_paint,
)


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("gs3d", help="3D Gaussian Splatting, photogrammetry, and WebGPU showroom")
    sub = parser.add_subparsers(dest="gs3d_cmd", metavar="<action>")

    p_rec = sub.add_parser("reconstruct", help="Generate or reconstruct a 3DGS .ply splat cloud")
    p_rec.add_argument("--out", required=True, help="Output .ply path")
    p_rec.add_argument("--count", type=int, default=4096)
    p_rec.add_argument("--seed", type=int, default=12345)
    p_rec.add_argument("--ascii", action="store_true")
    p_rec.add_argument("--json", action="store_true")

    def _do_rec(args: argparse.Namespace) -> int:
        res = generate_procedural_splat_ply(args.out, count=args.count, seed=args.seed, binary=not args.ascii)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"Generated 3DGS PLY: {res['ply_path']} ({res['splat_count']} splats)")
        return 0

    p_rec.set_defaults(func=_do_rec)

    p_sh = sub.add_parser("showroom", help="Build an offline-ready WebGPU/WebGL2 3DGS interactive showroom")
    p_sh.add_argument("--out", required=True, help="Output showroom directory")
    p_sh.add_argument("--title", default="Omni3D Studio 3DGS Showroom")
    p_sh.add_argument("--ply", default=None, help="Optional .ply splat file (auto-generates if omitted)")
    p_sh.add_argument("--glb", default=None, help="Optional .glb model file")
    p_sh.add_argument("--verify", action="store_true", help="Run headless Chromium first-paint check (<3s)")
    p_sh.add_argument("--json", action="store_true")

    def _do_sh(args: argparse.Namespace) -> int:
        out_dir = Path(args.out).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        ply_p = args.ply
        if not ply_p:
            gen = generate_procedural_splat_ply(out_dir / "scene.ply", count=4096)
            ply_p = gen["ply_path"]
        res = build_webgpu_showroom(out_dir, title=args.title, glb_path=args.glb, ply_path=ply_p)
        if args.verify:
            res["verification"] = verify_webgpu_first_paint(out_dir, max_seconds=3.0)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"Showroom built at {res['out_dir']} (entry={res['entry']})")
        return 0 if (not args.verify or res.get("verification", {}).get("ok")) else 1

    p_sh.set_defaults(func=_do_sh)

    p_ver = sub.add_parser("verify-webgpu", help="Verify WebGPU showroom first-paint < max-seconds")
    p_ver.add_argument("showroom_dir")
    p_ver.add_argument("--max-seconds", type=float, default=3.0)
    p_ver.add_argument("--json", action="store_true")

    def _do_ver(args: argparse.Namespace) -> int:
        res = verify_webgpu_first_paint(args.showroom_dir, max_seconds=args.max_seconds)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"WebGPU verify ok={res.get('ok')} elapsed={res.get('first_paint_s')}s")
        return 0 if res.get("ok") else 1

    p_ver.set_defaults(func=_do_ver)
    return parser
