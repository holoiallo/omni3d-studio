"""Blender bridge script to build Omni3D Studio's 3 pure-node `.blend` kits.

Invoked via `o3d.core.blender_runner.run_blender_job(bridge, op="build_kits", ...)`.
Generates:
  - assets/kits/kit_geonodes.blend
  - assets/kits/kit_openpbr.blend
  - assets/kits/kit_cameras_lights.blend
"""

from __future__ import annotations

import math
import sys
import traceback
from pathlib import Path
from typing import Any

import bpy

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    ensure_material_node_tree,
    load_job_from_argv,
    set_eevee_engine,
    set_principled_socket,
    write_result_atomic,
)


def _reset_empty_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    set_eevee_engine(scene)
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    try:
        scene.view_settings.view_transform = "AgX"
    except Exception:
        pass
    try:
        bpy.context.preferences.filepaths.save_version = 0
    except Exception:
        pass


def _save_clean_blend(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        bpy.context.preferences.filepaths.save_version = 0
    except Exception:
        pass
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)
    for suffix in (".blend1", ".blend2"):
        bak = path.with_name(path.name + suffix)
        if bak.exists():
            bak.unlink()
    return path.stat().st_size


def _add_gn_socket(
    nt: Any,
    name: str,
    in_out: str,
    socket_type: str,
    default: Any = None,
    min_value: float | None = None,
    max_value: float | None = None,
) -> Any:
    sock = nt.interface.new_socket(name=name, in_out=in_out, socket_type=socket_type)
    if default is not None and hasattr(sock, "default_value"):
        sock.default_value = default
    if min_value is not None and hasattr(sock, "min_value"):
        sock.min_value = min_value
    if max_value is not None and hasattr(sock, "max_value"):
        sock.max_value = max_value
    return sock


def _new_gn_group(name: str) -> tuple[Any, Any, Any]:
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.use_fake_user = True
    gin = nt.nodes.new("NodeGroupInput")
    gin.location = (-700, 0)
    gout = nt.nodes.new("NodeGroupOutput")
    gout.location = (700, 0)
    _add_gn_socket(nt, "Geometry", "OUTPUT", "NodeSocketGeometry")
    return nt, gin, gout


def _attach_gn_demo(name: str, node_group: Any, location: tuple[float, float, float]) -> Any:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    mod = obj.modifiers.new(name=node_group.name, type="NODES")
    mod.node_group = node_group
    return obj


# ---------------------------------------------------------------------------
# KIT 1: kit_geonodes.blend
# ---------------------------------------------------------------------------


