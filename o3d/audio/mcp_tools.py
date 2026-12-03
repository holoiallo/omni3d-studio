"""MCP tool descriptors for `o3d.audio` (external CC0 SFX discovery, spatial mixing, reverb & audit)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from o3d.audio.sfx_library import plan_audio_cues, search_external_sfx
from o3d.audio.spatial_foley import mux_audio_video, render_cue_sheet, synthesize_soundscape
from o3d.audio.v2a import generate_v2a_audio
from o3d.audit.checks import audit_audio_deliverable


def register_mcp_tools(server: Any) -> None:
    def _tool_search(
        query: str,
        role: str = "any",
        provider: str = "",
        limit: int = 10,
    ) -> dict[str, Any]:
        try:
            return search_external_sfx(
                query,
                role=role,
                provider=provider.strip() or None,
                limit=int(limit),
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    def _tool_plan(
        prompt: str,
        duration_s: float = 12.0,
        domain: str = "",
        out_json: str = "",
        target_lufs: float = -14.0,
    ) -> dict[str, Any]:
        try:
            sheet = plan_audio_cues(
                prompt,
                duration_s=float(duration_s),
                domain=domain.strip() or None,
                target_lufs=float(target_lufs),
            )
            if out_json.strip():
                p = Path(out_json).expanduser().resolve()
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                sheet["saved_to"] = str(p)
            return {"ok": True, **sheet}
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    def _tool_mix(
        cue_sheet_path: str,
        out_wav: str,
        target_lufs: float = -14.0,
        allow_network: bool = True,
    ) -> dict[str, Any]:
        try:
            return render_cue_sheet(
                cue_sheet_path,
                out_wav,
                resolve_hub=True,
                allow_network=bool(allow_network),
                target_lufs=float(target_lufs),
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    def _tool_render(
        out_wav: str,
        preset: str = "d1_watch",
        duration_s: float = 4.0,
        target_lufs: float = -14.0,
        prompt: str = "",
        use_hub_sfx: bool = True,
    ) -> dict[str, Any]:
        try:
            return synthesize_soundscape(
                out_wav,
                preset=preset,
                duration_s=float(duration_s),
                target_lufs=float(target_lufs),
                prompt=prompt.strip() or None,
                use_hub_sfx=bool(use_hub_sfx),
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    def _tool_mux(video_path: str, audio_path: str, out_mp4: str) -> dict[str, Any]:
        try:
            return mux_audio_video(video_path, audio_path, out_mp4)
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    def _tool_v2a(
        video_path: str,
        out_wav: str,
        prompt: str = "",
        surface: str = "",
        backend: str = "auto",
        target_lufs: float = -14.0,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        try:
            return generate_v2a_audio(
                video_path,
                out_wav,
                prompt=prompt,
                surface=surface.strip() or None,
                backend=backend,
                target_lufs=float(target_lufs),
                dry_run=bool(dry_run),
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    def _tool_audit(
        media_path: str,
        manifest_path: str = "",
        require_real_sfx: bool = True,
        target_lufs: float = -14.0,
    ) -> dict[str, Any]:
        try:
            return audit_audio_deliverable(
                media_path,
                manifest_path=manifest_path.strip() or None,
                require_real_sfx=bool(require_real_sfx),
                target_lufs=float(target_lufs),
            )
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}

    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_audio_search",
            description=(
                "Search external free keyless CC0 SFX libraries (Openverse Freesound CC0 field recordings & "
                "4,000+ CC0 SFX Pack [Kenney/Impacts/Foley/Mechanisms]) with bilingual CN/EN query translation."
            ),
            handler=_tool_search,
        )
        server.register_tool(
            name="o3d_audio_plan",
            description=(
                "Compile a 3D scene prompt & duration into a structured spatial audio_cue_sheet.json "
                "(room convolution reverb preset, ambience beds, and 3D-positioned Foley cues)."
            ),
            handler=_tool_plan,
        )
        server.register_tool(
            name="o3d_audio_mix",
            description=(
                "Fetch external CC0 SFX stems from Hub, mix 3D spatial Foley + crossfade-looped ambience + "
                "physical convolution reverb + sub-bass reinforcement, master to -14.0 LUFS, and emit audio_manifest.json."
            ),
            handler=_tool_mix,
        )
        server.register_tool(
            name="o3d_audio_render",
            description=(
                "Render a mastered 48kHz 24-bit 3D spatial soundscape at -14.0 LUFS using external free CC0 SFX "
                "(defaults to use_hub_sfx=True) with convolution reverb."
            ),
            handler=_tool_render,
        )
        server.register_tool(
            name="o3d_audio_mux",
            description="Mux rendered MP4 video with mastered WAV audio into final broadcast-ready H.264/AAC MP4.",
            handler=_tool_mux,
        )
        server.register_tool(
            name="o3d_audio_v2a",
            description=(
                "Generate frame-synced 48kHz/24-bit stereo Foley directly from a silent MP4 via local ThinkSound "
                "(Apache-2.0) with surface-material acoustic guardrails (e.g. wet_asphalt) and -14.0 LUFS mastering."
            ),
            handler=_tool_v2a,
        )
        server.register_tool(
            name="o3d_audio_audit",
            description=(
                "Verify a WAV or MP4 deliverable has a non-silent audio track, meets -14.0 LUFS / -1.0 dBTP, "
                "avoids pure sine/white-noise synthesis, and proves real external CC0 SFX provenance."
            ),
            handler=_tool_audit,
        )
