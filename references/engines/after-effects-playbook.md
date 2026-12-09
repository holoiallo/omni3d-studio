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

# Assemble a 32-bit float .aep with optical glow, HUD reticle & title, then export lossless TIFF sequence (VP-21!)
o3d engines run after_effects --op build_and_render \
  --input ./work/frames_graded/frame_0001.png \
  --audio ./work/master.wav \
  --aep ./work/ae/finishing.aep \
  --out ./deliverables/frames/ae_[####].tif \
  --title "CYBER BADLANDS" --hud "O3D // 24FPS // 32BPC" --json

# Headlessly render any existing .aep composition directly via aerender (lossless TIFF -> FFmpeg BT.709 H.264)
o3d engines run after_effects --op aerender \
  --aep ./work/ae/finishing.aep --comp O3D_Main_Finishing \
  --start-frame 1 --end-frame 240 --out ./deliverables/frames/out_[####].tif --json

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
- **Never call `app.newProject()` unconditionally in `-noui` mode** — AE already initializes an empty `app.project` under `-noui`, and calling `app.newProject()` aborts headless AE 2026! Always guard with `if (!app.project) { app.newProject(); }`.
- **Always close unsaved changes in `finally` before `app.quit()`**: call `try { if (app.project) app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES); } catch (e) {}` before `app.quit()`. Skipping this causes blocking Save prompts or triggers Adobe Safe-Mode Crash Recovery on the next launch if terminated.
- **Locale-Independent Expressions**: Reference Slider Controls by universal property index `effect("MySlider")(1)` instead of localized strings `("Slider")` or `("滑块")` so `.aep` files open cleanly across English, Chinese, and Japanese AE UIs.

## 4. AE 2026 Headless CLI, 32-bit Float & MFR Production Rules (Empirically Verified)

1. **Windows Headless Invocation (`-noui -s`, NOT `-noui -r`)**: On Windows AE 2026 (`26.5.x`), `AfterFX.exe -noui -r <script.jsx>` exits with `rc=1` without running the script. Always invoke `AfterFX.exe -noui -s "$.evalFile('<posix_script_path>');"` (`o3d.engines.runners.run_after_effects_job` handles this automatically).
2. **`aerender` Multi-Frame Rendering & Disk-Cache Guard**: Always pass **`-mfr ON 100`** (4–8× throughput boost) and **`-mem_usage 30 60`** (prevents AE's temporary disk cache in `%LOCALAPPDATA%\Temp\Adobe\After Effects` from ballooning past 40 GB and failing mid-render with `26 :: 165` out-of-disk errors). Reclaim temporary uncompressed TIFF sequences immediately after FFmpeg H.264/ProRes encoding.
3. **32-bit Float Parameter Scale Traps**:
   - **`ADBE Glo2-0002` (Glow Threshold)**: Uses **`0..255` scale** even in 32-bit float comps (default `153 = 60%`). Use `205..225` for highlight-only optical bloom, and `230..238` (with low intensity `0.10..0.15`) on dense glowing wireframes / isolated Houdini particle passes so fine geometry never blows out into white blobs.
   - **`ADBE Unsharp Mask2-0003` (Threshold)**: Uses **`0.0..1.0` normalized scale** in 32-bit float (passing `5` throws out-of-range error; use `0.02`).
   - **`ADBE Exposure2-0004` (Linear Offset)**: Keep at **`0.0`** in 32-bit linear light — even `+0.005` sRGB-encodes to `~0.11+` milky grey blacks! Sculpt dark shadow legibility with pure **`Gamma` (`ADBE Exposure2-0005`, `1.03–1.09`)** + **`ADBE Lumetri` Shadows (`-0014`)**.
   - **Ban CPU-Only `ADBE ShadowHighlight`**: Legacy `ADBE ShadowHighlight` runs CPU-only (`~16 s/frame` vs `~0.2 s/frame` on GPU-accelerated `Lumetri` + `Exposure2` + `Color Balance 2` + `Vibrance`).
   - **Mask Expansion Match Name**: Use **`ADBE Mask Offset`** (not `ADBE Mask Expansion`).
   - **Real Film Grain Final-Output Mode (`VISINF Grain Implant`)**: Always set Viewing Mode **`VISINF Grain Implant-0021 = 3`** (*Final Output*) and **`0028 = 0`** (*Show Box OFF*) — default `1` renders a white preview square on every frame!
4. **Locale-Safe Render Queue Templates & Clean Breakdown Wipes**:
   - Apply Chinese + English template fallbacks (`["最佳设置", "Best Settings"]` and `["带有 Alpha 的 TIFF 序列 ", "TIFF Sequence with Alpha"]`), and decode `aerender` stdout with UTF-8 → GBK fallback on Chinese Windows.
   - For VFX breakdown / before-after wipes, prefer a **clean, zero-glow `2px` matte silver-white hairline divider (`50–60%` opacity)** over thick glowing neon laser bars, and inspect 4–6 rendered keyframes via `read_file` before committing to full-sequence `aerender`.
5. **Color-Exact Output & Disk-Cache Guards (Verified on AE 2026 `26.5.x`)**:
   - **Never output QuickTime ProRes (`.mov` / `"高品质"`) directly from an unmanaged 32-bit linear comp (`workingSpace == "None"` + `linearizeWorkingSpace = true`)**: QuickTime ProRes can encode unmanaged linear gamma (`+1.5 stops` milky shadow washout when transcoded by FFmpeg!). Always render via `aerender` to **lossless TIFF sequences** (`["带有 Alpha 的 TIFF 序列 ", "TIFF Sequence with Alpha"]`), then encode final `CRF 14` H.264 with explicit `BT.709` color flags in FFmpeg and reclaim temp TIFFs.
   - **Mandatory Disk-Cache Purge on Overwritten Matte/Frame Sequences**: AE 2026's persistent Disk Cache (`D:\AE_Cache` / `%LOCALAPPDATA%`) silently serves stale frames (`0 s/frame`) when overwritten PNG sequences keep the same filename. Always call `try { app.purge(PurgeTarget.ALL_CACHES); } catch (e) {}` in ExtendScript AND/OR stage re-exported matte sequences into a fresh versioned folder (`cut05_clean/`).

## 5. Multi-Pass 3D Anime Satsuei (撮影処理) Pipeline (`MaskRGB` + `DepthMist`)

Never grade a stylized anime or highlight-rich shot by cranking global contrast/saturation or flat full-frame glow over a single 8-bit PNG — bright props (soda cans, vending bottles, emissive displays) immediately blow out and lose tactile polish. Instead, run the 2-step multi-pass Satsuei bridge:

1. **Export Lightweight 3D Semantic Mattes (`bridges/blender/export_satsuei_mattes.py`, ~0.25 s/frame @ 8 TAA)**:
   - **`mask_####.png` (`MaskRGB`)**: `R` = Hero character (hair/face/clothing), `G` = Highlight-protected props (cans/bottles/labels), `B` = Practical lights, sparkles, bokeh, illuminated windows & glowing sky.
   - **Mandatory Occluder Exclusion (`VP-21`)**: Hide all translucent billboard planes, mist cards, light cones, showcase glass panes, and shadow cards (`BG_ValleyCityMist`, `Hero_SodiumBeam`, `VM_ShowcaseGlass`, `Cut2_SodiumAtmosphere_*`) so they never render as solid-black rectangles punching holes into the Blue sky matte; assign surface droplets/beads to `G` alongside their parent prop.
   - Optional 16-bit **`mist_####.png` (`DepthMist`)** for true 3D atmospheric aerial perspective on wide overlook shots.
2. **Assemble 32-Bit Linear Multi-Pass Comp (`ae_finishing_bridge.jsx` with `mask_rgb_path` / `op="assemble_satsuei_multipass"`)**:
   - **`O3D_Protect_HighlightGrade` (`G` Track Matte via `ADBE Shift Channels`)**: Surgical `ADBE Lumetri` highlight recovery (`Highlights -22..-34`, `Whites -12..-18`, micro-sharpen) keeping bright props crisp and zero-overexposed.
   - **`O3D_Hero_ColorSculpt` (`R` Track Matte)**: Independent porcelain skin warmth & hair sheen without touching sky or props.
   - **`O3D_LightsSky_DeepGlow_3Tier` (`B` `ADBE Set Matte3`, `SCREEN`)**: Controlled 3-tier exponential `ADBE Glo2` cascade (`Tier 1: Composite Original = 3 [None]` at `thresh 175–192`; `Tier 2/3: Composite Original = 2` at `0.58× / 0.36×` threshold, `intensity <= 0.24/0.16` -> prevents multiplicative white blowout on train windows or fizz splashes).
   - **`O3D_Volumetric_LightRays` (`CC Light Rays` / keyframed `CC Light Burst 2.5`)**: Place sunset/lamp ray origins **off-screen** (e.g., `[2080, 1080]` or `[740, -60]`) so no fake bright white sun dot appears inside the frame.
   - **`O3D_Hero_Backlit_LightWrap` (True Anime `パラ`)**: Invert `R` matte via `Set Matte3`, blur background `18–26 px` (`ADBE Gaussian Blur 2`), and clip back to `R` Track Matte in `SCREEN` (`16–26%` opacity) so real sunset clouds/vending glow wrap organically over hair strands.
   - **Color-Temperature Harmony (No Crude Contrast Smash)**: Use `ADBE Color Balance 2` (`Preserve Luminosity = 1`) for sapphire shadows vs champagne highlights, keeping `Lumetri Contrast <= +4`.
