# Spatial & Physics Rules — Coordinate Systems, Real-World Scale & Grounding

Hard geometric and physical invariants enforced across all Omni3D Studio scenes, bridges, CAD exports, and WebGPU/USD handoffs.

---

## 1. Coordinate System & Axis Conversion Matrix

| Runtime / Format | Up Axis | Forward Axis | Handedness | Linear Unit |
|---|---|---|---|---|
| **Blender (Internal)** | **Z-up** (`+Z`) | `-Y` (camera view), `+Y` (character forward) | Right-handed | **`1 unit = 1 meter` (`1m`)** |
| **glTF 2.0 / GLB / Three.js / WebGPU** | **Y-up** (`+Y`) | `+Z` or `-Z` | Right-handed | `1 unit = 1 meter` |
| **OpenUSD (SimReady / Omniverse)** | Z-up (`upAxis = "Z"`) or Y-up (`"Y"`) | Explicit metadata | Right-handed | `metersPerUnit = 1.0` |
| **3D Print STL / STEP (CAD)** | Z-up (`+Z` build plate height) | N/A | Right-handed | Millimeters (`1 mm` on export scale `1000.0` or explicit unit header) |

### Axis Conversion Rules

- **Blender -> GLB**: Blender's `bpy.ops.export_scene.gltf(export_yup=True)` automatically converts Blender **Z-up** to glTF **Y-up**. Never pre-rotate root meshes by `-90 deg X` when `export_yup=True` or assets will lie sideways in WebGPU viewers.
- **Blender -> USD**: Declare `metersPerUnit = 1.0` and `upAxis = "Z"` (matching Blender Z-up) for robotics/Isaac Sim, or explicitly convert when targeting Y-up DCC pipelines.
- **Transforms Applied Before Export**: Every static mesh and rigged base mesh MUST have `scale = (1.0, 1.0, 1.0)` (`bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)`) so modifiers, bevels, physics, and bone envelopes operate in true metric units.

---

## 2. Real-World Metric Scale Reference (`1 unit = 1 meter`)

Never eyeball scale. Lighting falloff (`1 / r^2`), subsurface scattering radius, depth of field, and rigid-body gravity (`g = -9.81 m/s^2`) break immediately when scenes are modeled 10x too big or 10x too small.

| Asset Class | Real-World Dimensions (Meters) | Pivot / Origin Convention |
|---|---|---|
| Adult Human Character | Height `1.65 - 1.85 m`, eye level `1.55 - 1.72 m` | `(0, 0, 0)` between feet on floor `Z = 0` |
| Standard Interior Door | `0.90 m` W x `2.10 m` H x `0.045 m` thick | Bottom hinge corner or bottom center `Z = 0` |
| Dining / Work Desk | Height `0.74 - 0.76 m`, depth `0.70 - 0.80 m` | Bottom center on floor `Z = 0` |
| Chair Seat Height | `0.45 m` seat, `0.85 m` total back height | Bottom center on floor `Z = 0` |
| Passenger Sedan | Length `4.5 - 4.9 m`, width `1.85 m`, height `1.45 m` | Tire contact patch midpoint at `Z = 0` |
| Single Story Ceiling | `2.8 - 3.2 m` residential, `3.6 - 4.5 m` commercial | Floor slab top at `Z = 0` |
| Tabletop Hero Prop (Mug/Watch/Phone) | `0.04 - 0.18 m` | Resting base contact plane at `Z = 0` |

---

## 3. Grounding, Contact & Anti-Floating Invariants

Floating objects and interpenetrating meshes are the #1 giveaway of amateur or AI-generated 3D scenes.

1. **Zero Hover Tolerance**: Every gravity-bound object MUST have its world-space bounding-box minimum `min_z` seated within `[-0.002 m, +0.001 m]` of its supporting surface `surface_z` (floor `Z = 0` or tabletop raycast hit).
2. **No Interpenetration**: Check AABB/BVH overlap between neighboring props (`clearance >= 0.002 m` unless intentionally joined/fastened). For stacked items (book on desk, cup on coaster), compute support height via downward BVH raycast from the object's XY footprint.
3. **Contact Shadows**: Ensure grounded contact creases receive ambient occlusion (`0.05 - 0.25 m` AO distance) and real raytraced shadows; never disable shadow casting on grounded hero meshes.
4. **Support & Center-of-Mass Plausibility**: Cantilevered or leaning objects must have their projected center of mass inside their support polygon, or visibly attach via brackets, bolts, cables, or mounting flanges.

---

## 4. Rigid-Body, Cloth & Collision Sanity Rules

- **Gravity**: Always `-9.81 m/s^2` along `-Z`. Never fake "heavy" objects by increasing gravity to `-50 m/s^2`; instead fix scene scale to true meters and tune mass, linear/angular damping, and friction.
- **Collision Shapes**: Use `CONVEX_HULL` or compound primitives (`BOX`, `CAPSULE`, `SPHERE`) for dynamic rigid bodies. Reserve `MESH` collision strictly for static ground/architecture (`margin = 0.004 m`).
- **Manifold Watertightness**: Before Boolean ops, fluid simulation, or 3D-print STL export, verify zero boundary edges, zero non-manifold edges, outward-consistent normals, and positive signed volume.
- **Substeps**: For fast-moving rigid bodies (> `5 m/s`) or thin cloth (< `0.02 m` spacing), increase simulation substeps (`10-20` per frame) to prevent tunneling.
