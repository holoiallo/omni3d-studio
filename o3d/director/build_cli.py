"""Scene builder orchestrator (`o3d build`) bridging spec.json -> Blender scene_builder + spatial_bvh_solver."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from o3d.config import get_config
from o3d.core.blender_runner import BlenderJobError, run_blender_job


def _resolve_hub_specs_in_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Lazily resolve any `hub_assets` / `hub_hdri` / `hub_ground_material` entries via `o3d hub`."""
    has_hub_req = any(k in spec for k in ("hub_assets", "hub_hdri", "hub_ground_material"))
    manifest_assets = (spec.get("asset_manifest") or {}).get("assets") or []
    manifest_hub = [a for a in manifest_assets if isinstance(a, dict) and a.get("hub_provider") and a.get("hub_id")]
    if not has_hub_req and not manifest_hub:
        return spec

    from o3d.hub.providers import HubRuntime

    runtime = HubRuntime()
    resolved = dict(spec)
    hub_bundle: dict[str, Any] = {"hdri": None, "ground_material": None, "models": [], "volumes": []}

    hdri_req = spec.get("hub_hdri")
    if isinstance(hdri_req, dict) and hdri_req.get("asset_id"):
        dl = runtime.fetch_asset(
            asset_id=str(hdri_req["asset_id"]),
            domain="hdri",
            provider=hdri_req.get("provider"),
            res=str(hdri_req.get("res", "2k")),
        )
        hub_bundle["hdri"] = {
            "path": dl.cache_path or dl.path,
            "strength": float(hdri_req.get("strength", 1.0)),
            "rotation_deg": float(hdri_req.get("rotation_deg", 0.0)),
            "license": dl.license,
            "author": dl.author,
        }

    mat_req = spec.get("hub_ground_material")
    if isinstance(mat_req, dict) and mat_req.get("asset_id"):
        dl = runtime.fetch_asset(
            asset_id=str(mat_req["asset_id"]),
            domain="materials",
            provider=mat_req.get("provider"),
            res=str(mat_req.get("res", "1k")),
        )
        hub_bundle["ground_material"] = {
            "path": dl.cache_path or dl.path,
            "pbr_maps": dict(dl.pbr_maps),
            "paired_textures": list(dl.paired_textures),
            "uv_scale": float(mat_req.get("uv_scale", 4.0)),
            "license": dl.license,
            "author": dl.author,
        }

    items_to_fetch = list(spec.get("hub_assets") or []) + [
        {
            "provider": a["hub_provider"],
            "asset_id": a["hub_id"],
            "domain": a.get("hub_domain", "models"),
            "res": a.get("res", "2k"),
            "name": a.get("name") or a["hub_id"],
            "location": a.get("location", [0.0, 0.0, 0.0]),
            "rotation_deg": a.get("rotation_deg", [0.0, 0.0, 0.0]),
            "target_height_m": a.get("target_height_m"),
            "role": a.get("role", "prop"),
        }
        for a in manifest_hub
    ]

    for item in items_to_fetch:
        if not isinstance(item, dict):
            continue
        local_path = item.get("local_path")
        if local_path:
            lp = Path(str(local_path)).expanduser().resolve()
            if not lp.is_file():
                raise FileNotFoundError(f"Declared local_path asset not found: {lp}")
            entry = {**item, "path": str(lp)}
        else:
            dom = str(item.get("domain", "models"))
            dl = runtime.fetch_asset(
                asset_id=str(item["asset_id"]),
                domain=dom,
                provider=item.get("provider"),
                res=str(item.get("res", "2k")),
            )
            entry = {
                **item,
                "path": dl.cache_path or dl.path,
                "pbr_maps": dict(dl.pbr_maps),
                "paired_textures": list(dl.paired_textures),
                "license": dl.license,
                "author": dl.author,
            }
        if str(entry.get("domain", "")).lower() == "vdb" or str(entry["path"]).lower().endswith(".vdb"):
            hub_bundle["volumes"].append(entry)
        else:
            hub_bundle["models"].append(entry)

    resolved["_resolved_hub"] = hub_bundle
    return resolved


