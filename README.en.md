# Omni3D Studio (`/omni3d` | `$omni3d` | `o3d`)

[中文主页 (README.md)](README.md) | [Windows Detailed Setup Guide](docs/INSTALL_WINDOWS.md)

**Cross-Harness, Hardware-Decoupled, MIT-Licensed Industrial Cinema 3D Agent Skill Suite.**

![Storm Temple Armillary — 2.39:1 Anamorphic Cinema Render](docs/images/showcase_storm_temple_wide.jpg)

Turn a single sentence into cinema 2K/4K 3D films (Multi-Layer OpenEXR 2.0 + ACEScg/AgX + `-14.0 LUFS` ThinkSound V2A / CC0 spatial audio), true-physics simulations (Project Chrono 10 / Genesis 1.5 / Houdini 22 / MuJoCo 4), industrial CAD/USD/GLB packages, or offline WebGPU/3DGS showrooms.

## Highlights

- **25 Smoke-Verified Multi-Domain Engines (`o3d route` / `o3d engines`)**: Blender 5.x, SideFX Houdini 22, Unreal Engine 5, Adobe After Effects 2026 (32-bit Multi-Pass Satsuei), Godot 4, Project Chrono 10 (`pychrono`), Genesis 1.5, MuJoCo 4, `libuipc` CUDA (192Hz hair/soft-body IPC), FlowHMR (0.46B GRPO + SAM 3D Body + WiLoR), HY-Motion-1.0, Build123d, Hunyuan3D-2mini, ShadowThresholdMap (16-bit Anime Face SDF), PyMeshLab, Open3D, Photo-to-PBR, `gltfpack`, Rhubarb Lip Sync, ThinkSound (`Apache-2.0` on-demand V2A Foley), ACE-Step-1.5 (on-demand local BGM), `pycolmap`, Brush (WGPU 3DGS), and Mitsuba 3.
- **Pure MIT Core + Isolated Subprocesses**: Zero `import bpy` / `hou` / `unreal` inside `o3d/`; all external DCCs run via `bridges/*/` and RAM/GPU-guarded `o3d.run_queue`.
- **Direct Review Mode (`o3d review`) + Guard Hook (`hooks/omni3d_guard.py`)**: Optional 3-Gate HITL checkpoints (Style Frames → Clay Animatic before heavy sims → Keyframes + ETA) enforced by PreToolUse hook.
- **Zero-Token Hard Audit (`o3d audit`)**: Geometry/optical/temporal/EXR/BVH-penetration checks + 4-gate physics & inertial-camera audit (`o3d audit --dynamics`) + on-demand `-14.0 LUFS` audio audit (`o3d audit --audio`) + physically read-only `o3d-supervisor`.
- **Compact 16-Tool Stdio MCP Server (`omni3d-mcp`, -85% token footprint) & Single All-in-One Skill (`omni3d`)**: 8-Harness installer (`o3d install`) supporting Antigravity, Claude Code, Codex, Cursor, Windsurf, Cline/Roo, OpenCode, and WorkBuddy.

## Quick Start

```powershell
# Windows one-line interactive wizard
irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
```

```bash
# Manual install (Windows / macOS / Linux)
git clone https://github.com/holoiallo/omni3d-studio.git
cd omni3d-studio
python -X utf8 -m o3d setup --profile standard --add-to-path
python -X utf8 install.py --target all --detected-only
o3d doctor --smoke --json
```

## License

MIT License — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
