# 3D Spatial Audio & Free External CC0 SFX Playbook

Mandatory sound-design reference for Omni3D Studio (`o3d audio` & `o3d hub`). Every animated or cinematic video deliverable (`.mp4` / `.mov`) **MUST** include layered real CC0 external SFX + spatial convolution reverb mastered to `-14.0 LUFS` (`-1.0 dBTP`) — never deliver silent video or raw sine-wave / white-noise Foley.

---

## 1. Integrated Free External SFX Libraries (Zero-Auth First)

All free external SFX providers are integrated directly into `o3d hub` and `o3d audio` with SHA-256 caching and automatic `CREDITS.md` attribution:

| Provider ID | Source | Auth | License | Best Role |
|---|---|---|---|---|
| `openverse_audio` | WordPress Openverse API indexing **Freesound CC0 / PDM** (`cdn.freesound.org` HQ MP3) | **Keyless** | CC0 / Public Domain | Long ambience beds (rain storms, thunder, forest wind, fire crackle, clockwork, ocean, city rain) & cinematic field recordings |
| `cc0_sfx` | Curated 4,000+ **CC0 Public Domain SFX Pack** (Kenney Impact/RPG/Interface/Sci-Fi/UI, 100-CC0-wood-metal, 75-breaking-falling-hit, 40-water-splash, Smol Mechanisms, Organic Wooshes) | **Keyless** | CC0 1.0 Universal | Crisp short Foley transients (impacts, metal clangs, shattering rock, footsteps, water splashes, mechanical switches, cloth/whooshes) |
| `audio` | Federated router: Freesound API v2 (if `FREESOUND_API_KEY` set, CC0-filtered) → `openverse_audio` → `cc0_sfx` → filtered Wikimedia Commons fallback | Optional Key | CC0 / Open | Unified search across all audio sources with CN→EN Foley ontology translation |
| `local` | User-mounted local SFX libraries (`o3d hub mount <dir>`) | Offline | User | Studio Foley packs & custom recordings (searched first, works offline) |

> Bilingual CN/EN search works out of the box (e.g. `o3d audio search "金属撞击"`, `o3d audio search "暴雨雷声"`, `o3d audio search "碎石破碎"`).

---

## 2. Mandatory 4-Step Cinema Audio Workflow

1. **Plan (`o3d audio plan` or auto-emitted by `o3d director compile`)**:
   ```bash
   o3d audio plan "暴雨雷声中的悬崖古松与破碎岩石金属撞击" --spec ./work/spec.json --out ./work/audio_cue_sheet.json --json
   ```
   Inspect and customize `audio_cue_sheet.json` to align `time_s`, `position [x, y, z]`, `velocity [vx, vy, vz]`, `room_reverb`, `ambience_beds`, and `foley_events` to exact shot/VFX action frames.
2. **Search, Fetch & Audition Individual Stems (MANDATORY Before Mixing)**:
   ```bash
   o3d audio search "ice in glass clink" --role foley --limit 8 --json
   o3d hub get openverse_audio <asset_id> --domain audio --json
   ```
   - **Never trust Freesound filenames/tags blindly**: field recordings frequently contain glass-on-table scraping, chair/table dragging, mic handling rumble, or singing-glass drones. On multimodal hosts, **listen directly to every individual cached stem via `read_file` BEFORE pinning `provider` + `asset_id` in `audio_cue_sheet.json`**, and discard any stem with extraneous noise!
   - For delicate macro tabletop/beverage spots (`d1_beverage_glass`), set `"ambience_beds": []` (clean Foley-only mode with zero synthetic low-frequency bed injection) and `"highpass_hz": 120.0` so quiet microphone rumble is never amplified by `-14.0 LUFS` normalization.
