"""Intelligent Multi-Engine 3D Router (`o3d.engines.router`).

Evaluates user intent, target domain (D1-D7), required capabilities, live tool availability,
GPU VRAM budget, and license preference to pick the optimal non-Blender or Blender engine(s).
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from o3d.compute_router import build_compute_plan
from o3d.director.spec import detect_domain
from o3d.engines.registry import ENGINE_CATALOG, probe_all_engines

# Bilingual keyword rules mapping task intent -> required capabilities (ordered by specificity).
_CAPABILITY_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "nanite_lumen_worlds",
        ("ue5", "unreal", "nanite", "lumen", "sequencer", "movie render queue", "mrq", "虚幻", "虚幻5", "实时电影", "漫游", "archviz walkthrough"),
    ),
    (
        "heightfield_terrain",
        ("heightfield", "terrain", "erosion", "valley", "meadow", "creek", "watershed", "cliff", "forest edge", "山谷", "溪谷", "草甸", "草原", "林缘", "地貌", "地形", "侵蚀", "悬崖", "溪流", "密林"),
    ),
    (
        "vfx_pyro_fluid_rbd",
        ("houdini", "hython", "solaris", "karma", "hda", "pyro", "flip", "vellum", "openvdb", "vdb", "fracture", "explosion", "fire", "smoke", "fluid", "爆炸", "火焰", "烟雾", "流体", "破碎", "特效"),
    ),
    (
        "pop_particles",
        ("falling leaves", "wind field", "wind-blown", "particles", "sparks", "rain", "snow", "debris", "风场", "落叶", "飘落", "叶片粒子", "粒子", "火花", "雨滴", "飞溅", "微风", "晨风"),
    ),
    (
        "vellum_cloth",
        ("vellum", "cloth sim", "drape", "cloak", "shawl", "cape", "fabric sim", "布料模拟", "披肩", "披风", "布料飘动", "粗麻布料"),
    ),
    (
        "parametric_cad",
        ("cad", "step", "stl", "3d print", "3d打印", "printable", "gear", "bolt", "enclosure", "bracket", "phone stand", "mount", "tolerance", "brep", "build123d", "freecad", "参数化", "工业零件", "齿轮", "外壳", "机械零件", "手机支架", "支架", "桌摆", "卡扣", "螺纹", "公差", "可打印"),
    ),
    (
        "vehicle_dynamics_sim",
        ("pychrono", "chrono", "car drift", "vehicle dynamics", "suspension", "tire slip", "pacejka", "tmeasy", "braking", "hairpin", "漂移", "车辆动力学", "悬架", "轮胎", "刹车", "发卡弯", "赛车"),
    ),
    (
        "unified_multiphysics",
        ("genesis", "coupled fluid", "rigid fluid", "soft body", "mpm", "sph", "gpu physics", "刚柔耦合", "流体耦合", "多物理场", "柔体"),
    ),
    (
        "physics_robotics_sim",
        ("mujoco", "urdf", "mjcf", "robotics", "simready", "contact dynamics", "rigid body", "articulation", "机械臂", "机器人仿真", "碰撞仿真", "动力学", "重心", "防倾倒"),
    ),
    (
        "sfm_photogrammetry",
        ("colmap", "pycolmap", "photogrammetry", "sfm", "multi-view", "camera pose", "photo scan", "摄影测量", "实景重建", "多视角重建", "照片重建", "实拍照片", "多视角照片"),
    ),
    (
        "gs3d_training",
        ("3dgs", "gaussian splat", "splat", "brush 3dgs", "brush splat", "ply splat", "高斯泼溅", "高斯点云"),
    ),
    (
        "ai3d_mesh_gen",
        ("hunyuan", "ai-3d", "ai 3d", "image to 3d", "image-to-3d", "text to 3d", "text-to-3d", "图生3d", "文生3d", "ai生成模型", "生成高模", "hero asset", "character mesh", "胸像", "贤者", "生物雕塑"),
    ),
    (
        "photo_to_pbr",
        ("photo to pbr", "image to pbr", "normal map", "roughness map", "procedural pbr", "tileable texture", "照片转pbr", "贴图提取", "法线贴图", "程序化材质", "pbr贴图制作"),
    ),
    (
        "glb_meshopt_compress",
        ("gltfpack", "meshopt", "glb compress", "lod optimize", "压缩glb", "减体"),
    ),
    (
        "mesh_repair_remesh",
        ("remesh", "retopo", "poisson", "decimate", "meshlab", "pymeshlab", "watertight", "non-manifold", "重拓扑", "网格修复", "减面", "泊松重建", "水密", "破面", "修模", "四边面"),
    ),
    (
        "pointcloud_tsdf",
        ("point cloud", "pointcloud", "open3d", "tsdf", "icp", "lidar", "点云", "配准"),
    ),
    (
        "spectral_path_tracing",
        ("mitsuba", "spectral", "caustic", "differentiable", "inverse render", "光学仿真", "焦散", "可微渲染", "免blender渲染"),
    ),
    (
        "realtime_lightweight",
        ("godot", "interactive", "webgpu", "game preview", "realtime preview", "web showroom", "轻量实时", "交互展厅", "网页展厅", "网页浏览", "游戏预览", "glb验证"),
    ),
    (
        "lipsync_visemes",
        ("rhubarb", "lip-sync", "lipsync", "viseme", "phoneme", "口型", "对口型"),
    ),
    (
        "video_to_audio_foley",
        ("thinksound", "v2a", "video to audio", "foley", "soundscape", "音效", "配音", "拟音", "声景"),
    ),
    (
        "character_lipsync_rig",
        ("rig", "rigging", "bvh", "mocap", "骨骼", "绑骨", "动捕", "角色动画"),
    ),
    (
        "grease_pencil_npr",
        ("grease pencil", "npr", "cel-shaded", "toon", "anime", "赛璐璐", "三渲二", "卡通渲染", "蜡笔"),
    ),
    (
        "mograph_hud_titles",
        ("after effects", "aerender", "extendscript", "aep", "hud overlay", "cyberpunk hud", "kinetic typography", "title card", "motion graphics packaging", "optical flares", "deep glow", "broadcast title", "片头字幕", "动效包装", "镜头光晕", "赛博hud", "ae合成", "ae精修", "后期包装"),
    ),
    (
        "ae_compositing_finishing",
        ("ae finishing", "after effects comp", "ae调色", "ae后期", "ae特效"),
    ),
)

# Domain-default preferred primary engines (lean, verified stack — zero dead/superseded tools).
_DOMAIN_PREFERRED_ORDER: dict[str, tuple[str, ...]] = {
    "D1": ("unreal", "blender", "houdini", "mitsuba"),
    "D2": ("hunyuan3d", "houdini", "pymeshlab", "pbr_extractor", "godot", "blender"),
    "D3": ("blender", "hunyuan3d", "rhubarb", "godot"),
    "D4": ("houdini", "pychrono", "genesis", "mujoco", "blender", "unreal"),
    "D5": ("blender", "godot", "mitsuba"),
    "D6": ("build123d", "mujoco", "pychrono", "pymeshlab", "blender"),
    "D7": ("pycolmap", "brush", "open3d", "godot", "unreal", "blender"),
}

# Domain-default supporting tools paired alongside the primary engine.
_DOMAIN_SUPPORT_MAP: dict[str, tuple[str, ...]] = {
    "D1": ("pbr_extractor", "thinksound", "mitsuba", "after_effects"),
    "D2": ("pymeshlab", "pbr_extractor", "gltfpack", "godot", "blender"),
    "D3": ("hunyuan3d", "rhubarb", "pymeshlab", "thinksound"),
    "D4": ("pychrono", "genesis", "mujoco", "pymeshlab", "thinksound", "blender", "after_effects"),
    "D5": ("after_effects", "godot", "mitsuba", "thinksound"),
    "D6": ("mujoco", "pychrono", "pymeshlab", "open3d"),
    "D7": ("pycolmap", "brush", "open3d", "gltfpack", "pymeshlab", "godot"),
}

_DOMAIN_LABELS: dict[str, str] = {
    "D1": "Photoreal Product, ArchViz & Environment Cinematics",
    "D2": "AI-3D Foundry, Worldbuilding & Game-Ready PBR Assets",
    "D3": "Character Rigging, Motion & Lip-Sync",
    "D4": "Physics & VFX Simulations",
    "D5": "MoGraph & Stylized NPR",
    "D6": "Parametric CAD & SimReady Robotics",
    "D7": "Photogrammetry, 3DGS & WebGPU",
}


# Shot-scale & archetype cues for distance/topology-aware asset sourcing.
_SHOT_SCALE_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "macro_closeup",
        ("macro", "close-up", "closeup", "85mm", "100mm", "135mm", "portrait", "face", "skin", "pore", "eyeball", "pupil", "微距", "特写", "近景", "人脸", "侧脸", "毛孔", "伤疤", "瞳孔", "锁骨"),
    ),
    (
        "organic_character_deformable",
        (
            "character",
            "creature",
            "bust",
            "fox",
            "wolf",
            "animal",
            "facial",
            "deformable",
            "retopo",
            "groom",
            "fur",
            "hair",
            "whisker",
            "角色",
            "生物",
            "胸像",
            "动物",
            "毛发",
            "胡须",
            "表情",
            "重拓扑",
            "雕塑",
        ),
    ),
    (
        "medium_hero",
        ("medium", "gauntlet", "armor", "cloak", "cloth", "gear", "mechanism", "hero prop", "50mm", "中景", "护手", "披风", "布料", "齿轮", "机械臂", "主角道具"),
    ),
    (
        "wide_env",
        ("wide", "establishing", "landscape", "terrain", "cliff", "valley", "meadow", "creek", "mountain", "forest", "pine", "tree", "35mm", "24mm", "全景", "广角", "远景", "悬崖", "山谷", "溪谷", "草甸", "林缘", "密林", "古松", "地形", "拉升"),
    ),
)


def _matches_cue(low_text: str, cue: str) -> bool:
    """Match ASCII alphanumeric cues on word boundaries so 'brushed brass' never triggers 'brush'."""
    if not cue:
        return False
    if cue.isascii() and any(ch.isalnum() for ch in cue):
        return re.search(rf"(?<![a-z0-9]){re.escape(cue)}(?![a-z0-9])", low_text) is not None
    return cue in low_text


def detect_shot_scales(prompt: str) -> list[str]:
    """Identify camera shot scales present in a brief to enforce distance-appropriate asset quality."""
    low = (prompt or "").lower()
    scales = [scale for scale, cues in _SHOT_SCALE_CUES if any(_matches_cue(low, c) for c in cues)]
    return scales or ["medium_hero"]


def build_asset_sourcing_policy(shot_scales: list[str]) -> dict[str, dict[str, Any]]:
    """Return strict asset-sourcing rules keyed by shot scale (Macro / Medium / Wide)."""
    catalog: dict[str, dict[str, Any]] = {
        "macro_closeup": {
            "preferred_sources": ["o3d_hub_scanned_assets", "kit_openpbr_uv_udim", "build123d_micro_cad"],
            "forbidden_shortcuts": [
                "raw_ai3d_without_retopo_and_uv_textures",
                "object_z_height_hard_cut_skin_hair_shader",
                "procedural_noise_only_hero_face",
                "stochastic_spectral_dispersion_flicker_in_animated_glass",
                "flat_eyeball_without_tear_meniscus_and_catchlight",
            ],
            "mandatory_checks": [
                "bind_real_uv_udim_albedo_roughness_normal_disp",
                "dual_layer_cornea_iris_plus_tear_meniscus_eyeball",
                "lens_85mm_plus_shallow_dof_if_scripted",
                "zero_non_manifold_on_hero_mesh",
                "verify_exr_resolution_matches_beauty_image",
                "export_wireframe_on_shaded_and_uv_checker_plates",
                "verify_4frame_temporal_stability_before_full_render",
            ],
        },
        "organic_character_deformable": {
            "preferred_sources": [
                "quad_retopo_houdini_quadremesh_or_quadriflow",
                "udim_32bit_exr_displacement_bake",
                "cross_dcc_groom_curves_alembic_or_usd_basiscurves",
                "four_part_eye_iris_cornea_tear_meniscus_eyelid_blend",
            ],
            "forbidden_shortcuts": [
                "triangle_decimation_only_when_deformable_facial_loops_requested",
                "single_tile_xatlas_when_udim_and_32bit_exr_disp_requested",
                "render_dcc_only_groom_without_curve_handoff_when_cross_dcc_groom_requested",
                "missing_backlit_ear_thin_skin_sss_mask_on_backlit_portrait",
                "unmuted_compositor_file_output_during_blend_audit",
            ],
            "mandatory_checks": [
                "verify_facial_edge_loop_flow_on_wireframe_on_shaded_plate",
                "verify_uv_density_and_seams_on_uv_checker_plate",
                "bind_thin_skin_sss_thickness_mask_for_backlit_ears_and_nostrils",
                "verify_exr_resolution_matches_beauty_image_and_camera_metadata",
            ],
        },
        "medium_hero": {
            "preferred_sources": ["build123d_integrated_cad_assembly", "o3d_hub_cc0_glb", "multi_layer_cloth_sim"],
            "forbidden_shortcuts": [
                "primitive_uv_sphere_cylinder_armor_joints",
                "single_layer_solidify_when_multi_layer_cloth_requested",
                "constant_24fps_cloth_during_slowmo_time_remap",
            ],
            "mandatory_checks": [
                "continuous_parent_child_joint_chain_no_floating_parts",
                "cloth_and_vfx_share_unified_sim_time_curve",
            ],
        },
        "wide_env": {
            "preferred_sources": ["houdini_heightfield_erosion", "o3d_hub_cc0_foliage_scans", "multi_plane_atmosphere_vdb"],
            "forbidden_shortcuts": [
                "flat_triangle_card_pine_on_bare_cylinder",
                "monochrome_untextured_distant_mountains",
                "zero_world_volume_when_god_rays_requested",
            ],
            "mandatory_checks": [
                "tree_trunks_rooted_into_terrain_with_secondary_branches",
                "layered_z_depth_atmosphere_and_readable_horizon_grounding",
            ],
        },
    }
    return {s: catalog[s] for s in shot_scales if s in catalog}


def detect_capabilities(prompt: str, domain: str) -> list[str]:
    low = (prompt or "").lower()
    caps: list[str] = []
    for cap, cues in _CAPABILITY_CUES:
        if any(_matches_cue(low, c) for c in cues):
            caps.append(cap)
    if not caps:
        fallback_by_domain = {
            "D1": ["spectral_path_tracing", "realtime_aaa_cinematic", "generalist_dcc_render"],
            "D2": ["ai3d_mesh_gen", "mesh_repair_remesh", "procedural_pbr"],
            "D3": ["character_lipsync_rig", "generalist_dcc_render"],
            "D4": ["vfx_pyro_fluid_rbd", "physics_robotics_sim"],
            "D5": ["grease_pencil_npr", "realtime_lightweight", "procedural_pbr"],
            "D6": ["parametric_cad", "physics_robotics_sim"],
            "D7": ["sfm_photogrammetry", "gs3d_training", "pointcloud_tsdf"],
        }
        caps.extend(fallback_by_domain.get(domain, ["generalist_dcc_render"]))
    return caps


def _is_video_or_animation_prompt(prompt: str) -> bool:
    low = (prompt or "").lower()
    cues = (
        "animation",
        "animate",
        "video",
        "mp4",
        "mov",
        "fps",
        "24fps",
        "30fps",
        "60fps",
        "dolly",
        "pan",
        "orbit",
        "turntable",
        "walkthrough",
        "timelapse",
        "slow-mo",
        "slowmo",
        "动画",
        "视频",
        "镜头推进",
        "微摇",
        "运镜",
        "动态",
        "慢动作",
        "旋转展示",
        "漫游",
        "飘落",
        "吹拂",
    )
    if any(_matches_cue(low, c) for c in cues):
        return True
    return re.search(r"\b\d+(?:\.\d+)?\s*(?:s|sec|secs|seconds)\b|\d+\s*秒", low) is not None


def _build_engine_division_table(
    *,
    domain: str,
    primary: dict[str, Any] | None,
    supporting: list[dict[str, Any]],
    req_caps: list[str],
    probe: dict[str, dict[str, Any]],
    tier: str,
) -> list[dict[str, Any]]:
    """Build an auditable Stage -> Engine division table with tiered fail-fast policies."""
    rows: list[dict[str, Any]] = []
    seen_engines: set[str] = set()

    def _lic_note(eid: str) -> str | None:
        return probe.get(eid, {}).get("license_note")

    def _expected_artifacts(eid: str, dom: str) -> list[str]:
        mapping: dict[str, list[str]] = {
            "houdini": ["work/houdini/*.obj or *.vdb or *.json (Apprentice watermark-free handoff)"],
            "build123d": ["deliverables/*.step", "deliverables/*.stl"],
            "pymeshlab": ["work/meshes/*_clean.obj or *_retopo.obj (non_manifold_edges==0)"],
            "hunyuan3d": ["work/ai3d/*_raw.glb"],
            "material_maker": ["work/textures/*_albedo.png", "work/textures/*_normal.png"],
            "pbr_extractor": ["work/textures/*_normal.png", "work/textures/*_roughness.png"],
            "mujoco": ["work/physics/mujoco_sim.json"],
            "pycolmap": ["work/sfm/sparse/"],
            "brush": ["deliverables/splats.ply"],
            "godot": ["work/godot_validation.json"],
            "mitsuba": ["deliverables/render_mitsuba.png"],
            "unreal": ["deliverables/ue5_mrq/"],
            "after_effects": ["work/ae/finishing.aep", "deliverables/*_ae_finish.mov"],
            "blender": ["work/scene.blend", "deliverables/qa_plates/wireframe.png", "deliverables/qa_plates/uv_checker.png"],
        }
        return mapping.get(eid, [f"work/{eid}_artifacts/"])

    if primary:
        pe = primary["engine"]
        seen_engines.add(pe)
        rows.append(
            {
                "stage": "primary_production",
                "engine": pe,
                "name": primary["name"],
                "tier_role": "primary",
                "role": ", ".join(primary.get("matched_capabilities") or ENGINE_CATALOG[pe].capabilities[:2]),
                "fail_policy": "hard_stop_ask_user",
                "expected_artifacts": _expected_artifacts(pe, domain),
                "license_constraints": _lic_note(pe),
            }
        )

    # Ensure key capability-matched installed supporting engines (e.g., pymeshlab/mujoco/blender) appear cleanly.
    for sup in supporting:
        se = sup["engine"]
        if se in seen_engines:
            continue
        if tier == "lite" and se in ("mitsuba", "godot") and se not in req_caps:
            continue
        seen_engines.add(se)
        rows.append(
            {
                "stage": f"support_{ENGINE_CATALOG[se].category}",
                "engine": se,
                "name": sup["name"],
                "tier_role": "supporting",
                "role": sup.get("role") or ", ".join(ENGINE_CATALOG[se].capabilities[:2]),
                "fail_policy": "logged_fallback_allowed",
                "expected_artifacts": _expected_artifacts(se, domain),
                "license_constraints": _lic_note(se),
            }
        )

    # If Houdini is Apprentice primary, explicitly add Blender Cycles for final look-dev/render handoff.
    if primary and primary["engine"] == "houdini":
        h_info = probe.get("houdini", {})
        if (h_info.get("license_tier") == "apprentice" or "solaris_karma_usd" in (h_info.get("blocked_capabilities") or [])) and "blender" not in seen_engines:
            b_info = probe.get("blender", {})
            if b_info.get("installed") and b_info.get("usable", True):
                seen_engines.add("blender")
                rows.append(
                    {
                        "stage": "final_lookdev_render",
                        "engine": "blender",
                        "name": ENGINE_CATALOG["blender"].name,
                        "tier_role": "primary",
                        "role": "Cycles AgX/ACEScg look-dev, EXR AOVs & QA plates (Houdini Apprentice Karma/USD replacement)",
                        "fail_policy": "hard_stop_ask_user",
                        "expected_artifacts": _expected_artifacts("blender", domain),
                        "license_constraints": None,
                    }
                )
    return rows


def enrich_prompt_to_brief(
    prompt: str,
    *,
    domain: str | None = None,
    tier: str = "pro",
    prefer_open_source: bool = False,
    vram_gb: float | None = None,
    engines_probe: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Layer-2 Prompt Enricher: expand colloquial user requests into a 5-Element Engineering Brief.

    Strictly obeys 3 Anti-Overengineering Guardrails:
      1. Adds ONLY the right craft/physics to realize what the user asked for (never invents unrequested props).
      2. Respects quota tier (`lite` stays lightweight; `pro`/`ultra` unlock full cross-DCC/EXR rigor).
      3. Emits a concise 2-3 line transparent summary + Engine Division Table (non-blocking when unambiguous).
    """
    norm_tier = (tier or "pro").strip().lower()
    if norm_tier not in ("lite", "pro", "ultra"):
        norm_tier = "pro"

    probe = engines_probe if engines_probe is not None else probe_all_engines()
    resolved_domain = (domain or detect_domain(prompt)).upper()
    if resolved_domain not in _DOMAIN_PREFERRED_ORDER:
        resolved_domain = "D1"

    shot_scales = detect_shot_scales(prompt)
    req_caps = detect_capabilities(prompt, resolved_domain)
    is_video = _is_video_or_animation_prompt(prompt)

    # Implicit craft & physics anchors (strictly bound to user intent + quota tier)
    craft_anchors: list[str] = []
    if resolved_domain == "D6" or "parametric_cad" in req_caps:
        craft_anchors.append("Exact parametric BREP CAD via Build123d (.step) + watertight manifold .stl (non_manifold_edges == 0)")
        if norm_tier != "lite":
            craft_anchors.append("Tolerance & center-of-mass / contact stability check (MuJoCo / manifold3d)")
    if "heightfield_terrain" in req_caps or "wide_env" in shot_scales:
        if norm_tier == "lite":
            craft_anchors.append("Clean displaced terrain + grounded botanical assets (no 5-tri card trees)")
        else:
            craft_anchors.append("Houdini HeightField terrain erosion + o3d hub CC0 multi-tier botanicals + 3-plane atmospheric depth")
    if "pop_particles" in req_caps or "vfx_pyro_fluid_rbd" in req_caps:
        if norm_tier == "lite":
            craft_anchors.append("Lightweight deterministic motion/particle pass with explicit sim disclosure")
        else:
            craft_anchors.append("True Houdini/physics wind-field or solver simulation (ban unapproved pure-Python fake-outs)")
    if "organic_character_deformable" in shot_scales:
        if norm_tier == "lite":
            craft_anchors.append("Clean watertight character mesh + basic eye catchlight & UV check")
        else:
            craft_anchors.append("Quad retopology (facial loops) + UDIM/32-bit EXR displacement + cross-DCC groom curves + 4-part eyeball + backlit thin-skin SSS")
    if "macro_closeup" in shot_scales and "organic_character_deformable" not in shot_scales:
        craft_anchors.append("85mm+ macro PBR fidelity with bound UV/UDIM maps (no raw AI-3D or Object-Z hard-cut shaders)")
    if resolved_domain == "D7" or "sfm_photogrammetry" in req_caps or "gs3d_training" in req_caps:
        craft_anchors.append("pycolmap SfM camera calibration + Brush 3DGS .ply + offline WebGPU/Godot showroom")
    if not craft_anchors:
        craft_anchors.append(f"Clean {resolved_domain} multi-engine look-dev with verified topology and physical lighting")

    material_color_standards: list[str] = [
        "Color pipeline: ACEScg linear working space -> AgX view transform",
        "Geometry hygiene: non_manifold_edges == 0 on hero meshes (PyMeshLab/manifold3d verified)",
        "PBR physical safe ranges (no #FF00FF missing textures, no clipping > 1.5%)",
    ]
    if norm_tier == "lite":
        material_color_standards.append("Lite tier: single-pass fast preview materials (skip heavy multi-tile UDIM unless requested)")

    deliverable_standards: list[str] = [
        "Engineering QA plates: Wireframe on Shaded (wireframe.png) + UV Checker (uv_checker.png)",
        "Audit gate: o3d audit scene + upstream artifact consumption check + read-only o3d-supervisor sign-off",
    ]
    if is_video:
        deliverable_standards.append(
            "Video audio standard: auditioned external CC0 spatial Foley mastered to -14.0 LUFS / peak <= -0.2 dBFS (ban silent MP4)"
        )
    if norm_tier == "ultra" or "exr" in (prompt or "").lower():
        deliverable_standards.append("Multi-Layer OpenEXR 2.0 AOVs verified via o3d audit --exr --match-image --require-camera")
    elif norm_tier == "lite":
        deliverable_standards.append("Lite tier: skip heavy multi-layer EXR & multi-hour sims; keep single-pass fast turnaround")

    # Detect genuine ambiguities (only pause user when truly unclear)
    ambiguities: list[str] = []
    if len((prompt or "").strip()) < 6:
        ambiguities.append("Prompt is very short; target subject and deliverable format (still vs video vs CAD) are ambiguous.")

    routed = route_task(
        prompt,
        domain=resolved_domain,
        prefer_open_source=prefer_open_source,
        vram_gb=vram_gb,
        engines_probe=probe,
        tier=norm_tier,
        enrich=False,
    )
    division_table = _build_engine_division_table(
        domain=resolved_domain,
        primary=routed.get("primary_engine"),
        supporting=routed.get("supporting_tools") or [],
        req_caps=req_caps,
        probe=probe,
        tier=norm_tier,
    )

    eng_chain = " -> ".join(f"{r['engine']}({r['stage']})" for r in division_table) or "blender(primary)"
    smoke_warns = routed.get("smoke_warnings") or []
    lic_notes = routed.get("license_notes") or []

    def _compact_note(text: str, limit: int = 110) -> str:
        one_line = " ".join(str(text).split())
        return one_line if len(one_line) <= limit else (one_line[: limit - 3] + "...")

    summary_lines = [
        f"[工程化补全 | {resolved_domain} · {norm_tier.upper()}] 景别={', '.join(shot_scales)} | 核心工艺={craft_anchors[0]}",
        f"[锁定引擎分工] {eng_chain}（主引擎异常硬停确认，辅助工具允许记录原因后降级）",
        f"[交付与验收底线] ACEScg/AgX + 水密零非流形 + wireframe/uv_checker 工程图"
        + (" + -14.0 LUFS 真实CC0音效" if is_video else "")
        + (f" | 注意: {_compact_note(smoke_warns[0])}" if smoke_warns else (f" | 许可边界: {_compact_note(lic_notes[0])}" if lic_notes else "")),
    ]

    five_element_brief = {
        "domain": resolved_domain,
        "domain_label": _DOMAIN_LABELS.get(resolved_domain, resolved_domain),
        "tier": norm_tier,
        "shot_scales": shot_scales,
        "is_video_or_animation": is_video,
        "implicit_craft_and_physics": craft_anchors,
        "material_and_color_standards": material_color_standards,
        "deliverable_and_qa_standards": deliverable_standards,
    }

    enriched_prompt = (
        f"{prompt.strip()} | "
        f"[Domain={resolved_domain}; Tier={norm_tier}; Scales={','.join(shot_scales)}; "
        f"Craft={'; '.join(craft_anchors[:2])}; "
        f"Standards=ACEScg->AgX, non_manifold=0, wireframe+uv_checker"
        + (", -14.0 LUFS CC0 audio" if is_video else "")
        + "]"
    )

    return {
        "ok": routed.get("ok", False),
        "original_prompt": prompt,
        "enriched_prompt": enriched_prompt,
        "five_element_brief": five_element_brief,
        "engine_division_table": division_table,
        "anti_overengineering_guardrails": {
            "no_unrequested_props": True,
            "tier_respected": norm_tier,
            "interaction_mode": "pause_for_clarification" if ambiguities else "transparent_non_blocking",
            "ambiguities": ambiguities,
        },
        "user_summary_lines": summary_lines,
        "smoke_warnings": smoke_warns,
        "license_notes": lic_notes,
        "route": routed,
    }


