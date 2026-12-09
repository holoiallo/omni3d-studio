"""Empirical Data-Driven NPR Character Animation, Facial Acting & 3-Tier Physics Router (`o3d.npr.character_router`).

Zero `bpy`/`mujoco` imports and zero hardcoded drive paths. Resolves all bridge scripts
and `<O3D_HOME>` model/tool paths dynamically from `O3DConfig`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from o3d.config import O3DConfig, get_config

HIGH_DYNAMIC_CUES: tuple[str, ...] = (
    "spin", "kick", "backflip", "frontflip", "somersault", "acrobat", "martial", "sprint", "leap", "dodge",
    "left punch", "right punch", "left jab", "right cross",
    "旋风踢", "空翻", "翻腾", "大跳", "冲刺", "闪避", "左勾拳", "右直拳", "武术", "转身踢", "踢飞", "高踢", "前踢",
)

FINE_HAND_ACTING_CUES: tuple[str, ...] = (
    "wave", "peace", "v sign", "point", "pointing", "grip", "clap", "gesture", "dialogue", "monologue", "talk", "recoil",
    "挥手", "比耶", "剪刀手", "前指", "指认", "握持", "鼓掌", "手势", "对话", "独白", "受惊", "表演",
)

CLOSEUP_FACE_CUES: tuple[str, ...] = (
    "close-up", "closeup", "bust", "portrait", "85mm", "100mm", "135mm", "facial", "expression", "wink", "gaze", "blink",
    "特写", "近景", "半身", "肖像", "面部", "表情", "微表情", "眨眼", "单眼", "眼神",
)

JUMP_FLIGHT_CUES: tuple[str, ...] = (
    "jump", "starjump", "star jump", "leap", "hop", "airborne", "land", "landing", "backflip", "frontflip", "spin kick",
    "跳", "星跳", "腾空", "跃起", "落地", "旋风踢", "空翻",
)

TERRAIN_OR_RIGID_PROP_CUES: tuple[str, ...] = (
    "stairs", "step", "terrace", "uneven", "boulder", "crate", "barrel", "box", "obstacle", "knock", "ragdoll", "collision",
    "台阶", "楼梯", "石阶", "高低不平", "木箱", "箱子", "滚筒", "击飞", "推挤", "碰撞", "障碍",
)

SECONDARY_GARMENT_HAIR_CUES: tuple[str, ...] = (
    "long hair", "ponytail", "twintail", "skirt", "pleated", "cape", "cloak", "coat", "robe", "sudden stop", "brake",
    "长发", "马尾", "双马尾", "裙", "百褶裙", "披风", "斗篷", "长袍", "急停", "甩发",
)

HAIR_CONTACT_INTERACTION_CUES: tuple[str, ...] = (
    "hair tuck", "tuck hair", "behind ear", "brush hair", "hair collision", "libuipc", "ipc hair", "wind hair", "blowing hair",
    "撩发", "拨发", "撩头发", "耳后", "贴脸", "毛发碰撞", "发丝碰撞", "风吹头发", "吹发", "飘发",
)

ELIMINATED_TOOLS_BLOCKED: tuple[str, ...] = (
    "MoMask (RVQ-VAE Text-to-Motion — stiff torso & codebook drift)",
    "Legacy OpenMMLab SMPLer-X-B32 (superseded by FlowHMR 0.46B GRPO + SAM 3D Body + WiLoR / SMPLest-X-Huge)",
    "Rokoko Blender UI Addon (secondary-root double-translation on IK rigs)",
    "RTMW3D Heuristic Vector-Aim Mocap (lacks SO(3) bone twist -> palm-backward & O-leg bugs)",
    "Cross-Proportion Human Actor Video I2V (self-contact misses -> always use target 3D character plate)",
    "Raw Unstylized 24fps Linear Facial Blendshapes (half-lid droop & O-gasp smile false positives)",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _matches_cue(low_text: str, cue: str) -> bool:
    """Match ASCII cues on word/hyphen boundaries so '3-point lighting' or '2s stepped' never misfire."""
    if not cue:
        return False
    if cue.isascii() and any(ch.isalnum() for ch in cue):
        return re.search(rf"(?<![a-z0-9-]){re.escape(cue)}(?![a-z0-9-])", low_text) is not None
    return cue in low_text


def route_npr_character_shot(brief: str, *, cfg: O3DConfig | None = None) -> dict[str, Any]:
    """Route a 3D NPR character animation shot across empirically benchmarked motion, face & 3-tier physics stacks."""
    resolved_cfg = cfg or get_config(force_reload=False, probe_blender=False)
    repo = _repo_root()
    bridges_bl = repo / "bridges" / "blender"
    bridges_ai = repo / "bridges" / "ai3d"
    bridges_ph = repo / "bridges" / "physics"

    low = (brief or "").lower()
    is_closeup = any(_matches_cue(low, c) for c in CLOSEUP_FACE_CUES) and not any(_matches_cue(low, c) for c in JUMP_FLIGHT_CUES)
    is_high_dyn = any(_matches_cue(low, c) for c in HIGH_DYNAMIC_CUES)
    is_hand_act = any(_matches_cue(low, c) for c in FINE_HAND_ACTING_CUES)
    has_jump = any(_matches_cue(low, c) for c in JUMP_FLIGHT_CUES)
    has_tier2 = any(_matches_cue(low, c) for c in TERRAIN_OR_RIGID_PROP_CUES)
    has_uipc_hair = any(_matches_cue(low, c) for c in HAIR_CONTACT_INTERACTION_CUES)
    has_tier3a_garment = any(_matches_cue(low, c) for c in SECONDARY_GARMENT_HAIR_CUES) or has_jump or is_high_dyn

    explicit_silent = any(_matches_cue(low, k) for k in ("silent", "-an", "no audio", "mute", "静音", "无声", "不要音频", "不要生音频", "不加音频"))
    explicit_audio = (not explicit_silent) and any(
        _matches_cue(low, k) for k in ("audio", "sfx", "foley", "sound", "music", "bgm", "voice", "音效", "配乐", "配音", "声音", "拟音")
    )

    # 1. Body & Hand Motion Route
    if is_closeup:
        body_route = {
            "engine": "bust_head_neck_3dof",
            "reason": "85mm-135mm close-up portrait: skip full-body mocap; drive Head + 35% Neck 3D Yaw/Pitch/Roll directly.",
            "empirical_score": "9.6/10",
        }
        hand_route = {"engine": "rest_a_pose_out_of_frame"}
    elif is_high_dyn and not is_hand_act:
        body_route = {
            "engine": "hy_motion",
            "cli": str(resolved_cfg.tools_dir / "hy_motion" / "run_hymotion_1b_local.py"),
            "reason": "High-dynamic spins/acrobatics/strict ego L-R prompts: HY-Motion-1.0 (1.0B) avoids monocular self-occlusion (~8.5s/clip).",
            "empirical_score": "9.4/10",
        }
        hand_route = {"engine": "contextual_smplx_finger_preset"}
    else:
        body_route = {
            "engine": "flowhmr_sam3d_wilor_v3",
            "cli": str(resolved_cfg.tools_dir / "mocap_sota_2026" / "flowhmr" / "run_v2m_demo_generation.py"),
            "converter_bridge": str(bridges_ai / "flowhmr_wilor_to_omni3d.py"),
            "fallback_engine": "gvhmr_smplestx_wilor_v2",
            "fallback_cli": str(resolved_cfg.tools_dir / "mocap_sota" / "run_mocap_sota_v2.py"),
            "stage1_rule": "Render target 3D NPR character neutral plate at 38mm/-4.85m -> First-Frame I2V -> YOLO26m + SAM 3D Body DINOv3 + FlowHMR (0.46B GRPO).",
            "reason": "2026 SOTA Video-to-3D-Mocap: FlowHMR (0.46B GRPO + SAM 3D Body DINOv3 + YOLO26m) + WiLoR 30J hands delivers 11.4x cleaner raw grounding (19mm vs GVHMR 217mm), native 4-ch foot_contacts, realistic jump height, and 40% faster inference (~70s/240f).",
            "empirical_score": "9.8/10",
        }
        hand_route = {"engine": "wilor_30j_grafted_flowhmr_smplh_so3"}

    # 2. Facial Expression Route
    if body_route["engine"] == "hy_motion":
        face_route = {
            "engine": "npr_expression_bus_18ch_procedural",
            "bridge": str(bridges_bl / "npr_expression_bus.py"),
            "stylization": "Popreq 2s stepped hold on brows/mouth + 1s snap blink + multi-mesh (Face/Outline/Tongue) sync.",
        }
    else:
        face_route = {
            "engine": "anime_face_mocap_68pt_popreq2s",
            "extractor": str(bridges_ai / "extract_anime_face_mocap.py"),
            "bridge": str(bridges_bl / "npr_expression_bus.py"),
            "stylization": "Frame 0..3 self-calibration + w_ratio (>=0.995) smile-vs-O-gasp gate + crescent eye_smile + Popreq 2s step.",
        }

    # 3. 3-Tier Physics Route (Tier 3A lightweight Verlet + Tier 3B GPU CUDA libuipc hair/hand/ear collision)
    if is_closeup and not has_uipc_hair:
        physics_route = {"tiers_enabled": [], "note": "Bust close-up requires damped head/neck SLERP only."}
    else:
        tiers: list[str] = [] if is_closeup else ["tier1_physcontact_ik"]
        bridges_used: list[str] = [] if is_closeup else [str(bridges_bl / "phys_contact_ik.py")]
        if has_tier2 and not is_closeup:
            tiers.append("tier2_terrain_ik_and_mujoco_240hz")
            bridges_used.append(str(bridges_ph / "mujoco_rigid_contact.py"))
        if has_tier3a_garment and not is_closeup:
            tiers.append("tier3_192hz_verlet_springbone_and_proxy_cloth")
            bridges_used.append(str(bridges_bl / "npr_secondary_phys.py"))
        if has_uipc_hair:
            tiers.append("tier3b_192hz_libuipc_cuda_hair_collision")
            bridges_used.append(str(bridges_ph / "uipc_hair_solver.py"))
            if str(bridges_bl / "npr_secondary_phys.py") not in bridges_used:
                bridges_used.append(str(bridges_bl / "npr_secondary_phys.py"))
        physics_route = {
            "tiers_enabled": tiers,
            "bridges": bridges_used,
            "root_translation_rule": "Always keyframe world-space `arm.location` (VRoid `use_connect=True` blocks local Hips translation).",
            "cloth_collider_rule": "Use ~160-face low-poly Armature-bound proxy collider (~3.0s bake) instead of 18k-tri raw Body mesh.",
            "uipc_hair_gate": "Run libuipc CUDA 192Hz in isolated `<O3D_HOME>/venv-uipc` with cKDTree t=0 tri-edge clearance, Bishop-Frame reconstruction, and `p99.5_accel <= 2.2 mm/f^2` zero-jitter gate.",
        }

    return {
        "ok": True,
        "brief": brief,
        "retarget_bridge": str(bridges_bl / "npr_character_motion.py"),
        "hurray_style_bridge": str(bridges_bl / "npr_hurray_style.py"),
        "popreq_lookdev_bridge": str(bridges_bl / "npr_popreq_anime.py"),
        "audio_on_demand": {"enabled": explicit_audio, "ffmpeg_flag": None if explicit_audio else "-an"},
        "body_motion_route": body_route,
        "hand_route": hand_route,
        "facial_expression_route": face_route,
        "physics_route": physics_route,
        "eliminated_tools_blocked": list(ELIMINATED_TOOLS_BLOCKED),
    }