def _build_gn_terrain_erosion() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_TerrainErosion")
    _add_gn_socket(nt, "Size", "INPUT", "NodeSocketFloat", default=20.0, min_value=1.0)
    _add_gn_socket(nt, "Resolution", "INPUT", "NodeSocketInt", default=48, min_value=4, max_value=256)
    _add_gn_socket(nt, "Height Scale", "INPUT", "NodeSocketFloat", default=3.5, min_value=0.0)
    _add_gn_socket(nt, "Noise Scale", "INPUT", "NodeSocketFloat", default=0.18, min_value=0.01)
    _add_gn_socket(nt, "Erosion Strength", "INPUT", "NodeSocketFloat", default=0.45, min_value=0.0, max_value=2.0)

    grid = nt.nodes.new("GeometryNodeMeshGrid")
    grid.location = (-450, 200)
    nt.links.new(gin.outputs["Size"], grid.inputs["Size X"])
    nt.links.new(gin.outputs["Size"], grid.inputs["Size Y"])
    nt.links.new(gin.outputs["Resolution"], grid.inputs["Vertices X"])
    nt.links.new(gin.outputs["Resolution"], grid.inputs["Vertices Y"])

    pos = nt.nodes.new("GeometryNodeInputPosition")
    pos.location = (-500, -150)

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-250, -50)
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.55
    nt.links.new(pos.outputs["Position"], noise.inputs["Vector"])
    nt.links.new(gin.outputs["Noise Scale"], noise.inputs["Scale"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-250, -300)
    vor.feature = "DISTANCE_TO_EDGE"
    nt.links.new(pos.outputs["Position"], vor.inputs["Vector"])
    nt.links.new(gin.outputs["Noise Scale"], vor.inputs["Scale"])

    erode_mul = nt.nodes.new("ShaderNodeMath")
    erode_mul.operation = "MULTIPLY"
    erode_mul.location = (-40, -250)
    nt.links.new(vor.outputs["Distance"], erode_mul.inputs[0])
    nt.links.new(gin.outputs["Erosion Strength"], erode_mul.inputs[1])

    sub = nt.nodes.new("ShaderNodeMath")
    sub.operation = "SUBTRACT"
    sub.location = (120, -120)
    nt.links.new(noise.outputs["Fac"], sub.inputs[0])
    nt.links.new(erode_mul.outputs["Value"], sub.inputs[1])

    height_mul = nt.nodes.new("ShaderNodeMath")
    height_mul.operation = "MULTIPLY"
    height_mul.location = (270, -120)
    nt.links.new(sub.outputs["Value"], height_mul.inputs[0])
    nt.links.new(gin.outputs["Height Scale"], height_mul.inputs[1])

    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    comb.location = (420, -120)
    nt.links.new(height_mul.outputs["Value"], comb.inputs["Z"])

    set_pos = nt.nodes.new("GeometryNodeSetPosition")
    set_pos.location = (350, 150)
    nt.links.new(grid.outputs["Mesh"], set_pos.inputs["Geometry"])
    nt.links.new(comb.outputs["Vector"], set_pos.inputs["Offset"])

    smooth = nt.nodes.new("GeometryNodeSetShadeSmooth")
    smooth.location = (530, 150)
    smooth.inputs["Shade Smooth"].default_value = True
    nt.links.new(set_pos.outputs["Geometry"], smooth.inputs["Geometry"])
    nt.links.new(smooth.outputs["Geometry"], gout.inputs["Geometry"])
    return nt


def _build_gn_frustum_scatter() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_FrustumScatter")
    _add_gn_socket(nt, "Geometry", "INPUT", "NodeSocketGeometry")
    _add_gn_socket(nt, "Camera Object", "INPUT", "NodeSocketObject")
    _add_gn_socket(nt, "Density", "INPUT", "NodeSocketFloat", default=2.0, min_value=0.0)
    _add_gn_socket(nt, "Max Distance", "INPUT", "NodeSocketFloat", default=40.0, min_value=1.0)
    _add_gn_socket(nt, "Min Scale", "INPUT", "NodeSocketFloat", default=0.5, min_value=0.01)
    _add_gn_socket(nt, "Max Scale", "INPUT", "NodeSocketFloat", default=1.4, min_value=0.01)
    _add_gn_socket(nt, "Seed", "INPUT", "NodeSocketInt", default=42)

    dist = nt.nodes.new("GeometryNodeDistributePointsOnFaces")
    dist.location = (-350, 180)
    nt.links.new(gin.outputs["Geometry"], dist.inputs["Mesh"])
    nt.links.new(gin.outputs["Density"], dist.inputs["Density"])
    nt.links.new(gin.outputs["Seed"], dist.inputs["Seed"])

    cam_info = nt.nodes.new("GeometryNodeObjectInfo")
    cam_info.location = (-450, -160)
    cam_info.transform_space = "RELATIVE"
    nt.links.new(gin.outputs["Camera Object"], cam_info.inputs["Object"])

    pos = nt.nodes.new("GeometryNodeInputPosition")
    pos.location = (-450, -340)

    vdist = nt.nodes.new("ShaderNodeVectorMath")
    vdist.operation = "DISTANCE"
    vdist.location = (-220, -240)
    nt.links.new(pos.outputs["Position"], vdist.inputs[0])
    nt.links.new(cam_info.outputs["Location"], vdist.inputs[1])

    cmp_far = nt.nodes.new("ShaderNodeMath")
    cmp_far.operation = "GREATER_THAN"
    cmp_far.location = (-20, -220)
    nt.links.new(vdist.outputs["Value"], cmp_far.inputs[0])
    nt.links.new(gin.outputs["Max Distance"], cmp_far.inputs[1])

    delete_far = nt.nodes.new("GeometryNodeDeleteGeometry")
    delete_far.location = (-40, 140)
    delete_far.domain = "POINT"
    nt.links.new(dist.outputs["Points"], delete_far.inputs["Geometry"])
    nt.links.new(cmp_far.outputs["Value"], delete_far.inputs["Selection"])

    proto = nt.nodes.new("GeometryNodeMeshCube")
    proto.location = (-40, -40)
    proto.inputs["Size"].default_value = (0.35, 0.35, 0.8)

    rand_scale = nt.nodes.new("FunctionNodeRandomValue")
    rand_scale.data_type = "FLOAT"
    rand_scale.location = (140, -140)
    nt.links.new(gin.outputs["Min Scale"], rand_scale.inputs["Min"])
    nt.links.new(gin.outputs["Max Scale"], rand_scale.inputs["Max"])
    nt.links.new(gin.outputs["Seed"], rand_scale.inputs["Seed"])

    inst = nt.nodes.new("GeometryNodeInstanceOnPoints")
    inst.location = (340, 120)
    nt.links.new(delete_far.outputs["Geometry"], inst.inputs["Points"])
    nt.links.new(proto.outputs["Mesh"], inst.inputs["Instance"])
    nt.links.new(dist.outputs["Rotation"], inst.inputs["Rotation"])
    nt.links.new(rand_scale.outputs["Value"], inst.inputs["Scale"])

    join = nt.nodes.new("GeometryNodeJoinGeometry")
    join.location = (530, 140)
    nt.links.new(gin.outputs["Geometry"], join.inputs["Geometry"])
    nt.links.new(inst.outputs["Instances"], join.inputs["Geometry"])
    nt.links.new(join.outputs["Geometry"], gout.inputs["Geometry"])
    return nt


def _build_gn_procedural_building() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_ProceduralBuilding")
    _add_gn_socket(nt, "Width", "INPUT", "NodeSocketFloat", default=8.0, min_value=1.0)
    _add_gn_socket(nt, "Depth", "INPUT", "NodeSocketFloat", default=6.0, min_value=1.0)
    _add_gn_socket(nt, "Floors", "INPUT", "NodeSocketInt", default=5, min_value=1, max_value=60)
    _add_gn_socket(nt, "Floor Height", "INPUT", "NodeSocketFloat", default=3.2, min_value=2.0)

    # Stacked floor slabs along a vertical MeshLine
    line = nt.nodes.new("GeometryNodeMeshLine")
    line.location = (-420, 220)
    line.mode = "OFFSET"
    nt.links.new(gin.outputs["Floors"], line.inputs["Count"])

    step_vec = nt.nodes.new("ShaderNodeCombineXYZ")
    step_vec.location = (-550, 40)
    nt.links.new(gin.outputs["Floor Height"], step_vec.inputs["Z"])
    nt.links.new(step_vec.outputs["Vector"], line.inputs["Offset"])

    # Floor slab module
    slab_size = nt.nodes.new("ShaderNodeCombineXYZ")
    slab_size.location = (-420, -120)
    nt.links.new(gin.outputs["Width"], slab_size.inputs["X"])
    nt.links.new(gin.outputs["Depth"], slab_size.inputs["Y"])
    slab_size.inputs["Z"].default_value = 0.45

    slab = nt.nodes.new("GeometryNodeMeshCube")
    slab.location = (-220, -120)
    nt.links.new(slab_size.outputs["Vector"], slab.inputs["Size"])

    inst_slabs = nt.nodes.new("GeometryNodeInstanceOnPoints")
    inst_slabs.location = (80, 160)
    nt.links.new(line.outputs["Mesh"], inst_slabs.inputs["Points"])
    nt.links.new(slab.outputs["Mesh"], inst_slabs.inputs["Instance"])

    # Core glass/concrete shaft
    total_h = nt.nodes.new("ShaderNodeMath")
    total_h.operation = "MULTIPLY"
    total_h.location = (-420, -320)
    nt.links.new(gin.outputs["Floors"], total_h.inputs[0])
    nt.links.new(gin.outputs["Floor Height"], total_h.inputs[1])

    core_w = nt.nodes.new("ShaderNodeMath")
    core_w.operation = "MULTIPLY"
    core_w.location = (-250, -300)
    nt.links.new(gin.outputs["Width"], core_w.inputs[0])
    core_w.inputs[1].default_value = 0.92

    core_d = nt.nodes.new("ShaderNodeMath")
    core_d.operation = "MULTIPLY"
    core_d.location = (-250, -440)
    nt.links.new(gin.outputs["Depth"], core_d.inputs[0])
    core_d.inputs[1].default_value = 0.92

    core_size = nt.nodes.new("ShaderNodeCombineXYZ")
    core_size.location = (-60, -360)
    nt.links.new(core_w.outputs["Value"], core_size.inputs["X"])
    nt.links.new(core_d.outputs["Value"], core_size.inputs["Y"])
    nt.links.new(total_h.outputs["Value"], core_size.inputs["Z"])

    core = nt.nodes.new("GeometryNodeMeshCube")
    core.location = (110, -340)
    nt.links.new(core_size.outputs["Vector"], core.inputs["Size"])

    half_h = nt.nodes.new("ShaderNodeMath")
    half_h.operation = "MULTIPLY"
    half_h.location = (110, -520)
    nt.links.new(total_h.outputs["Value"], half_h.inputs[0])
    half_h.inputs[1].default_value = 0.5

    core_offset = nt.nodes.new("ShaderNodeCombineXYZ")
    core_offset.location = (270, -500)
    nt.links.new(half_h.outputs["Value"], core_offset.inputs["Z"])

    xform = nt.nodes.new("GeometryNodeTransform")
    xform.location = (320, -260)
    nt.links.new(core.outputs["Mesh"], xform.inputs["Geometry"])
    nt.links.new(core_offset.outputs["Vector"], xform.inputs["Translation"])

    join = nt.nodes.new("GeometryNodeJoinGeometry")
    join.location = (520, 60)
    nt.links.new(inst_slabs.outputs["Instances"], join.inputs["Geometry"])
    nt.links.new(xform.outputs["Geometry"], join.inputs["Geometry"])
    nt.links.new(join.outputs["Geometry"], gout.inputs["Geometry"])
    return nt


def _build_gn_hanging_cables() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_HangingCables")
    _add_gn_socket(nt, "Span", "INPUT", "NodeSocketFloat", default=6.0, min_value=0.2)
    _add_gn_socket(nt, "Sag", "INPUT", "NodeSocketFloat", default=1.1, min_value=0.0)
    _add_gn_socket(nt, "Radius", "INPUT", "NodeSocketFloat", default=0.035, min_value=0.002)
    _add_gn_socket(nt, "Segments", "INPUT", "NodeSocketInt", default=24, min_value=4, max_value=128)

    half_span = nt.nodes.new("ShaderNodeMath")
    half_span.operation = "MULTIPLY"
    half_span.location = (-520, 140)
    nt.links.new(gin.outputs["Span"], half_span.inputs[0])
    half_span.inputs[1].default_value = 0.5

    neg_half = nt.nodes.new("ShaderNodeMath")
    neg_half.operation = "MULTIPLY"
    neg_half.location = (-360, 220)
    nt.links.new(half_span.outputs["Value"], neg_half.inputs[0])
    neg_half.inputs[1].default_value = -1.0

    start_v = nt.nodes.new("ShaderNodeCombineXYZ")
    start_v.location = (-200, 240)
    nt.links.new(neg_half.outputs["Value"], start_v.inputs["X"])
    start_v.inputs["Z"].default_value = 3.0

    end_v = nt.nodes.new("ShaderNodeCombineXYZ")
    end_v.location = (-200, 80)
    nt.links.new(half_span.outputs["Value"], end_v.inputs["X"])
    end_v.inputs["Z"].default_value = 3.0

    cline = nt.nodes.new("GeometryNodeCurvePrimitiveLine")
    cline.location = (-20, 160)
    nt.links.new(start_v.outputs["Vector"], cline.inputs["Start"])
    nt.links.new(end_v.outputs["Vector"], cline.inputs["End"])

    resamp = nt.nodes.new("GeometryNodeResampleCurve")
    resamp.location = (150, 160)
    nt.links.new(cline.outputs["Curve"], resamp.inputs["Curve"])
    nt.links.new(gin.outputs["Segments"], resamp.inputs["Count"])

    # Parabolic catenary approximation: -4 * t * (1 - t) * Sag
    sp = nt.nodes.new("GeometryNodeSplineParameter")
    sp.location = (-350, -180)

    one_minus_t = nt.nodes.new("ShaderNodeMath")
    one_minus_t.operation = "SUBTRACT"
    one_minus_t.location = (-160, -240)
    one_minus_t.inputs[0].default_value = 1.0
    nt.links.new(sp.outputs["Factor"], one_minus_t.inputs[1])

    t_prod = nt.nodes.new("ShaderNodeMath")
    t_prod.operation = "MULTIPLY"
    t_prod.location = (0, -200)
    nt.links.new(sp.outputs["Factor"], t_prod.inputs[0])
    nt.links.new(one_minus_t.outputs["Value"], t_prod.inputs[1])

    neg4_sag = nt.nodes.new("ShaderNodeMath")
    neg4_sag.operation = "MULTIPLY"
    neg4_sag.location = (0, -360)
    nt.links.new(gin.outputs["Sag"], neg4_sag.inputs[0])
    neg4_sag.inputs[1].default_value = -4.0

    z_sag = nt.nodes.new("ShaderNodeMath")
    z_sag.operation = "MULTIPLY"
    z_sag.location = (170, -240)
    nt.links.new(t_prod.outputs["Value"], z_sag.inputs[0])
    nt.links.new(neg4_sag.outputs["Value"], z_sag.inputs[1])

    sag_vec = nt.nodes.new("ShaderNodeCombineXYZ")
    sag_vec.location = (320, -240)
    nt.links.new(z_sag.outputs["Value"], sag_vec.inputs["Z"])

    set_pos = nt.nodes.new("GeometryNodeSetPosition")
    set_pos.location = (350, 120)
    nt.links.new(resamp.outputs["Curve"], set_pos.inputs["Geometry"])
    nt.links.new(sag_vec.outputs["Vector"], set_pos.inputs["Offset"])

    prof = nt.nodes.new("GeometryNodeCurvePrimitiveCircle")
    prof.location = (350, -80)
    prof.inputs["Resolution"].default_value = 12
    nt.links.new(gin.outputs["Radius"], prof.inputs["Radius"])

    c2m = nt.nodes.new("GeometryNodeCurveToMesh")
    c2m.location = (530, 80)
    c2m.inputs["Fill Caps"].default_value = True
    nt.links.new(set_pos.outputs["Geometry"], c2m.inputs["Curve"])
    nt.links.new(prof.outputs["Curve"], c2m.inputs["Profile Curve"])
    nt.links.new(c2m.outputs["Mesh"], gout.inputs["Geometry"])
    return nt


def _build_gn_voronoi_fracture() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_VoronoiFracture")
    _add_gn_socket(nt, "Geometry", "INPUT", "NodeSocketGeometry")
    _add_gn_socket(nt, "Cell Scale", "INPUT", "NodeSocketFloat", default=2.5, min_value=0.1)
    _add_gn_socket(nt, "Explode", "INPUT", "NodeSocketFloat", default=0.35, min_value=0.0)
    _add_gn_socket(nt, "Thickness", "INPUT", "NodeSocketFloat", default=0.08, min_value=0.0)

    subdiv = nt.nodes.new("GeometryNodeSubdivideMesh")
    subdiv.location = (-420, 160)
    subdiv.inputs["Level"].default_value = 2
    nt.links.new(gin.outputs["Geometry"], subdiv.inputs["Mesh"])

    split = nt.nodes.new("GeometryNodeSplitEdges")
    split.location = (-220, 160)
    nt.links.new(subdiv.outputs["Mesh"], split.inputs["Mesh"])

    extrude = nt.nodes.new("GeometryNodeExtrudeMesh")
    extrude.location = (-20, 160)
    extrude.inputs["Individual"].default_value = True
    nt.links.new(split.outputs["Mesh"], extrude.inputs["Mesh"])
    nt.links.new(gin.outputs["Thickness"], extrude.inputs["Offset Scale"])

    pos = nt.nodes.new("GeometryNodeInputPosition")
    pos.location = (-420, -180)

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-200, -180)
    nt.links.new(pos.outputs["Position"], vor.inputs["Vector"])
    nt.links.new(gin.outputs["Cell Scale"], vor.inputs["Scale"])

    nrm = nt.nodes.new("GeometryNodeInputNormal")
    nrm.location = (-200, -380)

    scaled_explode = nt.nodes.new("ShaderNodeMath")
    scaled_explode.operation = "MULTIPLY"
    scaled_explode.location = (0, -240)
    nt.links.new(vor.outputs["Distance"], scaled_explode.inputs[0])
    nt.links.new(gin.outputs["Explode"], scaled_explode.inputs[1])

    disp = nt.nodes.new("ShaderNodeVectorMath")
    disp.operation = "SCALE"
    disp.location = (180, -240)
    nt.links.new(nrm.outputs["Normal"], disp.inputs[0])
    nt.links.new(scaled_explode.outputs["Value"], disp.inputs["Scale"])

    set_pos = nt.nodes.new("GeometryNodeSetPosition")
    set_pos.location = (380, 120)
    nt.links.new(extrude.outputs["Mesh"], set_pos.inputs["Geometry"])
    nt.links.new(disp.outputs["Vector"], set_pos.inputs["Offset"])
    nt.links.new(set_pos.outputs["Geometry"], gout.inputs["Geometry"])
    return nt


