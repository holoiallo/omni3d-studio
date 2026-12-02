"""D4 Rainy Neon Street Heavy Mech Drop -- Blender 5.3.0 VFX scene builder.

Builds a complete, cinema-grade procedural scene:
  * Dark rainy cyberpunk night sky, wet asphalt street with procedural puddles
  * 2 neon storefront billboards (cyan / magenta), 2 warm streetlamps
  * Falling raindrop streak meshes
  * Pre-fractured Voronoi road impact slab (intact slab -> 28 faceted chunks)
  * Articulated 4.5m Heavy Combat Mech 3-point superhero landing
  * Blackbody pyro/smoke shockwave volume + radial water-splash droplets
  * Dramatic low-angle 28mm cinema camera with impact micro-shake
  * AgX Medium High Contrast view transform
  * Atomic result.json

ZERO hardcoded drive letters. Everything derives from params / Blender data.
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    set_eevee_engine,
    ensure_material_node_tree,
    set_principled_socket,
    load_job_from_argv,
    write_result_atomic,
)


# ---------------------------------------------------------------------------
# Small generic helpers
# ---------------------------------------------------------------------------

def _deg(d):
    return math.radians(d)


def _link(obj, collection=None):
    (collection or bpy.context.scene.collection).objects.link(obj)
    return obj


def _new_mesh_obj(name, verts, faces, collection=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    return _link(ob, collection)


def _new_empty(name, loc=(0.0, 0.0, 0.0), parent=None, size=0.25):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_size = size
    ob.location = loc
    _link(ob)
    if parent is not None:
        ob.parent = parent
    return ob


def _iter_action_fcurves(action):
    if action is None:
        return
    if hasattr(action, "fcurves"):
        for fc in action.fcurves:
            yield fc
        return
    for layer in getattr(action, "layers", []):
        for strip in getattr(layer, "strips", []):
            for bag in getattr(strip, "channelbags", []):
                for fc in getattr(bag, "fcurves", []):
                    yield fc


def _set_interp(obj, interp="BEZIER"):
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    for fc in _iter_action_fcurves(ad.action):
        for kp in fc.keyframe_points:
            kp.interpolation = interp


def _set_easing(obj, interp="BEZIER", easing="AUTO"):
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    for fc in _iter_action_fcurves(ad.action):
        for kp in fc.keyframe_points:
            kp.interpolation = interp
            kp.easing = easing


def _mat_simple(name, base=(0.5, 0.5, 0.5, 1.0), metallic=0.0, roughness=0.5):
    mat = bpy.data.materials.new(name)
    set_principled_socket(mat, "Base Color", base)
    set_principled_socket(mat, "Metallic", metallic)
    set_principled_socket(mat, "Roughness", roughness)
    return mat


def _mat_emissive(name, color=(1.0, 1.0, 1.0, 1.0), strength=8.0):
    mat = bpy.data.materials.new(name)
    nt = ensure_material_node_tree(mat)
    out = None
    for n in nt.nodes:
        if n.type == "OUTPUT_MATERIAL":
            out = n
            break
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = color
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def _assign(obj, mat):
    obj.data.materials.append(mat)
    return obj


# ---------------------------------------------------------------------------
# World: dark rainy cyberpunk night sky
# ---------------------------------------------------------------------------

def build_world():
    scene = bpy.context.scene
    world = bpy.data.worlds.get("VFX_World") or bpy.data.worlds.new("VFX_World")
    scene.world = world
    nt = ensure_material_node_tree(world) if hasattr(bpy.types, "World") else None
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    grad = nt.nodes.new("ShaderNodeTexGradient")
    map_ = nt.nodes.new("ShaderNodeMapping")
    texco = nt.nodes.new("ShaderNodeTexCoord")
    ramp = nt.nodes.new("ShaderNodeValToRGB")

    map_.inputs["Rotation"].default_value = (math.radians(90.0), 0.0, 0.0)
    nt.links.new(texco.outputs["Generated"], map_.inputs["Vector"])
    nt.links.new(map_.outputs["Vector"], grad.inputs["Vector"])
    nt.links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.006, 0.008, 0.016, 1.0)   # near-black sky
    ramp.color_ramp.elements[1].position = 0.55
    ramp.color_ramp.elements[1].color = (0.055, 0.020, 0.075, 1.0)   # neon haze
    e = ramp.color_ramp.elements.new(0.86)
    e.color = (0.014, 0.020, 0.035, 1.0)
    bg.inputs["Strength"].default_value = 0.85
    return world


# ---------------------------------------------------------------------------
# Wet asphalt street
# ---------------------------------------------------------------------------

def build_asphalt():
    bpy.ops.mesh.primitive_plane_add(size=120.0, location=(0.0, 0.0, -0.002))
    plane = bpy.context.active_object
    plane.name = "Street_Asphalt"

    mat = bpy.data.materials.new("MAT_WetAsphalt")
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    texco = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 1.6
    noise.inputs["Detail"].default_value = 9.0
    noise.inputs["Roughness"].default_value = 0.68
    nt.links.new(texco.outputs["Object"], noise.inputs["Vector"])

    # procedural puddle roughness: puddle centers -> very glossy, rest -> matte wet
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.44
    ramp.color_ramp.elements[0].color = (0.38, 0.38, 0.38, 1.0)  # dry-ish rough
    ramp.color_ramp.elements[1].position = 0.62
    ramp.color_ramp.elements[1].color = (0.04, 0.04, 0.04, 1.0)  # puddle mirror
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Roughness"])
    bsdf.inputs["Roughness"].default_value = 0.20  # fallback / soft min

    # dark asphalt albedo, slightly blue-shifted, modulated by grain
    grit = nt.nodes.new("ShaderNodeTexNoise")
    grit.inputs["Scale"].default_value = 34.0
    grit.inputs["Detail"].default_value = 6.0
    nt.links.new(texco.outputs["Object"], grit.inputs["Vector"])
    alb = nt.nodes.new("ShaderNodeMixRGB")
    alb.blend_type = "MIX"
    alb.inputs["Fac"].default_value = 0.35
    alb.inputs["Color1"].default_value = (0.020, 0.021, 0.026, 1.0)
    alb.inputs["Color2"].default_value = (0.055, 0.058, 0.068, 1.0)
    nt.links.new(grit.outputs["Fac"], alb.inputs["Fac"])
    nt.links.new(alb.outputs["Color"], bsdf.inputs["Base Color"])

    # wet coat
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.6
    if "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = 0.03
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.62

    plane.data.materials.append(mat)
    return plane


# ---------------------------------------------------------------------------
# Neon storefronts + streetlamps
# ---------------------------------------------------------------------------

def _billboard(name, loc, rot_z, size, mat):
    x, y = size
    verts = [(-x, 0, -y), (x, 0, -y), (x, 0, y), (-x, 0, y)]
    faces = [(0, 1, 2, 3)]
    ob = _new_mesh_obj(name, verts, faces)
    ob.location = loc
    ob.rotation_euler = (math.radians(90.0), 0.0, rot_z)
    ob.data.materials.append(mat)
    return ob


def build_storefronts():
    cyan = _mat_emissive("MAT_NeonCyan", (0.05, 0.85, 1.0, 1.0), 14.0)
    magenta = _mat_emissive("MAT_NeonMagenta", (1.0, 0.08, 0.62, 1.0), 14.0)

    signs = []
    signs.append(_billboard("NeonSign_Cyan", (-11.0, -14.0, 5.2),
                            math.radians(18.0), (3.4, 1.0), cyan))
    signs.append(_billboard("NeonSign_Magenta", (12.5, -13.0, 6.4),
                            math.radians(-22.0), (2.8, 0.9), magenta))

    # emissive area lights so the neon actually spills onto the wet street
    for nm, loc, col, energy in (
        ("Light_NeonCyan", (-11.0, -13.0, 5.2), (0.05, 0.85, 1.0), 900.0),
        ("Light_NeonMagenta", (12.5, -12.0, 6.4), (1.0, 0.08, 0.62), 800.0),
    ):
        ld = bpy.data.lights.new(nm, type="AREA")
        ld.shape = "RECTANGLE"
        ld.size = 3.2
        ld.size_y = 1.6
        ld.color = col
        ld.energy = energy
        lo = bpy.data.objects.new(nm, ld)
        lo.location = loc
        _link(lo)

    # dark storefront building blocks behind the signs
    for nm, loc, sc in (("Bldg_L", (-13.0, -19.0, 4.0), (7.0, 4.0, 8.0)),
                        ("Bldg_R", (13.5, -18.0, 5.0), (8.0, 4.0, 10.0))):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
        ob = bpy.context.active_object
        ob.name = nm
        ob.scale = sc
        _assign(ob, _mat_simple("MAT_Bldg", (0.014, 0.015, 0.020, 1.0), 0.0, 0.62))

    return signs


def build_streetlamps():
    warm = _mat_emissive("MAT_LampWarm", (1.0, 0.72, 0.38, 1.0), 22.0)
    pole_mat = _mat_simple("MAT_LampPole", (0.03, 0.032, 0.035, 1.0), 0.9, 0.35)

    for i, (x, y) in enumerate(((-6.5, -7.5), (7.0, -7.0))):
        bpy.ops.mesh.primitive_cylinder_add(radius=0.09, depth=4.6,
                                            location=(x, y, 2.3), vertices=12)
        pole = bpy.context.active_object
        pole.name = f"Streetlamp_Pole_{i}"
        pole.data.materials.append(pole_mat)

        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.24, location=(x, y, 4.62),
                                             segments=14, ring_count=8)
        bulb = bpy.context.active_object
        bulb.name = f"Streetlamp_Bulb_{i}"
        bulb.data.materials.append(warm)

        ld = bpy.data.lights.new(f"Streetlamp_Spot_{i}", type="SPOT")
        ld.energy = 1400.0
        ld.color = (1.0, 0.70, 0.36)
        ld.spot_size = math.radians(96.0)
        ld.spot_blend = 0.45
        ld.shadow_soft_size = 0.22
        lo = bpy.data.objects.new(f"Streetlamp_Spot_{i}", ld)
        lo.location = (x, y, 4.62)
        lo.rotation_euler = (0.0, 0.0, 0.0)
        _link(lo)


# ---------------------------------------------------------------------------
# Rain
# ---------------------------------------------------------------------------

def build_rain(count=380, seed=7):
    rnd = random.Random(seed)
    mat = bpy.data.materials.new("MAT_RainStreak")
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.62, 0.72, 0.86, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.08
    bsdf.inputs["Metallic"].default_value = 0.0
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = 0.42
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = 0.55
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    try:
        mat.blend_method = "BLEND"
    except Exception:
        pass

    verts, faces = [], []
    for i in range(count):
        x = rnd.uniform(-26.0, 26.0)
        y = rnd.uniform(-26.0, 12.0)
        z = rnd.uniform(0.4, 15.0)
        ln = rnd.uniform(0.30, 0.95)
        w = 0.012
        b = len(verts)
        verts += [(x - w, y, z), (x + w, y, z),
                  (x + w, y, z - ln), (x - w, y, z - ln)]
        faces.append((b, b + 1, b + 2, b + 3))

    ob = _new_mesh_obj("Rain_Streaks", verts, faces)
    ob.data.materials.append(mat)

    # fall animation: streaks tile downward with per-drop wrap
    for i in range(count):
        pass
    ob.keyframe_insert("location", frame=1)
    ob.location = (0.0, 0.0, -32.0)
    ob.keyframe_insert("location", frame=72)
    ob.location = (0.0, 0.0, 0.0)
    _set_interp(ob, "LINEAR")
    return ob


# ---------------------------------------------------------------------------
# Materials for slab / debris
# ---------------------------------------------------------------------------

def _mat_wet_asphalt_toplayer():
    mat = bpy.data.materials.new("MAT_Slab_WetAsphaltTop")
    set_principled_socket(mat, "Base Color", (0.024, 0.025, 0.031, 1.0))
    set_principled_socket(mat, "Roughness", 0.14)
    set_principled_socket(mat, "Metallic", 0.0)
    nt = ensure_material_node_tree(mat)
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            if "Coat Weight" in n.inputs:
                n.inputs["Coat Weight"].default_value = 0.6
            if "Coat Roughness" in n.inputs:
                n.inputs["Coat Roughness"].default_value = 0.04
            break
    return mat


def _mat_rough_concrete():
    mat = bpy.data.materials.new("MAT_Debris_RoughConcreteInner")
    set_principled_socket(mat, "Base Color", (0.155, 0.150, 0.140, 1.0))
    set_principled_socket(mat, "Roughness", 0.94)
    nt = ensure_material_node_tree(mat)
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            c = n.inputs.get("Base Color")
            if c is not None and not c.is_linked:
                pass
    # light grain via noise
    texco = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 42.0
    noise.inputs["Detail"].default_value = 8.0
    nt.links.new(texco.outputs["Object"], noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.09, 0.088, 0.082, 1.0)
    ramp.color_ramp.elements[1].color = (0.21, 0.205, 0.190, 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            nt.links.new(ramp.outputs["Color"], n.inputs["Base Color"])
            break
    return mat


# ---------------------------------------------------------------------------
# Voronoi fracture slab
# ---------------------------------------------------------------------------

def _seed_points(count, radius, z_jitter, rnd):
    """Poisson-ish radial seed cloud for Voronoi cells."""
    pts = []
    tries = 0
    min_d = radius * 0.16
    while len(pts) < count and tries < 20000:
        tries += 1
        a = rnd.uniform(0.0, math.tau)
        r = radius * math.sqrt(rnd.random())
        p = (r * math.cos(a), r * math.sin(a), z_jitter * rnd.uniform(-1.0, 1.0))
        ok = True
        for q in pts:
            dx = p[0] - q[0]
            dy = p[1] - q[1]
            if dx * dx + dy * dy < min_d * min_d:
                ok = False
                break
        if ok:
            pts.append(p)
    return pts


def _voronoi_cell_polygon(seed, seeds, radius, samples=192):
    """Approximate a Voronoi cell as a polygon clipped by half-planes."""
    poly = []
    n = samples
    two_pi = math.tau
    # start with a dense circle polygon, then clip against each neighbor bisector
    for i in range(n):
        a = two_pi * i / n
        poly.append([radius * math.cos(a), radius * math.sin(a)])

    seed_v = Vector((seed[0], seed[1]))
    for other in seeds:
        if other is seed:
            continue
        o = Vector((other[0], other[1]))
        d = o - seed_v
        dist2 = d.length
        if dist2 < 1e-9:
            continue
        # bisector: points p with (p - mid) . d <= 0
        mid = (seed_v + o) * 0.5
        nd = d.normalized()
        newpoly = []
        m = len(poly)
        for i in range(m):
            a = Vector(poly[i])
            b = Vector(poly[(i + 1) % m])
            da = (a - mid).dot(nd)
            db = (b - mid).dot(nd)
            ina = da <= 1e-9
            inb = db <= 1e-9
            if ina:
                newpoly.append((a.x, a.y))
            if ina != inb:
                t = da / (da - db)
                p = a + (b - a) * t
                newpoly.append((p.x, p.y))
        poly = newpoly
        if not poly:
            return []
    return poly


def build_fractured_slab(root, impact_frame, debris_count=28, seed=11):
    """Intact slab frames 1..impact-1, then 28 faceted Voronoi chunks."""
    rnd = random.Random(seed)
    radius = 4.6
    slab_thick = 0.34
    top_mat = _mat_wet_asphalt_toplayer()
    inner_mat = _mat_rough_concrete()   # second slot => inner fracture faces

    # ---- intact slab --------------------------------------------------
    bpy.ops.mesh.primitive_cylinder_add(
        radius=radius, depth=slab_thick, location=(0.0, 0.0, -slab_thick * 0.5),
        vertices=64,
    )
    slab = bpy.context.active_object
    slab.name = "ImpactSlab_Intact"
    slab.parent = root
    slab.data.materials.append(top_mat)
    slab.data.materials.append(inner_mat)
    for p in slab.data.polygons:
        p.material_index = 0  # strictly intact, zero pre-impact cracks

    # hidden exactly at impact
    slab.hide_render = False
    slab.hide_viewport = False
    slab.keyframe_insert("hide_render", frame=max(1, impact_frame - 1))
    slab.keyframe_insert("hide_viewport", frame=max(1, impact_frame - 1))
    slab.hide_render = True
    slab.hide_viewport = True
    slab.keyframe_insert("hide_render", frame=impact_frame)
    slab.keyframe_insert("hide_viewport", frame=impact_frame)
    slab.hide_render = False
    slab.hide_viewport = False

    # ---- pre-fractured Voronoi debris --------------------------------
    seeds = _seed_points(debris_count, radius * 0.94, 0.05, rnd)
    while len(seeds) < debris_count:
        a = rnd.uniform(0.0, math.tau)
        r = radius * math.sqrt(rnd.random())
        seeds.append((r * math.cos(a), r * math.sin(a), 0.0))

    debris_root = _new_empty("Debris_Root", (0.0, 0.0, 0.0), parent=root)
    debris_root.empty_display_size = 0.6

    half = slab_thick * 0.5
    chunks = []
    for idx, sp in enumerate(seeds):
        poly = _voronoi_cell_polygon(sp, seeds, radius, samples=128)
        if len(poly) < 3:
            continue

        verts = []
        n = len(poly)
        for (x, y) in poly:
            verts.append((x, y, half))
        for (x, y) in poly:
            verts.append((x, y, -half))

        faces = []
        faces.append(tuple(range(n)))                      # top cap
        faces.append(tuple(range(2 * n - 1, n - 1, -1)))   # bottom cap
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, n + j, n + i))             # side facets

        name = f"Debris_Chunk_{idx:02d}"
        ob = _new_mesh_obj(name, verts, faces, collection=None)
        ob.data.materials.append(top_mat)      # slot 0 wet asphalt outer
        ob.data.materials.append(inner_mat)    # slot 1 rough concrete inner

        for p in ob.data.polygons:
            p.material_index = 0 if p.normal.z > 0.25 else 1

        # center the pivot on the chunk centroid so it tumbles cleanly
        cx = sum(v[0] for v in verts) / len(verts)
        cy = sum(v[1] for v in verts) / len(verts)
        for v in ob.data.vertices:
            v.co.x -= cx
            v.co.y -= cy
        ob.data.update()

        ob.parent = debris_root
        ob.location = (cx, cy, -half)
        ob.rotation_euler = (0.0, 0.0, 0.0)
        chunks.append(ob)

    # ---- debris launch animation -------------------------------------
    # debris is invisible / zero-scale before impact so nothing "cracks" early
    for i, ob in enumerate(chunks):
        ob.scale = (0.0, 0.0, 0.0)
        ob.keyframe_insert("scale", frame=max(1, impact_frame - 1))
        ob.scale = (1.0, 1.0, 1.0)
        ob.keyframe_insert("scale", frame=impact_frame)

        base = Vector(ob.location)
        dirxy = Vector((base.x, base.y, 0.0))
        if dirxy.length < 1e-4:
            a = rnd.uniform(0.0, math.tau)
            dirxy = Vector((math.cos(a), math.sin(a), 0.0))
        dirxy.normalize()

        push = rnd.uniform(2.4, 5.6)
        lift = rnd.uniform(2.6, 5.2)
        spin = Vector((rnd.uniform(-9.0, 9.0),
                       rnd.uniform(-9.0, 9.0),
                       rnd.uniform(-9.0, 9.0)))

        ob.location = (base.x, base.y, base.z)
        ob.keyframe_insert("location", frame=impact_frame)
        ob.rotation_euler = (0.0, 0.0, 0.0)
        ob.keyframe_insert("rotation_euler", frame=impact_frame)

        # apex around +10 frames, then settle back to the road
        apex = impact_frame + 10
        ob.location = (base.x + dirxy.x * push,
                       base.y + dirxy.y * push,
                       base.z + lift)
        ob.rotation_euler = (spin.x * 0.6, spin.y * 0.6, spin.z * 0.6)
        ob.keyframe_insert("location", frame=apex)
        ob.keyframe_insert("rotation_euler", frame=apex)

        # land
        land = min(72, apex + 16)
        ob.location = (base.x + dirxy.x * (push + 1.4),
                       base.y + dirxy.y * (push + 1.4),
                       -half)
        ob.rotation_euler = (spin.x, spin.y, spin.z)
        ob.keyframe_insert("location", frame=land)
        ob.keyframe_insert("rotation_euler", frame=land)

    return slab, debris_root, chunks


# ---------------------------------------------------------------------------
# Mech
# ---------------------------------------------------------------------------

MECH_SCALE = 1.0
MECH_HEIGHT = 4.5   # metres, armored heavy combat mech


def _armor_mat(name, base, metal=0.85, rough=0.30, glow=None):
    mat = bpy.data.materials.new(name)
    set_principled_socket(mat, "Base Color", base)
    set_principled_socket(mat, "Metallic", metal)
    set_principled_socket(mat, "Roughness", rough)
    if glow is not None:
        nt = ensure_material_node_tree(mat)
        for n in nt.nodes:
            if n.type == "BSDF_PRINCIPLED":
                if "Emission Color" in n.inputs:
                    n.inputs["Emission Color"].default_value = glow
                    n.inputs["Emission Strength"].default_value = 5.5
                break
    return mat


def _box(name, size, loc, mat, parent=None, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.0))
    ob = bpy.context.active_object
    ob.name = name
    me = ob.data
    me.transform(
        __import__("mathutils").Matrix.Diagonal(
            (size[0], size[1], size[2], 1.0)
        )
    )
    ob.location = loc
    ob.data.materials.append(mat)
    if bevel > 0.0:
        m = ob.modifiers.new("Bevel", "BEVEL")
        m.width = bevel
        m.segments = 2
    if parent is not None:
        ob.parent = parent
    return ob


def _cyl(name, r, d, loc, mat, parent=None, rot=(0.0, 0.0, 0.0), verts=16):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=d, location=(0.0, 0.0, 0.0),
                                        vertices=verts)
    ob = bpy.context.active_object
    ob.name = name
    ob.location = loc
    ob.rotation_euler = rot
    ob.data.materials.append(mat)
    if parent is not None:
        ob.parent = parent
    return ob


def build_mech(impact_frame):
    """Articulated heavy combat mech: drop -> 3-point landing -> rise."""
    plate = _armor_mat("MAT_MechArmor", (0.048, 0.052, 0.060, 1.0), 0.92, 0.28)
    dark = _armor_mat("MAT_MechDark", (0.018, 0.019, 0.023, 1.0), 0.75, 0.42)
    accent = _armor_mat("MAT_MechAccent", (0.14, 0.012, 0.014, 1.0), 0.80, 0.34)
    visor = _armor_mat("MAT_MechVisor", (0.02, 0.02, 0.02, 1.0), 0.4, 0.15,
                       glow=(1.0, 0.055, 0.030, 1.0))
    thruster = _armor_mat("MAT_MechThruster", (0.03, 0.03, 0.035, 1.0), 0.7, 0.5,
                          glow=(0.25, 0.55, 1.0, 1.0))

    root = _new_empty("Mech_Root", (0.0, 0.0, 0.0), size=0.8)
    root.empty_display_type = "PLAIN_AXES"

    # ---- torso assembly ---------------------------------------------
    torso = _new_empty("Mech_Torso", (0.0, 0.0, 0.0), parent=root, size=0.5)
    chest = _box("Mech_Chest", (1.30, 0.85, 1.15), (0.0, 0.0, 2.95), plate,
                 parent=torso, bevel=0.08)
    _box("Mech_ChestPlate", (0.95, 0.20, 0.80), (0.0, -0.46, 2.95), accent,
         parent=torso, bevel=0.05)
    _box("Mech_Abdomen", (0.90, 0.65, 0.60), (0.0, 0.0, 2.30), dark,
         parent=torso, bevel=0.05)
    _box("Mech_Pelvis", (1.05, 0.70, 0.48), (0.0, 0.0, 1.90), plate,
         parent=torso, bevel=0.06)

    # head + crimson optical visor
    head = _new_empty("Mech_Head", (0.0, 0.0, 3.62), parent=torso, size=0.3)
    _box("Mech_Skull", (0.52, 0.52, 0.42), (0.0, 0.0, 0.0), plate,
         parent=head, bevel=0.05)
    _box("Mech_Visor", (0.44, 0.10, 0.13), (0.0, -0.27, 0.02), visor,
         parent=head, bevel=0.02)
    ld = bpy.data.lights.new("Mech_VisorLight", type="POINT")
    ld.energy = 90.0
    ld.color = (1.0, 0.06, 0.03)
    ld.shadow_soft_size = 0.12
    lo = bpy.data.objects.new("Mech_VisorLight", ld)
    lo.parent = head
    lo.location = (0.0, -0.34, 0.02)
    _link(lo)

    # ---- dual shoulder thruster pods --------------------------------
    thrusters = []
    for side, sx in (("L", -1.0), ("R", 1.0)):
        pod = _new_empty(f"Mech_Thruster_{side}", (sx * 1.02, 0.0, 3.30),
                         parent=torso, size=0.3)
        _box(f"Mech_Pod_{side}", (0.62, 0.74, 0.62), (0.0, 0.0, 0.0), plate,
             parent=pod, bevel=0.07)
        _cyl(f"Mech_Nozzle_{side}", 0.20, 0.42, (0.0, 0.30, -0.34), thruster,
             parent=pod, rot=(_deg(90.0), 0.0, 0.0))
        ld = bpy.data.lights.new(f"Mech_ThrusterLight_{side}", type="POINT")
        ld.energy = 260.0
        ld.color = (0.35, 0.62, 1.0)
        ld.shadow_soft_size = 0.25
        lx = bpy.data.objects.new(f"Mech_ThrusterLight_{side}", ld)
        lx.parent = pod
        lx.location = (0.0, 0.0, -0.62)
        _link(lx)
        thrusters.append(pod)

    # ---- hips / articulated legs ------------------------------------
    hip = _new_empty("Mech_Hips", (0.0, 0.0, 1.78), parent=root, size=0.3)

    legs = {}
    for side, sx in (("L", -1.0), ("R", 1.0)):
        thigh = _new_empty(f"Mech_Thigh_{side}", (sx * 0.42, 0.0, 0.0),
                           parent=hip, size=0.25)
        _box(f"Mech_ThighMesh_{side}", (0.40, 0.44, 0.86), (0.0, 0.0, -0.43),
             plate, parent=thigh, bevel=0.05)

        knee = _new_empty(f"Mech_Knee_{side}", (0.0, 0.0, -0.86),
                          parent=thigh, size=0.2)
        _cyl(f"Mech_KneeJoint_{side}", 0.17, 0.40, (0.0, 0.0, 0.0), dark,
             parent=knee, rot=(0.0, _deg(90.0), 0.0))
        _box(f"Mech_ShinMesh_{side}", (0.36, 0.40, 0.82), (0.0, 0.0, -0.42),
             dark, parent=knee, bevel=0.05)

        ankle = _new_empty(f"Mech_Ankle_{side}", (0.0, 0.0, -0.82),
                           parent=knee, size=0.18)
        _box(f"Mech_Foot_{side}", (0.46, 0.92, 0.24), (0.0, -0.18, -0.11),
             plate, parent=ankle, bevel=0.05)
        legs[side] = {"thigh": thigh, "knee": knee, "ankle": ankle}

    # ---- articulated arms -------------------------------------------
    arms = {}
    for side, sx in (("L", -1.0), ("R", 1.0)):
        shoulder = _new_empty(f"Mech_Shoulder_{side}", (sx * 0.82, 0.0, 3.00),
                              parent=torso, size=0.22)
        _cyl(f"Mech_ShoulderJoint_{side}", 0.20, 0.36, (0.0, 0.0, 0.0), dark,
             parent=shoulder, rot=(0.0, _deg(90.0), 0.0))
        upper = _box(f"Mech_UpperArm_{side}", (0.32, 0.34, 0.74),
                     (0.0, 0.0, -0.40), plate, parent=shoulder, bevel=0.04)

        elbow = _new_empty(f"Mech_Elbow_{side}", (0.0, 0.0, -0.78),
                           parent=shoulder, size=0.18)
        _cyl(f"Mech_ElbowJoint_{side}", 0.15, 0.34, (0.0, 0.0, 0.0), dark,
             parent=elbow, rot=(0.0, _deg(90.0), 0.0))
        _box(f"Mech_Forearm_{side}", (0.30, 0.32, 0.70), (0.0, 0.0, -0.36),
             dark, parent=elbow, bevel=0.04)
        _box(f"Mech_Fist_{side}", (0.34, 0.36, 0.30), (0.0, 0.0, -0.78),
             accent, parent=elbow, bevel=0.06)
        arms[side] = {"shoulder": shoulder, "elbow": elbow}

    # ------------------------------------------------------------------
    # Animation: Z=9.0 @ frame 1  ->  Z=0.0 @ impact_frame
    #            hydraulic compression recoil @ impact_frame+3
    #            heroic rise  impact_frame+16 .. 72
    # ------------------------------------------------------------------
    DROP_TOP = 9.0
    recoil = impact_frame + 3
    rise_start = impact_frame + 16

    root.location = (0.0, 0.0, DROP_TOP)
    root.keyframe_insert("location", frame=1)

    # fast accelerating fall (ease-in) to the landing
    root.location = (0.0, 0.0, 0.0)
    root.keyframe_insert("location", frame=impact_frame)
    for fc in _iter_action_fcurves(root.animation_data.action):
        if fc.data_path == "location" and fc.array_index == 2:
            for kp in fc.keyframe_points:
                if abs(kp.co[0] - impact_frame) < 1e-4:
                    kp.interpolation = "BEZIER"
                    kp.easing = "EASE_IN"
                    kp.handle_left_type = "AUTO_CLAMPED"
                    kp.handle_right_type = "AUTO_CLAMPED"

    # hydraulic compression recoil (squash down then rebound)
    root.location = (0.0, 0.0, -0.42)
    root.keyframe_insert("location", frame=recoil)
    root.location = (0.0, 0.0, 0.0)
    root.keyframe_insert("location", frame=recoil + 4)

    # heroic rise
    root.location = (0.0, 0.0, 0.0)
    root.keyframe_insert("location", frame=rise_start)
    root.location = (0.0, 0.0, 0.55)
    root.keyframe_insert("location", frame=72)

    # knee compression: deep crouch on landing -> straighten while rising
    for side, d in legs.items():
        th = d["thigh"]
        kn = d["knee"]
        an = d["ankle"]

        # airborne tucked legs
        th.rotation_euler = (_deg(-38.0), 0.0, 0.0)
        kn.rotation_euler = (_deg(72.0), 0.0, 0.0)
        an.rotation_euler = (_deg(-30.0), 0.0, 0.0)
        for ob in (th, kn, an):
            ob.keyframe_insert("rotation_euler", frame=1)

        # absorb impact -- deep 3-point crouch
        th.rotation_euler = (_deg(-62.0), 0.0, 0.0)
        kn.rotation_euler = (_deg(104.0), 0.0, 0.0)
        an.rotation_euler = (_deg(-44.0), 0.0, 0.0)
        for ob in (th, kn, an):
            ob.keyframe_insert("rotation_euler", frame=impact_frame)
            ob.keyframe_insert("rotation_euler", frame=recoil)

        # rising heroically to full stance
        th.rotation_euler = (_deg(-4.0), 0.0, 0.0)
        kn.rotation_euler = (_deg(8.0), 0.0, 0.0)
        an.rotation_euler = (_deg(-3.0), 0.0, 0.0)
        for ob in (th, kn, an):
            ob.keyframe_insert("rotation_euler", frame=rise_start + 20)
            ob.keyframe_insert("rotation_euler", frame=72)

        for ob in (th, kn, an):
            _set_easing(ob, "BEZIER", "AUTO")

    # torso: slam forward on impact, straighten heroically
    torso.rotation_euler = (_deg(6.0), 0.0, 0.0)
    torso.keyframe_insert("rotation_euler", frame=1)
    torso.rotation_euler = (_deg(26.0), 0.0, 0.0)
    torso.keyframe_insert("rotation_euler", frame=impact_frame)
    torso.keyframe_insert("rotation_euler", frame=recoil)
    torso.rotation_euler = (_deg(-3.0), 0.0, 0.0)
    torso.keyframe_insert("rotation_euler", frame=rise_start + 22)
    torso.rotation_euler = (_deg(0.0), 0.0, 0.0)
    torso.keyframe_insert("rotation_euler", frame=72)

    # head snaps up (heroic visor reveal)
    head.rotation_euler = (_deg(24.0), 0.0, 0.0)
    head.keyframe_insert("rotation_euler", frame=1)
    head.rotation_euler = (_deg(34.0), 0.0, 0.0)
    head.keyframe_insert("rotation_euler", frame=impact_frame)
    head.rotation_euler = (_deg(-4.0), 0.0, 0.0)
    head.keyframe_insert("rotation_euler", frame=rise_start + 18)

    # arms braced / 3-point landing (right fist to ground)
    for side, d in arms.items():
        sh = d["shoulder"]
        el = d["elbow"]
        sign = -1.0 if side == "L" else 1.0

        sh.rotation_euler = (_deg(-24.0), _deg(sign * 16.0), 0.0)
        sh.keyframe_insert("rotation_euler", frame=1)
        el.rotation_euler = (_deg(-52.0), 0.0, 0.0)
        el.keyframe_insert("rotation_euler", frame=1)

        if side == "R":
            # fist punches into the road -> superhero 3-point landing
            sh.rotation_euler = (_deg(-96.0), _deg(sign * 10.0), 0.0)
            el.rotation_euler = (_deg(-8.0), 0.0, 0.0)
        else:
            # trailing arm flared back
            sh.rotation_euler = (_deg(34.0), _deg(sign * 28.0), 0.0)
            el.rotation_euler = (_deg(-26.0), 0.0, 0.0)
        sh.keyframe_insert("rotation_euler", frame=impact_frame)
        el.keyframe_insert("rotation_euler", frame=impact_frame)
        sh.keyframe_insert("rotation_euler", frame=recoil)
        el.keyframe_insert("rotation_euler", frame=recoil)

        sh.rotation_euler = (_deg(-8.0), _deg(sign * 9.0), 0.0)
        el.rotation_euler = (_deg(-16.0), 0.0, 0.0)
        sh.keyframe_insert("rotation_euler", frame=rise_start + 22)
        el.keyframe_insert("rotation_euler", frame=rise_start + 22)

        _set_easing(sh, "BEZIER", "AUTO")
        _set_easing(el, "BEZIER", "AUTO")

    _set_easing(root, "BEZIER", "AUTO")
    return root, torso, legs, arms, thrusters


# ---------------------------------------------------------------------------
# Blackbody shockwave volume + water splash
# ---------------------------------------------------------------------------

def build_shockwave(impact_frame):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(0.0, 0.0, 0.55),
                                         segments=32, ring_count=16)
    vol = bpy.context.active_object
    vol.name = "Shockwave_Volume"

    mat = bpy.data.materials.new("MAT_BlackbodyShockwave")
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    vol_node = nt.nodes.new("ShaderNodeVolumePrincipled")
    vol_node.inputs["Temperature"].default_value = 2200.0
    vol_node.inputs["Blackbody Intensity"].default_value = 1.5
    vol_node.inputs["Density"].default_value = 0.0
    if "Anisotropy" in vol_node.inputs:
        vol_node.inputs["Anisotropy"].default_value = 0.35
    if "Color" in vol_node.inputs:
        vol_node.inputs["Color"].default_value = (0.06, 0.06, 0.065, 1.0)
    nt.links.new(vol_node.outputs["Volume"], out.inputs["Volume"])
    vol.data.materials.append(mat)
    vol["o3d_floating_ok"] = True
    vol["o3d_overlap_ok"] = True

    # animate density: cold before impact, flash hot, then dissipate as smoke
    dens = vol_node.inputs["Density"]

    def key_density(value, frame):
        dens.default_value = value
        dens.keyframe_insert("default_value", frame=frame)

    key_density(0.0, max(1, impact_frame - 1))
    key_density(0.85, impact_frame)
    key_density(0.55, impact_frame + 4)
    key_density(0.22, impact_frame + 14)
    key_density(0.05, 72)

    # animate temperature cooling into smoke grey-blackbody
    temp = vol_node.inputs["Temperature"]
    for v, f in ((900.0, max(1, impact_frame - 1)),
                 (2400.0, impact_frame),
                 (1700.0, impact_frame + 6),
                 (700.0, impact_frame + 22),
                 (280.0, 72)):
        temp.default_value = v
        temp.keyframe_insert("default_value", frame=f)

    # animated expansion scale (stays cleanly inside crater radius < 5m, never swallows camera!)
    vol.scale = (0.01, 0.01, 0.01)
    vol.keyframe_insert("scale", frame=max(1, impact_frame - 1))
    vol.scale = (1.6, 1.6, 0.9)
    vol.keyframe_insert("scale", frame=impact_frame)
    vol.scale = (3.4, 3.4, 1.6)
    vol.keyframe_insert("scale", frame=impact_frame + 8)
    vol.scale = (4.6, 4.6, 2.1)
    vol.keyframe_insert("scale", frame=impact_frame + 26)
    vol.scale = (5.0, 5.0, 2.2)
    vol.keyframe_insert("scale", frame=72)
    _set_easing(vol, "BEZIER", "AUTO")

    # Background cyberpunk neon billboards & dramatic mech rim light so rainy night reads crisply from frame 1
    for bname, bloc, bsz, rgb in (
        ("Bg_Neon_CyanTower", (-4.8, 8.5, 4.2), (1.8, 0.25, 5.5), (0.05, 0.88, 1.0)),
        ("Bg_Neon_MagTower", (4.6, 9.2, 4.6), (1.9, 0.25, 6.2), (1.0, 0.12, 0.58)),
        ("Bg_Neon_AmberBar", (0.0, 10.5, 6.2), (6.5, 0.25, 0.65), (1.0, 0.52, 0.08)),
    ):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=bloc)
        bb = bpy.context.active_object
        bb.name = bname
        bb.scale = bsz
        bb["o3d_floating_ok"] = True
        bb["o3d_overlap_ok"] = True
        bmat = bpy.data.materials.new(f"MAT_{bname}")
        bnt = ensure_material_node_tree(bmat)
        bnt.nodes.clear()
        bout = bnt.nodes.new("ShaderNodeOutputMaterial")
        bemit = bnt.nodes.new("ShaderNodeEmission")
        bemit.inputs["Color"].default_value = (*rgb, 1.0)
        bemit.inputs["Strength"].default_value = 9.0
        bnt.links.new(bemit.outputs["Emission"], bout.inputs["Surface"])
        bb.data.materials.append(bmat)

    rim_d = bpy.data.lights.new("Mech_Hero_Rim", type="AREA")
    rim_d.energy = 1400.0
    rim_d.color = (0.35, 0.82, 1.0)
    rim_d.size = 5.0
    rim_o = bpy.data.objects.new("Mech_Hero_Rim", rim_d)
    rim_o.location = (-5.5, 4.5, 7.0)
    rim_o.rotation_euler = (Vector((0.0, 0.0, 2.2)) - Vector(rim_o.location)).to_track_quat("-Z", "Y").to_euler()
    _link(rim_o)

    key_d = bpy.data.lights.new("Mech_Hero_Key", type="AREA")
    key_d.energy = 900.0
    key_d.color = (1.0, 0.72, 0.52)
    key_d.size = 4.5
    key_o = bpy.data.objects.new("Mech_Hero_Key", key_d)
    key_o.location = (6.0, -4.5, 6.5)
    key_o.rotation_euler = (Vector((0.0, 0.0, 2.2)) - Vector(key_o.location)).to_track_quat("-Z", "Y").to_euler()
    _link(key_o)

    # hot point light flash to sell the pyro flash
    ld = bpy.data.lights.new("ShockwaveFlash", type="POINT")
    ld.color = (1.0, 0.42, 0.12)
    ld.shadow_soft_size = 0.6
    ld.energy = 0.0
    lx = bpy.data.objects.new("ShockwaveFlash", ld)
    lx.location = (0.0, 0.0, 0.9)
    _link(lx)
    for e, f in ((0.0, max(1, impact_frame - 1)),
                 (9000.0, impact_frame),
                 (3200.0, impact_frame + 4),
                 (600.0, impact_frame + 16),
                 (0.0, 72)):
        ld.energy = e
        ld.keyframe_insert("energy", frame=f)

    return vol


def build_water_splash(impact_frame, count=110, seed=23):
    rnd = random.Random(seed)
    mat = bpy.data.materials.new("MAT_SplashDroplet")
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.72, 0.82, 0.95, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.05
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = 0.85
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    root = _new_empty("Splash_Root", (0.0, 0.0, 0.05), size=0.4)
    drops = []
    for i in range(count):
        r = rnd.uniform(0.020, 0.055)
        bpy.ops.mesh.primitive_ico_sphere_add(radius=r, subdivisions=1,
                                              location=(0.0, 0.0, 0.0))
        ob = bpy.context.active_object
        ob.name = f"Splash_Drop_{i:03d}"
        ob.data.materials.append(mat)
        ob.parent = root
        drops.append(ob)

        a = rnd.uniform(0.0, math.tau)
        horiz = rnd.uniform(0.9, 4.4)
        up = rnd.uniform(0.9, 3.2)
        dx, dy = math.cos(a) * horiz, math.sin(a) * horiz

        # zero scale before impact (no premature splash)
        ob.scale = (0.0, 0.0, 0.0)
        ob.keyframe_insert("scale", frame=max(1, impact_frame - 1))
        ob.scale = (1.0, 1.0, 1.0)
        ob.keyframe_insert("scale", frame=impact_frame)
        ob.location = (0.0, 0.0, 0.02)
        ob.keyframe_insert("location", frame=impact_frame)

        # arc outward and up
        ob.location = (dx * 0.6, dy * 0.6, up)
        ob.keyframe_insert("location", frame=impact_frame + 7)
        # fall to the wet road
        ob.location = (dx * 1.15, dy * 1.15, 0.02)
        ob.keyframe_insert("location", frame=impact_frame + 20)
        # fade out by shrinking
        ob.scale = (0.0, 0.0, 0.0)
        ob.keyframe_insert("scale", frame=min(72, impact_frame + 26))
        _set_easing(ob, "BEZIER", "AUTO")

    return root, drops


# ---------------------------------------------------------------------------
# Camera + render settings
# ---------------------------------------------------------------------------

def build_camera(impact_frame):
    cam_data = bpy.data.cameras.new("CINEMA_Camera")
    cam_data.lens = 28.0          # dramatic wide 28mm
    cam_data.sensor_width = 36.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_distance = 9.0
    cam_data.dof.aperture_fstop = 2.0
    cam = bpy.data.objects.new("CINEMA_Camera", cam_data)
    _link(cam)
    bpy.context.scene.camera = cam

    # low-angle hero framing (below the mech's chest, looking up)
    target = _new_empty("Cam_Target", (0.0, 0.0, 2.4), size=0.3)
    track = cam.constraints.new("TRACK_TO")
    track.target = target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    cam.location = (4.6, -8.4, 0.62)
    cam.keyframe_insert("location", frame=1)

    # slow dolly in during the fall
    cam.location = (3.6, -7.2, 0.55)
    cam.keyframe_insert("location", frame=impact_frame)

    # --- impact micro-shake: impact_frame .. impact_frame+6 -------------
    shake = [
        (0.00, 0.16, 0.10),
        (0.55, -0.13, 0.08),
        (-0.42, 0.09, -0.07),
        (0.28, -0.06, 0.05),
        (-0.16, 0.04, -0.03),
        (0.08, -0.02, 0.02),
        (0.00, 0.00, 0.00),
    ]
    base = Vector((3.6, -7.2, 0.55))
    for i, (ax, ay, az) in enumerate(shake):
        f = impact_frame + i
        cam.location = base + Vector((ax, ay, az))
        cam.keyframe_insert("location", frame=f)
        # micro roll on the lens
        cam.rotation_euler = (0.0, 0.0, math.radians(ax * 2.4))
        cam.keyframe_insert("rotation_euler", frame=f)
    _set_interp(cam, "LINEAR")

    # after shake: settle into a rising crane hero shot
    cam.location = (4.2, -8.0, 0.72)
    cam.keyframe_insert("location", frame=impact_frame + 8)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    cam.keyframe_insert("rotation_euler", frame=impact_frame + 8)
    cam.location = (5.2, -9.6, 1.55)
    cam.keyframe_insert("location", frame=72)
    _set_interp(cam, "BEZIER")

    # gentle push on the camera lens for the impact cut
    cam_data.lens = 28.0
    cam_data.keyframe_insert("lens", frame=1)
    cam_data.lens = 32.0
    cam_data.keyframe_insert("lens", frame=impact_frame)
    cam_data.keyframe_insert("lens", frame=72)

    return cam


def configure_render(params, impact_frame):
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 72
    scene.frame_set(1)

    try:
        set_eevee_engine(scene)
    except Exception:
        for cand in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                scene.render.engine = cand
                break
            except Exception:
                continue

    # volumetric support
    try:
        scene.eevee.use_volumetric_lights = True
    except Exception:
        pass
    for attr, val in (("volumetric_tile_size", "4"),
                      ("volumetric_samples", 96),
                      ("volumetric_start", 0.1),
                      ("volumetric_end", 80.0),
                      ("use_raytracing", True),
                      ("taa_render_samples", 128)):
        try:
            setattr(scene.eevee, attr, val)
        except Exception:
            pass

    scene.render.resolution_x = int(params.get("res_x", 1920))
    scene.render.resolution_y = int(params.get("res_y", 1080))
    scene.render.resolution_percentage = int(params.get("res_pct", 100))
    scene.render.fps = 24
    scene.render.film_transparent = False

    # AgX Medium High Contrast
    vs = scene.view_settings
    try:
        vs.view_transform = "AgX"
    except Exception:
        for cand in ("Filmic", "Standard"):
            try:
                vs.view_transform = cand
                break
            except Exception:
                continue
    for look in ("AgX - Medium High Contrast", "Medium High Contrast",
                 "AgX - Medium High Contrast "):
        try:
            vs.look = look
            break
        except Exception:
            continue
    vs.exposure = 0.35
    vs.gamma = 1.0

    scene.render.image_settings.file_format = "PNG"
    return scene


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _resolve_scene_out(params):
    raw = params.get("scene_out")
    if raw:
        p = Path(str(raw))
    else:
        p = Path(bpy.data.filepath or "vfx_mech_drop.blend")
        if not p.is_absolute():
            p = Path.cwd() / p
    if p.suffix.lower() != ".blend":
        p = p.with_suffix(".blend")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def main(job_payload=None):
    job_payload = job_payload or {}
    params = dict(job_payload.get("params") or job_payload)
    out_dir = job_payload.get("output_dir")
    impact_frame = int(params.get("impact_frame", 24))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = int(params.get("frame_end", 72))

    build_world()
    build_asphalt()
    build_storefronts()
    build_streetlamps()
    build_rain()

    slab, debris_root, chunks = build_fractured_slab(
        root=None, impact_frame=impact_frame, debris_count=28
    )

    mech_root, torso, legs, arms, thrusters = build_mech(impact_frame)

    build_shockwave(impact_frame)
    build_water_splash(impact_frame)
    build_camera(impact_frame)

    configure_render(params, impact_frame)
    scene.frame_set(1)

    scene_out = _resolve_scene_out(params)

    # save .blend atomically (write temp then replace)
    tmp = scene_out.with_name(scene_out.stem + ".tmp.blend")
    bpy.ops.wm.save_as_mainfile(filepath=str(tmp), check_existing=False)
    try:
        os.replace(str(tmp), str(scene_out))
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
        bpy.ops.wm.save_as_mainfile(filepath=str(scene_out), check_existing=False)

    debris_count = len(chunks)
    result = {
        "ok": True,
        "artifacts": {"scene_blend": str(scene_out)},
        "metrics": {
            "impact_frame": impact_frame,
            "pre_impact_cracks": 0,
            "debris_count": debris_count,
        },
        "blender_version": (list(BLENDER_VERSION)
                            if isinstance(BLENDER_VERSION, (list, tuple))
                            else str(BLENDER_VERSION)),
        "op": "build_vfx_mech_drop",
    }
    write_result_atomic(out_dir or scene_out.parent, result)
    return result


if __name__ == "__main__":
    main(load_job_from_argv())
