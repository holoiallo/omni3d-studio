# Cross-Engine Handoff, Coordinate Rules & Programmable Script Protocol

Use this reference whenever an Omni3D task combines two or more 3D engines (e.g. `Hunyuan3D-2mini -> PyMeshLab -> Material Maker -> UE 5.8`, or `Houdini 22 Pyro VDB -> Blender Cycles`, or `Build123d -> MuJoCo 4 -> Mitsuba 3`).

---

## 1. Coordinate System & Unit Conversion Matrix (Zero-Bug Rule)

Never import a raw mesh across engines without checking Up-Axis, Handedness, and Scale:

| Engine / Format | Handedness | Up Axis | Forward Axis | Units per Meter | Conversion Notes |
|---|---|---|---|---|---|
| **Blender / Omni3D Canonical** | Right-handed | `+Z` | `-Y` | `1.0` (meters) | Canonical reference frame for `spec.json` |
| **Build123d (CAD)** | Right-handed | `+Z` | `-Y` | `1000.0` (mm) | Scale `0.001` when bringing mm CAD into metric scenes |
| **MuJoCo 4** | Right-handed | `+Z` | `+X` | `1.0` (meters) | Same `+Z` up & meters as Blender |
| **Houdini 22** | Right-handed | `+Y` | `+Z` | `1.0` (meters) | Rotate `+90°` on X when importing `.vdb`/`.obj` into Blender `+Z` up |
| **glTF / GLB / Godot 4 / Mitsuba 3** | Right-handed | `+Y` | `-Z` | `1.0` (meters) | Standard glTF 2.0 interchange; Blender glTF exporter auto-converts |
| **Unreal Engine 5 (UE 5.8)** | **Left-handed** | `+Z` | `+X` | **`100.0` (cm)** | **1 meter = 100 cm**; Y-flipped relative to Blender RH; GLB/USD Interchange handles unit scale automatically, raw OBJ needs `100x` scale |

**Built-in CLI & MCP Converter**:
```bash
o3d engines convert-axes --input raw_hou.obj --out blender_ready.obj --from houdini --to blender --json
```
Or MCP tool `o3d_convert_mesh_axes(in_mesh, out_mesh, src_engine, dst_engine)`.

---

## 2. Standard Interchange Formats (Best Practice)

1. **Rigid / Game / Hero Assets**: **`.glb` (glTF 2.0)** — apply transforms, run `PyMeshLab` hygiene, `xatlas` non-overlapping UV, `gltfpack` compression, then verify headlessly in **Godot 4** (`o3d engines run godot --input asset.glb`).
2. **Fire / Smoke / Clouds / Volumetric VFX**: **OpenVDB (`.vdb`)** — 100% open standard, works watermark-free from **Houdini Apprentice -> Blender Cycles (`o3d engines run vdb_cycles`)** and **Houdini -> UE 5.8 (`InterchangeOpenVDB`)**.
3. **Exact Engineering / Robotics**: **`.step` (`ISO-10303-21`)** + watertight **`.stl`** + **`URDF` / `OpenUSD`** (`o3d cad`) -> simulate dynamics in **MuJoCo 4** (`o3d engines run mujoco`).
4. **3D Gaussian Splatting**: **`.ply`** (`x, y, z, f_dc_0..2, opacity, scale_0..2, rot_0..3`) trained by **pycolmap + Brush** -> packaged into offline WebGPU showroom (`o3d gs3d`).

---

## 3. Universal Programmable Script Execution (`o3d engines exec`)

Do **not** limit yourself to hardcoded presets. For custom scenes, node graphs, shaders, or simulations, write a focused Python (or GDScript) file and execute it through the queued, receipt-returning runner:

```bash
# Run custom Houdini hython script
o3d engines exec houdini --script my_pyro.py --params '{"voxel_size": 0.05}' --json

# Run custom UE 5.8 Python script (add --render-offscreen for GPU Lumen/MRQ rendering)
o3d engines exec unreal --script my_ue5_scene.py --render-offscreen --json

# Run custom Godot 4 headless GDScript
o3d engines exec godot --script my_scene.gd --json

# Run custom Mitsuba 3 / MuJoCo 4 / PyMeshLab / Open3D / Build123d Python script
o3d engines exec mitsuba --script my_caustics.py --json
o3d engines exec mujoco --script my_arm_sim.py --json
```

**Script Contract**:
- **Houdini & UE5 scripts** receive pre-injected globals: `hou` (or `unreal`), `O3D_PARAMS` (`dict`), and `O3D_RESULT` (`dict` — populate keys into `O3D_RESULT` to return structured metrics/paths in the JSON receipt).
- **Godot / Python scripts** read `O3D_PARAMS_JSON` and write JSON to `O3D_RECEIPT_JSON` from environment variables.

---

## 4. Verification Loop (Never Assume Silent Success)

After every cross-engine export:
1. **Mesh**: Check vertex/face count & non-manifold edges via `PyMeshLab` or `o3d foundry`, and validate GLB parse in `Godot 4`.
2. **Volume**: Verify `.vdb` file size > 10 KB and non-empty `vdb_grids` (`density`, `temperature`, `flame`) before rendering.
3. **Visual**: Inspect rendered PNGs/contact sheets directly via `read_file` before claiming completion.
