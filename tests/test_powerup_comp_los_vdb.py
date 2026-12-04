"""Comprehensive tests for the 3 Omni3D Studio power-up upgrades:
  1. 32-bit Multi-Layer OpenEXR GPU Node Compositor (`o3d comp grade` / `o3d comp sequence`)
  2. Full-Timeline Solid-Mesh BVH Raycast LOS & Exposure Pre-Flight (`o3d audit --los` / `--exposure-dir`)
  3. External-Cache VDB Hybrid Cloud Sharding & Work-Stealing (`o3d.cloud_shard` / `o3d render --shard-plan`)

All Blender subprocess tests use an isolated temp `O3D_HOME` and pure-CPU / zero-GPU evaluation so
they run fast (<5s) and never contend with live GPU rendering sessions.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import zipfile

import numpy as np
from PIL import Image
import pytest

from o3d.audit.checks import audit_sequence_exposure, render_los_telemetry_plate
from o3d.audit.cli import audit_timeline_los, register_cli as register_audit_cli
from o3d.cloud_shard import (
    HybridWorkStealingCoordinator,
    build_shard_bundle,
    extract_frame_number,
    plan_vdb_hybrid_shards,
    scan_external_caches,
)
from o3d.comp.exr_grade import (
    batch_grade_exr_sequence,
    grade_multilayer_exr,
    grade_multilayer_exr_gpu,
    register_cli as register_comp_cli,
)
from o3d.config import discover_blender
from o3d.director.render_cli import register_cli as register_render_cli


def _write_synthetic_multilayer_exr(path: Path, width: int = 96, height: int = 64, emit_val: float = 2.5) -> Path:
    """Create a real OpenEXR 2.0 multi-channel image (Combined, Emit, Volume Direct, Mist, Combined_Key, Depth)."""
    import OpenImageIO as oiio  # type: ignore[import-not-found]

    path.parent.mkdir(parents=True, exist_ok=True)
    ch_names = [
        "ViewLayer.Combined.R",
        "ViewLayer.Combined.G",
        "ViewLayer.Combined.B",
        "ViewLayer.Emit.R",
        "ViewLayer.Emit.G",
        "ViewLayer.Emit.B",
        "ViewLayer.Volume Direct.R",
        "ViewLayer.Volume Direct.G",
        "ViewLayer.Volume Direct.B",
        "ViewLayer.Combined_Key.R",
        "ViewLayer.Combined_Key.G",
        "ViewLayer.Combined_Key.B",
        "ViewLayer.Mist.Z",
        "ViewLayer.Depth.Z",
    ]
    buf = np.zeros((height, width, len(ch_names)), dtype=np.float32)
    # Combined base midtone
    buf[:, :, 0:3] = [0.22, 0.26, 0.34]
    # Bright center emission beacon
    buf[20:44, 36:60, 0:3] += emit_val
    buf[20:44, 36:60, 3:6] = [emit_val, emit_val * 0.4, emit_val * 0.2]
    # Soft volumetric glow band
    buf[:, :, 6:9] = [0.08, 0.14, 0.22]
    # Key Light Group
    buf[:, :, 9:12] = [0.15, 0.12, 0.08]
    # Mist gradient top-to-bottom
    buf[:, :, 12] = np.linspace(0.9, 0.05, height, dtype=np.float32)[:, None]
    # Z-depth
    buf[:, :, 13] = np.linspace(40.0, 4.0, height, dtype=np.float32)[:, None]

    spec = oiio.ImageSpec(width, height, len(ch_names), "float")
    spec.channelnames = tuple(ch_names)
    out = oiio.ImageOutput.create(str(path))
    assert out is not None, f"OIIO failed to create EXR output: {oiio.geterror()}"
    assert out.open(str(path), spec)
    out.write_image(buf)
    out.close()
    return path


# ---------------------------------------------------------------------------
# 1. 32-bit EXR Compositor Tests (NumPy OIIO + Live Headless Blender Node Graph)
# ---------------------------------------------------------------------------


def test_exr_comp_numpy_light_groups_mist_halation_and_sequence(tmp_path: Path) -> None:
    exr_dir = tmp_path / "exr_seq"
    for i in range(1, 4):
        _write_synthetic_multilayer_exr(exr_dir / f"frame_{i:04d}.exr", emit_val=2.0 + i * 0.3)

    # Single-frame Light Group + Mist + Emission + Halation + 6-panel AOV plate
    out_png = tmp_path / "single.png"
    aov_plate = tmp_path / "aov_plate.png"
    res = grade_multilayer_exr(
        exr_dir / "frame_0001.exr",
        out_png,
        exposure_ev=0.25,
        volume_boost=1.4,
        emission_boost=1.3,
        mist_lift=0.25,
        light_groups={"Key": {"gain": 1.6, "tint": [1.0, 0.9, 0.8]}},
        glare_threshold=1.1,
        glare_strength=0.25,
        vignette=0.15,
        grain=0.01,
        aov_plate_out=aov_plate,
    )
    assert res["ok"] is True
    assert out_png.is_file() and out_png.stat().st_size > 1000
    assert aov_plate.is_file() and aov_plate.stat().st_size > 2000
    assert any("light_group:Key" in op for op in res["applied_ops"])
    assert any("mist_lift" in op for op in res["applied_ops"])
    assert any("halation" in op for op in res["applied_ops"])

    # Sequence batch grading (numpy backend)
    seq_out = tmp_path / "graded_seq"
    seq_res = batch_grade_exr_sequence(
        exr_dir,
        seq_out,
        backend="numpy",
        workers=2,
        exposure_ev=0.15,
        mist_lift=0.2,
    )
    assert seq_res["ok"] is True
    assert seq_res["exr_count"] == 3
    assert all(Path(p).is_file() for p in seq_res["out_files"])


def test_exr_comp_live_headless_blender_node_graph(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bl = discover_blender()
    if bl is None:
        pytest.skip("Blender not installed")
    monkeypatch.setenv("O3D_HOME", str(tmp_path / "o3d_home"))

    exr1 = _write_synthetic_multilayer_exr(tmp_path / "in" / "f0001.exr")
    exr2 = _write_synthetic_multilayer_exr(tmp_path / "in" / "f0002.exr", emit_val=3.2)
    out1 = tmp_path / "out" / "f0001.png"
    out2 = tmp_path / "out" / "f0002.png"
    comp_blend = tmp_path / "out" / "comp_graph.blend"

    # Use device="cpu" in unit tests so we use 0% GPU while validating the real Blender 5.x compositor node graph!
    res = grade_multilayer_exr_gpu(
        [exr1, exr2],
        [out1, out2],
        device="cpu",
        exposure_ev=0.3,
        volume_boost=1.35,
        emission_boost=1.2,
        mist_lift=0.2,
        light_groups={"Key": {"gain": 1.5, "tint": [1.0, 0.92, 0.85]}},
        glare_threshold=1.1,
        glare_mix=-0.65,
        saturation=1.08,
        vignette=0.18,
        save_comp_blend=comp_blend,
        blender_exe=bl,
        timeout=120.0,
    )
    assert res["ok"] is True
    assert res["backend"] == "blender_gpu_compositor"
    assert res["exr_count"] == 2
    assert out1.is_file() and out1.stat().st_size > 500
    assert out2.is_file() and out2.stat().st_size > 500
    assert comp_blend.is_file()
    assert res["width"] == 96 and res["height"] == 64
    with Image.open(out1) as im1:
        assert im1.size == (96, 64)
    assert any("exposure_ev" in op for op in res["applied_ops"])
    assert any("fog_glow" in op for op in res["applied_ops"])


# ---------------------------------------------------------------------------
# 2. Full-Timeline Solid-Mesh Raycast LOS & Exposure Pre-Flight Tests
# ---------------------------------------------------------------------------


def test_sequence_exposure_preflight_catches_dark_and_blown_frames(tmp_path: Path) -> None:
    fdir = tmp_path / "frames"
    fdir.mkdir()
    # Frame 1: normal well-exposed frame
    Image.fromarray(np.full((64, 96, 3), 110, dtype=np.uint8)).save(fdir / "frame_0001.png")
    # Frame 2: crushed pitch-black void (100% black)
    Image.fromarray(np.full((64, 96, 3), 2, dtype=np.uint8)).save(fdir / "frame_0002.png")
    # Frame 3: blown highlight frame (100% clipped white)
    Image.fromarray(np.full((64, 96, 3), 254, dtype=np.uint8)).save(fdir / "frame_0003.png")

    res = audit_sequence_exposure(fdir, max_black_ratio=0.80, max_white_ratio=0.04)
    assert res["ok"] is True
    assert res["passed"] is False
    assert res["crushed_black_count"] == 1
    assert res["blown_highlight_count"] == 1
    assert res["luma_jump_count"] >= 1
    assert any("EXPOSURE_CRUSHED_BLACK" in x for x in res["issues"])
    assert any("EXPOSURE_HIGHLIGHT_BLOWOUT" in x for x in res["issues"])


def test_timeline_raycast_los_live_blender_filters_rain_and_catches_solid_wall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bl = discover_blender()
    if bl is None:
        pytest.skip("Blender not installed")
    monkeypatch.setenv("O3D_HOME", str(tmp_path / "o3d_home"))

    # Build a tiny 10-frame test .blend via headless Blender:
    # - Hero_Car moves along X from -2 to +2
    # - Non-solid Atmospheric_Rain_Volume box sits directly between camera & car on ALL 10 frames (must be IGNORED!)
    # - Solid_Cliff_Blocker moves in front of Hero_Car ONLY on frames 5..7 (must be CAUGHT as exact F0005-F0007!)
    blend_path = tmp_path / "los_test.blend"
    builder = tmp_path / "make_los_blend.py"
    builder.write_text(
        f"""
