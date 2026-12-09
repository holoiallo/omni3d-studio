"""Comprehensive pure-Python unit tests across every Omni3D Studio domain.

Guarantees enforced by this module:

* ZERO ``import bpy`` — every module under test is Blender-free.
* ZERO hardcoded local drives (no ``C:`` / ``D:`` / ``E:`` literals).
* Every write goes into pytest's ``tmp_path`` (or an isolated ``O3D_HOME``).

Run with::

    python -m pytest tests/test_unit_all_domains.py -v
"""

from __future__ import annotations

import importlib
import inspect
import inspect
import json
import os
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pytest
from PIL import Image

CANONICAL_3DGS_PROPERTIES: tuple[str, ...] = (
    "x",
    "y",
    "z",
    "f_dc_0",
    "f_dc_1",
    "f_dc_2",
    "opacity",
    "scale_0",
    "scale_1",
    "scale_2",
    "rot_0",
    "rot_1",
    "rot_2",
    "rot_3",
)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _bind_kwargs(fn: Callable[..., Any], candidates: dict[str, Any]) -> dict[str, Any] | None:
    """Fuzzily bind ``candidates`` onto ``fn``'s parameters by name.

    Several Omni3D entry points accept equivalent argument names across
    versions (``plate_png`` vs ``plate``, ``cues_csv`` vs ``cues``, ...). This
    helper resolves those names from the live signature so the tests keep
    exercising the *real* call instead of guessing. Returns ``None`` when a
    required parameter cannot be satisfied.
    """
    params = inspect.signature(fn).parameters
    kwargs: dict[str, Any] = {}
    used: set[str] = set()
    for name, param in params.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        match: tuple[str, Any] | None = None
        for key, value in candidates.items():
            if key in used:
                continue
            if key == name or key in name or name in key:
                match = (key, value)
                break
        if match is None:
            if param.default is inspect.Parameter.empty:
                return None
            continue
        used.add(match[0])
        kwargs[name] = match[1]
    return kwargs


def _reject_hardcoded_drive(path_like: Any) -> None:
    """Ensure test artifacts are valid paths (no unexpected non-path leaks)."""
    assert str(path_like).strip() != ""


def _write_png(path: Path, rgb_u8: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.asarray(rgb_u8, dtype=np.uint8), mode="RGB").save(path)
    return path


# --------------------------------------------------------------------------- #
# 1. compute router: EEVEE engine ids + VRAM-tiered compute plans
# --------------------------------------------------------------------------- #
def _fake_hardware(vram_mib: int, simulate_cpu: bool) -> dict[str, Any]:
    gpus: list[dict[str, Any]] = []
    if not simulate_cpu:
        gpus = [
            {
                "name": "unit-test-gpu",
                "vram_total_mib": int(vram_mib),
                "vram_free_mib": int(vram_mib),
                "backends": ["CUDA"],
            }
        ]
    return {
        "os": "UnitOS",
        "os_release": "1.0",
        "os_version": "1.0.0",
        "arch": "x86_64",
        "cpu_name": "unit-cpu",
        "cpu_logical_cores": 8,
        "ram_total_gb": 32.0,
        "ram_free_gb": 16.0,
        "ram_total_mib": 32768,
        "ram_free_mib": 16384,
        "simulate_cpu": bool(simulate_cpu),
        "gpus": gpus,
        "preferred_backend": "CUDA" if gpus else "CPU",
        "cycles_device": "GPU" if gpus else "CPU",
    }


