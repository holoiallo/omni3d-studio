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
    assert out_mov.is_file()
    assert any("-noui" in c and "-r" in c for c in calls)
    assert any("-project" in c and "-comp" in c and "Cyber_Finishing" in c for c in calls)

    # Test exec_engine_script with custom .jsx and alias "ae"
    custom_jsx = tmp_path / "custom_hud.jsx"
    custom_jsx.write_text("var x = 1;", encoding="utf-8")
    exec_res = exec_engine_script("ae", custom_jsx, params={"title": "TEST"})
    assert exec_res["ok"] is True
    assert exec_res["op"] == "run_script"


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
