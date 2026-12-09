# Visual Pitfall Shard 2 — Geometry, CAD, Foliage, Fracture, VDB, FLIP & Particles (`VP-01`, `VP-03`, `VP-04`, `VP-09..VP-12`, `VP-14`, `VP-16`, `VP-18`, `VP-19`)

Load on demand for D2/D4/D6 geometry, botanicals, CAD booleans, RBD shatter, Pyro VDB, FLIP fluids, and volumetric headlights.

### VP-01: Uniform "Glowing Gold Bricks" Fracture & Hero Face Occlusion
- **Fix**: Use `houdini_hero_shatter` (3-tier chunks + slabs + splinters); split dark matte `outside` rock (`luma 0.06–0.24`, zero emission) from emissive `inside` cut seams; carve a camera sightline cone and audit hero visibility across all action frames (`o3d audit --los`).

### VP-03: Primitive-Sphere Armor Joints & Low-Poly Triangle-Card Trees
- **Fix**: Author connected mechanical limbs as integrated `Build123d` assemblies with explicit pivot tolerances; fetch `o3d hub` CC0 botanical scans (ban 5-triangle-card trees on bare cylinders).

### VP-04: "Simulated on Paper, Invisible in Render" VFX & Flat Blue Void
- **Fix**: Pass `o3d audit --aov-dir <dir> --expect-aov VolumeDirect,Emit,ZDepth,MotionVector` before full sequence render; keep dark storm/night HDRI strength `0.08–0.35` so practicals and rim lights carve 3-plane depth.

### VP-09: Build123d Builder-Mode Boolean Bleed & Deep-Cut Wall Piercing
- **Fix**: Execute Algebra boolean subtractions (`part -= cutter`) strictly **outside** `with BuildPart():`. Verify exported hero CAD meshes with `trimesh` for BOTH `is_watertight == True` AND `euler_number == 2` + exact `bounds_m`.

### VP-10: Cross-Engine OBJ Unbaked Axis Rotation & Pre-Impact Fracture Seams
- **Fix**: Import cross-engine OBJs via `_compat.import_obj_baked(...)` (`transform_apply(rotation=True, scale=True)`) before keyframing; swap a single watertight intact mesh (`1..N-1`) with fractured shards (`N..end`) for zero pre-impact crack seams.

### VP-11: Optically Thick "Marshmallow VDB" Trap & Intersecting Fog Boxes
- **Fix**: Shred Pyro dust with `turbulence >= 2.5` & `disturbance >= 2.5` (`voxel_size 0.035–0.055 m`), dual-octave 3D fractal erosion capped `<= 4.5`, `volume_bounces = 2–3`, `volume_step_rate = 0.65–1.1`. Use native Cycles `Mist` pass instead of enclosing background meshes inside solid fog cubes.

### VP-12: Missing Micro-Scale Debris Tier & Flat Planar Fracture Cuts
- **Fix**: Use invertible 3D-noise space warp → Voronoi fracture → interior subdivision → inverse warp for organic rocky faces, paired with `1,000–2,000` coupled `1.5–8.5 cm` gravel chips sharing the exact collider & `sim_time(f)` curve (linear interior albedo `0.32–0.42`, `roughness 0.85–0.96`).

### VP-14: Poly Haven Botanical Catalog-Row Welding & Missing Rotate-Instances Pivot
- **Fix**: Import multi-variant botanical glTFs via `_compat.import_gltf_catalog_variants(...)` (never `bpy.ops.object.join()` whole catalog rows). Wire `GeometryNodeInputPosition -> GeometryNodeRotateInstances.inputs["Pivot Point"]` whenever `Local Space = False`.

### VP-16: Small-Scale FLIP Stream Beading, Wetmap Skid Streaks & Overhead Liquid Glare
- **Fix**: For `< 20 cm` vessels, lock Houdini FLIP `particlesep = 0.9–1.2 mm`, `20–24 mm` laminar nozzle (`minsubsteps >= 3`, zero velocity pulsing), 3-stage VDB surfacing (`dilate -> smooth x2 -> erode`, `isovalue = 0.0`), `subdivisions >= 2` droplets. Filter wetmaps (`spd < 0.70 m/s` + `MORPH_OPEN`), cull `< 0.18 m` near-camera droplets, wire shaders via `_compat.shader_mix_rgba`, and use raking side/back-rim lighting with overhead negative fill.

### VP-18: Surface-Snapped Micro-Attachments & True Optical Particle Motion Blur
- **Fix**: Project droplets/fasteners via `_compat.snap_points_to_mesh_surface(...)`; build clouds in O(1) via `_compat.build_spheres_mesh_numpy(...)`; drive Cycles sub-frame streaking via `_compat.add_velocity_deform_motion_blur(..., mode="shapekey")` with lens near-clip guard.

### VP-19: Aerial Volumetric Beam Cutoff, Beacon Scatter & Near-Shore Fresnel Ovals
- **Fix**: Fade headlight volumetric `BeamGain` to `0.0` above `h_cam = 10 m` while ramping light-linked physical road spotlights; set `visible_volume_scatter = False` on secondary beacons; drop near-shore water roughness/coat cleanly.
