"""CLI subcommand registration for `o3d motion` (lipsync, foot-lock, gen-bvh, retarget)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

from o3d.motion.pipeline import (
    analytic_ik_foot_lock,
    generate_walk_bvh,
    run_rhubarb_lipsync,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_MOTION_RETARGET_BRIDGE = _REPO_ROOT / "bridges" / "blender" / "motion_retarget_ik.py"


def _emit(payload: dict[str, Any], as_json: bool, human: str) -> None:
    if as_json:
        print(json.dumps(payload, indent=2))
    else:
        print(human)


def _cmd_lipsync(args: argparse.Namespace) -> int:
    try:
        result = run_rhubarb_lipsync(args.wav, args.out, dialog_text=args.dialog)
    except (FileNotFoundError, RuntimeError) as exc:
        payload = {"ok": False, "error": str(exc)}
        _emit(payload, args.json, f"Error: {exc}")
        return 1
    result["dialog"] = args.dialog
    _emit(result, args.json, f"Rhubarb OK: {result['num_cues']} cues -> {result['json']}")
    return 0


def _cmd_foot_lock(args: argparse.Namespace) -> int:
    data = np.load(str(Path(args.input).expanduser().resolve()))
    arr = np.asarray(data, dtype=np.float64)
    corrected, report = analytic_ik_foot_lock(
        arr,
        ground_z=args.ground_z,
        vel_thresh_m_s=args.vel_thresh,
        fps=args.fps,
    )
    np.save(str(Path(args.out).expanduser().resolve()), corrected)
    _emit(
        report,
        args.json,
        f"Foot-lock OK: {report['num_stance_intervals']} stance intervals, "
        f"max slide {report['max_slide_cm']} cm",
    )
    return 0 if report["slide_within_target"] else 1


def _cmd_gen_bvh(args: argparse.Namespace) -> int:
    result = generate_walk_bvh(args.out, frames=args.frames, fps=args.fps)
    _emit(result, args.json, f"Wrote {result['bvh']} ({result['frames']} frames)")
    return 0


def _cmd_retarget(args: argparse.Namespace) -> int:
    from o3d.core.blender_runner import BlenderJobError, run_blender_job

    try:
        result = run_blender_job(
            _MOTION_RETARGET_BRIDGE,
            op="motion_retarget_ik",
            params={
                "source_bvh": str(Path(args.source).expanduser().resolve()),
                "target_rig": args.rig,
                "apply_foot_lock": bool(args.foot_lock),
                "output_fbx": str(Path(args.out).expanduser().resolve()),
            },
            output_dir=args.workdir,
        )
    except (BlenderJobError, FileNotFoundError) as exc:
        payload = {"ok": False, "error": str(exc)}
        _emit(payload, args.json, f"Error: {exc}")
        return 1
    _emit(result, args.json, f"Retarget OK -> {args.out}")
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "motion", help="Character motion: lip-sync, IK foot-lock, BVH, retargeting"
    )
    sub = parser.add_subparsers(dest="motion_cmd", metavar="<action>")

    p_ls = sub.add_parser("lipsync", help="Rhubarb lip-sync: WAV -> viseme cues JSON (A..H, X)")
    p_ls.add_argument("wav", help="Input WAV (48kHz mono recommended)")
    p_ls.add_argument("out", help="Output rhubarb JSON path")
    p_ls.add_argument("--dialog", default=None, help="Known dialog text to bias recognition")
    p_ls.add_argument("--json", action="store_true")
    p_ls.set_defaults(func=_cmd_lipsync)

    p_fl = sub.add_parser("foot-lock", help="Analytic stance detection and IK foot pinning")
    p_fl.add_argument("input", help="Input .npy of foot positions (N, 3) in meters")
    p_fl.add_argument("out", help="Output .npy with corrected trajectory")
    p_fl.add_argument("--ground-z", type=float, default=0.0)
    p_fl.add_argument("--vel-thresh", type=float, default=0.18, help="Stance speed threshold (m/s)")
    p_fl.add_argument("--fps", type=float, default=24.0)
    p_fl.add_argument("--json", action="store_true")
    p_fl.set_defaults(func=_cmd_foot_lock)

    p_g = sub.add_parser("gen-bvh", help="Generate a clean zero-dependency walk-cycle BVH")
    p_g.add_argument("out", help="Output .bvh path")
    p_g.add_argument("--frames", type=int, default=72)
    p_g.add_argument("--fps", type=float, default=24.0)
    p_g.add_argument("--json", action="store_true")
    p_g.set_defaults(func=_cmd_gen_bvh)

    p_r = sub.add_parser("retarget", help="Retarget BVH motion onto a rig via Blender bridge")
    p_r.add_argument("source", help="Source BVH (e.g. from gen-bvh)")
    p_r.add_argument("out", help="Output FBX path")
    p_r.add_argument("--rig", default="humanoid_meta", help="Target rig preset name")
    p_r.add_argument("--foot-lock", action="store_true", help="Apply IK foot-lock post pass")
    p_r.add_argument("--workdir", default=None, help="Blender job working directory")
    p_r.add_argument("--json", action="store_true")
    p_r.set_defaults(func=_cmd_retarget)

    return parser
