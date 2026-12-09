"""Standard stdio MCP server for Omni3D Studio (`omni3d-mcp`).

Default compact mode exposes **16 action-dispatched domain tools** (~7.3 KB schema, ~85% token
reduction vs 69 granular tools) covering 100% of Omni3D Studio's CLI/engine/audit/NPR/audio/comp
capabilities. Pass `--full` (or set `O3D_MCP_MODE=full`) only when legacy individual tool names
are explicitly required.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
from pathlib import Path
import pkgutil
import sys
from typing import Any

import anyio

from o3d import __version__
from o3d.doctor import collect_doctor_report
from o3d.run_queue import get_status as get_run_queue_status

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - fallback for mcp < 2.0
    from mcp.server.fastmcp import FastMCP as MCPServer

ORDERED_TOOL_MODULES: tuple[str, ...] = (
    "o3d.engines.mcp_tools",
    "o3d.hub.mcp_tools",
    "o3d.director.mcp_tools",
    "o3d.audit.mcp_tools",
    "o3d.comp.mcp_tools",
    "o3d.foundry.mcp_tools",
    "o3d.motion.mcp_tools",
    "o3d.audio.mcp_tools",
    "o3d.npr.mcp_tools",
    "o3d.cad.mcp_tools",
    "o3d.gs3d.mcp_tools",
    "o3d.bridge.mcp_tools",
    "o3d.review",
    "o3d.memory",
)


def _module_exists(mod_name: str) -> bool:
    parts = mod_name.split(".")
    for idx in range(1, len(parts)):
        parent = ".".join(parts[:idx])
        if importlib.util.find_spec(parent) is None:
            return False
    return importlib.util.find_spec(mod_name) is not None


def discover_tool_modules() -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for mod_name in ORDERED_TOOL_MODULES:
        if _module_exists(mod_name) and mod_name not in seen:
            seen.add(mod_name)
            found.append(mod_name)

    try:
        import o3d as o3d_pkg

        for info in pkgutil.iter_modules(o3d_pkg.__path__, prefix="o3d."):
            if not info.ispkg:
                continue
            cand = f"{info.name}.mcp_tools"
            if cand not in seen and _module_exists(cand):
                seen.add(cand)
                found.append(cand)
    except Exception as exc:
        print(f"[omni3d-mcp] package scan warning: {exc}", file=sys.stderr)
    return found


def _compact_tool(server: Any, *, name: str, description: str):
    """Register tool suppressing verbose dict[str, Any] output_schema when supported by MCP SDK."""
    try:
        return server.tool(name=name, description=description, structured_output=False)
    except TypeError:
        return server.tool(name=name, description=description)


def _register_compact_domain_tools(server: Any) -> None:
    """Register 13 multiplexed domain tools alongside the 3 core tools (16 tools total)."""

    @_compact_tool(
        server,
        name="o3d_route",
        description="Route, enrich, or plan 3D production (`action`: route|enrich|plan|npr_char_route).",
    )
    def o3d_route(
        prompt: str,
        action: str = "route",
        domain: str | None = None,
        tier: str = "pro",
        enrich: bool = True,
        prefer_open_source: bool = False,
        out_json: str | None = None,
    ) -> Any:
        act = action.strip().lower()
        if act == "npr_char_route":
            from o3d.npr.character_router import route_npr_character_shot

            return route_npr_character_shot(prompt)
        if act == "plan":
            from o3d.engines.planner import plan_production

            return plan_production(prompt, domain=domain, prefer_open_source=prefer_open_source, out_json=out_json)
        if act == "enrich":
            from o3d.engines.router import enrich_prompt_to_brief

            return enrich_prompt_to_brief(prompt, domain=domain, tier=tier, prefer_open_source=prefer_open_source)
        from o3d.engines.router import route_task

        return route_task(
            prompt,
            domain=domain,
            tier=tier,
            enrich=enrich,
            prefer_open_source=prefer_open_source,
            out_json=out_json,
        )

    @_compact_tool(
        server,
        name="o3d_engines",
        description="Multi-engine dispatch (`action`: status|run|exec|recipe|convert_axes|produce).",
    )
    def o3d_engines(
        action: str = "status",
        engine: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        p = dict(params or {})
        act = action.strip().lower()
        if act == "status":
            from o3d.engines.registry import probe_all_engines, run_engine_smoke_tests

            smoke_res = run_engine_smoke_tests(force=bool(p.get("smoke_force", False))) if p.get("smoke") else None
            engines = probe_all_engines()
            ready = [eid for eid, info in engines.items() if info.get("installed") and info.get("usable", True)]
            return {"ok": True, "ready_count": len(ready), "total_count": len(engines), "ready_engines": ready, "smoke_run": smoke_res, "engines": engines}
        if act == "recipe":
            from o3d.engines.recipes import list_expert_recipes, run_expert_recipe

            rid = str(p.get("recipe_id") or "list")
            if rid == "list":
                return {"ok": True, "recipes": list_expert_recipes()}
            return run_expert_recipe(rid, out_dir=str(p.get("out_dir") or "./work/recipe"), params=p.get("recipe_params") or p)
        if act == "exec":
            from o3d.engines.runners import exec_engine_script

            return exec_engine_script(
                str(engine or p.get("engine") or "blender"),
                str(p["script_path"]),
                params=p.get("script_params"),
                uproject=p.get("uproject"),
                render_offscreen=bool(p.get("render_offscreen", False)),
                blend_path=p.get("blend_path"),
                silent_ecores=int(p.get("silent_ecores", 4)),
            )
        if act == "convert_axes":
            from o3d.engines.coords import convert_mesh_axes

            return convert_mesh_axes(p["in_mesh"], p["out_mesh"], src_engine=p.get("src_engine", "houdini"), dst_engine=p.get("dst_engine", "blender"))
        if act == "produce":
            from o3d.engines.orchestrator import produce_artwork

            return produce_artwork(
                p["prompt"],
                out_dir=p["out_dir"],
                target_engine=p.get("target_engine", "auto"),
                input_image=p.get("input_image"),
                input_mesh=p.get("input_mesh"),
                width=int(p.get("width", 1280)),
                height=int(p.get("height", 720)),
                samples=int(p.get("samples", 48)),
            )
        if act == "run":
            from o3d.engines import runners

            eng = str(engine or p.get("engine") or "").strip().lower()
            dispatch = {
                "mitsuba": lambda: runners.run_mitsuba_render(p.get("input_mesh"), p["out_image"], width=int(p.get("width", 1024)), height=int(p.get("height", 768)), spp=int(p.get("spp", 64))),
                "mujoco": lambda: runners.run_mujoco_sim(p.get("model_xml"), p["out_json"], steps=int(p.get("steps", 240))),
                "pymeshlab": lambda: runners.run_pymeshlab_process(p["input_mesh"], p["out_mesh"], op=p.get("op", "clean_remesh"), target_faces=int(p.get("target_faces", 12000))),
                "pbr": lambda: runners.run_photo_to_pbr(p["input_image"], p["out_dir"], normal_strength=float(p.get("normal_strength", 2.4))),
                "godot": lambda: runners.run_godot_validate(p["input_glb"]),
                "hunyuan3d": lambda: runners.run_hunyuan3d_shape(p["input_image"], p["out_mesh"], steps=int(p.get("steps", 20)), octree_resolution=int(p.get("octree_resolution", 256))),
                "unreal": lambda: runners.run_unreal_job(p.get("op", "probe"), p.get("job_params") or p, uproject=p.get("uproject"), render_offscreen=p.get("render_offscreen")),
                "houdini": lambda: runners.run_houdini_job(p.get("op", "probe"), p.get("job_params") or p),
                "after_effects": lambda: runners.run_after_effects_job(p.get("op", "probe"), p.get("job_params") or p),
                "houdini_pyro_cycles": lambda: runners.run_houdini_pyro_to_cycles(p["out_dir"], hero_frame=int(p.get("hero_frame", 14)), width=int(p.get("width", 1280)), height=int(p.get("height", 720)), samples=int(p.get("samples", 48))),
                "vdb_cycles": lambda: runners.run_vdb_cycles_render(p["vdb_path"], p["out_image"], width=int(p.get("width", 1280)), height=int(p.get("height", 720)), samples=int(p.get("samples", 48))),
                "pycolmap": lambda: runners.run_pycolmap_sfm(p["image_dir"], p["out_dir"]),
                "brush": lambda: runners.run_brush_train(p["dataset_dir"], p["out_ply"], total_steps=int(p.get("total_steps", 5000))),
            }
            if eng not in dispatch:
                return {"ok": False, "error": f"Unknown engine {eng!r}. Valid: {sorted(dispatch)}"}
            return dispatch[eng]()
        return {"ok": False, "error": f"Unknown action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_hub",
        description="Search, fetch, or mount CC0/local 3D assets, HDRIs, PBRs & SFX (`action`: search|get|mount).",
    )
    def o3d_hub(action: str, params: dict[str, Any] | None = None) -> Any:
        from o3d.hub.providers import HubRuntime
        from o3d.hub.registry import HubError

        p = dict(params or {})
        act = action.strip().lower()
        try:
            runtime = HubRuntime()
            if act == "search":
                return runtime.registry.search(
                    query=str(p.get("query", "")),
                    domain=str(p.get("domain") or p.get("kind") or "all"),
                    provider=p.get("provider"),
                    limit=int(p.get("limit", 20)),
                )
            if act == "get":
                res_obj = runtime.fetch_asset(
                    asset_id=str(p["asset_id"]),
                    domain=str(p.get("domain", "all")),
                    provider=p.get("provider"),
                    res=str(p.get("res", "2k")),
                    out_dir=p.get("out_dir"),
                )
                return res_obj.to_dict()
            if act == "mount":
                return runtime.mounts.mount(str(p["path"]), name=p.get("name"))
            return {"ok": False, "error": f"Unknown hub action {action!r}"}
        except HubError as exc:
            return exc.to_dict()
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)}

    @_compact_tool(
        server,
        name="o3d_scene",
        description="Director spec compile, scene build, queued render & VDB sharding (`action`: director|build|render|plan_vdb_shards).",
    )
    def o3d_scene(action: str, params: dict[str, Any] | None = None) -> Any:
        p = dict(params or {})
        act = action.strip().lower()
        if act == "director":
            from o3d.director.spec import compile_intent

            return compile_intent(
                str(p["prompt"]),
                domain=p.get("domain") or None,
                mode=p.get("mode") or None,
                tier=str(p.get("tier", "pro")),
                director_gate=bool(p.get("director_gate", False)),
                duration_s=float(p["duration_s"]) if p.get("duration_s") else None,
                fps=int(p.get("fps", 24)),
                resolution=p.get("res") or p.get("resolution") or None,
                out_dir=p.get("out_dir") or None,
            )
        if act == "build":
            from o3d.director.build_cli import build_scene

            return build_scene(
                str(p["spec_path"]),
                out_dir=p.get("out_dir") or None,
                scene_out=p.get("scene_out") or p.get("out_blend") or None,
                skip_bvh=bool(p.get("skip_bvh", False)),
            )
        if act == "render":
            from o3d.director.render_cli import render_scene

            return render_scene(
                str(p.get("scene_path") or p["blend_path"]),
                mode="clay_animatic" if p.get("clay") else str(p.get("mode", "auto")),
                engine=str(p.get("engine", "cycles")),
                frames_spec=str(p.get("frames", "1-24")),
                res=str(p.get("res", "1920x1080")),
                samples=int(p.get("samples", 64)),
                fps=int(p.get("fps", 24)),
                output_format=str(p.get("output_format", "PNG")),
                audio_path=p.get("audio_path") or None,
                out_dir=p.get("out_dir") or None,
            )
        if act == "plan_vdb_shards":
            from o3d.cloud_shard import plan_vdb_hybrid_shards
            from o3d.director.render_cli import parse_frame_spec

            flist = parse_frame_spec(str(p.get("frames", "1-240")))
            cdirs = p.get("cache_dirs") or ([p["cache_dir"]] if p.get("cache_dir") else [])
            wcount = int(p.get("cloud_worker_count", p.get("shard_count", 4)))
            workers = [
                {"id": f"cloud_w{i}", "platform": "cloud", "account": f"acc{i}", "gpu": "gpu_t4x2"}
                for i in range(1, max(0, wcount) + 1)
            ]
            return plan_vdb_hybrid_shards(
                str(p.get("scene_path") or p.get("blend_path") or ""),
                flist,
                cache_dirs=list(cdirs),
                texture_dir=p.get("texture_dir") or None,
                cloud_workers=workers,
                max_bundle_mb=float(p.get("max_bundle_mb", 480.0)),
            )
        return {"ok": False, "error": f"Unknown scene action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_audit",
        description="Zero-token QA audit gate (`action`: scene|compare_ref|verify_vfx|audio|temporal|exr|dynamics|timeline_los|sequence_exposure|bvh_penetration).",
    )
    def o3d_audit(action: str, params: dict[str, Any] | None = None) -> Any:
        from o3d.audit import checks
        from o3d.audit.cli import audit_scene, audit_timeline_los
        from o3d.audit.contact_sheet import build_reference_comparison_sheet

        p = dict(params or {})
        act = action.strip().lower()
        if act == "scene":
            return audit_scene(
                str(p.get("scene_path") or p["blend_path"]),
                spec_path=p.get("spec_path") or None,
                out_dir=p.get("out_dir") or None,
                preview_frames=int(p.get("preview_frames", 24)),
            )
        if act == "compare_ref":
            return build_reference_comparison_sheet(
                str(p["ref_image"]),
                str(p["render_image"]),
                str(p["out_path"]),
                label=str(p.get("label", "2D STYLE FRAME ANCHOR vs 3D KEYFRAME RENDER")),
            )
        if act == "verify_vfx":
            report: dict[str, Any] = {"ok": True}
            if p.get("aov_passes"):
                report["aov_visibility"] = checks.analyze_aov_visibility(p["aov_passes"], expected_non_empty=p.get("expected_non_empty"))
            if p.get("sim_cache_dir"):
                report["sim_cache"] = checks.audit_sim_cache_integrity(str(p["sim_cache_dir"]), pattern=str(p.get("cache_pattern", "*.vdb")))
            if any(p.get(k) for k in ("texture_dir", "usd_path", "mtlx_path", "route_json", "artifact_manifest")):
                report["pipeline_ssot"] = checks.audit_pipeline_integrity(
                    texture_dir=p.get("texture_dir") or None,
                    scene_scripts=p.get("scene_scripts") or None,
                    usd_path=p.get("usd_path") or None,
                    mtlx_path=p.get("mtlx_path") or None,
                    route_json=p.get("route_json") or None,
                    artifact_manifest=p.get("artifact_manifest") or None,
                )
            sub_checks = [v for v in report.values() if isinstance(v, dict) and "passed" in v]
            report["passed"] = all(bool(c["passed"]) for c in sub_checks) if sub_checks else True
            return report
        if act == "audio":
            return checks.audit_audio_deliverable(
                str(p["media_path"]),
                target_lufs=float(p.get("target_lufs", -14.0)),
                manifest_path=p.get("manifest_path") or None,
                require_real_sfx=bool(p.get("require_real_sfx", True)),
            )
        if act == "temporal":
            return checks.audit_temporal_stability(
                str(p.get("source_path") or p["frames_dir"]),
                max_chroma_mad=float(p.get("max_chroma_mad", 0.045)),
                max_chroma_p995=float(p.get("max_chroma_p995", 0.34)),
                max_frames=int(p.get("max_frames", 24)),
            )
        if act == "exr":
            return checks.audit_multilayer_exr(
                str(p["exr_path"]),
                expect_layers=p.get("expect_layers") or None,
                match_image=p.get("match_image") or None,
                require_camera=bool(p.get("require_camera", False)),
                max_firefly_peak=float(p.get("max_firefly_peak", 60.0)),
            )
        if act == "dynamics":
            return checks.audit_dynamics_telemetry(
                str(p.get("dynamics_path") or p["dynamics_json"]),
                surface=p.get("surface") or None,
                audio_cue_sheet=p.get("audio_cue_sheet") or None,
            )
        if act == "timeline_los":
            return audit_timeline_los(
                str(p.get("scene_path") or p["blend_path"]),
                hero_name=p.get("hero_name") or p.get("target") or None,
                frame_step=max(1, int(p.get("frame_step", 1))),
                plate_out=p.get("plate_out") or None,
                out_json=p.get("out_json") or None,
            )
        if act == "sequence_exposure":
            return checks.audit_sequence_exposure(
                str(p["frames_dir"]),
                max_black_ratio=float(p.get("max_black_ratio", 0.80)),
                max_white_ratio=float(p.get("max_white_ratio", 0.04)),
            )
        if act == "bvh_penetration":
            from o3d.npr.satsuei import run_bvh_penetration_audit

            bp = p.get("blend_path") or p.get("scene_path")
            if not bp:
                raise ValueError("o3d_audit(action='bvh_penetration') requires 'blend_path' or 'scene_path'.")
            return run_bvh_penetration_audit(
                str(bp),
                pairs=p.get("pairs") or None,
                frame_step=max(1, int(p.get("frame_step", 4))),
                silent_ecores=int(p.get("silent_ecores", 4)),
            )
        return {"ok": False, "error": f"Unknown audit action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_audio",
        description="On-demand spatial audio, V2A Foley, ACE-Step BGM & beat sync (`action`: search|plan|mix|render|mux|v2a|bgm|beat_align|audit).",
    )
    def o3d_audio(action: str, params: dict[str, Any] | None = None) -> Any:
        p = dict(params or {})
        act = action.strip().lower()
        if act == "search":
            from o3d.audio.sfx_library import search_external_sfx

            return search_external_sfx(str(p["query"]), role=str(p.get("role", "any")), provider=p.get("provider") or None, limit=int(p.get("limit", 10)))
        if act == "plan":
            from o3d.audio.sfx_library import plan_audio_cues

            sheet = plan_audio_cues(
                str(p["prompt"]),
                duration_s=float(p.get("duration_s", 12.0)),
                domain=p.get("domain") or None,
                target_lufs=float(p.get("target_lufs", -14.0)),
            )
            out_j = p.get("out_json") or p.get("out_path")
            if out_j:
                op = Path(str(out_j)).expanduser().resolve()
                op.parent.mkdir(parents=True, exist_ok=True)
                op.write_text(json.dumps(sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                sheet["saved_to"] = str(op)
            return {"ok": True, **sheet}
        if act == "mix":
            from o3d.audio.spatial_foley import render_cue_sheet

            return render_cue_sheet(
                str(p.get("cue_sheet_path") or p["cue_sheet"]),
                str(p["out_wav"]),
                resolve_hub=bool(p.get("resolve_hub", True)),
                allow_network=bool(p.get("allow_network", True)),
                target_lufs=float(p.get("target_lufs", -14.0)),
            )
        if act == "render":
            from o3d.audio.spatial_foley import synthesize_soundscape

            return synthesize_soundscape(
                str(p["out_wav"]),
                preset=str(p.get("preset", "d1_watch")),
                duration_s=float(p.get("duration_s", 4.0)),
                target_lufs=float(p.get("target_lufs", -14.0)),
                prompt=p.get("prompt") or None,
                use_hub_sfx=bool(p.get("use_hub_sfx", True)),
            )
        if act == "mux":
            from o3d.audio.spatial_foley import mux_audio_video

            return mux_audio_video(str(p["video_path"]), str(p["audio_path"]), str(p.get("out_mp4") or p["out_video"]))
        if act == "v2a":
            from o3d.audio.v2a import generate_v2a_audio

            return generate_v2a_audio(
                str(p["video_path"]),
                str(p["out_wav"]),
                prompt=str(p.get("prompt", "")),
                surface=p.get("surface") or None,
                backend=str(p.get("backend", "auto")),
                target_lufs=float(p.get("target_lufs", -14.0)),
                dry_run=bool(p.get("dry_run", False)),
            )
        if act == "bgm":
            from o3d.audio.bgm import generate_acestep_bgm

            return generate_acestep_bgm(**p)
        if act == "beat_align":
            from o3d.audio.bgm import align_events_to_bpm, detect_bgm_drop_and_beats

            if p.get("wav_path") or p.get("analyze_wav"):
                hint = p.get("bpm_hint") if p.get("bpm_hint") is not None else p.get("bpm")
                return detect_bgm_drop_and_beats(
                    str(p.get("wav_path") or p["analyze_wav"]),
                    bpm_hint=float(hint) if hint is not None else None,
                )
            if "events" in p and "events_s" not in p:
                p["events_s"] = p.pop("events")
            return align_events_to_bpm(**p)
        if act == "audit":
            from o3d.audit.checks import audit_audio_deliverable

            return audit_audio_deliverable(str(p["media_path"]), target_lufs=float(p.get("target_lufs", -14.0)), manifest_path=p.get("manifest_path") or None)
        return {"ok": False, "error": f"Unknown audio action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_npr",
        description="Empirical NPR/Anime pipeline (`action`: char_route|build|render|audio_envelope|apply_hurray|face_sdf|satsuei_mattes|hair_sim).",
    )
    def o3d_npr(action: str, params: dict[str, Any] | None = None) -> Any:
        p = dict(params or {})
        act = action.strip().lower()
        if act == "char_route":
            from o3d.npr.character_router import route_npr_character_shot

            return route_npr_character_shot(str(p.get("prompt") or p.get("brief", "")))
        if act == "build":
            from o3d.npr.pipeline import build_npr_spec

            return build_npr_spec(str(p.get("prompt", "")), preset=str(p.get("preset", "popreq_vrm_anime")), out_dir=str(p["out_dir"]), duration_s=float(p.get("duration_s", 8.0)))
        if act == "render":
            from o3d.npr.pipeline import render_npr_shot

            return render_npr_shot(out_dir=str(p["out_dir"]), prompt=str(p.get("prompt", "")), preset=str(p.get("preset", "popreq_vrm_anime")), duration_s=float(p.get("duration_s", 8.0)))
        if act == "audio_envelope":
            from o3d.npr.audio import detect_beats, extract_audio_envelope

            return {"envelope": extract_audio_envelope(str(p["wav_path"]), fps=int(p.get("fps", 24))), "beats": detect_beats(str(p["wav_path"]), fps=int(p.get("fps", 24)))}
        if act == "face_sdf":
            from o3d.npr.satsuei import generate_anime_face_sdf

            return generate_anime_face_sdf(**p)
        if act == "satsuei_mattes":
            from o3d.npr.satsuei import run_satsuei_matte_export

            return run_satsuei_matte_export(**p)
        if act == "apply_hurray":
            from o3d.npr.satsuei import run_hurray_style_on_blend

            return run_hurray_style_on_blend(**p)
        if act == "hair_sim":
            from o3d.npr.satsuei import run_uipc_hair_on_blend

            return run_uipc_hair_on_blend(**p)
        return {"ok": False, "error": f"Unknown npr action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_comp",
        description="Compositing, open-source 32-bit Satsuei grade, cut assembly & 16:9/4:3 covers (`action`: exr_gpu|exr_sequence|satsuei_grade|assemble_cuts|covers).",
    )
    def o3d_comp(action: str, params: dict[str, Any] | None = None) -> Any:
        p = dict(params or {})
        act = action.strip().lower()
        if act == "exr_gpu":
            from o3d.comp.exr_grade import grade_multilayer_exr_gpu

            return grade_multilayer_exr_gpu(**p)
        if act == "exr_sequence":
            from o3d.comp.exr_grade import batch_grade_exr_sequence

            return batch_grade_exr_sequence(**p)
        if act == "satsuei_grade":
            from o3d.comp.satsuei_post import grade_satsuei_linear

            return grade_satsuei_linear(**p)
        if act == "assemble_cuts":
            from o3d.comp.satsuei_post import assemble_multi_cut_timeline

            return assemble_multi_cut_timeline(**p)
        if act == "covers":
            from o3d.comp.satsuei_post import generate_video_covers

            return generate_video_covers(**p)
        return {"ok": False, "error": f"Unknown comp action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_foundry",
        description="3D Asset Foundry & UV unwrapping (`action`: status|unwrap_uv).",
    )
    def o3d_foundry(action: str, params: dict[str, Any] | None = None) -> Any:
        from o3d.foundry.pipeline import foundry_status, unwrap_uv_xatlas

        p = dict(params or {})
        act = action.strip().lower()
        if act == "status":
            report = foundry_status()
            if p.get("backend"):
                report["requested"] = p["backend"]
                report["requested_spec"] = report["backends"].get(p["backend"])
            return report
        if act == "unwrap_uv":
            return unwrap_uv_xatlas(
                str(p.get("mesh_path") or p["input_mesh"]),
                str(p.get("out_path") or p["out_mesh"]),
                margin_px=int(p.get("margin_px", 8)),
            )
        return {"ok": False, "error": f"Unknown foundry action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_motion",
        description="Character lip-sync, IK foot-lock & BVH generation (`action`: lipsync|foot_lock|gen_bvh).",
    )
    def o3d_motion(action: str, params: dict[str, Any] | None = None) -> Any:
        from o3d.motion.pipeline import analytic_ik_foot_lock, generate_walk_bvh, run_rhubarb_lipsync

        p = dict(params or {})
        act = action.strip().lower()
        if act == "lipsync":
            return run_rhubarb_lipsync(
                str(p.get("wav_path") or p["audio_path"]),
                str(p["out_json"]),
                dialog_text=p.get("dialog_text") or None,
            )
        if act == "foot_lock":
            import numpy as np

            corrected, report = analytic_ik_foot_lock(
                np.asarray(p["positions_xyz"], dtype=np.float64),
                ground_z=float(p.get("ground_z", 0.0)),
                vel_thresh_m_s=float(p.get("vel_thresh_m_s", 0.18)),
                fps=float(p.get("fps", 24.0)),
            )
            report["corrected_positions"] = corrected.tolist()
            return report
        if act == "gen_bvh":
            return generate_walk_bvh(str(p["out_bvh"]), frames=int(p.get("frames", 72)), fps=float(p.get("fps", 24.0)))
        return {"ok": False, "error": f"Unknown motion action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_cad",
        description="Parametric Build123d STEP/STL CAD & SimReady USD/URDF (`action`: generate|audit_stl|export_simready).",
    )
    def o3d_cad(action: str, params: dict[str, Any] | None = None) -> Any:
        from o3d.domains.d6_cad_sim import audit_stl_pipeline, run_cad_pipeline, simready_pipeline

        p = dict(params or {})
        act = action.strip().lower()
        if act == "generate":
            return run_cad_pipeline(
                preset=str(p.get("preset", "planetary_gearbox")),
                out_dir=str(p.get("out_dir", "cad_output")),
                material=str(p.get("material", "steel")),
                params=p.get("cad_params") or p.get("params"),
                export_step=bool(p.get("export_step", True)),
                export_stl=bool(p.get("export_stl", True)),
                export_3mf_flag=bool(p.get("export_3mf", True)),
                export_glb=bool(p.get("export_glb", True)),
                export_usd=bool(p.get("export_usd", True)),
                export_urdf=bool(p.get("export_urdf", True)),
            )
        if act == "audit_stl":
            return audit_stl_pipeline(
                input_path=str(p.get("input_path") or p["stl_path"]),
                repair=bool(p.get("repair", False)),
                out_dir=p.get("out_dir") or None,
                overhang_angle_deg=float(p.get("overhang_angle_deg", 45.0)),
                min_wall_mm=float(p.get("min_wall_mm", 0.8)),
            )
        if act == "export_simready":
            return simready_pipeline(
                input_path=str(p.get("input_path") or p["input_mesh"]),
                out_dir=str(p["out_dir"]),
                asset_name=p.get("asset_name") or p.get("name") or None,
                material=str(p.get("material", "steel")),
                unit_scale=float(p.get("unit_scale", 0.001)),
            )
        return {"ok": False, "error": f"Unknown cad action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_gs3d",
        description="3D Gaussian Splatting & offline WebGPU showroom (`action`: generate_ply|build_showroom|verify_webgpu).",
    )
    def o3d_gs3d(action: str, params: dict[str, Any] | None = None) -> Any:
        from o3d.gs3d.pipeline import build_webgpu_showroom, generate_procedural_splat_ply, verify_webgpu_first_paint

        p = dict(params or {})
        act = action.strip().lower()
        if act == "generate_ply":
            return generate_procedural_splat_ply(str(p["out_ply"]), count=int(p.get("count", 4096)))
        if act == "build_showroom":
            return build_webgpu_showroom(
                str(p["out_dir"]),
                title=str(p.get("title", "Omni3D Showroom")),
                glb_path=p.get("glb_path") or None,
                ply_path=p.get("ply_path") or None,
            )
        if act == "verify_webgpu":
            return verify_webgpu_first_paint(str(p["showroom_dir"]), max_seconds=float(p.get("max_seconds", 3.0)))
        return {"ok": False, "error": f"Unknown gs3d action {action!r}"}

    @_compact_tool(
        server,
        name="o3d_workflow",
        description="HITL 亲审模式 gates, memory & /chiaki bridge (`action`: review_status|review_init|review_submit|review_approve|review_reject|review_switch|memory_status|memory_record|bridge_to_chiaki|bridge_from_chiaki).",
    )
    def o3d_workflow(action: str, params: dict[str, Any] | None = None) -> Any:
        p = dict(params or {})
        act = action.strip().lower()
        if act.startswith("review_"):
            from o3d import review as rev

            sub = act.split("review_", 1)[1]
            wdir = str(p.get("work_dir") or p.get("state_file") or "./work")
            if sub == "status":
                st = rev.load_review_state(wdir)
                allowed, reason, summary = rev.check_full_render_allowed(wdir)
                return {"ok": True, "state": st, "full_render_allowed": allowed, "message": reason, **summary}
            if sub == "init":
                return rev.init_review_state(
                    wdir,
                    mode=str(p.get("mode", "direct_review")),
                    tier=str(p.get("tier", "pro")),
                    kind=str(p.get("kind", "video")),
                    include_audio_gate=bool(p.get("include_audio_gate", False)),
                )
            if sub == "submit":
                return rev.submit_gate(wdir, str(p["gate"]), artifacts=p.get("artifacts"), note=str(p.get("note", "")))
            if sub == "approve":
                return rev.approve_gate(wdir, str(p["gate"]), note=str(p.get("note", "")))
            if sub == "reject":
                return rev.reject_gate(wdir, str(p["gate"]), reason=str(p.get("reason", "")), rollback_to=p.get("rollback_to"))
            if sub == "switch":
                return rev.switch_mode(wdir, str(p.get("mode", "auto")))
        if act == "memory_status":
            from o3d.memory import load_memory

            return load_memory()
        if act == "memory_record":
            from o3d.memory import record_review

            return record_review(
                str(p.get("domain") or p.get("category") or "general"),
                float(p.get("score", 9.0)),
                str(p.get("notes") or p.get("summary") or ""),
                passed=bool(p.get("passed", True)),
                lesson=p.get("lesson"),
            )
        if act == "bridge_to_chiaki":
            from o3d.bridge.chiaki import export_to_chiaki

            return export_to_chiaki(**p)
        if act == "bridge_from_chiaki":
            from o3d.bridge.chiaki import import_from_chiaki

            return import_from_chiaki(**p)
        return {"ok": False, "error": f"Unknown workflow action {action!r}"}


def create_server(*, compact: bool | None = None) -> MCPServer:
    use_compact = (
        compact
        if compact is not None
        else (os.environ.get("O3D_MCP_MODE", "compact").strip().lower() != "full")
    )
    try:
        server = MCPServer(
            name="omni3d-studio",
            version=__version__,
            instructions="Omni3D Studio MCP server (compact 16-tool domain dispatch).",
        )
    except TypeError:
        server = MCPServer(name="omni3d-studio")

    @_compact_tool(
        server,
        name="o3d_doctor",
        description="Inspect OS, GPU tier, Blender, tools, and optional 24h TTL headless smoke cache.",
    )
    def o3d_doctor(simulate_cpu: bool = False, smoke: bool = False) -> Any:
        return collect_doctor_report(simulate_cpu=True if simulate_cpu else None, smoke=smoke)

    @_compact_tool(
        server,
        name="o3d_run_queue_status",
        description="Inspect cross-process run_queue slot holders (blender/gpu/cpu/browser) and free RAM.",
    )
    def o3d_run_queue_status() -> Any:
        return get_run_queue_status()

    @_compact_tool(
        server,
        name="o3d_blender_live_ping",
        description="Ping live Blender TCP JSON-RPC viewport bridge (fails fast with structured JSON when closed).",
    )
    def o3d_blender_live_ping(
        host: str = "127.0.0.1",
        port: int | None = None,
        timeout_s: float = 1.5,
    ) -> Any:
        import socket

        target_port = int(
            port
            if port is not None
            else os.environ.get("O3D_BLENDER_MCP_PORT", os.environ.get("O3D_LIVE_PORT", "9876"))
        )
        t_out = max(0.2, min(4.0, float(timeout_s)))
        try:
            with socket.create_connection((host, target_port), timeout=t_out) as sock:
                sock.settimeout(t_out)
                sock.sendall(b'{"method":"ping"}\n')
                raw = sock.recv(65536).decode("utf-8", "replace").strip()
                data = json.loads(raw) if raw else {}
                return {"ok": True, "host": host, "port": target_port, "response": data}
        except Exception as exc:
            return {
                "ok": False,
                "error": "live_bridge_unavailable",
                "host": host,
                "port": target_port,
                "message": f"Live Blender bridge unreachable at {host}:{target_port}: {exc}",
            }

    if use_compact:
        _register_compact_domain_tools(server)
        return server

    if not hasattr(server, "register_tool"):
        def _register_tool(
            name: str,
            description: str,
            handler: Any,
            schema: dict[str, Any] | None = None,
        ) -> Any:
            return _compact_tool(server, name=name, description=description)(handler)

        setattr(server, "register_tool", _register_tool)

    for mod_name in discover_tool_modules():
        try:
            mod = importlib.import_module(mod_name)
            reg = getattr(mod, "register_mcp_tools", None)
            if callable(reg):
                reg(server)
        except Exception as exc:
            print(f"[omni3d-mcp] failed to load {mod_name}: {exc}", file=sys.stderr)

    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="omni3d-mcp", description="Omni3D Studio stdio MCP server")
    parser.add_argument("--check", action="store_true", help="Verify server initialization and registered tools as JSON")
    parser.add_argument("--full", action="store_true", help="Expose legacy granular toolset instead of compact 16-tool dispatch")
    ns = parser.parse_args(argv)

    server = create_server(compact=not ns.full)
    if ns.check:
        tools = anyio.run(server.list_tools)
        tool_names = [getattr(t, "name", str(t)) for t in tools]
        raw_schema = json.dumps([t.model_dump(exclude_none=True) for t in tools], ensure_ascii=False)
        print(
            json.dumps(
                {
                    "ok": True,
                    "server": "omni3d-studio",
                    "version": __version__,
                    "mode": "full" if ns.full else "compact",
                    "tool_count": len(tool_names),
                    "schema_bytes": len(raw_schema),
                    "tools": tool_names,
                },
                indent=2,
            )
        )
        return 0

    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
