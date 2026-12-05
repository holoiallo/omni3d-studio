"""Blender 4.2 - 5.3+ compatibility helpers for Omni3D Studio bridge scripts."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import bpy

BLENDER_VERSION: tuple[int, int, int] = tuple(int(x) for x in bpy.app.version[:3])

# OpenPBR v2 (Blender 4.x / 5.x) Principled BSDF socket alias table.
_PRINCIPLED_ALIASES: dict[str, tuple[str, ...]] = {
    "Base Color": ("Base Color",),
    "Metallic": ("Metallic",),
    "Roughness": ("Roughness",),
    "IOR": ("IOR",),
    "Alpha": ("Alpha",),
    "Thin Wall": ("Thin Wall",),
    "Normal": ("Normal",),
    "Weight": ("Weight",),
    "Diffuse Roughness": ("Diffuse Roughness",),
    "Subsurface": ("Subsurface Weight", "Subsurface"),
    "Subsurface Weight": ("Subsurface Weight", "Subsurface"),
    "Subsurface Radius": ("Subsurface Radius",),
    "Subsurface Scale": ("Subsurface Scale",),
    "Subsurface IOR": ("Subsurface IOR",),
    "Subsurface Anisotropy": ("Subsurface Anisotropy",),
    "Specular": ("Specular IOR Level", "Specular"),
    "Specular IOR Level": ("Specular IOR Level", "Specular"),
    "Specular Tint": ("Specular Tint",),
    "Anisotropic": ("Anisotropic",),
    "Anisotropic Rotation": ("Anisotropic Rotation",),
    "Tangent": ("Tangent",),
    "Transmission": ("Transmission Weight", "Transmission"),
    "Transmission Weight": ("Transmission Weight", "Transmission"),
    "Dispersion": ("Transmission Dispersion Scale",),
    "Transmission Dispersion Scale": ("Transmission Dispersion Scale",),
    "Abbe Number": ("Transmission Dispersion Abbe Number",),
    "Transmission Dispersion Abbe Number": ("Transmission Dispersion Abbe Number",),
    "Clearcoat": ("Coat Weight", "Clearcoat"),
    "Coat Weight": ("Coat Weight", "Clearcoat"),
    "Clearcoat Roughness": ("Coat Roughness", "Clearcoat Roughness"),
    "Coat Roughness": ("Coat Roughness", "Clearcoat Roughness"),
    "Coat IOR": ("Coat IOR",),
    "Coat Tint": ("Coat Tint",),
    "Coat Normal": ("Coat Normal",),
    "Sheen": ("Sheen Weight", "Sheen"),
    "Sheen Weight": ("Sheen Weight", "Sheen"),
    "Sheen Roughness": ("Sheen Roughness",),
    "Sheen Tint": ("Sheen Tint",),
    "Emission": ("Emission Color", "Emission"),
    "Emission Color": ("Emission Color", "Emission"),
    "Emission Strength": ("Emission Strength",),
    "Thin Film Thickness": ("Thin Film Thickness",),
    "Thin Film IOR": ("Thin Film IOR",),
}


def set_eevee_engine(scene: Any) -> str:
    """Select the active EEVEE engine identifier across Blender 4.2 - 5.3+."""
    preferred = "BLENDER_EEVEE" if BLENDER_VERSION >= (5, 0, 0) else "BLENDER_EEVEE_NEXT"
    available: list[str] = []
    try:
        prop = scene.render.bl_rna.properties.get("engine")
        if prop is not None:
            available = [item.identifier for item in prop.enum_items]
    except Exception:
        available = []

    if available:
        if preferred in available:
            engine = preferred
        elif "BLENDER_EEVEE" in available:
            engine = "BLENDER_EEVEE"
        elif "BLENDER_EEVEE_NEXT" in available:
            engine = "BLENDER_EEVEE_NEXT"
        else:
            engine = available[0]
    else:
        engine = preferred

    scene.render.engine = engine
    return engine


def setup_compositor(scene: Any, name: str = "O3D_Comp") -> tuple[Any, Any, Any]:
    """Configure scene compositing across Blender 5.x node groups and 4.x node trees.

    Returns `(node_tree, render_layers_node, output_node)`.
    """
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        is_blender5_comp = hasattr(scene, "compositing_node_group") or hasattr(
            scene, "compositor_effects"
        )
    if is_blender5_comp:
        nt = bpy.data.node_groups.get(name)
        if nt is None or nt.bl_idname != "CompositorNodeTree":
            nt = bpy.data.node_groups.new(name, "CompositorNodeTree")
        nt.nodes.clear()

        has_image_out = any(
            getattr(item, "in_out", None) == "OUTPUT" and item.name == "Image"
            for item in nt.interface.items_tree
        )
        if not has_image_out:
            nt.interface.new_socket(
                name="Image", in_out="OUTPUT", socket_type="NodeSocketColor"
            )

        rl = nt.nodes.new("CompositorNodeRLayers")
        rl.location = (-300, 0)
        out = nt.nodes.new("NodeGroupOutput")
        out.location = (300, 0)
        if "Image" in rl.outputs and "Image" in out.inputs:
            nt.links.new(rl.outputs["Image"], out.inputs["Image"])

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            if hasattr(scene, "compositing_node_group"):
                scene.compositing_node_group = nt
            elif hasattr(scene, "compositor_effects"):
                effects = scene.compositor_effects
                if len(effects) == 0 and hasattr(effects, "new"):
                    try:
                        eff = effects.new(name=name)
                        if hasattr(eff, "node_group"):
                            eff.node_group = nt
                    except Exception:
                        pass
        return nt, rl, out

    # Blender 4.2 - 4.5 fallback
    if hasattr(scene, "use_nodes"):
        scene.use_nodes = True
    nt = scene.node_tree
    nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers")
    rl.location = (-300, 0)
    out = nt.nodes.new("CompositorNodeComposite")
    out.location = (300, 0)
    nt.links.new(rl.outputs["Image"], out.inputs["Image"])
    return nt, rl, out


def new_comp_math(nt: Any, operation: str = "MULTIPLY") -> Any:
    """Create a compositor Math node compatible with Blender 5.0+ (`ShaderNodeMath`) and 4.x (`CompositorNodeMath`)."""
    node_type = "ShaderNodeMath" if BLENDER_VERSION >= (5, 0, 0) else "CompositorNodeMath"
    try:
        node = nt.nodes.new(node_type)
    except Exception:
        node = nt.nodes.new("ShaderNodeMath" if node_type != "ShaderNodeMath" else "CompositorNodeMath")
    node.operation = str(operation).upper()
    return node


def new_comp_mix(nt: Any, blend_type: str = "MIX", data_type: str = "RGBA") -> Any:
    """Create a compositor Mix node compatible with Blender 5.0+ (`ShaderNodeMix`) and 4.x (`CompositorNodeMixRGB`)."""
    if BLENDER_VERSION >= (5, 0, 0):
        node = nt.nodes.new("ShaderNodeMix")
        node.data_type = str(data_type).upper()
        node.blend_type = str(blend_type).upper()
        return node
    node = nt.nodes.new("CompositorNodeMixRGB")
    node.blend_type = str(blend_type).upper()
    return node


def shader_mix_rgba(
    nt: Any,
    blend_type: str = "MIX",
    fac: Any = 0.5,
    a: Any = None,
    b: Any = None,
) -> Any:
    """Create a Blender 4.x/5.3-safe RGBA `ShaderNodeMix` using exact socket indices (`0=Factor, 6=A, 7=B, 2=Result`).

    Prevents the silent Blender 5.x trap where `mix.inputs["A"]` resolves to Float slot 2 instead of
    RGBA slot 6 (causing materials to silently fall back to flat 0.5 grey).
    """
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = "RGBA"
    m.blend_type = str(blend_type).upper()
    if isinstance(fac, (int, float)):
        m.inputs[0].default_value = float(fac)
    elif fac is not None:
        nt.links.new(fac, m.inputs[0])
    if isinstance(a, (tuple, list)):
        m.inputs[6].default_value = tuple(float(x) for x in a[:4]) if len(a) >= 4 else (float(a[0]), float(a[1]), float(a[2]), 1.0)
    elif a is not None:
        nt.links.new(a, m.inputs[6])
    if isinstance(b, (tuple, list)):
        m.inputs[7].default_value = tuple(float(x) for x in b[:4]) if len(b) >= 4 else (float(b[0]), float(b[1]), float(b[2]), 1.0)
    elif b is not None:
        nt.links.new(b, m.inputs[7])
    return m.outputs[2]


def shader_mix_float(
    nt: Any,
    fac: Any = 0.5,
    a: Any = 0.0,
    b: Any = 1.0,
) -> Any:
    """Create a Blender 4.x/5.3-safe FLOAT `ShaderNodeMix` using exact socket indices (`0=Factor, 2=A, 3=B, 0=Result`)."""
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = "FLOAT"
    if isinstance(fac, (int, float)):
        m.inputs[0].default_value = float(fac)
    elif fac is not None:
        nt.links.new(fac, m.inputs[0])
    if isinstance(a, (int, float)):
        m.inputs[2].default_value = float(a)
    elif a is not None:
        nt.links.new(a, m.inputs[2])
    if isinstance(b, (int, float)):
        m.inputs[3].default_value = float(b)
    elif b is not None:
        nt.links.new(b, m.inputs[3])
    return m.outputs[0]


def iter_action_fcurves(action: Any) -> list[Any]:
    """Return all FCurves from a Blender Action cleanly across 4.x (`action.fcurves`) and 5.x Layered Actions."""
    if action is None:
        return []
    fcurves = getattr(action, "fcurves", None)
    if fcurves is not None:
        try:
            items = list(fcurves)
            if items or not hasattr(action, "layers"):
                return items
        except Exception:
            pass
    out: list[Any] = []
    for layer in getattr(action, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for bag in getattr(strip, "channelbags", []) or []:
                out.extend(list(getattr(bag, "fcurves", []) or []))
    return out


def set_fcurve_interpolation(
    owner: Any,
    interpolation: str = "BEZIER",
    *,
    data_path: str | None = None,
) -> int:
    """Set keyframe interpolation on an Object/NodeTree/ShapeKey Action across Blender 4.x and 5.x Layered Actions."""
    ad = getattr(owner, "animation_data", None)
    if ad is None or getattr(ad, "action", None) is None:
        return 0
    mode = str(interpolation).upper()
    updated = 0
    for fc in iter_action_fcurves(ad.action):
        if data_path is not None and getattr(fc, "data_path", None) != data_path:
            continue
        for kp in getattr(fc, "keyframe_points", []) or []:
            kp.interpolation = mode
            updated += 1
    return updated


def setup_glare_node(
    nt: Any,
    *,
    glare_type: str = "Fog Glow",
    threshold: float = 1.85,
    strength: float = 0.16,
    quality: str = "High",
) -> Any:
    """Create and configure `CompositorNodeGlare` safely across Blender 5.x Title-Case input sockets and 4.x attributes."""
    glare = nt.nodes.new("CompositorNodeGlare")
    type_map_4x = {
        "fog glow": "FOG_GLOW",
        "sun beams": "SUN_BEAMS",
        "bloom": "BLOOM",
        "streaks": "STREAKS",
        "ghosts": "GHOSTS",
        "simple star": "SIMPLE_STAR",
    }
    type_map_5x = {
        "fog_glow": "Fog Glow",
        "fog glow": "Fog Glow",
        "sun_beams": "Sun Beams",
        "sun beams": "Sun Beams",
        "bloom": "Bloom",
        "streaks": "Streaks",
        "ghosts": "Ghosts",
        "simple_star": "Simple Star",
        "simple star": "Simple Star",
    }
    low_t = str(glare_type).strip().lower()
    if "Type" in glare.inputs:
        glare.inputs["Type"].default_value = type_map_5x.get(low_t, glare_type)
    elif hasattr(glare, "glare_type"):
        glare.glare_type = type_map_4x.get(low_t, glare_type.upper().replace(" ", "_"))
    if "Quality" in glare.inputs:
        try:
            glare.inputs["Quality"].default_value = quality.title()
        except Exception:
            pass
    elif hasattr(glare, "quality"):
        glare.quality = quality.upper()
    if "Threshold" in glare.inputs:
        glare.inputs["Threshold"].default_value = float(threshold)
    elif hasattr(glare, "threshold"):
        glare.threshold = float(threshold)
    if "Strength" in glare.inputs:
        glare.inputs["Strength"].default_value = float(strength)
    elif "Mix" in glare.inputs:
        glare.inputs["Mix"].default_value = max(-1.0, min(1.0, float(strength) * 2.0 - 1.0))
    elif hasattr(glare, "mix"):
        glare.mix = max(-1.0, min(1.0, float(strength) * 2.0 - 1.0))
    return glare


def get_rl_output(rl_node: Any, *aliases: str) -> Any:
    """Resolve `CompositorNodeRLayers` output sockets across Blender 5.x full names and 4.x short names."""
    default_aliases = {
        "DiffDir": ("Diffuse Direct", "DiffDir"),
        "DiffInd": ("Diffuse Indirect", "DiffInd"),
        "DiffCol": ("Diffuse Color", "DiffCol"),
        "GlossDir": ("Glossy Direct", "GlossDir"),
        "GlossInd": ("Glossy Indirect", "GlossInd"),
        "GlossCol": ("Glossy Color", "GlossCol"),
        "Z": ("Depth", "Z"),
        "Depth": ("Depth", "Z"),
    }
    candidates: list[str] = []
    for name in aliases:
        if name in default_aliases:
            candidates.extend(default_aliases[name])
        else:
            candidates.append(name)
    for cand in candidates:
        if cand in rl_node.outputs:
            return rl_node.outputs[cand]
    return None


def set_multilayer_exr(
    image_settings: Any, codec: str = "ZIP", depth: str = "16"
) -> None:
    """Configure Multi-Layer OpenEXR safely on Blender 4.x and 5.x.

    Blender 5.0+ requires `media_type = 'MULTI_LAYER_IMAGE'` before assigning
    `file_format = 'OPEN_EXR_MULTILAYER'`.
    """
    if hasattr(image_settings, "media_type"):
        image_settings.media_type = "MULTI_LAYER_IMAGE"
    image_settings.file_format = "OPEN_EXR_MULTILAYER"
    if hasattr(image_settings, "exr_codec"):
        image_settings.exr_codec = str(codec).upper()
    if hasattr(image_settings, "color_depth"):
        image_settings.color_depth = str(depth)


def ensure_material_node_tree(material: Any) -> Any:
    """Return a material's shader node tree without triggering 5.x deprecation warnings."""
    nt = getattr(material, "node_tree", None)
    if nt is None and hasattr(material, "use_nodes"):
        material.use_nodes = True
        nt = material.node_tree
    return nt


