"""Omni3D Studio D5 — MoGraph & Stylized NPR domain module.

Pure-Python domain logic (zero `bpy` import): builds deterministic MoGraph /
stylized-NPR scene specifications, beat grids, and NPR shading contracts that
are consumed by the Blender bridge and the `o3d npr` CLI.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any

__all__ = [
    "NPR_PRESETS",
    "MOGRAPH_ARRAYS",
    "MOTION_ARCHETYPES",
    "build_d5_mograph_npr_spec",
    "build_npr_material_contract",
    "build_beat_grid",
    "frames_per_beat",
]


NPR_PRESETS: dict[str, dict[str, Any]] = {
    "spiderverse_mograph": {
        "label": "Spider-Verse Style MoGraph NPR",
        "engine": "BLENDER_EEVEE",
        "view_transform": "AgX - Punchy",
        "look": "AgX - Punchy",
        "shading": {
            "model": "toon_cel",
            "bands": 3,
            "shadow_terminator_offset": 0.12,
            "rim_strength": 0.85,
            "rim_color": [0.35, 0.72, 1.0],
            "outline": {"method": "inverted_hull", "thickness": 0.012},
            "comic_dots": {"enabled": True, "cell_size_px": 6, "angle_deg": 22.0},
            "stroke_hatching": {"enabled": True, "density": 0.65},
            "chromatic_aberration": 0.18,
            "posterization_steps": 6,
        },
        "palette": {
            "hero": "#E62429",
            "secondary": "#1B6EF3",
            "ink": "#101014",
            "paper": "#F4F1EA",
        },
        "grain": {"amount": 0.12, "size": 1.6},
    },
    "kuwahara_halftone": {
        "label": "Kuwahara-Style Painterly Halftone",
        "engine": "BLENDER_EEVEE",
        "view_transform": "Standard",
        "look": "AgX - Base Contrast",
        "shading": {
            "model": "kuwahara",
            "bands": 4,
            "shadow_terminator_offset": 0.08,
            "rim_strength": 0.35,
            "rim_color": [0.9, 0.85, 0.8],
            "outline": {"method": "grease_pencil", "thickness": 0.006},
            "comic_dots": {"enabled": True, "cell_size_px": 9, "angle_deg": 45.0},
            "stroke_hatching": {"enabled": True, "density": 0.9},
            "kuwahara": {"radius": 4, "sectors": 4},
            "chromatic_aberration": 0.0,
            "posterization_steps": 12,
        },
        "palette": {
            "hero": "#2E5D62",
            "secondary": "#D9A441",
            "ink": "#1A1A1A",
            "paper": "#EFE7D5",
        },
        "grain": {"amount": 0.2, "size": 2.4},
    },
    "popreq_vrm_anime": {
        "label": "Popreq / Hurray! Japanese Theatrical Anime NPR (VRM MToon 1.0 + Halation)",
        "engine": "BLENDER_EEVEE",
        "view_transform": "Standard",
        "look": "None",
        "shading": {
            "model": "vrm_mtoon1_popreq",
            "bands": 3,
            "shadow_terminator_offset": -0.06,
            "rim_strength": 0.85,
            "rim_color": [1.0, 0.82, 0.44],
            "outline": {"method": "mtoon_color_trace", "thickness": 0.00075},
            "comic_dots": {"enabled": False, "cell_size_px": 0, "angle_deg": 0.0},
            "stroke_hatching": {"enabled": False, "density": 0.0},
            "chromatic_aberration": 0.0022,
            "posterization_steps": 3,
        },
        "palette": {
            "hero": "#3D5275",
            "secondary": "#FAD089",
            "ink": "#241E2E",
            "paper": "#FFF7E8",
        },
        "grain": {"amount": 0.04, "size": 1.2},
    },
}


MOGRAPH_ARRAYS: dict[str, dict[str, Any]] = {
    "linear": {
        "count": 48,
        "step_offset": [1.0, 0.0, 0.0],
        "step_rotation_deg": [0.0, 0.0, 4.5],
        "scale_taper": 0.92,
        "axis": "X",
    },
    "radial": {
        "count": 24,
        "step_offset": [0.0, 0.0, 0.0],
        "step_rotation_deg": [0.0, 0.0, 15.0],
        "scale_taper": 1.0,
        "radius": 2.4,
        "axis": "Z",
    },
    "grid": {
        "count": 64,
        "step_offset": [0.8, 0.8, 0.0],
        "step_rotation_deg": [0.0, 0.0, 2.0],
        "scale_taper": 0.96,
        "rows": 8,
        "columns": 8,
        "axis": "XY",
    },
}


MOTION_ARCHETYPES: dict[str, dict[str, Any]] = {
    "whip_snap": {"frames": 10, "curve": "expo_out", "overshoot": 0.0},
    "elastic_overshoot": {"frames": 18, "curve": "damped_sine", "overshoot": 0.08},
    "percussive_cut": {"frames": 4, "curve": "impulse", "overshoot": 0.0, "shutter": 0.5},
    "continuous_drift": {"frames": 240, "curve": "linear", "overshoot": 0.0},
}


def frames_per_beat(fps: int, bpm: float) -> float:
    """Exact frames per beat used to lock MoGraph impacts to audio transients."""
    return float(fps) * 60.0 / max(1e-6, float(bpm))


def build_beat_grid(
    *,
    fps: int,
    bpm: float = 120.0,
    duration_s: float = 8.0,
    total_frames: int | None = None,
) -> dict[str, Any]:
    """Build a deterministic beat/bar grid with impact frames pre-rolled 1 frame."""
    fps = max(1, int(fps))
    bpm = max(1e-6, float(bpm))
    if total_frames is None:
        total_frames = max(1, int(round(float(duration_s) * fps)))
    fpb = frames_per_beat(fps, bpm)
    beats: list[int] = []
    n = 0
    while True:
        frame = int(round(n * fpb))
        if frame > total_frames:
            break
        beats.append(frame)
        n += 1
    impacts = [max(0, f - 1) for f in beats]
    bars: list[dict[str, Any]] = []
    for bar in range(len(beats) // 4):
        start = beats[bar * 4]
        end = beats[bar * 4 + 3] if bar * 4 + 3 < len(beats) else total_frames
        bars.append({"index": bar, "start_frame": start, "end_frame": end})
    return {
        "fps": fps,
        "bpm": bpm,
        "frames_per_beat": round(fpb, 4),
        "total_frames": total_frames,
        "beats": beats,
        "impact_frames": impacts,
        "bars": bars,
    }


def build_npr_material_contract(preset: str) -> dict[str, Any]:
    """Return the NPR material node contract consumed by the Blender bridge."""
    cfg = NPR_PRESETS.get((preset or "").strip().lower())
    if cfg is None:
        raise ValueError(f"Unknown NPR preset '{preset}'")
    shading = cfg["shading"]
    return {
        "preset": preset,
        "engine": cfg["engine"],
        "view_transform": cfg["view_transform"],
        "look": cfg["look"],
        "palette": dict(cfg["palette"]),
        "grain": dict(cfg["grain"]),
        "node_chain": [
            "ShaderNodeBsdfDiffuse",
            "ShaderNodeShaderToRGB",
            "ShaderNodeValToRGB(constant)",
            "ShaderNodeMixRGB",
        ],
        "comic_dots": dict(shading["comic_dots"]),
        "stroke_hatching": dict(shading["stroke_hatching"]),
        "outline": dict(shading["outline"]),
        "rim": {
            "strength": shading["rim_strength"],
            "color": list(shading["rim_color"]),
        },
        "posterization_steps": shading["posterization_steps"],
        "chromatic_aberration": shading["chromatic_aberration"],
        "requires_eevee": True,
    }


def build_d5_mograph_npr_spec(
    prompt: str = "",
    *,
    preset: str = "spiderverse_mograph",
    duration_s: float = 8.0,
    fps: int = 24,
    char_fps: int = 12,
    cam_fps: int = 24,
    bpm: float = 120.0,
    array: str = "radial",
    tier: str = "pro",
    seed: int | None = None,
) -> dict[str, Any]:
    """Build a deterministic D5 MoGraph + stylized NPR scene specification."""
    preset_key = (preset or "spiderverse_mograph").strip().lower()
    if preset_key not in NPR_PRESETS:
        raise ValueError(
            f"Unknown NPR preset '{preset}' (expected one of {sorted(NPR_PRESETS)})"
        )
    fps = max(1, int(fps))
    char_fps = max(1, int(char_fps))
    cam_fps = max(1, int(cam_fps))
    duration_s = max(0.5, float(duration_s))
    total_frames = max(1, int(round(duration_s * fps)))
    seed = int(hashlib.sha256(f"D5:{prompt}:{preset_key}".encode("utf-8")).hexdigest()[:8], 16) % 100000 if seed is None else int(seed)

    array_cfg = dict(MOGRAPH_ARRAYS.get((array or "radial").strip().lower(), MOGRAPH_ARRAYS["radial"]))
    beat_grid = build_beat_grid(fps=fps, bpm=bpm, duration_s=duration_s, total_frames=total_frames)

    # Character animation is authored at a lower rate and conformed to camera fps.
    char_total = max(1, int(round(duration_s * char_fps)))
    conform = [round(i * (fps / float(char_fps)), 4) for i in range(char_total)]

    arch = MOTION_ARCHETYPES["elastic_overshoot"]
    damped = []
    for frame in range(1, total_frames + 1):
        t = frame / float(fps)
        val = math.exp(-2.4 * t) * math.sin(6.2 * t + 0.4)
        damped.append(round(val, 6))

    resolution = {"pro": (1920, 1080), "lite": (1280, 720), "ultra": (2560, 1440)}.get(
        (tier or "pro").strip().lower(), (1920, 1080)
    )

    return {
        "domain": "D5",
        "code": "D5",
        "name": "MoGraph & Stylized NPR",
        "prompt": prompt,
        "preset": preset_key,
        "preset_label": NPR_PRESETS[preset_key]["label"],
        "seed": seed,
        "fps": fps,
        "char_fps": char_fps,
        "cam_fps": cam_fps,
        "duration_s": duration_s,
        "total_frames": total_frames,
        "frame_start": 1,
        "frame_end": total_frames,
        "resolution": list(resolution),
        "engine": NPR_PRESETS[preset_key]["engine"],
        "view_transform": NPR_PRESETS[preset_key]["view_transform"],
        "look": NPR_PRESETS[preset_key]["look"],
        "render": {
            "engine": NPR_PRESETS[preset_key]["engine"],
            "film_transparent": False,
            "use_motion_blur": True,
            "shutter": 0.5,
            "output_format": "PNG",
        },
        "mograph": {
            "array": array,
            "cloner": array_cfg,
            "base_object": "O3D_GN_MoGraphCloner",
            "effector": "O3D_GN_SpringEffector",
            "instanced": True,
            "envelope": damped,
        },
        "beat_grid": beat_grid,
        "conform": {"char_total_frames": char_total, "char_to_cam_frames": conform},
        "npr": build_npr_material_contract(preset_key),
        "motion_archetypes": {k: dict(v) for k, v in MOTION_ARCHETYPES.items()},
        "qc": {
            "max_static_hold_s": 1.5,
            "shader_to_rgb_requires_eevee": True,
            "typography_bevel_mm": 1.0,
        },
    }
