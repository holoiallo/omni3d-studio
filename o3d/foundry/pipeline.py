"""Pure-Python asset foundry pipeline: backend registry, normalization, UV unwrap, compression.

Invariants:
  * No ``bpy`` usage anywhere (Blender work goes through :mod:`o3d.core.blender_runner`).
  * No hardcoded drive letters or usernames: all tool paths resolve from
    :func:`o3d.config.get_config` or ``shutil.which``.
  * Optional dependencies (``trimesh``, ``xatlas``) are imported lazily.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

__all__ = [
    "AI3D_BACKENDS",
    "COMMERCIAL_BACKENDS",
    "FoundryError",
    "available_backends",
    "compress_glb_gltfpack",
    "foundry_status",
    "generate_asset",
    "normalize_mesh_trimesh",
    "unwrap_uv_xatlas",
]

GLB_SUFFIXES: frozenset[str] = frozenset({".glb", ".gltf"})
MESH_SUFFIXES: frozenset[str] = frozenset(
    {".glb", ".gltf", ".obj", ".stl", ".ply", ".off", ".fbx", ".usd", ".usda", ".usdc"}
)


class FoundryError(RuntimeError):
    """Raised when a foundry operation cannot complete."""

    error_code = "FOUNDRY_ERROR"

    def __init__(self, message: str, *, hint: str | None = None, error_code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        if error_code:
            self.error_code = error_code

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": False, "error": self.error_code, "message": self.message}
        if self.hint:
            payload["hint"] = self.hint
        return payload


@dataclass(frozen=True, slots=True)
class BackendSpec:
    """Descriptor for an AI-3D generation backend."""

    name: str
    kind: str  # "local" | "remote" | "procedural"
    module: str | None = None
    env_keys: tuple[str, ...] = ()
    implements: bool = True
    help: str = ""

    def missing_env(self) -> list[str]:
        return [key for key in self.env_keys if not os.environ.get(key, "").strip()]

    def is_available(self) -> bool:
        if not self.implements:
            return False
        if self.env_keys and self.missing_env():
            return False
        if self.module:
            if self.name == "hunyuan3d":
                try:
                    from o3d.config import get_config
                    from o3d.engines.registry import discover_ai3d_python

                    if discover_ai3d_python(get_config(probe_blender=False))["found"]:
                        return True
                except Exception:
                    pass
            import importlib.util

            return importlib.util.find_spec(self.module) is not None
        return True

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "available": self.is_available(),
            "implemented": self.implements,
            "help": self.help,
        }
        if self.module:
            payload["module"] = self.module
        if self.env_keys:
            payload["env_keys"] = list(self.env_keys)
            payload["missing_env"] = self.missing_env()
        return payload


AI3D_BACKENDS: dict[str, BackendSpec] = {
    spec.name: spec
    for spec in (
        BackendSpec(
            "partcrafter",
            "local",
            module="partcrafter",
            help="Structured part-level 3D generation producing seam-separated movable sub-parts.",
        ),
        BackendSpec(
            "triposg",
            "remote",
            module="triposg",
            help="TripoSG diffusion-to-mesh backend (image or text conditioning).",
        ),
        BackendSpec(
            "hunyuan3d",
            "local",
            module="hunyuan3d",
            help="Tencent Hunyuan3D shape/texture generation backend.",
        ),
        BackendSpec(
            "trellis",
            "local",
            module="trellis",
            help="Microsoft TRELLIS structured-latent 3D asset generation backend.",
        ),
        BackendSpec(
            "procedural_fallback",
            "procedural",
            implements=True,
            help="Deterministic parametric primitive generator; always available offline.",
        ),
    )
}

COMMERCIAL_BACKENDS: dict[str, BackendSpec] = {
    spec.name: spec
    for spec in (
        BackendSpec("meshy", "remote", env_keys=("MESHY_API_KEY",), help="Meshy hosted text/image-to-3D API slot."),
        BackendSpec("rodin", "remote", env_keys=("RODIN_API_KEY",), help="Rodin (Hyper3D) hosted API slot."),
        BackendSpec("tripo", "remote", env_keys=("TRIPO_API_KEY",), help="Tripo3D hosted API slot."),
    )
}


def _registry() -> dict[str, BackendSpec]:
    return {**AI3D_BACKENDS, **COMMERCIAL_BACKENDS}


def _get_backend(name: str) -> BackendSpec:
    spec = _registry().get(name)
    if spec is None:
        raise FoundryError(
            f"Unknown AI-3D backend '{name}'. Known: {', '.join(sorted(_registry()))}",
            error_code="FOUNDRY_UNKNOWN_BACKEND",
        )
    return spec


def available_backends() -> list[str]:
    """Names of backends that can actually run right now (dependency/env satisfied)."""
    return [name for name, spec in _registry().items() if spec.is_available()]


def _probe_deps() -> dict[str, Any]:
    import importlib.util

    deps: dict[str, Any] = {}
    for mod in ("trimesh", "numpy", "xatlas", "pxr", "manifold3d"):
        deps[mod] = importlib.util.find_spec(mod) is not None
    return deps


def _find_tool(name: str) -> Path | None:
    """Resolve a portable tool binary via the O3D bin_dir, then PATH. Never hardcoded."""
    suffixes = [".exe", ".cmd", ".bat", ""] if sys.platform == "win32" else [""]
    try:
        from o3d.config import get_config

        bin_dir = Path(get_config(probe_blender=False).bin_dir)
    except Exception:
        bin_dir = None
    if bin_dir is not None:
        for suffix in suffixes:
            cand = bin_dir / f"{name}{suffix}"
            if cand.is_file():
                return cand
    found = shutil.which(name)
    return Path(found) if found else None


def find_tool(name: str) -> Path | None:
    """Public alias used by the CLI/MCP surfaces."""
    return _find_tool(name)


def foundry_status() -> dict[str, Any]:
    """Report backend availability, optional dependency presence, and portable tools."""
    deps = _probe_deps()
    return {
        "ok": True,
        "backends": {name: spec.to_dict() for name, spec in _registry().items()},
        "available_backends": available_backends(),
        "dependencies": deps,
        "tools": {
            "gltfpack": str(_find_tool("gltfpack") or ""),
            "bridges_dir": str(_resolve_bridge_dir()),
        },
        "uv_overlap_policy": "xatlas non-overlapping charts (target 0.0%)",
    }


def _resolve_bridge_dir() -> Path:
    try:
        from o3d.config import get_config

        return Path(get_config(probe_blender=False).repo_root) / "bridges" / "blender"
    except Exception:
        return Path(__file__).resolve().parents[2] / "bridges" / "blender"


# --------------------------------------------------------------------------------------
# Generation
# --------------------------------------------------------------------------------------


def _procedural_mesh(params: dict[str, Any]):
    import numpy as np
    import trimesh

    primitive = str(params.get("primitive", "box")).lower()
    dims = [float(v) for v in params.get("dimensions", (1.0, 1.0, 1.0))[:3]]
    dims += [1.0] * (3 - len(dims))
    if primitive == "sphere":
        mesh = trimesh.creation.icosphere(subdivisions=int(params.get("subdivisions", 2)), radius=dims[0] / 2.0)
    elif primitive == "cylinder":
        mesh = trimesh.creation.cylinder(radius=dims[0] / 2.0, height=dims[1], sections=48)
    else:
        mesh = trimesh.creation.box(extents=dims)
    mesh.apply_translation(-np.asarray(mesh.centroid, dtype=float))
    return mesh


def generate_asset(
    prompt: str,
    out_path: str | Path,
    *,
    backend: str = "procedural_fallback",
    target_height_m: float | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate (or fall back to procedural) a mesh and write it to ``out_path``.

    Commercial backends never hard-fail when credentials are missing: the result records a
    structured ``skipped`` entry and the pipeline degrades to ``procedural_fallback``.
    """
    spec = _get_backend(backend)
    params = dict(params or {})
    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)

    notes: list[str] = []
    resolved_backend = backend
    if not spec.is_available():
        reason = (
            f"missing env {spec.missing_env()}"
            if spec.env_keys and spec.missing_env()
            else ("backend not implemented in this release" if not spec.implements else "module not installed")
        )
        notes.append(f"{backend} unavailable ({reason}); using procedural_fallback")
        resolved_backend = "procedural_fallback"
        spec = AI3D_BACKENDS["procedural_fallback"]

    if resolved_backend == "hunyuan3d" and params.get("input_image"):
        from o3d.engines.runners import run_hunyuan3d_shape

        hy_res = run_hunyuan3d_shape(
            params["input_image"],
            target,
            steps=int(params.get("steps", 20)),
            octree_resolution=int(params.get("octree_resolution", 256)),
            seed=int(params.get("seed", 42)),
            remove_bg=bool(params.get("remove_bg", True)),
        )
        notes.append(f"hunyuan3d-2mini generated {hy_res.get('vertices')}v/{hy_res.get('faces')}f on {hy_res.get('device')}")
    else:
        if resolved_backend == "hunyuan3d" and not params.get("input_image"):
            notes.append("hunyuan3d requires params['input_image']; falling back to procedural_fallback")
            resolved_backend = "procedural_fallback"
            spec = AI3D_BACKENDS["procedural_fallback"]
        mesh = _procedural_mesh({"dimensions": params.get("dimensions", (1.0, 1.0, 1.0)), **params})
        mesh.export(str(target))
        notes.append(f"procedural primitive={params.get('primitive', 'box')}")

    norm: dict[str, Any] | None = None
    if target_height_m:
        norm = normalize_mesh_trimesh(target, target, target_height_m=target_height_m)
        notes.append(f"normalized to {target_height_m} m")

    return {
        "ok": True,
        "requested_backend": backend,
        "resolved_backend": resolved_backend,
        "backend_kind": spec.kind,
        "prompt": prompt,
        "out_path": str(target),
        "size_bytes": target.stat().st_size if target.is_file() else 0,
        "normalize": norm,
        "notes": notes,
    }