def ensure_world_node_tree(world: Any) -> Any:
    """Return a world's shader node tree without triggering Blender 5.x `World.use_nodes` deprecation warnings."""
    nt = getattr(world, "node_tree", None)
    if nt is None and hasattr(world, "use_nodes"):
        world.use_nodes = True
        nt = world.node_tree
    return nt


def set_principled_socket(bsdf: Any, name: str, value: Any) -> bool:
    """Set a Principled BSDF input socket across OpenPBR v2 and legacy 4.x names."""
    if not hasattr(bsdf, "inputs") and hasattr(bsdf, "node_tree"):
        nt = ensure_material_node_tree(bsdf)
        found = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None) if nt else None
        if found is None:
            return False
        bsdf = found
    candidates = _PRINCIPLED_ALIASES.get(name, (name,))
    for candidate in candidates:
        sock = bsdf.inputs.get(candidate)
        if sock is None:
            continue
        if sock.type == "RGBA" and isinstance(value, (tuple, list)):
            if len(value) == 3:
                sock.default_value = (
                    float(value[0]),
                    float(value[1]),
                    float(value[2]),
                    1.0,
                )
            else:
                sock.default_value = tuple(float(v) for v in value[:4])
        elif sock.type == "VECTOR" and isinstance(value, (tuple, list)):
            sock.default_value = tuple(float(v) for v in value[:3])
        elif sock.type == "BOOLEAN":
            sock.default_value = bool(value)
        else:
            sock.default_value = float(value)
        return True
    return False


