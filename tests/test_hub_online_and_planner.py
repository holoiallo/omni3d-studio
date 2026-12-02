"""Unit tests for free on-demand Hub providers, PBR unpacking, zip-slip guards, and multi-stage DAG planner."""

from __future__ import annotations

import json
from pathlib import Path
import zipfile

import pytest

from o3d.engines.planner import plan_production, validate_dag
from o3d.hub.cache import HubCache, extract_zip_safe
from o3d.hub.credits import CreditLedger
from o3d.hub.providers import (
    KhronosAssetsProvider,
    MaterialMakerProvider,
    QuaterniusProvider,
)
from o3d.hub.registry import HubValidationError, classify_pbr_maps


def test_classify_pbr_maps_prefers_opengl_normal(tmp_path: Path) -> None:
    files = []
    for fname in (
        "Rock_Color.png",
        "Rock_NormalDX.png",
        "Rock_NormalGL.png",
        "Rock_Roughness.png",
        "Rock_AmbientOcclusion.png",
        "Rock_Displacement.png",
    ):
        fp = tmp_path / fname
        fp.write_bytes(b"x")
        files.append(fp)

    maps = classify_pbr_maps(files)
    assert maps["albedo"].endswith("Rock_Color.png")
    assert maps["normal"].endswith("Rock_NormalGL.png")
    assert maps["roughness"].endswith("Rock_Roughness.png")
    assert maps["ao"].endswith("Rock_AmbientOcclusion.png")
    assert maps["displacement"].endswith("Rock_Displacement.png")


def test_extract_zip_safe_and_rejects_zip_slip(tmp_path: Path) -> None:
    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("Wood_Color.png", b"png")
        zf.writestr("__MACOSX/._Wood_Color.png", b"junk")
    extracted = extract_zip_safe(good_zip, tmp_path / "out")
    assert len(extracted) == 1
    assert extracted[0].name == "Wood_Color.png"

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", b"boom")
    with pytest.raises(HubValidationError):
        extract_zip_safe(evil_zip, tmp_path / "out_evil")


def test_quaternius_materialmaker_khronos_on_demand(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cache = HubCache(tmp_path / "hub")
    credits = CreditLedger(tmp_path / "hub" / "credits.json")

    def fake_get_json(url: str, **kwargs):
        if "quaternius-showcase/git/trees" in url:
            return {
                "tree": [
                    {"type": "blob", "path": "public/glb/animals_pack/Fox.glb", "size": 1234},
                    {"type": "blob", "path": "README.md", "size": 50},
                ]
            }
        if "api/getMaterials" in url:
            return [{"id": 54, "name": "Concrete", "type": 0, "author": "Raedwulf", "license": "CC0", "tags": "Concrete"}]
        if "api/getMaterial" in url:
            return {"id": 54, "name": "Concrete", "json": '{"connections": [], "nodes": []}'}
        if "model-index.json" in url:
            return [{"name": "DamagedHelmet", "label": "Damaged Helmet", "tags": ["core"], "variants": {"glTF-Binary": "DamagedHelmet.glb"}}]
        raise AssertionError(f"Unexpected JSON URL: {url}")

    def fake_download(url: str, dest: Path, **kwargs):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"glTF" + b"\x00" * 32)
        return dest, "deadbeef", dest.stat().st_size

    monkeypatch.setattr("o3d.hub.providers.http_get_json", fake_get_json)
    monkeypatch.setattr("o3d.hub.providers.download_file_atomic", fake_download)

    qp = QuaterniusProvider(cache, credits)
    q_hits = qp.search("fox", limit=5)
    assert len(q_hits) == 1 and q_hits[0].id == "animals_pack__Fox"
    q_dl = qp.get("animals_pack__Fox")
    assert q_dl.ok and q_dl.license == "CC0" and Path(q_dl.path).name == "Fox.glb"

    mp = MaterialMakerProvider(cache, credits)
    m_hits = mp.search("concrete", limit=5)
    assert len(m_hits) == 1 and m_hits[0].id == "54"
    m_dl = mp.get("54")
    assert m_dl.ok and Path(m_dl.path).suffix == ".ptex"

    kp = KhronosAssetsProvider(cache, credits)
    k_hits = kp.search("helmet", limit=5)
    assert len(k_hits) == 1 and k_hits[0].id == "DamagedHelmet"
    k_dl = kp.get("DamagedHelmet")
    assert k_dl.ok and Path(k_dl.path).name == "DamagedHelmet.glb"


def test_multi_stage_dag_planner_and_cycle_validation(tmp_path: Path) -> None:
    fake_probe = {
        eid: {"installed": True, "status": "ready"}
        for eid in ("hunyuan3d", "pymeshlab", "material_maker", "houdini", "unreal", "blender", "mitsuba", "godot", "build123d", "mujoco")
    }
    plan = plan_production(
        "Create a custom creature sculpture with stone PBR ground, Houdini pyro fire VDB, and render in UE5",
        engines_probe=fake_probe,
        vram_gb=12.0,
        out_json=tmp_path / "plan.json",
    )
    assert plan["ok"] is True
    assert plan["dag"]["valid"] is True
    engines_used = {s["id"]: s["engine"] for s in plan["stages"]}
    assert engines_used["ai3d_hero"] == "hunyuan3d"
    assert engines_used["mesh_hygiene"] == "pymeshlab"
    assert engines_used["vfx_sim"] == "houdini"
    assert engines_used["stage_assembly_render"] == "unreal"
    assert engines_used["audit_verify"] == "o3d_audit"
    assert (tmp_path / "plan.json").is_file()

    # Cycle detection
    with pytest.raises(ValueError, match="Cycle"):
        validate_dag([
            {"id": "a", "depends_on": ["b"]},
            {"id": "b", "depends_on": ["a"]},
            {"id": "audit_verify", "depends_on": ["a"]},
        ])


def test_expert_recipes_catalog_and_mitsuba_run(tmp_path: Path) -> None:
    from o3d.engines.recipes import EXPERT_RECIPES, list_expert_recipes, run_expert_recipe
    from o3d.engines.registry import probe_all_engines

    recipes = list_expert_recipes()
    assert len(recipes) >= 5
    assert "houdini_voronoi_rbd" in EXPERT_RECIPES
    assert "ue5_lumen_pbr_showcase" in EXPERT_RECIPES

    if probe_all_engines()["mitsuba"]["installed"]:
        res = run_expert_recipe(
            "mitsuba_glass_caustics",
            out_dir=tmp_path / "mi_rec",
            params={"width": 160, "height": 120, "spp": 8},
        )
        assert res["ok"] is True
        assert Path(res["script_result"]["out_image"]).is_file()

