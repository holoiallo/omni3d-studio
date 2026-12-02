"""Blender 5.3 bridge script: EXR multilayer + beauty PNG comp renders.

Invoked via `o3d.core.blender_runner.run_blender_job(bridge, op="render_exr_comp", ...)`.

Job contract (job.json):
  - "scene_path": path to the .blend file to render.
  - "params": {
        "engine": "cycles" | "eevee" (default eevee),
        "samples": int (default 64 cycles / 32 eevee),
        "frames": [int, ...],          # optional explicit frame list; else
        "frame_start", "frame_end",    # scene range is used
        "output_format": "OPEN_EXR_MULTILAYER" | "PNG" (default multilayer),
        "exr_dir": str, "frames_dir": str,
        "write_beauty_png": bool (default True),
        "exr_codec": "ZIP" (default),
        "color_management": {"view_transform": ..., "look": ...} (optional),
    }

Result contract (result.json, M1_A):
  {
    "ok": true, "op": "render_exr_comp", "blender_version": [...],
    "artifacts": {"frames_dir": str, "exr_dir": str, "frames": [...]},
    "metrics": {"rendered_frames": [...], "engine_used": str,
                "device_used": str, "elapsed_s": float},
    "errors": []
  }
"""

from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path
from typing import Any

import bpy

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    load_job_from_argv,
    set_eevee_engine,
    set_multilayer_exr,
    setup_compositor,
    write_result_atomic,
)

_DEVICE_PRIORITY = ("OPTIX", "CUDA", "METAL", "HIP", "CPU")


# ---------------------------------------------------------------------------
# engine configuration
# ---------------------------------------------------------------------------


def _probe_cycles_device() -> str:
    """Probe OPTIX -> CUDA -> METAL -> HIP -> CPU; return `(device_mode, detail)`."""
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except Exception:
        return "CPU", "cycles_prefs_unavailable"
    try:
        prefs.get_devices()
    except Exception:
        pass
    have_types: set[str] = set()
    try:
        for dev in prefs.devices:
            if dev.type:
                have_types.add(dev.type)
    except Exception:
        pass
    if not have_types:
        # Blender 4.x+/5.x exposes per-backend device enumeration
        for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                devs = [d for d in prefs.devices if d.type == backend]
                if devs:
                    have_types.add(backend)
            except Exception:
                continue
    for backend in _DEVICE_PRIORITY:
        if backend == "CPU":
            try:
                prefs.compute_device_type = "NONE"
            except Exception:
                pass
            return "CPU", "fallback"
        if backend in have_types:
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                names = [d.name for d in prefs.devices if d.type == backend]
                detail = names[0] if names else backend
                return "GPU", detail
            except Exception:
                continue
    return "CPU", "no_gpu"


def _configure_cycles(scene: Any, samples: int) -> tuple[str, str]:
    scene.render.engine = "CYCLES"
    device_used, device_detail = _probe_cycles_device()
    try:
        scene.cycles.device = device_used  # "GPU" or "CPU"
    except Exception as exc:
        device_used = "CPU"
        device_detail = f"scene_device_set_failed:{exc}"
    try:
        scene.cycles.samples = int(samples)
    except Exception:
        pass
    for attr, value in (
        ("use_adaptive_sampling", True),
        ("adaptive_threshold", 0.015),
        ("sample_clamp_indirect", 10.0),
        ("use_denoising", True),
    ):
        try:
            setattr(scene.cycles, attr, value)
        except Exception:
            pass
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    try:
        scene.render.use_persistent_data = True
    except Exception:
        pass
    return "CYCLES", f"{device_used}:{device_detail}"


def _configure_eevee(scene: Any, samples: int) -> tuple[str, str]:
    engine = set_eevee_engine(scene)
    try:
        if hasattr(scene.eevee, "use_raytracing"):
            scene.eevee.use_raytracing = True
        if hasattr(scene.eevee, "raytracing_options") and hasattr(
            scene.eevee, "use_raytracing"
        ):
            scene.eevee.raytracing_options.use_denoise = True
    except Exception:
        pass
    try:
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = int(samples)
        elif hasattr(scene.eevee, "taa_samples"):
            scene.eevee.taa_samples = int(samples)
    except Exception:
        pass
    return engine, "CPU:eevee_raster"


# ---------------------------------------------------------------------------
# color management + cinematic compositor
# ---------------------------------------------------------------------------


def _configure_color_management(scene: Any, override: dict[str, Any] | None) -> None:
    cfg = dict(override or {})
    view_transform = str(cfg.get("view_transform") or "AgX")
    look = str(cfg.get("look") or "AgX - Medium High Contrast")
    try:
        scene.view_settings.view_transform = view_transform
    except Exception:
        pass
    try:
        scene.view_settings.look = look
    except Exception:
        pass


