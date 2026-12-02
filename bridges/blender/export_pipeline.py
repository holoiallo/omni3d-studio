"""Omni3D M2 asset exporter -- Blender 4.2 - 5.3+ bridge.

op = "export_assets"

Job payload (``job.json`` after ``--``)::

    {
      "output_dir": "<abs dir>",
      "scene_path": "<abs .blend>",          # optional if a scene is already open
      "params": {
        "targets": ["blend", "usd", "glb", "fbx", "stl"],
        "stem": "asset",                     # output basename
        "selection_only": false              # export only selected objects
      }
    }

Writes an atomic ``result.json`` containing every exported path plus its byte size.
No drive letters or absolute path literals: everything is derived from the job payload.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402
from _compat import (  # noqa: E402
    BLENDER_VERSION,
    set_eevee_engine,
    setup_compositor,
    set_multilayer_exr,
    ensure_material_node_tree,
    set_principled_socket,
    enable_addon_safe,
    load_job_from_argv,
    write_result_atomic,
)

OP = "export_assets"
DEFAULT_TARGETS = ["blend", "usd", "glb", "fbx", "stl"]
ERRORS: dict[str, str] = {}
WARNINGS: dict[str, str] = {}


def _err(key: str, exc: BaseException) -> None:
    ERRORS[key] = f"{type(exc).__name__}: {exc}"
    print(f"[o3d:{OP}] {key} -> {ERRORS[key]}")


def _warn(key: str, exc: BaseException | str) -> None:
    WARNINGS[key] = str(exc)
    print(f"[o3d:{OP}] (warn) {key} -> {WARNINGS[key]}")


def _try_ops(op_callables: list) -> None:
    """Call the first operator signature that exists / succeeds."""
    last: Exception | None = None
    for call in op_callables:
        try:
            call()
            return
        except TypeError as exc:
            last = exc
        except AttributeError as exc:
            last = exc
    if last is not None:
        raise last


def _export_blend(path: Path) -> None:
    bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)


def _export_usd(path: Path, selection_only: bool) -> None:
    def call_full() -> None:
        bpy.ops.wm.usd_export(
            filepath=str(path),
            export_materials=True,
            export_normals=True,
            export_uvs=True,
            export_textures_mode="NEW",
            use_selection=selection_only,
        )

    def call_minimal() -> None:
        bpy.ops.wm.usd_export(filepath=str(path))

    _try_ops([call_full, call_minimal])


def _export_glb(path: Path, selection_only: bool) -> None:
    enable_addon_safe("io_scene_gltf2")

    def call_full() -> None:
        bpy.ops.export_scene.gltf(
            filepath=str(path),
            export_format="GLB",
            export_yup=True,
            use_selection=selection_only,
            export_apply=True,
            export_materials="EXPORT",
        )

    def call_minimal() -> None:
        bpy.ops.export_scene.gltf(
            filepath=str(path), export_format="GLB", export_yup=True
        )

    _try_ops([call_full, call_minimal])


def _export_fbx(path: Path, selection_only: bool) -> None:
    enable_addon_safe("io_scene_fbx")

    def call_full() -> None:
        bpy.ops.export_scene.fbx(
            filepath=str(path),
            use_selection=selection_only,
            apply_scale_options="FBX_SCALE_ALL",
            bake_anim=True,
            path_mode="COPY",
            embed_textures=False,
        )

    def call_minimal() -> None:
        bpy.ops.export_scene.fbx(filepath=str(path))

    _try_ops([call_full, call_minimal])


def _export_stl(path: Path, selection_only: bool) -> None:
    def call_wm() -> None:
        if not hasattr(bpy.ops.wm, "stl_export"):
            raise AttributeError("bpy.ops.wm.stl_export unavailable")
        bpy.ops.wm.stl_export(
            filepath=str(path), export_selected_objects=selection_only, apply_modifiers=True
        )

    def call_wm_minimal() -> None:
        if not hasattr(bpy.ops.wm, "stl_export"):
            raise AttributeError("bpy.ops.wm.stl_export unavailable")
        bpy.ops.wm.stl_export(filepath=str(path))

    def call_legacy() -> None:
        if not hasattr(bpy.ops.export_mesh, "stl"):
            raise AttributeError("bpy.ops.export_mesh.stl unavailable")
        bpy.ops.export_mesh.stl(
            filepath=str(path), use_selection=selection_only, apply_modifiers=True
        )

    def call_legacy_minimal() -> None:
        if not hasattr(bpy.ops.export_mesh, "stl"):
            raise AttributeError("bpy.ops.export_mesh.stl unavailable")
        bpy.ops.export_mesh.stl(filepath=str(path))

    try:
        _try_ops([call_wm, call_wm_minimal, call_legacy, call_legacy_minimal])
    except Exception as exc:
        _warn("stl_operator", exc)
        raise


EXPORTERS = {
    "blend": lambda p, sel: _export_blend(p),
    "usd": _export_usd,
    "usda": _export_usd,
    "usdc": _export_usd,
    "glb": _export_glb,
    "gltf": _export_glb,
    "fbx": _export_fbx,
    "stl": _export_stl,
}


def _record(kind: str, path: Path) -> dict:
    if not path.is_file():
        raise RuntimeError(f"{kind} exporter did not create {path.name}")
    size = path.stat().st_size
    if size <= 0:
        raise RuntimeError(f"{kind} exporter produced a zero-byte file")
    return {"path": str(path), "kind": kind, "bytes": size}


def run() -> dict:
    job = load_job_from_argv()
    params = job.get("params", {}) or {}
    output_dir = Path(job["output_dir"]).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    raw_scene = job.get("scene_path") or params.get("scene_path")
    scene_path: Path | None = None
    if raw_scene:
        scene_path = Path(raw_scene).resolve()
        if not scene_path.is_file():
            raise FileNotFoundError(f"scene_path not found: {scene_path}")
        bpy.ops.wm.open_mainfile(filepath=str(scene_path))

    if not bpy.data.objects:
        raise RuntimeError(
            "export_assets requires a valid scene_path or a non-empty open scene"
        )

    set_eevee_engine(bpy.context.scene)
    try:
        setup_compositor(bpy.context.scene)
    except Exception as exc:
        _warn("compositor", exc)
    if hasattr(bpy.context.scene.render, "image_settings"):
        try:
            set_multilayer_exr(bpy.context.scene.render.image_settings)
        except Exception as exc:
            _warn("multilayer_exr", exc)

    selection_only = bool(params.get("selection_only", False))
    raw_targets = params.get("targets", DEFAULT_TARGETS)
    if isinstance(raw_targets, str):
        raw_targets = [raw_targets]
    targets: list[str] = []
    for item in raw_targets:
        kind = str(item).lower().lstrip(".")
        if kind and kind not in targets:
            targets.append(kind)

    stem = str(params.get("stem") or (scene_path.stem if scene_path else "asset"))
    exported: dict[str, dict] = {}

    for kind in targets:
        exporter = EXPORTERS.get(kind)
        if exporter is None:
            _err(f"export_{kind}", ValueError(f"Unsupported export target: {kind}"))
            continue
        path = output_dir / f"{stem}.{kind}"
        try:
            exporter(path, selection_only)
            exported[kind] = _record(kind, path)
        except Exception as exc:
            _err(f"export_{kind}", exc)

    artifacts = [entry["path"] for entry in exported.values()]
    total_bytes = sum(int(entry["bytes"]) for entry in exported.values())

    result = {
        "ok": bool(exported) and not ERRORS,
        "op": OP,
        "blender_version": list(BLENDER_VERSION),
        "scene_path": str(scene_path) if scene_path else (bpy.data.filepath or None),
        "output_dir": str(output_dir),
        "targets": targets,
        "exported": exported,
        "artifacts": artifacts,
        "total_bytes": total_bytes,
        "selection_only": selection_only,
        "object_count": len(bpy.data.objects),
        "warnings": WARNINGS,
        "errors": ERRORS,
        "metrics": {
            "exported_count": len(exported),
            "requested_count": len(targets),
            "total_bytes": total_bytes,
            "sizes": {kind: entry["bytes"] for kind, entry in exported.items()},
        },
    }
    write_result_atomic(output_dir, result)
    if not exported:
        raise RuntimeError(f"All exports failed: {ERRORS}")
    return result


def main() -> int:
    try:
        result = run()
    except Exception as exc:
        ERRORS["fatal"] = f"{type(exc).__name__}: {exc}"
        out = None
        try:
            argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
            if argv:
                out = load_job_from_argv().get("output_dir")
        except Exception:
            out = None
        if out:
            write_result_atomic(
                out,
                {
                    "ok": False,
                    "op": OP,
                    "blender_version": list(BLENDER_VERSION),
                    "exported": {},
                    "artifacts": [],
                    "errors": ERRORS,
                    "metrics": {},
                },
            )
        raise
    print(f"[o3d:{OP}] ok={result['ok']} exported={len(result['exported'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
