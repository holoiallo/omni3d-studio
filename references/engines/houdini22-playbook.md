# SideFX Houdini 22 Playbook (`hython` / Pyro / OpenVDB / RBD / Apprentice Rules)

Use Houdini (`o3d engines run houdini` / `o3d engines exec houdini` / MCP `o3d_houdini_job`, `o3d_houdini_pyro_to_cycles`, `o3d_exec_engine_script`) whenever a task needs **film-grade Pyro fire/smoke/explosions, FLIP fluids, Vellum cloth/grains, procedural SOP modeling, or Voronoi fracturing**.

---

## 1. Houdini Apprentice License Guardrails (CRITICAL)

Before authoring any Houdini script, check `is_apprentice` (returned in every bridge receipt):
- **Allowed & Watermark-Free for Cross-Engine Production**:
  - **OpenVDB (`.vdb`)** single frames or frame sequences (`rop_geometry` / `filecache` -> `$F4.vdb`) -> hand off to **Blender Cycles** (`o3d engines run vdb_cycles`) or **UE 5.8 (`InterchangeOpenVDB`)** for watermark-free 2K/4K rendering!
  - **Static `.obj` geometry** (`rop_geometry` writing `.obj`) -> hand off to **PyMeshLab / Mitsuba 3 / Blender / Godot / UE 5.8**.
  - **All SOP / DOP / Pyro / FLIP / Vellum / RBD / VEX simulation solvers** run at full fidelity.
- **Blocked in Apprentice** (requires Indie/Core/FX):
  - **DO NOT** export `.usd`/`.usda`/`.usdc`, `.abc` (Alembic), or `.fbx` from Apprentice — they will error.
  - Direct Houdini `Karma`/`Mantra` renders cap at `1920x1080` with a corner watermark. Always render final client deliverables by exporting `.vdb`/`.obj` to **Blender Cycles** or **UE 5.8** or **Mitsuba 3**.

---

## 2. One-Command Cross-Engine Recipes

```bash
# 1. Real dynamic Houdini 22 Pyro fire/smoke VDB -> Blender Cycles Blackbody AgX watermark-free render
o3d engines run houdini_pyro_cycles --out ./work/pyro --steps 16 --width 1280 --height 720 --spp 48 --json

# 2. Standalone Houdini Pyro VDB simulation
o3d engines run houdini --op pyro_fire_vdb_sim --out ./work/smoke.vdb --steps 16 --json

# 3. Standalone Houdini Voronoi fracture static OBJ (24 shards)
o3d engines run houdini --op voronoi_fracture_geo --out ./work/shards.obj --json
```

---

## 3. Authoring Custom Houdini 22 `hython` Scripts (`o3d engines exec houdini`)

Write a `.py` file using injected `hou`, `O3D_PARAMS`, and `O3D_RESULT`:

```python
from pathlib import Path

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "custom_vfx")

# Example: Procedural Pyro Burst + VDB export
src = geo.createNode("sphere", "emitter")
src.parm("type").set("poly")
psrc = geo.createNode("pyrosource", "source")
psrc.setInput(0, src)
rast = geo.createNode("volumerasterizeattributes", "raster")
rast.setInput(0, psrc)
rast.parm("attributes").set("density temperature burn")
rast.parm("voxelsize").set(float(O3D_PARAMS.get("voxel_size", 0.06)))

solver = geo.createNode("pyrosolver", "solver")
solver.setInput(0, rast)
conv = geo.createNode("convertvdb", "to_vdb")
conv.setInput(0, solver)
conv.parm("conversion").set("vdb")

# Always cook sequentially for DOP/Pyro solvers before writing a target frame
target_frame = int(O3D_PARAMS.get("frame", 14))
for f in range(1, target_frame + 1):
    hou.setFrame(f)
    conv.cook(force=True)

out_vdb = Path(O3D_PARAMS["out_vdb"]).resolve()
out_vdb.parent.mkdir(parents=True, exist_ok=True)
rop = geo.createNode("rop_geometry", "out")
rop.setInput(0, conv)
rop.parm("trange").set(0)
rop.parm("sopoutput").set(str(out_vdb))
rop.render()

O3D_RESULT["out_vdb"] = str(out_vdb)
O3D_RESULT["vdb_grids"] = [p.attribValue("name") for p in conv.geometry().prims() if p.type() == hou.primType.VDB]
```

