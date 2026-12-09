# Domain D3 — Characters, Rigging, Groom & Motion Performance

Production pipeline standards for stylized and realistic characters, Rigify rigging under Blender 5.x, skin shading, and believable motion timing.

---

## 1. Anatomical Scale, Rest Pose & Topology Rules

- **Canonical Rest Pose**: Export and rig characters in a clean **A-Pose** (arms angled `30-45 deg` below horizontal, palms facing inward/down, slight natural bend at elbows and knees to give IK solvers an unambiguous pole hint). Avoid rigid 90-deg T-poses that cause severe shoulder pinching when arms lower.
- **Metric Proportions**: Adult character stands `1.65 - 1.85 m` tall with feet planted flat at `Z = 0`, facing `-Y` (Blender front view), origin at `(0, 0, 0)` between ankles.
- **Deformation Loops**: Concentrate clean concentric quad edge loops around eyes, mouth, nasolabial folds, shoulders, elbows, wrists, hips, knees, and fingers (`>= 3` loops per bending joint). Zero poles (`> 5` edges) directly on bending creases.

---

## 2. Rigify & Armature Discipline in Blender 5.x

- **Explicit Enable Under `--factory-startup`**: Always invoke `_compat.enable_addon_safe("rigify")` before calling `bpy.ops.object.armature_human_metarig_add()` or `bpy.ops.pose.rigify_generate()`.
- **Clean Transforms Before Binding**: Both character mesh and metarig MUST have `Scale = (1, 1, 1)` and `Rotation = (0, 0, 0)` applied prior to `parent_set(type='ARMATURE_AUTO')`.
- **Weight Sanity**: Limit bone influences per vertex to `<= 4` (`limit_total(limit=4)`) and normalize weights (`normalize_all()`) for clean glTF/FBX/WebGPU skinning compatibility.
- **Corrective Shape Keys**: Drive shoulder, elbow, and hip volume preservation with bone-rotation drivers or dual-quaternion skinning (`use_deform_preserve_volume = True`) in Cycles/EEVEE renders.

---

## 3. Character Shading (`O3D_Mat_SkinSSS`) & Eyes

- **Subsurface Scattering**: Never shade skin with flat diffuse. Start from `O3D_Mat_SkinSSS` (`Subsurface Weight = 0.8-0.9`, `Subsurface Scale = 0.010-0.015 m`, `Subsurface Radius = (1.0, 0.35, 0.18)` so red scatters deepest at ears/nostrils, `Subsurface IOR = 1.4`).
- **Dual Specular / Micro-Pore Response**: Pair primary specular (`Roughness = 0.35-0.45`) with subtle oil-sheen coat (`Coat Weight = 0.08-0.18`, `Coat Roughness = 0.25`) and fine bump (`Distance = 0.001 m`).
- **Cornea & Catchlights**: Model eye cornea as a separate glossy refractive shell (`IOR = 1.376`, `Roughness = 0.01`) over a concave iris. Every portrait key light MUST place a clear specular catchlight in the upper-outer quadrant of the eye.

---

## 4. Motion Performance & Retargeting Principles

- **Weight & Center of Gravity**: Keep the pelvis/COM shifted cleanly over the planted support foot during walks and turns. Never float feet or slide planted toes (`foot-skate` check `< 5 mm` drift during stance phase).
- **Anticipation, Overlap & Follow-Through**: Offset secondary motion (head, hair, coat tails, hands) by `2-5` frames behind torso acceleration. Avoid synchronized robotic keyframes where all limbs start and stop on the same frame.
- **Contact & Gaze**: Lock eye-look target empties smoothly; characters blink every `3-5 s` (`4-6` frames duration) with subtle saccadic eye darts rather than dead stares.
- **Blender 5.3 Layered Action FCurves**: Always use `_compat.iter_action_fcurves(action)` / `_compat.set_fcurve_interpolation(...)` when tuning spline easing or constant switches on Rigify poses and facial shape keys (`action.fcurves` moved to layered `layers -> strips -> channelbags -> fcurves` in Blender 5.x).

---

## 5. Dynamic Cloth, Garment Inertia & Joint-Deformation QA Rules

