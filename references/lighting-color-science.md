# Lighting & Color Science Bible — AgX, Photometry, Contrast Ratios & IES

Physically grounded lighting and color management reference for Blender 5.x Cycles and EEVEE in Omni3D Studio.

---

## 1. Color Management Pipeline (AgX Mandatory)

- **View Transform**: Always lock `scene.view_settings.view_transform = 'AgX'` (fallback `'Filmic'` only on legacy < 4.0 scenes). Never deliver hero renders under `'Standard'` — it clips saturated highlights to harsh primary neon channels.
- **Look Selection**:
  - `None` or `AgX - Base Contrast`: Neutral master for downstream EXR grading.
  - `AgX - Medium High Contrast`: Direct-to-MP4 commercial/product polish.
  - `AgX - Punchy`: High-drama noir, automotive, and sci-fi showcases.
- **Exposure Calibration**: Adjust `view_settings.exposure` in photographic stops (`+1.0` doubles brightness, `-1.0` halves) instead of cranking light wattages into unphysical extremes. Keep albedo values physically plausible (`0.03-0.85` linear reflectance; never pure `1.0` white or `0.0` black).
- **Linear Working Space & EXR Output**: Save lighting passes as 16-bit half-float `OPEN_EXR_MULTILAYER` (`ZIP` lossless codec) in linear Rec.709 / ACEScg so highlights above `1.0` survive compositing glare and grading intact.

---

## 2. Three-Point + Negative Fill Lighting Architecture

Flat CG renders happen when ambient world light washes out shadows. Carve form by balancing **emission** with **light subtraction**:

| Role | Position (Relative to Subject) | Kelvin | Relative Ratio | Shaping & Purpose |
|---|---|---|---|---|
| **Key Softbox** | `35-45 deg` off-axis, `30-45 deg` elevation | `5600 K` (day) / `3200 K` (warm) | `1.0x` (baseline) | Dominant shadow-casting motivator; gradient softbox falloff (`O3D_Light_Key_Softbox`) |
| **Fill Bounce** | Opposite key, wider and softer | `6500 K` (cool sky bias) | `0.12x - 0.35x` | Lifts shadow floor without creating secondary hard shadows |
| **Rim / Kicker** | Back `135-160 deg`, narrow strip | `5000 K` or accent hue | `0.6x - 1.2x` | Separates dark silhouette edge from dark background |
| **Negative Fill Flag** | Shadow side, `0.8-2.0 m` from subject | Matte black (`0.008` albedo) | `0` (absorbs bounce) | Kills ambient bounce spill to restore deep core shadows (`O3D_Flag_NegativeFill`) |

### Contrast Ratios by Genre

| Mood / Genre | Key : Fill Ratio | Stop Difference | World Ambient Strength |
|---|---|---|---|
| High-Key Commercial / Tech | `2:1` to `3:1` | `1 - 1.5 stops` | `0.35 - 0.6` |
| Narrative Cinema / Product Hero | `4:1` to `6:1` | `2 - 2.5 stops` | `0.15 - 0.3` |
| Dramatic Chiaroscuro / Sci-Fi Noir | `8:1` to `16:1` | `3 - 4 stops` | `0.03 - 0.12` |

---

## 3. Correlated Color Temperature (CCT) & Practical Palette

Always drive light hues with `ShaderNodeBlackbody` or calibrated Kelvin-to-RGB values rather than arbitrary HSV sliders:

- **Candle / Fireplace**: `1900 - 2200 K`
- **Tungsten Practical / Interior Sconce**: `2700 - 3200 K`
- **Golden Hour Sun**: `3500 - 4200 K`
- **Midday Daylight / Studio Strobe**: `5500 - 5600 K`
- **Overcast / Open Shade**: `6500 - 7500 K`
- **Clear Blue Sky / Moonlight Bounce**: `8500 - 11000 K`

**Color Separation Rule**: Pair a warm motivator (`3200 K` practical or `4200 K` low sun) against a cool shadow fill (`6500-9000 K` sky bounce) to create immediate tonal depth without artificial post-saturation.

---

## 4. IES Photometric Profiles (`assets/ies/*.ies`)

Use `ShaderNodeTexIES` (`mode = 'EXTERNAL'`, `filepath = <path_to_ies>`) piped into an `Emission` shader on `POINT` or small `AREA` lights to project authentic fixture optics (scallops, baffle cutoffs, asymmetric wall washes):

- **Architectural Downlights**: `arch_downlight_narrow_15deg.ies`, `arch_downlight_medium_35deg.ies`, `arch_downlight_wide_60deg.ies`, `arch_downlight_scallop_ring.ies`
- **Wall Wash & Sconces**: `wall_washer_asymmetric.ies`, `wall_sconce_updown_dual.ies`, `linear_wall_grazer_12x60.ies`, `cove_uplight_asymmetric.ies`
- **Gallery & Cinema Optics**: `gallery_pin_spot_8deg.ies`, `gallery_track_spot_24deg.ies`, `gallery_oval_beam_15x45.ies`, `cinema_fresnel_spot_12deg.ies`, `cinema_fresnel_flood_55deg.ies`
- **Exterior & Roadway**: `street_lamp_type3_roadway.ies`, `pathway_bollard_type5.ies`, `facade_floodlight_wide_asym.ies`, `automotive_headlight_lowbeam.ies`
- **Interior & Industrial**: `linear_pendant_batwing_di.ies`, `industrial_highbay_90deg.ies`, `interior_table_lamp_shade.ies`

