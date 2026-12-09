# Visual & Engineering Pitfall Playbook — Compact Master Index

> **Token-Saving Architecture**: `o3d route --enrich` injects the 3–6 context-matched `active_pitfalls` directly into `route.json`. Read ONLY the matching shard under `references/pitfalls/` when deep remediation steps are needed:
> - Look-Dev / Macro / Glass / Color / Volumetrics → [vp_lookdev_macro.md](pitfalls/vp_lookdev_macro.md)
> - Geometry / CAD / Foliage / Fracture / VDB / FLIP → [vp_geo_vfx_sim.md](pitfalls/vp_geo_vfx_sim.md)
> - After Effects 32-Bit Linear & Multi-Pass Satsuei → [vp_ae_satsuei.md](pitfalls/vp_ae_satsuei.md)
> - Pipeline SSOT, Simulation Honesty, Audio & EXR QA → [ep_pipeline_qa.md](pitfalls/ep_pipeline_qa.md)

---

## 1. Visual Anti-Patterns (`VP-01` .. `VP-21`)

### VP-01: Uniform "Glowing Gold Bricks" Fracture & Hero Face Occlusion
Use 3-tier `houdini_hero_shatter`, split dark matte `outside` vs emissive `inside` faces, and audit hero sightline (`--los`) across all action frames (`vp_geo_vfx_sim.md`).

### VP-02: Wax/Plastic Close-Up Face & Object-Z Forehead Hard Cut
`85mm+` portraits require real UV/UDIM textures, millimeter SSS (`0.006–0.014 m`), dual-layer eyes, and zero flat `Object.Z` hard cuts (`vp_lookdev_macro.md`).

### VP-03: Primitive-Sphere Armor Joints & Low-Poly Triangle-Card Trees
Build connected mechanical limbs via `Build123d` CAD and fetch `o3d hub` CC0 botanicals instead of 5-tri card trees (`vp_geo_vfx_sim.md`).

### VP-04: "Simulated on Paper, Invisible in Render" VFX & Flat Blue Void
Verify `VolumeDirect`/`Emit`/`ZDepth`/`MotionVector` via `o3d audit --aov-dir`; keep storm/night HDRI strength `0.08–0.35` (`vp_geo_vfx_sim.md`).

### VP-05: 2.39:1 Letterbox Noise Leakage & Corner Staircase Artifacts
Render native active aspect (`1920x804`) + FFmpeg black pad; clamp `Z-Depth` mist below `clip_end * 0.95` (`vp_lookdev_macro.md`).

### VP-06: Cycles Spectral Dispersion Rainbow Flicker & Glass Fireflies
Disable stochastic `Transmission Dispersion Scale = 0.0` on animations (use highlight-masked Compositor `Lensdist`), lock `use_animated_seed = False`, GPU OIDN, and pass 4-frame `o3d audit --temporal` (`vp_lookdev_macro.md`).

### VP-07: ACEScg (AP1) Hue Shift, Macro Inverse-Square Blowout & Shadow Tint
Calibrate amber/brass green high in `ACEScg`, drop tabletop fills to `1–3 W`, and keep crystal shadow transmission achromatic (`vp_lookdev_macro.md`).

### VP-08: Nested Dielectric Double-Inversion & Radial Anisotropy Pinwheel
Never combine flipped bubble normals with relative `IOR = 1/n`; wire `ShaderNodeTangent(RADIAL, Z)` for brushed metal (`vp_lookdev_macro.md`).

### VP-09: Build123d Builder-Mode Boolean Bleed & Deep-Cut Wall Piercing
Execute `part -= cutter` outside `with BuildPart():`; verify `is_watertight == True` and `euler_number == 2` (`vp_geo_vfx_sim.md`).

### VP-10: Cross-Engine OBJ Unbaked Axis Rotation & Pre-Impact Fracture Seams
Import via `_compat.import_obj_baked` (`transform_apply`); swap watertight intact mesh (`1..N-1`) with shards (`N..end`) (`vp_geo_vfx_sim.md`).

### VP-11: Optically Thick "Marshmallow VDB" Trap & Intersecting Fog Boxes
Shred Pyro with turbulence/disturbance + dual-octave erosion `<= 4.5`, `volume_bounces = 2–3`; use native Cycles `Mist` pass instead of fog cubes (`vp_geo_vfx_sim.md`).

### VP-12: Missing Micro-Scale Debris Tier & Flat Planar Fracture Cuts
Space-warp Voronoi interior surfaces and pair with `1,000–2,000` coupled `1.5–8.5 cm` gravel chips sharing `sim_time(f)` (`vp_geo_vfx_sim.md`).

### VP-13: Flat Matte Macro Eyes, Missing Tear Meniscus & Backlit Thin-Skin Ear SSS
Author 4-part eyes with curved **Tear Meniscus Mesh** (`IOR 1.333`) + pinpoint catchlight, and bind thin-skin ear/nostril SSS mask with `Rim : Key >= 2.5:1` (`vp_lookdev_macro.md`).

### VP-14: Poly Haven Botanical Catalog-Row Welding & Missing Rotate-Instances Pivot
Import via `_compat.import_gltf_catalog_variants` (never join catalog rows) and wire `Position -> RotateInstances.Pivot Point` (`vp_geo_vfx_sim.md`).

