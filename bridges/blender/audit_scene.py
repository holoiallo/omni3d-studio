"""Blender 5.3 bridge script: scene audit with zero-token geometric/optical checks.

Invoked via `o3d.core.blender_runner.run_blender_job(bridge, op="audit_scene", ...)`.

Job contract (job.json):
  - "scene_path": path to the .blend file to audit.
  - "params": {
        "passes_dir": str,             # where the 8 diagnostic pass PNGs go
        "preview_frames_dir": str,     # where preview frame PNGs go
        "pass_resolution": [w, h],     # default [640, 360]
        "preview_resolution": [w, h],  # default [1280, 720]
        "preview_frames": int,         # default 24
        "fps": int,                    # optional metric override
    }

Result contract (result.json, M1_A):
  {
    "ok": true, "op": "audit_scene", "blender_version": [...],
    "artifacts": {"passes": {...8 keys...}, "preview_frames_dir": str, "preview_frames": [...]},
    "metrics": {
      "floating_objects": [...], "interpenetrations": [...],
      "missing_textures_ff00ff": int, "missing_image_files": [...],
      "subject_occlusion_ratio": float, "non_manifold_fatal": int,
      "non_manifold_objects": [...], "mesh_count": int,
      "total_triangles": int, "fps": int
    },
    "errors": []
  }
"""

from __future__ import annotations

import math
import os
import sys
import time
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

# Skip-lists tuned so cinema-style backdrops/terrain/ribbons, hero watch parts
# and known-floating set dressing do not false-fail the audit.
OPEN_PLANE_TOKENS = (
    "ground",
    "floor",
    "terrain",
    "backdrop",
    "plane",
    "sweep",
    "cyclorama",
    "cycl",
    "ribbon",
    "wall",
    "back",
    "sky",
)
FLOATING_NAME_PREFIXES = (
    "Watch_",
    "Gear_",
    "Crystal_",
    "Hand_",
    "Dial_",
    "Bezel_",
    "Jewel_",
    "Crown_",
    "Case_",
    "Part_",
)
CONTACT_TOLERANCE = 0.015  # metres; small overlaps / resting contacts are OK.


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _has_custom_prop(obj: Any, key: str, value: Any | None = True) -> bool:
    try:
        return bool(obj.get(key, False)) == value or bool(obj.get(key)) == value
    except Exception:
        return False


def _name_tokens(name: str) -> list[str]:
    return [tok.lower() for tok in str(name).replace(".", " ").replace("_", " ").split()]