import bpy, math
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.frame_start = 1
sc.frame_end = 10

bpy.ops.object.camera_add(location=(0.0, -10.0, 2.0), rotation=(math.radians(82), 0.0, 0.0))
sc.camera = bpy.context.object

bpy.ops.mesh.primitive_cube_add(size=1.8, location=(0.0, 0.0, 1.0))
hero = bpy.context.object
hero.name = "Hero_GT3_Car"

# Non-solid rain/mist volume box directly between camera and car on ALL frames
bpy.ops.mesh.primitive_cube_add(size=4.0, location=(0.0, -5.0, 1.5))
rain = bpy.context.object
rain.name = "Atmospheric_Rain_Box"

# Solid rock wall blocking camera->hero ONLY on frames 5..7
bpy.ops.mesh.primitive_cube_add(size=5.0, location=(0.0, -4.0, -20.0))
wall = bpy.context.object
wall.name = "Solid_Cliff_Blocker"
for f in range(1, 11):
    wall.location = (0.0, -4.0, 1.5) if 5 <= f <= 7 else (0.0, -4.0, -25.0)
    wall.keyframe_insert(data_path="location", frame=f)

bpy.ops.wm.save_as_mainfile(filepath=r"{blend_path}")
""",
        encoding="utf-8",
    )
    proc = subprocess.run([str(bl), "-b", "--factory-startup", "-P", str(builder)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0 and blend_path.is_file(), proc.stderr

    plate_png = tmp_path / "los_plate.png"
    receipt_json = tmp_path / "los_receipt.json"
    res = audit_timeline_los(
        blend_path,
        hero_name="Hero_GT3_Car",
        plate_out=plate_png,
        out_json=receipt_json,
        blender_exe=bl,
        timeout=90.0,
    )
    assert res["ok"] is True
    assert res["passed"] is False  # Must catch F0005-F0007 solid cliff blocker!
    m = res["metrics"]
    assert m["total_frames"] == 10
    assert m["major_occluded_frames"] == 3
    assert m["major_occluded_ranges"] == ["F0005-F0007"]
    # Must NOT have false-positived on Atmospheric_Rain_Box!
    blocker_objs = {b["object"] for b in m["top_blockers"]}
    assert "Solid_Cliff_Blocker" in blocker_objs
    assert "Atmospheric_Rain_Box" not in blocker_objs
    assert plate_png.is_file() and plate_png.stat().st_size > 2000
    assert receipt_json.is_file()


# ---------------------------------------------------------------------------
# 3. External-Cache VDB Hybrid Cloud Sharding & Work-Stealing Tests
# ---------------------------------------------------------------------------


def test_vdb_hybrid_sharding_pins_heavy_window_and_saves_bandwidth(tmp_path: Path) -> None:
    blend = tmp_path / "scene.blend"
    blend.write_bytes(b"B" * (2 * 1024 * 1024))  # 2 MB .blend
    vdb_dir = tmp_path / "houdini" / "pyro_mist"
    vdb_dir.mkdir(parents=True)
    # Create 20 frames of synthetic VDB caches:
    # Frames 1..7 & 14..20 = 200 KB each; heavy slow-mo peak Frames 8..13 = 1.5 MB each!
    for f in range(1, 21):
        sz = (1500 * 1024) if 8 <= f <= 13 else (200 * 1024)
        (vdb_dir / f"mist_{f:04d}.vdb").write_bytes(b"V" * sz)
    # Plus one shared non-frame cache file
    (vdb_dir / "collider_static.abc").write_bytes(b"A" * (100 * 1024))

    assert extract_frame_number("mist_0282.vdb") == 282
    assert extract_frame_number("collider_static.abc") is None

    idx = scan_external_caches([tmp_path / "houdini"])
    assert idx["indexed_frame_count"] == 20
    assert len(idx["shared_files"]) == 1

    workers = [
        {"id": "k_w1", "platform": "kaggle", "account": "acc1", "gpu": "gpu_t4x2"},
        {"id": "k_w2", "platform": "kaggle", "account": "acc2", "gpu": "gpu_t4x2"},
        {"id": "c_w3", "platform": "colab", "account": "pro11", "gpu": "gpu_a100"},
    ]
    plan = plan_vdb_hybrid_shards(
        blend,
        list(range(1, 21)),
        cache_dirs=[tmp_path / "houdini"],
        cloud_workers=workers,
        local_enabled=True,
        local_frame_ratio=0.30,  # 6 frames pinned locally -> must pick heavy F0008-F0013!
        max_bundle_mb=64.0,
    )
    assert plan["ok"] is True
    assert plan["local_shard"]["frames"] == [8, 9, 10, 11, 12, 13]
    assert plan["bandwidth"]["saved_pct"] > 50.0

    # Verify minimal zip bundle contains ONLY assigned frames' VDBs (zero leak of heavy local F0008-F0013!)
    first_cloud = plan["cloud_shards"][0]
    zip_out = tmp_path / "staging" / f"{first_cloud['shard_id']}.zip"
    b = build_shard_bundle(
        first_cloud["shard_id"],
        first_cloud["frames"],
        blend,
        zip_out,
        cache_index=idx,
    )
    assert b["ok"] is True and zip_out.is_file()
    with zipfile.ZipFile(zip_out, "r") as zf:
        names = set(zf.namelist())
        assert "scene.blend" in names
        assert "shard_manifest.json" in names
        assert any("collider_static.abc" in n for n in names)
        for f in first_cloud["frames"]:
            assert any(f"mist_{f:04d}.vdb" in n for n in names)
        # Must NOT include heavy locally-pinned frames 8..13
        for lf in plan["local_shard"]["frames"]:
            assert not any(f"mist_{lf:04d}.vdb" in n for n in names)


def test_work_stealing_congestion_eviction_atomic_landing_and_cleanup(tmp_path: Path) -> None:
    out_dir = tmp_path / "frames_out"
    coord = HybridWorkStealingCoordinator(
        list(range(1, 11)),
        out_dir,
        min_frame_bytes=64,
        queue_timeout_sec=30.0,
    )
    coord.register_worker("local", platform="local", account="local", gpu="RTX 4070", assigned_frames=[1, 2, 3], status="running")
    coord.register_worker("k_slow", platform="kaggle", account="acc2", gpu="gpu_t4x2", assigned_frames=[4, 5, 6], status="queued")
    coord.register_worker("c_fast", platform="colab", account="pro11", gpu="gpu_a100", assigned_frames=[7, 8, 9, 10], status="running")
    coord.set_worker_status("c_fast", "running", runtime_id="runtimes/r-test-123")

    # k_slow claims its frames while queued, then stalls past congestion timeout
    assert coord.claim_next_frames("k_slow", 3, allow_steal=False) == [4, 5, 6]
    # Simulate clock advancing 60s -> k_slow gets evicted & frames 4,5,6 released!
    evicted = coord.check_congestion_timeouts(now_monotonic=coord._workers["k_slow"].queued_since + 60.0)
    assert len(evicted) == 1 and evicted[0]["worker_id"] == "k_slow"
    assert evicted[0]["released_frames"] == [4, 5, 6]

    # Local finishes 1,2,3 then dynamically STEALS 4,5,6 from evicted k_slow!
    assert coord.claim_next_frames("local", 3) == [1, 2, 3]
    for f in (1, 2, 3):
        assert coord.land_frame_atomically(f, b"P" * 128, worker_id="local") is True
    stolen = coord.claim_next_frames("local", 3)
    assert stolen == [4, 5, 6]

    # Cloud fast delivers 7..10 via output zip atomically
    cloud_zip = tmp_path / "cloud_out.zip"
    with zipfile.ZipFile(cloud_zip, "w") as zf:
        for f in (7, 8, 9, 10):
            zf.writestr(f"frame_{f:04d}.png", b"C" * 200)
    landed = coord.extract_slice_zip_atomically(cloud_zip, [7, 8, 9, 10], worker_id="c_fast")
    assert landed == 4

    # Zero-residue runtime cleanup
    deleted: list[tuple[str, str, str]] = []
    receipts = coord.cleanup_all_runtimes(lambda plat, acc, rt: deleted.append((plat, acc, rt)))
    assert deleted == [("colab", "pro11", "runtimes/r-test-123")]
    assert receipts[0]["deleted"] is True
    snap = coord.snapshot_status()
    assert snap["framesDoneTotal"] == 7
    assert snap["activeRuntimes"] == 0
    assert (out_dir / "cluster_status.json").is_file()


def test_cli_parsers_expose_comp_los_and_vdb_shard_flags() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")
    register_comp_cli(sub)
    register_audit_cli(sub)
    register_render_cli(sub)

    ns_comp = p.parse_args(["comp", "sequence", "./exr", "--out-dir", "./graded", "--backend", "gpu", "--mist-lift", "0.2", "--json"])
    assert ns_comp.cmd == "comp" and ns_comp.comp_cmd == "sequence" and ns_comp.backend == "gpu"

    ns_los = p.parse_args(["audit", "./scene.blend", "--los", "--hero", "Hero_Car", "--los-plate", "./los.png", "--json"])
    assert ns_los.cmd == "audit" and ns_los.los is True and ns_los.hero == "Hero_Car"

    ns_sh = p.parse_args(["render", "./scene.blend", "--frames", "1-576", "--cache-dir", "./houdini", "--cloud-workers", "6", "--shard-plan", "./plan.json", "--json"])
    assert ns_sh.cmd == "render" and ns_sh.shard_plan == "./plan.json" and ns_sh.cloud_workers == "6"
