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

---

## 5. True Physics Solvers First, Secondary-Motion ODEs & Surface Friction Envelopes

Never fake dynamic vehicle, mechanical, or impact motion by hand-authoring raw position splines + pedal-clamped tilt angles. Motion and body forces must emerge from real physics solvers or verified ODEs, and pass **`o3d audit --dynamics <dynamics.json>`** before committing to heavy VFX or rendering (Gate 2).

### 5.1 Multi-Engine True Physics Routing Matrix

| Motion / Simulation Class | Primary Physics Engine | Why (Zero Hand-Faked Kinematics) |
|---|---|---|
| **Ground Vehicles (Cars, Drifting, Suspension)** | **Houdini 22 Bullet RBD + Car Rig** *(preferred when Houdini installed — feeds Pyro/POP in the same coordinate frame)* or **Project Chrono (`pychrono`)** | Multi-link/double-wishbone suspension, Pacejka/TMeasy tire slip, realistic wet/dry traction, emergent nose-dive/squat/roll |
| **Coupled Rigid + Fluid / Soft / Cloth** | **Genesis (`genesis-world`, GPU)** | Single GPU solver coupling rigid bodies, soft bodies, cloth, and SPH/MPM fluids simultaneously (ingests Blender GLB/URDF) |
| **Robotics, Articulated Mechanisms & General Rigid Contact** | **MuJoCo 4 (`mujoco`)** | Sub-millimeter stable contact dynamics and multi-joint actuation |
| **Lightweight Kinematic/ODE Fallback** *(only when no solver is applicable)* | **2nd-Order Sprung-Mass ODE** integrated at fixed substep `<= 4 ms` | Driven strictly by solved accelerations `(a_long, a_lat)`, NEVER raw `brake`/`throttle` pedal curves |

### 5.2 Secondary-Motion Sprung-Mass ODE Invariant

When computing chassis pitch ($\theta$) or roll ($\phi$) (or aircraft/character secondary lean), integrate a real underdamped 2nd-order sprung-mass ODE driven strictly by finite-differenced linear accelerations $(a_{\text{long}}, a_{\text{lat}})$:

- $I_{\text{pitch}}\ddot{\theta} + c_\theta\dot{\theta} + k_\theta(\theta - \theta_0) = -m h_{\text{cg}} a_{\text{long}}(t)$
- $I_{\text{roll}}\ddot{\phi} + c_\phi\dot{\phi} + k_\phi(\phi - \phi_0) = m h_{\text{cg}} a_{\text{lat}}(t)$
- **Damping & Frequency**: Typical ground vehicles use natural frequency `ω_n = 1.5 - 3.0 Hz` and underdamped ratio `ζ = 0.35 - 0.60` (producing one crisp natural settle/rebound when braking ends).
- **Hard Bans**:
  1. Never map raw `brake` / `throttle` directly to pitch/roll.
  2. Never hold a tilted body unloaded (`|a_long| < 0.08g` while `|pitch| > 1.2 deg` for `> 0.25 s`) or flat-clamp pitch at a constant non-zero plateau (`> 0.50 s` zero variance).

### 5.3 Surface Friction Envelope Table (Shared SSOT with Audio Taxonomy)

Every ground-contact shot must declare `surface_class` and enforce `|a_total| <= μ_eff * g`:

| `surface_class` | Physical Friction `μ_eff` | Max Braking / Cornering | Wetness |
|---|---|---|---|
| `dry_asphalt` | `0.90 - 1.25` | `0.9 - 1.25 G` | `0.00` |
| `wet_asphalt` | `0.55 - 0.80` | `0.55 - 0.80 G` | `0.85` |
| `hydroplane_water` | `0.25 - 0.55` | `0.25 - 0.55 G` | `1.00` |
| `gravel_dirt` | `0.45 - 0.70` | `0.45 - 0.70 G` | `0.10` |
| `snow_ice` | `0.15 - 0.40` | `0.15 - 0.40 G` | `0.35` |

> **Pre-Render Hard Gate**: Run `o3d audit --dynamics ./work/dynamics.json --surface wet_asphalt --cue-sheet ./work/audio_cue_sheet.json --json` at Stage 4 (Gate 2) to enforce `FRICTION_ENVELOPE`, `BODY_ODE_COUPLING`, `CAMERA_INERTIAL_LAG`, and `SURFACE_AUDIO_MATCH`.
