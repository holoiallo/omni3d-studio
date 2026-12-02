"""Regression tests for D2 Nature Ecosystem / Morning Meadow Valley methodology & code upgrades."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from o3d.audio.cli import _cmd_plan
from o3d.audio.sfx_library import _pick_and_fetch_cue, plan_audio_cues
from o3d.audit.checks import audit_multilayer_exr, audit_temporal_stability
from o3d.audit.cli import register_cli as register_audit_cli


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_audio_plan_spec_string_project_and_d2_nature_preset(tmp_path: Path) -> None:
    spec_path = tmp_path / "spec.json"
    out_path = tmp_path / "cue_sheet.json"
    spec_path.write_text(
        json.dumps(
            {
                "project": "morning_meadow_valley",
                "title": "Morning-Breeze Forest-Edge Meadow & Creek Valley Woods",
                "domain": "D2",
                "timeline": {"fps": 24, "duration_sec": 6.0},
            }
        ),
        encoding="utf-8",
    )
    args = argparse.Namespace(
        prompt=["gentle", "morning", "breeze", "meadow", "creek", "birdsong"],
        spec=str(spec_path),
        duration=None,
        domain=None,
        preset=None,
        target_lufs=-14.0,
        out=str(out_path),
        json=True,
    )
    rc = _cmd_plan(args)
    assert rc == 0
    sheet = json.loads(out_path.read_text(encoding="utf-8"))
    assert sheet["preset"] == "d2_nature"
    assert sheet["duration_s"] == 6.0
    assert sheet["highpass_hz"] == 95.0
    foley_queries = [e["query"] for e in sheet["foley_events"]]
    assert "footstep gravel" not in foley_queries
    assert "bell chime" not in foley_queries

    # Ruins prompts on D2 still route to d2_ruins
    ruins_sheet = plan_audio_cues("ancient stone temple ruins storm", duration_s=8.0, domain="D2")
    assert ruins_sheet["preset"] == "d2_ruins"


def test_sfx_pinning_honors_local_path_and_asset_id_over_fuzzy_cache(tmp_path: Path) -> None:
    stem_a = tmp_path / "breeze_custom.wav"
    stem_b = tmp_path / "spring_birds.wav"
    stem_a.write_bytes(b"RIFF0000WAVE")
    stem_b.write_bytes(b"RIFF0000WAVE")

    class _FakeCache:
        def list_cached(self, domain: str = "audio") -> list[dict]:
            return [
                {
                    "id": "birds-id-1",
                    "name": "Spring Birds Forest 01.mp3",
                    "provider": "openverse_audio",
                    "author": "ANARKYA",
                    "license": "CC0",
                    "sha256": "aaa",
                    "path": str(stem_b),
                    "url": "https://example.invalid/birds.mp3",
                },
                {
                    "id": "breeze-id-2",
                    "name": "breeze_custom.wav",
                    "provider": "openverse_audio",
                    "author": "keweldog",
                    "license": "CC0",
                    "sha256": "bbb",
                    "path": str(stem_a),
                    "url": "https://example.invalid/breeze.wav",
                },
            ]

    class _FakeRegistry:
        def search(self, *args, **kwargs):
            return {"items": []}

    class _FakeRuntime:
        cache = _FakeCache()
        registry = _FakeRegistry()

    # 1. Explicit `local_path` must win over fuzzy query ("forest") that would hit birds first in cache!
    res_local = _pick_and_fetch_cue(
        _FakeRuntime(),
        {
            "query": "wind leaves forest breeze",
            "local_path": str(stem_a),
            "asset_id": "breeze-id-2",
            "provider_hint": "openverse_audio",
        },
        query_cache={},
        allow_network=False,
    )
    assert res_local is not None
    assert Path(res_local["sample_path"]).resolve() == stem_a.resolve()
    assert res_local["author"] == "keweldog"
    assert res_local["asset_id"] == "breeze-id-2"

    # 2. Explicit `asset_id` + `provider_hint` without `local_path` must resolve exact cache ID, not fuzzy match!
    res_aid = _pick_and_fetch_cue(
        _FakeRuntime(),
        {
            "query": "wind leaves forest breeze",
            "asset_id": "breeze-id-2",
            "provider_hint": "openverse_audio",
        },
        query_cache={},
        allow_network=False,
    )
    assert res_aid is not None
    assert Path(res_aid["sample_path"]).resolve() == stem_a.resolve()
    assert res_aid["asset_id"] == "breeze-id-2"


def test_exr_zdepth_and_mist_exempt_from_radiometric_firefly_warning(tmp_path: Path) -> None:
    oiio = pytest.importorskip("OpenImageIO")
    exr_path = tmp_path / "meadow_test.exr"
    w, h = 64, 36
    beauty = np.full((h, w, 4), 0.35, dtype=np.float32)
    zdepth = np.full((h, w, 4), 1.0e10, dtype=np.float32)  # sky infinity depth
    mist = np.full((h, w, 4), 0.25, dtype=np.float32)

    s_b = oiio.ImageSpec(w, h, 4, oiio.FLOAT)
    s_b.attribute("name", "Beauty")
    s_b.attribute("Camera", "Cam_Wide_Hero")
    s_z = oiio.ImageSpec(w, h, 4, oiio.FLOAT)
    s_z.attribute("name", "ZDepth")
    s_m = oiio.ImageSpec(w, h, 4, oiio.FLOAT)
    s_m.attribute("name", "Mist")

    out = oiio.ImageOutput.create(str(exr_path))
    assert out is not None
    assert out.open(str(exr_path), [s_b, s_z, s_m])
    assert out.write_image(beauty)
    assert out.open(str(exr_path), s_z, "AppendSubimage")
    assert out.write_image(zdepth)
    assert out.open(str(exr_path), s_m, "AppendSubimage")
    assert out.write_image(mist)
    out.close()

    res = audit_multilayer_exr(exr_path, expect_layers=["Beauty", "ZDepth", "Mist"], require_camera=True)
    assert res["passed"] is True
    assert not any("ZDepth" in wmsg for wmsg in res["warnings"])


def test_temporal_stability_distinguishes_coherent_foliage_motion_from_1px_rgb_fireflies(tmp_path: Path) -> None:
    # Case 1: Coherent smooth moving green foliage band (broad 8px-wide bright green grass leaf shifting 3px)
    coh_dir = tmp_path / "coherent_foliage"
    coh_dir.mkdir()
    for idx in range(4):
        img = np.full((96, 128, 3), 24, dtype=np.uint8)
        x0 = 20 + idx * 4
        # Smoothly moving 14px-wide backlit bright green leaf strip (~1.5% of image area -> chroma_p995 > 0.34)
        img[20:76, x0 : x0 + 14] = (35, 165, 25)
        Image.fromarray(img).save(coh_dir / f"frame_{idx:04d}.png")

    res_coh = audit_temporal_stability(coh_dir)
    assert res_coh["ok"] is True
    assert res_coh["max_chroma_p995"] > 0.34
    assert res_coh["max_isolated_delta_p995"] <= 0.14
    assert res_coh["passed"] is True
    assert any("coherent high-chroma motion" in w for w in res_coh["warnings"])

    # Case 2: Stochastic 1px RGB spectral dispersion rainbow confetti MUST still hard-fail!
    ff_dir = tmp_path / "rgb_confetti"
    ff_dir.mkdir()
    rng = np.random.default_rng(7)
    for idx in range(4):
        img = np.full((96, 128, 3), 30, dtype=np.uint8)
        # Scatter ~1.5% random 1-pixel pure red/green/blue rainbow fireflies changing every frame
        ys = rng.integers(2, 94, size=180)
        xs = rng.integers(2, 126, size=180)
        for k, (y, x) in enumerate(zip(ys, xs)):
            img[y, x] = [(255, 10, 10), (10, 255, 10), (10, 10, 255)][k % 3]
        Image.fromarray(img).save(ff_dir / f"frame_{idx:04d}.png")

    res_ff = audit_temporal_stability(ff_dir)
    assert res_ff["passed"] is False
    assert res_ff["max_isolated_delta_p995"] > 0.14


def test_audit_cli_supports_compare_render_alias() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    register_audit_cli(sub)
    ns = parser.parse_args(["audit", "--compare-ref", "ref.jpg", "--compare-render", "ren.png"])
    assert ns.compare_ref == "ref.jpg"
    assert ns.render_img == "ren.png"


def test_compat_helpers_audit_scene_fallback_and_playbooks_present() -> None:
    compat_src = (REPO_ROOT / "bridges" / "blender" / "_compat.py").read_text(encoding="utf-8")
    for sym in (
        "def new_comp_math(",
        "def new_comp_mix(",
        "def setup_glare_node(",
        "def get_rl_output(",
        "def import_gltf_catalog_variants(",
    ):
        assert sym in compat_src, f"Missing helper {sym} in _compat.py"

    audit_bridge_src = (REPO_ROOT / "bridges" / "blender" / "audit_scene.py").read_text(encoding="utf-8")
    assert "def _count_evaluated_instances(" in audit_bridge_src
    assert "def _select_diagnostic_engine(" in audit_bridge_src

    vp_doc = (REPO_ROOT / "references" / "visual-pitfall-playbook.md").read_text(encoding="utf-8")
    assert "### VP-14:" in vp_doc
    assert "### VP-15:" in vp_doc
    assert "### EP-07:" in vp_doc

    b5_doc = (REPO_ROOT / "references" / "blender5-api-pitfalls.md").read_text(encoding="utf-8")
    assert "17. **Blender 5.3 Unified Compositor Math & Mix Nodes**" in b5_doc
    assert "21. **Houdini 22 HeightField & Particle Solver Pitfalls**" in b5_doc
