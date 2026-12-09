"""Portable 3D Semantic Matte (`MaskRGB`) & 16-bit `DepthMist` AOV Exporter for AE 2026 Multi-Pass Satsuei.

Runs strictly inside Blender via `o3d.run_queue blender --silent-ecores 4` without mutating the source `.blend`.
Zero hardcoded local drive paths.

Channels exported to `mask_####.png` (Standard sRGB, 8 TAA samples, zero shadows/compositor -> ~0.25s/frame):
  - Red   (1,0,0): Hero character (hair, face, skin, hands, clothing) -> drives AE Backlit Light-Wrap (`パラ`) & skin sculpt.
  - Green (0,1,0): Highlight-protected hero props (soda cans, vending bottles, bright displays) -> isolates Lumetri Highlight Recovery.
  - Blue  (0,0,1): Practical light sources, sparkles, bokeh, illuminated windows & glowing sky -> drives 32-bit Deep Glow & Light Rays.
  - Black (0,0,0): Dark matte environment/architecture.

CRITICAL ANTI-ARTIFACT GUARD (VP-21):
  Automatically hides alpha-blended billboard planes, mist cards, light cones, showcase glass panes, and cast-shadow
  cards (`DEFAULT_HIDE_KEYWORDS`) so they NEVER render as solid black `(0,0,0)` rectangles punching sharp holes
  out of the Blue sky/light matte!
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

try:
    import bpy  # type: ignore[import-not-found]
except ImportError:
    bpy = None


DEFAULT_HERO_PREFIXES = (
    "Hero", "Body", "Face", "Hair", "Chara", "Avatar", "Character", "VRM_",
)

DEFAULT_PROTECT_PREFIXES = (
    "Prop_Protect", "Hero_SodaCan", "SodaCan", "Can_", "Bottle", "Drink",
    "Display_", "Vending_Drinks", "Glass_Prop", "Droplet_",
)

DEFAULT_LIGHT_PREFIXES = (
    "Sky", "BG_Sky", "Backdrop", "Neon", "Lamp", "Bokeh", "Star", "Glow",
    "Sun", "Moon", "Beacon", "Emit_", "Window_Emit", "LightStrip", "DustMote",
)

# Transparent/billboard/volume-proxy occluders that MUST be hidden so they never punch opaque black rectangles in MaskRGB (VP-21)
DEFAULT_HIDE_EXACT_OR_SUBSTR = (
    "WindWisp", "GlassSheen", "Atmosphere", "Glint", "Beam", "ShowcaseGlass",
    "CityMist", "WarmReflection", "CastShadow", "ContactShadow", "MistPlane",
    "FogCard", "LightBeam", "VolCone", "GodRayCard",
)


def should_hide_occluder(name: str, extra_hide: tuple[str, ...] = ()) -> bool:
    """Return True if an object name corresponds to a translucent/billboard occluder that corrupts MaskRGB."""
    low = name.lower()
    for token in DEFAULT_HIDE_EXACT_OR_SUBSTR + extra_hide:
        if token and token.lower() in low:
            return True
    return False


def classify_mesh_channel(
    name: str,
    *,
    hero_prefixes: tuple[str, ...] = DEFAULT_HERO_PREFIXES,
    protect_prefixes: tuple[str, ...] = DEFAULT_PROTECT_PREFIXES,
    light_prefixes: tuple[str, ...] = DEFAULT_LIGHT_PREFIXES,
    mirror_to_protect: bool = True,
    custom_matte: str | None = None,
    has_armature: bool = False,
    is_emissive: bool = False,
) -> str:
    """Classify a mesh object into 'R' (Hero), 'G' (Protected Prop), 'B' (Light/Sky), 'K' (Env), or 'HIDE'."""
    if custom_matte:
        cm = str(custom_matte).strip().upper()
        if cm in ("R", "G", "B", "K", "HIDE"):
            return cm
    low = name.lower()
    if any(name.startswith(p) for p in protect_prefixes) or any(tok in low for tok in ("sodacan", "macrobead", "droplet", "livebead", "slidebead", "fluiddrop", "drink", "bottle")):
        return "G"
    if any(name.startswith(p) for p in hero_prefixes):
        if mirror_to_protect and "mirror" in name.lower():
            return "G"
        return "R"
    if any(name.startswith(p) for p in light_prefixes) or any(tok in low for tok in ("sky", "bokeh", "neon", "lamp", "lightstrip", "headersign", "glow", "glassfront", "window_emit")):
        return "B"
    if has_armature:
        return "R"
    if is_emissive:
        return "B"
    return "K"


def _infer_blender_mesh_traits(obj: Any) -> tuple[bool, bool, bool]:
    """Return `(has_armature, is_emissive, is_translucent_card)` from Blender object modifiers/materials."""
    has_arm = any(getattr(m, "type", "") == "ARMATURE" for m in getattr(obj, "modifiers", ()))
    if not has_arm and getattr(obj, "parent", None) is not None and getattr(obj.parent, "type", "") == "ARMATURE":
        has_arm = True
    is_emit = False
    is_translucent_card = False
    mats = list(getattr(getattr(obj, "data", None), "materials", ()) or ())
    n_verts = len(getattr(getattr(obj, "data", None), "vertices", ()) or ())
    for mat in mats:
        if mat is None or not getattr(mat, "use_nodes", False) or not getattr(mat, "node_tree", None):
            continue
        nodes = getattr(mat.node_tree, "nodes", ())
        has_bsdf = any(n.type in ("BSDF_PRINCIPLED", "BSDF_DIFFUSE") for n in nodes)
        for n in nodes:
            if n.type == "EMISSION":
                strength = float(n.inputs["Strength"].default_value) if "Strength" in n.inputs else 1.0
                if (not has_bsdf and strength >= 1.2) or strength >= 2.0:
                    is_emit = True
            elif n.type == "BSDF_PRINCIPLED":
                em_str = float(n.inputs["Emission Strength"].default_value) if "Emission Strength" in n.inputs else 0.0
                alpha = float(n.inputs["Alpha"].default_value) if "Alpha" in n.inputs else 1.0
                if em_str >= 2.0:
                    is_emit = True
                if n_verts <= 16 and alpha < 0.65 and not is_emit:
                    is_translucent_card = True
            elif n.type == "BSDF_TRANSPARENT" and n_verts <= 16 and not is_emit:
                is_translucent_card = True
    return has_arm, is_emit, is_translucent_card


def _make_flat_emit(name: str, rgb: tuple[float, float, float]):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def export_satsuei_mattes(
    out_dir: str,
    start_frame: int,
    end_frame: int,
    *,
    width: int = 1920,
    height: int = 1080,
    taa_samples: int = 8,
    export_mist: bool = False,
    mist_near_m: float = 6.5,
    mist_far_m: float = 65.0,
    extra_hide: tuple[str, ...] = (),
    hero_prefixes: tuple[str, ...] = DEFAULT_HERO_PREFIXES,
    protect_prefixes: tuple[str, ...] = DEFAULT_PROTECT_PREFIXES,
    light_prefixes: tuple[str, ...] = DEFAULT_LIGHT_PREFIXES,
    preserve_scene: bool = True,
) -> dict:
    """Render anti-aliased `mask_####.png` (and optional 16-bit `mist_####.png`) without mutating saved state."""
    if bpy is None:
        raise RuntimeError("export_satsuei_mattes must be executed inside Blender.")
    sc = bpy.context.scene
    os.makedirs(out_dir, exist_ok=True)

    saved_mats: dict[str, list[Any]] = {}
    saved_hide: dict[str, bool] = {}
    saved_use_comp = bool(getattr(sc.render, "use_compositing", True))
    if preserve_scene:
        for obj in bpy.data.objects:
            saved_hide[obj.name] = bool(obj.hide_render)
            if obj.type == "MESH" and obj.data is not None:
                saved_mats[obj.name] = list(obj.data.materials)

    try:
        sc.render.engine = "BLENDER_EEVEE"
        sc.render.resolution_x = int(width)
        sc.render.resolution_y = int(height)
        sc.render.resolution_percentage = 100
        sc.eevee.taa_render_samples = int(taa_samples)
        try:
            sc.eevee.use_shadows = False
            sc.eevee.use_raytracing = False
        except Exception:
            pass
        try:
            sc.use_nodes = False
        except Exception:
            pass
        try:
            # CRITICAL for Blender 5.x compositing_node_group: sc.use_nodes=False alone does NOT disable compositing!
            sc.render.use_compositing = False
        except Exception:
            pass
        sc.view_settings.view_transform = "Standard"
        sc.view_settings.look = "None"
        sc.view_settings.exposure = 0.0
        sc.view_settings.gamma = 1.0

        if sc.world is None:
            sc.world = bpy.data.worlds.new("O3D_AOV_BlackWorld")
        sc.world.use_nodes = True
        wnt = sc.world.node_tree
        wnt.nodes.clear()
        wout = wnt.nodes.new("ShaderNodeOutputWorld")
        wbg = wnt.nodes.new("ShaderNodeBackground")
        wbg.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        wbg.inputs["Strength"].default_value = 0.0
        wnt.links.new(wbg.outputs["Background"], wout.inputs["Surface"])

        for obj in bpy.data.objects:
            if obj.type == "LIGHT":
                obj.hide_render = True

        mats = {
            "R": _make_flat_emit("O3D_AOV_R_Hero", (1.0, 0.0, 0.0)),
            "G": _make_flat_emit("O3D_AOV_G_Protect", (0.0, 1.0, 0.0)),
            "B": _make_flat_emit("O3D_AOV_B_LightSky", (0.0, 0.0, 1.0)),
            "K": _make_flat_emit("O3D_AOV_K_Env", (0.0, 0.0, 0.0)),
        }
        counts = {"R": 0, "G": 0, "B": 0, "K": 0, "hidden": 0}
        for obj in bpy.data.objects:
            if obj.type != "MESH" or obj.hide_render:
                continue
            custom_matte = obj.get("o3d_matte") if hasattr(obj, "get") else None
            has_arm, is_emit, is_translucent_card = _infer_blender_mesh_traits(obj)
            if custom_matte is None and (should_hide_occluder(obj.name, extra_hide=extra_hide) or is_translucent_card):
                obj.hide_render = True
                counts["hidden"] += 1
                continue
            cls = classify_mesh_channel(
                obj.name,
                hero_prefixes=hero_prefixes,
                protect_prefixes=protect_prefixes,
                light_prefixes=light_prefixes,
                custom_matte=custom_matte,
                has_armature=has_arm,
                is_emissive=is_emit,
            )
            if cls == "HIDE":
                obj.hide_render = True
                counts["hidden"] += 1
                continue
            counts[cls] += 1
            obj.data.materials.clear()
            obj.data.materials.append(mats[cls])

        sc.frame_start = int(start_frame)
        sc.frame_end = int(end_frame)
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_mode = "RGB"
        sc.render.image_settings.color_depth = "8"
        sc.render.image_settings.compression = 15
        sc.render.filepath = os.path.join(out_dir, "mask_")
        bpy.ops.render.render(animation=True)

        if export_mist:
            # World background MUST be white (1.0 = far infinity) during mist pass so empty sky never reads as 0.0 (near camera)!
            wbg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
            wbg.inputs["Strength"].default_value = 1.0
            mist_mat = bpy.data.materials.new("O3D_AOV_DepthMist")
            mist_mat.use_nodes = True
            nt = mist_mat.node_tree
            nt.nodes.clear()
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            cd = nt.nodes.new("ShaderNodeCameraData")
            mr = nt.nodes.new("ShaderNodeMapRange")
            mr.clamp = True
            mr.interpolation_type = "SMOOTHSTEP"
            mr.inputs["From Min"].default_value = float(mist_near_m)
            mr.inputs["From Max"].default_value = float(mist_far_m)
            mr.inputs["To Min"].default_value = 0.0
            mr.inputs["To Max"].default_value = 1.0
            em = nt.nodes.new("ShaderNodeEmission")
            em.inputs["Strength"].default_value = 1.0
            nt.links.new(cd.outputs["View Z Depth"], mr.inputs["Value"])
            nt.links.new(mr.outputs["Result"], em.inputs["Color"])
            nt.links.new(em.outputs["Emission"], out.inputs["Surface"])

            for obj in bpy.data.objects:
                if obj.type != "MESH" or obj.hide_render:
                    continue
                if "dustmote" in obj.name.lower():
                    obj.hide_render = True
                    continue
                obj.data.materials.clear()
                obj.data.materials.append(mist_mat)

            sc.eevee.taa_render_samples = max(4, int(taa_samples) // 2)
            sc.render.image_settings.color_mode = "BW"
            sc.render.image_settings.color_depth = "16"
            sc.render.filepath = os.path.join(out_dir, "mist_")
            bpy.ops.render.render(animation=True)

        return {"ok": True, "out_dir": out_dir, "counts": counts, "export_mist": export_mist}
    finally:
        try:
            sc.render.use_compositing = saved_use_comp
        except Exception:
            pass
        if preserve_scene:
            for obj in bpy.data.objects:
                if obj.name in saved_hide:
                    obj.hide_render = saved_hide[obj.name]
                if obj.name in saved_mats and obj.type == "MESH" and obj.data is not None:
                    obj.data.materials.clear()
                    for m in saved_mats[obj.name]:
                        obj.data.materials.append(m)


def _main() -> None:
    env_params = json.loads(os.environ.get("O3D_PARAMS_JSON", "{}") or "{}") if os.environ.get("O3D_PARAMS_JSON") else {}
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=env_params.get("out_dir"))
    ap.add_argument("--start", type=int, default=int(env_params.get("start_frame", env_params.get("start", 1))))
    _raw_end = env_params.get("end_frame") if env_params.get("end_frame") is not None else env_params.get("end")
    ap.add_argument("--end", type=int, default=int(_raw_end) if _raw_end is not None else None)
    ap.add_argument("--width", type=int, default=int(env_params.get("width", 1920)))
    ap.add_argument("--height", type=int, default=int(env_params.get("height", 1080)))
    ap.add_argument("--samples", type=int, default=int(env_params.get("taa_samples", env_params.get("samples", 8))))
    ap.add_argument("--export-mist", action="store_true", default=bool(env_params.get("export_mist", False)))
    ap.add_argument("--mist-near", type=float, default=float(env_params.get("mist_near_m", env_params.get("mist_near", 6.5))))
    ap.add_argument("--mist-far", type=float, default=float(env_params.get("mist_far_m", env_params.get("mist_far", 65.0))))
    ap.add_argument("--extra-hide", nargs="*", default=list(env_params.get("extra_hide") or []))
    ap.add_argument("--hero-prefixes", nargs="*", default=list(env_params.get("hero_prefixes") or []))
    ap.add_argument("--protect-prefixes", nargs="*", default=list(env_params.get("protect_prefixes") or []))
    ap.add_argument("--light-prefixes", nargs="*", default=list(env_params.get("light_prefixes") or []))
    args = ap.parse_args(argv)
    if not args.out_dir:
        raise ValueError("--out-dir (or O3D_PARAMS_JSON.out_dir) is required.")
    end_f = int(args.end) if args.end is not None else (int(bpy.context.scene.frame_end) if bpy is not None else args.start)
    res = export_satsuei_mattes(
        args.out_dir,
        args.start,
        end_f,
        width=args.width,
        height=args.height,
        taa_samples=args.samples,
        export_mist=args.export_mist,
        mist_near_m=args.mist_near,
        mist_far_m=args.mist_far,
        extra_hide=tuple(args.extra_hide),
        hero_prefixes=tuple(args.hero_prefixes) + DEFAULT_HERO_PREFIXES,
        protect_prefixes=tuple(args.protect_prefixes) + DEFAULT_PROTECT_PREFIXES,
        light_prefixes=tuple(args.light_prefixes) + DEFAULT_LIGHT_PREFIXES,
    )
    receipt = os.environ.get("O3D_RECEIPT_JSON", "").strip()
    if receipt:
        Path(receipt).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[O3D Satsuei AOV] {res}", flush=True)


if __name__ == "__main__":
    _main()
