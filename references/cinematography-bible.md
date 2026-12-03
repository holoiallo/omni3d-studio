# Cinematography Bible — Camera, Optics, Framing & Motion Grammar

Distilled production camera reference for Omni3D Studio (`kit_cameras_lights.blend`). Every numeric preset maps directly to physical cinema sensors, lenses, and real-world metric units (`1 unit = 1 meter`).

---

## 1. Cinema Sensor Formats & Aspect Ratios

Use real physical gate dimensions with `sensor_fit = 'HORIZONTAL'` so focal length matches on-set cinematographer expectations:

| Kit Preset | Physical Format | Sensor W x H (mm) | Native Aspect | Characteristic Use |
|---|---|---|---|---|
| `O3D_Cam_ARRI_Alexa65` | 65mm Open Gate | `54.12 x 25.58` | `2.11:1` (crop `2.39:1` / `1.85:1`) | Hero product, monumental architecture, shallow DOF portrait |
| `O3D_Cam_IMAX70` | 15-perf 65/70mm | `70.41 x 52.63` | `1.43:1` | Large-scale environments, vertical grandeur, crisp wide optics |
| `O3D_Cam_Anamorphic239` | Full-Frame 2x Scope | `36.00 x 15.06` | `2.39:1` | Cinema scope with oval bokeh (`aperture_ratio = 2.0`) |
| Super 35 (3-perf) | S35 Digital | `24.89 x 14.00` | `1.78:1` | Narrative dialogue, balanced DOF, fast commercial turnaround |

**Rule of Thumb**: On 65mm sensors (`54.12 mm` width), multiply a 35mm-equivalent focal length by `1.5x` to preserve field of view (e.g., `50 mm` on Alexa 65 behaves like a `33 mm` full-frame lens with shallower background falloff).

---

## 2. Focal Length Psychology & Shot Scale Matrix

| Focal Length (35mm eq.) | Visual Effect | Best Shot Scale | Depth Compression |
|---|---|---|---|
| `18-24 mm` | Expansive space, strong foreground parallax | Establishing / Architecture / Low-angle hero | Low (exaggerated depth) |
| `35 mm` | Documentary realism, natural environment context | Full body / Walk-and-talk / Medium wide | Moderate |
| `50 mm` | Human eye neutrality, minimal facial distortion | Medium shot / Product three-quarter hero | Natural |
| `85-100 mm` | Intimate subject isolation, flattering facial geometry | Close-up / Portrait / Macro product detail | High |
| `135-200 mm` | Stacked layers, voyeuristic tension, graphic flattening | Tight detail / Compressed cityscape / Action | Extreme |

---

## 3. Depth of Field, Aperture & Focus Discipline

- **Always bind `dof.focus_object`** to a dedicated target empty (`O3D_Cam_Target`) rather than animating raw `focus_distance` floats. This guarantees focus locks onto moving subjects without drift.
- **Prevent Miniature Toy Look**: On architectural exteriors or giant machinery (> 10 m subject distance), stop down to `f/5.6 - f/11`. Reserve `f/1.4 - f/2.0` for close-ups (0.5 m - 3.0 m) where shallow focus feels optically plausible.
- **Anamorphic Bokeh**: Set `cam.dof.aperture_ratio = 2.0` and `aperture_blades = 7` or `9` for authentic vertical-oval highlights.
- **Clip Planes**: Keep `clip_start >= 0.05 m` and `clip_end <= 2000 m` for studio/interior scenes (raise `clip_start` to `0.2 m` for 10 km terrain worlds) to prevent 24-bit Z-buffer fighting.

---

## 4. Framing, Blocking & Screen-Direction Rules

1. **180-Degree Axis of Action**: Never cross the line connecting two interacting subjects on consecutive cuts unless the camera visibly tracks across the line or inserts a neutral cutaway.
2. **Rule of Thirds & Leading Room**: Place eye lines along the upper third (`y = 0.62-0.67`). Leave breathing space in the direction a character looks or a vehicle travels.
3. **Foreground / Midground / Background (3-Plane Depth)**: Anchor every hero establishing frame with a dark or soft-focused foreground silhouette framing the lit midground subject against an atmospheric background.
4. **Eye-Level Discipline**:
   - Heroic / monumental: camera `0.3-0.6 m` below subject center, gentle upward tilt (`5-12 deg`).
   - Objective / luxury product: lens axis aligned with vertical geometric center (`0 deg` pitch) to preserve strictly vertical architectural/product lines (zero keystoning; use `shift_y` instead of tilting pitch).
   - Vulnerable / overview: high angle (`15-35 deg` downward) revealing spatial layout.

