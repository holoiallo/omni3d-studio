"""Watertight manifold repair (`manifold3d`), printability audit (`trimesh`), and `.stl`/`.3mf` export."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np


def _quantize_v(v: tuple[float, float, float]) -> tuple[int, int, int]:
    return (int(round(v[0] * 1_000_000)), int(round(v[1] * 1_000_000)), int(round(v[2] * 1_000_000)))


def _load_trimesh(mesh_or_path: Any) -> Any:
    import trimesh

    if isinstance(mesh_or_path, trimesh.Trimesh):
        return mesh_or_path.copy()
    if isinstance(mesh_or_path, trimesh.Scene):
        geoms = [g for g in mesh_or_path.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
        if not geoms:
            raise ValueError("Scene contains no valid triangle meshes")
        return trimesh.util.concatenate(geoms)
    path = Path(mesh_or_path)
    if not path.is_file():
        raise FileNotFoundError(f"Mesh file not found: {path}")
    loaded = trimesh.load(str(path), force="mesh")
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
        if not geoms:
            raise ValueError(f"No triangle meshes found in {path}")
        return trimesh.util.concatenate(geoms)
    return loaded


def _clean_trimesh_basic(mesh: Any) -> Any:
    mesh = mesh.copy()
    mesh.merge_vertices(merge_tex=True, merge_norm=True)
    # Drop degenerate / zero-area triangles (compatible with trimesh 4.x & 5.x)
    mask = mesh.nondegenerate_faces(height=1e-6)
    if mask is not None and not np.all(mask):
        mesh.update_faces(mask)
    unique_mask = mesh.unique_faces()
    if unique_mask is not None and not np.all(unique_mask):
        mesh.update_faces(unique_mask)
    mesh.remove_unreferenced_vertices()
    return mesh


def _safe_construct_manifold(m3: Any, m_mesh: Any) -> tuple[Any | None, bool, str]:
    """Construct `manifold3d.Manifold` compatibly across manifold3d 2.x/3.0 (.status()) and >=3.3 (raises ManifoldError)."""
    try:
        mf = m3.Manifold(m_mesh)
    except Exception as exc:
        return None, False, f"{type(exc).__name__}: {exc}"
    status_fn = getattr(mf, "status", None)
    no_err = getattr(getattr(m3, "Error", None), "NoError", None)
    if callable(status_fn) and no_err is not None:
        st = status_fn()
        ok = (st == no_err) and not mf.is_empty()
        return (mf if ok else None), ok, str(st)
    ok = not mf.is_empty()
    return (mf if ok else None), ok, ("NoError" if ok else "Empty")


def _trimesh_to_manifold(mesh: Any) -> Any:
    import manifold3d as m3
    import trimesh

    cleaned = _clean_trimesh_basic(mesh)
    verts = np.asarray(cleaned.vertices, dtype=np.float32)
    faces = np.asarray(cleaned.faces, dtype=np.uint32)

    m_mesh = m3.Mesh(vert_properties=verts, tri_verts=faces)
    m_mesh.merge()
    mf, mf_ok, _ = _safe_construct_manifold(m3, m_mesh)
    if mf_ok and mf is not None:
        return mf

    # Try fixing winding & holes via trimesh repair
    repaired = cleaned.copy()
    trimesh.repair.fix_normals(repaired)
    trimesh.repair.fix_winding(repaired)
    trimesh.repair.fill_holes(repaired)
    trimesh.repair.fix_inversion(repaired)
    repaired = _clean_trimesh_basic(repaired)

    m_mesh2 = m3.Mesh(
        vert_properties=np.asarray(repaired.vertices, dtype=np.float32),
        tri_verts=np.asarray(repaired.faces, dtype=np.uint32),
    )
    m_mesh2.merge()
    mf2, mf2_ok, mf2_status = _safe_construct_manifold(m3, m_mesh2)
    if mf2_ok and mf2 is not None:
        return mf2

    # Fallback: per-component manifold extraction + boolean union
    parts = repaired.split(only_watertight=False)
    valid_manifolds: list[Any] = []
    for part in parts:
        if len(part.faces) < 4:
            continue
        trimesh.repair.fix_normals(part)
        trimesh.repair.fix_winding(part)
        trimesh.repair.fill_holes(part)
        trimesh.repair.fix_inversion(part)
        part = _clean_trimesh_basic(part)
        pm = m3.Mesh(
            vert_properties=np.asarray(part.vertices, dtype=np.float32),
            tri_verts=np.asarray(part.faces, dtype=np.uint32),
        )
        pm.merge()
        cand, cand_ok, _ = _safe_construct_manifold(m3, pm)
        if cand_ok and cand is not None:
            valid_manifolds.append(cand)
        else:
            # Convex hull fallback for irreparably broken sub-shell
            hull = part.convex_hull
            hm = m3.Mesh(
                vert_properties=np.asarray(hull.vertices, dtype=np.float32),
                tri_verts=np.asarray(hull.faces, dtype=np.uint32),
            )
            hm.merge()
            ch, ch_ok, _ = _safe_construct_manifold(m3, hm)
            if ch_ok and ch is not None:
                valid_manifolds.append(ch)

    if not valid_manifolds:
        raise RuntimeError(f"manifold3d could not construct a valid manifold (status={mf2_status})")

    if len(valid_manifolds) == 1:
        return valid_manifolds[0]
    return m3.Manifold.batch_boolean(valid_manifolds, m3.OpType.Add)


def _manifold_to_trimesh(mf: Any) -> Any:
    import trimesh

    m_out = mf.to_mesh()
    verts = np.asarray(m_out.vert_properties[:, :3], dtype=np.float32)
    faces = np.asarray(m_out.tri_verts, dtype=np.int64)
    mesh = trimesh.Trimesh(vertices=verts.astype(np.float64), faces=faces, process=False)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def _has_quantized_degenerates(mesh: Any) -> bool:
    verts = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    q = np.rint(verts.astype(np.float64) * 1_000_000.0).astype(np.int64)
    q0 = q[faces[:, 0]]
    q1 = q[faces[:, 1]]
    q2 = q[faces[:, 2]]
    eq01 = np.all(q0 == q1, axis=1)
    eq12 = np.all(q1 == q2, axis=1)
    eq20 = np.all(q2 == q0, axis=1)
    return bool(np.any(eq01 | eq12 | eq20))


def repair_to_manifold(
    mesh_or_path: Any,
    *,
    part_paths: list[Path | str] | None = None,
    simplify_tol: float = 0.0,
) -> Any:
    """Repair a mesh or list of component STLs into a guaranteed watertight 2-manifold Trimesh."""
    import manifold3d as m3

    if part_paths:
        manifolds: list[Any] = []
        for p in part_paths:
            sub_mesh = _load_trimesh(p)
            sub_mf = _trimesh_to_manifold(sub_mesh)
            if not sub_mf.is_empty():
                manifolds.append(sub_mf)
        if not manifolds:
            raise RuntimeError("No valid component manifolds found")
        if len(manifolds) == 1:
            mf = manifolds[0]
        else:
            # Boolean Add cleanly resolves any accidental contact/overlap into a strict 2-manifold
            mf = m3.Manifold.batch_boolean(manifolds, m3.OpType.Add)
    else:
        mesh = _load_trimesh(mesh_or_path)
        mf = _trimesh_to_manifold(mesh)

    if simplify_tol > 0.0:
        mf_simp = mf.simplify(float(simplify_tol))
        if mf_simp.status() == m3.Error.NoError and not mf_simp.is_empty():
            mf = mf_simp

    out_mesh = _manifold_to_trimesh(mf)

    # Ensure zero float32 / 1e-6 quantized degenerate triangles (strict binary STL contract)
    if _has_quantized_degenerates(out_mesh):
        for tol in (1e-4, 5e-4, 1e-3, 5e-3):
            mf_clean = mf.simplify(tol)
            if mf_clean.status() == m3.Error.NoError and not mf_clean.is_empty():
                cand = _manifold_to_trimesh(mf_clean)
                if not _has_quantized_degenerates(cand):
                    out_mesh = cand
                    break

    return out_mesh


def _compute_edge_topology(mesh: Any) -> dict[str, int]:
    """Compute exact undirected/directed edge counts under float32 1e-6 quantization."""
    verts = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.int64)

    undirected: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}
    directed: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}
    degenerate_triangles = 0

    q_verts = [_quantize_v((float(v[0]), float(v[1]), float(v[2]))) for v in verts]
    for f in faces:
        q0, q1, q2 = q_verts[int(f[0])], q_verts[int(f[1])], q_verts[int(f[2])]
        if q0 == q1 or q1 == q2 or q2 == q0:
            degenerate_triangles += 1
            continue
        for a, b in ((q0, q1), (q1, q2), (q2, q0)):
            u_edge = (a, b) if a < b else (b, a)
            undirected[u_edge] = undirected.get(u_edge, 0) + 1
            directed[(a, b)] = directed.get((a, b), 0) + 1

    boundary_edges = sum(1 for c in undirected.values() if c == 1)
    non_manifold_edges = sum(1 for c in undirected.values() if c > 2)
    winding_mismatches = sum(1 for (a, b), c in directed.items() if directed.get((b, a), 0) != c)

    return {
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold_edges,
        "winding_mismatches": winding_mismatches,
        "degenerate_triangles": degenerate_triangles,
    }


def _estimate_wall_thickness(
    mesh: Any,
    *,
    manifold: Any | None = None,
    min_wall_mm: float = 0.8,
    sample_count: int = 256,
) -> dict[str, Any]:
    """Estimate local wall thickness by casting inward rays from sampled surface faces."""
    n_faces = len(mesh.faces)
    if n_faces == 0:
        return {
            "samples": 0,
            "min_wall_thickness_mm": 0.0,
            "p05_wall_thickness_mm": 0.0,
            "median_wall_thickness_mm": 0.0,
            "thin_wall_ratio": 1.0,
            "passes_min_wall": False,
        }

    rng = np.random.default_rng(42)
    count = min(sample_count, n_faces)
    areas = np.asarray(mesh.area_faces, dtype=np.float64)
    total_area = float(areas.sum())
    if total_area > 0.0:
        probs = areas / total_area
        face_idx = rng.choice(n_faces, size=count, replace=False, p=probs)
    else:
        face_idx = rng.choice(n_faces, size=count, replace=False)

    centers = np.asarray(mesh.triangles_center[face_idx], dtype=np.float64)
    normals = np.asarray(mesh.face_normals[face_idx], dtype=np.float64)

    diag_len = max(1.0, float(np.linalg.norm(mesh.extents)))
    eps = max(1e-3, diag_len * 1e-4)
    origins = centers - normals * eps
    directions = -normals

    thicknesses: list[float] = []
    if manifold is not None and hasattr(manifold, "ray_cast"):
        try:
            ray_len = diag_len * 1.5
            endpoints = origins + directions * ray_len
            for idx in range(len(origins)):
                hits = manifold.ray_cast(origins[idx].tolist(), endpoints[idx].tolist())
                for hit in hits:
                    hit_pos = np.asarray(hit.position, dtype=np.float64)
                    dist = float(np.linalg.norm(hit_pos - centers[idx]))
                    if dist > eps * 2.5:
                        thicknesses.append(dist)
                        break
        except Exception:
            thicknesses = []

    if not thicknesses:
        try:
            locs, index_ray, _ = mesh.ray.intersects_location(
                ray_origins=origins,
                ray_directions=directions,
                multiple_hits=False,
            )
            if len(locs) > 0:
                dists = np.linalg.norm(locs - centers[index_ray], axis=1)
                valid = dists[dists > eps * 2.0]
                thicknesses = [float(d) for d in valid]
        except Exception:
            pass

    if not thicknesses:
        min_extent = float(np.min(mesh.extents))
        return {
            "samples": 0,
            "min_wall_thickness_mm": round(min_extent, 4),
            "p05_wall_thickness_mm": round(min_extent, 4),
            "median_wall_thickness_mm": round(min_extent, 4),
            "thin_wall_ratio": 0.0 if min_extent >= min_wall_mm else 1.0,
            "passes_min_wall": bool(min_extent >= min_wall_mm),
        }

    arr = np.asarray(thicknesses, dtype=np.float64)
    min_w = float(np.min(arr))
    p05_w = float(np.percentile(arr, 5))
    med_w = float(np.median(arr))
    thin_ratio = float(np.mean(arr < min_wall_mm))

    return {
        "samples": int(len(arr)),
        "min_wall_thickness_mm": round(min_w, 4),
        "p05_wall_thickness_mm": round(p05_w, 4),
        "median_wall_thickness_mm": round(med_w, 4),
        "thin_wall_ratio": round(thin_ratio, 4),
        "passes_min_wall": bool(p05_w >= min_wall_mm),
    }


def audit_mesh(
    mesh_or_path: Any,
    *,
    overhang_angle_deg: float = 45.0,
    min_wall_mm: float = 0.8,
    build_plate_axis: int = 2,
) -> dict[str, Any]:
    """Run watertight, manifold, winding, volume, >45deg overhang, and wall thickness audit."""
    import manifold3d as m3

    mesh = _load_trimesh(mesh_or_path)
    topo = _compute_edge_topology(mesh)

    # Check manifold3d validation on quantized float32 mesh
    m_mesh = m3.Mesh(
        vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
        tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
    )
    m_mesh.merge()
    mf, mf_ok, mf_status = _safe_construct_manifold(m3, m_mesh)
    genus = int(mf.genus()) if (mf_ok and mf is not None) else -1

    # Overhang analysis (> overhang_angle_deg from vertical, excluding flat build-plate bottom)
    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    areas = np.asarray(mesh.area_faces, dtype=np.float64)
    centers = np.asarray(mesh.triangles_center, dtype=np.float64)
    z_min = float(mesh.bounds[0][build_plate_axis])
    # Angle from vertical downward: face is overhanging if normal_z < -cos(overhang_angle)
    # Wait: vertical wall has normal_z == 0 (0 deg overhang); horizontal downward ceiling has normal_z == -1 (90 deg overhang).
    # Overhang angle from vertical is arcsin(-normal_z), so > 45 deg means normal_z < -sin(45 deg) = -cos(45 deg).
    overhang_thresh = -math.sin(math.radians(overhang_angle_deg))
    not_on_bed = centers[:, build_plate_axis] > (z_min + 0.15)
    overhang_mask = (normals[:, build_plate_axis] < overhang_thresh) & not_on_bed

    overhang_face_count = int(np.sum(overhang_mask))
    total_faces = max(1, len(mesh.faces))
    total_area = float(np.sum(areas))
    overhang_area = float(np.sum(areas[overhang_mask])) if overhang_face_count > 0 else 0.0

    wall_metrics = _estimate_wall_thickness(mesh, manifold=mf if mf_ok else None, min_wall_mm=min_wall_mm)

    volume_mm3 = float(mesh.volume)
    is_watertight = bool(
        mesh.is_watertight
        and topo["boundary_edges"] == 0
        and topo["non_manifold_edges"] == 0
        and topo["degenerate_triangles"] == 0
    )
    is_winding = bool(mesh.is_winding_consistent and topo["winding_mismatches"] == 0)
    printable_ok = bool(is_watertight and is_winding and mf_ok and volume_mm3 > 0.0)

    bounds = [[round(float(x), 4) for x in row] for row in mesh.bounds]
    extents = [round(float(x), 4) for x in mesh.extents]

    return {
        "ok": printable_ok,
        "printable_ok": printable_ok,
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "components": int(len(mesh.split(only_watertight=False))),
        "boundary_edges": topo["boundary_edges"],
        "non_manifold_edges": topo["non_manifold_edges"],
        "winding_mismatches": topo["winding_mismatches"],
        "degenerate_triangles": topo["degenerate_triangles"],
        "is_watertight": is_watertight,
        "is_winding_consistent": is_winding,
        "manifold3d_ok": mf_ok,
        "manifold3d_status": mf_status,
        "genus": genus,
        "volume_mm3": round(volume_mm3, 4),
        "surface_area_mm2": round(total_area, 4),
        "bounds_mm": bounds,
        "extents_mm": extents,
        "overhang": {
            "angle_threshold_deg": float(overhang_angle_deg),
            "overhang_face_count": overhang_face_count,
            "overhang_face_ratio": round(overhang_face_count / total_faces, 5),
            "overhang_area_mm2": round(overhang_area, 4),
            "overhang_area_ratio": round(overhang_area / max(1e-9, total_area), 5),
            "needs_supports": bool((overhang_area / max(1e-9, total_area)) > 0.05),
        },
        "wall_thickness": wall_metrics,
    }


def export_verified_stl(mesh: Any, stl_path: Path | str) -> dict[str, Any]:
    """Write binary STL from a repaired manifold mesh and audit it on disk."""
    out_path = Path(stl_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(str(out_path), file_type="stl")

    report = audit_mesh(out_path)
    report["stl_path"] = str(out_path)
    report["bytes"] = int(out_path.stat().st_size)
    if not report["printable_ok"]:
        raise RuntimeError(
            f"Exported STL failed manifold verification: "
            f"watertight={report['is_watertight']}, winding={report['is_winding_consistent']}, "
            f"non_manifold={report['non_manifold_edges']}, boundary={report['boundary_edges']}, "
            f"degenerate={report['degenerate_triangles']}, manifold3d={report['manifold3d_status']}"
        )
    return report


def export_3mf(
    mesh: Any,
    threemf_path: Path | str,
    *,
    part_name: str = "o3d_part",
) -> dict[str, Any]:
    """Export mesh to a valid 3MF package using `lib3mf` (with trimesh fallback)."""
    out_path = Path(threemf_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    backend = "lib3mf"
    try:
        import lib3mf

        wrapper = lib3mf.get_wrapper()
        model = wrapper.CreateModel()
        mesh_obj = model.AddMeshObject()
        mesh_obj.SetName(part_name)

        verts = np.asarray(mesh.vertices, dtype=np.float32)
        faces = np.asarray(mesh.faces, dtype=np.uint32)

        for v in verts:
            pos = lib3mf.Position()
            pos.Coordinates[0] = float(v[0])
            pos.Coordinates[1] = float(v[1])
            pos.Coordinates[2] = float(v[2])
            mesh_obj.AddVertex(pos)

        for f in faces:
            tri = lib3mf.Triangle()
            tri.Indices[0] = int(f[0])
            tri.Indices[1] = int(f[1])
            tri.Indices[2] = int(f[2])
            mesh_obj.AddTriangle(tri)

        model.AddBuildItem(mesh_obj, wrapper.GetIdentityTransform())
        writer = model.QueryWriter("3mf")
        writer.WriteToFile(str(out_path))
    except Exception:
        backend = "trimesh"
        mesh.export(str(out_path), file_type="3mf")

    if not out_path.is_file() or out_path.stat().st_size <= 0:
        raise RuntimeError(f"Failed to export 3MF file: {out_path}")

    return {
        "threemf_path": str(out_path),
        "bytes": int(out_path.stat().st_size),
        "backend": backend,
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
    }
