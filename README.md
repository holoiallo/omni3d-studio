# Omni3D Studio (`/omni3d` | `$omni3d` | `o3d`)

[中文文档 (README.zh-CN.md)](README.zh-CN.md) | [Windows Detailed Setup Guide](docs/INSTALL_WINDOWS.md)

**Cross-Harness, Hardware-Decoupled, MIT-Licensed Industrial Cinema 3D Agent Skill Suite.**

![Storm Temple Armillary — 2.39:1 Anamorphic Cinema Render](docs/images/showcase_storm_temple_wide.jpg)

*Real Omni3D Studio render: **Storm Temple Armillary** (2.39:1 Anamorphic, Build123d CAD Armillary + Houdini FLIP Waterfall + Vellum Cloth + Volumetric God Rays + Cycles ACEScg/AgX + `-14.0 LUFS` 6-Stem CC0 Spatial Audio).*

Turn a single sentence into:
- **Cinema 2K/4K 3D Films**: Multi-Layer OpenEXR 2.0 -> ACEScg/AgX optical grading (`o3d comp grade`) + `-14.0 LUFS` 3D spatial Foley audio (`o3d audio mix`),
- **Industrial 3D Asset Packages**: Quad-retopologized + `xatlas` 0%-overlap UV + Cycles cage-baked OpenPBR `.blend` / `OpenUSD` / `gltfpack` `.glb` / `.fbx` / ISO-10303 `.step` / 100% watertight `.stl` / `CoACD` SimReady `URDF`, or
- **Interactive WebGPU / 3DGS Real-Time Showrooms**: Offline-capable `< 3s` first paint viewer.

---

## Real Multi-Domain Showcase (100% Rendered by Omni3D Studio)

| Precision CAD & Hard-Surface Macro (D1 / D6) | Photorealistic Botanical Environment (D2) |
| :---: | :---: |
| ![Macro Wet Bronze Gears & Amber Core](docs/images/showcase_storm_temple_macro.jpg) | ![Morning Meadow Valley Ecosystem](docs/images/showcase_morning_meadow.jpg) |
| *Build123d beveled bronze gears, amber crystal refraction & wet specular micro-detail* | *Procedural valley terrain, Geometry Nodes foliage scattering & atmospheric depth* |

| Organic Character Groom & Macro Eyes (D3) | Houdini FLIP Fluid + Velocity Motion Blur (D4) |
| :---: | :---: |
| ![Woodland Fox Sage Macro Closeup](docs/images/showcase_fox_sage_macro.jpg) | ![Amber Tea FLIP Pour & Crown Splash](docs/images/showcase_amber_tea_flip.jpg) |
| *Hair/fur groom, 4-part cornea/iris eye rig & woven linen micro-displacement* | *1.2 mm Houdini FLIP fluid, 3-stage VDB surfacing, velocity motion blur & dynamic wetmap* |

### Built-In Engineering QA & Multi-Layer OpenEXR 2.0 Verification (`o3d audit` & `o3d comp grade`)

Every hero deliverable passes automated geometric, optical, temporal, EXR-layer, and audio gates before final delivery — verified by an independent physically read-only `o3d-supervisor`:

![Multi-Layer OpenEXR 2.0 AOV & Volumetric God-Ray Breakdown](docs/images/qa_storm_temple_aov.jpg)

| Full-Scene Clay Wireframe & Scale Plate | Houdini FLIP Mesh Wireframe vs Float32 Velocity Field (`\|v\|`) |
| :---: | :---: |
| ![Full-Scene Wireframe Scale Plate](docs/images/qa_storm_temple_wireframe.jpg) | ![FLIP Fluid Wireframe & Velocity Field](docs/images/qa_fluid_wireframe_velocity.jpg) |

---

## Core Architecture

- **Pure MIT Core + Isolated DCC Subprocesses**: Core `o3d/` contains **zero `import bpy` / `hou` / `unreal`**. All Blender (4.2–5.x), Houdini, UE5, Godot, and Natron operations execute through subprocess bridges (`bridges/*/`) with atomic JSON IPC and a cross-process RAM-guarded queue (`o3d.run_queue`).
- **18-Engine Intelligent Router (`o3d route` / `o3d engines`)**: Automatically profiles hardware and selects optimal open-source or commercial engines per sub-task instead of forcing everything into Blender.
- **8-Harness Single-Source Installer (`install.py` / `o3d install`)**: Registers skills, commands, specialized agents, a physically read-only `o3d-supervisor`, PreToolUse guard hooks, and the `omni3d-mcp` stdio server for **Antigravity, Claude Code, Codex, Cursor, Windsurf, Cline/Roo, OpenCode, and WorkBuddy** — tracked by SHA-256 manifest for clean atomic uninstall.
- **Zero-Token Optical & Geometric Audit Gate (`o3d audit`)**: Blocks non-manifold hero meshes, floating objects, unintended interpenetrations, `#FF00FF` missing textures, temporal flicker, EXR layer/resolution mismatches, and silent or rumble-contaminated audio before delivery.
- **Federated CC0 Asset Hub (`o3d hub`)**: Keeps this Git repository lightweight (~3 MB) while providing on-demand CC0 HDRIs, PBR textures, 3D models, OpenVDB volumes, CMU BVH mocap, IES profiles, CC0 SFX, and local asset library mounting.