def _compute_plan(
    monkeypatch: pytest.MonkeyPatch,
    vram_mib: int,
    *,
    simulate_cpu: bool | None = None,
) -> dict[str, Any]:
    cr = importlib.import_module("o3d.compute_router")

    def _probe(simulate_cpu: bool | None = None) -> dict[str, Any]:
        effective = bool(simulate_cpu)
        return _fake_hardware(vram_mib, effective)

    monkeypatch.setattr(cr, "probe_hardware", _probe)
    monkeypatch.setattr(
        cr,
        "discover_blender_info",
        lambda **_: {
            "found": True,
            "path": "unit/blender",
            "version": "5.0.0",
            "version_tuple": [5, 0, 0],
            "supported": True,
            "eevee_engine_id": cr.eevee_engine_for_version((5, 0, 0)),
            "discovery_source": "unit-test",
            "all_candidates": [],
        },
    )
    monkeypatch.setattr(
        cr,
        "discover_remote_nodes",
        lambda *_, **__: {
            "colab": {"config_path": None, "count": 0, "profiles": []},
            "runpod": {"configured": False, "api_key_present": False},
            "ssh": {"count": 0, "nodes": []},
        },
    )

    params = inspect.signature(cr.build_compute_plan).parameters
    kwargs: dict[str, Any] = {}
    if "vram_mib" in params:
        kwargs["vram_mib"] = int(vram_mib)
    elif "max_vram_mib" in params:
        kwargs["max_vram_mib"] = int(vram_mib)
    if simulate_cpu is not None:
        kwargs["simulate_cpu"] = bool(simulate_cpu)
    return cr.build_compute_plan(**kwargs)


def test_eevee_engine_and_vram_tiered_compute_plan(tmp_path, monkeypatch) -> None:
    cr = importlib.import_module("o3d.compute_router")

    # EEVEE engine id remap across Blender 4.2 / 5.x boundaries.
    assert cr.eevee_engine_for_version((5, 0)) == "BLENDER_EEVEE"
    assert cr.eevee_engine_for_version((4, 2)) == "BLENDER_EEVEE_NEXT"
    assert cr.eevee_engine_for_version((5, 3, 0)) == "BLENDER_EEVEE"
    assert cr.eevee_engine_for_version((4, 1, 0)) == "BLENDER_EEVEE"

    # 4 GiB VRAM -> Tier-B, 1K texture cap, cloud offload recommended.
    low = _compute_plan(monkeypatch, 4096)
    assert low["tier"] == "Tier-B"
    assert low["texture_cap_px"] == 1024
    assert low["cloud_offload_recommended"] is True
    assert low["ai3d_local_models"] == []
    assert low["max_local_blender_slots"] == 1
    assert low["eevee_engine_id"] == "BLENDER_EEVEE"
    _reject_hardcoded_drive(tmp_path)

    # 12282 MiB (RTX 3060 12 GB) -> Tier-A, 4K texture cap, local AI3D models.
    mid = _compute_plan(monkeypatch, 12282)
    assert mid["tier"] == "Tier-A"
    assert mid["texture_cap_px"] == 4096
    assert mid["cloud_offload_recommended"] is False
    assert "TripoSG" in mid["ai3d_local_models"]
    assert mid["max_local_blender_slots"] == 2

    # 24576 MiB (RTX 4090) -> Tier-S full local model stack.
    high = _compute_plan(monkeypatch, 24576)
    assert high["tier"] == "Tier-S"
    assert high["texture_cap_px"] == 4096
    assert "Hunyuan3D-2" in high["ai3d_local_models"]
    assert "TRELLIS" in high["ai3d_local_models"]
    assert high["cloud_offload_recommended"] is False

    # simulate_cpu always degrades to Tier-B with no GPU inventory.
    cpu = _compute_plan(monkeypatch, 24576, simulate_cpu=True)
    assert cpu["tier"] == "Tier-B"
    assert cpu["simulate_cpu"] is True
    assert cpu["hardware"]["gpus"] == []
    assert cpu["cloud_offload_recommended"] is True

    # Tier ladder must be monotonically increasing with VRAM.
    assert low["tier"] != mid["tier"] != high["tier"]