**IES Usage Pitfall**: In Cycles, orient the fixture so local `-Z` points downward (`0 deg` nadir in Type C photometry). Set light `radius <= 0.03 m` so crisp optical baffles and scallops are not blurred out by an oversized emitter sphere.

---

## 5. PBR Albedo & Specular Energy Conservation

- **Dielectric Albedo Range**: Charcoal/asphalt `0.03-0.05`, dark timber/soil `0.06-0.14`, concrete/stone `0.20-0.45`, snow/plaster `0.70-0.82`. Values above `0.85` bounce excessive energy and increase Cycles render noise.
- **Metallic Reflectance**: Pure metals have `Metallic = 1.0` and specular tint derived directly from `Base Color` (iron `0.56`, titanium `0.62`, aluminum `0.91`, gold `(1.0, 0.78, 0.34)`).
- **IOR Reference**: Water `1.333`, acrylic `1.49`, crown glass `1.52`, sapphire `1.77`, diamond `2.418`.
- **False Color Check**: Inspect exposure with `AgX` + `False Color` look during lighting lookdev: mid-grey cards should land near green (`~18%` linear), hero highlights in yellow/orange, and clipped red reserved strictly for bare specular glints and practical light emitters.

### Physical Safe-Range Guardrails (Anti-Wax & Anti-Plastic Table)

| Surface Archetype | Albedo Luma | Roughness (Dry / Wet) | Coat / Specular | SSS / Emission / Notes |
|---|---|---|---|---|
| **Wet Human Skin (Macro)** | `0.18–0.42` | `0.32–0.52` | `IOR 1.40`, Coat `0.18–0.42` (`R=0.08–0.18`) | `SSS Scale 0.006–0.014 m` (`1.0, 0.35, 0.22`); MUST use UV pore/scar maps |
| **Weathered Exterior Stone** | `0.06–0.24` | `0.65–0.88` / `0.10–0.28` | Metallic `0.0` | `Emission = 0.0` on exterior rock; glow strictly on `inside` fracture seams |
| **Molten Metal / Rune Core** | Warm gold `(0.95, 0.52, 0.10)` | `0.06–0.18` | Metallic `0.85–0.96` | `Emission 2.0–8.0` (never blow out outer shards into uniform yellow blocks) |
| **Foliage / Pine Needles** | `0.03–0.14` | `0.50–0.72` | `Coat Weight = 0.0` | Mix `20–40%` `Translucent BSDF` for backlight; zero plastic sheen |
| **Wet Embroidered Fabric** | `0.01–0.08` (dark) | `0.68–0.86` / `0.22–0.42` | `Sheen 0.08–0.30` | Metallic `0.75–0.92` on gold thread mask via UV texture, never a flat stripe |
| **Dark Storm / Night HDRI** | — | — | World Strength `0.08–0.35` | Keeps shadows deep so rim lights, practicals & volumetric shafts separate planes |

---

## 6. Backlit Organic Character / Creature Portrait & 4-Layer Macro Eye LookDev Standard

When a brief calls for a **backlit realistic/semi-realistic character or creature portrait** (especially with `85mm–105mm` macro close-ups), lock all four look-dev pillars before final rendering:

1. **4-Layer Hero Eyeball Assembly (Anti-Matte / Anti-Rubber Eye Checklist)**:
   - **Layer 1 — Concave Fibrous Iris**: Detailed radial stroma albedo + micro-bump (`Roughness 0.28–0.35`) with a **softly feathered radial + upper-lid occlusion shadow** (never a hard vertical straight line across the pupil/iris).
   - **Layer 2 — Smooth Curved Refractive Cornea (`96×64`+)**: `IOR = 1.406–1.42`, `Roughness = 0.004–0.008`, `Transmission = 1.0`, `Coat = 1.0`, with `Is Shadow Ray -> Transparent BSDF` bypass so the cornea never darkens the iris behind it.
   - **Layer 3 — Dedicated Tear Meniscus Mesh (Lower Waterline)**: A slender, smoothly beveled water-film ribbon (`0.6–1.2 mm` radius) nestled along the lower eyelid-to-cornea contact crease (`IOR = 1.333`, `Roughness = 0.01`, `Transmission = 0.96`, `Is Shadow Ray -> Transparent`), producing the signature wet lower-lid specular line in macro.
   - **Layer 4 — Organic Eyelid Flesh & Lash Transition**: Softly feathered micro-wrinkled eyelid skin (`Roughness 0.20–0.28` on moist inner margin transitioning smoothly to matte dermal skin `0.65+`) bridged by fine short eyelash/eyelid micro-fur so the orbit never reads as a smooth rubber gasket.
2. **Backlit Golden Rim & Thin-Skin Ear/Nostril SSS**:
   - Maintain **Back-Rim dominance (`Rim : Key >= 2.5:1`)** with a warm golden-hour rim light (`3400–4200 K`) positioned `135–160°` behind the subject so ear edges, fluffy neck ruff, and whiskers ignite with a crisp silhouette halo against darker woodland/studio depth.
   - Drive a dedicated **Thin-Skin SSS Thickness Mask** on ear pinnae and nostril wings (`Subsurface Weight = 0.45–0.75`, `Subsurface Scale = 0.008–0.014 m`, warm crimson-amber `Subsurface Radius = (1.0, 0.22, 0.08)`) so strong backlighting produces authentic warm-red translucent cartilage glow.
3. **Pinpoint Wet Catchlight Separation**:
   - Use a dedicated small circular (`DISK`, `0.02–0.04 m`) **glossy-only catchlight** (`visible_diffuse = False`) positioned for crisp tiny corneal sparkle without glazing the nose bridge or causing milky glare on the far eye.
