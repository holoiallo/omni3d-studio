# Universal 3D Production Methodology (Foundational 6 Pillars)

Cross-domain foundational engineering methodology distilled from end-to-end hero stress tests spanning opposite extremes of 3D production:
- **Precision Mechanical Macro (`D1 / D6`)**: *Heart of Tourbillon* (`《陀飞轮之心》`) — 33 OpenCASCADE BREP parts (`Build123d`), exact involute planetary/escapement gear meshing (`0.000000` phase error), 3 distinct anisotropic metals + deep-absorption ruby, `ACEScg -> AgX`, Multi-Layer EXR (`Beauty / Specular / Diffuse / Z-Depth`), 21,600 vph spatial CC0 watch audio.
- **Heavy Physics Destruction & Volumetric VFX (`D4 / D1`)**: *Collapse of the Ancient Roman Column* (`《古柱崩塌》`) — carved 20-flute Roman Corinthian column (`Houdini 22`), invertible 3D-noise rough fracture, 3-tier Bullet RBD (`9.78% / 30.43% / 59.78%`) + 1,500 fine 1.6–8.4 cm gravel spray + coupled `0.042 m` OpenVDB Pyro dust sharing a unified `sim_time(f)` `0.3×` slow-mo curve & collider, Multi-Layer EXR (`Beauty / Volume / MotionVector / Cryptomatte`), time-warped CC0 masonry/gravel audio.

Apply these **6 universal laws** across ALL 7 Omni3D Studio domains (`D1–D7`).

---

## Pillar 1 — Physical-Math Determinism First, Look-Dev Second ("先守恒后美观")

Never attempt to hide broken geometry, drifted kinematics, mismatched axes, or uncoupled simulation caches in shading or compositing.

1. **Machine-Readable Truth Tables Before Scene Assembly**:
   - Export explicit upstream truth artifacts (`work/spec.json`, `work/master.usda`, and domain-specific curves such as `work/sim_time_curve.json` or `work/gear_kinematics.json`) before writing a single Blender shading line.
   - Verify mathematical invariants with zero-token scripts first: `trimesh` watertight/manifold (`non_manifold = 0`), kinematic gear center distances & phase alignment, and `o3d audit --sim-cache-dir` (`max_duplicate_run == 1`).
2. **Cross-Engine Axis & Rotation Baking Law**:
   - Blender 5.x `bpy.ops.wm.obj_import(..., up_axis='Y')` applies the Houdini `+Y → +Z` conversion to the **Object transform**, NOT mesh vertices. Keyframing `obj.rotation_quaternion` immediately overwrites that `+90° X` object rotation and lays animated bodies sideways!
   - **Rule**: Always route OBJ imports through `_compat.import_obj_baked(...)` (or call `bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)` immediately after import), and pass `forward_axis='Y', up_axis='Z'` for Z-up `Build123d`/`trimesh` exports.
3. **Intact-to-Fractured Visibility Swap**:
   - For destruction shots that begin intact (`Frames 1..N-1`) and fracture on `Frame N`, render the single watertight intact hero mesh on `1..N-1` and swap in fractured shards + fine gravel on `N..end` (`hide_viewport` / `hide_render` keyframes). This guarantees `0.0 mm` pre-impact crack seams and `0` Frame-1 interpenetrations in `o3d audit`.

---

## Pillar 2 — Multi-Scale Visual Hierarchy & Material Polarity ("三级尺度与双极材质")

Photorealism breaks down whenever geometry collapses to a single middle scale or opposing materials blur into uniform grey.

1. **Mandatory 3-Tier Scale Budget**:
   - **Macro Hero Silhouette (~10% count / ~65–75% visual mass)**: Recognizable structural forms (main watch barrel/tourbillon cage, monumental fluted column drums & capital).
   - **Medium Structural Rhythm (~30% count)**: Secondary gear trains/bridges, angular fractured slabs, architectural arcade rhythm.
   - **Micro-Scale Sparkle & Debris (~60% count + particle pass)**: Precision `45°` engineering bevels catching rim highlights + floating dust motes (macro), OR `1.5–8.5 cm` fine gravel/splinter spray coupled to the primary solver (destruction). Never rely solely on Voronoi chunks whose smallest diagonal is `> 20 cm`.
