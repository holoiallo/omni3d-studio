"""Unit tests for Empirical NPR Character Routing, On-Demand Audio Policy & Pure-NumPy Physics/Expression Curves."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import numpy as np

from o3d.engines.router import route_task
from o3d.npr.character_router import route_npr_character_shot


def test_npr_char_router_archetypes_and_on_demand_audio() -> None:
    # 1. High-dynamic spin kick -> hy_motion + Tier 1 & Tier 3 + silent (-an) by default
    p_spin = route_npr_character_shot("二次元角色腾空360度旋风踢，长发披风飘动")
    assert p_spin["body_motion_route"]["engine"] == "hy_motion"
    assert p_spin["audio_on_demand"]["enabled"] is False
    assert p_spin["audio_on_demand"]["ffmpeg_flag"] == "-an"
    assert "tier1_physcontact_ik" in p_spin["physics_route"]["tiers_enabled"]
    assert "tier3_192hz_verlet_springbone_and_proxy_cloth" in p_spin["physics_route"]["tiers_enabled"]

    # 2. Fine hand gesture & stepped crate collision -> 2026 SOTA flowhmr_sam3d_wilor_v3 + fallback + Tier 1 & Tier 2
    p_act = route_npr_character_shot("角色登上高低石阶挥手比耶并踢飞木箱")
    assert p_act["body_motion_route"]["engine"] == "flowhmr_sam3d_wilor_v3"
    assert p_act["body_motion_route"]["fallback_engine"] == "gvhmr_smplestx_wilor_v2"
    assert "flowhmr_wilor_to_omni3d.py" in p_act["body_motion_route"]["converter_bridge"]
    assert "tier2_terrain_ik_and_mujoco_240hz" in p_act["physics_route"]["tiers_enabled"]

    # 3. 85mm Bust Close-Up with hair-tuck contact & explicit audio -> bust_head_neck_3dof + Tier 3B libuipc CUDA + audio enabled
    p_close = route_npr_character_shot("85mm近景半身特写角色风吹头发撩发至耳后微笑独白，配环境音效")
    assert p_close["body_motion_route"]["engine"] == "bust_head_neck_3dof"
    assert p_close["audio_on_demand"]["enabled"] is True
    assert "tier3b_192hz_libuipc_cuda_hair_collision" in p_close["physics_route"]["tiers_enabled"]
    assert any("uipc_hair_solver.py" in b for b in p_close["physics_route"]["bridges"])

    # 4. Main o3d router attaches `npr_character_routing` on D3/D5 character tasks
    r_main = route_task("Anime VRM character jump and wave in Popreq cel-shading")
    assert "npr_character_routing" in r_main
    assert r_main["audio_policy"]["required_for_video_deliverables"] is False


def test_phys_contact_ik_detrends_post_jump_hover_and_adds_squat() -> None:
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "bridges" / "blender"))
    from npr_expression_bus import stylize_mocap_curves_popreq
    from phys_contact_ik import detect_bilateral_flights_and_detrend_floor

    # Simulate 96 frames where f=0..24 sits at z=0.0, f=25..44 jumps +0.35m, and f=45..95 has +0.11m post-jump hover!
    n = 96
    z_l = np.zeros(n)
    z_r = np.zeros(n)
    for i in range(25, 45):
        u = (i - 24) / 21.0
        z_l[i] = z_r[i] = 0.35 * 4.0 * u * (1.0 - u) + 0.08
    z_l[45:] = 0.11
    z_r[45:] = 0.11
    pel_z = 0.85 + np.minimum(z_l, z_r)

    res = detect_bilateral_flights_and_detrend_floor(z_l, z_r, pel_z, fps=24.0)
    assert len(res["flights"]) == 1
    # Post-jump grounded frames after landing squat settles (`f >= 60`) must detrend the +0.11m hover down to 0.0m!
    corrected_post = z_l[65:] + res["total_pelvis_dz"][65:]
    assert float(np.max(np.abs(corrected_post))) < 1e-4
    # Landing squat must produce a genuine negative downward pelvis cushion right after touchdown!
    assert float(np.min(res["squat_delta_z"][44:54])) < -0.035

    # Verify Popreq 2s stepped hold & snap blink reshape
    raw = [{"blink_l": 0.65 if i == 10 else 0.0, "blink_r": 0.65 if i == 10 else 0.0, "aa": 0.5, "oh": 0.2} for i in range(20)]
    st = stylize_mocap_curves_popreq(raw, hold_step=2)
    assert st[10]["blink_l"] == 1.0 and st[11]["blink_l"] == 1.0
    assert st[4]["aa"] == st[5]["aa"]


def test_zero_hardcoded_drive_paths_in_new_modules() -> None:
    from tests.e2e.assertions import assert_no_hardcoded_local_paths

    repo = Path(__file__).resolve().parents[1]
    assert_no_hardcoded_local_paths(repo / "bridges")
    assert_no_hardcoded_local_paths(repo / "o3d" / "npr")


def test_uipc_hair_smoothing_and_non_stacking_wind_envelope() -> None:
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "bridges" / "physics"))
    sys.path.insert(0, str(repo / "bridges" / "blender"))
    from npr_secondary_phys import bishop_frames_continuous, compute_non_stacking_wind_envelope
    from uipc_hair_solver import compute_rod_jitter_stats, gaussian_smooth_traj

    # Verify Gaussian zero-phase temporal smoothing collapses high-frequency rod jitter while pinning f=0!
    rng = np.random.default_rng(42)
    base = np.zeros((30, 4, 8, 3), dtype=np.float64)
    base[:, :, :, 2] = np.linspace(1.60, 1.46, 8)[None, None, :]
    noisy = base.copy()
    noisy[1:] += rng.normal(0.0, 0.008, size=noisy[1:].shape)
    raw_st = compute_rod_jitter_stats(noisy)
    sm = gaussian_smooth_traj(noisy, sigma_f=1.7)
    sm_st = compute_rod_jitter_stats(sm)
    assert np.allclose(sm[0], base[0])
    assert sm_st["p995_accel_mm"] < raw_st["p995_accel_mm"] * 0.30

    # Verify non-stacking max() wind envelope never double-stacks past 1.15x
    vals = [compute_non_stacking_wind_envelope(float(f)) for f in range(1, 121)]
    assert max(vals) <= 1.15 and max(vals) >= 1.0

    # Verify continuous Bishop frames are orthonormal
    t_f, n_f, b_f = bishop_frames_continuous(base[0, 0])
    assert np.allclose(np.sum(t_f * n_f, axis=-1), 0.0, atol=1e-6)
    assert np.allclose(np.linalg.norm(b_f, axis=-1), 1.0, atol=1e-6)


def test_cli_npr_char_route_json() -> None:
    repo = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "o3d", "npr", "char-route", "二次元少女腾空星跳比耶欢呼", "--json"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert '"engine": "flowhmr_sam3d_wilor_v3"' in proc.stdout
    assert '"tier1_physcontact_ik"' in proc.stdout


def test_word_boundary_cues_adaptive_uipc_and_satsuei_matte_classification() -> None:
    from o3d.engines.registry import ENGINE_CATALOG

    # Newly registered 2026 SOTA engines exist and gvhmr_smplx no longer advertises blocked SMPLer-X-B32
    for eid in ("flowhmr", "libuipc", "ace_step"):
        assert eid in ENGINE_CATALOG
    assert "SMPLer-X-B32" not in ENGINE_CATALOG["gvhmr_smplx"].name

    # Word-boundary cues: '3-point lighting', 'flip normals', 'island', '2s stepped' must NOT misfire!
    p_clean = route_npr_character_shot("85mm portrait bust with 3-point lighting, flip normals check, island sunset, 2s stepped shading")
    assert p_clean["body_motion_route"]["engine"] == "bust_head_neck_3dof"
    assert p_clean["physics_route"]["tiers_enabled"] == []

    # Hair tuck without cape/skirt/jump activates Tier 3B libuipc without redundant Tier 3A Verlet
    p_hair = route_npr_character_shot("anime character stands calmly and tucks hair behind ear")
    assert "tier3b_192hz_libuipc_cuda_hair_collision" in p_hair["physics_route"]["tiers_enabled"]
    assert "tier3_192hz_verlet_springbone_and_proxy_cloth" not in p_hair["physics_route"]["tiers_enabled"]

    # Adaptive uipc head center & z_pin scale across 1.25m chibi vs 1.85m tall characters
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "bridges" / "physics"))
    sys.path.insert(0, str(repo / "bridges" / "blender"))
    from export_satsuei_mattes import classify_mesh_channel
    from uipc_hair_solver import derive_adaptive_head_and_pin_params

    chibi_head = np.array([[-0.08, -0.08, 1.05], [0.08, 0.08, 1.25]], dtype=np.float64)
    chibi_rods = np.zeros((4, 6, 3), dtype=np.float64)
    chibi_rods[:, :, 0] = 0.06
    chibi_rods[:, :, 2] = np.linspace(1.24, 1.04, 6)[None, :]
    gp_chibi = derive_adaptive_head_and_pin_params(chibi_head, chibi_rods, mode="tuck")
    assert 1.10 <= float(gp_chibi["head_ctr"][2]) <= 1.20
    assert 1.18 <= float(gp_chibi["z_pin"]) <= 1.24

    # Generic Satsuei matte classification respects custom property, armature, and emission
    assert classify_mesh_channel("ArbitraryMesh", custom_matte="G") == "G"
    assert classify_mesh_channel("ArbitraryMesh", custom_matte="hide") == "HIDE"
    assert classify_mesh_channel("ArbitraryMesh", has_armature=True) == "R"
    assert classify_mesh_channel("ArbitraryNeonSign", is_emissive=True) == "B"
    assert classify_mesh_channel("ConcreteWall") == "K"
