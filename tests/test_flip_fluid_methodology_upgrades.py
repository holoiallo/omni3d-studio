"""Regression tests for Round-3 FLIP fluid, velocity motion blur, slow-mo audio stretch, quiet GPU denoise, and EXR metadata stamping upgrades."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from o3d.audio.sfx_library import SAMPLE_RATE, plan_audio_cues
from o3d.audio.spatial_foley import (
    _stft_phase_vocoder_stretch,
    _time_stretch_audio,
    render_cue_sheet,
)
from o3d.audit.checks import audit_multilayer_exr, stamp_multilayer_exr_metadata

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_slow_mo_plan_audio_cues_enables_time_stretch() -> None:
    normal = plan_audio_cues("Studio teapot pouring tea into ceramic bowl", duration_s=5.0, domain="D4")
    assert "slow_mo_timescale" not in normal
    assert all(abs(float(ev.get("time_stretch", 1.0)) - 1.0) < 1e-6 for ev in normal["foley_events"])

    slow_explicit = plan_audio_cues(
        "Ceramic teapot pouring amber tea into stoneware bowl",
        duration_s=5.0,
        domain="D4",
        timescale=0.31,
    )
    assert slow_explicit["slow_mo_timescale"] == pytest.approx(0.31, abs=1e-3)
    assert 0.55 <= slow_explicit["default_time_stretch"] <= 0.70
    assert all(0.55 <= float(ev["time_stretch"]) <= 0.70 for ev in slow_explicit["foley_events"])

    slow_bilingual = plan_audio_cues("慢镜头 写实流体倒水飞溅", duration_s=5.0, domain="D4")
    assert slow_bilingual["slow_mo_timescale"] < 0.5
    assert 0.55 <= slow_bilingual["default_time_stretch"] <= 0.70


def test_time_stretch_audio_and_cue_sheet_render(tmp_path: Path) -> None:
    sr = SAMPLE_RATE
    t = np.arange(int(1.0 * sr), dtype=np.float64) / sr
    # Broadband modulated percussive signal (not a pure sine)
    rng = np.random.default_rng(123)
    noise = rng.standard_normal(t.shape[0]) * np.exp(-t * 2.5)
    sig = 0.45 * np.sin(2.0 * math.pi * 440.0 * t) * np.exp(-t * 1.8) + 0.35 * noise

    voc = _stft_phase_vocoder_stretch(sig, 0.62, sr=sr)
    assert voc.shape[0] > int(1.45 * sr)
    assert np.all(np.isfinite(voc))

    stretched = _time_stretch_audio(sig, 0.62, sr=sr)
    assert stretched.shape[0] > int(1.45 * sr)
    assert np.all(np.isfinite(stretched))

    src_wav = tmp_path / "water_pour_cc0.wav"
    sf.write(str(src_wav), sig, sr, subtype="PCM_24")

    out_wav = tmp_path / "master.wav"
    sheet = {
        "preset": "d4_mech_drop",
        "duration_s": 3.0,
        "target_lufs": -14.0,
        "slow_mo_timescale": 0.31,
        "highpass_hz": 120.0,
        "ambience_beds": [],
        "foley_events": [
            {
                "id": "pour_01",
                "kind": "splash",
                "time_s": 0.1,
                "duration_s": 2.4,
                "sample_path": str(src_wav),
                "provider": "openverse_audio",
                "asset_id": "test_water_pour",
                "pitch_semitones": -1.5,
                "gain": 1.0,
            }
        ],
    }
    res = render_cue_sheet(sheet, out_wav, resolve_hub=False, allow_network=False)
    assert res["ok"] is True
    assert res["real_samples_used"] == 1
    assert out_wav.is_file()
    manifest = Path(res["manifest_path"])
    assert manifest.is_file()
    mtxt = manifest.read_text(encoding="utf-8")
    assert '"time_stretch": 0.624' in mtxt


def test_stamp_multilayer_exr_metadata_roundtrip(tmp_path: Path) -> None:
    oiio = pytest.importorskip("OpenImageIO")
    exr_path = tmp_path / "test_multilayer.exr"

    w, h = 32, 24
    sp0 = oiio.ImageSpec(w, h, 4, oiio.FLOAT)
    sp0.attribute("name", "Beauty")
    sp0.attribute("Camera", "<none>")
    sp1 = oiio.ImageSpec(w, h, 1, oiio.FLOAT)
    sp1.attribute("name", "Z-Depth")
    sp1.attribute("Camera", "<none>")

    arr0 = np.full((h, w, 4), 0.35, dtype=np.float32)
    arr1 = np.linspace(0.5, 2.5, w * h, dtype=np.float32).reshape(h, w, 1)

    out = oiio.ImageOutput.create(str(exr_path))
    assert out is not None
    assert out.open(str(exr_path), (sp0, sp1))
    assert out.write_image(arr0)
    assert out.open(str(exr_path), sp1, "AppendSubimage")
    assert out.write_image(arr1)
    out.close()

    pre = audit_multilayer_exr(exr_path, expect_layers=["Beauty", "Z-Depth"], require_camera=True)
    assert pre["passed"] is False

    stamped = stamp_multilayer_exr_metadata(
        exr_path,
        camera_name="Cam_Still01_CrownPeak",
        render_time="00:08.42",
        frame=30,
        color_interop_id="lin_ap1_scene",
    )
    assert stamped["ok"] is True
    assert stamped["subimage_count"] == 2

    post = audit_multilayer_exr(
        exr_path,
        expect_layers=["Beauty", "Z-Depth"],
        expected_size=(w, h),
        require_camera=True,
    )
    assert post["passed"] is True
    assert post["metadata"]["camera"] == "Cam_Still01_CrownPeak"
    assert post["metadata"]["render_time"] == "00:08.42"
    assert post["subimage_count"] == 2


def test_blender_compat_defines_round3_helpers() -> None:
    src = (REPO_ROOT / "bridges" / "blender" / "_compat.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "configure_quiet_gpu_cycles" in fn_names
    assert "bind_velocity_attribute" in fn_names
    assert "add_velocity_deform_motion_blur" in fn_names
    assert "shader_mix_rgba" in fn_names
    assert "shader_mix_float" in fn_names
    assert "iter_action_fcurves" in fn_names
    assert "set_fcurve_interpolation" in fn_names
    assert "denoising_use_gpu" in src
    assert "GeometryNodeInputSceneTime" in src
    assert "velocity_scale" in src
    assert "GeometryNodeInputNamedAttribute" in src
    assert "GeometryNodeSetPosition" in src


def test_audit_cli_supports_repeatable_scene_scripts_and_out_json(tmp_path: Path) -> None:
    import json
    from o3d.cli import main as cli_main

    art1 = tmp_path / "bowl.obj"
    art2 = tmp_path / "fluid_0001.obj"
    art1.write_text("v 0 0 0\n", encoding="utf-8")
    art2.write_text("v 0 0 0\n", encoding="utf-8")

    s1 = tmp_path / "s1.py"
    s2 = tmp_path / "s2.py"
    s1.write_text("load('bowl.obj')\n", encoding="utf-8")
    s2.write_text("load('fluid_0001.obj')\n", encoding="utf-8")

    manifest = tmp_path / "upstream.json"
    manifest.write_text(
        json.dumps(
            {
                "engines": {
                    "pymeshlab": {"tier_role": "supporting", "fallback_used": False, "artifacts": [str(art1)]},
                    "houdini": {"tier_role": "primary", "fallback_used": False, "artifacts": [str(art2)]},
                }
            }
        ),
        encoding="utf-8",
    )
    out_json = tmp_path / "audit_receipt.json"

    rc = cli_main(
        [
            "audit",
            "--artifact-manifest",
            str(manifest),
            "--scene-scripts",
            str(s1),
            "--scene-scripts",
            str(s2),
            "--out-json",
            str(out_json),
            "--json",
        ]
    )
    assert rc == 0
    assert out_json.is_file()
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["passed"] is True
    assert len(saved["pipeline_ssot"]["consumed_upstream_artifacts"]) == 2


def test_playbooks_and_supervisor_include_flip_and_motion_blur_guardrails() -> None:
    h22 = (REPO_ROOT / "references" / "engines" / "houdini22-playbook.md").read_text(encoding="utf-8")
    vp = (REPO_ROOT / "references" / "visual-pitfall-playbook.md").read_text(encoding="utf-8")
    b5 = (REPO_ROOT / "references" / "blender5-api-pitfalls.md").read_text(encoding="utf-8")
    d3 = (REPO_ROOT / "references" / "domains" / "D3_char_rig_motion.md").read_text(encoding="utf-8")
    aud = (REPO_ROOT / "references" / "audio-sound-design.md").read_text(encoding="utf-8")
    sup = (REPO_ROOT / "agents" / "o3d-supervisor.md").read_text(encoding="utf-8")

    assert "particlesep = 0.0009" in h22
    assert "dropletbehavior" in h22
    assert "MORPH_OPEN" in h22
    assert "Camera Near-Clip Droplet Guard" in h22
    assert "VP-16" in vp and "EP-09" in vp
    assert "--out-json" in vp
    assert "add_velocity_deform_motion_blur" in b5
    assert "shader_mix_rgba" in b5
    assert "iter_action_fcurves" in b5
    assert "stamp_multilayer_exr_metadata" in b5
    assert "Pin Group" in d3 and "ptcache.bake_all" in d3
    assert "sim_metrics.json" in aud
    assert "VP-16" in sup and "EP-09" in sup and "sim_metrics.json" in sup
