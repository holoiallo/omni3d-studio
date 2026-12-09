# Visual Pitfall Shard 1 — Look-Dev, Macro Skin/Eyes, Glass, Color & Volumetrics (`VP-02`, `VP-05..VP-08`, `VP-13`, `VP-15`, `VP-17`)

Load on demand for macro portraits, refractive glass/crystal, ACEScg/AgX calibration, and volumetric atmosphere.

### VP-02: Wax/Plastic Close-Up Face & Object-Z Forehead Hard Cut
- **Fix**: `85mm+` portraits require real UV/UDIM albedo/roughness/normal/32-bit displacement, millimeter SSS (`Subsurface Scale = 0.006–0.014 m`, `IOR = 1.40`), dual-layer cornea + textured iris, and zero flat `Object.Z` scalp/skin hard cuts. Verify visible expression delta across keyframes.

### VP-05: 2.39:1 Letterbox Noise Leakage & Corner Staircase Artifacts
- **Fix**: Render native active aspect (`1920x804`) and pad pure-black letterbox bars in FFmpeg (`pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black`; never rely on `use_border` + Compositor mist/glare). Clamp `Z-Depth` mist strictly below `clip_end * 0.95`.

### VP-06: Cycles Spectral Dispersion Rainbow Flicker & Glass Fireflies
- **Fix**: On animated refractive glass/crystal, set `Transmission Dispersion Scale = 0.0` (add highlight-masked deterministic Compositor `Lensdist(Dispersion=0.005–0.008)` instead). Lock `use_animated_seed = False`, `sample_clamp_direct = 14.0`, `indirect = 6.0–8.0`, `blur_glossy = 0.50–0.70`, GPU `OPENIMAGEDENOISE` (`RGB_ALBEDO_NORMAL` + `ACCURATE`). Always pass 4-frame `o3d audit --temporal` before full sequence render.

### VP-07: ACEScg (AP1) Hue Shift, Macro Inverse-Square Blowout & Multi-Surface Shadow Tint
- **Fix**: In `ACEScg`, keep amber `Volume Absorption` green close to red `(0.86, 0.78, 0.012)` and brass `(0.56–0.72, 0.52–0.67, 0.22–0.30)`. Scale `0.25–0.35 m` tabletop fill/rim lights down to `1–3 W` (`spread = 30–40°`); keep crystal shadow-ray transmission strictly achromatic neutral; apply HDR caustic boost via post-`ColorRamp` `ShaderNodeVectorMath(SCALE)`.

### VP-08: Nested Dielectric Double-Inversion & Radial Anisotropy Pinwheel
- **Fix**: For air bubbles inside ice/liquid, use **outward normals + relative `IOR = 1/n_host`** (`0.764`) OR reversed normals + `n_host` — NEVER both. For lathe-turned radial brushed metal, wire `ShaderNodeTangent(direction_type='RADIAL', axis='Z')` into `bsdf.inputs['Tangent']` with `Anisotropic Rotation = 0.0`.

### VP-13: Flat Matte Macro Eyes, Missing Tear Meniscus & Backlit Thin-Skin Ear SSS
- **Fix**: Author 4-part hero eyes: (1) concave fibrous iris with softly feathered upper-lid occlusion, (2) smooth cornea dome (`IOR = 1.406–1.42`, `Roughness <= 0.008`, shadow-ray transparent), (3) curved **Tear Meniscus Mesh** along lower lid crease (`IOR = 1.333`, `Roughness = 0.01`, `Transmission = 0.96`), (4) pinpoint catchlight + lash transition. On backlit portraits, bind a **thin-skin SSS thickness mask** on ears/nostrils (`Subsurface Weight = 0.45–0.75`, `Radius = (1.0, 0.22, 0.08)`, `Rim : Key >= 2.5:1`). Maintain `>= 4 mm` fur-vs-clasp clearance.

### VP-15: Heterogeneous 3D-Noise Volume Speckle, Aliased Depth Cliffs & Macro Sun-Beam Bleed
- **Fix**: Drive receding valley haze from Cycles' native multi-sampled alpha-aware `Mist` pass (`MapRange` capped `0.34–0.42`, zero binary `Depth < threshold` cutout); fade Houdini creek carving smoothly before distant mountains; mute `CompositorNodeGlare(Type="Sun Beams")` on macro cameras.

### VP-17: Refractive Emitter Shadow-Blocking & Homogeneous Volumetric Fog Hygiene
- **Fix**: Set `visible_shadow = False` on translucent housings enclosing volumetric key lights; use **homogeneous constant-density** `Principled Volume` for large mist domains; set `visible_volume_scatter = False` on secondary fills/rims; set `use_pass_volume_indirect = False` when `volume_bounces == 0`.
