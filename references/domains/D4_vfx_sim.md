# Domain D4 — VFX, Destruction, Pyro & Physical Simulation

Simulation budgets, caching architecture, volumetric shading, and deterministic playback standards for Blender 5.x VFX shots in Omni3D Studio.

---

## 1. Rigid-Body Destruction & Fracture (`O3D_GN_VoronoiFracture`)

- **Pre-Fracture Sanity**: Source meshes MUST be closed manifold solids before Voronoi cell fracturing. Assign separate interior fracture face material slots so broken concrete/stone reveals raw unweathered interiors.
- **Mass & Impulse Realism**: Calculate real mass from volume x density (`concrete ~2400 kg/m^3`, `wood ~650 kg/m^3`, `steel ~7850 kg/m^3`). Use `CONVEX_HULL` collision shapes with `margin = 0.004 m`, `linear_damping = 0.05`, and enable `Deactivation` so settled rubble stops jittering.
- **Multi-Scale Debris**: Pair hero fractured chunks with a secondary Geometry Nodes particle layer of fine dust/pebbles triggered at impact frames to sell real physical scale.

---

## 2. Volumetric Fire, Smoke & Explosions (`O3D_Mat_BlackbodyPyro`)

- **Mantaflow / OpenVDB Grid Budgets**:
  - Preview / Lookdev pass: Domain resolution `64 - 96` divisions (bakes in seconds).
  - Production Hero pass: `160 - 256` divisions with `Adaptive Domain = True` and `Noise Upres = 2` (`OpenVDB` float16 compressed cache).
- **Physical Emission Shading**: Bind `ShaderNodeVolumePrincipled` (`O3D_Mat_BlackbodyPyro`) to `density` and `temperature` VDB grids. Drive fire color via physical blackbody radiation (`1500 K` deep orange embers -> `3200 K` bright flame core -> `5500 K` white-hot ignition), never neon RGB ramps.
- **Cycles Volume Sampling**: Set `volume_bounces >= 2` (for luminous self-lit smoke clouds), `volume_step_rate = 0.5-1.0`, and enable OpenImageDenoise on combined + volume passes.

---

## 3. Cloth, Soft Bodies & Fluid Stability

- **Cloth Resolution & Substeps**: Uniform quad topology (`2-5 cm` edge length for garments); `quality_steps = 8-12`, `collision_quality = 4-6`, self-collision distance `0.008 - 0.015 m`. Pre-roll `15-24` frames before shot frame 1 so garments drape naturally before camera action begins.
- **FLIP Fluids**: Keep emitter velocity physically realistic (`1 - 6 m/s`). Never scale domain boxes to 100 m when fluid splash spans 3 m; tight domain bounds maximize effective voxel density.

---

## 4. External Cache & Subprocess Hygiene

- Always write simulation caches (`OpenVDB`, `Alembic .abc`, `PointCache`) into the job's isolated output directory (`O3D_HOME` / `renders/jobs/<id>/cache/`), **NEVER** inside the Git repository or `assets/`.
- Bake deterministically with fixed random seeds before dispatching multi-frame cloud or local batch renders so distributed frames never diverge.
- Deliver VFX elements with Multi-Layer OpenEXR (`_compat.set_multilayer_exr`, `ZIP`, `16-bit`) separating `Combined`, `Emit`, `VolumeDir`, `Mist`/`Depth`, and `Vector` (motion blur pass) for clean compositing.
