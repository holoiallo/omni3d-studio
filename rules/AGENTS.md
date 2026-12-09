# Omni3D Studio Guardrails

> Scope: Applies **ONLY** to 3D production, Blender, CAD/USD, VFX, 3DGS, NPR/Anime 3D, and `/omni3d`. Ignore on unrelated tasks.

1. **Route First**: Run `o3d route "<brief>" --enrich --tier <lite|pro|ultra> --out ./work/route.json --json`; obey emitted `active_pitfalls`, `asset_sourcing_policy`, Engine Division Table, recipes (`o3d engines recipe list`), and `o3d hub` CC0 assets.
2. **Queued Isolation**: Never run raw `blender -b` or `taskkill /IM blender.exe`; route via `o3d` CLI / `o3d.run_queue` (`--silent-ecores 4` + GPU OIDN). Zero `bpy`/`hou`/`unreal` in `o3d/`; zero hardcoded drive paths (store outputs under `O3D_HOME`).
3. **SSOT & Anti-Silent-Fallback**: Consume all upstream artifacts (`o3d audit --route-json --artifact-manifest`, `EP-08`). Hard-stop on **primary** failure (`user_approved_fallback: true`); log `fallback_to` + `fallback_reason` for supporting fallbacks.
4. **Hard Gates (`VP-01..VP-21`)**: Lock Style Frames (`Pro`/`Ultra`), pass `o3d audit` (`non_manifold_fatal == 0`, `wireframe.png` + `uv_checker.png`, muted EXR node, `--exr --match-image`, `--temporal`, `--dynamics`, AE 32-bit TIFF→BT.709 `VP-21`, `libuipc` `p99.5_accel <= 2.2 mm/f²`).
5. **On-Demand Audio & Supervisor**: Deliver silent (`-an`) MP4s unless audio/SFX/music is requested (`-14.0 LUFS`, `real_sample_ratio >= 0.5`). Dispatch read-only `o3d-supervisor` before delivery unless skipped.
6. **Optional 亲审模式**: `Lite`=`auto`; for `Pro`/`Ultra`, check `o3d memory status` (`review_mode`), ask once before Stage 2 if `ask`, and enforce `o3d review` (`gate1` Style Frames → `gate2` `--clay` before sims → `gate3` keyframes + ETA; rollback via `--rollback-to gate2`).
