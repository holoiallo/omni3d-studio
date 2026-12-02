"""CLI subcommand registration for `o3d foundry`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from o3d.foundry.pipeline import (
    AI3D_BACKENDS,
    COMMERCIAL_BACKENDS,
    FoundryError,
    compress_glb_gltfpack,
    foundry_status,
    generate_asset,
    normalize_mesh_trimesh,
    unwrap_uv_xatlas,
)

RETOPO_BRIDGE = Path("bridges") / "blender" / "normalizer_and_baker.py"


def _emit(payload: dict[str, Any], as_json: bool, human: str) -> int:
    print(json.dumps(payload, indent=2) if as_json else human)
    return 0 if payload.get("ok", True) else 2


def _cmd_gen_asset(args: argparse.Namespace) -> int:
    try:
        result = generate_asset(
            args.prompt,
            args.out,
            backend=args.backend,
            target_height_m=args.height,
            params={"primitive": args.primitive},
        )
    except FoundryError as exc:
        return _emit(exc.to_dict(), args.json, f"Error: {exc.message}")
    return _emit(
        result,
        args.json,
        f"Generated {result['out_path']} via {result['resolved_backend']} ({result['size_bytes']} bytes)",
    )


def _cmd_normalize(args: argparse.Namespace) -> int:
    try:
        result = normalize_mesh_trimesh(
            args.input,
            args.out,
            target_height_m=args.height,
            pivot_json=args.pivot_json,
        )
    except FoundryError as exc:
        return _emit(exc.to_dict(), args.json, f"Error: {exc.message}")
    return _emit(
        result,
        args.json,
        f"Normalized {result['out_path']} (Z-up, {result['final_height_m']}m, "
        f"{result['hinge_count']} hinge pivot(s) -> {result['pivot_json']})",
    )


def _cmd_unwrap(args: argparse.Namespace) -> int:
    try:
        result = unwrap_uv_xatlas(args.input, args.out, margin_px=args.margin)
    except FoundryError as exc:
        return _emit(exc.to_dict(), args.json, f"Error: {exc.message}")
    return _emit(
        result,
        args.json,
        f"Unwrapped {result['out_path']} ({result['chart_count']} charts, "
        f"{result['uv_overlap_pct']}% overlap, {result['vertex_count']} verts)",
    )


def _cmd_compress(args: argparse.Namespace) -> int:
    try:
        result = compress_glb_gltfpack(args.input, args.out)
    except FoundryError as exc:
        return _emit(exc.to_dict(), args.json, f"Error: {exc.message}")
    return _emit(
        result,
        args.json,
        f"Compressed {result['out_glb']} ({result['bytes_before']} -> {result['bytes_after']} bytes, "
        f"-{result['reduction_pct']}%)",
    )


def _cmd_retopo_bake(args: argparse.Namespace) -> int:
    bridge = Path(args.bridge_script).expanduser().resolve() if args.bridge_script else None
    if bridge is None:
        from o3d.config import get_config

        bridge = Path(get_config(probe_blender=False).repo_root) / RETOPO_BRIDGE
    if not bridge.is_file():
        payload = {
            "ok": False,
            "error": "FOUNDRY_BRIDGE_MISSING",
            "message": f"Retopo/bake bridge script not found: {bridge}",
            "hint": "Provide --bridge-script or install the bridges/blender stage.",
        }
        return _emit(payload, args.json, f"Error: {payload['message']}")

    from o3d.core.blender_runner import BlenderJobError, run_blender_job

    params: dict[str, Any] = {
        "high_poly": str(Path(args.high).expanduser().resolve()) if args.high else None,
        "low_poly": str(Path(args.input).expanduser().resolve()),
        "target_tris": args.target_tris,
        "bake_resolution": args.bake_resolution,
        "samples": args.samples,
    }
    try:
        result = run_blender_job(
            bridge,
            "retopo_bake",
            params=params,
            scene_path=None,
            output_dir=args.out,
            timeout=args.timeout,
            label="foundry:retopo_bake",
        )
    except (BlenderJobError, FileNotFoundError) as exc:
        return _emit(
            {"ok": False, "error": "FOUNDRY_RETOPO_FAILED", "message": str(exc)},
            args.json,
            f"Error: {exc}",
        )
    return _emit(
        result,
        args.json,
        f"Retopo/bake complete -> {result.get('artifacts', {})}",
    )


def _cmd_status(args: argparse.Namespace) -> int:
    result = foundry_status()
    if args.json:
        return _emit(result, True, "")
    lines = [
        "Omni3D Foundry status",
        f"  available: {', '.join(result['available_backends']) or '(none)'}",
        f"  gltfpack: {result['tools']['gltfpack'] or 'not found'}",
        "  backends:",
    ]
    for name, spec in result["backends"].items():
        flag = "ok " if spec["available"] else "-- "
        lines.append(f"    {flag}{name:<20} [{spec['kind']}] {spec['help']}")
    lines.append("  dependencies: " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in result["dependencies"].items()))
    print("\n".join(lines))
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "foundry",
        help="AI-3D generation, mesh normalization, UV unwrap, retopo/bake, GLB compression",
    )
    sub = parser.add_subparsers(dest="foundry_cmd", metavar="<action>")

    p_gen = sub.add_parser("gen-asset", help="Generate a 3D asset via an AI-3D backend (or procedural fallback)")
    p_gen.add_argument("prompt", help="Text prompt describing the asset")
    p_gen.add_argument("--backend", default="procedural_fallback",
                       help="|".join(list(AI3D_BACKENDS) + list(COMMERCIAL_BACKENDS)))
    p_gen.add_argument("--primitive", default="box", help="Fallback primitive: box|sphere|cylinder")
    p_gen.add_argument("--height", type=float, default=None, help="Metric target height in meters")
    p_gen.add_argument("--out", required=True, help="Output mesh path (.glb/.obj/.stl)")
    p_gen.add_argument("--json", action="store_true")
    p_gen.set_defaults(func=_cmd_gen_asset)

    p_norm = sub.add_parser("normalize", help="Y-up->Z-up, metric scaling, OBB PCA + hinge pivot JSON")
    p_norm.add_argument("input", help="Input mesh path")
    p_norm.add_argument("--out", required=True, help="Output mesh path")
    p_norm.add_argument("--height", type=float, default=None, help="Metric target height in meters")
    p_norm.add_argument("--pivot-json", default=None, help="Hinge pivot JSON output path")
    p_norm.add_argument("--json", action="store_true")
    p_norm.set_defaults(func=_cmd_normalize)

    p_uv = sub.add_parser("unwrap-uv", help="xatlas UV unwrap with overlap/chart validation")
    p_uv.add_argument("input", help="Input mesh path")
    p_uv.add_argument("--out", required=True, help="Output .obj/.glb/.gltf path")
    p_uv.add_argument("--margin", type=int, default=8, help="UV padding in pixels (default 8)")
    p_uv.add_argument("--json", action="store_true")
    p_uv.set_defaults(func=_cmd_unwrap)

    p_cmp = sub.add_parser("compress", help="Compress a GLB with gltfpack (Meshopt)")
    p_cmp.add_argument("input", help="Input .glb/.gltf path")
    p_cmp.add_argument("--out", default=None, help="Output .glb path")
    p_cmp.add_argument("--json", action="store_true")
    p_cmp.set_defaults(func=_cmd_compress)

    p_rb = sub.add_parser("retopo-bake", help="Quad retopology + PBR cage bake via isolated Blender job")
    p_rb.add_argument("input", help="Low-poly / base mesh path")
    p_rb.add_argument("--high", default=None, help="Optional high-poly source mesh for cage baking")
    p_rb.add_argument("--target-tris", type=int, default=5000)
    p_rb.add_argument("--bake-resolution", type=int, default=2048)
    p_rb.add_argument("--samples", type=int, default=64)
    p_rb.add_argument("--timeout", type=float, default=1800.0)
    p_rb.add_argument("--out", default=None, help="Output directory for job artifacts")
    p_rb.add_argument("--bridge-script", default=None, help="Override normalizer_and_baker.py path")
    p_rb.add_argument("--json", action="store_true")
    p_rb.set_defaults(func=_cmd_retopo_bake)

    p_status = sub.add_parser("status", help="Report backend availability, dependencies, and tools")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=_cmd_status)

    return parser
