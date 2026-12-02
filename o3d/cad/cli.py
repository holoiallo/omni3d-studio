"""CLI subcommand registration for `o3d cad generate|audit|simready`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any


def _parse_params_json(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("--params must be a JSON object")
    return data


def _handle_generate(args: argparse.Namespace) -> int:
    from o3d.domains.d6_cad_sim import run_cad_pipeline

    explicit_any = any(
        [
            bool(args.export_step),
            bool(args.export_stl),
            bool(args.export_usd),
            bool(args.export_urdf),
            bool(args.export_3mf),
            bool(args.export_glb),
        ]
    )
    if explicit_any:
        do_step = bool(args.export_step)
        do_stl = bool(args.export_stl)
        do_usd = bool(args.export_usd)
        do_urdf = bool(args.export_urdf)
        do_3mf = bool(args.export_3mf)
        do_glb = bool(args.export_glb)
    else:
        do_step = True
        do_stl = True
        do_usd = True
        do_urdf = True
        do_3mf = True
        do_glb = True

    try:
        params = _parse_params_json(args.params)
        report = run_cad_pipeline(
            preset=args.preset,
            out_dir=args.out,
            material=args.material,
            params=params,
            export_step=do_step,
            export_stl=do_stl,
            export_3mf_flag=do_3mf,
            export_glb=do_glb,
            export_usd=do_usd,
            export_urdf=do_urdf,
            coacd_threshold=args.coacd_threshold,
            max_convex_hull=args.max_hulls,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        art = report["artifacts"]
        print(f"CAD Preset: {report['preset']} ({report['asset_name']}) | material={report['material']}")
        for key, val in art.items():
            if val:
                print(f"  {key:8s}: {val}")
        hyg = report.get("mesh_hygiene")
        if hyg:
            print(
                f"  STL Audit: watertight={hyg['is_watertight']} winding={hyg['is_winding_consistent']} "
                f"non_manifold={hyg['non_manifold_edges']} tris={hyg['triangles']} vol={hyg['volume_mm3']:.2f} mm^3"
            )
        sim = report.get("simready")
        if sim:
            print(
                f"  SimReady : links={sim['link_count']} hulls={sim['total_convex_hulls']} "
                f"mass={sim['total_mass_kg']:.4f} kg"
            )
    return 0 if report.get("ok") else 1


def _handle_audit(args: argparse.Namespace) -> int:
    from o3d.domains.d6_cad_sim import audit_stl_pipeline

    input_path = args.input or args.input_pos
    if not input_path:
        print("Error: input STL/mesh path is required", file=sys.stderr)
        return 2

    try:
        report = audit_stl_pipeline(
            input_path=input_path,
            repair=bool(args.repair),
            out_dir=args.out,
            overhang_angle_deg=args.overhang_angle,
            min_wall_mm=args.min_wall,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        aud = report.get("audit_after_repair") or report["audit"]
        print(f"STL Audit: {report['input_path']} (repaired={report['repaired']})")
        print(
            f"  watertight={aud['is_watertight']} winding={aud['is_winding_consistent']} "
            f"non_manifold={aud['non_manifold_edges']} boundary={aud['boundary_edges']} "
            f"manifold3d={aud['manifold3d_status']}"
        )
        print(
            f"  tris={aud['triangles']} vol={aud['volume_mm3']:.2f} mm^3 "
            f"overhang_ratio={aud['overhang']['overhang_face_ratio']:.4f} "
            f"p05_wall={aud['wall_thickness']['p05_wall_thickness_mm']:.2f} mm"
        )
    return 0 if report.get("ok") else 1


def _handle_simready(args: argparse.Namespace) -> int:
    from o3d.domains.d6_cad_sim import simready_pipeline

    input_path = args.input or args.input_pos
    if not input_path:
        print("Error: input mesh path is required", file=sys.stderr)
        return 2

    explicit_any = bool(args.export_usd) or bool(args.export_urdf)
    do_usd = bool(args.export_usd) if explicit_any else True
    do_urdf = bool(args.export_urdf) if explicit_any else True

    try:
        report = simready_pipeline(
            input_path=input_path,
            out_dir=args.out,
            asset_name=args.name or Path(input_path).stem,
            material=args.material,
            unit_scale=args.unit_scale,
            coacd_threshold=args.coacd_threshold,
            max_convex_hull=args.max_hulls,
            export_usd=do_usd,
            export_urdf=do_urdf,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"SimReady Export: {report['asset_name']} | material={report['material']} "
            f"mass={report['total_mass_kg']:.4f} kg hulls={report['total_convex_hulls']}"
        )
        if report.get("usd"):
            print(f"  USDA: {report['usd']['usda_path']}")
            if report["usd"].get("usdc_path"):
                print(f"  USDC: {report['usd']['usdc_path']}")
        if report.get("urdf"):
            print(f"  URDF: {report['urdf']['urdf_path']}")
    return 0 if report.get("ok") else 1


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    """Register `o3d cad` and its `generate`, `audit`, `simready` subcommands."""
    parser = subparsers.add_parser(
        "cad",
        help="Build123d STEP, manifold watertight STL/3MF, and SimReady OpenUSD/URDF export",
    )
    cad_sub = parser.add_subparsers(dest="cad_action", metavar="<action>")

    # o3d cad generate
    p_gen = cad_sub.add_parser("generate", help="Generate parametric BREP CAD, watertight STL, and SimReady USD/URDF")
    p_gen.add_argument(
        "--preset",
        choices=("planetary_gearbox", "watch_case", "flange", "custom"),
        default="planetary_gearbox",
        help="Parametric CAD assembly/part preset",
    )
    p_gen.add_argument("--out", required=True, help="Output directory for CAD and SimReady artifacts")
    p_gen.add_argument(
        "--material",
        choices=("steel", "aluminum", "titanium", "pla", "abs", "brass"),
        default="steel",
        help="Physical material preset for mass/inertia and friction",
    )
    p_gen.add_argument("--params", default=None, help="Optional JSON dict of parametric dimension overrides")
    p_gen.add_argument("--export-step", action="store_true", help="Export ISO-10303-21 .step")
    p_gen.add_argument("--export-stl", action="store_true", help="Export manifold-verified .stl")
    p_gen.add_argument("--export-3mf", action="store_true", help="Export .3mf via lib3mf")
    p_gen.add_argument("--export-glb", action="store_true", help="Export binary glTF 2.0 .glb")
    p_gen.add_argument("--export-usd", action="store_true", help="Export SimReady OpenUSD .usda/.usdc")
    p_gen.add_argument("--export-urdf", action="store_true", help="Export SimReady .urdf + CoACD collision hulls")
    p_gen.add_argument("--coacd-threshold", type=float, default=0.08, help="CoACD concavity threshold")
    p_gen.add_argument("--max-hulls", type=int, default=12, help="Maximum CoACD convex hulls per link")
    p_gen.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_gen.set_defaults(func=_handle_generate)

    # o3d cad audit
    p_aud = cad_sub.add_parser("audit", help="Audit an STL/mesh for watertightness, overhangs, and wall thickness")
    p_aud.add_argument("input_pos", nargs="?", default=None, help="Input STL/mesh file path")
    p_aud.add_argument("--input", dest="input", default=None, help="Input STL/mesh file path")
    p_aud.add_argument("--repair", action="store_true", help="Repair via manifold3d and export verified STL + 3MF")
    p_aud.add_argument("--out", default=None, help="Output directory for repaired artifacts")
    p_aud.add_argument("--overhang-angle", type=float, default=45.0, help="Overhang threshold in degrees")
    p_aud.add_argument("--min-wall", type=float, default=0.8, help="Minimum printable wall thickness in mm")
    p_aud.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_aud.set_defaults(func=_handle_audit)

    # o3d cad simready
    p_sim = cad_sub.add_parser("simready", help="Convert a mesh into SimReady OpenUSD + URDF with CoACD hulls")
    p_sim.add_argument("input_pos", nargs="?", default=None, help="Input mesh file path")
    p_sim.add_argument("--input", dest="input", default=None, help="Input mesh file path")
    p_sim.add_argument("--out", required=True, help="Output directory for USD/URDF bundle")
    p_sim.add_argument("--name", default=None, help="Asset name override")
    p_sim.add_argument(
        "--material",
        choices=("steel", "aluminum", "titanium", "pla", "abs", "brass"),
        default="steel",
        help="Physical material preset",
    )
    p_sim.add_argument("--unit-scale", type=float, default=0.001, help="Scale factor from input units to meters")
    p_sim.add_argument("--coacd-threshold", type=float, default=0.08, help="CoACD concavity threshold")
    p_sim.add_argument("--max-hulls", type=int, default=12, help="Maximum CoACD convex hulls")
    p_sim.add_argument("--export-usd", action="store_true", help="Export OpenUSD .usda/.usdc")
    p_sim.add_argument("--export-urdf", action="store_true", help="Export URDF .urdf")
    p_sim.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_sim.set_defaults(func=_handle_simready)

    def _cad_help(_args: argparse.Namespace) -> int:
        parser.print_help()
        return 0

    parser.set_defaults(func=_cad_help)
    return parser
