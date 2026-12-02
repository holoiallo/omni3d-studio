"""MCP tool registration for Omni3D Studio M4 CAD, Watertight Print & SimReady exports."""

from __future__ import annotations

from typing import Any


def register_mcp_tools(server: Any) -> None:
    """Register `o3d_cad_generate`, `o3d_cad_audit_stl`, and `o3d_cad_export_simready`."""

    @server.tool(
        name="o3d_cad_generate",
        description=(
            "Generate a parametric build123d BREP CAD assembly or part "
            "(planetary_gearbox, watch_case, flange, custom) and export ISO-10303-21 STEP, "
            "manifold-verified watertight STL/3MF, GLB, and SimReady OpenUSD/URDF."
        ),
    )
    def o3d_cad_generate(
        preset: str = "planetary_gearbox",
        out_dir: str = "cad_output",
        material: str = "steel",
        params: dict[str, Any] | None = None,
        export_step: bool = True,
        export_stl: bool = True,
        export_3mf: bool = True,
        export_glb: bool = True,
        export_usd: bool = True,
        export_urdf: bool = True,
        coacd_threshold: float = 0.05,
        max_convex_hull: int = 16,
    ) -> dict[str, Any]:
        from o3d.domains.d6_cad_sim import run_cad_pipeline

        try:
            return run_cad_pipeline(
                preset=preset,
                out_dir=out_dir,
                material=material,
                params=params,
                export_step=export_step,
                export_stl=export_stl,
                export_3mf_flag=export_3mf,
                export_glb=export_glb,
                export_usd=export_usd,
                export_urdf=export_urdf,
                coacd_threshold=coacd_threshold,
                max_convex_hull=max_convex_hull,
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_cad_audit_stl",
        description=(
            "Audit an STL/mesh with manifold3d and trimesh for watertightness, "
            "0 non-manifold edges, consistent winding, positive volume, >45deg overhangs, "
            "and wall thickness; optionally repair and export verified STL + 3MF."
        ),
    )
    def o3d_cad_audit_stl(
        input_path: str,
        repair: bool = False,
        out_dir: str | None = None,
        overhang_angle_deg: float = 45.0,
        min_wall_mm: float = 0.8,
    ) -> dict[str, Any]:
        from o3d.domains.d6_cad_sim import audit_stl_pipeline

        try:
            return audit_stl_pipeline(
                input_path=input_path,
                repair=repair,
                out_dir=out_dir,
                overhang_angle_deg=overhang_angle_deg,
                min_wall_mm=min_wall_mm,
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_cad_export_simready",
        description=(
            "Run CoACD approximate convex decomposition, compute SI mass/CoM/3x3 inertia tensor "
            "from material density, and export genuine OpenUSD (.usda/.usdc with UsdPhysics) "
            "and URDF (.urdf) physics assets."
        ),
    )
    def o3d_cad_export_simready(
        input_path: str,
        out_dir: str,
        asset_name: str | None = None,
        material: str = "steel",
        unit_scale: float = 0.001,
        coacd_threshold: float = 0.05,
        max_convex_hull: int = 16,
        export_usd: bool = True,
        export_urdf: bool = True,
    ) -> dict[str, Any]:
        from o3d.domains.d6_cad_sim import simready_pipeline

        try:
            return simready_pipeline(
                input_path=input_path,
                out_dir=out_dir,
                asset_name=asset_name,
                material=material,
                unit_scale=unit_scale,
                coacd_threshold=coacd_threshold,
                max_convex_hull=max_convex_hull,
                export_usd=export_usd,
                export_urdf=export_urdf,
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}