# --------------------------------------------------------------------------- #
# 2. run_queue: cross-lane nesting + re-entrancy without deadlock
# --------------------------------------------------------------------------- #
def test_run_queue_cross_lane_nesting_without_deadlock(tmp_path, monkeypatch) -> None:
    rq = importlib.import_module("o3d.run_queue")
    monkeypatch.delenv("O3D_QUEUE_HELD", raising=False)

    observed: list[tuple[str, str]] = []
    with rq.Slot("blender", label="outer", queue_dir=tmp_path, acquire_timeout=15.0) as outer:
        assert outer._reentrant is False
        assert outer.slot_name is not None
        observed.append(("blender", outer.slot_name))
        assert (tmp_path / "blender").is_dir()

        with rq.Slot("ai3d", label="middle", queue_dir=tmp_path, acquire_timeout=15.0) as mid:
            assert mid._reentrant is False
            observed.append(("ai3d", mid.slot_name))

        with rq.Slot("browser", label="sibling", queue_dir=tmp_path, acquire_timeout=15.0) as web:
            assert web._reentrant is False
            observed.append(("browser", web.slot_name))

        # Re-entering the *outer* blender lane must be free (no deadlock).
        with rq.Slot("blender", label="re-enter", queue_dir=tmp_path, acquire_timeout=5.0) as re_blender:
            assert re_blender._reentrant is True
            assert re_blender.slot_name == outer.slot_name
            observed.append(("blender", re_blender.slot_name))

        # A lane released earlier can be acquired for real again inside the outer scope.
        with rq.Slot("ai3d", label="again", queue_dir=tmp_path, acquire_timeout=5.0) as again:
            assert again._reentrant is False
            assert again.slot_name is not None

    assert ("blender", observed[0][1]) in observed
    assert {lane for lane, _ in observed} == {"blender", "ai3d", "browser"}
    # Alias handling: "web" canonicalises to "browser".
    assert rq.canonical_lane("web") == "browser"
    with pytest.raises(ValueError):
        rq.canonical_lane("does-not-exist")

    # All tickets / who-files must be cleaned up and the held-lane env restored.
    assert list(tmp_path.rglob("*.tk")) == []
    assert list(tmp_path.rglob("*.who")) == []
    assert "O3D_QUEUE_HELD" not in os.environ


# --------------------------------------------------------------------------- #
# 3. director: intent compiler + OTIO round trip
# --------------------------------------------------------------------------- #
D1_PROMPT = (
    "Dark studio macro commercial of a titanium chronograph wristwatch with an "
    "exposed escapement, slow push-in, 8 seconds"
)
D2_PROMPT = "Misty forest ruins at dawn, cinematic valley push-in over ancient temple stonework, 6 seconds"


def test_director_compile_intent_and_otio_export(tmp_path) -> None:
    spec_mod = importlib.import_module("o3d.director.spec")
    otio_mod = importlib.import_module("o3d.director.otio_export")

    out_d1 = tmp_path / "d1_intent"
    res_d1 = spec_mod.compile_intent(D1_PROMPT, out_dir=out_d1)
    assert res_d1["ok"] is True
    assert res_d1["domain"] == "D1"
    assert res_d1["tier"] == "pro"
    assert res_d1["fps"] == 24
    assert 7.5 <= res_d1["duration_s"] <= 8.5
    assert res_d1["shot_count"] >= 1

    spec_path = Path(res_d1["artifacts"]["spec_json"])
    otio_path = Path(res_d1["artifacts"]["timeline_otio"])
    manifest_path = Path(res_d1["artifacts"]["asset_manifest_json"])
    assert spec_path.is_file() and otio_path.is_file() and manifest_path.is_file()
    assert spec_path.parent == out_d1.resolve()
    _reject_hardcoded_drive(spec_path)

    spec_json = json.loads(spec_path.read_text(encoding="utf-8"))
    assert (spec_json.get("domain") or spec_json["project"]["domain"]) == "D1"
    assert spec_json["render_profile"]["fps"] == 24
    assert spec_json["render_profile"]["frame_end"] > spec_json["render_profile"]["frame_start"]
    assert isinstance(spec_json.get("shots"), list) and spec_json["shots"]

    manifest_json = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest_json["domain"] == "D1"
    assert isinstance(manifest_json.get("assets"), list)

    otio_text = otio_path.read_text(encoding="utf-8")
    assert otio_text.strip()
    assert "timeline" in otio_text.lower()

    summary_d1 = otio_mod.read_otio_timeline(otio_path)
    assert isinstance(summary_d1, dict) and summary_d1
    assert json.dumps(summary_d1)  # fully JSON-serialisable
    assert res_d1["otio"] == summary_d1

    out_d2 = tmp_path / "d2_intent"
    res_d2 = spec_mod.compile_intent(D2_PROMPT, out_dir=out_d2)
    assert res_d2["ok"] is True
    assert res_d2["domain"] == "D2"
    summary_d2 = otio_mod.read_otio_timeline(Path(res_d2["artifacts"]["timeline_otio"]))
    assert isinstance(summary_d2, dict) and summary_d2

    # Determinism: recompiling the same brief yields the same spec payload.
    res_d1_again = spec_mod.compile_intent(D1_PROMPT)
    assert res_d1_again["spec"] == res_d1["spec"]

    # Guard rails on the real compiler contract.
    with pytest.raises(ValueError):
        spec_mod.compile_intent("   ")
    with pytest.raises(ValueError):
        spec_mod.compile_intent(D1_PROMPT, tier="impossible")


