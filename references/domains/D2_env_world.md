# Domain D2 — Environments, Architecture & Procedural Worlds

Standards for large-scale terrain, exterior/interior architectural visualization, foliage scattering, and atmospheric depth in Omni3D Studio.

---

## 1. Multi-Scale Environment Composition (Macro / Meso / Micro)

Every convincing environment layers three distinct spatial frequencies:

| Tier | Spatial Scale | Primary Generator / Kit | Purpose |
|---|---|---|---|
| **Macro** | `50 m - 5 km` | `O3D_GN_TerrainErosion`, distant mountain ridges, horizon skyline | Establishes horizon silhouette and camera-space depth planes |
| **Meso** | `1 m - 50 m` | `O3D_GN_ProceduralBuilding`, `O3D_GN_HangingCables`, roads, trees, walls | Grounds human scale (`1.75 m` figure reference) and narrative architecture |
| **Micro** | `0.02 m - 1 m` | `O3D_GN_FrustumScatter` rocks/debris, curbs, puddles, decals, micro-bump | Eliminates CG "clean floor" syndrome at hero camera distance |

---

## 2. Procedural Scattering & Memory Discipline

- **Camera-Frustum Culling (`O3D_GN_FrustumScatter`)**: Never scatter millions of realized triangles outside the camera cone. Instance assets on points, cull beyond `Max Distance` (or frustum angle), and keep geometry as GPU instances (`Realize Instances` ONLY when required for export).
- **Anti-Tiling Large Surfaces (`O3D_NG_AntiTilingVoronoi`)**: Any floor, plaza, asphalt, or terrain texture covering `> 10 m` MUST break repetition using stochastic Voronoi UV offset/rotation blending plus macro noise roughness modulation (`scale 0.05 - 0.2`).
- **Metric Architectural Proportions**: Floor-to-floor height `3.0 - 3.6 m`, doorway `0.9 x 2.1 m`, stair riser `0.17 m` / tread `0.28 m`, railing height `1.05 m`, road lane width `3.2 - 3.5 m`.

---

## 3. Atmospheric Perspective & Sky Integration

- **Physical Sky**: Use Cycles `ShaderNodeTexSky` (`NISHITA`) matched to real solar elevation (`5-12 deg` golden hour, `35-55 deg` midday, `-2 to +2 deg` twilight).
- **Volumetric Aerial Depth**: Add a bounded world or domain-box `Volume Scatter` (`Density = 0.001 - 0.006`, `Anisotropy = 0.55 - 0.72`) for misty interiors, forest sunbeams, or distant city haze. Clamp volume step rate (`1.0-2.0`) and max steps (`64-128`) to keep render times bounded.
- **Architectural Interior Lighting**: Combine daylight portals at windows with physical `assets/ies/*.ies` fixtures (`arch_downlight_medium_35deg.ies`, `wall_washer_asymmetric.ies`, `cove_uplight_asymmetric.ies`) to produce realistic wall scallops and ceiling bounce.

---

## 4. Environment QC Checklist

- [ ] Human-scale reference (`1.75 m` height) checked against doorways, steps, and street furniture?
- [ ] Zero floating trees, rocks, streetlights, or buildings (all grounded via terrain surface raycast / `Z` snap)?
- [ ] Zero visible texture tiling across large plazas, grass fields, or facades?
- [ ] Camera clip planes (`clip_start >= 0.1 m`, `clip_end >= 1500 m`) cleanly cover foreground and horizon without Z-fighting?