def enable_addon_safe(module_name: str) -> tuple[bool, str]:
    """Enable a Blender add-on cleanly even under `--factory-startup`."""
    try:
        import addon_utils

        addon_utils.enable(module_name, default_set=True, persistent=False)
        loaded_default, loaded_state = addon_utils.check(module_name)
        if loaded_default or loaded_state:
            return True, f"enabled:{module_name}"
    except Exception as exc_util:
        try:
            bpy.ops.preferences.addon_enable(module=module_name)
            return True, f"ops_enabled:{module_name}"
        except Exception as exc_ops:
            return False, f"addon_enable failed ({exc_util}; {exc_ops})"
    try:
        bpy.ops.preferences.addon_enable(module=module_name)
        return True, f"ops_enabled:{module_name}"
    except Exception as exc:
        return False, f"addon_enable failed ({exc})"


def enable_cycles_volume_passes(view_layer: Any) -> bool:
    """Enable Cycles Volume Direct & Indirect AOV passes safely across Blender 4.x and 5.x."""
    ok = False
    cycles_vl = getattr(view_layer, "cycles", None)
    if cycles_vl is not None:
        if hasattr(cycles_vl, "use_pass_volume_direct"):
            cycles_vl.use_pass_volume_direct = True
            ok = True
        if hasattr(cycles_vl, "use_pass_volume_indirect"):
            cycles_vl.use_pass_volume_indirect = True
            ok = True
    if not ok:
        if hasattr(view_layer, "use_pass_volume_direct"):
            view_layer.use_pass_volume_direct = True
            ok = True
        if hasattr(view_layer, "use_pass_volume_indirect"):
            view_layer.use_pass_volume_indirect = True
            ok = True
    return ok


