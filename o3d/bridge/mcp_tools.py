"""MCP tool descriptors for `o3d.bridge`."""

from __future__ import annotations

from typing import Any

from o3d.bridge.chiaki import export_to_chiaki, import_from_chiaki


def register_mcp_tools(server: Any) -> None:
    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_bridge_to_chiaki",
            description="Export Omni3D PNG/EXR plates, Y-up GLB, 48kHz WAV, and credits into a /chiaki project.",
            handler=export_to_chiaki,
            schema={
                "type": "object",
                "properties": {
                    "chiaki_project_dir": {"type": "string"},
                    "shot_id": {"type": "string"},
                    "frames_dir": {"type": "string"},
                    "glb_path": {"type": "string"},
                    "wav_path": {"type": "string"},
                },
                "required": ["chiaki_project_dir", "shot_id"],
            },
        )
        server.register_tool(
            name="o3d_bridge_from_chiaki",
            description="Import /chiaki RGBA cutouts, 16-bit depth maps, and cues.csv into an Omni3D scene spec.",
            handler=import_from_chiaki,
            schema={
                "type": "object",
                "properties": {
                    "out_spec_path": {"type": "string"},
                    "cutout_pngs": {"type": "array", "items": {"type": "string"}},
                    "depth_maps": {"type": "array", "items": {"type": "string"}},
                    "cues_csv": {"type": "string"},
                },
                "required": ["out_spec_path"],
            },
        )
