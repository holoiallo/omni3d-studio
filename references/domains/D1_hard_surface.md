# Domain D1 — Hard-Surface, Product Design & Industrial Lookdev

Engineering standards for precision hard-surface modeling, automotive/consumer electronics, mechanical props, and studio lookdev in Omni3D Studio.

---

## 1. Non-Destructive Modifier Stack Discipline

Build hard-surface assets cleanly from coarse primary silhouettes down to micro-chamfers using an ordered stack:

1. **Primary Volume & Boolean Cutouts**: Keep cutter meshes watertight, clean, and in a dedicated hidden `Cutters` collection. Use `EXACT` solver on coplanar/complex cuts; switch to `FAST` only for simple non-overlapping primitives.
2. **Bevel Discipline**: Zero razor-sharp `0 mm` edges exist in real manufacturing.
   - Structural macro edges: `3 - 8 mm` bevel (`3-5` segments, `Miter Outer = ARC`).
   - Machined aluminum / watch / electronics chamfers: `0.3 - 1.2 mm` (`2-3` segments).
   - Enable `Clamp Overlap = False` only after cleaning degenerate vertices (`Merge by Distance = 0.0001 m`).
3. **Weighted Normals**: Always append a `WeightedNormal` modifier (`Keep Sharp = True`) after `Bevel` on flat-paneled machinery to eliminate shading gradients across large planar surfaces without adding dense supporting loops.

---

## 2. Topology & Silhouette Standards

- **Curved Cylinders & Optics**: Hero foreground cylinders (`>= 32` to `64` radial segments); medium props (`24-32`); small fasteners (`12-16`). Never let polygonal faceting show on close-up silhouettes.
- **Panel Gaps & Seams**: Model real physical seams (`1.5 - 3.5 mm` inset groove with dark interior backing) rather than relying solely on normal maps on hero surfaces.
- **Scale & Origin**: Apply all transforms (`Scale = (1, 1, 1)`) before beveling; place origin at bottom contact plane (`Z = 0`) or rotational pivot axis for hinges/wheels.

---

## 3. OpenPBR Material Recipes (`kit_openpbr.blend`)

- **Automotive Clearcoat (`O3D_Mat_CarPaint`)**: Metallic flake micro-bump (`Voronoi scale ~250`, strength `0.05`) + Fresnel color shift + `Coat Weight = 1.0`, `Coat Roughness = 0.02-0.04`, `Coat IOR = 1.56`.
- **Machined / Anodized Metal (`O3D_Mat_AnodizedAluminum`)**: `Metallic = 1.0`, `Anisotropic = 0.55-0.75`, directional brushed roughness (`0.18-0.34`), subtle clearcoat (`0.2-0.3`).
- **Optical / Architectural Glass (`O3D_Mat_DispersionGlass`)**: `Transmission Weight = 1.0`, `IOR = 1.52`, `Transmission Dispersion Scale = 1.0`, `Transmission Dispersion Abbe Number = 45.0`, solid double-walled thickness (never single-sided planes unless `Thin Wall = True`).
- **Industrial Edge Wear (`O3D_Mat_CurvatureWear`)**: Drive paint chipping via `Geometry.Pointiness` + `AmbientOcclusion` + `O3D_NG_AntiTilingVoronoi` so wear accumulates logically on exposed convex edges and grime settles in concave joints.

---

## 4. Product Studio Lighting & Reflection Control

- Use `kit_cameras_lights.blend` (`O3D_Light_Key_Softbox`, `O3D_Light_Fill_Bounce`, `O3D_Light_Rim_Edge`, `O3D_Flag_NegativeFill`).
- **Read Reflections, Not Just Diffuse**: Polished metals and glass reveal the shape of lights reflecting across their curvature. Place long strip softboxes (`aspect >= 4:1`) sweeping continuously across bevels, paired with dark `NegativeFill` cards to carve crisp dark bands that define curvature.
- **Lookdev QC**: Verify 3-angle clay + hero shader + wireframe turntables at `f/4 - f/8` with zero `#FF00FF` missing textures and zero shading pinching on beveled corners.
