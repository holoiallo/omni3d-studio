"""Regression tests for Batch 1-3 upgrades: version parity, zero zombie refs, 16-tool MCP, SDF, BGM beat-align, Satsuei grade & covers."""

from __future__ import annotations

import json
from pathlib import Path
import tomllib

import numpy as np
from PIL import Image

from o3d import __version__ as o3d_version
from o3d.audio.bgm import align_events_to_bpm, generate_acestep_bgm
from o3d.comp.satsuei_post import generate_video_covers, grade_satsuei_linear
from o3d.engines.planner import plan_production
from o3d.engines.registry import ENGINE_CATALOG
from o3d.engines.router import enrich_prompt_to_brief
from o3d.npr.satsuei import generate_anime_face_sdf
from o3d.run_queue import LANES

REPO = Path(__file__).resolve().parents[1]


def test_version_parity_and_zero_agent_audio_contradictions() -> None:
    pj = json.loads((REPO / "plugin.json").read_text(encoding="utf-8"))
    pyproj = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert pj["version"] == pyproj["project"]["version"] == o3d_version

    # Zero audio contradiction or pruned Material Maker / FreeCAD across all specialist agents
    for agent_md in (REPO / "agents").glob("*.md"):
        txt = agent_md.read_text(encoding="utf-8")
        assert "NEVER ship silent MP4s" not in txt, f"Audio contradiction in {agent_md.name}"
        assert "Never treat a muted MP4" not in txt, f"Audio contradiction in {agent_md.name}"
        assert "Material Maker" not in txt, f"Pruned Material Maker in {agent_md.name}"
        assert "FreeCAD" not in txt, f"Pruned FreeCAD in {agent_md.name}"

    # Sharded pitfall playbooks exist and SKILL.md references real paths
    for shard in ("vp_lookdev_macro.md", "vp_geo_vfx_sim.md", "vp_ae_satsuei.md", "ep_pipeline_qa.md"):
        assert (REPO / "references" / "pitfalls" / shard).is_file()
    skill_txt = (REPO / "SKILL.md").read_text(encoding="utf-8")
    assert "cross-engine-handoff.md" in skill_txt
    assert "cross-engine-handoff-playbook.md" not in skill_txt
    assert "spatial-physics-rules.md" in skill_txt

    # D5 smile gate consistency (0.995)
    d5_txt = (REPO / "references" / "domains" / "D5_mograph_npr.md").read_text(encoding="utf-8")
    assert "0.995" in d5_txt and "1.015" not in d5_txt

    # GPU/CPU lanes registered in run_queue & sdf_shadow registered in ENGINE_CATALOG
    assert {"gpu", "cpu", "blender"} <= set(LANES.keys())
    assert "sdf_shadow" in ENGINE_CATALOG


def test_router_d5_uses_standard_color_and_planner_cli_hints_valid() -> None:
    mock_probe = {
        eid: {**cap.to_dict(), "installed": True, "usable": True, "status": "ready"}
        for eid, cap in ENGINE_CATALOG.items()
    }
    res = enrich_prompt_to_brief("二次元少女在黄昏撩发特写", domain="D5", tier="pro", engines_probe=mock_probe, vram_gb=12.0)
    assert any("Standard" in s for s in res["five_element_brief"]["material_and_color_standards"])
    assert not any("ACEScg linear working space -> AgX" in s for s in res["five_element_brief"]["material_and_color_standards"])

    dag = plan_production("帮我做一个行星齿轮箱3D打印CAD零件", domain="D6", engines_probe=mock_probe, vram_gb=12.0)
    assert any("o3d cad generate --preset planetary_gearbox" in str(s.get("command_hint", "")) for s in dag["stages"])
    assert all("material_maker" not in str(s.get("command_hint", "")) for s in dag["stages"])


