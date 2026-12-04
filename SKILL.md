---
name: omni3d-studio
description: >
  Cross-harness, hardware-decoupled, MIT-licensed 3D Agent Skill suite covering the
  Zero-Touch 10-stage production pipeline across 7 3D domains (D1-D7), 3 quota tiers
  (Lite/Pro/Ultra), unified `o3d` CLI & `omni3d-mcp` stdio server, 8-harness installer,
  and bidirectional `/chiaki` bridge.
---

# Omni3D Studio

Omni3D Studio is a cross-harness, hardware-decoupled, MIT-licensed 3D production skill suite. It orchestrates Blender and external 3D/CAD/USD/VFX/Audio toolchains strictly across a clean subprocess IPC boundary (zero `bpy` imports in `o3d/`).

Skill root: `<SKILL_DIR>`

## 1. Hardware & Subprocess Isolation Contract

- **MIT Core / GPL Boundary**: All orchestration code in `o3d/` runs in standard Python (`>=3.12`) with zero `bpy`, `bmesh`, `mathutils`, `gpu`, or `aud` imports. Blender runs only out-of-process via `o3d.run_queue` and `bridges/blender/`.
- **Mandatory Queueing**: Never run raw unqueued `blender -b` or `taskkill /IM blender.exe`. Always route Blender executions through `o3d` CLI commands or `python -m o3d.run_queue blender -- ...`.
- **Portable Configuration**: All caches, hubs, renders, queues, and memory live under `O3D_HOME` (default `~/.omni3d`). Never hardcode local drive paths or machine-specific directories.

## 2. Three Quota Tiers (`Lite` / `Pro` / `Ultra`)

Select a tier before kicking off a multi-stage 3D production (default: `Pro`):

| Tier | Target Use | Render & Audit Profile | Agent Topology |
|---|---|---|---|
| **Lite** | Rapid blocking, layout checks, quick CAD/mesh exports | EEVEE preview, zero-token `o3d audit`, single-pass output | Main orchestrator + read-only `o3d-supervisor` final check |
| **Pro** *(Recommended)* | Client-ready renders, game/USD assets, rigged shots, VFX | AgX/Cycles balanced samples, hybrid local/cloud routing, `o3d audit` + `o3d-supervisor` review | Targeted specialists (`o3d-foundry`, `o3d-cinematographer`, `o3d-vfx-comp`) + read-only `o3d-supervisor` |
| **Ultra** | Hero cinematics, multi-pass EXR AOVs, full studio packs | Multi-pass OpenEXR + Cryptomatte, full simulation/audio mastering (`-14.0 LUFS`), dual-pass audit | Full parallel studio crew + mandatory read-only `o3d-supervisor` sign-off |

### Optional Production Mode: 亲审模式 (Direct Review / Hook-Enforced HITL State Machine)

