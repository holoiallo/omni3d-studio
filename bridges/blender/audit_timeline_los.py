"""Blender 4.2 - 5.3+ Full-Timeline Solid-Mesh BVH Raycast LOS & Framing Pre-Flight Bridge.

Invoked via `o3d.core.blender_runner.run_blender_job(bridge, op="audit_timeline_los", ...)`.

Eliminates single-frame AABB false positives (caused by rain/fog/volume domains) while catching
real multi-frame solid terrain/prop occlusions, out-of-frame hero drift, and poor screen framing
across the ENTIRE timeline in ~2-5 seconds (pure CPU BVH raycast, zero GPU render cost!).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import sys
import time
import traceback
from typing import Any

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from _compat import BLENDER_VERSION, load_job_from_argv, write_result_atomic  # noqa: E402

_NON_SOLID_NAME_TOKENS: tuple[str, ...] = (
    "rain",
    "mist",
    "fog",
    "cloud",
    "smoke",
    "pyro",
    "vdb",
    "volume",
    "vol_",
    "_vol",
    "spray",
    "droplet",
    "water_drop",
    "dust",
    "spark",
    "beam",
    "cone",
    "flare",
    "halo",
    "glow",
    "sky",
    "dome",
    "atmo",
    "glass",
    "window",
    "windshield",
    "transp",
)


def _is_non_solid_material(mat: Any) -> bool:
    """Return True if a material is purely volumetric or highly transparent/transmissive."""
    if mat is None or not getattr(mat, "use_nodes", False) or mat.node_tree is None:
        return False
    nt = mat.node_tree
    out_node = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and getattr(n, "is_active_output", True)), None)
    if out_node is None:
        out_node = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out_node is None:
        return False
    surf_in = out_node.inputs.get("Surface")
    vol_in = out_node.inputs.get("Volume")
    # Pure volume shader with no surface link -> non-solid atmosphere/smoke
    if (surf_in is None or not surf_in.is_linked) and (vol_in is not None and vol_in.is_linked):
        return True
    if surf_in is not None and surf_in.is_linked:
        src = surf_in.links[0].from_node
        if src.type in ("BSDF_TRANSPARENT", "BSDF_GLASS", "BSDF_REFRACTION", "ADD_SHADER"):
            return True
        if src.type == "BSDF_PRINCIPLED":
            alpha_s = src.inputs.get("Alpha")
            if alpha_s is not None and not alpha_s.is_linked and float(alpha_s.default_value) < 0.35:
                return True
            trans_s = src.inputs.get("Transmission Weight") or src.inputs.get("Transmission")
            if trans_s is not None and not trans_s.is_linked and float(trans_s.default_value) > 0.72:
                return True
    return False


def _is_ignored_occluder(
    obj: Any,
    hero_names: set[str],
    extra_ignore: tuple[str, ...],
) -> bool:
    if obj is None:
        return True
    if obj.name in hero_names:
        return True
    if obj.type != "MESH":
        return True
    if getattr(obj, "hide_render", False) or getattr(obj, "hide_viewport", False):
        return True
    if hasattr(obj, "visible_camera") and not obj.visible_camera:
        return True
    low = obj.name.lower()
    if any(tok in low for tok in _NON_SOLID_NAME_TOKENS):
        return True
    if extra_ignore and any(tok in low for tok in extra_ignore):
        return True
    mats = [slot.material for slot in getattr(obj, "material_slots", []) if slot.material is not None]
    if mats and all(_is_non_solid_material(m) for m in mats):
        return True
    return False


def _collect_hero_objects(scene: Any, hero_query: str | None) -> tuple[list[Any], str]:
    """Locate the hero subject object(s) by explicit name/collection or smart auto-detection."""
    all_objs = list(scene.objects)

    # 1. Explicit collection or object name / substring
    if hero_query:
        q = hero_query.strip()
        q_low = q.lower()
        # Exact collection match
        coll = bpy.data.collections.get(q)
        if coll is not None:
            meshes = [o for o in coll.all_objects if o.type == "MESH" and not o.hide_render]
            if meshes:
                return meshes, f"collection:{coll.name}"
        # Exact object match (+ mesh descendants if Empty/Armature root)
        exact = bpy.data.objects.get(q)
        if exact is not None:
            children = [o for o in all_objs if o.type == "MESH" and not o.hide_render and _is_descendant(o, exact)]
            if exact.type == "MESH":
                return [exact] + [c for c in children if c != exact], f"object:{exact.name}"
            if children:
                return children, f"hierarchy:{exact.name}"
            return [exact], f"object:{exact.name}"
        # Substring match across collections then objects
        for c in bpy.data.collections:
            if q_low in c.name.lower():
                meshes = [o for o in c.all_objects if o.type == "MESH" and not o.hide_render]
                if meshes:
                    return meshes, f"collection:{c.name}"
        hits = [o for o in all_objs if o.type == "MESH" and not o.hide_render and q_low in o.name.lower()]
        if hits:
            return hits, f"match:{q}"

    # 2. Smart auto-detection: prefer Hero/Car/Vehicle/Character/Subject collections or animated meshes
    priority_tokens = ("hero", "gt3", "car", "vehicle", "character", "subject", "actor", "mech", "robot")
    for c in bpy.data.collections:
        cl = c.name.lower()
        if any(t in cl for t in priority_tokens):
            meshes = [o for o in c.all_objects if o.type == "MESH" and not o.hide_render]
            if meshes:
                return meshes, f"auto_collection:{c.name}"

    for o in all_objs:
        ol = o.name.lower()
        if any(t in ol for t in priority_tokens) and not o.hide_render:
            if o.type == "MESH":
                return [o], f"auto_object:{o.name}"
            desc = [c for c in all_objs if c.type == "MESH" and not c.hide_render and _is_descendant(c, o)]
            if desc:
                return desc, f"auto_hierarchy:{o.name}"

    # Fallback: pick first animated non-camera mesh, or largest non-ground mesh
    animated = [
        o for o in all_objs
        if o.type == "MESH" and not o.hide_render and o.animation_data and o.animation_data.action
    ]
    if animated:
        return [animated[0]], f"auto_animated:{animated[0].name}"

    meshes = [
        o for o in all_objs
        if o.type == "MESH"
        and not o.hide_render
        and not any(k in o.name.lower() for k in ("ground", "floor", "terrain", "road", "plane", "sky", "dome"))
    ]
    if meshes:
        return [meshes[0]], f"auto_mesh:{meshes[0].name}"

    any_mesh = [o for o in all_objs if o.type == "MESH" and not o.hide_render]
    if any_mesh:
        return [any_mesh[0]], f"fallback_mesh:{any_mesh[0].name}"
    raise ValueError("No visible hero mesh object found in scene for timeline LOS audit.")


def _is_descendant(obj: Any, ancestor: Any) -> bool:
    cur = obj.parent
    depth = 0
    while cur is not None and depth < 32:
        if cur == ancestor:
            return True
        cur = cur.parent
        depth += 1
    return False


def _hero_world_bounds(hero_objs: list[Any], depsgraph: Any) -> tuple[Vector, Vector, list[Vector]]:
    pts: list[Vector] = []
    for obj in hero_objs:
        ev = obj.evaluated_get(depsgraph)
        mw = ev.matrix_world
        if hasattr(ev, "bound_box") and ev.bound_box:
            for corner in ev.bound_box:
                pts.append(mw @ Vector(corner))
        else:
            pts.append(mw.translation.copy())
    if not pts:
        z = Vector((0.0, 0.0, 0.0))
        return z, z, [z]
    min_v = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    max_v = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    # 8 combined AABB corners for clean screen-space coverage
    corners = [
        Vector((x, y, z))
        for x in (min_v.x, max_v.x)
        for y in (min_v.y, max_v.y)
        for z in (min_v.z, max_v.z)
    ]
    return min_v, max_v, corners


def _solid_raycast_blocked(
    scene: Any,
    depsgraph: Any,
    origin: Vector,
    target: Vector,
    hero_names: set[str],
    extra_ignore: tuple[str, ...],
) -> tuple[bool, str | None]:
    """Pierce through non-solid/volume/transparent meshes to test for genuine solid LOS obstruction."""
    vec = target - origin
    total_dist = vec.length
    if total_dist < 0.05:
        return False, None
    direction = vec.normalized()
    cur_origin = origin + direction * 0.05
    rem_dist = total_dist - 0.12

    for _hop in range(14):
        if rem_dist <= 0.05:
            return False, None
        hit, hit_loc, _hit_norm, _hit_idx, hit_obj, _hit_mat = scene.ray_cast(
            depsgraph, cur_origin, direction, distance=rem_dist
        )
        if not hit or hit_obj is None:
            return False, None
        if hit_obj.name in hero_names:
            return False, None
        if not _is_ignored_occluder(hit_obj, hero_names, extra_ignore):
            return True, hit_obj.name
        # Non-solid hit (rain/fog/glass): step slightly past and continue
        stepped = (hit_loc - cur_origin).length + 0.03
        cur_origin = hit_loc + direction * 0.03
        rem_dist -= stepped
    return False, None


def _compress_ranges(frame_nums: list[int]) -> list[str]:
    if not frame_nums:
        return []
    nums = sorted(set(frame_nums))
    out: list[str] = []
    start = prev = nums[0]
    for f in nums[1:]:
        if f != prev + 1:
            out.append(f"F{start:04d}" if start == prev else f"F{start:04d}-F{prev:04d}")
            start = f
        prev = f
    out.append(f"F{start:04d}" if start == prev else f"F{start:04d}-F{prev:04d}")
    return out


def _run(job: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    scene_path = Path(str(job.get("scene_path") or "")).expanduser().resolve()
    if not scene_path.is_file():
        raise FileNotFoundError(f"Scene .blend not found: {scene_path}")
    params = dict(job.get("params") or {})

    bpy.ops.wm.open_mainfile(filepath=str(scene_path))
    scene = bpy.context.scene
    cam = scene.camera or next((o for o in scene.objects if o.type == "CAMERA"), None)
    if cam is None:
        raise ValueError("No camera object found in scene.")

    hero_objs, hero_source = _collect_hero_objects(scene, params.get("hero_name"))
    hero_names = {o.name for o in hero_objs}
    # Include parent/child mesh names of hero objects so self-hits never count as blockers
    for o in scene.objects:
        if o.type == "MESH" and any(_is_descendant(o, h) or _is_descendant(h, o) for h in hero_objs):
            hero_names.add(o.name)

    extra_ignore = tuple(str(x).strip().lower() for x in (params.get("ignore_patterns") or []) if str(x).strip())

    explicit_frames = params.get("frames")
    if isinstance(explicit_frames, list) and explicit_frames:
        frames = sorted(set(int(f) for f in explicit_frames))
    else:
        f_start = int(params.get("frame_start") if params.get("frame_start") is not None else scene.frame_start)
        f_end = int(params.get("frame_end") if params.get("frame_end") is not None else scene.frame_end)
        f_step = max(1, int(params.get("frame_step") or 1))
        frames = list(range(f_start, f_end + 1, f_step))

    max_major_occ = int(params.get("max_major_occluded", 0))
    max_out_of_frame = int(params.get("max_out_of_frame", 0))

    per_frame: list[dict[str, Any]] = []
    major_occ_frames: list[int] = []
    any_occ_frames: list[int] = []
    out_of_frame_frames: list[int] = []
    edge_clipped_frames: list[int] = []
    blocker_counts: Counter[str] = Counter()

    for f in frames:
        scene.frame_set(f)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        ev_cam = cam.evaluated_get(depsgraph)
        cam_pos = ev_cam.matrix_world.translation.copy()

        min_v, max_v, corners = _hero_world_bounds(hero_objs, depsgraph)
        center = (min_v + max_v) * 0.5
        span = max_v - min_v

        # 5 core probe targets across the hero envelope (center, roof/top, +X/-X or +Y/-Y quarters)
        probes = [
            center,
            Vector((center.x, center.y, min_v.z + span.z * 0.82)),
            Vector((min_v.x + span.x * 0.25, center.y, min_v.z + span.z * 0.55)),
            Vector((min_v.x + span.x * 0.75, center.y, min_v.z + span.z * 0.55)),
            Vector((center.x, min_v.y + span.y * 0.75, min_v.z + span.z * 0.55)),
        ]

        occ_count = 0
        blockers: list[str] = []
        for pt in probes:
            blocked, bname = _solid_raycast_blocked(scene, depsgraph, cam_pos, pt, hero_names, extra_ignore)
            if blocked:
                occ_count += 1
                if bname:
                    blockers.append(bname)
                    blocker_counts[bname] += 1

        any_occ = occ_count >= 1
        major_occ = occ_count >= 3
        if any_occ:
            any_occ_frames.append(f)
        if major_occ:
            major_occ_frames.append(f)

        # Screen-space framing & coverage
        c_ndc = world_to_camera_view(scene, ev_cam, center)
        proj = [world_to_camera_view(scene, ev_cam, pt) for pt in corners]
        in_front = c_ndc.z > 0.05 and any(p.z > 0.05 for p in proj)
        in_frame = bool(in_front and 0.0 <= c_ndc.x <= 1.0 and 0.0 <= c_ndc.y <= 1.0)
        xs = [p.x for p in proj if p.z > 0.05]
        ys = [p.y for p in proj if p.z > 0.05]
        if xs and ys:
            x0, x1 = max(0.0, min(xs)), min(1.0, max(xs))
            y0, y1 = max(0.0, min(ys)), min(1.0, max(ys))
            cov_pct = max(0.0, (x1 - x0) * (y1 - y0)) * 100.0
            edge_clipped = bool(min(xs) < -0.02 or max(xs) > 1.02 or min(ys) < -0.02 or max(ys) > 1.02)
        else:
            cov_pct = 0.0
            edge_clipped = True

        if not in_frame:
            out_of_frame_frames.append(f)
        elif edge_clipped:
            edge_clipped_frames.append(f)

        per_frame.append(
            {
                "frame": f,
                "occluded_probes": occ_count,
                "major_occluded": major_occ,
                "any_occluded": any_occ,
                "blockers": sorted(set(blockers)),
                "center_ndc": [round(float(c_ndc.x), 4), round(float(c_ndc.y), 4)],
                "in_frame": in_frame,
                "edge_clipped": edge_clipped,
                "screen_coverage_pct": round(float(cov_pct), 2),
                "cam_dist_m": round(float((center - cam_pos).length), 2),
            }
        )

    covs = [r["screen_coverage_pct"] for r in per_frame]
    dists = [r["cam_dist_m"] for r in per_frame]
    elapsed = round(time.perf_counter() - t0, 3)

    issues: list[str] = []
    if len(major_occ_frames) > max_major_occ:
        issues.append(
            f"[TIMELINE_LOS_OCCLUSION] Hero occluded (>=3/5 probes blocked by solid mesh) on "
            f"{len(major_occ_frames)}/{len(frames)} frames: {_compress_ranges(major_occ_frames)}; "
            f"top blockers={blocker_counts.most_common(4)}"
        )
    if len(out_of_frame_frames) > max_out_of_frame:
        issues.append(
            f"[TIMELINE_OUT_OF_FRAME] Hero center left camera viewport on "
            f"{len(out_of_frame_frames)}/{len(frames)} frames: {_compress_ranges(out_of_frame_frames)}"
        )

    warnings: list[str] = []
    if any_occ_frames and len(major_occ_frames) <= max_major_occ:
        warnings.append(
            f"Minor partial occlusion (1-2/5 probes) on {len(any_occ_frames)} frames: {_compress_ranges(any_occ_frames)}"
        )
    if edge_clipped_frames:
        warnings.append(
            f"Hero bounding box clipped viewport edge on {len(edge_clipped_frames)} frames: {_compress_ranges(edge_clipped_frames)}"
        )

    passed = len(issues) == 0
    return {
        "ok": True,
        "op": "audit_timeline_los",
        "passed": passed,
        "blender_version": list(BLENDER_VERSION),
        "metrics": {
            "hero_source": hero_source,
            "hero_mesh_count": len(hero_names),
            "camera_name": cam.name,
            "total_frames": len(frames),
            "major_occluded_frames": len(major_occ_frames),
            "any_occluded_frames": len(any_occ_frames),
            "out_of_frame_frames": len(out_of_frame_frames),
            "edge_clipped_frames": len(edge_clipped_frames),
            "major_occluded_ranges": _compress_ranges(major_occ_frames),
            "any_occluded_ranges": _compress_ranges(any_occ_frames),
            "out_of_frame_ranges": _compress_ranges(out_of_frame_frames),
            "top_blockers": [{"object": k, "probe_hits": v} for k, v in blocker_counts.most_common(8)],
            "min_coverage_pct": round(min(covs), 2) if covs else 0.0,
            "median_coverage_pct": round(sorted(covs)[len(covs) // 2], 2) if covs else 0.0,
            "max_coverage_pct": round(max(covs), 2) if covs else 0.0,
            "min_cam_dist_m": round(min(dists), 2) if dists else 0.0,
            "max_cam_dist_m": round(max(dists), 2) if dists else 0.0,
            "elapsed_s": elapsed,
        },
        "issues": issues,
        "warnings": warnings,
        "per_frame": per_frame,
        "errors": [],
    }


def main() -> int:
    job = load_job_from_argv()
    output_dir = Path(job["output_dir"])
    try:
        payload = _run(job)
    except Exception as exc:
        payload = {
            "ok": False,
            "op": "audit_timeline_los",
            "passed": False,
            "blender_version": list(BLENDER_VERSION),
            "metrics": {},
            "issues": [f"{type(exc).__name__}: {exc}"],
            "warnings": [],
            "per_frame": [],
            "errors": [f"{type(exc).__name__}: {exc}", traceback.format_exc()],
        }
        write_result_atomic(output_dir, payload)
        return 1
    write_result_atomic(output_dir, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