3. **Resolve, Spatialize, Convolve Reverb & Master (`o3d audio mix`)**:
   ```bash
   o3d audio mix --cue-sheet ./work/audio_cue_sheet.json --out ./work/master.wav --target-lufs -14.0 --json
   ```
   - Automatically downloads & SHA-256-caches real CC0 stems from `openverse_audio` & `cc0_sfx`.
   - Applies leading-silence onset trimming, equal-power ambience crossfade looping, deterministic micro-pitch variation, inverse-distance attenuation + air-absorption LPF + ITD + radial Doppler, gated sub-bass reinforcement on impacts, stereo physical room convolution reverb (`studio_tight`, `forest_open`, `canyon_storm`, `hall_cathedral`, `industrial_metal`, `cyber_alley`, or custom `--ir <room.wav>`), and gentle master `highpass_hz` sub-rumble protection (`45 Hz` default; `120–180 Hz` for delicate macro glass/ice Foley).
   - Emits sibling `audio_manifest.json` proving `real_samples_used`, `real_sample_ratio`, and attribution `credits`. Listen directly to `master.wav` via `read_file` to verify clean tone before muxing.
   - **Anti-AAC Inter-Sample Overshoot**: High-crest transients (watch escapement clicks, stone fractures) hard-clipped at `-1.0 dBFS` can overshoot to `0.0 dBFS` under FFmpeg AAC MDCT encoding. `o3d.audio.spatial_foley.normalize_lufs` enforces `-1.35 dBFS` smooth `tanh` soft-knee limiting plus a zero-phase `14.8 kHz` Butterworth ultrasonic anti-aliasing guard so the muxed `.mp4` passes `peak <= -0.2 dBFS` cleanly.
   - **Slow-Motion Time-Stretch & Pitch Sync (`timescale < 0.5`)**: Pitch-shifting alone (`-2..-3 st`) still leaves pouring/splash acoustics at normal `1×` rhythmic cadence. Whenever `timescale < 0.5` (slow motion / high-speed photography), set `"slow_mo_timescale": <ts>` (or per-cue `"time_stretch": 0.55..0.70`) in `audio_cue_sheet.json` (auto-populated by `plan_audio_cues(..., timescale=<ts>)` and slow-mo prompt cues). `o3d audio mix` automatically applies artifact-free FFmpeg `atempo` / phase-vocoder time-stretching alongside gentle pitch shift so acoustic cadence matches visual time dilation!
4. **Physics-to-Audio Timestamp Sync, Mux & Hard Audit (`o3d audio mux` + `o3d audit --audio --out-json`)**:
   - **Mandatory Event Sync**: Before locking `audio_cue_sheet.json`, read actual physical event frames verbatim from `sim_metrics.json` / animation markers (e.g. `overflow_start_frame / fps`, footstep contact frames, cloth snap or stone impact frame) so every Foley cue `time_s` lands within `<= 0.25 s` of the visual event — never reuse stale timestamps from an earlier simulation!
   ```bash
   o3d audio mux --video ./work/render.mp4 --audio ./work/master.wav --out ./work/final.mp4 --json
   o3d audit --audio ./work/final.mp4 --audio-manifest ./work/audio_manifest.json --out-json ./work/audit_audio.json --json
   o3d hub credits ./work --out ./work/CREDITS.md
   ```
   Or pass `--audio ./work/master.wav` (or `--auto-audio`) directly to `o3d render`.

---

## 3. Hard Audio Quality Gate (`o3d audit --audio` / `o3d_audit_audio`)

Delivery is **FAILED** if ANY of the following hold:
- Video (`.mp4`/`.mov`) has no audio stream (`has_audio_stream == False`).
- Integrated loudness falls outside `-14.0 ± 1.5 LUFS` or peak exceeds `-0.2 dBFS`.
- Spectrum is dominated by static pure sine waves (`narrowband_tone_ratio > 0.72`).
- `audio_manifest.json` is missing or reports pure synthetic fallback (`real_samples_used < 1` or `real_sample_ratio < 0.5`).
- **Low-Frequency Rumble Warning (`low_freq_rumble_ratio > 0.65`)**: If `< 250 Hz` dominates a non-explosion/non-thunder scene (e.g. macro product/beverage), immediately inspect individual stems and cue-sheet `ambience_beds` / `highpass_hz` to remove unintended scraping or synthetic bass rumble.
