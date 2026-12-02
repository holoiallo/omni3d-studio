"""Omni3D Studio M4 — MoGraph cloner, stylized NPR & kinetic motion graphics."""

from __future__ import annotations

from typing import Any

__all__ = [
    "NPR_PRESETS",
    "build_npr_spec",
    "render_npr_shot",
    "extract_audio_envelope",
    "detect_beats",
    "register_cli",
    "register_mcp_tools",
]


def __getattr__(name: str) -> Any:
    if name in ("NPR_PRESETS", "build_npr_spec", "render_npr_shot"):
        from o3d.npr import pipeline

        return getattr(pipeline, name)
    if name in ("extract_audio_envelope", "detect_beats"):
        from o3d.npr import audio

        return getattr(audio, name)
    if name == "register_cli":
        from o3d.npr.cli import register_cli

        return register_cli
    if name == "register_mcp_tools":
        from o3d.npr.mcp_tools import register_mcp_tools

        return register_mcp_tools
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
