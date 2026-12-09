"""Solidify-Muted Multi-Frame `BVHTree.overlap` Mesh Penetration Auditor (`bridges/blender/audit_bvh_penetration.py`).

Evaluates exact world-space triangle-vs-triangle overlaps between specified (or auto-discovered
character-vs-prop) mesh pairs across animation frames while temporarily mutating `SOLIDIFY`
outline modifiers OFF so inverted-hull NPR outlines never cause false penetration counts.

Zero hardcoded local drive paths.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

try:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]
    from mathutils.bvhtree import BVHTree  # type: ignore[import-not-found]
except ImportError:
    bpy = None
    Vector = None
    BVHTree = None


DEFAULT_HERO_PREFIXES = (
    "Hero", "Body", "Face", "Hair", "Chara", "Avatar", "Character", "VRM_",
)

DEFAULT_PROP_TOKENS = (
    "prop", "sodacan", "can_", "_can", "bottle", "drink", "cup", "mug",
    "vending", "phone", "umbrella", "chair", "table", "desk", "bench",
    "weapon", "sword", "bag", "box", "crate", "droplet", "mirror",
    "book", "laptop", "glass_prop", "display_",
)

DEFAULT_IGNORE_TOKENS = (
    "proxy", "windwisp", "glasssheen", "atmosphere", "glint", "lightbeam",
    "showcaseglass", "citymist", "warmreflection", "castshadow", "contactshadow",
    "mistplane", "fogcard", "volcone", "godraycard", "backdrop", "bg_sky",
    "bokeh", "dustmote", "temp_", "outline",
)


def classify_bvh_role(name: str, *, has_armature_modifier: bool = False) -> str:
    """Classify a scene mesh object into `'character'`, `'prop'`, or `'ignore'` for BVH auto-discovery."""
    low = name.lower()
    if any(tok in low for tok in DEFAULT_IGNORE_TOKENS) or low == "sky" or low.startswith("sky_"):
        return "ignore"
    if low == "can" or any(tok in low for tok in DEFAULT_PROP_TOKENS):
        return "prop"
    if has_armature_modifier:
        return "character"
    if any(name.startswith(p) or low.startswith(p.lower()) for p in DEFAULT_HERO_PREFIXES):
        return "character"
    return "prop"


def aabb_overlaps(
    min_a: tuple[float, float, float],
    max_a: tuple[float, float, float],
    min_b: tuple[float, float, float],
    max_b: tuple[float, float, float],
    *,
    margin: float = 0.002,
) -> bool:
    """Return True if two 3D world-space AABBs intersect within `margin` meters."""
    return (
        min_a[0] <= max_b[0] + margin
        and max_a[0] + margin >= min_b[0]
        and min_a[1] <= max_b[1] + margin
        and max_a[1] + margin >= min_b[1]
        and min_a[2] <= max_b[2] + margin
        and max_a[2] + margin >= min_b[2]
    )


def _world_aabb(eval_obj: Any) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    bb = getattr(eval_obj, "bound_box", None)
    if not bb:
        return None
    mw = eval_obj.matrix_world
    pts = [mw @ Vector(corner) for corner in bb]
    xs = [float(p.x) for p in pts]
    ys = [float(p.y) for p in pts]
    zs = [float(p.z) for p in pts]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def discover_character_prop_pairs(
    scene: Any,
    frames: list[int],
    *,
    bbox_margin: float = 0.002,
) -> dict[str, Any]:
    """Auto-discover bbox-overlapping character-vs-prop mesh pairs across sampled frames."""
    if bpy is None or Vector is None:
        raise RuntimeError("discover_character_prop_pairs must execute inside Blender.")

    char_objs: list[Any] = []
    prop_objs: list[Any] = []
    for obj in scene.objects:
        if obj.type != "MESH" or obj.data is None or len(obj.data.polygons) == 0:
            continue
        if obj.hide_render or obj.hide_viewport or getattr(obj, "display_type", "TEXTURED") in ("WIRE", "BOUNDS"):
            continue
        has_arm_mod = any(getattr(m, "type", "") == "ARMATURE" for m in getattr(obj, "modifiers", ()))
        role = classify_bvh_role(obj.name, has_armature_modifier=has_arm_mod)
        if role == "character":
            char_objs.append(obj)
        elif role == "prop":
            prop_objs.append(obj)

    candidate_pairs_considered = len(char_objs) * len(prop_objs)
    overlapping: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    if char_objs and prop_objs:
        for f in frames:
            scene.frame_set(f)
            dg = bpy.context.evaluated_depsgraph_get()
            char_aabbs: list[tuple[str, tuple[float, float, float], tuple[float, float, float]]] = []
            for co in char_objs:
                ab = _world_aabb(co.evaluated_get(dg))
                if ab is not None:
                    char_aabbs.append((co.name, ab[0], ab[1]))
            prop_aabbs: list[tuple[str, tuple[float, float, float], tuple[float, float, float]]] = []
            for po in prop_objs:
                ab = _world_aabb(po.evaluated_get(dg))
                if ab is not None:
                    prop_aabbs.append((po.name, ab[0], ab[1]))
            for cname, cmin, cmax in char_aabbs:
                for pname, pmin, pmax in prop_aabbs:
                    key = (cname, pname)
                    if key in seen:
                        continue
                    if aabb_overlaps(cmin, cmax, pmin, pmax, margin=bbox_margin):
                        seen.add(key)
                        overlapping.append(key)

    return {
        "pairs": overlapping,
        "candidate_pairs_considered": candidate_pairs_considered,
        "bbox_cleared_pairs": max(0, candidate_pairs_considered - len(overlapping)),
        "characters_found": [o.name for o in char_objs],
        "props_found": [o.name for o in prop_objs],
    }


def audit_bvh_penetration(
    scene: Any,
    pairs: list[tuple[str, str]] | None = None,
    *,
    frame_step: int = 4,
) -> dict[str, Any]:
    """Return exact per-pair max/mean triangle overlap counts across `[frame_start..frame_end]`."""
    if bpy is None or BVHTree is None:
        raise RuntimeError("audit_bvh_penetration must execute inside Blender.")

    f_start = int(scene.frame_start)
    f_end = int(scene.frame_end)
    step = max(1, int(frame_step))
    frames = list(range(f_start, f_end + 1, step))
    if f_end not in frames:
        frames.append(f_end)

    auto_discovered = False
    disc_meta: dict[str, Any] = {}
    warning: str | None = None
    active_pairs = list(pairs or [])
    if not active_pairs:
        auto_discovered = True
        disc_meta = discover_character_prop_pairs(scene, frames)
        active_pairs = disc_meta["pairs"]
        if disc_meta["candidate_pairs_considered"] == 0:
            warning = (
                "No character-vs-prop candidate pairs found for BVH penetration audit "
                f"(characters={len(disc_meta['characters_found'])}, props={len(disc_meta['props_found'])}); "
                "specify explicit pairs to audit."
            )

    results: list[dict[str, Any]] = []
    any_penetration = False
    overall_max_ov = 0
    evaluated_pairs = 0
    for name_a, name_b in active_pairs:
        obj_a = bpy.data.objects.get(name_a)
        obj_b = bpy.data.objects.get(name_b)
        if obj_a is None or obj_b is None or obj_a.type != "MESH" or obj_b.type != "MESH":
            results.append({"pair": [name_a, name_b], "skipped": True, "reason": "missing_or_non_mesh"})
            continue

        muted_mods: list[Any] = []
        for obj in (obj_a, obj_b):
            for mod in getattr(obj, "modifiers", ()):
                if mod.type == "SOLIDIFY" and mod.show_viewport:
                    mod.show_viewport = False
                    muted_mods.append(mod)

        max_ov = 0
        worst_f = f_start
        ov_counts: list[int] = []
        try:
            for f in frames:
                scene.frame_set(f)
                dg = bpy.context.evaluated_depsgraph_get()
                ea, eb = obj_a.evaluated_get(dg), obj_b.evaluated_get(dg)
                ma, mb = ea.to_mesh(), eb.to_mesh()
                ma.calc_loop_triangles()
                mb.calc_loop_triangles()
                va = [ea.matrix_world @ v.co for v in ma.vertices]
                pa = [tuple(lt.vertices) for lt in ma.loop_triangles]
                vb = [eb.matrix_world @ v.co for v in mb.vertices]
                pb = [tuple(lt.vertices) for lt in mb.loop_triangles]
                bvh_a = BVHTree.FromPolygons(va, pa)
                bvh_b = BVHTree.FromPolygons(vb, pb)
                ov = len(bvh_a.overlap(bvh_b))
                ov_counts.append(ov)
                if ov > max_ov:
                    max_ov = ov
                    worst_f = f
                ea.to_mesh_clear()
                eb.to_mesh_clear()
        finally:
            for mod in muted_mods:
                mod.show_viewport = True

        evaluated_pairs += 1
        if max_ov > overall_max_ov:
            overall_max_ov = max_ov
        if max_ov > 0:
            any_penetration = True
        results.append({
            "pair": [name_a, name_b],
            "frames_checked": len(frames),
            "max_overlap_tris": int(max_ov),
            "worst_frame": int(worst_f),
            "mean_overlap_tris": round(sum(ov_counts) / max(1, len(ov_counts)), 2),
            "passed": max_ov == 0,
        })

    if auto_discovered and disc_meta.get("candidate_pairs_considered", 0) == 0:
        passed = False
    elif not auto_discovered and active_pairs and evaluated_pairs == 0:
        passed = False
        warning = "All requested BVH audit pairs were skipped (missing or non-mesh objects)."
    else:
        passed = not any_penetration

    out: dict[str, Any] = {
        "ok": True,
        "passed": passed,
        "auto_discovered": auto_discovered,
        "pairs_checked": len(results),
        "max_overlap_tris": int(overall_max_ov),
        "results": results,
    }
    if auto_discovered:
        out["candidate_pairs_considered"] = int(disc_meta.get("candidate_pairs_considered", 0))
        out["bbox_cleared_pairs"] = int(disc_meta.get("bbox_cleared_pairs", 0))
        out["characters_found"] = list(disc_meta.get("characters_found", []))
        out["props_found"] = list(disc_meta.get("props_found", []))
    if warning:
        out["warning"] = warning
    return out


def _blender_cli_main() -> None:
    if bpy is None:
        raise RuntimeError("audit_bvh_penetration.py CLI must run inside Blender.")
    params = json.loads(os.environ.get("O3D_PARAMS_JSON", "{}") or "{}")
    raw_pairs = params.get("pairs") or []
    pairs = [(str(p[0]), str(p[1])) for p in raw_pairs if isinstance(p, (list, tuple)) and len(p) == 2]
    res = audit_bvh_penetration(bpy.context.scene, pairs, frame_step=int(params.get("frame_step", 4)))
    receipt = os.environ.get("O3D_RECEIPT_JSON", "").strip()
    if receipt:
        Path(receipt).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[O3D BVH Penetration] {res}", flush=True)


if __name__ == "__main__":
    _blender_cli_main()
