"""CLI subcommand registration for `o3d export`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

TARGETS: tuple[str, ...] = ("usd", "usda", "usdc", "glb", "gltf", "fbx", "stl", "obj", "ply", "step")
BLEND_SUFFIXES: frozenset[str] = frozenset({".blend"})
EXPORT_BRIDGE = Path("bridges") / "blender" / "export_pipeline.py"
TARGET_SUFFIX: dict[str, str] = {
    "usd": ".usdc",
    "usda": ".usda",
    "usdc": ".usdc",
    "glb": ".glb",
    "gltf": ".gltf",
    "fbx": ".fbx",
    "stl": ".stl",
    "obj": ".obj",
    "ply": ".ply",
    "step": ".step",
}


class ExportError(RuntimeError):
    """Raised when an export cannot complete for a given target."""

    def __init__(self, message: str, *, hint: str | None = None, error_code: str = "EXPORT_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.error_code = error_code

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": False, "error": self.error_code, "message": self.message}
        if self.hint:
            payload["hint"] = self.hint
        return payload


def _load_mesh(path: Path):
    try:
        import trimesh
    except ImportError as exc:  # pragma: no cover - optional extra
        raise ExportError(
            "Mesh export requires trimesh",
            hint="pip install 'omni3d-studio[mesh]'",
            error_code="EXPORT_MISSING_DEP",
        ) from exc
    loaded = trimesh.load(str(path), force="scene", process=False)
    if isinstance(loaded, trimesh.Scene):
        if not loaded.geometry:
            raise ExportError(f"No geometry loaded from {path}", error_code="EXPORT_EMPTY_MESH")
        return loaded
    return trimesh.Scene(loaded)


def _export_usd(scene, out_path: Path) -> dict[str, Any]:
    try:
        from pxr import Usd, UsdGeom, Vt
    except ImportError as exc:  # pragma: no cover - optional extra
        raise ExportError(
            "USD export requires usd-core",
            hint="pip install 'omni3d-studio[usd]'",
            error_code="EXPORT_MISSING_DEP",
        ) from exc
    import numpy as np

    stage = Usd.Stage.CreateNew(str(out_path))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(root.GetPrim())
    prim_count = 0
    for name, geom in scene.geometry.items():
        mesh_prim = UsdGeom.Mesh.Define(stage, f"/World/{name}")
        mesh_prim.CreatePointsAttr(Vt.Vec3fArray([tuple(map(float, v)) for v in np.asarray(geom.vertices)]))
        mesh_prim.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(geom.faces)))
        mesh_prim.CreateFaceVertexIndicesAttr(Vt.IntArray([int(i) for face in geom.faces for i in face]))
        prim_count += 1
    stage.GetRootLayer().Save()
    return {"prims": prim_count, "up_axis": "Z"}


def _export_glb(scene, out_path: Path, compress: bool) -> dict[str, Any]:
    scene.export(str(out_path))
    info: dict[str, Any] = {"bytes": out_path.stat().st_size}
    if compress and out_path.suffix.lower() in {".glb", ".gltf"}:
        from o3d.foundry.pipeline import FoundryError, compress_glb_gltfpack

        try:
            packed = compress_glb_gltfpack(out_path)
            info["compressed"] = packed
            info["path"] = packed["out_glb"]
        except FoundryError as exc:
            info["compression_skipped"] = exc.to_dict()
    return info


def _export_mesh_target(scene, target: str, out_path: Path, compress: bool) -> dict[str, Any]:
    if target in {"usd", "usda", "usdc"}:
        return _export_usd(scene, out_path)
    if target in {"glb", "gltf"}:
        return _export_glb(scene, out_path, compress)
    scene.export(str(out_path))
    return {"bytes": out_path.stat().st_size}


def _export_blend(
    src: Path,
    targets: list[str],
    out_dir: Path,
    *,
    compress: bool,
    json_mode: bool,
) -> dict[str, Any]:
    """Delegate `.blend` exports to an isolated Blender subprocess job."""
    from o3d.config import get_config

    bridge = Path(get_config(probe_blender=False).repo_root) / EXPORT_BRIDGE
    if not bridge.is_file():
        raise ExportError(
            f"Blender export bridge not found: {bridge}",
            hint="Install the bridges/blender stage, or export a mesh format instead.",
            error_code="EXPORT_BRIDGE_MISSING",
        )
    from o3d.core.blender_runner import run_blender_job

    return run_blender_job(
        bridge,
        "export_pipeline",
        params={"targets": targets, "out_dir": str(out_dir), "compress": bool(compress)},
        scene_path=src,
        output_dir=out_dir,
        label="export:pipeline",
    )


def export_paths(
    src: str | Path,
    targets: list[str] | tuple[str, ...],
    out_dir: str | Path,
    *,
    compress: bool = False,
    json_mode: bool = False,
) -> dict[str, Any]:
    """Export ``src`` (.blend scene or mesh) into every requested target format."""
    source = Path(src).expanduser().resolve()
    if not source.exists():
        raise ExportError(f"Input not found: {source}", error_code="EXPORT_INPUT_MISSING")

    wanted: list[str] = []
    for raw in targets:
        tgt = str(raw).strip().lower()
        if tgt not in TARGETS:
            raise ExportError(
                f"Unsupported export target '{raw}'. Supported: {', '.join(TARGETS)}",
                error_code="EXPORT_UNKNOWN_TARGET",
            )
        if tgt not in wanted:
            wanted.append(tgt)
    if not wanted:
        raise ExportError("No export targets requested", error_code="EXPORT_NO_TARGETS")

    dest = Path(out_dir).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)

    if source.suffix.lower() in BLEND_SUFFIXES:
        result = _export_blend(source, wanted, dest, compress=compress, json_mode=json_mode)
        result.setdefault("ok", True)
        result.update({"source": str(source), "out_dir": str(dest), "targets": wanted, "mode": "blender"})
        return result

    scene = _load_mesh(source)
    stem = source.stem
    artifacts: dict[str, Any] = {}
    warnings: list[str] = []
    for tgt in wanted:
        out_path = dest / f"{stem}{TARGET_SUFFIX[tgt]}"
        try:
            artifacts[tgt] = {"path": str(out_path), **_export_mesh_target(scene, tgt, out_path, compress)}
        except ExportError as exc:
            warnings.append(f"{tgt}: {exc.message}")
            artifacts[tgt] = {"path": str(out_path), "error": exc.to_dict()}
        except Exception as exc:  # keep going across targets
            warnings.append(f"{tgt}: {exc}")
            artifacts[tgt] = {"path": str(out_path), "error": {"ok": False, "message": str(exc)}}

    ok = any("error" not in entry for entry in artifacts.values())
    return {
        "ok": ok,
        "mode": "mesh",
        "source": str(source),
        "out_dir": str(dest),
        "targets": wanted,
        "artifacts": artifacts,
        "warnings": warnings,
    }


def _cmd_export(args: argparse.Namespace) -> int:
    targets = [t for t in str(args.targets).split(",") if t.strip()]
    try:
        result = export_paths(args.input, targets, args.out, compress=args.compress, json_mode=args.json)
    except ExportError as exc:
        payload = exc.to_dict()
        print(json.dumps(payload, indent=2) if args.json else f"Error: {exc.message}")
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        mode = result.get("mode", "mesh")
        print(f"Exported {result['source']} -> {result['out_dir']} ({mode})")
        artifacts = result.get("artifacts", {})
        if artifacts:
            for tgt, entry in artifacts.items():
                if "error" in entry:
                    print(f"  [fail] {tgt:<6} {entry.get('error', {}).get('message', '')}")
                else:
                    print(f"  [ok]   {tgt:<6} {entry.get('path')}")
        else:
            print(f"  {json.dumps(result.get('artifacts', result))}")
        for warning in result.get("warnings", []):
            print(f"  warn: {warning}")
    return 0 if result.get("ok") else 2


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "export",
        help="Export a .blend scene or mesh to USD/GLB/FBX/STL/OBJ/PLY/STEP packages",
    )
    parser.add_argument("input", help="Input .blend scene or mesh file")
    parser.add_argument("--targets", default="glb", help=f"Comma-separated targets: {', '.join(TARGETS)}")
    parser.add_argument("--out", required=True, help="Output directory")
    parser.add_argument("--compress", action="store_true", help="Compress GLB output with gltfpack")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(func=_cmd_export)
    return parser