def _build_gn_mograph_cloner() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_MoGraphCloner")
    _add_gn_socket(nt, "Geometry", "INPUT", "NodeSocketGeometry")
    _add_gn_socket(nt, "Count", "INPUT", "NodeSocketInt", default=8, min_value=1, max_value=256)
    _add_gn_socket(nt, "Step Offset", "INPUT", "NodeSocketVector", default=(1.2, 0.0, 0.25))
    _add_gn_socket(nt, "Step Rotation", "INPUT", "NodeSocketVector", default=(0.0, 0.0, 0.26))
    _add_gn_socket(nt, "Scale Taper", "INPUT", "NodeSocketFloat", default=0.92, min_value=0.1, max_value=2.0)

    line = nt.nodes.new("GeometryNodeMeshLine")
    line.location = (-400, 180)
    line.mode = "OFFSET"
    nt.links.new(gin.outputs["Count"], line.inputs["Count"])
    nt.links.new(gin.outputs["Step Offset"], line.inputs["Offset"])

    idx = nt.nodes.new("GeometryNodeInputIndex")
    idx.location = (-420, -120)

    rot_mul = nt.nodes.new("ShaderNodeVectorMath")
    rot_mul.operation = "SCALE"
    rot_mul.location = (-160, -100)
    nt.links.new(gin.outputs["Step Rotation"], rot_mul.inputs[0])
    nt.links.new(idx.outputs["Index"], rot_mul.inputs["Scale"])

    scale_pow = nt.nodes.new("ShaderNodeMath")
    scale_pow.operation = "POWER"
    scale_pow.location = (-160, -300)
    nt.links.new(gin.outputs["Scale Taper"], scale_pow.inputs[0])
    nt.links.new(idx.outputs["Index"], scale_pow.inputs[1])

    inst = nt.nodes.new("GeometryNodeInstanceOnPoints")
    inst.location = (220, 120)
    nt.links.new(line.outputs["Mesh"], inst.inputs["Points"])
    nt.links.new(gin.outputs["Geometry"], inst.inputs["Instance"])
    nt.links.new(rot_mul.outputs["Vector"], inst.inputs["Rotation"])
    nt.links.new(scale_pow.outputs["Value"], inst.inputs["Scale"])
    nt.links.new(inst.outputs["Instances"], gout.inputs["Geometry"])
    return nt


