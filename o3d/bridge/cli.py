"""CLI subcommand registration for `o3d bridge`."""

from __future__ import annotations

import argparse
import json
from typing import Any

from o3d.bridge.chiaki import export_to_chiaki, import_from_chiaki


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("bridge", help="Bidirectional /chiaki <-> /omni3d plate, GLB, and cue bridge")
    sub = parser.add_subparsers(dest="bridge_cmd", metavar="<direction>")

    p_to = sub.add_parser("to-chiaki", help="Export Omni3D plates/GLB/WAV/credits to a /chiaki project")
    p_to.add_argument("--chiaki-dir", required=True, help="Target /chiaki project root directory")
    p_to.add_argument("--shot-id", required=True, help="Shot identifier (e.g. SH01)")
    p_to.add_argument("--frames-dir", default=None)
    p_to.add_argument("--exr-dir", default=None)
    p_to.add_argument("--glb", default=None)
    p_to.add_argument("--wav", default=None)
    p_to.add_argument("--fps", type=int, default=30)
    p_to.add_argument("--retime-sine", action="store_true")
    p_to.add_argument("--json", action="store_true")

    def _do_to(args: argparse.Namespace) -> int:
        res = export_to_chiaki(
            args.chiaki_dir,
            args.shot_id,
            frames_dir=args.frames_dir,
            exr_dir=args.exr_dir,
            glb_path=args.glb,
            wav_path=args.wav,
            fps=args.fps,
            retime_sine=args.retime_sine,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Exported shot {args.shot_id} -> {res['plate_dir']} ({res['png_count']} PNGs)")
        return 0

    p_to.set_defaults(func=_do_to)

    p_from = sub.add_parser("from-chiaki", help="Import /chiaki cutouts, depth maps, and cues.csv into Omni3D spec")
    p_from.add_argument("--out", required=True, help="Output scene spec JSON path")
    p_from.add_argument("--cutout", action="append", default=[], help="Cutout RGBA PNG (repeatable)")
    p_from.add_argument("--depth", action="append", default=[], help="Optional 16-bit depth PNG (repeatable)")
    p_from.add_argument("--cues", default=None, help="Optional cues.csv path")
    p_from.add_argument("--grade-matched-exr", action="store_true")
    p_from.add_argument("--sink-m", type=float, default=0.03)
    p_from.add_argument("--json", action="store_true")

    def _do_from(args: argparse.Namespace) -> int:
        res = import_from_chiaki(
            args.out,
            cutout_pngs=args.cutout,
            depth_maps=args.depth,
            cues_csv=args.cues,
            grade_matched_exr=args.grade_matched_exr,
            contact_sink_m=args.sink_m,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Imported {res['card_count']} cutouts + {res['cue_count']} cues -> {res['spec_path']}")
        return 0

    p_from.set_defaults(func=_do_from)
    return parser
