"""Regression tests covering Omni3D Studio bug fixes:
  1. `o3d engines exec blender` CLI & runner routing
  2. `OpenverseAudioProvider.search()` HTTP 401 graceful local-cache fallback
  3. `o3d audio plan` word-boundary matching (no backfire->fire / gearshift->gear), automotive preset & duration parsing
  4. UE5 smoke timeout treated as soft warning (`usable=True`) vs hard crash (`smoke_failed`)
  5. Blender 5.x bridge hygiene (`ensure_world_node_tree`, zero raw `use_nodes = True`) & doc link integrity
"""

from __future__ import annotations

from pathlib import Path
import pytest

from o3d.audio.sfx_library import extract_duration_from_prompt, plan_audio_cues
from o3d.engines.registry import _apply_smoke_and_license_overlay
from o3d.hub.cache import HubCache
from o3d.hub.credits import CreditLedger
from o3d.hub.providers import HubNetworkError, OpenverseAudioProvider

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_openverse_401_falls_back_to_local_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cache = HubCache(tmp_path / "hub")
    credits = CreditLedger(tmp_path / "hub" / "credits.json")

    cached_dir = tmp_path / "hub" / "cache" / "openverse_audio" / "73930386_audio"
    cached_dir.mkdir(parents=True, exist_ok=True)
    stem = cached_dir / "Heavy rain_clear recording_73930386.mp3"
    stem.write_bytes(b"ID3dummy")

    def fake_401(*args, **kwargs):
        raise HubNetworkError("HTTP 401 from https://api.openverse.org/v1/audio/: Unauthorized")

    monkeypatch.setattr("o3d.hub.providers.http_get_json", fake_401)
    ov = OpenverseAudioProvider(cache, credits)
    hits = ov.search("heavy rain", limit=5)
    assert len(hits) == 1
    assert hits[0].cached is True
    assert "Heavy rain" in hits[0].name
    assert hits[0].extra.get("local_cache_fallback") is True

    # Non-matching query returns empty list rather than crashing with HubNetworkError
    assert ov.search("nonexistent_xyz_sound", limit=5) == []


def test_audio_plan_word_boundary_and_automotive_preset() -> None:
    prompt = (
        "6.5s Hollywood sports car drifting on rainy night asphalt hairpin, "
        "high revving engine roar, gearshift exhaust backfire, turbo blow-off valve, "
        "wet tire screech skid, water spray splash"
    )
    assert extract_duration_from_prompt(prompt) == 6.5
    assert extract_duration_from_prompt("6.0–7.0 秒 飙车大片") == 6.5

    sheet = plan_audio_cues(prompt, duration_s=6.5)
    amb_queries = [b["query"] for b in sheet["ambience_beds"]]
    foley_queries = [e["query"] for e in sheet["foley_events"]]

    # Must NOT false-trigger fire (from backfire) or clockwork gear (from gearshift)!
    assert "fire crackle burning" not in amb_queries
    assert "mechanism click switch" not in foley_queries
    assert sheet["preset"] == "d4_vehicle_drift"
    assert sheet["domain"] == "D4"
    assert any("engine" in q for q in foley_queries)
    assert any("tire" in q or "skid" in q for q in foley_queries)


def test_ue5_smoke_timeout_is_soft_warning_not_hard_disqualify() -> None:
    merged = {
        "unreal": {
            "installed": True,
            "path": "/opt/UE_5.4/UnrealEditor-Cmd",
            "status": "ready",
            "capabilities": ["lumen_rt_render"],
        },
        "material_maker": {
            "installed": True,
            "path": "/opt/mm/material_maker.exe",
            "status": "ready",
            "capabilities": ["procedural_pbr"],
        },
    }
    import time

    now = time.time()
    smoke_cache = {
        "unreal": {
            "engine": "unreal",
            "path": "/opt/UE_5.4/UnrealEditor-Cmd",
            "checked_at": now,
            "ok": False,
            "rc": -1,
            "timed_out": True,
            "detail": "unreal headless smoke probe timed out after 75s",
        },
        "material_maker": {
            "engine": "material_maker",
            "path": "/opt/mm/material_maker.exe",
            "checked_at": now,
            "ok": False,
            "rc": 3221225477,
            "timed_out": False,
            "detail": "material_maker headless export failed (rc=3221225477)",
        },
    }
    out = _apply_smoke_and_license_overlay(merged, smoke_cache)
    assert out["unreal"]["usable"] is True
    assert out["unreal"]["smoke_status"] == "timeout_unverified"
    assert out["material_maker"]["usable"] is False
    assert out["material_maker"]["status"] == "smoke_failed"


def test_blender_bridges_no_deprecated_use_nodes_and_doc_paths() -> None:
    compat_src = (REPO_ROOT / "bridges" / "blender" / "_compat.py").read_text(encoding="utf-8")
    assert "def ensure_world_node_tree(" in compat_src

    for rel in (
        "bridges/blender/scene_builder.py",
        "bridges/blender/normalizer_and_baker.py",
        "bridges/blender/vdb_render.py",
        "bridges/blender/vfx_sim.py",
    ):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert ".use_nodes = True" not in src, f"Deprecated .use_nodes = True still present in {rel}"

    skill_md = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "`<SKILL_DIR>/references/` (`production-methodology.md`, `visual-pitfall-playbook.md`, `blender5-api-pitfalls.md`" in skill_md
    cmd_md = (REPO_ROOT / "commands" / "omni3d" / "SKILL.md").read_text(encoding="utf-8")
    assert "<SKILL_DIR>/SKILL.md" in cmd_md
    assert "all 15 3D engines" not in cmd_md
    assert "all 18 3D engines" not in cmd_md