def test_productized_face_sdf_beat_align_satsuei_grade_and_covers(tmp_path: Path) -> None:
    # 1. 16-bit Anime Face SDF (SciPy fallback deterministic unit test)
    sdf_out = tmp_path / "face_sdf_16bit.png"
    qa_out = tmp_path / "face_sdf_qa.png"
    res_sdf = generate_anime_face_sdf(sdf_out, size=128, qa_strip_out=qa_out, use_binary=False)
    assert res_sdf["ok"] is True
    assert sdf_out.is_file() and qa_out.is_file()
    arr = np.array(Image.open(sdf_out))
    assert arr.shape == (128, 128) and arr.min() < 1000 and arr.max() > 55000

    # 2. BPM beat alignment & ACE-Step dry run
    ba = align_events_to_bpm([0.72, 1.52, 2.21], bpm=80.0, beat_offset_s=0.0, subdivision=1.0)
    assert ba["ok"] is True
    assert ba["aligned_times_s"] == [0.75, 1.5, 2.25]
    bgm_dry = generate_acestep_bgm("nostalgic lo-fi twilight piano", tmp_path / "bgm.wav", bpm=80, dry_run=True)
    assert bgm_dry["ok"] is True and bgm_dry["dry_run"] is True

    # 3. Open-source 32-bit linear Satsuei grade & 16:9 + 4:3 covers
    src_img = tmp_path / "hero_frame.png"
    grad = np.zeros((180, 320, 3), dtype=np.uint8)
    grad[:, :, 0] = np.linspace(30, 240, 320, dtype=np.uint8)[None, :]
    grad[:, :, 2] = np.linspace(210, 80, 180, dtype=np.uint8)[:, None]
    Image.fromarray(grad, mode="RGB").save(src_img)

    graded_out = tmp_path / "hero_graded.png"
    gr = grade_satsuei_linear(src_img, graded_out)
    assert gr["ok"] is True and graded_out.is_file()

    cov = generate_video_covers(graded_out, tmp_path / "covers", title="黄昏贩卖机", subtitle="BLUE HOUR", badge="3D NPR", aspects=("16:9", "4:3"))
    assert cov["ok"] is True and cov["count"] == 4
    for p_str in cov["covers"]:
        assert Path(p_str).is_file()
    assert Image.open(tmp_path / "covers" / "cover_16x9_poster_1920x1080.png").size == (1920, 1080)
    assert Image.open(tmp_path / "covers" / "cover_4x3_poster_1440x1080.png").size == (1440, 1080)


def test_zero_hardcoded_local_paths_across_new_modules() -> None:
    from tests.e2e.assertions import assert_no_hardcoded_local_paths

    for sub in ("o3d/npr", "o3d/audio", "o3d/comp", "bridges"):
        assert_no_hardcoded_local_paths(REPO / sub)


