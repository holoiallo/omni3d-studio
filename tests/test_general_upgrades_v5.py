"""Unit tests for general-purpose Omni3D Studio vNext upgrades (100% hardware- & scene-agnostic)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_compat_contains_upgraded_general_helpers():
    src = (REPO_ROOT / "bridges" / "blender" / "_compat.py").read_text(encoding="utf-8")
    for fn in (
        "def enable_cycles_gpu_device(",
        "def configure_quiet_gpu_cycles(",
        "def add_velocity_deform_motion_blur(",
        "def build_spheres_mesh_numpy(",
        "def snap_points_to_mesh_surface(",
    ):
        assert fn in src, f"Missing helper in _compat.py: {fn}"
    # Verify default ShapeKey motion blur mode is wired cleanly
    assert 'mode: str = "shapekey"' in src
    assert 'sk_vel = obj.shape_key_add(name="VelShift"' in src
    assert "activate_gpu_backend: bool = True" in src


def test_audit_scene_excludes_volume_and_atmosphere_domains():
    src = (REPO_ROOT / "bridges" / "blender" / "audit_scene.py").read_text(encoding="utf-8")
    assert "def _is_volume_or_atmosphere_obj(" in src
    assert "o3d_audit_ignore_aabb" in src
    assert "hidden_atmo_objs" in src


def test_houdini_physics_helpers_sdf_clearance_check():
    import sys

    sys.path.insert(0, str(REPO_ROOT / "bridges" / "houdini"))
    import houdini_physics_helpers as hph

    class _MockVDBPrim:
        def sample(self, pt):
            # Inside box x > 1.0 -> negative SDF (blocked), outside -> positive SDF (clear)
            return 1.0 - pt[0]

    class _MockGeo:
        def prims(self):
            return [_MockVDBPrim()]

    clear_res = hph.check_emitter_sdf_clearance(_MockGeo(), [(0.2, 0.0, 0.0), (0.5, 1.0, 0.0)])
    assert clear_res["ok"] is True
    assert clear_res["blocked_count"] == 0

    blocked_res = hph.check_emitter_sdf_clearance(_MockGeo(), [(0.2, 0.0, 0.0), (1.3, 0.0, 0.0)])
    assert blocked_res["ok"] is False
    assert blocked_res["blocked_count"] == 1


def test_audio_cue_sheet_strict_schema_validation(tmp_path: Path):
    from o3d.audio.spatial_foley import render_cue_sheet, validate_cue_sheet_schema

    bad_sheet = {"duration_s": 3.0, "cues": [{"id": "x"}]}
    with pytest.raises(ValueError, match="unrecognized key"):
        validate_cue_sheet_schema(bad_sheet)

    bad_path = tmp_path / "bad_cues.json"
    bad_path.write_text(json.dumps(bad_sheet), encoding="utf-8")
    with pytest.raises(ValueError, match="unrecognized key"):
        render_cue_sheet(bad_path, tmp_path / "out.wav", resolve_hub=False)


def test_audio_inspect_stem_flags_shrill_and_early_spike(tmp_path: Path):
    from o3d.audio.spatial_foley import inspect_audio_stem

    sr = 48000
    t = np.linspace(0.0, 4.0, sr * 4, endpoint=False)
    # Shrill 6 kHz tone with a loud early 0.3s spike
    sig = 0.03 * np.sin(2.0 * math.pi * 6000.0 * t)
    sig[: int(0.3 * sr)] += 0.65 * np.sin(2.0 * math.pi * 6000.0 * t[: int(0.3 * sr)])
    wav_p = tmp_path / "shrill_spike.wav"
    sf.write(str(wav_p), sig.astype(np.float32), sr)

    res = inspect_audio_stem(wav_p)
    assert res["ok"] is True
    assert res["spectral_centroid_hz"] > 3800.0
    assert "high_centroid_shrill_or_small_scale" in res["flags"]
    assert "early_2s_transient_spike" in res["flags"]


def test_o3d_report_generates_verbatim_markdown_and_credits(tmp_path: Path):
    from o3d.report import generate_technical_report

    work = tmp_path / "work"
    deliv = tmp_path / "deliverables"
    work.mkdir()
    deliv.mkdir()

    (work / "cad_manifest.json").write_text(
        json.dumps({"total_hero_parts": 4, "total_hero_vertices": 12000, "total_hero_faces": 18500, "total_non_manifold": 0}),
        encoding="utf-8",
    )
    (work / "anim_render_receipt.json").write_text(
        json.dumps({
            "total_frames": 96,
            "resolution": "1920x804",
            "samples": 64,
            "avg_frame_time_s": 5.25,
            "min_frame_time_s": 4.8,
            "max_frame_time_s": 6.1,
            "total_elapsed_s": 504.0,
            "peak_vram_mib": 3200,
        }),
        encoding="utf-8",
    )
    (work / "audit_temporal.json").write_text(
        json.dumps({
            "passed": True,
            "temporal_stability": {
                "passed": True,
                "frames_analyzed": 4,
                "mean_chroma_mad": 0.012,
                "mean_chromatic_firefly_pct": 0.0002,
                "issues": [],
            },
        }),
        encoding="utf-8",
    )
    (deliv / "audio_manifest.json").write_text(
        json.dumps({
            "credits": [
                {"role": "ambience", "name": "rain_clean.wav", "provider": "openverse_audio", "author": "cc0_user", "license": "CC0", "url": "https://example.org/rain"}
            ]
        }),
        encoding="utf-8",
    )

    out_md = deliv / "report.md"
    out_cr = deliv / "CREDITS.md"
    res = generate_technical_report(work, deliverables_dir=deliv, title="Generic Test Scene", out_report=out_md, out_credits=out_cr)
    assert res["ok"] is True
    assert res["all_audits_passed"] is True
    md_text = out_md.read_text(encoding="utf-8")
    assert "18,500" in md_text
    assert "5.25 s/frame" in md_text
    assert "3200 MiB" in md_text
    assert "audit_temporal.json" in md_text
    assert "rain_clean.wav" in out_cr.read_text(encoding="utf-8")


def test_o3d_comp_grade_multilayer_exr(tmp_path: Path):
    oiio = pytest.importorskip("OpenImageIO")
    from o3d.comp.exr_grade import grade_multilayer_exr

    w, h = 64, 32
    exr_path = tmp_path / "test_ml.exr"
    beauty = np.full((h, w, 3), [0.3, 0.4, 0.5], dtype=np.float32)
    vol = np.full((h, w, 3), [0.2, 0.1, 0.02], dtype=np.float32)

    out = oiio.ImageOutput.create(str(exr_path))
    assert out is not None
    spec = oiio.ImageSpec(w, h, 6, "float")
    spec.channelnames = (
        "ViewLayer.Combined.R",
        "ViewLayer.Combined.G",
        "ViewLayer.Combined.B",
        "ViewLayer.Volume Direct.R",
        "ViewLayer.Volume Direct.G",
        "ViewLayer.Volume Direct.B",
    )
    stacked = np.concatenate([beauty, vol], axis=-1)
    assert out.open(str(exr_path), spec)
    out.write_image(stacked)
    out.close()

    out_png = tmp_path / "graded.png"
    aov_png = tmp_path / "aov.png"
    res = grade_multilayer_exr(
        exr_path,
        out_png,
        exposure_ev=0.2,
        volume_boost=1.4,
        vignette=0.15,
        grain=0.01,
        aov_plate_out=aov_png,
    )
    assert res["ok"] is True
    assert out_png.is_file() and out_png.stat().st_size > 100
    assert aov_png.is_file() and aov_png.stat().st_size > 100
    assert any("volume_boost=1.4" in op for op in res["applied_ops"])


def test_tier1_general_engines_registered_in_catalog_and_router():
    from o3d.engines.registry import ENGINE_CATALOG
    from o3d.engines.router import _CAPABILITY_CUES, _DOMAIN_PREFERRED_ORDER, _DOMAIN_SUPPORT_MAP

    for eid in ("pychrono", "genesis", "thinksound", "rhubarb", "gltfpack"):
        assert eid in ENGINE_CATALOG
        assert ENGINE_CATALOG[eid].is_open_source is True
        assert ENGINE_CATALOG[eid].headless is True

    # Superseded / broken engines must not clutter active catalog or routing tables
    for pruned in ("nvidia_warp", "instant_meshes", "natron", "material_maker", "freecad", "mmaudio_v2", "hunyuan_foley"):
        assert pruned not in ENGINE_CATALOG

    cue_keys = {k for k, _ in _CAPABILITY_CUES}
    assert {"vehicle_dynamics_sim", "unified_multiphysics", "video_to_audio_foley", "lipsync_visemes", "glb_meshopt_compress"}.issubset(cue_keys)
    assert "pychrono" in _DOMAIN_PREFERRED_ORDER["D4"]
    assert "genesis" in _DOMAIN_PREFERRED_ORDER["D4"]
    assert "gltfpack" in _DOMAIN_SUPPORT_MAP["D2"]
    assert "thinksound" in _DOMAIN_SUPPORT_MAP["D1"]