def build_scene(
    spec_path: str | Path,
    *,
    out_dir: str | Path | None = None,
    scene_out: str | Path | None = None,
    skip_bvh: bool = False,
    blender_exe: str | Path | None = None,
    timeout: float = 600.0,
) -> dict[str, Any]:
    """Build a `.blend` scene from `spec.json` via Blender bridge scripts.

    IPC Contract with `bridges/blender/scene_builder.py` (`op="build_scene"`):
      Input `job["params"]`:
        - `spec_path`: absolute path to `spec.json`
        - `spec`: parsed spec dictionary
        - `scene_out`: absolute target `.blend` path
        - `kits_dir`: absolute path to `<repo_root>/assets/kits`
        - `apply_spatial_solver`: bool (False if `--skip-bvh`)
      Expected `result.json`:
        - `ok`: bool
        - `artifacts.scene_blend`: absolute `.blend` path
        - `metrics`: object/material/light counts and `spatial_solver_applied` bool

    IPC Contract with `bridges/blender/spatial_bvh_solver.py` (`op="spatial_bvh_solve"`):
      Input `job["scene_path"]`: `.blend` emitted by `scene_builder.py`
      Input `job["params"]`:
        - `spec_path`: absolute path to `spec.json`
        - `spatial_graph`: `spec["spatial_graph"]` dictionary
        - `scene_out`: absolute output `.blend` path (saved in place)
        - `max_iterations`: int (default 12)
        - `clearance_m`: float (default 0.002)
      Expected `result.json`:
        - `ok`: bool
        - `artifacts.scene_blend`: absolute `.blend` path
        - `metrics`: solved constraints, `remaining_floating`, `remaining_interpenetrations`
    """
    src_spec = Path(spec_path).expanduser().resolve()
    if not src_spec.is_file():
        raise FileNotFoundError(f"Spec file not found: {src_spec}")

    spec = json.loads(src_spec.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        raise ValueError(f"Spec JSON must be an object: {src_spec}")
    spec = _resolve_hub_specs_in_spec(spec)

    cfg = get_config(probe_blender=False)
    repo_root = cfg.repo_root
    scene_builder_bridge = repo_root / "bridges" / "blender" / "scene_builder.py"
    bvh_solver_bridge = repo_root / "bridges" / "blender" / "spatial_bvh_solver.py"
    kits_dir = repo_root / "assets" / "kits"

    resolved_out = Path(out_dir).expanduser().resolve() if out_dir else src_spec.parent
    resolved_out.mkdir(parents=True, exist_ok=True)
    target_blend = (
        Path(scene_out).expanduser().resolve()
        if scene_out
        else (resolved_out / "scene.blend")
    )
    target_blend.parent.mkdir(parents=True, exist_ok=True)

    build_params: dict[str, Any] = {
        "spec_path": str(src_spec),
        "spec": spec,
        "scene_out": str(target_blend),
        "kits_dir": str(kits_dir),
        "apply_spatial_solver": not skip_bvh,
    }

    build_res = run_blender_job(
        scene_builder_bridge,
        "build_scene",
        params=build_params,
        output_dir=resolved_out / "build_job",
        blender_exe=blender_exe,
        timeout=timeout,
        label="blender:build_scene",
    )

    built_blend = Path(
        (build_res.get("artifacts") or {}).get("scene_blend") or target_blend
    ).expanduser().resolve()

    bvh_res: dict[str, Any] | None = None
    spatial_graph = spec.get("spatial_graph") or {}
    already_solved = bool((build_res.get("metrics") or {}).get("spatial_solver_applied", False))
    has_constraints = bool(spatial_graph.get("constraints"))

    if not skip_bvh and not already_solved and has_constraints and bvh_solver_bridge.is_file():
        bvh_params: dict[str, Any] = {
            "spec_path": str(src_spec),
            "spatial_graph": spatial_graph,
            "scene_out": str(built_blend),
            "max_iterations": 12,
            "clearance_m": 0.002,
        }
        bvh_res = run_blender_job(
            bvh_solver_bridge,
            "spatial_bvh_solve",
            params=bvh_params,
            scene_path=built_blend,
            output_dir=resolved_out / "bvh_job",
            blender_exe=blender_exe,
            timeout=timeout,
            label="blender:spatial_bvh_solve",
        )
        solved_blend = (bvh_res.get("artifacts") or {}).get("scene_blend")
        if solved_blend:
            built_blend = Path(solved_blend).expanduser().resolve()

    return {
        "ok": True,
        "spec_path": str(src_spec),
        "scene_blend": str(built_blend),
        "out_dir": str(resolved_out),
        "domain": (spec.get("project") or {}).get("domain"),
        "build_metrics": build_res.get("metrics") or {},
        "bvh_applied": bool(already_solved or (bvh_res is not None and bvh_res.get("ok"))),
        "bvh_metrics": (bvh_res or {}).get("metrics") or {},
    }


def _cmd_build(args: argparse.Namespace) -> int:
    try:
        res = build_scene(
            args.spec_json,
            out_dir=args.out,
            scene_out=args.scene_out,
            skip_bvh=bool(args.skip_bvh),
            blender_exe=args.blender,
            timeout=args.timeout,
        )
    except (FileNotFoundError, ValueError, BlenderJobError, OSError) as exc:
        err_payload = {
            "ok": False,
            "error": type(exc).__name__,
            "message": str(exc),
        }
        if args.json:
            print(json.dumps(err_payload, indent=2, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[o3d build] Scene built: {res['scene_blend']} (bvh_applied={res['bvh_applied']})")
    return 0


def register_cli(subparsers: Any) -> Any:
    """Register `o3d build` subcommand parser."""
    parser = subparsers.add_parser(
        "build",
        help="Build a Blender .blend scene from a compiled spec.json and run BVH spatial grounding",
    )
    parser.add_argument("spec_json", help="Path to compiled spec.json")
    parser.add_argument("--out", default=None, help="Output workspace directory for job artifacts and default scene.blend")
    parser.add_argument("--scene-out", default=None, help="Explicit output path for the generated .blend file")
    parser.add_argument("--skip-bvh", action="store_true", help="Skip spatial_bvh_solver.py grounding pass")
    parser.add_argument("--blender", default=None, help="Explicit Blender executable path override")
    parser.add_argument("--timeout", type=float, default=600.0, help="Subprocess timeout in seconds (default: 600)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    parser.set_defaults(func=_cmd_build)
    return parser