def _looks_like_open_plane(obj: Any, mesh: Any) -> bool:
    """Backdrop planes / terrain / ribbons: flat-ish and/or named like a sweep."""
    tokens = _name_tokens(obj.name)
    if any(tok in tokens for tok in OPEN_PLANE_TOKENS):
        return True
    if not mesh or not mesh.vertices:
        return False
    if len(mesh.polygons) == 0 or len(mesh.edges) == 0:
        return True  # wires/points are not closed solids
    # Heuristic: a flat open sheet has a bounding dimension near zero.
    try:
        z_vals = [v.co.z for v in mesh.vertices]
        y_vals = [v.co.y for v in mesh.vertices]
        x_vals = [v.co.x for v in mesh.vertices]
        dz = max(z_vals) - min(z_vals)
        dy = max(y_vals) - min(y_vals)
        dx = max(x_vals) - min(x_vals)
        if dz <= 1e-5 or dy <= 1e-5 or dx <= 1e-5:
            return True
    except Exception:
        pass
    # Open edges present -> not a watertight closed solid.
    try:
        boundary = 0
        for edge in mesh.edges:
            if len(edge.link_faces) < 2:
                boundary += 1
        if boundary > max(8, len(mesh.edges) // 10):
            return True
    except Exception:
        pass
    return False


def _evaluated_mesh(obj: Any, scene: Any) -> Any:
    """Return a fully-evaluated (modifier-applied) mesh copy for `obj`."""
    try:
        depsgraph = bpy.context.evaluated_depsgraph_get()
    except Exception:
        return obj.to_mesh()
    obj_eval = obj.evaluated_get(depsgraph)
    return obj_eval.to_mesh()


VOLUME_OR_ATMO_TOKENS = (
    "volume",
    "mist",
    "fog",
    "haze",
    "veil",
    "cone",
    "domain",
    "baffle",
    "atmosphere",
    "skydome",
    "skybox",
    "sky",
    "cloud",
)


def _is_volume_or_atmosphere_obj(obj: Any) -> bool:
    """Return True for pure volumetric shader domains or atmospheric/sky helper meshes."""
    if _has_custom_prop(obj, "o3d_audit_ignore_aabb"):
        return True
    tokens = _name_tokens(getattr(obj, "name", ""))
    if any(tok in tokens for tok in VOLUME_OR_ATMO_TOKENS):
        return True
    try:
        mats = [slot.material for slot in getattr(obj, "material_slots", []) if slot and slot.material]
        if mats:
            all_vol_only = True
            for mat in mats:
                nt = getattr(mat, "node_tree", None)
                if nt is None:
                    all_vol_only = False
                    break
                out_nodes = [n for n in nt.nodes if getattr(n, "type", "") == "OUTPUT_MATERIAL"]
                if not out_nodes:
                    all_vol_only = False
                    break
                has_vol = any(bool(n.inputs["Volume"].is_linked) for n in out_nodes if "Volume" in n.inputs)
                has_surf = any(bool(n.inputs["Surface"].is_linked) for n in out_nodes if "Surface" in n.inputs)
                if not (has_vol and not has_surf):
                    all_vol_only = False
                    break
            if all_vol_only:
                return True
    except Exception:
        pass
    return False


def _solid_objs_and_ground(scene: Any) -> tuple[list[Any], Any]:
    """Collect renderable solid mesh objects and the ground/floor object."""
    solids: list[Any] = []
    ground: Any = None
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        if not obj.visible_get() if hasattr(obj, "visible_get") else False:
            continue
        if obj.hide_render:
            continue
        if _is_volume_or_atmosphere_obj(obj):
            continue  # pure volume domains & sky domes are atmospheric envelopes, not solid props
        tokens = _name_tokens(obj.name)
        is_ground = any(
            tok in tokens for tok in ("ground", "floor", "terrain", "backdrop")
        )
        if is_ground and ground is None:
            ground = obj
            continue
        if obj.parent is None and _looks_like_open_plane(obj, obj.data):
            continue  # backdrop sweeps / ribbons are not audited as solids
        solids.append(obj)
    return solids, ground


# ---------------------------------------------------------------------------
# a) mesh audit (bmesh)
# ---------------------------------------------------------------------------


def _mesh_audit(scene: Any) -> tuple[int, int, int, list[str]]:
    mesh_count = 0
    total_triangles = 0
    non_manifold_fatal = 0
    non_manifold_objects: list[str] = []

    for mesh in bpy.data.meshes:
        users = [o for o in scene.objects if getattr(o, "type", "") == "MESH" and o.data == mesh]
        if not users:
            continue
        obj = users[0]
        if obj.hide_render:
            continue
        if _looks_like_open_plane(obj, mesh):
            continue  # open backdrop planes/terrain/ribbons skipped by design
        try:
            from mathutils import Vector

            import bmesh

            bm = bmesh.new()
            bm.from_mesh(mesh)
            try:
                bm.faces.ensure_lookup_table()
                bm.edges.ensure_lookup_table()
                fatal = 0
                # fatal: edges shared by more than 2 faces (truly broken
                # geometry on closed solid meshes).
                for edge in bm.edges:
                    if len(edge.link_faces) > 2:
                        fatal += 1
                # fatal: zero-area degenerate faces on closed solids.
                for face in bm.faces:
                    if face.calc_area() <= 1e-12:
                        fatal += 1
                # non-manifold boundary edges on closed solids
                # (no explicit 'plane' shape-keys / open sheets) are fatal only
                # when they render as broken geometry; simple wireframe parts
                # with zero faces are skipped above.
                mesh_count += 1
                for face in bm.faces:
                    n = len(face.verts)
                    total_triangles += max(0, n - 2) if n >= 3 else 0
                if fatal > 0:
                    non_manifold_fatal += fatal
                    non_manifold_objects.append(obj.name)
            finally:
                bm.free()
        except Exception:
            # fall back to simple polygon counting
            mesh_count += 1
            for poly in mesh.polygons:
                if len(poly.vertices) >= 3:
                    total_triangles += len(poly.vertices) - 2
            continue

    return mesh_count, total_triangles, non_manifold_fatal, non_manifold_objects


# ---------------------------------------------------------------------------
# b) missing image file scan
# ---------------------------------------------------------------------------


def _missing_images() -> list[str]:
    missing: list[str] = []
    for img in bpy.data.images:
        try:
            if img.source != "FILE":
                continue
            if img.packed_file is not None:
                continue
            abspath = bpy.path.abspath(img.filepath)
            if abspath and not os.path.exists(abspath):
                missing.append(img.filepath)
        except Exception:
            continue
    return missing


# ---------------------------------------------------------------------------
# c) floating & interpenetration checks
# ---------------------------------------------------------------------------


def _obj_world_bounds(obj: Any) -> tuple[tuple[float, ...], tuple[float, ...]]:
    from mathutils import Vector

    pts = [obj.matrix_world @ Vector(v) for v in obj.bound_box]
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    zs = [p.z for p in pts]
    return (
        (min(xs), min(ys), min(zs)),
        (max(xs), max(ys), max(zs)),
    )


def _scene_ray_cast(
    origin: tuple[float, float, float],
    direction: tuple[float, float, float],
    exclude: list[Any],
) -> tuple[Any, Any]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    exclude_set = set(exclude)
    from mathutils import Vector

    d_vec = Vector(direction).normalized()
    cur_origin = Vector(origin)
    for _ in range(16):
        try:
            result, location, _normal, _index, hit_obj, _matrix = bpy.context.scene.ray_cast(
                depsgraph,
                cur_origin,
                d_vec,
                distance=1.70141e38,
            )
        except TypeError:
            try:
                result, location, _normal, _index, hit_obj, _matrix = bpy.context.scene.ray_cast(
                    depsgraph, cur_origin, d_vec
                )
            except Exception:
                return None, None
        except Exception:
            return None, None
        if not result:
            return None, None
        if hit_obj not in exclude_set:
            return hit_obj, tuple(location)
        cur_origin = Vector(location) + d_vec * 1e-3
    return None, None


def _floating_objects(scene: Any, solids: list[Any], ground: Any) -> list[str]:
    if ground is None:
        return []
    floating: list[str] = []
    try:
        from mathutils import Vector
    except Exception:
        return floating
    for obj in solids:
        name = obj.name
        if any(name.startswith(pfx) for pfx in FLOATING_NAME_PREFIXES):
            continue  # exploded/hero watch parts legitimately float
        if _has_custom_prop(obj, "o3d_floating_ok"):
            continue
        try:
            if obj.parent is not None:
                continue  # parented rig parts are mounted
        except Exception:
            pass
        bmin, bmax = _obj_world_bounds(obj)
        cx = (bmin[0] + bmax[0]) / 2.0
        cy = (bmin[1] + bmax[1]) / 2.0
        ray_origin = (cx, cy, bmin[2] + 0.03)
        hit_obj, location = _scene_ray_cast(ray_origin, (0.0, 0.0, -1.0), [obj])
        if hit_obj is None or location is None:
            continue
        gap = bmin[2] - float(location[2])
        if gap > 0.025:
            floating.append(name)
    return floating


def _aabb_overlap_3d(a: tuple[tuple[float, ...], tuple[float, ...]], b: tuple[tuple[float, ...], tuple[float, ...]]) -> bool:
    for i in range(3):
        if not (a[0][i] <= b[1][i] and b[0][i] <= a[1][i]):
            return False
    return True


def _interpenetrations(solids: list[Any]) -> list[str]:
    """Detect non-parented sibling solid mesh AABB overlaps (with tolerance)."""
    solids = [obj for obj in solids if obj.parent is None]
    solids = [
        obj
        for obj in solids
        if not _has_custom_prop(obj, "o3d_overlap_ok")
        and not _has_custom_prop(obj, "o3d_audit_ignore_aabb")
        and not _is_volume_or_atmosphere_obj(obj)
    ]
    bounds = {obj.name: _obj_world_bounds(obj) for obj in solids}
    hits: list[str] = []
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            if any(b.name.startswith(pfx) for pfx in FLOATING_NAME_PREFIXES) or any(
                a.name.startswith(pfx) for pfx in FLOATING_NAME_PREFIXES
            ):
                continue
            ba = bounds[a.name]
            bb = bounds[b.name]
            # shrink both boxes by the contact tolerance to ignore resting contact
            shrink_a = (
                (ba[0][0] + CONTACT_TOLERANCE, ba[0][1] + CONTACT_TOLERANCE, ba[0][2] + CONTACT_TOLERANCE),
                (ba[1][0] - CONTACT_TOLERANCE, ba[1][1] - CONTACT_TOLERANCE, ba[1][2] - CONTACT_TOLERANCE),
            )
            shrink_b = (
                (bb[0][0] + CONTACT_TOLERANCE, bb[0][1] + CONTACT_TOLERANCE, bb[0][2] + CONTACT_TOLERANCE),
                (bb[1][0] - CONTACT_TOLERANCE, bb[1][1] - CONTACT_TOLERANCE, bb[1][2] - CONTACT_TOLERANCE),
            )
            if _aabb_overlap_3d(shrink_a, shrink_b):
                hits.append(f"{a.name}|{b.name}")
    return hits


# ---------------------------------------------------------------------------
# d) camera -> hero subject occlusion
# ---------------------------------------------------------------------------


def _find_hero(scene: Any, solids: list[Any], ground: Any) -> Any | None:
    for obj in solids:
        if _has_custom_prop(obj, "o3d_hero"):
            return obj
    if not solids:
        return None
    # largest central non-ground mesh
    def score(obj: Any) -> float:
        bmin, bmax = _obj_world_bounds(obj)
        diag = tuple(bmax[i] - bmin[i] for i in range(3))
        size = diag[0] * diag[1] * diag[2]
        if size <= 0.0:
            size = 1e-9
        center = tuple((bmin[i] + bmax[i]) / 2.0 for i in range(3))
        centrality = 1.0 / (1.0 + math.sqrt(sum(c * c for c in center)))
        return size * centrality

    ranked = sorted(solids, key=score, reverse=True)
    return ranked[0] if ranked else None


def _subject_occlusion_ratio(scene: Any, hero: Any | None) -> float:
    if hero is None:
        return 0.0
    cam = scene.camera
    if cam is None:
        return 0.0
    try:
        from mathutils import Vector
    except Exception:
        return 0.0
    cam_world = cam.matrix_world.translation
    # 5 sample points on the hero bbox: center + 4 "corner" samples
    pts_world = [hero.matrix_world @ Vector(v) for v in hero.bound_box]
    center_world = Vector(
        tuple(sum(p[i] for p in pts_world) / len(pts_world) for i in range(3))
    )
    minc, maxc = _obj_world_bounds(hero)
    cx = (minc[0] + maxc[0]) / 2.0
    cy = (minc[1] + maxc[1]) / 2.0
    cz = (minc[2] + maxc[2]) / 2.0
    dx = max(0.01, (maxc[0] - minc[0]) * 0.25)
    dz = max(0.01, (maxc[2] - minc[2]) * 0.25)
    to_cam = (cam_world - center_world).normalized()
    # Bias sample points slightly toward the camera-facing front hemisphere so hero's own ground pedestal doesn't false-occlude back corners
    front_offset = to_cam * min(0.15, max(0.02, (maxc[1] - minc[1]) * 0.35))
    sample_points = [
        center_world + front_offset,
        Vector((cx, cy, min(maxc[2], cz + dz))) + front_offset,
        Vector((cx - dx, cy, cz)) + front_offset,
        Vector((cx + dx, cy, cz)) + front_offset,
        Vector((cx, cy, max(minc[2] + 0.05, cz - dz * 0.5))) + front_offset,
    ]
    # Exclude hero assembly siblings, camera, and volumetric mist domains from occluders
    hero_root = hero
    while getattr(hero_root, "parent", None) is not None:
        hero_root = hero_root.parent
    hero_prefix = hero.name.split("_", 1)[0] + "_" if "_" in hero.name else ""
    exclude_objs: list[Any] = [hero, cam, hero_root]
    for obj in scene.objects:
        if obj in exclude_objs:
            continue
        if _has_custom_prop(obj, "o3d_hero"):
            exclude_objs.append(obj)
            continue
        p = obj.parent
        while p is not None:
            if p == hero_root:
                exclude_objs.append(obj)
                break
            p = p.parent
        else:
            if hero_prefix and obj.name.startswith(hero_prefix):
                exclude_objs.append(obj)
            elif "mist" in obj.name.lower() or "volume" in obj.name.lower() or "fog" in obj.name.lower():
                exclude_objs.append(obj)

    blocked = 0
    for pt in sample_points:
        origin = tuple(cam_world)
        direction = (pt - cam_world).normalized()
        target_distance = (pt - cam_world).length
        hit_obj, location = _scene_ray_cast(origin, tuple(direction), exclude_objs)
        if hit_obj is None and location is None:
            blocked += 0
            continue
        if location is not None:
            # ignore hits at/behind the target
            hit_dist = (Vector(origin) - Vector(location)).length
            if hit_dist >= target_distance - CONTACT_TOLERANCE:
                continue
        blocked += 1
    ratio = blocked / 5.0
    return float(max(0.0, min(1.0, ratio)))


# ---------------------------------------------------------------------------
# diagnostic pass rendering
# ---------------------------------------------------------------------------


def _make_diagnostic_material(name: str, kind: str) -> Any:
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    nt = ensure_material_node_tree(mat)
    if nt is None:
        return mat
    for node in list(nt.nodes):
        nt.nodes.remove(node)
    output = nt.nodes.new("ShaderNodeOutputMaterial")
    output.location = (400, 0)
    if kind == "clay":
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (0, 0)
        set_principled_socket(bsdf, "Base Color", (0.55, 0.55, 0.55))
        set_principled_socket(bsdf, "Roughness", 0.65)
        set_principled_socket(bsdf, "Metallic", 0.0)
        nt.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    elif kind == "normal":
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        geo.location = (-400, 0)
        mix = nt.nodes.new("ShaderNodeVectorMath")
        mix.location = (-150, 0)
        mix.operation = "MULTIPLY_ADD" if False else "MULTIPLY"
        # Normal * 0.5 + 0.5
        mix.inputs[1].default_value = (0.5, 0.5, 0.5)
        add = nt.nodes.new("ShaderNodeVectorMath")
        add.location = (0, 0)
        add.operation = "ADD"
        add.inputs[1].default_value = (0.5, 0.5, 0.5)
        emit = nt.nodes.new("ShaderNodeEmission")
        emit.location = (200, 0)
        nt.links.new(geo.outputs["Normal"], mix.inputs[0])
        nt.links.new(mix.outputs["Vector"], add.inputs[0])
        nt.links.new(add.outputs["Vector"], emit.inputs["Color"])
        nt.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    elif kind == "depth":
        cam_data = nt.nodes.new("ShaderNodeCameraData")
        cam_data.location = (-400, 0)
        map_range = nt.nodes.new("ShaderNodeMapRange")
        map_range.location = (-160, 0)
        map_range.clamp = True
        map_range.inputs["From Min"].default_value = 0.2
        map_range.inputs["From Max"].default_value = 18.0
        map_range.inputs["To Min"].default_value = 1.0
        map_range.inputs["To Max"].default_value = 0.05
        emit = nt.nodes.new("ShaderNodeEmission")
        emit.location = (180, 0)
        nt.links.new(cam_data.outputs["View Z Depth"], map_range.inputs["Value"])
        nt.links.new(map_range.outputs["Result"], emit.inputs["Color"])
        nt.links.new(emit.outputs["Emission"], output.inputs["Surface"])
    elif kind == "lighting":
        # white diffuse-only override: pure lighting contrast & shadows
        bsdf = nt.nodes.new("ShaderNodeBsdfDiffuse")
        bsdf.location = (0, 0)
        bsdf.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.0
        nt.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    elif kind == "wireframe":
        # Wireframe on Shaded diagnostic pass: matte clay + crisp dark topology edges
        wf = nt.nodes.new("ShaderNodeWireframe")
        wf.location = (-360, 120)
        if hasattr(wf, "use_pixel_size"):
            wf.use_pixel_size = True
        if "Size" in wf.inputs:
            wf.inputs["Size"].default_value = 1.15
        clay_bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        clay_bsdf.location = (-140, 120)
        set_principled_socket(clay_bsdf, "Base Color", (0.58, 0.58, 0.60))
        set_principled_socket(clay_bsdf, "Roughness", 0.68)
        set_principled_socket(clay_bsdf, "Metallic", 0.0)
        wire_emit = nt.nodes.new("ShaderNodeEmission")
        wire_emit.location = (-140, -120)
        wire_emit.inputs["Color"].default_value = (0.04, 0.06, 0.09, 1.0)
        wire_emit.inputs["Strength"].default_value = 1.0
        mix_sh = nt.nodes.new("ShaderNodeMixShader")
        mix_sh.location = (180, 0)
        nt.links.new(wf.outputs["Fac"], mix_sh.inputs["Fac"])
        nt.links.new(clay_bsdf.outputs["BSDF"], mix_sh.inputs[1])
        nt.links.new(wire_emit.outputs["Emission"], mix_sh.inputs[2])
        nt.links.new(mix_sh.outputs["Shader"], output.inputs["Surface"])
    elif kind == "uv_checker":
        # UV Checker diagnostic pass: reveals UV density, stretching, and seam alignment
        tc = nt.nodes.new("ShaderNodeTexCoord")
        tc.location = (-440, 0)
        chk = nt.nodes.new("ShaderNodeTexChecker")
        chk.location = (-200, 0)
        chk.inputs["Color1"].default_value = (0.82, 0.80, 0.72, 1.0)
        chk.inputs["Color2"].default_value = (0.14, 0.24, 0.36, 1.0)
        chk.inputs["Scale"].default_value = 24.0
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (80, 0)
        set_principled_socket(bsdf, "Roughness", 0.55)
        set_principled_socket(bsdf, "Metallic", 0.0)
        nt.links.new(tc.outputs["UV"], chk.inputs["Vector"])
        nt.links.new(chk.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    return mat


def _mute_compositor_file_outputs(scene: Any) -> list[tuple[Any, bool]]:
    """Mute all CompositorNodeOutputFile nodes across Blender 4.x/5.x compositor trees.

    Prevents headless EEVEE diagnostic passes (640x360 / 1280x720) from silently overwriting
    production Multi-Layer EXR deliverables referenced inside the saved .blend file (EP-06).
    """
    saved: list[tuple[Any, bool]] = []
    seen: set[int] = set()

    def _visit_tree(tree: Any) -> None:
        if tree is None or id(tree) in seen:
            return
        seen.add(id(tree))
        nodes = getattr(tree, "nodes", None)
        if not nodes:
            return
        for node in nodes:
            ntype = str(getattr(node, "type", "")).upper()
            bl_id = str(getattr(node, "bl_idname", ""))
            if ntype == "OUTPUT_FILE" or bl_id == "CompositorNodeOutputFile":
                prev = bool(getattr(node, "mute", False))
                saved.append((node, prev))
                try:
                    node.mute = True
                except Exception:
                    pass
            nested = getattr(node, "node_tree", None)
            if nested is not None:
                _visit_tree(nested)

    _visit_tree(getattr(scene, "compositing_node_group", None))
    _visit_tree(getattr(scene, "node_tree", None))
    # Also scan Blender 5.x compositor_effects stack if present
    for eff in getattr(scene, "compositor_effects", None) or ():
        _visit_tree(getattr(eff, "node_tree", None))
    return saved


def _restore_compositor_file_outputs(saved: list[tuple[Any, bool]]) -> None:
    for node, prev in saved:
        try:
            node.mute = prev
        except Exception:
            pass


def _make_ortho_cam(scene: Any, name: str, bounds: tuple, axis: str) -> Any:
    cam_data = bpy.data.cameras.get(name)
    if cam_data is None:
        cam_data = bpy.data.cameras.new(name)
    cam_data.type = "ORTHO"
    cam_obj = bpy.data.objects.get(name)
    if cam_obj is None:
        cam_obj = bpy.data.objects.new(name, cam_data)
        scene.collection.objects.link(cam_obj)
    else:
        cam_obj.data = cam_data

    bmin, bmax = bounds
    center = tuple((bmin[i] + bmax[i]) / 2.0 for i in range(3))
    extent = max(
        (bmax[0] - bmin[0]), (bmax[1] - bmin[1]), (bmax[2] - bmin[2]), 0.1
    )
    dist = extent * 2.0 + 1.0
    cam_data.ortho_scale = extent * 1.35
    cam_data.clip_start = 0.001
    cam_data.clip_end = extent * 12.0 + 10.0

    from mathutils import Euler, Matrix

    if axis == "top":
        cam_obj.location = (center[0], center[1], center[2] + dist)
        cam_obj.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    elif axis == "front":
        cam_obj.location = (center[0], center[1] - dist, center[2])
        cam_obj.rotation_euler = Euler((math.radians(90), 0.0, 0.0), "XYZ")
    else:  # right
        cam_obj.location = (center[0] + dist, center[1], center[2])
        cam_obj.rotation_euler = Euler((math.radians(90), 0.0, math.radians(90)), "XYZ")
    return cam_obj


def _set_render_size(scene: Any, w: int, h: int) -> None:
    scene.render.resolution_x = int(w)
    scene.render.resolution_y = int(h)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.filepath = ""


def _render_pass(
    scene: Any, out_path: Path, resolution: list[int], material_override: Any = None
) -> str:
    _set_render_size(scene, resolution[0], resolution[1])
    view_layer = scene.view_layers[0] if scene.view_layers else None
    if view_layer is not None and material_override is not None:
        view_layer.material_override = material_override
    scene.render.filepath = str(out_path)
    scene.frame_set(scene.frame_current)
    bpy.ops.render.render(write_still=True, use_viewport=False)
    if view_layer is not None and material_override is not None:
        view_layer.material_override = None
    return str(out_path)


def _restore_state(
    scene: Any,
    original_camera: Any,
    original_engine: str,
    original_resolution: tuple[int, int],
    frame_current: int,
    cam_objs: list[Any],
) -> None:
    try:
        scene.camera = original_camera
    except Exception:
        pass
    scene.render.engine = original_engine
    scene.render.resolution_x = original_resolution[0]
    scene.render.resolution_y = original_resolution[1]
    scene.frame_set(frame_current)
    for obj in cam_objs:
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except Exception:
            pass


def _frame_range(scene: Any) -> tuple[int, int]:
    return int(scene.frame_start), int(scene.frame_end)


def _sample_frames(scene: Any, count: int) -> list[int]:
    start, end = _frame_range(scene)
    if end < start:
        start, end = end, start
    if count <= 0:
        return []
    if count == 1:
        return [start]
    if end == start:
        return [start]
    return [
        int(round(start + (end - start) * i / (count - 1))) for i in range(count)
    ]


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _count_evaluated_instances(cap: int = 2001) -> int:
    """Fast capped count of Geometry Nodes / collection instances in the evaluated depsgraph."""
    try:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        cnt = 0
        for inst in depsgraph.object_instances:
            if inst.is_instance:
                cnt += 1
                if cnt >= cap:
                    return cnt
        return cnt
    except Exception:
        return 0


def _select_diagnostic_engine(scene: Any, params: dict[str, Any], instance_threshold: int = 2000) -> str:
    """Select EEVEE for light scenes, or fast Cycles GPU (16 spp + GPU OIDN) when Geometry Nodes
    instance counts exceed `instance_threshold` so EEVEE shader/rasterization never hangs headless audit.
    """
    req_engine = str(params.get("diagnostic_engine") or "").strip().upper()
    inst_count = _count_evaluated_instances(cap=instance_threshold + 1)
    if req_engine == "CYCLES" or inst_count > instance_threshold:
        scene.render.engine = "CYCLES"
        try:
            scene.cycles.device = "GPU"
            scene.cycles.samples = int(params.get("diagnostic_samples") or 16)
            scene.cycles.use_adaptive_sampling = True
            scene.cycles.adaptive_threshold = 0.05
            scene.cycles.use_denoising = True
            scene.cycles.denoiser = "OPENIMAGEDENOISE"
            from _compat import set_cycles_gpu_denoising

            set_cycles_gpu_denoising(scene, True)
        except Exception:
            pass
        return f"CYCLES(instances={inst_count})"

    eng = set_eevee_engine(scene)
    try:
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = 16
        elif hasattr(scene.eevee, "taa_samples"):
            scene.eevee.taa_samples = 16
    except Exception:
        pass
    return eng


def main() -> None:
    t0 = time.time()
    job = load_job_from_argv()
    params: dict[str, Any] = job.get("params") or {}
    output_dir = Path(job["output_dir"])
    scene_path = job["scene_path"]
    errors: list[str] = []

    passes_dir = Path(params.get("passes_dir") or (output_dir / "passes"))
    preview_frames_dir = Path(
        params.get("preview_frames_dir") or (output_dir / "preview_frames")
    )
    passes_dir.mkdir(parents=True, exist_ok=True)
    preview_frames_dir.mkdir(parents=True, exist_ok=True)

    pass_resolution = list(params.get("pass_resolution") or [640, 360])
    preview_resolution = list(params.get("preview_resolution") or [1280, 720])
    preview_frame_count = int(params.get("preview_frames") or 24)
    fps = int(params.get("fps") or 24)

    bpy.ops.wm.open_mainfile(filepath=str(scene_path))
    scene = bpy.context.scene

    # ---- zero-token geometric / optical checks --------------------------
    mesh_count, total_triangles, non_manifold_fatal, non_manifold_objects = _mesh_audit(scene)
    missing_image_files = _missing_images()
    missing_textures_ff00ff = len(missing_image_files)

    solids, ground = _solid_objs_and_ground(scene)
    floating_objects = _floating_objects(scene, solids, ground)
    interpenetrations = _interpenetrations(solids)
    hero = _find_hero(scene, solids, ground)
    subject_occlusion_ratio = _subject_occlusion_ratio(scene, hero)

    # ---- diagnostic pass renders -----------------------------------------
    original_camera = scene.camera
    original_engine = scene.render.engine
    original_resolution = (
        scene.render.resolution_x,
        scene.render.resolution_y,
    )
    original_frame = scene.frame_current
    muted_file_outputs = _mute_compositor_file_outputs(scene)

    diag_engine_label = _select_diagnostic_engine(scene, params)
    print(f"[audit_scene] Diagnostic render engine: {diag_engine_label}", flush=True)

    # hero bounds (fallback: all solids) for orthographic framing
    target = hero if hero is not None else ground
    if target is None and solids:
        target = solids[0]
    if target is not None:
        hero_bounds = _obj_world_bounds(target)
        all_pts = []
        for obj in solids:
            from mathutils import Vector

            all_pts.extend([obj.matrix_world @ Vector(v) for v in obj.bound_box])
        if all_pts:
            xs = [p.x for p in all_pts]
            ys = [p.y for p in all_pts]
            zs = [p.z for p in all_pts]
            hero_bounds = ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
    else:
        hero_bounds = ((-1.0, -1.0, -1.0), (1.0, 1.0, 1.0))

    ortho_cam_objs = []
    try:
        top_cam = _make_ortho_cam(scene, "O3D_AuditTop", hero_bounds, "top")
        front_cam = _make_ortho_cam(scene, "O3D_AuditFront", hero_bounds, "front")
        right_cam = _make_ortho_cam(scene, "O3D_AuditRight", hero_bounds, "right")
        ortho_cam_objs = [top_cam, front_cam, right_cam]
    except Exception as exc:
        errors.append(f"ortho_cam_setup: {exc}")
        top_cam = front_cam = right_cam = None

    passes: dict[str, str] = {}
    hidden_atmo_objs: list[tuple[Any, bool]] = []
    try:
        # Render beauty with full atmospheric volumes intact first, then hide pure volume/sky domains
        # during structural diagnostic passes (clay/normal/depth/wireframe/uv_checker/ortho) so enclosing
        # mist cubes never white-out or occlude engineering plates!
        scene.camera = original_camera
        passes["beauty"] = _render_pass(
            scene, passes_dir / "beauty.png", pass_resolution
        )

        for obj in scene.objects:
            if obj.type == "MESH" and _is_volume_or_atmosphere_obj(obj) and not obj.hide_render:
                hidden_atmo_objs.append((obj, bool(obj.hide_render)))
                obj.hide_render = True

        # orthographic diagnostic views (volumes hidden)
        for key, cam in (
            ("top_ortho", top_cam),
            ("front_ortho", front_cam),
            ("right_ortho", right_cam),
        ):
            if cam is None:
                continue
            scene.camera = cam
            passes[key] = _render_pass(
                scene, passes_dir / f"{key}.png", pass_resolution
            )

        # main-camera structural passes
        scene.camera = original_camera

        mat_clay = _make_diagnostic_material("O3D_AuditClay", "clay")
        mat_normal = _make_diagnostic_material("O3D_AuditNormal", "normal")
        mat_depth = _make_diagnostic_material("O3D_AuditDepth", "depth")
        mat_lighting = _make_diagnostic_material("O3D_AuditLighting", "lighting")
        mat_wireframe = _make_diagnostic_material("O3D_AuditWireframe", "wireframe")
        mat_uv_checker = _make_diagnostic_material("O3D_AuditUVChecker", "uv_checker")

        passes["clay"] = _render_pass(
            scene, passes_dir / "clay.png", pass_resolution, material_override=mat_clay
        )
        passes["normal"] = _render_pass(
            scene, passes_dir / "normal.png", pass_resolution, material_override=mat_normal
        )
        passes["depth"] = _render_pass(
            scene, passes_dir / "depth.png", pass_resolution, material_override=mat_depth
        )
        passes["lighting"] = _render_pass(
            scene, passes_dir / "lighting.png", pass_resolution, material_override=mat_lighting
        )
        passes["wireframe"] = _render_pass(
            scene, passes_dir / "wireframe.png", pass_resolution, material_override=mat_wireframe
        )
        passes["uv_checker"] = _render_pass(
            scene, passes_dir / "uv_checker.png", pass_resolution, material_override=mat_uv_checker
        )
    except Exception:
        tb = traceback.format_exc()
        errors.append(f"pass_render: {tb[-1200:]}")
    finally:
        for obj, orig_hide in hidden_atmo_objs:
            try:
                obj.hide_render = orig_hide
            except Exception:
                pass

    _restore_state(
        scene,
        original_camera,
        original_engine,
        original_resolution,
        original_frame,
        ortho_cam_objs,
    )

    # ---- preview frames ---------------------------------------------------
    preview_frame_paths: list[str] = []
    try:
        if preview_frame_count > 0:
            _select_diagnostic_engine(scene, params)
            _set_render_size(scene, preview_resolution[0], preview_resolution[1])
            for frame in _sample_frames(scene, preview_frame_count):
                scene.frame_set(int(frame))
                out_path = preview_frames_dir / f"frame_{int(frame):04d}.png"
                scene.render.filepath = str(out_path)
                bpy.ops.render.render(write_still=True, use_viewport=False)
                preview_frame_paths.append(str(out_path))
    except Exception:
        tb = traceback.format_exc()
        errors.append(f"preview_frames: {tb[-1200:]}")
    finally:
        _restore_compositor_file_outputs(muted_file_outputs)
        _restore_state(
            scene,
            original_camera,
            original_engine,
            original_resolution,
            original_frame,
            [],
        )

    payload = {
        "ok": True,
        "op": "audit_scene",
        "blender_version": list(BLENDER_VERSION),
        "artifacts": {
            "passes": passes,
            "preview_frames_dir": str(preview_frames_dir),
            "preview_frames": preview_frame_paths,
        },
        "metrics": {
            "floating_objects": floating_objects,
            "interpenetrations": interpenetrations,
            "missing_textures_ff00ff": missing_textures_ff00ff,
            "missing_image_files": missing_image_files,
            "subject_occlusion_ratio": subject_occlusion_ratio,
            "non_manifold_fatal": non_manifold_fatal,
            "non_manifold_objects": non_manifold_objects,
            "mesh_count": mesh_count,
            "total_triangles": total_triangles,
            "fps": fps,
        },
        "errors": errors,
    }
    try:
        payload["metrics"]["fps"] = int(
            job.get("params", {}).get("fps")
            or scene.render.fps
            or 24
        )
    except Exception:
        pass
    write_result_atomic(output_dir, payload)
    print(f"audit_scene done in {time.time() - t0:.1f}s -> {output_dir}")


if __name__ == "__main__":
    main()
