"""Blender 4.2 - 5.3+ Headless 32-Bit Float GPU Multi-Layer OpenEXR Node Compositor Bridge.

Invoked via `o3d.core.blender_runner.run_blender_job(bridge, op="exr_gpu_comp", ...)`.

Re-lights and film-grades single Multi-Layer OpenEXR 2.0 files OR entire EXR sequences
purely in Blender's 32-bit linear GPU Compositor (zero 3D scene re-rendering!).

Supported 32-bit linear passes & controls:
  - Light Groups relighting (`light_groups`: {name: {gain, tint}})
  - Volumetric / Specular / Emission selective AOV multipliers
  - Mist / Depth atmospheric fog lift (`mist_lift`, `mist_color`)
  - Cryptomatte object-ID selective grade (`crypto_matte_ids`, `crypto_exposure_ev`, `crypto_saturation`)
  - Physical HDR optical bloom / halation (`CompositorNodeGlare`, FOG_GLOW)
  - Optional Z-Depth optical defocus (`dof_distance`, `dof_fstop`)
  - Linear exposure EV, 3-way Lift/Gamma/Gain color balance, saturation, radial cinema vignette, lens dispersion
  - OCIO color management (`AgX`, `AgX - Medium High Contrast`, etc.)
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time
import traceback
from typing import Any

import bpy

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from _compat import (  # noqa: E402
    BLENDER_VERSION,
    load_job_from_argv,
    new_comp_math,
    setup_compositor,
    shader_mix_rgba,
    write_result_atomic,
)


def _find_socket(node: Any, candidates: tuple[str, ...]) -> Any | None:
    outs = node.outputs
    # 1. Exact match
    for name in candidates:
        if name in outs:
            return outs[name]
    # 2. Case-insensitive normalized match
    norm_map = {s.name.lower().replace(" ", "").replace("_", ""): s for s in outs}
    for name in candidates:
        key = name.lower().replace(" ", "").replace("_", "")
        if key in norm_map:
            return norm_map[key]
    # 3. Substring fallback
    for name in candidates:
        low = name.lower()
        for s in outs:
            if low in s.name.lower():
                return s
    return None


def _mix_color(nt: Any, blend_type: str, fac: Any, a: Any, b: Any, *, loc: tuple[float, float] = (0, 0)) -> Any:
    """Blender 4.x/5.3-safe color Mix returning the Color output socket."""
    if BLENDER_VERSION >= (5, 0, 0):
        out = shader_mix_rgba(nt, blend_type=blend_type, fac=fac, a=a, b=b)
        out.node.location = loc
        return out
    m = nt.nodes.new("CompositorNodeMixRGB")
    m.blend_type = str(blend_type).upper()
    m.location = loc
    if isinstance(fac, (int, float)):
        m.inputs[0].default_value = float(fac)
    elif fac is not None:
        nt.links.new(fac, m.inputs[0])
    if isinstance(a, (tuple, list)):
        m.inputs[1].default_value = (float(a[0]), float(a[1]), float(a[2]), 1.0)
    elif a is not None:
        nt.links.new(a, m.inputs[1])
    if isinstance(b, (tuple, list)):
        m.inputs[2].default_value = (float(b[0]), float(b[1]), float(b[2]), 1.0)
    elif b is not None:
        nt.links.new(b, m.inputs[2])
    return m.outputs[0]


def _scale_rgb(nt: Any, sock: Any, rgb: tuple[float, float, float], *, loc: tuple[float, float]) -> Any:
    """Multiply a color socket by an arbitrary signed/unsigned RGB vector in 32-bit float linear space."""
    return _mix_color(nt, "MULTIPLY", 1.0, sock, (float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0), loc=loc)


def _add_scaled_pass(
    nt: Any,
    base_sock: Any,
    pass_sock: Any,
    scale_rgb: tuple[float, float, float],
    *,
    x: float,
    y: float,
) -> Any:
    """Compute `base + pass * scale_rgb` cleanly even for negative deltas (attenuation)."""
    sr, sg, sb = float(scale_rgb[0]), float(scale_rgb[1]), float(scale_rgb[2])
    if max(abs(sr), abs(sg), abs(sb)) < 1e-4:
        return base_sock
    if sr >= 0.0 and sg >= 0.0 and sb >= 0.0:
        scaled = _scale_rgb(nt, pass_sock, (sr, sg, sb), loc=(x, y - 160))
        return _mix_color(nt, "ADD", 1.0, base_sock, scaled, loc=(x + 180, y))
    if sr <= 0.0 and sg <= 0.0 and sb <= 0.0:
        scaled = _scale_rgb(nt, pass_sock, (-sr, -sg, -sb), loc=(x, y - 160))
        return _mix_color(nt, "SUBTRACT", 1.0, base_sock, scaled, loc=(x + 180, y))
    # Mixed signs across channels: split positive add and negative subtract
    pos_s = _scale_rgb(nt, pass_sock, (max(0.0, sr), max(0.0, sg), max(0.0, sb)), loc=(x, y - 140))
    neg_s = _scale_rgb(nt, pass_sock, (max(0.0, -sr), max(0.0, -sg), max(0.0, -sb)), loc=(x, y - 280))
    added = _mix_color(nt, "ADD", 1.0, base_sock, pos_s, loc=(x + 160, y))
    return _mix_color(nt, "SUBTRACT", 1.0, added, neg_s, loc=(x + 320, y))


def _set_glare_props(glare: Any, *, threshold: float, mix: float, size: int) -> None:
    """Configure Fog Glow cleanly across Blender 4.x (RNA attrs) and Blender 5.x (Menu/Socket inputs)."""
    if "Type" in glare.inputs:
        # Blender 5.0+ socket-driven CompositorNodeGlare
        for type_val in ("Fog Glow", "FOG_GLOW", "Bloom"):
            try:
                glare.inputs["Type"].default_value = type_val
                break
            except Exception:
                continue
        if "Quality" in glare.inputs:
            for q_val in ("High", "HIGH", "Medium"):
                try:
                    glare.inputs["Quality"].default_value = q_val
                    break
                except Exception:
                    continue
        if "Threshold" in glare.inputs:
            glare.inputs["Threshold"].default_value = float(threshold)
        if "Strength" in glare.inputs:
            # Map legacy mix (-1..+1) cleanly into Blender 5.x Strength (0..1)
            strength = max(0.0, min(1.0, (float(mix) + 1.0) * 0.5))
            glare.inputs["Strength"].default_value = strength
        if "Size" in glare.inputs:
            # Map legacy integer size (6..9) to normalized float (0.1..1.0)
            norm_sz = float(size) if float(size) <= 1.0 else max(0.1, min(1.0, float(size) / 10.0))
            glare.inputs["Size"].default_value = norm_sz
        return

    # Blender 4.2 - 4.5 legacy attributes
    if hasattr(glare, "glare_type"):
        glare.glare_type = "FOG_GLOW"
    for attr, val in (("quality", "HIGH"), ("threshold", float(threshold)), ("mix", float(mix)), ("size", int(size))):
        try:
            setattr(glare, attr, val)
        except Exception:
            pass


def _configure_compositor_device(scene: Any, requested_device: str) -> str:
    req = str(requested_device or "gpu").strip().upper()
    target = "CPU" if req == "CPU" else "GPU"
    if hasattr(scene.render, "compositor_precision"):
        try:
            scene.render.compositor_precision = "FULL"
        except Exception:
            pass
    if hasattr(scene.render, "compositor_device"):
        try:
            scene.render.compositor_device = target
            return str(scene.render.compositor_device)
        except Exception:
            try:
                scene.render.compositor_device = "CPU"
                return "CPU"
            except Exception:
                return "CPU"
    return "CPU"


def _build_node_graph(
    scene: Any,
    img_data: Any,
    params: dict[str, Any],
) -> tuple[Any, Any, list[str], list[str]]:
    """Construct the 32-bit float multi-layer EXR compositor graph. Returns (nt, img_node, applied_ops, available_sockets)."""
    nt, rl, out = setup_compositor(scene, "O3D_EXR_GPU_Comp")
    if rl is not None:
        try:
            nt.nodes.remove(rl)
        except Exception:
            pass

    img_node = nt.nodes.new("CompositorNodeImage")
    img_node.image = img_data
    img_node.location = (-900, 0)

    # Select layer if multi-layer EXR has named view layers
    if hasattr(img_node, "layer") and getattr(img_data, "render_slots", None) is not None:
        pass
    available = [s.name for s in img_node.outputs]

    cur = _find_socket(img_node, ("Combined", "Image", "Beauty", "RGBA")) or img_node.outputs[0]
    applied: list[str] = []
    x_pos = -600.0

    # 1. Light Groups linear relighting (zero Cycles re-render!)
    light_groups = params.get("light_groups") or {}
    if isinstance(light_groups, dict):
        for lg_name, cfg in light_groups.items():
            lg_sock = _find_socket(
                img_node,
                (f"Combined_{lg_name}", f"Combined {lg_name}", str(lg_name)),
            )
            if lg_sock is None:
                continue
            if isinstance(cfg, (int, float)):
                gain = float(cfg)
                tint = (1.0, 1.0, 1.0)
            elif isinstance(cfg, dict):
                gain = float(cfg.get("gain", 1.0))
                raw_t = cfg.get("tint") or (1.0, 1.0, 1.0)
                tint = (float(raw_t[0]), float(raw_t[1]), float(raw_t[2]))
            else:
                continue
            delta = (gain * tint[0] - 1.0, gain * tint[1] - 1.0, gain * tint[2] - 1.0)
            if max(abs(d) for d in delta) > 1e-4:
                cur = _add_scaled_pass(nt, cur, lg_sock, delta, x=x_pos, y=0)
                x_pos += 360.0
                applied.append(f"light_group:{lg_name}(gain={gain:.2f})")

    # 2. Volume AOV boost (VolDir + VolInd)
    vol_boost = float(params.get("volume_boost", 1.0))
    if abs(vol_boost - 1.0) > 1e-4:
        vd = _find_socket(img_node, ("Volume Direct", "VolDir", "VolumeDir"))
        vi = _find_socket(img_node, ("Volume Indirect", "VolInd", "VolumeInd"))
        vol_sock = None
        if vd is not None and vi is not None:
            vol_sock = _mix_color(nt, "ADD", 1.0, vd, vi, loc=(x_pos - 120, -240))
        else:
            vol_sock = vd or vi
        if vol_sock is not None:
            d = vol_boost - 1.0
            cur = _add_scaled_pass(nt, cur, vol_sock, (d, d, d), x=x_pos, y=0)
            x_pos += 360.0
            applied.append(f"volume_boost={vol_boost:.2f}")

    # 3. Specular / Glossy AOV boost ((GlossDir + GlossInd) * GlossCol)
    spec_boost = float(params.get("specular_boost", 1.0))
    if abs(spec_boost - 1.0) > 1e-4:
        gd = _find_socket(img_node, ("Glossy Direct", "GlossDir"))
        gi = _find_socket(img_node, ("Glossy Indirect", "GlossInd"))
        gc = _find_socket(img_node, ("Glossy Color", "GlossCol"))
        spec_sock = None
        if gd is not None and gi is not None:
            spec_sock = _mix_color(nt, "ADD", 1.0, gd, gi, loc=(x_pos - 160, -240))
        else:
            spec_sock = gd or gi
        if spec_sock is not None and gc is not None:
            spec_sock = _mix_color(nt, "MULTIPLY", 1.0, spec_sock, gc, loc=(x_pos - 40, -240))
        if spec_sock is not None:
            d = spec_boost - 1.0
            cur = _add_scaled_pass(nt, cur, spec_sock, (d, d, d), x=x_pos, y=0)
            x_pos += 360.0
            applied.append(f"specular_boost={spec_boost:.2f}")

    # 4. Emission AOV boost
    emit_boost = float(params.get("emission_boost", 1.0))
    if abs(emit_boost - 1.0) > 1e-4:
        em_sock = _find_socket(img_node, ("Emit", "Emission"))
        if em_sock is not None:
            d = emit_boost - 1.0
            cur = _add_scaled_pass(nt, cur, em_sock, (d, d, d), x=x_pos, y=0)
            x_pos += 360.0
            applied.append(f"emission_boost={emit_boost:.2f}")

    # 5. Mist atmospheric depth haze lift (linear float)
    mist_lift = float(params.get("mist_lift", 0.0))
    if mist_lift > 1e-4:
        mist_sock = _find_socket(img_node, ("Mist",))
        if mist_sock is not None:
            mc = params.get("mist_color") or (0.14, 0.22, 0.34)
            m_mul = new_comp_math(nt, "MULTIPLY")
            m_mul.location = (x_pos, -220)
            nt.links.new(mist_sock, m_mul.inputs[0])
            m_mul.inputs[1].default_value = min(1.0, max(0.0, mist_lift))
            cur = _mix_color(
                nt,
                "MIX",
                m_mul.outputs[0],
                cur,
                (float(mc[0]), float(mc[1]), float(mc[2]), 1.0),
                loc=(x_pos + 180, 0),
            )
            x_pos += 360.0
            applied.append(f"mist_lift={mist_lift:.3f}")

    # 6. Cryptomatte object-ID selective grading
    crypto_ids = params.get("crypto_matte_ids") or []
    if isinstance(crypto_ids, str):
        crypto_ids = [s.strip() for s in crypto_ids.split(",") if s.strip()]
    crypto_ev = float(params.get("crypto_exposure_ev", 0.0))
    crypto_sat = float(params.get("crypto_saturation", 1.0))
    if crypto_ids and (abs(crypto_ev) > 1e-4 or abs(crypto_sat - 1.0) > 1e-4):
        try:
            crypto = nt.nodes.new("CompositorNodeCryptomatteV2")
            crypto.location = (x_pos, -280)
            if hasattr(crypto, "source"):
                crypto.source = "IMAGE"
            if hasattr(crypto, "image"):
                crypto.image = img_data
            if hasattr(crypto, "matte_id"):
                crypto.matte_id = ", ".join(str(x) for x in crypto_ids)
            if "Image" in crypto.inputs:
                nt.links.new(cur, crypto.inputs["Image"])

            graded_branch = cur
            if abs(crypto_ev) > 1e-4:
                exp_c = nt.nodes.new("CompositorNodeExposure")
                exp_c.location = (x_pos + 160, -140)
                nt.links.new(graded_branch, exp_c.inputs[0])
                if "Exposure" in exp_c.inputs:
                    exp_c.inputs["Exposure"].default_value = crypto_ev
                graded_branch = exp_c.outputs[0]
            if abs(crypto_sat - 1.0) > 1e-4:
                hsv = nt.nodes.new("CompositorNodeHueSat")
                hsv.location = (x_pos + 320, -140)
                nt.links.new(graded_branch, hsv.inputs[0])
                if "Saturation" in hsv.inputs:
                    hsv.inputs["Saturation"].default_value = crypto_sat
                graded_branch = hsv.outputs[0]

            matte_sock = crypto.outputs.get("Matte") or crypto.outputs[1]
            cur = _mix_color(nt, "MIX", matte_sock, cur, graded_branch, loc=(x_pos + 480, 0))
            x_pos += 660.0
            applied.append(f"cryptomatte({','.join(str(x) for x in crypto_ids)}:ev={crypto_ev:+.2f},sat={crypto_sat:.2f})")
        except Exception as exc:
            applied.append(f"cryptomatte_skipped({exc})")

    # 7. Physical HDR Optical Bloom / Halation (`FOG_GLOW` in 32-bit linear space)
    glare_mix = params.get("glare_mix")
    if glare_mix is not None and float(glare_mix) > -0.99:
        try:
            glare = nt.nodes.new("CompositorNodeGlare")
            glare.location = (x_pos, 0)
            _set_glare_props(
                glare,
                threshold=float(params.get("glare_threshold", 1.15)),
                mix=float(glare_mix),
                size=int(params.get("glare_size", 7)),
            )
            nt.links.new(cur, glare.inputs[0])
            cur = glare.outputs[0]
            x_pos += 220.0
            applied.append(f"fog_glow(thresh={float(params.get('glare_threshold', 1.15)):.2f},mix={float(glare_mix):.2f})")
        except Exception:
            pass

    # 8. Optional Z-Depth Optical Defocus
    dof_dist = float(params.get("dof_distance", 0.0))
    if dof_dist > 0.0:
        z_sock = _find_socket(img_node, ("Depth", "Z"))
        if z_sock is not None:
            try:
                defoc = nt.nodes.new("CompositorNodeDefocus")
                defoc.location = (x_pos, 0)
                defoc.use_zbuffer = True
                defoc.f_stop = float(params.get("dof_fstop", 2.8))
                if hasattr(defoc, "use_preview"):
                    defoc.use_preview = False
                nt.links.new(cur, defoc.inputs[0])
                nt.links.new(z_sock, defoc.inputs[1])
                cur = defoc.outputs[0]
                x_pos += 220.0
                applied.append(f"z_defocus(dist={dof_dist:.1f},f={float(params.get('dof_fstop', 2.8)):.1f})")
            except Exception:
                pass

    # 9. Linear Exposure EV
    exposure_ev = float(params.get("exposure_ev", 0.0))
    if abs(exposure_ev) > 1e-4:
        exp_n = nt.nodes.new("CompositorNodeExposure")
        exp_n.location = (x_pos, 0)
        nt.links.new(cur, exp_n.inputs[0])
        if "Exposure" in exp_n.inputs:
            exp_n.inputs["Exposure"].default_value = exposure_ev
        cur = exp_n.outputs[0]
        x_pos += 200.0
        applied.append(f"exposure_ev={exposure_ev:+.2f}")

    # 10. 3-Way Color Balance (Lift / Gamma / Gain) & Global Saturation
    lift = params.get("lift")
    gamma = params.get("gamma")
    gain = params.get("gain")
    if lift or gamma or gain:
        try:
            cb = nt.nodes.new("CompositorNodeColorBalance")
            cb.location = (x_pos, 0)
            cb.correction_method = "LIFT_GAMMA_GAIN"
            if lift:
                cb.lift = tuple(float(v) for v in lift[:3])
            if gamma:
                cb.gamma = tuple(float(v) for v in gamma[:3])
            if gain:
                cb.gain = tuple(float(v) for v in gain[:3])
            nt.links.new(cur, cb.inputs.get("Image") or cb.inputs[-1])
            cur = cb.outputs[0]
            x_pos += 220.0
            applied.append("color_balance_lgg")
        except Exception:
            pass

    sat = float(params.get("saturation", 1.0))
    if abs(sat - 1.0) > 1e-4:
        try:
            hsv = nt.nodes.new("CompositorNodeHueSat")
            hsv.location = (x_pos, 0)
            nt.links.new(cur, hsv.inputs[0])
            if "Saturation" in hsv.inputs:
                hsv.inputs["Saturation"].default_value = sat
            cur = hsv.outputs[0]
            x_pos += 200.0
            applied.append(f"saturation={sat:.2f}")
        except Exception:
            pass

    # 11. Optional Subtle Lens Dispersion
    dispersion = float(params.get("lens_dispersion", 0.0))
    if dispersion > 1e-4:
        try:
            ld = nt.nodes.new("CompositorNodeLensdist")
            ld.location = (x_pos, 0)
            if "Dispersion" in ld.inputs:
                ld.inputs["Dispersion"].default_value = min(0.05, dispersion)
            if "Distort" in ld.inputs:
                ld.inputs["Distort"].default_value = 0.0
            nt.links.new(cur, ld.inputs[0])
            cur = ld.outputs[0]
            x_pos += 200.0
            applied.append(f"lens_dispersion={dispersion:.4f}")
        except Exception:
            pass

    # 12. Radial Cinema Vignette
    vignette = float(params.get("vignette", 0.0))
    if vignette > 1e-4:
        try:
            emask = nt.nodes.new("CompositorNodeEllipseMask")
            emask.location = (x_pos - 220, -280)
            emask.width = 0.88
            emask.height = 0.82
            blur = nt.nodes.new("CompositorNodeBlur")
            blur.location = (x_pos - 40, -280)
            if hasattr(blur, "filter_type"):
                blur.filter_type = "GAUSS"
            if hasattr(blur, "use_relative"):
                blur.use_relative = True
            if hasattr(blur, "factor_x"):
                blur.factor_x = 18.0
                blur.factor_y = 18.0
            nt.links.new(emask.outputs[0], blur.inputs[0])
            cur = _mix_color(
                nt,
                "MULTIPLY",
                min(0.85, max(0.0, vignette)),
                cur,
                blur.outputs[0],
                loc=(x_pos + 160, 0),
            )
            x_pos += 340.0
            applied.append(f"vignette={vignette:.2f}")
        except Exception:
            pass

    out.location = (x_pos + 120, 0)
    out_in = out.inputs.get("Image") or out.inputs[0]
    nt.links.new(cur, out_in)
    return nt, img_node, applied, available


def _run(job: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    params = dict(job.get("params") or {})
    exr_files = [Path(p).expanduser().resolve() for p in (params.get("exr_files") or [])]
    out_files = [Path(p).expanduser().resolve() for p in (params.get("out_files") or [])]
    if not exr_files or len(exr_files) != len(out_files):
        raise ValueError("`exr_files` and `out_files` must be non-empty lists of equal length.")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.render.use_compositing = True
    scene.render.use_sequencer = False
    scene.render.resolution_percentage = 100

    device_used = _configure_compositor_device(scene, str(params.get("device") or "gpu"))

    # OCIO Color Management
    vt = str(params.get("view_transform") or "AgX")
    look = str(params.get("look") or "AgX - Medium High Contrast")
    try:
        scene.view_settings.view_transform = vt
    except Exception:
        pass
    try:
        scene.view_settings.look = look
    except Exception:
        pass

    out_fmt = str(params.get("output_format") or "PNG").strip().upper()
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "IMAGE"
    if out_fmt == "OPEN_EXR":
        scene.render.image_settings.file_format = "OPEN_EXR"
        scene.render.image_settings.color_depth = "16"
    else:
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_depth = str(params.get("color_depth") or "8")
    scene.render.image_settings.color_mode = "RGB"

    first_img = bpy.data.images.load(str(exr_files[0]), check_existing=False)
    nt, img_node, applied_ops, available_sockets = _build_node_graph(scene, first_img, params)

    save_blend = params.get("save_comp_blend")
    if save_blend:
        bp = Path(str(save_blend)).expanduser().resolve()
        bp.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(bp))

    rendered: list[str] = []
    param_res = params.get("resolution")
    if isinstance(param_res, (list, tuple)) and len(param_res) == 2 and int(param_res[0]) > 0 and int(param_res[1]) > 0:
        scene.render.resolution_x = int(param_res[0])
        scene.render.resolution_y = int(param_res[1])
    width, height = int(scene.render.resolution_x), int(scene.render.resolution_y)

    for idx, (src_exr, dst_out) in enumerate(zip(exr_files, out_files)):
        dst_out.parent.mkdir(parents=True, exist_ok=True)
        if idx > 0:
            cur_img = bpy.data.images.load(str(src_exr), check_existing=False)
            img_node.image = cur_img
            # Update any CryptomatteV2 nodes referencing the image
            for n in nt.nodes:
                if n.bl_idname == "CompositorNodeCryptomatteV2" and hasattr(n, "image"):
                    n.image = cur_img
        else:
            cur_img = first_img

        w, h = int(cur_img.size[0]), int(cur_img.size[1])
        if w > 0 and h > 0:
            scene.render.resolution_x = w
            scene.render.resolution_y = h
            width, height = w, h

        scene.render.filepath = str(dst_out)
        bpy.ops.render.render(write_still=True)
        rendered.append(str(dst_out))
        if idx > 0:
            try:
                bpy.data.images.remove(cur_img)
            except Exception:
                pass

    elapsed = round(time.perf_counter() - t0, 3)
    return {
        "ok": True,
        "op": "exr_gpu_comp",
        "blender_version": list(BLENDER_VERSION),
        "artifacts": {
            "out_files": rendered,
            "comp_blend": str(Path(save_blend).expanduser().resolve()) if save_blend else None,
        },
        "metrics": {
            "frame_count": len(rendered),
            "width": width,
            "height": height,
            "compositor_device": device_used,
            "view_transform": scene.view_settings.view_transform,
            "look": scene.view_settings.look,
            "applied_ops": applied_ops,
            "available_sockets": available_sockets,
            "elapsed_s": elapsed,
            "sec_per_frame": round(elapsed / max(1, len(rendered)), 3),
        },
        "errors": [],
    }


def main() -> int:
    job = load_job_from_argv()
    output_dir = Path(job["output_dir"])
    try:
        payload = _run(job)
    except Exception as exc:
        payload = {
            "ok": False,
            "op": "exr_gpu_comp",
            "blender_version": list(BLENDER_VERSION),
            "artifacts": {},
            "metrics": {},
            "errors": [f"{type(exc).__name__}: {exc}", traceback.format_exc()],
        }
        write_result_atomic(output_dir, payload)
        return 1
    write_result_atomic(output_dir, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