- **Strict Modifier Stack Order**: On every simulated garment (cloak, scarf, tunic skirt, ribbon), keep **`Armature` BEFORE `Cloth` BEFORE `Subdivision Surface` / `Solidify`**, and bind a smooth painted **`Pin Group`** vertex group at the collar/shoulders/waist (`stiffness = 1.0` at pinned seams fading smoothly to `0.0` into free-hanging fabric) so cloth follows character translation/turning without tearing away from the body.
- **Zero Body Poke-Through Collision Setup**: Add a `Collision` modifier to the deformed character body mesh (after `Armature`) with `thickness_outer = 0.008–0.012 m`, `damping = 0.25–0.40`, `cloth_friction = 12–25`; on the `Cloth` modifier enable `use_collision = True` (`distance_min = 0.006–0.010 m`) AND `use_self_collision = True` (`self_distance_min = 0.005 m`), `quality >= 8`, `collision_settings.collision_quality >= 4`.
- **Preroll Settle & Inertia Follow-Through**: Start cloth simulation `15–20` preroll frames before Frame 1 (`frame_start = -15` or shift action start to Frame 16) so garments drape naturally under gravity prior to launch; on sharp turns, sprints, and sudden stops/look-backs, verify genuine **2–6 frame aerodynamic trail & forward-swing overshoot** (and bake cloth point cache via `bpy.ops.ptcache.bake_all(bake=True)` before headless multi-frame rendering so every frame evaluates deterministically!).
- **Facial Expression Shape Keys & Joint QA Plates**: Drive brow furrow, eye squint/blink, nostril flare, and mouth breath/parting via named Shape Keys (`Basis` + expressive targets) keyed with asymmetric timing during sprint → brake → look-back; always include **close-up quad `wireframe.png`** over bent shoulder/elbow/knee joints and **stance foot-lock telemetry (`< 5 mm` foot-slide)** in the QA package.

---

## 6. Empirical Motion/Mocap Routing & 3-Tier Physics Grounding (`o3d npr char-route`)

- **VRoid / VRM Root Translation Pitfall (`use_connect=True`)**: In VRoid 0.x/1.0 armatures (`Root -> J_Bip_C_Hips`), `use_connect=True` silently blocks local `pose.bones["J_Bip_C_Hips"].location` translation. Always drive world-space root horizontal/vertical locomotion on **`armature_obj.location`** (`bridges/blender/npr_character_motion.py`).
- **3-Tier Physics Contact Architecture**:
  1. **Tier 1 (`bridges/blender/phys_contact_ik.py` — Mandatory on All Flat/Jump/Spin Shots)**: Piecewise pre/post-flight floor detrending (eliminates `+4..12 cm` monocular `GVHMR` post-jump hover) + Newtonian ballistic parabola (`z'' = -g_eff`) + 2nd-order spring-damper touchdown pelvis squat (`5–8 cm`) + closed-form Law-of-Cosines **2-Bone Analytical Leg IK + XY Foot-Lock (`< 2 mm` skate)**.
  2. **Tier 2 (`bridges/physics/mujoco_rigid_contact.py` — Stepped/Uneven Terrain & Prop Collisions)**: Pair per-foot terrain surface height queries with `MuJoCo` (`240 Hz` elliptic friction cones in `<O3D_HOME>/venv-physics`) for rigid-body prop impacts and cascades.
  3. **Tier 3A (`bridges/blender/npr_secondary_phys.py` — Lightweight Secondary Hair, Skirt & Cape Inertia)**: Solve multi-strand hair/ribbons via `192 Hz` Symplectic Verlet with analytical Head/Neck/Shoulder/Torso capsule push-out + matrix recurrence (`0.06s`), and bind a **~160-face low-poly proxy collision cage** (`hide_render = True`) for `Blender Cloth` capes/skirts (`~3.0s` bake vs `>60s` on raw 18k-tri character meshes).
  4. **Tier 3B (`bridges/physics/uipc_hair_solver.py` + `npr_secondary_phys.run_libuipc_hair_simulation` — High-Precision `libuipc` GPU CUDA 192Hz Hair/Hand/Ear Contact)**: Escalate to isolated `<O3D_HOME>/venv-uipc` GPU CUDA Unified IPC whenever hair physically interacts with moving fingers, face, or 3D ears (e.g. hair-tuck behind ear) or requires zero-penetration full-head wind billowing. Enforce `cKDTree` 10-pass exact tri-edge `t=0` pre-flight clearance, post-CCD zero-phase Gaussian temporal smoothing + inextensible segment-length reprojection (`p99.5_accel <= 2.2 mm/f^2` zero-jitter gate), Temporally Continuous Bishop Frame 3D hair-tube reconstruction, and non-stacking `max()` dual-gust wind envelopes on short bobs.
- **2026 SOTA Video-to-3D Motion Capture Primary (`flowhmr_sam3d_wilor_v3`)**: Route expressive acting, wide-stance/jump combos, and precision 30-finger gestures to **`YOLO26m + Meta SAM 3D Body DINOv3 + FlowHMR (0.46B GRPO)`** (`<O3D_HOME>/tools/mocap_sota_2026/flowhmr/run_v2m_demo_generation.py`) bridged via **`bridges/ai3d/flowhmr_wilor_to_omni3d.py`** (+ optional 85% `WiLoR` 30-joint hand graft & native 4-ch `foot_contacts` -> `PhysContact-IK v2.0`, achieving `19 mm` raw P85 grounding — `11.4x` better than `GVHMR`'s `217 mm` — and `~70s/240f` inference). Retain `gvhmr_smplestx_wilor_v2` as fallback when `flowhmr` weights are not installed.
