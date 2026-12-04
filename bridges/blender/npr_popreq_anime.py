"""D5 Japanese Theatrical Anime NPR Bridge (`Popreq / Hurray!` MToon 1.0 + Standard + Halation).

Portable Blender 4.2 - 5.3+ bridge script with zero hardcoded machine paths.
Integrates open-source `saturday06/VRM-Addon-for-Blender` (`io_scene_vrm`, MToon 1.0 + Color-Trace outlines),
world-space humanoid armature posing (`aim_bone_world` + depsgraph `ground_snap_armature`),
non-destructive outfit/hair tinting (for customizing frontier teen & elder craftsman looks from CC0 VRM bases),
anime background painting shaders (`ShaderToRGB` + Airlight), and Popreq-style Photography Compositor
(`Standard` view transform + warm `Fog Glow` Halation + subtle edge dispersion).
"""

from __future__ import annotations

import addon_utils
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _compat  # noqa: E402


def resolve_o3d_home() -> Path:
    """Resolve O3D_HOME portably without hardcoded drive paths."""
    env_home = os.environ.get("O3D_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    cfg_file = Path.home() / ".omni3d" / "config.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("home"):
                return Path(str(data["home"])).expanduser().resolve()
        except Exception:
            pass
    return (Path.home() / ".omni3d").resolve()


def enable_vrm_addon(o3d_home: Path | None = None) -> bool:
    """Install (if unpacked under <O3D_HOME>/tools/blender_addons) and enable `io_scene_vrm`."""
    home = o3d_home or resolve_o3d_home()
    user_addons = Path(bpy.utils.user_resource("SCRIPTS", path="addons", create=True))
    pkg_dir = user_addons / "io_scene_vrm"
    src_dir = home / "tools" / "blender_addons" / "vrm_addon_unpacked"
    if not pkg_dir.exists() and src_dir.is_dir():
        shutil.copytree(src_dir, pkg_dir)
    if str(user_addons) not in sys.path:
        sys.path.insert(0, str(user_addons))
    addon_utils.modules_refresh()
    try:
        addon_utils.enable("io_scene_vrm", default_set=True, persistent=False)
        return hasattr(bpy.ops.import_scene, "vrm")
    except Exception:
        return False


def aim_bone_world(arm: Any, bone_name: str, target_world_dir: Vector, twist_deg: float = 0.0) -> None:
    """Aim a humanoid pose bone's head->tail vector toward `target_world_dir` cleanly in world space."""
    pb = arm.pose.bones.get(bone_name)
    if pb is None:
        return
    pb.rotation_mode = "QUATERNION"
    bpy.context.view_layer.update()
    head_w = arm.matrix_world @ pb.head
    tail_w = arm.matrix_world @ pb.tail
    cur_dir = tail_w - head_w
    if cur_dir.length < 1e-6 or target_world_dir.length < 1e-6:
        return
    cur_dir.normalize()
    tgt_dir = target_world_dir.normalized()
    q_world = cur_dir.rotation_difference(tgt_dir)
    if abs(twist_deg) > 1e-3:
        q_world = Quaternion(tgt_dir, math.radians(twist_deg)) @ q_world

    m_world_3 = (arm.matrix_world @ pb.matrix).to_3x3().normalized()
    q_m = m_world_3.to_quaternion()
    q_local_delta = q_m.inverted() @ q_world @ q_m
    pb.rotation_quaternion = pb.rotation_quaternion @ q_local_delta
    bpy.context.view_layer.update()


def ground_snap_armature(arm: Any, ground_z: float = 0.0, sink_margin: float = 0.015) -> float:
    """Snap a posed VRM armature's lowest evaluated mesh vertex flush onto `ground_z`."""
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    min_z = 9999.0
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.parent == arm:
            ev = obj.evaluated_get(depsgraph)
            mw = ev.matrix_world
            for vt in ev.data.vertices:
                wz = (mw @ vt.co).z
                if wz < min_z:
                    min_z = wz
    if min_z < 9000.0:
        arm.location.z += float(ground_z) - (min_z + float(sink_margin))
        bpy.context.view_layer.update()
    return min_z


def import_and_tune_vrm_character(
    vrm_path: str | Path,
    *,
    role_tag: str = "Hero",
    top_tint: tuple[float, float, float] | None = None,
    bottom_tint: tuple[float, float, float] | None = None,
    hair_tint: tuple[float, float, float] | None = None,
    rim_color: tuple[float, float, float] = (1.0, 0.82, 0.44),
    shade_cool_indigo: tuple[float, float, float] = (0.36, 0.44, 0.72),
    skin_shade_warm: tuple[float, float, float] = (0.76, 0.50, 0.52),
) -> tuple[Any, list[Any], int]:
    """Import a `.vrm` character and calibrate its MToon 1.0 shaders to Popreq/Hurray! cinema look."""
    before_objs = set(bpy.data.objects)
    bpy.ops.import_scene.vrm(filepath=str(Path(vrm_path).resolve()))
    new_objs = [o for o in bpy.data.objects if o not in before_objs]
    arm = next((o for o in new_objs if o.type == "ARMATURE"), None)
    meshes = [o for o in new_objs if o.type == "MESH"]
    if arm is not None:
        arm.name = f"VRM_Armature_{role_tag}"
    for m_obj in meshes:
        m_obj.name = f"VRM_{role_tag}_{m_obj.name}"
        m_obj["o3d_hero"] = True
        m_obj["o3d_overlap_ok"] = True

    seen_mats = {mat for o in meshes for mat in o.data.materials if mat is not None}
    tuned = 0
    for mat in seen_mats:
        ext = getattr(mat, "vrm_addon_extension", None)
        mt1 = getattr(ext, "mtoon1", None) if ext else None
        if not (mt1 and getattr(mt1, "enabled", False)):
            continue
        pbr = mt1.pbr_metallic_roughness
        mtoon = mt1.extensions.vrmc_materials_mtoon
        nm = mat.name.upper()
        try:
            mtoon.shading_toony_factor = 0.88
            mtoon.shading_shift_factor = -0.06
            mtoon.rim_lighting_mix_factor = 0.85
            mtoon.parametric_rim_fresnel_power_factor = 5.8
            mtoon.parametric_rim_lift_factor = 0.06
            mtoon.parametric_rim_color_factor = rim_color

            if "SKIN" in nm or "FACE" in nm:
                mtoon.shade_color_factor = skin_shade_warm
                mtoon.shading_toony_factor = 0.82
                mtoon.outline_width_factor = 0.00065
                if hasattr(mtoon, "outline_color_factor"):
                    mtoon.outline_color_factor = (0.28, 0.14, 0.14)
            elif "HAIR" in nm:
                if hair_tint is not None:
                    pbr.base_color_factor = (*hair_tint, 1.0)
                mtoon.shade_color_factor = (0.34, 0.40, 0.68)
                mtoon.shading_toony_factor = 0.90
                mtoon.parametric_rim_lift_factor = 0.10
                mtoon.outline_width_factor = 0.00055
                if hasattr(mtoon, "outline_color_factor"):
                    mtoon.outline_color_factor = (0.14, 0.16, 0.28)
            elif "EYE" in nm:
                mtoon.shade_color_factor = (0.65, 0.72, 0.90)
                mtoon.outline_width_factor = 0.0
            else:
                if "TOP" in nm and top_tint is not None:
                    pbr.base_color_factor = (*top_tint, 1.0)
                elif "BOTTOM" in nm and bottom_tint is not None:
                    pbr.base_color_factor = (*bottom_tint, 1.0)
                mtoon.shade_color_factor = shade_cool_indigo
                mtoon.outline_width_factor = 0.00085
                if hasattr(mtoon, "outline_color_factor"):
                    mtoon.outline_color_factor = (0.14, 0.18, 0.30)
            tuned += 1
        except Exception:
            pass
    return arm, meshes, tuned


def make_popreq_bg_shader(
    name: str,
    shadow_col: tuple[float, float, float],
    mid_col: tuple[float, float, float],
    lit_col: tuple[float, float, float],
    *,
    softness: float = 0.04,
    noise_scale: float = 6.0,
    noise_amp: float = 0.08,
    rim_gold: float = 0.0,
    airlight: float = 0.0,
    airlight_col: tuple[float, float, float] = (0.58, 0.72, 0.88),
) -> Any:
    """Create a Japanese theatrical anime background painting shader (`ShaderToRGB` + Airlight)."""
    mat = bpy.data.materials.new(name)
    mat.use_fake_user = True
    nt = _compat.ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")

    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    s2rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    nt.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])
    nt.links.new(s2rgb.outputs["Color"], bw.inputs["Color"])

    luma_out = bw.outputs["Val"]
    if noise_amp > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        ns = nt.nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = noise_scale
        ns.inputs["Detail"].default_value = 5.0
        ns.inputs["Roughness"].default_value = 0.65
        nt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
        sub = nt.nodes.new("ShaderNodeMath")
        sub.operation = "SUBTRACT"
        sub.inputs[1].default_value = 0.5
        nt.links.new(ns.outputs["Fac"], sub.inputs[0])
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = noise_amp
        nt.links.new(sub.outputs["Value"], mul.inputs[0])
        add = nt.nodes.new("ShaderNodeMath")
        add.operation = "ADD"
        add.use_clamp = True
        nt.links.new(luma_out, add.inputs[0])
        nt.links.new(mul.outputs["Value"], add.inputs[1])
        luma_out = add.outputs["Value"]

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "LINEAR" if softness > 0.0 else "CONSTANT"
    e0 = ramp.color_ramp.elements[0]
    e0.position = max(0.0, 0.22 - softness)
    e0.color = (*shadow_col, 1.0)
    e1 = ramp.color_ramp.elements[1]
    e1.position = min(1.0, 0.22 + softness)
    e1.color = (*mid_col, 1.0)
    e2 = ramp.color_ramp.elements.new(0.58)
    e2.color = (*lit_col, 1.0)
    nt.links.new(luma_out, ramp.inputs["Fac"])
    col_out = ramp.outputs["Color"]

    if rim_gold > 0.0:
        lw = nt.nodes.new("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.22
        rr = nt.nodes.new("ShaderNodeValToRGB")
        rr.color_ramp.interpolation = "EASE"
        rr.color_ramp.elements[0].position = 0.68
        rr.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        rr.color_ramp.elements[1].position = 0.88
        rr.color_ramp.elements[1].color = (rim_gold, rim_gold, rim_gold, 1.0)
        nt.links.new(lw.outputs["Facing"], rr.inputs["Fac"])
        col_out = _compat.shader_mix_rgba(nt, "ADD", rr.outputs["Color"], col_out, (1.0, 0.82, 0.42, 1.0))

    if airlight > 0.0:
        cam_d = nt.nodes.new("ShaderNodeCameraData")
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.clamp = True
        mr.inputs["From Min"].default_value = 22.0
        mr.inputs["From Max"].default_value = 165.0
        mr.inputs["To Min"].default_value = 0.0
        mr.inputs["To Max"].default_value = airlight
        nt.links.new(cam_d.outputs["View Z Depth"], mr.inputs["Value"])
        col_out = _compat.shader_mix_rgba(nt, "MIX", mr.outputs["Result"], col_out, (*airlight_col, 1.0))

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0
    nt.links.new(col_out, emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def setup_popreq_sky_world(scene: Any, time_of_day: str = "afternoon") -> None:
    """Configure decoupled Camera-Ray painted anime sky + low cool sky diffuse ambient bounce."""
    world = bpy.data.worlds.new(f"O3D_Popreq_Sky_{time_of_day}")
    scene.world = world
    nt = _compat.ensure_material_node_tree(world)
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix_sh = nt.nodes.new("ShaderNodeMixShader")

    tod = (time_of_day or "afternoon").strip().lower()
    palettes = {
        "dawn": ((0.96, 0.74, 0.56), (0.38, 0.56, 0.78), (0.14, 0.26, 0.48), (0.24, 0.32, 0.52), 0.14),
        "afternoon": ((0.98, 0.80, 0.54), (0.28, 0.58, 0.80), (0.09, 0.27, 0.56), (0.24, 0.34, 0.56), 0.14),
        "mist": ((0.86, 0.88, 0.90), (0.72, 0.77, 0.84), (0.58, 0.65, 0.74), (0.45, 0.50, 0.60), 0.26),
        "night": ((0.18, 0.22, 0.38), (0.08, 0.12, 0.26), (0.03, 0.05, 0.14), (0.08, 0.12, 0.24), 0.08),
    }
    hor_col, mid_col, zen_col, amb_col, amb_str = palettes.get(tod, palettes["afternoon"])

    bg_amb = nt.nodes.new("ShaderNodeBackground")
    bg_amb.inputs["Color"].default_value = (*amb_col, 1.0)
    bg_amb.inputs["Strength"].default_value = amb_str

    bg_cam = nt.nodes.new("ShaderNodeBackground")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Window"], sep.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "B_SPLINE"
    ramp.color_ramp.elements[0].position = 0.24
    ramp.color_ramp.elements[0].color = (*hor_col, 1.0)
    ramp.color_ramp.elements[1].position = 0.48
    ramp.color_ramp.elements[1].color = (*mid_col, 1.0)
    e2 = ramp.color_ramp.elements.new(0.84)
    e2.color = (*zen_col, 1.0)
    nt.links.new(sep.outputs["Y"], ramp.inputs["Fac"])

    nt.links.new(ramp.outputs["Color"], bg_cam.inputs["Color"])
    bg_cam.inputs["Strength"].default_value = 1.0

    nt.links.new(lp.outputs["Is Camera Ray"], mix_sh.inputs["Fac"])
    nt.links.new(bg_amb.outputs["Background"], mix_sh.inputs[1])
    nt.links.new(bg_cam.outputs["Background"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])


def setup_popreq_compositor(
    scene: Any,
    *,
    halation_threshold: float = 0.92,
    halation_strength: float = 0.30,
    dispersion: float = 0.0022,
) -> None:
    """Configure Standard color transform + Popreq/Hurray! Halation bloom & lens dispersion."""
    scene.view_settings.view_transform = "Standard"
    try:
        scene.view_settings.look = "None"
    except Exception:
        pass
    scene.view_settings.exposure = 0.0

    nt, rl, out = _compat.setup_compositor(scene, "O3D_Popreq_AnimeComp")
    rl.scene = scene
    rl.layer = scene.view_layers[0].name

    glare = _compat.setup_glare_node(
        nt, glare_type="Fog Glow", threshold=float(halation_threshold), strength=float(halation_strength)
    )
    glare.location = (40, 0)

    lens = nt.nodes.new("CompositorNodeLensdist")
    lens.location = (220, 0)
    if "Dispersion" in lens.inputs:
        lens.inputs["Dispersion"].default_value = float(dispersion)
    if "Distortion" in lens.inputs:
        lens.inputs["Distortion"].default_value = 0.0

    nt.links.new(rl.outputs["Image"], glare.inputs["Image"])
    nt.links.new(glare.outputs["Image"], lens.inputs["Image"])
    nt.links.new(lens.outputs["Image"], out.inputs["Image"])


def main() -> None:
    """Standalone bridge entrypoint for `o3d npr render --preset popreq_vrm_anime`."""
    t0 = time.perf_counter()
    job = _compat.load_job_from_argv()
    params = dict(job.get("params") or {})
    output_dir = Path(job["output_dir"]).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    scene_out = Path(params.get("scene_out") or (output_dir / "d5_popreq_anime.blend")).resolve()

    bpy.ops.wm.read_factory_settings(use_empty=True)
    home = resolve_o3d_home()
    vrm_ok = enable_vrm_addon(home)

    scene = bpy.context.scene
    _compat.set_eevee_engine(scene)
    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 64

    fps = int(params.get("fps", 24))
    frame_end = max(1, int(round(float(params.get("duration_s", 4.0)) * fps)))
    scene.render.fps = fps
    scene.render.resolution_x = 1920 if params.get("tier", "pro") != "lite" else 1280
    scene.render.resolution_y = 1080 if params.get("tier", "pro") != "lite" else 720
    scene.frame_start = 1
    scene.frame_end = frame_end

    setup_popreq_sky_world(scene, str(params.get("time_of_day", "afternoon")))
    setup_popreq_compositor(scene)

    # Meadow stage ground
    m_ground = make_popreq_bg_shader("Popreq_StageGround", (0.14, 0.28, 0.38), (0.48, 0.56, 0.20), (0.76, 0.72, 0.26))
    gm = bpy.data.meshes.new("StageGround_M")
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=16, y_segments=16, size=24.0)
    bm.to_mesh(gm)
    bm.free()
    go = bpy.data.objects.new("Popreq_Ground", gm)
    go.data.materials.append(m_ground)
    go["o3d_ground"] = True
    scene.collection.objects.link(go)

    # Optional VRM import if present in O3D_HOME
    vrm_cand = Path(params["vrm_path"]) if params.get("vrm_path") else (home / "hub-cache" / "vrm_cc0" / "HairSample_Male.vrm")
    tuned_mats = 0
    if vrm_ok and vrm_cand.is_file():
        arm, _, tuned_mats = import_and_tune_vrm_character(
            vrm_cand,
            role_tag="Hero",
            top_tint=tuple(params["top_tint"]) if params.get("top_tint") else (0.24, 0.32, 0.46),
            bottom_tint=tuple(params["bottom_tint"]) if params.get("bottom_tint") else (0.34, 0.31, 0.24),
        )
        if arm is not None:
            ground_snap_armature(arm, 0.0, 0.0)

    sun_d = bpy.data.lights.new("Popreq_SunKey", type="SUN")
    sun_d.energy = 2.65
    sun_d.color = (1.0, 0.93, 0.80)
    sun_o = bpy.data.objects.new("Popreq_SunKey", sun_d)
    sun_o.rotation_euler = (math.radians(48.0), math.radians(18.0), math.radians(-38.0))
    scene.collection.objects.link(sun_o)

    cd = bpy.data.cameras.new("Popreq_Cam50")
    cd.lens = 50.0
    cam = bpy.data.objects.new("Main_Camera", cd)
    cam.location = (0.0, -3.2, 1.25)
    cam.rotation_euler = (math.radians(86.0), 0.0, 0.0)
    scene.collection.objects.link(cam)
    scene.camera = cam

    preview_png = output_dir / "preview_frame_0001.png"
    scene.frame_set(1)
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(preview_png)
    bpy.ops.render.render(write_still=True)

    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_out), compress=True)

    _compat.write_result_atomic(
        output_dir,
        {
            "ok": True,
            "op": "npr_popreq_anime",
            "blender_version": list(_compat.BLENDER_VERSION),
            "artifacts": {
                "scene_blend": str(scene_out),
                "preview_png": str(preview_png),
            },
            "metrics": {
                "vrm_addon_enabled": vrm_ok,
                "tuned_mtoon_materials": tuned_mats,
                "elapsed_s": round(time.perf_counter() - t0, 2),
            },
            "errors": [],
        },
    )


if __name__ == "__main__":
    main()