def test_all_16_compact_mcp_tools_execute_cleanly(tmp_path: Path) -> None:
    """Actually invoke every compact MCP tool via MCPServer.call_tool to catch lazy import / signature bugs."""
    import anyio
    import pytest

    pytest.importorskip("mcp")
    from o3d.mcp_server import create_server

    srv = create_server(compact=True)

    async def _run_all() -> None:
        # 1. o3d_doctor
        r1 = await srv.call_tool("o3d_doctor", {"simulate_cpu": True, "smoke": False})
        assert "blender" in str(r1)
        # 2. o3d_run_queue_status
        r2 = await srv.call_tool("o3d_run_queue_status", {})
        assert "lanes" in str(r2)
        # 3. o3d_blender_live_ping
        r3 = await srv.call_tool("o3d_blender_live_ping", {"port": 59999, "timeout_s": 0.2})
        assert "live_bridge_unavailable" in str(r3)
        # 4. o3d_route (all 4 actions)
        for act in ("route", "enrich", "plan", "npr_char_route"):
            rr = await srv.call_tool("o3d_route", {"prompt": "二次元角色黄昏撩发与面部SDF阴影", "action": act})
            assert "ok" in str(rr)
        # 5. o3d_engines (status + recipe list)
        re_st = await srv.call_tool("o3d_engines", {"action": "status"})
        assert "ready_count" in str(re_st)
        re_rec = await srv.call_tool("o3d_engines", {"action": "recipe", "params": {"recipe_id": "list"}})
        assert "ae_anime_satsuei_multipass" in str(re_rec)
        # 6. o3d_hub (instant offline local provider search)
        rh = await srv.call_tool("o3d_hub", {"action": "search", "params": {"query": "wood", "provider": "local", "limit": 2}})
        assert "is_error=False" in str(rh)
        # 7. o3d_scene (director compile)
        rs = await srv.call_tool("o3d_scene", {"action": "director", "params": {"prompt": "Minimalist studio watch", "out_dir": str(tmp_path / "dir_out")}})
        assert '"ok": true' in str(rs) and '"domain": "D1"' in str(rs)
        # 8. o3d_audit (temporal + sequence_exposure + verify_vfx)
        fdir = tmp_path / "frames"
        fdir.mkdir()
        for idx in range(4):
            img = np.full((64, 64, 3), 100 + idx, dtype=np.uint8)
            Image.fromarray(img, mode="RGB").save(fdir / f"frame_{idx:04d}.png")
        ra1 = await srv.call_tool("o3d_audit", {"action": "temporal", "params": {"frames_dir": str(fdir)}})
        assert "passed" in str(ra1)
        ra2 = await srv.call_tool("o3d_audit", {"action": "sequence_exposure", "params": {"frames_dir": str(fdir)}})
        assert "passed" in str(ra2)
        ra3 = await srv.call_tool("o3d_audit", {"action": "verify_vfx", "params": {}})
        assert "passed" in str(ra3)
        # 9. o3d_audio (plan + beat_align + bgm dry_run)
        rao1 = await srv.call_tool("o3d_audio", {"action": "plan", "params": {"prompt": "twilight footsteps", "duration_s": 5.0, "out_path": str(tmp_path / "cues.json")}})
        assert (tmp_path / "cues.json").is_file() and "ok" in str(rao1)
        rao2 = await srv.call_tool("o3d_audio", {"action": "beat_align", "params": {"events_s": [0.74, 1.49], "bpm": 80.0}})
        assert "0.75" in str(rao2)
        rao3 = await srv.call_tool("o3d_audio", {"action": "bgm", "params": {"prompt": "twilight piano", "out_wav": str(tmp_path / "bgm.wav"), "dry_run": True}})
        assert "checkpoints_dir" in str(rao3)
        # 10. o3d_npr (char_route + build + face_sdf)
        rn1 = await srv.call_tool("o3d_npr", {"action": "char_route", "params": {"prompt": "anime character hair tuck"}})
        assert "libuipc" in str(rn1)
        rn2 = await srv.call_tool("o3d_npr", {"action": "face_sdf", "params": {"out_png": str(tmp_path / "mcp_sdf.png"), "size": 64, "use_binary": False}})
        assert (tmp_path / "mcp_sdf.png").is_file() and "ok" in str(rn2)
        # 11. o3d_comp (satsuei_grade multipass + covers)
        mask_p = tmp_path / "mask.png"
        mist_p = tmp_path / "mist.png"
        Image.fromarray(np.full((64, 64, 3), [255, 0, 255], dtype=np.uint8), mode="RGB").save(mask_p)
        Image.fromarray(np.full((64, 64), 32000, dtype=np.uint16)).save(mist_p)
        rc1 = await srv.call_tool("o3d_comp", {"action": "satsuei_grade", "params": {"input_path": str(fdir / "frame_0000.png"), "out_path": str(tmp_path / "graded.png"), "mask_rgb_path": str(mask_p), "depth_mist_path": str(mist_p)}})
        assert (tmp_path / "graded.png").is_file() and "multipass" in str(rc1)
        # 12. o3d_foundry (status)
        rf = await srv.call_tool("o3d_foundry", {"action": "status"})
        assert "backends" in str(rf)
        # 13. o3d_motion (gen_bvh + foot_lock)
        rm1 = await srv.call_tool("o3d_motion", {"action": "gen_bvh", "params": {"out_bvh": str(tmp_path / "walk.bvh"), "frames": 24}})
        assert (tmp_path / "walk.bvh").is_file() and "frames" in str(rm1)
        rm2 = await srv.call_tool("o3d_motion", {"action": "foot_lock", "params": {"positions_xyz": [[0.0, 0.0, 0.01], [0.0, 0.0, 0.0], [0.01, 0.0, 0.0]]}})
        assert "corrected_positions" in str(rm2)
        # 14. o3d_cad (generate flange)
        rcad = await srv.call_tool("o3d_cad", {"action": "generate", "params": {"preset": "flange", "out_dir": str(tmp_path / "cad_mcp"), "export_usd": False, "export_urdf": False}})
        assert "ok" in str(rcad)
        # 15. o3d_gs3d (generate_ply + build_showroom — verifies non-swapped out_dir!)
        ply_p = tmp_path / "splats.ply"
        show_dir = tmp_path / "showroom"
        rg1 = await srv.call_tool("o3d_gs3d", {"action": "generate_ply", "params": {"out_ply": str(ply_p), "count": 64}})
        assert ply_p.is_file() and "count" in str(rg1)
        rg2 = await srv.call_tool("o3d_gs3d", {"action": "build_showroom", "params": {"out_dir": str(show_dir), "ply_path": str(ply_p), "title": "Test Showroom"}})
        assert (show_dir / "index.html").is_file() and "index.html" in str(rg2)
        # 16. o3d_workflow (review lifecycle + memory_status)
        wdir = tmp_path / "work_rev"
        rw1 = await srv.call_tool("o3d_workflow", {"action": "review_init", "params": {"work_dir": str(wdir), "mode": "direct_review"}})
        assert "direct_review" in str(rw1)
        rw2 = await srv.call_tool("o3d_workflow", {"action": "review_status", "params": {"work_dir": str(wdir)}})
        assert "full_render_allowed" in str(rw2)
        rw3 = await srv.call_tool("o3d_workflow", {"action": "review_switch", "params": {"work_dir": str(wdir), "mode": "auto"}})
        assert "auto" in str(rw3)
        rw4 = await srv.call_tool("o3d_workflow", {"action": "memory_status"})
        assert "preferences" in str(rw4)

    anyio.run(_run_all)