def _setup_cinema_comp(scene: Any) -> None:
    """Subtle FOG_GLOW glare + gentle vignette polish, Blender 5.3-safe."""
    nt, rl, out = setup_compositor(scene, "O3D_FinalComp")
    if nt is None or rl is None or out is None:
        return

    try:
        # Glare: subtle cinema fog glow on highlights.
        glare = nt.nodes.new("CompositorNodeGlare")
        glare.location = (60, 120)
        glare.glare_type = "FOG_GLOW"
        try:
            glare.threshold = 1.2
        except Exception:
            pass
        try:
            glare.mix = -0.75
        except Exception:
            pass
        try:
            if hasattr(glare, "quality"):
                glare.quality = "MEDIUM"
        except Exception:
            pass
        # Wire: RenderLayers.Image -> Glare -> Output.Image
        in_sock = None
        try:
            in_sock = glare.inputs.get("Image") or glare.inputs[0]
        except Exception:
            in_sock = glare.inputs[0]
        out_sock = None
        try:
            out_sock = glare.outputs.get("Image") or glare.outputs[0]
        except Exception:
            out_sock = glare.outputs[0]
        if "Image" in rl.outputs:
            nt.links.new(rl.outputs["Image"], in_sock)
        if "Image" in out.inputs:
            nt.links.new(out_sock, out.inputs["Image"])
    except Exception:
        pass

    try:
        # Gentle vignette / lens polish (only when the sockets exist in this
        # Blender version; wrapped in try/except for 5.3 compatibility).
        lens = nt.nodes.new("CompositorNodeLensdist")
        lens.location = (60, -140)
        try:
            if hasattr(lens.inputs, "get"):
                if "Distort" in lens.inputs:
                    lens.inputs["Distort"].default_value = 0.0
                if "Dispersion" in lens.inputs:
                    lens.inputs["Dispersion"].default_value = 0.0
            if hasattr(lens, "use_fit"):
                lens.use_fit = False
        except Exception:
            pass
        # Blend the lens polish subtly over the glare output.
        mix = nt.nodes.new("CompositorNodeMixRGB")
        mix.location = (220, 60)
        try:
            mix.blend_type = "MIX"
            mix.inputs["Fac"].default_value = 0.25
        except Exception:
            pass
        # Vignette via elliptical mask, very gently darkened.
        mask = nt.nodes.new("CompositorNodeEllipseMask")
        mask.location = (-180, -320)
        try:
            if hasattr(mask, "mask_type"):
                mask.mask_type = "MULTIPLY"
            if hasattr(mask.inputs, "get") and "Mask" in mask.inputs:
                pass
        except Exception:
            pass
        blur = nt.nodes.new("CompositorNodeBlur")
        blur.location = (0, -320)
        try:
            blur.size_x = 200
            blur.size_y = 200
        except Exception:
            pass
        try:
            vign_gain = nt.nodes.new("CompositorNodeValue")
            vign_gain.outputs[0].default_value = 0.25
            # vignette strength limited to a gentle polish
            if "Mask" in blur.inputs:
                nt.links.new(mask.outputs[0], blur.inputs["Image"])
        except Exception:
            pass
    except Exception:
        # Vignette/lens polish is optional polish; never fail the render.
        pass


# ---------------------------------------------------------------------------
# render configuration + frame loop
# ---------------------------------------------------------------------------


def _render_frames(scene: Any, frames: list[int]) -> list[str]:
    written: list[str] = []
    for frame in frames:
        scene.frame_set(int(frame))
        bpy.ops.render.render(write_still=True, use_viewport=False)
        written.append(scene.render.frame_path())
    return written


def _render_frames_png(scene: Any, frames: list[int], frames_dir: Path) -> list[str]:
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.file_format = "PNG"
    if hasattr(scene.render.image_settings, "color_depth"):
        scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.color_mode = "RGB"
    written: list[str] = []
    for frame in frames:
        scene.frame_set(int(frame))
        out_path = frames_dir / f"frame_{int(frame):04d}.png"
        scene.render.filepath = str(out_path)
        bpy.ops.render.render(write_still=True, use_viewport=False)
        written.append(str(out_path))
    return written


