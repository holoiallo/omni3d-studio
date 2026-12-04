"""Multi-stage Autonomous 3D Production DAG Planner (`o3d.engines.planner`).

Decomposes complex multi-domain 3D briefs into a validated, acyclic directed graph (DAG)
of specialized stages, picking the strongest installed 3D engine per stage with explicit
artifact I/O contracts, coordinate handoff rules, and expert playbook citations.
"""

from __future__ import annotations

from collections import deque
import json
from pathlib import Path
from typing import Any

from o3d.compute_router import build_compute_plan
from o3d.director.spec import detect_domain
from o3d.engines.coords import ENGINE_FRAMES
from o3d.engines.registry import probe_all_engines
from o3d.engines.router import detect_capabilities

_STAGE_CUES: dict[str, tuple[str, ...]] = {
    "ai3d_gen": (
        "ai-3d", "ai 3d", "image to 3d", "image-to-3d", "text to 3d", "text-to-3d",
        "hunyuan", "hero asset", "custom mesh", "sculpture", "creature", "monster",
        "生成模型", "图生3d", "文生3d", "雕像", "怪兽", "英雄资产",
    ),
    "material_pbr": (
        "pbr", "material", "texture", "wood", "stone", "metal", "concrete", "moss",
        "fabric", "shader", "ptex", "材质", "贴图", "纹理", "苔藓", "石材", "金属",
    ),
    "cad_engineering": (
        "cad", "step", "stl", "3d print", "3d打印", "gear", "bolt", "enclosure",
        "tolerance", "brep", "flange", "bracket", "参数化", "齿轮", "外壳", "机械零件",
    ),
    "physics_sim": (
        "mujoco", "urdf", "mjcf", "robotics", "simready", "contact dynamics",
        "articulation", "robot", "机械臂", "机器人", "仿真", "动力学",
    ),
    "vfx_sim": (
        "pyro", "fire", "smoke", "explosion", "flame", "fluid", "water", "splash",
        "fracture", "destruction", "voronoi", "rbd", "vdb", "vellum", "cloth",
        "火", "火焰", "烟雾", "爆炸", "流体", "水花", "破碎", "坍塌", "布料", "特效",
    ),
    "character_motion": (
        "character", "rig", "rigging", "bvh", "mocap", "walk", "run", "dance",
        "lip-sync", "lipsync", "viseme", "dialogue", "speech",
        "角色", "人物", "绑骨", "骨骼", "动捕", "口型", "说话", "行走",
    ),
    "photogrammetry_3dgs": (
        "3dgs", "gaussian", "splat", "photogrammetry", "colmap", "sfm", "scan",
        "point cloud", "pointcloud", "高斯", "摄影测量", "实景重建", "点云",
    ),
    "realtime_aaa": (
        "ue5", "unreal", "nanite", "lumen", "sequencer", "mrq", "walkthrough",
        "archviz", "cinematic world", "虚幻", "漫游", "大场景",
    ),
    "interactive_web": (
        "godot", "webgpu", "three.js", "threejs", "interactive", "game ready",
        "game-ready", "展厅", "网页预览", "游戏资产",
    ),
    "spectral_optics": (
        "mitsuba", "spectral", "caustic", "glass", "diamond", "sapphire", "prism",
        "differentiable", "焦散", "光学", "折射", "宝石",
    ),
    "stylized_npr": (
        "npr", "toon", "cel", "anime", "grease pencil", "mograph", "cloner",
        "赛璐璐", "三渲二", "卡通", "风格化", "图形动效",
    ),
    "ae_finishing": (
        "after effects", "aerender", "extendscript", "aep", "hud", "title card",
        "optical flares", "deep glow", "kinetic typography", "broadcast title",
        "片头字幕", "动效包装", "镜头光晕", "赛博hud", "ae合成", "ae精修", "后期包装",
    ),
}


def _has_cue(low: str, key: str) -> bool:
    return any(c in low for c in _STAGE_CUES.get(key, ()))


