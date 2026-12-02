"""MCP tool descriptors for `o3d.foundry`."""

from __future__ import annotations

from typing import Any

from o3d.foundry.pipeline import foundry_status, unwrap_uv_xatlas


def register_mcp_tools(server: Any) -> None:
    def _tool_status(backend: str | None = None) -> dict[str, Any]:
        report = foundry_status()
        if backend:
            report["requested"] = backend
            report["requested_spec"] = report["backends"].get(backend)
        return report

    def _tool_unwrap(mesh_path: str, out_path: str, margin_px: int = 8) -> dict[str, Any]:
        return unwrap_uv_xatlas(mesh_path, out_path, margin_px=margin_px)

    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_foundry_status",
            description=(
                "Report AI-3D backend availability (partcrafter/triposg/hunyuan3d/trellis/procedural_fallback "
                "plus meshy/rodin/tripo env-gated slots), optional mesh dependencies, and gltfpack tool path."
            ),
            handler=_tool_status,
            schema={
                "type": "object",
                "properties": {"backend": {"type": "string", "description": "Optional backend name to inspect"}},
            },
        )
        server.register_tool(
            name="o3d_foundry_unwrap_uv",
            description="Unwrap mesh UVs with xatlas into .obj/.glb and report uv_overlap_pct, chart count, vertex count.",
            handler=_tool_unwrap,
            schema={
                "type": "object",
                "properties": {
                    "mesh_path": {"type": "string"},
                    "out_path": {"type": "string"},
                    "margin_px": {"type": "integer", "default": 8},
                },
                "required": ["mesh_path", "out_path"],
            },
        )
