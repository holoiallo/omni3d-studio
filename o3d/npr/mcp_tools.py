"""MCP tool descriptors for `o3d.npr`."""

from __future__ import annotations

from typing import Any

from o3d.npr.pipeline import build_npr_spec, render_npr_shot

__all__ = ["register_mcp_tools"]


def register_mcp_tools(server: Any) -> None:
    def _tool_build(
        out_dir: str,
        prompt: str = "",
        preset: str = "spiderverse_mograph",
        duration_s: float = 8.0,
        char_fps: int = 12,
        cam_fps: int = 24,
        bpm: float = 120.0,
        audio_wav: str | None = None,
    ) -> dict[str, Any]:
        return build_npr_spec(
            prompt,
            preset=preset,
            out_dir=out_dir,
            duration_s=duration_s,
            fps=cam_fps,
            char_fps=char_fps,
            cam_fps=cam_fps,
            bpm=bpm,
            audio_wav=audio_wav,
        )

    def _tool_render(
        out_dir: str,
        prompt: str = "",
        preset: str = "spiderverse_mograph",
        duration_s: float = 8.0,
        char_fps: int = 12,
        cam_fps: int = 24,
        bpm: float = 120.0,
        audio_wav: str | None = None,
    ) -> dict[str, Any]:
        return render_npr_shot(
            out_dir=out_dir,
            prompt=prompt,
            preset=preset,
            duration_s=duration_s,
            fps=cam_fps,
            char_fps=char_fps,
            cam_fps=cam_fps,
            bpm=bpm,
            audio_wav=audio_wav,
        )

    def _tool_envelope(wav_path: str, fps: int = 24) -> dict[str, Any]:
        from o3d.npr.audio import detect_beats, extract_audio_envelope

        return {
            "envelope": extract_audio_envelope(wav_path, fps=fps),
            "beats": detect_beats(wav_path, fps=fps),
        }

    def _tool_char_route(prompt: str) -> dict[str, Any]:
        from o3d.npr.character_router import route_npr_character_shot

        return route_npr_character_shot(prompt)

    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_npr_char_route",
            description="Route a 3D NPR character animation shot across FlowHMR/HY-Motion, Popreq 2s facial bus, and 3-tier physics (incl. libuipc CUDA).",
            handler=_tool_char_route,
            schema={
                "type": "object",
                "properties": {"prompt": {"type": "string"}},
                "required": ["prompt"],
            },
        )
        server.register_tool(
            name="o3d_npr_build",
            description=(
                "Build a deterministic D5 MoGraph / stylized-NPR scene specification "
                "(spiderverse_mograph | kuwahara_halftone | popreq_vrm_anime), optionally audio-reactive."
            ),
            handler=_tool_build,
            schema={
                "type": "object",
                "properties": {
                    "out_dir": {"type": "string"},
                    "prompt": {"type": "string"},
                    "preset": {
                        "type": "string",
                        "enum": ["spiderverse_mograph", "kuwahara_halftone", "popreq_vrm_anime"],
                        "default": "popreq_vrm_anime",
                    },
                    "duration_s": {"type": "number", "default": 8.0},
                    "char_fps": {"type": "integer", "default": 12},
                    "cam_fps": {"type": "integer", "default": 24},
                    "bpm": {"type": "number", "default": 120.0},
                    "audio_wav": {"type": "string"},
                },
                "required": ["out_dir"],
            },
        )
        server.register_tool(
            name="o3d_npr_render",
            description="Render a D5 MoGraph/NPR shot through the isolated Blender bridge.",
            handler=_tool_render,
            schema={
                "type": "object",
                "properties": {
                    "out_dir": {"type": "string"},
                    "prompt": {"type": "string"},
                    "preset": {
                        "type": "string",
                        "enum": ["spiderverse_mograph", "kuwahara_halftone", "popreq_vrm_anime"],
                        "default": "popreq_vrm_anime",
                    },
                    "duration_s": {"type": "number", "default": 8.0},
                    "char_fps": {"type": "integer", "default": 12},
                    "cam_fps": {"type": "integer", "default": 24},
                    "bpm": {"type": "number", "default": 120.0},
                    "audio_wav": {"type": "string"},
                },
                "required": ["out_dir"],
            },
        )
        server.register_tool(
            name="o3d_npr_audio_envelope",
            description="Extract a per-frame audio envelope and beat grid from a WAV file.",
            handler=_tool_envelope,
            schema={
                "type": "object",
                "properties": {
                    "wav_path": {"type": "string"},
                    "fps": {"type": "integer", "default": 24},
                },
                "required": ["wav_path"],
            },
        )
