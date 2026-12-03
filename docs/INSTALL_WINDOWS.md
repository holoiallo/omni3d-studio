# Windows 10 / 11 Detailed Installation & Expansion Guide

[返回中文主页 (README.md)](../README.md) | [English README](../README.en.md)

This guide walks Windows users from a completely fresh machine to a verified Omni3D Studio setup, including optional 3D engines, companion CC0 asset libraries, secondary-drive (`D:`/`E:`) storage, and common Windows troubleshooting.

---

## 1. Prerequisites

| Component | Requirement | Quick Install Command (PowerShell) |
| --- | --- | --- |
| **OS** | Windows 10 (1903+) or Windows 11 (64-bit) | — |
| **Python** | **3.12+** (must be on PATH) | `winget install --id Python.Python.3.12 -e` |
| **Git** | Latest Git for Windows | `winget install --id Git.Git -e` |
| **Blender** | **4.2 – 5.x** (core 3D engine) | `winget install --id BlenderFoundation.Blender -e` |
| **FFmpeg** | Required for MP4 / Audio mastering | `winget install --id Gyan.FFmpeg -e` |
| **uv** *(Optional)* | Speeds up Python package installs 5–10× | `winget install --id astral-sh.uv -e` |

> **Note**: `uv` is optional. If `uv` is not installed, `o3d setup` automatically falls back to Python's built-in `venv` + `pip`.

---

## 2. Fast Path: PowerShell Bootstrap Installer

### Interactive Menu (Recommended)

```powershell
# Run directly from GitHub (clones into %USERPROFILE%\omni3d-studio)
irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
```

Or if you already cloned the repo:

```powershell
cd omni3d-studio
.\scripts\install-windows.ps1
```

### Non-Interactive / Custom Drive Example (Save C: Drive Space)

If you want the Python venv, downloaded HDRI/PBR caches, and portable tools stored on `D:\Omni3DHome`:

```powershell
.\scripts\install-windows.ps1 `
  -NonInteractive `
  -Profile standard `
  -HomeDir "D:\Omni3DHome" `
  -Software "core,cad" `
  -Assets "studio-hdri,pbr-essentials" `
  -Harnesses "detected"
```

After finishing, **open a new PowerShell window** (so the updated User `PATH` takes effect) and run:

```powershell
o3d doctor
```

---

## 3. On-Demand 3D Software Matrix (Install Only What You Need)

You can add or inspect optional engines at any time without reinstalling the base environment:

```powershell
# Print full list of presets & individual software IDs
o3d setup --list-software

# Preview commands before running
o3d setup --software core,lookdev --software-only --dry-run
```

### A. Free Open-Source Desktop Software (`winget`)

```powershell
# Blender + FFmpeg + gltfpack
o3d setup --software core --software-only

# Individual desktop apps
o3d setup --software freecad --software-only     # Parametric CAD (D6)
o3d setup --software godot --software-only       # MIT Real-Time 3D Engine (D7)
o3d setup --software natron --software-only      # 32-bit Multi-Layer OpenEXR Compositor
```

### B. Portable GitHub Tools (Extracted into `<O3D_HOME>\tools\`, Zero Registry Pollution)

```powershell
o3d setup --software gltfpack,rhubarb --software-only
o3d setup --software material_maker,instant_meshes,brush --software-only
```

### C. Python 3D Engine Packages (Installed into `<O3D_HOME>\venv`)

```powershell
o3d setup --software py-cad --software-only      # build123d, manifold3d, coacd
o3d setup --software py-mesh --software-only     # pymeshlab, open3d, trimesh, xatlas
o3d setup --software py-sim --software-only      # mujoco (robotics & rigid-body contact; use venv-physics for Genesis / env-chrono for PyChrono)
o3d setup --software py-render --software-only   # mitsuba (differentiable path tracer)
o3d setup --software py-sfm --software-only      # pycolmap (photogrammetry)
o3d setup --software py-ai3d --software-only     # huggingface-hub, opencv-python-headless
```

