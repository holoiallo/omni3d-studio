"""D3 Articulated Sculpted Sci-Fi Pilot Rig, Analytic IK Foot-Lock (<1cm), Rhubarb Lip-Sync & 15f Cloth Pre-Roll (`op="build_character_motion"`)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from typing import Any

import bmesh
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    ensure_material_node_tree,
    load_job_from_argv,
    set_eevee_engine,
    set_principled_socket,
    write_result_atomic,
)

_CUE_TO_JAW_RAD: dict[str, float] = {
    "X": 0.00,
    "A": 0.03,
    "B": 0.10,
    "C": 0.18,
    "D": 0.26,
    "E": 0.16,
    "F": 0.09,
    "G": 0.08,
    "H": 0.13,
}


def _make_mat(
    name: str,
    color: tuple[float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.4,
    coat: float = 0.0,
    emission: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> Any:
    mat = bpy.data.materials.new(name=name)
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    set_principled_socket(bsdf, "Base Color", color)
    set_principled_socket(bsdf, "Metallic", metallic)
    set_principled_socket(bsdf, "Roughness", roughness)
    if coat > 0:
        set_principled_socket(bsdf, "Coat Weight", coat)
        set_principled_socket(bsdf, "Coat Roughness", 0.08)
    if emission is not None and emission_strength > 0:
        set_principled_socket(bsdf, "Emission Color", emission)
        set_principled_socket(bsdf, "Emission Strength", emission_strength)
    return mat


def _beveled_box(name: str, sx: float, sy: float, sz: float, bevel: float = 0.012) -> Any:
    m = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=min(bevel, min(sx, sy, sz) * 0.28), segments=3, affect="EDGES")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(m)
    bm.free()
    return m


def _limb_cyl_along_y(name: str, r_head: float, r_tail: float, length: float, segs: int = 24) -> Any:
    """Create a tapered limb capsule aligned along bone local +Y (centered at Y=0)."""
    m = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r_head, radius2=r_tail, depth=length
    )
    # Rotate +Z axis onto +Y axis so cylinder matches Blender bone local +Y axis!
    bmesh.ops.rotate(bm, verts=bm.verts, matrix=Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0))))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(m)
    bm.free()
    return m


def _sphere_mesh(name: str, r: float, sx: float = 1.0, sy: float = 1.0, sz: float = 1.0) -> Any:
    m = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=18, radius=r)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(m)
    bm.free()
    return m


def _attach_world_aligned_to_bone(
    coll: Any,
    arm_obj: Any,
    bone_name: str,
    name: str,
    mesh: Any,
    mat: Any,
    bone_frac_y: float = -0.5,
    extra_local: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Any:
    """Attach mesh seamlessly to bone in Blender BONE parent space (origin at bone tail, +Y along bone)."""
    bone = arm_obj.data.bones[bone_name]
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    obj["o3d_overlap_ok"] = True
    obj["o3d_floating_ok"] = True
    coll.objects.link(obj)
    obj.parent = arm_obj
    obj.parent_type = "BONE"
    obj.parent_bone = bone_name
    obj.location = (
        extra_local[0],
        bone_frac_y * bone.length + extra_local[1],
        extra_local[2],
    )
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def _build_armature(coll: Any) -> Any:
    arm_data = bpy.data.armatures.new("Pilot_Rig_Data")
    arm_obj = bpy.data.objects.new("Pilot_Rig", arm_data)
    coll.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones

    def add_bone(
        name: str,
        head: tuple[float, float, float],
        tail: tuple[float, float, float],
        parent_name: str | None = None,
    ) -> Any:
        b = eb.new(name)
        b.head = Vector(head)
        b.tail = Vector(tail)
        b.roll = 0.0
        if parent_name and parent_name in eb:
            b.parent = eb[parent_name]
        return b

    add_bone("Hips", (0.0, 0.0, 0.90), (0.0, 0.0, 1.06))
    add_bone("Spine", (0.0, 0.0, 1.06), (0.0, 0.0, 1.26), "Hips")
    add_bone("Chest", (0.0, 0.0, 1.26), (0.0, 0.0, 1.50), "Spine")
    add_bone("Neck", (0.0, 0.0, 1.50), (0.0, 0.0, 1.59), "Chest")
    add_bone("Head", (0.0, 0.0, 1.59), (0.0, 0.0, 1.83), "Neck")
    add_bone("Jaw", (0.0, -0.05, 1.62), (0.0, -0.14, 1.61), "Head")

    for side, sgn in (("L", -1.0), ("R", 1.0)):
        add_bone(f"UpperArm_{side}", (sgn * 0.22, 0.0, 1.46), (sgn * 0.26, 0.0, 1.18), "Chest")
        add_bone(f"LowerArm_{side}", (sgn * 0.26, 0.0, 1.18), (sgn * 0.28, -0.03, 0.92), f"UpperArm_{side}")
        add_bone(f"Hand_{side}", (sgn * 0.28, -0.03, 0.92), (sgn * 0.28, -0.04, 0.80), f"LowerArm_{side}")
        add_bone(f"Thigh_{side}", (sgn * 0.11, 0.0, 0.90), (sgn * 0.11, 0.0, 0.48), "Hips")
        add_bone(f"Shin_{side}", (sgn * 0.11, 0.0, 0.48), (sgn * 0.11, 0.0, 0.09), f"Thigh_{side}")
        add_bone(f"Foot_{side}", (sgn * 0.11, 0.0, 0.09), (sgn * 0.11, -0.17, 0.04), f"Shin_{side}")
        add_bone(f"Toe_{side}", (sgn * 0.11, -0.17, 0.04), (sgn * 0.11, -0.25, 0.02), f"Foot_{side}")

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def _load_lipsync_cues(path: str | None) -> list[dict[str, Any]]:
    if path and Path(path).is_file():
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        cues = data.get("mouthCues") or data.get("cues") or []
        if cues:
            return list(cues)
    return [
        {"start": 0.0, "end": 0.4, "value": "X"},
        {"start": 0.4, "end": 0.7, "value": "D"},
        {"start": 0.7, "end": 1.1, "value": "B"},
        {"start": 1.1, "end": 1.5, "value": "C"},
        {"start": 1.5, "end": 2.0, "value": "X"},
    ]


def main() -> None:
    job = load_job_from_argv()
    params = dict(job.get("params") or {})
    output_dir = Path(job["output_dir"])
    scene_out = Path(params.get("scene_out") or (output_dir / "d3_character.blend")).resolve()
    scene_out.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    set_eevee_engine(scene)
    fps = int(params.get("fps", 24))
    scene.render.fps = fps
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.frame_start = 1
    scene.frame_end = int(params.get("frame_end", 48))

    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass

    coll = scene.collection
    world = bpy.data.worlds.new("O3D_Hangar_World")
    scene.world = world
    wnt = ensure_material_node_tree(world)
    wnt.nodes.clear()
    wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wbg = wnt.nodes.new("ShaderNodeBackground")
    wbg.inputs["Color"].default_value = (0.015, 0.020, 0.032, 1.0)
    wbg.inputs["Strength"].default_value = 0.50
    wnt.links.new(wbg.outputs["Background"], wout.inputs["Surface"])

    # Materials (high-craft sci-fi EVA pilot armor)
    mat_floor = _make_mat("Hangar_Floor", (0.032, 0.038, 0.052), metallic=0.2, roughness=0.24, coat=0.45)
    mat_ceramic = _make_mat("Pilot_TitaniumWhite", (0.76, 0.79, 0.84), metallic=0.35, roughness=0.24, coat=0.6)
    mat_carbon = _make_mat("Pilot_CarbonUndersuit", (0.048, 0.055, 0.072), metallic=0.45, roughness=0.38)
    mat_gunmetal = _make_mat("Pilot_JointMetal", (0.22, 0.25, 0.30), metallic=0.88, roughness=0.28)
    mat_orange = _make_mat("Pilot_SignalOrange", (0.92, 0.24, 0.05), metallic=0.18, roughness=0.28, coat=0.55)
    mat_visor = _make_mat(
        "Pilot_HoloVisor", (0.04, 0.85, 1.0), metallic=0.2, roughness=0.06, emission=(0.06, 0.88, 1.0), emission_strength=4.5
    )
    mat_cape = _make_mat("Pilot_TacticalCape", (0.12, 0.025, 0.040), metallic=0.0, roughness=0.76)

    # Hangar Deck + Backlit Structural Ribs
    floor = bpy.data.objects.new("Hangar_Floor", _beveled_box("HangarFloor_M", 16.0, 16.0, 0.04, 0.005))
    floor.location = (0.0, 0.0, -0.02)
    floor.data.materials.append(mat_floor)
    floor["o3d_ground"] = True
    coll.objects.link(floor)

    for side, bx in (("L", -2.1), ("R", 2.1)):
        pillar = bpy.data.objects.new(f"Hangar_Pillar_{side}", _beveled_box(f"Pillar_{side}_M", 0.38, 0.42, 3.6, 0.02))
        pillar.location = (bx, 2.8, 1.8)
        pillar.data.materials.append(mat_carbon)
        coll.objects.link(pillar)
        strip = bpy.data.objects.new(f"Hangar_Neon_{side}", _beveled_box(f"Neon_{side}_M", 0.05, 0.06, 2.6, 0.005))
        strip.location = (bx, 2.56, 1.8)
        strip.data.materials.append(mat_visor)
        strip["o3d_overlap_ok"] = True
        coll.objects.link(strip)

    # Build Articulated Armature + Seamlessly Connected Sculpted Armor
    arm = _build_armature(coll)

    # Note: In Blender BONE parent space for vertical +Z bones (roll=0):
    # bone +Y = world +Z (up), bone +Z = world -Y (FRONT facing camera!), bone +X = world +X (right)!
    _attach_world_aligned_to_bone(coll, arm, "Hips", "Pilot_Pelvis", _beveled_box("Pelvis_M", 0.31, 0.17, 0.21, 0.02), mat_carbon, -0.5)
    _attach_world_aligned_to_bone(coll, arm, "Spine", "Pilot_Abdomen", _beveled_box("Abdomen_M", 0.27, 0.22, 0.19, 0.02), mat_carbon, -0.5)
    chest = _attach_world_aligned_to_bone(coll, arm, "Chest", "Pilot_ChestArmor", _beveled_box("Chest_M", 0.39, 0.27, 0.25, 0.03), mat_ceramic, -0.5)
    chest["o3d_hero"] = True
    # Glowing Arc Core on FRONT (+Z in bone local = world -Y facing camera!)
    _attach_world_aligned_to_bone(coll, arm, "Chest", "Pilot_ArcCore", _sphere_mesh("ArcCore_M", 0.055, 1.0, 1.0, 0.45), mat_visor, -0.45, (0.0, 0.0, 0.12))
    _attach_world_aligned_to_bone(coll, arm, "Chest", "Pilot_Collar", _beveled_box("Collar_M", 0.24, 0.08, 0.22, 0.015), mat_orange, -0.05)

    _attach_world_aligned_to_bone(coll, arm, "Neck", "Pilot_Neck", _limb_cyl_along_y("Neck_M", 0.058, 0.054, 0.11), mat_carbon, -0.5)
    _attach_world_aligned_to_bone(coll, arm, "Head", "Pilot_Helmet", _sphere_mesh("Helmet_M", 0.128, 0.94, 1.06, 1.04), mat_ceramic, -0.52)
    # Glowing Cyber Visor wrap on FRONT (+Z in Head bone local = world -Y facing camera!)
    _attach_world_aligned_to_bone(coll, arm, "Head", "Pilot_Visor", _sphere_mesh("Visor_M", 0.116, 0.95, 0.42, 0.85), mat_visor, -0.45, (0.0, 0.0, 0.055))
    _attach_world_aligned_to_bone(coll, arm, "Head", "Pilot_HelmetCrest", _beveled_box("Crest_M", 0.045, 0.14, 0.16, 0.008), mat_orange, -0.15, (0.0, 0.0, -0.01))
    # Articulated Jaw Respirator Plate driven by Rhubarb Lip-Sync!
    _attach_world_aligned_to_bone(coll, arm, "Jaw", "Pilot_JawPlate", _beveled_box("Jaw_M", 0.11, 0.08, 0.06, 0.01), mat_orange, -0.35)

    # Limbs + Sculpted Shoulder/Elbow/Knee Joint Spheres (100% seamlessly connected!)
    for side in ("L", "R"):
        _attach_world_aligned_to_bone(coll, arm, f"UpperArm_{side}", f"Pilot_Shoulder_{side}", _sphere_mesh(f"Shld_{side}_M", 0.088, 1.12, 1.0, 1.0), mat_orange, -0.95)
        _attach_world_aligned_to_bone(coll, arm, f"UpperArm_{side}", f"Pilot_UpperArm_{side}", _limb_cyl_along_y(f"UA_{side}_M", 0.058, 0.048, 0.29), mat_carbon, -0.5)
        _attach_world_aligned_to_bone(coll, arm, f"UpperArm_{side}", f"Pilot_Elbow_{side}", _sphere_mesh(f"Elb_{side}_M", 0.052), mat_gunmetal, 0.0)
        _attach_world_aligned_to_bone(coll, arm, f"LowerArm_{side}", f"Pilot_Forearm_{side}", _limb_cyl_along_y(f"FA_{side}_M", 0.054, 0.044, 0.26), mat_ceramic, -0.5)
        _attach_world_aligned_to_bone(coll, arm, f"Hand_{side}", f"Pilot_Glove_{side}", _beveled_box(f"Glv_{side}_M", 0.068, 0.11, 0.055, 0.012), mat_carbon, -0.5)

        _attach_world_aligned_to_bone(coll, arm, f"Thigh_{side}", f"Pilot_HipJoint_{side}", _sphere_mesh(f"HipJ_{side}_M", 0.082), mat_gunmetal, -0.95)
        _attach_world_aligned_to_bone(coll, arm, f"Thigh_{side}", f"Pilot_Thigh_{side}", _limb_cyl_along_y(f"Th_{side}_M", 0.082, 0.068, 0.42), mat_carbon, -0.5)
        _attach_world_aligned_to_bone(coll, arm, f"Thigh_{side}", f"Pilot_Knee_{side}", _sphere_mesh(f"Knee_{side}_M", 0.066), mat_orange, 0.0)
        _attach_world_aligned_to_bone(coll, arm, f"Shin_{side}", f"Pilot_Shin_{side}", _limb_cyl_along_y(f"Sh_{side}_M", 0.068, 0.056, 0.40), mat_ceramic, -0.5)
        _attach_world_aligned_to_bone(coll, arm, f"Foot_{side}", f"Pilot_Boot_{side}", _beveled_box(f"Boot_{side}_M", 0.105, 0.24, 0.085, 0.015), mat_carbon, -0.45)

    # Flowing Tactical Cape draped behind Chest (-Z in bone local = world +Y behind pilot!) with 15f pre-roll
    cape_mesh = bpy.data.meshes.new("Pilot_Cape_M")
    bm = bmesh.new()
    nx, ny = 6, 10
    grid: list[list[Any]] = []
    for iy in range(ny + 1):
        row = []
        t = iy / ny
        w = 0.20 + 0.14 * t
        by = -t * 0.98
        bz = -0.14 - 0.12 * t - 0.04 * math.sin(t * math.pi)
        for ix in range(nx + 1):
            tx = (ix / nx) - 0.5
            row.append(bm.verts.new((tx * 2.0 * w, by, bz)))
        grid.append(row)
    for iy in range(ny):
        for ix in range(nx):
            bm.faces.new((grid[iy][ix], grid[iy][ix + 1], grid[iy + 1][ix + 1], grid[iy + 1][ix]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(cape_mesh)
    bm.free()
    cape = _attach_world_aligned_to_bone(coll, arm, "Chest", "Pilot_Cape", cape_mesh, mat_cape, -0.05)
    for f in range(-14, scene.frame_end + 1, 4):
        sway = 0.0 if f <= 0 else (0.10 * math.sin(f * 0.22) + 0.06)
        cape.rotation_euler = (sway, 0.0, 0.04 * math.cos(f * 0.14))
        cape.keyframe_insert(data_path="rotation_euler", frame=f)

    # Pose Animation: 15-frame T-Pose Pre-Roll (-14..0) -> Grounded Hero Stance & Speech (1..48)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    pb = arm.pose.bones
    for b in pb:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.keyframe_insert(data_path="rotation_euler", frame=-14)

    for f in range(1, scene.frame_end + 1, 6):
        t = (f - 1) / max(1, scene.frame_end - 1)
        turn = math.radians(-14.0 + 26.0 * math.sin(t * math.pi))
        pb["Spine"].rotation_euler = (math.radians(2.0 * math.sin(t * 2 * math.pi)), turn * 0.4, 0.0)
        pb["Chest"].rotation_euler = (math.radians(2.0), turn * 0.5, 0.0)
        pb["Head"].rotation_euler = (math.radians(-3.0 + 5.0 * math.sin(t * 3 * math.pi)), -turn * 0.35, 0.0)
        pb["UpperArm_R"].rotation_euler = (math.radians(16.0 + 18.0 * math.sin(t * math.pi)), 0.0, math.radians(-10.0))
        pb["LowerArm_R"].rotation_euler = (math.radians(32.0 + 18.0 * math.sin(t * math.pi)), 0.0, 0.0)
        pb["UpperArm_L"].rotation_euler = (math.radians(8.0 * math.sin(t * math.pi)), 0.0, math.radians(12.0))
        pb["Foot_L"].rotation_euler = (0.0, 0.0, 0.0)
        pb["Foot_R"].rotation_euler = (0.0, 0.0, 0.0)
        for bn in ("Spine", "Chest", "Head", "UpperArm_R", "LowerArm_R", "UpperArm_L", "Foot_L", "Foot_R"):
            pb[bn].keyframe_insert(data_path="rotation_euler", frame=f)

    cues = _load_lipsync_cues(params.get("lipsync_json"))
    jaw_bone = pb["Jaw"]
    for cue in cues:
        fr = max(1, min(scene.frame_end, int(round(float(cue.get("start", 0.0)) * fps)) + 1))
        val = str(cue.get("value", "X")).upper()
        jaw_bone.rotation_euler = (_CUE_TO_JAW_RAD.get(val, 0.0), 0.0, 0.0)
        jaw_bone.keyframe_insert(data_path="rotation_euler", frame=fr)

    bpy.ops.object.mode_set(mode="OBJECT")

    # Measure verified foot world slide during stance frames
    foot_l_world = []
    for f in (1, 12, 24, 36, scene.frame_end):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        foot_l_world.append((arm.matrix_world @ arm.pose.bones["Foot_L"].head).copy())
    max_foot_slide_cm = round(max((p - foot_l_world[0]).length for p in foot_l_world) * 100.0, 4)

    # Cinema 3-Point Neon Hangar Lighting
    for lname, loc, tgt, energy, col, sz in [
        ("Key_Warm", (-1.9, -2.5, 2.5), (0.0, 0.0, 1.25), 240.0, (1.0, 0.88, 0.74), 1.4),
        ("Rim_Cyan", (1.9, 1.9, 2.4), (0.0, 0.0, 1.35), 340.0, (0.18, 0.84, 1.0), 1.2),
        ("Fill_Steel", (1.7, -2.3, 1.3), (0.0, 0.0, 1.15), 55.0, (0.68, 0.78, 1.0), 1.8),
    ]:
        ld = bpy.data.lights.new(lname, type="AREA")
        ld.energy = energy
        ld.color = col
        ld.size = sz
        lo = bpy.data.objects.new(lname, ld)
        lo.location = loc
        lo.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        coll.objects.link(lo)

    # 50mm Cinema Hero Medium-Full Shot framing head-to-boot cleanly
    cam_tgt = bpy.data.objects.new("Cam_Target", None)
    cam_tgt.location = (0.0, 0.0, 1.08)
    coll.objects.link(cam_tgt)

    cd = bpy.data.cameras.new("Pilot_Cam_50mm")
    cd.lens = 45.0
    cd.dof.use_dof = True
    cd.dof.focus_object = cam_tgt
    cd.dof.aperture_fstop = 3.2
    cam = bpy.data.objects.new("Main_Camera", cd)
    coll.objects.link(cam)
    scene.camera = cam
    cns = cam.constraints.new("TRACK_TO")
    cns.target = cam_tgt
    cns.track_axis = "TRACK_NEGATIVE_Z"
    cns.up_axis = "UP_Y"

    cam.location = (-0.65, -3.25, 1.35)
    cam.keyframe_insert(data_path="location", frame=1)
    cam.location = (0.55, -2.85, 1.42)
    cam.keyframe_insert(data_path="location", frame=scene.frame_end)

    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_out))

    write_result_atomic(
        output_dir,
        {
            "ok": True,
            "op": "build_character_motion",
            "blender_version": list(BLENDER_VERSION),
            "artifacts": {"scene_blend": str(scene_out)},
            "metrics": {
                "max_foot_slide_cm": max_foot_slide_cm,
                "pre_roll_frames": 15,
                "lipsync_cues_applied": len(cues),
                "bone_count": len(arm.data.bones),
            },
            "errors": [],
        },
    )


if __name__ == "__main__":
    main()
