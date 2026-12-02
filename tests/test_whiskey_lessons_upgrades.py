"""Regression tests locking in all engineering lessons learned from the Whiskey & Ice production run."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image
import pytest
import soundfile as sf

from o3d.audio.sfx_library import SAMPLE_RATE, plan_audio_cues
from o3d.audio.spatial_foley import render_cue_sheet
from o3d.audit.checks import (
    audit_audio_deliverable,
    audit_multilayer_exr,
    audit_temporal_stability,
)
from o3d.engines.router import detect_capabilities, route_task


def test_router_brushed_brass_does_not_false_trigger_brush_3dgs():
    """'brushed brass' must NEVER trigger the Brush 3DGS engine, while genuine 3DGS prompts still do."""
    prompt = (
        "85mm macro studio product film of faceted crystal whiskey glass with ice cubes "
        "and brushed brass coaster on dark walnut tabletop"
    )
    caps = detect_capabilities(prompt, "D1")
    assert "gs3d_training" not in caps

    fake_probe = {
        "brush": {"installed": True, "status": "ready"},
        "mitsuba": {"installed": True, "status": "ready"},
        "blender": {"installed": True, "status": "ready"},
        "build123d": {"installed": True, "status": "ready"},
    }
    res = route_task(prompt, domain="D1", engines_probe=fake_probe, vram_gb=12.0)
    assert res["primary_engine"]["engine"] != "brush"
    assert "macro_closeup" in res["shot_scales"]
    assert "verify_4frame_temporal_stability_before_full_render" in res["asset_sourcing_policy"]["macro_closeup"]["mandatory_checks"]

    # Genuine 3DGS prompt with Brush still routes cleanly to brush
    gs_res = route_task("train 3dgs gaussian splat ply using brush", domain="D7", engines_probe=fake_probe, vram_gb=12.0)
    assert gs_res["primary_engine"]["engine"] == "brush"


def test_audio_plan_beverage_glass_preset_and_zero_synthetic_rumble(tmp_path: Path):
    """Macro whiskey/ice prompts must route to d1_beverage_glass (not d1_watch) and inject zero synthetic rumble."""
    sheet = plan_audio_cues("85mm macro whiskey tumbler with rotating ice cubes", domain="D1", duration_s=3.0)
    assert sheet["preset"] == "d1_beverage_glass"
    assert sheet["ambience_beds"] == []
    assert sheet.get("highpass_hz", 0) >= 100.0
    assert any("ice" in e["query"].lower() for e in sheet["foley_events"])

    # Create a crisp broadband (>2 kHz) glass/ice clink transient WAV (not narrowband sine waves!)
    sr = SAMPLE_RATE
    t = np.arange(int(0.6 * sr), dtype=np.float64) / sr
    rng = np.random.default_rng(7)
    from scipy import signal as _sig
    b_bp, a_bp = _sig.butter(3, [2000.0 / (sr * 0.5), 9500.0 / (sr * 0.5)], btype="bandpass")
    broadband = _sig.lfilter(b_bp, a_bp, rng.standard_normal(len(t))) * np.exp(-t * 14.0)
    transient = broadband + 0.15 * np.sin(2 * math.pi * 3420.0 * t) * np.exp(-t * 22.0)
    stem_wav = tmp_path / "clean_ice_clink.wav"
    sf.write(str(stem_wav), transient, sr, subtype="PCM_16")

    custom_sheet = {
        "schema_version": "1.0",
        "preset": "d1_beverage_glass",
        "duration_s": 2.5,
        "sample_rate": sr,
        "target_lufs": -14.0,
        "highpass_hz": 140.0,
        "room_reverb": {"preset": "studio_tight", "rt60_s": 0.35, "pre_delay_ms": 6.0, "damping_hz": 7200.0, "wet_mix": 0.12},
        "ambience_beds": [],
        "foley_events": [
            {"id": "ice_1", "role": "foley", "kind": "glass_ice", "sample_path": str(stem_wav), "time_s": 0.25, "duration_s": 0.6, "position": [0.0, 0.5, 0.0], "gain": 0.9, "reverb_send": 0.15},
            {"id": "ice_2", "role": "foley", "kind": "glass_ice", "sample_path": str(stem_wav), "time_s": 1.35, "duration_s": 0.6, "position": [0.1, 0.5, 0.0], "gain": 0.8, "reverb_send": 0.15},
        ],
    }
    out_wav = tmp_path / "master.wav"
    mix_res = render_cue_sheet(custom_sheet, out_wav, resolve_hub=False, allow_network=False)
    assert mix_res["ok"] is True
    assert mix_res["synthetic_fallbacks"] == 0
    assert mix_res["real_sample_ratio"] == 1.0

    audit_res = audit_audio_deliverable(out_wav, require_real_sfx=True)
    assert audit_res["passed"] is True
    assert audit_res["low_freq_rumble_ratio"] is not None
    assert audit_res["low_freq_rumble_ratio"] < 0.15


def test_audit_temporal_stability_detects_chromatic_flicker(tmp_path: Path):
    """Smooth frames must pass temporal audit; rainbow spectral confetti flickering must fail."""
    clean_dir = tmp_path / "clean_frames"
    noisy_dir = tmp_path / "noisy_frames"
    clean_dir.mkdir()
    noisy_dir.mkdir()

    rng = np.random.default_rng(123)
    base = np.zeros((128, 128, 3), dtype=np.float32)
    base[:, :, 0] = 0.65
    base[:, :, 1] = 0.42
    base[:, :, 2] = 0.12

    for i in range(4):
        # Smooth tiny luminance pan
        clean = np.clip(base + i * 0.008, 0.0, 1.0)
        Image.fromarray((clean * 255).astype(np.uint8)).save(clean_dir / f"frame_{i + 1:04d}.png")

        # Heavy single-wavelength rainbow confetti flickering frame-to-frame
        noisy = base.copy()
        mask_g = rng.random((128, 128)) < 0.18
        mask_m = rng.random((128, 128)) < 0.18
        noisy[mask_g] = [0.05, 0.98, 0.10]
        noisy[mask_m] = [0.98, 0.05, 0.92]
        Image.fromarray((noisy * 255).astype(np.uint8)).save(noisy_dir / f"frame_{i + 1:04d}.png")

    clean_res = audit_temporal_stability(clean_dir)
    assert clean_res["passed"] is True
    assert clean_res["mean_chroma_mad"] < 0.01

    noisy_res = audit_temporal_stability(noisy_dir)
    assert noisy_res["passed"] is False
    assert noisy_res["mean_chroma_mad"] > 0.08
    assert noisy_res["issues"]


def test_audit_multilayer_exr_multipart_subimages(tmp_path: Path):
    """OpenImageIO multi-part OpenEXR 2.0 audit must inspect ALL subimages and catch missing layers."""
    oiio = pytest.importorskip("OpenImageIO")
    exr_path = tmp_path / "test_multipart.exr"

    specs = []
    arrays = []
    for name, chans, val in [
        ("Beauty", ("Beauty.R", "Beauty.G", "Beauty.B", "Beauty.A"), 0.5),
        ("Specular", ("Specular.R", "Specular.G", "Specular.B", "Specular.A"), 1.2),
        ("Transmission", ("Transmission.R", "Transmission.G", "Transmission.B", "Transmission.A"), 0.8),
        ("Z-Depth", ("Z-Depth.V",), 0.65),
    ]:
        sp = oiio.ImageSpec(32, 32, len(chans), oiio.HALF if len(chans) == 4 else oiio.FLOAT)
        sp.channelnames = chans
        sp.attribute("name", name)
        specs.append(sp)
        arrays.append(np.full((32, 32, len(chans)), val, dtype=np.float32))

    out = oiio.ImageOutput.create(str(exr_path))
    assert out is not None
    assert out.open(str(exr_path), tuple(specs))
    append_mode = getattr(oiio, "AppendSubimage", None)
    if append_mode is None and hasattr(oiio, "OpenMode"):
        append_mode = oiio.OpenMode.AppendSubimage
    for idx, arr in enumerate(arrays):
        if idx > 0:
            assert out.open(str(exr_path), specs[idx], append_mode if append_mode is not None else "AppendSubimage")
        assert out.write_image(arr)
    out.close()

    ok_res = audit_multilayer_exr(exr_path, expect_layers=["Beauty", "Specular", "Transmission", "Z-Depth"])
    assert ok_res["passed"] is True
    assert ok_res["subimage_count"] == 4

    fail_res = audit_multilayer_exr(exr_path, expect_layers=["Beauty", "MotionVector"])
    assert fail_res["passed"] is False
    assert "MotionVector" in fail_res["missing_layers"]