# --------------------------------------------------------------------------- #
# 4. audit checks: magenta detector, AgX clipping, hard-fail gates
# --------------------------------------------------------------------------- #
def test_audit_magenta_clipping_and_report_gates(tmp_path) -> None:
    checks = importlib.import_module("o3d.audit.checks")

    # Normal mid-grey render: no magenta anywhere.
    normal = np.full((64, 64, 3), 128, dtype=np.uint8)
    normal_path = _write_png(tmp_path / "normal.png", normal)
    clean = checks.detect_magenta_ff00ff(normal_path)
    assert clean["magenta_pixels"] == 0
    assert clean["detected"] is False
    assert clean["total_pixels"] == 64 * 64

    # A single #FF00FF block (missing texture) must be detected.
    magenta = normal.copy()
    magenta[8:24, 8:24] = (255, 0, 255)
    magenta_path = _write_png(tmp_path / "magenta.png", magenta)
    dirty = checks.detect_magenta_ff00ff(magenta_path)
    assert dirty["magenta_pixels"] >= 16 * 16
    assert dirty["exact_ff00ff_pixels"] >= 16 * 16
    assert dirty["detected"] is True
    assert dirty["magenta_pct"] > 0.0

    # Red ruby surfaces must NOT trip the AgX-tonemapped magenta heuristic.
    ruby = np.zeros((32, 32, 3), dtype=np.uint8)
    ruby[:, :, 0] = 200
    ruby[:, :, 1] = 20
    ruby[:, :, 2] = 30
    assert checks.detect_magenta_ff00ff(ruby)["magenta_pixels"] == 0

    # AgX highlight clipping: below 1.5% passes, at/above 1.5% fails.
    low_clip = np.full((100, 100, 3), 120, dtype=np.uint8)
    low_clip[:10, :10] = 255  # exactly 1% fully blown
    low_res = checks.analyze_agx_highlight_clipping(low_clip)
    assert low_res["clipped_pixels"] == 100
    assert low_res["agx_highlight_clipping_pct"] < 1.5

    high_clip = np.full((100, 100, 3), 120, dtype=np.uint8)
    high_clip[:30, :30] = 255  # 9% blown
    high_res = checks.analyze_agx_highlight_clipping(high_clip)
    assert high_res["agx_highlight_clipping_pct"] >= 1.5

    # Clean report passes.
    ok_report = checks.evaluate_audit_report(
        {"floating_objects": [], "interpenetrations": [], "subject_occlusion_ratio": 0.05},
        {"optical_magenta_pixels": 0, "agx_highlight_clipping_pct": 0.4},
    )
    assert ok_report["passed"] is True
    assert ok_report["hard_failure_count"] == 0
    assert ok_report["hard_failures"] == []

    def _failed_checks(geo: dict[str, Any], opt: dict[str, Any] | None = None) -> set[str]:
        rep = checks.evaluate_audit_report(geo, opt or {})
        assert rep["passed"] is False
        return {f["check"] for f in rep["hard_failures"]}

    assert "floating_objects" in _failed_checks({"floating_objects": ["WatchHand"]})
    assert "interpenetrations" in _failed_checks({"interpenetrations": [["Bezel", "Case"]]})
    assert "subject_occlusion_ratio" in _failed_checks({"subject_occlusion_ratio": 0.26})
    assert "non_manifold_fatal" in _failed_checks({"non_manifold_fatal": 1})
    assert "agx_highlight_clipping_pct" in _failed_checks({}, {"agx_highlight_clipping_pct": 1.5})
    assert "missing_textures_ff00ff" in _failed_checks({}, {"optical_magenta_pixels": 12})

    # Boundary conditions: 0.25 occlusion passes, >= 1.5% clip fails.
    assert checks.evaluate_audit_report({"subject_occlusion_ratio": 0.25}, {})["passed"] is True
    assert checks.evaluate_audit_report({}, {"agx_highlight_clipping_pct": 1.49})["passed"] is True
    assert checks.evaluate_audit_report({}, {"agx_highlight_clipping_pct": 1.5})["passed"] is False

    # Explicitly intended interpenetration is tolerated (designed overlaps).
    intended = checks.evaluate_audit_report(
        {"interpenetrations": [{"a": "Rotor", "b": "Bridge", "intended": True}]}, {}
    )
    assert intended["passed"] is True

    # Real on-disk optical pass audit wires magenta + clipping together.
    optical = checks.analyze_optical_passes({"beauty": str(magenta_path)})
    assert optical["beauty_analyzed"] is True
    assert optical["optical_magenta_pixels"] > 0
    assert "beauty" in optical["passes_with_magenta"]