def set_cycles_gpu_denoising(scene: Any, enabled: bool = True) -> bool:
    """Enable/disable GPU OIDN denoising safely across Blender 4.x and 5.x."""
    if hasattr(scene.cycles, "denoising_use_gpu"):
        scene.cycles.denoising_use_gpu = bool(enabled)
        return True
    if hasattr(scene.cycles, "use_denoising_gpu"):
        scene.cycles.use_denoising_gpu = bool(enabled)
        return True
    return False


def enable_cycles_gpu_device(
    scene: Any,
    *,
    prefer_backends: tuple[str, ...] = ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"),
) -> str:
    """Explicitly activate the best available Cycles GPU backend in headless `blender -b`.

    Headless Blender sessions do not always persist GUI compute-device preferences across
    invocations, causing silent CPU fallbacks. Iterates hardware-neutral backends in order,
    enables all non-CPU GPU devices, and leaves CPU disabled for low-thermal GPU rendering.
    """
    chosen = "CPU"
    try:
        cprefs = bpy.context.preferences.addons["cycles"].preferences
        for dev_type in prefer_backends:
            try:
                cprefs.compute_device_type = dev_type
                cprefs.get_devices()
                gpu_found = False
                for dev in getattr(cprefs, "devices", []) or []:
                    is_gpu = str(getattr(dev, "type", "CPU")).upper() != "CPU"
                    dev.use = is_gpu
                    if is_gpu:
                        gpu_found = True
                if gpu_found:
                    chosen = dev_type
                    break
            except Exception:
                continue
    except Exception:
        pass
    scene.render.engine = "CYCLES"
    if hasattr(scene.cycles, "device"):
        scene.cycles.device = "GPU" if chosen != "CPU" else "CPU"
    return chosen


