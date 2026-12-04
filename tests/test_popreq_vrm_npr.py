"""Unit and hygiene tests for Popreq/Hurray! VRM MToon 1.0 NPR preset, bridge, and recipe."""

from __future__ import annotations

from pathlib import Path

from o3d.domains.d5_mograph_npr import NPR_PRESETS, build_d5_mograph_npr_spec
from o3d.engines.recipes import EXPERT_RECIPES, list_expert_recipes
from o3d.npr.cli import _PRESET_CHOICES
from o3d.npr.pipeline import bridge_script_path, build_npr_spec
from tests.e2e.assertions import assert_no_hardcoded_local_paths, assert_no_import_bpy


def test_popreq_vrm_anime_preset_and_cli_choices(tmp_path: Path) -> None:
    assert "popreq_vrm_anime" in NPR_PRESETS
    assert "popreq_vrm_anime" in _PRESET_CHOICES
    spec = build_d5_mograph_npr_spec("boy grasping sun above megastructure", preset="popreq_vrm_anime", duration_s=4.0)
    assert spec["view_transform"] == "Standard"
    assert spec["npr"]["outline"]["method"] == "mtoon_color_trace"

    built = build_npr_spec("boy grasping sun", preset="popreq_vrm_anime", out_dir=tmp_path / "npr_out", duration_s=2.0)
    assert built["ok"] is True
    assert Path(built["spec_path"]).is_file()


def test_popreq_bridge_and_recipe_registered() -> None:
    bpath = bridge_script_path("popreq_vrm_anime")
    assert bpath.name == "npr_popreq_anime.py"
    assert bpath.is_file()
    assert bridge_script_path("spiderverse_mograph").name == "npr_mograph.py"

    assert "blender_popreq_vrm_npr" in EXPERT_RECIPES
    rec = EXPERT_RECIPES["blender_popreq_vrm_npr"]
    assert rec.domain == "D5"
    assert rec.engine == "blender"
    assert any(r["id"] == "blender_popreq_vrm_npr" for r in list_expert_recipes())


def test_repo_wide_isolation_and_zero_hardcoded_paths() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    assert_no_import_bpy(repo_root / "o3d")
    assert_no_hardcoded_local_paths(repo_root)
