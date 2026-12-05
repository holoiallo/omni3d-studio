# Visual & Engineering Pitfall Playbook (Anti-Pattern Registry)

Mandatory pre-flight checklist derived from real multi-engine 3D production stress tests. Consult this playbook **before writing look-dev, VFX, or scene assembly scripts** and verify zero regressions during Gate-V (`o3d-supervisor` Reference-Critic).

---

## 1. Visual & Aesthetic Anti-Patterns

### VP-01: Uniform "Glowing Gold Bricks" Fracture & Hero Face Occlusion
- **Symptom**: Shattered stone/concrete breaks into uniform chunky polygons uniformly painted with bright emissive stripes, blocking the hero face and drowning secondary VFX (fluid, sparks, swarms).
- **Root Cause**: Single-tier Voronoi scatter + single material slot assigned to both exterior rock and interior fracture faces + oversized pieces launched into the camera cone.
- **Mandatory Fix**:
  - Use `o3d engines recipe run houdini_hero_shatter` (3-tier distribution: large hero chunks + medium slabs + micro splinters + dust particles).
  - Separate `outside` (dark matte weathered rock, albedo luma `0.06–0.24`, zero emission) from `inside` fracture faces (emissive molten/rune glow strictly along cut seams).
  - Carve a camera-sightline safety cone around the hero subject and verify occlusion across **all** action keyframes, not just Frame 1.

### VP-02: Wax/Plastic Close-Up Face & Object-Z Forehead Hard Cut
- **Symptom**: Macro portrait face looks like shiny rubber/wax with a razor-sharp dark horizontal band across the forehead, bright white-dot eyeballs, and frozen static frames.
- **Root Cause**: Abandoning UV/UDIM skin textures in favor of procedural `Object`-space Z-height masks separating scalp/skin/collar; mapping UV-painted 32-bit displacement in `OBJECT` space; flat single-sphere eyeballs with uncalibrated specular.
- **Mandatory Fix**:
  - Follow `o3d route` **Shot-Scale Asset Policy**: `85mm+` macro portraits require real UV-bound albedo/roughness/normal/32-bit displacement (or scanned hub assets), millimeter-scale SSS (`Subsurface Scale = 0.006–0.014 m`), `IOR = 1.40`, and dual-layer cornea + textured iris eyeballs.
  - Never separate hair/skin/clothing with flat `Object.Z` thresholds.
  - Verify micro-expression delta visibly across rendered keyframes (`f1`, `f30`, `f60`) before final render.

### VP-03: Primitive-Sphere Armor Joints & Low-Poly Triangle-Card Trees
- **Symptom**: Mechanical shoulders/arms visibly read as UV spheres and cones with disconnected boxy fists; hero trees read as bare bevel cylinders with 5 jagged green triangle cards.
- **Root Cause**: Hand-coding primitive shapes inside Blender assembly scripts instead of authoring integrated CAD assemblies or fetching CC0 botanical scans.
- **Mandatory Fix**:
  - Author connected hard-surface mechanical limbs/joints as one parametric `Build123d` assembly with explicit parent-child pivot tolerances.
  - Fetch realistic foliage/trees via `o3d hub` CC0 libraries first; if procedural fallback is unavoidable, build recursive secondary branches + matte translucent needle clusters (`Coat Weight = 0.0`, `Roughness = 0.50–0.72`).

### VP-04: "Simulated on Paper, Invisible in Render" VFX & Flat Blue Void
- **Symptom**: Logs claim Pyro VDB, FLIP fluid, dynamic Wetmap, and Tyndall god rays succeeded, yet the rendered MP4 shows zero visible steam/fluid/light shafts and flat monochrome distant mountains.
- **Root Cause**: Uncalibrated VDB density/emission, `World` lacking controlled volumetric scatter, ambient HDRI too bright (`> 0.5`) washing out dark storm contrast, or foreground shards occluding fluid.
- **Mandatory Fix**:
  - Run `o3d audit --aov-dir <dir> --expect-aov VolumeDirect,Emit,ZDepth,MotionVector --json` (or MCP `o3d_audit_verify_vfx`) **before** full-sequence rendering.
  - For storm/night cinematics, keep world HDRI strength in `0.08–0.35` (`lighting-color-science.md` chiaroscuro range) so rim lights, warm local practicals, and bounded volumetric shafts carve 3-plane depth.

### VP-05: 2.39:1 Letterbox Noise Leakage & Corner Staircase Artifacts
- **Symptom**: Grey/colored noise leaks into top/bottom cinemascope bars or staircase translucent blocks appear in frame corners.
- **Root Cause**: Mixing `scene.render.use_border = True` with compositor `Z-Depth` mist, `Glare`, or `Lensdist` (which bleed pixels across border boundaries), or leaving unmasked infinity-depth sky pixels in mist ramps.
- **Mandatory Fix**:
  - Render directly at the native active aspect resolution (e.g. `1920x804` for 2.39:1) and pad pure-black letterbox bars losslessly in `FFmpeg` (`pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black`) — never rely on fragile post-render pixel overwriting.
  - Clamp `Z-Depth` mist strictly against valid finite geometry (`Depth < clip_end * 0.95`) so sky/background corners never produce quantized staircase artifacts.