---

## Quick Start (Windows 10 / 11)

> For troubleshooting, proxy mirrors, Chinese username encoding tips, or manual step-by-step setup, see [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md).

### Option A: One-Line PowerShell Installer (Recommended)

Open **Windows Terminal** or **PowerShell** and run:

```powershell
irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
```

The interactive wizard will:
1. Check Python >= 3.12 (offering automatic `winget` install if missing) and clone into `%USERPROFILE%\omni3d-studio`.
2. Provision an isolated virtual environment under `%USERPROFILE%\.omni3d\venv` (uses `uv` if installed, otherwise automatically falls back to standard `python -m venv` + `pip`).
3. Let you pick **optional 3D software groups** (`core`, `cad`, `mesh`, `lookdev`, `vfx`, `realtime`, `character`, `photogrammetry`) and **optional CC0 starter asset packs**.
4. Safely add `%USERPROFILE%\.omni3d\venv\Scripts` and `%USERPROFILE%\.omni3d\bin` to your Windows User `PATH`.
5. Register Omni3D Studio into your installed AI Agent Harnesses and run `o3d doctor`.

### Option B: Clone & Non-Interactive Install

```powershell
git clone https://github.com/holoiallo/omni3d-studio.git
cd omni3d-studio

# Standard install + core software (Blender + FFmpeg + gltfpack) + CC0 HDRI/PBR starter packs
.\scripts\install-windows.ps1 -NonInteractive -Profile standard -Software "core" -Assets "studio-hdri,pbr-essentials"
```

### Option C: Manual Python CLI Install (Windows / macOS / Linux)

```bash
git clone https://github.com/holoiallo/omni3d-studio.git
cd omni3d-studio

# 1. Create isolated O3D_HOME runtime venv & install packages (auto-uses uv or falls back to pip)
python -X utf8 -m o3d setup --profile standard --add-to-path

# 2. Register across AI agent harnesses already installed on this machine
python -X utf8 install.py --target all --detected-only

# 3. Verify environment, GPU, Blender, and engines (open a new terminal so `o3d` is on PATH)
o3d doctor --json
```

> **Tip**: Set `O3D_HOME` (or pass `--home D:\Omni3DHome`) if you want caches, venvs, and downloaded assets stored on a secondary drive instead of `~/.omni3d`.

---

## On-Demand 3D Software & Multi-Engine Installation

You **do not** need to install all 18 engines upfront. Only **Blender (>= 4.2)** and **FFmpeg** are needed for core 3D film and asset workflows; everything else can be installed on demand at any time:

```bash
# View all presets and individual software packages
o3d setup --list-software

# Preview without installing
o3d setup --software core,cad,lookdev --software-only --dry-run

# Install on demand (uses winget on Windows, GitHub portable zips, or venv pip)
o3d setup --software core --software-only
o3d setup --software cad,mesh --software-only
```

### Software Presets (`--software <preset>`)

| Preset | Included Software / Packages | Target Domains |
| --- | --- | --- |
| `core` | Blender (>= 4.2), FFmpeg, `gltfpack` | Required baseline for D1–D7 |
| `cad` | FreeCAD + `build123d`, `manifold3d`, `coacd` | D6 Industrial CAD / STEP / STL / SimReady URDF |
| `mesh` | Instant Meshes + `pymeshlab`, `open3d`, `trimesh`, `xatlas` | D1/D3 Quad Retopology, Mesh Repair, UVs |
| `lookdev` | Material Maker + Natron | Procedural PBR & 32-bit Multi-Layer OpenEXR Compositing |
| `vfx` | `mujoco`, `warp-lang` (NVIDIA Warp), Natron + Houdini guide | D4 Fluid / Cloth / Pyro / GPU Physics |
| `realtime` | Godot 4, Brush (WGPU 3DGS), `gltfpack` | D7 Real-Time / WebGPU / 3D Gaussian Splatting |
| `character` | Rhubarb Lip Sync, Instant Meshes, `py-mesh` | D3 Character Rigging, Retopo & Lip-Sync |
| `photogrammetry` | `pycolmap`, Brush (WGPU 3DGS) | D7 Photo-to-3DGS Reconstruction |

### Account-Gated / Proprietary Engines (Auto-Detected After Install)

