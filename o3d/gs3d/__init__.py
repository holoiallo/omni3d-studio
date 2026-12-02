"""Omni3D Studio M4 — 3D Gaussian Splatting, GLB delivery & WebGPU showrooms."""

from __future__ import annotations

from typing import Any

__all__ = [
    "generate_procedural_splat_ply",
    "build_webgpu_showroom",
    "verify_webgpu_first_paint",
    "register_cli",
    "register_mcp_tools",
]


def __getattr__(name: str) -> Any:
    if name in (
        "generate_procedural_splat_ply",
        "build_webgpu_showroom",
        "verify_webgpu_first_paint",
    ):
        from o3d.gs3d import pipeline

        return getattr(pipeline, name)
    if name == "register_cli":
        from o3d.gs3d.cli import register_cli

        return register_cli
    if name == "register_mcp_tools":
        from o3d.gs3d.mcp_tools import register_mcp_tools

        return register_mcp_tools
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