def configure_quiet_gpu_cycles(
    scene: Any,
    *,
    samples: int = 48,
    adaptive_threshold: float = 0.02,
    ecores: int = 4,
    use_gpu_denoising: bool = True,
    activate_gpu_backend: bool = True,
    persistent_data: bool | None = None,
) -> dict[str, Any]:
    """Configure low-thermal host-thread + GPU Cycles + GPU OIDN denoising (avoids silent CPU fallback).

    When `persistent_data` is None, automatically disables `scene.render.use_persistent_data`
    if the scene contains any `VOLUME` objects (e.g., animated external OpenVDB caches) to
    prevent cumulative VRAM spillover on 8-12 GB GPUs during multi-hundred-frame sequences.
    """
    backend = enable_cycles_gpu_device(scene) if activate_gpu_backend else getattr(scene.cycles, "device", "GPU")
    scene.render.engine = "CYCLES"
    if hasattr(scene.cycles, "device") and not activate_gpu_backend:
        scene.cycles.device = "GPU"
    scene.cycles.samples = max(1, int(samples))
    if hasattr(scene.cycles, "use_adaptive_sampling"):
        scene.cycles.use_adaptive_sampling = True
    if hasattr(scene.cycles, "adaptive_threshold"):
        scene.cycles.adaptive_threshold = float(adaptive_threshold)
    if hasattr(scene.cycles, "use_denoising"):
        scene.cycles.use_denoising = True
    if hasattr(scene.cycles, "denoiser"):
        try:
            scene.cycles.denoiser = "OPENIMAGEDENOISE"
        except Exception:
            pass
    gpu_denoise_ok = set_cycles_gpu_denoising(scene, enabled=bool(use_gpu_denoising))
    if hasattr(scene.render, "threads_mode"):
        scene.render.threads_mode = "FIXED"
    if hasattr(scene.render, "threads"):
        scene.render.threads = max(1, int(ecores))
    if persistent_data is None:
        has_volumes = any(getattr(o, "type", None) == "VOLUME" for o in getattr(scene, "objects", []) or [])
        resolved_persistent = not has_volumes
    else:
        resolved_persistent = bool(persistent_data)
    if hasattr(scene.render, "use_persistent_data"):
        scene.render.use_persistent_data = resolved_persistent
    return {
        "engine": scene.render.engine,
        "device": getattr(scene.cycles, "device", "GPU"),
        "gpu_backend": backend,
        "samples": int(scene.cycles.samples),
        "threads": int(getattr(scene.render, "threads", ecores)),
        "gpu_denoising_enabled": bool(gpu_denoise_ok and use_gpu_denoising),
        "persistent_data": resolved_persistent,
    }


def is_volume_or_fx_proxy_object(obj: Any) -> bool:
    """Return True for Volume objects or Mesh proxies whose materials carry volumetric shader nodes
    (VOLUME_PRINCIPLED / VOLUME_SCATTER / VOLUME_ABSORPTION) or known FX proxy names, so clay,
    wireframe, and UV-checker material_override passes never turn fog boxes or mist ellipsoids
    into opaque grey blocks.
    """
    if getattr(obj, "type", None) == "VOLUME":
        return True
    low = str(getattr(obj, "name", "") or "").lower()
    if any(
        k in low
        for k in (
            "vdb",
            "volume",
            "fog",
            "mist",
            "veil",
            "hl_cone",
            "beam_cone",
            "rain_curtain",
            "pop_droplet",
            "raindrop",
            "houdini_pop",
            "atmo_domain",
            "glow_box",
        )
    ):
        return True
    if getattr(obj, "type", None) == "MESH":
        data = getattr(obj, "data", None)
        mats = getattr(data, "materials", None) if data is not None else None
        if mats:
            for mat in mats:
                nt = getattr(mat, "node_tree", None) if mat is not None else None
                if nt is None:
                    continue
                for nd in getattr(nt, "nodes", []) or []:
                    if getattr(nd, "type", None) in ("VOLUME_PRINCIPLED", "VOLUME_SCATTER", "VOLUME_ABSORPTION"):
                        return True
    return False


