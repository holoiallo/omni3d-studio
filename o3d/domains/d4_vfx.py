"""Domain D4 — VFX Sim spec builder (rainy neon street mech drop).

Declarative, Blender-free spec for: mech-drop Voronoi RBD impact with zero
pre-impact cracks, VDB smoke/fire, puddle splash, and -14.0 LUFS spatial audio.
No `bpy`, no hardcoded drives or usernames.
"""

from __future__ import annotations

from typing import Any

DOMAIN_ID = "D4"
DOMAIN_NAME = "rainy_neon_street_mech_drop"

IMPACT_FRAME_DEFAULT = 24
PRE_IMPACT_CRACKS = 0
TARGET_LUFS = -14.0

REQUIRES = {
    "blender_bridge": "bridges/blender/vfx_sim.py",
    "audio_bridge": "o3d.audio.spatial_foley",
    "presets": ("mech_drop_rbd", "pyro_vdb", "fluid_splash"),
}


def build_spec(
    *,
    fps: int = 24,
    impact_frame: int = IMPACT_FRAME_DEFAULT,
    duration_frames: int = 96,
    rain_intensity: float = 0.8,
    neon_palette: str | None = None,
    out_dir: str | None = None,
) -> dict[str, Any]:
    """Build the D4 rainy-neon-street mech-drop VFX domain spec."""
    from pathlib import Path

    if neon_palette is None:
        neon_palette = "cyan_magenta_sodium"

    # RBD: strictly zero fracture before impact.
    rbd = {
        "preset": "mech_drop_rbd",
        "impact_frame": int(impact_frame),
        "pre_impact_cracks": PRE_IMPACT_CRACKS,
        "fracture": {
            "method": "voronoi",
            "trigger_frame": int(impact_frame),
            "pieces": 64,
            "noise": 0.35,
            "constraint_strength": 0.6,
        },
        "ground": {"debris_scatter": True, "dust": "vdb_smoke"},
    }

    pyro = {
        "preset": "pyro_vdb",
        "smoke": {"start": int(impact_frame), "buoyancy": 1.2, "dissolve": 0.8},
        "fire": {"start": int(impact_frame) + 2, "temp_gain": 1.6, "fuel_smoke": 0.4},
        "vdb_cache": True,
    }

    splash = {
        "preset": "fluid_splash",
        "domain": "puddle_plane",
        "impact_frame": int(impact_frame),
        "viscosity": 0.02,
        "particle_radius": 0.012,
        "rain": {"intensity": float(rain_intensity), "ripples": True},
    }

    audio = {
        "engine": "o3d.audio.spatial_foley",
        "target_lufs": TARGET_LUFS,
        "sample_rate": 48000,
        "events": [
            {"name": "mech_impact", "frame": int(impact_frame), "position": [0.0, 0.0, 0.0], "gain_db": -1.0},
            {"name": "debris_scatter", "frame": int(impact_frame) + 4, "spread": 4.0},
            {"name": "rain_bed", "frame": 0, "loop": True, "gain_db": -18.0},
            {"name": "neon_hum", "frame": 0, "loop": True, "gain_db": -30.0},
        ],
    }

    spec: dict[str, Any] = {
        "domain": DOMAIN_ID,
        "name": DOMAIN_NAME,
        "fps": int(fps),
        "frame_range": [1, int(duration_frames)],
        "impact_frame": int(impact_frame),
        "environment": {
            "wet_asphalt": True,
            "rain_intensity": float(rain_intensity),
            "neon_palette": neon_palette,
            "puddles": True,
        },
        "sims": {
            "rbd": rbd,
            "pyro": pyro,
            "fluid_splash": splash,
        },
        "audio": audio,
        "hard_checks": [
            "zero fracture pieces before impact frame",
            "pyro/smoke emission starts at or after impact frame",
            "splash particles present within 8 frames after impact",
            "integrated loudness within ±0.5 LU of -14.0 LUFS",
        ],
        "requires": REQUIRES,
    }
    if out_dir:
        spec["out_dir"] = str(Path(out_dir).expanduser())
    return spec
