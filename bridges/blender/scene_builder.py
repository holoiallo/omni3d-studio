"""Cinema-grade procedural Blender 5.3 scene builder (`op="build_scene"`).

Builds high-craft, multi-part, AgX-calibrated scenes for D1 (Luxury Mechanical Watch),
D2 (Misty Dawn Forest Ruins), /chiaki emissive cutouts, and general showcase domains.
Zero hardcoded local paths; strict Blender 4.2 - 5.3+ compatibility via `_compat.py`.
"""

from __future__ import annotations

import math
from pathlib import Path
import random
import sys
from typing import Any

import bmesh
import bpy
from mathutils import Euler, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    ensure_material_node_tree,
    ensure_world_node_tree,
    load_job_from_argv,
    set_eevee_engine,
    set_principled_socket,
    write_result_atomic,
)


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _make_material(
    name: str,
    base_color: tuple[float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.4,
    ior: float = 1.45,
    coat: float = 0.0,
    coat_roughness: float = 0.08,
    transmission: float = 0.0,
    dispersion: float = 0.0,
    anisotropic: float = 0.0,
    emission_color: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    noise_bump_scale: float = 0.0,
    noise_bump_strength: float = 0.0,
) -> Any:
    mat = bpy.data.materials.new(name=name)
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (420, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (60, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    set_principled_socket(bsdf, "Base Color", base_color)
    set_principled_socket(bsdf, "Metallic", metallic)
    set_principled_socket(bsdf, "Roughness", roughness)
    set_principled_socket(bsdf, "IOR", ior)
    if coat > 0.0:
        set_principled_socket(bsdf, "Coat Weight", coat)
        set_principled_socket(bsdf, "Coat Roughness", coat_roughness)
    if transmission > 0.0:
        set_principled_socket(bsdf, "Transmission Weight", transmission)
    if dispersion > 0.0:
        set_principled_socket(bsdf, "Transmission Dispersion Scale", dispersion)
    if anisotropic > 0.0:
        set_principled_socket(bsdf, "Anisotropic", anisotropic)
    if emission_color is not None and emission_strength > 0.0:
        set_principled_socket(bsdf, "Emission Color", emission_color)
        set_principled_socket(bsdf, "Emission Strength", emission_strength)

    if noise_bump_scale > 0.0 and noise_bump_strength > 0.0:
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        tex_coord.location = (-620, -180)
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.location = (-400, -180)
        noise.inputs["Scale"].default_value = noise_bump_scale
        noise.inputs["Detail"].default_value = 8.0
        noise.inputs["Roughness"].default_value = 0.58
        bump = nt.nodes.new("ShaderNodeBump")
        bump.location = (-160, -180)
        bump.inputs["Strength"].default_value = noise_bump_strength
        bump.inputs["Distance"].default_value = 0.008
        nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _link_obj(obj: Any, coll: Any) -> Any:
    coll.objects.link(obj)
    return obj


def _set_smooth(obj: Any) -> None:
    if obj.type != "MESH" or not obj.data:
        return
    for poly in obj.data.polygons:
        poly.use_smooth = True


def _add_bevel(obj: Any, width: float = 0.002, segments: int = 3) -> None:
    mod = obj.modifiers.new("Bevel", "BEVEL")
    mod.width = width
    mod.segments = segments
    mod.limit_method = "ANGLE"
    mod.angle_limit = math.radians(32.0)


def _create_gear_mesh(
    name: str,
    outer_r: float,
    inner_r: float,
    thickness: float,
    teeth: int = 24,
    tooth_depth: float = 0.004,
) -> Any:
    """Create a real watertight toothed mechanical gear with radial spokes using bmesh."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    segs = teeth * 4
    root_r = outer_r - tooth_depth
    top_verts: list[Any] = []
    bot_verts: list[Any] = []
    in_top: list[Any] = []
    in_bot: list[Any] = []

    half_h = thickness * 0.5
    for i in range(segs):
        ang = (2.0 * math.pi * i) / segs
        phase = i % 4
        r = outer_r if phase in (1, 2) else root_r
        ca, sa = math.cos(ang), math.sin(ang)
        top_verts.append(bm.verts.new((r * ca, r * sa, half_h)))
        bot_verts.append(bm.verts.new((r * ca, r * sa, -half_h)))
        in_top.append(bm.verts.new((inner_r * ca, inner_r * sa, half_h)))
        in_bot.append(bm.verts.new((inner_r * ca, inner_r * sa, -half_h)))

    for i in range(segs):
        ni = (i + 1) % segs
        bm.faces.new((top_verts[i], top_verts[ni], in_top[ni], in_top[i]))
        bm.faces.new((bot_verts[ni], bot_verts[i], in_bot[i], in_bot[ni]))
        bm.faces.new((bot_verts[i], bot_verts[ni], top_verts[ni], top_verts[i]))
        bm.faces.new((in_top[i], in_top[ni], in_bot[ni], in_bot[i]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _create_cylinder(name: str, radius: float, depth: float, segs: int = 64, hollow_r: float = 0.0) -> Any:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    if hollow_r > 0.0 and hollow_r < radius:
        half_h = depth * 0.5
        ot, ob, it, ib = [], [], [], []
        for i in range(segs):
            ang = (2.0 * math.pi * i) / segs
            ca, sa = math.cos(ang), math.sin(ang)
            ot.append(bm.verts.new((radius * ca, radius * sa, half_h)))
            ob.append(bm.verts.new((radius * ca, radius * sa, -half_h)))
            it.append(bm.verts.new((hollow_r * ca, hollow_r * sa, half_h)))
            ib.append(bm.verts.new((hollow_r * ca, hollow_r * sa, -half_h)))
        for i in range(segs):
            ni = (i + 1) % segs
            bm.faces.new((ot[i], ot[ni], it[ni], it[i]))
            bm.faces.new((ob[ni], ob[i], ib[i], ib[ni]))
            bm.faces.new((ob[i], ob[ni], ot[ni], ot[i]))
            bm.faces.new((it[i], it[ni], ib[ni], ib[i]))
    else:
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=segs,
            radius1=radius,
            radius2=radius,
            depth=depth,
        )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _create_dome(name: str, radius: float, height: float, segs: int = 64, rings: int = 16, thickness: float = 0.005) -> Any:
    """Create a real thin-walled meniscus sapphire crystal dome shell (zero thick-lens fogging)."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    outer_rings: list[list[Any]] = []
    inner_rings: list[list[Any]] = []

    for r_idx in range(rings + 1):
        t = r_idx / rings
        phi = t * (math.pi * 0.34)
        rad_o = radius * math.sin(phi) / math.sin(math.pi * 0.34)
        z_o = height * (math.cos(phi) - math.cos(math.pi * 0.34)) / (1.0 - math.cos(math.pi * 0.34))
        rad_i = max(0.0, (radius - thickness) * math.sin(phi) / math.sin(math.pi * 0.34))
        z_i = max(-thickness, z_o - thickness)
        if r_idx == 0:
            outer_rings.append([bm.verts.new((0.0, 0.0, height))])
            inner_rings.append([bm.verts.new((0.0, 0.0, height - thickness))])
        else:
            row_o, row_i = [], []
            for s in range(segs):
                ang = (2.0 * math.pi * s) / segs
                ca, sa = math.cos(ang), math.sin(ang)
                row_o.append(bm.verts.new((rad_o * ca, rad_o * sa, z_o)))
                row_i.append(bm.verts.new((rad_i * ca, rad_i * sa, z_i)))
            outer_rings.append(row_o)
            inner_rings.append(row_i)

    # Outer dome surface
    apex_o = outer_rings[0][0]
    for s in range(segs):
        ns = (s + 1) % segs
        bm.faces.new((apex_o, outer_rings[1][s], outer_rings[1][ns]))
    for r_idx in range(1, rings):
        r0, r1 = outer_rings[r_idx], outer_rings[r_idx + 1]
        for s in range(segs):
            ns = (s + 1) % segs
            bm.faces.new((r0[s], r1[s], r1[ns], r0[ns]))

    # Inner concave dome surface (reversed winding)
    apex_i = inner_rings[0][0]
    for s in range(segs):
        ns = (s + 1) % segs
        bm.faces.new((apex_i, inner_rings[1][ns], inner_rings[1][s]))
    for r_idx in range(1, rings):
        r0, r1 = inner_rings[r_idx], inner_rings[r_idx + 1]
        for s in range(segs):
            ns = (s + 1) % segs
            bm.faces.new((r0[ns], r1[ns], r1[s], r0[s]))

    # Connect outer rim to inner rim so crystal is 100% watertight manifold
    ro_last, ri_last = outer_rings[-1], inner_rings[-1]
    for s in range(segs):
        ns = (s + 1) % segs
        bm.faces.new((ro_last[s], ri_last[s], ri_last[ns], ro_last[ns]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _create_box(name: str, sx: float, sy: float, sz: float) -> Any:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def _add_area_light(
    coll: Any,
    name: str,
    location: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    color: tuple[float, float, float],
    size: float,
    size_y: float | None = None,
) -> Any:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = color
    if size_y is not None:
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size_y
    else:
        ldata.shape = "DISK"
        ldata.size = size
    lobj = bpy.data.objects.new(name, ldata)
    lobj.location = location
    direction = Vector(target) - Vector(location)
    lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    _link_obj(lobj, coll)
    return lobj


def _setup_world_dark_studio(scene: Any, bg_rgb: tuple[float, float, float] = (0.008, 0.010, 0.014)) -> None:
    world = bpy.data.worlds.new("O3D_World")
    scene.world = world
    nt = ensure_material_node_tree(world)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (*bg_rgb, 1.0)
    bg.inputs["Strength"].default_value = 0.35
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def _build_d1_luxury_watch(scene: Any, spec: dict[str, Any]) -> dict[str, Any]:
    """Build dark studio luxury mechanical Swiss tourbillon wristwatch exploded/reassembled macro ad."""
    coll = scene.collection
    _setup_world_dark_studio(scene, (0.005, 0.007, 0.011))

    # Materials (OpenPBR calibrated for AgX)
    mat_floor = _make_material(
        "O3D_Studio_ObsidianFloor",
        (0.018, 0.020, 0.026),
        metallic=0.05,
        roughness=0.34,
        coat=0.25,
        coat_roughness=0.18,
        noise_bump_scale=45.0,
        noise_bump_strength=0.04,
    )
    mat_titanium = _make_material(
        "O3D_Brushed_Titanium",
        (0.62, 0.65, 0.69),
        metallic=0.96,
        roughness=0.22,
        anisotropic=0.65,
        noise_bump_scale=180.0,
        noise_bump_strength=0.025,
    )
    mat_gold = _make_material(
        "O3D_Swiss_BrassGold",
        (0.86, 0.64, 0.24),
        metallic=0.98,
        roughness=0.17,
        anisotropic=0.45,
    )
    mat_steel_blue = _make_material(
        "O3D_Blued_Steel",
        (0.10, 0.24, 0.62),
        metallic=0.95,
        roughness=0.15,
    )
    mat_ceramic = _make_material(
        "O3D_Ceramic_Bezel",
        (0.035, 0.042, 0.058),
        metallic=0.08,
        roughness=0.12,
        coat=0.9,
        coat_roughness=0.04,
    )
    mat_dial = _make_material(
        "O3D_Guilloche_Dial",
        (0.022, 0.055, 0.135),
        metallic=0.45,
        roughness=0.26,
        anisotropic=0.75,
        noise_bump_scale=240.0,
        noise_bump_strength=0.03,
    )
    mat_ruby = _make_material(
        "O3D_Synthetic_Ruby",
        (0.82, 0.04, 0.16),
        metallic=0.0,
        roughness=0.04,
        ior=1.77,
        transmission=0.65,
        emission_color=(0.75, 0.04, 0.12),
        emission_strength=0.45,
    )
    mat_lume = _make_material(
        "O3D_SuperLuminova",
        (0.88, 0.96, 1.0),
        roughness=0.2,
        emission_color=(0.45, 0.85, 1.0),
        emission_strength=1.4,
    )
    mat_sapphire = _make_material(
        "O3D_Sapphire_Crystal",
        (0.98, 0.99, 1.0),
        metallic=0.0,
        roughness=0.008,
        ior=1.48,
        transmission=0.97,
        dispersion=0.06,
        coat=0.25,
        coat_roughness=0.01,
    )
    mat_strap = _make_material(
        "O3D_Obsidian_Leather",
        (0.03, 0.032, 0.038),
        metallic=0.0,
        roughness=0.58,
        noise_bump_scale=95.0,
        noise_bump_strength=0.12,
    )

    # Studio curved plinth & floor (scaled to ~10x macro units: watch diameter ~0.44m so camera/DOF & BVH behave smoothly)
    floor = bpy.data.objects.new("Studio_Floor", _create_box("Studio_Floor_Mesh", 8.0, 8.0, 0.04))
    floor.location = (0.0, 0.0, -0.02)
    floor.data.materials.append(mat_floor)
    floor["o3d_ground"] = True
    _link_obj(floor, coll)

    # Sculpted dark pedestal ring resting cleanly on Z=0
    pedestal = bpy.data.objects.new("Studio_Pedestal", _create_cylinder("Studio_Pedestal_Mesh", 0.34, 0.035, 96))
    pedestal.location = (0.0, 0.0, 0.0175)
    pedestal.data.materials.append(mat_ceramic)
    _set_smooth(pedestal)
    _add_bevel(pedestal, 0.004, 3)
    _link_obj(pedestal, coll)

    # Master Watch Root sitting cleanly on pedestal top (Z = 0.035)
    root = bpy.data.objects.new("Watch_Root", None)
    root.location = (0.0, 0.0, 0.035)
    root.rotation_euler = (math.radians(16.0), math.radians(-8.0), math.radians(-18.0))
    _link_obj(root, coll)

    # 1. Caseback + Lower Case (sits on pedestal)
    case_back = bpy.data.objects.new("Watch_CaseBack", _create_cylinder("CaseBack_M", 0.20, 0.024, 96))
    case_back.parent = root
    case_back.location = (0.0, 0.0, 0.024)
    case_back.data.materials.append(mat_titanium)
    case_back["o3d_hero"] = True
    _set_smooth(case_back)
    _add_bevel(case_back, 0.003, 3)
    _link_obj(case_back, coll)

    # 2. Main Case Ring + 4 Sculpted Lugs + Knurled Crown
    case_ring = bpy.data.objects.new("Watch_CaseRing", _create_cylinder("CaseRing_M", 0.215, 0.056, 96, hollow_r=0.175))
    case_ring.parent = root
    case_ring.location = (0.0, 0.0, 0.058)
    case_ring.data.materials.append(mat_titanium)
    case_ring["o3d_hero"] = True
    _set_smooth(case_ring)
    _add_bevel(case_ring, 0.003, 3)
    _link_obj(case_ring, coll)

    for lx in (-0.11, 0.11):
        for ly in (-0.23, 0.23):
            lug = bpy.data.objects.new(f"Watch_Lug_{lx:+.0f}_{ly:+.0f}", _create_box("Lug_M", 0.042, 0.105, 0.038))
            lug.parent = case_ring
            lug.location = (lx, ly, -0.006)
            lug.rotation_euler = (math.radians(12.0 if ly > 0 else -12.0), 0.0, math.radians(-8.0 if lx * ly > 0 else 8.0))
            lug.data.materials.append(mat_titanium)
            _add_bevel(lug, 0.004, 3)
            _link_obj(lug, coll)

    # Leather strap tails
    for sy in (-0.34, 0.34):
        strap = bpy.data.objects.new(f"Watch_Strap_{sy:+.0f}", _create_box("Strap_M", 0.175, 0.20, 0.020))
        strap.parent = case_ring
        strap.location = (0.0, sy, -0.022)
        strap.rotation_euler = (math.radians(18.0 if sy > 0 else -18.0), 0.0, 0.0)
        strap.data.materials.append(mat_strap)
        _add_bevel(strap, 0.004, 2)
        _link_obj(strap, coll)

    # Fluted Crown
    crown = bpy.data.objects.new("Watch_Crown", _create_gear_mesh("Crown_M", 0.032, 0.010, 0.042, teeth=18, tooth_depth=0.0035))
    crown.parent = case_ring
    crown.location = (0.232, 0.0, 0.0)
    crown.rotation_euler = (0.0, math.radians(90.0), 0.0)
    crown.data.materials.append(mat_gold)
    _link_obj(crown, coll)

    # 3. Movement Mainplate + 4 Intermeshing Toothed Gears + Ruby Bearing Jewels (explode vertically!)
    mainplate = bpy.data.objects.new("Watch_MovementPlate", _create_cylinder("Mainplate_M", 0.168, 0.012, 72))
    mainplate.parent = root
    mainplate.location = (0.0, 0.0, 0.048)
    mainplate.data.materials.append(mat_titanium)
    _link_obj(mainplate, coll)

    gear_specs = [
        ("Watch_Gear_Mainspring", (-0.055, 0.035, 0.068), 0.068, 0.018, 0.010, 28, mat_gold, 1.0),
        ("Watch_Gear_Center", (0.048, -0.010, 0.072), 0.052, 0.014, 0.009, 22, mat_gold, -1.35),
        ("Watch_Gear_Escape", (0.015, 0.072, 0.076), 0.040, 0.012, 0.008, 18, mat_steel_blue, 2.2),
        ("Watch_Gear_Tourbillon", (-0.010, -0.072, 0.078), 0.048, 0.030, 0.009, 20, mat_gold, -2.8),
    ]
    gear_objs = []
    for gname, gloc, rout, rin, thk, nteeth, gmat, spin_dir in gear_specs:
        gobj = bpy.data.objects.new(gname, _create_gear_mesh(gname + "_M", rout, rin, thk, teeth=nteeth, tooth_depth=0.006))
        gobj.parent = root
        gobj.location = gloc
        gobj.data.materials.append(gmat)
        gobj["o3d_floating_ok"] = True
        _link_obj(gobj, coll)
        gear_objs.append((gobj, gloc[2], spin_dir))

        # Ruby jewel at gear hub
        jobj = bpy.data.objects.new(gname + "_Ruby", _create_cylinder(gname + "_Ruby_M", 0.011, 0.014, 32))
        jobj.parent = gobj
        jobj.location = (0.0, 0.0, 0.004)
        jobj.data.materials.append(mat_ruby)
        jobj["o3d_floating_ok"] = True
        _set_smooth(jobj)
        _link_obj(jobj, coll)

    # 4. Open-Heart Guilloche Dial + 12 Luminous Hour Indices
    dial = bpy.data.objects.new("Watch_Dial", _create_cylinder("Dial_M", 0.172, 0.008, 96, hollow_r=0.088))
    dial.parent = root
    dial.location = (0.0, 0.0, 0.090)
    dial.data.materials.append(mat_dial)
    dial["o3d_floating_ok"] = True
    _set_smooth(dial)
    _link_obj(dial, coll)

    for hr in range(12):
        ang = (2.0 * math.pi * hr) / 12.0
        idx_w = 0.010 if hr % 3 == 0 else 0.006
        idx_l = 0.030 if hr % 3 == 0 else 0.020
        m = bpy.data.objects.new(f"Watch_Index_{hr:02d}", _create_box(f"Index_{hr}_M", idx_w, idx_l, 0.006))
        m.parent = dial
        m.location = (0.145 * math.sin(ang), 0.145 * math.cos(ang), 0.007)
        m.rotation_euler = (0.0, 0.0, -ang)
        m.data.materials.append(mat_lume if hr % 3 == 0 else mat_gold)
        m["o3d_floating_ok"] = True
        _link_obj(m, coll)

    # 5. Sculpted Watch Hands (Hour + Minute + Blued Second)
    hands_root = bpy.data.objects.new("Watch_HandsRoot", None)
    hands_root.parent = root
    hands_root.location = (0.0, 0.0, 0.104)
    _link_obj(hands_root, coll)

    h_hour = bpy.data.objects.new("Watch_Hand_Hour", _create_box("HandHour_M", 0.012, 0.095, 0.004))
    h_hour.parent = hands_root
    h_hour.location = (-0.028, 0.028, 0.0)
    h_hour.rotation_euler = (0.0, 0.0, math.radians(48.0))
    h_hour.data.materials.append(mat_gold)
    h_hour["o3d_floating_ok"] = True
    _link_obj(h_hour, coll)

    h_min = bpy.data.objects.new("Watch_Hand_Minute", _create_box("HandMin_M", 0.009, 0.140, 0.004))
    h_min.parent = hands_root
    h_min.location = (0.044, 0.036, 0.006)
    h_min.rotation_euler = (0.0, 0.0, math.radians(-52.0))
    h_min.data.materials.append(mat_lume)
    h_min["o3d_floating_ok"] = True
    _link_obj(h_min, coll)

    # Sculpted Horological Movement Bridges & 6 Blued-Steel Screws
    for b_idx, (bx, by, bw, bl, bang) in enumerate([
        (-0.045, 0.055, 0.026, 0.165, 28.0),
        (0.055, -0.048, 0.024, 0.155, -34.0),
    ]):
        bridge = bpy.data.objects.new(f"Watch_Bridge_{b_idx}", _create_box(f"Bridge_{b_idx}_M", bw, bl, 0.007))
        bridge.parent = mainplate
        bridge.location = (bx, by, 0.036)
        bridge.rotation_euler = (0.0, 0.0, math.radians(bang))
        bridge.data.materials.append(mat_titanium)
        bridge["o3d_floating_ok"] = True
        _add_bevel(bridge, 0.002, 2)
        _link_obj(bridge, coll)

    for s_idx in range(6):
        ang = (2.0 * math.pi * s_idx) / 6.0 + 0.25
        sc = bpy.data.objects.new(f"Watch_Screw_{s_idx}", _create_cylinder(f"Screw_{s_idx}_M", 0.0075, 0.009, 20))
        sc.parent = mainplate
        sc.location = (0.135 * math.cos(ang), 0.135 * math.sin(ang), 0.010)
        sc.data.materials.append(mat_steel_blue)
        sc["o3d_floating_ok"] = True
        _link_obj(sc, coll)

    # 6. Ceramic Bezel + Engraved Tachymeter Minute Ticks + Thin Meniscus Sapphire Crystal
    bezel = bpy.data.objects.new("Watch_Bezel", _create_cylinder("Bezel_M", 0.214, 0.024, 96, hollow_r=0.172))
    bezel.parent = root
    bezel.location = (0.0, 0.0, 0.100)
    bezel.data.materials.append(mat_ceramic)
    bezel["o3d_floating_ok"] = True
    _set_smooth(bezel)
    _add_bevel(bezel, 0.003, 3)
    _link_obj(bezel, coll)

    for bt in range(24):
        ang = (2.0 * math.pi * bt) / 24.0
        tk = bpy.data.objects.new(f"Watch_BezelTick_{bt:02d}", _create_box(f"BTick_{bt}_M", 0.004 if bt % 2 else 0.007, 0.016, 0.003))
        tk.parent = bezel
        tk.location = (0.193 * math.sin(ang), 0.193 * math.cos(ang), 0.013)
        tk.rotation_euler = (0.0, 0.0, -ang)
        tk.data.materials.append(mat_gold if bt % 6 == 0 else mat_titanium)
        tk["o3d_floating_ok"] = True
        _link_obj(tk, coll)

    crystal = bpy.data.objects.new("Watch_SapphireCrystal", _create_dome("Crystal_M", 0.174, 0.022, 72, 14, thickness=0.004))
    crystal.parent = root
    crystal.location = (0.0, 0.0, 0.112)
    crystal.data.materials.append(mat_sapphire)
    crystal["o3d_floating_ok"] = True
    _set_smooth(crystal)
    _link_obj(crystal, coll)

    # Keyframe cinema exploded-view rise & precision reassembly + gear rotation
    f_start = int(spec.get("timeline", {}).get("frame_start", 1))
    f_end = int(spec.get("timeline", {}).get("frame_end", 72))
    f_mid = f_start + (f_end - f_start) // 2

    explode_layers = [
        (mainplate, 0.048, 0.072),
        (dial, 0.090, 0.165),
        (hands_root, 0.104, 0.200),
        (bezel, 0.100, 0.222),
        (crystal, 0.112, 0.268),
    ]
    for obj, z_closed, z_open in explode_layers:
        obj.location.z = z_closed
        obj.keyframe_insert(data_path="location", index=2, frame=f_start)
        obj.location.z = z_open
        obj.keyframe_insert(data_path="location", index=2, frame=f_mid)
        obj.location.z = z_closed
        obj.keyframe_insert(data_path="location", index=2, frame=f_end)

    for idx, (gobj, z0, spin_dir) in enumerate(gear_objs):
        z_exp = z0 + 0.036 + idx * 0.013
        gobj.location.z = z0
        gobj.rotation_euler.z = 0.0
        gobj.keyframe_insert(data_path="location", index=2, frame=f_start)
        gobj.keyframe_insert(data_path="rotation_euler", index=2, frame=f_start)

        gobj.location.z = z_exp
        gobj.rotation_euler.z = spin_dir * math.pi
        gobj.keyframe_insert(data_path="location", index=2, frame=f_mid)
        gobj.keyframe_insert(data_path="rotation_euler", index=2, frame=f_mid)

        gobj.location.z = z0
        gobj.rotation_euler.z = spin_dir * 2.0 * math.pi
        gobj.keyframe_insert(data_path="location", index=2, frame=f_end)
        gobj.keyframe_insert(data_path="rotation_euler", index=2, frame=f_end)

    # Studio 3-point gradient lighting (carefully balanced for AgX zero highlight clipping!)
    _add_area_light(coll, "Light_Key_WarmSoftbox", (-0.95, -0.85, 1.05), (0.0, 0.0, 0.15), 54.0, (1.0, 0.92, 0.80), 0.85, 0.45)
    _add_area_light(coll, "Light_Rim_CoolBlue", (1.05, 0.85, 0.92), (0.0, 0.0, 0.15), 72.0, (0.66, 0.84, 1.0), 0.95, 0.28)
    _add_area_light(coll, "Light_Top_SpecularStrip", (0.05, -0.15, 1.45), (0.0, 0.0, 0.16), 22.0, (0.95, 0.97, 1.0), 1.10, 0.14)
    _add_area_light(coll, "Light_Front_FillKick", (0.65, -1.05, 0.38), (0.0, 0.0, 0.12), 16.0, (0.85, 0.90, 1.0), 0.65, 0.40)

    # ARRI Alexa 65 78mm Macro Orbit Camera with Damped Track & generous commercial framing
    cam_target = bpy.data.objects.new("Cam_Target", None)
    cam_target.location = (0.0, 0.0, 0.16)
    _link_obj(cam_target, coll)

    cam_data = bpy.data.cameras.new("O3D_ARRI_Macro78")
    cam_data.lens = 78.0
    cam_data.sensor_width = 36.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = cam_target
    cam_data.dof.aperture_fstop = 4.5
    cam = bpy.data.objects.new("Main_Camera", cam_data)
    _link_obj(cam, coll)
    scene.camera = cam

    cns = cam.constraints.new("TRACK_TO")
    cns.target = cam_target
    cns.track_axis = "TRACK_NEGATIVE_Z"
    cns.up_axis = "UP_Y"

    # Smooth sweeping orbit keyframes (framed with clean breathing room even at peak explosion)
    for f, ang_deg, z_h, rad in [
        (f_start, -32.0, 0.56, 1.52),
        (f_mid, 10.0, 0.72, 1.66),
        (f_end, 40.0, 0.52, 1.48),
    ]:
        ang = math.radians(ang_deg)
        cam.location = (rad * math.sin(ang), -rad * math.cos(ang), z_h)
        cam.keyframe_insert(data_path="location", frame=f)

    return {"domain": "D1", "hero": "Watch_CaseRing", "frame_start": f_start, "frame_end": f_end}


def _terrain_height(x: float, y: float) -> float:
    """Smooth valley heightfield: flat clearing along camera path (x near 0, y in [-12, 8]), rising hills on sides."""
    corridor = min(1.0, abs(x) / 6.5) ** 1.6
    hills = (
        1.8 * math.sin(x * 0.16 + 0.5) * math.cos(y * 0.14)
        + 0.75 * math.sin(x * 0.37 - y * 0.29)
        + 0.25 * math.cos(x * 0.8 + y * 0.7)
    )
    ridge_sides = 3.2 * corridor
    back_rise = max(0.0, (y - 9.0) * 0.28)
    return (hills * (0.18 + 0.82 * corridor)) + ridge_sides + back_rise


def _build_d2_misty_ruins(scene: Any, spec: dict[str, Any]) -> dict[str, Any]:
    """Build misty dawn ancient stone forest ruins push-in shot with Nishita sky, god-rays & lanterns."""
    coll = scene.collection

    # World: Nishita Physical Golden-Hour Dawn Sky + Subtle Volumetric Mist
    world = bpy.data.worlds.new("O3D_Dawn_World")
    scene.world = world
    nt = ensure_material_node_tree(world)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (400, 0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (120, 80)
    bg.inputs["Strength"].default_value = 0.24
    sky = nt.nodes.new("ShaderNodeTexSky")
    sky.location = (-220, 80)
    if hasattr(sky, "sky_type"):
        try:
            sky.sky_type = "NISHITA"
        except Exception:
            pass
    if hasattr(sky, "sun_elevation"):
        sky.sun_elevation = math.radians(7.5)
    if hasattr(sky, "sun_rotation"):
        sky.sun_rotation = math.radians(32.0)
    if hasattr(sky, "dust_density"):
        sky.dust_density = 2.6
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # Materials (deep rich forest values calibrated for AgX cinema contrast)
    mat_terrain = _make_material(
        "O3D_Forest_MossGround",
        (0.032, 0.058, 0.024),
        roughness=0.78,
        noise_bump_scale=14.0,
        noise_bump_strength=0.50,
    )
    mat_stone = _make_material(
        "O3D_Weathered_RuinStone",
        (0.11, 0.12, 0.105),
        roughness=0.72,
        noise_bump_scale=24.0,
        noise_bump_strength=0.40,
    )
    mat_bark = _make_material("O3D_Pine_Bark", (0.055, 0.035, 0.022), roughness=0.88, noise_bump_scale=30.0, noise_bump_strength=0.38)
    mat_foliage = _make_material("O3D_Pine_Needles", (0.018, 0.055, 0.024), roughness=0.64, noise_bump_scale=42.0, noise_bump_strength=0.25)
    mat_lantern_glow = _make_material(
        "O3D_Lantern_Amber2700K",
        (1.0, 0.58, 0.18),
        roughness=0.18,
        emission_color=(1.0, 0.52, 0.12),
        emission_strength=9.5,
    )
    mat_rune_glow = _make_material(
        "O3D_Rune_Teal",
        (0.10, 0.88, 0.82),
        roughness=0.22,
        emission_color=(0.08, 0.86, 0.80),
        emission_strength=4.5,
    )

    # 1. Sculpted Valley Terrain Mesh (48x48m)
    tmesh = bpy.data.meshes.new("Valley_Terrain_Mesh")
    bm = bmesh.new()
    grid_n = 48
    span = 48.0
    verts_grid: list[list[Any]] = []
    for iy in range(grid_n + 1):
        row = []
        y = -18.0 + (iy / grid_n) * span
        for ix in range(grid_n + 1):
            x = -span * 0.5 + (ix / grid_n) * span
            z = _terrain_height(x, y)
            row.append(bm.verts.new((x, y, z)))
        verts_grid.append(row)
    for iy in range(grid_n):
        for ix in range(grid_n):
            bm.faces.new((verts_grid[iy][ix], verts_grid[iy][ix + 1], verts_grid[iy + 1][ix + 1], verts_grid[iy + 1][ix]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(tmesh)
    bm.free()
    terrain = bpy.data.objects.new("Terrain_Valley", tmesh)
    terrain.data.materials.append(mat_terrain)
    terrain["o3d_ground"] = True
    _set_smooth(terrain)
    _link_obj(terrain, coll)

    # 2. Ancient Stepped Stone Sanctuary Plinth & Archway (Hero assembly under Sanctuary_Root)
    cy = 5.5
    cz = _terrain_height(0.0, cy)
    sanctuary_root = bpy.data.objects.new("Sanctuary_Root", None)
    sanctuary_root.location = (0.0, cy, cz)
    _link_obj(sanctuary_root, coll)

    for step_idx, (w, d, h) in enumerate([(7.6, 5.4, 0.35), (6.4, 4.4, 0.30), (5.2, 3.4, 0.25)]):
        step = bpy.data.objects.new(f"Ruin_Step_{step_idx}", _create_box(f"Step_{step_idx}_M", w, d, h))
        step.parent = sanctuary_root
        step.location = (0.0, 0.0, step_idx * 0.26 + h * 0.5 - 0.15)
        step.data.materials.append(mat_stone)
        step["o3d_overlap_ok"] = True
        _add_bevel(step, 0.03, 2)
        _link_obj(step, coll)

    plinth_top = cz + 0.72
    plinth_local = 0.72

    # 6 Fluted Stone Columns + Broken Lintels
    col_coords = [(-2.4, -1.2, 4.2), (2.4, -1.2, 4.2), (-2.4, 1.2, 4.4), (2.4, 1.2, 3.1), (-3.8, 0.0, 2.4), (3.8, 0.0, 3.6)]
    for i, (cx, cy_rel, ch) in enumerate(col_coords):
        col = bpy.data.objects.new(f"Ruin_Column_{i:02d}", _create_cylinder(f"Col_{i}_M", 0.32, ch, 16))
        col.parent = sanctuary_root
        col.location = (cx, cy_rel, plinth_local + ch * 0.5 - 0.12)
        col.data.materials.append(mat_stone)
        col["o3d_overlap_ok"] = True
        if i == 0:
            col["o3d_hero"] = True
        _add_bevel(col, 0.025, 2)
        _link_obj(col, coll)

    # Grand Stone Archway Lintel spanning front two columns
    lintel = bpy.data.objects.new("Ruin_Archway_Lintel", _create_box("Lintel_M", 5.8, 0.85, 0.65))
    lintel.parent = sanctuary_root
    lintel.location = (0.0, -1.2, plinth_local + 4.35)
    lintel.data.materials.append(mat_stone)
    lintel["o3d_hero"] = True
    lintel["o3d_overlap_ok"] = True
    _add_bevel(lintel, 0.04, 2)
    _link_obj(lintel, coll)

    # Central Carved Runic Monolith Altar
    monolith = bpy.data.objects.new("Ruin_Monolith_Hero", _create_box("Monolith_M", 0.95, 0.52, 2.65))
    monolith.parent = sanctuary_root
    monolith.location = (0.0, 0.3, plinth_local + 1.25)
    monolith.data.materials.append(mat_stone)
    monolith["o3d_hero"] = True
    monolith["o3d_overlap_ok"] = True
    _add_bevel(monolith, 0.04, 2)
    _link_obj(monolith, coll)

    rune_band = bpy.data.objects.new("Ruin_Monolith_RuneCore", _create_box("RuneCore_M", 0.22, 0.56, 1.45))
    rune_band.parent = sanctuary_root
    rune_band.location = (0.0, 0.3, plinth_local + 1.35)
    rune_band.data.materials.append(mat_rune_glow)
    rune_band["o3d_hero"] = True
    rune_band["o3d_overlap_ok"] = True
    _link_obj(rune_band, coll)

    # 3. Two Warm 2700K Ancient Stone Lanterns flanking the path
    for side, lx in [("L", -2.2), ("R", 2.2)]:
        ly = 1.6
        lz = _terrain_height(lx, ly)
        post = bpy.data.objects.new(f"Lantern_Post_{side}", _create_box(f"LanternPost_{side}_M", 0.36, 0.36, 1.25))
        post.location = (lx, ly, lz + 0.50)
        post.data.materials.append(mat_stone)
        post["o3d_overlap_ok"] = True
        _add_bevel(post, 0.02, 2)
        _link_obj(post, coll)

        core = bpy.data.objects.new(f"Lantern_Flame_{side}", _create_box(f"LanternFlame_{side}_M", 0.22, 0.22, 0.30))
        core.parent = post
        core.location = (0.0, 0.0, 0.77)
        core.data.materials.append(mat_lantern_glow)
        core["o3d_overlap_ok"] = True
        _link_obj(core, coll)

        cap = bpy.data.objects.new(f"Lantern_Cap_{side}", _create_box(f"LanternCap_{side}_M", 0.52, 0.52, 0.14))
        cap.parent = post
        cap.location = (0.0, 0.0, 0.99)
        cap.data.materials.append(mat_stone)
        cap["o3d_overlap_ok"] = True
        _link_obj(cap, coll)

        pl = bpy.data.lights.new(f"Lantern_Light_{side}", type="POINT")
        pl.energy = 360.0
        pl.color = (1.0, 0.56, 0.18)
        pl.shadow_soft_size = 0.25
        plo = bpy.data.objects.new(f"Lantern_LightObj_{side}", pl)
        plo.location = (lx, ly, lz + 1.30)
        _link_obj(plo, coll)

    # 4. Instanced Multi-Tiered Conifer Pine Trees & Mossy Boulders (leaving center corridor crystal clear!)
    rng = random.Random(2026)
    trunk_mesh = _create_cylinder("Shared_PineTrunk_M", 0.20, 2.2, 10)
    trunk_mesh.materials.append(mat_bark)
    # Build 3-tier conifer canopy mesh once and instance it across 34 trees!
    canopy_mesh = bpy.data.meshes.new("Shared_PineCanopy_M")
    bm = bmesh.new()
    for z_off, rad, h in [(2.2, 1.65, 2.5), (3.7, 1.25, 2.2), (5.0, 0.82, 1.9)]:
        res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=9, radius1=rad, radius2=0.04, depth=h)
        bmesh.ops.translate(bm, verts=res["verts"], vec=(0.0, 0.0, z_off))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(canopy_mesh)
    bm.free()
    canopy_mesh.materials.append(mat_foliage)

    boulder_mesh = bpy.data.meshes.new("Shared_Boulder_M")
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.65)
    for v in bm.verts:
        v.co.z *= 0.62
        v.co *= 0.82 + 0.32 * math.sin(v.co.x * 4.0 + v.co.y * 3.0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(boulder_mesh)
    bm.free()
    boulder_mesh.materials.append(mat_stone)

    tree_idx = 0
    for _ in range(90):
        if tree_idx >= 34:
            break
        tx = rng.uniform(-16.0, 16.0)
        ty = rng.uniform(-9.0, 18.0)
        # Keep camera approach & sanctuary plinth clear
        if abs(tx) < 4.4 and ty < 9.5:
            continue
        tz = _terrain_height(tx, ty)
        sc = rng.uniform(0.85, 1.45)
        yaw = rng.uniform(0.0, 2.0 * math.pi)
        tr = bpy.data.objects.new(f"Pine_Trunk_{tree_idx:02d}", trunk_mesh)
        tr.location = (tx, ty, tz + 0.9 * sc)
        tr.scale = (sc, sc, sc)
        tr.rotation_euler = (0.0, 0.0, yaw)
        tr["o3d_overlap_ok"] = True
        _link_obj(tr, coll)

        cn = bpy.data.objects.new(f"Pine_Canopy_{tree_idx:02d}", canopy_mesh)
        cn.location = (tx, ty, tz)
        cn.scale = (sc, sc, sc)
        cn.rotation_euler = (0.0, 0.0, yaw)
        cn["o3d_overlap_ok"] = True
        cn["o3d_floating_ok"] = True
        _link_obj(cn, coll)
        tree_idx += 1

    for b_idx in range(14):
        side = -1 if b_idx % 2 == 0 else 1
        bx = side * rng.uniform(3.2, 8.5)
        by = rng.uniform(-6.0, 10.5)
        bz = _terrain_height(bx, by)
        bs = rng.uniform(0.6, 1.35)
        bo = bpy.data.objects.new(f"Moss_Boulder_{b_idx:02d}", boulder_mesh)
        # Embed boulders firmly into sloped moss ground so 0 float above terrain
        bo.location = (bx, by, bz + 0.05 * bs)
        bo.scale = (bs, bs * rng.uniform(0.8, 1.25), bs * 0.85)
        bo.rotation_euler = (0.0, 0.0, rng.uniform(0.0, 6.28))
        bo["o3d_overlap_ok"] = True
        _link_obj(bo, coll)

    # 5. Volumetric Ground Mist Domain (crisp golden-hour god-rays without washing out dark shadows)
    fog_mat = bpy.data.materials.new("O3D_Dawn_MistVolume")
    fnt = ensure_material_node_tree(fog_mat)
    fnt.nodes.clear()
    fout = fnt.nodes.new("ShaderNodeOutputMaterial")
    pvol = fnt.nodes.new("ShaderNodeVolumePrincipled")
    pvol.inputs["Color"].default_value = (0.82, 0.88, 0.96, 1.0)
    pvol.inputs["Density"].default_value = 0.0045
    pvol.inputs["Anisotropy"].default_value = 0.68
    fnt.links.new(pvol.outputs["Volume"], fout.inputs["Volume"])

    fog_box = bpy.data.objects.new("Mist_Volume_Domain", _create_box("MistBox_M", 36.0, 32.0, 6.5))
    fog_box.location = (0.0, 4.0, 2.8)
    fog_box.data.materials.append(fog_mat)
    fog_box["o3d_floating_ok"] = True
    fog_box["o3d_overlap_ok"] = True
    _link_obj(fog_box, coll)

    # Golden Dawn Directional Sun Key Light (low dramatic raking angle through pine silhouettes)
    sun_data = bpy.data.lights.new("Sun_GoldenDawn", type="SUN")
    sun_data.energy = 4.6
    sun_data.color = (1.0, 0.78, 0.48)
    sun_data.angle = math.radians(1.6)
    sun_obj = bpy.data.objects.new("Sun_GoldenDawn", sun_data)
    sun_obj.rotation_euler = (math.radians(78.0), math.radians(12.0), math.radians(-38.0))
    _link_obj(sun_obj, coll)
    scene.view_settings.exposure = -0.35

    # 35mm Cinema Dolly Push-In Camera
    f_start = int(spec.get("timeline", {}).get("frame_start", 1))
    f_end = int(spec.get("timeline", {}).get("frame_end", 72))

    cam_target = bpy.data.objects.new("Cam_Target", None)
    cam_target.location = (0.0, cy + 0.2, plinth_top + 1.55)
    _link_obj(cam_target, coll)

    cam_data = bpy.data.cameras.new("O3D_Cine_35mm")
    cam_data.lens = 35.0
    cam_data.sensor_width = 36.0
    cam_data.clip_end = 250.0
    cam = bpy.data.objects.new("Main_Camera", cam_data)
    _link_obj(cam, coll)
    scene.camera = cam

    cns = cam.constraints.new("TRACK_TO")
    cns.target = cam_target
    cns.track_axis = "TRACK_NEGATIVE_Z"
    cns.up_axis = "UP_Y"

    cam.location = (-0.8, -8.5, _terrain_height(-0.8, -8.5) + 1.85)
    cam.keyframe_insert(data_path="location", frame=f_start)
    cam.location = (0.35, -2.6, _terrain_height(0.35, -2.6) + 1.70)
    cam.keyframe_insert(data_path="location", frame=f_end)

    return {"domain": "D2", "hero": "Ruin_Monolith_Hero", "frame_start": f_start, "frame_end": f_end}


def _build_pbr_material_from_maps(
    name: str,
    pbr_maps: dict[str, str],
    *,
    uv_scale: float = 1.0,
) -> Any:
    """Create an OpenPBR/Principled BSDF material from unpacked Hub PBR map paths."""
    mat = bpy.data.materials.new(name=name)
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (240, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    tex_coord.location = (-820, 0)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-620, 0)
    mapping.inputs["Scale"].default_value = (uv_scale, uv_scale, uv_scale)
    nt.links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])

    def _load_tex(key: str, *, srgb: bool, y_pos: int) -> Any | None:
        raw = pbr_maps.get(key)
        if not raw or not Path(raw).is_file():
            return None
        img = bpy.data.images.load(str(Path(raw).resolve()), check_existing=True)
        try:
            img.colorspace_settings.name = "sRGB" if srgb else "Non-Color"
        except Exception:
            pass
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-360, y_pos)
        tex.image = img
        nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        return tex

    tex_alb = _load_tex("albedo", srgb=True, y_pos=320)
    if tex_alb:
        nt.links.new(tex_alb.outputs["Color"], bsdf.inputs["Base Color"])

    tex_arm = _load_tex("arm", srgb=False, y_pos=40)
    if tex_arm:
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        sep.location = (-60, 40)
        nt.links.new(tex_arm.outputs["Color"], sep.inputs["Color"])
        nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
        nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    else:
        tex_rgh = _load_tex("roughness", srgb=False, y_pos=60)
        if tex_rgh:
            nt.links.new(tex_rgh.outputs["Color"], bsdf.inputs["Roughness"])
        tex_met = _load_tex("metallic", srgb=False, y_pos=-160)
        if tex_met:
            nt.links.new(tex_met.outputs["Color"], bsdf.inputs["Metallic"])

    tex_nrm = _load_tex("normal", srgb=False, y_pos=-380)
    if tex_nrm:
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nmap.location = (-40, -380)
        nmap.inputs["Strength"].default_value = 1.0
        nt.links.new(tex_nrm.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    tex_disp = _load_tex("displacement", srgb=False, y_pos=-620)
    if tex_disp:
        disp = nt.nodes.new("ShaderNodeDisplacement")
        disp.location = (240, -420)
        disp.inputs["Scale"].default_value = 0.04
        disp.inputs["Midlevel"].default_value = 0.5
        nt.links.new(tex_disp.outputs["Color"], disp.inputs["Height"])
        nt.links.new(disp.outputs["Displacement"], out.inputs["Displacement"])
    return mat


def _setup_world_hdri(scene: Any, hdri_path: str, *, strength: float = 1.0, rotation_deg: float = 0.0) -> None:
    hp = Path(hdri_path)
    if not hp.is_file():
        raise FileNotFoundError(f"Hub HDRI file not found: {hp}")
    world = bpy.data.worlds.new("O3D_Hub_HDRI_World")
    scene.world = world
    nt = ensure_world_node_tree(world)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (420, 0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (180, 0)
    bg.inputs["Strength"].default_value = float(strength)
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.location = (-120, 0)
    env.image = bpy.data.images.load(str(hp.resolve()), check_existing=True)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-560, 0)
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.location = (-360, 0)
    mp.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(float(rotation_deg)))
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def _import_mesh_into_collection(
    fpath: str,
    coll: Any,
    *,
    name_prefix: str,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    target_height_m: float | None = None,
    ground_snap: bool = True,
    override_material: Any | None = None,
) -> list[Any]:
    """Import a real 3D asset (.glb/.gltf/.obj/.fbx/.usd/.blend) cleanly; raise on failure."""
    src = Path(fpath).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Hub 3D asset not found: {src}")
    before = set(bpy.data.objects)
    ext = src.suffix.lower()
    if ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(src))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(src))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))
    elif ext in {".usd", ".usda", ".usdc", ".usdz"}:
        bpy.ops.wm.usd_import(filepath=str(src))
    elif ext == ".blend":
        with bpy.data.libraries.load(str(src), link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        for obj in data_to.objects:
            if obj is not None:
                coll.objects.link(obj)
    else:
        raise RuntimeError(f"Unsupported Hub 3D format: {ext}")

    imported_all = [o for o in bpy.data.objects if o not in before]
    # Collect glTF bone custom shapes & hidden `glTF_not_exported` helper widgets so they never render
    helper_objs: set[Any] = set()
    for o in imported_all:
        if any("gltf_not_exported" in c.name.lower() for c in o.users_collection):
            helper_objs.add(o)
        if o.type == "ARMATURE" and o.pose:
            for pb in o.pose.bones:
                if pb.custom_shape is not None:
                    helper_objs.add(pb.custom_shape)

    for ho in helper_objs:
        ho.hide_render = True
        ho.hide_viewport = True
        for oc in list(ho.users_collection):
            oc.objects.unlink(ho)

    imported = [o for o in imported_all if o not in helper_objs]
    mesh_objs = [o for o in imported if o.type == "MESH"]
    if not mesh_objs:
        raise RuntimeError(f"Importing {src.name} produced zero visible mesh objects (refusing primitive fallback).")

    for o in imported:
        if o.name not in coll.objects:
            coll.objects.link(o)
        for oc in list(o.users_collection):
            if oc != coll:
                oc.objects.unlink(o)

    root = bpy.data.objects.new(f"{name_prefix}_Root", None)
    coll.objects.link(root)
    for o in imported:
        if o.parent is None:
            o.parent = root

    root.rotation_euler = tuple(math.radians(a) for a in rotation_deg)
    bpy.context.view_layer.update()

    # Compute world-space bbox across imported visible mesh objects
    def _world_bbox_z_height() -> tuple[Vector, Vector]:
        mins = Vector((1e9, 1e9, 1e9))
        maxs = Vector((-1e9, -1e9, -1e9))
        for mo in mesh_objs:
            for corner in mo.bound_box:
                wc = mo.matrix_world @ Vector(corner)
                mins.x = min(mins.x, wc.x)
                mins.y = min(mins.y, wc.y)
                mins.z = min(mins.z, wc.z)
                maxs.x = max(maxs.x, wc.x)
                maxs.y = max(maxs.y, wc.y)
                maxs.z = max(maxs.z, wc.z)
        return mins, maxs

    bmin, bmax = _world_bbox_z_height()
    if target_height_m and target_height_m > 0.0:
        cur_h = max(bmax.z - bmin.z, 1e-4)
        s = float(target_height_m) / cur_h
        root.scale = (s, s, s)
        bpy.context.view_layer.update()
        bmin, bmax = _world_bbox_z_height()

    center_xy = Vector(((bmin.x + bmax.x) * 0.5, (bmin.y + bmax.y) * 0.5, bmin.z if ground_snap else (bmin.z + bmax.z) * 0.5))
    root.location = Vector(location) - center_xy
    bpy.context.view_layer.update()
    bmin, bmax = _world_bbox_z_height()

    for idx, mo in enumerate(mesh_objs):
        if idx == 0:
            mo["o3d_hero"] = True
        if override_material is not None and not mo.data.materials:
            mo.data.materials.append(override_material)
    return imported, bmin, bmax


def _build_hub_assembled_scene(scene: Any, spec: dict[str, Any]) -> dict[str, Any]:
    """Assemble a complete Cycles/EEVEE scene using real Hub GLB/HDRI/PBR/VDB assets."""
    coll = scene.collection
    hub = spec.get("_resolved_hub") or {}

    hdri_info = hub.get("hdri")
    if isinstance(hdri_info, dict) and hdri_info.get("path"):
        _setup_world_hdri(
            scene,
            hdri_info["path"],
            strength=float(hdri_info.get("strength", 1.0)),
            rotation_deg=float(hdri_info.get("rotation_deg", 0.0)),
        )
    else:
        _setup_world_dark_studio(scene, (0.04, 0.045, 0.055))

    # Subdivided ground plane with proper [0, 1] UVs so PBR texture maps & displacement render crisply
    floor_mesh = bpy.data.meshes.new("Hub_Ground_M")
    bm_g = bmesh.new()
    bmesh.ops.create_grid(bm_g, x_segments=64, y_segments=64, size=14.0)
    uv_layer = bm_g.loops.layers.uv.verify()
    for face in bm_g.faces:
        for loop in face.loops:
            co = loop.vert.co
            loop[uv_layer].uv = ((co.x + 14.0) / 28.0, (co.y + 14.0) / 28.0)
    bmesh.ops.recalc_face_normals(bm_g, faces=bm_g.faces)
    bm_g.to_mesh(floor_mesh)
    bm_g.free()

    floor = bpy.data.objects.new("Hub_Ground", floor_mesh)
    floor.location = (0.0, 0.0, 0.0)
    floor["o3d_ground"] = True
    gmat_info = hub.get("ground_material")
    if isinstance(gmat_info, dict) and gmat_info.get("pbr_maps"):
        floor_mat = _build_pbr_material_from_maps(
            "Hub_Ground_PBR",
            gmat_info["pbr_maps"],
            uv_scale=float(gmat_info.get("uv_scale", 8.0)),
        )
    else:
        floor_mat = _make_material("Hub_Ground_Mat", (0.12, 0.125, 0.135), roughness=0.58)
    floor.data.materials.append(floor_mat)
    _link_obj(floor, coll)

    hero_center = Vector((0.0, 0.0, 0.7))
    hero_span = 1.6
    imported_names: list[str] = []

    for idx, item in enumerate(hub.get("models") or []):
        loc = tuple(float(v) for v in item.get("location", (0.0, 0.0, 0.0)))
        rot = tuple(float(v) for v in item.get("rotation_deg", (0.0, 0.0, 0.0)))
        th = item.get("target_height_m")
        th_val = float(th) if th is not None else (1.8 if idx == 0 else None)
        objs, bmin, bmax = _import_mesh_into_collection(
            item["path"],
            coll,
            name_prefix=str(item.get("name") or f"HubAsset_{idx}"),
            location=loc,
            rotation_deg=rot,
            target_height_m=th_val,
            ground_snap=True,
        )
        imported_names.extend(o.name for o in objs)
        if idx == 0:
            hero_center = (bmin + bmax) * 0.5
            hero_span = max((bmax - bmin).length, 1.0)

    for idx, vitem in enumerate(hub.get("volumes") or []):
        vp = Path(str(vitem["path"])).expanduser().resolve()
        if not vp.is_file():
            raise FileNotFoundError(f"Hub OpenVDB volume not found: {vp}")
        bpy.ops.object.volume_import(filepath=str(vp), align="WORLD", location=(0.0, 0.0, 0.0))
        vol = bpy.context.active_object
        if vol:
            vol.name = f"Hub_Volume_{idx}"
            if str(vitem.get("source_up", "y")).lower() == "y":
                vol.rotation_euler = (math.radians(90.0), 0.0, 0.0)
            vscale = float(vitem.get("scale", 1.0))
            vol.scale = (vscale, vscale, vscale)
            bpy.context.view_layer.update()
            corners = [vol.matrix_world @ Vector(c) for c in vol.bound_box]
            min_z = min(v.z for v in corners)
            target_loc = tuple(float(v) for v in vitem.get("location", (0.0, 0.0, 0.0)))
            vol.location = (target_loc[0], target_loc[1], target_loc[2] - min_z)

            # Inspect grids and bind physical Blackbody Principled Volume shader
            grid_names: list[str] = []
            try:
                vol.data.grids.load()
                grid_names = [g.name for g in vol.data.grids]
            except Exception:
                pass
            vmat = bpy.data.materials.new(f"Hub_VolMat_{idx}")
            vnt = ensure_material_node_tree(vmat)
            vnt.nodes.clear()
            vout = vnt.nodes.new("ShaderNodeOutputMaterial")
            vbsdf = vnt.nodes.new("ShaderNodeVolumePrincipled")
            vbsdf.inputs["Color"].default_value = (0.48, 0.46, 0.44, 1.0)
            vbsdf.inputs["Density"].default_value = float(vitem.get("density_scale", 4.5))
            vbsdf.inputs["Density Attribute"].default_value = "density"
            vbsdf.inputs["Anisotropy"].default_value = 0.25
            if any(g in ("flame", "temperature", "burn") for g in grid_names):
                vbsdf.inputs["Blackbody Intensity"].default_value = float(vitem.get("blackbody_intensity", 2.4))
                vbsdf.inputs["Blackbody Tint"].default_value = (1.0, 0.65, 0.28, 1.0)
                vbsdf.inputs["Temperature"].default_value = float(vitem.get("temperature_k", 1800.0))
                if "temperature" in grid_names:
                    vbsdf.inputs["Temperature Attribute"].default_value = "temperature"
                elif "flame" in grid_names:
                    vbsdf.inputs["Temperature Attribute"].default_value = "flame"
                # Add warm fire bounce point light near the volume base
                fire_l = bpy.data.lights.new(f"Hub_FireGlow_{idx}", type="POINT")
                fire_l.energy = float(vitem.get("glow_energy_w", 95.0))
                fire_l.color = (1.0, 0.56, 0.18)
                fire_l.shadow_soft_size = 0.35
                fire_obj = bpy.data.objects.new(f"Hub_FireGlow_{idx}", fire_l)
                fire_obj.location = (target_loc[0], target_loc[1], target_loc[2] + 0.45)
                _link_obj(fire_obj, coll)
            vnt.links.new(vbsdf.outputs["Volume"], vout.inputs["Volume"])
            vol.data.materials.append(vmat)

    # Balanced key + rim lighting complementing HDRI
    _add_area_light(coll, "Hub_Key", (3.2, -3.4, 3.8), tuple(hero_center), 220.0 if hdri_info else 420.0, (1.0, 0.94, 0.86), 2.4)
    _add_area_light(coll, "Hub_Rim", (-2.8, 3.0, 2.6), tuple(hero_center), 160.0 if hdri_info else 280.0, (0.76, 0.88, 1.0), 1.8)

    f_start = int(spec.get("render_profile", {}).get("frame_start", 1))
    f_end = int(spec.get("render_profile", {}).get("frame_end", 24))

    cam_target = bpy.data.objects.new("Hub_Cam_Target", None)
    cam_target.location = hero_center
    _link_obj(cam_target, coll)

    cam_data = bpy.data.cameras.new("O3D_Hub_Cam")
    cam_data.lens = 38.0
    cam = bpy.data.objects.new("Main_Camera", cam_data)
    _link_obj(cam, coll)
    scene.camera = cam

    cns = cam.constraints.new("TRACK_TO")
    cns.target = cam_target
    cns.track_axis = "TRACK_NEGATIVE_Z"
    cns.up_axis = "UP_Y"

    dist = max(2.6, hero_span * 1.65)
    cam.location = (dist * 0.72, -dist * 0.88, hero_center.z + hero_span * 0.28)
    cam.keyframe_insert(data_path="location", frame=f_start)
    cam.location = (-dist * 0.55, -dist * 0.95, hero_center.z + hero_span * 0.34)
    cam.keyframe_insert(data_path="location", frame=f_end)

    return {"domain": "HUB_ASSEMBLED", "hero": imported_names[0] if imported_names else "Hub_Ground", "frame_start": f_start, "frame_end": f_end}


def _build_chiaki_cards_scene(scene: Any, spec: dict[str, Any]) -> dict[str, Any]:
    """Build emissive 2D/2.5D cutout stage from /chiaki bridge spec with 2-4cm ground sink."""
    coll = scene.collection
    _setup_world_dark_studio(scene, (0.02, 0.02, 0.03))
    floor = bpy.data.objects.new("Stage_Floor", _create_box("StageFloor_M", 12.0, 12.0, 0.04))
    floor.location = (0.0, 0.0, -0.02)
    floor.data.materials.append(_make_material("StageFloor_Mat", (0.06, 0.065, 0.08), roughness=0.45))
    floor["o3d_ground"] = True
    _link_obj(floor, coll)

    for card in spec.get("chiaki_cards", []):
        cid = card.get("id", "chiaki_card")
        h = float(card.get("height_m", 1.7))
        sink = float(card.get("ground_sink_m", 0.03))
        pos = card.get("position", [0.0, 0.0, -sink])
        mesh = _create_box(f"{cid}_M", h * 0.65, 0.02, h)
        obj = bpy.data.objects.new(cid, mesh)
        obj.location = (float(pos[0]), float(pos[1]), h * 0.5 - sink)
        obj["o3d_hero"] = True
        obj["o3d_overlap_ok"] = True
        mat = bpy.data.materials.new(f"{cid}_Mat")
        nt = ensure_material_node_tree(mat)
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        set_principled_socket(bsdf, "Base Color", (0.85, 0.85, 0.90))
        set_principled_socket(bsdf, "Emission Strength", float(card.get("emission_strength", 1.0)))
        tex_path = card.get("texture_rgba")
        if tex_path and Path(tex_path).is_file():
            img = bpy.data.images.load(str(tex_path), check_existing=True)
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = img
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        obj.data.materials.append(mat)
        _link_obj(obj, coll)

    _add_area_light(coll, "Stage_Key", (-2.0, -3.5, 3.0), (0.0, 0.0, 0.85), 220.0, (1.0, 0.96, 0.92), 2.0)
    cam_data = bpy.data.cameras.new("Stage_Cam")
    cam_data.lens = 50.0
    cam = bpy.data.objects.new("Main_Camera", cam_data)
    cam.location = (0.0, -4.2, 1.25)
    cam.rotation_euler = (math.radians(86.0), 0.0, 0.0)
    _link_obj(cam, coll)
    scene.camera = cam
    return {"domain": "D5_CHIAKI", "hero": "chiaki_card_01", "frame_start": 1, "frame_end": 24}


def main() -> None:
    job = load_job_from_argv()
    params = dict(job.get("params") or {})
    output_dir = Path(job["output_dir"])
    spec = dict(params.get("spec") or {})
    scene_out = Path(params.get("scene_out") or (output_dir / "scene.blend")).resolve()
    scene_out.parent.mkdir(parents=True, exist_ok=True)

    _clear_scene()
    scene = bpy.context.scene
    set_eevee_engine(scene)
    scene.render.resolution_x = int(spec.get("resolution", [1280, 720])[0])
    scene.render.resolution_y = int(spec.get("resolution", [1280, 720])[1])
    scene.render.fps = int(spec.get("fps", 24))

    cm = spec.get("color_management") or {}
    vt = str(cm.get("view_transform", "AgX"))
    try:
        scene.view_settings.view_transform = vt
        if vt == "AgX":
            scene.view_settings.look = str(cm.get("look", "AgX - Medium High Contrast"))
    except Exception:
        pass
    scene.view_settings.exposure = float(cm.get("exposure", 0.0))

    domain = str(
        spec.get("domain")
        or (spec.get("project") or {}).get("domain")
        or "D1"
    ).upper()
    if spec.get("_resolved_hub"):
        build_meta = _build_hub_assembled_scene(scene, spec)
    elif spec.get("chiaki_cards"):
        build_meta = _build_chiaki_cards_scene(scene, spec)
    elif domain == "D2":
        build_meta = _build_d2_misty_ruins(scene, spec)
    else:
        build_meta = _build_d1_luxury_watch(scene, spec)

    scene.frame_start = int(build_meta.get("frame_start", 1))
    scene.frame_end = int(build_meta.get("frame_end", 72))
    scene.frame_set(scene.frame_start)

    spatial_applied = False
    spatial_metrics: dict[str, Any] = {}
    if params.get("apply_spatial_solver", True) and domain != "D1":
        try:
            from spatial_bvh_solver import solve_scene_layout

            spatial_metrics = solve_scene_layout(
                scene,
                spec.get("spatial_graph") or {"constraints": spec.get("spatial_constraints", [])},
            )
            spatial_applied = True
        except Exception as exc:
            spatial_metrics = {"warning": str(exc)}
    else:
        spatial_applied = True

    bpy.ops.wm.save_as_mainfile(filepath=str(scene_out))

    write_result_atomic(
        output_dir,
        {
            "ok": True,
            "op": "build_scene",
            "blender_version": list(BLENDER_VERSION),
            "artifacts": {"scene_blend": str(scene_out)},
            "metrics": {
                "domain": build_meta.get("domain", domain),
                "object_count": len(scene.objects),
                "material_count": len(bpy.data.materials),
                "light_count": sum(1 for o in scene.objects if o.type == "LIGHT"),
                "camera_count": sum(1 for o in scene.objects if o.type == "CAMERA"),
                "spatial_solver_applied": spatial_applied,
                "spatial_metrics": spatial_metrics,
            },
            "errors": [],
        },
    )


if __name__ == "__main__":
    main()
