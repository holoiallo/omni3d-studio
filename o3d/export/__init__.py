"""Omni3D Studio industrial export package (USD / GLB / FBX / STL / STEP / OBJ).

MIT licensed, strictly Blender-free at import time: ``.blend`` scenes are exported through
an isolated Blender subprocess (:mod:`o3d.core.blender_runner`), while mesh inputs are
converted in-process with ``trimesh`` / ``usd-core`` / ``gltfpack``.
"""

from __future__ import annotations

from typing import Any

__all__ = ["TARGETS", "export_paths", "register_cli"]

_LAZY = {
    "TARGETS": ("o3d.export.cli", "TARGETS"),
    "export_paths": ("o3d.export.cli", "export_paths"),
    "register_cli": ("o3d.export.cli", "register_cli"),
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
