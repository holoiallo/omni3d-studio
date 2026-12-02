# Open-Source Non-Blender 3D Engines Playbook (D1–D7)

Practical recipes and pitfalls for Omni3D Studio's 11 installed open-source non-Blender 3D engines.

---

## 1. Hunyuan3D-2mini (Local CUDA AI-3D Hero Mesh — D2/D1/D3)
- **Strength**: Generates high-resolution organic & hard-surface 3D meshes (~100k–200k faces) locally on 8–12GB GPUs in ~25–30s from a concept image (zero cloud fees, zero MSVC compilation).
- **Mandatory Post-Chain** (because shape-only `.glb` is raw dense clay):
  1. Generate raw `.glb`: `o3d engines run hunyuan3d --input concept.png --out raw.glb --steps 20 --octree 256 --json`
  2. Clean & decimate via **PyMeshLab**: `o3d engines run pymeshlab --input raw.glb --out clean.glb --op clean_remesh --target-faces 12000 --json`
  3. Unwrap clean 0%-overlap UVs via **xatlas**: `o3d foundry unwrap --input clean.glb --out uv.glb --json`
  4. Generate PBR textures via **Material Maker** or **Photo-to-PBR**: `o3d engines run pbr --input tex_ref.png --out ./pbr_maps --json`
  5. Validate real-time import in **Godot 4**: `o3d engines run godot --input uv.glb --json`

## 2. Mitsuba 3 (Blender-Free GPU Path Tracer — D1/D5)
- **Strength**: Fast `cuda_ad_rgb` physically-based path tracing, spectral caustics, and differentiable rendering directly from Python without launching Blender.
- **Built-in CLI**: `o3d engines run mitsuba --input model.glb --out render.png --width 1280 --height 720 --spp 64 --json`
- **Custom Scene Script**: `o3d engines exec mitsuba --script my_scene.py --json` (uses `mi.set_variant("cuda_ad_rgb")` with fallback to `"scalar_rgb"`). Note: Mitsuba uses **`+Y` up**.

## 3. Material Maker 1.8 & Photo-to-PBR (Materials — D1/D2/D5)
- **Material Maker CLI (Procedural `.ptex` -> 2K/4K PBR maps)**:
  `o3d engines run material_maker --input graph.ptex --out ./textures --target Blender --size 2048 --json`
  *(Targets supported: `Blender`, `Godot`, `Unreal`, `Unity`)*.
- **Photo-to-PBR (Offline Albedo/Photo -> 5-map PBR set)**:
  `o3d engines run pbr --input photo.png --out ./pbr --json` (emits `_albedo`, `_height`, `_normal`, `_roughness`, `_ao` PNGs).

## 4. PyMeshLab & Open3D (Mesh Hygiene & Point Clouds — D2/D6/D7)
- **PyMeshLab**: Handles `.glb`, `.gltf`, `.obj`, `.ply`, `.stl` transparently (`o3d` auto-converts `.glb` via `.ply`). Operations: `clean_remesh`, `decimate`, `isotropic_remesh`, `poisson`.
- **Open3D**: Use via `o3d engines exec open3d --script ...` for LiDAR/point-cloud statistical outlier removal, ICP registration, and TSDF fusion.

## 5. Build123d + MuJoCo 4 (Parametric CAD & Robotics Physics — D6/D4)
- **Build123d (`o3d cad`)**: Always prefer over Blender/Houdini for exact mechanical tolerances, gears, threads, flanges, `.step` (`ISO-10303-21`), 100% watertight `.stl`, `CoACD` collision hulls, and SimReady `OpenUSD`/`URDF`.
- **MuJoCo 4 (`o3d engines run mujoco` / `o3d engines exec mujoco`)**: Validate URDF/MJCF contact dynamics, joint limits, and rigid/soft-body drops headlessly without Blender.

## 6. Godot Engine 4.7.2 (Lightweight MIT Real-Time Engine — D2/D5/D7)
- **Headless GLB Validation**: `o3d engines run godot --input asset.glb --json`
- **Custom Headless GDScript**: `o3d engines exec godot --script build_scene.gd --json`
- **Pitfall**: In headless `GLTFDocument.generate_scene()`, meshes instantiate as `ImporterMeshInstance3D` (check both `MeshInstance3D` and `get_class() == "ImporterMeshInstance3D"`).

## 7. pycolmap + Brush 3DGS (Real Photogrammetry & Gaussian Splatting — D7)
1. **SfM Camera Poses**: `o3d engines run pycolmap --input ./photos --out ./sfm --json`
2. **GPU 3DGS Training**: `o3d engines run brush --input ./sfm --out ./scene.ply --steps 5000 --json`
3. **Offline WebGPU Showroom**: `o3d gs3d showroom --ply ./scene.ply --out ./showroom` -> verify first-paint `< 3s` with `o3d gs3d verify`.