### D. Account-Gated Commercial / Free-Tier Software

- **SideFX Houdini (Apprentice Free / Indie / FX)**:
  1. Download and install via SideFX Launcher: <https://www.sidefx.com/products/houdini-apprentice/>
  2. Run `o3d doctor --smoke` — Omni3D automatically detects `hython.exe`, detects Apprentice vs Indie/FX license limits, and enables FLIP / Pyro / Vellum / POP pipelines.
- **Unreal Engine 5**:
  1. Install via Epic Games Launcher: <https://www.unrealengine.com/download>
  2. Run `o3d doctor` — Omni3D detects `UnrealEditor-Cmd.exe` automatically.

---

## 4. Companion Asset Libraries Setup

All downloaded assets live in `<O3D_HOME>\hub-cache` and are attributed automatically when generating `CREDITS.md`.

### Curated CC0 Starter Packs

```powershell
# View available packs & sizes
o3d hub bootstrap --list

# Install lighting + PBR essentials (1k = fast download, 2k = production detail)
o3d hub bootstrap studio-hdri pbr-essentials --res 1k

# Install Foley SFX + OpenVDB smoke/cloud starters
o3d hub bootstrap sfx-starter vdb-starter
```

### Mount Existing Local Asset Drives (No Duplication)

```powershell
o3d hub mount "E:\Assets\PolyHaven" --name polyhaven_local
o3d hub mount "E:\Assets\SFX" --name sfx_local
o3d hub list-mounts
```

### Optional Cloud / API Asset Keys

Omni3D works **100% free with zero API keys** via Poly Haven (CC0), ambientCG (CC0), Openverse/Freesound (CC0), Kenney SFX (CC0), OpenVDB, and CMU BVH.
If you also want Sketchfab downloads, set an environment variable:

```powershell
[Environment]::SetEnvironmentVariable("SKETCHFAB_API_TOKEN", "<your-token>", "User")
```

---

## 5. Registering / Updating AI Agent Harnesses

```powershell
# Register only harnesses detected under %USERPROFILE%
python -X utf8 install.py --target all --detected-only --force

# Or register specific harness(es)
python -X utf8 install.py --target antigravity,claude,cursor,codex --force

# Uninstall cleanly (preserves your own user configs & other MCP servers)
python -X utf8 install.py --target all --uninstall
```

> `install.py` automatically detects `<O3D_HOME>\venv\Scripts\python.exe` so `omni3d-mcp` always launches with all required Python dependencies even if you invoke `install.py` from system Python.

---

## 6. Windows Troubleshooting

### 1. PowerShell Execution Policy blocks `.ps1` script
Run the current session with bypass scope (does not change permanent machine policy):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install-windows.ps1
```

### 2. `o3d` command not found right after installation
User `PATH` changes only apply to **newly opened terminals**. Close and reopen PowerShell, or refresh PATH in the current shell:

```powershell
$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
o3d --version
```

### 3. Chinese / Non-ASCII Characters in Windows Username (`C:\Users\张三\...`)
Some native C++ extensions (like OpenVDB/Blender addons) occasionally dislike non-ASCII paths. Avoid this completely by placing `O3D_HOME` on an ASCII path:

```powershell
o3d setup --profile standard --home "D:\Omni3DHome" --add-to-path
```

### 4. Blender Installed in a Non-Standard Directory
Point Omni3D directly to your `blender.exe` once (persisted in `~/.omni3d/config.json`):

```powershell
o3d setup --software-only --blender "D:\Apps\Blender 5.0\blender.exe"
o3d doctor
```

### 5. Slow PyPI / GitHub Downloads in Restricted Networks
Set standard `PIP_INDEX_URL` / `UV_INDEX_URL` or `HTTPS_PROXY` before running `o3d setup`:

```powershell
$env:PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
$env:UV_DEFAULT_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
o3d setup --profile standard
```