# --------------------------------------------------------------------------------------
# Normalization
# --------------------------------------------------------------------------------------


def _rotation_x_deg(deg: float):
    import numpy as np

    rad = np.deg2rad(deg)
    c, s = float(np.cos(rad)), float(np.sin(rad))
    mat = np.eye(4, dtype=float)
    mat[1, 1], mat[1, 2] = c, -s
    mat[2, 1], mat[2, 2] = s, c
    return mat


def _source_is_y_up(path: Path, source_up: str) -> bool:
    if source_up == "y":
        return True
    if source_up == "z":
        return False
    return path.suffix.lower() in GLB_SUFFIXES  # glTF spec mandates Y-up


def _pca_axes(vertices):
    import numpy as np

    pts = np.asarray(vertices, dtype=float)
    if pts.shape[0] < 3:
        return np.eye(3), np.zeros(3), np.zeros(3)
    centered = pts - pts.mean(axis=0)
    cov = np.cov(centered, rowvar=False)
    evals, evecs = np.linalg.eigh(cov)
    order = np.argsort(evals)[::-1]
    evals, evecs = evals[order], evecs[:, order]
    for idx in range(3):  # deterministic right-handed basis
        if evecs[0, idx] < 0:
            evecs[:, idx] = -evecs[:, idx]
    proj = centered @ evecs
    extents = proj.max(axis=0) - proj.min(axis=0)
    return evecs, extents, proj.min(axis=0)


