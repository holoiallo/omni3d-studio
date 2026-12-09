"""Unit & integration tests for external free CC0 SFX Hub providers, real-sample spatial mixer,
physical convolution reverb, zero-token audio audit gate, and director/planner/router enforcement.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from o3d.audio.sfx_library import SAMPLE_RATE, plan_audio_cues
from o3d.audio.spatial_foley import mux_audio_video, render_cue_sheet, synthesize_soundscape
from o3d.audit.checks import audit_audio_deliverable
from o3d.director.spec import compile_intent
from o3d.engines.planner import plan_production
from o3d.engines.router import route_task
from o3d.hub.cache import HubCache
from o3d.hub.credits import CreditLedger
from o3d.hub.providers import (
    AudioProvider,
    CC0SFXPackProvider,
    OpenverseAudioProvider,
    normalize_sfx_query,
)


def _write_realistic_wav(path: Path, *, duration_s: float = 1.5, kind: str = "ambience", seed: int = 7) -> Path:
    """Create a broadband non-sine WAV fixture simulating a real field/foley recording."""
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    # Multi-band modulated pink-ish texture + crisp transient bursts
    raw = rng.standard_normal((n, 2))
    freqs = np.fft.rfftfreq(n, d=1.0 / SAMPLE_RATE)
    for ch in range(2):
        spec = np.fft.rfft(raw[:, ch])
        scale = np.where(freqs > 40.0, 1.0 / np.power(np.maximum(freqs, 40.0), 0.72), 0.0)
        raw[:, ch] = np.fft.irfft(spec * scale, n=n)
    if kind == "foley":
        # Leading silence (0.05s) + sharp metallic/rock impact decay + multi-modal resonances
        env = np.zeros(n, dtype=np.float64)
        onset = int(0.05 * SAMPLE_RATE)
        tt = np.arange(n - onset, dtype=np.float64) / SAMPLE_RATE
        env[onset:] = np.exp(-tt * 7.5) * (1.0 - np.exp(-tt * 220.0))
        modal = (
            0.25 * np.sin(2 * math.pi * 410.0 * t)
            + 0.18 * np.sin(2 * math.pi * 1180.0 * t)
            + 0.12 * np.sin(2 * math.pi * 2730.0 * t)
        )
        sig = (raw * 0.75 + modal[:, None] * 0.25) * env[:, None]
    else:
        mod_l = 0.55 + 0.45 * np.sin(2 * math.pi * 0.8 * t) * np.cos(2 * math.pi * 0.27 * t)
        mod_r = 0.55 + 0.45 * np.cos(2 * math.pi * 0.75 * t + 0.4)
        sig = np.stack([raw[:, 0] * mod_l, raw[:, 1] * mod_r], axis=1)
    peak = float(np.max(np.abs(sig))) or 1.0
    sig = (sig / peak) * 0.7
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), sig, SAMPLE_RATE, subtype="PCM_24")
    return path


def test_bilingual_sfx_query_translation() -> None:
    q = normalize_sfx_query("暴雨雷声 金属撞击")
    low = q.lower()
    assert "rain" in low
    assert "thunder" in low
    assert "metal" in low
    assert "impact" in low


def test_openverse_and_cc0_sfx_providers_and_federated_audio(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cache = HubCache(tmp_path / "hub")
    credits = CreditLedger(tmp_path / "hub" / "credits.json")
    sample_wav = _write_realistic_wav(tmp_path / "src_impact.wav", duration_s=1.0, kind="foley")
    wav_bytes = sample_wav.read_bytes()

    def fake_get_json(url: str, **kwargs):
        if "api.openverse.org/v1/audio/39918cd2" in url:
            return {
                "id": "39918cd2-10ee-45a1-affd-eac4b2ec571f",
                "title": "Metal Impact",
                "url": "https://cdn.freesound.org/previews/530/530486-hq.mp3",
                "creator": "Rickplayer",
                "license": "cc0",
                "duration": 1790,
                "source": "freesound",
            }
        if "api.openverse.org/v1/audio/" in url:
            return {
                "results": [
                    {
                        "id": "bad-podcast-1",
                        "title": "Metal Interview Podcast Episode 3",
                        "url": "https://cdn.freesound.org/previews/1/bad.mp3",
                        "creator": "Talker",
                        "license": "cc0",
                        "duration": 90000,
                        "source": "freesound",
                    },
                    {
                        "id": "39918cd2-10ee-45a1-affd-eac4b2ec571f",
                        "title": "Metal Impact",
                        "url": "https://cdn.freesound.org/previews/530/530486-hq.mp3",
                        "creator": "Rickplayer",
                        "license": "cc0",
                        "duration": 1790,
                        "source": "freesound",
                    },
                ]
            }
        if "CC0-Public-Domain-Sounds/git/trees" in url:
            return {
                "tree": [
                    {"type": "blob", "path": "kenney_impactsounds/Audio/impactMetal_heavy_001.ogg", "size": 12000},
                    {"type": "blob", "path": "kenney_musicjingles/Audio/jingles_NES00.ogg", "size": 9000},
                ]
            }
        raise AssertionError(f"Unexpected URL: {url}")

    def fake_download(url: str, dest: Path, **kwargs):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(wav_bytes)
        return dest, "abc123def456", len(wav_bytes)

    monkeypatch.delenv("FREESOUND_API_KEY", raising=False)
    monkeypatch.setattr("o3d.hub.providers.http_get_json", fake_get_json)
    monkeypatch.setattr("o3d.hub.providers.download_file_atomic", fake_download)

    ov = OpenverseAudioProvider(cache, credits)
    ov_hits = ov.search("金属撞击", limit=5)
    assert len(ov_hits) == 1
    assert ov_hits[0].id == "39918cd2-10ee-45a1-affd-eac4b2ec571f"
    assert ov_hits[0].license == "CC0"
    ov_dl = ov.get("39918cd2-10ee-45a1-affd-eac4b2ec571f")
    assert ov_dl.ok and Path(ov_dl.path).is_file()

    pack = CC0SFXPackProvider(cache, credits)
    pack_hits = pack.search("metal impact", limit=5)
    assert len(pack_hits) == 1
    assert "impactMetal_heavy_001" in pack_hits[0].id
    # Music jingle should be excluded by default
    assert all("jingles" not in h.id.lower() for h in pack_hits)
    pack_dl = pack.get(pack_hits[0].id)
    assert pack_dl.ok and pack_dl.license == "CC0"

    fed = AudioProvider(cache, credits)
    fed_hits = fed.search("metal impact", limit=6)
    assert any(h.id.startswith("openverse:") for h in fed_hits)
    assert any(h.id.startswith("cc0_sfx:") for h in fed_hits)


def test_real_sample_cue_sheet_mix_reverb_and_audio_audit(tmp_path: Path) -> None:
    amb_wav = _write_realistic_wav(tmp_path / "rain_bed.wav", duration_s=1.4, kind="ambience", seed=11)
    imp_wav = _write_realistic_wav(tmp_path / "rock_shatter.wav", duration_s=0.9, kind="foley", seed=22)

    sheet = plan_audio_cues("暴雨雷声中的碎石破碎与金属撞击", duration_s=3.2, domain="D4")
    assert sheet["room_reverb"]["preset"] == "canyon_storm"
    assert len(sheet["ambience_beds"]) >= 1
    assert len(sheet["foley_events"]) >= 2

    # Bind local real WAV fixtures directly into the cue sheet
    for bed in sheet["ambience_beds"]:
        bed["sample_path"] = str(amb_wav)
        bed["provider"] = "openverse_audio"
        bed["asset_id"] = "rain_storm_01"
        bed["license"] = "CC0"
    for idx, ev in enumerate(sheet["foley_events"]):
        ev["sample_path"] = str(imp_wav)
        ev["provider"] = "cc0_sfx"
        ev["asset_id"] = f"shatter_{idx:02d}"
        ev["license"] = "CC0"

    out_wav = tmp_path / "master.wav"
    res = render_cue_sheet(sheet, out_wav, resolve_hub=True, allow_network=False)
    assert res["ok"] is True
    assert out_wav.is_file()
    assert Path(res["manifest_path"]).is_file()
    assert res["real_samples_used"] >= 3
    assert res["real_sample_ratio"] == 1.0
    assert res["degraded_to_synthetic"] is False
    assert abs(res["measured_lufs"] - (-14.0)) <= 1.0
    assert res["peak_dbfs"] <= -0.5

    # Audit must PASS for real-sample mixed WAV
    aud_ok = audit_audio_deliverable(out_wav, require_real_sfx=True)
    assert aud_ok["passed"] is True, aud_ok["issues"]
    assert aud_ok["manifest"]["real_sample_ratio"] == 1.0

    # Pure synthetic track MUST FAIL when require_real_sfx=True
    synth_wav = tmp_path / "synth_only.wav"
    synthesize_soundscape(synth_wav, preset="d1_watch", duration_s=2.0, use_hub_sfx=False)
    aud_synth_fail = audit_audio_deliverable(synth_wav, require_real_sfx=True)
    assert aud_synth_fail["passed"] is False
    assert any("synthetic" in msg.lower() for msg in aud_synth_fail["issues"])

    # Pure static sine wave MUST FAIL spectral check even with allow_synthetic
    sine_wav = tmp_path / "pure_sine.wav"
    t = np.arange(SAMPLE_RATE * 2, dtype=np.float64) / SAMPLE_RATE
    sine = np.stack([0.25 * np.sin(2 * math.pi * 440.0 * t)] * 2, axis=1)
    sf.write(str(sine_wav), sine, SAMPLE_RATE, subtype="PCM_24")
    aud_sine = audit_audio_deliverable(sine_wav, require_real_sfx=False)
    assert aud_sine["passed"] is False
    assert any("sine" in msg.lower() for msg in aud_sine["issues"])

    # Test silent MP4 failure vs muxed MP4 pass (if ffmpeg available)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        silent_mp4 = tmp_path / "silent.mp4"
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=160x90:d=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(silent_mp4),
            ],
            check=True,
        )
        aud_silent = audit_audio_deliverable(silent_mp4, require_real_sfx=True)
        assert aud_silent["passed"] is False
        assert aud_silent["has_audio_stream"] is False

        final_mp4 = tmp_path / "final_with_sfx.mp4"
        mux_audio_video(silent_mp4, out_wav, final_mp4)
        aud_final = audit_audio_deliverable(
            final_mp4,
            manifest_path=res["manifest_path"],
            require_real_sfx=True,
        )
        assert aud_final["passed"] is True, aud_final["issues"]
        assert aud_final["has_audio_stream"] is True


def test_director_planner_router_and_mcp_enforce_audio(tmp_path: Path) -> None:
    # 1. Director compile auto-generates populated audio_plan & audio_cue_sheet.json
    compiled = compile_intent("暴雨悬崖上的机械护手与火焰特效 8 秒短片", out_dir=tmp_path / "dir_out")
    assert compiled["ok"] is True
    cue_path = Path(compiled["artifacts"]["audio_cue_sheet_json"])
    assert cue_path.is_file()
    cue_data = json.loads(cue_path.read_text(encoding="utf-8"))
    assert len(cue_data["ambience_beds"]) >= 1
    assert len(cue_data["foley_events"]) >= 2

    # 2. Planner DAG includes on-demand spatial_audio stage only when audio/foley is requested
    fake_probe = {
        eid: {"installed": True, "status": "ready"}
        for eid in ("hunyuan3d", "pymeshlab", "material_maker", "houdini", "unreal", "blender", "mitsuba", "godot", "build123d", "mujoco")
    }
    plan_silent_default = plan_production("Create a stylized NPR character jump animation shot", engines_probe=fake_probe, vram_gb=12.0)
    assert "spatial_audio" not in {s["id"] for s in plan_silent_default["stages"]}

    plan = plan_production("Create a cinematic stormy rock shatter VFX shot with spatial foley audio", engines_probe=fake_probe, vram_gb=12.0)
    stages_by_id = {s["id"]: s for s in plan["stages"]}
    assert "spatial_audio" in stages_by_id
    assert stages_by_id["spatial_audio"]["engine"] == "o3d_audio"
    assert "spatial_audio" in stages_by_id["audit_verify"]["depends_on"]

    # 3. Router emits on-demand audio_policy (default False unless requested; bans pure synth Foley when audio is requested)
    routed = route_task("Cinematic stormy cliff shatter shot", engines_probe=fake_probe, vram_gb=12.0)
    assert "audio_policy" in routed
    assert routed["audio_policy"]["mode"] == "on_demand"
    assert routed["audio_policy"]["required_for_video_deliverables"] is False
    assert "openverse_audio" in routed["audio_policy"]["preferred_free_sfx_providers"]
    assert "cc0_sfx" in routed["audio_policy"]["preferred_free_sfx_providers"]
    assert "pure_sine_wave_and_white_noise_only_foley" in routed["audio_policy"]["forbidden_shortcuts"]
    routed_with_sfx = route_task("Cinematic stormy cliff shatter shot with spatial foley audio", engines_probe=fake_probe, vram_gb=12.0)
    assert routed_with_sfx["audio_policy"]["required_for_video_deliverables"] is True

    # 4. MCP server exposes compact multiplexed audio/audit tools by default AND full tools with --full
    proc = subprocess.run(
        [sys.executable, "-m", "o3d.mcp_server", "--check"],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["mode"] == "compact"
    assert payload["schema_bytes"] < 12000
    assert {"o3d_audio", "o3d_audit", "o3d_doctor"} <= set(payload["tools"])

    proc_full = subprocess.run(
        [sys.executable, "-m", "o3d.mcp_server", "--check", "--full"],
        capture_output=True,
        text=True,
        check=True,
    )
    tools_full = set(json.loads(proc_full.stdout)["tools"])
    assert {
        "o3d_audio_search",
        "o3d_audio_plan",
        "o3d_audio_mix",
        "o3d_audio_render",
        "o3d_audio_mux",
        "o3d_audio_audit",
        "o3d_audit_audio",
    } <= tools_full
