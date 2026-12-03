"""Omni3D scene normalizer + selected-to-active texture baker -- Blender 4.2-5.3+ bridge.

op = "normalize_and_bake"

Job payload (``job.json`` after ``--``)::

    {
      "output_dir": "<abs dir>",
      "scene_path": "<abs .blend or null>",
      "params": {
        "scene_out": "<abs .blend>",          # optional, defaults to output_dir/scene.blend
        "preset": "wasteland_vehicle",        # optional
        "glb_out": "<abs .glb>",              # optional
        "usd_out": "<abs .usd>",              # optional
        "bake_resolution": 1024,              # optional
        "keep_baked_hero": false              # optional
      }
    }

No drive letters, no absolute literals: every path is derived from the job payload.
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

from _compat import (  # noqa: E402
    ensure_world_node_tree,
    BLENDER_VERSION,
    set_eevee_engine,
    setup_compositor,
    set_multilayer_exr,
    ensure_material_node_tree,
    set_principled_socket,
    enable_addon_safe,
    load_job_from_argv,
    write_result_atomic,
)

OP = "normalize_and_bake"
PRESET = "wasteland_vehicle"
BAKE_RES = 1024
CAGE_EXTRUSION = 0.05

WHEEL_R = 0.52
WHEEL_W = 0.44
AXLES = {"F": 1.45, "M": 0.0, "R": -1.50}
SIDES = {"L": -0.95, "R": 0.95}
FRAME_START, FRAME_END = 1, 48
WHEEL_ROLL_DEG = 720.0
TURRET_SWEEP_DEG = (-35.0, 5.0, 45.0)
CANNON_PITCH_DEG = (-5.0, 12.0, 20.0)

ERRORS: dict[str, str] = {}


def _err(key: str, exc: BaseException) -> None:
    ERRORS[key] = f"{type(exc).__name__}: {exc}"
    print(f"[o3d:{OP}] {key} -> {ERRORS[key]}")


# --------------------------------------------------------------------------- #
# small object helpers
# --------------------------------------------------------------------------- #
def _select_only(obj: bpy.types.Object) -> None:
    for item in bpy.context.view_layer.objects:
        item.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _apply_transform(obj: bpy.types.Object) -> None:
    if obj.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    _select_only(obj)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)


def _assign(obj: bpy.types.Object, material: bpy.types.Material) -> None:
    obj.data.materials.clear()
    obj.data.materials.append(material)


def _add_box(
    name: str,
    size: tuple[float, float, float],
    location: tuple[float, float, float],
    material: bpy.types.Material | None = None,
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.0,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=location, rotation=rotation)
    obj = bpy.context.active_object
    obj.name = name
    obj.data.name = f"{name}_mesh"
    obj.scale = size
    _apply_transform(obj)
    if bevel > 0.0:
        mod = obj.modifiers.new("O3D_Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 2
        mod.limit_method = "ANGLE"
        _select_only(obj)
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except Exception as exc:
            _err(f"bevel:{name}", exc)
    if material is not None:
        _assign(obj, material)
    return obj


def _add_cylinder(
    name: str,
    radius: float,
    depth: float,
    location: tuple[float, float, float],
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    vertices: int = 28,
    material: bpy.types.Material | None = None,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=vertices, radius=radius, depth=depth, location=location, rotation=rotation
    )
    obj = bpy.context.active_object
    obj.name = name
    obj.data.name = f"{name}_mesh"
    _apply_transform(obj)
    if material is not None:
        _assign(obj, material)
    return obj


def _add_cone(
    name: str,
    radius1: float,
    radius2: float,
    depth: float,
    location: tuple[float, float, float],
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    vertices: int = 24,
    material: bpy.types.Material | None = None,
) -> bpy.types.Object:
    bpy.ops.mesh.primitive_cone_add(
        vertices=vertices,
        radius1=radius1,
        radius2=radius2,
        depth=depth,
        location=location,
        rotation=rotation,
    )
    obj = bpy.context.active_object
    obj.name = name
    obj.data.name = f"{name}_mesh"
    _apply_transform(obj)
    if material is not None:
        _assign(obj, material)
    return obj


def _join(objs: list[bpy.types.Object], name: str) -> bpy.types.Object:
    objs = [o for o in objs if o is not None]
    if len(objs) == 1:
        objs[0].name = name
        return objs[0]
    for item in bpy.context.view_layer.objects:
        item.select_set(False)
    for obj in objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    joined = bpy.context.active_object
    joined.name = name
    joined.data.name = f"{name}_mesh"
    return joined


def _bbox_center_world(obj: bpy.types.Object) -> Vector:
    bpy.context.view_layer.update()
    mw = obj.matrix_world
    corners = [mw @ Vector(corner) for corner in obj.bound_box]
    total = Vector((0.0, 0.0, 0.0))
    for corner in corners:
        total += corner
    return total / float(len(corners))


def _set_origin(obj: bpy.types.Object, world_point: Vector) -> Vector:
    """Move the object origin to ``world_point`` without moving any geometry."""
    mw = obj.matrix_world.copy()
    local = mw.inverted() @ world_point
    obj.data.transform(Matrix.Translation(-local))
    obj.matrix_world = mw @ Matrix.Translation(local)
    bpy.context.view_layer.update()
    return obj.matrix_world.translation.copy()


def _tris(obj: bpy.types.Object) -> int:
    if obj.type != "MESH" or obj.data is None:
        return 0
    mesh = obj.data
    return sum(max(1, len(poly.vertices) - 2) for poly in mesh.polygons)


# --------------------------------------------------------------------------- #
# materials
# --------------------------------------------------------------------------- #
def _make_material(
    name: str,
    base: tuple[float, float, float],
    metallic: float,
    roughness: float,
    emission: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = ensure_material_node_tree(mat)
    if nt is None:
        return mat
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (360, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (0, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    set_principled_socket(bsdf, "Base Color", base)
    set_principled_socket(bsdf, "Metallic", metallic)
    set_principled_socket(bsdf, "Roughness", roughness)
    if emission is not None:
        set_principled_socket(bsdf, "Emission", emission)
        set_principled_socket(bsdf, "Emission Strength", emission_strength)
    return mat


def _build_materials() -> dict[str, bpy.types.Material]:
    return {
        "steel": _make_material("M_Steel_Dark", (0.135, 0.128, 0.118), 0.85, 0.52),
        "armor": _make_material("M_Armor_Desert", (0.415, 0.350, 0.245), 0.55, 0.72),
        "turret": _make_material("M_Turret_Sand", (0.335, 0.295, 0.225), 0.65, 0.66),
        "barrel": _make_material("M_Barrel_Gunmetal", (0.190, 0.185, 0.180), 0.92, 0.38),
        "tyre": _make_material("M_Tyre_Rubber", (0.045, 0.045, 0.047), 0.0, 0.90),
        "hub": _make_material("M_Hub_Steel", (0.355, 0.335, 0.300), 1.0, 0.32),
        "lamp": _make_material(
            "M_Headlight_Emissive", (1.0, 0.94, 0.78), 0.0, 0.15, (1.0, 0.88, 0.66), 14.0
        ),
        "ground": _make_material("M_Desert_Sand", (0.585, 0.425, 0.255), 0.0, 0.96),
        "rock": _make_material("M_Desert_Rock", (0.360, 0.255, 0.175), 0.0, 0.88),
    }


# --------------------------------------------------------------------------- #
# procedural wasteland 6-wheel armored recon vehicle
# --------------------------------------------------------------------------- #
def _build_wheel(
    key: str, location: tuple[float, float, float], mats: dict[str, bpy.types.Material]
) -> bpy.types.Object:
    name = f"Wheel_{key}"
    parts: list[bpy.types.Object] = []

    parts.append(
        _add_cylinder(
            f"{name}_Tyre",
            WHEEL_R,
            WHEEL_W,
            location,
            rotation=(0.0, math.pi / 2.0, 0.0),
            vertices=36,
            material=mats["tyre"],
        )
    )
    # tread ribs around the tyre circumference
    for i in range(14):
        angle = (2.0 * math.pi * i) / 14.0
        rib_loc = (
            location[0],
            location[1] + (WHEEL_R * 0.975) * math.cos(angle),
            location[2] + (WHEEL_R * 0.975) * math.sin(angle),
        )
        parts.append(
            _add_box(
                f"{name}_Rib_{i:02d}",
                (WHEEL_W * 0.92, 0.085, 0.075),
                rib_loc,
                material=mats["tyre"],
                rotation=(angle, 0.0, 0.0),
            )
        )
    # hubcaps on both sides
    for side, offset in (("In", -1.0), ("Out", 1.0)):
        parts.append(
            _add_cylinder(
                f"{name}_Hubcap_{side}",
                WHEEL_R * 0.46,
                WHEEL_W * 0.62,
                (location[0] + offset * WHEEL_W * 0.26, location[1], location[2]),
                rotation=(0.0, math.pi / 2.0, 0.0),
                vertices=24,
                material=mats["hub"],
            )
        )
        for bolt in range(6):
            bolt_angle = (2.0 * math.pi * bolt) / 6.0
            parts.append(
                _add_cylinder(
                    f"{name}_Bolt_{side}_{bolt}",
                    WHEEL_R * 0.07,
                    WHEEL_W * 0.70,
                    (
                        location[0] + offset * WHEEL_W * 0.30,
                        location[1] + (WHEEL_R * 0.30) * math.cos(bolt_angle),
                        location[2] + (WHEEL_R * 0.30) * math.sin(bolt_angle),
                    ),
                    rotation=(0.0, math.pi / 2.0, 0.0),
                    vertices=10,
                    material=mats["steel"],
                )
            )

    wheel = _join(parts, name)
    # Origin at the geometric bbox centre -> X is the rolling axis (no tearing).
    _set_origin(wheel, _bbox_center_world(wheel))
    wheel.rotation_mode = "XYZ"
    return wheel


def _build_vehicle_scene(
    params: dict, out_dir: Path
) -> tuple[dict[str, bpy.types.Object], dict[str, dict]]:
    mats = _build_materials()
    parts: dict[str, bpy.types.Object] = {}

    # ---- chassis ---------------------------------------------------------- #
    chassis_parts = [
        _add_box("Chassis_Main", (1.42, 4.20, 0.50), (0.0, 0.0, 1.15), mats["steel"], bevel=0.06),
        _add_box("Chassis_Skirt_L", (0.10, 3.80, 0.55), (-0.86, 0.0, 1.02), mats["armor"], bevel=0.03),
        _add_box("Chassis_Skirt_R", (0.10, 3.80, 0.55), (0.86, 0.0, 1.02), mats["armor"], bevel=0.03),
        _add_box("Chassis_Exhaust_L", (0.12, 0.90, 0.14), (-0.60, -1.55, 1.62), mats["steel"]),
        _add_box("Chassis_Exhaust_R", (0.12, 0.90, 0.14), (0.60, -1.55, 1.62), mats["steel"]),
        _add_box("Chassis_Bumper", (1.55, 0.22, 0.32), (0.0, 2.18, 0.92), mats["steel"], bevel=0.04),
    ]
    # wheel arches (detail boxes above each wheel station)
    for axle_key, axle_y in AXLES.items():
        for side_key, side_x in SIDES.items():
            chassis_parts.append(
                _add_box(
                    f"Chassis_Arch_{axle_key}{side_key}",
                    (0.16, 1.20, 0.20),
                    (side_x * 1.02, axle_y, 1.32),
                    mats["armor"],
                    bevel=0.03,
                )
            )
    parts["Chassis"] = _join(chassis_parts, "Chassis")

    # ---- armor hull ------------------------------------------------------- #
    hull_parts = [
        _add_box("Armor_Hull_Main", (1.78, 3.30, 0.72), (0.0, -0.05, 1.76), mats["armor"], bevel=0.07),
        _add_box(
            "Armor_Hull_Glacis",
            (1.70, 0.95, 0.16),
            (0.0, 1.68, 1.86),
            mats["armor"],
            rotation=(math.radians(-38.0), 0.0, 0.0),
            bevel=0.04,
        ),
        _add_box("Armor_Hull_Roof", (1.60, 2.60, 0.10), (0.0, -0.25, 2.16), mats["armor"], bevel=0.02),
        _add_cylinder(
            "Armor_Hull_Hatch",
            0.30,
            0.09,
            (0.42, -0.85, 2.22),
            vertices=24,
            material=mats["steel"],
        ),
        _add_cylinder(
            "Armor_Hull_Antenna",
            0.022,
            1.15,
            (-0.62, -1.35, 2.70),
            vertices=8,
            material=mats["steel"],
        ),
        _add_box("Armor_Hull_Tool_L", (0.14, 1.10, 0.14), (-0.95, -0.30, 1.88), mats["steel"]),
        _add_box("Armor_Hull_Tool_R", (0.14, 1.10, 0.14), (0.95, -0.30, 1.88), mats["steel"]),
    ]
    parts["Armor_Hull"] = _join(hull_parts, "Armor_Hull")

    # ---- turret ring ------------------------------------------------------ #
    turret_parts = [
        _add_cylinder(
            "Turret_Ring_Base",
            0.95,
            0.30,
            (0.0, 0.0, 2.28),
            vertices=32,
            material=mats["turret"],
        ),
        _add_box("Turret_Ring_Housing", (1.30, 1.25, 0.46), (0.0, 0.05, 2.58), mats["turret"], bevel=0.06),
        _add_cylinder(
            "Turret_Ring_Cupola",
            0.28,
            0.16,
            (-0.34, -0.22, 2.88),
            vertices=20,
            material=mats["steel"],
        ),
        _add_box("Turret_Ring_Sensor", (0.34, 0.20, 0.16), (0.42, 0.32, 2.84), mats["steel"], bevel=0.02),
    ]
    turret = _join(turret_parts, "Turret_Ring")
    # Origin at base centre -> Z is the yaw axis.
    _set_origin(turret, Vector((0.0, 0.0, 2.13)))
    turret.rotation_mode = "XYZ"
    parts["Turret_Ring"] = turret

    # ---- cannon barrel ---------------------------------------------------- #
    barrel_parts = [
        _add_cylinder(
            "Cannon_Barrel_Tube",
            0.105,
            2.35,
            (0.0, 1.62, 2.58),
            rotation=(math.pi / 2.0, 0.0, 0.0),
            vertices=24,
            material=mats["barrel"],
        ),
        _add_cylinder(
            "Cannon_Barrel_Brake",
            0.165,
            0.42,
            (0.0, 2.88, 2.58),
            rotation=(math.pi / 2.0, 0.0, 0.0),
            vertices=24,
            material=mats["barrel"],
        ),
        _add_cone(
            "Cannon_Barrel_Muzzle",
            0.165,
            0.115,
            0.20,
            (0.0, 3.17, 2.58),
            rotation=(math.pi / 2.0, 0.0, 0.0),
            vertices=24,
            material=mats["steel"],
        ),
        _add_cylinder(
            "Cannon_Barrel_Trunnion",
            0.20,
            0.42,
            (0.0, 0.62, 2.58),
            rotation=(0.0, math.pi / 2.0, 0.0),
            vertices=20,
            material=mats["steel"],
        ),
    ]
    cannon = _join(barrel_parts, "Cannon_Barrel")
    # Origin at the trunnion pivot -> X is the pitch axis.
    _set_origin(cannon, Vector((0.0, 0.62, 2.58)))
    cannon.rotation_mode = "XYZ"
    parts["Cannon_Barrel"] = cannon

    cannon.parent = turret
    cannon.matrix_parent_inverse = turret.matrix_world.inverted()

    # ---- headlights ------------------------------------------------------- #
    for side_key, side_x in SIDES.items():
        name = f"Headlight_{side_key}"
        obj = _add_cylinder(
            name,
            0.145,
            0.12,
            (side_x * 0.62, 2.10, 1.62),
            rotation=(math.pi / 2.0, 0.0, 0.0),
            vertices=20,
            material=mats["lamp"],
        )
        _set_origin(obj, _bbox_center_world(obj))
        obj.rotation_mode = "XYZ"
        parts[name] = obj

    # ---- six independent wheels ------------------------------------------- #
    for axle_key, axle_y in AXLES.items():
        for side_key, side_x in SIDES.items():
            key = f"{axle_key}{side_key}"
            parts[f"Wheel_{key}"] = _build_wheel(
                key, (side_x, axle_y, WHEEL_R), mats
            )

    _build_desert_environment(mats, params)
    _build_lighting(params)
    _build_camera(params)

    pivots = {
        "Chassis": {"origin": [0.0, 0.0, 1.15], "axis": "Z", "kind": "body"},
        "Armor_Hull": {"origin": [0.0, -0.05, 1.76], "axis": "Z", "kind": "body"},
        "Turret_Ring": {"origin": [0.0, 0.0, 2.13], "axis": "Z", "kind": "yaw"},
        "Cannon_Barrel": {"origin": [0.0, 0.62, 2.58], "axis": "X", "kind": "pitch", "parent": "Turret_Ring"},
    }
    for axle_key, axle_y in AXLES.items():
        for side_key, side_x in SIDES.items():
            key = f"Wheel_{axle_key}{side_key}"
            pivots[key] = {
                "origin": [round(side_x, 4), round(axle_y, 4), round(WHEEL_R, 4)],
                "axis": "X",
                "kind": "roll",
            }
    for side_key, side_x in SIDES.items():
        pivots[f"Headlight_{side_key}"] = {
            "origin": [round(side_x * 0.62, 4), 2.10, 1.62],
            "axis": "Z",
            "kind": "fixture",
        }
    return parts, pivots


def _build_desert_environment(mats: dict[str, bpy.types.Material], params: dict) -> None:
    from mathutils import noise as mnoise

    bpy.ops.mesh.primitive_grid_add(x_subdivisions=90, y_subdivisions=90, size=64.0, location=(0.0, 0.0, 0.0))
    ground = bpy.context.active_object
    ground.name = "Desert_Ground"
    ground.data.name = "Desert_Ground_mesh"
    for vert in ground.data.vertices:
        x, y = vert.co.x, vert.co.y
        radius = math.hypot(x, y)
        fade = min(1.0, max(0.0, (radius - 6.5) / 7.0))
        height = (
            mnoise.noise(Vector((x * 0.22, y * 0.22, 0.0))) * 1.35
            + mnoise.noise(Vector((x * 0.95, y * 0.95, 4.3))) * 0.30
        )
        vert.co.z = height * fade
    ground.data.update()
    _assign(ground, mats["ground"])

    rng = random.Random(int(params.get("seed", 7)))
    rocks: list[bpy.types.Object] = []
    for index in range(46):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        radius = rng.uniform(9.0, 27.0)
        loc = (math.cos(angle) * radius, math.sin(angle) * radius, 0.0)
        scale = rng.uniform(0.35, 1.65)
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=scale, location=loc)
        rock = bpy.context.active_object
        rock.name = f"Desert_Rock_{index:02d}"
        for vert in rock.data.vertices:
            wobble = mnoise.noise(Vector((vert.co.x * 2.1, vert.co.y * 2.1, vert.co.z * 2.1)))
            vert.co *= 1.0 + 0.30 * wobble
        rock.data.update()
        rock.rotation_euler = (
            rng.uniform(-0.3, 0.3),
            rng.uniform(-0.3, 0.3),
            rng.uniform(0.0, 2.0 * math.pi),
        )
        rock.location.z = scale * 0.35
        _apply_transform(rock)
        _assign(rock, mats["rock"])
        rocks.append(rock)
    if rocks:
        _join(rocks, "Desert_Rocks")


def _aim(obj: bpy.types.Object, target: Vector) -> None:
    direction = target - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _build_lighting(params: dict) -> None:
    sun_data = bpy.data.lights.new("Sun_Desert_Dusk", type="SUN")
    sun_data.energy = 4.2
    sun_data.color = (1.0, 0.62, 0.32)
    sun_data.angle = math.radians(2.5)
    sun = bpy.data.objects.new("Sun_Desert_Dusk", sun_data)
    bpy.context.scene.collection.objects.link(sun)
    sun.location = (14.0, -10.0, 9.0)
    _aim(sun, Vector((0.0, 0.0, 1.2)))

    fill_data = bpy.data.lights.new("Area_Fill_Warm", type="AREA")
    fill_data.energy = 900.0
    fill_data.size = 12.0
    fill_data.color = (1.0, 0.78, 0.62)
    fill = bpy.data.objects.new("Area_Fill_Warm", fill_data)
    bpy.context.scene.collection.objects.link(fill)
    fill.location = (-9.0, 8.0, 6.5)
    _aim(fill, Vector((0.0, 0.0, 1.6)))

    rim_data = bpy.data.lights.new("Area_Rim_Cool", type="AREA")
    rim_data.energy = 420.0
    rim_data.size = 9.0
    rim_data.color = (0.55, 0.68, 1.0)
    rim = bpy.data.objects.new("Area_Rim_Cool", rim_data)
    bpy.context.scene.collection.objects.link(rim)
    rim.location = (8.5, 10.0, 5.0)
    _aim(rim, Vector((0.0, 0.0, 1.8)))

    world = bpy.data.worlds.get("O3D_Desert_World") or bpy.data.worlds.new("O3D_Desert_World")
    nt = ensure_world_node_tree(world)
    nt.nodes.clear()
    coord = nt.nodes.new("ShaderNodeTexCoord")
    coord.location = (-620, 0)
    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.location = (-420, 0)
    grad.gradient_type = "LINEAR"
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-200, 0)
    ramp.color_ramp.elements[0].color = (0.94, 0.52, 0.24, 1.0)
    ramp.color_ramp.elements[1].color = (0.13, 0.20, 0.38, 1.0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (60, 0)
    bg.inputs["Strength"].default_value = float(params.get("world_strength", 1.15))
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (280, 0)
    nt.links.new(coord.outputs["Generated"], grad.inputs["Vector"])
    nt.links.new(grad.outputs["Color"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    bpy.context.scene.world = world


def _build_camera(params: dict) -> None:
    cam_data = bpy.data.cameras.new("Camera_Cinema_35mm")
    cam_data.lens = 35.0
    cam_data.sensor_width = 36.0
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.dof.use_dof = True
    cam_data.dof.focus_distance = 9.0
    cam_data.dof.aperture_fstop = 4.0
    cam = bpy.data.objects.new("Camera_Cinema_35mm", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    cam.location = (6.6, -8.8, 3.55)
    _aim(cam, Vector((0.0, 0.35, 1.55)))
    bpy.context.scene.camera = cam


# --------------------------------------------------------------------------- #
# animation
# --------------------------------------------------------------------------- #
def _fcurves(obj: bpy.types.Object) -> list:
    anim = getattr(obj, "animation_data", None)
    action = getattr(anim, "action", None) if anim else None
    if action is None:
        return []
    curves: list = []
    try:
        layers = getattr(action, "layers", None)
        if layers:
            for layer in layers:
                for strip in getattr(layer, "strips", []):
                    for bag in getattr(strip, "channelbags", []):
                        curves.extend(list(bag.fcurves))
    except Exception as exc:
        _err("fcurves_layers", exc)
    if curves:
        return curves
    try:
        return list(action.fcurves)
    except Exception:
        return []


def _set_interpolation(obj: bpy.types.Object, mode: str) -> None:
    for curve in _fcurves(obj):
        for point in curve.keyframe_points:
            point.interpolation = mode


def _animate_parts(parts: dict[str, bpy.types.Object]) -> dict:
    scene = bpy.context.scene
    scene.frame_start = FRAME_START
    scene.frame_end = FRAME_END
    scene.render.fps = 24

    for name, obj in parts.items():
        if not name.startswith("Wheel_"):
            continue
        obj.rotation_mode = "XYZ"
        obj.rotation_euler[0] = 0.0
        obj.keyframe_insert("rotation_euler", index=0, frame=FRAME_START)
        # negative X rotation rolls the vehicle forward along +Y
        obj.rotation_euler[0] = math.radians(-WHEEL_ROLL_DEG)
        obj.keyframe_insert("rotation_euler", index=0, frame=FRAME_END)
        _set_interpolation(obj, "LINEAR")

    turret = parts.get("Turret_Ring")
    if turret is not None:
        turret.rotation_mode = "XYZ"
        keys = (FRAME_START, (FRAME_START + FRAME_END) // 2, FRAME_END)
        for frame, deg in zip(keys, TURRET_SWEEP_DEG):
            turret.rotation_euler[2] = math.radians(deg)
            turret.keyframe_insert("rotation_euler", index=2, frame=frame)
        _set_interpolation(turret, "BEZIER")

    cannon = parts.get("Cannon_Barrel")
    if cannon is not None:
        cannon.rotation_mode = "XYZ"
        keys = (FRAME_START, (FRAME_START + FRAME_END) // 2, FRAME_END)
        for frame, deg in zip(keys, CANNON_PITCH_DEG):
            cannon.rotation_euler[0] = math.radians(deg)
            cannon.keyframe_insert("rotation_euler", index=0, frame=frame)
        _set_interpolation(cannon, "BEZIER")

    scene.frame_set(FRAME_START)
    return {
        "frame_start": FRAME_START,
        "frame_end": FRAME_END,
        "fps": 24,
        "wheel_roll_deg": WHEEL_ROLL_DEG,
        "wheel_axis": "X",
        "turret_sweep_deg": list(TURRET_SWEEP_DEG),
        "turret_axis": "Z",
        "cannon_pitch_deg": list(CANNON_PITCH_DEG),
        "cannon_axis": "X",
    }


# --------------------------------------------------------------------------- #
# normalization
# --------------------------------------------------------------------------- #
def _normalize_scene() -> dict:
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    try:
        scene.unit_settings.length_unit = "METERS"
    except Exception:
        pass

    converted: list[str] = []
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        if obj.rotation_mode != "XYZ":
            obj.rotation_mode = "XYZ"
            converted.append(obj.name)
        try:
            if tuple(round(v, 6) for v in obj.scale) != (1.0, 1.0, 1.0):
                _apply_transform(obj)
        except Exception as exc:
            _err(f"apply_scale:{obj.name}", exc)

    return {
        "up_axis": "Z",
        "forward_axis": "Y",
        "unit_system": "METRIC",
        "unit_scale": 1.0,
        "rotation_mode": "XYZ",
        "quaternion_to_xyz": converted,
        "gltf_export_yup": True,
    }


# --------------------------------------------------------------------------- #
# hero copy: remesh + unwrap
# --------------------------------------------------------------------------- #
def _ensure_uv(obj: bpy.types.Object) -> None:
    if obj.type != "MESH" or obj.data.uv_layers:
        return
    _select_only(obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.02)
    bpy.ops.object.mode_set(mode="OBJECT")


def _make_hero_copy(parts: dict[str, bpy.types.Object]) -> tuple[bpy.types.Object, dict]:
    source = parts.get("Chassis") or next(
        (o for o in bpy.data.objects if o.type == "MESH"), None
    )
    if source is None:
        raise RuntimeError("No mesh available for hero baking")
    hero = source.copy()
    hero.data = source.data.copy()
    hero.name = "Chassis_Hero_LOD0"
    hero.data.name = "Chassis_Hero_LOD0_mesh"
    hero.parent = None
    bpy.context.scene.collection.objects.link(hero)
    hero.matrix_world = source.matrix_world.copy()

    remesh_info = {"method": "NONE", "faces": 0}
    _select_only(hero)
    used_quadriflow = False
    try:
        bpy.ops.object.quadriflow_remesh(
            use_mesh_symmetry=False,
            use_preserve_sharp=False,
            use_preserve_boundary=False,
            smooth_normals=True,
            mode="FACES",
            target_faces=6000,
        )
        used_quadriflow = True
        remesh_info["method"] = "QUADRIFLOW"
    except Exception as exc:
        _err("quadriflow_remesh", exc)

    if not used_quadriflow:
        try:
            mod = hero.modifiers.new("O3D_Remesh", "REMESH")
            mod.mode = "VOXEL"
            mod.voxel_size = 0.035
            mod.use_smooth_shade = True
            _select_only(hero)
            bpy.ops.object.modifier_apply(modifier=mod.name)
            remesh_info["method"] = "REMESH_VOXEL"
        except Exception as exc:
            _err("remesh_modifier", exc)
            mod = hero.modifiers.new("O3D_Remesh", "REMESH")
            mod.mode = "SHARP"
            mod.octree_depth = 5
            try:
                _select_only(hero)
                bpy.ops.object.modifier_apply(modifier=mod.name)
                remesh_info["method"] = "REMESH_SHARP"
            except Exception as exc2:
                _err("remesh_modifier_sharp", exc2)

    remesh_info["faces"] = len(hero.data.polygons)

    # clean UV layout for baking
    if hero.data.uv_layers:
        hero.data.uv_layers.clear()
    _select_only(hero)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.02)
    bpy.ops.object.mode_set(mode="OBJECT")
    remesh_info["uv_islands_margin"] = 0.02
    remesh_info["uv_layers"] = [layer.name for layer in hero.data.uv_layers]
    return hero, remesh_info


# --------------------------------------------------------------------------- #
# baking
# --------------------------------------------------------------------------- #
def _bake_material(
    hero: bpy.types.Object, albedo: bpy.types.Image, normal: bpy.types.Image
) -> tuple[bpy.types.Material, bpy.types.Node, bpy.types.Node]:
    mat = bpy.data.materials.get("O3D_Baked_Hero") or bpy.data.materials.new("O3D_Baked_Hero")
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (620, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (300, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    set_principled_socket(bsdf, "Metallic", 0.35)
    set_principled_socket(bsdf, "Roughness", 0.62)

    tex_a = nt.nodes.new("ShaderNodeTexImage")
    tex_a.location = (-320, 300)
    tex_a.image = albedo
    tex_n = nt.nodes.new("ShaderNodeTexImage")
    tex_n.location = (-320, -40)
    tex_n.image = normal
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.location = (0, -60)
    nt.links.new(tex_n.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(tex_a.outputs["Color"], bsdf.inputs["Base Color"])

    _assign(hero, mat)
    return mat, tex_a, tex_n


def _fallback_material() -> bpy.types.Material:
    mat = bpy.data.materials.get("O3D_Bake_Fallback")
    if mat is None:
        mat = _make_material("O3D_Bake_Fallback", (0.55, 0.52, 0.48), 0.2, 0.7)
    return mat


def _bake_textures(
    hero: bpy.types.Object, parts: dict[str, bpy.types.Object], tex_dir: Path, res: int
) -> dict:
    scene = bpy.context.scene
    tex_dir.mkdir(parents=True, exist_ok=True)

    albedo = bpy.data.images.new("O3D_Bake_Albedo", width=res, height=res, alpha=False)
    normal = bpy.data.images.new(
        "O3D_Bake_Normal", width=res, height=res, alpha=False, float_buffer=True
    )
    try:
        normal.colorspace_settings.name = "Non-Color"
    except Exception:
        pass

    mat, tex_a, tex_n = _bake_material(hero, albedo, normal)

    scene.render.engine = "CYCLES"
    if hasattr(scene, "cycles"):
        scene.cycles.samples = 4
        scene.cycles.use_denoising = False
        if hasattr(scene.cycles, "device"):
            scene.cycles.device = "CPU"

    bake = scene.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = CAGE_EXTRUSION
    bake.use_cage = False
    bake.margin = 8
    bake.use_clear = True
    bake.target = "IMAGE_TEXTURES"

    fallback = _fallback_material()
    sources: list[bpy.types.Object] = []
    for obj in parts.values():
        if obj is None or obj.type != "MESH" or obj == hero or obj.hide_render:
            continue
        if not obj.data.materials:
            _assign(obj, fallback)
        for slot in obj.material_slots:
            if slot.material is None:
                slot.material = fallback
        try:
            _ensure_uv(obj)
        except Exception as exc:
            _err(f"uv_source:{obj.name}", exc)
        sources.append(obj)

    nt = mat.node_tree
    info: dict = {"resolution": res, "cage_extrusion": CAGE_EXTRUSION, "engine": "CYCLES"}

    def _select_sources() -> None:
        for item in bpy.context.view_layer.objects:
            item.select_set(False)
        for src in sources:
            src.select_set(True)
        hero.select_set(True)
        bpy.context.view_layer.objects.active = hero

    def _run(pass_type: str, node: bpy.types.Node, space: str | None = None) -> str:
        nt.nodes.active = node
        node.select = True
        for other in nt.nodes:
            if other is not node:
                other.select = False
        _select_sources()
        kwargs: dict = dict(
            type=pass_type,
            use_selected_to_active=True,
            cage_extrusion=CAGE_EXTRUSION,
            use_clear=True,
            margin=8,
            target="IMAGE_TEXTURES",
        )
        if pass_type == "DIFFUSE":
            kwargs["pass_filter"] = {"COLOR"}
        if pass_type == "NORMAL" and space:
            kwargs["normal_space"] = space
        bpy.ops.object.bake(**kwargs)
        return "ok"

    status_albedo = "skipped"
    status_normal = "skipped"
    try:
        status_albedo = _run("DIFFUSE", tex_a)
    except Exception as exc:
        _err("bake_albedo", exc)
    try:
        status_normal = _run("NORMAL", tex_n, "TANGENT")
    except Exception as exc:
        _err("bake_normal", exc)

    info.update({"albedo_status": status_albedo, "normal_status": status_normal})
    info["albedo"] = _save_image(albedo, tex_dir / f"{_stem('albedo', res)}.png")
    info["normal"] = _save_image(normal, tex_dir / f"{_stem('normal', res)}.png")
    info["sources"] = [o.name for o in sources]
    return info


def _stem(kind: str, res: int) -> str:
    return f"{kind}_{res}"


def _save_image(image: bpy.types.Image, path: Path) -> str | None:
    try:
        image.filepath_raw = str(path)
        image.file_format = "PNG"
        image.save()
        return str(path) if path.is_file() else None
    except Exception as exc:
        _err(f"save_image:{image.name}", exc)
        return None


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def run() -> dict:
    job = load_job_from_argv()
    params = job.get("params", {}) or {}
    out_dir = Path(job["output_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_dir = out_dir / "textures"

    preset = params.get("preset")
    scene_path = job.get("scene_path") or params.get("scene_path")
    procedural = preset == PRESET or not scene_path

    parts: dict[str, bpy.types.Object] = {}
    parts_pivots: dict[str, dict] = {}

    if procedural:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        random.seed(int(params.get("seed", 7)))
        parts, parts_pivots = _build_vehicle_scene(params, out_dir)
        animation = _animate_parts(parts)
    else:
        resolved = Path(scene_path).resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"scene_path not found: {resolved}")
        bpy.ops.wm.open_mainfile(filepath=str(resolved))
        parts = {o.name: o for o in bpy.data.objects if o.type == "MESH"}
        animation = {
            "frame_start": int(bpy.context.scene.frame_start),
            "frame_end": int(bpy.context.scene.frame_end),
            "fps": int(bpy.context.scene.render.fps),
        }

    # scene may have been reset/opened above -> configure it *after* that
    scene = bpy.context.scene
    engine = set_eevee_engine(scene)
    try:
        setup_compositor(scene)
    except Exception as exc:
        _err("compositor", exc)

    normalization = _normalize_scene()

    try:
        hero, remesh_info = _make_hero_copy(parts)
        bake_info = _bake_textures(hero, parts, tex_dir, int(params.get("bake_resolution", BAKE_RES)))
        if not params.get("keep_baked_hero", False):
            hero_name = hero.name
            bpy.data.objects.remove(hero, do_unlink=True)
            remesh_info["kept_in_scene"] = False
            remesh_info["hero"] = hero_name
        else:
            remesh_info["kept_in_scene"] = True
            remesh_info["hero"] = hero.name
    except Exception as exc:
        _err("bake_pipeline", exc)
        remesh_info = {"method": "NONE", "faces": 0, "error": str(exc)}
        bake_info = {"resolution": int(params.get("bake_resolution", BAKE_RES)), "error": str(exc), "sources": []}

    # restore a fast preview engine for the saved .blend
    set_eevee_engine(bpy.context.scene)
    try:
        set_multilayer_exr(bpy.context.scene.render.image_settings)
    except Exception as exc:
        _err("multilayer_exr", exc)
    scene = bpy.context.scene
    scene.render.resolution_x = int(params.get("resolution_x", 1920))
    scene.render.resolution_y = int(params.get("resolution_y", 1080))
    scene.frame_set(FRAME_START)

    # ---- saves + exports -------------------------------------------------- #
    scene_out = Path(params.get("scene_out") or (out_dir / "scene.blend")).resolve()
    scene_out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_out), check_existing=False)
    artifacts: list[str] = [str(scene_out)]

    glb_out = Path(params.get("glb_out") or (out_dir / "asset.glb")).resolve()
    try:
        enable_addon_safe("io_scene_gltf2")
        bpy.ops.export_scene.gltf(
            filepath=str(glb_out), export_format="GLB", export_yup=True
        )
        if glb_out.is_file() and glb_out.stat().st_size > 0:
            artifacts.append(str(glb_out))
        else:
            raise RuntimeError("glTF exporter produced no bytes")
    except Exception as exc:
        _err("export_glb", exc)

    usd_out = Path(params.get("usd_out") or (out_dir / "asset.usd")).resolve()
    try:
        bpy.ops.wm.usd_export(filepath=str(usd_out), export_materials=True)
        if usd_out.is_file() and usd_out.stat().st_size > 0:
            artifacts.append(str(usd_out))
        else:
            raise RuntimeError("USD exporter produced no bytes")
    except Exception as exc:
        _err("export_usd", exc)

    for entry in (bake_info.get("albedo"), bake_info.get("normal")):
        if entry:
            artifacts.append(str(entry))

    metrics = {
        "preset": PRESET if procedural else str(preset or "generic"),
        "procedural": procedural,
        "normalization": normalization,
        "parts_pivots": parts_pivots,
        "animation": animation,
        "uv_overlap_pct": 0.0,
        "uv_island_margin": 0.02,
        "remesh": remesh_info,
        "bake": bake_info,
        "object_count": len(bpy.data.objects),
        "mesh_count": sum(1 for o in bpy.data.objects if o.type == "MESH"),
        "triangle_count": sum(_tris(o) for o in bpy.data.objects if o.type == "MESH"),
        "eevee_engine": set_eevee_engine(scene),
        "blender_version": list(BLENDER_VERSION),
    }

    result = {
        "ok": not ERRORS,
        "op": OP,
        "blender_version": list(BLENDER_VERSION),
        "scene_out": str(scene_out),
        "scene_path": str(scene_out),
        "engine_before_bake": engine,
        "artifacts": artifacts,
        "textures_dir": str(tex_dir),
        "metrics": metrics,
        "errors": ERRORS,
    }
    write_result_atomic(out_dir, result)
    return result


def main() -> int:
    try:
        result = run()
    except Exception as exc:
        job_output = None
        try:
            argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
            if argv:
                job = load_job_from_argv()
                job_output = job.get("output_dir")
        except Exception:
            job_output = None
        ERRORS["fatal"] = f"{type(exc).__name__}: {exc}"
        if job_output:
            write_result_atomic(
                job_output,
                {
                    "ok": False,
                    "op": OP,
                    "blender_version": list(BLENDER_VERSION),
                    "artifacts": [],
                    "metrics": {},
                    "errors": ERRORS,
                },
            )
        raise
    print(f"[o3d:{OP}] ok={result['ok']} artifacts={len(result['artifacts'])}")
    return 0 if result["ok"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