def bind_velocity_attribute(
    mesh: Any,
    velocities: Any,
    *,
    attr_name: str = "velocity",
) -> bool:
    """Bind per-vertex Float32 `(N, 3)` velocity vectors onto a mesh POINT `FLOAT_VECTOR` attribute."""
    import numpy as _np

    arr = _np.asarray(velocities, dtype=_np.float32)
    n_verts = len(mesh.vertices)
    if arr.ndim != 2 or arr.shape != (n_verts, 3) or n_verts == 0:
        return False
    attr = mesh.attributes.get(attr_name)
    if attr is None:
        attr = mesh.attributes.new(name=attr_name, type="FLOAT_VECTOR", domain="POINT")
    attr.data.foreach_set("vector", arr.reshape(-1))
    return True


def add_velocity_deform_motion_blur(
    obj: Any,
    frame_index: int,
    *,
    fps: float = 24.0,
    velocity_scale: float = 1.0,
    attr_name: str = "velocity",
    shutter_clamp: float = 0.5,
    velocities: Any = None,
    mode: str = "shapekey",
) -> Any:
    """Enable true Cycles raytraced deformation motion blur on a frame-swapped varying-topology mesh.

    Cycles ignores custom `velocity` attributes and unkeyframed Geometry Nodes `Scene Time`
    modifiers on per-frame static `hide_render`-swapped OBJ meshes. By default (`mode='shapekey'`),
    this creates `Basis` + `VelShift` (`P + v * velocity_scale / fps`) Shape Keys with LINEAR
    keyframes across `[frame-1: -1.0, frame: 0.0, frame+1: +1.0]` so Cycles natively evaluates
    exact 3D sub-frame vertex streaks across the shutter window `[f - shutter/2 .. f + shutter/2]`.
    Pass `velocity_scale = timescale` for slow-motion sims and ensure object rotation is baked.
    """
    import numpy as _np

    mesh = getattr(obj, "data", None)
    if mode == "shapekey" and mesh is not None and hasattr(mesh, "vertices"):
        nv = len(mesh.vertices)
        vel_arr = None
        if velocities is not None:
            cand = _np.asarray(velocities, dtype=_np.float32)
            if cand.ndim == 2 and cand.shape == (nv, 3):
                vel_arr = cand
        elif nv > 0:
            attr = mesh.attributes.get(attr_name)
            if attr is not None:
                buf = _np.empty(nv * 3, dtype=_np.float32)
                attr.data.foreach_get("vector", buf)
                vel_arr = buf.reshape(nv, 3)

        if vel_arr is not None and nv > 0:
            old_mod = obj.modifiers.get("O3D_VelocityMB")
            if old_mod is not None:
                obj.modifiers.remove(old_mod)
            if getattr(mesh, "shape_keys", None) is not None:
                obj.shape_key_clear()

            base_co = _np.empty(nv * 3, dtype=_np.float32)
            mesh.vertices.foreach_get("co", base_co)
            base_co = base_co.reshape(nv, 3)

            obj.shape_key_add(name="Basis", from_mix=False)
            sk_vel = obj.shape_key_add(name="VelShift", from_mix=False)
            sk_vel.slider_min = -2.0
            sk_vel.slider_max = 2.0
            dt = float(velocity_scale) / max(1.0, float(fps))
            shifted = (base_co + vel_arr * dt).reshape(-1)
            sk_vel.data.foreach_set("co", shifted)

            f_int = int(frame_index)
            sk_vel.value = -1.0
            sk_vel.keyframe_insert(data_path="value", frame=f_int - 1)
            sk_vel.value = 0.0
            sk_vel.keyframe_insert(data_path="value", frame=f_int)
            sk_vel.value = 1.0
            sk_vel.keyframe_insert(data_path="value", frame=f_int + 1)
            if getattr(mesh, "shape_keys", None) is not None:
                set_fcurve_interpolation(mesh.shape_keys, "LINEAR")

            if hasattr(obj, "cycles"):
                if hasattr(obj.cycles, "use_motion_blur"):
                    obj.cycles.use_motion_blur = True
                if hasattr(obj.cycles, "use_deform_motion"):
                    obj.cycles.use_deform_motion = True
                if hasattr(obj.cycles, "motion_steps"):
                    obj.cycles.motion_steps = max(3, int(getattr(obj.cycles, "motion_steps", 3)))
            return sk_vel

    # Fallback: Geometry Nodes Set Position driven by Scene Time (legacy mode='geonodes')
    ng_name = f"O3D_VelMB_{attr_name}_F{int(frame_index):04d}"
    ng = bpy.data.node_groups.get(ng_name)
    if ng is not None:
        bpy.data.node_groups.remove(ng)

    ng = bpy.data.node_groups.new(ng_name, "GeometryNodeTree")
    ng.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    n_in = ng.nodes.new("NodeGroupInput")
    n_in.location = (-680, 0)
    n_out = ng.nodes.new("NodeGroupOutput")
    n_out.location = (420, 0)

    n_time = ng.nodes.new("GeometryNodeInputSceneTime")
    n_time.location = (-680, -220)

    n_sub = ng.nodes.new("ShaderNodeMath")
    n_sub.operation = "SUBTRACT"
    n_sub.inputs[1].default_value = float(frame_index)
    n_sub.location = (-480, -220)

    n_clamp = ng.nodes.new("ShaderNodeClamp")
    n_clamp.inputs["Min"].default_value = -abs(float(shutter_clamp))
    n_clamp.inputs["Max"].default_value = abs(float(shutter_clamp))
    n_clamp.location = (-280, -220)

    n_dt = ng.nodes.new("ShaderNodeMath")
    n_dt.operation = "MULTIPLY"
    n_dt.inputs[1].default_value = float(velocity_scale) / max(1.0, float(fps))
    n_dt.location = (-100, -220)

    n_vel = ng.nodes.new("GeometryNodeInputNamedAttribute")
    n_vel.data_type = "FLOAT_VECTOR"
    n_vel.inputs["Name"].default_value = str(attr_name)
    n_vel.location = (-280, -60)

    n_scale = ng.nodes.new("ShaderNodeVectorMath")
    n_scale.operation = "SCALE"
    n_scale.location = (60, -140)

    n_setpos = ng.nodes.new("GeometryNodeSetPosition")
    n_setpos.location = (240, 0)

    ng.links.new(n_in.outputs["Geometry"], n_setpos.inputs["Geometry"])
    ng.links.new(n_time.outputs["Frame"], n_sub.inputs[0])
    ng.links.new(n_sub.outputs["Value"], n_clamp.inputs["Value"])
    ng.links.new(n_clamp.outputs["Result"], n_dt.inputs[0])
    ng.links.new(n_vel.outputs["Attribute"], n_scale.inputs[0])
    ng.links.new(n_dt.outputs["Value"], n_scale.inputs["Scale"])
    ng.links.new(n_scale.outputs["Vector"], n_setpos.inputs["Offset"])
    ng.links.new(n_setpos.outputs["Geometry"], n_out.inputs["Geometry"])

    mod = obj.modifiers.get("O3D_VelocityMB") or obj.modifiers.new(name="O3D_VelocityMB", type="NODES")
    mod.node_group = ng

    if hasattr(obj, "cycles"):
        if hasattr(obj.cycles, "use_motion_blur"):
            obj.cycles.use_motion_blur = True
        if hasattr(obj.cycles, "use_deform_motion"):
            obj.cycles.use_deform_motion = True
        if hasattr(obj.cycles, "motion_steps"):
            obj.cycles.motion_steps = max(3, int(getattr(obj.cycles, "motion_steps", 3)))
    return mod


