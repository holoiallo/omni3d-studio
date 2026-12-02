"""Regression tests locking in universal methodology upgrades from Tourbillon & Ancient Pillar runs."""

from __future__ import annotations

import ast
import math
from pathlib import Path
import warnings

import numpy as np
import pytest

from o3d.audio.sfx_library import SAMPLE_RATE
from o3d.audio.spatial_foley import normalize_lufs
from o3d.audit.checks import audit_multilayer_exr
from o3d.run_queue import compute_silent_ecore_mask


_REPO = Path(__file__).resolve().parent.parent


def test_silent_ecore_affinity_mask_hybrid_and_generic():
    """Hybrid 6P+8E (20 logical CPUs) must target CPUs 12..15 (0xF000); smaller CPUs target trailing cores."""
    assert compute_silent_ecore_mask(4, total_cpus=20) == 0xF000
    assert compute_silent_ecore_mask(2, total_cpus=20) == (1 << 12) | (1 << 13)
    assert compute_silent_ecore_mask(4, total_cpus=8) == 0xF0
    assert compute_silent_ecore_mask(4, total_cpus=4) == 0x0F


def test_audit_multilayer_exr_cryptomatte_zero_overflow_and_no_false_firefly(tmp_path: Path):
    """Cryptomatte IEEE-754 MurmurHash3 IDs (1e30+) must not overflow mean or trigger HDR firefly warnings."""
    oiio = pytest.importorskip("OpenImageIO")
    exr_path = tmp_path / "crypto_pillar.exr"

    specs = []
    arrays = []
    # Beauty (normal), Volume (normal), MotionVector (can exceed 60px safely), Cryptomatte (1e35 hash floats)
    layers = [
        ("Beauty", ("Beauty.R", "Beauty.G", "Beauty.B", "Beauty.A"), 0.45),
        ("Volume", ("Volume.R", "Volume.G", "Volume.B", "Volume.A"), 0.25),
        ("MotionVector", ("MotionVector.R", "MotionVector.G", "MotionVector.B", "MotionVector.A"), 85.0),
        ("Cryptomatte", ("Cryptomatte.r", "Cryptomatte.g", "Cryptomatte.b", "Cryptomatte.a"), 3.2e35),
        ("CryptoObject01", ("CryptoObject01.r", "CryptoObject01.g", "CryptoObject01.b", "CryptoObject01.a"), -1.8e35),
    ]
    for name, chans, val in layers:
        sp = oiio.ImageSpec(32, 32, len(chans), oiio.FLOAT)
        sp.channelnames = chans
        sp.attribute("name", name)
        specs.append(sp)
        arrays.append(np.full((32, 32, len(chans)), val, dtype=np.float32))

    out = oiio.ImageOutput.create(str(exr_path))
    assert out is not None
    assert out.open(str(exr_path), tuple(specs))
    append_mode = getattr(oiio, "AppendSubimage", None)
    if append_mode is None and hasattr(oiio, "OpenMode"):
        append_mode = oiio.OpenMode.AppendSubimage
    for idx, arr in enumerate(arrays):
        if idx > 0:
            assert out.open(str(exr_path), specs[idx], append_mode if append_mode is not None else "AppendSubimage")
        assert out.write_image(arr)
    out.close()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res = audit_multilayer_exr(
            exr_path,
            expect_layers=["Beauty", "Volume", "MotionVector", "Cryptomatte"],
        )

    assert res["passed"] is True
    assert res["issues"] == []
    assert res["warnings"] == []
    # Verify finite float64 means and no RuntimeWarning overflow
    assert not any("overflow" in str(w.message).lower() for w in caught)
    for sub in res["subimages"]:
        assert math.isfinite(sub["mean"])


def test_normalize_lufs_prevents_high_crest_aac_overshoot():
    """High-crest transients (watch ticks / stone impacts) must stay <= -1.30 dBFS with attenuated >17kHz ultrasonics."""
    sr = SAMPLE_RATE
    n = int(3.0 * sr)
    rng = np.random.default_rng(2026)
    sig = rng.standard_normal((n, 2)) * 0.018
    # Inject 18 sharp high-crest impulse clicks with realistic 60ms room tail (simulating watch ticks / stone hits)
    for k in range(18):
        idx = int((0.10 + k * 0.15) * sr)
        burst_len = int(0.10 * sr)
        t = np.arange(burst_len, dtype=np.float64) / sr
        click = rng.standard_normal(burst_len) * np.exp(-t * 28.0) * 1.8
        sig[idx : idx + burst_len, 0] += click
        sig[idx : idx + burst_len, 1] += click * 0.92

    mastered, lufs = normalize_lufs(sig, target_lufs=-14.0, sr=sr)
    peak_dbfs = 20.0 * math.log10(max(1e-12, float(np.max(np.abs(mastered)))))

    assert peak_dbfs <= -1.30
    assert -15.5 <= lufs <= -12.5

    # Verify ultrasonic energy above 17.5 kHz is strongly suppressed (prevents AAC MDCT ringing)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    mag = np.abs(np.fft.rfft(mastered[:, 0]))
    mid_energy = float(np.mean(mag[(freqs >= 1000.0) & (freqs <= 8000.0)] ** 2))
    ultra_energy = float(np.mean(mag[freqs >= 17500.0] ** 2))
    assert ultra_energy < mid_energy * 0.02


def test_methodology_playbooks_and_compat_helpers_present():
    """Verify new methodology playbook, VP-10..12/EP-05 entries, and Blender 5.3 compat helper AST symbols."""
    meth = (_REPO / "references" / "production-methodology.md").read_text(encoding="utf-8")
    for pillar in ("Pillar 1", "Pillar 2", "Pillar 3", "Pillar 4", "Pillar 5", "Pillar 6"):
        assert pillar in meth

    vp = (_REPO / "references" / "visual-pitfall-playbook.md").read_text(encoding="utf-8")
    for code in ("VP-10", "VP-11", "VP-12", "EP-05"):
        assert code in vp

    b5 = (_REPO / "references" / "blender5-api-pitfalls.md").read_text(encoding="utf-8")
    assert "vl.cycles.use_pass_volume_direct" in b5
    assert "denoising_use_gpu" in b5
    assert "--silent-ecores" in b5

    compat_src = (_REPO / "bridges" / "blender" / "_compat.py").read_text(encoding="utf-8")
    tree = ast.parse(compat_src)
    fn_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    for expected in ("import_obj_baked", "enable_cycles_volume_passes", "set_cycles_gpu_denoising"):
        assert expected in fn_names