`Lite` tier defaults to non-blocking **自动直出模式 (Zero-Touch Auto)**. For `Pro` / `Ultra` multi-stage projects, check `o3d memory status` (`preferences.review_mode`: `ask` | `direct_review` | `auto`); when `ask` and unspecified by the user, **ask once before Stage 2** (explicitly overriding Rule 1's auto-proceeding) and persist the state machine in **`work/review_state.json`** via `o3d review init`:
- **Hard Hook Enforcement**: When `work/review_state.json` has `mode == "direct_review"`, **`hooks/omni3d_guard.py` and `o3d render` HARD-BLOCK full-sequence rendering** until all required gates are marked `approved` via `o3d review approve <gate>` (preventing compaction amnesia or subagent bypass; hot-switch anytime via `o3d review switch --mode auto`).
- **3 Non-Wasteful Checkpoints & Rejection/Rollback Contract**:
  1. **亲审 1 — 风格锚点图 (Stage 2 · Style Frames)**: Present 2–4 2D Style Frame anchor images (`o3d review submit gate1`) to lock art direction, silhouette, lighting mood, and palette before 3D modeling.
  2. **亲审 2 — 分色白膜动画 (Stage 4 · Clay Blocking — BEFORE Stage 5 Heavy Pyro/FLIP/VDB Sims!)**: Complete hero modeling + rigid-body kinematics/camera blocking first, then run **`o3d render <scene.blend> --clay`** (`bridges/blender/render_clay_animatic.py`: color-coded low-saturation Matte Clay, fast EEVEE/GPU at `960px` width, top-left Slate HUD burn-in, **9-panel `clay_contact_sheet.png`** for instant in-chat review, plus `clay_animatic.mp4`; auto-degrades to a 4-angle clay turnaround for static `still`/`cad` tasks). Pause for user sign-off (`o3d review submit gate2`) BEFORE spending compute on heavy Pyro/FLIP/particle sims.
  3. **亲审 3 — 全特效关键帧渲染图 + 耗时预估 (Stage 6 · Keyframe Look-Dev Renders)**: After Stage 5 heavy VFX & Look-Dev, pass zero-token `o3d audit` + **1 fast self-check round** (avoid wasting multi-round supervisor tokens before user alignment), then present **anti-cherry-picking keyframes** covering opening, rising, climax, exit, ALL close-ups, Style Frame side-by-side comparisons, **measured per-frame render time & full-sequence ETA**, and optional audio rough-mix (`--audio-gate`) via `o3d review submit gate3`.
  - **Rollback Rule**: Lighting/shader/VFX density tweaks iterate inside `gate3`; geometry, silhouette, grounding, or camera-path defects MUST trigger `o3d review reject gate3 --rollback-to gate2 --reason "..."` to re-approve clay first.

## 3. Seven 3D Production Domains (`D1`–`D7`)

- **D1 — Photoreal Product, ArchViz & Environment Cinematics**: Scene spec compilation, OTIO editorial pacing, AgX/ACES color pipeline, IES luminaire placement, Cycles/EEVEE multi-pass EXR rendering.
- **D2 — AI-3D Foundry & Game-Ready PBR Assets**: Image/text-to-3D generation, quad retopology, xatlas UV unwrapping, high-to-low cage baking, LOD/collision hulls, GLB/USD/FBX export.
- **D3 — Character Rigging, Motion & Lip-Sync**: Skeleton rigging, BVH/motion retargeting, IK foot-lock solving, facial blendshape/viseme lip-sync.
- **D4 — Physics & VFX Simulations**: Pyro/smoke/fire (OpenVDB), fluid sims, Voronoi RBD rigid-body fracture, Alembic caches, and compositor AOV assembly.
- **D5 — MoGraph & Stylized NPR**: Procedural cloners, falloff effectors, grease-pencil/line-art/cel-shaded NPR look-dev.
- **D6 — Parametric CAD & SimReady Robotics**: Build123d STEP (`ISO-10303-21`), watertight manifold STL for 3D printing, SimReady OpenUSD (`pxr`/USDA/USDC/USDZ) and URDF physics export.
- **D7 — Photogrammetry, 3D Gaussian Splatting & WebGPU**: Capture reconstruction, 3DGS splat training/compression, and interactive WebGPU viewer export.

## 4. Multi-Engine Capability Matrix & Autonomous Routing (`o3d route` / `o3d engines`)

Omni3D Studio is **multi-engine by design — never default blindly to Blender**. Before executing a production task, run `o3d engines status` and `o3d route "<user brief>" --domain <D1..D7> --json` (or MCP `o3d_route_task`) so the agent picks the strongest tool(s) for each stage:

| Domain / Stage | Preferred Non-Blender Primary & Support Tools | When to Use Blender |
|---|---|---|
| **D1 Photoreal & ArchViz** | **Unreal Engine 5** (`UnrealEditor-Cmd` Lumen/Nanite/MRQ), **ThinkSound** (`Apache-2.0` V2A Foley), **Mitsuba 3** (spectral caustics/differentiable niche), **Photo-to-PBR** | Integrated Cycles OptiX look-dev, EXR compositor AOVs, or when UE5 is not needed |
| **D2 AI-3D & Game PBR Assets** | **Hunyuan3D-2mini** (local CUDA hero mesh), **PyMeshLab** (remesh/decimate/repair), **Photo-to-PBR** + `o3d hub` CC0 PBR, **xatlas** + **gltfpack**, **Godot 4** (headless GLB validation) | High-to-low cage baking or custom Blender material tweaks |
| **D3 Character & Motion** | **Hunyuan3D-2mini** (base character mesh), **Rhubarb** (lip-sync visemes), **Godot 4** (real-time preview) | Skeleton rigging, BVH retargeting, IK foot-lock |
| **D4 Physics & VFX** | **SideFX Houdini** (`hython` Pyro/FLIP/RBD/Vellum/OpenVDB), **Project Chrono (`pychrono`)** (vehicle suspension & Pacejka/TMeasy tire dynamics), **Genesis** (GPU unified rigid+soft+cloth+SPH/MPM fluid), **MuJoCo 4** (robotics/contact dynamics) | Fallback Pyro/RBD/fluid or integrated Cycles/AgX look-dev |
| **D5 MoGraph & Stylized NPR** | **Godot 4** (real-time shaders), **Mitsuba 3** (optical/spectral niche), **After Effects** *(optional `aerender`/`.jsx` for HUD/titles/optical finishing)* | Grease Pencil 2D/3D hybrid, Geometry Nodes cloners & default Blender Compositor finishing |
| **D6 Parametric CAD & Robotics** | **Build123d** (exact BREP `.step`), **manifold3d** (watertight `.stl`), **CoACD** + **OpenUSD/URDF**, **MuJoCo 4** / **PyChrono** (physics verification) | Optional visual showcase render only |
| **D7 Photogrammetry & 3DGS** | **pycolmap** (COLMAP SfM poses), **Brush** (WGPU 3DGS `.ply` training), **Open3D** (point clouds/TSDF), **gltfpack**, **Godot 4** / **Three.js WebGPU** | Optional hybrid mesh+splat compositing |

> **Routing Rule**: If an optimal external engine (`unreal` or `houdini`) is not yet installed on the machine, `o3d route` automatically selects the strongest installed open-source fallback and surfaces the exact install hint in `recommended_upgrade`.
>
> **Shot-Scale & Archetype Asset Routing Policy (Mandatory)**: `o3d route` emits `shot_scales` (`macro_closeup` / `organic_character_deformable` / `medium_hero` / `wide_env`) and `asset_sourcing_policy`:
> - **`macro_closeup` (`85mm+` faces, skin pores, eyes, fine cloth)**: NEVER use raw un-retopologized AI-3D meshes or procedural Object-Z hard-cut shaders as final hero assets. Prioritize `o3d hub` scanned assets or retopologized UV/UDIM meshes with real bound Albedo/Roughness/Normal/32-bit Displacement and **4-part hero eyeballs** (concave fibrous iris + curved refractive cornea + dedicated **Tear Meniscus Mesh** + pinpoint catchlight).
> - **`organic_character_deformable` (characters, creatures, busts, fur/groom, facial animation)**: Route to **quad retopology** (Houdini `quadremesh` / Blender `QuadriFlow` preserving eye/mouth/ear edge loops) + **UDIM + 32-bit EXR displacement** + **cross-DCC groom curve handoff** (Houdini Groom → Alembic/USD `BasisCurves` preserving width & UV) + **thin-skin ear/nostril SSS mask** on backlit portraits + default **`Wireframe on Shaded` & `UV Checker`** engineering plates (do NOT substitute triangle decimation + single-tile xatlas when deformable character specs are requested).
> - **`medium_hero` (mechanical arms, props, multi-layer cloth)**: Author connected hard-surface mechanical limbs as integrated `Build123d` CAD assemblies (ban primitive UV-sphere/cylinder joint kitbashing); synchronize cloth and VFX to the exact same `sim_time(f)` curve.
> - **`wide_env` (cliffs, valleys, hero trees)**: Use `Houdini HeightField` erosion + `o3d hub` CC0 botanical assets (ban 5-triangle-card trees on bare cylinders) and controlled volumetric atmosphere for 3-plane depth.
>
> **Expert Recipes, Built-in Kits & Foundational Playbooks First**: Never hand-code complex fracture/Pyro/FLIP/material graphs from scratch when an expert recipe or kit exists. Inspect `o3d engines recipe list` (`houdini_hero_shatter`, `houdini_pyro_substep_vdb`, `houdini_viscous_flip_fluid`, `houdini_terrain_heightfield`, `houdini_vellum_cloth`, `mitsuba_glass_caustics`, `ue5_lumen_pbr_showcase`, `ae_cinema_hud_finishing`, `blender_popreq_vrm_npr`), built-in kits (`<SKILL_DIR>/assets/kits/kit_openpbr.blend`, `kit_cameras_lights.blend`, `kit_geonodes.blend`), `<SKILL_DIR>/references/` (`production-methodology.md`, `visual-pitfall-playbook.md`, `blender5-api-pitfalls.md`, `lighting-color-science.md`, `cinematography-bible.md`), and `<SKILL_DIR>/references/engines/` (`cross-engine-handoff.md`, `houdini22-playbook.md`, `ue5-playbook.md`, `after-effects-playbook.md`, `oss-engines-playbook.md`) before authoring custom scripts.

## 5. Zero-Touch 10-Stage Pipeline (with Prompt Enricher, Gate-V & SSOT)

1. **Stage 0 — Environment, Headless Smoke Probe & License-Boundary Doctor**: Run `o3d doctor --json` (fast `<2s`, reuses 24h TTL cached smoke results under `<O3D_HOME>/cache/engine_smoke.json`) and, on a new machine or after installing/upgrading tools, run `o3d doctor --smoke --json` (or `o3d engines status --smoke`).
   - **Smoke-Verified Readiness**: Engines that crash headlessly (e.g., `material_maker` returning `rc=3221225477`) are marked `status: "smoke_failed"` and automatically disqualified from routing instead of failing mid-production.
   - **License-Boundary Capability Pruning**: When `Houdini Apprentice` is detected, `solaris_karma_usd`, `usd_export`, `abc_export`, `fbx_export`, and `karma_render` are stripped from Houdini's effective capabilities, cleanly preserving watermark-free `HeightField / OpenVDB / OBJ / JSON / Vellum / POP` handoffs into Blender Cycles.
2. **Stage 1 — Two-Layer Prompt Enricher, Shot-Scale Routing & Multi-Stage DAG Plan**:
   - **Layer 1 (Skill-Side 5-Element Engineering Brief)** + **Layer 2 (`o3d route "<brief>" --enrich --tier <lite|pro|ultra> --out ./work/route.json --json` or `o3d prompt`)**: Before planning any colloquial request, expand it into a structured 5-element brief (**Domain `D1..D7`**, **Shot Scales**, **Implicit Craft & Physics Anchors**, **Material/Color Standards `ACEScg -> AgX` + `non_manifold_edges == 0`**, **Deliverable/QA Standards** incl. `wireframe.png` + `uv_checker.png` and `-14.0 LUFS` CC0 audio for videos) and lock an **Engine Division Table** (`engine_division_table`).
   - **3 Anti-Overengineering Guardrails**: (a) Add ONLY the right craft/physics to realize what the user asked for — never invent unrequested extra props or storylines; (b) Strictly respect quota tier (`Lite` skips heavy Houdini VDBs / multi-layer EXRs unless explicitly requested); (c) **Transparent, non-blocking cadence**: print the concise 2–3 line `user_summary_lines` (enriched plan + locked engine division table) and proceed directly when intent is clear, pausing for confirmation only when domain/tier is genuinely ambiguous.
   - **Tiered Anti-Silent-Fallback Policy**: Never silently swallow external engine crashes into pure-Python/Blender workarounds. If a **primary** engine (`Houdini`, `Build123d`, `Blender`, etc.) fails mid-run, **hard-stop and ask the user** before switching (`user_approved_fallback: true`); if a **supporting** tool (`Material Maker`, `PyMeshLab`, etc.) fails, you may switch to a verified alternative (`o3d hub` CC0 PBR / `pbr_extractor`) ONLY by recording `fallback_to` + `fallback_reason` inside `work/upstream_manifest.json` for audit and final-report disclosure.
   - Run `o3d engines plan "<brief>" --json` and read `o3d memory` + `<SKILL_DIR>/references/visual-pitfall-playbook.md`.
3. **Stage 2 — Director Spec, Spatial Graph & 2D Style Frame Anchors (Gate-V Setup / 亲审 1)**: Run `o3d director` to compile a deterministic scene spec (`1u = 1m`, `+Z` up, `-Y` forward) and OTIO shot timeline. For hero cinematics (`Pro`/`Ultra`), generate **2–4 cinema-grade 2D Style Frame anchors** (e.g. key act beats) via `image-generator` or user reference stills to lock framing, lighting contrast ratio, material roughness, VFX scale, and atmospheric depth before 3D look-dev. *(If **亲审模式** is enabled, pause and present the Style Frame anchors for user approval before proceeding.)*
4. **Stage 3 — On-Demand Free Asset Hub & Foundry**: Search and lazily fetch CC0/open assets via `o3d hub` (Poly Haven, ambientCG PBR, Quaternius GLBs, Material Maker `.ptex`, OpenVDB, CMU BVH, plus CC0 Foley audio) or generate/retopo/UV/bake hero meshes with `o3d foundry` (`o3d-foundry`). Enforce zero non-manifold edges on hero meshes.
5. **Stage 4 — Single-Source-of-Truth (SSOT) Scene Assembly, True Physics Blocking, Clay Animatic (亲审 2) & Look-Dev**: Assemble scenes consuming actual upstream USD/MaterialX/UDIM and external-engine artifacts (`work/upstream_manifest.json`). For dynamic moving heroes (vehicles, aircraft, rigid/fluid impacts), route motion to a **true physics solver** (`Houdini Bullet Car Rig` / `PyChrono` / `Genesis` / `MuJoCo`) or a 2nd-order sprung-mass ODE (NEVER pedal-clamped fake tilt), apply a **2nd-order inertial spring-damper follower** to chase cameras + near-field dark-scene optical-flow anchors, and verify **`o3d audit --dynamics ./work/dynamics.json --surface <class>`** BEFORE Stage 5 heavy sims! *(If **亲审模式** is enabled, render `work/clay_animatic.mp4` + `clay_contact_sheet.png` and pause for user sign-off before heavy sims.)* Calibrate shaders strictly within `lighting-color-science.md` PBR Physical Safe Ranges (`PBR_PHYSICAL_SAFE_RANGES`).
6. **Stage 5 — Coupled Motion, VFX & Specialty Passes (Simulation Honesty)**: Execute `o3d engines recipe run ...`, `o3d motion`, `o3d vfx`, `o3d npr`, `o3d cad`, or `o3d gs3d` (`o3d-vfx-comp` / `o3d-foundry`). All coupled physics (RBD, FLIP, Pyro, Cloth, Rain) MUST share the same colliders and `sim_time(f)` sub-stepped curve (ban 4-frame duplicate VDB copying and silent analytical parabola fake-outs; if any solver is approximated, disclose it explicitly).
7. **Stage 6 — Zero-Token Hard Audit + Upstream Consumption Check + Gate-V Reference-Critic Loop (亲审 3 / Pre-Full-Render Gate)**:
   - Run `o3d audit <scene.blend> --json` (geometry/optical gate, automatically muting compositor `OUTPUT_FILE` nodes to prevent EXR clobbering and emitting `passes/wireframe.png` + `passes/uv_checker.png` engineering plates) **and** `o3d audit --route-json ./work/route.json --artifact-manifest ./work/upstream_manifest.json --scene-scripts <assembly.py> --aov-dir <dir> --expect-aov VolumeDirect,Emit,ZDepth,MotionVector --sim-cache-dir <vdb_dir> --texture-dir <udim_dir> --usd <master.usda> --mtlx <materials.mtlx> --json` (hard-fails silent engine bypasses, unapproved primary downgrades, and unconsumed upstream artifacts!).
   - Render 2–5 low-sample 720p/1080p hero keyframes first, build side-by-side comparison plates via `o3d audit --compare-ref <style_frame.png> --render-img <keyframe.png> --out <cmp.png> --json` (or MCP `o3d_audit_compare_ref`), and let read-only `o3d-supervisor` emit a **5-Dimension Delta JSON**. Iterate look-dev/VFX 1–3 rounds until visual alignment passes **before** launching full-sequence rendering. *(If **亲审模式** is enabled, pause and present all final Look-Dev keyframes to the user for explicit sign-off before launching full-sequence rendering.)*
8. **Stage 7 — Data-Locality Hybrid Local/Cloud Rendering & Single-Pass EXR**: Route final rendering through `o3d render` or `python -m o3d.run_queue blender --silent-ecores 4 -- ...` (whisper-quiet GPU + 4 E-core local profile when non-packable external VDB/Alembic caches exceed `500 MB` and local GPU finishes `< 35 min`, or hybrid cloud workers for self-contained heavy sequences). Emit requested Multi-Layer OpenEXR 2.0 frames inside the same single-pass render loop via muted/gated `CompositorNodeOutputFile` (keep `exr_node.mute = True` when saving `.blend`, update per-frame `file_name`, multiply Cycles `Diffuse`/`Specular` passes by `Diffuse Color`/`Glossy Color`, and verify final EXR parity with `o3d audit --exr <aov.exr> --expect-layers ... --match-image <beauty.png> --require-camera`). For 2.39:1 widescreen, render native active aspect (`1920x804`) and pad pure-black letterbox bars in FFmpeg (avoid `use_border` bleed artifacts).
9. **Stage 8 — Frame-Synced V2A AI Foley / External CC0 Spatial Audio & Compositing**: Prefer **`o3d audio v2a`** (`ThinkSound` / `MMAudio V2` / `HunyuanVideo-Foley` / `O3D_V2A_CMD` conditioned directly on the silent MP4 + `--surface <class>` negative-prompt guardrails, auto-mastered to `-14.0 LUFS`) whenever a V2A backend is installed; otherwise use the keyless external CC0 pipeline (`o3d audio plan` → audition every stem via `read_file` → `o3d audio mix` → `o3d audio mux`). Always enforce `o3d audit --audio <final.mp4>` (`<SKILL_DIR>/references/audio-sound-design.md`); composite linear ACEScg/AgX EXR AOVs into final deliverables.
10. **Stage 9 — Read-Only Supervisor Final Sign-Off & Memory Distillation**: Dispatch the physically read-only `o3d-supervisor` agent to inspect the final `.mp4` directly (multimodal watch), audit JSONs, EXR/AOV passes, and code-vs-claim honesty before delivery, then record durable lessons in `o3d memory`.

## 6. Unified CLI (`o3d`) & MCP Server (`omni3d-mcp`)

- **CLI**: `o3d <subcommand> [options]` (or `python -m o3d <subcommand>`)
  - Core M0: `doctor` (`--smoke` 24h TTL headless engine verification), `engines` (`status`/`run`/`exec`/`plan`/`recipe`/`convert-axes`, incl. optional `after_effects`), `route` (`--enrich --tier`), `prompt`, `setup`, `hub`, `install`
  - Production M1–M5: `director`, `build`, `audit` (geometry + `--los` full-timeline solid BVH raycast + `--exposure-dir` + `--compare-ref` + `--aov-dir` + `--sim-cache-dir` + `--route-json`/`--artifact-manifest` + `--usd`/`--texture-dir` + `--temporal` + `--exr` + `--audio`), `comp` (`grade`/`sequence` 32-bit Multi-Layer EXR Blender GPU Node Compositor & NumPy OIIO), `render` (local/clay/hybrid + `--cache-dir`/`--shard-plan`/`--build-shards` external VDB hybrid cloud sharding), `foundry`, `motion`, `vfx`, `audio`, `npr`, `cad`, `gs3d`, `export`, `produce`, `bridge`, `memory`
- **MCP Server**: `omni3d-mcp` (or `python -m o3d.mcp_server`) speaks standard stdio JSON-RPC 2.0, exposing `o3d_doctor`, `o3d_run_queue_status`, `o3d_audit_scene`, `o3d_audit_compare_ref`, `o3d_audit_verify_vfx`, and dynamically discovered domain tools.

## 7. Bidirectional `/chiaki` Bridge

Use `o3d bridge` to interoperate cleanly with Chiaki's-video-skill (`/chiaki`):
- **Omni3D -> Chiaki**: Export premultiplied RGBA 3D plates (zero `#FF00FF`), 16-bit grayscale depth maps, camera JSON metadata, and `-14.0 LUFS` stems directly into a `/chiaki` project's `assets/b3d/` or `assets/rel/`.
- **Chiaki -> Omni3D**: Import `/chiaki` character cutouts, beat grids, and lyric timing markers to drive 3D camera choreography, lighting cues, and 2.5D depth-relief extrusion.