def _build_gn_spring_effector() -> Any:
    nt, gin, gout = _new_gn_group("O3D_GN_SpringEffector")
    _add_gn_socket(nt, "Geometry", "INPUT", "NodeSocketGeometry")
    _add_gn_socket(nt, "Amplitude", "INPUT", "NodeSocketFloat", default=0.45, min_value=0.0)
    _add_gn_socket(nt, "Frequency", "INPUT", "NodeSocketFloat", default=6.0, min_value=0.1)
    _add_gn_socket(nt, "Damping", "INPUT", "NodeSocketFloat", default=0.8, min_value=0.0)

    stime = nt.nodes.new("GeometryNodeInputSceneTime")
    stime.location = (-520, -120)

    # Damped harmonic wave: Amplitude * exp(-Damping * t) * sin(Frequency * t + index * 0.35)
    neg_damp = nt.nodes.new("ShaderNodeMath")
    neg_damp.operation = "MULTIPLY"
    neg_damp.location = (-320, -40)
    nt.links.new(gin.outputs["Damping"], neg_damp.inputs[0])
    neg_damp.inputs[1].default_value = -1.0

    damp_t = nt.nodes.new("ShaderNodeMath")
    damp_t.operation = "MULTIPLY"
    damp_t.location = (-160, -40)
    nt.links.new(neg_damp.outputs["Value"], damp_t.inputs[0])
    nt.links.new(stime.outputs["Seconds"], damp_t.inputs[1])

    decay = nt.nodes.new("ShaderNodeMath")
    decay.operation = "EXPONENT"
    decay.location = (0, -40)
    nt.links.new(damp_t.outputs["Value"], decay.inputs[0])

    idx = nt.nodes.new("GeometryNodeInputIndex")
    idx.location = (-520, -320)

    idx_phase = nt.nodes.new("ShaderNodeMath")
    idx_phase.operation = "MULTIPLY"
    idx_phase.location = (-320, -320)
    nt.links.new(idx.outputs["Index"], idx_phase.inputs[0])
    idx_phase.inputs[1].default_value = 0.35

    freq_t = nt.nodes.new("ShaderNodeMath")
    freq_t.operation = "MULTIPLY"
    freq_t.location = (-320, -200)
    nt.links.new(gin.outputs["Frequency"], freq_t.inputs[0])
    nt.links.new(stime.outputs["Seconds"], freq_t.inputs[1])

    phase = nt.nodes.new("ShaderNodeMath")
    phase.operation = "ADD"
    phase.location = (-160, -240)
    nt.links.new(freq_t.outputs["Value"], phase.inputs[0])
    nt.links.new(idx_phase.outputs["Value"], phase.inputs[1])

    wave = nt.nodes.new("ShaderNodeMath")
    wave.operation = "SINE"
    wave.location = (0, -240)
    nt.links.new(phase.outputs["Value"], wave.inputs[0])

    env_wave = nt.nodes.new("ShaderNodeMath")
    env_wave.operation = "MULTIPLY"
    env_wave.location = (160, -140)
    nt.links.new(decay.outputs["Value"], env_wave.inputs[0])
    nt.links.new(wave.outputs["Value"], env_wave.inputs[1])

    z_val = nt.nodes.new("ShaderNodeMath")
    z_val.operation = "MULTIPLY"
    z_val.location = (300, -140)
    nt.links.new(env_wave.outputs["Value"], z_val.inputs[0])
    nt.links.new(gin.outputs["Amplitude"], z_val.inputs[1])

    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    comb.location = (440, -140)
    nt.links.new(z_val.outputs["Value"], comb.inputs["Z"])

    set_pos = nt.nodes.new("GeometryNodeSetPosition")
    set_pos.location = (440, 140)
    nt.links.new(gin.outputs["Geometry"], set_pos.inputs["Geometry"])
    nt.links.new(comb.outputs["Vector"], set_pos.inputs["Offset"])
    nt.links.new(set_pos.outputs["Geometry"], gout.inputs["Geometry"])
    return nt