2. **Explicit Material Polarity Separation**:
   - Declare contrasting optical polarities up front (e.g., brushed steel vs chamfered brass vs cobalt blued steel; dark mossy weathered exterior `luma 0.08–0.18` vs rough chiseled mid-light limestone interior `luma 0.34–0.42`).
   - Never rely on flat planar Voronoi cuts for fractured rock/concrete: use **Invertible 3D-Noise Space Warp → Voronoi Fracture → Bricker Interior Subdivision → Fixed-Point Inverse Warp** so exterior carved surfaces remain 100% untouched while interior cut faces become craggy, interlocking rough rock.

---

## Pillar 3 — Lighting Chiaroscuro & Volumetric Cost-Quality Pareto ("光影反差与体积效率帕累托")

1. **Kill Ambient Washout Before Tuning Shaders**:
   - Measure `contrast_p95_p05` and `true_black_pct` against 2D Style Frames via `o3d audit --compare-ref`.
   - Keep world HDRI ambient restrained (`0.004–0.05` for dark studio macro; `0.18–0.36` for moody exterior daylight) and let tight directional raking sun/spot lights (`15–22°` elevation or `24–30°` spot cones) carve deep shadow relief and specular bevel separation.
   - Beware macro inverse-square blowout ($1/d^2$ at `0.15–0.35 m`): scale macro area/spot energies down dramatically (`1–5 W`).
2. **Avoid the Optically Thick "Marshmallow VDB" Trap**:
   - Over-emitting Pyro density (`> 5`) × high shader multiplier (`> 3`) × `volume_bounces = 4` × tiny `step_rate` creates BOTH opaque marshmallow blobs that hide hero geometry AND a `15–25×` render-time explosion (`170 s/f → 6 s/f`).
   - **Pareto Sweet Spot**: Use high-frequency Pyro shredding (`turbulence >= 2.5`, `disturbance >= 2.5`, `voxel_size 0.035–0.055 m`), modulate Cycles `Principled Volume` density with **dual-octave 3D fractal noise erosion** capped at moderate density (`<= 4.5`), use `volume_bounces = 2–3` + `volume_step_rate = 0.65–1.1`, and use native Cycles **`Mist` pass** (not giant intersecting fog cubes!) for zero-interpenetration distant aerial perspective.

---

## Pillar 4 — Single-Pass Unified EXR + Engineering QA Plates ("单趟合一 EXR 与工程排查图")

1. **Single-Pass Gated EXR Output & Audit Overwrite Immunity (`EP-06`)**:
   - Wire Blender 5.3 `CompositorNodeOutputFile` (`media_type='MULTI_LAYER_IMAGE'`, `file_format='OPEN_EXR_MULTILAYER'`, `color_depth='32'`) inside the main render pass, keeping **`exr_node.mute = True` whenever saving `.blend`** and unmuting strictly inside the target render loop with per-frame/per-camera `file_name`.
   - `bridges/blender/audit_scene.py` automatically mutes all compositor `OUTPUT_FILE` nodes during headless EEVEE diagnostic passes (`640×360` / `1280×720`) so `o3d audit` can NEVER silently clobber a production EXR.
   - Multiply Cycles raw `Diffuse Direct/Indirect` by `Diffuse Color` and `Glossy Direct/Indirect` by `Glossy Color` so Multi-Layer EXR passes stay physically additive with zero `> 60.0` irradiance spikes.
   - Always validate every delivered EXR **after** all `.blend` audits with **`o3d audit --exr <aov.exr> --expect-layers ... --match-image <beauty.png> --require-camera`** to guarantee 100% `(width, height)` parity and active camera metadata.
2. **Mandatory Engineering QA Plates & Organic Deformable Character Branch**:
   - Every `o3d audit <scene.blend>` now emits **`passes/wireframe.png` (`Wireframe on Shaded`)** and **`passes/uv_checker.png` (`UV Checker`)** by default so topology edge-loop flow and UV distortion are directly inspectable by humans and `o3d-supervisor`.
   - For deformable organic characters/creatures (`organic_character_deformable`), route to **quad retopology** (Houdini `quadremesh` / Blender `QuadriFlow` with facial eye/mouth/ear loops) + **UDIM + 32-bit EXR displacement** + **cross-DCC Alembic/USD `BasisCurves` groom handoff** + **4-part macro eyes (iris + cornea + Tear Meniscus Mesh + pinpoint catchlight)** + **backlit thin-skin ear SSS masks** (`VP-13`).
