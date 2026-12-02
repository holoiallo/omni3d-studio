"""SimReady physics asset exporter: CoACD convex decomposition, inertia tensors, OpenUSD (`pxr`), and URDF."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

import numpy as np


@dataclass(frozen=True, slots=True)
class MaterialSpec:
    name: str
    density_kg_m3: float
    static_friction: float
    dynamic_friction: float
    restitution: float
    color_rgba: tuple[float, float, float, float]


MATERIALS: dict[str, MaterialSpec] = {
    "steel": MaterialSpec("steel", 7850.0, 0.60, 0.45, 0.20, (0.62, 0.65, 0.70, 1.0)),
    "aluminum": MaterialSpec("aluminum", 2700.0, 0.55, 0.40, 0.25, (0.77, 0.79, 0.82, 1.0)),
    "titanium": MaterialSpec("titanium", 4506.0, 0.50, 0.38, 0.22, (0.58, 0.56, 0.54, 1.0)),
    "pla": MaterialSpec("pla", 1240.0, 0.45, 0.35, 0.30, (0.90, 0.42, 0.18, 1.0)),
    "abs": MaterialSpec("abs", 1040.0, 0.48, 0.38, 0.28, (0.24, 0.27, 0.32, 1.0)),
    "brass": MaterialSpec("brass", 8500.0, 0.50, 0.36, 0.22, (0.82, 0.66, 0.28, 1.0)),
}


def get_material_spec(material: str) -> MaterialSpec:
    key = material.strip().lower()
    if key not in MATERIALS:
        raise ValueError(f"Unknown material {material!r}. Expected one of: {', '.join(MATERIALS)}")
    return MATERIALS[key]


def _rot_matrix_to_quat_wxyz(rot: np.ndarray) -> tuple[float, float, float, float]:
    """Convert a proper 3x3 rotation matrix (det=+1) into a normalized (w, x, y, z) quaternion."""
    r = np.asarray(rot, dtype=np.float64)
    if np.linalg.det(r) < 0.0:
        r = r.copy()
        r[:, 2] *= -1.0
    trace = float(r[0, 0] + r[1, 1] + r[2, 2])
    if trace > 0.0:
        s = 2.0 * math.sqrt(trace + 1.0)
        w = 0.25 * s
        x = (r[2, 1] - r[1, 2]) / s
        y = (r[0, 2] - r[2, 0]) / s
        z = (r[1, 0] - r[0, 1]) / s
    elif r[0, 0] > r[1, 1] and r[0, 0] > r[2, 2]:
        s = 2.0 * math.sqrt(1.0 + r[0, 0] - r[1, 1] - r[2, 2])
        w = (r[2, 1] - r[1, 2]) / s
        x = 0.25 * s
        y = (r[0, 1] + r[1, 0]) / s
        z = (r[0, 2] + r[2, 0]) / s
    elif r[1, 1] > r[2, 2]:
        s = 2.0 * math.sqrt(1.0 + r[1, 1] - r[0, 0] - r[2, 2])
        w = (r[0, 2] - r[2, 0]) / s
        x = (r[0, 1] + r[1, 0]) / s
        y = 0.25 * s
        z = (r[1, 2] + r[2, 1]) / s
    else:
        s = 2.0 * math.sqrt(1.0 + r[2, 2] - r[0, 0] - r[1, 1])
        w = (r[1, 0] - r[0, 1]) / s
        x = (r[0, 2] + r[2, 0]) / s
        y = (r[1, 2] + r[2, 1]) / s
        z = 0.25 * s
    norm = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    return (w / norm, x / norm, y / norm, z / norm)


def compute_mass_properties(
    mesh_m: Any,
    material: str = "steel",
) -> dict[str, Any]:
    """Compute SI mass (kg), center of mass (m), 3x3 inertia tensor (kg*m^2), and principal axes."""
    mat = get_material_spec(material)
    m = mesh_m.copy()
    if m.volume < 0.0:
        m.invert()
    m.density = mat.density_kg_m3

    vol_m3 = abs(float(m.volume))
    mass_kg = max(1e-9, vol_m3 * mat.density_kg_m3)
    com = np.asarray(m.center_mass, dtype=np.float64)
    if not np.all(np.isfinite(com)):
        com = np.asarray(m.centroid, dtype=np.float64)

    inertia = np.asarray(m.moment_inertia, dtype=np.float64)
    if inertia.shape != (3, 3) or not np.all(np.isfinite(inertia)):
        ext = np.maximum(np.asarray(m.extents, dtype=np.float64), 1e-4)
        ixx = mass_kg * (ext[1] ** 2 + ext[2] ** 2) / 12.0
        iyy = mass_kg * (ext[0] ** 2 + ext[2] ** 2) / 12.0
        izz = mass_kg * (ext[0] ** 2 + ext[1] ** 2) / 12.0
        inertia = np.diag([ixx, iyy, izz])
    else:
        inertia = 0.5 * (inertia + inertia.T)

    # Diagonalize to principal inertia axes and enforce positive-definiteness for physics solvers
    eigvals, eigvecs = np.linalg.eigh(inertia)
    min_eig = max(1e-12, float(np.max(eigvals)) * 1e-6)
    eigvals = np.maximum(eigvals, min_eig)
    # Reconstruct cleaned symmetric positive-definite tensor in link frame
    inertia_clean = eigvecs @ np.diag(eigvals) @ eigvecs.T
    inertia_clean = 0.5 * (inertia_clean + inertia_clean.T)
    quat_wxyz = _rot_matrix_to_quat_wxyz(eigvecs)

    return {
        "material": mat.name,
        "density_kg_m3": mat.density_kg_m3,
        "volume_m3": float(vol_m3),
        "mass_kg": float(mass_kg),
        "center_of_mass_m": [float(com[0]), float(com[1]), float(com[2])],
        "inertia_tensor_kg_m2": [
            [float(inertia_clean[r, c]) for c in range(3)]
            for r in range(3)
        ],
        "inertia_urdf": {
            "ixx": float(inertia_clean[0, 0]),
            "ixy": float(inertia_clean[0, 1]),
            "ixz": float(inertia_clean[0, 2]),
            "iyy": float(inertia_clean[1, 1]),
            "iyz": float(inertia_clean[1, 2]),
            "izz": float(inertia_clean[2, 2]),
        },
        "diagonal_inertia_kg_m2": [float(eigvals[0]), float(eigvals[1]), float(eigvals[2])],
        "principal_axes_quat_wxyz": [float(q) for q in quat_wxyz],
    }


def decompose_convex_coacd(
    mesh_m: Any,
    *,
    threshold: float = 0.08,
    max_convex_hull: int = 12,
    resolution: int = 500,
    preprocess_resolution: int = 30,
    mcts_nodes: int = 12,
    mcts_iterations: int = 40,
    mcts_max_depth: int = 2,
    fast_convex_bypass: bool = False,
) -> list[Any]:
    """Run real `coacd` approximate convex decomposition, returning convex `trimesh.Trimesh` hulls."""
    import coacd
    import trimesh

    coacd.set_log_level("error")

    if fast_convex_bypass:
        hull = mesh_m.convex_hull
        if len(hull.faces) >= 4 and abs(float(hull.volume)) > 0.0:
            if abs(float(mesh_m.volume)) / max(1e-15, abs(float(hull.volume))) >= 0.90:
                return [hull]

    verts = np.asarray(mesh_m.vertices, dtype=np.float64)
    faces = np.asarray(mesh_m.faces, dtype=np.int32)
    c_mesh = coacd.Mesh(verts, faces)
    prep_mode = "off" if bool(getattr(mesh_m, "is_watertight", False)) else "auto"
    raw_parts = coacd.run_coacd(
        c_mesh,
        threshold=float(threshold),
        max_convex_hull=int(max_convex_hull),
        preprocess_mode=prep_mode,
        resolution=int(resolution),
        preprocess_resolution=int(preprocess_resolution),
        mcts_nodes=int(mcts_nodes),
        mcts_iterations=int(mcts_iterations),
        mcts_max_depth=int(mcts_max_depth),
        merge=True,
        seed=42,
    )

    hulls: list[Any] = []
    for v_arr, f_arr in raw_parts:
        v_np = np.asarray(v_arr, dtype=np.float64)
        f_np = np.asarray(f_arr, dtype=np.int64)
        if len(v_np) < 4 or len(f_np) < 4:
            continue
        tm = trimesh.Trimesh(vertices=v_np, faces=f_np, process=True)
        if tm.volume < 0.0:
            tm.invert()
        if abs(float(tm.volume)) > 0.0:
            hulls.append(tm)

    if not hulls:
        hull = mesh_m.convex_hull
        if hull.volume < 0.0:
            hull.invert()
        hulls.append(hull)

    return hulls


def _sanitize_usd_name(name: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in name)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    return cleaned


def _define_usd_mesh(
    stage: Any,
    prim_path: str,
    mesh_m: Any,
    *,
    purpose: str = "render",
    color_rgb: tuple[float, float, float] | None = None,
) -> Any:
    from pxr import Gf, UsdGeom, Vt

    usd_mesh = UsdGeom.Mesh.Define(stage, prim_path)
    verts = np.asarray(mesh_m.vertices, dtype=np.float32)
    faces = np.asarray(mesh_m.faces, dtype=np.int32)

    pts = Vt.Vec3fArray([Gf.Vec3f(float(v[0]), float(v[1]), float(v[2])) for v in verts])
    counts = Vt.IntArray([3] * len(faces))
    indices = Vt.IntArray(faces.reshape(-1).tolist())

    usd_mesh.CreatePointsAttr(pts)
    usd_mesh.CreateFaceVertexCountsAttr(counts)
    usd_mesh.CreateFaceVertexIndicesAttr(indices)
    usd_mesh.CreateSubdivisionSchemeAttr("none")
    usd_mesh.CreatePurposeAttr(purpose)

    bmin = verts.min(axis=0)
    bmax = verts.max(axis=0)
    usd_mesh.CreateExtentAttr(
        Vt.Vec3fArray(
            [
                Gf.Vec3f(float(bmin[0]), float(bmin[1]), float(bmin[2])),
                Gf.Vec3f(float(bmax[0]), float(bmax[1]), float(bmax[2])),
            ]
        )
    )

    if hasattr(mesh_m, "vertex_normals") and len(mesh_m.vertex_normals) == len(verts):
        vnorms = np.asarray(mesh_m.vertex_normals, dtype=np.float32)
        usd_mesh.CreateNormalsAttr(
            Vt.Vec3fArray([Gf.Vec3f(float(n[0]), float(n[1]), float(n[2])) for n in vnorms])
        )
        usd_mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)

    if color_rgb is not None:
        usd_mesh.CreateDisplayColorAttr(
            Vt.Vec3fArray([Gf.Vec3f(float(color_rgb[0]), float(color_rgb[1]), float(color_rgb[2]))])
        )

    return usd_mesh


def _axis_token_from_vec(axis: tuple[float, float, float]) -> str:
    ax = np.abs(np.asarray(axis, dtype=np.float64))
    idx = int(np.argmax(ax))
    return ("X", "Y", "Z")[idx]


def export_simready_usd(
    asset_name: str,
    links: list[dict[str, Any]],
    out_dir: Path | str,
    *,
    material: str = "steel",
    export_usdc: bool = True,
) -> dict[str, Any]:
    """Write genuine OpenUSD `.usda` (and optional `.usdc`) with `UsdPhysics` schemas."""
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    safe_root = _sanitize_usd_name(asset_name)
    usda_path = out / f"{asset_name}.usda"
    usdc_path = out / f"{asset_name}.usdc"

    mat = get_material_spec(material)
    stage = Usd.Stage.CreateNew(str(usda_path))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)

    world = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(world.GetPrim())

    # Physics scene
    scene = UsdPhysics.Scene.Define(stage, "/World/PhysicsScene")
    scene.CreateGravityDirectionAttr(Gf.Vec3f(0.0, 0.0, -1.0))
    scene.CreateGravityMagnitudeAttr(9.81)

    # Physics material
    UsdGeom.Scope.Define(stage, "/World/PhysicsMaterials")
    phys_mat_path = f"/World/PhysicsMaterials/{_sanitize_usd_name(mat.name)}"
    phys_mat = UsdShade.Material.Define(stage, phys_mat_path)
    phys_mat_api = UsdPhysics.MaterialAPI.Apply(phys_mat.GetPrim())
    phys_mat_api.CreateStaticFrictionAttr(float(mat.static_friction))
    phys_mat_api.CreateDynamicFrictionAttr(float(mat.dynamic_friction))
    phys_mat_api.CreateRestitutionAttr(float(mat.restitution))
    phys_mat_api.CreateDensityAttr(float(mat.density_kg_m3))

    asset_root_path = f"/World/{safe_root}"
    asset_xform = UsdGeom.Xform.Define(stage, asset_root_path)
    if len(links) > 1:
        UsdPhysics.ArticulationRootAPI.Apply(asset_xform.GetPrim())

    link_prim_paths: dict[str, str] = {}
    link_origins_m: dict[str, tuple[float, float, float]] = {}

    for link in links:
        lname = link["name"]
        safe_link = _sanitize_usd_name(lname)
        link_path = f"{asset_root_path}/{safe_link}"
        link_prim_paths[lname] = link_path
        origin_m = tuple(float(x) for x in link.get("world_origin_m", (0.0, 0.0, 0.0)))
        link_origins_m[lname] = origin_m

        xform = UsdGeom.Xform.Define(stage, link_path)
        if any(abs(v) > 1e-9 for v in origin_m):
            xform.AddTranslateOp().Set(Gf.Vec3d(*origin_m))

        prim = xform.GetPrim()
        rb = UsdPhysics.RigidBodyAPI.Apply(prim)
        rb.CreateRigidBodyEnabledAttr(True)
        if link.get("parent") is None and len(links) > 1:
            rb.CreateKinematicEnabledAttr(False)

        mp = link["mass_props"]
        mass_api = UsdPhysics.MassAPI.Apply(prim)
        mass_api.CreateMassAttr(float(mp["mass_kg"]))
        com = mp["center_of_mass_m"]
        mass_api.CreateCenterOfMassAttr(Gf.Vec3f(float(com[0]), float(com[1]), float(com[2])))
        diag = mp["diagonal_inertia_kg_m2"]
        mass_api.CreateDiagonalInertiaAttr(Gf.Vec3f(float(diag[0]), float(diag[1]), float(diag[2])))
        qw, qx, qy, qz = mp["principal_axes_quat_wxyz"]
        mass_api.CreatePrincipalAxesAttr(Gf.Quatf(float(qw), Gf.Vec3f(float(qx), float(qy), float(qz))))

        # Visual mesh
        col_rgba = link.get("color_rgba", mat.color_rgba)
        _define_usd_mesh(
            stage,
            f"{link_path}/Visual",
            link["visual_mesh_local_m"],
            purpose="render",
            color_rgb=(col_rgba[0], col_rgba[1], col_rgba[2]),
        )

        # Collision convex hulls (CoACD)
        UsdGeom.Scope.Define(stage, f"{link_path}/Collisions")
        for h_idx, hull_mesh in enumerate(link["collision_hulls_local_m"]):
            c_path = f"{link_path}/Collisions/hull_{h_idx:03d}"
            c_mesh = _define_usd_mesh(stage, c_path, hull_mesh, purpose="guide")
            c_prim = c_mesh.GetPrim()
            UsdPhysics.CollisionAPI.Apply(c_prim)
            mc_api = UsdPhysics.MeshCollisionAPI.Apply(c_prim)
            mc_api.CreateApproximationAttr().Set("convexHull")
            # Bind physics material
            bind_api = UsdShade.MaterialBindingAPI.Apply(c_prim)
            bind_api.Bind(phys_mat, UsdShade.Tokens.weakerThanDescendants, "physics")

    # Joints
    joints_created = 0
    if len(links) > 1:
        UsdGeom.Scope.Define(stage, f"{asset_root_path}/Joints")
        for link in links:
            parent_name = link.get("parent")
            if not parent_name or parent_name not in link_prim_paths:
                continue
            lname = link["name"]
            jtype = str(link.get("joint_type", "fixed")).lower()
            j_path = f"{asset_root_path}/Joints/joint_{_sanitize_usd_name(parent_name)}_to_{_sanitize_usd_name(lname)}"

            p_orig = link_origins_m[parent_name]
            c_orig = link_origins_m[lname]
            rel_pos = (c_orig[0] - p_orig[0], c_orig[1] - p_orig[1], c_orig[2] - p_orig[2])

            if jtype in ("revolute", "continuous"):
                joint = UsdPhysics.RevoluteJoint.Define(stage, j_path)
                axis_tok = _axis_token_from_vec(link.get("joint_axis", (0.0, 0.0, 1.0)))
                joint.CreateAxisAttr(axis_tok)
                limits = link.get("joint_limits")
                if limits is not None and len(limits) == 2:
                    joint.CreateLowerLimitAttr(float(math.degrees(limits[0])))
                    joint.CreateUpperLimitAttr(float(math.degrees(limits[1])))
                drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
                drive.CreateTypeAttr("force")
                drive.CreateDampingAttr(float(link.get("joint_damping", 0.05)))
                drive.CreateStiffnessAttr(0.0)
            else:
                joint = UsdPhysics.FixedJoint.Define(stage, j_path)

            joint.CreateBody0Rel().SetTargets([Sdf.Path(link_prim_paths[parent_name])])
            joint.CreateBody1Rel().SetTargets([Sdf.Path(link_prim_paths[lname])])
            joint.CreateLocalPos0Attr(Gf.Vec3f(*[float(v) for v in rel_pos]))
            joint.CreateLocalPos1Attr(Gf.Vec3f(0.0, 0.0, 0.0))
            joint.CreateLocalRot0Attr(Gf.Quatf(1.0, Gf.Vec3f(0.0, 0.0, 0.0)))
            joint.CreateLocalRot1Attr(Gf.Quatf(1.0, Gf.Vec3f(0.0, 0.0, 0.0)))
            joints_created += 1

    stage.GetRootLayer().Save()

    # Export binary crate .usdc as well if requested
    usdc_out: str | None = None
    if export_usdc:
        stage.Export(str(usdc_path))
        usdc_out = str(usdc_path)

    # Verify stage opens cleanly with pxr.Usd.Stage.Open
    verify_stage = Usd.Stage.Open(str(usda_path))
    if verify_stage is None or verify_stage.GetRootLayer() is None:
        raise RuntimeError(f"OpenUSD verification failed for {usda_path}")
    prim_count = sum(1 for _ in verify_stage.Traverse())

    if usdc_out:
        verify_usdc = Usd.Stage.Open(usdc_out)
        if verify_usdc is None or verify_usdc.GetRootLayer() is None:
            raise RuntimeError(f"OpenUSD binary verification failed for {usdc_out}")

    return {
        "usda_path": str(usda_path),
        "usdc_path": usdc_out,
        "usda_bytes": int(usda_path.stat().st_size),
        "usdc_bytes": int(usdc_path.stat().st_size) if usdc_out and usdc_path.is_file() else 0,
        "prim_count": prim_count,
        "joints_count": joints_created,
        "usd_verified": True,
    }


def export_simready_urdf(
    asset_name: str,
    links: list[dict[str, Any]],
    out_dir: Path | str,
    *,
    material: str = "steel",
) -> dict[str, Any]:
    """Write valid URDF XML with SI mass/inertia, visual STLs, CoACD collision hulls, and joints."""
    out = Path(out_dir).resolve()
    meshes_dir = out / "meshes"
    coll_dir = meshes_dir / "collision"
    meshes_dir.mkdir(parents=True, exist_ok=True)
    coll_dir.mkdir(parents=True, exist_ok=True)

    mat = get_material_spec(material)
    robot = ET.Element("robot", {"name": _sanitize_usd_name(asset_name)})

    link_origins_m: dict[str, tuple[float, float, float]] = {}
    collision_files_total = 0

    for link in links:
        lname = _sanitize_usd_name(link["name"])
        orig_name = link["name"]
        origin_m = tuple(float(x) for x in link.get("world_origin_m", (0.0, 0.0, 0.0)))
        link_origins_m[orig_name] = origin_m

        vis_rel = f"meshes/{lname}_visual.stl"
        vis_abs = out / vis_rel
        link["visual_mesh_local_m"].export(str(vis_abs), file_type="stl")

        link_el = ET.SubElement(robot, "link", {"name": lname})

        # Inertial block
        mp = link["mass_props"]
        com = mp["center_of_mass_m"]
        iner = mp["inertia_urdf"]
        inertial_el = ET.SubElement(link_el, "inertial")
        ET.SubElement(
            inertial_el,
            "origin",
            {"xyz": f"{com[0]:.8f} {com[1]:.8f} {com[2]:.8f}", "rpy": "0 0 0"},
        )
        ET.SubElement(inertial_el, "mass", {"value": f"{mp['mass_kg']:.8f}"})
        ET.SubElement(
            inertial_el,
            "inertia",
            {
                "ixx": f"{iner['ixx']:.10e}",
                "ixy": f"{iner['ixy']:.10e}",
                "ixz": f"{iner['ixz']:.10e}",
                "iyy": f"{iner['iyy']:.10e}",
                "iyz": f"{iner['iyz']:.10e}",
                "izz": f"{iner['izz']:.10e}",
            },
        )

        # Visual block
        visual_el = ET.SubElement(link_el, "visual", {"name": f"{lname}_visual"})
        ET.SubElement(visual_el, "origin", {"xyz": "0 0 0", "rpy": "0 0 0"})
        v_geom = ET.SubElement(visual_el, "geometry")
        ET.SubElement(v_geom, "mesh", {"filename": vis_rel, "scale": "1 1 1"})
        rgba = link.get("color_rgba", mat.color_rgba)
        v_mat = ET.SubElement(visual_el, "material", {"name": f"{lname}_mat"})
        ET.SubElement(
            v_mat,
            "color",
            {"rgba": f"{rgba[0]:.3f} {rgba[1]:.3f} {rgba[2]:.3f} {rgba[3]:.3f}"},
        )

        # Collision blocks (each CoACD convex hull)
        for h_idx, hull_mesh in enumerate(link["collision_hulls_local_m"]):
            c_rel = f"meshes/collision/{lname}_hull_{h_idx:03d}.stl"
            c_abs = out / c_rel
            hull_mesh.export(str(c_abs), file_type="stl")
            collision_files_total += 1

            coll_el = ET.SubElement(link_el, "collision", {"name": f"{lname}_hull_{h_idx:03d}"})
            ET.SubElement(coll_el, "origin", {"xyz": "0 0 0", "rpy": "0 0 0"})
            c_geom = ET.SubElement(coll_el, "geometry")
            ET.SubElement(c_geom, "mesh", {"filename": c_rel, "scale": "1 1 1"})

    # Joints
    joints_count = 0
    for link in links:
        parent_orig = link.get("parent")
        if not parent_orig or parent_orig not in link_origins_m:
            continue
        lname = _sanitize_usd_name(link["name"])
        pname = _sanitize_usd_name(parent_orig)
        jtype = str(link.get("joint_type", "fixed")).lower()
        if jtype not in ("fixed", "revolute", "continuous", "prismatic"):
            jtype = "fixed"

        p_o = link_origins_m[parent_orig]
        c_o = link_origins_m[link["name"]]
        rel = (c_o[0] - p_o[0], c_o[1] - p_o[1], c_o[2] - p_o[2])

        joint_el = ET.SubElement(robot, "joint", {"name": f"joint_{pname}_to_{lname}", "type": jtype})
        ET.SubElement(joint_el, "parent", {"link": pname})
        ET.SubElement(joint_el, "child", {"link": lname})
        ET.SubElement(
            joint_el,
            "origin",
            {"xyz": f"{rel[0]:.8f} {rel[1]:.8f} {rel[2]:.8f}", "rpy": "0 0 0"},
        )
        if jtype in ("revolute", "continuous", "prismatic"):
            ax = link.get("joint_axis", (0.0, 0.0, 1.0))
            ET.SubElement(joint_el, "axis", {"xyz": f"{ax[0]:.6f} {ax[1]:.6f} {ax[2]:.6f}"})
            lim_attrs = {"effort": "50.0", "velocity": "20.0"}
            limits = link.get("joint_limits")
            if jtype == "revolute":
                lo, hi = limits if (limits and len(limits) == 2) else (-math.pi, math.pi)
                lim_attrs["lower"] = f"{float(lo):.6f}"
                lim_attrs["upper"] = f"{float(hi):.6f}"
            ET.SubElement(joint_el, "limit", lim_attrs)
            ET.SubElement(
                joint_el,
                "dynamics",
                {
                    "damping": f"{float(link.get('joint_damping', 0.05)):.6f}",
                    "friction": f"{float(link.get('joint_friction', 0.02)):.6f}",
                },
            )
        joints_count += 1

    ET.indent(robot, space="  ")
    urdf_path = out / f"{asset_name}.urdf"
    tree = ET.ElementTree(robot)
    tree.write(str(urdf_path), encoding="utf-8", xml_declaration=True)

    # Validate XML parseability
    parsed = ET.parse(str(urdf_path))
    if parsed.getroot().tag != "robot":
        raise RuntimeError(f"Generated URDF root tag is invalid in {urdf_path}")

    return {
        "urdf_path": str(urdf_path),
        "bytes": int(urdf_path.stat().st_size),
        "link_count": len(links),
        "joint_count": joints_count,
        "collision_hull_meshes": collision_files_total,
        "urdf_verified": True,
    }


def export_simready_bundle(
    mesh_or_parts: Any,
    out_dir: Path | str,
    *,
    asset_name: str = "cad_asset",
    material: str = "steel",
    unit_scale: float = 0.001,
    coacd_threshold: float = 0.05,
    max_convex_hull: int = 16,
    export_usd: bool = True,
    export_urdf: bool = True,
) -> dict[str, Any]:
    """Build a complete SimReady physics bundle (CoACD + mass/inertia + OpenUSD + URDF).

    `mesh_or_parts` can be:
    - a single mesh path / `trimesh.Trimesh`, OR
    - a list of part dicts: `{"name", "mesh" or "stl_path", "parent", "joint_type",
      "joint_origin_mm", "joint_axis", "joint_limits", "joint_damping", "joint_friction",
      "color_rgba", "role"}`.
    """
    from o3d.cad.mesh_hygiene import _load_trimesh

    mat = get_material_spec(material)
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    raw_items: list[dict[str, Any]]
    if isinstance(mesh_or_parts, list):
        raw_items = mesh_or_parts
    else:
        raw_items = [
            {
                "name": asset_name,
                "mesh": _load_trimesh(mesh_or_parts),
                "parent": None,
                "joint_type": "fixed",
                "joint_origin_mm": (0.0, 0.0, 0.0),
                "joint_axis": (0.0, 0.0, 1.0),
                "color_rgba": mat.color_rgba,
                "role": "primary",
            }
        ]

    links: list[dict[str, Any]] = []
    total_mass_kg = 0.0
    total_hulls = 0
    link_summaries: list[dict[str, Any]] = []

    for item in raw_items:
        src = item.get("mesh") if item.get("mesh") is not None else item.get("stl_path")
        mesh_cad = _load_trimesh(src)
        mesh_world_m = mesh_cad.copy()
        if abs(unit_scale - 1.0) > 1e-12:
            mesh_world_m.apply_scale(float(unit_scale))

        origin_mm = item.get("joint_origin_mm", (0.0, 0.0, 0.0))
        origin_m = (
            float(origin_mm[0]) * float(unit_scale),
            float(origin_mm[1]) * float(unit_scale),
            float(origin_mm[2]) * float(unit_scale),
        )

        # Shift mesh into link-local coordinates anchored at joint_origin_m
        mesh_local_m = mesh_world_m.copy()
        if any(abs(v) > 1e-12 for v in origin_m):
            mesh_local_m.apply_translation([-origin_m[0], -origin_m[1], -origin_m[2]])

        mass_props = compute_mass_properties(mesh_local_m, material=mat.name)
        role = str(item.get("role", ""))
        is_small_fastener = role == "fastener"
        per_part_cap = min(4, max_convex_hull) if is_small_fastener else max_convex_hull

        hulls_local = decompose_convex_coacd(
            mesh_local_m,
            threshold=coacd_threshold,
            max_convex_hull=per_part_cap,
            fast_convex_bypass=is_small_fastener,
        )

        total_mass_kg += mass_props["mass_kg"]
        total_hulls += len(hulls_local)

        links.append(
            {
                "name": str(item["name"]),
                "role": role,
                "parent": item.get("parent"),
                "joint_type": item.get("joint_type", "fixed"),
                "joint_axis": tuple(item.get("joint_axis", (0.0, 0.0, 1.0))),
                "joint_limits": item.get("joint_limits"),
                "joint_damping": float(item.get("joint_damping", 0.05)),
                "joint_friction": float(item.get("joint_friction", 0.02)),
                "world_origin_m": origin_m,
                "color_rgba": tuple(item.get("color_rgba", mat.color_rgba)),
                "visual_mesh_local_m": mesh_local_m,
                "collision_hulls_local_m": hulls_local,
                "mass_props": mass_props,
            }
        )
        link_summaries.append(
            {
                "name": str(item["name"]),
                "parent": item.get("parent"),
                "joint_type": item.get("joint_type", "fixed"),
                "mass_kg": round(mass_props["mass_kg"], 6),
                "center_of_mass_m": [round(x, 6) for x in mass_props["center_of_mass_m"]],
                "inertia_urdf": mass_props["inertia_urdf"],
                "diagonal_inertia_kg_m2": mass_props["diagonal_inertia_kg_m2"],
                "convex_hull_count": len(hulls_local),
            }
        )

    usd_info: dict[str, Any] | None = None
    if export_usd:
        usd_info = export_simready_usd(asset_name, links, out, material=mat.name, export_usdc=True)

    urdf_info: dict[str, Any] | None = None
    if export_urdf:
        urdf_info = export_simready_urdf(asset_name, links, out, material=mat.name)

    return {
        "ok": True,
        "asset_name": asset_name,
        "material": mat.name,
        "density_kg_m3": mat.density_kg_m3,
        "unit_scale_to_m": float(unit_scale),
        "total_mass_kg": round(total_mass_kg, 6),
        "link_count": len(links),
        "total_convex_hulls": total_hulls,
        "links": link_summaries,
        "usd": usd_info,
        "urdf": urdf_info,
    }
