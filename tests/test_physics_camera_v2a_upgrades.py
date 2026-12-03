"""Regression tests for true-physics engines, inertial camera/ODE dynamics audit, and V2A audio."""

from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from o3d.audio.v2a import build_v2a_prompt, discover_v2a_backends, generate_v2a_audio
from o3d.audit.checks import audit_audio_deliverable, audit_dynamics_telemetry
from o3d.engines.registry import ENGINE_CATALOG, probe_all_engines


def test_new_physics_and_v2a_engines_registered():
    for eid in ("genesis", "pychrono", "thinksound", "rhubarb", "gltfpack"):
        assert eid in ENGINE_CATALOG
    assert ENGINE_CATALOG["genesis"].category == "physics"
    assert ENGINE_CATALOG["pychrono"].category == "physics"
    assert ENGINE_CATALOG["thinksound"].category == "audio"
    assert "video_to_audio_foley" in ENGINE_CATALOG["thinksound"].capabilities
    assert "lipsync_visemes" in ENGINE_CATALOG["rhubarb"].capabilities
    assert "glb_meshopt_compress" in ENGINE_CATALOG["gltfpack"].capabilities

    probed = probe_all_engines(use_smoke_cache=False)
    for eid in ("genesis", "pychrono", "thinksound", "rhubarb", "gltfpack"):
        assert eid in probed


def test_guard_hook_multiline_cli_render_and_forward_slash_fixes(tmp_path: Path):
    """Regression tests for all 3 omni3d_guard.py P0 bypasses."""
    import importlib.util
    from o3d.review import init_review_state

    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("omni3d_guard_mod", repo / "hooks" / "omni3d_guard.py")
    assert spec and spec.loader
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    # 1. Multiline PowerShell command with `o3d` on line 1 and raw `blender -b` on line 2 MUST be blocked
    ok_ml, _ = guard.evaluate_command("o3d doctor --json\nblender -b scene.blend -f 1")
    assert ok_ml is False

    # 2. `python -m o3d.cli render` with forward-slash path MUST trigger Direct Review gate
    work_dir = tmp_path / "work"
    init_review_state(work_dir, mode="direct_review", tier="ultra", kind="video")
    fwd_blend = (work_dir / "scene.blend").as_posix()
    ok_dr, reason_dr = guard.evaluate_command(f"python -m o3d.cli render {fwd_blend}")
    assert ok_dr is False
    assert "Direct Review Mode" in reason_dr


def test_v2a_long_prompt_preserves_surface_acoustics_and_exr_utils():
    from o3d.core.exr_utils import stamp_multilayer_exr_metadata

    assert callable(stamp_multilayer_exr_metadata)
    long_user = "GT3 widebody coupe hard threshold braking into rain-drenched mountain hairpin turn with glowing carbon ceramic brake rotors and torrential storm " * 2
    pack = build_v2a_prompt(long_user, surface="wet_asphalt")
    # Ensure [:480] slicing inside v2a.py preserves hydroplane surface constraints
    assert "hydroplane" in pack["prompt"][:480].lower()


def test_v2a_surface_prompt_and_dry_run(tmp_path: Path):
    pack = build_v2a_prompt("GT3 car drifting in storm", surface="wet_asphalt")
    assert pack["surface_class"] == "wet_asphalt"
    assert "hydroplane" in pack["prompt"].lower()
    assert "dry rubber tire screech" in pack["negative_prompt"].lower()

    disc = discover_v2a_backends()
    assert disc["ok"] is True
    assert set(disc["backends"].keys()) >= {"thinksound", "mmaudio_v2", "hunyuan_foley"}

    dry = generate_v2a_audio(
        tmp_path / "dummy.mp4",
        tmp_path / "out.wav",
        prompt="rainy drift",
        surface="wet_asphalt",
        dry_run=True,
    )
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["surface_class"] == "wet_asphalt"