3. **Blender 5.3 Pass Hygiene**:
   - Volume passes live on `view_layer.cycles.use_pass_volume_direct/indirect` (use `_compat.enable_cycles_volume_passes(vl)`).
   - Cycles `Vector` (`MotionVector`) requires `scene.render.use_motion_blur = False`.
   - Use `vl.pass_cryptomatte_depth = 4` (`CryptoObject00` + `CryptoObject01`) so clean single-hero frames never emit empty `CryptoObject02` subimages.
   - Ensure pre-impact keyframes still carry subtle physical air/haze or optical floor motion when `Volume` / `MotionVector` EXRs are required on pre-action frames.

---

## Pillar 5 — Data-Locality Compute Routing & Silent Local E-Core Execution ("静音混算与数据局部性")

1. **Data-Locality Local vs Cloud Decision Rule**:
   - Before offloading Blender sequences to cloud GPU workers (`colab` / `kaggle`), check whether the `.blend` references **non-packable external simulation caches** (e.g., animated `.vdb` or `.abc` sequences > `500 MB` that `bpy.ops.file.pack_all()` cannot embed).
   - If local RTX GPU + silent CPU mode completes the full sequence in `< 35 min` AND external caches exceed `500 MB`, **local silent GPU rendering** is faster and eliminates missing-volume/path-mount risks. Use hybrid cloud rendering when `.blend` is self-contained (or caches are lightweight) and frame count/render time is large (`> 40 min` local).
2. **Native Whisper-Quiet Local Rendering (`o3d.run_queue --silent-ecores`)**:
   - Never run full-CPU-core denoising/BVH builds that spin fans to maximum when the user requests quiet rendering. Use **`python -m o3d.run_queue blender --silent-ecores 4 -- ...`** (or `run(..., silent_ecores=4, below_normal=True)`), combined with Cycles OptiX GPU + GPU OIDN (`_compat.set_cycles_gpu_denoising(scene, True)`) and `scene.render.threads = 4`.

---

## Pillar 6 — Anti-AAC-Overshoot Audio Mastering & Closed-Loop Read-Only Gates ("防过冲音频与闭环只读双检")

1. **High-Crest Audio Anti-Overshoot Chain**:
   - High-crest transients (watch escapement ticks, stone fractures) hard-clipped at `-1.0 dBFS` generate ultrasonic harmonics that overshoot to `0.0 dBFS` after FFmpeg AAC MDCT encoding, failing `o3d audit --audio` (`peak <= -0.2 dBFS`).
   - Always use smooth `tanh` soft-knee limiting + post-limiter `14.8 kHz` zero-phase Butterworth anti-aliasing low-pass + `-1.35 dBFS` ceiling (now built directly into `o3d.audio.spatial_foley.normalize_lufs`).
   - For slow-motion shots (`sim_time(f)`), apply matching **varispeed resampling** (`0.42–0.58×` rate during `0.3×` visual slow-mo) to real auditioned CC0 Foley stems so sound tempo tracks physical time dilation seamlessly.
2. **Two-Gate Physically Read-Only `o3d-supervisor` Loop**:
   - **Gate 1 (Gate-V Pre-Full-Render)**: 2D Style Frames → 720p keyframes + `o3d audit --compare-ref` → read-only `o3d-supervisor` 5-Dimension Delta JSON → iterate until `READY_FOR_FINAL_RENDER` → 4-frame target-res `o3d audit --temporal` + sample `o3d audit --exr`.
   - **Gate 2 (Final Delivery Sign-Off)**: Direct multimodal watch/listen of final muxed `.mp4` + all EXR/temporal/audio/VDB/blend/USD receipts + code-vs-claim honesty check by read-only `o3d-supervisor` → `APPROVED FOR DELIVERY`.
