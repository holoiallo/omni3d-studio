"""MCP tool descriptors for `o3d.motion`."""

from __future__ import annotations

from typing import Any

from o3d.motion.pipeline import (
    analytic_ik_foot_lock,
    generate_walk_bvh,
    run_rhubarb_lipsync,
)


def register_mcp_tools(server: Any) -> None:
    def _tool_lipsync(wav_path: str, out_json: str, dialog_text: str = "") -> dict[str, Any]:
        return run_rhubarb_lipsync(
            wav_path, out_json, dialog_text=dialog_text or None
        )

    def _tool_foot_lock(
        positions_xyz: list[list[float]],
        ground_z: float = 0.0,
        vel_thresh_m_s: float = 0.18,
        fps: float = 24.0,
    ) -> dict[str, Any]:
        import numpy as np

        corrected, report = analytic_ik_foot_lock(
            np.asarray(positions_xyz, dtype=np.float64),
            ground_z=ground_z,
            vel_thresh_m_s=vel_thresh_m_s,
            fps=fps,
        )
        report["corrected_positions"] = corrected.tolist()
        return report

    def _tool_gen_bvh(out_bvh: str, frames: int = 72, fps: float = 24.0) -> dict[str, Any]:
        return generate_walk_bvh(out_bvh, frames=frames, fps=fps)

    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_motion_lipsync",
            description="Run Rhubarb lip-sync on a WAV and return viseme cues (A..H, X) with timestamps.",
            handler=_tool_lipsync,
            schema={
                "type": "object",
                "properties": {
                    "wav_path": {"type": "string"},
                    "out_json": {"type": "string"},
                    "dialog_text": {"type": "string", "default": ""},
                },
                "required": ["wav_path", "out_json"],
            },
        )
        server.register_tool(
            name="o3d_motion_foot_lock",
            description="Analytic stance detection and IK foot pinning; returns corrected trajectory and max_slide_cm (< 1.0 cm).",
            handler=_tool_foot_lock,
            schema={
                "type": "object",
                "properties": {
                    "positions_xyz": {
                        "type": "array",
                        "items": {"type": "array", "items": {"type": "number"}},
                        "description": "Foot trajectory (N x 3) in meters",
                    },
                    "ground_z": {"type": "number", "default": 0.0},
                    "vel_thresh_m_s": {"type": "number", "default": 0.18},
                    "fps": {"type": "number", "default": 24.0},
                },
                "required": ["positions_xyz"],
            },
        )
        server.register_tool(
            name="o3d_motion_gen_bvh",
            description="Generate a clean, valid BVH walk cycle for zero-dependency motion testing.",
            handler=_tool_gen_bvh,
            schema={
                "type": "object",
                "properties": {
                    "out_bvh": {"type": "string"},
                    "frames": {"type": "integer", "default": 72},
                    "fps": {"type": "number", "default": 24.0},
                },
                "required": ["out_bvh"],
            },
        )
