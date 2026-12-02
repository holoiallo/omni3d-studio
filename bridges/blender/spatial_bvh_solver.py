"""BVH spatial constraint solver for Omni3D Studio Blender scenes (`op="spatial_bvh_solve"`).

Responsibilities
----------------
1. Ground every gravity-bound object exactly onto the real support surface
   (terrain / studio sweep / pedestal top) using a downward ray-cast against a
   `mathutils.bvhtree.BVHTree.FromObject(ground_obj, depsgraph)` acceleration
   structure -> eliminates floating props.
2. Detect and gently resolve pairwise 3D OBB/AABB interpenetration between
   non-nested sibling props by pushing them apart along the XY plane with a
   minimum `clearance_m` (0.002 m is the house default).
3. Cast a 5-ray bundle from the active camera to the hero object's bbox center
   and four nearest silhouette corners to measure `subject_occlusion_ratio`;
   when the ratio exceeds 0.25 the offending non-hero occluders are nudged aside.

The module stays import-safe (``solve_scene_layout`` is reused directly by
``scene_builder.py``) and exposes a ``main()`` CLI that consumes the standard
``o3d.core.blender_runner`` job JSON contract.

All paths come from the job payload - there are zero hardcoded local drives.
"""

from __future__ import annotations

import math
import sys
import traceback
from pathlib import Path
from typing import Any, Iterable, Sequence

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    load_job_from_argv,
    write_result_atomic,
)

# ---------------------------------------------------------------------------
# Contract constants
# ---------------------------------------------------------------------------

OP_NAME = "spatial_bvh_solve"

GROUND_ROLES = frozenset(
    {
        "ground",
        "ground_plane",
        "terrain",
        "terrain_mesh",
        "floor",
        "set_floor",
        "cyclorama",
        "studio_sweep",
        "sweep",
        "backdrop",
        "shadow_catcher",
    }
)
GROUND_NAME_TOKENS = (
    "ground",
    "terrain",
    "floor",
    "cyclorama",
    "sweep",
    "backdrop",
    "shadowcatcher",
    "shadow_catcher",
)
HERO_ROLES = frozenset(
    {"hero", "hero_prop", "hero_mesh", "subject", "product", "character", "hero_character"}
)
SUPPORT_CONSTRAINT_TYPES = frozenset({"stands_on", "rests_on", "supported_by"})
NESTED_CONSTRAINT_TYPES = frozenset(
    {
        "stands_on",
        "rests_on",
        "supported_by",
        "attached_to",
        "inside",
        "contains",
        "parent_of",
        "child_of",
        "mounted_on",
    }
)
NON_OCCLUDER_TOKENS = ("flag", "negative_fill", "gobo", "bounce_card")
FLOAT_TOLERANCE_M = 0.003
OCCLUSION_LIMIT = 0.25

_EPS = 1e-6


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def _refresh_view_layer() -> None:
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass


def _depsgraph():
    try:
        return bpy.context.evaluated_depsgraph_get()
    except Exception:
        return None


def _norm(text: Any) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def _tokens(text: Any) -> set[str]:
    raw = str(text or "").lower()
    for ch in "_-./|:()[]":
        raw = raw.replace(ch, " ")
    return {part for part in raw.split() if part}


def _obj_id(obj: Any) -> str:
    try:
        return str(obj.get("o3d_id") or obj.name)
    except Exception:
        return str(getattr(obj, "name", "object"))


def _obj_role(obj: Any) -> str:
    try:
        return str(obj.get("o3d_role") or "")
    except Exception:
        return ""


def _is_mesh(obj: Any) -> bool:
    return bool(obj is not None and getattr(obj, "type", "") == "MESH")


def _is_animated(obj: Any) -> bool:
    """True when the object's transform is keyframed (exploded views, dollies)."""
    anim = getattr(obj, "animation_data", None)
    if anim is None:
        return False
    if getattr(anim, "action", None) is not None:
        return True
    return bool(getattr(anim, "drivers", None))


def _descendant_names(root: Any, limit: int = 64) -> set[str]:
    names: set[str] = set()
    if root is None:
        return names
    stack = list(getattr(root, "children", []) or [])
    guard = 0
    while stack and guard < limit * 4:
        guard += 1
        child = stack.pop()
        if child is None:
            continue
        names.add(child.name)
        stack.extend(list(getattr(child, "children", []) or []))
    return names