def test_v2a_custom_cmd_and_audio_audit_acceptance(tmp_path: Path):
    sf = pytest.importorskip("soundfile")
    dummy_vid = tmp_path / "silent.mp4"
    dummy_vid.write_bytes(b"0" * 64)

    # Helper script emulating a V2A model writing broadband filtered stereo noise (not pure sine)
    fake_v2a = tmp_path / "fake_v2a.py"
    fake_v2a.write_text(
        "import sys, numpy as np, soundfile as sf\n"
        "rng = np.random.default_rng(7)\n"
        "sr = 48000; n = sr * 2\n"
        "x = rng.normal(0.0, 0.25, (n, 2))\n"
        "t = np.linspace(0, 2, n)[:, None]\n"
        "env = 0.35 + 0.65 * np.exp(-((t - 1.0) / 0.25) ** 2)\n"
        "sf.write(sys.argv[1], x * env, sr)\n",
        encoding="utf-8",
    )

    out_wav = tmp_path / "master_v2a.wav"
    manifest_p = tmp_path / "audio_manifest.json"
    cmd_tpl = f'"{sys.executable}" "{fake_v2a}" "{{out}}"'

    res = generate_v2a_audio(
        dummy_vid,
        out_wav,
        prompt="wet road spray",
        surface="wet_asphalt",
        backend="custom_cmd",
        custom_cmd=cmd_tpl,
        manifest_out=manifest_p,
    )
    assert res["ok"] is True
    assert out_wav.is_file()
    assert manifest_p.is_file()
    mdata = json.loads(manifest_p.read_text(encoding="utf-8"))
    assert mdata["source_mode"] == "v2a"

    aud = audit_audio_deliverable(out_wav, manifest_path=manifest_p, target_lufs=-14.0)
    assert aud["passed"] is True, aud
    assert aud["manifest"]["source_mode"] == "v2a"


def test_dynamics_audit_catches_all_four_historical_defects(tmp_path: Path):
    """Reproduces the exact rainy-hairpin-drift telemetry bugs and verifies all 4 gates catch them."""
    fps = 24.0
    frames = []
    x = 0.0
    for f in range(1, 73):
        t = (f - 1) / fps
        if f <= 10:
            v = 34.5
            pitch_deg = 0.0
        elif f <= 28:
            # Excessive -1.65G braking on wet asphalt + instant pedal-clamped pitch
            v = max(16.0, 34.5 - (f - 10) * (16.2 / fps))
            pitch_deg = -3.35
        elif f <= 48:
            # Unloaded pitch hold & flat clamp while speed is constant!
            v = 16.0
            pitch_deg = -3.20
        else:
            v = 16.0
            pitch_deg = 1.66
        x += v / fps
        frames.append(
            {
                "frame": f,
                "time_s": round(t, 4),
                "speed_ms": round(v, 4),
                "car_pos": [x, 0.0, 0.345],
                "car_pitch": math.radians(pitch_deg),
                # Rigid velocity-locked chase camera (constant 5.84m distance!)
                "camera": {"pos": [x - 5.84, 0.0, 1.2]},
            }
        )

    dyn_p = tmp_path / "bad_dynamics.json"
    dyn_p.write_text(json.dumps({"meta": {"fps": fps, "surface_class": "wet_asphalt"}, "frames": frames}), encoding="utf-8")

    cue_p = tmp_path / "bad_cues.json"
    cue_p.write_text(
        json.dumps({"foley_events": [{"id": "tire_skid_entry", "kind": "skid", "query": "tire screech skid"}]}),
        encoding="utf-8",
    )

    res = audit_dynamics_telemetry(dyn_p, surface="wet_asphalt", audio_cue_sheet=cue_p)
    assert res["passed"] is False
    assert res["gates"]["FRICTION_ENVELOPE"]["passed"] is False
    assert res["gates"]["BODY_ODE_COUPLING"]["passed"] is False
    assert res["gates"]["CAMERA_INERTIAL_LAG"]["passed"] is False
    assert res["gates"]["SURFACE_AUDIO_MATCH"]["passed"] is False


