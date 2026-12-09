# Domain D5 — Motion Graphics, Kinetic 3D & Stylized NPR

Procedural motion graphics, beat-synced timing, Geometry Nodes effectors, and stylized non-photorealistic rendering (NPR) workflows in Omni3D Studio.

---

## 1. Procedural Motion Graphics Stack (`kit_geonodes.blend`)

- **Cloner Arrays (`O3D_GN_MoGraphCloner`)**: Build rhythmic linear, radial, and grid assemblies with parametric `Count`, `Step Offset`, `Step Rotation`, and `Scale Taper`. Keep base elements instanced so hundreds of kinetic modules animate at interactive frame rates.
- **Spring & Wave Effectors (`O3D_GN_SpringEffector`)**: Drive overshoot and secondary bounce analytically via damped harmonic envelopes `A * exp(-damping * t) * sin(freq * t + phase)` rather than hand-keying dozens of redundant bounce curves.
- **Audio / Beat Synchronization**: Lock shot beats to exact frame numbers derived from BPM (`frames_per_beat = fps * 60.0 / bpm`). Land hero visual impacts `0` to `1` frame *before* transient peaks so perceived audio-visual sync feels snappy rather than sluggish.

---

## 2. Kinetic Motion Curve Grammar

Avoid default symmetrical Bezier ease-in/out on every cut — it produces sluggish "PowerPoint" motion. Use intentional velocity profiles:

| Motion Archetype | Velocity Shape | Typical Duration (24/30 fps) | Use Case |
|---|---|---|---|
| **Whip / Snap Arrival** | Fast launch -> long cushioned decel (`cubic-out` / `expo-out`) | `8 - 14 frames` | Title reveals, UI cards, product hero swaps |
| **Elastic Overshoot** | Fast arrival -> `6-10%` overshoot -> damped settle | `14 - 22 frames` | Playful logos, mechanical switches, cloner pops |
| **Percussive Cut** | Hard impulse + `180-deg` shutter blur (`shutter = 0.5`) | `3 - 6 frames` | Beat-synced fast-cut promos, transition wipes |
| **Continuous Drift** | Steady non-zero velocity (`linear` or gentle S-curve) | Full shot | Ambient floating typography, camera parallax |

---

## 3. Stylized NPR & Anime/Graphic Shading (`O3D_Mat_NPR_Halftone`)

- **EEVEE Shader-to-RGB Pipeline**: Use `BLENDER_EEVEE` (`_compat.set_eevee_engine`) with `ShaderNodeDiffuse` -> `ShaderNodeShaderToRGB` -> `CONSTANT` `ColorRamp` for crisp cel-shaded shadow bands. Note: `ShaderNodeShaderToRGB` is EEVEE-only (Cycles renders it black).
- **Screen-Space Halftone & Hatching**: Modulate shadow thresholds with `TexCoord.Window` Voronoi/Wave grids (`O3D_Mat_NPR_Halftone`) so comic halftone dots remain crisp and size-consistent across camera zooms.
- **Outlines (Line Art & Inverted Hull)**:
  - **Grease Pencil Line Art Modifier**: Best for architectural/mecha contour + crease lines with per-camera occlusion and thickness tapering.
  - **Inverted Hull (Solidify `Flip Normals` + `Backface Culling`)**: Fast, rock-solid silhouette ink borders for stylized characters and 3D typography.
- **Color Management for NPR**: When exact brand hex codes or Japanese anime (`popreq` / *Hurray!* / `MToon 1.0`) palettes are required, lock `scene.view_settings.view_transform = 'Standard'` (`AgX` desaturates luminous highlights and cobalt/indigo anime shadows into grey).

---

## 4. Japanese Theatrical Anime NPR (`Hurray!` / `Popreq` / `ShadowThresholdMap` SDF / AE 32-Bit Satsuei)

- **Hurray! (`ぽぷりか`) Flat-Illustration Style Base (`bridges/blender/npr_hurray_style.py`)**: Scene-agnostic subtractive 2-tone (`Diffuse -> ShaderToRGB -> Constant Ramp -> Emission 1.0`, `Standard` view transform) + `Head_Normal_Proxy` spherical face normals (masked off mouth/eyes) + Color-Trace outlines + `Grease Pencil v3` `#B8C4D4` crease lines + `24fps BEZIER` camera × `12fps CONSTANT` (`2s`) character holds + `1s` crisp snap blinks.
- **16-Bit Anime Face SDF Shadow Maps (`ShadowThresholdMap.exe` / `o3d npr face-sdf`)**: Generates smooth 16-bit cheek S-curve + nose-wedge shadow threshold maps (`bridges/blender/npr_face_sdf.py`) eliminating harsh polygonal chin/cheek shadows under side lighting.
- **Open-Source VRM + MToon 1.0 Stack**: Powered by `saturday06/VRM-Addon-for-Blender` (`<O3D_HOME>/tools/blender_addons/vrm_addon_unpacked`) and CC0 `.vrm` rigged bases (`<O3D_HOME>/hub-cache/vrm_cc0/`) (`bridges/blender/npr_popreq_anime.py`).
- **AE 2026 32-Bit Multi-Pass Satsuei (`VP-21`) & Open-Source Fallback**:
  1. Export anti-aliased `MaskRGB` (`R`=Hero, `G`=Highlight-Protected Props, `B`=Lights/Sky, auto-hiding translucent billboards/beams/glass) + 16-bit `DepthMist` (world bg=`1.0` infinity) via `bridges/blender/export_satsuei_mattes.py` (`o3d npr satsuei-mattes`).
  2. Assemble 32-bit `Rec.709` linear `.aep` via `o3d engines recipe run ae_anime_satsuei_multipass` (`bridges/after_effects/ae_finishing_bridge.jsx`: `PurgeTarget.ALL_CACHES`, `G`-matte highlight recovery `-22..-34`, horizon-ramped `DepthMist`, 3-tier B-matte Deep Glow `174..192`, off-screen `CC Light Rays`, Hero Light-Wrap `パラ`, Preserve-Luminosity Color Balance) → export **lossless TIFF sequence** via `aerender` → FFmpeg explicit `BT.709` H.264 (never direct 32-bit ProRes `.mov`).
  3. When commercial After Effects is absent, run `o3d comp satsuei-grade` (open-source 32-bit linear-light NumPy/PIL dual-radius bloom + light-wrap + split-toning + micro-CA + 35mm grain).

