"""Cross-engine 3D coordinate system and unit conversion utilities (`o3d.engines.coords`).

Conventions:
  - blender : Right-handed, +Z up, -Y forward, meters (1.0)
  - houdini : Right-handed, +Y up, +Z forward, meters (1.0)
  - gltf    : Right-handed, +Y up, -Z forward, meters (1.0)  (also Godot, Mitsuba, Three.js)
  - godot   : alias for gltf
  - mitsuba : alias for gltf
  - unreal  : Left-handed,  +Z up, +X forward, centimeters (100.0 per meter)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class EngineFrameSpec:
    engine: str
    handedness: str  # "right" | "left"
    up_axis: str
    forward_axis: str
    units_per_meter: float
    notes: str


ENGINE_FRAMES: dict[str, EngineFrameSpec] = {
    "blender": EngineFrameSpec("blender", "right", "+Z", "-Y", 1.0, "Metric meters, +Z up, -Y forward"),
    "build123d": EngineFrameSpec("build123d", "right", "+Z", "-Y", 1000.0, "CAD millimeters internally; o3d cad exports meters or mm per spec"),
    "mujoco": EngineFrameSpec("mujoco", "right", "+Z", "+X", 1.0, "Metric meters, +Z up"),
    "houdini": EngineFrameSpec("houdini", "right", "+Y", "+Z", 1.0, "Metric meters, +Y up, +Z forward"),
    "gltf": EngineFrameSpec("gltf", "right", "+Y", "-Z", 1.0, "glTF 2.0 standard: meters, +Y up, -Z forward"),
    "godot": EngineFrameSpec("godot", "right", "+Y", "-Z", 1.0, "Godot 4 standard: meters, +Y up, -Z forward"),
    "mitsuba": EngineFrameSpec("mitsuba", "right", "+Y", "-Z", 1.0, "Mitsuba 3 standard: meters, +Y up"),
    "unreal": EngineFrameSpec("unreal", "left", "+Z", "+X", 100.0, "UE5 standard: centimeters (1m=100cm), +Z up, +X forward, left-handed"),
}


def canonical_to_engine_point(xyz_m_zup: tuple[float, float, float], target_engine: str) -> tuple[float, float, float]:
    """Convert a point from Omni3D canonical space (Blender: right-handed, +Z up, meters) to `target_engine`."""
    x, y, z = (float(xyz_m_zup[0]), float(xyz_m_zup[1]), float(xyz_m_zup[2]))
    eng = target_engine.strip().lower()
    if eng in ("blender", "mujoco"):
        return (x, y, z)
    if eng in ("gltf", "godot", "mitsuba", "houdini"):
        # Rotate -90 deg around X: (x, y, z)_Zup -> (x, z, -y)_Yup
        return (x, z, -y)
    if eng == "unreal":
        # Blender RH (+Z up, meters) -> UE5 LH (+Z up, cm): scale 100, flip Y for handedness
        return (x * 100.0, -y * 100.0, z * 100.0)
    if eng == "build123d":
        return (x * 1000.0, y * 1000.0, z * 1000.0)
    raise ValueError(f"Unknown engine coordinate spec: {target_engine!r}")


def engine_to_canonical_point(xyz: tuple[float, float, float], source_engine: str) -> tuple[float, float, float]:
    """Convert a point from `source_engine` into Omni3D canonical space (Blender: right-handed, +Z up, meters)."""
    x, y, z = (float(xyz[0]), float(xyz[1]), float(xyz[2]))
    eng = source_engine.strip().lower()
    if eng in ("blender", "mujoco"):
        return (x, y, z)
    if eng in ("gltf", "godot", "mitsuba", "houdini"):
        # Rotate +90 deg around X: (x, y, z)_Yup -> (x, -z, y)_Zup
        return (x, -z, y)
    if eng == "unreal":
        return (x / 100.0, -y / 100.0, z / 100.0)
    if eng == "build123d":
        return (x / 1000.0, y / 1000.0, z / 1000.0)
    raise ValueError(f"Unknown engine coordinate spec: {source_engine!r}")


def transform_point(xyz: tuple[float, float, float], src_engine: str, dst_engine: str) -> tuple[float, float, float]:
    """Transform a 3D point between any two registered 3D engines."""
    canon = engine_to_canonical_point(xyz, src_engine)
    return canonical_to_engine_point(canon, dst_engine)


def convert_mesh_axes(
    in_mesh: str | Path,
    out_mesh: str | Path,
    *,
    src_engine: str = "houdini",
    dst_engine: str = "blender",
) -> dict[str, Any]:
    """Convert mesh coordinates/units between engines using trimesh (zero bpy)."""
    import numpy as np
    import trimesh

    src = Path(in_mesh).expanduser().resolve()
    dst = Path(out_mesh).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    mesh = trimesh.load(str(src), force="mesh")
    verts = np.asarray(mesh.vertices, dtype=float)
    new_verts = np.array([transform_point(tuple(v), src_engine, dst_engine) for v in verts], dtype=float)
    mesh.vertices = new_verts

    # Flip face winding when crossing between right-handed and left-handed engines (e.g. <-> unreal)
    s_hand = ENGINE_FRAMES[src_engine.lower()].handedness
    d_hand = ENGINE_FRAMES[dst_engine.lower()].handedness
    if s_hand != d_hand:
        mesh.invert()

    mesh.export(str(dst))
    return {
        "ok": True,
        "src_engine": src_engine,
        "dst_engine": dst_engine,
        "in_mesh": str(src),
        "out_mesh": str(dst),
        "vertices": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "handedness_flipped": s_hand != d_hand,
    }