def build_spheres_mesh_numpy(
    centers: Any,
    radii: Any,
    mesh_name: str,
    *,
    mat_name: str | None = None,
    subdivisions: int = 2,
    velocities: Any = None,
) -> tuple[Any, Any]:
    """Build a smooth sphere-cloud Mesh in O(1) via NumPy broadcasting (avoids O(N^2) bmesh.ops loops).

    Returns `(mesh, per_vertex_velocities_or_none)` where `per_vertex_velocities` matches
    `len(mesh.vertices)` 1:1 for immediate `bind_velocity_attribute` + `add_velocity_deform_motion_blur`.
    """
    import bmesh
    import numpy as _np

    c_arr = _np.asarray(centers, dtype=_np.float32).reshape(-1, 3)
    n = len(c_arr)
    new_m = bpy.data.meshes.new(mesh_name)
    if n == 0:
        return new_m, (_np.zeros((0, 3), dtype=_np.float32) if velocities is not None else None)

    r_arr = _np.asarray(radii, dtype=_np.float32)
    if r_arr.ndim == 0:
        r_arr = _np.full((n,), float(r_arr), dtype=_np.float32)
    else:
        r_arr = r_arr.reshape(-1)

    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=max(1, int(subdivisions)), radius=1.0)
    unit_v = _np.array([[vt.co.x, vt.co.y, vt.co.z] for vt in bm.verts], dtype=_np.float32)
    unit_f = _np.array([[vt.index for vt in fc.verts] for fc in bm.faces], dtype=_np.int32)
    bm.free()

    nv_u = len(unit_v)
    all_v = unit_v[None, :, :] * r_arr[:, None, None] + c_arr[:, None, :]
    offsets = (_np.arange(n, dtype=_np.int32) * nv_u)[:, None, None]
    all_f = (unit_f[None, :, :] + offsets).reshape(-1, 3)

    new_m.from_pydata(all_v.reshape(-1, 3).tolist(), [], all_f.tolist())
    if mat_name:
        mat = bpy.data.materials.get(mat_name)
        if mat is not None:
            new_m.materials.append(mat)
    if len(new_m.polygons) > 0:
        new_m.polygons.foreach_set("use_smooth", [True] * len(new_m.polygons))

    out_vels = None
    if velocities is not None:
        v_arr = _np.asarray(velocities, dtype=_np.float32).reshape(n, 3)
        out_vels = _np.repeat(v_arr, nv_u, axis=0)
    return new_m, out_vels


