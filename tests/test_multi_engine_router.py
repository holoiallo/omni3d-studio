"""Unit tests for multi-engine 3D discovery, capability routing, and non-Blender runners."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from o3d.engines.coords import convert_mesh_axes, transform_point
from o3d.engines.registry import ENGINE_CATALOG, probe_all_engines
from o3d.engines.router import detect_capabilities, route_task
from o3d.engines.runners import ensure_ue5_template_project, run_mitsuba_render, run_mujoco_sim, run_photo_to_pbr, run_pymeshlab_process


def _mock_probe(installed_ids: set[str]) -> dict[str, dict]:
    out = {}
    for eid, cap in ENGINE_CATALOG.items():
        ok = eid in installed_ids
        out[eid] = {
            **cap.to_dict(),
            "installed": ok,
            "status": "ready" if ok else "not_installed",
            "path": f"/mock/{eid}" if ok else None,
        }
    return out


def test_router_prefers_non_blender_specialists() -> None:
    all_ready = _mock_probe(set(ENGINE_CATALOG))

    r_cad = route_task("参数化生成渐开线齿轮箱 STEP 与水密 STL", domain="D6", engines_probe=all_ready, vram_gb=12.0)
    assert r_cad["primary_engine"]["engine"] == "build123d"

    r_ue5 = route_task("UE5 Lumen Nanite 建筑写实实时漫游与 MRQ 渲染", domain="D1", engines_probe=all_ready, vram_gb=12.0)
    assert r_ue5["primary_engine"]["engine"] == "unreal"

    r_hou = route_task("Houdini Pyro 爆炸烟雾 OpenVDB 模拟与 Voronoi 破碎", domain="D4", engines_probe=all_ready, vram_gb=12.0)
    assert r_hou["primary_engine"]["engine"] == "houdini"

    r_ai = route_task("图生3D 本地 AI-3D 生成高模机甲", domain="D2", engines_probe=all_ready, vram_gb=12.0)
    assert r_ai["primary_engine"]["engine"] == "hunyuan3d"

    r_3dgs = route_task("多视角摄影测量 COLMAP 相机解算并训练 3DGS 高斯泼溅", domain="D7", engines_probe=all_ready, vram_gb=12.0)
    assert r_3dgs["primary_engine"]["engine"] in {"pycolmap", "brush"}

    r_sim = route_task("MuJoCo URDF 机械臂接触动力学碰撞仿真", domain="D6", engines_probe=all_ready, vram_gb=12.0)
    assert r_sim["primary_engine"]["engine"] == "mujoco"

    r_mat = route_task("照片转PBR 贴图提取 4K 可平铺法线贴图", domain="D2", engines_probe=all_ready, vram_gb=12.0)
    assert r_mat["primary_engine"]["engine"] == "pbr_extractor"

    r_veh = route_task("PyChrono 雨夜发卡弯 GT3 车辆动力学漂移悬架轮胎仿真", domain="D4", engines_probe=all_ready, vram_gb=12.0)
    assert r_veh["primary_engine"]["engine"] == "pychrono"

    r_gen = route_task("Genesis GPU 刚柔耦合与 SPH 流体多物理场仿真", domain="D4", engines_probe=all_ready, vram_gb=12.0)
    assert r_gen["primary_engine"]["engine"] == "genesis"

    r_spec = route_task("Mitsuba 物理光谱焦散路径追踪 免Blender渲染", domain="D1", engines_probe=all_ready, vram_gb=12.0)
    assert r_spec["primary_engine"]["engine"] == "mitsuba"


def test_router_graceful_fallback_when_ue5_houdini_missing(tmp_path: Path) -> None:
    oss_only = _mock_probe({"blender", "mitsuba", "mujoco", "pymeshlab", "build123d", "godot", "material_maker"})
    route_file = tmp_path / "route.json"
    res = route_task(
        "Houdini Pyro 爆炸烟雾与刚体破碎特效",
        domain="D4",
        engines_probe=oss_only,
        vram_gb=12.0,
        out_json=route_file,
    )
    assert res["ok"] is True
    assert res["primary_engine"]["engine"] != "houdini"
    assert res["recommended_upgrade"]["engine"] == "houdini"
    assert route_file.is_file()
    data = json.loads(route_file.read_text(encoding="utf-8"))
    assert data["recommended_upgrade"]["engine"] == "houdini"


def test_live_non_blender_runners(tmp_path: Path) -> None:
    engines = probe_all_engines()
    assert len(engines) >= 15

    # 1. MuJoCo headless physics sim (zero Blender)
    if engines["mujoco"]["installed"]:
        mj_out = tmp_path / "mujoco_drop.json"
        mj = run_mujoco_sim(None, mj_out, steps=120)
        assert mj["ok"] is True
        assert mj["max_contacts"] >= 0
        assert mj_out.is_file()

    # 2. Photo-to-PBR offline map extractor
    if engines["pbr_extractor"]["installed"]:
        from PIL import Image
        import numpy as np

        img_p = tmp_path / "sample.png"
        arr = np.zeros((64, 64, 3), dtype=np.uint8)
        arr[16:48, 16:48] = (180, 140, 100)
        Image.fromarray(arr).save(img_p)
        pbr = run_photo_to_pbr(img_p, tmp_path / "pbr")
        assert pbr["ok"] is True
        for k in ("albedo", "height", "normal", "roughness", "ao"):
            assert Path(pbr["maps"][k]).is_file()

    # 3. PyMeshLab mesh hygiene & decimation
    if engines["pymeshlab"]["installed"]:
        import trimesh

        in_m = tmp_path / "sphere.obj"
        out_m = tmp_path / "sphere_clean.obj"
        trimesh.creation.icosphere(subdivisions=3).export(in_m)
        pm = run_pymeshlab_process(in_m, out_m, op="decimate", target_faces=300)
        assert pm["ok"] is True
        assert pm["out_faces"] <= 350
        assert out_m.is_file()

    # 4. Mitsuba 3 Blender-free path tracing
    if engines["mitsuba"]["installed"]:
        mi_img = tmp_path / "mitsuba_test.png"
        mi_res = run_mitsuba_render(None, mi_img, width=160, height=120, spp=8)
        assert mi_res["ok"] is True
        assert mi_img.is_file() and mi_img.stat().st_size > 1000


def test_cross_engine_coords_and_ue5_template(tmp_path: Path) -> None:
    # Blender (1, 2, 3) meters -> UE5 (100, -200, 300) cm left-handed -> roundtrip back to Blender
    ue_pt = transform_point((1.0, 2.0, 3.0), "blender", "unreal")
    assert ue_pt == (100.0, -200.0, 300.0)
    back = transform_point(ue_pt, "unreal", "blender")
    assert back == (1.0, 2.0, 3.0)

    # Houdini +Y up (0, 2, 0) -> Blender +Z up (0, 0, 2)
    bl_pt = transform_point((0.0, 2.0, 0.0), "houdini", "blender")
    assert bl_pt == (0.0, 0.0, 2.0)

    # Mesh conversion test
    import trimesh

    src = tmp_path / "box_hou.obj"
    dst = tmp_path / "box_ue.obj"
    trimesh.creation.box(extents=(1.0, 2.0, 1.0)).export(src)
    conv = convert_mesh_axes(src, dst, src_engine="houdini", dst_engine="unreal")
    assert conv["ok"] is True
    assert conv["handedness_flipped"] is True
    assert dst.is_file()

    # UE5 template project auto-creation
    uproj = ensure_ue5_template_project(tmp_path / "ue5_tpl")
    assert uproj.is_file()
    data = json.loads(uproj.read_text(encoding="utf-8"))
    plugin_names = {p["Name"] for p in data["Plugins"]}
    assert {"PythonScriptPlugin", "MovieRenderPipeline", "InterchangeOpenVDB", "InterchangeOpenUSD"} <= plugin_names
