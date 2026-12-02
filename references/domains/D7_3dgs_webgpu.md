# Domain D7 — 3D Gaussian Splatting (3DGS), GLB Optimization & WebGPU Showrooms

Standards for real-time browser delivery, 3D Gaussian Splatting (`.ply` / `.spz`), glTF 2.0 `.glb` optimization, and Omni3D Studio's `assets/webgpu_viewer/` showroom template.

---

## 1. WebGPU Showroom Architecture (`assets/webgpu_viewer/`)

Every browser deliverable targets `< 3.0 s` first paint and zero console/page errors across desktop and headless Chromium:

- **Graceful Hardware Fallback Ladder**:
  1. Native **WebGPU** (`navigator.gpu.requestAdapter()`) or Three.js **`WebGPURenderer`** when available.
  2. Automatic **WebGL2** fallback for headless CI, older GPUs, or browsers without WebGPU enabled.
  3. Lightweight **Canvas2D** safety fallback so the viewport never crashes or renders a blank page.
- **Zero External Network Fragility**: Keep core viewer boot (`index.html`, `viewer.js`, `styles.css`) self-contained with relative local asset paths and zero hardcoded drive paths or `file://` URIs. Optional Three.js modules attach cleanly via `window.O3DViewer.attachThree(THREE, extras)`.
- **Interactive Controls & HUD**: Provide damped OrbitControls (drag orbit, wheel zoom, right-drag pan, reset camera), turntable toggle, wireframe inspection, drag-and-drop asset loading (`.glb`, `.ply`, `.spz`), and live renderer/FPS/primitive telemetry.

---

## 2. Real-Time glTF 2.0 / GLB Delivery Budgets

| Target Platform | Triangle Budget (Hero) | Max Texture Res | Compression | Target File Size |
|---|---|---|---|---|
| Mobile / Instant Web Embed | `15k - 50k tris` | `1024 x 1024` | Draco mesh + WebP/KTX2 | `< 5 MB` |
| Desktop WebGPU Showroom | `50k - 200k tris` | `2048 x 2048` | Draco mesh + KTX2 (UASTC/ETC1S) | `< 15 MB` |
| Architectural Walkthrough | `200k - 500k tris` | `2048 x 2048` atlased | Instancing + KTX2 | `< 25 MB` |

- **Blender GLB Export Settings**: Always export with `export_yup = True` (converts Blender Z-up to glTF Y-up), `export_apply = True` (bakes modifiers), `export_tangents = True` (when normal maps are present), and PBR materials mapped to Principled BSDF (metallic-roughness workflow).
- **Binary Integrity**: Validate every exported `.glb` against glTF 2.0 magic (`0x46546C67`), version `2`, exact chunk alignment, and zero missing external buffers (`assert_glb_valid`).

---

## 3. 3D Gaussian Splatting (3DGS) Capture & Delivery Pipeline

- **Capture & SfM Hygiene**: Shoot `60 - 180` sharp, non-blurred photographs with fixed exposure/white balance, `>= 60%` overlap, and full 360-deg coverage around the subject. Avoid reflective mirrors and moving background crowds.
- **Splat Optimization & Pruning**:
  - Prune low-opacity floaters (`opacity < 0.02`) and oversized background gaussians prior to export.
  - Limit spherical harmonics to `SH degree 1` or `2` for web delivery to cut payload size by `40-65%` with minimal specular loss.
  - Compress raw `.ply` splats into `.spz` or quantized `.splat` (`~10x` smaller, `< 20 MB` for `300k-500k` splats) for fast progressive browser streaming.
- **Coordinate Alignment**: Align the splat's ground plane cleanly to `Y = 0` (WebGPU/Three.js Y-up) and center the hero bounding box at `(0, 0, 0)` so OrbitControls pivots naturally around the subject.
