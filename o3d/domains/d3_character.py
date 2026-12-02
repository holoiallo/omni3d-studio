"""Domain D3 — Character Rig + Motion spec builder.

Compiles a declarative, Blender-free scene/motion spec for the character
domain: rig setup, IK foot-lock post pass, Rhubarb lip-sync, and 15-frame
cloth pre-roll. No `bpy`, no hardcoded drives or usernames.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from o3d.motion.pipeline import analytic_ik_foot_lock, generate_walk_bvh, run_rhubarb_lipsync

DOMAIN_ID = "D3"
DOMAIN_NAME = "character_rig_motion"

CLOTH_PRE_ROLL_FRAMES = 15
FOOT_LOCK_THRESH_M_S = 0.18
DEFAULT_FPS = 24

REQUIRES = {
    "blender_bridge": "bridges/blender/motion_retarget_ik.py",
    "rhubarb": "tools/rhubarb",
    "source_bvh": "o3d.motion.pipeline.generate_walk_bvh",
}


def build_spec(
    *,
    fps: int = DEFAULT_FPS,
    dialog_text: str | None = None,
    walk_bvh: str | os.PathLike[str] | None = None,
    voice_wav: str | None = None,
    foot_positions_xyz=None,
    out_dir: str | None = None,
) -> dict[str, Any]:
    """Build the D3 character domain spec (rig + motion + lipsync + cloth pre-roll)."""

    out = Path(out_dir).expanduser() if out_dir else None

    steps: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}

    # 1. Walk cycle source (generated if none supplied).
    if walk_bvh is None and out is not None:
        walk_bvh = out / "motion" / "walk_cycle.bvh"
    if walk_bvh is not None:
        bvh_path = Path(walk_bvh)
        if not bvh_path.is_file():
            generate_walk_bvh(bvh_path, frames=72, fps=fps)
        steps.append(
            {
                "step": "retarget_walk",
                "bridge": REQUIRES["blender_bridge"],
                "params": {"source_bvh": str(bvh_path), "rig": "humanoid_meta"},
            }
        )

    # 2. IK foot-lock analytic post pass.
    if foot_positions_xyz is not None:
        import numpy as np

        corrected, report = analytic_ik_foot_lock(
            np.asarray(foot_positions_xyz, dtype=np.float64),
            ground_z=0.0,
            vel_thresh_m_s=FOOT_LOCK_THRESH_M_S,
            fps=fps,
        )
        metrics["foot_lock"] = report
        if out is not None:
            (out / "motion").mkdir(parents=True, exist_ok=True)
            np.save(str(out / "motion" / "foot_lock_corrected.npy"), corrected)
        steps.append(
            {
                "step": "ik_foot_lock",
                "type": "analytic_numpy",
                "vel_thresh_m_s": FOOT_LOCK_THRESH_M_S,
                "max_slide_cm": report["max_slide_cm"],
                "ok": report["slide_within_target"],
            }
        )

    # 3. Rhubarb lip-sync.
    if voice_wav:
        lipsync_json = str((out / "lipsync" / "cues.json") if out else "cues.json")
        lipsync = run_rhubarb_lipsync(voice_wav, lipsync_json, dialog_text=dialog_text)
        metrics["lipsync"] = {
            "ok": lipsync["ok"],
            "num_cues": lipsync["num_cues"],
            "json": lipsync["json"],
        }
        steps.append({"step": "lipsync_rhubarb", "cues_json": lipsync["json"]})

    spec: dict[str, Any] = {
        "domain": DOMAIN_ID,
        "name": DOMAIN_NAME,
        "fps": int(fps),
        "cloth_pre_roll_frames": CLOTH_PRE_ROLL_FRAMES,
        "rig": {
            "preset": "humanoid_meta",
            "ik_feet": True,
            "foot_lock": {"enabled": True, "vel_thresh_m_s": FOOT_LOCK_THRESH_M_S},
        },
        "motion": {"walk_bvh": str(walk_bvh) if walk_bvh else None},
        "lipsync": {
            "engine": "rhubarb",
            "visemes": list("ABCDEFGHX"),
            "dialog_text": dialog_text,
            "voice_wav": voice_wav,
        },
        "cloth": {
            "pre_roll_frames": CLOTH_PRE_ROLL_FRAMES,
            "note": "Simulate cloth CLOTH_PRE_ROLL_FRAMES frames before frame 0 bake start",
        },
        "steps": steps,
        "metrics": metrics,
        "requires": REQUIRES,
    }
    return spec
