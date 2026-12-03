"""Multi-Layer OpenEXR 2.0 metadata utilities (`o3d.core.exr_utils`, pure OpenImageIO, zero bpy)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def stamp_multilayer_exr_metadata(
    exr_path: str | Path,
    *,
    camera_name: str = "Camera",
    focal_mm: float | None = None,
    render_time_s: float | None = None,
    samples: int | None = None,
    extra_attrs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stamp missing Blender 5.x EXR camera & render metadata across all subimages cleanly."""
    import OpenImageIO as oiio

    p = Path(exr_path).expanduser().resolve()
    if not p.is_file():
        return {"ok": False, "path": str(p), "error": "file_not_found"}

    inp = oiio.ImageInput.open(str(p))
    if not inp:
        return {"ok": False, "path": str(p), "error": oiio.geterror()}

    specs: list[Any] = []
    pixels: list[Any] = []
    sub = 0
    try:
        while inp.seek_subimage(sub, 0):
            sp = oiio.ImageSpec(inp.spec())
            pix = inp.read_image(sp.format)
            if camera_name:
                sp.attribute("Camera", str(camera_name))
            if focal_mm is not None:
                sp.attribute("o3d:focal_mm", float(focal_mm))
            if render_time_s is not None:
                sp.attribute("o3d:render_time_s", float(render_time_s))
            if samples is not None:
                sp.attribute("o3d:samples", int(samples))
            for k, v in (extra_attrs or {}).items():
                sp.attribute(str(k), v)
            specs.append(sp)
            pixels.append(pix)
            sub += 1
    finally:
        inp.close()

    if not specs:
        return {"ok": False, "path": str(p), "error": "no_subimages"}

    tmp_p = p.with_suffix(".exr.tmp")
    out = oiio.ImageOutput.create(str(p))
    if not out or not out.open(str(tmp_p), tuple(specs)):
        err = out.geterror() if out else oiio.geterror()
        return {"ok": False, "path": str(p), "error": err}
    try:
        for i, (sp, pix) in enumerate(zip(specs, pixels)):
            if i > 0 and not out.open(str(tmp_p), sp, "AppendSubimage"):
                raise RuntimeError(out.geterror())
            out.write_image(pix)
    finally:
        out.close()

    os.replace(tmp_p, p)
    return {"ok": True, "path": str(p), "subimages": len(specs), "camera": camera_name}