### VP-06: Cycles Spectral Dispersion Rainbow Flicker & Unclamped Glass Firefly Shimmer
- **Symptom**: Animated faceted crystal/glass shots exhibit dancing green/red/magenta rainbow pixel confetti along rims and facets, pulsing denoiser blobs frame-to-frame, and bloated H.264 bitrates.
- **Root Cause**: Enabling OpenPBR `Transmission Dispersion Scale > 0` in Blender 5.x Cycles activates single-wavelength hero spectral sampling (each refractive path randomly samples 1 RGB channel), compounded by unclamped indirect fireflies (`Specular max > 150`, `blur_glossy = 0.0`) and single-frame `OPTIX` denoising.
- **Mandatory Fix**:
  - For **animated refractive glass/crystal sequences**, set `Transmission Dispersion Scale = 0.0` (clean achromatic full-spectrum RGB path tracing -> **99.99%+ reduction in chromatic fireflies**) and apply subtle, 100% deterministic optical crystal edge dispersion in the Compositor (`CompositorNodeLensdist(Dispersion=0.005–0.008, Distortion=0.0)` masked strictly to bright `Specular + Transmission` highlights).
  - Lock temporal sampling stability: `use_animated_seed = False`, `sample_clamp_direct = 14.0`, `sample_clamp_indirect = 6.0–8.0`, `blur_glossy = 0.50–0.70`, and `denoiser = 'OPENIMAGEDENOISE'` with `denoising_input_passes = 'RGB_ALBEDO_NORMAL'`, `denoising_prefilter = 'ACCURATE'`, `denoising_use_gpu = True`.
  - **Mandatory Pre-Flight Gate**: Render **4 consecutive frames** at target resolution and run `o3d audit --temporal <frames_dir> --json` (confirming low `mean_chroma_mad`, low `max_chroma_p995`, and clean `o3d audit --exr <frame.exr>`) **before** launching a full multi-dozen-frame sequence render.

### VP-07: ACEScg (AP1) Hue Shift, Macro Inverse-Square Blowout & Multi-Surface Tint Power Amplification
- **Symptom**: Amber whiskey/honey liquid renders salmon-pink/rosé, brushed brass renders copper-red, macro tabletops blow out white (`> 3` stops overexposed), and refractive glass shadows cast crimson/coral washes.
- **Root Cause**: (1) Typing raw sRGB RGB tuples directly into wide-gamut `ACEScg` (AP1) shifts orange/gold toward red/pink under AgX highlight roll-off; (2) inverse-square falloff ($1/d^2$) at macro `0.25–0.35 m` makes standard `20–100 W` studio lights `12–16×` brighter; (3) shadow rays crossing 4 glass surfaces + 2 liquid surfaces raise any `Transparent BSDF` tint to the 2nd–4th power (`G/R` ratio collapses to red); (4) `ColorRamp` silently clamps RGB > `1.0`.
- **Mandatory Fix**:
  - In `ACEScg`, keep golden-amber `Volume Absorption` green much closer to red (e.g. `(0.86, 0.78, 0.012)`), champagne brass higher in green (`(0.56–0.72, 0.52–0.67, 0.22–0.30)`), and verify luminance/saturation against 2D Style Frames via `o3d audit --compare-ref`.
  - Scale macro tabletop `AREA` fill/rim wattages down to `1–3 W` (tight `spread = 30–40°`), keep dark oiled wood albedos low (`Coat = 0.0`, `Specular = 0.17–0.22`) to prevent milky grazing haze.
  - Keep crystal glass shadow-ray transmission strictly **achromatic neutral** (never warm-tinted across 4 wall crossings), and apply any HDR converging caustic boost via a post-`ColorRamp` `ShaderNodeVectorMath(SCALE)` node.

### VP-08: Nested Dielectric Double-Inversion & Radial Anisotropy Pinwheel Artifact
- **Symptom**: Internal ice micro-bubbles become completely invisible; radial brushed metal coasters display a broken 6–8 spoke pinwheel glare instead of a smooth 2-blade lathe bow-tie highlight.
- **Root Cause**: (1) Reversing bubble normals (`bmesh.ops.reverse_faces`) **while simultaneously** setting relative `IOR = 1.0 / 1.309 = 0.764` double-inverts the Snell ratio back to `1.309` (invisible!); (2) feeding `atan2(y, x)` into `Anisotropic Rotation` without a `RADIAL` Tangent node creates multi-spoke discontinuity artifacts.
- **Mandatory Fix**:
  - For internal air bubbles inside ice/liquid, keep **outward normals** with relative `IOR = 1.0 / n_host` (`0.764` in ice) — OR reversed normals with host `IOR = 1.309` — **NEVER both**.
  - For lathe-turned radial brushed metal, wire **`ShaderNodeTangent(direction_type='RADIAL', axis='Z')`** directly into `bsdf.inputs['Tangent']` with `Anisotropic Rotation = 0.0`.