def test_p0_p1_p2_regression_guards(tmp_path: Path) -> None:
    import sys
    from o3d.run_queue import canonical_lane

    # 1. Unified gpu lane aliases ai3d -> gpu
    assert canonical_lane("ai3d") == "gpu"
    assert canonical_lane("gpu") == "gpu"

    # 2. Planner '-an' substring fix: 'hand-animated' with sound effects keeps spatial_audio stage!
    mock_probe = {
        eid: {**cap.to_dict(), "installed": True, "usable": True, "status": "ready"}
        for eid, cap in ENGINE_CATALOG.items()
    }
    dag = plan_production("hand-animated anime character with wind sound effects", domain="D5", engines_probe=mock_probe, vram_gb=12.0)
    assert any(s["id"] == "spatial_audio" for s in dag["stages"])

    # 3. Direct Review guard hook gates `o3d npr render` and AE `build_and_render`
    sys.path.insert(0, str(REPO / "hooks"))
    import omni3d_guard
    from o3d.review import init_review_state

    wdir = tmp_path / "proj" / "work"
    init_review_state(wdir, mode="direct_review", tier="pro")
    ok_npr, _ = omni3d_guard.evaluate_command(f"o3d npr render --out {wdir.parent / 'out'}")
    ok_ae, _ = omni3d_guard.evaluate_command(f"o3d engines run after_effects --op build_and_render --out {wdir / 'f_[####].tif'}")
    assert ok_npr is False and ok_ae is False

    # 4. Host-safe bridge imports (zero bpy crash) + Face SDF angle math + AE/Satsuei/Hurray code guards
    sys.path.insert(0, str(REPO / "bridges" / "blender"))
    import npr_face_sdf
    import npr_hurray_style
    import audit_bvh_penetration

    ang = npr_face_sdf.compute_face_light_angle_params((0.0, -1.0), (1.0, 0.0))
    assert abs(ang["sdf_threshold"] - 0.5) < 1e-4
    assert hasattr(npr_hurray_style, "configure_hurray_eevee_baseline")
    assert hasattr(audit_bvh_penetration, "audit_bvh_penetration")

    matte_src = (REPO / "bridges" / "blender" / "export_satsuei_mattes.py").read_text(encoding="utf-8")
    assert "use_compositing = False" in matte_src
    bgm_src = (REPO / "o3d" / "audio" / "bgm.py").read_text(encoding="utf-8")
    assert "ACESTEP_CHECKPOINTS_DIR" in bgm_src and "GenerationParams" in bgm_src and "__func__" in bgm_src