def _hinge_pivots(mesh, obb_axes, elongation_threshold: float = 1.8) -> list[dict[str, Any]]:
    """Detect movable sub-parts and emit hinge pivots (axis + world pivot point)."""
    import numpy as np

    parts = list(mesh.split(only_watertight=False)) if len(getattr(mesh, "geometry", {}) or {}) == 0 else []
    if not parts:
        parts = [mesh]
    if len(parts) < 2:
        return []
    hinges: list[dict[str, Any]] = []
    for idx, part in enumerate(parts):
        axes, extents, _ = _pca_axes(part.vertices)
        order = np.argsort(extents)[::-1]
        if extents[order[0]] <= 0 or extents[order[1]] <= 0:
            continue
        elongation = float(extents[order[0]] / max(extents[order[1]], 1e-9))
        if elongation < elongation_threshold:
            continue
        hinge_axis = axes[:, order[2]]
        center = np.asarray(part.bounds, dtype=float).mean(axis=0)
        reach = float(extents[order[0]]) / 2.0
        pivot = center - hinge_axis * reach
        hinges.append(
            {
                "part_index": idx,
                "part_name": f"part_{idx:02d}",
                "hinge_type": "revolute",
                "axis": [round(float(v), 6) for v in hinge_axis],
                "pivot": [round(float(v), 6) for v in pivot],
                "center": [round(float(v), 6) for v in center],
                "elongation_ratio": round(elongation, 4),
                "extents_m": [round(float(v), 6) for v in extents],
                "obb_axes": [[round(float(v), 6) for v in axes[:, i]] for i in range(3)],
                "tessellation": {"vertices": int(len(part.vertices)), "faces": int(len(part.faces))},
            }
        )
    return hinges


