"""Domain-specific cinema scene spec builders (D1-D7) for Omni3D Studio."""

from __future__ import annotations

from typing import Any

from o3d.domains.d1_hard_surface import build_d1_hard_surface_spec
from o3d.domains.d2_world import build_d2_world_spec

DOMAIN_REGISTRY: dict[str, dict[str, Any]] = {
    "D1": {
        "code": "D1",
        "name": "Hard-Surface / Product CGI / Mecha",
        "builder": build_d1_hard_surface_spec,
        "default_engine": "cycles",
        "default_look": "AgX - Punchy",
    },
    "D2": {
        "code": "D2",
        "name": "Environment / ArchViz / Worldbuilding",
        "builder": build_d2_world_spec,
        "default_engine": "cycles",
        "default_look": "AgX - Medium High Contrast",
    },
    "D3": {
        "code": "D3",
        "name": "Character Rigging, Motion & Lip-Sync",
        "builder": None,
        "default_engine": "cycles",
        "default_look": "AgX - Medium High Contrast",
    },
    "D4": {
        "code": "D4",
        "name": "Physics & VFX Simulations",
        "builder": None,
        "default_engine": "cycles",
        "default_look": "AgX - High Contrast",
    },
    "D5": {
        "code": "D5",
        "name": "MoGraph & Stylized NPR",
        "builder": None,
        "default_engine": "eevee",
        "default_look": "AgX - Punchy",
    },
    "D6": {
        "code": "D6",
        "name": "Parametric CAD & SimReady Robotics",
        "builder": None,
        "default_engine": "cycles",
        "default_look": "AgX - Base Contrast",
    },
    "D7": {
        "code": "D7",
        "name": "Photogrammetry, 3DGS & WebGPU",
        "builder": None,
        "default_engine": "eevee",
        "default_look": "AgX - Base Contrast",
    },
}

__all__ = [
    "DOMAIN_REGISTRY",
    "build_d1_hard_surface_spec",
    "build_d2_world_spec",
]