---

## 5. Camera Motion & Shutter Physics

- **180-Degree Shutter Rule**: Set `scene.render.motion_blur_shutter = 0.5` (`1/48 s` at 24 fps, `1/60 s` at 30 fps). Tighten to `0.25` (90-deg shutter) only for crisp combat/action percussion; widen to `0.75` for dreamlike smear.
- **Motivated Camera Moves**: Every camera move must answer a visual question (reveal scale, follow subject momentum, or transition beat). Never drift aimlessly with linear keyframes.
- **Damped Track & Rig Separation**: Put camera translation on a parent rig/path and rotational aim on `DAMPED_TRACK` (`-Z` forward, `Y` up) toward `O3D_Cam_Target`. Apply smooth cubic ease-in/out or subtle spring overshoot on arrivals, never abrupt velocity discontinuities.
- **Turntable Standard**: For product/asset lookdev, orbit the camera (or rotate the hero rig while keeping studio lights fixed) over `120` or `240` frames with strictly `LINEAR` rotation interpolation and seamless `0 -> 360 deg` wrap (`end_frame - 1` avoids duplicate frame).

### 5.1 Perceptual Velocity & Inertial Chase Cameras (Anti-Velocity-Lock Standard)

A chase/tracking camera that rigidly matches the hero's instantaneous velocity (`Δcam_dist ≈ 0`) against a dark or low-contrast background destroys every human visual cue of acceleration and deceleration — making heavy braking nose-dive look like a stationary toy tilting in place.

1. **Mandatory 2nd-Order Inertial Spring-Damper Follower**: For all `chase`, `russian_arm`, `tracking`, and `follow` shots on accelerating/braking subjects, drive the camera position through an underdamped 2nd-order follower (never rigid zero-lag parenting):
   - $\ddot{\mathbf{p}}_{\text{cam}} + 2\zeta\omega\dot{\mathbf{p}}_{\text{cam}} + \omega^2(\mathbf{p}_{\text{cam}} - \mathbf{p}_{\text{target}}) = \mathbf{0}$ (`ω ≈ 2.5 - 4.5 rad/s`, `ζ ≈ 0.55 - 0.75`).
   - Under heavy braking (`|a_long| >= 0.5 G`, `|Δv| >= 6 m/s`), the camera MUST visibly compress toward the hero (`Δcam_dist >= 0.15 m`, ideally `0.5 - 1.8 m` for dramatic Russian Arm compression), then stretch back as the subject accelerates away.
2. **Dark-Scene Foreground Optical-Flow Anchors**: In night, tunnel, storm, or low-contrast environments, place high-contrast static near-field landmarks passing within `8 - 12 m` of the camera path at least every `0.3 - 0.5 s` (reflective dashed lane stripes, kerb reflectors, guardrail posts, puddle specular flashes, overhead lamp pools) so the viewer's brain reads true optical-flow deceleration and motion-blur length contraction.
3. **Lagged Roll & Acceleration-Modulated Micro-Shake**: Camera bank/roll must lag lateral acceleration `a_lat` via a damped spring (never zero-lag locked to chassis roll), with subtle rig micro-vibration proportional to speed and road impulse.
4. **Hard Gate (`CAMERA_INERTIAL_LAG`)**: Verify chase-camera relative distance swing with `o3d audit --dynamics ./work/dynamics.json --json` BEFORE Stage 5 heavy simulations.

---

## 6. Shot QC Checklist (Pre-Render Gate)

- [ ] Vertical lines straight on architectural/product heroes (`shift_y` used instead of pitch tilt)?
- [ ] Subject occupies `35-65%` of frame height on hero medium/product shots with clean silhouette separation?
- [ ] Focus target empty seated accurately on hero eyes or leading product bevel?
- [ ] No accidental geometry clipping near `clip_start` or background horizon cut off by `clip_end`?
- [ ] Shutter angle (`0.5`), FPS (`24` cinema / `30` commercial / `60` real-time), and color transform (`AgX`) locked before final render?
