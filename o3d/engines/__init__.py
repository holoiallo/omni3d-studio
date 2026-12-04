"""Multi-engine 3D discovery, capability routing, and non-Blender execution runners."""

from o3d.engines.coords import (
    ENGINE_FRAMES,
    canonical_to_engine_point,
    convert_mesh_axes,
    engine_to_canonical_point,
    transform_point,
)
from o3d.engines.orchestrator import produce_artwork
from o3d.engines.planner import plan_production, validate_dag
from o3d.engines.recipes import EXPERT_RECIPES, list_expert_recipes, run_expert_recipe
from o3d.engines.registry import (
    ENGINE_CATALOG,
    EngineCapability,
    discover_after_effects,
    discover_ai3d_python,
    discover_freecad,
    discover_houdini,
    discover_unreal,
    probe_all_engines,
)
from o3d.engines.router import detect_capabilities, route_task
from o3d.engines.runners import (
    EngineRunError,
    ensure_ue5_template_project,
    exec_engine_script,
    run_after_effects_job,
    run_after_effects_render,
    run_brush_train,
    run_godot_validate,
    run_houdini_job,
    run_houdini_pyro_to_cycles,
    run_hunyuan3d_shape,
    run_material_maker_export,
    run_mitsuba_render,
    run_mujoco_sim,
    run_photo_to_pbr,
    run_pycolmap_sfm,
    run_pymeshlab_process,
    run_unreal_job,
    run_vdb_cycles_render,
)

__all__ = [
    "ENGINE_CATALOG",
    "EXPERT_RECIPES",
    "EngineCapability",
    "EngineRunError",
    "detect_capabilities",
    "discover_after_effects",
    "discover_ai3d_python",
    "discover_freecad",
    "discover_houdini",
    "discover_unreal",
    "list_expert_recipes",
    "plan_production",
    "probe_all_engines",
    "produce_artwork",
    "route_task",
    "run_expert_recipe",
    "validate_dag",
    "run_after_effects_job",
    "run_after_effects_render",
    "run_brush_train",
    "run_godot_validate",
    "run_houdini_job",
    "run_hunyuan3d_shape",
    "run_material_maker_export",
    "run_mitsuba_render",
    "run_mujoco_sim",
    "run_photo_to_pbr",
    "run_pycolmap_sfm",
    "run_pymeshlab_process",
    "run_unreal_job",
]