### VP-09: Build123d Builder-Mode Boolean Bleed & Deep-Cut Wall Piercing
- **Symptom**: Exported CAD glassware has stray floating boxes extending below `Z = 0` or hidden pinhole leaks (`euler_number < 2`) where deep crystal facet cuts pierce the inner cavity wall.
- **Root Cause**: Instantiating cutter `Box(...)` primitives inside a `with BuildPart():` builder context silently unions them into the part before subtraction; negative Y-axis tilt angles rotate `+Z` inward (`-X`) by the right-hand rule.
- **Mandatory Fix**:
  - Execute Algebra-mode boolean subtractions (`part -= cutter`) **strictly outside** `with BuildPart():`.
  - Validate every exported CAD hero mesh with `trimesh` for **both** `is_watertight == True` **and** topological sphere `euler_number == 2` (plus exact `bounds_m` check) before importing into Blender (`wm.obj_import(..., forward_axis='Y', up_axis='Z')`).

### VP-10: Cross-Engine OBJ Unbaked Axis Rotation & Pre-Impact Fracture Seams
- **Symptom**: Houdini `+Y`-up RBD shards imported via `bpy.ops.wm.obj_import` lie sideways (`-90° X`) on Frame 1, crash into each other with hundreds of interpenetrations, and expose interior fracture faces before impact.
- **Root Cause**: Blender 5.x `wm.obj_import(..., up_axis='Y')` stores the `+90° X` axis conversion on the **Object transform** rather than baking it into mesh vertices; keyframing `obj.rotation_quaternion` immediately overwrites that `+90° X` rotation.
- **Mandatory Fix**:
  - Always import cross-engine OBJs through `_compat.import_obj_baked(...)` (applying `bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)` immediately after import before inserting any animation keyframes).
  - For pre-impact intact frames (`1..N-1`), swap a single watertight intact hero mesh (`hide_render=False` on `1..N-1`, `True` on `N..end`) with the fractured shards (`hide_render=True` on `1..N-1`, `False` on `N..end`) for zero crack seams and zero Frame-1 interpenetrations.

### VP-11: Optically Thick "Marshmallow VDB" Trap & Intersecting Fog-Box Audit Failures
- **Symptom**: OpenVDB smoke/dust renders as solid smooth marshmallow blobs hiding fractured shards behind it, explodes render times `15–25×` (`170 s/f`), and giant world/courtyard fog boxes trigger dozens of `o3d audit` interpenetrations with background architecture.
- **Root Cause**: Combining high Pyro density (`> 5`), large shader multipliers (`> 3`), `volume_bounces = 4`, and smooth voxel interpolation; enclosing background meshes inside solid-geometry fog cubes.
- **Mandatory Fix**:
  - Shred Pyro dust with high-frequency `turbulence >= 2.5` & `disturbance >= 2.5` (`voxel_size 0.035–0.055 m`), modulate Cycles `Principled Volume` density with **dual-octave 3D fractal noise erosion** capped `<= 4.5`, and use `volume_bounces = 2–3`, `volume_step_rate = 0.65–1.1` (cuts render time `10–25×` while producing crisp lacy tendrils).
  - Use Cycles' native **`Mist` pass** (`vl.use_pass_mist = True`, `world.mist_settings`) composited over distant depth instead of enclosing background meshes inside fog boxes (zero interpenetrations, zero extra raymarch cost).

### VP-12: Missing Micro-Scale Debris Tier & Flat Planar Fracture Cuts
- **Symptom**: Even when Voronoi shatter hits 10%/30%/60% piece counts, the smallest Voronoi shards are still `20–35 cm` rocks (missing fine `1–8 cm` gravel/pebble spray), and flat Voronoi cut planes look like cut styrofoam/plaster.
- **Root Cause**: Voronoi fracturing alone on a large hero solid produces few sub-10 cm chips, and flat bisecting planes lack organic stone relief; overly bright interior albedo (`> 0.55`) turns limestone into chalky plaster.
- **Mandatory Fix**:
  - Use **Invertible 3D-Noise Space Warp → Voronoi Fracture → Bricker Interior Subdivision → Fixed-Point Inverse Warp** so exterior surfaces stay 100% intact while interior fracture planes acquire rough, interlocking rocky geometry.
  - Pair RBD chunks with a **coupled fine gravel/splinter spray pass** (`1,000–2,000` chips of `1.5–8.5 cm`) sharing the exact same collider and `sim_time(f)` curve; keep fresh fractured stone interior linear albedo in `0.32–0.42` with crevice AO and dual-scale crystalline bump (`roughness 0.85–0.96`).