def build_kit_geonodes(path: Path) -> dict[str, Any]:
    _reset_empty_scene()
    groups = [
        _build_gn_terrain_erosion(),
        _build_gn_frustum_scatter(),
        _build_gn_procedural_building(),
        _build_gn_hanging_cables(),
        _build_gn_voronoi_fracture(),
        _build_gn_mograph_cloner(),
        _build_gn_spring_effector(),
    ]
    # Add compact demo objects so the kit is immediately inspectable
    for idx, ng in enumerate(groups):
        _attach_gn_demo(f"Demo_{ng.name}", ng, (idx * 10.0, 0.0, 0.0))

    size = _save_clean_blend(path)
    return {
        "path": str(path),
        "bytes": size,
        "node_groups": [g.name for g in groups],
    }


# ---------------------------------------------------------------------------
# KIT 2: kit_openpbr.blend
# ---------------------------------------------------------------------------


def _new_material(name: str) -> tuple[Any, Any, Any, Any]:
    mat = bpy.data.materials.new(name=name)
    mat.use_fake_user = True
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (550, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (180, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat, nt, bsdf, out


def _build_ng_anti_tiling_voronoi() -> Any:
    nt = bpy.data.node_groups.new("O3D_NG_AntiTilingVoronoi", "ShaderNodeTree")
    nt.use_fake_user = True
    nt.interface.new_socket("Vector", in_out="INPUT", socket_type="NodeSocketVector")
    s_scale = nt.interface.new_socket("Cell Scale", in_out="INPUT", socket_type="NodeSocketFloat")
    s_scale.default_value = 3.0
    s_jit = nt.interface.new_socket("Jitter Strength", in_out="INPUT", socket_type="NodeSocketFloat")
    s_jit.default_value = 0.65
    nt.interface.new_socket("Vector", in_out="OUTPUT", socket_type="NodeSocketVector")
    nt.interface.new_socket("Cell Color", in_out="OUTPUT", socket_type="NodeSocketColor")

    gin = nt.nodes.new("NodeGroupInput")
    gin.location = (-500, 0)
    gout = nt.nodes.new("NodeGroupOutput")
    gout.location = (450, 0)

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-220, -100)
    nt.links.new(gin.outputs["Vector"], vor.inputs["Vector"])
    nt.links.new(gin.outputs["Cell Scale"], vor.inputs["Scale"])

    vscale = nt.nodes.new("ShaderNodeVectorMath")
    vscale.operation = "SCALE"
    vscale.location = (20, -100)
    nt.links.new(vor.outputs["Color"], vscale.inputs[0])
    nt.links.new(gin.outputs["Jitter Strength"], vscale.inputs["Scale"])

    vadd = nt.nodes.new("ShaderNodeVectorMath")
    vadd.operation = "ADD"
    vadd.location = (220, 60)
    nt.links.new(gin.outputs["Vector"], vadd.inputs[0])
    nt.links.new(vscale.outputs["Vector"], vadd.inputs[1])

    nt.links.new(vadd.outputs["Vector"], gout.inputs["Vector"])
    nt.links.new(vor.outputs["Color"], gout.inputs["Cell Color"])
    return nt


def _build_mat_car_paint() -> Any:
    mat, nt, bsdf, _ = _new_material("O3D_Mat_CarPaint")
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.location = (-450, 180)
    lw.inputs["Blend"].default_value = 0.35

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-180, 220)
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.02, 0.09, 0.32, 1.0)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = (0.005, 0.02, 0.12, 1.0)
    nt.links.new(lw.outputs["Facing"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    flake = nt.nodes.new("ShaderNodeTexVoronoi")
    flake.location = (-450, -140)
    flake.inputs["Scale"].default_value = 260.0

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-140, -160)
    bump.inputs["Strength"].default_value = 0.06
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(flake.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    set_principled_socket(bsdf, "Metallic", 0.88)
    set_principled_socket(bsdf, "Roughness", 0.22)
    set_principled_socket(bsdf, "Coat Weight", 1.0)
    set_principled_socket(bsdf, "Coat Roughness", 0.03)
    set_principled_socket(bsdf, "Coat IOR", 1.56)
    return mat


def _build_mat_anodized_aluminum() -> Any:
    mat, nt, bsdf, _ = _new_material("O3D_Mat_AnodizedAluminum")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-680, 0)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-480, 0)
    mapping.inputs["Scale"].default_value = (1.0, 24.0, 1.0)
    nt.links.new(tc.outputs["Object"], mapping.inputs["Vector"])

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-260, 40)
    noise.inputs["Scale"].default_value = 45.0
    noise.inputs["Detail"].default_value = 8.0
    nt.links.new(mapping.outputs["Vector"], noise.inputs["Vector"])

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.location = (-40, 80)
    mr.inputs["To Min"].default_value = 0.18
    mr.inputs["To Max"].default_value = 0.34
    nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-40, -140)
    bump.inputs["Strength"].default_value = 0.05
    bump.inputs["Distance"].default_value = 0.001
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    set_principled_socket(bsdf, "Base Color", (0.72, 0.74, 0.77, 1.0))
    set_principled_socket(bsdf, "Metallic", 1.0)
    set_principled_socket(bsdf, "Anisotropic", 0.65)
    set_principled_socket(bsdf, "Coat Weight", 0.25)
    set_principled_socket(bsdf, "Coat Roughness", 0.14)
    return mat