def snap_points_to_mesh_surface(
    target_obj: Any,
    probe_points: Any,
    *,
    max_distance: float = 0.05,
    min_normal_z: float | None = None,
) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
    """Project local-space probe points onto `target_obj`'s actual surface faces via `closest_point_on_mesh`.

    Eliminates floating micro-attachments (droplets, rivets, fasteners, moss tufts) on complex CAD/hero meshes.
    Returns a list of `(surface_location, unit_normal)` tuples in `target_obj` local coordinates.
    """
    from mathutils import Vector

    snapped: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
    for pt in probe_points:
        p = Vector((float(pt[0]), float(pt[1]), float(pt[2])))
        hit, loc, norm, _face_idx = target_obj.closest_point_on_mesh(p, distance=float(max_distance))
        if not hit or norm.length < 1e-6:
            continue
        n_unit = norm.normalized()
        if min_normal_z is not None and float(n_unit.z) < float(min_normal_z):
            continue
        snapped.append(((float(loc.x), float(loc.y), float(loc.z)), (float(n_unit.x), float(n_unit.y), float(n_unit.z))))
    return snapped


def import_obj_baked(
    filepath: str | Path,
    *,
    source_up: str = "Y",
    source_forward: str = "NEGATIVE_Z",
) -> list[Any]:
    """Import an OBJ mesh and BAKE its axis conversion rotation/scale into mesh vertices.

    Prevents Blender 5.x `wm.obj_import` +90 deg X object transforms from being wiped out
    when rigid-body or kinematic quaternion keyframes are subsequently applied (VP-10).
    """
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.wm.obj_import(
        filepath=str(Path(filepath).resolve()),
        forward_axis=source_forward,
        up_axis=source_up,
    )
    objs = list(bpy.context.selected_objects)
    for obj in objs:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return objs


def import_gltf_catalog_variants(
    gltf_path: str | Path,
    prefix: str,
    target_coll: Any,
    *,
    target_height_m: float | None = None,
    max_variants: int = 6,
) -> list[Any]:
    """Import a multi-variant botanical catalog glTF (e.g. Poly Haven grass/fern/wildflower packs) cleanly.

    Prevents VP-14 (welding a 7m-8.4m catalog row into one rigid horizontal bar that swings into the
    camera when tilted by wind). Unparents each child plant clump, normalizes real-world height, and
    centers each individual variant cleanly at `(0, 0, 0)` with base at `Z = 0`.
    """
    from mathutils import Matrix, Vector

    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.import_scene.gltf(filepath=str(Path(gltf_path).resolve()))
    imported = list(bpy.context.selected_objects)
    meshes = [o for o in imported if o.type == "MESH"]
    empties = [o for o in imported if o.type != "MESH"]

    for m in meshes:
        mw = m.matrix_world.copy()
        m.parent = None
        m.matrix_world = mw
    for e in empties:
        bpy.data.objects.remove(e, do_unlink=True)

    meshes.sort(key=lambda o: len(o.data.vertices), reverse=True)
    keep = meshes[: max(1, int(max_variants))]
    for drop in meshes[max(1, int(max_variants)) :]:
        bpy.data.objects.remove(drop, do_unlink=True)

    created: list[Any] = []
    for idx, obj in enumerate(keep):
        obj.name = f"{prefix}_v{idx:02d}"
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        verts_co = [v.co for v in obj.data.vertices]
        if not verts_co:
            continue
        if target_height_m is not None and float(target_height_m) > 0.0:
            raw_h = max(v.z for v in verts_co) - min(v.z for v in verts_co)
            eff_scale = float(target_height_m) / max(1e-4, raw_h)
            obj.scale = (eff_scale, eff_scale, eff_scale)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            verts_co = [v.co for v in obj.data.vertices]
        cx = 0.5 * (min(v.x for v in verts_co) + max(v.x for v in verts_co))
        cy = 0.5 * (min(v.y for v in verts_co) + max(v.y for v in verts_co))
        min_z = min(v.z for v in verts_co)
        obj.data.transform(Matrix.Translation(Vector((-cx, -cy, -min_z))))
        obj.data.update()
        for poly in obj.data.polygons:
            poly.use_smooth = True
        for coll in list(obj.users_collection):
            coll.objects.unlink(obj)
        target_coll.objects.link(obj)
        created.append(obj)
    return created


def load_job_from_argv() -> dict[str, Any]:
    """Read the `job.json` payload passed after `--` by `o3d.core.blender_runner`."""
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if not argv:
        raise RuntimeError("Missing job.json path after '--'")
    job_path = Path(argv[0])
    return json.loads(job_path.read_text(encoding="utf-8"))


def write_result_atomic(output_dir: str | Path, payload: dict[str, Any]) -> Path:
    """Atomically write `result.json` into `output_dir`."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / "result.json"
    tmp_path = out_dir / f"result.{os.getpid()}.tmp"
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, result_path)
    return result_path
