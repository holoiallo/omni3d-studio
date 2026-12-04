# Adobe After Effects Optional Engine Playbook (`after_effects`)

Omni3D Studio treats **Adobe After Effects** as an **optional Tier-2 finishing & MoGraph engine** paired with the zero-cost **Tier-1 Headless Blender Compositor** baseline:

- **Use After Effects (when installed)** for:
  - D5 Motion Graphics packaging, kinetic typography, broadcast titles, lower thirds
  - Cyberpunk / sci-fi HUD & telemetry reticle overlays
  - Optical finishing (`ADBE Glo2`, `Deep Glow`, `Optical Flares`, lens dirt, subtle film grain, camera shake)
  - Batch rendering existing `.aep` templates headlessly via `aerender`
- **Keep Blender Cycles / Headless Blender Compositor as default** for:
  - 32-bit Multi-Layer OpenEXR AOV linear compositing (`Diffuse/Glossy/Volume/Mist/Depth/Cryptomatte`)
  - Cross-platform Linux/cloud rendering nodes or `--prefer-open-source` runs

## 1. Zero-Hardcoding Discovery

`discover_after_effects()` locates both `aerender` (pure CLI batch renderer) and `AfterFX` (ExtendScript host) automatically in this order:
1. Environment variables: `O3D_AERENDER_PATH`, `O3D_AE_PATH`, or `AFTER_EFFECTS_ROOT`
2. `<O3D_HOME>/config.json`: `ae_aerender`, `after_effects_exe`, or `after_effects_dir`
3. `PATH` (`aerender`, `AfterFX`)
4. Windows Registry (`HKLM/HKCU\SOFTWARE\Adobe\After Effects`, `App Paths\AfterFX.exe`)
5. Standard Adobe directories across fixed drives (`Program Files\Adobe\Adobe After Effects *`) or macOS `/Applications/Adobe After Effects *`

When After Effects is not installed, `o3d engines status` reports `status: "not_installed"` and `o3d engines plan` / `o3d route` gracefully fall back to Blender Compositor without failing.

## 2. CLI & MCP Invocation

```bash
# Probe installed AE version & notable optical/glow plugins
o3d engines run after_effects --op probe --json

# Assemble a 32-bit float .aep with optical glow, HUD reticle & title, then render via aerender
o3d engines run after_effects --op build_and_render \
  --input ./work/frames_graded/frame_0001.png \
  --audio ./work/master.wav \
  --aep ./work/ae/finishing.aep \
  --out ./deliverables/final_ae_finish.mov \
  --title "CYBER BADLANDS" --hud "O3D // 24FPS // 32BPC" --json

# Headlessly render any existing .aep composition directly via aerender
o3d engines run after_effects --op aerender \
  --aep ./work/ae/finishing.aep --comp O3D_Main_Finishing \
  --start-frame 1 --end-frame 240 --out ./deliverables/out.mov --json

# Execute any custom Agent-authored ExtendScript (.jsx)
o3d engines exec after_effects --script ./work/custom_hud.jsx --params '{"title":"SHOT 01"}' --json

# Run built-in expert recipe
o3d engines recipe run ae_cinema_hud_finishing --out ./work/ae --params '{"input_path":"./work/master.mp4"}' --json
```

## 3. ExtendScript Authoring Rules (ES3 Contract)

After Effects ExtendScript runs an **ECMAScript 3** engine. Custom `.jsx` scripts passed to `o3d engines exec after_effects` MUST:
- Use `var` and `function` (never `let`, `const`, arrow functions `=>`, or template literals `` `...` ``).
- Read injected parameters from `$.global.O3D_PARAMS` and write optional structured JSON receipts to `$.global.O3D_RECEIPT_PATH`.
- Never open blocking UI dialogs (`app.beginSuppressDialogs()` is already active in the Omni3D bridge).