def route_task(
    prompt: str,
    *,
    domain: str | None = None,
    prefer_open_source: bool = False,
    vram_gb: float | None = None,
    engines_probe: dict[str, dict[str, Any]] | None = None,
    out_json: str | Path | None = None,
    tier: str = "pro",
    enrich: bool = False,
) -> dict[str, Any]:
    """Select the best 3D engine(s) for a task using live capability, smoke-test status, license boundaries & hardware scoring."""
    resolved_domain = (domain or detect_domain(prompt)).upper()
    if resolved_domain not in _DOMAIN_PREFERRED_ORDER:
        resolved_domain = "D1"

    probe = engines_probe if engines_probe is not None else probe_all_engines()

    if vram_gb is None:
        try:
            plan = build_compute_plan()
            gpus = plan["hardware"].get("gpus") or []
            vram_gb = round(max((g.get("vram_total_mib", 0) for g in gpus), default=0) / 1024.0, 2)
        except Exception:
            vram_gb = 0.0

    req_caps = detect_capabilities(prompt, resolved_domain)
    pref_order = _DOMAIN_PREFERRED_ORDER[resolved_domain]
    low_prompt = (prompt or "").lower()

    ranked: list[dict[str, Any]] = []
    disqualified: list[dict[str, Any]] = []
    smoke_warnings: list[str] = []
    license_notes: list[str] = []

    for eid, info in probe.items():
        cap_obj = ENGINE_CATALOG.get(eid)
        if cap_obj is None:
            continue
        reasons_disq: list[str] = []
        if not info.get("installed"):
            reasons_disq.append(f"not_installed ({info.get('status', 'missing')}); hint: {cap_obj.install_hint}")
        elif info.get("status") == "smoke_failed" or info.get("usable") is False:
            smoke_err = info.get("smoke_detail") or "headless smoke probe failed"
            reasons_disq.append(f"smoke_failed ({smoke_err})")
            smoke_warnings.append(f"{eid}: excluded due to failed headless smoke probe ({smoke_err})")
        if prefer_open_source and not cap_obj.is_open_source:
            reasons_disq.append("excluded_by_prefer_open_source")
        if cap_obj.vram_min_gb > 0 and vram_gb > 0 and cap_obj.vram_min_gb > (vram_gb * 0.92):
            reasons_disq.append(f"vram_exceeded (needs {cap_obj.vram_min_gb}GB > available {vram_gb}GB)")

        # Honor license-filtered effective_capabilities when present
        blocked_caps = set(info.get("blocked_capabilities") or [])
        effective_caps = info.get("effective_capabilities")
        if effective_caps is None:
            effective_caps = [c for c in cap_obj.capabilities if c not in blocked_caps]
        cap_hits = [c for c in req_caps if c in effective_caps]
        domain_match = resolved_domain in cap_obj.domains
        if eid == "brush":
            # Guard against surface-finish phrases ('brushed brass', 'wire brush') outside 3DGS context
            explicit_mention = any(
                _matches_cue(low_prompt, tok)
                for tok in ("brush 3dgs", "brush splat", "brush trainer", "brush viewer")
            ) or (_matches_cue(low_prompt, "brush") and any(_matches_cue(low_prompt, g) for g in ("3dgs", "splat", "gaussian", "ply", "colmap")))
        else:
            explicit_mention = (
                _matches_cue(low_prompt, eid)
                or (eid == "unreal" and (_matches_cue(low_prompt, "ue5") or "虚幻" in low_prompt))
                or (
                    eid == "after_effects"
                    and (
                        _matches_cue(low_prompt, "after effects")
                        or _matches_cue(low_prompt, "aerender")
                        or _matches_cue(low_prompt, "ae")
                    )
                )
            )

        if not cap_hits and not domain_match and not explicit_mention:
            continue

        score = 0.0
        score += len(cap_hits) * 40.0
        if explicit_mention:
            score += 65.0
        if domain_match:
            score += 18.0
        if eid in pref_order:
            score += (len(pref_order) - pref_order.index(eid)) * 8.0
        if cap_obj.is_open_source:
            score += 4.0
        if cap_obj.headless:
            score += 5.0
        # Anti-default-Blender nudge when a specialized non-Blender tool matched a core capability
        if eid == "blender" and any(
            c not in ("generalist_dcc_render", "character_lipsync_rig", "grease_pencil_npr", "mograph_hud_titles", "ae_compositing_finishing", "compositor_exr")
            for c in req_caps
        ):
            score -= 10.0

        entry = {
            "engine": eid,
            "name": cap_obj.name,
            "score": round(score, 2),
            "installed": bool(info.get("installed")),
            "usable": bool(info.get("installed") and info.get("status") != "smoke_failed" and info.get("usable", True)),
            "status": info.get("status", "unknown"),
            "smoke_status": info.get("smoke_status", "unverified"),
            "license_tier": info.get("license_tier"),
            "blocked_capabilities": sorted(blocked_caps),
            "matched_capabilities": cap_hits,
            "domain_match": domain_match,
            "explicit_mention": explicit_mention,
            "strengths": list(cap_obj.strengths),
            "install_hint": cap_obj.install_hint,
        }
        if reasons_disq:
            disqualified.append({**entry, "disqualified_reasons": reasons_disq})
        else:
            ranked.append(entry)

    ranked.sort(key=lambda r: r["score"], reverse=True)
    disqualified.sort(key=lambda r: r["score"], reverse=True)

    primary = ranked[0] if ranked else None
    fallback = ranked[1] if len(ranked) > 1 else None

    # Check if a higher-scoring specialized engine (like UE5 or Houdini) was disqualified due to not_installed
    recommended_upgrade = None
    if disqualified and (primary is None or disqualified[0]["score"] > primary["score"]):
        recommended_upgrade = disqualified[0]

    # Pick installed & smoke-healthy supporting tools for full-pipeline handoff
    supporting: list[dict[str, Any]] = []
    seen = {primary["engine"]} if primary else set()
    for sup_id in _DOMAIN_SUPPORT_MAP.get(resolved_domain, ()):
        if sup_id in seen:
            continue
        s_info = probe.get(sup_id, {})
        if s_info.get("installed") and s_info.get("status") != "smoke_failed" and s_info.get("usable", True):
            seen.add(sup_id)
            supporting.append({
                "engine": sup_id,
                "name": ENGINE_CATALOG[sup_id].name,
                "role": ", ".join((s_info.get("effective_capabilities") or ENGINE_CATALOG[sup_id].capabilities)[:2]),
            })

    # Collect license notes for routed engines
    for eid in ([primary["engine"]] if primary else []) + [s["engine"] for s in supporting]:
        ln = probe.get(eid, {}).get("license_note")
        if ln and ln not in license_notes:
            license_notes.append(ln)

    why_blender = None
    if primary and primary["engine"] == "blender":
        why_blender = (
            "Blender selected as primary because the requested capabilities "
            f"{req_caps} require integrated DCC rigging/NPR/look-dev or higher-ranked specialized engines "
            f"({[d['engine'] for d in disqualified[:2]]}) are not yet installed or failed smoke probe."
        )

    pipeline_steps = _build_pipeline_steps(resolved_domain, primary["engine"] if primary else "blender", [s["engine"] for s in supporting])
    shot_scales = detect_shot_scales(prompt)
    asset_sourcing_policy = build_asset_sourcing_policy(shot_scales)
    engine_division_table = _build_engine_division_table(
        domain=resolved_domain,
        primary=primary,
        supporting=supporting,
        req_caps=req_caps,
        probe=probe,
        tier=(tier or "pro").strip().lower(),
    )
    audio_policy = {
        "required_for_video_deliverables": True,
        "preferred_free_sfx_providers": ["openverse_audio", "cc0_sfx", "audio", "local"],
        "mandatory_workflow": [
            "o3d audio plan \"<brief>\" --out ./work/audio_cue_sheet.json --json",
            "o3d audio mix --cue-sheet ./work/audio_cue_sheet.json --out ./work/master.wav --json",
            "o3d audio mux --video ./work/render.mp4 --audio ./work/master.wav --out ./work/final.mp4 --json",
            "o3d audit --audio ./work/final.mp4 --json",
        ],
        "target_lufs": -14.0,
        "min_real_sample_ratio": 0.5,
        "forbidden_shortcuts": [
            "silent_mp4_video_delivery",
            "pure_sine_wave_and_white_noise_only_foley",
        ],
    }

    result: dict[str, Any] = {
        "ok": primary is not None,
        "prompt": prompt,
        "domain": resolved_domain,
        "tier": (tier or "pro").strip().lower(),
        "vram_gb": vram_gb,
        "shot_scales": shot_scales,
        "asset_sourcing_policy": asset_sourcing_policy,
        "audio_policy": audio_policy,
        "required_capabilities": req_caps,
        "primary_engine": primary,
        "fallback_engine": fallback,
        "supporting_tools": supporting,
        "engine_division_table": engine_division_table,
        "smoke_warnings": smoke_warnings,
        "license_notes": license_notes,
        "recommended_upgrade": recommended_upgrade,
        "why_blender": why_blender,
        "pipeline_steps": pipeline_steps,
        "candidates_ranked": ranked[:6],
        "disqualified_candidates": disqualified[:6],
    }

    if enrich:
        enriched = enrich_prompt_to_brief(
            prompt,
            domain=resolved_domain,
            tier=tier,
            prefer_open_source=prefer_open_source,
            vram_gb=vram_gb,
            engines_probe=probe,
        )
        result["enriched_prompt"] = enriched["enriched_prompt"]
        result["five_element_brief"] = enriched["five_element_brief"]
        result["anti_overengineering_guardrails"] = enriched["anti_overengineering_guardrails"]
        result["user_summary_lines"] = enriched["user_summary_lines"]

    if out_json:
        out_p = Path(out_json).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        result["route_json"] = str(out_p)

    return result


