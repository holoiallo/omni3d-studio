"""MCP tool registrations for Omni3D Studio Director, Build, and Render workflows."""

from __future__ import annotations

from typing import Any

from o3d.cloud_shard import plan_vdb_hybrid_shards
from o3d.director.build_cli import build_scene
from o3d.director.render_cli import parse_frame_spec, render_scene
from o3d.director.spec import compile_intent


def register_mcp_tools(server: Any) -> None:
    """Register `o3d_director_compile`, `o3d_build_scene`, and `o3d_render_scene` on the MCP server."""

    @server.tool(
        name="o3d_director_compile",
        description=(
            "Compile a 1-sentence 3D creative brief into a structured spec.json, asset_manifest.json, "
            "spatial constraint graph, and OpenTimelineIO timeline.otio across domains D1-D7."
        ),
    )
    def o3d_director_compile(
        prompt: str,
        domain: str = "",
        mode: str = "",
        tier: str = "pro",
        director_gate: bool = False,
        duration_s: float = 0.0,
        fps: int = 24,
        res: str = "",
        out_dir: str = "",
    ) -> dict[str, Any]:
        try:
            return compile_intent(
                prompt,
                domain=domain.strip() or None,
                mode=mode.strip() or None,
                tier=tier.strip() or "pro",
                director_gate=bool(director_gate),
                duration_s=duration_s if duration_s > 0.0 else None,
                fps=int(fps) if fps > 0 else 24,
                resolution=res.strip() or None,
                out_dir=out_dir.strip() or None,
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_build_scene",
        description=(
            "Build a Blender .blend scene from a compiled spec.json via isolated Blender subprocess "
            "bridges (`scene_builder.py` + `spatial_bvh_solver.py`)."
        ),
    )
    def o3d_build_scene(
        spec_path: str,
        out_dir: str = "",
        scene_out: str = "",
        skip_bvh: bool = False,
    ) -> dict[str, Any]:
        try:
            return build_scene(
                spec_path,
                out_dir=out_dir.strip() or None,
                scene_out=scene_out.strip() or None,
                skip_bvh=bool(skip_bvh),
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_render_scene",
        description=(
            "Render a Blender .blend scene via local Cycles/EEVEE or HybridRenderCoordinator "
            "and encode the rendered frame sequence to H.264 MP4 with optional audio muxing."
        ),
    )
    def o3d_render_scene(
        scene_path: str,
        mode: str = "auto",
        engine: str = "cycles",
        frames: str = "1-24",
        res: str = "1920x1080",
        samples: int = 64,
        fps: int = 24,
        output_format: str = "PNG",
        audio_path: str = "",
        out_dir: str = "",
    ) -> dict[str, Any]:
        try:
            return render_scene(
                scene_path,
                mode=mode,
                engine=engine,
                frames_spec=frames,
                res=res,
                samples=int(samples),
                fps=int(fps),
                output_format=output_format,
                audio_path=audio_path.strip() or None,
                out_dir=out_dir.strip() or None,
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @server.tool(
        name="o3d_plan_vdb_shards",
        description=(
            "Plan external-cache-aware (OpenVDB / POP / Alembic) hybrid local + multi-cloud frame sharding: "
            "pins the heaviest contiguous VDB window to Local GPU (zero upload) and slices remaining frames "
            "across cloud workers within max_bundle_mb, reporting exact upload bandwidth savings."
        ),
    )
    def o3d_plan_vdb_shards(
        scene_path: str,
        frames: str = "1-240",
        cache_dirs_csv: str = "",
        texture_dir: str = "",
        cloud_worker_count: int = 4,
        max_bundle_mb: float = 480.0,
    ) -> dict[str, Any]:
        try:
            flist = parse_frame_spec(frames)
            cdirs = [d.strip() for d in cache_dirs_csv.split(",") if d.strip()]
            workers = [
                {"id": f"cloud_w{i}", "platform": "cloud", "account": f"acc{i}", "gpu": "gpu_t4x2"}
                for i in range(1, max(0, int(cloud_worker_count)) + 1)
            ]
            return plan_vdb_hybrid_shards(
                scene_path,
                flist,
                cache_dirs=cdirs,
                texture_dir=texture_dir.strip() or None,
                cloud_workers=workers,
                max_bundle_mb=float(max_bundle_mb),
            )
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}
