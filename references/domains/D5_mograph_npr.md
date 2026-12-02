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
- **Color Management for NPR**: When exact brand hex codes or graphic poster palettes are required, test `AgX` vs `Standard` view transform carefully (`AgX` desaturates extreme emissives, which helps filmic bloom but shifts flat UI brand colors).

---

## 4. MoGraph & NPR QC Checklist

- [ ] Zero static "dead air" holds longer than `1.5 s` without secondary parallax, camera drift, or animated shader detail?
- [ ] Typography beveled (`>= 1-2 mm`) with clean remeshed/extruded geometry so specular edges catch light cleanly?
- [ ] All `ShaderNodeShaderToRGB` materials explicitly rendered with `BLENDER_EEVEE` (never accidentally sent to Cycles)?