def _build_mat_dispersion_glass() -> Any:
    mat, nt, bsdf, _ = _new_material("O3D_Mat_DispersionGlass")
    set_principled_socket(bsdf, "Base Color", (0.98, 0.99, 1.0, 1.0))
    set_principled_socket(bsdf, "Metallic", 0.0)
    set_principled_socket(bsdf, "Roughness", 0.015)
    set_principled_socket(bsdf, "IOR", 1.52)
    set_principled_socket(bsdf, "Transmission Weight", 1.0)
    set_principled_socket(bsdf, "Transmission Dispersion Scale", 1.0)
    set_principled_socket(bsdf, "Transmission Dispersion Abbe Number", 45.0)
    set_principled_socket(bsdf, "Thin Wall", False)
    return mat


def _build_mat_curvature_wear(anti_tile_ng: Any) -> Any:
    mat, nt, bsdf, _ = _new_material("O3D_Mat_CurvatureWear")
    geom = nt.nodes.new("ShaderNodeNewGeometry")
    geom.location = (-680, 220)

    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.location = (-680, 0)
    ao.samples = 8
    ao.inputs["Distance"].default_value = 0.35

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-860, -240)
    at = nt.nodes.new("ShaderNodeGroup")
    at.node_tree = anti_tile_ng
    at.location = (-640, -240)
    nt.links.new(tc.outputs["Object"], at.inputs["Vector"])

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-440, -220)
    noise.inputs["Scale"].default_value = 9.0
    noise.inputs["Detail"].default_value = 8.0
    nt.links.new(at.outputs["Vector"], noise.inputs["Vector"])

    edge_ramp = nt.nodes.new("ShaderNodeValToRGB")
    edge_ramp.location = (-360, 220)
    edge_ramp.color_ramp.elements[0].position = 0.50
    edge_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    edge_ramp.color_ramp.elements[1].position = 0.58
    edge_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(geom.outputs["Pointiness"], edge_ramp.inputs["Fac"])

    wear_mask = nt.nodes.new("ShaderNodeMath")
    wear_mask.operation = "MULTIPLY"
    wear_mask.location = (-100, 160)
    nt.links.new(edge_ramp.outputs["Color"], wear_mask.inputs[0])
    nt.links.new(noise.outputs["Fac"], wear_mask.inputs[1])

    mix_col = nt.nodes.new("ShaderNodeMix")
    mix_col.data_type = "RGBA"
    mix_col.location = (-20, 340)
    mix_col.inputs[6].default_value = (0.14, 0.19, 0.16, 1.0)  # painted olive steel
    mix_col.inputs[7].default_value = (0.68, 0.70, 0.72, 1.0)  # bare chipped metal
    nt.links.new(wear_mask.outputs["Value"], mix_col.inputs["Factor"])
    nt.links.new(mix_col.outputs[2], bsdf.inputs["Base Color"])

    nt.links.new(wear_mask.outputs["Value"], bsdf.inputs["Metallic"])

    rough_map = nt.nodes.new("ShaderNodeMapRange")
    rough_map.location = (-20, -40)
    rough_map.inputs["To Min"].default_value = 0.25
    rough_map.inputs["To Max"].default_value = 0.68
    nt.links.new(ao.outputs["AO"], rough_map.inputs["Value"])
    nt.links.new(rough_map.outputs["Result"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-20, -260)
    bump.inputs["Strength"].default_value = 0.12
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _build_mat_skin_sss() -> Any:
    mat, nt, bsdf, _ = _new_material("O3D_Mat_SkinSSS")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-360, -140)
    noise.inputs["Scale"].default_value = 180.0
    noise.inputs["Detail"].default_value = 10.0

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-120, -160)
    bump.inputs["Strength"].default_value = 0.04
    bump.inputs["Distance"].default_value = 0.001
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    set_principled_socket(bsdf, "Base Color", (0.76, 0.54, 0.44, 1.0))
    set_principled_socket(bsdf, "Metallic", 0.0)
    set_principled_socket(bsdf, "Roughness", 0.38)
    set_principled_socket(bsdf, "Specular IOR Level", 0.48)
    set_principled_socket(bsdf, "Subsurface Weight", 0.85)
    set_principled_socket(bsdf, "Subsurface Scale", 0.012)
    set_principled_socket(bsdf, "Subsurface Radius", (1.0, 0.35, 0.18))
    set_principled_socket(bsdf, "Subsurface IOR", 1.4)
    set_principled_socket(bsdf, "Coat Weight", 0.12)
    set_principled_socket(bsdf, "Coat Roughness", 0.28)
    return mat


def _build_mat_blackbody_pyro() -> Any:
    mat = bpy.data.materials.new(name="O3D_Mat_BlackbodyPyro")
    mat.use_fake_user = True
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (520, 0)

    vol = nt.nodes.new("ShaderNodeVolumePrincipled")
    vol.location = (180, 0)
    vol.inputs["Color"].default_value = (0.16, 0.15, 0.14, 1.0)
    vol.inputs["Density"].default_value = 4.0
    vol.inputs["Anisotropy"].default_value = 0.35
    vol.inputs["Blackbody Intensity"].default_value = 3.5
    vol.inputs["Temperature"].default_value = 2600.0
    if "Density Attribute" in vol.inputs:
        vol.inputs["Density Attribute"].default_value = "density"
    if "Temperature Attribute" in vol.inputs:
        vol.inputs["Temperature Attribute"].default_value = "temperature"

    bb = nt.nodes.new("ShaderNodeBlackbody")
    bb.location = (-180, -180)
    bb.inputs["Temperature"].default_value = 3200.0
    nt.links.new(bb.outputs["Color"], vol.inputs["Blackbody Tint"])
    nt.links.new(vol.outputs["Volume"], out.inputs["Volume"])
    return mat


