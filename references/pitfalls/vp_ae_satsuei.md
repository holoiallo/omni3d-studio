# Visual Pitfall Shard 3 — After Effects 32-Bit Linear & Multi-Pass Satsuei (`VP-20`, `VP-21`)

Load on demand whenever authoring After Effects `.jsx` finishing or 32-bit anime Satsuei pipelines.

### VP-20: AE 32-Bit Linear Offset Fog Washout, Grain Preview Box & Wireframe Blowout
- **Fix**:
  - Keep `ADBE Exposure2-0004` (`Offset`) strictly `0.0`; lift shadows via `Gamma` (`1.03–1.09`) + `Lumetri Shadows`.
  - Always set `VISINF Grain Implant-0021 = 3` (Final Output) and `0028 = 0` (Show Box = OFF); default `Viewing Mode = 1` burns a white preview rectangle onto every frame.
  - Use `ADBE Glo2` thresholds `205–225` for cinema plates and `230–238` (`intensity 0.10–0.15`) for dense wireframes/particles; use zero-glow `2px` matte silver-white dividers for breakdown wipes. Always inspect 4–6 rendered keyframes via `read_file` before full-sequence `aerender`.

### VP-21: AE 2026 32-Bit ProRes Double-Gamma Washout, Stale Disk-Cache Mattes, Billboard AOV Rectangles & Cascading Glow Blowout
- **Fix**:
  1. **Zero ProRes Double-Gamma**: Never render 32-bit linear AE comps directly to QuickTime ProRes `.mov` (`+1.5 stop` milky lift). Export **lossless TIFF sequences** (`["带有 Alpha 的 TIFF 序列 ", "TIFF Sequence with Alpha"]`) via `aerender`, encode explicit `BT.709` CRF 14 H.264 in FFmpeg, and reclaim temp TIFFs.
  2. **Stale Disk Cache**: Always call `app.purge(PurgeTarget.ALL_CACHES)` and stage re-exported matte revisions into a fresh versioned folder (`<cut>_clean/`).
  3. **Clean Semantic `MaskRGB` + Infinite `DepthMist`**: Export via `bridges/blender/export_satsuei_mattes.py` (hides alpha-blended billboards/mist cards/beams/glass so they never punch opaque black rectangles in the `B` sky/light matte; sets world background to `1.0` infinity during `export_mist`, clamped by `ADBE Ramp` in AE).
  4. **Controlled Multi-Pass Satsuei**: Isolate bright props/drinks via `G`-matte Lumetri Highlight Recovery (`-22..-34`); keep 3-tier `ADBE Glo2` cascade at `174–192` (`0.58× / 0.36×`, `intensity <= 0.24`); place `CC Light Rays` centers strictly **off-screen** (e.g. `[2080, 1080]`); apply `ADBE Color Balance 2` with `Preserve Luminosity = 1`.
