"""D5 MoGraph / NPR build & render orchestration (zero `bpy` import).

The heavy lifting happens in an isolated Blender subprocess via
`o3d.core.blender_runner.run_blender_job` driving
`bridges/blender/npr_mograph.py`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from o3d.domains.d5_mograph_npr import (
    NPR_PRESETS,
    build_d5_mograph_npr_spec,
    build_beat_grid,
)
from o3d.npr.audio import detect_beats, extract_audio_envelope

__all__ = [
    "NPR_PRESETS",
    "build_npr_spec",
    "render_npr_shot",
    "extract_audio_envelope",
    "detect_beats",
    "bridge_script_path",
]


def _repo_root() -> Path:
    # o3d/npr/pipeline.py -> o3d/npr -> o3d -> <repo root>
    return Path(__file__).resolve().parents[2]


def bridge_script_path(preset: str = "spiderverse_mograph") -> Path:
    """Resolve the Blender bridge script for the MoGraph/NPR pipeline."""
    if (preset or "").strip().lower() == "popreq_vrm_anime":
        return _repo_root() / "bridges" / "blender" / "npr_popreq_anime.py"
    return _repo_root() / "bridges" / "blender" / "npr_mograph.py"


def build_npr_spec(
    prompt: str = "",
    *,
    preset: str = "spiderverse_mograph",
    out_dir: str | Path,
    duration_s: float = 8.0,
    fps: int = 24,
    char_fps: int = 12,
    cam_fps: int = 24,
    bpm: float = 120.0,
    audio_wav: str | Path | None = None,
    array: str = "radial",
    tier: str = "pro",
) -> dict[str, Any]:
    """Build the D5 spec, persist it, and optionally fold in audio analysis."""
    out = Path(out_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    spec = build_d5_mograph_npr_spec(
        prompt,
        preset=preset,
        duration_s=duration_s,
        fps=fps,
        char_fps=char_fps,
        cam_fps=cam_fps,
        bpm=bpm,
        array=array,
        tier=tier,
    )

    audio: dict[str, Any] | None = None
    if audio_wav:
        env = extract_audio_envelope(audio_wav, fps=spec["fps"])
        beats = detect_beats(audio_wav, fps=spec["fps"])
        audio = {"envelope": env, "beats": beats}
        if beats.get("bpm"):
            spec["beat_grid"] = build_beat_grid(
                fps=spec["fps"],
                bpm=float(beats["bpm"]),
                duration_s=spec["duration_s"],
                total_frames=spec["total_frames"],
            )
        spec["audio_reactive"] = True

    spec_path = out / "d5_spec.json"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "stage": "build",
        "spec_path": str(spec_path),
        "out_dir": str(out),
        "spec": spec,
        "audio": audio,
    }


def render_npr_shot(
    *,
    out_dir: str | Path,
    prompt: str = "",
    preset: str = "spiderverse_mograph",
    duration_s: float = 8.0,
    fps: int = 24,
    char_fps: int = 12,
    cam_fps: int = 24,
    bpm: float = 120.0,
    audio_wav: str | Path | None = None,
    array: str = "radial",
    tier: str = "pro",
    blender_exe: str | Path | None = None,
    timeout: float = 900.0,
) -> dict[str, Any]:
    """Build the spec and render the NPR shot through the Blender bridge."""
    built = build_npr_spec(
        prompt,
        preset=preset,
        out_dir=out_dir,
        duration_s=duration_s,
        fps=fps,
        char_fps=char_fps,
        cam_fps=cam_fps,
        bpm=bpm,
        audio_wav=audio_wav,
        array=array,
        tier=tier,
    )
    out = Path(built["out_dir"])

    bridge = bridge_script_path(preset)
    if not bridge.is_file():
        return {
            "ok": False,
            "stage": "render",
            "out_dir": str(out),
            "spec_path": built["spec_path"],
            "error": "bridge_missing",
            "message": f"Blender bridge script not found: {bridge}",
            "spec": built["spec"],
        }

    from o3d.core.blender_runner import run_blender_job

    result = run_blender_job(
        bridge,
        op="npr_mograph",
        params={
            "prompt": prompt,
            "preset": preset,
            "duration_s": duration_s,
            "fps": fps,
            "char_fps": char_fps,
            "cam_fps": cam_fps,
            "bpm": bpm,
            "array": array,
            "tier": tier,
            "spec_path": built["spec_path"],
            "audio_wav": str(Path(audio_wav).expanduser().resolve()) if audio_wav else None,
        },
        output_dir=out / "render",
        blender_exe=blender_exe,
        timeout=timeout,
        label=f"npr:{preset}",
    )

    artifacts = result.get("artifacts", {}) if isinstance(result, dict) else {}
    return {
        "ok": bool(result.get("ok", False)) if isinstance(result, dict) else False,
        "stage": "render",
        "out_dir": str(out),
        "spec_path": built["spec_path"],
        "artifacts": artifacts,
        "metrics": result.get("metrics", {}) if isinstance(result, dict) else {},
        "errors": result.get("errors", []) if isinstance(result, dict) else [],
        "spec": built["spec"],
    }