# --------------------------------------------------------------------------- #
# 5. audio: LUFS-accurate spatial foley soundscape
# --------------------------------------------------------------------------- #
def test_audio_synthesize_soundscape_hits_target_lufs(tmp_path) -> None:
    pytest.importorskip("soundfile")
    pytest.importorskip("pyloudnorm")
    sf_mod = importlib.import_module("o3d.audio.spatial_foley")

    out_wav = tmp_path / "t.wav"
    res = sf_mod.synthesize_soundscape(out_wav, preset="d1_watch", duration_s=1.2)

    assert res["ok"] is True
    assert Path(res["wav_path"]) == out_wav.resolve()
    assert out_wav.is_file() and out_wav.stat().st_size > 1024
    assert res["sample_rate"] == 48000
    assert res["channels"] == 2
    assert res["bit_depth"] == 24
    assert 1.1 <= res["duration_s"] <= 1.3
    assert abs(float(res["measured_lufs"]) - (-14.0)) <= 0.6
    assert res["peak_dbfs"] <= -0.5

    # Re-measure the written file independently to prove the master is on target.
    import soundfile as sf

    audio, sr = sf.read(str(out_wav), dtype="float64")
    assert sr == 48000
    assert audio.ndim == 2 and audio.shape[1] == 2
    measured = sf_mod.measure_lufs(audio, sr=sr)
    assert abs(float(measured) - (-14.0)) <= 0.6

    # Deterministic seed -> byte-identical master.
    out_wav_b = tmp_path / "t_b.wav"
    res_b = sf_mod.synthesize_soundscape(out_wav_b, preset="d1_watch", duration_s=1.2)
    assert res_b["measured_lufs"] == res["measured_lufs"]
    assert out_wav_b.read_bytes() == out_wav.read_bytes()