def _is_descendant_of(obj: Any, root: Any) -> bool:
    parent = getattr(obj, "parent", None)
    guard = 0
    while parent is not None and guard < 32:
        guard += 1
        if parent == root:
            return True
        parent = getattr(parent, "parent", None)
    return False


def _camera_visible(obj: Any) -> bool:
    if obj is None:
        return False
    try:
        if bool(obj.get("o3d_camera_visible")) is False:
            return False
    except Exception:
        pass
    if getattr(obj, "hide_render", False):
        return False
    tokens = _tokens(obj.name)
    return not any(token in obj.name.lower() for token in NON_OCCLUDER_TOKENS if token)


# ---------------------------------------------------------------------------
# Bounding volume helpers
# ---------------------------------------------------------------------------


def world_bbox(obj: Any, depsgraph: Any = None) -> tuple[Vector, Vector, list[Vector]] | None:
    """Return `(min_corner, max_corner, world_corners)` for a mesh object."""
    if obj is None:
        return None
    source = obj
    if depsgraph is not None:
        try:
            source = obj.evaluated_get(depsgraph)
        except Exception:
            source = obj
    corners: list[Vector] = []
    try:
        matrix = obj.matrix_world
        corners = [matrix @ Vector(corner) for corner in source.bound_box]
    except Exception:
        corners = []
    if len(corners) < 8 or all((c - corners[0]).length < _EPS for c in corners):
        # Fallback: derive from raw mesh bounds (pre-evaluation / degenerate bbox).
        mesh = getattr(source, "data", None)
        if mesh is None or not getattr(mesh, "vertices", None):
            return None
        matrix = obj.matrix_world
        corners = [matrix @ Vector(v.co) for v in mesh.vertices]
        if not corners:
            return None
    min_c = Vector(
        (
            min(c.x for c in corners),
            min(c.y for c in corners),
            min(c.z for c in corners),
        )
    )
    max_c = Vector(
        (
            max(c.x for c in corners),
            max(c.y for c in corners),
            max(c.z for c in corners),
        )
    )
    return min_c, max_c, corners


def _aabb_overlap(
    a_min: Vector, a_max: Vector, b_min: Vector, b_max: Vector, clearance: float
) -> tuple[float, float, float]:
    """Return per-axis overlap depths (positive == interpenetrating + clearance)."""
    return (
        min(a_max.x, b_max.x) - max(a_min.x, b_min.x) + clearance,
        min(a_max.y, b_max.y) - max(a_min.y, b_min.y) + clearance,
        min(a_max.z, b_max.z) - max(a_min.z, b_min.z) + clearance,
    )


def _translate_world(obj: Any, delta: Vector) -> None:
    try:
        obj.matrix_world = Matrix.Translation(delta) @ obj.matrix_world
    except Exception:
        obj.location = obj.location + delta


# ---------------------------------------------------------------------------
# Support surface probe (BVHTree.FromObject downward ray-casts)
# ---------------------------------------------------------------------------


