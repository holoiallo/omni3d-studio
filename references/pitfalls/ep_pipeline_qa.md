# Engineering Pitfall Shard 4 — Pipeline SSOT, Simulation Honesty, Audio & EXR QA (`EP-01..EP-09`)

Load on demand for multi-engine handoff verification, audio mastering, EXR parity, and supervisor QA.

### EP-01: Dual-Source Facade Drift (Unused USD / MaterialX / Orphan UDIMs)
- **Fix**: Bind every generated UDIM/PBR texture in active scene shaders and match focal lengths/frame ranges verbatim across `spec.json`, `.usda`, and `.blend`. Verify via `o3d audit --texture-dir <udim> --scene-scripts <asm.py> --usd <master.usda> --mtlx <materials.mtlx>`.

### EP-02: Simulation Fake-Out & Slow-Motion Time-Remap Desync
- **Fix**: Never silently downgrade FLIP/Pyro/POP/Cloth to analytical Python parabolas without explicit disclosure. Drive all coupled solvers from unified `sim_time(f)` substeps (never `shutil.copy2` 4-frame duplicate VDB copies); audit via `o3d audit --sim-cache-dir <dir> --cache-pattern "*.vdb"`.

### EP-03: Missing Requested Audio or Pure Sine/White-Noise Synthesis
- **Fix**: Audio is strictly **on-demand** — clean silent `-an` MP4s are valid unless the user asked for sound/SFX/BGM. When audio IS requested, run `o3d audio v2a` / `o3d audio bgm` / CC0 workflow (`o3d audio plan` → audition stems → `mix` → `mux` → `o3d audit --audio`, `-14.0 ± 1.5 LUFS`, `real_sample_ratio >= 0.5`).

### EP-04: Unaudited External CC0 Stem Scraping Noise & LUFS-Amplified Rumble
- **Fix**: Audition every cached CC0 stem via `read_file` before mixing (reject scrapes/drones/chatter). For quiet macro Foley, set `ambience_beds: []` + `highpass_hz: 120–180` and verify `low_freq_rumble_ratio` (`< 250 Hz`) on the final muxed `.mp4`.

### EP-05: AAC Inter-Sample MDCT Overshoot & Empty High-Rank Cryptomatte Slots
- **Fix**: Master via `o3d.audio.spatial_foley.normalize_lufs` (smooth `tanh` limiter + `-1.35 dBFS` ceiling + `14.8 kHz` LPF) and audit the **final muxed `.mp4`**. Set `vl.pass_cryptomatte_depth = 4` (`CryptoObject00..01`) on clean pre-impact frames.

### EP-06: Unmuted `CompositorNodeOutputFile` Silent EXR Overwrite & Missing Wireframe/UV Plates
- **Fix**: Always set `exr_node.mute = True` before saving `.blend` (`audit_scene.py` also auto-mutes it). Verify EXRs AFTER `.blend` audit via `o3d audit --exr <aov.exr> --expect-layers ... --match-image <beauty.png> --require-camera`. Always include `wireframe.png` + `uv_checker.png` in `deliverables/qa_plates/`.

### EP-07: Stale QA Plates & `CREDITS.md` vs Manifest Provenance Drift
- **Fix**: Re-render `wireframe*.png` and `uv_checker*.png` **after** the final geometry edit; reconcile `CREDITS.md` and reports verbatim against `audio_manifest.json` and `*_audit.json`. On `> 2,000`-instance GeoNodes scenes, `audit_scene.py` switches to fast Cycles GPU (`16 spp` + GPU OIDN).

### EP-08: Broken Headless Engine Bypass, License Boundary Violation & Unconsumed Upstream Artifacts
- **Fix**: Use 24h TTL `o3d doctor --smoke` (`<O3D_HOME>/cache/engine_smoke.json`) to disqualify `smoke_failed` tools and prune `Houdini Apprentice`-blocked USD/ABC/FBX/Karma capabilities. Enforce **Tiered Anti-Silent-Fallback**: primary failure = hard-stop & ask (`user_approved_fallback: true`); supporting failure = log `fallback_to` + `fallback_reason` in `work/upstream_manifest.json`. Verify consumption via `o3d audit --route-json ... --artifact-manifest ... --scene-scripts ...`.

### EP-09: Varying-Topology OBJ Velocity Motion Blur, Unpersisted Audit Receipts & CPU OIDN Bottleneck
- **Fix**: Bake Houdini OBJ `+90° X` rotation, bind `"velocity"`, attach `_compat.add_velocity_deform_motion_blur(obj, frame_index, fps=24.0, velocity_scale=timescale)` on fluid + `subdivisions=2` droplets; configure quiet renders via `_compat.configure_quiet_gpu_cycles(scene, ecores=4, use_gpu_denoising=True)` + `--silent-ecores 4`; stamp Blender 5.x EXRs via `stamp_multilayer_exr_metadata`; sync audio cues verbatim to `sim_metrics.json` (`|delta| <= 0.25 s`); and ALWAYS persist `--out-json work/audit_<gate>.json` for `o3d-supervisor`.