def _build_mat_npr_halftone() -> Any:
    mat = bpy.data.materials.new(name="O3D_Mat_NPR_Halftone")
    mat.use_fake_user = True
    nt = ensure_material_node_tree(mat)
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (620, 0)

    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff.location = (-460, 120)
    diff.inputs["Color"].default_value = (0.95, 0.92, 0.86, 1.0)

    s2rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    s2rgb.location = (-260, 120)
    nt.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-660, -180)

    dots = nt.nodes.new("ShaderNodeTexVoronoi")
    dots.location = (-420, -180)
    dots.inputs["Scale"].default_value = 65.0
    dots.inputs["Randomness"].default_value = 0.0
    nt.links.new(tc.outputs["Window"], dots.inputs["Vector"])

    # Combine luminance with halftone pattern
    add_n = nt.nodes.new("ShaderNodeMath")
    add_n.operation = "SUBTRACT"
    add_n.location = (-40, 20)
    nt.links.new(s2rgb.outputs["Color"], add_n.inputs[0])

    dot_scale = nt.nodes.new("ShaderNodeMath")
    dot_scale.operation = "MULTIPLY"
    dot_scale.location = (-220, -160)
    nt.links.new(dots.outputs["Distance"], dot_scale.inputs[0])
    dot_scale.inputs[1].default_value = 0.28
    nt.links.new(dot_scale.outputs["Value"], add_n.inputs[1])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (180, 100)
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.10, 0.12, 0.22, 1.0)
    e1 = ramp.color_ramp.elements.new(0.28)
    e1.color = (0.86, 0.34, 0.24, 1.0)
    ramp.color_ramp.elements[2].position = 0.62
    ramp.color_ramp.elements[2].color = (0.98, 0.94, 0.84, 1.0)
    nt.links.new(add_n.outputs["Value"], ramp.inputs["Fac"])

    em = nt.nodes.new("ShaderNodeEmission")
    em.location = (420, 80)
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(ramp.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def build_kit_openpbr(path: Path) -> dict[str, Any]:
    _reset_empty_scene()
    anti_tile = _build_ng_anti_tiling_voronoi()
    mats = [
        _build_mat_car_paint(),
        _build_mat_anodized_aluminum(),
        _build_mat_dispersion_glass(),
        _build_mat_curvature_wear(anti_tile),
        _build_mat_skin_sss(),
        _build_mat_blackbody_pyro(),
        _build_mat_npr_halftone(),
    ]
    # Add compact preview spheres so shaders are immediately previewable
    for idx, mat in enumerate(mats):
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=24, ring_count=16, radius=0.45, location=(idx * 1.4, 0.0, 0.45)
        )
        obj = bpy.context.active_object
        obj.name = f"Swatch_{mat.name}"
        obj.data.materials.append(mat)

    size = _save_clean_blend(path)
    return {
        "path": str(path),
        "bytes": size,
        "materials": [m.name for m in mats],
        "node_groups": [anti_tile.name],
    }


# ---------------------------------------------------------------------------
# KIT 3: kit_cameras_lights.blend
# ---------------------------------------------------------------------------


def _make_camera(
    name: str,
    collection: Any,
    location: tuple[float, float, float],
    sensor_width: float,
    sensor_height: float,
    lens: float,
    fstop: float,
    target_empty: Any,
    aperture_ratio: float = 1.0,
) -> Any:
    cam_data = bpy.data.cameras.new(name)
    cam_data.use_fake_user = True
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = sensor_width
    cam_data.sensor_height = sensor_height
    cam_data.lens = lens
    cam_data.clip_start = 0.05
    cam_data.clip_end = 2000.0
    cam_data.passepartout_alpha = 0.85
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = target_empty
    cam_data.dof.aperture_fstop = fstop
    cam_data.dof.aperture_blades = 7
    cam_data.dof.aperture_ratio = aperture_ratio

    cam_obj = bpy.data.objects.new(name, cam_data)
    cam_obj.location = location
    collection.objects.link(cam_obj)

    con = cam_obj.constraints.new(type="DAMPED_TRACK")
    con.target = target_empty
    con.track_axis = "TRACK_NEGATIVE_Z"
    return cam_obj


def _make_softbox_area_light(
    name: str,
    collection: Any,
    location: tuple[float, float, float],
    target_empty: Any,
    energy: float,
    size_x: float,
    size_y: float,
    kelvin: float,
    spread_deg: float = 95.0,
) -> Any:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.use_fake_user = True
    ldata.shape = "RECTANGLE"
    ldata.size = size_x
    ldata.size_y = size_y
    ldata.energy = energy
    if hasattr(ldata, "spread"):
        ldata.spread = math.radians(spread_deg)

    # Gradient softbox falloff node tree
    nt = ensure_material_node_tree(ldata)
    if nt is not None:
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputLight")
        out.location = (460, 0)
        em = nt.nodes.new("ShaderNodeEmission")
        em.location = (220, 0)
        em.inputs["Strength"].default_value = 1.0

        geom = nt.nodes.new("ShaderNodeNewGeometry")
        geom.location = (-560, 120)
        mapping = nt.nodes.new("ShaderNodeMapping")
        mapping.location = (-360, 120)
        mapping.inputs["Location"].default_value = (-1.0, -1.0, 0.0)
        mapping.inputs["Scale"].default_value = (2.0, 2.0, 1.0)
        nt.links.new(geom.outputs["Parametric"], mapping.inputs["Vector"])

        grad = nt.nodes.new("ShaderNodeTexGradient")
        grad.gradient_type = "QUADRATIC_SPHERE"
        grad.location = (-160, 120)
        nt.links.new(mapping.outputs["Vector"], grad.inputs["Vector"])

        bb = nt.nodes.new("ShaderNodeBlackbody")
        bb.location = (-160, -120)
        bb.inputs["Temperature"].default_value = kelvin

        mul = nt.nodes.new("ShaderNodeMix")
        mul.data_type = "RGBA"
        mul.blend_type = "MULTIPLY"
        mul.inputs["Factor"].default_value = 1.0
        mul.location = (40, 40)
        nt.links.new(bb.outputs["Color"], mul.inputs[6])
        nt.links.new(grad.outputs["Color"], mul.inputs[7])
        nt.links.new(mul.outputs[2], em.inputs["Color"])
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])

    lobj = bpy.data.objects.new(name, ldata)
    lobj.location = location
    collection.objects.link(lobj)

    con = lobj.constraints.new(type="TRACK_TO")
    con.target = target_empty
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    return lobj