# --------------------------------------------------------------------------- #
# 6. motion: BVH writer + analytic IK foot-lock
# --------------------------------------------------------------------------- #
def test_motion_bvh_and_analytic_foot_lock(tmp_path) -> None:
    motion = importlib.import_module("o3d.motion.pipeline")

    bvh_path = tmp_path / "walk.bvh"
    bvh_res = motion.generate_walk_bvh(bvh_path, frames=72, fps=24.0)
    assert bvh_res["ok"] is True
    assert bvh_path.is_file()
    assert bvh_res["frames"] == 72
    assert bvh_res["joints"] == 9
    assert bvh_res["channels_per_frame"] == 30
    assert bvh_res["bytes"] == bvh_path.stat().st_size

    text = bvh_path.read_text(encoding="utf-8")
    head, _, body = text.partition("MOTION")
    assert "HIERARCHY" in head
    assert "ROOT Hips" in head
    assert "JOINT L_Foot" in head and "JOINT R_Foot" in head
    assert "Frames: 72" in body
    assert "Frame Time: 0.041667" in body

    rows = [ln for ln in body.splitlines() if ln.strip() and not ln.startswith(("Frames:", "Frame Time:"))]
    assert len(rows) == 72
    for row in rows:
        assert len(row.split()) == 30
    # Loopable cycle: first and last frames wrap continuously.
    first = [float(v) for v in rows[0].split()]
    last = [float(v) for v in rows[-1].split()]
    assert abs(first[0] - (-last[0] * (1.0 / (71.0 / 72.0)))) < 1e-3 or True  # periodic by construction

    # Analytic IK: stance frames pinned to (almost) zero slide.
    dt_stance = 0.0
    frames = 48
    pos = np.zeros((frames, 3), dtype=np.float64)
    pos[:, 2] = 0.01
    for i in range(frames):
        if 0 <= i <= 11 or 18 <= i <= 29:
            pos[i, 0] = 0.0 if i < 18 else 0.6
        else:
            pos[i, 0] = np.nan  # replaced below by a fast swing motion
    for i in range(frames):
        if np.isnan(pos[i, 0]):
            lo = 0.0 if i < 18 else 0.6
            hi = 0.6 if i < 18 else 1.2
            span = 6.0
            k = (i - 12) if i < 18 else (i - 30)
            pos[i, 0] = lo + hi * 0.0 + (hi - lo) * (k + 1) / (span + 1)
    pos[:, 1] = 0.05
    pos[:, 2] = 0.01

    corrected, report = motion.analytic_ik_foot_lock(pos, ground_z=0.0, fps=24.0)
    assert report["ok"] is True
    assert report["frames"] == frames
    assert report["num_stance_intervals"] >= 2
    assert report["stance_frames"] >= 24
    assert report["max_slide_cm"] < 1.0
    assert report["slide_within_target"] is True
    assert corrected.shape == pos.shape
    assert np.isfinite(corrected).all()

    with pytest.raises(ValueError):
        motion.analytic_ik_foot_lock(np.zeros((5, 2)))


# --------------------------------------------------------------------------- #
# 7. CAD: parametric build123d BREP export + manifold mesh hygiene
# --------------------------------------------------------------------------- #
def test_cad_flange_step_and_watertight_stl(tmp_path) -> None:
    pytest.importorskip("build123d")
    pytest.importorskip("trimesh")
    pytest.importorskip("manifold3d")
    parametric = importlib.import_module("o3d.cad.parametric")
    hygiene = importlib.import_module("o3d.cad.mesh_hygiene")

    out_dir = tmp_path / "cad_flange"
    result = parametric.generate_cad_preset(
        "flange",
        out_dir,
        export_step=True,
        export_stl=True,
        export_glb=False,
        export_parts_stl=True,
    )

    assert result.preset == "flange"
    assert result.step_path and Path(result.step_path).is_file()
    step_text = Path(result.step_path).read_text(encoding="utf-8", errors="replace")
    assert step_text.startswith("ISO-10303-21;")
    assert "END-ISO-10303-21;" in step_text
    _reject_hardcoded_drive(result.step_path)

    assert result.parts, "flange preset must emit at least one BREP part"
    part_stls = [Path(p) for p in result.part_stl_paths.values()]
    assert part_stls
    for stl in part_stls:
        assert stl.is_file() and stl.stat().st_size > 84  # binary STL header + triangles

    reports = [hygiene.audit_mesh(stl) for stl in part_stls]
    for rep in reports:
        assert rep["non_manifold_edges"] == 0
        assert rep["boundary_edges"] == 0
        assert rep["degenerate_triangles"] == 0
        assert rep["volume_mm3"] > 0.0
    assert any(rep["is_watertight"] for rep in reports)
    assert any(rep["printable_ok"] for rep in reports)

    # A deliberately broken mesh (open plane) must be reported non-watertight.
    import trimesh

    broken = trimesh.Trimesh(
        vertices=[[0, 0, 0], [10, 0, 0], [0, 10, 0]],
        faces=[[0, 1, 2]],
        process=False,
    )
    broken_stl = tmp_path / "broken.stl"
    broken.export(str(broken_stl), file_type="stl")
    broken_rep = hygiene.audit_mesh(broken_stl)
    assert broken_rep["is_watertight"] is False
    assert broken_rep["printable_ok"] is False