## 5. Empirical Data-Driven NPR Character Motion, Facial Acting & 3-Tier Physics Routing

- **Body & Hand Motion Routing (Eliminated: `MoMask`, Legacy OpenMMLab `SMPLer-X-B32`, `Rokoko UI`, Heuristic Vector-Aim)**:
  - **High-Dynamic Spins / Acrobatics / Strict Ego Left-Right Prompts**: Route to **`HY-Motion-1.0 (1.0B)`** (`hy_motion`, `9.4/10` empirical score, `~8.5s` local inference, zero spin self-occlusion) + contextual finger preset.
  - **Subtle Acting / Camera-Staged Performance / 30-Finger Gestures (Wave, Point, Peace Sign, Grip, Complex Spin-Jump Combos)**: Render a `38mm / -4.85m` neutral plate of the **exact target 3D NPR character** -> First-Frame I2V -> **2026 SOTA `YOLO26m + Meta SAM 3D Body DINOv3 + FlowHMR (0.46B GRPO)` + `WiLoR` 30-Joint Hands (`flowhmr_sam3d_wilor_v3`, `9.8/10` empirical score, `19 mm` raw P85 grounding vs `GVHMR` `217 mm`, `~70 s/240f`)** bridged via `bridges/ai3d/flowhmr_wilor_to_omni3d.py` (WiLoR hands synced into SMPL-space before FK) -> Analytical World-Space 52J `SO(3)` retargeting (`arm.location` world root translation). Keep `gvhmr_smplestx_wilor_v2` as fallback only when `flowhmr` weights are absent.
- **High-Precision Hair/Hand/Ear Collision (`Tier 3B: libuipc GPU CUDA 192Hz`)**: For hand-in-hair / hair-tuck behind ear / wind-blown multi-strand bob contact, run `o3d npr hair-sim` (full Stages A+B+C via `bridges/blender/npr_secondary_phys.py` + `bridges/physics/uipc_hair_solver.py` in `<O3D_HOME>/venv-cuda` or `venv-uipc`) with adaptive head-bbox `z_pin`, `cKDTree` `t=0` tri-edge clearance, Bishop-Frame 3D hair-tube reconstruction, non-stacking `max()` wind envelopes, and `p99.5_accel <= 2.2 mm/f²` zero-jitter gating.
- **NPR Anime Facial Expression Routing**:
  - Extract 68-pt anime facial landmarks + dark-iris centroid gaze (`HumanArt YOLOX-M + RTMW3D-X`), self-calibrated on Frame `0..3` with a **`w_ratio >= 0.995`** smile-vs-O-gasp gate and crescent `eye_smile` routing.
  - Always pass raw mocap through **`Popreq 2s` Limited-Animation Stylization** (`2-frame` stepped holds on brows/mouth + crisp `1s` snap blinks + orthogonal vowel cleanup) and sync all multi-layer face meshes (`Face + Outline + Tongue`).
- **Mandatory Stage 2.5 `PhysContact-IK` Physics Grounding**:
  - Never deliver raw kinematic `Pelvis` translation on jumps or spins. Apply piecewise pre/post-flight floor detrending, Newtonian ballistic parabola (`g_eff ≈ 9.81 m/s²`), 2nd-order spring-damper touchdown pelvis squat, and closed-form **2-Bone Analytical Leg IK + XY Foot-Lock (`0.0 mm` sole contact, `< 2 mm` skate)**; escalate external obstacle/knockdown collisions to `MuJoCo` / `Genesis` and wide-stance short skirts (`> 75°`) to `~160-face` proxy Cloth / SpringBone physics.

---

## 6. MoGraph & NPR QC Checklist

- [ ] Zero static "dead air" holds longer than `1.5 s` without secondary parallax, camera drift, or animated shader detail?
- [ ] Typography beveled (`>= 1-2 mm`) with clean remeshed/extruded geometry so specular edges catch light cleanly?
- [ ] All `ShaderNodeShaderToRGB` materials explicitly rendered with `BLENDER_EEVEE` (never accidentally sent to Cycles)?