def build_kit_cameras_lights(path: Path) -> dict[str, Any]:
    _reset_empty_scene()
    scene = bpy.context.scene
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.fps = 24

    col_cams = bpy.data.collections.new("O3D_Cameras")
    col_cams.use_fake_user = True
    scene.collection.children.link(col_cams)

    col_lights = bpy.data.collections.new("O3D_Studio_Lighting")
    col_lights.use_fake_user = True
    scene.collection.children.link(col_lights)

    target = bpy.data.objects.new("O3D_Cam_Target", None)
    target.empty_display_type = "SPHERE"
    target.empty_display_size = 0.25
    target.location = (0.0, 0.0, 1.0)
    col_cams.objects.link(target)

    cam_arri = _make_camera(
        "O3D_Cam_ARRI_Alexa65",
        col_cams,
        location=(0.0, -5.5, 1.45),
        sensor_width=54.12,
        sensor_height=25.58,
        lens=50.0,
        fstop=2.0,
        target_empty=target,
    )
    cam_imax = _make_camera(
        "O3D_Cam_IMAX70",
        col_cams,
        location=(2.2, -6.0, 1.6),
        sensor_width=70.41,
        sensor_height=52.63,
        lens=65.0,
        fstop=2.8,
        target_empty=target,
    )
    cam_ana = _make_camera(
        "O3D_Cam_Anamorphic239",
        col_cams,
        location=(-2.2, -5.8, 1.35),
        sensor_width=36.0,
        sensor_height=15.06,
        lens=50.0,
        fstop=2.0,
        target_empty=target,
        aperture_ratio=2.0,
    )
    scene.camera = cam_arri

    # 3-point gradient softbox rig
    key = _make_softbox_area_light(
        "O3D_Light_Key_Softbox",
        col_lights,
        location=(-3.2, -2.8, 3.0),
        target_empty=target,
        energy=420.0,
        size_x=2.4,
        size_y=1.6,
        kelvin=5600.0,
        spread_deg=85.0,
    )
    fill = _make_softbox_area_light(
        "O3D_Light_Fill_Bounce",
        col_lights,
        location=(3.8, -3.2, 2.2),
        target_empty=target,
        energy=110.0,
        size_x=3.2,
        size_y=2.0,
        kelvin=6500.0,
        spread_deg=115.0,
    )
    rim = _make_softbox_area_light(
        "O3D_Light_Rim_Edge",
        col_lights,
        location=(2.6, 3.4, 2.9),
        target_empty=target,
        energy=280.0,
        size_x=0.45,
        size_y=2.2,
        kelvin=5000.0,
        spread_deg=60.0,
    )

    # Negative fill light-absorbing flag on shadow side
    bpy.ops.mesh.primitive_plane_add(size=2.6, location=(2.6, -0.6, 1.4))
    neg_flag = bpy.context.active_object
    neg_flag.name = "O3D_Flag_NegativeFill"
    neg_flag.rotation_euler = (math.radians(90.0), 0.0, math.radians(-70.0))
    for c in list(neg_flag.users_collection):
        c.objects.unlink(neg_flag)
    col_lights.objects.link(neg_flag)

    mat_neg, _, bsdf_neg, _ = _new_material("O3D_Mat_NegativeFill")
    set_principled_socket(bsdf_neg, "Base Color", (0.008, 0.008, 0.008, 1.0))
    set_principled_socket(bsdf_neg, "Roughness", 0.98)
    set_principled_socket(bsdf_neg, "Specular IOR Level", 0.0)
    neg_flag.data.materials.append(mat_neg)

    # Dark studio world
    world = bpy.data.worlds.new("O3D_Studio_World")
    world.use_fake_user = True
    scene.world = world
    wnt = ensure_material_node_tree(world)
    if wnt is not None:
        wnt.nodes.clear()
        wout = wnt.nodes.new("ShaderNodeOutputWorld")
        wbg = wnt.nodes.new("ShaderNodeBackground")
        wbg.inputs["Color"].default_value = (0.015, 0.017, 0.022, 1.0)
        wbg.inputs["Strength"].default_value = 0.25
        wnt.links.new(wbg.outputs["Background"], wout.inputs["Surface"])

    size = _save_clean_blend(path)
    return {
        "path": str(path),
        "bytes": size,
        "cameras": [cam_arri.name, cam_imax.name, cam_ana.name],
        "lights": [key.name, fill.name, rim.name, neg_flag.name],
    }


def main() -> None:
    job = load_job_from_argv()
    out_dir = Path(job["output_dir"])
    params = job.get("params") or {}
    kits_dir_raw = params.get("kits_dir")
    if kits_dir_raw:
        kits_dir = Path(kits_dir_raw).expanduser().resolve()
    else:
        kits_dir = Path(__file__).resolve().parents[2] / "assets" / "kits"
    kits_dir.mkdir(parents=True, exist_ok=True)

    try:
        geo_info = build_kit_geonodes(kits_dir / "kit_geonodes.blend")
        pbr_info = build_kit_openpbr(kits_dir / "kit_openpbr.blend")
        cam_info = build_kit_cameras_lights(kits_dir / "kit_cameras_lights.blend")
        total_bytes = geo_info["bytes"] + pbr_info["bytes"] + cam_info["bytes"]
        payload = {
            "ok": True,
            "op": job.get("op", "build_kits"),
            "blender_version": list(BLENDER_VERSION),
            "artifacts": {
                "kit_geonodes": geo_info["path"],
                "kit_openpbr": pbr_info["path"],
                "kit_cameras_lights": cam_info["path"],
            },
            "metrics": {
                "total_bytes": total_bytes,
                "total_mb": round(total_bytes / (1024 * 1024), 4),
                "kits": {
                    "kit_geonodes": geo_info,
                    "kit_openpbr": pbr_info,
                    "kit_cameras_lights": cam_info,
                },
            },
            "errors": [],
        }
        write_result_atomic(out_dir, payload)
    except Exception as exc:
        payload = {
            "ok": False,
            "op": job.get("op", "build_kits"),
            "blender_version": list(BLENDER_VERSION),
            "artifacts": {},
            "metrics": {},
            "errors": [f"{type(exc).__name__}: {exc}", traceback.format_exc()],
        }
        write_result_atomic(out_dir, payload)
        raise


if __name__ == "__main__":
    main()
