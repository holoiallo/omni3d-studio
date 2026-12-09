"""Unit tests for the optional Adobe After Effects (`after_effects`) engine bridge,
discovery, headless smoke probe, ExtendScript ES3 hygiene, routing, DAG fallback, and CLI/recipes.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from o3d.engines.cli import register_engines_cli
from o3d.engines.planner import plan_production, validate_dag
from o3d.engines.recipes import EXPERT_RECIPES, list_expert_recipes
from o3d.engines.registry import (
    ENGINE_CATALOG,
    _smoke_probe_single_engine,
    discover_after_effects,
    probe_all_engines,
)
from o3d.engines.router import detect_capabilities, route_task
from o3d.engines.runners import (
    EngineRunError,
    exec_engine_script,
    run_after_effects_job,
    run_after_effects_render,
)


def _mock_probe(installed_ids: set[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for eid, cap in ENGINE_CATALOG.items():
        ok = eid in installed_ids
        out[eid] = {
            **cap.to_dict(),
            "installed": ok,
            "usable": ok,
            "status": "ready" if ok else "not_installed",
            "smoke_status": "passed" if ok else "not_installed",
            "path": f"/mock/{eid}" if ok else None,
            "effective_capabilities": list(cap.capabilities),
            "blocked_capabilities": [],
        }
    return out


def test_after_effects_catalog_and_jsx_es3_hygiene() -> None:
    assert "after_effects" in ENGINE_CATALOG
    cap = ENGINE_CATALOG["after_effects"]
    assert cap.category == "comp"
    assert cap.headless is True
    assert cap.is_open_source is False
    assert "mograph_hud_titles" in cap.capabilities
    assert "aep_aerender_batch" in cap.capabilities

    bridge = Path(__file__).resolve().parents[1] / "bridges" / "after_effects" / "ae_finishing_bridge.jsx"
    assert bridge.is_file()
    src = bridge.read_text(encoding="utf-8")
    # Strict ES3 checks for Adobe ExtendScript compatibility (strip comments first)
    no_comments = re.sub(r"/\*[\s\S]*?\*/|//.*", "", src)
    assert re.search(r"\b(?:let|const)\s+\w+", no_comments) is None, "ExtendScript must not use ES6 let/const"
    assert "=>" not in no_comments, "ExtendScript must not use ES6 arrow functions"
    assert "`" not in no_comments, "ExtendScript must not use template literals"
    assert "assemble_finishing" in src and "run_script" in src and "bitsPerChannel" in src
    # AE 2026 headless safety & 32-bit scale guards
    assert "if (!app.project)" in src, "Must guard app.newProject() in -noui mode"
    assert "DO_NOT_SAVE_CHANGES" in src, "Must close project without save prompt before app.quit()"
    assert "VISINF Grain Implant" in src and "VISINF Grain Implant-0021" in src
    assert "ADBE Add Grain" not in src, "Legacy non-existent matchName should be replaced by VISINF Grain Implant"
    assert "_resolveGlowThreshold255" in src, "Must normalize ADBE Glo2-0002 to 0..255 scale"
    # Multi-pass Anime Satsuei + VP-21 disk-cache purge & occluder exclusion guards
    assert "PurgeTarget.ALL_CACHES" in src, "Must purge AE disk cache on overwritten matte sequences (VP-21)"
    assert "assemble_satsuei_multipass" in src and "O3D_Protect_HighlightGrade" in src and "O3D_Hero_Backlit_LightWrap" in src

    # Verify portable Blender Satsuei MaskRGB exporter hides transparent billboard occluders & protects drinks/droplets
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridges" / "blender"))
    from export_satsuei_mattes import classify_mesh_channel, should_hide_occluder

    assert should_hide_occluder("BG_ValleyCityMist") is True
    assert should_hide_occluder("Hero_SodiumBeam") is True
    assert should_hide_occluder("VM_ShowcaseGlass") is True
    assert should_hide_occluder("Hair001") is False
    assert classify_mesh_channel("Hero_SodaCan_Body") == "G"
    assert classify_mesh_channel("Cut2_MacroBeads_2026") == "G"
    assert classify_mesh_channel("VM_24_Drinks") == "G"
    assert classify_mesh_channel("Hair001") == "R"
    assert classify_mesh_channel("Train_JR_GlassFront_0") == "B"


def test_discover_after_effects_from_env_and_version_parse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ae_root = tmp_path / "Adobe After Effects 2025" / "Support Files"
    ae_root.mkdir(parents=True)
    aer_name = "aerender.exe" if sys.platform == "win32" else "aerender"
    fx_name = "AfterFX.exe" if sys.platform == "win32" else "After Effects"
    aer = ae_root / aer_name
    fx = ae_root / fx_name
    aer.write_bytes(b"stub-aerender")
    fx.write_bytes(b"stub-afterfx")

    monkeypatch.setenv("O3D_AE_PATH", str(ae_root.parent))
    monkeypatch.delenv("O3D_AERENDER_PATH", raising=False)
    monkeypatch.delenv("AFTER_EFFECTS_ROOT", raising=False)

    info = discover_after_effects(user_cfg={})
    assert info["found"] is True
    assert info["status"] == "ready"
    assert Path(info["aerender_path"]).resolve() == aer.resolve()
    assert Path(info["afterfx_path"]).resolve() == fx.resolve()
    assert info["version"] == "2025"

    # Also verify non-Windows (Linux/macOS) discovery finds Support Files/ layout cleanly
    linux_root = tmp_path / "linux_ae" / "Adobe After Effects 2026" / "Support Files"
    linux_root.mkdir(parents=True)
    l_aer = linux_root / "aerender"
    l_fx = linux_root / "After Effects"
    l_aer.write_bytes(b"stub")
    l_fx.write_bytes(b"stub")
    monkeypatch.setattr("o3d.engines.registry.sys.platform", "linux")
    monkeypatch.setenv("O3D_AE_PATH", str(linux_root.parent))
    l_info = discover_after_effects(user_cfg={})
    assert l_info["found"] is True
    assert Path(l_info["aerender_path"]).resolve() == l_aer.resolve()
    assert Path(l_info["afterfx_path"]).resolve() == l_fx.resolve()
    assert l_info["version"] == "2026"


def test_smoke_probe_after_effects_cli_mock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    aer = tmp_path / "aerender.exe"
    aer.write_bytes(b"X" * 16)

    def _fake_smoke(cmd, timeout_sec=25.0):
        assert cmd[1] == "-help"
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout="aerender version 25.0x1\nUsage: aerender -project project_path -comp comp_name -output output_path\n",
            stderr="",
        )

    monkeypatch.setattr("o3d.engines.registry._run_smoke_subprocess", _fake_smoke)
    from o3d.config import get_config

    cfg = get_config(probe_blender=False)
    res = _smoke_probe_single_engine(
        "after_effects",
        {"installed": True, "path": str(aer), "aerender_path": str(aer), "version": "2025"},
        cfg,
    )
    assert res["ok"] is True
    assert "aerender cli ok" in res["detail"]


def test_run_after_effects_missing_raises_helpful_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "o3d.engines.runners.discover_after_effects",
        lambda: {"found": False, "path": None, "aerender_path": None, "afterfx_path": None, "status": "not_installed"},
    )
    aep = tmp_path / "demo.aep"
    aep.write_bytes(b"RIFX")
    with pytest.raises(EngineRunError, match="O3D_AERENDER_PATH"):
        run_after_effects_render(aep, tmp_path / "out.mov")
    with pytest.raises(EngineRunError, match="Blender Compositor"):
        run_after_effects_job("probe", {})


def test_run_after_effects_build_and_render_and_exec_mock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    aer = tmp_path / "aerender.exe"
    fx = tmp_path / "AfterFX.exe"
    aer.write_bytes(b"stub")
    fx.write_bytes(b"stub")
    monkeypatch.setenv("O3D_HOME", str(tmp_path / "o3d_home"))
    monkeypatch.setattr(
        "o3d.engines.runners.discover_after_effects",
        lambda: {
            "found": True,
            "path": str(aer),
            "aerender_path": str(aer),
            "afterfx_path": str(fx),
            "version": "2025",
            "status": "ready",
        },
    )

    calls: list[list[str]] = []

    def _fake_subproc(cmd, *, env=None, cwd=None, timeout=600.0):
        calls.append(list(cmd))
        if Path(cmd[0]).name == fx.name:
            job = json.loads(Path(env["O3D_AE_JOB_JSON"]).read_text(encoding="utf-8"))
            receipt_p = Path(job["receipt_path"])
            if job["op"] == "build_and_render":
                aep_out = Path(job["params"]["out_aep"])
                aep_out.parent.mkdir(parents=True, exist_ok=True)
                aep_out.write_bytes(b"MOCK_AEP")
                receipt_p.write_text(
                    json.dumps(
                        {
                            "ok": True,
                            "op": "assemble_finishing",
                            "comp_name": job["params"].get("comp_name", "O3D_Main_Finishing"),
                            "aep_path": str(aep_out),
                            "bits_per_channel": 32,
                            "layers_created": ["O3D_Base_Plate", "O3D_Optical_Glow", "O3D_HUD_Reticle"],
                        }
                    ),
                    encoding="utf-8",
                )
            elif job["op"] == "run_script":
                receipt_p.write_text(
                    json.dumps({"ok": True, "op": "run_script", "script_path": job["params"]["script_path"]}),
                    encoding="utf-8",
                )
        elif Path(cmd[0]).name == aer.name:
            out_idx = cmd.index("-output") + 1
            out_file = Path(cmd[out_idx])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(b"MOCK_MOV")
        return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

    monkeypatch.setattr("o3d.engines.runners._run_subprocess", _fake_subproc)

    out_mov = tmp_path / "deliverables" / "final_ae.mov"
    res = run_after_effects_job(
        "build_and_render",
        {
            "comp_name": "Cyber_Finishing",
            "title": "NIGHT RUN",
            "hud_text": "O3D // 24FPS",
            "out_aep": str(tmp_path / "work" / "shot.aep"),
            "out_path": str(out_mov),
            "start_frame": 1,
            "end_frame": 48,
        },
    )
    assert res["ok"] is True
    assert res["bits_per_channel"] == 32
    assert res["render"]["ok"] is True
    assert res["render"]["out_exists"] is True
    assert res["render"]["rendered_frame_count"] == 1
    assert out_mov.is_file()
    # AE 2026 Windows headless contract: -noui -s "$.evalFile('...');" (NOT -noui -r)
    assert any("-noui" in c and "-s" in c and any("$.evalFile(" in arg for arg in c) for c in calls)
    assert any(
        "-project" in c
        and "-comp" in c
        and "Cyber_Finishing" in c
        and "-mfr" in c
        and "ON" in c
        and "-mem_usage" in c
        for c in calls
    )

    # Sequence output template ([####]) should detect rendered frame files cleanly
    seq_tpl = tmp_path / "deliverables" / "seq" / "frame_[####].tif"

    def _fake_seq_subproc(cmd, *, env=None, cwd=None, timeout=600.0):
        out_dir = seq_tpl.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        for idx in range(3):
            (out_dir / f"frame_{idx:04d}.tif").write_bytes(b"TIF_DATA")
        return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

    monkeypatch.setattr("o3d.engines.runners._run_subprocess", _fake_seq_subproc)
    seq_res = run_after_effects_render(tmp_path / "work" / "shot.aep", seq_tpl, comp_name="Cyber_Finishing")
    assert seq_res["out_exists"] is True
    assert seq_res["rendered_frame_count"] == 3

    # Test exec_engine_script with custom .jsx and alias "ae"
    monkeypatch.setattr("o3d.engines.runners._run_subprocess", _fake_subproc)
    custom_jsx = tmp_path / "custom_hud.jsx"
    custom_jsx.write_text("var x = 1;", encoding="utf-8")
    exec_res = exec_engine_script("ae", custom_jsx, params={"title": "TEST"})
    assert exec_res["ok"] is True
    assert exec_res["op"] == "run_script"


def test_subprocess_gbk_decode_and_compat_volume_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    from types import SimpleNamespace
    from o3d.engines.runners import _decode_subprocess_bytes

    gbk_bytes = "完成的合成：测试".encode("gbk")
    assert "完成的合成" in _decode_subprocess_bytes(gbk_bytes)
    assert _decode_subprocess_bytes("UTF8测试".encode("utf-8")) == "UTF8测试"

    # Verify _compat helpers in host Python without real bpy (MIT/GPL boundary preserved)
    stub_bpy = SimpleNamespace(
        app=SimpleNamespace(version=(5, 3, 0)),
        context=SimpleNamespace(preferences=SimpleNamespace(addons={})),
    )
    monkeypatch.setitem(sys.modules, "bpy", stub_bpy)
    monkeypatch.delitem(sys.modules, "_compat", raising=False)
    compat_dir = str(Path(__file__).resolve().parents[1] / "bridges" / "blender")
    if compat_dir not in sys.path:
        sys.path.insert(0, compat_dir)
    _compat = importlib.import_module("_compat")

    vol_node = SimpleNamespace(type="VOLUME_PRINCIPLED")
    vol_mat = SimpleNamespace(node_tree=SimpleNamespace(nodes=[vol_node]))
    proxy_mesh = SimpleNamespace(type="MESH", name="Custom_Egg_Behind_Car", data=SimpleNamespace(materials=[vol_mat]))
    solid_mat = SimpleNamespace(node_tree=SimpleNamespace(nodes=[SimpleNamespace(type="BSDF_PRINCIPLED")]))
    hero_mesh = SimpleNamespace(type="MESH", name="Car_Body_Shell", data=SimpleNamespace(materials=[solid_mat]))

    assert _compat.is_volume_or_fx_proxy_object(proxy_mesh) is True
    assert _compat.is_volume_or_fx_proxy_object(hero_mesh) is False

    # Verify configure_quiet_gpu_cycles disables persistent_data when VOLUME object exists
    fake_scene_vdb = SimpleNamespace(
        render=SimpleNamespace(engine="EEVEE", threads_mode="AUTO", threads=16, use_persistent_data=True),
        cycles=SimpleNamespace(device="CPU", samples=1, use_adaptive_sampling=False, adaptive_threshold=0.1, use_denoising=False, denoiser="OPTIX"),
        objects=[SimpleNamespace(type="VOLUME", name="Badlands_Pyro_VDB")],
    )
    info_vdb = _compat.configure_quiet_gpu_cycles(fake_scene_vdb, activate_gpu_backend=False)
    assert info_vdb["persistent_data"] is False
    assert fake_scene_vdb.render.use_persistent_data is False

    fake_scene_static = SimpleNamespace(
        render=SimpleNamespace(engine="EEVEE", threads_mode="AUTO", threads=16, use_persistent_data=False),
        cycles=SimpleNamespace(device="CPU", samples=1, use_adaptive_sampling=False, adaptive_threshold=0.1, use_denoising=False, denoiser="OPTIX"),
        objects=[hero_mesh],
    )
    info_static = _compat.configure_quiet_gpu_cycles(fake_scene_static, activate_gpu_backend=False)
    assert info_static["persistent_data"] is True
    assert fake_scene_static.render.use_persistent_data is True


def test_router_and_planner_after_effects_and_graceful_fallback() -> None:
    all_ready = _mock_probe(set(ENGINE_CATALOG))
    oss_only = _mock_probe(set(ENGINE_CATALOG) - {"after_effects"})

    caps = detect_capabilities("给赛博雨夜短片做 AE 精修、片头字幕和赛博HUD镜头光晕包装", "D5")
    assert "mograph_hud_titles" in caps

    # 1. Explicit AE/HUD packaging prompt routes to after_effects when installed
    r_ae = route_task(
        "After Effects 赛博HUD动效包装与片头字幕 Optical Flares 镜头光晕精修",
        domain="D5",
        engines_probe=all_ready,
        vram_gb=12.0,
    )
    assert r_ae["primary_engine"]["engine"] == "after_effects"

    # 2. When AE is missing, gracefully falls back to Blender (Compositor/MoGraph) and recommends AE upgrade
    r_fb = route_task(
        "After Effects 赛博HUD动效包装与片头字幕 Optical Flares 镜头光晕精修",
        domain="D5",
        engines_probe=oss_only,
        vram_gb=12.0,
    )
    assert r_fb["ok"] is True
    assert r_fb["primary_engine"]["engine"] == "blender"
    assert r_fb["recommended_upgrade"]["engine"] == "after_effects"
    assert any(p["id"] == "VP-21" for p in r_ae["active_pitfalls"])

    # 3. Verify ae_anime_satsuei_multipass recipe, ES3 bridge 32-bit working space, planner smoke check & Material Maker error guard
    from o3d.engines.planner import plan_production
    from o3d.engines.recipes import EXPERT_RECIPES
    from o3d.engines.runners import EngineRunError, run_material_maker_export

    assert "ae_anime_satsuei_multipass" in EXPERT_RECIPES
    assert EXPERT_RECIPES["ae_anime_satsuei_multipass"].default_params["out_path"].endswith(".tif")

    jsx_src = (Path(__file__).resolve().parents[1] / "bridges" / "after_effects" / "ae_finishing_bridge.jsx").read_text(encoding="utf-8")
    assert "linearizeWorkingSpace" in jsx_src
    assert "ADBE Ramp" in jsx_src
    assert "ADBE Color Balance 2" in jsx_src

    with pytest.raises(EngineRunError):
        run_material_maker_export("nonexistent.ptex", "out_dir")

    # Planner must skip smoke_failed engines and reference valid D3_char_rig_motion.md
    broken_probe = _mock_probe(set(ENGINE_CATALOG))
    broken_probe["houdini"]["usable"] = False
    broken_probe["houdini"]["status"] = "smoke_failed"
    dag = plan_production("二次元角色动画与火球特效", domain="D3", engines_probe=broken_probe, vram_gb=12.0)
    char_stages = [s for s in dag["stages"] if s["id"] == "character_motion"]
    assert char_stages and char_stages[0]["expert_playbook"] == "references/domains/D3_char_rig_motion.md"
    for st in dag["stages"]:
        if st["id"] == "vfx_sim":
            assert st["engine"] != "houdini"

    # 3. Planner emits post_finishing_comp stage with AE when installed, or Blender fallback when absent/OSS
    dag_ae = plan_production(
        "制作赛博雨夜赛车短片并加片头字幕和赛博HUD后期包装",
        domain="D5",
        engines_probe=all_ready,
        vram_gb=12.0,
    )
    assert validate_dag(dag_ae["stages"])["valid"] is True
    fin_stage = next(s for s in dag_ae["stages"] if s["id"] == "post_finishing_comp")
    assert fin_stage["engine"] == "after_effects"
    assert fin_stage["fallback_note"] is None

    dag_fb = plan_production(
        "制作赛博雨夜赛车短片并加片头字幕和赛博HUD后期包装",
        domain="D5",
        engines_probe=oss_only,
        vram_gb=12.0,
    )
    assert validate_dag(dag_fb["stages"])["valid"] is True
    fin_fb = next(s for s in dag_fb["stages"] if s["id"] == "post_finishing_comp")
    assert fin_fb["engine"] == "blender"
    assert fin_fb["fallback_note"] is not None

    dag_oss = plan_production(
        "制作赛博雨夜赛车短片并加片头字幕和赛博HUD后期包装",
        domain="D5",
        prefer_open_source=True,
        engines_probe=all_ready,
        vram_gb=12.0,
    )
    fin_oss = next(s for s in dag_oss["stages"] if s["id"] == "post_finishing_comp")
    assert fin_oss["engine"] == "blender"


def test_cli_and_expert_recipes_include_after_effects() -> None:
    assert "ae_cinema_hud_finishing" in EXPERT_RECIPES
    assert any(r["id"] == "ae_cinema_hud_finishing" for r in list_expert_recipes())

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd")
    register_engines_cli(sub)
    ns_run = parser.parse_args(
        [
            "engines",
            "run",
            "after_effects",
            "--op",
            "build_and_render",
            "--input",
            "plate.png",
            "--out",
            "out.mov",
            "--title",
            "HERO",
            "--hud",
            "O3D",
            "--json",
        ]
    )
    assert ns_run.engine == "after_effects"
    assert ns_run.title == "HERO"
    assert ns_run.hud == "O3D"

    ns_exec = parser.parse_args(["engines", "exec", "after_effects", "--script", "demo.jsx", "--json"])
    assert ns_exec.engine == "after_effects"
    assert ns_exec.script == "demo.jsx"

    # Live probe includes after_effects cleanly
    live = probe_all_engines(use_smoke_cache=False)
    assert "after_effects" in live
    assert live["after_effects"]["status"] in ("ready", "not_installed")
