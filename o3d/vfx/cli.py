"""CLI subcommand registration for `o3d vfx sim`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from o3d.vfx import VFX_PRESETS

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_VFX_SIM_BRIDGE = _REPO_ROOT / "bridges" / "blender" / "vfx_sim.py"


def _cmd_sim(args: argparse.Namespace) -> int:
    engine = str(getattr(args, "engine", "auto") or "auto").strip().lower()
    if engine == "auto":
        from o3d.engines.registry import discover_houdini

        if args.preset == "pyro_vdb" and discover_houdini()["found"]:
            engine = "houdini"
        else:
            engine = "blender"

    if engine == "houdini":
        from o3d.engines.runners import EngineRunError, run_houdini_job, run_houdini_pyro_to_cycles

        out_dir = Path(args.out).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            if args.preset == "pyro_vdb":
                result = run_houdini_pyro_to_cycles(out_dir, hero_frame=int(args.impact_frame))
            elif args.preset == "mech_drop_rbd":
                result = run_houdini_job(
                    "voronoi_fracture_geo",
                    {"out_mesh": str(out_dir / "houdini_fracture.obj"), "pieces": 32, "explode_scale": 0.35},
                )
            else:
                result = run_houdini_job(
                    "procedural_vdb_smoke",
                    {"out_vdb": str(out_dir / f"{args.preset}.vdb")},
                )
            result["selected_engine"] = "houdini"
        except Exception as exc:
            payload = {"ok": False, "engine": "houdini", "error": str(exc), "preset": args.preset}
            if args.json:
                print(json.dumps(payload, indent=2))
            else:
                print(f"Error [houdini]: {exc}", file=__import__("sys").stderr)
            return 1

        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"VFX sim '{args.preset}' [houdini] OK -> {args.out}")
        return 0

    from o3d.core.blender_runner import BlenderJobError, run_blender_job

    try:
        result = run_blender_job(
            _VFX_SIM_BRIDGE,
            op="vfx_sim",
            params={
                "preset": args.preset,
                "impact_frame": int(args.impact_frame),
                "out_dir": str(Path(args.out).expanduser().resolve()),
            },
            output_dir=args.workdir,
        )
        result["selected_engine"] = "blender"
    except (BlenderJobError, FileNotFoundError) as exc:
        payload = {"ok": False, "error": str(exc), "preset": args.preset}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Error: {exc}", file=__import__("sys").stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"VFX sim '{args.preset}' [blender] OK: impact frame {args.impact_frame} "
            f"-> {args.out}"
        )
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "vfx", help="Simulation presets: mech-drop RBD, pyro VDB, fluid splash (auto-routes Houdini or Blender)"
    )
    sub = parser.add_subparsers(dest="vfx_cmd", metavar="<action>")

    p = sub.add_parser("sim", help="Run a Houdini- or Blender-bridged simulation preset")
    p.add_argument(
        "--preset",
        required=True,
        choices=VFX_PRESETS,
        help="mech_drop_rbd | pyro_vdb | fluid_splash",
    )
    p.add_argument("--out", required=True, help="Output directory for sim caches/renders")
    p.add_argument("--impact-frame", type=int, default=24, help="Impact/collision frame")
    p.add_argument("--engine", default="auto", choices=("auto", "houdini", "blender"), help="Simulation engine (default: auto)")
    p.add_argument("--workdir", default=None, help="Blender job working directory")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_sim)

    return parser
