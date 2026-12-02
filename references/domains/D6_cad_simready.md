# Domain D6 — Parametric CAD, 3D Printing & SimReady OpenUSD

Engineering invariants for watertight 3D-printable STL meshes, STEP B-Rep interchange, and robotics/simulation-ready OpenUSD assets in Omni3D Studio.

---

## 1. Watertight Manifold & 3D Printing (FDM / SLA) Standards

Every 3D-printable STL MUST pass strict topological and physical printability validation (`assert_watertight_stl`):

- **Strict 2-Manifold Topology**:
  - `boundary_edges == 0` (zero open holes or unwelded seams)
  - `non_manifold_edges == 0` (every edge shared by strictly 2 triangles)
  - Consistent outward-facing triangle winding and strictly positive signed volume (`V > 0`)
  - Zero degenerate zero-area triangles
- **Physical Print Clearances (Real Millimeters)**:
  - Minimum structural wall thickness: `>= 1.2 mm` (FDM 0.4 mm nozzle) / `>= 0.8 mm` (SLA resin).
  - Moving / snap-fit assembly clearance: `0.25 - 0.40 mm` per mating side.
  - Overhang angle limit without supports: `<= 45 deg` from vertical (`+Z` build direction).
  - Flat bed-adhesion base seated cleanly at `Z = 0`.
- **Blender 5.x Export Operator**: Use `bpy.ops.wm.stl_export(filepath=..., ascii_format=False, global_scale=1000.0)` when converting Blender metric meters (`1 unit = 1 m`) to standard slicer millimeters (`1 unit = 1 mm`).

---

## 2. Parametric B-Rep CAD Interchange (ISO-10303-21 STEP)

- Use parametric B-Rep kernels (`build123d` / `CadQuery` / OpenCASCADE) whenever exact circular arcs, fillets, threads, or mechanical tolerances are required; export ISO-10303-21 `.step` containing valid ordered `HEADER;`, `DATA;`, and `END-ISO-10303-21;` sections.
- Tessellate B-Rep solids into watertight meshes (`linear_deflection <= 0.05 mm`, `angular_deflection <= 5 deg`) before importing into Blender for hero rendering or STL slicing.

---

## 3. SimReady OpenUSD Standards (Isaac Sim / Omniverse / Robotics)

Assets targeting simulation engines (`assert_usd_valid`) MUST satisfy stage metadata, hierarchy, and physics schema rules:

- **Stage Metadata**: Explicitly author `metersPerUnit = 1.0` and `upAxis = "Z"` (matching Blender Z-up and ROS/Isaac robotics frames) plus a single clean `defaultPrim` root Xform.
- **Visual vs Collision Separation**:
  - `Visual`: Clean rendered mesh with OpenPBR / `UsdPreviewSurface` materials and valid UVs.
  - `Collision`: Simplified convex hull or convex decomposition (`UsdPhysicsCollisionAPI` + `approximation = "convexDecomposition"`) keeping simulation fast and stable.
- **Mass & Articulation**: Attach `UsdPhysicsRigidBodyAPI` and `UsdPhysicsMassAPI` with realistic physical mass (`kg`) and diagonal inertia tensor derived from true metric volume. Never leave unitless zero-mass dynamic bodies.
- **Relative Asset Paths**: Package textures and sublayers with clean relative paths inside `.usdz` or sidecar `textures/` directories — zero absolute workstation paths.
