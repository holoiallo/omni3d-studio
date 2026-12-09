"""Tests for engine headless smoke caching, Houdini Apprentice license filtering,
Two-Layer Prompt Enricher, tiered anti-silent-fallback, and upstream artifact consumption audit.
"""

from __future__ import annotations

import json
from pathlib import Path
import time

from o3d.audit.checks import audit_pipeline_integrity
from o3d.cli import main as o3d_main
from o3d.config import get_config
from o3d.engines.registry import (
    ENGINE_CATALOG,
    HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES,
    _apply_smoke_and_license_overlay,
    load_smoke_cache,
    save_smoke_cache,
)
from o3d.engines.router import enrich_prompt_to_brief, route_task


def _fake_probe_all_ready() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for eid, cap in ENGINE_CATALOG.items():
        out[eid] = {
            **cap.to_dict(),
            "installed": True,
            "usable": True,
            "status": "ready",
            "smoke_status": "passed",
            "path": f"/fake/bin/{eid}",
            "effective_capabilities": list(cap.capabilities),
            "blocked_capabilities": [],
            "license_tier": None,
            "license_note": None,
        }
    return out


def test_smoke_cache_roundtrip_and_disqualification(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("O3D_HOME", str(tmp_path / "o3d_home"))
    cfg = get_config(force_reload=True, probe_blender=False)

    now = time.time()
    cache_entries = {
        "pymeshlab": {
            "engine": "pymeshlab",
            "path": "/fake/bin/pymeshlab",
            "checked_at": now,
            "ok": False,
            "rc": 3221225477,
            "duration_s": 1.2,
            "detail": "pymeshlab headless smoke failed (rc=3221225477)",
            "license_tier": None,
            "blocked_capabilities": [],
            "license_note": None,
        },
        "houdini": {
            "engine": "houdini",
            "path": "/fake/bin/houdini",
            "checked_at": now,
            "ok": True,
            "rc": 0,
            "duration_s": 2.1,
            "detail": "hython ok (version=22.0.508, license=Apprentice)",
            "license_tier": "apprentice",
            "blocked_capabilities": list(HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES),
            "license_note": "Houdini Apprentice: USD/ABC/FBX/Karma stripped.",
        },
    }
    saved_path = save_smoke_cache(cache_entries, cfg)
    assert saved_path.is_file()
    loaded = load_smoke_cache(cfg)
    assert loaded["pymeshlab"]["ok"] is False
    assert loaded["houdini"]["license_tier"] == "apprentice"

    probe = _fake_probe_all_ready()
    overlaid = _apply_smoke_and_license_overlay(probe, loaded)

    # Failed engine must be marked smoke_failed & unusable
    assert overlaid["pymeshlab"]["status"] == "smoke_failed"
    assert overlaid["pymeshlab"]["usable"] is False

    # Houdini Apprentice must strip solaris_karma_usd but keep heightfield_terrain/openvdb_generation/pop_particles
    assert overlaid["houdini"]["usable"] is True
    assert overlaid["houdini"]["license_tier"] == "apprentice"
    assert "solaris_karma_usd" not in overlaid["houdini"]["effective_capabilities"]
    assert "heightfield_terrain" in overlaid["houdini"]["effective_capabilities"]
    assert "openvdb_generation" in overlaid["houdini"]["effective_capabilities"]

    # Routing must disqualify smoke-failed engine from primary AND supporting tools
    routed = route_task(
        "PyMeshLab remesh and decimate forest rock scan",
        domain="D2",
        engines_probe=overlaid,
        vram_gb=12.0,
    )
    assert routed["primary_engine"]["engine"] != "pymeshlab"
    assert all(s["engine"] != "pymeshlab" for s in routed["supporting_tools"])
    assert any("pymeshlab" in w for w in routed["smoke_warnings"])


def test_smoke_cache_ttl_expiry_reverts_to_unverified() -> None:
    probe = _fake_probe_all_ready()
    stale_cache = {
        "pymeshlab": {
            "engine": "pymeshlab",
            "path": "/fake/bin/pymeshlab",
            "checked_at": time.time() - (25.0 * 3600.0),
            "ok": False,
            "rc": 3221225477,
            "detail": "expired failure",
        }
    }
    overlaid = _apply_smoke_and_license_overlay(probe, stale_cache, ttl_sec=24.0 * 3600.0)
    assert overlaid["pymeshlab"]["smoke_status"] == "unverified"
    assert overlaid["pymeshlab"]["usable"] is True


def test_prompt_enricher_colloquial_cad_and_nature_and_tiers() -> None:
    probe = _fake_probe_all_ready()
    probe["houdini"]["license_tier"] = "apprentice"
    probe["houdini"]["blocked_capabilities"] = list(HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES)
    probe["houdini"]["effective_capabilities"] = [
        c for c in probe["houdini"]["capabilities"] if c not in HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES
    ]
    probe["houdini"]["license_note"] = "Houdini Apprentice: watermark-free HeightField/VDB/OBJ/JSON retained."

    # 1. Colloquial Chinese CAD prompt -> D6 + Build123d primary
    cad_res = enrich_prompt_to_brief("帮我做一个可3D打印的桌面手机支架", tier="pro", engines_probe=probe, vram_gb=12.0)
    assert cad_res["ok"] is True
    assert cad_res["five_element_brief"]["domain"] == "D6"
    assert cad_res["route"]["primary_engine"]["engine"] == "build123d"
    assert cad_res["anti_overengineering_guardrails"]["no_unrequested_props"] is True
    assert cad_res["anti_overengineering_guardrails"]["interaction_mode"] == "transparent_non_blocking"
    assert len(cad_res["user_summary_lines"]) == 3

    # 2. Colloquial meadow & valley video prompt -> Houdini primary (even Apprentice) + Blender Cycles handoff + on-demand silent audio
    meadow_res = enrich_prompt_to_brief(
        "晨风吹拂的林缘草甸与溪谷密林，6秒镜头推进动画，带飘落叶片",
        tier="ultra",
        engines_probe=probe,
        vram_gb=12.0,
    )
    assert meadow_res["five_element_brief"]["is_video_or_animation"] is True
    assert meadow_res["five_element_brief"]["audio_requested"] is False
    assert meadow_res["route"]["primary_engine"]["engine"] == "houdini"
    div_engines = [row["engine"] for row in meadow_res["engine_division_table"]]
    assert "houdini" in div_engines and "blender" in div_engines
    assert any("on-demand only" in s for s in meadow_res["five_element_brief"]["deliverable_and_qa_standards"])
    assert not any("ban silent MP4" in s for s in meadow_res["five_element_brief"]["deliverable_and_qa_standards"])
    assert any("OpenEXR" in s for s in meadow_res["five_element_brief"]["deliverable_and_qa_standards"])
    assert 1 <= len(meadow_res["route"]["active_pitfalls"]) <= 6

    # 2b. Explicit audio request activates -14.0 LUFS standard in enrich_prompt_to_brief
    meadow_audio_res = enrich_prompt_to_brief(
        "晨风吹拂的林缘草甸与溪谷密林，6秒镜头推进动画，带风声和溪流音效",
        tier="pro",
        engines_probe=probe,
        vram_gb=12.0,
    )
    assert meadow_audio_res["five_element_brief"]["audio_requested"] is True
    assert any("-14.0 LUFS" in s for s in meadow_audio_res["five_element_brief"]["deliverable_and_qa_standards"])
    assert any("-14.0 LUFS" in line for line in meadow_audio_res["user_summary_lines"])

    # 3. Lite tier must stay lightweight (no forced OpenEXR)
    lite_res = enrich_prompt_to_brief("晨风吹拂的林缘草甸与溪谷密林", tier="lite", engines_probe=probe, vram_gb=12.0)
    assert lite_res["anti_overengineering_guardrails"]["tier_respected"] == "lite"
    assert not any("OpenEXR" in s for s in lite_res["five_element_brief"]["deliverable_and_qa_standards"])


def test_audit_upstream_consumption_and_tiered_fallback(tmp_path: Path) -> None:
    hou_obj = tmp_path / "terrain_eroded.obj"
    hou_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    pbr_png = tmp_path / "rock_normal.png"
    pbr_png.write_bytes(b"\x89PNG\r\n\x1a\nfakebytes")
    orphan_obj = tmp_path / "unused_facade.obj"
    orphan_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")

    route_file = tmp_path / "route.json"
    route_file.write_text(
        json.dumps(
            {
                "engine_division_table": [
                    {"stage": "primary_production", "engine": "houdini", "tier_role": "primary"},
                    {"stage": "support_material", "engine": "material_maker", "tier_role": "supporting"},
                    {"stage": "final_lookdev_render", "engine": "blender", "tier_role": "primary"},
                ]
            }
        ),
        encoding="utf-8",
    )

    assembly_script = tmp_path / "build_scene.py"
    assembly_script.write_text(
        f"TERRAIN = '{hou_obj.name}'\nNORMAL_MAP = '{pbr_png.name}'\n",
        encoding="utf-8",
    )

    # Case 1: Clean pass with consumed primary artifact + logged supporting fallback
    good_manifest = {
        "engines": {
            "houdini": {
                "tier_role": "primary",
                "artifacts": [str(hou_obj)],
                "fallback_used": False,
            },
            "material_maker": {
                "tier_role": "supporting",
                "fallback_used": True,
                "fallback_to": "pbr_extractor",
                "fallback_reason": "material_maker headless crashed rc=3221225477",
                "fallback_artifacts": [str(pbr_png)],
            },
        }
    }
    res_ok = audit_pipeline_integrity(
        route_json=route_file,
        artifact_manifest=good_manifest,
        scene_scripts=[assembly_script],
    )
    assert res_ok["passed"] is True, res_ok["issues"]
    assert len(res_ok["fallback_disclosures"]) == 1
    assert res_ok["fallback_disclosures"][0]["engine"] == "material_maker"
    assert len(res_ok["consumed_upstream_artifacts"]) == 2

    # Case 2: Unconsumed facade upstream artifact MUST hard-fail
    facade_manifest = {
        "engines": {
            "houdini": {
                "tier_role": "primary",
                "artifacts": [str(hou_obj), str(orphan_obj)],
                "fallback_used": False,
            },
            "material_maker": {
                "tier_role": "supporting",
                "fallback_used": True,
                "fallback_to": "pbr_extractor",
                "fallback_reason": "crashed",
            },
        }
    }
    res_facade = audit_pipeline_integrity(
        route_json=route_file,
        artifact_manifest=facade_manifest,
        scene_scripts=[assembly_script],
    )
    assert res_facade["passed"] is False
    assert any("Unconsumed upstream artifact" in iss for iss in res_facade["issues"])

    # Case 3: Unapproved primary engine fallback MUST hard-fail
    unapproved_primary = {
        "engines": {
            "houdini": {
                "tier_role": "primary",
                "fallback_used": True,
                "fallback_to": "blender",
                "fallback_reason": "hython crashed",
                "user_approved_fallback": False,
            },
            "material_maker": {
                "tier_role": "supporting",
                "fallback_used": True,
                "fallback_to": "pbr_extractor",
                "fallback_reason": "crashed",
            },
        }
    }
    res_unapproved = audit_pipeline_integrity(
        route_json=route_file,
        artifact_manifest=unapproved_primary,
        scene_scripts=[assembly_script],
    )
    assert res_unapproved["passed"] is False
    assert any("user_approved_fallback=true" in iss for iss in res_unapproved["issues"])

    # Case 4: Silent bypass (missing planned engine in manifest) MUST hard-fail
    silent_bypass = {"engines": {"material_maker": good_manifest["engines"]["material_maker"]}}
    res_bypass = audit_pipeline_integrity(
        route_json=route_file,
        artifact_manifest=silent_bypass,
        scene_scripts=[assembly_script],
    )
    assert res_bypass["passed"] is False
    assert any("possible silent bypass" in iss for iss in res_bypass["issues"])


def test_cli_prompt_and_audit_manifest_flags(tmp_path: Path, capsys) -> None:
    rc = o3d_main(["prompt", "帮我做一个可3D打印的桌面手机支架", "--tier", "pro", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["five_element_brief"]["domain"] == "D6"
    assert len(out["engine_division_table"]) >= 1

    # Also test CLI audit --planned-engines + --artifact-manifest
    art = tmp_path / "part.step"
    art.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
    asm = tmp_path / "assemble.py"
    asm.write_text("IMPORT_PATH = 'part.step'\n", encoding="utf-8")
    mf = tmp_path / "upstream_manifest.json"
    mf.write_text(
        json.dumps({"engines": {"build123d": {"tier_role": "primary", "artifacts": [str(art)], "fallback_used": False}}}),
        encoding="utf-8",
    )
    rc_aud = o3d_main(
        [
            "audit",
            "--planned-engines",
            "build123d",
            "--artifact-manifest",
            str(mf),
            "--scene-scripts",
            str(asm),
            "--json",
        ]
    )
    assert rc_aud == 0
    aud_out = json.loads(capsys.readouterr().out)
    assert aud_out["passed"] is True
    assert aud_out["pipeline_ssot"]["passed"] is True


def test_docs_contain_ep08_and_prompt_enricher_guardrails() -> None:
    root = Path(__file__).resolve().parents[1]
    skill_md = (root / "SKILL.md").read_text(encoding="utf-8")
    rules_md = (root / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    playbook_md = (root / "references" / "visual-pitfall-playbook.md").read_text(encoding="utf-8")
    sup_md = (root / "agents" / "o3d-supervisor.md").read_text(encoding="utf-8")

    assert "o3d doctor --smoke" in skill_md
    assert "o3d route" in skill_md and "--enrich" in skill_md
    assert "user_approved_fallback" in rules_md
    assert "EP-08" in playbook_md
    assert "upstream_manifest.json" in sup_md
