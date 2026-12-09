# Omni3D Studio (`/omni3d` | `$omni3d` | `o3d`)

[中文主页](README.md) | [Windows Detailed Setup Guide](docs/INSTALL_WINDOWS.md)

**Cross-harness, MIT-licensed all-in-one 3D production skill suite for AI coding agents.**
Turn a single prompt into **cinema / theatrical anime 3D shorts**, **true-physics simulations & industrial CAD/USD/GLB assets**, or **offline WebGPU / 3DGS showrooms**.

![Storm Temple Armillary — 2.39:1 Anamorphic Cinema Render](docs/images/showcase_storm_temple_wide.jpg)

*Storm Temple Armillary — Build123d CAD + Houdini FLIP/Vellum + Cycles ACEScg/AgX + `-14.0 LUFS` spatial audio*

---

## Showcase Gallery

> 100% rendered directly by Omni3D Studio multi-engine pipelines.

| Theatrical Anime NPR & 32-bit Satsuei (D5) | Anime Portrait: Face SDF + Collision-Free Hair (D3) |
| :---: | :---: |
| ![Blue Hour Vending Overlook](docs/images/showcase_blue_hour_overlook.jpg) | ![Blue Hour Anime Portrait](docs/images/showcase_blue_hour_portrait.jpg) |
| *Blender `Hurray!` cel shading + 32-bit `MaskRGB`/`DepthMist` multi-pass post* | *16-bit Face SDF shadows + `libuipc` 192Hz CUDA hair/hand IPC collision* |

| Rainy Mountain GT3 Drift Dynamics (D4) | Parametric Mechanical Tourbillon CAD (D6 / D1) |
| :---: | :---: |
| ![Rainy Night GT3 Drift](docs/images/showcase_rainy_gt3_drift.jpg) | ![Mechanical Tourbillon Movement](docs/images/showcase_tourbillon_cad.jpg) |
| *Project Chrono 10 suspension/tire physics + inertial chase cam* | *Build123d precision gear train + Cycles AgX brushed metal & bokeh* |

| Nested Dielectric Crystal & Ice Optics (D1) | Houdini FLIP Fluid & Velocity Blur (D4) |
| :---: | :---: |
| ![Whiskey Crystal Tumbler](docs/images/showcase_whiskey_crystal.jpg) | ![Amber Tea FLIP Splash](docs/images/showcase_amber_tea_flip.jpg) |
| *Build123d faceted tumbler + condensation droplets + brass caustics* | *1.2 mm Houdini FLIP solver + 3-stage VDB meshing + dynamic Wetmap* |

| Organic Fur, Multi-Layer Eyes & Cloth (D3) | Photoreal Nature & Backlit Foliage (D2) |
| :---: | :---: |
| ![Fox Sage Macro](docs/images/showcase_fox_sage_macro.jpg) | ![Morning Meadow Valley](docs/images/showcase_morning_meadow.jpg) |
| *Dense hair groom + 4-layer cornea/iris + micro-displaced weave* | *Procedural valley terrain + Geometry Nodes scattering + atmospheric depth* |

### Automated QA & Multi-Layer OpenEXR Inspection (`o3d audit`)

Every delivery generates 32-bit OpenEXR AOV breakdowns, wireframe scale checks, and fluid velocity diagnostics verified by the read-only `o3d-supervisor`:

![Multi-Layer OpenEXR 2.0 6-Pass AOV Breakdown](docs/images/qa_storm_temple_aov.jpg)

| Full-Scene Wireframe & Scale Check | FLIP Mesh Wireframe vs Float32 Velocity (`\|v\|`) |
| :---: | :---: |
| ![Full-Scene Wireframe QA](docs/images/qa_storm_temple_wireframe.jpg) | ![FLIP Velocity QA](docs/images/qa_fluid_wireframe_velocity.jpg) |

---

## Core Capabilities

| Pillar | Summary |
| --- | --- |
| **25-Engine Smart Router** | `o3d route` probes local hardware and orchestrates **Blender 5 / Houdini 22 / UE5 / AE 2026 / Godot 4**, **Project Chrono 10 / Genesis 1.5 / MuJoCo 4 / libuipc CUDA**, and **FlowHMR / HY-Motion-1.0 / Hunyuan3D / Build123d / Brush 3DGS / Mitsuba 3** |
| **Anime NPR Pipeline** | Built-in `Hurray!` / `Popreq` cel shading, 16-bit Face SDF, 3-tier physics (up to `libuipc` 192Hz CUDA hair collision), and open-source / AE 32-bit multi-pass Satsuei grading |
| **Zero-Token Audit & Direct Review** | `o3d audit` catches non-manifold meshes, BVH penetrations, bad exposure, fake vehicle physics, and loudness errors; optional 3-Gate Direct Review (Style Frames → Clay Animatic → Keyframes + ETA) + read-only `o3d-supervisor` |
| **On-Demand Audio** | Silent (`-an`) by default; activates **ThinkSound** V2A Foley, **ACE-Step-1.5** local BGM, and CC0 spatial mixing (`-14.0 LUFS`) only when requested |
| **Clean MIT & Compact MCP** | Zero `import bpy` in `o3d/`; isolated subprocess bridges & queue guard; single `omni3d` skill + **16-tool** compact stdio MCP (-85% schema footprint) + zero-copy CC0 asset hub (`o3d hub`) |

---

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

**Supported 8 AI Harnesses** (atomic uninstall via `python install.py --target all --uninstall`):
`Antigravity` · `Claude Code` · `Codex` · `Cursor` · `Windsurf` · `Cline / Roo` · `OpenCode` · `WorkBuddy`

---

## Common CLI Commands

```bash
o3d route "Rainy mountain GT3 drift chase shot" --enrich --tier pro --out ./work/route.json --json
o3d setup --software core,cad --software-only
o3d hub bootstrap studio-hdri pbr-essentials --res 1k
o3d build ./work/spec.json --scene-out ./work/scene.blend
o3d audit ./work/scene.blend --spec ./work/spec.json --out ./work/audit
pytest -q
```

---

## License

MIT License — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
