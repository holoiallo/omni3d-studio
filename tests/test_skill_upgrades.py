"""Unit tests for Omni3D Studio Skill Upgrades (AOV visibility, SSOT, sim cache integrity,
Gate-V side-by-side comparison sheet, shot-scale routing, and film-grade Houdini recipes).
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

from o3d.audit.checks import (
    analyze_aov_visibility,
    audit_pipeline_integrity,
    audit_sim_cache_integrity,
)
from o3d.audit.contact_sheet import build_reference_comparison_sheet
from o3d.engines.recipes import EXPERT_RECIPES, PBR_PHYSICAL_SAFE_RANGES, list_expert_recipes
from o3d.engines.router import build_asset_sourcing_policy, detect_shot_scales, route_task


def test_analyze_aov_visibility_flags_invisible_volume_and_flat_depth(tmp_path: Path) -> None:
    black_vol = np.zeros((64, 64, 3), dtype=np.float32)
    flat_depth = np.full((64, 64, 3), 0.995, dtype=np.float32)
    active_emit = np.zeros((64, 64, 3), dtype=np.float32)
    active_emit[16:48, 16:48, :] = [0.95, 0.55, 0.12]
    grad_depth = np.tile(np.linspace(0.1, 0.85, 64, dtype=np.float32)[:, None, None], (1, 64, 3))

    res_fail = analyze_aov_visibility(
        {"VolumeDirect": black_vol, "ZDepth": flat_depth, "Emit": active_emit},
        expected_non_empty=["VolumeDirect", "ZDepth", "Emit"],
    )
    assert res_fail["passed"] is False
    assert "VolumeDirect" in res_fail["invisible_passes"]
    assert "ZDepth" in res_fail["invisible_passes"]
    assert "Emit" not in res_fail["invisible_passes"]

    res_pass = analyze_aov_visibility(
        {"Emit": active_emit, "ZDepth": grad_depth},
        expected_non_empty=["Emit", "ZDepth"],
    )
    assert res_pass["passed"] is True
    assert res_pass["invisible_passes"] == []


def test_audit_sim_cache_integrity_catches_slowmo_duplicates_and_zero_face_obj(tmp_path: Path) -> None:
    vdb_dir = tmp_path / "pyro_vdb"
    vdb_dir.mkdir()
    blob_a = b"VDB_DATA_FRAME_A" * 120
    blob_b = b"VDB_DATA_FRAME_B" * 120
    # Simulate 4-frame stepped duplicate copy bug in 0.25x slow-mo
    for i in range(1, 5):
        (vdb_dir / f"steam_{i:04d}.vdb").write_bytes(blob_a)
    (vdb_dir / "steam_0005.vdb").write_bytes(blob_b)

    res_dup = audit_sim_cache_integrity(vdb_dir, pattern="*.vdb", expected_frames=5, max_consecutive_duplicates=1)
    assert res_dup["passed"] is False
    assert res_dup["max_duplicate_run"] == 4
    assert len(res_dup["duplicate_runs"]) == 1

    # Unique VDB frames should pass
    vdb_ok = tmp_path / "pyro_ok"
    vdb_ok.mkdir()
    for i in range(1, 5):
        (vdb_ok / f"steam_{i:04d}.vdb").write_bytes(f"UNIQUE_VDB_FRAME_{i:04d}_".encode() * 100)
    res_ok = audit_sim_cache_integrity(vdb_ok, pattern="*.vdb", expected_frames=4)
    assert res_ok["passed"] is True

    # Zero-face OBJ shard should fail
    obj_dir = tmp_path / "shards"
    obj_dir.mkdir()
    (obj_dir / "piece0.obj").write_text("# empty Houdini blast\n" + "v 0 0 0\n" * 150, encoding="utf-8")
    res_obj = audit_sim_cache_integrity(obj_dir, pattern="*.obj", min_bytes=100)
    assert res_obj["passed"] is False
    assert "piece0.obj" in res_obj["zero_face_objs"]


def test_audit_pipeline_integrity_catches_orphan_udim_and_usd_focal_drift(tmp_path: Path) -> None:
    udim = tmp_path / "udim"
    udim.mkdir()
    (udim / "skin_1001_albedo.png").write_bytes(b"png")
    (udim / "cloak_1003_albedo.png").write_bytes(b"png")
    (udim / "metal_1002_albedo.png").write_bytes(b"png")

    script = tmp_path / "stage6.py"
    script.write_text('img = load("metal_1002_albedo.png")\n', encoding="utf-8")

    usda = tmp_path / "master.usda"
    usda.write_text(
        'def Camera "Camera" {\n'
        "    float focalLength.timeSamples = {\n"
        "        1: 85,\n"
        "        120: 55,\n"
        "        240: 35,\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    mtlx = tmp_path / "materials.mtlx"
    mtlx.write_text('<?xml version="1.0"?><materialx version="1.38"><standard_surface name="S"/></materialx>', encoding="utf-8")

    res = audit_pipeline_integrity(
        texture_dir=udim,
        scene_scripts=[script],
        usd_path=usda,
        mtlx_path=mtlx,
        actual_focal_range_mm=(34.0, 40.0),
    )
    assert res["passed"] is False
    assert "skin_1001_albedo.png" in res["orphan_textures"]
    assert "cloak_1003_albedo.png" in res["orphan_textures"]
    assert "metal_1002_albedo.png" in res["referenced_textures"]
    assert res["usd_focal_range_mm"] == [35.0, 85.0]
    assert any("focalLength drift" in msg for msg in res["issues"])
    assert res["mtlx_image_nodes"] == 0
    assert len(res["warnings"]) == 1


def test_build_reference_comparison_sheet(tmp_path: Path) -> None:
    ref = np.full((128, 256, 3), [0.15, 0.20, 0.35], dtype=np.float32)
    ref[32:96, 80:176, :] = [0.85, 0.50, 0.15]
    ren = np.full((128, 256, 3), [0.40, 0.42, 0.45], dtype=np.float32)
    out_png = tmp_path / "cmp.png"

    res = build_reference_comparison_sheet(ref, ren, out_png, tile_size=(320, 180))
    assert res["ok"] is True
    assert out_png.is_file()
    with Image.open(out_png) as img:
        assert img.size[0] >= 640
        assert img.size[1] >= 240
    assert "luma_mean" in res["deltas"]
    assert res["deltas"]["luma_mean"] > 0.1


def test_shot_scale_routing_and_film_recipes() -> None:
    prompt = "85mm 微距特写半机械古匠侧脸毛孔伤疤，中景机械护手与多层刺绣披风，全景悬崖古松与山谷"
    scales = detect_shot_scales(prompt)
    assert scales == ["macro_closeup", "medium_hero", "wide_env"]
    policy = build_asset_sourcing_policy(scales)
    assert "raw_ai3d_without_retopo_and_uv_textures" in policy["macro_closeup"]["forbidden_shortcuts"]
    assert "flat_triangle_card_pine_on_bare_cylinder" in policy["wide_env"]["forbidden_shortcuts"]

    routed = route_task(prompt)
    assert routed["shot_scales"] == ["macro_closeup", "medium_hero", "wide_env"]
    assert "macro_closeup" in routed["asset_sourcing_policy"]

    recipe_ids = {r["id"] for r in list_expert_recipes()}
    assert {"houdini_hero_shatter", "houdini_pyro_substep_vdb", "houdini_viscous_flip_fluid"} <= recipe_ids
    assert 'grouptype").set("points")' in EXPERT_RECIPES["houdini_hero_shatter"].script_body
    assert 'isovalue").set(0.0)' in EXPERT_RECIPES["houdini_viscous_flip_fluid"].script_body
    assert "flipsolver" in EXPERT_RECIPES["houdini_viscous_flip_fluid"].script_body
    assert "wet_human_skin" in PBR_PHYSICAL_SAFE_RANGES
    assert "storm_night_world_hdri" in PBR_PHYSICAL_SAFE_RANGES


def test_cli_audit_compare_ref_and_verify_flags(tmp_path: Path) -> None:
    ref_p = tmp_path / "ref.png"
    ren_p = tmp_path / "ren.png"
    out_p = tmp_path / "cmp.png"
    Image.fromarray(np.full((64, 128, 3), 60, dtype=np.uint8)).save(ref_p)
    Image.fromarray(np.full((64, 128, 3), 120, dtype=np.uint8)).save(ren_p)

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "o3d",
            "audit",
            "--compare-ref",
            str(ref_p),
            "--render-img",
            str(ren_p),
            "--out",
            str(out_p),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert out_p.is_file()