| Engine | License | Installation |
| --- | --- | --- |
| **SideFX Houdini** (`hython` / `husk`) | Apprentice (Free non-commercial) / Indie / FX | Install via [SideFX Houdini Apprentice](https://www.sidefx.com/products/houdini-apprentice/), then run `o3d doctor` |
| **Unreal Engine 5** (`UnrealEditor-Cmd`) | UE EULA | Install via [Epic Games Launcher](https://www.unrealengine.com/download), then run `o3d doctor` |

---

## Companion Asset Libraries (On-Demand CC0 & Local Mounts)

The repository bundles lightweight zero-config starters right out of the box:
- **20 photometric `.ies` lighting profiles** (`assets/ies/`)
- **3 reusable `.blend` kits** (`assets/kits/`: OpenPBR materials, camera/lighting rig, Geometry Nodes helpers)
- **Offline WebGPU/3DGS viewer template** (`assets/webgpu_viewer/`)

### 1. Download Curated CC0 Starter Packs into `O3D_HOME`

```bash
# List available CC0 starter packs
o3d hub bootstrap --list

# Download selected packs (default 1k for fast start; pass --res 2k for higher resolution)
o3d hub bootstrap studio-hdri pbr-essentials --res 1k
o3d hub bootstrap sfx-starter vdb-starter

# Or download all 4 packs at once
o3d hub bootstrap all --res 1k
```

| Pack | Contents | License | Approx. Size |
| --- | --- | --- | --- |
| `studio-hdri` | 3 HDRIs (studio softbox, overcast daylight, dramatic night) via Poly Haven | CC0 | 15–40 MB (1k) |
| `pbr-essentials` | 4 PBR texture sets (concrete, metal, wood, stone) via Poly Haven / ambientCG | CC0 | 25–60 MB (1k) |
| `sfx-starter` | 4 Foley/ambience WAV clips (impact, whoosh, rain, footstep) via Kenney / Openverse | CC0 | 2–15 MB |
| `vdb-starter` | OpenVDB smoke/cloud volumetric reference | CC0 | 10–35 MB |

### 2. Search & Fetch On Demand During Any Project

```bash
o3d hub search hdri "sunset"
o3d hub get polyhaven studio_small_09 --res 2k
o3d hub search texture "brushed steel"
o3d audio search "thunder rain" --role ambience
```

### 3. Mount Your Own Local Asset Libraries (Zero Copying)

Already have Megascans, Poliigon, HDRI folders, or a local SFX drive? Index them in place:

```bash
o3d hub mount "D:\3D_Assets\Textures" --name my_pbr
o3d hub mount "D:\Audio\SFX" --name my_sfx
o3d hub list-mounts
o3d hub search --source local "copper"
```

---

## Supported AI Agent Harnesses

| Harness | Target Flag | Installed Artifacts |
| --- | --- | --- |
| **Antigravity** | `--target antigravity` | Plugin bundle (`skills/`, `rules/`, `agents/`, `references/`, `hooks.json`, `mcp_config.json`) |
| **Claude Code** | `--target claude` | `~/.claude/skills/`, `commands/omni3d.md`, `agents/`, `PreToolUse` hook, `.claude.json` MCP |
| **Codex** | `--target codex` | `~/.codex/skills/`, `rules/omni3d-rules.md`, `config.toml` MCP |
| **Cursor** | `--target cursor` | `~/.cursor/skills/`, `rules/omni3d-rules.mdc`, `commands/`, `mcp.json` |
| **Windsurf** | `--target windsurf` | `~/.codeium/windsurf/skills/`, `rules/`, `workflows/`, `mcp_config.json` |
| **Cline / Roo** | `--target cline` | `~/.cline/skills/`, `rules/`, `workflows/`, `mcp_settings.json` |
| **OpenCode** | `--target opencode` | `~/.config/opencode/skills/`, `commands/`, `rules/`, `opencode.json` |
| **WorkBuddy** | `--target workbuddy` | `~/.workbuddy/skills/`, `rules/`, `agents/`, `mcp_config.json` |

Clean atomic uninstall at any time:

```bash
python install.py --target all --uninstall
```

---

## Example CLI Workflow

```bash
# 1. Enrich prompt & generate multi-engine routing plan
o3d route "Dark studio luxury mechanical watch exploded macro commercial" --enrich --tier pro --out ./work/route.json --json

# 2. Compile scene spec + OTIO timeline & build Blender scene
o3d director compile "Dark studio luxury mechanical watch exploded macro commercial" --domain D1 --out ./work/d1
o3d build ./work/d1/spec.json --scene-out ./work/d1/scene.blend

# 3. Run zero-token geometric/optical audit & generate engineering plates
o3d audit ./work/d1/scene.blend --spec ./work/d1/spec.json --out ./work/d1/audit

# 4. Plan, mix (-14.0 LUFS), and render with audio
o3d audio render --preset d1_watch --duration 3.0 --out ./work/d1/master.wav
o3d render ./work/d1/scene.blend --engine cycles --audio ./work/d1/master.wav --out ./work/d1/final
```

---

## Running Tests

```bash
pytest -q
```

## License

MIT License — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