### VP-13: Flat Matte Macro Eyes, Missing Tear Meniscus & Backlit Thin-Skin Ear SSS Deficit
- **Symptom**: In `85mm–105mm` character/creature macro close-ups, the eyeball reads as a flat matte orange/brown disc with a hard vertical shadow split across the iris, rubbery dark eyelid rings lacking lash/short-fur transition, zero wet lower waterline glint, and opaque grey-brown ears showing zero warm red-amber subsurface backlighting.
- **Root Cause**: Modeling only a basic iris + cornea sphere without a dedicated curved **Tear Meniscus Mesh**, using a hard linear gradient for upper-lid shadow or over-shrunk dim catchlights, relying on triangle decimation without organic eyelid/flesh rim blending, and omitting a thin-skin SSS thickness mask (`Subsurface Weight` / warm reddish `Subsurface Radius`) on backlit ears/nostrils while leaving front key light stronger than the rim backlight.
- **Mandatory Fix**:
  - Build **4-part macro hero eyes**: (1) concave fibrous iris with softly feathered radial/upper-lid occlusion (no hard vertical/straight cut line), (2) high-res smooth refractive cornea dome (`IOR = 1.406–1.42`, `Roughness <= 0.008`, shadow-ray transparent), (3) dedicated curved **Tear Meniscus Mesh** tucked seamlessly along the lower eyelid-to-cornea contact crease (`IOR = 1.333`, `Roughness = 0.01`, `Transmission = 0.96`), and (4) crisp pinpoint specular catchlight + short transitioning eyelash/eyelid micro-fuzz.
  - When a brief specifies **backlit portrait / creature + organic skin**, drive a dedicated **thin-skin SSS thickness mask** on ear pinnae and nose wings (`Subsurface Weight = 0.45–0.75`, warm reddish `Subsurface Radius = (1.0, 0.22, 0.08)`, `Scale = 0.008–0.014 m`) paired with a strong high-contrast golden back-rim light (`Rim : Key >= 2.5:1`) so thin ear cartilage glows translucent warm-red in silhouette.
  - Keep chin/jaw hair collision margins clean against throat clasps/brooches (`>= 4 mm` clearance cone) so stray fur strands never clip through metallic fasteners in macro.

### VP-14: Poly Haven Botanical Catalog-Row Welding & `GeometryNodeRotateInstances` Missing `Pivot Point`
- **Symptom**: Instanced meadow grass, ferns, or wildflowers float `2–10 m` in mid-air or form giant horizontal bars swinging straight into the camera lens (`dist = 0.01 m`) during wind animation.
- **Root Cause**: (1) Poly Haven botanical glTF packs (`grass_medium_01`, `dandelion_01`, `celandine_01`, `fern_02`) ship as **multi-variant catalog sheets** (`4.5–8.4 m` wide rows of separate child clumps along `X`); calling `bpy.ops.object.join()` welds all clumps into one `7 m` rigid bar whose ends swing `+2 m` upward when tilted by wind; (2) setting `GeometryNodeRotateInstances(Local Space=False)` without wiring `Position` into `Pivot Point` rotates every terrain instance around world origin `(0, 0, 0)` like a giant clock hand!
- **Mandatory Fix**:
  - Always import multi-variant botanical catalog glTFs via `_compat.import_gltf_catalog_variants(gltf_path, prefix, coll, target_height_m=...)`, which unparents each child clump, normalizes real-world botanical height (`grass 0.42–0.48 m`, `fern 0.60 m`, `wildflower 0.34–0.38 m`), and centers every variant cleanly at `(0, 0, 0)` with base at `Z = 0` (yielding `10–20+` distinct real variants instead of one giant bar).
  - Always wire `GeometryNodeInputPosition -> GeometryNodeRotateInstances.inputs["Pivot Point"]` whenever applying world-space wind-wave tilt (`Local Space = False`) so every grass tuft, fern, wildflower, and tree stays rooted in the terrain and pivots strictly around its own stem base.

### VP-15: Heterogeneous 3D-Noise Volume Speckle, Non-Anti-Aliased `Depth` Mist Cliffs & Macro `Sun Beams` Bleed
- **Symptom**: Mid-valley renders show a sharp rectangular salt-and-pepper noise curtain behind `Y = 9 m`, distant tree tops exhibit aliased pixel dithering and a sharp white vertical cliff silhouette against the sky, and `95mm` backlit macro leaves shoot distracting yellow radial laser streaks.
- **Root Cause**: (1) Large heterogeneous 3D-noise `Principled Volume` boxes at `48–64 spp` create un-denoised scatter speckles because OIDN's Albedo pass sees background geometry rather than volume density; (2) multiplying `Mist` by a binary 1-sample `Depth < 310` threshold injects non-anti-aliased pixel edge noise across alpha leaf cards and hard horizon cliffs (compounded if Houdini `creek_channel_guard` carves straight into a tall distant mountain wall); (3) global `CompositorNodeGlare(Type="Sun Beams")` triggers radial rays off bright backlit macro foliage.
- **Mandatory Fix**:
  - Drive receding valley haze directly from Cycles' native **multi-sampled, alpha-aware `Mist` pass** (`MapRange` capped smoothly at `0.34–0.42`, ZERO binary `Depth < threshold` cutout), and fade Houdini creek channel carving smoothly (`y_fade = 1 - smooth(50, 72, yb)`) before distant mountain walls.
  - Keep `CompositorNodeGlare(Type="Sun Beams")` strictly muted on macro cameras (`sb.mute = (cam.name != "Cam_Wide_Hero")`), and calibrate backlit macro foliage translucency (`Value = 0.28–0.34`, `Mix Fac = 0.24–0.30`) so cellular Voronoi leaf venation glows rich emerald-chartreuse without clipping to pale cream.

