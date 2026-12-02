"""Omni3D Studio M4 Parametric CAD, Watertight 3D Print & SimReady USD/URDF package."""

from __future__ import annotations

from typing import Any

__all__ = [
    "PRESETS",
    "MATERIALS",
    "generate_cad_preset",
    "audit_mesh",
    "repair_to_manifold",
    "export_verified_stl",
    "export_3mf",
    "export_simready_bundle",
    "register_cli",
    "register_mcp_tools",
]


def __getattr__(name: str) -> Any:
    if name in ("PRESETS", "generate_cad_preset"):
        from o3d.cad import parametric

        return getattr(parametric, name)
    if name in ("audit_mesh", "repair_to_manifold", "export_verified_stl", "export_3mf"):
        from o3d.cad import mesh_hygiene

        return getattr(mesh_hygiene, name)
    if name in ("MATERIALS", "export_simready_bundle"):
        from o3d.cad import simready

        return getattr(simready, name)
    if name == "register_cli":
        from o3d.cad.cli import register_cli

        return register_cli
    if name == "register_mcp_tools":
        from o3d.cad.mcp_tools import register_mcp_tools

        return register_mcp_tools
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
