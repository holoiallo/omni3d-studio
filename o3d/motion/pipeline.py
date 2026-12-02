"""Zero-bpy motion pipeline: Rhubarb lip-sync, analytic IK foot-lock, BVH writer."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

from o3d.config import get_config

VISEMES = tuple("ABCDEFGHX")


def find_rhubarb() -> Path | None:
    """Locate the rhubarb lip-sync binary via config dirs, then PATH."""
    try:
        cfg = get_config(probe_blender=False)
        exe_name = "rhubarb.exe" if sys.platform == "win32" else "rhubarb"
        candidates = [
            cfg.tools_dir / "rhubarb" / exe_name,
            cfg.bin_dir / "rhubarb" / exe_name,
            cfg.tools_dir / "rhubarb" / "bin" / exe_name,
        ]
        for cand in candidates:
            if cand.is_file():
                return cand
    except Exception:
        pass
    which = shutil.which("rhubarb")
    return Path(which) if which else None


def run_rhubarb_lipsync(
    wav_path: str | Path,
    out_json: str | Path,
    dialog_text: str | None = None,
) -> dict[str, Any]:
    """Run Rhubarb Lip Sync on a WAV and parse mouth cues (A..H, X) with timestamps.

    Returns a dict with ``ok``, ``cues`` (list of {time, end_time, value, duration}),
    ``binary`` and ``duration_s``.
    """
    wav = Path(wav_path).expanduser().resolve()
    if not wav.is_file():
        raise FileNotFoundError(f"WAV not found: {wav}")
    out = Path(out_json).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    exe = find_rhubarb()
    if exe is None:
        raise FileNotFoundError(
            "rhubarb binary not found; install under tools_dir/rhubarb/ or add to PATH"
        )

    cmd = [str(exe), "-f", "json", "-o", str(out), "--extendedShapes", "GHX", str(wav)]
    if dialog_text:
        cmd.extend(["--dialogText", dialog_text])

    kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 600}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0 or not out.is_file():
        tail = (proc.stderr or proc.stdout or "")[-500:]
        raise RuntimeError(f"rhubarb failed (rc={proc.returncode}): {tail}")

    data = json.loads(out.read_text(encoding="utf-8"))
    cues = [
        {
            "time": float(c.get("time", 0.0)),
            "end_time": float(c.get("end", c.get("end_time", 0.0))),
            "duration": round(float(c.get("duration", 0.0)), 4),
            "value": str(c.get("value", "X")).upper(),
        }
        for c in data.get("mouthCues", [])
        if str(c.get("value", "")).upper() in VISEMES
    ]
    return {
        "ok": True,
        "binary": str(exe),
        "wav": str(wav),
        "json": str(out),
        "duration_s": float(data.get("duration", 0.0)),
        "metadata": data.get("metadata", {}),
        "num_cues": len(cues),
        "cues": cues,
    }


def analytic_ik_foot_lock(
    foot_positions_xyz,
    ground_z: float = 0.0,
    vel_thresh_m_s: float = 0.18,
    fps: float = 24.0,
):
    """Pure-numpy analytic stance-phase detector and foot-pinning solver.

    Detects stance intervals (foot speed below ``vel_thresh_m_s``) and hard-locks
    the foot to world ``(x, y, max(z, ground_z))`` across each interval, removing
    IK sliding. Returns ``(corrected_positions, report_dict)`` where
    ``report["max_slide_cm"]`` is the residual slide after correction (< 1.0 cm).
    """
    pos = np.asarray(foot_positions_xyz, dtype=np.float64)
    if pos.ndim != 2 or pos.shape[1] != 3:
        raise ValueError("foot_positions_xyz must be shape (N, 3)")
    n = pos.shape[0]
    if n < 2:
        return pos.copy(), {
            "ok": n > 0,
            "frames": n,
            "stance_frames": 0,
            "max_slide_cm": 0.0,
        }

    dt = 1.0 / float(fps)
    vel = np.linalg.norm(np.diff(pos, axis=0), axis=1) / dt  # m/s, per frame gap
    is_stance = vel < float(vel_thresh_m_s)  # length N-1

    corrected = pos.copy()
    pinned = np.zeros(n, dtype=bool)
    locked_xy: dict[int, tuple[float, float]] = {}
    intervals: list[tuple[int, int]] = []

    i = 0
    while i < n - 1:
        if is_stance[i]:
            j = i
            while j < n - 1 and is_stance[j]:
                j += 1
            # stance spans frames i .. j (inclusive endpoints shared by gaps)
            start, end = i, j
            intervals.append((start, end))
            ref = pos[start:end + 1]
            z_lock = max(float(np.median(ref[:, 2])), float(ground_z))
            lock_xy = (float(np.median(ref[:, 0])), float(np.median(ref[:, 1])))
            corrected[start:end + 1, 0] = lock_xy[0]
            corrected[start:end + 1, 1] = lock_xy[1]
            corrected[start:end + 1, 2] = np.maximum(ref[:, 2], ground_z)
            pinned[start:end + 1] = True
            locked_xy[start] = lock_xy
            i = j + 1
        else:
            i += 1

    # Blend boundary frames (one frame in/out of stance) to avoid pops.
    for start, end in intervals:
        for b in (start - 1, end + 1):
            if 0 <= b < n and not pinned[b]:
                ref_xy = locked_xy.get(start, (pos[start, 0], pos[start, 1]))
                corrected[b, 0] = 0.5 * (corrected[b, 0] + ref_xy[0])
                corrected[b, 1] = 0.5 * (corrected[b, 1] + ref_xy[1])

    # Metric: residual motion inside pinned frames (distance between first and
    # last pinned frame per interval) plus max in-stance intra-frame slide.
    slide = 0.0
    for start, end in intervals:
        seg = corrected[start:end + 1]
        if len(seg) > 1:
            slide = max(
                slide,
                float(np.max(np.linalg.norm(seg - seg[0], axis=1))),
            )
    report = {
        "ok": True,
        "frames": n,
        "fps": float(fps),
        "vel_thresh_m_s": float(vel_thresh_m_s),
        "ground_z": float(ground_z),
        "num_stance_intervals": len(intervals),
        "stance_intervals": [[int(s), int(e)] for s, e in intervals],
        "stance_frames": int(pinned.sum()),
        "max_slide_cm": round(slide * 100.0, 4),
        "slide_within_target": slide * 100.0 < 1.0,
    }
    return corrected, report


_BVH_HEADER = """HIERARCHY
ROOT Hips
{{
\tOFFSET 0.000000 0.000000 0.000000
\tCHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
\tJOINT Spine
\t\tOFFSET 0.000000 12.000000 0.000000
\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\tJOINT Head
\t\t\tOFFSET 0.000000 12.000000 0.000000
\t\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\t\tEnd Site
\t\t\t\tOFFSET 0.000000 8.000000 0.000000
\tJOINT L_UpperLeg
\t\tOFFSET -4.000000 -12.000000 0.000000
\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\tJOINT L_LowerLeg
\t\t\tOFFSET 0.000000 -18.000000 0.000000
\t\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\t\tJOINT L_Foot
\t\t\t\tOFFSET 0.000000 -18.000000 0.000000
\t\t\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\t\t\tEnd Site
\t\t\t\t\tOFFSET 0.000000 -4.000000 6.000000
\tJOINT R_UpperLeg
\t\tOFFSET 4.000000 -12.000000 0.000000
\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\tJOINT R_LowerLeg
\t\t\tOFFSET 0.000000 -18.000000 0.000000
\t\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\t\tJOINT R_Foot
\t\t\t\tOFFSET 0.000000 -18.000000 0.000000
\t\t\t\tCHANNELS 3 Zrotation Xrotation Yrotation
\t\t\t\tEnd Site
\t\t\t\t\tOFFSET 0.000000 -4.000000 6.000000
MOTION
Frames: {frames}
Frame Time: {ftime:.6f}
"""


def generate_walk_bvh(
    out_bvh: str | Path,
    frames: int = 72,
    fps: float = 24.0,
) -> dict[str, Any]:
    """Write a clean, valid 6-joint BVH walk cycle (periodic, loopable).

    Pure-file output, zero dependencies beyond stdlib — used for motion
    retargeting smoke tests.
    """
    frames = max(int(frames), 2)
    tau = 2.0 * np.pi
    t = np.arange(frames, dtype=np.float64) / float(frames)
    ph = t * tau

    rows: list[str] = []
    for k in range(frames):
        a = ph[k]
        bob = 1.6 * abs(np.sin(a))  # vertical hip bounce, twice per cycle
        swing = 22.0 * np.sin(a)  # leg swing amplitude (deg)
        knee = 18.0 * max(0.0, np.sin(a))  # knee flex during swing
        hip_y = 44.0 + bob
        hip_z = 6.0 * np.sin(a)  # forward travel (looping handled by caller)

        channels = [
            hip_z, hip_y, 0.0,                                  # Hips pos
            0.0, 3.0 * np.sin(2 * a), 0.0,                      # Hips rot
            4.0 * np.sin(a), 0.0, 0.0,                          # Spine
            0.0, 2.0 * np.sin(2 * a), 0.0,                      # Head
            swing, 0.0, 0.0,                                    # L upper leg
            -knee, 0.0, 0.0,                                    # L lower leg
            0.5 * swing, 0.0, 0.0,                              # L foot
            -swing, 0.0, 0.0,                                   # R upper leg
            -18.0 * max(0.0, np.sin(a + np.pi)), 0.0, 0.0,      # R lower leg
            -0.5 * swing, 0.0, 0.0,                             # R foot
        ]
        rows.append(" ".join(f"{c:.6f}" for c in channels))

    out = Path(out_bvh).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    body = _BVH_HEADER.format(frames=frames, ftime=1.0 / float(fps))
    out.write_text(body + "\n".join(rows) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "bvh": str(out),
        "frames": frames,
        "fps": float(fps),
        "joints": 9,
        "channels_per_frame": 30,
        "bytes": out.stat().st_size,
    }