def _build_pipeline_steps(domain: str, primary: str, supporting: list[str]) -> list[dict[str, str]]:
    steps: list[dict[str, str]] = []
    if domain == "D6":
        steps.append({"stage": "parametric_cad", "engine": primary, "action": "Generate exact BREP STEP + watertight manifold STL + CoACD URDF/USD"})
        if "mujoco" in supporting or primary == "mujoco":
            steps.append({"stage": "physics_validation", "engine": "mujoco", "action": "Verify contact dynamics and joint limits headlessly"})
    elif domain == "D2":
        steps.append({"stage": "hero_mesh", "engine": primary, "action": "Generate or process base high-res 3D mesh"})
        if "pymeshlab" in supporting:
            steps.append({"stage": "mesh_hygiene", "engine": "pymeshlab", "action": "Isotropic remesh / watertight repair / quadric decimation"})
        if "pbr_extractor" in supporting:
            steps.append({"stage": "pbr_materials", "engine": "pbr_extractor", "action": "Generate tileable 2K/4K PBR maps headlessly"})
        elif "pbr_extractor" in supporting:
            steps.append({"stage": "pbr_materials", "engine": "pbr_extractor", "action": "Extract Normal/Roughness/AO PBR maps"})
        if "godot" in supporting:
            steps.append({"stage": "realtime_check", "engine": "godot", "action": "Validate GLB import and real-time shading headlessly"})
    elif domain == "D7":
        if "pycolmap" in ([primary] + supporting):
            steps.append({"stage": "sfm_poses", "engine": "pycolmap", "action": "Estimate camera poses and sparse point cloud"})
        if "brush" in ([primary] + supporting):
            steps.append({"stage": "gs3d_train", "engine": "brush", "action": "Train 3D Gaussian Splatting .ply on GPU"})
        steps.append({"stage": "webgpu_showroom", "engine": "o3d.gs3d", "action": "Package offline WebGPU showroom and verify first-paint"})
    elif domain == "D4":
        steps.append({"stage": "simulation", "engine": primary, "action": "Run procedural/physics simulation (Houdini VDB/RBD or MuJoCo dynamics or Blender fallback)"})
        steps.append({"stage": "render_comp", "engine": "blender" if primary != "houdini" else "houdini", "action": "Render EXR/AgX passes and mix -14.0 LUFS spatial Foley"})
    else:
        steps.append({"stage": "primary_production", "engine": primary, "action": f"Execute core {domain} scene/render stage with {primary}"})
        if supporting:
            steps.append({"stage": "supporting_passes", "engine": supporting[0], "action": f"Supplement materials/geometry/rendering via {', '.join(supporting)}"})
    return steps
