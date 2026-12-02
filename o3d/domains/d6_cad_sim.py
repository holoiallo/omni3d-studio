"""Domain D6 orchestrator: Parametric CAD (`build123d`) + Manifold 3D Print (`manifold3d`) + SimReady (`coacd`/`pxr`/URDF)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from o3d.cad.mesh_hygiene import audit_mesh, export_3mf, export_verified_stl, repair_to_manifold
from o3d.cad.parametric import generate_cad_preset
from o3d.cad.simready import export_simready_bundle


def run_cad_pipeline(
    preset: str = "planetary_gearbox",
    out_dir: Path | str = "cad_output",
    *,
    material: str = "steel",
    params: dict[str, Any] | None = None,
    export_step: bool = True,
    export_stl: bool = True,
    export_3mf_flag: bool = True,
    export_glb: bool = True,
    export_usd: bool = True,
    export_urdf: bool = True,
    coacd_threshold: float = 0.08,
    max_convex_hull: int = 12,
    overhang_angle_deg: float = 45.0,
    min_wall_mm: float = 0.8,
) -> dict[str, Any]:
    """Execute the full D6 CAD -> Watertight Print -> SimReady USD/URDF pipeline."""
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    need_mesh = bool(export_stl or export_3mf_flag or export_usd or export_urdf)
    cad_res = generate_cad_preset(
        preset=preset,
        out_dir=out,
        params=params,
        export_step=export_step,
        export_stl=need_mesh,
        export_glb=export_glb,
        export_parts_stl=need_mesh,
    )

    artifacts: dict[str, Any] = {
        "step": cad_res.step_path,
        "glb": cad_res.glb_path,
        "stl": None,
        "threemf": None,
        "usda": None,
        "usdc": None,
        "urdf": None,
    }

    stl_report: dict[str, Any] | None = None
    threemf_report: dict[str, Any] | None = None
    repaired_mesh = None

    if need_mesh:
        part_stl_list = [p.stl_path for p in cad_res.parts if p.stl_path]
        repaired_mesh = repair_to_manifold(
            cad_res.stl_path,
            part_paths=part_stl_list if part_stl_list else None,
        )

        # Clean up raw intermediate STL if we write the verified canonical STL
        verified_stl_path = out / f"{cad_res.name}.stl"
        if export_stl:
            stl_report = export_verified_stl(repaired_mesh, verified_stl_path)
            stl_report = audit_mesh(
                verified_stl_path,
                overhang_angle_deg=overhang_angle_deg,
                min_wall_mm=min_wall_mm,
            )
            stl_report["stl_path"] = str(verified_stl_path)
            stl_report["bytes"] = int(verified_stl_path.stat().st_size)
            artifacts["stl"] = str(verified_stl_path)

            if cad_res.stl_path and Path(cad_res.stl_path).resolve() != verified_stl_path.resolve():
                try:
                    Path(cad_res.stl_path).unlink(missing_ok=True)
                except OSError:
                    pass

        if export_3mf_flag:
            threemf_path = out / f"{cad_res.name}.3mf"
            threemf_report = export_3mf(repaired_mesh, threemf_path, part_name=cad_res.name)
            artifacts["threemf"] = threemf_report["threemf_path"]

    simready_report: dict[str, Any] | None = None
    if export_usd or export_urdf:
        sim_parts: list[dict[str, Any]] = []
        for p in cad_res.parts:
            if not p.stl_path:
                continue
            part_manifold = repair_to_manifold(p.stl_path)
            sim_parts.append(
                {
                    "name": p.name,
                    "role": p.role,
                    "mesh": part_manifold,
                    "parent": p.parent,
                    "joint_type": p.joint_type,
                    "joint_origin_mm": p.joint_origin_mm,
                    "joint_axis": p.joint_axis,
                    "joint_limits": p.joint_limits,
                    "joint_damping": p.joint_damping,
                    "joint_friction": p.joint_friction,
                    "color_rgba": p.color_rgba,
                }
            )

        simready_report = export_simready_bundle(
            sim_parts if sim_parts else repaired_mesh,
            out_dir=out / "simready",
            asset_name=cad_res.name,
            material=material,
            unit_scale=0.001,
            coacd_threshold=coacd_threshold,
            max_convex_hull=max_convex_hull,
            export_usd=export_usd,
            export_urdf=export_urdf,
        )
        if simready_report.get("usd"):
            artifacts["usda"] = simready_report["usd"].get("usda_path")
            artifacts["usdc"] = simready_report["usd"].get("usdc_path")
        if simready_report.get("urdf"):
            artifacts["urdf"] = simready_report["urdf"].get("urdf_path")

    step_bytes = int(Path(cad_res.step_path).stat().st_size) if cad_res.step_path and Path(cad_res.step_path).is_file() else 0
    glb_bytes = int(Path(cad_res.glb_path).stat().st_size) if cad_res.glb_path and Path(cad_res.glb_path).is_file() else 0

    manifest: dict[str, Any] = {
        "ok": bool(
            (stl_report["printable_ok"] if stl_report else True)
            and (simready_report["ok"] if simready_report else True)
        ),
        "domain": "D6_CAD_SIM",
        "preset": cad_res.preset,
        "asset_name": cad_res.name,
        "material": material,
        "out_dir": str(out),
        "artifacts": artifacts,
        "cad": {
            **cad_res.to_dict(),
            "step_bytes": step_bytes,
            "glb_bytes": glb_bytes,
        },
        "mesh_hygiene": stl_report,
        "threemf": threemf_report,
        "simready": simready_report,
    }

    manifest_path = out / "cad_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def audit_stl_pipeline(
    input_path: Path | str,
    *,
    repair: bool = False,
    out_dir: Path | str | None = None,
    overhang_angle_deg: float = 45.0,
    min_wall_mm: float = 0.8,
) -> dict[str, Any]:
    """Audit an STL/mesh file and optionally repair it to a verified watertight STL + 3MF."""
    src = Path(input_path).resolve()
    before = audit_mesh(src, overhang_angle_deg=overhang_angle_deg, min_wall_mm=min_wall_mm)
    result: dict[str, Any] = {
        "ok": before["printable_ok"],
        "input_path": str(src),
        "audit": before,
        "repaired": False,
    }

    if repair:
        target_dir = Path(out_dir).resolve() if out_dir else src.parent
        target_dir.mkdir(parents=True, exist_ok=True)
        repaired_mesh = repair_to_manifold(src)
        rep_stl = target_dir / f"{src.stem}_repaired.stl"
        rep_3mf = target_dir / f"{src.stem}_repaired.3mf"
        export_verified_stl(repaired_mesh, rep_stl)
        after = audit_mesh(rep_stl, overhang_angle_deg=overhang_angle_deg, min_wall_mm=min_wall_mm)
        after["stl_path"] = str(rep_stl)
        after["bytes"] = int(rep_stl.stat().st_size)
        tmf = export_3mf(repaired_mesh, rep_3mf, part_name=src.stem)

        result["ok"] = after["printable_ok"]
        result["repaired"] = True
        result["repaired_stl_path"] = str(rep_stl)
        result["repaired_3mf_path"] = tmf["threemf_path"]
        result["audit_after_repair"] = after

    return result


def simready_pipeline(
    input_path: Path | str,
    out_dir: Path | str,
    *,
    asset_name: str | None = None,
    material: str = "steel",
    unit_scale: float = 0.001,
    coacd_threshold: float = 0.08,
    max_convex_hull: int = 12,
    export_usd: bool = True,
    export_urdf: bool = True,
) -> dict[str, Any]:
    """Convert any STL/OBJ/GLB mesh into a watertight SimReady OpenUSD + URDF asset."""
    src = Path(input_path).resolve()
    name = asset_name or src.stem
    repaired = repair_to_manifold(src)
    return export_simready_bundle(
        repaired,
        out_dir=out_dir,
        asset_name=name,
        material=material,
        unit_scale=unit_scale,
        coacd_threshold=coacd_threshold,
        max_convex_hull=max_convex_hull,
        export_usd=export_usd,
        export_urdf=export_urdf,
    )
