"""MCP tool registration for Omni3D Studio zero-token scene, AOV, and Reference-Critic auditing."""

from __future__ import annotations

import json
from typing import Any

from o3d.audit.checks import (
    analyze_aov_visibility,
    audit_audio_deliverable,
    audit_dynamics_telemetry,
    audit_multilayer_exr,
    audit_pipeline_integrity,
    audit_sequence_exposure,
    audit_sim_cache_integrity,
    audit_temporal_stability,
)
from o3d.audit.cli import audit_scene, audit_timeline_los
from o3d.audit.contact_sheet import build_reference_comparison_sheet


def register_mcp_tools(server: Any) -> None:
    """Register audit & Reference-Critic tools on the Omni3D Studio MCP server."""

    @server.tool(
        name="o3d_audit_scene",
        description=(
            "Run zero-token geometric, spatial, and optical hard audit on a Blender .blend scene: "
            "checks floating objects, interpenetrations, #FF00FF missing textures, subject occlusion, "
            "AgX highlight clipping (< 1.5%), non-manifold meshes, builds a 3x3 9-grid contact_sheet.png "
            "with histogram, and encodes preview_720p.mp4."
        ),
    )
    def o3d_audit_scene(
        scene_path: str,
        spec_path: str = "",
        out_dir: str = "",
        preview_frames: int = 24,
    ) -> dict[str, Any]:
        try:
            return audit_scene(
                scene_path,
                spec_path=spec_path.strip() or None,
                out_dir=out_dir.strip() or None,
                preview_frames=int(preview_frames),
            )
        except Exception as exc:
            return {
                "ok": False,
                "passed": False,
                "error": type(exc).__name__,
                "message": str(exc),
            }

    @server.tool(
        name="o3d_audit_compare_ref",
        description=(
            "Build a side-by-side 2D Style Frame Anchor vs 3D Keyframe Render comparison PNG with "
            "quantitative luminance/contrast/saturation/black-level deltas for VLM Reference-Critic review."
        ),
    )
    def o3d_audit_compare_ref(
        ref_image: str,
        render_image: str,
        out_path: str,
        label: str = "2D STYLE FRAME ANCHOR vs 3D KEYFRAME RENDER",
    ) -> dict[str, Any]:
        try:
            return build_reference_comparison_sheet(ref_image, render_image, out_path, label=label)
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_audit_verify_vfx",
        description=(
            "Audit AOV visibility (Volume/Emit/Z-Depth/MotionVector), simulation cache integrity "
            "(slow-mo duplicate freeze-frames / 0-face OBJs), and SSOT pipeline integrity (orphan UDIM textures, "
            "USD camera focal-length drift, constant-only MaterialX)."
        ),
    )
    def o3d_audit_verify_vfx(
        aov_passes_json: str = "{}",
        expected_non_empty_json: str = "[]",
        sim_cache_dir: str = "",
        cache_pattern: str = "*.vdb",
        texture_dir: str = "",
        scene_scripts_json: str = "[]",
        usd_path: str = "",
        mtlx_path: str = "",
    ) -> dict[str, Any]:
        try:
            report: dict[str, Any] = {"ok": True}
            aov_map = json.loads(aov_passes_json) if aov_passes_json.strip() else {}
            expected = json.loads(expected_non_empty_json) if expected_non_empty_json.strip() else []
            if aov_map:
                report["aov_visibility"] = analyze_aov_visibility(aov_map, expected_non_empty=expected)
            if sim_cache_dir.strip():
                report["sim_cache"] = audit_sim_cache_integrity(sim_cache_dir.strip(), pattern=cache_pattern)
            if texture_dir.strip() or usd_path.strip() or mtlx_path.strip():
                scripts = json.loads(scene_scripts_json) if scene_scripts_json.strip() else []
                report["pipeline_ssot"] = audit_pipeline_integrity(
                    texture_dir=texture_dir.strip() or None,
                    scene_scripts=scripts,
                    usd_path=usd_path.strip() or None,
                    mtlx_path=mtlx_path.strip() or None,
                )
            sub_checks = [v for k, v in report.items() if isinstance(v, dict) and "passed" in v]
            report["passed"] = all(bool(c["passed"]) for c in sub_checks) if sub_checks else True
            return report
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_audit_audio",
        description=(
            "Audit a rendered WAV or final MP4/MOV deliverable for non-silent audio track presence, "
            "-14.0 LUFS broadcast loudness compliance, anti-pure-sine spectral sanity, low-frequency rumble ratio, and external CC0 SFX provenance."
        ),
    )
    def o3d_audit_audio(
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

    @server.tool(
        name="o3d_audit_temporal",
        description=(
            "Run zero-token temporal stability & chromatic firefly flicker audit across a directory of consecutive "
            "PNG frames (e.g. 4-frame pre-flight test) or an MP4/MOV video before committing to a full-sequence render."
        ),
    )
    def o3d_audit_temporal(
        source_path: str,
        max_chroma_mad: float = 0.045,
        max_chroma_p995: float = 0.34,
        max_frames: int = 24,
    ) -> dict[str, Any]:
        try:
            return audit_temporal_stability(
                source_path,
                max_chroma_mad=float(max_chroma_mad),
                max_chroma_p995=float(max_chroma_p995),
                max_frames=int(max_frames),
            )
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_audit_exr",
        description=(
            "Audit single-part or OpenEXR 2.0 multi-part EXR files (Blender 5.x) across all subimages via OpenImageIO: "
            "verifies expected layers (Beauty, Specular, Transmission, Z-Depth), 0 NaNs/Infs, non-zero energy, and HDR firefly peaks."
        ),
    )
    def o3d_audit_exr(
        exr_path: str,
        expect_layers_csv: str = "Beauty,Specular,Transmission,Z-Depth",
        max_firefly_peak: float = 60.0,
    ) -> dict[str, Any]:
        try:
            layers = [x.strip() for x in expect_layers_csv.split(",") if x.strip()]
            return audit_multilayer_exr(
                exr_path,
                expect_layers=layers or None,
                max_firefly_peak=float(max_firefly_peak),
            )
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_audit_dynamics",
        description=(
            "Audit vehicle/moving-body dynamics telemetry JSON (`work/dynamics.json`) across 4 hard physical gates: "
            "FRICTION_ENVELOPE (surface mu_eff*g), BODY_ODE_COUPLING (no pedal-clamped fake tilt), "
            "CAMERA_INERTIAL_LAG (no rigid velocity-locked chase cam), and SURFACE_AUDIO_MATCH."
        ),
    )
    def o3d_audit_dynamics(
        dynamics_path: str,
        surface: str = "",
        audio_cue_sheet: str = "",
    ) -> dict[str, Any]:
        try:
            return audit_dynamics_telemetry(
                dynamics_path,
                surface=surface.strip() or None,
                audio_cue_sheet=audio_cue_sheet.strip() or None,
            )
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_audit_timeline_los",
        description=(
            "Run fast pure-CPU full-timeline solid-mesh BVH raycast LOS & viewport framing pre-flight across all frames "
            "of a .blend scene (auto-filters rain/mist/volume/glass meshes, catches solid terrain occlusion & out-of-frame drift)."
        ),
    )
    def o3d_audit_timeline_los(
        scene_path: str,
        hero_name: str = "",
        frame_step: int = 1,
        plate_out: str = "",
        out_json: str = "",
    ) -> dict[str, Any]:
        try:
            return audit_timeline_los(
                scene_path,
                hero_name=hero_name.strip() or None,
                frame_step=max(1, int(frame_step)),
                plate_out=plate_out.strip() or None,
                out_json=out_json.strip() or None,
            )
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_audit_sequence_exposure",
        description=(
            "Zero-token per-frame exposure histogram pre-flight across rendered PNG frames: detects crushed pitch-black "
            "frames, clipped highlight blowouts, and abrupt luma flicker jumps."
        ),
    )
    def o3d_audit_sequence_exposure(
        frames_dir: str,
        max_black_ratio: float = 0.80,
        max_white_ratio: float = 0.04,
    ) -> dict[str, Any]:
        try:
            return audit_sequence_exposure(
                frames_dir,
                max_black_ratio=float(max_black_ratio),
                max_white_ratio=float(max_white_ratio),
            )
        except Exception as exc:
            return {"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}