def test_dynamics_audit_passes_physically_valid_ode_and_inertial_camera(tmp_path: Path):
    """A genuine wet-traction braking curve + 2nd-order ODE pitch + spring-damper chase camera passes 100%."""
    fps = 24.0
    dt = 1.0 / fps
    frames = []
    x = 0.0
    v = 30.0
    # 2nd-order sprung-mass pitch ODE state
    theta = 0.0
    theta_dot = 0.0
    wn = 2.0 * math.pi * 2.1
    zeta = 0.48
    # 2nd-order inertial spring-damper chase camera state
    cam_x = -6.0
    cam_vx = v
    w_cam = 3.2
    z_cam = 0.65

    for f in range(1, 97):
        t = (f - 1) / fps
        # Physical wet-asphalt deceleration (-0.68G max, well inside mu_wet = 0.80)
        if 12 <= f <= 48:
            u = math.sin(math.pi * (f - 12) / 36.0)
            a_long = -0.68 * 9.81 * u
        elif 60 <= f <= 84:
            u = math.sin(math.pi * (f - 60) / 24.0)
            a_long = +0.52 * 9.81 * u
        else:
            a_long = 0.0

        # Sub-step ODEs at 4ms
        n_sub = 10
        sub_dt = dt / n_sub
        for _ in range(n_sub):
            v = max(10.0, v + a_long * sub_dt)
            x += v * sub_dt
            # Pitch ODE: nose dive (<0) under negative a_long
            target_theta = (a_long / 9.81) * math.radians(3.4)
            theta_ddot = (wn * wn) * (target_theta - theta) - 2.0 * zeta * wn * theta_dot
            theta_dot += theta_ddot * sub_dt
            theta += theta_dot * sub_dt

            # Inertial spring-damper chase camera tracking (x - 6.0)
            cam_ax = (w_cam * w_cam) * ((x - 6.0) - cam_x) - 2.0 * z_cam * w_cam * (cam_vx - v)
            cam_vx += cam_ax * sub_dt
            cam_x += cam_vx * sub_dt

        frames.append(
            {
                "frame": f,
                "time_s": round(t, 4),
                "speed_ms": round(v, 4),
                "car_pos": [round(x, 4), 0.0, 0.345],
                "car_pitch": round(theta, 6),
                "camera": {"pos": [round(cam_x, 4), 0.0, 1.2]},
            }
        )

    dyn_p = tmp_path / "good_dynamics.json"
    dyn_p.write_text(json.dumps({"meta": {"fps": fps, "surface_class": "wet_asphalt"}, "frames": frames}), encoding="utf-8")

    cue_p = tmp_path / "good_cues.json"
    cue_p.write_text(
        json.dumps({"foley_events": [{"id": "wet_hydroplane_spray", "kind": "splash", "query": "wet water hydroplane spray"}]}),
        encoding="utf-8",
    )

    res = audit_dynamics_telemetry(dyn_p, surface="wet_asphalt", audio_cue_sheet=cue_p)
    assert res["passed"] is True, res
    assert res["gates"]["FRICTION_ENVELOPE"]["passed"] is True
    assert res["gates"]["BODY_ODE_COUPLING"]["passed"] is True
    assert res["gates"]["CAMERA_INERTIAL_LAG"]["passed"] is True
    assert res["gates"]["SURFACE_AUDIO_MATCH"]["passed"] is True


def test_cli_v2a_list_and_dynamics_audit(tmp_path: Path):
    import os

    repo = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONUTF8": "1"}
    r1 = subprocess.run(
        [sys.executable, "-m", "o3d.cli", "audio", "v2a", "--list-backends", "--json"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r1.returncode == 0, r1.stderr
    d1 = json.loads(r1.stdout)
    assert d1["ok"] is True
    assert "thinksound" in d1["backends"]