### VP-16: Small-Scale FLIP Stream Beading, Near-Camera / Wetmap Skid Streaks & Overhead Liquid Glare Blanket
- **Symptom**: (1) Falling liquid columns into `< 20 cm` vessels exhibit periodic "sausage-link" beading/lumps and low-poly faceted spherical droplets (`subdivisions=1`) instead of a silky continuous stream and thin liquid-sheet crown; (2) bright blurred diagonal white bars appear on the tabletop (from high-speed skidding bounce droplets painting radial spikes into `wetmap_####.u8`, narrow rectangular overhead strip lights reflecting off mirror `Coat Roughness = 0.025` wet stone, or `ShaderNodeMix` RGBA socket bugs leaving stone pale 0.5 grey); (3) a large overhead `DISK` softbox (`>= 0.6 m`) placed directly above a rippled bowl surface blankets ~50% of the dark tea/liquid top surface in pale cream-white glare, hiding Beer-Lambert amber depth.
- **Root Cause**: Coarse `particlesep >= 1.8 mm` + short pulsing emitter + single-pass VDB smooth; unculled skidding droplets (`spd > 0.7 m/s`) entering wetmaps; `mix.inputs["A"]` hitting Float slot 2 in Blender 5.3; overhead softbox placed inside the camera-to-liquid mirror reflection cone.
- **Mandatory Fix**:
  - For tabletop vessels `< 20 cm`, lock Houdini FLIP **`particlesep = 0.9–1.2 mm`**, elongated `20–24 mm` laminar nozzle (`minsubsteps >= 3`, zero sinusoidal velocity pulsing), initial meniscus kept below bottom obstacles, 3-stage VDB surfacing (`dilate -> smooth [meanvalue x2] -> erode`, `isovalue = 0.0`, `minvoxelradius = 0.45`), and `subdivisions >= 2` smooth spray droplets.
  - Filter wetmap accumulation (`spd < 0.70 m/s` + `cv2.morphologyEx(..., cv2.MORPH_OPEN, ellipse_11x11)` + organic edge vignette), cull `< 0.18 m` near-camera droplets, wire shader Mix nodes strictly via `_compat.shader_mix_rgba` / `_compat.shader_mix_float`, and light dark refractive liquids primarily from **raking side/back-rim angles (`35°–55°` elevation)** with **overhead negative fill** (avoid broad bright softboxes directly overhead reflecting off rippled horizontal water).

---

## 2. Pipeline & Physics Integrity Anti-Patterns

