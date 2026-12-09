"""MCP tool registrations for multi-engine discovery, intelligent routing, and non-Blender runners."""

from __future__ import annotations

from typing import Any

from o3d.engines.coords import convert_mesh_axes
from o3d.engines.orchestrator import produce_artwork
from o3d.engines.planner import plan_production
from o3d.engines.recipes import list_expert_recipes, run_expert_recipe
from o3d.engines.registry import probe_all_engines
from o3d.engines.router import route_task
from o3d.engines.runners import (
    exec_engine_script,
    run_after_effects_job,
    run_brush_train,
    run_godot_validate,
    run_houdini_job,
    run_houdini_pyro_to_cycles,
    run_hunyuan3d_shape,
    run_mitsuba_render,
    run_mujoco_sim,
    run_photo_to_pbr,
    run_pycolmap_sfm,
    run_pymeshlab_process,
    run_unreal_job,
    run_vdb_cycles_render,
)


def register_mcp_tools(server: Any) -> None:
    @server.tool(
        name="o3d_engines_status",
        description="Inspect live availability, smoke status, paths, and capabilities of all registered 3D/physics/audio/comp engines (Blender, Houdini, UE5, After Effects, Godot, PyChrono, Genesis, MuJoCo, Hunyuan3D, Build123d, PyMeshLab, Open3D, pycolmap, Brush 3DGS, ThinkSound, Rhubarb, gltfpack, Mitsuba).",
    )
    def o3d_engines_status() -> dict[str, Any]:
        engines = probe_all_engines()
        ready = [eid for eid, info in engines.items() if info.get("installed")]
        return {"ok": True, "ready_count": len(ready), "total_count": len(engines), "ready_engines": ready, "engines": engines}

    @server.tool(
        name="o3d_route_task",
        description="Select optimal 3D engine(s), enrich 5-element engineering brief, and emit context-matched active_pitfalls.",
    )
    def o3d_route_task(
        prompt: str,
        domain: str | None = None,
        tier: str = "pro",
        enrich: bool = True,
        prefer_open_source: bool = False,
        out_json: str | None = None,
    ) -> dict[str, Any]:
        return route_task(prompt, domain=domain, tier=tier, enrich=enrich, prefer_open_source=prefer_open_source, out_json=out_json)

    @server.tool(
        name="o3d_mitsuba_render",
        description="Render a mesh (OBJ/PLY/GLB) or test scene using Mitsuba 3 physically-based path tracing without Blender.",
    )
    def o3d_mitsuba_render(
        out_image: str,
        input_mesh: str | None = None,
        width: int = 1024,
        height: int = 768,
        spp: int = 64,
    ) -> dict[str, Any]:
        return run_mitsuba_render(input_mesh, out_image, width=width, height=height, spp=spp)

    @server.tool(
        name="o3d_mujoco_sim",
        description="Run a MuJoCo 4 rigid-body/URDF physics dynamics simulation and export telemetry JSON without Blender.",
    )
    def o3d_mujoco_sim(
        out_json: str,
        model_xml: str | None = None,
        steps: int = 240,
    ) -> dict[str, Any]:
        return run_mujoco_sim(model_xml, out_json, steps=steps)

    @server.tool(
        name="o3d_pymeshlab_process",
        description="Run headless PyMeshLab mesh hygiene (clean_remesh, decimate, isotropic_remesh, or Screened Poisson reconstruction).",
    )
    def o3d_pymeshlab_process(
        input_mesh: str,
        out_mesh: str,
        op: str = "clean_remesh",
        target_faces: int = 12000,
    ) -> dict[str, Any]:
        return run_pymeshlab_process(input_mesh, out_mesh, op=op, target_faces=target_faces)

    @server.tool(
        name="o3d_photo_to_pbr",
        description="Generate Albedo, Height, Normal, Roughness, and AO PBR maps from any single image offline.",
    )
    def o3d_photo_to_pbr(input_image: str, out_dir: str, normal_strength: float = 2.4) -> dict[str, Any]:
        return run_photo_to_pbr(input_image, out_dir, normal_strength=normal_strength)

    @server.tool(
        name="o3d_godot_validate",
        description="Validate a GLB/glTF asset headlessly inside Godot Engine 4.",
    )
    def o3d_godot_validate(input_glb: str) -> dict[str, Any]:
        return run_godot_validate(input_glb)

    @server.tool(
        name="o3d_hunyuan3d_generate",
        description="Generate a high-resolution 3D GLB mesh from an input image locally using Hunyuan3D-2mini on GPU.",
    )
    def o3d_hunyuan3d_generate(
        input_image: str,
        out_mesh: str,
        steps: int = 20,
        octree_resolution: int = 256,
    ) -> dict[str, Any]:
        return run_hunyuan3d_shape(input_image, out_mesh, steps=steps, octree_resolution=octree_resolution)

    @server.tool(
        name="o3d_unreal_job",
        description="Run a headless Unreal Engine 5 Python bridge job (probe, import_asset, build_lumen_stage, stage_and_render, render_mrq, run_script) via UnrealEditor-Cmd with auto-generated UE5 template project.",
    )
    def o3d_unreal_job(
        op: str,
        params: dict[str, Any] | None = None,
        uproject: str | None = None,
        render_offscreen: bool | None = None,
    ) -> dict[str, Any]:
        return run_unreal_job(op, params or {}, uproject=uproject, render_offscreen=render_offscreen)

    @server.tool(
        name="o3d_houdini_job",
        description="Run a headless SideFX Houdini hython bridge job (probe, procedural_vdb_smoke, pyro_fire_vdb_sim, voronoi_fracture_geo, export_usd_stage, run_script).",
    )
    def o3d_houdini_job(op: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return run_houdini_job(op, params or {})

    @server.tool(
        name="o3d_after_effects_job",
        description="Run an optional headless Adobe After Effects bridge job (probe, assemble_finishing, build_and_render, aerender, run_script) for MoGraph, HUD/titles, and optical lens finishing (falls back to Blender Compositor when AE is not installed).",
    )
    def o3d_after_effects_job(op: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return run_after_effects_job(op, params or {})

    @server.tool(
        name="o3d_houdini_pyro_to_cycles",
        description="Cross-engine VFX handoff: simulate real Pyro fire/smoke OpenVDB in Houdini 22 and render watermark-free AgX Blackbody volume in Blender Cycles.",
    )
    def o3d_houdini_pyro_to_cycles(
        out_dir: str,
        hero_frame: int = 14,
        voxel_size: float = 0.06,
        width: int = 1280,
        height: int = 720,
        samples: int = 48,
    ) -> dict[str, Any]:
        return run_houdini_pyro_to_cycles(
            out_dir,
            hero_frame=hero_frame,
            voxel_size=voxel_size,
            width=width,
            height=height,
            samples=samples,
        )

    @server.tool(
        name="o3d_exec_engine_script",
        description="Execute custom Python/ExtendScript(.jsx)/GDScript inside Blender, Houdini, UE5, After Effects, Godot, PyChrono, Genesis, libuipc, FlowHMR, ACE-Step, Mitsuba, MuJoCo, PyMeshLab, Open3D, Build123d, or pycolmap.",
    )
    def o3d_exec_engine_script(
        engine: str,
        script_path: str,
        params: dict[str, Any] | None = None,
        uproject: str | None = None,
        render_offscreen: bool = False,
        blend_path: str | None = None,
        silent_ecores: int = 4,
    ) -> dict[str, Any]:
        return exec_engine_script(
            engine,
            script_path,
            params=params,
            uproject=uproject,
            render_offscreen=render_offscreen,
            blend_path=blend_path,
            silent_ecores=silent_ecores,
        )

    @server.tool(
        name="o3d_convert_mesh_axes",
        description="Convert mesh coordinate axes, handedness, and metric/cm units between any two engines (blender, houdini, unreal, godot, mitsuba, gltf, mujoco).",
    )
    def o3d_convert_mesh_axes(
        in_mesh: str,
        out_mesh: str,
        src_engine: str = "houdini",
        dst_engine: str = "blender",
    ) -> dict[str, Any]:
        return convert_mesh_axes(in_mesh, out_mesh, src_engine=src_engine, dst_engine=dst_engine)

    @server.tool(
        name="o3d_pycolmap_sfm",
        description="Run COLMAP Structure-from-Motion camera pose estimation & sparse reconstruction via pycolmap.",
    )
    def o3d_pycolmap_sfm(image_dir: str, out_dir: str) -> dict[str, Any]:
        return run_pycolmap_sfm(image_dir, out_dir)

    @server.tool(
        name="o3d_brush_train_3dgs",
        description="Train a 3D Gaussian Splatting .ply file on GPU using Brush WGPU CLI.",
    )
    def o3d_brush_train_3dgs(dataset_dir: str, out_ply: str, total_steps: int = 5000) -> dict[str, Any]:
        return run_brush_train(dataset_dir, out_ply, total_steps=total_steps)

    @server.tool(
        name="o3d_vdb_cycles_render",
        description="Render any OpenVDB .vdb file watermark-free in Blender Cycles with AgX Blackbody volume shading.",
    )
    def o3d_vdb_cycles_render(
        vdb_path: str,
        out_image: str,
        width: int = 1280,
        height: int = 720,
        samples: int = 48,
    ) -> dict[str, Any]:
        return run_vdb_cycles_render(vdb_path, out_image, width=width, height=height, samples=samples)

    @server.tool(
        name="o3d_plan_production",
        description="Decompose a complex multi-domain 3D brief into a validated multi-stage multi-engine DAG (Hub fetch, AI-3D, PyMeshLab, Photo-to-PBR, Houdini VFX, Blender/UE5/Mitsuba/AE assembly & audit gate).",
    )
    def o3d_plan_production(
        prompt: str,
        domain: str | None = None,
        prefer_open_source: bool = False,
        out_json: str | None = None,
    ) -> dict[str, Any]:
        return plan_production(prompt, domain=domain, prefer_open_source=prefer_open_source, out_json=out_json)

    @server.tool(
        name="o3d_run_expert_recipe",
        description="List or run built-in expert script recipes (houdini_hero_shatter, houdini_pyro_substep_vdb, houdini_viscous_flip_fluid, houdini_terrain_heightfield, houdini_vellum_cloth, mitsuba_glass_caustics, ue5_lumen_pbr_showcase, ae_cinema_hud_finishing, ae_anime_satsuei_multipass, blender_popreq_vrm_npr).",
    )
    def o3d_run_expert_recipe(
        recipe_id: str,
        out_dir: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if recipe_id == "list":
            return {"ok": True, "recipes": list_expert_recipes()}
        return run_expert_recipe(recipe_id, out_dir=out_dir, params=params)

    @server.tool(
        name="o3d_produce_artwork",
        description="Autonomous end-to-end 3D artwork producer: plans multi-engine DAG, fetches free online CC0 Hub assets on demand, runs Houdini VFX if requested, assembles & renders in Blender Cycles or UE5 Lumen, runs o3d audit, and writes CREDITS.md.",
    )
    def o3d_produce_artwork(
        prompt: str,
        out_dir: str,
        target_engine: str = "auto",
        input_image: str | None = None,
        input_mesh: str | None = None,
        width: int = 1280,
        height: int = 720,
        samples: int = 48,
    ) -> dict[str, Any]:
        return produce_artwork(
            prompt,
            out_dir=out_dir,
            target_engine=target_engine,
            input_image=input_image,
            input_mesh=input_mesh,
            width=width,
            height=height,
            samples=samples,
        )