## 4. Common Pitfalls & Fixes
- **Jumping directly to frame 24 on a solver**: Always cook frames `1..N` sequentially (`for f in range(1, N+1): hou.setFrame(f); node.cook(force=True)`) or use `rop.parm("trange").set(1)` so the Pyro/FLIP/RBD DOP cache actually advances.
- **Coordinate Up-Axis**: Houdini is `+Y` up; when importing Houdini `.vdb` or `.obj` into Blender (`+Z` up), rotate `+90°` around X (handled automatically by `o3d engines run vdb_cycles` and `o3d engines convert-axes --from houdini --to blender`).
- **`assemble` Writes `@name` to Point Attributes (0-Face Shard Bug)**: In Houdini 22, packed RBD `assemble` stores piece `name` on **Points**, not Primitives. Isolating shards with `blast` using default primitive mode produces empty 0-face `.obj` files! Always set `blast.parm("grouptype").set("points")` before unpacking and exporting.
- **`convertvdb` SDF `isovalue` Must Be `0.0` (Balloon-Blob Bug)**: In OpenVDB signed distance fields (`vdbfromparticles`), interior is negative and the true liquid surface is `0.0`. Setting positive `isovalue` (e.g. `0.16`) inflates thin tendrils by `+16 cm` into giant balloon blobs! Always lock `conv.parm("isovalue").set(0.0)`.
- **`heightfield_noise` Parameter Names**: Houdini 22 uses `maxoctaves` and `rough` rather than `octaves` / `roughness` on several builds — probe with `node.parm(...)` before `.set()`.
- **Slow-Mo Pyro/FLIP Continuity**: Never fake `0.25x` slow-motion by copying 24fps `.vdb` frames 4 times via `shutil.copy2` (creates visible 4-frame stepped freeze-frames). Drive solver `timescale` and `substeps >= 2` continuously per frame (see `o3d engines recipe run houdini_pyro_substep_vdb`).
- **Host vs `hython` Python Packages & Windows CLI JSON**: `hython` ships its own Python without host `cv2`; keep OpenCV/PIL post-processing on the host venv. On Windows PowerShell, pass structured parameters via `--params-file` (and parse with `encoding="utf-8-sig"`) to avoid PowerShell quote-stripping and UTF-8 BOM JSON errors.

---

## 5. Small-Scale Tabletop FLIP Fluid Rules (`< 20 cm` Containers) & Houdini 22 SOP FLIP Gotchas

Empirically verified on Houdini 22.0.508 Apprentice SOP FLIP (`flipcontainer` -> `flipboundary` -> `flipcollide` -> `flipsolver`):

1. **Anti-Beading Particle Separation & Laminar Nozzle (`< 20 cm` Vessels)**:
   - On tabletop cups, tea bowls, or glasses (`diameter < 0.20 m`), **NEVER** leave `particlesep >= 0.0018 m` (`1.8+ mm`) or use a short spherical emitter with sinusoidal frame velocity pulsing: coarse spacing + discrete pulses creates periodic "sausage-link" beading along falling streams.
   - Default to **`particlesep = 0.0009–0.0012 m` (`0.9–1.2 mm`)**, use an **elongated axis-aligned nozzle cylinder (`20–24 mm` long)** recessed flush inside the spout (`>= 4×` overlap per substep at `minsubsteps = 3..4`, `maxsubsteps = 4..6`, steady laminar velocity with `jitterscale = 0.55`, `doreseeding = 1`), keep any initial pool meniscus **below** bottom obstacles/pebbles so the jet splits cleanly into a translucent crown, and match collision SDF resolution (`1.20 mm`, `> 7` voxels across an `8.5 mm` wall).
