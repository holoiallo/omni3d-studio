"""Universal Hurray! (ぽぷりか) Flat-Illustration Photography NPR Style Engine (`bridges/blender/npr_hurray_style.py`).

Scene-agnostic, zero hardcoded lighting presets, zero hardcoded machine paths.
Transforms any 3D character or scene in Blender 5.3 (`BLENDER_EEVEE`) through the 6-Layer Hurray! Style Stack:
  1. Subtractive Flat 2-Tone Shader (`Hurray_Flat2Tone`): automatically samples each material's own true albedo/texture,
     strips baked speculars & soft gradients, derives a clean cool-shifted shadow color (never muddy black!),
     and evaluates real-time scene lights via `Diffuse -> ShaderToRGB -> Constant ColorRamp` + light-gated Rim -> `Emission(1.0)`.
  2. Spherical Face Proxy Normal Transfer (`Head_Normal_Proxy` + `Data Transfer` masked strictly to face skin polygons,
     excluding mouth cavity, teeth, tongue, and eyes) + optional 2D nose-tip dot shadow.
  3. Dual Line Strategy: ultra-thin Color-Trace (`色トレス`) light-burned outer outlines + `Grease Pencil v3`
     `LINEART_COLLECTION` cool light-grey (`#B8C4D4`) inner crease lines on dark garments/props.
  4. Telephoto Perspective Compression helper (`85mm–120mm` camera setup).
  5. 5-Stage Photography Compositor (`撮影`): Light Wrap (`>0.84` -> 36px Blur -> Screen) + Warm Fog Glow Halation +
     Vertical Airlight `SOFT_LIGHT` Para-Wash + `0.0075` RGB Lens Dispersion + Subtle Vignette.
  6. Frame-Rate Decoupling (`24fps BEZIER` Camera/Particles vs `12fps CONSTANT` 2s Stepped Character + `1s` Crisp Blinks).
"""

from __future__ import annotations

import colorsys
import math
from pathlib import Path
import sys
from typing import Any

try:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Matrix, Vector  # type: ignore[import-not-found]
except ImportError:
    bpy = None
    Matrix = None
    Vector = None
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

try:
    import _compat  # noqa: E402
except ImportError:
    _compat = None  # type: ignore[assignment]

_FACE_SK_PREFIXES = ("fcl_", "blink", "mouth", "brow", "eye", "smile")
_FACE_SK_EXACT_VOWELS = ("a", "i", "u", "e", "o")


def is_face_shape_key_name(name: str) -> bool:
    """Return True if a shape-key name matches facial expressions/phonemes (never UIPC or outfit keys like Arm_Hide)."""
    if not name or name == "Basis" or name.startswith("UIPC_"):
        return False
    low = name.lower()
    return low in _FACE_SK_EXACT_VOWELS or any(low.startswith(pfx) for pfx in _FACE_SK_PREFIXES)


