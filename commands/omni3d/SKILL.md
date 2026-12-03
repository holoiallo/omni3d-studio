---
name: omni3d
description: >
  Unified `/omni3d` and `$omni3d` shortcut entrypoint for Omni3D Studio — environment
  doctor, multi-harness installer, asset hub, 10-stage 3D production (D1-D7), and `/chiaki` bridge.
---

# `/omni3d` & `$omni3d` Command Entrypoint

Invoke Omni3D Studio workflows directly from any supported AI agent harness (Antigravity, Claude Code, Codex, Cursor, Windsurf, Cline, OpenCode, WorkBuddy).

Skill directory: `<SKILL_DIR>`

## Quick Subcommands

| Invocation | Action | Underlying CLI |
|---|---|---|
| `/omni3d doctor` | Check OS, GPU tier, Blender/UE5/Houdini/OSS engines, queue, and dependencies | `o3d doctor --json` |
| `/omni3d engines` | Inspect all 18 3D engines, run a specific engine, or execute custom `.py`/`.gd` scripts | `o3d engines status` / `run` / `exec` / `convert-axes` |
| `/omni3d route <brief>` | Autonomously pick the optimal primary + supporting 3D engines by domain strengths | `o3d route "<brief>" --json` |
| `/omni3d setup` | Provision isolated Python venv and optional 3D/CAD/USD/audio wheels | `o3d setup` |
| `/omni3d install` | Install or uninstall adapters across all 8 harnesses | `o3d install --target all` |
| `/omni3d hub` | Search, fetch, cache, or mount 3D models, PBR materials, VDBs, BVHs, and free CC0 SFX (`openverse_audio` / `cc0_sfx`) | `o3d hub` |
| `/omni3d audio` | Search free external CC0 SFX, plan 3D cue sheets, mix spatial Foley + convolution reverb (`-14.0 LUFS`), mux & audit | `o3d audio search/plan/mix/mux/audit` |
| `/omni3d new <brief>` | Start a 10-stage 3D production (pick `Lite`/`Pro`/`Ultra` tier & optional **亲审模式**) | `o3d review init` → `director` → `build` → `render --clay` → `render` |
| `/omni3d review` | Manage **亲审模式** HITL state machine (`init`/`submit`/`approve`/`reject`/`switch`/`status`) | `o3d review <action>` |
| `/omni3d foundry` | AI-3D generation, quad retopo, UV unwrap, cage bake, PBR asset export | `o3d foundry` |
| `/omni3d cad` | Parametric Build123d STEP, watertight manifold STL, SimReady USD/URDF | `o3d cad` |
| `/omni3d vfx` / `motion` | Rigging, IK retargeting, lip-sync, Pyro/Fluid/RBD fracture sims | `o3d motion` / `o3d vfx` |
| `/omni3d npr` / `gs3d` | MoGraph/stylized NPR or 3D Gaussian Splatting + WebGPU viewer | `o3d npr` / `o3d gs3d` |
| `/omni3d audit` | Zero-token geometric, manifold, UV, spatial, and optical gate checks | `o3d audit` |
| `/omni3d render` | Queued local or hybrid-cloud Cycles/EEVEE/AgX/EXR render | `o3d render` |
| `/omni3d bridge` | Exchange 3D RGBA plates, 16-bit depth, and stems with `/chiaki` | `o3d bridge` |

## Execution Rules

1. Read `<SKILL_DIR>/SKILL.md` for full 10-stage orchestration, multi-engine capability routing, and domain (`D1`–`D7`) contracts.
2. Always run `o3d route "<brief>" --json` (or MCP `o3d_route_task`) first so the optimal engine(s) (UE 5.8, Houdini 22, Hunyuan3D-2mini, Material Maker, Mitsuba 3, MuJoCo 4, PyMeshLab, Open3D, Build123d, pycolmap, Brush 3DGS, Godot 4, or Blender) are chosen by advantage rather than defaulting blindly to Blender.
3. Consult `<SKILL_DIR>/references/engines/` (`cross-engine-handoff.md`, `houdini22-playbook.md`, `ue5-playbook.md`, `oss-engines-playbook.md`) before writing custom engine scripts via `o3d engines exec`.
4. Always route headless Blender/UE5/Houdini jobs via `o3d` CLI or `o3d.run_queue`; never execute raw `blender -b` or `taskkill /IM blender.exe`.
5. Delegate final sign-off to the strictly read-only `o3d-supervisor` agent before declaring delivery complete.
