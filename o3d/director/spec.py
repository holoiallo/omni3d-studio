"""Zero-Touch 1-sentence intent compiler -> structured `spec.json`, `asset_manifest.json`, and `timeline.otio`."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from o3d.audio.sfx_library import plan_audio_cues
from o3d.director.otio_export import read_otio_timeline, write_otio_timeline
from o3d.domains import DOMAIN_REGISTRY, build_d1_hard_surface_spec, build_d2_world_spec

VALID_DOMAINS: tuple[str, ...] = ("D1", "D2", "D3", "D4", "D5", "D6", "D7")
VALID_MODES: tuple[str, ...] = ("film", "asset", "webgpu")
VALID_TIERS: tuple[str, ...] = ("lite", "pro", "ultra")

_DURATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(\d+(?:\.\d+)?)\s*(?:秒钟|秒|s\b|sec\b|secs\b|seconds?\b)", re.IGNORECASE),
)

# Priority-ordered keyword cues per domain (bilingual CN/EN).
_DOMAIN_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
        (
        "D7",
        (
            "3dgs",
            "gaussian splat",
            "gaussian",
            "splat",
            "photogrammetry",
            "webgpu",
            "photo scan",
            "web showroom",
            "高斯泼溅",
            "高斯点云",
            "摄影测量",
            "点云重建",
            "实景重建",
            "照片重建",
            "多视角照片",
            "网页展厅",
            "网页浏览",
        ),
    ),
    (
        "D6",
        (
            "build123d",
            "cad",
            "step",
            "stl",
            "urdf",
            "simready",
            "3d print",
            "3d打印",
            "printable",
            "phone stand",
            "bracket",
            "enclosure",
            "gear",
            "参数化",
            "工业零件",
            "机械臂仿真",
            "manifold stl",
            "手机支架",
            "支架",
            "桌摆",
            "齿轮",
            "卡扣",
            "外壳",
            "可打印",
        ),
    ),
    (
        "D5",
        (
            "mograph",
            "npr",
            "cel-shaded",
            "cel shaded",
            "toon",
            "anime",
            "grease pencil",
            "cloner",
            "赛璐璐",
            "三渲二",
            "二次元",
            "动漫",
            "日漫",
            "卡通渲染",
            "风格化",
            "摄影精修",
            "satsuei",
            "图形动效",
            "克隆阵列",
        ),
    ),
    (
        "D3",
        (
            "character",
            "rigging",
            "mocap",
            "bvh",
            "lip-sync",
            "lipsync",
            "viseme",
            "walk cycle",
            "skeleton",
            "角色",
            "人物动画",
            "骨骼绑定",
            "口型同步",
            "动作捕捉",
        ),
    ),
    (
        "D2",
        (
            "forest",
            "ruins",
            "temple",
            "archviz",
            "environment",
            "worldbuilding",
            "landscape",
            "valley",
            "meadow",
            "creek",
            "mountain",
            "misty",
            "dawn",
            "interior",
            "exterior",
            "forest ruins",
            "森林",
            "遗迹",
            "废墟",
            "古庙",
            "建筑表现",
            "室内设计",
            "山谷",
            "溪谷",
            "草甸",
            "林缘",
            "迷雾",
            "清晨",
            "自然场景",
            "大场景",
            "推进长镜头",
        ),
    ),
    (
        "D1",
        (
            "watch",
            "wristwatch",
            "timepiece",
            "mecha",
            "product",
            "macro",
            "hard-surface",
            "hard surface",
            "exploded",
            "titanium",
            "sapphire",
            "escapement",
            "jewelry",
            "supercar",
            "camera",
            "studio ad",
            "腕表",
            "手表",
            "机械表",
            "机甲",
            "硬表面",
            "产品广告",
            "微距",
            "爆炸拆解",
            "爆炸图",
            "影棚",
            "暗调影棚",
            "工业产品",
            "精密机械",
        ),
    ),
    (
        "D4",
        (
            "pyro",
            "fluid",
            "smoke",
            "fire",
            "fracture",
            "voronoi",
            "rbd",
            "destruction",
            "vdb",
            "vfx",
            "water splash",
            "火焰",
            "烟雾",
            "流体",
            "破碎",
            "刚体",
            "特效模拟",
            "坍塌",
        ),
    ),
)


def extract_duration_seconds(prompt: str, *, mode: str = "film") -> float:
    """Extract duration in seconds from prompt text or return a sensible mode default."""
    text = str(prompt or "")
    for pat in _DURATION_PATTERNS:
        m = pat.search(text)
        if m:
            try:
                val = float(m.group(1))
                if 1.0 <= val <= 600.0:
                    return round(val, 2)
            except ValueError:
                pass
    if mode == "asset":
        return 4.0
    if mode == "webgpu":
        return 6.0
    return 12.0


def detect_delivery_mode(prompt: str, explicit_mode: str | None = None) -> str:
    """Detect delivery mode (`film`, `asset`, `webgpu`) from explicit override or prompt cues."""
    if explicit_mode:
        norm = explicit_mode.strip().lower()
        if norm not in VALID_MODES:
            raise ValueError(f"Unsupported delivery mode {explicit_mode!r}; expected one of {VALID_MODES}")
        return norm

    low = (prompt or "").lower()
    if any(k in low for k in ("webgpu", "three.js", "threejs", "browser viewer", "interactive viewer", "网页交互", "浏览器预览", "3dgs")):
        return "webgpu"
    if any(k in low for k in ("game asset", "game-ready", "glb", "fbx", "pbr asset", "prop pack", "游戏资产", "低模", "道具包", "白模资产")):
        return "asset"
    return "film"


def detect_domain(prompt: str, explicit_domain: str | None = None) -> str:
    """Detect primary production domain (`D1`-`D7`) from explicit flag or weighted prompt scoring."""
    if explicit_domain:
        norm = explicit_domain.strip().upper()
        if norm not in VALID_DOMAINS:
            raise ValueError(f"Unsupported domain {explicit_domain!r}; expected one of {VALID_DOMAINS}")
        return norm

    low = (prompt or "").lower()
    scores: dict[str, int] = {d: 0 for d in VALID_DOMAINS}

    # Explicit phrase disambiguation: "爆炸拆解" / "exploded view" is D1 hard-surface, not D4 pyro.
    if any(k in low for k in ("爆炸拆解", "爆炸图", "exploded view", "exploded assembly")):
        scores["D1"] += 6

    for domain, keywords in _DOMAIN_RULES:
        for kw in keywords:
            if kw in low:
                scores[domain] += 2 if len(kw) >= 4 else 1

    best_domain = "D1"
    best_score = -1
    for domain in VALID_DOMAINS:
        if scores[domain] > best_score:
            best_score = scores[domain]
            best_domain = domain
    return best_domain if best_score > 0 else "D1"


def _parse_resolution(res: str | tuple[int, int] | list[int] | None) -> tuple[int, int] | None:
    if res is None:
        return None
    if isinstance(res, (tuple, list)) and len(res) >= 2:
        return (int(res[0]), int(res[1]))
    if isinstance(res, str) and res.strip():
        parts = res.lower().replace("*", "x").split("x")
        if len(parts) == 2:
            return (int(parts[0].strip()), int(parts[1].strip()))
        raise ValueError(f"Invalid resolution string {res!r}; expected 'WxH' e.g. '1920x1080'")
    return None


def _build_generic_domain_spec(
    domain: str,
    prompt: str,
    *,
    mode: str,
    tier: str,
    duration_s: float,
    fps: int,
    resolution: tuple[int, int] | None,
    director_gate: bool,
    project_id: str = "",
) -> dict[str, Any]:
    """Generic physically grounded spec builder for D3-D7 domains."""
    info = DOMAIN_REGISTRY[domain]
    fps = max(12, int(fps))
    total_frames = max(24, int(round(duration_s * fps)))
    seed = int(hashlib.sha256(f"{domain}:{prompt}".encode("utf-8")).hexdigest()[:8], 16) % 100000
    default_res = (1280, 720) if tier == "lite" else ((2560, 1440) if tier == "ultra" else (1920, 1080))
    res = list(resolution or default_res)
    samples = 32 if tier == "lite" else (192 if tier == "ultra" else 64)

    return {
        "schema_version": "1.0.0",
        "project": {
            "id": project_id or f"o3d_{domain.lower()}_{seed}",
            "title": f"{domain} {info['name']}",
            "prompt": prompt,
            "domain": domain,
            "domain_label": info["name"],
            "archetype": f"{domain.lower()}_hero_stage",
            "delivery_mode": mode,
            "tier": tier,
            "director_gate": bool(director_gate),
            "seed": seed,
        },
        "coordinate_system": {
            "units": "metric",
            "up_axis": "+Z",
            "forward_axis": "-Y",
            "scale_meters_per_unit": 1.0,
        },
        "color_management": {
            "display_device": "sRGB",
            "view_transform": "AgX",
            "look": info["default_look"],
            "working_space": "ACEScg",
            "exposure": 0.0,
            "gamma": 1.0,
        },
        "render_profile": {
            "engine": info["default_engine"],
            "samples": samples,
            "resolution": res,
            "fps": fps,
            "frame_start": 1,
            "frame_end": total_frames,
            "duration_s": round(total_frames / fps, 3),
            "output_format": "OPEN_EXR_MULTILAYER" if tier == "ultra" else "PNG",
            "exr_codec": "ZIP",
            "aovs": ["Beauty", "Depth", "Normal"],
        },
        "camera_rig": {
            "preset": "CINEMA_PRIME_50MM_ORBIT",
            "sensor_width_mm": 36.0,
            "focal_length_mm": 50.0,
            "fstop": 4.0,
            "dof_enabled": True,
            "focus_target": "hero_subject",
            "focus_distance_m": 4.0,
            "motion_blur_shutter": 0.5,
            "rig_type": "damped_orbit",
            "keyframes": [
                {"frame": 1, "location": [0.0, -4.2, 1.8], "target": [0.0, 0.0, 1.0], "focal_length_mm": 50.0},
                {"frame": total_frames, "location": [1.8, -3.6, 2.0], "target": [0.0, 0.0, 1.0], "focal_length_mm": 50.0},
            ],
        },
        "lighting": {
            "style": "three_point_physical_studio",
            "world": {"type": "studio_gradient_dark", "background_color": [0.02, 0.022, 0.026], "strength": 0.25},
            "lights": [
                {
                    "id": "key_area",
                    "name": "Key_Softbox",
                    "type": "AREA",
                    "shape": "RECTANGLE",
                    "size_x": 2.4,
                    "size_y": 1.6,
                    "energy_w": 320.0,
                    "color_rgb": [1.0, 0.96, 0.92],
                    "temperature_k": 5500,
                    "location": [3.2, -2.8, 3.6],
                    "target": [0.0, 0.0, 1.0],
                },
                {
                    "id": "rim_area",
                    "name": "Rim_Backlight",
                    "type": "AREA",
                    "shape": "RECTANGLE",
                    "size_x": 1.8,
                    "size_y": 1.0,
                    "energy_w": 220.0,
                    "color_rgb": [0.78, 0.88, 1.0],
                    "temperature_k": 7200,
                    "location": [-2.8, 3.2, 2.8],
                    "target": [0.0, 0.0, 1.0],
                },
            ],
            "negative_fill": [],
            "light_linking": [],
        },
        "materials": [
            {
                "id": "mat_stage_floor",
                "name": "NeutralStageFloor",
                "shader": "openpbr_principled",
                "sockets": {"Base Color": [0.08, 0.085, 0.09, 1.0], "Metallic": 0.0, "Roughness": 0.68},
            },
            {
                "id": "mat_hero_primary",
                "name": "HeroPrimaryOpenPBR",
                "shader": "openpbr_principled",
                "sockets": {"Base Color": [0.55, 0.58, 0.62, 1.0], "Metallic": 0.35, "Roughness": 0.32},
            },
        ],
        "objects": [
            {
                "id": "stage_floor",
                "name": "Stage_Floor",
                "role": "support",
                "archetype": "cyclorama_plane",
                "material_id": "mat_stage_floor",
                "dimensions_m": [16.0, 16.0, 0.02],
                "transform": {"location": [0.0, 0.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
                "grounded": True,
                "static": True,
            },
            {
                "id": "hero_subject",
                "name": f"{domain}_Hero_Subject",
                "role": "hero_subject",
                "archetype": "hero_placeholder",
                "material_id": "mat_hero_primary",
                "dimensions_m": [1.2, 1.2, 1.6],
                "transform": {"location": [0.0, 0.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
                "grounded": True,
                "static": False,
            },
        ],
        "spatial_graph": {
            "coordinate_frame": {"up": "+Z", "forward": "-Y", "units": "meters"},
            "nodes": [
                {"id": "stage_floor", "role": "support", "grounded": True, "static": True},
                {"id": "hero_subject", "role": "hero_subject", "grounded": True, "static": False},
            ],
            "constraints": [
                {"type": "stands_on", "subject": "hero_subject", "target": "stage_floor", "offset_z_m": 0.0, "align_normal": True},
            ],
        },
        "shots": [
            {
                "shot_id": "SH010",
                "name": f"{domain}_Main_Shot",
                "frame_start": 1,
                "frame_end": total_frames,
                "duration_frames": total_frames,
                "duration_s": round(total_frames / fps, 3),
                "camera_name": "MainCamera",
                "lens_mm": 50.0,
                "fstop": 4.0,
                "movement": "damped_orbit",
                "focus_target": "hero_subject",
                "description": prompt,
                "markers": [],
            }
        ],
        "asset_manifest": {
            "schema_version": "1.0.0",
            "domain": domain,
            "archetype": f"{domain.lower()}_hero_stage",
            "assets": [
                {
                    "asset_id": "kit_openpbr_base",
                    "name": "OpenPBR Studio Material Kit",
                    "category": "material_kit",
                    "source_strategy": "procedural_kit",
                    "kit_blend": "assets/kits/kit_openpbr.blend",
                    "license_preference": "CC0",
                }
            ],
        },
        "audio_plan": {"target_lufs": -14.0, "sample_rate": 48000, "cues": []},
        "audit_thresholds": {
            "max_floating_objects": 0,
            "max_interpenetrations": 0,
            "max_missing_textures_ff00ff": 0,
            "max_subject_occlusion_ratio": 0.25,
            "max_agx_highlight_clipping_pct": 1.5,
            "max_non_manifold_fatal": 0,
        },
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def compile_intent(
    prompt: str,
    *,
    domain: str | None = None,
    mode: str | None = None,
    tier: str = "pro",
    director_gate: bool = False,
    duration_s: float | None = None,
    fps: int = 24,
    resolution: str | tuple[int, int] | list[int] | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Compile a 1-sentence natural-language brief into `spec.json`, `asset_manifest.json`, and `timeline.otio`."""
    cleaned_prompt = str(prompt or "").strip()
    if not cleaned_prompt:
        raise ValueError("Prompt must be a non-empty string.")

    norm_tier = (tier or "pro").strip().lower()
    if norm_tier not in VALID_TIERS:
        raise ValueError(f"Unsupported tier {tier!r}; expected one of {VALID_TIERS}")

    resolved_mode = detect_delivery_mode(cleaned_prompt, explicit_mode=mode)
    resolved_domain = detect_domain(cleaned_prompt, explicit_domain=domain)
    resolved_duration = float(duration_s) if (duration_s is not None and float(duration_s) > 0.0) else extract_duration_seconds(cleaned_prompt, mode=resolved_mode)
    resolved_res = _parse_resolution(resolution)

    if resolved_domain == "D1":
        spec = build_d1_hard_surface_spec(
            cleaned_prompt,
            mode=resolved_mode,
            tier=norm_tier,
            duration_s=resolved_duration,
            fps=fps,
            resolution=resolved_res,
            director_gate=director_gate,
        )
    elif resolved_domain == "D2":
        spec = build_d2_world_spec(
            cleaned_prompt,
            mode=resolved_mode,
            tier=norm_tier,
            duration_s=resolved_duration,
            fps=fps,
            resolution=resolved_res,
            director_gate=director_gate,
        )
    else:
        spec = _build_generic_domain_spec(
            resolved_domain,
            cleaned_prompt,
            mode=resolved_mode,
            tier=norm_tier,
            duration_s=resolved_duration,
            fps=fps,
            resolution=resolved_res,
            director_gate=director_gate,
        )

    asset_manifest = spec.get("asset_manifest") or {"schema_version": "1.0.0", "domain": resolved_domain, "assets": []}

    # Auto-populate a 3D spatial external-CC0 SFX & ambience cue sheet so downstream agents always have concrete audio cues.
    existing_audio = spec.get("audio_plan") if isinstance(spec.get("audio_plan"), dict) else {}
    if not existing_audio.get("foley_events") and not existing_audio.get("ambience_beds"):
        cue_sheet = plan_audio_cues(
            cleaned_prompt,
            duration_s=float(spec["render_profile"]["duration_s"]),
            domain=resolved_domain,
            shots=spec.get("shots"),
            target_lufs=float(existing_audio.get("target_lufs", -14.0)),
        )
        spec["audio_plan"] = {
            **existing_audio,
            **cue_sheet,
            "cues": list(cue_sheet.get("foley_events") or []),
        }
    else:
        cue_sheet = existing_audio

    artifacts: dict[str, str] = {}
    otio_summary: dict[str, Any] | None = None

    if out_dir is not None:
        target_dir = Path(out_dir).expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        spec_path = _atomic_write_json(target_dir / "spec.json", spec)
        manifest_path = _atomic_write_json(target_dir / "asset_manifest.json", asset_manifest)
        cue_sheet_path = _atomic_write_json(target_dir / "audio_cue_sheet.json", cue_sheet)
        otio_path = write_otio_timeline(spec, target_dir / "timeline.otio")
        otio_summary = read_otio_timeline(otio_path)
        artifacts = {
            "out_dir": str(target_dir),
            "spec_json": str(spec_path),
            "asset_manifest_json": str(manifest_path),
            "audio_cue_sheet_json": str(cue_sheet_path),
            "timeline_otio": str(otio_path),
        }

    return {
        "ok": True,
        "domain": resolved_domain,
        "delivery_mode": resolved_mode,
        "tier": norm_tier,
        "director_gate": bool(director_gate),
        "duration_s": spec["render_profile"]["duration_s"],
        "fps": spec["render_profile"]["fps"],
        "frame_range": [spec["render_profile"]["frame_start"], spec["render_profile"]["frame_end"]],
        "shot_count": len(spec.get("shots") or []),
        "object_count": len(spec.get("objects") or []),
        "constraint_count": len((spec.get("spatial_graph") or {}).get("constraints") or []),
        "artifacts": artifacts,
        "otio": otio_summary,
        "spec": spec,
    }