class SupportProbe:
    """Multi-object downward ray-caster built from evaluated BVH trees."""

    def __init__(self, scene: Any, depsgraph: Any = None) -> None:
        self.entries: list[tuple[str, Any, Matrix, Matrix]] = []
        self.object_count = 0
        for obj in list(getattr(scene, "objects", []) or []):
            if not _is_mesh(obj):
                continue
            if getattr(obj, "hide_viewport", False):
                continue
            tree = None
            try:
                tree = BVHTree.FromObject(obj, depsgraph) if depsgraph is not None else None
            except Exception:
                tree = None
            if tree is None:
                try:
                    tree = BVHTree.FromPolygons(
                        [v.co.copy() for v in obj.data.vertices],
                        [tuple(p.vertices) for p in obj.data.polygons],
                        all_triangles=False,
                    )
                except Exception:
                    tree = None
            if tree is None:
                continue
            matrix = obj.matrix_world.copy()
            try:
                inverse = matrix.inverted()
            except Exception:
                continue
            scale = matrix.to_scale()
            if abs(scale.x) < _EPS or abs(scale.y) < _EPS or abs(scale.z) < _EPS:
                continue
            self.entries.append((obj.name, tree, matrix, inverse))
        self.object_count = len(self.entries)

    @property
    def available(self) -> bool:
        return bool(self.entries)

    def raycast_z(
        self,
        point: Vector,
        *,
        exclude_names: set[str] | None = None,
        max_distance: float = 400.0,
    ) -> float | None:
        """Return the highest world-space Z hit directly below `point`."""
        exclude = exclude_names or set()
        direction = Vector((0.0, 0.0, -1.0))
        best: float | None = None
        origin = Vector(point)
        for name, tree, matrix, inverse in self.entries:
            if name in exclude:
                continue
            try:
                local_origin = inverse @ origin
                local_dir = inverse.to_3x3() @ direction
            except Exception:
                continue
            length = local_dir.length
            if length < _EPS:
                continue
            local_dir = local_dir / length
            try:
                hit = tree.ray_cast(local_origin, local_dir, max_distance * length)
            except Exception:
                continue
            if not hit or hit[0] is None:
                continue
            world_hit = matrix @ Vector(hit[0])
            if best is None or world_hit.z > best:
                best = world_hit.z
        return best

    def highest_surface_z(
        self,
        min_corner: Vector,
        max_corner: Vector,
        *,
        exclude_names: set[str] | None = None,
        start_z: float | None = None,
    ) -> float | None:
        """Sample the object footprint and return the topmost support height."""
        inset_x = (max_corner.x - min_corner.x) * 0.08
        inset_y = (max_corner.y - min_corner.y) * 0.08
        xs = (min_corner.x + inset_x, (min_corner.x + max_corner.x) * 0.5, max_corner.x - inset_x)
        ys = (min_corner.y + inset_y, (min_corner.y + max_corner.y) * 0.5, max_corner.y - inset_y)
        top = max_corner.z if start_z is None else start_z
        origin_z = top + 2.0
        hits: list[float] = []
        for x in xs:
            for y in ys:
                z = self.raycast_z(Vector((x, y, origin_z)), exclude_names=exclude_names)
                if z is not None:
                    hits.append(z)
        if not hits:
            return None
        return max(hits)


# ---------------------------------------------------------------------------
# Spatial graph parsing
# ---------------------------------------------------------------------------


def _resolve_object(scene: Any, node: dict[str, Any]) -> Any:
    """Resolve a spatial-graph node to a live scene object (id -> fuzzy name)."""
    node_id = str(node.get("id") or node.get("name") or "")
    node_name = str(node.get("name") or node_id)
    if not node_id and not node_name:
        return None

    exact = scene.objects.get(node_id) or scene.objects.get(node_name)
    if exact is not None:
        return exact

    wanted_id = _norm(node_id)
    wanted_name = _norm(node_name)
    best_obj = None
    best_score = 0.0
    for obj in list(getattr(scene, "objects", []) or []):
        oid = _norm(_obj_id(obj))
        oname = _norm(obj.name)
        score = 0.0
        if wanted_id and oid == wanted_id:
            score = 1.0
        elif wanted_name and oname == wanted_name:
            score = 0.95
        elif wanted_id and (wanted_id in oid or oid in wanted_id) and len(wanted_id) > 3:
            score = 0.8
        elif wanted_name and (wanted_name in oname or oname in wanted_name) and len(wanted_name) > 3:
            score = 0.7
        else:
            overlap = _tokens(node_id) & _tokens(obj.name)
            if overlap and len(overlap) >= 2:
                score = 0.4
        if score > best_score:
            best_score = score
            best_obj = obj
    return best_obj if best_score >= 0.4 else None