2. **3-Stage OpenVDB Liquid Surfacing (`dilate -> smooth -> erode`)**:
   - Single-pass `meanvalue` smoothing over raw `vdbfromparticles` leaves lumpy beading on streams while shrinking thin crown sheets.
   - Always run the classic 3-stage SDF surfacing stack: `vdbfromparticles` (`radiusscale ~ 1.55–1.60`, **`minvoxelradius = 0.45`** — default `1.5` silently culls fine splash droplets!, `distancename = "surface"`, `bandwidthvoxels = 3.5`) -> `vdbreshapesdf` (`operation = "dilate"`, `useworldspaceunits = 0`, `voxeloffset = 0.75`) -> `vdbsmoothsdf` (`operation = "meanvalue"`, `iterations = 2`) -> `vdbreshapesdf` (`operation = "erode"`, `useworldspaceunits = 0`, `voxeloffset = 0.75`) -> `convertvdb` (`isovalue = 0.0`, `adaptivity = 0.04`).
3. **Critical Houdini 22 SOP FLIP Parameter Gotchas**:
   - **`flipsolver.dropletbehavior`**: MUST stay **`0` (`Blend With Fluid`)** — NEVER set `1` (`Kill On Detection`), which deletes airborne splash droplets!
   - **`flipsolver.veltransfer`**: Use `"flip"` (`FLIP (Splashy)`) for lively crown splashes and thin ligaments (rather than overly damped `"apic"`).
   - **`flipcontainer` Domain Bounds**: Domain X/Y footprint MUST strictly exceed the visible tabletop/slab bounds so overflow puddles never stop against an invisible mid-tabletop rectangular wall.
   - **Fast C++ Sequence Export & 7-Float Velocity Spray**: Export Apprentice varying-topology meshes via `geo.saveToFile(path)` (~200× faster than Python OBJ text loops) paired with `1:1` Float32 binary velocity sidecars (`.vbin`) and 7-float ballistic spray `[x, y, z, vx, vy, vz, r]` (`subdivisions=2` smooth droplets in Blender) -> bake OBJ rotation (`transform_apply(rotation=True)`) + `_compat.bind_velocity_attribute` + `_compat.add_velocity_deform_motion_blur(..., velocity_scale=timescale)` (`EP-09`).
   - **Camera Near-Clip Droplet Guard (`< 18 cm`)**: When exporting ballistic spray/droplet point clouds or splash meshes, cull isolated particles within `< 0.15–0.18 m` of the active camera lens so rogue out-of-focus droplets cannot streak across hero foreground frames.
   - **Wetmap Skidding-Droplet Filter & Edge Feathering**: When accumulating tabletop overflow wetmaps, filter out high-speed skidding bounce droplets (`spd < 0.70 m/s`), apply **`cv2.morphologyEx(arr, cv2.MORPH_OPEN, ellipse_11x11)`** before Gaussian blur to erase isolated 3–5 px radial skid streaks while keeping contiguous puddles crisp, and apply organic smoothstep radial/edge vignette feathering inside UV atlas borders.


---

## 6. General Houdini 22 Physics Helpers (`bridges/houdini/houdini_physics_helpers.py`)

For repeatable, scene-agnostic FLIP, Vellum cloth, and DOP POP particle setups inside `hython`, import `bridges/houdini/houdini_physics_helpers.py`:

1. **Pre-Flight Emitter SDF Clearance (`check_emitter_sdf_clearance`)**: Before launching a multi-frame FLIP simulation, sample emitter probe points against the collision VDB SDF. Any probe with `sdf <= 0.0` indicates emitter/collider overlap that will silently trap or delete emitted fluid particles.
2. **Intact-Topology Vellum Cloth Pinning & Unlocked Wind DOP (`build_vellum_cloth_chain`)**:
   - Avoid deleting arbitrary boundary vertices (`removepoint`) in ways that leave degenerate 2-vertex edges (which OBJ importers drop, breaking 1:1 vertex-cache alignment). Prefer intact quad topology with sculpted border displacement or explicit orphan-vertex pruning.
   - Anchor pinned edges permanently via both `f@mass = 0.0` (infinite-mass XPBD anchor) and `vellumconstraints.pinpts = "pin"`.
   - Call `vs.allowEditingOfContents()` before inserting `popwind` inside `vs.node("dopnet1")`'s `forces` merge (`pulselength`, not `pulse`).
3. **Native Houdini 22 DOP POP Particles (`build_dop_pop_particles`)**: Use `dopnet` (`popobject -> popsource -> popsolver -> gravity`) + SOP `dopimport` rather than deprecated SOP `popnet` node names.
