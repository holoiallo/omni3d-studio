"""Omni3D Studio Asset Foundry: AI-3D generation, mesh normalization, UV unwrap, GLB compression.

MIT licensed. This package is strictly Blender-free: no ``bpy`` import ever occurs here.
Heavy optional dependencies (``trimesh``, ``numpy``, ``xatlas``) are imported lazily so
``import o3d.foundry`` always succeeds on a bare interpreter.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "AI3D_BACKENDS",
    "COMMERCIAL_BACKENDS",
    "available_backends",
    "generate_asset",
    "foundry_status",
    "normalize_mesh_trimesh",
    "unwrap_uv_xatlas",
    "compress_glb_gltfpack",
]

_LAZY = {
    "AI3D_BACKENDS": ("o3d.foundry.pipeline", "AI3D_BACKENDS"),
    "COMMERCIAL_BACKENDS": ("o3d.foundry.pipeline", "COMMERCIAL_BACKENDS"),
    "available_backends": ("o3d.foundry.pipeline", "available_backends"),
    "generate_asset": ("o3d.foundry.pipeline", "generate_asset"),
    "foundry_status": ("o3d.foundry.pipeline", "foundry_status"),
    "normalize_mesh_trimesh": ("o3d.foundry.pipeline", "normalize_mesh_trimesh"),
    "unwrap_uv_xatlas": ("o3d.foundry.pipeline", "unwrap_uv_xatlas"),
    "compress_glb_gltfpack": ("o3d.foundry.pipeline", "compress_glb_gltfpack"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    mod = importlib.import_module(target[0])
    value = getattr(mod, target[1])
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
