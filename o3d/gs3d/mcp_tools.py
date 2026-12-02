"""MCP tool descriptors for `o3d.gs3d`."""

from __future__ import annotations

from typing import Any

from o3d.gs3d.pipeline import (
    build_webgpu_showroom,
    generate_procedural_splat_ply,
    verify_webgpu_first_paint,
)


def register_mcp_tools(server: Any) -> None:
    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_gs3d_build_showroom",
            description="Build a self-contained offline WebGPU/3DGS interactive showroom.",
            handler=build_webgpu_showroom,
            schema={
                "type": "object",
                "properties": {
                    "out_dir": {"type": "string"},
                    "title": {"type": "string", "default": "Omni3D Showroom"},
                    "glb_path": {"type": "string"},
                    "ply_path": {"type": "string"},
                },
                "required": ["out_dir"],
            },
        )
        server.register_tool(
            name="o3d_gs3d_verify_webgpu",
            description="Measure real headless Chromium first-paint time (<3s) and console errors for a showroom.",
            handler=verify_webgpu_first_paint,
            schema={
                "type": "object",
                "properties": {
                    "showroom_dir": {"type": "string"},
                    "max_seconds": {"type": "number", "default": 3.0},
                },
                "required": ["showroom_dir"],
            },
        )
        server.register_tool(
            name="o3d_gs3d_generate_ply",
            description="Generate a deterministic standard 3DGS .ply splat cloud.",
            handler=generate_procedural_splat_ply,
            schema={
                "type": "object",
                "properties": {
                    "out_ply": {"type": "string"},
                    "count": {"type": "integer", "default": 4096},
                },
                "required": ["out_ply"],
            },
        )
