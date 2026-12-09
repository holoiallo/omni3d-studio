"""Unified 18-Channel Anime NPR Facial Expression Bus & Multi-Rig Adapter (`bridges/blender/npr_expression_bus.py`).

Zero hardcoded paths. Pure-NumPy curve stylizers (`stylize_mocap_curves_popreq`, `build_procedural_anime_4beat_acting`)
are safely importable outside Blender, while Blender mesh/armature drivers isolate `bpy`/`mathutils` lazily.

Supported rig profiles (auto-detected):
  - `ellen`:   Multi-mesh synced custom anime rigs (`Fac_Eye_*`, `Fac_Ebr_*`, `Fac_Mth_*` + `eyes` gaze bone)
  - `seedsan`: VRM 1.0 manga/comic shape-key rigs (`eye_star`, `eye_zitome`, `cheek_pop`, `lip_a..o`, `look_*`)
  - `vroid1`:  VRM 1.0 VRoid Studio BlendShapes (`Face_Blendshape.Fcl_*` + `J_Adj_L/R_FaceEye`)
  - `vroid0`:  VRM 0.x VRoid Studio BlendShapes (`*.Fcl_*` + `J_Adj_L/R_FaceEye`)
"""

from __future__ import annotations

import math
from typing import Any
import numpy as np

try:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Euler  # type: ignore[import-not-found]
except ImportError:
    bpy = None
    Euler = None

CANONICAL_CHANNELS = [
    "blink_l", "blink_r", "eye_wide", "eye_smile", "eye_half",
    "brow_up", "brow_angry", "brow_sad",
    "aa", "ih", "ou", "ee", "oh",
    "mouth_smile", "mouth_angry", "mouth_surprise",
    "anime_gleam", "anime_blush_puff",
    "gaze_x", "gaze_y",
]


def detect_rig_profile(arm: Any, meshes: list[Any]) -> str:
    sk_names: set[str] = set()
    for m in meshes:
        if m.data and m.data.shape_keys and m.data.shape_keys.key_blocks:
            sk_names.update(kb.name for kb in m.data.shape_keys.key_blocks)
    if "Fac_Mth_Laugh1" in sk_names or "Fac_Eye_LowlidUp" in sk_names:
        return "ellen"
    if "eye_star" in sk_names or "eye_zitome" in sk_names:
        return "seedsan"
    if any(k.startswith("Face_Blendshape.Fcl_") for k in sk_names):
        return "vroid1"
    if any("Fcl_ALL_Joy" in k for k in sk_names):
        return "vroid0"
    return "generic"


def prepare_face_meshes_for_direct_keying(meshes: list[Any]) -> list[Any]:
    """Clear driver animation_data on all face/outline/tongue shape keys so direct F-curves never fight drivers."""
    face_meshes: list[Any] = []
    for m in meshes:
        if m.type == "MESH" and m.data and m.data.shape_keys and m.data.shape_keys.key_blocks:
            sk = m.data.shape_keys
            if sk.animation_data:
                sk.animation_data_clear()
            for kb in sk.key_blocks[1:]:
                kb.slider_min = 0.0
                kb.slider_max = 1.0
                kb.value = 0.0
            face_meshes.append(m)
    return face_meshes


def _set_sk(face_meshes: list[Any], key_substr_or_exact: str, val: float, exact: bool = True) -> None:
    v = float(max(0.0, min(1.0, val)))
    for m in face_meshes:
        kbs = m.data.shape_keys.key_blocks
        if exact:
            if key_substr_or_exact in kbs:
                kbs[key_substr_or_exact].value = v
        else:
            for kb in kbs:
                if kb.name.endswith(key_substr_or_exact):
                    kb.value = v


