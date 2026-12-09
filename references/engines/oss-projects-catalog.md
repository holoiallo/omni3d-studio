# Open-Source 3D Ecosystem & Free On-Demand Asset Catalog

This catalog documents the verified open-source 3D projects, zero-auth free online asset APIs, AI-3D texturing/rigging repositories, and agentic DCC MCP bridges integrated or tracked by **Omni3D Studio**.

> **Zero Bulk Download Policy**: Online asset providers in `o3d hub` NEVER clone multi-gigabyte repositories or dump entire libraries locally. They cache only lightweight JSON catalog indexes (with 24h TTL) under `<O3D_HOME>/hub-cache/indexes/` and lazily download individual requested assets on demand.

---

## 1. Free Online On-Demand Asset Libraries (`o3d hub`)

| Provider ID | Domains | Auth Required | License | On-Demand Cache & Unpacking Behavior |
|---|---|---|---|---|
| `polyhaven` | `hdri`, `textures`, `materials`, `models` | No | `CC0` | Fetches full PBR map bundles (`Diffuse`, `nor_gl`, `Rough`, `arm`, `Displacement`, `AO`) or complete `.gltf` + `include` companion `.bin`/textures preserving relative paths. |
| `ambientcg` | `materials`, `textures`, `hdri`, `models` | No | `CC0` | Downloads single-asset ZIP (`1k`/`2k`/`4k`), safely extracts with zip-slip/zip-bomb guards into `unpacked/`, and auto-indexes `pbr_maps` (`albedo`, `normal`, `roughness`, `metallic`, `ao`, `displacement`). |
| `quaternius` | `models` | No | `CC0` | Caches GitHub tree index of **1,545 stylized/modular `.glb` models** (`trebeljahr/quaternius-showcase`), downloads only the requested `.glb` via `raw.githubusercontent.com`. |
| `materialmaker` | `materials`, `textures` | No | `CC0` / `CC-BY` | Searches **2,000+ procedural `.ptex` materials** (`www.materialmaker.org/api/getMaterials`) and fetches single `.ptex` graphs on demand (for direct PBR map extraction prefer `ambientcg`, `polyhaven`, or `o3d engines run pbr`). |
| `khronos` | `models` | No | `CC0` / `CC-BY-4.0` | Indexes `KhronosGroup/glTF-Sample-Assets` `model-index.json` and downloads individual PBR `.glb` showcase/conformance models on demand. |
| `matsynth` | `materials`, `textures` | No | Mixed (recorded per asset) | Queries Hugging Face `gvecchio/MatSynth` datasets-server and downloads available PBR map channels (`albedo`, `normal`, `roughness`, `metallic`, `displacement`). |
| `openvdb` | `vdb` | No | `CC-BY-SA-3.0` | ASWF OpenVDB reference smoke, fire, explosion, cloud, and SDF volumes. |
| `cmu_bvh` | `bvh` | No | `CMU-MoCap-Free` | CMU Graphics Lab human locomotion/action `.bvh` motion-capture clips. |
| `ies` | `ies` | No | `CC0` | Built-in `assets/ies/` + procedural IESNA LM-63-2002 luminaire profiles. |
| `audio` | `audio` | Optional (`FREESOUND_API_KEY`) | `CC0` / `CC-BY-SA` | Freesound API (when key set) or keyless Wikimedia Commons open audio. |
| `local` | All | No | `Local` | Idempotent directory mounts (`o3d hub mount <dir>`) for external disk libraries with Rocketbox `.fbx` + `Textures/*.tga` pairing. |

---

## 2. Open-Source AI-3D Geometry, PBR Texturing & Auto-Rigging Projects

| Project | Repository | Role in Omni3D Pipeline | Integration Status |
|---|---|---|---|
| **Hunyuan3D-2 / 2.1** | `Tencent-Hunyuan/Hunyuan3D-2` / `Hunyuan3D-2.1` | Image-to-3D DiT shape generation + `Hunyuan3D-Paint` multi-view PBR texture synthesis (albedo, roughness, metallic) | **Shape ready locally** (`hunyuan3d`); pair with `pbr_extractor` (`o3d engines run pbr`) + `o3d hub` CC0 PBR for textured hero assets |
| **TRELLIS / TRELLIS.2** | `microsoft/TRELLIS` / `microsoft/TRELLIS.2` | Native sparse-voxel O-Voxel image-to-3D generating clean geometry + full PBR channels (Base Color, Roughness, Metallic, Alpha) | Tracked in `o3d.foundry` (`trellis` slot) |
| **PartCrafter** | `wgsxm/PartCrafter` | Structured part-level 3D generation producing seam-separated movable sub-parts | Tracked in `o3d.foundry` (`partcrafter` slot) |
| **UniRig** | `VAST-AI-Research/UniRig` | SIGGRAPH autoregressive skeleton & skinning-weight predictor ("One Model to Rig Them All") trained on Rig-XL | Recommended next install for D3 automated character rigging |
| **TripoSG** | `VAST-AI-Research/TripoSG` | Fast diffusion-to-mesh geometry synthesis | Tracked in `o3d.foundry` (`triposg` slot) |

---

## 3. Open-Source Agentic DCC Bridges & MCP Ecosystems

Use these reference architectures when extending `o3d` engine bridges or authoring custom `o3d engines exec` scripts:

1. **Unreal Engine 5 Automation**:
   - `ChiR24/Unreal_mcp` (`McpAutomationBridge` + Editor Python Subsystems: `EditorActorSubsystem`, `LevelEditorSubsystem`, `MaterialEditingLibrary`, `MoviePipelineQueueSubsystem`, PCG, Sequencer).
   - `EpicGames/BlenderTools` (`Send2UE` naming, LOD, collision hull, and coordinate conventions).
2. **SideFX Houdini Procedural & VFX**:
   - `oculairmedia/houdini-mcp`, `JTCHE/houdini-mcp`, `healkeiser/fxhoudinimcp` (`hrpyc` / `hython` HOM node graph inspection, `find_error_nodes`, sequential DOP cooking, OpenVDB/OBJ export).
3. **Blender Headless & Interactive**:
   - `ahujasid/blender-mcp` / `naab007/blender_mcp` (BMesh, Cycles/EEVEE shader nodes, Grease Pencil, camera tracking).
4. **Open Standards Spine**:
   - `PixarAnimationStudios/OpenUSD` (`usd-core`, `.usda`/`.usdc`/`.usdz` interchange), `AcademySoftwareFoundation/OpenColorIO` (AgX/ACEScg), `KhronosGroup/glTF-Sample-Assets` (PBR GLB conformance).
