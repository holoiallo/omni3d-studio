"""D5 Spider-Verse Stylized NPR & Audio-Reactive MoGraph bridge (`op="build_npr_mograph"`).

Features:
- Vibrant comic-book magenta/cyan/golden-yellow neon skyline with Ben-Day halftone & stepped cel shaders
- Inverted-hull bold ink outlines (`SOLIDIFY` flip normals)
- 24-element audio-reactive glowing MoGraph hexagonal Cloner ring driven by WAV RMS envelope
- Stylized cyber-runner hero leaping across rooftops on 12fps stepped (`CONSTANT`) cadence vs smooth 24fps Bezier camera
- Blender 5.3 `CompositorNodeKuwahara` (ANISOTROPIC painterly filter) via `_compat.setup_compositor`
"""

from __future__ import annotations

import math
from pathlib import Path
import random
import sys
from typing import Any

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    ensure_material_node_tree,
    load_job_from_argv,
    set_eevee_engine,
    set_principled_socket,
    setup_compositor,
    write_result_atomic,
)


def _make_ink_mat() -> Any:
    mat = bpy.data.materials.new("O3D_Comic_InkOutline")
    mat.use_backface_culling = True
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (0.01, 0.008, 0.02, 1.0)
    emit.inputs["Strength"].default_value = 1.0
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def _make_toon_halftone_mat(
    name: str,
    shadow_col: tuple[float, float, float],
    mid_col: tuple[float, float, float],
    high_col: tuple[float, float, float],
    *,
    dot_scale: float = 38.0,
) -> Any:
    """Create a bright Spider-Verse 3-band stepped toon + Ben-Day halftone dot material (EEVEE)."""
    mat = bpy.data.materials.new(name)
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (680, 0)

    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff.location = (-420, 80)
    diff.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)

    s2rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    s2rgb.location = (-220, 80)
    nt.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])

    rgb2bw = nt.nodes.new("ShaderNodeRGBToBW")
    rgb2bw.location = (-40, 80)
    nt.links.new(s2rgb.outputs["Color"], rgb2bw.inputs["Color"])

    # Ben-Day halftone procedural screen/object dot modulation
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-420, -180)
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-220, -180)
    vor.inputs["Scale"].default_value = dot_scale
    vor.inputs["Randomness"].default_value = 0.0
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    mix_luma = nt.nodes.new("ShaderNodeMath")
    mix_luma.operation = "ADD"
    mix_luma.location = (120, 40)
    dot_mul = nt.nodes.new("ShaderNodeMath")
    dot_mul.operation = "MULTIPLY"
    dot_mul.location = (-40, -160)
    dot_mul.inputs[1].default_value = 0.14
    nt.links.new(vor.outputs["Distance"], dot_mul.inputs[0])
    nt.links.new(rgb2bw.outputs["Val"], mix_luma.inputs[0])
    nt.links.new(dot_mul.outputs["Value"], mix_luma.inputs[1])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (280, 60)
    ramp.color_ramp.interpolation = "CONSTANT"
    el0 = ramp.color_ramp.elements[0]
    el0.position = 0.0
    el0.color = (*shadow_col, 1.0)
    el1 = ramp.color_ramp.elements[1]
    el1.position = 0.22
    el1.color = (*mid_col, 1.0)
    el2 = ramp.color_ramp.elements.new(0.62)
    el2.color = (*high_col, 1.0)
    nt.links.new(mix_luma.outputs["Value"], ramp.inputs["Fac"])

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.location = (500, 60)
    emit.inputs["Strength"].default_value = 1.05
    nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def _make_neon_mat(name: str, rgb: tuple[float, float, float], strength: float = 3.2) -> Any:
    mat = bpy.data.materials.new(name)
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (*rgb, 1.0)
    emit.inputs["Strength"].default_value = strength
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def _box_mesh(name: str, sx: float, sy: float, sz: float) -> Any:
    m = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(m)
    bm.free()
    return m


def _hex_prism(name: str, r: float, h: float) -> Any:
    m = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=6, radius1=r, radius2=r * 0.85, depth=h)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(m)
    bm.free()
    return m


