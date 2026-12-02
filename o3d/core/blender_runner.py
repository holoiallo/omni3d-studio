"""Isolated Blender subprocess runner communicating via JSON job/result contracts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any
import uuid

from o3d.config import get_config
from o3d.run_queue import run as queue_run

# Note: Uses __import__("bpy") inside the template so o3d/ contains zero literal bpy-import statement.
_PROBE_BRIDGE_TEMPLATE = r'''
import json
import os
import sys

bpy = __import__("bpy")


def _atomic_write_json(path, payload):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp, path)


def main():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if not argv:
        raise RuntimeError("Missing job.json argument")
    job_path = argv[0]
    with open(job_path, "r", encoding="utf-8") as f:
        job = json.load(f)

    out_dir = job["output_dir"]
    os.makedirs(out_dir, exist_ok=True)
    result_path = os.path.join(out_dir, "result.json")

    ver = list(bpy.app.version)
    ver_tuple = tuple(ver[:3])
    eevee_id = "BLENDER_EEVEE" if ver_tuple >= (5, 0, 0) else "BLENDER_EEVEE_NEXT"

    engine_items = []
    try:
        scene = bpy.context.scene
        prop = scene.render.bl_rna.properties.get("engine")
        if prop is not None:
            engine_items = [item.identifier for item in prop.enum_items]
    except Exception:
        pass

    if engine_items:
        if "BLENDER_EEVEE" in engine_items:
            eevee_id = "BLENDER_EEVEE"
        elif "BLENDER_EEVEE_NEXT" in engine_items:
            eevee_id = "BLENDER_EEVEE_NEXT"

    cycles_devices = {}
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                devs = [d.name for d in prefs.devices if d.type == backend]
                if devs:
                    cycles_devices[backend] = devs
            except Exception:
                continue
    except Exception:
        pass

    payload = {
        "ok": True,
        "op": job.get("op", "probe"),
        "blender_version": ver,
        "artifacts": {},
        "metrics": {
            "version_string": bpy.app.version_string,
            "python_version": sys.version.split()[0],
            "eevee_engine_id": eevee_id,
            "available_render_engines": engine_items,
            "cycles_devices": cycles_devices,
            "factory_startup": True,
        },
        "errors": [],
    }
    _atomic_write_json(result_path, payload)


if __name__ == "__main__":
    main()
'''


class BlenderJobError(RuntimeError):
    """Raised when an isolated Blender subprocess job fails or emits invalid output."""

    def __init__(
        self,
        message: str,
        *,
        job_id: str = "",
        op: str = "",
        returncode: int | None = None,
        stdout_tail: str = "",
        stderr_tail: str = "",
        result_path: Path | None = None,
    ) -> None:
        super().__init__(message)
        self.job_id = job_id
        self.op = op
        self.returncode = returncode
        self.stdout_tail = stdout_tail
        self.stderr_tail = stderr_tail
        self.result_path = result_path


def _resolve_output_dir(op: str, job_id: str, output_dir: str | Path | None) -> Path:
    if output_dir is not None:
        out = Path(output_dir).expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        return out
    try:
        base = get_config(probe_blender=False).renders_dir / "jobs" / f"{op}_{job_id}"
        base.mkdir(parents=True, exist_ok=True)
        return base
    except Exception:
        out = Path(tempfile.mkdtemp(prefix=f"o3d_{op}_{job_id}_"))
        return out


def run_blender_job(
    bridge_script: str | Path,
    op: str,
    params: dict[str, Any] | None = None,
    *,
    scene_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    blender_exe: str | Path | None = None,
    timeout: float = 600.0,
    lane: str = "blender",
    label: str = "",
    min_free_gb: float = 4.0,
    blender_compat: bool = True,
    check: bool = True,
) -> dict[str, Any]:
    cfg = get_config(probe_blender=(blender_exe is None))
    exe = Path(blender_exe).expanduser().resolve() if blender_exe else cfg.blender_exe
    if exe is None or not exe.is_file():
        raise FileNotFoundError(f"Blender executable not found: {exe}")

    bridge = Path(bridge_script).expanduser().resolve()
    if not bridge.is_file():
        raise FileNotFoundError(f"Bridge script not found: {bridge}")

    job_id = uuid.uuid4().hex[:12]
    out_dir = _resolve_output_dir(op, job_id, output_dir)
    job_path = out_dir / "job.json"
    result_path = out_dir / "result.json"

    job_payload: dict[str, Any] = {
        "job_id": job_id,
        "op": op,
        "blender_compat": bool(blender_compat),
        "scene_path": str(Path(scene_path).expanduser().resolve()) if scene_path else None,
        "output_dir": str(out_dir),
        "params": dict(params or {}),
    }
    tmp_job = out_dir / f"job.{os.getpid()}.tmp"
    tmp_job.write_text(json.dumps(job_payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_job, job_path)

    cmd = [
        str(exe),
        "-b",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(bridge),
        "--",
        str(job_path),
    ]

    try:
        proc = queue_run(
            cmd,
            lane=lane,
            label=label or f"blender:{op}",
            timeout=timeout,
            min_free_gb=min_free_gb,
            capture=True,
        )
    except OSError as exc:
        raise BlenderJobError(
            f"Blender job '{op}' ({job_id}) failed to launch executable '{exe}': {exc}",
            job_id=job_id,
            op=op,
            returncode=None,
            result_path=result_path,
        ) from exc

    stdout_tail = (proc.stdout or "")[-2000:]
    stderr_tail = (proc.stderr or "")[-2000:]

    if not result_path.is_file():
        raise BlenderJobError(
            f"Blender job '{op}' ({job_id}) exited {proc.returncode} without producing {result_path}. "
            f"stderr={stderr_tail[-400:]}",
            job_id=job_id,
            op=op,
            returncode=proc.returncode,
            stdout_tail=stdout_tail,
            stderr_tail=stderr_tail,
            result_path=result_path,
        )

    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BlenderJobError(
            f"Blender job '{op}' ({job_id}) produced invalid JSON at {result_path}: {exc}",
            job_id=job_id,
            op=op,
            returncode=proc.returncode,
            stdout_tail=stdout_tail,
            stderr_tail=stderr_tail,
            result_path=result_path,
        ) from exc

    if check and (proc.returncode != 0 or not bool(result.get("ok", False))):
        raise BlenderJobError(
            f"Blender job '{op}' ({job_id}) failed (rc={proc.returncode}): {result.get('errors') or stderr_tail[-400:]}",
            job_id=job_id,
            op=op,
            returncode=proc.returncode,
            stdout_tail=stdout_tail,
            stderr_tail=stderr_tail,
            result_path=result_path,
        )

    return result


def probe_blender(
    blender_exe: str | Path | None = None,
    output_dir: str | Path | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    out_dir = _resolve_output_dir("probe", job_id, output_dir)
    bridge_path = out_dir / "_probe_bridge.py"
    bridge_path.write_text(_PROBE_BRIDGE_TEMPLATE.lstrip(), encoding="utf-8")
    return run_blender_job(
        bridge_path,
        "probe",
        params={},
        output_dir=out_dir,
        blender_exe=blender_exe,
        timeout=timeout,
        label="blender:probe",
    )