### VP-15: Heterogeneous 3D-Noise Volume Speckle, Aliased Depth Cliffs & Macro Sun-Beam Bleed
Use multi-sampled alpha-aware `Mist` pass (zero binary `Depth` cutout) and mute `Sun Beams` on macro cameras (`vp_lookdev_macro.md`).

### VP-16: Small-Scale FLIP Stream Beading, Wetmap Skid Streaks & Overhead Liquid Glare
Lock `< 20 cm` FLIP `particlesep = 0.9–1.2 mm`, 3-stage VDB smooth, `MORPH_OPEN` wetmaps, `< 0.18 m` near-clip cull, `_compat.shader_mix_rgba`, and raking lighting (`vp_geo_vfx_sim.md`).

### VP-17: Refractive Emitter Shadow-Blocking & Homogeneous Volumetric Fog Hygiene
Set `visible_shadow = False` on translucent emitter housings, use homogeneous constant-density fog, and disable `visible_volume_scatter` on fill lights (`vp_lookdev_macro.md`).

### VP-18: Surface-Snapped Micro-Attachments & Optical Particle Motion Blur
Snap attachments via `_compat.snap_points_to_mesh_surface`, build clouds via `build_spheres_mesh_numpy`, and streak via `add_velocity_deform_motion_blur(..., mode="shapekey")` (`vp_geo_vfx_sim.md`).

### VP-19: Aerial Volumetric Beam Cutoff, Beacon Scatter & Near-Shore Fresnel Ovals
Fade headlight cones above `h_cam = 10 m` while ramping physical road spotlights; disable beacon volume scatter (`vp_geo_vfx_sim.md`).

### VP-20: AE 32-Bit Linear Offset Fog Washout, Grain Preview Box & Wireframe Blowout
Keep `ADBE Exposure2` Offset `= 0.0`, `VISINF Grain Implant-0021 = 3` (Final Output), and `ADBE Glo2` thresholds `205–238` (`vp_ae_satsuei.md`).

### VP-21: AE 2026 32-Bit ProRes Double-Gamma Washout, Stale Disk-Cache Mattes & Billboard AOV Boxes
Export lossless TIFF sequences → FFmpeg explicit `BT.709` (never direct 32-bit ProRes `.mov`), call `app.purge(PurgeTarget.ALL_CACHES)`, hide translucent billboards in `MaskRGB`, set world bg=`1.0` in `export_mist`, and place `CC Light Rays` off-screen (`vp_ae_satsuei.md`).

---

## 2. Pipeline & Engineering Anti-Patterns (`EP-01` .. `EP-09`)

### EP-01: Dual-Source Facade Drift
Bind all generated UDIMs and match camera/frame specs verbatim across `spec.json`, `.usda`, and `.blend` (`ep_pipeline_qa.md`).

### EP-02: Simulation Fake-Out & Slow-Mo Time-Remap Desync
Never silently substitute parabolas or 4-frame duplicate VDB copies; unify `sim_time(f)` across all coupled solvers (`ep_pipeline_qa.md`).

### EP-03: Missing Requested Audio or Pure Sine/Noise Synthesis
Audio is **on-demand** (silent `-an` default); when requested, deliver `-14.0 LUFS` real V2A/CC0 stems (`real_sample_ratio >= 0.5`) verified by `o3d audit --audio` (`ep_pipeline_qa.md`).

### EP-04: Unaudited CC0 Stem Scraping Noise & LUFS-Amplified Rumble
Audition every CC0 stem via `read_file` before mixing; use `ambience_beds: []` + `highpass_hz: 120–180` on quiet macro Foley (`ep_pipeline_qa.md`).

### EP-05: AAC Inter-Sample MDCT Overshoot & Empty Cryptomatte Slots
Master with `normalize_lufs` (`-1.35 dBFS` ceiling + `14.8 kHz` LPF) and audit the final muxed `.mp4`; set `pass_cryptomatte_depth = 4` (`ep_pipeline_qa.md`).

### EP-06: Unmuted `CompositorNodeOutputFile` Silent EXR Overwrite & Missing Wireframe/UV Plates
Save `.blend` with `exr_node.mute = True`, verify EXR parity with `o3d audit --exr --match-image --require-camera`, and include `wireframe.png` + `uv_checker.png` (`ep_pipeline_qa.md`).

### EP-07: Stale QA Plates & `CREDITS.md` Provenance Drift
Re-render `wireframe*.png` / `uv_checker*.png` after final geometry edits and reconcile reports verbatim against `audio_manifest.json` & `*_audit.json` (`ep_pipeline_qa.md`).

### EP-08: Broken Headless Engine Bypass, License Boundary Violation & Unconsumed Upstream Artifacts
Use 24h TTL `o3d doctor --smoke`, hard-stop on primary engine failure (`user_approved_fallback`), log supporting `fallback_reason`, and pass `o3d audit --route-json --artifact-manifest --scene-scripts` (`ep_pipeline_qa.md`).

### EP-09: Varying-Topology OBJ Velocity Motion Blur, Unpersisted Audit Receipts & CPU OIDN Bottleneck
Use `_compat.add_velocity_deform_motion_blur`, GPU OIDN with `--silent-ecores 4`, sync audio cues to `sim_metrics.json` (`<= 0.25 s`), and ALWAYS persist `--out-json work/audit_<gate>.json` (`ep_pipeline_qa.md`).