def normalize_mesh_trimesh(
    in_path: str | Path,
    out_path: str | Path,
    target_height_m: float | None = None,
    *,
    source_up: str = "auto",
    pivot_json: str | Path | None = None,
) -> dict[str, Any]:
    """Normalize a mesh: Y-up -> Z-up, metric height scaling, OBB PCA axes, hinge pivots."""
    try:
        import numpy as np
        import trimesh
    except ImportError as exc:  # pragma: no cover - optional extra
        raise FoundryError(
            "normalize_mesh_trimesh requires trimesh + numpy",
            hint="pip install 'omni3d-studio[mesh]'",
            error_code="FOUNDRY_MISSING_DEP",
        ) from exc

    src = Path(in_path).expanduser().resolve()
    dst = Path(out_path).expanduser().resolve()
    if not src.is_file():
        raise FoundryError(f"Input mesh not found: {src}", error_code="FOUNDRY_INPUT_MISSING")
    dst.parent.mkdir(parents=True, exist_ok=True)

    loaded = trimesh.load(str(src), force="scene", process=False)
    scene = loaded if isinstance(loaded, trimesh.Scene) else trimesh.Scene(loaded)
    if not scene.geometry:
        raise FoundryError(f"No geometry loaded from {src}", error_code="FOUNDRY_EMPTY_MESH")
    mesh = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)

    y_up = _source_is_y_up(src, source_up)
    if y_up:
        mesh.apply_transform(_rotation_x_deg(90.0))

    verts = np.asarray(mesh.vertices, dtype=float)
    cur_height = float(verts[:, 2].max() - verts[:, 2].min()) if verts.size else 0.0
    scale = 1.0
    if target_height_m and cur_height > 1e-9:
        scale = float(target_height_m) / cur_height
        mesh.apply_scale(scale)
        mesh.apply_translation([0.0, 0.0, 0.0])

    axes, extents, _ = _pca_axes(mesh.vertices)
    hinges = _hinge_pivots(mesh, axes)

    piv_path = Path(pivot_json).expanduser().resolve() if pivot_json else dst.with_suffix(".hinges.json")
    piv_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": str(src),
        "up_axis": "Z",
        "scale_applied": round(scale, 9),
        "target_height_m": target_height_m,
        "final_height_m": round(float(np.ptp(np.asarray(mesh.vertices)[:, 2])), 6),
        "obb_pca": {
            "axes": [[round(float(v), 6) for v in axes[:, i]] for i in range(3)],
            "extents_m": [round(float(v), 6) for v in extents],
        },
        "hinges": hinges,
    }
    piv_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    mesh.export(str(dst))

    return {
        "ok": True,
        "in_path": str(src),
        "out_path": str(dst),
        "source_up_axis": "Y" if y_up else "Z",
        "up_axis": "Z",
        "scale_applied": round(scale, 9),
        "target_height_m": target_height_m,
        "final_height_m": payload["final_height_m"],
        "obb_extents_m": payload["obb_pca"]["extents_m"],
        "hinge_count": len(hinges),
        "pivot_json": str(piv_path),
        "vertices": int(len(mesh.vertices)),
        "triangles": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
    }


# --------------------------------------------------------------------------------------
# UV unwrap
# --------------------------------------------------------------------------------------