def _collect_nodes(scene: Any, raw_nodes: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect resolvable nodes: explicit graph nodes plus tagged scene objects."""
    resolved: dict[str, dict[str, Any]] = {}
    for node in raw_nodes or []:
        obj = _resolve_object(scene, node)
        if obj is None:
            continue
        nid = str(node.get("id") or obj.name)
        role = str(node.get("role") or _obj_role(obj) or "").lower()
        resolved[nid] = {
            "id": nid,
            "object": obj,
            "role": role,
            "grounded": bool(node.get("grounded", True)),
            "static": bool(node.get("static", False)),
        }
    for obj in list(getattr(scene, "objects", []) or []):
        if not _is_mesh(obj):
            continue
        try:
            tagged = bool(obj.get("o3d_spatial_node"))
        except Exception:
            tagged = False
        if not tagged:
            continue
        nid = _obj_id(obj)
        if nid in resolved:
            continue
        resolved[nid] = {
            "id": nid,
            "object": obj,
            "role": _obj_role(obj).lower(),
            "grounded": bool(obj.get("o3d_grounded", True)),
            "static": bool(obj.get("o3d_static", False)),
        }
    return list(resolved.values())


def _is_ground_node(node: dict[str, Any]) -> bool:
    obj = node["object"]
    if node.get("role", "") in GROUND_ROLES:
        return True
    try:
        if bool(obj.get("o3d_ground")):
            return True
    except Exception:
        pass
    name = obj.name.lower()
    return any(token in name for token in GROUND_NAME_TOKENS)


def _topological_order(node_ids: Sequence[str], constraints: Sequence[dict[str, Any]]) -> list[str]:
    """Order support targets before their subjects (pedestal before watch)."""
    deps: dict[str, set[str]] = {nid: set() for nid in node_ids}
    for constraint in constraints:
        if str(constraint.get("type", "")).lower() not in SUPPORT_CONSTRAINT_TYPES:
            continue
        subject = str(constraint.get("subject", ""))
        target = str(constraint.get("target", ""))
        if subject in deps and target in deps and subject != target:
            deps[subject].add(target)
    ordered: list[str] = []
    seen: set[str] = set()

    def _visit(nid: str, stack: set[str]) -> None:
        if nid in seen or nid in stack:
            return
        stack.add(nid)
        for dep in sorted(deps.get(nid, ())):
            _visit(dep, stack)
        stack.discard(nid)
        seen.add(nid)
        ordered.append(nid)

    for nid in node_ids:
        _visit(nid, set())
    return ordered


def _find_hero(nodes: Sequence[dict[str, Any]], scene: Any) -> Any:
    for node in nodes:
        if node.get("role", "") in HERO_ROLES:
            return node["object"]
    for obj in list(getattr(scene, "objects", []) or []):
        try:
            if bool(obj.get("o3d_hero")):
                return obj
        except Exception:
            continue
    for obj in list(getattr(scene, "objects", []) or []):
        if _is_mesh(obj) and ("hero" in obj.name.lower() or "subject" in obj.name.lower()):
            return obj
    # Last resort: active camera focus target, else the densest non-ground mesh.
    candidates = [
        n["object"]
        for n in nodes
        if not _is_ground_node(n) and _is_mesh(n["object"])
    ]
    if candidates:
        return max(candidates, key=lambda o: len(getattr(o.data, "polygons", []) or []))
    return None


# ---------------------------------------------------------------------------
# Grounding pass
# ---------------------------------------------------------------------------


def _snap_to_support(
    probe: SupportProbe,
    obj: Any,
    depsgraph: Any,
    *,
    offset_z_m: float = 0.0,
) -> float:
    """Seat `obj` onto the surface below it. Returns the applied delta Z."""
    bbox = world_bbox(obj, depsgraph)
    if bbox is None:
        return 0.0
    min_c, max_c, _corners = bbox
    exclude = {obj.name} | _descendant_names(obj)
    surface_z = probe.highest_surface_z(min_c, max_c, exclude_names=exclude)
    if surface_z is None:
        return 0.0
    delta = (surface_z + float(offset_z_m)) - min_c.z
    if abs(delta) <= _EPS:
        return 0.0
    _translate_world(obj, Vector((0.0, 0.0, delta)))
    return delta


# ---------------------------------------------------------------------------
# Interpenetration pass
# ---------------------------------------------------------------------------


def _sibling_pairs(nodes: Sequence[dict[str, Any]], constraints: Sequence[dict[str, Any]]) -> list[tuple[dict, dict]]:
    nested: set[frozenset[str]] = set()
    for constraint in constraints:
        if str(constraint.get("type", "")).lower() not in NESTED_CONSTRAINT_TYPES:
            continue
        subject = str(constraint.get("subject", ""))
        target = str(constraint.get("target", ""))
        if subject and target:
            nested.add(frozenset((subject, target)))

    props = [n for n in nodes if not _is_ground_node(n) and _is_mesh(n["object"])]
    pairs: list[tuple[dict, dict]] = []
    for i in range(len(props)):
        for j in range(i + 1, len(props)):
            a, b = props[i], props[j]
            obj_a, obj_b = a["object"], b["object"]
            if frozenset((a["id"], b["id"])) in nested:
                continue
            if obj_a.parent == obj_b or obj_b.parent == obj_a:
                continue
            if _is_descendant_of(obj_a, obj_b) or _is_descendant_of(obj_b, obj_a):
                continue
            if _is_animated(obj_a) or _is_animated(obj_b):
                continue
            pairs.append((a, b))
    return pairs


def _resolve_pair(
    a_obj: Any,
    b_obj: Any,
    depsgraph: Any,
    clearance_m: float,
) -> float:
    """Push two props apart along the cheaper XY axis. Returns overlap depth."""
    bbox_a = world_bbox(a_obj, depsgraph)
    bbox_b = world_bbox(b_obj, depsgraph)
    if bbox_a is None or bbox_b is None:
        return 0.0
    a_min, a_max, _ = bbox_a
    b_min, b_max, _ = bbox_b
    overlap = _aabb_overlap(a_min, a_max, b_min, b_max, clearance_m)
    if min(overlap) <= 0.0:
        return 0.0
    # Vertical stacks (pedestal -> watch) are legitimate support, not overlap.
    if a_min.z >= b_max.z - max(clearance_m, 0.0015) or b_min.z >= a_max.z - max(clearance_m, 0.0015):
        return 0.0
    overlap_z = overlap[2]
    if overlap_z <= 0.0:
        return 0.0
    depth = overlap[2]
    axis = 0 if overlap[0] <= overlap[1] else 1
    center_a = (a_min + a_max) * 0.5
    center_b = (b_min + b_max) * 0.5
    sign = -1.0 if getattr(center_a, "xyz"[axis]) < getattr(center_b, "xyz"[axis]) else 1.0
    push = (max(overlap[0], 0.0) if axis == 0 else max(overlap[1], 0.0)) + clearance_m
    push = min(push, 0.5)
    delta = Vector((0.0, 0.0, 0.0))
    delta[axis] = sign * push * 0.5
    _translate_world(a_obj, delta)
    _translate_world(b_obj, -delta)
    return float(min(max(overlap[0], overlap[1]), depth))


# ---------------------------------------------------------------------------
# Occlusion measurement
# ---------------------------------------------------------------------------


def _hero_targets(camera: Any, hero: Any, depsgraph: Any) -> list[Vector]:
    bbox = world_bbox(hero, depsgraph)
    if bbox is None:
        return []
    _min_c, _max_c, corners = bbox
    center = (bbox[0] + bbox[1]) * 0.5
    cam_loc = camera.matrix_world.translation
    nearest = sorted(corners, key=lambda corner: (corner - cam_loc).length)[:4]
    return [center] + list(nearest)


def measure_subject_occlusion(
    scene: Any,
    camera: Any,
    hero: Any,
    depsgraph: Any,
) -> tuple[float, dict[str, Any]]:
    """Cast a 5-ray bundle camera -> hero bbox center/corners."""
    if camera is None or hero is None:
        return 0.0, {}
    targets = _hero_targets(camera, hero, depsgraph)
    if not targets:
        return 0.0, {}
    cam_loc = camera.matrix_world.translation.copy()
    blocked = 0
    occluders: dict[str, Any] = {}
    for target in targets:
        direction = target - cam_loc
        distance = direction.length
        if distance <= 1e-5:
            continue
        direction = direction / distance
        try:
            hit = scene.ray_cast(depsgraph, cam_loc, direction, distance=distance * 0.995)
        except TypeError:
            try:
                hit = scene.ray_cast(depsgraph, cam_loc, direction, distance * 0.995)
            except Exception:
                continue
        except Exception:
            continue
        if not hit or not hit[0]:
            continue
        hit_obj = hit[4] if len(hit) > 4 else None
        if hit_obj is None:
            continue
        if hit_obj == hero or _is_descendant_of(hit_obj, hero):
            continue
        if not _camera_visible(hit_obj):
            continue
        blocked += 1
        occluders[hit_obj.name] = hit_obj
    return blocked / float(len(targets)), occluders


def _nudge_occluder(occluder: Any, hero: Any, camera: Any, step: float, depsgraph: Any) -> bool:
    """Slide an occluder sideways, perpendicular to the camera->hero axis."""
    if not _is_mesh(occluder) or occluder.parent is not None:
        return False
    cam_loc = camera.matrix_world.translation
    hero_loc = hero.matrix_world.translation
    axis = hero_loc - cam_loc
    axis.z = 0.0
    if axis.length < 1e-5:
        axis = Vector((0.0, 1.0, 0.0))
    axis.normalize()
    perp = Vector((-axis.y, axis.x, 0.0))
    if perp.length < 1e-5:
        return False
    perp.normalize()
    # Choose the side the object already sits on so the move is minimal.
    offset = occluder.matrix_world.translation - (cam_loc + hero_loc) * 0.5
    sign = -1.0 if perp.dot(offset) < 0.0 else 1.0
    _translate_world(occluder, perp * (step * sign))
    return True


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def solve_scene_layout(
    scene: Any,
    spatial_graph: dict[str, Any] | None,
    max_iterations: int = 12,
    clearance_m: float = 0.002,
    *,
    depsgraph: Any = None,
) -> dict[str, Any]:
    """Ground, de-overlap and de-occlude a built Blender scene in place.

    Returns the M1 solver contract:
    ``{"constraints_solved", "remaining_floating",
       "remaining_interpenetrations", "subject_occlusion_ratio"}``.
    """
    graph = spatial_graph if isinstance(spatial_graph, dict) else {}
    raw_nodes = [n for n in (graph.get("nodes") or []) if isinstance(n, dict)]
    constraints = [c for c in (graph.get("constraints") or []) if isinstance(c, dict)]
    max_iterations = max(1, int(max_iterations or 1))
    clearance_m = max(0.0, float(clearance_m if clearance_m is not None else 0.002))

    depsgraph = depsgraph or _depsgraph()
    _refresh_view_layer()

    nodes = _collect_nodes(scene, raw_nodes)
    solved = 0

    if not nodes:
        # Still measure occlusion even when no spatial graph was supplied.
        camera = getattr(scene, "camera", None)
        hero = _find_hero(nodes, scene)
        ratio, _occ = measure_subject_occlusion(scene, camera, hero, depsgraph)
        return {
            "constraints_solved": 0,
            "remaining_floating": [],
            "remaining_interpenetrations": [],
            "subject_occlusion_ratio": round(float(ratio), 4),
            "node_count": 0,
        }

    probe = SupportProbe(scene, depsgraph)
    node_by_id = {node["id"]: node for node in nodes}
    order = _topological_order([n["id"] for n in nodes], constraints)

    # ---------------------------------------------------------------- grounding
    ground_snapped = 0
    for node_id in order:
        node = node_by_id.get(node_id)
        if node is None:
            continue
        obj = node["object"]
        if not node.get("grounded", True):
            continue
        if _is_ground_node(node) and node.get("static", False):
            continue
        if _is_animated(obj):
            continue
        offset_z = 0.0
        for constraint in constraints:
            if str(constraint.get("type", "")).lower() not in SUPPORT_CONSTRAINT_TYPES:
                continue
            if str(constraint.get("subject", "")) != node_id:
                continue
            offset_z = float(constraint.get("offset_z_m", 0.0) or 0.0)
            break
        if probe.available:
            delta = _snap_to_support(probe, obj, depsgraph, offset_z_m=offset_z)
            if abs(delta) > 1e-5:
                ground_snapped += 1
                solved += 1
            elif offset_z > 0.0:
                solved += 1
        _refresh_view_layer()

    # ------------------------------------------------ explicit graph constraints
    for constraint in constraints:
        ctype = str(constraint.get("type", "")).lower()
        subject = node_by_id.get(str(constraint.get("subject", "")))
        target = node_by_id.get(str(constraint.get("target", "")))
        if subject is None or target is None:
            continue
        subject_obj = subject["object"]
        target_obj = target["object"]
        if ctype == "beside":
            distance = float(constraint.get("distance_m", 0.0) or 0.0)
            direction = constraint.get("direction_xy") or [1.0, 0.0]
            try:
                dx, dy = float(direction[0]), float(direction[1])
            except Exception:
                dx, dy = 1.0, 0.0
            norm = math.hypot(dx, dy) or 1.0
            target_loc = target_obj.matrix_world.translation
            desired = Vector(
                (
                    target_loc.x + (dx / norm) * distance,
                    target_loc.y + (dy / norm) * distance,
                    subject_obj.matrix_world.translation.z,
                )
            )
            current = subject_obj.matrix_world.translation
            delta = Vector((desired.x - current.x, desired.y - current.y, 0.0))
            if delta.length > 1e-4:
                _translate_world(subject_obj, delta)
                solved += 1
                _refresh_view_layer()
                if probe.available and subject.get("grounded", True) and not _is_animated(subject_obj):
                    _snap_to_support(probe, subject_obj, depsgraph)
        elif ctype == "face_toward":
            from mathutils import Euler

            axis_name = str(constraint.get("axis", "+X"))
            sign = -1.0 if axis_name.startswith("-") else 1.0
            target_loc = target_obj.matrix_world.translation
            loc = subject_obj.matrix_world.translation
            if math.hypot(target_loc.x - loc.x, target_loc.y - loc.y) > 1e-5:
                angle = math.atan2(target_loc.y - loc.y, target_loc.x - loc.x)
                if abs(abs(angle) - math.pi) < 1e-3:
                    angle = 0.0
                euler = Euler((0.0, 0.0, angle if sign > 0 else angle + math.pi), "XYZ")
                subject_obj.rotation_euler = euler
                solved += 1
                _refresh_view_layer()

    # ------------------------------------------------------- de-overlap (XY push)
    pairs = _sibling_pairs(nodes, constraints)
    remaining_interpenetrations: list[dict[str, Any]] = []
    for iteration in range(max_iterations):
        moved = False
        for node_a, node_b in pairs:
            depth = _resolve_pair(node_a["object"], node_b["object"], depsgraph, clearance_m)
            if depth > 0.0:
                moved = True
                solved += 1
        if not moved:
            break
        _refresh_view_layer()
        if probe.available:
            for node_a, node_b in pairs:
                for node in (node_a, node_b):
                    obj = node["object"]
                    if node.get("grounded", True) and not _is_animated(obj):
                        _snap_to_support(probe, obj, depsgraph)
            _refresh_view_layer()

    for node_a, node_b in pairs:
        bbox_a = world_bbox(node_a["object"], depsgraph)
        bbox_b = world_bbox(node_b["object"], depsgraph)
        if bbox_a is None or bbox_b is None:
            continue
        overlap = _aabb_overlap(bbox_a[0], bbox_a[1], bbox_b[0], bbox_b[1], clearance_m * 0.5)
        if min(overlap) > clearance_m * 0.5:
            if bbox_a[0].z >= bbox_b[1].z - FLOAT_TOLERANCE_M:
                continue
            if bbox_b[0].z >= bbox_a[1].z - FLOAT_TOLERANCE_M:
                continue
            remaining_interpenetrations.append(
                {
                    "a": node_a["id"],
                    "b": node_b["id"],
                    "overlap_m": [round(float(v), 5) for v in overlap],
                }
            )

    # ------------------------------------------------------------- camera occlusion
    camera = getattr(scene, "camera", None)
    hero = _find_hero(nodes, scene)
    ratio, occluders = measure_subject_occlusion(scene, camera, hero, depsgraph)
    if ratio > OCCLUSION_LIMIT and camera is not None and hero is not None:
        for attempt in range(max_iterations):
            step = 0.02 * (1.0 + attempt * 0.5)
            for occluder in list(occluders.values()):
                if _nudge_occluder(occluder, hero, camera, step, depsgraph):
                    solved += 1
            _refresh_view_layer()
            if probe.available:
                for occluder in list(occluders.values()):
                    if _is_mesh(occluder) and not _is_animated(occluder):
                        _snap_to_support(probe, occluder, depsgraph)
                _refresh_view_layer()
            ratio, occluders = measure_subject_occlusion(scene, camera, hero, depsgraph)
            if ratio <= OCCLUSION_LIMIT:
                break

    # ------------------------------------------------------------ floating audit
    remaining_floating: list[dict[str, Any]] = []
    if probe.available:
        for node in nodes:
            obj = node["object"]
            if not node.get("grounded", True) or _is_ground_node(node) or _is_animated(obj):
                continue
            bbox = world_bbox(obj, depsgraph)
            if bbox is None:
                continue
            min_c, max_c, _ = bbox
            exclude = {obj.name} | _descendant_names(obj)
            surface_z = probe.highest_surface_z(min_c, max_c, exclude_names=exclude)
            if surface_z is None:
                continue
            gap = min_c.z - surface_z
            if gap > FLOAT_TOLERANCE_M or gap < -FLOAT_TOLERANCE_M:
                remaining_floating.append(
                    {"id": node["id"], "name": obj.name, "gap_m": round(float(gap), 5)}
                )

    _refresh_view_layer()

    return {
        "constraints_solved": int(solved),
        "remaining_floating": remaining_floating,
        "remaining_interpenetrations": remaining_interpenetrations,
        "subject_occlusion_ratio": round(float(ratio), 4),
        "node_count": len(nodes),
        "ground_snapped": ground_snapped,
        "support_objects": probe.object_count,
    }


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def _apply_render_safe_guess(scene: Any) -> None:
    try:
        if hasattr(scene.render, "use_motion_blur"):
            scene.render.use_motion_blur = scene.render.use_motion_blur
    except Exception:
        pass


def main() -> int:
    job = load_job_from_argv()
    params = job.get("params") or {}
    output_dir = job.get("output_dir") or params.get("output_dir") or "."
    scene_path = params.get("scene_in") or job.get("scene_path")
    scene_out = params.get("scene_out") or scene_path

    result: dict[str, Any] = {
        "ok": False,
        "op": str(job.get("op") or OP_NAME),
        "job_id": job.get("job_id", ""),
        "blender_version": list(BLENDER_VERSION),
        "artifacts": {},
        "metrics": {},
        "errors": [],
    }

    try:
        if scene_path:
            blend = Path(str(scene_path)).expanduser()
            if blend.is_file():
                bpy.ops.wm.open_mainfile(filepath=str(blend))
            else:
                result["errors"].append(f"scene_in not found: {blend}")
        scene = bpy.context.scene
        _apply_render_safe_guess(scene)

        solver_metrics = solve_scene_layout(
            scene,
            params.get("spatial_graph") or {},
            max_iterations=int(params.get("max_iterations", 12) or 12),
            clearance_m=float(params.get("clearance_m", 0.002) or 0.002),
        )

        if scene_out:
            target = Path(str(scene_out)).expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                bpy.context.preferences.filepaths.save_version = 0
            except Exception:
                pass
            bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True)
            for suffix in (".blend1", ".blend2"):
                bak = target.with_name(target.name + suffix)
                if bak.exists():
                    try:
                        bak.unlink()
                    except Exception:
                        pass
            result["artifacts"]["scene_blend"] = str(target)

        metrics = {
            "constraints_solved": int(solver_metrics.get("constraints_solved", 0)),
            "remaining_floating": solver_metrics.get("remaining_floating", []),
            "remaining_interpenetrations": solver_metrics.get("remaining_interpenetrations", []),
            "subject_occlusion_ratio": float(
                solver_metrics.get("subject_occlusion_ratio", 0.0)
            ),
            "ground_snapped": int(solver_metrics.get("ground_snapped", 0)),
            "support_objects": int(solver_metrics.get("support_objects", 0)),
            "spatial_solver_applied": True,
        }
        result["metrics"] = metrics
        # Mirror the core M1 keys at top level for direct consumers.
        result.update(
            {
                "constraints_solved": metrics["constraints_solved"],
                "remaining_floating": metrics["remaining_floating"],
                "remaining_interpenetrations": metrics["remaining_interpenetrations"],
                "subject_occlusion_ratio": metrics["subject_occlusion_ratio"],
            }
        )
        result["ok"] = True
    except Exception as exc:  # pragma: no cover - Blender-side guard
        result["ok"] = False
        result["errors"].append(f"{type(exc).__name__}: {exc}")
        result["traceback"] = traceback.format_exc()

    write_result_atomic(output_dir, result)
    if not result["ok"]:
        print(f"[{OP_NAME}] failed: {result['errors']}")
        return 1
    print(
        f"[{OP_NAME}] solved={result['constraints_solved']} "
        f"floating={len(result['remaining_floating'])} "
        f"interpenetrations={len(result['remaining_interpenetrations'])} "
        f"occlusion={result['subject_occlusion_ratio']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