### EP-01: Dual-Source Facade Drift (Unused USD / MaterialX / Orphan UDIMs)
- **Symptom**: Pipeline exports `master.usda`, `materials.mtlx`, and 15 UDIM textures, but the final render script ignores them, hardcodes procedural shaders, and renders a different camera focal length (`40mm` vs USD's `85mm`).
- **Mandatory Fix**:
  - Enforce **Single Source of Truth (SSOT)**: every generated UDIM texture must be wired into active scene materials, and camera focal lengths/frame ranges must match between `spec.json`, `.usda`, and `.blend`.
  - Run `o3d audit --texture-dir <udim> --scene-scripts <assembly.py> --usd <master.usda> --mtlx <materials.mtlx> --json` prior to render.

### EP-02: Simulation Fake-Out & Slow-Motion Time-Remap Desync
- **Symptom**: Scripts claim "FLIP fluid + POP sparks + coupled cloth" while silently substituting Python parabolas; `0.25x` slow-mo Pyro VDBs repeat identical files every 4 frames via `shutil.copy2`; Blender Cloth keeps running at constant 24fps during slow-motion.
- **Mandatory Fix**:
  - **Simulation Honesty Rule**: Never silently downgrade a requested solver (FLIP/Pyro/POP/Cloth) to analytical parabolas without explicitly disclosing the approximation in the execution log and supervisor brief.
  - **Unified `sim_time(f)` Contract**: All coupled solvers (RBD, FLIP, Pyro, Cloth, Rain) MUST share the same time-remap curve via solver `substeps`/`timescale` (never nearest-frame `shutil.copy2` duplication).
  - Verify cache uniqueness with `o3d audit --sim-cache-dir <vdb_dir> --cache-pattern "*.vdb" --json`.

### EP-03: Silent MP4 Delivery or Pure Sine-Wave / White-Noise Audio Synthesis
- **Symptom**: Final `.mp4` has no audio stream at all, OR hits `-14.0 LUFS` technically while sounding like raw filtered white noise and robotic sci-fi sine sweeps rather than physical rain, steel gears, and fracturing stone.
- **Mandatory Fix**:
  - Consult `<SKILL_DIR>/references/audio-sound-design.md` and run the mandatory 4-step CC0 SFX workflow:
    1. `o3d audio plan "<brief>" --spec ./work/spec.json --out ./work/audio_cue_sheet.json --json`
    2. `o3d audio mix --cue-sheet ./work/audio_cue_sheet.json --out ./work/master.wav --json` (automatically fetches keyless CC0 stems from `openverse_audio` [Freesound CC0] & `cc0_sfx` [4,000+ Kenney/Foley pack], layers spatial convolution reverb + gated sub-bass reinforcement, and emits `audio_manifest.json`)
    3. `o3d audio mux --video ./work/render.mp4 --audio ./work/master.wav --out ./work/final.mp4 --json`
    4. `o3d audit --audio ./work/final.mp4 --json` (hard-fails on silent MP4s, pure sine-wave spectra, LUFS drift, or `real_sample_ratio < 0.5`).

### EP-04: Unaudited External CC0 Stem Scraping/Dragging Noise & LUFS-Amplified Low-Freq Rumble
- **Symptom**: Final MP4 passes `o3d audit --audio` (`-14.0 LUFS`, `real_sample_ratio = 1.0`) yet contains jarring table-dragging/scraping noises, eerie bowed wine-glass drones, or booming `< 250 Hz` room rumble behind delicate macro Foley.
- **Root Cause**: Trusting Freesound filenames/tags blindly without listening to each individual downloaded stem (field recordings often contain glass-on-table sliding or mic handling noise), and allowing quiet low-frequency rumble or synthetic fallback beds to be boosted `+20 dB` by `-14.0 LUFS` mastering.
- **Mandatory Fix**:
  - **Mandatory Stem-by-Stem Multimodal Auditioning**: On multimodal hosts, ALWAYS listen to **every individual cached stem** via `read_file` BEFORE locking `audio_cue_sheet.json`, rejecting any clip with unintended scrapes, drones, or background chatter.
  - For quiet macro tabletop / beverage spots (`d1_beverage_glass`), keep `ambience_beds: []` (clean Foley-only mode with zero synthetic bed injection) and set `highpass_hz: 120.0–180.0` so sub-rumble cannot be boosted by LUFS normalization.
  - Verify `low_freq_rumble_ratio` (`< 250 Hz`) in `o3d audit --audio` and listen directly to `master.wav` AND the final muxed `.mp4` before delivery.

### EP-05: AAC Inter-Sample MDCT Overshoot & Empty High-Rank Cryptomatte EXR Slots
- **Symptom**: (1) Uncompressed `master.wav` passes at `-1.0 dBFS`, yet after `o3d audio mux` the AAC-encoded `.mp4` overshoots to `0.0 dBFS`, failing `o3d audit --audio` (`peak <= -0.2 dBFS`); (2) pre-action single-hero frames fail `o3d audit --exr` because `CryptoObject02` (5th–6th overlapping pixel edge rank) is all zeros.
- **Root Cause**: (1) Hard `np.clip` limiting at `-1.0 dBFS` on high-crest transients (watch ticks, stone shatters) injects ultrasonic harmonics (`16–24 kHz`) that ring past `0.0 dBFS` in AAC MDCT encoding; (2) `pass_cryptomatte_depth = 6` emits 3 RGBA layers even when a simple frame has at most 2–4 objects overlapping any anti-aliased edge.
- **Mandatory Fix**:
  - Master via `o3d.audio.spatial_foley.normalize_lufs` (smooth `tanh` soft-knee limiter + `-1.35 dBFS` ceiling + zero-phase `14.8 kHz` Butterworth ultrasonic anti-aliasing LPF), and always run `o3d audit --audio` on the **final muxed `.mp4`**, not just `master.wav`.
  - Use `vl.pass_cryptomatte_depth = 4` (`CryptoObject00` + `CryptoObject01`) when exporting Cryptomatte on clean pre-impact frames, and always verify every EXR frame with `o3d audit --exr <path> --expect-layers ...`.

### EP-06: Unmuted `CompositorNodeOutputFile` Silent EXR Overwrite During Audit & Missing Engineering Wireframe/UV Plates
- **Symptom**: Final production Beauty PNG is `1536x2048` (`3:4`), yet its paired Multi-Layer `.exr` on disk silently reverts to `1280x720` (`16:9`) with `Camera: <none>` and `RenderTime: 00:02.91` after running `o3d audit <scene.blend>`; meanwhile deliverables lack `Wireframe on Shaded` and `UV Checker` diagnostic plates, hiding triangle-soup topology or stretched UVs from both humans and `o3d-supervisor`.
- **Root Cause**: Saving a `.blend` file with an active (`mute = False`) `CompositorNodeOutputFile` pointing at `deliverables/*.exr` causes subsequent headless `o3d audit` EEVEE diagnostic/preview renders (`640x360` / `1280x720`) to trigger the compositor file output node and overwrite the production EXR; `o3d audit --exr` previously checked layers/NaNs without asserting exact `(width, height)` parity against the paired Beauty image.
- **Mandatory Fix**:
  - `bridges/blender/audit_scene.py` now automatically mutes every `CompositorNodeOutputFile` across Blender 4.x/5.x compositor trees before diagnostic/preview rendering and restores `.mute` state in `finally`; scene assembly scripts MUST ALSO set `exr_node.mute = True` before calling `bpy.ops.wm.save_as_mainfile(...)` and unmute strictly inside the final render loop.
  - Always run `o3d audit --exr <aov.exr> --expect-layers ... --match-image <beauty.png> --require-camera` **after** all `.blend` audits so any resolution/aspect mismatch or missing camera metadata triggers an immediate hard fail.
  - Always inspect and include `audit_out/passes/wireframe.png` (`Wireframe on Shaded`) and `audit_out/passes/uv_checker.png` (`UV Checker`) in the engineering QA package (and route deformable organic characters to quad retopology + UDIM + 32-bit EXR displacement + cross-DCC Alembic/USD `BasisCurves` groom handoff rather than triangle decimation + single-tile xatlas).

### EP-07: Stale Engineering QA Plates & `CREDITS.md` vs `audio_manifest.json` / Topology Audit Provenance Drift
- **Symptom**: Final `wireframe_macro.png` / `uv_checker_macro.png` still depict an older angular twig mesh after final Catmull-Rom spline smoothing, OR `CREDITS.md` and `cross_dcc_pipeline_report.md` list 3 CC0 audio files and stale vertex/face counts that contradict `audio_manifest.json` (2 unique stems mixed) and `botanical_assets_audit.json`.
- **Root Cause**: Refreshing final 2K beauty renders after a late geometry polish without re-rendering `--mode qa_plates`, and transcribing asset counts or audio credits from memory/intent rather than reading `audio_manifest.json` and `*_audit.json` verbatim; plus `o3d audio mix` ignoring `local_path` / `asset_id + provider_hint` pinning (now fixed in `o3d/audio/sfx_library.py`).
- **Mandatory Fix**:
  - Always re-render `wireframe*.png` and `uv_checker*.png` **after** the final geometry edit to `.blend` and stage them directly under `deliverables/qa_plates/`.
  - Before dispatching final read-only `o3d-supervisor`, reconcile `CREDITS.md` and the technical report **verbatim** against `deliverables/audio_manifest.json` and `work/*_audit.json` (zero hand-typed count guesses; mark any auditioned-but-unused audio stems explicitly). When producing iterative post-grade or breakdown variants while preserving an earlier baseline deliverable, output to a separate subfolder (`deliverables/<variant>/`) and assert `size + mtime` immutability on preserved baseline files at script exit.
  - For large Geometry Nodes scenes (`> 2,000` instances), `bridges/blender/audit_scene.py` automatically switches diagnostic passes from EEVEE to fast Cycles GPU (`16 spp` + GPU OIDN) so QA plates render cleanly in seconds without hanging.

### EP-08: Broken Headless Engine Bypass, License Boundary Violation & Unconsumed Upstream Artifacts
- **Symptom**: (1) An external engine marked `ready` purely by file-existence check (e.g. headless `Material Maker` crashing with `rc=3221225477`) fails mid-production and gets silently bypassed by an unlogged Python/Blender workaround; (2) `o3d route` schedules USD/ABC/FBX export or Karma render on `Houdini Apprentice`, causing unexpected license blocks/watermarks; (3) an upstream engine writes `.obj`/`.vdb`/`.step`/`.json` files on disk to check a box, but the final Blender assembly script never actually loads or consumes them.
- **Root Cause**: Checking only executable existence in `o3d doctor`, ignoring license-tier capability boundaries in `registry.py`, and lacking a post-assembly audit comparing `route.json` (`engine_division_table`) against actual upstream outputs and downstream script references.
- **Mandatory Fix**:
  - Run `o3d doctor --smoke` (cached 24h TTL under `<O3D_HOME>/cache/engine_smoke.json`) so headless-crashing tools are tagged `status: "smoke_failed"` and disqualified before routing, and `Houdini Apprentice` automatically strips blocked capabilities (`solaris_karma_usd`, `usd_export`, `abc_export`, `fbx_export`, `karma_render`) while retaining watermark-free `HeightField / OpenVDB / OBJ / JSON / Vellum / POP`.
  - Enforce **Tiered Anti-Silent-Fallback**: primary engine failure = **hard-stop & ask user** (`user_approved_fallback: true`); supporting tool failure = verified alternative allowed ONLY with structured `fallback_to` + `fallback_reason` in `work/upstream_manifest.json` and explicit disclosure in the technical report.
  - Run `o3d audit --route-json ./work/route.json --artifact-manifest ./work/upstream_manifest.json --scene-scripts <assembly.py> --json` prior to final render to hard-fail silent engine bypasses, unapproved primary downgrades, and generated-but-unconsumed upstream artifacts.

### EP-09: Varying-Topology OBJ Velocity Motion Blur, Unpersisted Audit Receipts & E-Core CPU OIDN Bottleneck
- **Symptom**: (1) Houdini Apprentice FLIP sequences exported as per-frame `.obj` + `"velocity"` render airborne splash droplets as static spheres (or streak 90° sideways / 3× too long if OBJ `+90° X` rotation wasn't baked or slow-mo `timescale` wasn't applied); (2) pinning Blender to E-cores (`--silent-ecores`) stalls at `~40+ s/frame` when `denoising_use_gpu = False`; (3) standalone `o3d audit --exr / --audio / --temporal / --route-json` checks run to stdout only without persisting JSON receipts, leaving read-only `o3d-supervisor` unable to verify claims on disk; (4) audio cues (e.g. overflow trickle) fire seconds before the actual physical simulation event frame.
- **Root Cause**: (1) Cycles ignores custom `"velocity"` on frame-swapped static OBJs, and Blender 5.3 removed `mod[socket_id]` ID-properties on Geometry Nodes modifiers; (2) CPU OIDN on throttled E-cores; (3) omitting `--out-json`; (4) leaving stale cue timestamps after re-simulating physics.
- **Mandatory Fix**:
  - Bake Houdini OBJ `+90° X` rotation into vertices (`transform_apply(rotation=True, scale=True)`), bind `"velocity"` (`_compat.bind_velocity_attribute`), and attach **`_compat.add_velocity_deform_motion_blur(obj, frame_index, fps=24.0, velocity_scale=timescale)`** (uses `GeometryNodeInputSceneTime` — zero `mod[socket_id]` breakage!) on BOTH fluid meshes and 7-float `subdivisions=2` spray droplets.
  - Configure quiet local renders via **`_compat.configure_quiet_gpu_cycles(scene, ecores=4, use_gpu_denoising=True)`** alongside `o3d.run_queue --silent-ecores 4`, stamp Blender 5.x EXRs via `stamp_multilayer_exr_metadata(...)`, sync audio cue `time_s` verbatim against `sim_metrics.json` event frames (`|delta| <= 0.25 s`), and ALWAYS pass **`--out-json work/audit_<gate>.json`** on every standalone `o3d audit` check so read-only `o3d-supervisor` can verify every gate on disk!


- **VP-17 — Refractive Emitter Shadow-Blocking & Homogeneous Volumetric Fog Hygiene**:
  - **Symptom**: Point/spot lights placed inside a refractive glass/crystal housing cast almost no radial volumetric god rays (shadow rays blocked when `caustics_refractive = False`), OR enclosing heterogeneous (`Position`-driven) volume cubes wash the entire frame into milky haze while multiplying render times 6–10×.
  - **Fix**: Set `visible_shadow = False` on translucent emitter housings that surround an internal volumetric light source so only solid structural occluders slice the rays; use **homogeneous constant-density** `Principled Volume` (analytical Cycles sampling) for architectural/environmental mist; and disable `visible_volume_scatter = False` on secondary fill/rim/flash lights so only designated volumetric key lights scatter into the air domain. Disable empty `use_pass_volume_indirect = False` whenever `volume_bounces == 0`.

- **VP-18 — Surface-Snapped Micro-Attachments & True Optical Particle Motion Blur**:
  - **Symptom**: Procedurally scattered micro-attachments (droplets, fasteners, foliage tufts, debris) hover detached in mid-air at 100% macro zoom when placed by naive polar/bounding-box coordinates, OR static 3D tapered cone/prism "rain needles" read as rigid solid pins crossing close-up lenses, OR unkeyframed `GeometryNodeInputSceneTime` modifiers fail to trigger Cycles sub-frame deformation motion blur on frame-swapped varying-topology OBJs.
  - **Fix**: Project every surface attachment onto actual mesh faces via `_compat.snap_points_to_mesh_surface(...)` (`closest_point_on_mesh`); build large droplet/particle clouds in O(1) via `_compat.build_spheres_mesh_numpy(...)` instead of O(N²) `bmesh.ops` loops; and drive Cycles sub-frame velocity streaking via `_compat.add_velocity_deform_motion_blur(..., mode="shapekey")` (keyframed `Basis` + `VelShift` across `frame-1 .. frame+1` LINEAR) with a lens near-clip guard.

- **VP-19 — Aerial Volumetric Beam Cutoff, Beacon Scatter Washout & Near-Shore Fresnel Water Ovals**:
  - **Symptom**: (1) Volumetric vehicle headlight cones look dramatic at ground chase level (`h < 3 m`) but turn into awkward floating white "fingers" from high aerial crane angles (`h > 10 m`); (2) roadside warning beacon point lights wash dark night mist into milky blobs; (3) high-coat/roughness bay water generates distracting bright ovals near coastal foreground shorelines.
  - **Fix**: Fade volumetric headlight cone `BeamGain` smoothly to `0.0` above `h_cam = 10 m` while ramping real Light-Linked physical road spotlights (`HL_Spot` + `HL_HighBeam`) so the wet highway displays a crisp 60–90 m illuminated road carpet; set `visible_volume_scatter = False` on secondary roadside beacons; and drop near-shore water roughness/coat cleanly to eliminate oval reflection artifacts.

- **VP-20 — AE 32-bit Linear Offset Fog Washout, Grain Preview Box & Over-Glowed Wireframe Blowout**:
  - **Symptom**: (1) Adding even `+0.005` to `ADBE Exposure2` Offset in 32-bit linear After Effects lifts dark night floors to milky `0.18–0.22` grey; (2) `VISINF Grain Implant` renders a stark white preview box over every frame when left at default `Viewing Mode = 1`; (3) applying low-threshold (`< 170`) or high-intensity (`> 0.35`) `ADBE Glo2` to dense glowing wireframe or isolated Houdini particle passes blows fine mesh/spray detail into solid white blobs; (4) thick glowing neon laser wipe bars look cheap/template-like on VFX breakdowns.
  - **Fix**: Keep `ADBE Exposure2-0004` (`Offset`) strictly `0.0` and open shadows via `Gamma` (`1.03–1.09`) + `Lumetri Shadows`; set `VISINF Grain Implant-0021 = 3` (Final Output) & `0028 = 0`; use `ADBE Glo2` thresholds `205–225` for final cinema plates and `230–238` (`intensity 0.10–0.15`) for glowing wireframe/VFX passes; and use clean zero-glow `2px` matte silver-white hairline dividers for breakdown wipes. Always inspect 4–6 rendered keyframes via `read_file` before committing to full-sequence `aerender`.