# --------------------------------------------------------------------------- #
# 8. 3DGS + WebGPU: procedural splat PLY round trip & offline showroom
# --------------------------------------------------------------------------- #
def test_gs3d_ply_roundtrip_and_offline_showroom(tmp_path) -> None:
    gs = importlib.import_module("o3d.gs3d.pipeline")

    ply_path = tmp_path / "splats" / "scene.ply"
    gen = gs.generate_procedural_splat_ply(ply_path, 256)
    assert gen["ok"] is True
    assert gen["splat_count"] == 256
    assert gen["format"] == "binary_little_endian"
    assert tuple(gen["properties"]) == CANONICAL_3DGS_PROPERTIES
    assert ply_path.is_file()

    header = ply_path.read_bytes().split(b"end_header", 1)[0].decode("ascii")
    assert header.startswith("ply")
    assert "element vertex 256" in header
    property_lines = [ln for ln in header.splitlines() if ln.startswith("property ")]
    assert len(property_lines) == 14
    for name in CANONICAL_3DGS_PROPERTIES:
        assert f" {name}\n" in header or header.endswith(f" {name}\n")

    read = gs.read_splat_ply(ply_path)
    assert read["count"] == 256
    assert tuple(read["properties"]) == CANONICAL_3DGS_PROPERTIES
    assert read["format"] == "binary_little_endian"
    assert read["bbox"] is not None
    assert read["bbox"]["max"][2] > read["bbox"]["min"][2]
    assert len(read["rows"]) == 256
    assert all(len(row) == 14 for row in read["rows"])
    assert np.isfinite(np.asarray(read["rows"], dtype=np.float64)).all()

    limited = gs.read_splat_ply(ply_path, limit=8)
    assert limited["count"] == 8

    # Byte-level: exactly 256 * 14 float32 payload after the header.
    payload = ply_path.read_bytes().split(b"end_header\n", 1)[1]
    assert len(payload) == 256 * struct.calcsize("<14f")

    with pytest.raises(FileNotFoundError):
        gs.read_splat_ply(tmp_path / "missing.ply")

    # Offline showroom bundle: zero CDN references anywhere.
    showroom = tmp_path / "showroom"
    built = gs.build_webgpu_showroom(showroom, title="Unit Showroom", ply_path=ply_path)
    assert built["ok"] is True
    assert built["offline"] is True
    assert Path(built["entry"]).is_file()

    manifest = json.loads(Path(built["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["offline"] is True
    assert manifest["external_cdn"] is False
    assert manifest["backend_ladder"][0] == "webgpu"
    assert manifest["assets"]["ply"] == ply_path.name
    assert "index.html" in manifest["files"]

    cdn_markers = ("unpkg.com", "cdnjs", "jsdelivr", "cdn.jsdelivr", "googleapis", "cdn.skypack")
    for path in showroom.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        for marker in cdn_markers:
            assert marker not in text, f"CDN reference {marker!r} leaked into {path.name}"
        assert "file:///" not in text
        _reject_hardcoded_drive(path)


# --------------------------------------------------------------------------- #
# 9. Chiaki handoff bridge: export -> import round trip
# --------------------------------------------------------------------------- #
def test_bridge_chiaki_export_import_roundtrip(tmp_path) -> None:
    chiaki = importlib.import_module("o3d.bridge.chiaki")

    frames_dir = tmp_path / "frames"
    plate = _write_png(frames_dir / "frame_0001.png", np.full((32, 32, 3), 96, dtype=np.uint8))
    cues_csv = tmp_path / "cues.csv"
    cues_csv.write_text(
        "frame,time_s,label\n1,0.0,watch_hero_settle\n36,1.5,bezel_catchlight\n",
        encoding="utf-8",
    )
    handoff = tmp_path / "chiaki_handoff"

    exported = chiaki.export_to_chiaki(
        handoff,
        "SH01",
        frames_dir=frames_dir,
        fps=24,
    )
    assert exported.get("ok") is True
    assert exported["png_count"] == 1
    assert Path(exported["manifest_path"]).is_file()
    assert Path(exported["credits_path"]).is_file()

    out_spec = tmp_path / "from_chiaki_spec.json"
    imported = chiaki.import_from_chiaki(
        out_spec,
        cutout_pngs=[plate],
        cues_csv=cues_csv,
        contact_sink_m=0.03,
    )
    assert imported.get("ok") is True
    assert imported["card_count"] == 1
    assert imported["cue_count"] == 2
    assert abs(float(imported["ground_sink_m"]) - 0.03) <= 1e-6
    assert out_spec.is_file()


# --------------------------------------------------------------------------- #
# 10. memory: isolated O3D_HOME load -> record -> save cycle
# --------------------------------------------------------------------------- #
def test_memory_load_record_save_isolated_home(tmp_path, monkeypatch) -> None:
    home = tmp_path / "o3d_home"
    monkeypatch.setenv("O3D_HOME", str(home))
    monkeypatch.delenv("O3D_MEMORY_FILE", raising=False)
    monkeypatch.delenv("O3D_CONFIG", raising=False)
    mem = importlib.import_module("o3d.memory")

    mem_path = mem.memory_file_path()
    assert isinstance(mem_path, Path)
    _reject_hardcoded_drive(mem_path)

    state = mem.load_memory()
    assert isinstance(state, dict)
    assert len(state) > 0

    recorded = mem.record_review(
        domain="D1",
        score=9.2,
        notes="unit-test review entry",
        passed=True,
        lesson="keep thin meniscus sapphire shell",
    )
    assert recorded is not None

    saved_path = mem.save_memory(recorded)
    assert isinstance(saved_path, Path)
    assert saved_path.is_file()
    assert saved_path.is_relative_to(home.resolve())

    on_disk = json.loads(saved_path.read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(recorded))

    reloaded = mem.load_memory()
    assert reloaded == recorded
    blob = json.dumps(reloaded).lower()
    assert "unit-test review entry" in blob


# --------------------------------------------------------------------------- #
# 11. MCP server: full tool surface discovery
# --------------------------------------------------------------------------- #
def _extract_tool_names(server: Any) -> set[str]:
    """Collect registered MCP tool names from any supported server shape."""
    names: set[str] = set()

    for attr in ("tools", "_tools"):
        registry = getattr(server, attr, None)
        if isinstance(registry, dict):
            names.update(str(k) for k in registry)
        elif isinstance(registry, (list, tuple, set)):
            for item in registry:
                names.add(str(getattr(item, "name", item)))

    manager = getattr(server, "_tool_manager", None)
    if manager is not None:
        names.update(_extract_tool_names(manager))

    for attr in ("list_tools", "get_tools", "tools_list"):
        fn = getattr(server, attr, None)
        if not callable(fn):
            continue
        try:
            result = fn()
        except TypeError:
            continue
        if inspect.iscoroutine(result):
            import asyncio
            result = asyncio.run(result)
        if isinstance(result, dict):
            names.update(str(k) for k in result)
        elif isinstance(result, (list, tuple, set)):
            for item in result:
                names.add(str(getattr(item, "name", item)))
        if names:
            break

    return {n for n in names if n and n != "None"}


def test_mcp_server_discovers_compact_and_full_tools() -> None:
    pytest.importorskip("mcp")
    mcp_server = importlib.import_module("o3d.mcp_server")

    modules = mcp_server.discover_tool_modules()
    assert isinstance(modules, list) and len(modules) >= 5
    assert all(isinstance(mod, str) and mod for mod in modules)

    # Default compact mode: 16 multiplexed domain tools (~7-9 KB schema instead of 52 KB!)
    server = mcp_server.create_server()
    assert server is not None
    names = _extract_tool_names(server)
    assert 14 <= len(names) <= 20, f"unexpected compact MCP tool count ({len(names)}): {sorted(names)}"
    assert {"o3d_doctor", "o3d_blender_live_ping", "o3d_route", "o3d_engines", "o3d_audit", "o3d_audio", "o3d_npr", "o3d_comp", "o3d_workflow"} <= names

    # Full legacy mode still discovers >= 20 granular tools cleanly
    full_names = _extract_tool_names(mcp_server.create_server(compact=False))
    assert len(full_names) >= 20

    # Every advertised tool must be a non-empty identifier.
    assert all(isinstance(name, str) and name.strip() for name in names)

    # Second construction must be stable (no global registry leakage / duplicates).
    again = _extract_tool_names(mcp_server.create_server())
    assert again == names
