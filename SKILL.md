---
name: omni3d
description: >
  All-in-one cross-harness 3D production skill (`/omni3d` & `$omni3d`) for Omni3D Studio:
  D1-D7 multi-engine orchestration (Blender, UE5, Houdini, Build123d, Hunyuan3D, PyChrono,
  Genesis, MuJoCo, After Effects 32-bit Satsuei, ACE-Step, ShadowThresholdMap), empirical
  NPR/Anime animation (Hurray!/Popreq, FlowHMR+SAM3D+WiLoR vs HY-Motion-1.0, 3-tier physics
  incl. CUDA libuipc 192Hz hair collision), optional 亲审模式 HITL, `o3d` CLI / 16-tool `omni3d-mcp`,
  and `/chiaki` bridge.
---

# Omni3D Studio (`/omni3d`)

Cross-harness MIT 3D suite orchestrating Blender and specialized 3D/CAD/VFX/Mocap/Physics/Finishing engines via subprocess IPC (zero `bpy`/`hou`/`unreal` in `o3d/`). Skill root: `<SKILL_DIR>`.

## 1. `/omni3d` Entrypoints & 16-Tool MCP

| Command | Action | CLI / Compact MCP Tool |
|---|---|---|
| `/omni3d doctor` | OS, GPU, all engines & 24h TTL smoke cache | `o3d doctor --smoke --json` / `o3d_doctor` |
| `/omni3d route <brief>` | Enrich brief, lock Engine Division Table & `active_pitfalls` | `o3d route "<brief>" --enrich --tier pro --out ./work/route.json --json` / `o3d_route` |
| `/omni3d engines` | Status, recipes, `.py`/`.jsx`/`.gd` exec, axis convert | `o3d engines status/run/exec/recipe/plan` / `o3d_engines` |
| `/omni3d new <brief>` | 10-stage production (`Lite`/`Pro`/`Ultra`, optional 亲审模式) | `o3d review init` → `director` → `build` → `render --clay` → `render` / `o3d_scene` |
| `/omni3d npr` / `motion` | Empirical NPR routing, Hurray!, Face SDF, Satsuei mattes, `libuipc` hair | `o3d npr char-route/apply-hurray/face-sdf/satsuei-mattes/hair-sim` / `o3d_npr` |
| `/omni3d comp` | EXR GPU comp, open-source 32-bit Satsuei grade, cut stitch, 16:9+4:3 covers | `o3d comp grade/sequence/satsuei-grade/assemble-cuts/covers` / `o3d_comp` |
| `/omni3d audio` | **On-demand**: ThinkSound V2A, ACE-Step BGM, beat-align, CC0 (`-14.0 LUFS`) | `o3d audio v2a/bgm/beat-align/plan/mix/mux/audit` / `o3d_audio` |
| `/omni3d foundry` / `cad` / `gs3d` | AI-3D/UV/PBR, Build123d STEP/STL/USD/URDF, pycolmap+Brush 3DGS | `o3d foundry` / `o3d cad` / `o3d gs3d` / `o3d_foundry`, `o3d_cad`, `o3d_gs3d` |
| `/omni3d audit` / `hub` / `review` | Zero-token QA gates, CC0 Hub, 亲审模式 & `/chiaki` bridge | `o3d audit` / `o3d hub` / `o3d review` / `o3d bridge` / `o3d_audit`, `o3d_workflow` |

## 2. Contracts, Quota Tiers & 亲审模式

- **Queue & Paths**: Never run raw `blender -b` or `taskkill /IM blender.exe`. Route Blender/GPU jobs through `o3d` CLI / `o3d.run_queue` (`--silent-ecores 4` + GPU OIDN). Store all caches/renders under `O3D_HOME` (zero hardcoded drive letters).
- **On-Demand Audio**: Deliver clean silent (`-an`) MP4s by default; run `o3d audio` (`-14.0 LUFS`, `real_sample_ratio >= 0.5`) only when sound/SFX/music is requested.
- **Tiers**: `Lite` (EEVEE single-pass, auto) · `Pro` *(default)* (Cycles/AgX or NPR `Standard`, Style Frames, specialists + `o3d-supervisor`) · `Ultra` (Multi-Layer EXR + Cryptomatte, full crew + mandatory `o3d-supervisor`).
- **亲审模式 (HITL)**: On `Pro`/`Ultra`, check `o3d memory status` (`review_mode`); ask once before Stage 2 if `ask`. When `direct_review`, hooks hard-block full renders until approved via `o3d review approve <gate>` (`--mode auto` hot-switches anytime): `gate1` Style Frames → `gate2` `o3d render --clay` (**before Stage 5 heavy sims**) → `gate3` audited final keyframes + ETA (geometry defects rollback via `--rollback-to gate2`).

## 3. Multi-Engine Matrix (`D1`–`D7`) & Shot-Scale Policy

Run `o3d route --enrich` and inspect `o3d engines recipe list` + `assets/kits/` before hand-coding:

| Domain | Specialized Primary / Support Engines | Blender Role |
|---|---|---|
| **D1 Photoreal / ArchViz** | UE 5.8 (Lumen/Nanite/MRQ), Mitsuba 3, Photo-to-PBR, ThinkSound | Cycles OptiX look-dev & EXR |
| **D2 AI-3D & PBR** | Hunyuan3D-2mini, PyMeshLab, Photo-to-PBR, xatlas, gltfpack, Godot 4 | Cage baking & shader polish |
| **D3 Character & Motion** | **FlowHMR (0.46B GRPO + SAM 3D Body + YOLO26m) + WiLoR**, HY-Motion-1.0, **libuipc CUDA**, Rhubarb | Rigging, SO(3) retarget (`arm.location`), `PhysContact-IK v2.0` |
| **D4 Physics & VFX** | Houdini (`hython` HeightField/Pyro/FLIP/RBD/Vellum/VDB; Apprentice strips USD/ABC/Karma), PyChrono, Genesis, MuJoCo 4, **libuipc CUDA** | Cycles VDB look-dev & fallback sims |
| **D5 MoGraph & NPR** | **After Effects 2026** (`ae_anime_satsuei_multipass` 32-bit `MaskRGB`/`DepthMist`), **ShadowThresholdMap** (16-bit face SDF), Godot 4, **ACE-Step-1.5** (on-demand BGM) | Hurray!/Popreq `Standard` cel shading, Grease Pencil v3, GeoNodes |
| **D6 Parametric CAD** | Build123d (`.step`), manifold3d (`.stl`), CoACD + OpenUSD/URDF, MuJoCo 4 / PyChrono | Showcase render only |
| **D7 Photo / 3DGS** | pycolmap (SfM), Brush (WGPU 3DGS `.ply`), Open3D, gltfpack, Godot 4 / WebGPU | Hybrid mesh+splat comp |

- **Shot-Scale Policy**: `macro_closeup` (UV/UDIM, 4-part eye + Tear Meniscus, zero Object-Z cuts) · `organic_character_deformable` (quad retopo facial loops, UDIM+32-bit disp, backlit ear SSS, `wireframe.png` + `uv_checker.png`) · `medium_hero` (Build123d CAD joints, unified `sim_time(f)`) · `wide_env` (HeightField + grounded CC0 botanicals).

## 4. NPR/Anime Quick Router & 10-Stage Pipeline

- **NPR/Anime (`o3d npr char-route`)**: Ban `MoMask`, legacy `SMPLer-X-B32`, `Rokoko` addon, heuristic vector-aim, cross-proportion I2V, and raw 24fps linear face curves. Route acrobatics/spins → `HY-Motion-1.0`; subtle acting/30-finger hands → `FlowHMR + SAM 3D Body + WiLoR` (`<SKILL_DIR>/bridges/ai3d/flowhmr_wilor_to_omni3d.py`); faces → 18-ch Popreq 2s bus (`w_ratio >= 0.995`); look-dev → `Hurray!` (`Standard` view) + `o3d npr face-sdf`; hair/hand/ear contact → `o3d npr hair-sim` (`libuipc` CUDA 192Hz, `p99.5_accel <= 2.2 mm/f²`); finishing → `o3d npr satsuei-mattes` + AE 2026 `ae_anime_satsuei_multipass` (lossless TIFF→BT.709 per `VP-21`) or open-source `o3d comp satsuei-grade`. Full node details live in `<SKILL_DIR>/references/domains/D5_mograph_npr.md`.
- **10 Stages (0–9)**: `0` `o3d doctor --smoke` → `1` `o3d route --enrich` (obey `active_pitfalls`; hard-stop on primary fail) → `2` `o3d director` + Style Frames (`gate1`) → `3` `o3d hub`/`foundry` → `4` SSOT assembly + true physics/inertial camera + `--dynamics` + `--clay` (`gate2`) → `5` coupled sims (`sim_time(f)`) → `6` `o3d audit` (`--out-json`, `wireframe`+`uv_checker`, `--route-json`/`--artifact-manifest`, `--temporal`, `--compare-ref` + `o3d-supervisor` Delta, `gate3`) → `7` quiet GPU render (`--silent-ecores 4`) + single-pass EXR (`--exr --match-image --require-camera`) → `8` on-demand audio (`-14.0 LUFS` if requested, else `-an`) & comp → `9` read-only `o3d-supervisor` watch & `o3d memory`.
- **On-Demand References**: `<SKILL_DIR>/references/` (`production-methodology.md`, `visual-pitfall-playbook.md`, `blender5-api-pitfalls.md`, `lighting-color-science.md`, `cinematography-bible.md`, `audio-sound-design.md`, `spatial-physics-rules.md`), sharded `<SKILL_DIR>/references/pitfalls/{vp_lookdev_macro.md,vp_geo_vfx_sim.md,vp_ae_satsuei.md,ep_pipeline_qa.md}`, `<SKILL_DIR>/references/domains/{D1_hard_surface.md,D2_env_world.md,D3_char_rig_motion.md,D4_vfx_sim.md,D5_mograph_npr.md,D6_cad_simready.md,D7_3dgs_webgpu.md}`, and `<SKILL_DIR>/references/engines/{cross-engine-handoff.md,houdini22-playbook.md,ue5-playbook.md,after-effects-playbook.md,oss-engines-playbook.md,oss-projects-catalog.md}`.
- **`/chiaki` Bridge (`o3d bridge`)**: Exchange premultiplied RGBA plates, 16-bit depth, camera JSON & stems with `/chiaki`.
