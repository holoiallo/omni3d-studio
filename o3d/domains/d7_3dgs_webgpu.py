"""Omni3D Studio D7 — 3D Gaussian Splatting, glTF/GLB & WebGPU domain module.

Pure-Python domain logic (zero `bpy` import): builds deterministic 3DGS
capture/SfM contracts, splat delivery budgets, and WebGPU showroom specs.
"""

from __future__ import annotations

import hashlib
from typing import Any

__all__ = [
    "CAPTURE_PROFILES",
    "GLB_BUDGETS",
    "build_d7_3dgs_webgpu_spec",
    "build_capture_contract",
    "build_splat_delivery_contract",
    "build_webgpu_showroom_spec",
]


CAPTURE_PROFILES: dict[str, dict[str, Any]] = {
    "object_turntable": {
        "label": "Object Turntable Capture",
        "photos": 120,
        "overlap": 0.7,
        "coverage_deg": 360,
        "lights": 2,
        "background": "neutral_gray",
    },
    "interior_room": {
        "label": "Interior Room Capture",
        "photos": 180,
        "overlap": 0.65,
        "coverage_deg": 360,
        "lights": 3,
        "background": "cluttered_avoid",
    },
    "statue_hero": {
        "label": "Statue / Hero Prop Capture",
        "photos": 90,
        "overlap": 0.75,
        "coverage_deg": 270,
        "lights": 3,
        "background": "seamless",
    },
}


GLB_BUDGETS: dict[str, dict[str, Any]] = {
    "mobile_embed": {"max_tris": 50000, "max_texture": 1024, "max_bytes": 5_000_000},
    "desktop_webgpu": {"max_tris": 200000, "max_texture": 2048, "max_bytes": 15_000_000},
    "walkthrough": {"max_tris": 500000, "max_texture": 2048, "max_bytes": 25_000_000},
}


def build_capture_contract(
    profile: str = "object_turntable",
    *,
    subject: str = "",
    seed: int | None = None,
) -> dict[str, Any]:
    """Deterministic photogrammetry capture + SfM hygiene contract."""
    key = (profile or "object_turntable").strip().lower()
    if key not in CAPTURE_PROFILES:
        raise ValueError(f"Unknown capture profile '{profile}'")
    cfg = CAPTURE_PROFILES[key]
    seed = int(hashlib.sha256(f"D7:{subject}:{key}".encode("utf-8")).hexdigest()[:8], 16) % 100000 if seed is None else int(seed)
    photos = int(cfg["photos"])
    return {
        "profile": key,
        "label": cfg["label"],
        "seed": seed,
        "photo_count": photos,
        "overlap": float(cfg["overlap"]),
        "coverage_deg": float(cfg["coverage_deg"]),
        "lighting_rigs": int(cfg["lights"]),
        "background": cfg["background"],
        "hygiene": {
            "fixed_exposure": True,
            "fixed_white_balance": True,
            "no_motion_blur": True,
            "avoid_mirrors": True,
            "avoid_crowds": True,
            "min_overlap_pct": round(float(cfg["overlap"]) * 100, 1),
            "photo_range": [60, 180],
        },
        "sfm": {
            "feature": "SIFT",
            "matching": "EXHAUSTIVE",
            "min_track_length": 3,
            "triangulation": "BAYESIAN",
        },
    }


def build_splat_delivery_contract(
    *,
    splat_count: int = 4096,
    sh_degree: int = 2,
    target_format: str = "spz",
) -> dict[str, Any]:
    """Splat pruning / compression / coordinate-alignment delivery contract."""
    splat_count = max(1, int(splat_count))
    sh_degree = max(0, min(3, int(sh_degree)))
    fmt = (target_format or "spz").strip().lower()
    if fmt not in ("ply", "splat", "spz"):
        raise ValueError(f"Unsupported splat format '{target_format}'")
    return {
        "splat_count": splat_count,
        "sh_degree": sh_degree,
        "format": fmt,
        "prune": {
            "min_opacity": 0.02,
            "max_scale_m": 0.5,
            "remove_background_floaters": True,
        },
        "compression": {
            "quantize_scale": True,
            "quantize_rotation": True,
            "estimated_ratio": 10.0,
        },
        "alignment": {
            "ground_plane": "Y=0",
            "center": [0.0, 0.0, 0.0],
            "up_axis": "Y",
        },
        "ply_schema": [
            "x", "y", "z",
            "f_dc_0", "f_dc_1", "f_dc_2",
            "opacity",
            "scale_0", "scale_1", "scale_2",
            "rot_0", "rot_1", "rot_2", "rot_3",
        ],
    }


def build_webgpu_showroom_spec(
    *,
    title: str = "Omni3D Showroom",
    glb_path: str | None = None,
    ply_path: str | None = None,
    splat_count: int = 4096,
    max_first_paint_s: float = 3.0,
) -> dict[str, Any]:
    """Contract for the offline WebGPU/WebGL2 showroom delivery."""
    return {
        "title": title,
        "entry": "index.html",
        "assets": {"glb": glb_path, "ply": ply_path},
        "splat_count": splat_count,
        "max_first_paint_s": float(max_first_paint_s),
        "backend_ladder": ["webgpu", "webgl2", "canvas2d"],
        "offline": True,
        "external_cdn": False,
        "required_files": ["index.html", "styles.css", "showroom.js", "asset_manifest.json"],
    }


def build_d7_3dgs_webgpu_spec(
    prompt: str = "",
    *,
    capture_profile: str = "object_turntable",
    splat_count: int = 4096,
    sh_degree: int = 2,
    target_format: str = "spz",
    title: str = "Omni3D Showroom",
    glb_path: str | None = None,
    ply_path: str | None = None,
    budget: str = "desktop_webgpu",
    seed: int | None = None,
) -> dict[str, Any]:
    """Build a deterministic D7 3DGS + WebGPU delivery specification."""
    budget_key = (budget or "desktop_webgpu").strip().lower()
    if budget_key not in GLB_BUDGETS:
        raise ValueError(f"Unknown delivery budget '{budget}'")
    return {
        "domain": "D7",
        "code": "D7",
        "name": "Photogrammetry, 3DGS & WebGPU",
        "prompt": prompt,
        "capture": build_capture_contract(capture_profile, subject=prompt, seed=seed),
        "splat": build_splat_delivery_contract(
            splat_count=splat_count, sh_degree=sh_degree, target_format=target_format
        ),
        "showroom": build_webgpu_showroom_spec(
            title=title, glb_path=glb_path, ply_path=ply_path, splat_count=splat_count
        ),
        "glb_budget": dict(GLB_BUDGETS[budget_key]),
        "glb_export": {
            "export_yup": True,
            "export_apply": True,
            "export_tangents": True,
            "material_workflow": "metallic_roughness",
            "compression": ["draco", "webp"],
        },
        "qc": {
            "max_first_paint_s": 3.0,
            "zero_console_errors": True,
            "offline_capable": True,
            "glb_magic": "0x46546C67",
        },
    }
