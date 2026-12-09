"""Omni3D Studio core package (zero bpy dependency)."""

from o3d.config import (
    O3DConfig,
    discover_all_blenders,
    discover_blender,
    get_config,
    load_user_config,
    save_user_config,
)

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "O3DConfig",
    "get_config",
    "load_user_config",
    "save_user_config",
    "discover_blender",
    "discover_all_blenders",
]