def test_round1_audit_p1_p2_unit_regressions(tmp_path: Path, monkeypatch) -> None:
    """Unit regressions for Round-1 carbon-auditor & neon-auditor P1/P2 findings (host-safe, zero bpy required)."""
    import ast
    import sys
    import types
    import wave
    import anyio
    import pytest

    # 1. exec_engine_script("blender", ...): `--python-exit-code 1` BEFORE `--python`, and `ok` checks script_result.ok
    from o3d.engines import runners as runners_mod
    import o3d.config as config_mod
    import o3d.run_queue as rq_mod

    fake_blender = tmp_path / "blender.exe"
    fake_blender.write_text("stub", encoding="utf-8")
    fake_script = tmp_path / "script.py"
    fake_script.write_text("print('hi')\n", encoding="utf-8")
    captured_cmds: list[list[str]] = []

    def _fake_get_config(*_a, **_kw):
        return types.SimpleNamespace(blender_exe=str(fake_blender))

    def _fake_queue_run_crash(cmd, **_kw):
        captured_cmds.append(list(cmd))
        return types.SimpleNamespace(returncode=1, stdout="", stderr="RuntimeError: BOOM")

    monkeypatch.setattr(config_mod, "get_config", _fake_get_config)
    monkeypatch.setattr(rq_mod, "run", _fake_queue_run_crash)
    res_crash = runners_mod.exec_engine_script("blender", fake_script)
    assert res_crash["ok"] is False and res_crash["returncode"] == 1
    cmd0 = captured_cmds[-1]
    assert "--python-exit-code" in cmd0 and "--python" in cmd0
    ec_idx = cmd0.index("--python-exit-code")
    assert cmd0[ec_idx + 1] == "1" and ec_idx < cmd0.index("--python")

    # Even with returncode == 0, receipt {"ok": False} must make exec_engine_script report ok=False
    def _fake_queue_run_receipt_fail(cmd, *, env=None, **_kw):
        captured_cmds.append(list(cmd))
        Path(env["O3D_RECEIPT_JSON"]).write_text(json.dumps({"ok": False, "error": "bad"}), encoding="utf-8")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rq_mod, "run", _fake_queue_run_receipt_fail)
    res_rec_fail = runners_mod.exec_engine_script("blender", fake_script)
    assert res_rec_fail["ok"] is False and res_rec_fail["returncode"] == 0

    # 2. o3d/npr/satsuei.py has EXACTLY ONE `run_bvh_penetration_audit` definition and hoists `passed`
    satsuei_tree = ast.parse((REPO / "o3d" / "npr" / "satsuei.py").read_text(encoding="utf-8"))
    bvh_defs = [n for n in satsuei_tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_bvh_penetration_audit"]
    assert len(bvh_defs) == 1, f"Expected 1 run_bvh_penetration_audit, found {len(bvh_defs)}"

    import o3d.npr.satsuei as satsuei_mod

    monkeypatch.setattr(
        satsuei_mod,
        "exec_engine_script",
        lambda *_a, **_kw: {
            "ok": True,
            "engine": "blender",
            "returncode": 0,
            "script_result": {
                "ok": True,
                "passed": False,
                "auto_discovered": True,
                "pairs_checked": 1,
                "max_overlap_tris": 94,
                "results": [{"pair": ["Face", "Hero_SodaCan"], "max_overlap_tris": 94, "passed": False}],
            },
        },
    )
    hoisted = satsuei_mod.run_bvh_penetration_audit(tmp_path / "dummy.blend")
    assert hoisted["ok"] is True
    assert hoisted["passed"] is False
    assert hoisted["pairs_checked"] == 1
    assert hoisted["max_overlap_tris"] == 94
    assert hoisted["auto_discovered"] is True

    # 3. MCP aliases: o3d_audit(bvh_penetration) accepts `scene_path`, o3d_audio(beat_align) accepts `events` & `bpm`
    pytest.importorskip("mcp")
    from o3d.mcp_server import create_server

    srv = create_server(compact=True)

    # Create a tiny synthetic 120 BPM WAV for beat_align analyze_wav + bpm alias test
    wav_p = tmp_path / "click120.wav"
    sr = 16000
    t = np.arange(sr * 2, dtype=np.float32) / sr
    sig = np.zeros_like(t)
    for beat_s in (0.0, 0.5, 1.0, 1.5):
        i0 = int(beat_s * sr)
        sig[i0 : i0 + 800] = 0.7 * np.sin(2.0 * np.pi * 440.0 * np.arange(800) / sr)
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    async def _check_mcp_aliases() -> None:
        r_bvh = await srv.call_tool("o3d_audit", {"action": "bvh_penetration", "params": {"scene_path": str(tmp_path / "s.blend")}})
        assert '"passed": false' in str(r_bvh).lower() and '"pairs_checked": 1' in str(r_bvh)
        r_ev = await srv.call_tool("o3d_audio", {"action": "beat_align", "params": {"events": [0.74, 1.49], "bpm": 80.0}})
        assert "0.75" in str(r_ev) and "1.5" in str(r_ev)
        r_wav = await srv.call_tool("o3d_audio", {"action": "beat_align", "params": {"analyze_wav": str(wav_p), "bpm": 120.0}})
        assert '"ok": true' in str(r_wav).lower() and "120.0" in str(r_wav)

    anyio.run(_check_mcp_aliases)

    # 4. Bridge host-safe helpers: BVH role/AABB, Hurray vowel shape-key matching, Face SDF slot targeting
    bridges_dir = str(REPO / "bridges" / "blender")
    if bridges_dir not in sys.path:
        sys.path.insert(0, bridges_dir)
    import audit_bvh_penetration
    import npr_face_sdf
    import npr_hurray_style

    assert audit_bvh_penetration.classify_bvh_role("Face") == "character"
    assert audit_bvh_penetration.classify_bvh_role("Outfit_Body", has_armature_modifier=True) == "character"
    assert audit_bvh_penetration.classify_bvh_role("Hero_SodaCan", has_armature_modifier=False) == "prop"
    assert audit_bvh_penetration.classify_bvh_role("Head_Normal_Proxy") == "ignore"
    assert audit_bvh_penetration.aabb_overlaps((0, 0, 0), (1, 1, 1), (0.5, 0.5, 0.5), (1.5, 1.5, 1.5)) is True
    assert audit_bvh_penetration.aabb_overlaps((0, 0, 0), (1, 1, 1), (5, 5, 5), (6, 6, 6)) is False

    assert npr_hurray_style.is_face_shape_key_name("Fcl_EYE_Close") is True
    assert npr_hurray_style.is_face_shape_key_name("A") is True
    assert npr_hurray_style.is_face_shape_key_name("o") is True
    for bad_sk in ("Basis", "UIPC_Frame_0001", "Arm_Hide", "Open_Collar", "Inner_Shirt", "Elbow_Fix", "Under_Skirt"):
        assert npr_hurray_style.is_face_shape_key_name(bad_sk) is False, f"{bad_sk} must not match face shape key"

    assert npr_face_sdf.select_face_sdf_slot_indices(
        ["F00_EyeIris_00_EYE", "F00_FaceBrow_00_FACE", "F00_FaceMouth_00_FACE", "F00_Face_00_SKIN"]
    ) == [3]
    assert npr_face_sdf.select_face_sdf_slot_indices(["Eye_Mat", "Face_Mat"]) == [1]
    assert npr_face_sdf.select_face_sdf_slot_indices(["Default_Mat"]) == [0]

    # 5. npr_secondary_phys head-bone midpoint + normalized 3x3 rotation (no mw_h.translation!)
    phys_src = (REPO / "bridges" / "blender" / "npr_secondary_phys.py").read_text(encoding="utf-8")
    assert "mw_h.to_3x3().normalized()" in phys_src
    assert "0.5 * (pb_head.head + pb_head.tail)" in phys_src
    assert "mw_h.translation" not in phys_src

    # 6. o3d/audio/bgm.py deterministic GenerationConfig seed + compilable worker code
    from o3d.audio import bgm as bgm_mod

    compile(bgm_mod._ACESTEP_WORKER_CODE, "<acestep_worker>", "exec")
    assert "use_random_seed=(seed < 0)" in bgm_mod._ACESTEP_WORKER_CODE
    assert "seeds=[seed] if seed >= 0 else None" in bgm_mod._ACESTEP_WORKER_CODE

    # 7. scripts/install-windows.ps1 header clean of pruned software + zero hardcoded drive paths
    ps1_txt = (REPO / "scripts" / "install-windows.ps1").read_text(encoding="utf-8")
    for pruned in ("FreeCAD", "Material Maker", "Instant Meshes", "Natron"):
        assert pruned not in ps1_txt, f"Pruned {pruned} found in scripts/install-windows.ps1"

    from tests.e2e.assertions import assert_no_hardcoded_local_paths

    for target_dir in (REPO / "o3d", REPO / "bridges", REPO / "scripts"):
        assert_no_hardcoded_local_paths(target_dir)


def test_round1_audit_live_blender_regressions(tmp_path: Path, monkeypatch) -> None:
    """Live Blender verification of crash exit-code, BVH auto-discovery, Hurray Arm_Hide, Face SDF & Head inertia."""
    import pytest
    from o3d.config import get_config
    from o3d.engines.runners import exec_engine_script
    from o3d.npr.satsuei import run_bvh_penetration_audit, run_hurray_style_on_blend

    cfg = get_config(probe_blender=True)
    if not cfg.blender_exe or not Path(cfg.blender_exe).is_file():
        pytest.skip("Blender executable not installed on this host")
    # Isolate test queue locks in tmp_path so lightweight headless non-render tests never block on unrelated workstation renders
    monkeypatch.setenv("O3D_QUEUE_DIR", str(tmp_path / "run_queue"))

    # 1. Live Blender crash exit-code failure (`--python-exit-code 1`)
    crash_py = tmp_path / "crash_probe.py"
    crash_py.write_text("raise RuntimeError('BOOM_LIVE_BLENDER_CRASH')\n", encoding="utf-8")
    crash_res = exec_engine_script("blender", crash_py)
    assert crash_res["ok"] is False and crash_res["returncode"] != 0
    assert "BOOM_LIVE_BLENDER_CRASH" in crash_res["stderr_tail"]

    # 2. Build live fixture .blend scenes inside Blender for BVH, Hurray, Face SDF, and Secondary Physics
    bvh_hit_blend = tmp_path / "bvh_hit.blend"
    bvh_empty_blend = tmp_path / "bvh_empty.blend"
    hurray_in_blend = tmp_path / "hurray_in.blend"
    hurray_out_blend = tmp_path / "hurray_out.blend"
    sdf_in_blend = tmp_path / "sdf_in.blend"
    sdf_out_blend = tmp_path / "sdf_out.blend"
    phys_blend = tmp_path / "phys_nod.blend"
    phys_npz = tmp_path / "phys_stage_a.npz"

    build_fixtures_py = tmp_path / "build_fixtures.py"
    build_fixtures_py.write_text(
        """
import json, math, os
from pathlib import Path
import bpy

params = json.loads(os.environ["O3D_PARAMS_JSON"])

# Scene A: colliding Face vs Hero_SodaCan + far Prop_Far
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, 5
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.12, location=(0.0, 0.0, 1.45))
face = bpy.context.active_object
face.name = "Face"
bpy.ops.mesh.primitive_cylinder_add(radius=0.05, depth=0.14, location=(0.08, 0.0, 1.45))
can = bpy.context.active_object
can.name = "Hero_SodaCan"
bpy.ops.mesh.primitive_cube_add(size=0.3, location=(8.0, 0.0, 0.0))
far_p = bpy.context.active_object
far_p.name = "Prop_Far"
bpy.ops.wm.save_as_mainfile(filepath=params["bvh_hit_blend"])

# Scene B: props only (0 characters -> must warn & fail, never silent false-PASS)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 3
bpy.ops.mesh.primitive_cube_add(size=0.3, location=(0.0, 0.0, 0.0))
bpy.context.active_object.name = "Prop_Only"
bpy.ops.wm.save_as_mainfile(filepath=params["bvh_empty_blend"])

# Scene C: Hurray Face + Outfit_Body with Arm_Hide shape key
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, 4
bpy.ops.object.armature_add(location=(0.0, 0.0, 0.0))
arm = bpy.context.active_object
arm.name = "Armature"
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones[0]
eb.name = "J_Bip_C_Head"
eb.head = (0.0, 0.0, 1.45)
eb.tail = (0.0, 0.0, 1.60)
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.mesh.primitive_uv_sphere_add(radius=0.11, location=(0.0, 0.0, 1.52))
fobj = bpy.context.active_object
fobj.name = "Face"
fobj.modifiers.new("Arm", type="ARMATURE").object = arm
m_eye = bpy.data.materials.new("F00_Eye_00_EYE")
m_fskin = bpy.data.materials.new("F00_Face_00_SKIN")
fobj.data.materials.append(m_eye)
fobj.data.materials.append(m_fskin)
for idx_p, poly in enumerate(fobj.data.polygons):
    poly.material_index = 0 if idx_p < 4 else 1
fobj.shape_key_add(name="Basis")
fobj.shape_key_add(name="Fcl_EYE_Close")

bpy.ops.mesh.primitive_cube_add(size=0.4, location=(0.0, 0.0, 1.0))
oobj = bpy.context.active_object
oobj.name = "Outfit_Body"
oobj.modifiers.new("Arm", type="ARMATURE").object = arm
oobj.data.materials.append(bpy.data.materials.new("Body_00_SKIN"))
oobj.shape_key_add(name="Basis")
oobj.shape_key_add(name="Arm_Hide")
bpy.ops.wm.save_as_mainfile(filepath=params["hurray_in_blend"])

# Scene D: Face SDF multi-slot mesh under AgX
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.view_settings.view_transform = "AgX"
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.11, location=(0.0, 0.0, 1.5))
fsdf = bpy.context.active_object
fsdf.name = "Face"
fsdf.data.materials.append(bpy.data.materials.new("F00_EyeIris_00_EYE"))
fsdf.data.materials.append(bpy.data.materials.new("F00_FaceBrow_00_FACE"))
fsdf.data.materials.append(bpy.data.materials.new("F00_Face_00_SKIN"))
bpy.ops.wm.save_as_mainfile(filepath=params["sdf_in_blend"])

# Scene E: Stationary scaled armature with nodding J_Bip_C_Head + hair tube for Stage A inertia check
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, 8
sc.render.fps = 24
bpy.ops.object.armature_add(location=(0.0, 0.0, 0.0))
arm2 = bpy.context.active_object
arm2.name = "Armature"
arm2.scale = (1.5, 1.5, 1.5)
bpy.ops.object.mode_set(mode="EDIT")
eb2 = arm2.data.edit_bones[0]
eb2.name = "J_Bip_C_Head"
eb2.head = (0.0, 0.0, 1.45)
eb2.tail = (0.0, 0.0, 1.60)
bpy.ops.object.mode_set(mode="OBJECT")
pb2 = arm2.pose.bones["J_Bip_C_Head"]
pb2.rotation_mode = "XYZ"
for fr in range(1, 9):
    ang = math.radians(30.0 * (fr - 1) / 7.0)
    pb2.rotation_euler = (ang, 0.0, 0.0)
    pb2.keyframe_insert(data_path="rotation_euler", frame=fr)

bpy.ops.mesh.primitive_uv_sphere_add(radius=0.10, location=(0.0, 0.0, 2.28))
hd = bpy.context.active_object
hd.name = "Head_Collider"
bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.015, depth=0.25, location=(0.12, 0.0, 2.15))
hair = bpy.context.active_object
hair.name = "Hair_Strand"
bpy.ops.wm.save_as_mainfile(filepath=params["phys_blend"])
Path(os.environ["O3D_RECEIPT_JSON"]).write_text(json.dumps({"ok": True}), encoding="utf-8")
""",
        encoding="utf-8",
    )
    fix_res = exec_engine_script(
        "blender",
        build_fixtures_py,
        params={
            "bvh_hit_blend": str(bvh_hit_blend),
            "bvh_empty_blend": str(bvh_empty_blend),
            "hurray_in_blend": str(hurray_in_blend),
            "sdf_in_blend": str(sdf_in_blend),
            "phys_blend": str(phys_blend),
        },
    )
    assert fix_res["ok"] is True

    # 3. Live BVH penetration auto-discovery (hit + empty-scene warning)
    bvh_hit = run_bvh_penetration_audit(bvh_hit_blend, frame_step=2)
    assert bvh_hit["ok"] is True
    assert bvh_hit["auto_discovered"] is True
    assert bvh_hit["passed"] is False
    assert bvh_hit["pairs_checked"] == 1
    assert bvh_hit["max_overlap_tris"] > 0
    assert bvh_hit["results"][0]["pair"] == ["Face", "Hero_SodaCan"]

    bvh_empty = run_bvh_penetration_audit(bvh_empty_blend, frame_step=2)
    assert bvh_empty["ok"] is True
    assert bvh_empty["auto_discovered"] is True
    assert bvh_empty["passed"] is False
    assert "warning" in bvh_empty and bvh_empty["warning"]

    # 4. Live Hurray style: Arm_Hide on Outfit_Body must NOT steal Hurray_FaceProxyNormals from Face
    hurray_res = run_hurray_style_on_blend(hurray_in_blend, hurray_out_blend, quantize_2s=False, setup_compositor=False)
    assert hurray_res["ok"] is True and hurray_out_blend.is_file()

    # 5. Live Face SDF CLI: locks EEVEE + Standard & targets F00_Face_00_SKIN (slot 2), preserving Eye/Brow slots
    sdf_png = tmp_path / "face_sdf_live.png"
    generate_anime_face_sdf(sdf_png, size=64, use_binary=False)
    sdf_res = exec_engine_script(
        "blender",
        REPO / "bridges" / "blender" / "npr_face_sdf.py",
        blend_path=sdf_in_blend,
        params={"sdf_png": str(sdf_png), "out_blend": str(sdf_out_blend)},
    )
    assert sdf_res["ok"] is True and sdf_out_blend.is_file()
    sr = sdf_res["script_result"]
    assert sr["view_transform"] == "Standard"
    assert sr["assigned_slots"] == [2]

    # 6. Inspect Hurray output, Face SDF output, and run Stage A head inertia extraction live in Blender
    verify_py = tmp_path / "verify_outputs.py"
    verify_py.write_text(
        f"""
import json, os, sys
from pathlib import Path
import numpy as np
import bpy

params = json.loads(os.environ["O3D_PARAMS_JSON"])
sys.path.insert(0, r"{REPO / 'bridges' / 'blender'}")
import npr_secondary_phys

# Verify Hurray Face proxy attachment
bpy.ops.wm.open_mainfile(filepath=params["hurray_out_blend"])
face_mods = [m.name for m in bpy.data.objects["Face"].modifiers]
outfit_mods = [m.name for m in bpy.data.objects["Outfit_Body"].modifiers]

# Verify Face SDF Standard color management & slot preservation
bpy.ops.wm.open_mainfile(filepath=params["sdf_out_blend"])
sc_sdf = bpy.context.scene
sdf_slots = [m.name if m else None for m in bpy.data.objects["Face"].data.materials]
sdf_vt = sc_sdf.view_settings.view_transform
sdf_look = sc_sdf.view_settings.look
sdf_exp = float(sc_sdf.view_settings.exposure)
sdf_gam = float(sc_sdf.view_settings.gamma)
sdf_eng = sc_sdf.render.engine

# Verify Stage A head-bone midpoint inertia & normalized 3x3 rotation on scaled armature
bpy.ops.wm.open_mainfile(filepath=params["phys_blend"])
sc_p = bpy.context.scene
npr_secondary_phys.extract_hair_islands_and_colliders_to_npz(
    sc_p,
    [bpy.data.objects["Hair_Strand"]],
    [bpy.data.objects["Head_Collider"]],
    Path(params["phys_npz"]),
    arm=bpy.data.objects["Armature"],
)
d = np.load(params["phys_npz"])
grav_norms = np.linalg.norm(d["head_grav_n"], axis=1)
max_abs_acc = float(np.max(np.abs(d["head_acc_h"])))

Path(os.environ["O3D_RECEIPT_JSON"]).write_text(
    json.dumps({{
        "ok": True,
        "face_mods": face_mods,
        "outfit_mods": outfit_mods,
        "sdf_slots": sdf_slots,
        "sdf_vt": sdf_vt,
        "sdf_look": sdf_look,
        "sdf_exp": sdf_exp,
        "sdf_gam": sdf_gam,
        "sdf_eng": sdf_eng,
        "grav_min_norm": float(grav_norms.min()),
        "grav_max_norm": float(grav_norms.max()),
        "max_abs_acc": max_abs_acc,
    }}),
    encoding="utf-8",
)
""",
        encoding="utf-8",
    )
    ver_res = exec_engine_script(
        "blender",
        verify_py,
        params={
            "hurray_out_blend": str(hurray_out_blend),
            "sdf_out_blend": str(sdf_out_blend),
            "phys_blend": str(phys_blend),
            "phys_npz": str(phys_npz),
        },
    )
    assert ver_res["ok"] is True, ver_res.get("stderr_tail", "")
    vr = ver_res["script_result"]
    assert "Hurray_FaceProxyNormals" in vr["face_mods"]
    assert "Hurray_FaceProxyNormals" not in vr["outfit_mods"]
    assert vr["sdf_eng"] in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT")
    assert vr["sdf_vt"] == "Standard" and vr["sdf_look"] == "None"
    assert abs(vr["sdf_exp"]) < 1e-6 and abs(vr["sdf_gam"] - 1.0) < 1e-6
    assert vr["sdf_slots"] == ["F00_EyeIris_00_EYE", "F00_FaceBrow_00_FACE", "O3D_Anime_FaceSDF"]
    assert abs(vr["grav_min_norm"] - 1.0) < 1e-4 and abs(vr["grav_max_norm"] - 1.0) < 1e-4
    # On 1.5x scaled armature nodding 30 deg across 8 frames, midpoint arc is ~0.1125m -> ~0.36 m/s^2 (NOT >6 m/s^2 lever arm!)
    assert vr["max_abs_acc"] < 1.0, f"Phantom lever-arm head acceleration detected: {vr['max_abs_acc']}"