def _coord_handoff_note(src_engine: str | None, dst_engine: str | None) -> str | None:
    if not src_engine or not dst_engine or src_engine == dst_engine:
        return None
    s_key = src_engine.lower()
    d_key = dst_engine.lower()
    sf = ENGINE_FRAMES.get(s_key)
    df = ENGINE_FRAMES.get(d_key)
    if sf is None or df is None:
        return None
    if (sf.up_axis, sf.handedness, sf.units_per_meter) == (df.up_axis, df.handedness, df.units_per_meter):
        return None
    return (
        f"{s_key} ({sf.handedness}, {sf.up_axis} up, {sf.units_per_meter} u/m) -> "
        f"{d_key} ({df.handedness}, {df.up_axis} up, {df.units_per_meter} u/m): "
        f"run `o3d engines convert-axes --from {s_key} --to {d_key}` or use GLB/USD Interchange"
    )


def validate_dag(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate that stage nodes form an acyclic DAG with valid dependencies and terminal audit."""
    if not nodes:
        raise ValueError("Production DAG must contain at least one stage node.")
    by_id: dict[str, dict[str, Any]] = {}
    for node in nodes:
        nid = str(node.get("id") or "").strip()
        if not nid:
            raise ValueError("Every DAG node must have a non-empty 'id'.")
        if nid in by_id:
            raise ValueError(f"Duplicate DAG node id: {nid!r}")
        by_id[nid] = node

    indegree: dict[str, int] = {nid: 0 for nid in by_id}
    children: dict[str, list[str]] = {nid: [] for nid in by_id}
    for nid, node in by_id.items():
        for dep in node.get("depends_on") or []:
            dep_id = str(dep)
            if dep_id not in by_id:
                raise ValueError(f"DAG node {nid!r} depends on missing node {dep_id!r}")
            indegree[nid] += 1
            children[dep_id].append(nid)

    q = deque([nid for nid, deg in indegree.items() if deg == 0])
    topo_order: list[str] = []
    while q:
        cur = q.popleft()
        topo_order.append(cur)
        for nxt in children[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                q.append(nxt)

    if len(topo_order) != len(by_id):
        raise ValueError("Cycle detected in production DAG.")
    if "audit_verify" not in by_id:
        raise ValueError("Production DAG must include mandatory terminal 'audit_verify' gate.")

    return {
        "valid": True,
        "node_count": len(by_id),
        "topo_order": topo_order,
    }


def plan_production(
    prompt: str,
    *,
    domain: str | None = None,
    prefer_open_source: bool = False,
    vram_gb: float | None = None,
    engines_probe: dict[str, dict[str, Any]] | None = None,
    out_json: str | Path | None = None,
) -> dict[str, Any]:
    """Compile a 3D brief into a validated multi-stage multi-engine execution DAG."""
    cleaned = str(prompt or "").strip()
    if not cleaned:
        raise ValueError("Prompt must be a non-empty string.")
    low = cleaned.lower()
    resolved_domain = (domain or detect_domain(cleaned)).upper()
    probe = engines_probe if engines_probe is not None else probe_all_engines()

    if vram_gb is None:
        try:
            plan = build_compute_plan()
            gpus = plan["hardware"].get("gpus") or []
            vram_gb = round(max((g.get("vram_total_mib", 0) for g in gpus), default=0) / 1024.0, 2)
        except Exception:
            vram_gb = 0.0

    def _is_usable(eid: str) -> bool:
        info = probe.get(eid) or {}
        if not info.get("installed"):
            return False
        if prefer_open_source and eid in {"unreal", "houdini", "after_effects"}:
            return False
        return True

    def _pick_first(cands: tuple[str, ...], fallback: str = "blender") -> str:
        for eid in cands:
            if _is_usable(eid):
                return eid
        return fallback if _is_usable(fallback) else cands[0]

    req_caps = detect_capabilities(cleaned, resolved_domain)
    want_cad = resolved_domain == "D6" or _has_cue(low, "cad_engineering")
    want_physics = _has_cue(low, "physics_sim") or (resolved_domain == "D6" and ("urdf" in low or "robot" in low or "机械臂" in low))
    want_3dgs = resolved_domain == "D7" or _has_cue(low, "photogrammetry_3dgs")
    want_ai3d = _has_cue(low, "ai3d_gen") or (resolved_domain == "D2" and not want_cad)
    want_vfx = resolved_domain == "D4" or _has_cue(low, "vfx_sim")
    want_char = resolved_domain == "D3" or _has_cue(low, "character_motion")
    want_pbr = _has_cue(low, "material_pbr") or resolved_domain in {"D1", "D2", "D4", "D5"}
    want_npr = resolved_domain == "D5" or _has_cue(low, "stylized_npr")
    want_optics = _has_cue(low, "spectral_optics")
    want_ue5 = _has_cue(low, "realtime_aaa") or (resolved_domain == "D2" and _is_usable("unreal") and not want_npr)
    want_godot = _has_cue(low, "interactive_web")
    want_ae_finishing = _has_cue(low, "ae_finishing")

    stages: list[dict[str, Any]] = []
    mesh_producers: list[str] = []
    stage_inputs_for_assembly: list[str] = []

    # 1. Online On-Demand Asset Hub Fetch (zero bulk download)
    if not (want_cad and not want_vfx and not want_ai3d):
        stages.append(
            {
                "id": "hub_assets",
                "stage": "Online On-Demand Asset Resolution",
                "engine": "o3d_hub",
                "installed": True,
                "inputs": ["creative_brief"],
                "outputs": ["hub_bundle", "hdri_env", "pbr_maps", "cc0_sfx_stems"],
                "depends_on": [],
                "expert_playbook": "references/audio-sound-design.md",
                "command_hint": (
                    "o3d hub search models <query> --provider quaternius/polyhaven && "
                    "o3d hub get polyhaven <hdri_id> --domain hdri --res 2k && "
                    "o3d hub get ambientcg <mat_id> --domain materials --res 2k && "
                    "o3d audio search \"<sfx_query>\" --json"
                ),
            }
        )
        stage_inputs_for_assembly.append("hub_assets")

    # 2. CAD / Robotics Engineering (D6)
    if want_cad:
        cad_eng = _pick_first(("build123d",), fallback="build123d")
        stages.append(
            {
                "id": "cad_model",
                "stage": "Parametric BREP CAD & Watertight STL",
                "engine": cad_eng,
                "installed": _is_usable(cad_eng),
                "inputs": ["creative_brief"],
                "outputs": ["step_cad", "mesh_stl", "simready_usd"],
                "depends_on": [],
                "expert_playbook": "references/domains/D6_cad_simready.md",
                "command_hint": "o3d cad planetary-gear --out ./work/cad --json",
            }
        )
        mesh_producers.append("cad_model")
        stage_inputs_for_assembly.append("cad_model")

    if want_physics:
        phys_eng = _pick_first(("mujoco", "blender"), fallback="mujoco")
        deps = ["cad_model"] if "cad_model" in [s["id"] for s in stages] else []
        stages.append(
            {
                "id": "physics_sim",
                "stage": "Contact Dynamics & Robotics Simulation",
                "engine": phys_eng,
                "installed": _is_usable(phys_eng),
                "inputs": ["simready_usd"] if deps else ["creative_brief"],
                "outputs": ["physics_telemetry"],
                "depends_on": deps,
                "expert_playbook": "references/engines/oss-engines-playbook.md",
                "command_hint": "o3d engines run mujoco --out ./work/physics.json --steps 240 --json",
            }
        )

    # 3. 3DGS / Photogrammetry (D7)
    if want_3dgs:
        sfm_eng = _pick_first(("pycolmap", "open3d"), fallback="pycolmap")
        stages.append(
            {
                "id": "sfm_poses",
                "stage": "SfM Camera Calibration & Sparse Cloud",
                "engine": sfm_eng,
                "installed": _is_usable(sfm_eng),
                "inputs": ["photo_set"],
                "outputs": ["colmap_dataset"],
                "depends_on": [],
                "expert_playbook": "references/domains/D7_3dgs_webgpu.md",
                "command_hint": "o3d engines run pycolmap --input ./photos --out ./work/colmap --json",
            }
        )
        gs_eng = _pick_first(("brush", "open3d"), fallback="brush")
        stages.append(
            {
                "id": "gs3d_train",
                "stage": "3D Gaussian Splatting Training",
                "engine": gs_eng,
                "installed": _is_usable(gs_eng),
                "inputs": ["colmap_dataset"],
                "outputs": ["ply_splat"],
                "depends_on": ["sfm_poses"],
                "expert_playbook": "references/engines/oss-engines-playbook.md",
                "command_hint": "o3d engines run brush --input ./work/colmap --out ./work/splat.ply --steps 5000 --json",
            }
        )
        stage_inputs_for_assembly.append("gs3d_train")

    # 4. AI-3D Hero Asset Generation (D2/D3/D5)
    if want_ai3d and not want_cad:
        ai_eng = _pick_first(("hunyuan3d", "blender"), fallback="hunyuan3d")
        stages.append(
            {
                "id": "ai3d_hero",
                "stage": "AI-3D Hero Mesh Generation (from Concept Image)",
                "engine": ai_eng,
                "installed": _is_usable(ai_eng),
                "inputs": ["reference_image"],
                "outputs": ["raw_mesh_glb"],
                "depends_on": [],
                "expert_playbook": "references/engines/oss-engines-playbook.md",
                "command_hint": "o3d engines run hunyuan3d --input ./concept.png --out ./work/hero_raw.glb --steps 20 --json",
            }
        )
        mesh_producers.append("ai3d_hero")

    # 5. Headless Mesh Hygiene & UV Unwrapping
    if "ai3d_hero" in mesh_producers or (resolved_domain == "D2" and not want_cad):
        geo_eng = _pick_first(("pymeshlab", "open3d", "blender"), fallback="pymeshlab")
        deps = ["ai3d_hero"] if "ai3d_hero" in mesh_producers else (["hub_assets"] if "hub_assets" in stage_inputs_for_assembly else [])
        stages.append(
            {
                "id": "mesh_hygiene",
                "stage": "Mesh Repair, Remesh & Non-Overlapping UV",
                "engine": geo_eng,
                "installed": _is_usable(geo_eng),
                "inputs": ["raw_mesh_glb"],
                "outputs": ["clean_mesh_glb"],
                "depends_on": deps,
                "expert_playbook": "references/engines/oss-engines-playbook.md",
                "command_hint": "o3d engines run pymeshlab --input ./work/hero_raw.glb --out ./work/hero_clean.glb --op clean_remesh --target-faces 16000 --json",
            }
        )
        stage_inputs_for_assembly.append("mesh_hygiene")

    # 6. Procedural / PBR Material Synthesis
    if want_pbr and not want_cad:
        mat_eng = _pick_first(("pbr_extractor",), fallback="pbr_extractor")
        mat_deps = ["hub_assets"] if "hub_assets" in stage_inputs_for_assembly else []
        stages.append(
            {
                "id": "material_pbr",
                "stage": "PBR Material Synthesis & Channel Export",
                "engine": mat_eng,
                "installed": _is_usable(mat_eng),
                "inputs": ["hub_bundle"] if mat_deps else ["creative_brief"],
                "outputs": ["pbr_maps"],
                "depends_on": mat_deps,
                "expert_playbook": "references/engines/oss-engines-playbook.md",
                "command_hint": (
                    "o3d hub get materialmaker <id> --out ./work/mats && "
                    "o3d engines run material_maker --input ./work/mats/mat.ptex --out ./work/pbr --size 2048 --json"
                    if mat_eng == "material_maker"
                    else "o3d engines run pbr --input ./albedo.png --out ./work/pbr --json"
                ),
            }
        )
        stage_inputs_for_assembly.append("material_pbr")

    # 7. VFX Simulation (Pyro / RBD / VDB)
    if want_vfx:
        vfx_eng = _pick_first(("houdini", "blender"), fallback="blender")
        stages.append(
            {
                "id": "vfx_sim",
                "stage": "Pyro / Fluid / Voronoi RBD Simulation -> OpenVDB/OBJ",
                "engine": vfx_eng,
                "installed": _is_usable(vfx_eng),
                "inputs": ["creative_brief"],
                "outputs": ["vdb_volume", "fracture_obj"],
                "depends_on": [],
                "expert_playbook": "references/engines/houdini22-playbook.md" if vfx_eng == "houdini" else "references/domains/D4_vfx_sim.md",
                "command_hint": (
                    "o3d engines run houdini --op pyro_fire_vdb_sim --out ./work/pyro.vdb --steps 16 --json"
                    if vfx_eng == "houdini"
                    else "o3d vfx sim --preset pyro_vdb --out ./work/vfx --engine blender --json"
                ),
            }
        )
        stage_inputs_for_assembly.append("vfx_sim")

    # 8. Character Rigging, BVH Retargeting & Lip-Sync
    if want_char:
        char_deps = ["mesh_hygiene"] if "mesh_hygiene" in stage_inputs_for_assembly else (["hub_assets"] if "hub_assets" in stage_inputs_for_assembly else [])
        stages.append(
            {
                "id": "character_motion",
                "stage": "Rigging, CMU BVH Retargeting, IK Foot-Lock & Lip-Sync",
                "engine": "blender",
                "installed": _is_usable("blender"),
                "inputs": ["clean_mesh_glb", "bvh_motion"],
                "outputs": ["animated_rig_blend"],
                "depends_on": char_deps,
                "expert_playbook": "references/domains/D3_character_motion.md",
                "command_hint": "o3d hub get cmu_bvh 07_01_walk && o3d motion retarget --help",
            }
        )
        stage_inputs_for_assembly.append("character_motion")

    # 9. Final Stage Assembly & Look-Dev Rendering
    if want_ue5 and not want_npr and not want_char:
        render_eng = _pick_first(("unreal", "blender"), fallback="blender")
    elif want_optics and not want_vfx and not want_char:
        render_eng = _pick_first(("mitsuba", "blender"), fallback="blender")
    elif want_godot and not want_vfx and not want_ue5:
        render_eng = _pick_first(("godot", "blender"), fallback="blender")
    else:
        render_eng = _pick_first(("blender", "unreal", "mitsuba"), fallback="blender")

    # Deduplicate assembly deps preserving order
    seen_deps: set[str] = set()
    assembly_deps: list[str] = []
    for d in stage_inputs_for_assembly:
        if d not in seen_deps:
            seen_deps.add(d)
            assembly_deps.append(d)

    # Compute explicit coordinate handoff warnings between upstream engines and render_eng
    handoffs: list[str] = []
    stage_by_id = {s["id"]: s for s in stages}
    for dep_id in assembly_deps:
        up_eng = stage_by_id[dep_id]["engine"]
        note = _coord_handoff_note(up_eng, render_eng)
        if note:
            handoffs.append(note)

    if render_eng == "unreal":
        asm_cmd = "o3d engines run unreal --op stage_and_render --input ./work/hero_clean.glb --out ./work/ue5_final.png --render-offscreen --json"
        asm_playbook = "references/engines/ue5-playbook.md"
    elif render_eng == "mitsuba":
        asm_cmd = "o3d engines run mitsuba --input ./work/hero_clean.glb --out ./work/mitsuba_final.png --spp 128 --json"
        asm_playbook = "references/engines/oss-engines-playbook.md"
    elif render_eng == "godot":
        asm_cmd = "o3d engines run godot --input ./work/hero_clean.glb --json"
        asm_playbook = "references/engines/oss-engines-playbook.md"
    else:
        asm_cmd = "o3d director compile \"...\" --out ./work && o3d build ./work/spec.json --out ./work --json && o3d render ./work/scene.blend --out ./work/renders --frames 1-24 --mp4 ./work/final.mp4 --json"
        asm_playbook = "references/engines/cross-engine-handoff.md"

    stages.append(
        {
            "id": "stage_assembly_render",
            "stage": "Real-Asset Scene Assembly, Lighting & Final Render",
            "engine": render_eng,
            "installed": _is_usable(render_eng),
            "inputs": ["hub_bundle", "clean_mesh_glb", "pbr_maps", "vdb_volume"],
            "outputs": ["render_frames", "scene_stage"],
            "depends_on": assembly_deps,
            "coord_handoffs": handoffs,
            "expert_playbook": asm_playbook,
            "command_hint": asm_cmd,
        }
    )

    # 9b. Mandatory 3D Spatial Audio & External CC0 SFX Stage (for all cinematic/animation/VFX briefs)
    want_audio = (not want_cad) or want_vfx or want_char or any(
        k in low for k in ("video", "mp4", "film", "cinematic", "animation", "audio", "sfx", "sound", "foley", "视频", "短片", "动画", "音效", "配音")
    )
    audit_deps = ["stage_assembly_render"]
    if want_ae_finishing:
        use_ae = _is_usable("after_effects")
        fin_engine = "after_effects" if use_ae else _pick_first(("blender",), fallback="blender")
        stages.append(
            {
                "id": "post_finishing_comp",
                "stage": "2D/2.5D MoGraph, HUD, Title & Optical Lens Finishing",
                "engine": fin_engine,
                "installed": _is_usable(fin_engine),
                "inputs": ["render_frames"],
                "outputs": ["finishing_aep", "finished_video"] if use_ae else ["composited_frames", "finished_video"],
                "depends_on": ["stage_assembly_render"],
                "expert_playbook": (
                    "references/engines/after-effects-playbook.md"
                    if use_ae
                    else "references/engines/cross-engine-handoff.md"
                ),
                "fallback_note": (
                    None
                    if use_ae
                    else "Adobe After Effects not installed or excluded by --prefer-open-source; falling back to headless Blender Compositor."
                ),
                "command_hint": (
                    "o3d engines run after_effects --op build_and_render --input ./work/renders/frame_0001.exr --out ./work/ae_finish.mov --title \"TITLE\" --hud \"O3D // 24FPS\" --json"
                    if use_ae
                    else "o3d comp --help  # Headless Blender/EXR 32-bit compositor finishing fallback"
                ),
            }
        )
        audit_deps = ["post_finishing_comp"]
    if want_audio:
        audio_deps = ["hub_assets"] if "hub_assets" in [s["id"] for s in stages] else []
        stages.append(
            {
                "id": "spatial_audio",
                "stage": "External CC0 SFX Retrieval, 3D Spatial Foley Mixing & -14.0 LUFS Mastering",
                "engine": "o3d_audio",
                "installed": True,
                "inputs": ["creative_brief", "cc0_sfx_stems"] if audio_deps else ["creative_brief"],
                "outputs": ["audio_cue_sheet_json", "master_wav", "audio_manifest_json"],
                "depends_on": audio_deps,
                "expert_playbook": "references/audio-sound-design.md",
                "command_hint": (
                    "o3d audio plan \"...\" --out ./work/audio_cue_sheet.json --json && "
                    "o3d audio mix --cue-sheet ./work/audio_cue_sheet.json --out ./work/master.wav --json && "
                    "o3d audio mux --video ./work/render.mp4 --audio ./work/master.wav --out ./work/final.mp4 --json"
                ),
            }
        )
        audit_deps.append("spatial_audio")

    # 10. Mandatory Terminal Audit & Visual/Audio Verification Gate
    stages.append(
        {
            "id": "audit_verify",
            "stage": "Zero-Token Visual & Audio Hard Audit, Inspection & Attribution Credits",
            "engine": "o3d_audit",
            "installed": True,
            "inputs": ["render_frames", "scene_stage", "master_wav", "audio_manifest_json"] if want_audio else ["render_frames", "scene_stage"],
            "outputs": ["audit_report", "credits_md"],
            "depends_on": audit_deps,
            "expert_playbook": "SKILL.md",
            "command_hint": (
                "o3d audit ./work/scene.blend --json && o3d audit --audio ./work/final.mp4 --json && "
                "o3d hub credits ./work && inspect final render via read_file"
                if want_audio
                else "o3d audit ./work/scene.blend --json && o3d hub credits ./work && inspect final render via read_file"
            ),
        }
    )

    dag_check = validate_dag(stages)

    payload: dict[str, Any] = {
        "ok": True,
        "prompt": cleaned,
        "primary_domain": resolved_domain,
        "vram_gb": vram_gb,
        "required_capabilities": req_caps,
        "stage_count": len(stages),
        "dag": dag_check,
        "stages": stages,
    }
    if out_json:
        p = Path(out_json).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        payload["saved_to"] = str(p)
    return payload