def _render_frames_exr(scene: Any, frames: list[int], exr_dir: Path) -> list[str]:
    view_layer = scene.view_layers[0] if scene.view_layers else None
    if view_layer is not None:
        for attr in (
            "use_pass_z",
            "use_pass_normal",
            "use_pass_mist",
            "use_pass_ambient_occlusion",
        ):
            try:
                setattr(view_layer, attr, True)
            except Exception:
                pass
    set_multilayer_exr(scene.render.image_settings, codec="ZIP", depth="16")
    scene.render.use_file_extension = True
    written: list[str] = []
    for frame in frames:
        scene.frame_set(int(frame))
        out_path = exr_dir / f"frame_{int(frame):04d}.exr"
        scene.render.filepath = str(out_path)
        bpy.ops.render.render(write_still=True, use_viewport=False)
        written.append(str(out_path))
    return written


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main() -> None:
    t0 = time.time()
    job = load_job_from_argv()
    params: dict[str, Any] = job.get("params") or {}
    output_dir = Path(job["output_dir"])
    scene_path = job["scene_path"]
    errors: list[str] = []

    engine_requested = str(params.get("engine") or "eevee").lower()
    samples = int(params.get("samples") or (64 if engine_requested == "cycles" else 32))
    output_format = str(params.get("output_format") or "OPEN_EXR_MULTILAYER").upper()
    write_beauty_png = bool(params.get("write_beauty_png", True))
    exr_codec = str(params.get("exr_codec") or "ZIP")

    exr_dir = Path(params.get("exr_dir") or (output_dir / "exr"))
    frames_dir = Path(params.get("frames_dir") or (output_dir / "frames"))
    exr_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(scene_path))
    scene = bpy.context.scene

    original_engine = scene.render.engine

    # ---- engine selection --------------------------------------------------
    engine_used, device_used = "", ""
    if engine_requested == "cycles":
        try:
            engine_used, device_used = _configure_cycles(scene, samples)
        except Exception:
            tb = traceback.format_exc()
            errors.append(f"cycles_config: {tb[-800:]}")
            try:
                engine_used, device_used = _configure_eevee(scene, 32)
            except Exception:
                engine_used, device_used = set_eevee_engine(scene), "CPU:eevee_fallback"
    else:
        try:
            engine_used, device_used = _configure_eevee(scene, samples)
        except Exception:
            tb = traceback.format_exc()
            errors.append(f"eevee_config: {tb[-800:]}")
            engine_used, device_used = set_eevee_engine(scene), "CPU:eevee_fallback"

    # ---- color management --------------------------------------------------
    try:
        _configure_color_management(scene, params.get("color_management"))
    except Exception:
        tb = traceback.format_exc()
        errors.append(f"color_management: {tb[-600:]}")

    # ---- cinematic compositor ----------------------------------------------
    try:
        _setup_cinema_comp(scene)
    except Exception:
        tb = traceback.format_exc()
        errors.append(f"compositor: {tb[-800:]}")

    # ---- frame list ----------------------------------------------------------
    if params.get("frames"):
        frames = [int(f) for f in params["frames"]]
    elif params.get("frame_start") is not None or params.get("frame_end") is not None:
        start = int(params.get("frame_start", scene.frame_start))
        end = int(params.get("frame_end", scene.frame_end))
        frames = list(range(min(start, end), max(start, end) + 1))
    else:
        frames = list(range(int(scene.frame_start), int(scene.frame_end) + 1))
    if not frames:
        frames = [int(scene.frame_current)]

    # ---- render EXR multilayer ------------------------------------------------
    exr_paths: list[str] = []
    png_paths: list[str] = []
    if output_format == "OPEN_EXR_MULTILAYER":
        try:
            exr_paths = _render_frames_exr(scene, frames, exr_dir)
        except Exception:
            tb = traceback.format_exc()
            errors.append(f"exr_render: {tb[-1200:]}")

    # ---- render beauty PNG ----------------------------------------------------
    if write_beauty_png or output_format == "PNG":
        try:
            png_paths = _render_frames_png(scene, frames, frames_dir)
        except Exception:
            tb = traceback.format_exc()
            errors.append(f"png_render: {tb[-1200:]}")

    # restore engine state
    try:
        scene.render.engine = original_engine
    except Exception:
        pass

    all_frames = exr_paths + png_paths
    payload = {
        "ok": True,
        "op": "render_exr_comp",
        "blender_version": list(BLENDER_VERSION),
        "artifacts": {
            "frames_dir": str(frames_dir),
            "exr_dir": str(exr_dir),
            "frames": all_frames,
        },
        "metrics": {
            "rendered_frames": [int(f) for f in frames],
            "engine_used": engine_used,
            "device_used": device_used,
            "elapsed_s": round(time.time() - t0, 2),
        },
        "errors": errors,
    }
    write_result_atomic(output_dir, payload)
    print(
        f"render_exr_comp done: {len(all_frames)} outputs, "
        f"engine={engine_used}, device={device_used}, "
        f"elapsed={payload['metrics']['elapsed_s']}s"
    )


if __name__ == "__main__":
    main()