def apply_canonical_expression_frame(
    arm: Any,
    face_meshes: list[Any],
    profile: str,
    ch: dict[str, float],
    frame: int | None = None,
) -> None:
    for m in face_meshes:
        for kb in m.data.shape_keys.key_blocks[1:]:
            kb.value = 0.0

    bl_l = float(np.clip(ch.get("blink_l", 0.0), 0.0, 1.0))
    bl_r = float(np.clip(ch.get("blink_r", 0.0), 0.0, 1.0))
    e_wide = float(np.clip(ch.get("eye_wide", 0.0), 0.0, 1.0))
    e_smile = float(np.clip(ch.get("eye_smile", 0.0), 0.0, 1.0))
    e_half = float(np.clip(ch.get("eye_half", 0.0), 0.0, 1.0))

    br_up = float(np.clip(ch.get("brow_up", 0.0), 0.0, 1.0))
    br_ang = float(np.clip(ch.get("brow_angry", 0.0), 0.0, 1.0))
    br_sad = float(np.clip(ch.get("brow_sad", 0.0), 0.0, 1.0))

    aa = float(np.clip(ch.get("aa", 0.0), 0.0, 1.0))
    ih = float(np.clip(ch.get("ih", 0.0), 0.0, 1.0))
    ou = float(np.clip(ch.get("ou", 0.0), 0.0, 1.0))
    ee = float(np.clip(ch.get("ee", 0.0), 0.0, 1.0))
    oh = float(np.clip(ch.get("oh", 0.0), 0.0, 1.0))

    m_smile = float(np.clip(ch.get("mouth_smile", 0.0), 0.0, 1.0))
    m_ang = float(np.clip(ch.get("mouth_angry", 0.0), 0.0, 1.0))
    m_surp = float(np.clip(ch.get("mouth_surprise", 0.0), 0.0, 1.0))

    gleam = float(np.clip(ch.get("anime_gleam", 0.0), 0.0, 1.0))
    blush = float(np.clip(ch.get("anime_blush_puff", 0.0), 0.0, 1.0))
    gx = float(np.clip(ch.get("gaze_x", 0.0), -1.0, 1.0))
    gy = float(np.clip(ch.get("gaze_y", 0.0), -1.0, 1.0))

    blink_max = max(bl_l, bl_r, e_smile)
    e_wide_eff = e_wide * (1.0 - blink_max)
    e_half_eff = e_half * (1.0 - blink_max)

    if profile == "ellen":
        sym_blink = min(bl_l, bl_r)
        asym_l = max(0.0, bl_l - sym_blink)
        asym_r = max(0.0, bl_r - sym_blink)
        if e_smile > 0.15:
            _set_sk(face_meshes, "Fac_Eye_R_Wink", max(e_smile * 0.85, asym_r))
            _set_sk(face_meshes, "Fac_Eye_L_Wink", max(e_smile * 0.85, asym_l))
            _set_sk(face_meshes, "Fac_Eye_Close", sym_blink * (1.0 - e_smile * 0.7))
        else:
            _set_sk(face_meshes, "Fac_Eye_Close", sym_blink)
            _set_sk(face_meshes, "eye close L", asym_l)
            _set_sk(face_meshes, "Fac_Eye_R_Close", asym_r)

        _set_sk(face_meshes, "Fac_Eye_R_Open", e_wide_eff * 0.85)
        _set_sk(face_meshes, "Fac_Eye_L_Open", e_wide_eff * 0.85)
        _set_sk(face_meshes, "Fac_Eye_HalfClose", e_half_eff * 0.75)
        _set_sk(face_meshes, "Fac_Eye_Angry", br_ang * 0.65 * (1.0 - blink_max))
        _set_sk(face_meshes, "Fac_Eye_Sad", br_sad * 0.60 * (1.0 - blink_max))
        _set_sk(face_meshes, "Fac_Eye_LowlidUp", max(m_smile * 0.45, gleam * 0.50) * (1.0 - blink_max))

        _set_sk(face_meshes, "Fac_Ebr_L_Up", br_up)
        _set_sk(face_meshes, "Fac_Ebr_R_Up", br_up)
        _set_sk(face_meshes, "Fac_Ebr_Angry", br_ang)
        _set_sk(face_meshes, "Fac_Ebr_Sad", br_sad)

        _set_sk(face_meshes, "Fac_Mth_Aa1", aa * 0.88)
        _set_sk(face_meshes, "Fac_Mth_Ii", ih * 0.85)
        _set_sk(face_meshes, "Fac_Mth_Uu", ou * 0.85)
        _set_sk(face_meshes, "Fac_Mth_Ee", ee * 0.85)
        _set_sk(face_meshes, "Fac_Mth_Oo", max(oh, m_surp * 0.82))
        if m_smile > 0.55 and aa > 0.25:
            _set_sk(face_meshes, "Fac_Mth_Laugh1", min(1.0, m_smile * 0.90))
            _set_sk(face_meshes, "Fac_Mth_Aa1", aa * 0.25)
        else:
            _set_sk(face_meshes, "Fac_Mth_Smile", m_smile * 0.92)
        _set_sk(face_meshes, "Fac_Mth_Angry", m_ang * 0.85)
        if blush > 0.2:
            _set_sk(face_meshes, "Fac_Mth_Triangle", blush * 0.55 * (1.0 - max(aa, oh, m_smile)))

        if arm and "eyes" in arm.pose.bones:
            eb = arm.pose.bones["eyes"]
            eb.location = (gx * 0.035, 0.0, gy * 0.025)
            if frame is not None:
                eb.keyframe_insert(data_path="location", frame=frame)

    elif profile == "seedsan":
        if e_smile > 0.20:
            _set_sk(face_meshes, "eye_smile", e_smile)
            _set_sk(face_meshes, "blink_L", max(0.0, bl_l - e_smile))
            _set_sk(face_meshes, "blink_R", max(0.0, bl_r - e_smile))
        else:
            _set_sk(face_meshes, "blink_L", bl_l)
            _set_sk(face_meshes, "blink_R", bl_r)
        _set_sk(face_meshes, "eye_open", e_wide_eff * 0.90)
        _set_sk(face_meshes, "eye_black_small", e_wide_eff * 0.55)
        _set_sk(face_meshes, "eye_zitome", e_half_eff * 0.85)
        _set_sk(face_meshes, "eye_angry", br_ang * 0.70 * (1.0 - blink_max))
        _set_sk(face_meshes, "eye_star", gleam * 0.90 * (1.0 - blink_max))
        _set_sk(face_meshes, "eye_brow_up", br_up)
        _set_sk(face_meshes, "eye_brow_down", br_ang)
        _set_sk(face_meshes, "face_sad", br_sad * 0.55)
        _set_sk(face_meshes, "cheek", max(m_smile * 0.65, blush * 0.85))
        _set_sk(face_meshes, "cheek_pop", blush * 0.75 * (1.0 - max(aa, oh)))
        _set_sk(face_meshes, "lip_a", aa * 0.90)
        _set_sk(face_meshes, "lip_i", ih * 0.85)
        _set_sk(face_meshes, "lip_u", ou * 0.85)
        _set_sk(face_meshes, "lip_e", ee * 0.85)
        _set_sk(face_meshes, "lip_o", max(oh, m_surp * 0.85))
        _set_sk(face_meshes, "lip_up", m_smile * 0.85 * (1.0 - max(aa, oh) * 0.5))
        _set_sk(face_meshes, "mouth_wide", m_smile * 0.55)
        _set_sk(face_meshes, "lip_down", m_ang * 0.80)
        if gleam > 0.35 and m_smile > 0.35 and aa < 0.2:
            _set_sk(face_meshes, "lip_w", min(0.85, gleam))
        _set_sk(face_meshes, "look_left", max(0.0, gx) * 0.85)
        _set_sk(face_meshes, "look_right", max(0.0, -gx) * 0.85)
        _set_sk(face_meshes, "look_up", max(0.0, gy) * 0.85)
        _set_sk(face_meshes, "look_down", max(0.0, -gy) * 0.85)

    elif profile in ("vroid0", "vroid1"):
        if e_smile > 0.20:
            _set_sk(face_meshes, "Fcl_EYE_Joy_L", max(e_smile, bl_l * 0.5), exact=False)
            _set_sk(face_meshes, "Fcl_EYE_Joy_R", max(e_smile, bl_r * 0.5), exact=False)
        else:
            sym_b = min(bl_l, bl_r)
            _set_sk(face_meshes, "Fcl_EYE_Close", sym_b, exact=False)
            _set_sk(face_meshes, "Fcl_EYE_Close_L", max(0.0, bl_l - sym_b), exact=False)
            _set_sk(face_meshes, "Fcl_EYE_Close_R", max(0.0, bl_r - sym_b), exact=False)
        _set_sk(face_meshes, "Fcl_EYE_Surprised", e_wide_eff * 0.90, exact=False)
        _set_sk(face_meshes, "Fcl_EYE_Angry", max(br_ang * 0.65, e_half_eff * 0.60) * (1.0 - blink_max), exact=False)
        _set_sk(face_meshes, "Fcl_EYE_Sorrow", br_sad * 0.70 * (1.0 - blink_max), exact=False)
        _set_sk(face_meshes, "EyeExtra_On", gleam * 0.95, exact=False)
        _set_sk(face_meshes, "Fcl_EYE_Spread", e_wide_eff * 0.50, exact=False)
        _set_sk(face_meshes, "Fcl_BRW_Surprised", br_up, exact=False)
        _set_sk(face_meshes, "Fcl_BRW_Angry", br_ang, exact=False)
        _set_sk(face_meshes, "Fcl_BRW_Sorrow", br_sad, exact=False)
        _set_sk(face_meshes, "Fcl_BRW_Joy", m_smile * 0.55, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_A", aa * 0.85, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_I", ih * 0.85, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_U", ou * 0.85, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_E", ee * 0.85, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_O", oh * 0.85, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_Surprised", m_surp * 0.85, exact=False)
        if m_smile > 0.55 and aa > 0.20:
            _set_sk(face_meshes, "Fcl_MTH_Joy", m_smile * 0.90, exact=False)
            _set_sk(face_meshes, "Fcl_MTH_A", aa * 0.20, exact=False)
        else:
            _set_sk(face_meshes, "Fcl_MTH_Fun", m_smile * 0.92, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_Angry", m_ang * 0.88, exact=False)
        _set_sk(face_meshes, "Fcl_MTH_Sorrow", br_sad * 0.55 * (1.0 - max(aa, m_smile)), exact=False)
        _set_sk(face_meshes, "Fcl_HA_Fung1", gleam * 0.85, exact=False)

        if arm and Euler is not None:
            for ebn in ("J_Adj_L_FaceEye", "J_Adj_R_FaceEye"):
                if ebn in arm.pose.bones:
                    epb = arm.pose.bones[ebn]
                    epb.rotation_mode = "XYZ"
                    epb.rotation_euler = Euler((math.radians(-gy * 6.5), math.radians(-gx * 8.5), 0.0), "XYZ")
                    if frame is not None:
                        epb.keyframe_insert(data_path="rotation_euler", frame=frame)

    if frame is not None:
        for m in face_meshes:
            for kb in m.data.shape_keys.key_blocks[1:]:
                kb.keyframe_insert(data_path="value", frame=frame)


def stylize_mocap_curves_popreq(raw_seq: list[dict[str, float]], hold_step: int = 2) -> list[dict[str, float]]:
    """Convert raw 24fps linear video facial mocap into Japanese Limited-Animation (`2s` stepped + `1s` snap blink)."""
    n = len(raw_seq)
    out = [{k: float(d.get(k, 0.0)) for k in CANONICAL_CHANNELS} for d in raw_seq]

    for bk in ("blink_l", "blink_r"):
        arr = np.array([d[bk] for d in out], dtype=np.float64)
        clean_b = np.zeros_like(arr)
        i = 1
        while i < n - 1:
            if arr[i] >= 0.36 and arr[i] >= arr[i - 1] and arr[i] >= arr[i + 1]:
                for off, v in [(-1, 0.45), (0, 1.0), (1, 1.0), (2, 0.50), (3, 0.15)]:
                    if 0 <= i + off < n:
                        clean_b[i + off] = max(clean_b[i + off], v)
                i += 5
            else:
                i += 1
        for fi in range(n):
            out[fi][bk] = float(clean_b[fi])

    vowels = ["aa", "ih", "ou", "ee", "oh"]
    for fi in range(n):
        d = out[fi]
        for k in ["eye_wide", "eye_smile", "brow_up", "brow_angry", "brow_sad", "mouth_smile", "mouth_angry", "mouth_surprise"]:
            v = d[k]
            d[k] = 0.0 if v < 0.08 else float(min(1.0, (v ** 0.82) * 1.18))
        v_vals = [d[vk] for vk in vowels]
        top_i = int(np.argmax(v_vals))
        for vi, vk in enumerate(vowels):
            if v_vals[vi] < 0.09:
                d[vk] = 0.0
            elif vi == top_i:
                d[vk] = float(min(1.0, v_vals[vi] * 1.22))
            else:
                d[vk] = float(v_vals[vi] * 0.25)
        if d["mouth_smile"] > 0.58:
            d["anime_gleam"] = max(d["anime_gleam"], min(1.0, (d["mouth_smile"] - 0.45) * 1.6))

    step_keys = [k for k in CANONICAL_CHANNELS if k not in ("blink_l", "blink_r")]
    for fi in range(0, n, hold_step):
        ref = out[fi]
        for s in range(1, hold_step):
            if fi + s < n:
                for k in step_keys:
                    out[fi + s][k] = ref[k]
    return out