_OVERLAP_RES = 512
_OVERLAP_FACE_CAP = 20000


def _uv_island_count(faces) -> int:
    import numpy as np

    arr = np.asarray(faces, dtype=np.int64)
    parent = list(range(len(arr)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    owner: dict[int, int] = {}
    for face_idx, face in enumerate(arr):
        for vert in face.tolist():
            prev = owner.setdefault(vert, face_idx)
            if prev != face_idx:
                union(prev, face_idx)
    return len({find(i) for i in range(len(arr))})


def _uv_overlap_pct(uvs, faces, res: int = _OVERLAP_RES) -> float:
    """Rasterize UV triangles; percentage of covered cells owned by >1 triangle."""
    import numpy as np

    tri_uv = np.asarray(uvs, dtype=float)[np.asarray(faces, dtype=np.int64)]
    if tri_uv.size == 0:
        return 0.0
    lo = np.nanmin(tri_uv.reshape(-1, 2), axis=0)
    hi = np.nanmax(tri_uv.reshape(-1, 2), axis=0)
    span = np.where((hi - lo) < 1e-12, 1.0, hi - lo)
    norm = (tri_uv - lo) / span
    if len(norm) > _OVERLAP_FACE_CAP:
        keep = np.linspace(0, len(norm) - 1, _OVERLAP_FACE_CAP).astype(int)
        norm = norm[keep]

    counters = np.zeros((res, res), dtype=np.int32)
    for tri in norm:
        a, b, c = tri
        x_min = max(int(np.floor(min(a[0], b[0], c[0]) * (res - 1))), 0)
        x_max = min(int(np.ceil(max(a[0], b[0], c[0]) * (res - 1))), res - 1)
        y_min = max(int(np.floor(min(a[1], b[1], c[1]) * (res - 1))), 0)
        y_max = min(int(np.ceil(max(a[1], b[1], c[1]) * (res - 1))), res - 1)
        if x_max < x_min or y_max < y_min:
            continue
        xs = np.linspace(x_min, x_max, x_max - x_min + 1) / (res - 1)
        ys = np.linspace(y_min, y_max, y_max - y_min + 1) / (res - 1)
        gx, gy = np.meshgrid(xs, ys)

        def edge(p0, p1) -> Any:
            return (gx - p0[0]) * (p1[1] - p0[1]) - (gy - p0[1]) * (p1[0] - p0[0])

        d1, d2, d3 = edge(a, b), edge(b, c), edge(c, a)
        inside = ((d1 >= 0) & (d2 >= 0) & (d3 >= 0)) | ((d1 <= 0) & (d2 <= 0) & (d3 <= 0))
        counters[y_min : y_max + 1, x_min : x_max + 1] += inside.astype(np.int32)

    covered = int(np.count_nonzero(counters))
    if covered == 0:
        return 0.0
    overlapped = int(np.count_nonzero(counters > 1))
    return round(overlapped * 100.0 / covered, 4)


def unwrap_uv_xatlas(
    mesh_path: str | Path,
    out_obj_or_glb: str | Path,
    margin_px: int = 8,
    *,
    resolution: int = _OVERLAP_RES,
) -> dict[str, Any]:
    """Unwrap UVs with xatlas and write an OBJ or GLB; report chart/overlap statistics."""
    try:
        import numpy as np
        import trimesh
        import xatlas
    except ImportError as exc:  # pragma: no cover - optional extra
        raise FoundryError(
            "unwrap_uv_xatlas requires trimesh + numpy + xatlas",
            hint="pip install 'omni3d-studio[mesh]'",
            error_code="FOUNDRY_MISSING_DEP",
        ) from exc

    src = Path(mesh_path).expanduser().resolve()
    dst = Path(out_obj_or_glb).expanduser().resolve()
    if not src.is_file():
        raise FoundryError(f"Input mesh not found: {src}", error_code="FOUNDRY_INPUT_MISSING")
    suffix = dst.suffix.lower()
    if suffix not in {".obj", ".glb", ".gltf"}:
        raise FoundryError(
            f"UV output must be .obj/.glb/.gltf, got '{suffix or dst.name}'",
            error_code="FOUNDRY_BAD_OUTPUT",
        )
    dst.parent.mkdir(parents=True, exist_ok=True)

    mesh = trimesh.load(str(src), force="mesh", process=False)
    if isinstance(mesh, trimesh.Scene):
        mesh = mesh.dump(concatenate=True)
    vertices = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.uint32)

    vmapping, indices, uvs = xatlas.parametrize(vertices, faces)
    remapped = np.asarray(vertices, dtype=np.float64)[np.asarray(vmapping, dtype=np.int64)]
    new_faces = np.asarray(indices, dtype=np.int64)
    uv_arr = np.asarray(uvs, dtype=np.float64)

    unwrapped = trimesh.Trimesh(vertices=remapped, faces=new_faces, process=False)
    unwrapped.visual = trimesh.visual.TextureVisuals(uv=uv_arr)

    margin = max(int(margin_px), 0)
    if margin:
        lo = uv_arr.min(axis=0)
        hi = uv_arr.max(axis=0)
        span = np.where((hi - lo) < 1e-12, 1.0, hi - lo)
        pad = margin / float(max(resolution, 1))
        uv_arr = lo + (uv_arr - lo) * (1.0 - 2.0 * pad)
        uv_arr = np.clip(uv_arr, 0.0, 1.0)
        unwrapped.visual = trimesh.visual.TextureVisuals(uv=uv_arr)

    unwrapped.export(str(dst))

    overlap = _uv_overlap_pct(uv_arr, new_faces, res=resolution)
    charts = _uv_island_count(new_faces)
    return {
        "ok": True,
        "mesh_path": str(src),
        "out_path": str(dst),
        "margin_px": margin,
        "uv_overlap_pct": overlap,
        "chart_count": int(charts),
        "vertex_count": int(len(remapped)),
        "triangle_count": int(len(new_faces)),
        "uv_count": int(len(uv_arr)),
        "uv_bounds": [[round(float(v), 6) for v in uv_arr.min(axis=0)], [round(float(v), 6) for v in uv_arr.max(axis=0)]],
        "size_bytes": dst.stat().st_size if dst.is_file() else 0,
        "passes_overlap_gate": overlap <= 0.01,
    }


# --------------------------------------------------------------------------------------
# GLB compression
# --------------------------------------------------------------------------------------


def compress_glb_gltfpack(in_glb: str | Path, out_glb: str | Path | None = None, *, aggressive: bool = True) -> dict[str, Any]:
    """Compress a GLB with ``gltfpack`` (Meshopt + quantization), returning size deltas."""
    src = Path(in_glb).expanduser().resolve()
    dst = Path(out_glb).expanduser().resolve() if out_glb else src.with_name(f"{src.stem}.packed{src.suffix}")
    if not src.is_file():
        raise FoundryError(f"Input GLB not found: {src}", error_code="FOUNDRY_INPUT_MISSING")
    if src.suffix.lower() not in GLB_SUFFIXES:
        raise FoundryError(f"gltfpack expects .glb/.gltf input, got '{src.suffix}'", error_code="FOUNDRY_BAD_INPUT")

    tool = _find_tool("gltfpack")
    if tool is None:
        raise FoundryError(
            "gltfpack not found",
            hint="Run `o3d setup` or place gltfpack in the configured bin_dir / PATH.",
            error_code="FOUNDRY_TOOL_MISSING",
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(tool), "-i", str(src), "-o", str(dst)]
    if aggressive:
        cmd.extend(["-cc", "-tc", "-si", "1.0"])

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
    if proc.returncode != 0 or not dst.is_file():
        raise FoundryError(
            f"gltfpack failed (rc={proc.returncode}): {(proc.stderr or proc.stdout or '').strip()[:400]}",
            error_code="FOUNDRY_TOOL_FAILED",
        )

    before, after = src.stat().st_size, dst.stat().st_size
    return {
        "ok": True,
        "in_glb": str(src),
        "out_glb": str(dst),
        "gltfpack": str(tool),
        "bytes_before": before,
        "bytes_after": after,
        "reduction_pct": round((1.0 - after / before) * 100.0, 2) if before else 0.0,
        "flags": cmd[4:],
    }