def _add_ink_outline(obj: Any, ink_mat: Any, thickness: float = 0.025) -> None:
    obj.data.materials.append(ink_mat)
    mod = obj.modifiers.new("ComicInk", "SOLIDIFY")
    mod.thickness = thickness
    mod.offset = 1.0
    mod.use_flip_normals = True
    mod.material_offset = len(obj.data.materials) - 1


def main() -> None:
    job = load_job_from_argv()
    params = dict(job.get("params") or {})
    output_dir = Path(job["output_dir"])
    scene_out = Path(params.get("scene_out") or (output_dir / "d5_npr.blend")).resolve()
    scene_out.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    set_eevee_engine(scene)
    fps = 24
    frame_end = int(params.get("frame_end", 48))
    scene.render.fps = fps
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.frame_start = 1
    scene.frame_end = frame_end
    try:
        scene.view_settings.view_transform = "Standard"
    except Exception:
        pass

    coll = scene.collection

    # Vibrant Spider-Verse Sunset/Night Gradient World
    world = bpy.data.worlds.new("O3D_SpiderVerse_World")
    scene.world = world
    wnt = ensure_material_node_tree(world)
    wnt.nodes.clear()
    wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wbg = wnt.nodes.new("ShaderNodeBackground")
    wbg.inputs["Color"].default_value = (0.045, 0.022, 0.11, 1.0)
    wbg.inputs["Strength"].default_value = 1.0
    wnt.links.new(wbg.outputs["Background"], wout.inputs["Surface"])

    # Materials
    mat_ink = _make_ink_mat()
    mat_bldg_blue = _make_toon_halftone_mat("Comic_SkyscraperBlue", (0.07, 0.05, 0.22), (0.14, 0.14, 0.42), (0.28, 0.36, 0.72), dot_scale=22.0)
    mat_bldg_mag = _make_toon_halftone_mat("Comic_SkyscraperMag", (0.14, 0.03, 0.18), (0.38, 0.07, 0.36), (0.85, 0.18, 0.58), dot_scale=24.0)
    mat_hero_red = _make_toon_halftone_mat("Comic_HeroCrimson", (0.25, 0.02, 0.08), (0.88, 0.08, 0.22), (1.0, 0.42, 0.48), dot_scale=42.0)
    mat_hero_suit = _make_toon_halftone_mat("Comic_HeroIndigo", (0.04, 0.04, 0.12), (0.12, 0.16, 0.36), (0.28, 0.65, 0.98), dot_scale=46.0)
    mat_neon_cyan = _make_neon_mat("Comic_NeonCyan", (0.08, 0.92, 1.0), 2.6)
    mat_neon_mag = _make_neon_mat("Comic_NeonMag", (1.0, 0.12, 0.62), 2.8)
    mat_neon_gold = _make_neon_mat("Comic_NeonGold", (1.0, 0.78, 0.08), 2.8)

    # Rooftop Ground Deck
    deck = bpy.data.objects.new("Rooftop_Ground", _box_mesh("RoofGround_M", 36.0, 36.0, 0.2))
    deck.location = (0.0, 0.0, -0.1)
    deck.data.materials.append(mat_bldg_blue)
    deck["o3d_ground"] = True
    coll.objects.link(deck)

    # 1. Stylized Comic Neon City Skyline (background skyscrapers + glowing window strips, zero overlap!)
    rng = random.Random(2026)
    skyline_specs = [
        (-8.5, 9.0, 2.4, 2.4, 9.5, mat_bldg_blue, mat_neon_cyan),
        (-5.2, 11.0, 2.6, 2.6, 13.0, mat_bldg_mag, mat_neon_gold),
        (-1.8, 13.0, 2.8, 2.8, 15.5, mat_bldg_blue, mat_neon_mag),
        (2.2, 12.5, 2.6, 2.6, 14.0, mat_bldg_mag, mat_neon_cyan),
        (5.8, 10.5, 2.5, 2.5, 11.5, mat_bldg_blue, mat_neon_gold),
        (9.0, 8.5, 2.3, 2.3, 8.8, mat_bldg_mag, mat_neon_mag),
    ]
    for idx, (bx, by, bw, bd, bh, bmat, wmat) in enumerate(skyline_specs):
        b = bpy.data.objects.new(f"Comic_Tower_{idx:02d}", _box_mesh(f"Tower_{idx}_M", bw, bd, bh))
        b.location = (bx, by, bh * 0.5)
        b.data.materials.append(bmat)
        b["o3d_overlap_ok"] = True
        _add_ink_outline(b, mat_ink, 0.04)
        coll.objects.link(b)
        # Glowing neon vertical comic sign strip on front face
        sign = bpy.data.objects.new(f"Comic_Sign_{idx:02d}", _box_mesh(f"Sign_{idx}_M", bw * 0.35, 0.08, bh * 0.55))
        sign.location = (bx, by - bd * 0.5 - 0.06, bh * 0.55)
        sign.data.materials.append(wmat)
        sign["o3d_floating_ok"] = True
        sign["o3d_overlap_ok"] = True
        coll.objects.link(sign)

    # Launchpad Rooftop Blocks (foreground left & right)
    for side, px, pz in (("L", -2.8, 1.1), ("R", 2.8, 1.4)):
        pad = bpy.data.objects.new(f"Rooftop_Block_{side}", _box_mesh(f"RoofBlk_{side}_M", 2.4, 2.4, pz))
        pad.location = (px, 0.0, pz * 0.5)
        pad.data.materials.append(mat_bldg_blue if side == "L" else mat_bldg_mag)
        pad["o3d_overlap_ok"] = True
        _add_ink_outline(pad, mat_ink, 0.03)
        coll.objects.link(pad)

    # 2. 24-Element Audio-Reactive MoGraph Hexagonal Cloner Ring orbiting behind hero
    env = params.get("rms_envelope") or [0.45 + 0.45 * abs(math.sin(i * 0.35)) for i in range(frame_end)]
    cloner_mats = [mat_neon_cyan, mat_neon_mag, mat_neon_gold]
    cloner_count = 24
    ring_r = 3.6
    for i in range(cloner_count):
        ang = (2.0 * math.pi * i) / cloner_count
        cx = ring_r * math.cos(ang)
        cz = 3.1 + ring_r * 0.48 * math.sin(ang)
        cy = 3.2 + 0.8 * math.sin(ang * 2.0)
        prism = bpy.data.objects.new(f"MoGraph_Hex_{i:02d}", _hex_prism(f"Hex_{i}_M", 0.24, 0.55))
        prism.location = (cx, cy, cz)
        prism.rotation_euler = (math.radians(90.0), 0.0, ang)
        prism.data.materials.append(cloner_mats[i % 3])
        prism["o3d_floating_ok"] = True
        prism["o3d_overlap_ok"] = True
        _add_ink_outline(prism, mat_ink, 0.018)
        coll.objects.link(prism)
        for f in range(1, frame_end + 1, 2):
            rms = float(env[(f - 1) % len(env)])
            wave = 0.65 + 0.95 * rms * (0.5 + 0.5 * math.sin(ang * 3.0 - f * 0.32))
            prism.scale = (1.0 + 0.35 * rms, 1.0 + 0.35 * rms, max(0.35, wave * 1.4))
            prism.keyframe_insert(data_path="scale", frame=f)

    # 3. Stylized Spider-Verse Leaping Cyber-Hero (12fps stepped CONSTANT motion every 2 frames!)
    hero_root = bpy.data.objects.new("Hero_Runner_Root", None)
    hero_root.location = (-2.2, 0.0, 2.0)
    coll.objects.link(hero_root)

    torso = bpy.data.objects.new("Hero_Torso", _box_mesh("HeroTorso_M", 0.52, 0.32, 0.68))
    torso.parent = hero_root
    torso.location = (0.0, 0.0, 0.0)
    torso.rotation_euler = (math.radians(22.0), 0.0, 0.0)
    torso.data.materials.append(mat_hero_red)
    torso["o3d_hero"] = True
    torso["o3d_floating_ok"] = True
    torso["o3d_overlap_ok"] = True
    _add_ink_outline(torso, mat_ink, 0.025)
    coll.objects.link(torso)

    head_m = bpy.data.meshes.new("HeroHead_M")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=14, radius=0.22)
    bm.to_mesh(head_m)
    bm.free()
    head = bpy.data.objects.new("Hero_Head", head_m)
    head.parent = hero_root
    head.location = (0.0, -0.14, 0.52)
    head.data.materials.append(mat_hero_red)
    head["o3d_hero"] = True
    head["o3d_floating_ok"] = True
    head["o3d_overlap_ok"] = True
    _add_ink_outline(head, mat_ink, 0.022)
    coll.objects.link(head)

    # Glowing White-Cyan Comic Expressive Eyes facing camera
    for side, ex in (("L", -0.08), ("R", 0.08)):
        eye = bpy.data.objects.new(f"Hero_Eye_{side}", _box_mesh(f"Eye_{side}_M", 0.075, 0.05, 0.055))
        eye.parent = head
        eye.location = (ex, -0.19, 0.03)
        eye.rotation_euler = (0.0, math.radians(-16.0 if side == "L" else 16.0), 0.0)
        eye.data.materials.append(mat_neon_cyan)
        eye["o3d_hero"] = True
        eye["o3d_floating_ok"] = True
        eye["o3d_overlap_ok"] = True
        coll.objects.link(eye)

    # Dynamic Action Limbs in Mid-Air Comic Leap Pose
    limb_defs = [
        ("Hero_Arm_L", (-0.42, -0.20, 0.28), (0.18, 0.58, 0.18), (0.5, 0.3, 0.7), mat_hero_suit),
        ("Hero_Arm_R", (0.44, 0.18, 0.12), (0.18, 0.58, 0.18), (-0.4, -0.3, -0.8), mat_hero_suit),
        ("Hero_Leg_L", (-0.22, -0.24, -0.52), (0.22, 0.24, 0.68), (0.65, 0.0, 0.15), mat_hero_suit),
        ("Hero_Leg_R", (0.24, 0.30, -0.62), (0.22, 0.24, 0.68), (-0.55, 0.0, -0.15), mat_hero_red),
    ]
    for lname, lloc, lsz, lrot, lmat in limb_defs:
        lo = bpy.data.objects.new(lname, _box_mesh(lname + "_M", *lsz))
        lo.parent = hero_root
        lo.location = lloc
        lo.rotation_euler = lrot
        lo.data.materials.append(lmat)
        lo["o3d_hero"] = True
        lo["o3d_floating_ok"] = True
        lo["o3d_overlap_ok"] = True
        _add_ink_outline(lo, mat_ink, 0.022)
        coll.objects.link(lo)

    # Comic Web/Speed Ribbon Arc trailing the leap
    for s_idx in range(3):
        ribbon = bpy.data.objects.new(f"Comic_SpeedArc_{s_idx}", _box_mesh(f"Arc_{s_idx}_M", 2.8, 0.04, 0.05))
        ribbon.parent = hero_root
        ribbon.location = (-1.6 - s_idx * 0.2, 0.2, -0.2 + s_idx * 0.22)
        ribbon.rotation_euler = (0.0, math.radians(-12.0), 0.0)
        ribbon.data.materials.append(cloner_mats[s_idx])
        ribbon["o3d_hero"] = True
        ribbon["o3d_floating_ok"] = True
        ribbon["o3d_overlap_ok"] = True
        coll.objects.link(ribbon)

    # 12fps Stepped Hero Leap (CONSTANT interpolation every 2 frames -> Spider-Verse cadence!)
    hero_keys = 0
    for f in range(1, frame_end + 1, 2):
        t = (f - 1) / max(1, frame_end - 1)
        hx = -2.2 + 4.4 * t
        hz = 1.9 + 2.3 * math.sin(t * math.pi)
        hero_root.location = (hx, 0.0, hz)
        hero_root.rotation_euler = (math.radians(-10.0 + 20.0 * t), math.radians(-14.0 * math.cos(t * math.pi)), math.radians(18.0 - 36.0 * t))
        hero_root.keyframe_insert(data_path="location", frame=f)
        hero_root.keyframe_insert(data_path="rotation_euler", frame=f)
        hero_keys += 1

    # Force CONSTANT interpolation on Hero_Runner_Root fcurves for genuine 12fps stepped feel!
    if hero_root.animation_data and hero_root.animation_data.action:
        try:
            for fc in getattr(hero_root.animation_data.action, "fcurves", []):
                for kp in fc.keyframe_points:
                    kp.interpolation = "CONSTANT"
        except Exception:
            pass

    # Bright Comic Directional Key + Rim Lights to drive crisp 3-band toon shading
    sun = bpy.data.lights.new("Comic_SunKey", type="SUN")
    sun.energy = 4.2
    sun.color = (1.0, 0.94, 0.86)
    so = bpy.data.objects.new("Comic_SunKey", sun)
    so.rotation_euler = (math.radians(48.0), math.radians(15.0), math.radians(-35.0))
    coll.objects.link(so)

    rim = bpy.data.lights.new("Comic_RimMag", type="AREA")
    rim.energy = 600.0
    rim.color = (1.0, 0.18, 0.65)
    rim.size = 4.0
    ro = bpy.data.objects.new("Comic_RimMag", rim)
    ro.location = (-3.5, 4.0, 5.5)
    ro.rotation_euler = (Vector((0.0, 0.0, 2.6)) - Vector(ro.location)).to_track_quat("-Z", "Y").to_euler()
    coll.objects.link(ro)

    # Smooth 24fps Sweeping Cinema Camera (contrasting with 12fps hero!)
    cam_tgt = bpy.data.objects.new("Cam_Target", None)
    cam_tgt.location = (0.0, 0.5, 2.7)
    coll.objects.link(cam_tgt)

    cd = bpy.data.cameras.new("SpiderVerse_Cam28")
    cd.lens = 28.0
    cam = bpy.data.objects.new("Main_Camera", cd)
    coll.objects.link(cam)
    scene.camera = cam
    cns = cam.constraints.new("TRACK_TO")
    cns.target = cam_tgt
    cns.track_axis = "TRACK_NEGATIVE_Z"
    cns.up_axis = "UP_Y"

    cam.location = (-3.6, -7.2, 2.1)
    cam.keyframe_insert(data_path="location", frame=1)
    cam.location = (0.0, -6.2, 3.0)
    cam.keyframe_insert(data_path="location", frame=frame_end // 2)
    cam.location = (3.4, -7.0, 2.2)
    cam.keyframe_insert(data_path="location", frame=frame_end)

    # Blender 5.3 Anisotropic Kuwahara Painterly Compositor Pass
    kuwahara_ok = False
    try:
        nt, rl, out = setup_compositor(scene, "O3D_NPR_Kuwahara")
        kuw = nt.nodes.new("CompositorNodeKuwahara")
        kuw.location = (0, 0)
        if hasattr(kuw, "variation"):
            kuw.variation = "ANISOTROPIC"
        if "Size" in kuw.inputs:
            kuw.inputs["Size"].default_value = 3.0
        nt.links.new(rl.outputs["Image"], kuw.inputs["Image"])
        nt.links.new(kuw.outputs["Image"], out.inputs["Image"])
        kuwahara_ok = True
    except Exception:
        kuwahara_ok = False

    scene.frame_set(frame_end // 2)
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_out))

    write_result_atomic(
        output_dir,
        {
            "ok": True,
            "op": "build_npr_mograph",
            "blender_version": list(BLENDER_VERSION),
            "artifacts": {"scene_blend": str(scene_out)},
            "metrics": {
                "char_fps": 12,
                "cam_fps": 24,
                "cloner_count": cloner_count,
                "kuwahara_enabled": kuwahara_ok,
                "hero_keys": hero_keys,
                "frames": frame_end,
                "envelope_source": "rms_envelope" if params.get("rms_envelope") else "synthetic",
            },
            "errors": [],
        },
    )


if __name__ == "__main__":
    main()