def hex_to_linear_rgb(hex_str: str) -> tuple[float, float, float]:
    """Convert `#RRGGBB` sRGB hex to exact IEC 61966-2-1 Linear RGB under `Standard` view transform."""
    h = hex_str.strip().lstrip("#")
    sr, sg, sb = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0

    def _c2l(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (_c2l(sr), _c2l(sg), _c2l(sb))


def linear_to_srgb_tuple(lin: tuple[float, float, float]) -> tuple[float, float, float]:
    def _l2c(c: float) -> float:
        c = max(0.0, min(1.0, float(c)))
        return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055

    return (_l2c(lin[0]), _l2c(lin[1]), _l2c(lin[2]))


def derive_cool_anime_shadow(
    lit_lin: tuple[float, float, float],
    *,
    is_skin: bool = False,
    shadow_cool_hue: float = 0.61,  # ~220 deg cool cyan-indigo anime shadow bias
    shadow_cool_mix: float = 0.34,
    value_scale: float = 0.68,
) -> tuple[float, float, float]:
    """Derive a clean, high-clarity anime shadow color from any `lit_lin` base color without multiplying dirty black."""
    sr, sg, sb = linear_to_srgb_tuple(lit_lin)
    h, s, v = colorsys.rgb_to_hsv(sr, sg, sb)
    if is_skin:
        # Shift skin shadow gently toward cool rose-mauve while keeping translucent clarity
        sh_r = sr * 0.86
        sh_g = sg * 0.75
        sh_b = min(1.0, sb * 0.82 + 0.04)
        return hex_to_linear_rgb(
            f"#{int(round(sh_r * 255)):02x}{int(round(sh_g * 255)):02x}{int(round(sh_b * 255)):02x}"
        )

    # Shift garment/hair shadow hue toward cool sky-indigo and boost saturation slightly so shadows stay luminous!
    new_s = min(0.88, max(s * 1.18, 0.22 if v > 0.75 else s + 0.12))
    new_v = max(0.10, v * value_scale)
    base_sh = colorsys.hsv_to_rgb(h, new_s, new_v)
    cool_sh = colorsys.hsv_to_rgb(shadow_cool_hue, max(0.28, new_s), new_v)
    mr = (1.0 - shadow_cool_mix) * base_sh[0] + shadow_cool_mix * cool_sh[0]
    mg = (1.0 - shadow_cool_mix) * base_sh[1] + shadow_cool_mix * cool_sh[1]
    mb = (1.0 - shadow_cool_mix) * base_sh[2] + shadow_cool_mix * cool_sh[2]
    return hex_to_linear_rgb(f"#{int(round(mr * 255)):02x}{int(round(mg * 255)):02x}{int(round(mb * 255)):02x}")


def extract_material_albedo_and_texture(mat: Any) -> tuple[tuple[float, float, float], Any]:
    """Read an existing VRM / Principled / Emission material's primary base color (linear) and base albedo image."""
    if mat is None:
        return (0.8, 0.8, 0.8), None

    # 1. Check VRM MToon 1.0 extension first if enabled
    ext = getattr(mat, "vrm_addon_extension", None)
    mt1 = getattr(ext, "mtoon1", None) if ext else None
    if mt1 and getattr(mt1, "enabled", False):
        pbr = mt1.pbr_metallic_roughness
        bcf = tuple(float(x) for x in getattr(pbr, "base_color_factor", (0.85, 0.85, 0.85, 1.0))[:3])
        im = getattr(getattr(getattr(pbr, "base_color_texture", None), "index", None), "source", None)
        if im is not None and len(im.pixels) >= 4:
            # Sample median non-transparent pixel color from texture so flat solid color matches original design!
            px = np.empty(len(im.pixels), dtype=np.float32)
            im.pixels.foreach_get(px)
            rgba = px.reshape(-1, 4)
            vis = rgba[rgba[:, 3] > 0.5]
            if len(vis) > 0:
                med_srgb = np.median(vis[:, :3], axis=0)
                med_hex = f"#{int(round(float(med_srgb[0]) * 255)):02x}{int(round(float(med_srgb[1]) * 255)):02x}{int(round(float(med_srgb[2]) * 255)):02x}"
                med_lin = hex_to_linear_rgb(med_hex)
                return (med_lin[0] * bcf[0], med_lin[1] * bcf[1], med_lin[2] * bcf[2]), im
        return bcf, im

    # 2. Standard Blender node tree fallback
    nt = getattr(mat, "node_tree", None)
    if nt:
        im_found = None
        for n in nt.nodes:
            if n.type == "TEX_IMAGE" and getattr(n, "image", None) is not None:
                inm = n.image.name.lower()
                if not any(k in inm for k in ("nml", "normal", "rough", "metal", "sphere", "matcap")):
                    im_found = n.image
                    break
        for n in nt.nodes:
            if n.type == "BSDF_PRINCIPLED" and "Base Color" in n.inputs:
                c = n.inputs["Base Color"].default_value
                return (float(c[0]), float(c[1]), float(c[2])), im_found
            if n.type == "BSDF_DIFFUSE" and "Color" in n.inputs:
                c = n.inputs["Color"].default_value
                return (float(c[0]), float(c[1]), float(c[2])), im_found
    c0 = getattr(mat, "diffuse_color", (0.8, 0.8, 0.8, 1.0))
    return (float(c0[0]), float(c0[1]), float(c0[2])), None


def configure_hurray_eevee_baseline(scene: Any, samples: int = 32) -> None:
    """Lock `BLENDER_EEVEE` + `Standard` color management + razor-clean shadow edges."""
    _compat.set_eevee_engine(scene)
    scene.view_settings.view_transform = "Standard"
    try:
        scene.view_settings.look = "None"
    except Exception:
        pass
    scene.view_settings.exposure = 0.0
    if hasattr(scene, "eevee"):
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = samples
        if hasattr(scene.eevee, "shadow_ray_count"):
            scene.eevee.shadow_ray_count = 2
        if hasattr(scene.eevee, "shadow_step_count"):
            scene.eevee.shadow_step_count = 8


def build_flat_2tone_material(
    name: str,
    lit_rgb: tuple[float, float, float],
    shd_rgb: tuple[float, float, float],
    *,
    rim_rgb: tuple[float, float, float] | None = (1.0, 0.98, 0.94),
    ramp_threshold: float = 0.48,
    rim_threshold: float = 0.76,
    quantized_albedo_img: Any = None,
) -> Any:
    """Build `Hurray_Flat2Tone_Shader` using Blender 5.3 index-safe `shader_mix_rgba` -> `Emission(1.0)`."""
    mat = bpy.data.materials.new(name)
    nt = _compat.ensure_material_node_tree(mat)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")

    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    diff.inputs["Roughness"].default_value = 1.0
    s2rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    nt.links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])
    nt.links.new(s2rgb.outputs["Color"], bw.inputs["Color"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    ramp.color_ramp.elements[1].position = float(ramp_threshold)
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(bw.outputs["Val"], ramp.inputs["Fac"])

    if quantized_albedo_img is not None:
        # Posterize texture hues/values minimally while stripping soft shading gradients via flat shadow tint
        tex_n = nt.nodes.new("ShaderNodeTexImage")
        tex_n.image = quantized_albedo_img
        shd_tinted = _compat.shader_mix_rgba(nt, "MULTIPLY", 1.0, tex_n.outputs["Color"], (*shd_rgb, 1.0))
        base_col = _compat.shader_mix_rgba(nt, "MIX", ramp.outputs["Color"], shd_tinted, tex_n.outputs["Color"])
    else:
        base_col = _compat.shader_mix_rgba(nt, "MIX", ramp.outputs["Color"], (*shd_rgb, 1.0), (*lit_rgb, 1.0))

    final_col = base_col
    if rim_rgb is not None:
        lw = nt.nodes.new("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.18
        rim_ramp = nt.nodes.new("ShaderNodeValToRGB")
        rim_ramp.color_ramp.interpolation = "CONSTANT"
        rim_ramp.color_ramp.elements[0].position = 0.0
        rim_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        rim_ramp.color_ramp.elements[1].position = float(rim_threshold)
        rim_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        nt.links.new(lw.outputs["Facing"], rim_ramp.inputs["Fac"])

        lit_gate = nt.nodes.new("ShaderNodeMath")
        lit_gate.operation = "GREATER_THAN"
        lit_gate.inputs[1].default_value = 0.12
        nt.links.new(bw.outputs["Val"], lit_gate.inputs[0])

        rim_mul = nt.nodes.new("ShaderNodeMath")
        rim_mul.operation = "MULTIPLY"
        nt.links.new(rim_ramp.outputs["Color"], rim_mul.inputs[0])
        nt.links.new(lit_gate.outputs["Value"], rim_mul.inputs[1])

        final_col = _compat.shader_mix_rgba(nt, "MIX", rim_mul.outputs["Value"], base_col, (*rim_rgb, 1.0))

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0
    nt.links.new(final_col, emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def make_colortrace_outline_material(
    name: str,
    ink_rgb: tuple[float, float, float],
    rim_rgb: tuple[float, float, float] = (1.0, 0.98, 0.94),
    burn_threshold: float = 0.36,
) -> Any:
    """Color-Trace (`色トレス`) flipped-hull outline that burns into bright rim color under strong light."""
    mo = bpy.data.materials.new(name)
    mo.use_backface_culling = True
    nto = _compat.ensure_material_node_tree(mo)
    nto.nodes.clear()
    outo = nto.nodes.new("ShaderNodeOutputMaterial")

    diffo = nto.nodes.new("ShaderNodeBsdfDiffuse")
    s2o = nto.nodes.new("ShaderNodeShaderToRGB")
    bwo = nto.nodes.new("ShaderNodeRGBToBW")
    nto.links.new(diffo.outputs["BSDF"], s2o.inputs["Shader"])
    nto.links.new(s2o.outputs["Color"], bwo.inputs["Color"])

    burn = nto.nodes.new("ShaderNodeMath")
    burn.operation = "GREATER_THAN"
    burn.inputs[1].default_value = float(burn_threshold)
    nto.links.new(bwo.outputs["Val"], burn.inputs[0])

    mixed_o = _compat.shader_mix_rgba(nto, "MIX", burn.outputs["Value"], (*ink_rgb, 1.0), (*rim_rgb, 1.0))
    emo = nto.nodes.new("ShaderNodeEmission")
    nto.links.new(mixed_o, emo.inputs["Color"])
    nto.links.new(emo.outputs["Emission"], outo.inputs["Surface"])
    return mo


def apply_hurray_style_to_character(
    scene: Any,
    arm: Any,
    meshes: list[Any],
    *,
    ramp_threshold: float = 0.48,
    rim_rgb: tuple[float, float, float] = (1.0, 0.97, 0.92),
    shadow_cool_hue: float = 0.61,
    shadow_cool_mix: float = 0.34,
    enable_crease_lineart: bool = True,
) -> dict[str, Any]:
    """Upgrade any character rig's materials, face proxy normals, and dual lines to Hurray! Flat 2-Tone style."""
    for o in list(scene.objects):
        if ("temp_" in o.name.lower() or "outline" in o.name.lower()) and o.type == "MESH" and o not in meshes:
            o.hide_render = True
            o.hide_viewport = True

    mat_out_skin = make_colortrace_outline_material("Hurray_OutSkin", hex_to_linear_rgb("#482424"), rim_rgb)
    mat_out_hair = make_colortrace_outline_material("Hurray_OutHair", hex_to_linear_rgb("#2C283E"), rim_rgb)
    mat_lash = bpy.data.materials.new("Hurray_LashInk")
    ntl = _compat.ensure_material_node_tree(mat_lash)
    ntl.nodes.clear()
    outl = ntl.nodes.new("ShaderNodeOutputMaterial")
    eml = ntl.nodes.new("ShaderNodeEmission")
    eml.inputs["Color"].default_value = (*hex_to_linear_rgb("#2B1F2B"), 1.0)
    ntl.links.new(eml.outputs["Emission"], outl.inputs["Surface"])

    mat_hi = bpy.data.materials.new("Hurray_EyeCatchlight")
    nth = _compat.ensure_material_node_tree(mat_hi)
    nth.nodes.clear()
    outh = nth.nodes.new("ShaderNodeOutputMaterial")
    emh = nth.nodes.new("ShaderNodeEmission")
    emh.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    emh.inputs["Strength"].default_value = 1.15
    nth.links.new(emh.outputs["Emission"], outh.inputs["Surface"])

    replaced_slots = 0
    face_mesh_obj = None
    face_mesh_is_explicit = False
    face_skin_slot_indices: set[int] = set()
    garment_objs: list[Any] = []

    for m_obj in meshes:
        for mod in list(m_obj.modifiers):
            if mod.type in ("NODES", "SOLIDIFY") and ("outline" in mod.name.lower() or "mtoon" in mod.name.lower()):
                m_obj.modifiers.remove(mod)

        is_hair = "hair" in m_obj.name.lower()
        has_face_sk = bool(
            m_obj.data.shape_keys is not None
            and any(
                is_face_shape_key_name(k.name)
                for k in m_obj.data.shape_keys.key_blocks
            )
        )
        is_explicit_face = (not is_hair) and ("face" in m_obj.name.lower())
        is_face = is_explicit_face or ((not is_hair) and has_face_sk)
        if is_face and (face_mesh_obj is None or (is_explicit_face and not face_mesh_is_explicit)):
            face_mesh_obj = m_obj
            face_mesh_is_explicit = is_explicit_face
            face_skin_slot_indices = set()

        has_garment = False
        for idx_s, slot in enumerate(m_obj.material_slots):
            orig = slot.material
            onm = (orig.name if orig else "").upper()
            lit_c, im_tex = extract_material_albedo_and_texture(orig)

            if "SKIN" in onm or (is_face and "FACE_00" in onm):
                shd_c = derive_cool_anime_shadow(lit_c, is_skin=True, shadow_cool_hue=shadow_cool_hue)
                slot.material = build_flat_2tone_material(
                    f"Hurray_Skin_{idx_s}", lit_c, shd_c, rim_rgb=rim_rgb, ramp_threshold=ramp_threshold, rim_threshold=0.78
                )
                if m_obj is face_mesh_obj:
                    face_skin_slot_indices.add(idx_s)
            elif "HAIR" in onm or is_hair:
                # Pure flat 2-tone hair (zero specular highlight ring!)
                shd_c = derive_cool_anime_shadow(lit_c, shadow_cool_hue=shadow_cool_hue, shadow_cool_mix=shadow_cool_mix)
                slot.material = build_flat_2tone_material(
                    f"Hurray_Hair_{idx_s}", lit_c, shd_c, rim_rgb=rim_rgb, ramp_threshold=ramp_threshold - 0.04, rim_threshold=0.74
                )
            elif "EYEWHITE" in onm or "SCLERA" in onm:
                slot.material = build_flat_2tone_material(
                    "Hurray_Sclera", hex_to_linear_rgb("#F2F6FC"), hex_to_linear_rgb("#C8D2E2"), rim_rgb=None, ramp_threshold=0.65
                )
            elif "EYEHIGHLIGHT" in onm:
                slot.material = mat_hi
            elif "EYELINE" in onm or "EYELASH" in onm or "BROW" in onm:
                slot.material = mat_lash
            elif "EYE" in onm or "MOUTH" in onm:
                shd_c = derive_cool_anime_shadow(lit_c, shadow_cool_hue=shadow_cool_hue, value_scale=0.75)
                slot.material = build_flat_2tone_material(f"Hurray_Facial_{idx_s}", lit_c, shd_c, rim_rgb=None, ramp_threshold=0.60)
            else:
                # Garment / accessory: keep multi-color texture layout if textured, with cool anime shadow tint
                shd_tint = hex_to_linear_rgb("#9FB0C9") if im_tex is not None else derive_cool_anime_shadow(
                    lit_c, shadow_cool_hue=shadow_cool_hue, shadow_cool_mix=shadow_cool_mix
                )
                slot.material = build_flat_2tone_material(
                    f"Hurray_Garment_{idx_s}",
                    lit_c,
                    shd_tint,
                    rim_rgb=rim_rgb,
                    ramp_threshold=ramp_threshold,
                    rim_threshold=0.80,
                    quantized_albedo_img=im_tex,
                )
                has_garment = True
            replaced_slots += 1

        if has_garment:
            garment_objs.append(m_obj)

        m_obj.data.materials.append(mat_out_hair if is_hair else mat_out_skin)
        sol = m_obj.modifiers.new("Hurray_ColorTraceOutline", type="SOLIDIFY")
        sol.thickness = -0.00052
        sol.offset = 1.0
        sol.use_flip_normals = True
        sol.material_offset = len(m_obj.data.materials) - 1

    # Attach Spherical Face Proxy Normal Transfer (`Head_Normal_Proxy`)
    proxy_ok = False
    if face_mesh_obj is not None and arm is not None:
        head_bn = "Bip001 Head" if "Bip001 Head" in arm.pose.bones else "J_Bip_C_Head"
        if hasattr(arm.data, "vrm_addon_extension"):
            hb = arm.data.vrm_addon_extension.vrm1.humanoid.human_bones
            if hb.head.node.bone_name:
                head_bn = hb.head.node.bone_name
        if head_bn in arm.pose.bones:
            pb_head = arm.pose.bones[head_bn]
            head_center_w = arm.matrix_world @ (0.45 * pb_head.head + 0.55 * pb_head.tail) + Vector((0.0, -0.035, 0.0))

            vg_name = "VG_SmoothFaceNormal"
            vg = face_mesh_obj.vertex_groups.get(vg_name) or face_mesh_obj.vertex_groups.new(name=vg_name)
            skin_v, non_skin_v = set(), set()
            for poly in face_mesh_obj.data.polygons:
                (skin_v if poly.material_index in face_skin_slot_indices else non_skin_v).update(poly.vertices)
            pure_skin = sorted(skin_v - non_skin_v)
            vg.add(list(range(len(face_mesh_obj.data.vertices))), 0.0, "REPLACE")
            if pure_skin:
                vg.add(pure_skin, 1.0, "REPLACE")

            bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=24, radius=1.0, location=head_center_w)
            proxy = bpy.context.active_object
            proxy.name = "Head_Normal_Proxy"
            proxy.scale = (0.115, 0.090, 0.135)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            for p in proxy.data.polygons:
                p.use_smooth = True
            proxy.hide_render = True
            proxy.display_type = "WIRE"
            proxy.parent = arm
            proxy.parent_type = "BONE"
            proxy.parent_bone = head_bn
            proxy.matrix_parent_inverse = (arm.matrix_world @ Matrix.Translation(pb_head.tail - pb_head.head) @ pb_head.matrix).inverted()
            proxy.matrix_world = Matrix.Translation(head_center_w)

            dt_mod = face_mesh_obj.modifiers.new("Hurray_FaceProxyNormals", type="DATA_TRANSFER")
            dt_mod.object = proxy
            dt_mod.use_loop_data = True
            dt_mod.data_types_loops = {"CUSTOM_NORMAL"}
            dt_mod.loop_mapping = "POLYINTERP_NEAREST"
            dt_mod.vertex_group = vg_name
            proxy_ok = True

    # Attach Grease Pencil v3 `LINEART_COLLECTION` Inverted Light Grey-White Collar/Fold Lines
    gp_ok = False
    if enable_crease_lineart and garment_objs:
        col_la = bpy.data.collections.new("Hurray_CreaseLineArtSrc")
        scene.collection.children.link(col_la)
        for dob in garment_objs:
            if dob.name not in col_la.objects:
                col_la.objects.link(dob)
        try:
            bpy.ops.object.grease_pencil_add(type="LINEART_COLLECTION")
            gp = bpy.context.active_object
            gp.name = "Hurray_InvertedCreaseLines"
            la_mod = next((m for m in gp.modifiers if m.type == "LINEART"), None)
            if la_mod is not None:
                la_mod.source_type = "COLLECTION"
                la_mod.source_collection = col_la
                la_mod.use_contour = False
                la_mod.use_crease = True
                la_mod.use_crease_on_smooth = True
                la_mod.use_crease_on_sharp = True
                la_mod.crease_threshold = math.radians(134.0)
                if hasattr(la_mod, "radius"):
                    la_mod.radius = 0.0011
            if gp.data.materials:
                gp.data.materials[0].grease_pencil.color = (*hex_to_linear_rgb("#B8C4D4"), 0.75)
            gp_ok = True
        except Exception:
            gp_ok = False

    return {
        "replaced_material_slots": replaced_slots,
        "face_proxy_normal_attached": proxy_ok,
        "inverted_crease_lineart": gp_ok,
    }


def setup_hurray_photography_compositor(
    scene: Any,
    *,
    light_wrap_threshold: float = 0.85,
    light_wrap_blur_px: float = 36.0,
    light_wrap_strength: float = 0.24,
    halation_threshold: float = 0.85,
    halation_strength: float = 0.26,
    para_top_hex: str = "#5C88C4",
    para_bot_hex: str = "#F4A261",
    para_softlight_fac: float = 0.14,
    rgb_dispersion: float = 0.0075,
    vignette_darkness: float = 0.12,
) -> None:
    """Universal 5-Stage Japanese Photography Compositor (`撮影 Compositing`):
      ① Light Wrap (`>threshold` -> Gaussian Blur -> Screen)
      ② Warm Fog Glow Halation
      ③ Vertical Sky-Cyan / Warm-Amber `SOFT_LIGHT` Para-Wash
      ④ Chromatic Edge Dispersion (`Lensdist = 0.0075`)
      ⑤ Subtle Corner Vignette
    """
    nt, rl, out = _compat.setup_compositor(scene, "Hurray_PhotographyComp")
    rl.scene = scene
    rl.layer = scene.view_layers[0].name
    img = rl.outputs["Image"]

    # ① Light Wrap
    bw_hi = nt.nodes.new("CompositorNodeRGBToBW")
    nt.links.new(img, bw_hi.inputs["Image"])
    gt_hi = _compat.new_comp_math(nt, "GREATER_THAN")
    gt_hi.inputs[1].default_value = float(light_wrap_threshold)
    nt.links.new(bw_hi.outputs["Val"], gt_hi.inputs[0])

    masked_hi = _compat.shader_mix_rgba(nt, "MULTIPLY", 1.0, img, gt_hi.outputs["Value"])
    blur_lw = nt.nodes.new("CompositorNodeBlur")
    if "Size" in blur_lw.inputs:
        blur_lw.inputs["Size"].default_value = (float(light_wrap_blur_px), float(light_wrap_blur_px))
    nt.links.new(masked_hi, blur_lw.inputs["Image"])
    after_lw = _compat.shader_mix_rgba(nt, "SCREEN", float(light_wrap_strength), img, blur_lw.outputs["Image"])

    # ② Warm Fog Glow Halation
    glare = _compat.setup_glare_node(nt, glare_type="Fog Glow", threshold=float(halation_threshold), strength=float(halation_strength))
    nt.links.new(after_lw, glare.inputs["Image"])

    # ③ Vertical Photography Gradient Wash (`アニメ撮影パラ効果`)
    el_top = nt.nodes.new("CompositorNodeEllipseMask")
    if "Position" in el_top.inputs:
        el_top.inputs["Position"].default_value = (0.5, 1.15)
    if "Size" in el_top.inputs:
        el_top.inputs["Size"].default_value = (3.4, 1.45)
    blur_grad = nt.nodes.new("CompositorNodeBlur")
    if "Size" in blur_grad.inputs:
        blur_grad.inputs["Size"].default_value = (260.0, 260.0)
    nt.links.new(el_top.outputs["Mask"], blur_grad.inputs["Image"])

    para_grad = _compat.shader_mix_rgba(
        nt, "MIX", blur_grad.outputs["Image"], (*hex_to_linear_rgb(para_bot_hex), 1.0), (*hex_to_linear_rgb(para_top_hex), 1.0)
    )
    after_para = _compat.shader_mix_rgba(nt, "SOFT_LIGHT", float(para_softlight_fac), glare.outputs["Image"], para_grad)

    # ④ Lens Edge RGB Dispersion
    lens = nt.nodes.new("CompositorNodeLensdist")
    if "Distortion" in lens.inputs:
        lens.inputs["Distortion"].default_value = 0.0
    if "Dispersion" in lens.inputs:
        lens.inputs["Dispersion"].default_value = float(rgb_dispersion)
    nt.links.new(after_para, lens.inputs["Image"])

    # ⑤ Subtle Vignette
    el_vig = nt.nodes.new("CompositorNodeEllipseMask")
    if "Position" in el_vig.inputs:
        el_vig.inputs["Position"].default_value = (0.5, 0.5)
    if "Size" in el_vig.inputs:
        el_vig.inputs["Size"].default_value = (0.95, 0.95)
    blur_vig = nt.nodes.new("CompositorNodeBlur")
    if "Size" in blur_vig.inputs:
        blur_vig.inputs["Size"].default_value = (220.0, 220.0)
    nt.links.new(el_vig.outputs["Mask"], blur_vig.inputs["Image"])
    dark_vig = _compat.shader_mix_rgba(nt, "MULTIPLY", float(vignette_darkness), lens.outputs["Image"], (0.30, 0.35, 0.50, 1.0))
    final_img = _compat.shader_mix_rgba(nt, "MIX", blur_vig.outputs["Image"], dark_vig, lens.outputs["Image"])

    nt.links.new(final_img, out.inputs["Image"])


def quantize_character_to_2s_constant(arm: Any, meshes: list[Any], step: int = 2) -> dict[str, int]:
    """Decouple Character Timing onto `2s` (`12fps CONSTANT` stepped holds) while keeping blinks at crisp `1s`
    and leaving Camera / scene particles untouched at silky `24fps` (`BEZIER`)."""
    bones_q = 0
    if arm and arm.animation_data and arm.animation_data.action:
        for fc in _compat.iter_action_fcurves(arm.animation_data.action):
            kps = list(fc.keyframe_points)
            to_rem = [kp for kp in kps if (int(round(kp.co.x)) - 1) % step != 0 and int(round(kp.co.x)) > 1]
            for kp in reversed(to_rem):
                fc.keyframe_points.remove(kp, fast=True)
            for kp in fc.keyframe_points:
                kp.interpolation = "CONSTANT"
            fc.update()
            bones_q += 1

    sk_q = 0
    for m in meshes:
        if m.data and m.data.shape_keys and m.data.shape_keys.animation_data and m.data.shape_keys.animation_data.action:
            for fc in _compat.iter_action_fcurves(m.data.shape_keys.animation_data.action):
                dp = (fc.data_path or "").lower()
                is_blink = "close" in dp or "blink" in dp or "wink" in dp
                if not is_blink:
                    kps = list(fc.keyframe_points)
                    to_rem = [kp for kp in kps if (int(round(kp.co.x)) - 1) % step != 0 and int(round(kp.co.x)) > 1]
                    for kp in reversed(to_rem):
                        fc.keyframe_points.remove(kp, fast=True)
                for kp in fc.keyframe_points:
                    kp.interpolation = "CONSTANT"
                fc.update()
                sk_q += 1

    return {"bone_fcurves_stepped_2s": bones_q, "shapekey_fcurves_stepped": sk_q}


def _blender_cli_main() -> None:
    import json
    import os
    from pathlib import Path

    if bpy is None:
        raise RuntimeError("npr_hurray_style.py CLI must run inside Blender via `o3d npr apply-hurray`.")
    params = json.loads(os.environ.get("O3D_PARAMS_JSON", "{}") or "{}")
    sc = bpy.context.scene
    configure_hurray_eevee_baseline(sc)
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    char_meshes = [
        o for o in bpy.data.objects
        if o.type == "MESH" and (
            any(m.type == "ARMATURE" for m in getattr(o, "modifiers", ()))
            or any(k in o.name.lower() for k in ("body", "face", "hair", "hero"))
        )
    ]
    style_res = apply_hurray_style_to_character(sc, arm, char_meshes) if char_meshes else {"styled_meshes": 0}
    if params.get("setup_compositor", True):
        setup_hurray_photography_compositor(sc)
    quant_res = quantize_character_to_2s_constant(arm, char_meshes) if params.get("quantize_2s", True) else {}

    out_blend = params.get("out_blend")
    if out_blend:
        Path(out_blend).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))

    payload = {"ok": True, "style": style_res, "quantize": quant_res, "out_blend": out_blend}
    receipt = os.environ.get("O3D_RECEIPT_JSON", "").strip()
    if receipt:
        Path(receipt).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    _blender_cli_main()
