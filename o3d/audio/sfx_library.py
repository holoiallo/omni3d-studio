"""External free CC0 SFX discovery, bilingual cue-sheet planning, and audio sample loading."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

import numpy as np

try:
    from scipy import signal  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    signal = None  # type: ignore[assignment]

try:
    import soundfile as sf  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    sf = None  # type: ignore[assignment]

SAMPLE_RATE = 48000

ROOM_REVERB_PRESETS: dict[str, dict[str, Any]] = {
    "studio_tight": {
        "rt60_s": 0.45,
        "pre_delay_ms": 8.0,
        "damping_hz": 6800.0,
        "wet_mix": 0.16,
        "description": "Tight acoustic studio room for macro product & watch Foley",
    },
    "forest_open": {
        "rt60_s": 1.15,
        "pre_delay_ms": 22.0,
        "damping_hz": 3600.0,
        "wet_mix": 0.24,
        "description": "Open outdoor woodland / ruins reflection field",
    },
    "canyon_storm": {
        "rt60_s": 2.15,
        "pre_delay_ms": 38.0,
        "damping_hz": 2800.0,
        "wet_mix": 0.30,
        "description": "Wide stormy cliffside / mountain valley slapback & long tail",
    },
    "hall_cathedral": {
        "rt60_s": 2.80,
        "pre_delay_ms": 30.0,
        "damping_hz": 3200.0,
        "wet_mix": 0.34,
        "description": "Large reverberant stone interior / ancient hall",
    },
    "industrial_metal": {
        "rt60_s": 1.45,
        "pre_delay_ms": 16.0,
        "damping_hz": 5800.0,
        "wet_mix": 0.26,
        "description": "Bright metallic warehouse / forge / mechanical workshop",
    },
    "cyber_alley": {
        "rt60_s": 1.35,
        "pre_delay_ms": 20.0,
        "damping_hz": 4400.0,
        "wet_mix": 0.28,
        "description": "Wet concrete urban alleyway with rain slap reflections",
    },
}

# Bilingual cues -> (ambience queries, foley event templates, room preset)
_AMBIENCE_RULES: tuple[tuple[tuple[str, ...], str, str, float], ...] = (
    (
        ("rain", "storm", "thunder", "downpour", "暴雨", "大雨", "雨夜", "雷暴", "雷雨", "下雨"),
        "rain storm thunder",
        "canyon_storm",
        -9.5,
    ),
    (
        ("fire", "flame", "pyro", "campfire", "forge", "lava", "molten", "火焰", "篝火", "熔岩", "锻造", "燃烧"),
        "fire crackle burning",
        "industrial_metal",
        -11.0,
    ),
    (
        ("forest", "woodland", "ruins", "temple", "jungle", "valley", "pine", "cliff", "森林", "遗迹", "古松", "山谷", "悬崖", "山风"),
        "forest wind ambience",
        "forest_open",
        -10.5,
    ),
    (
        ("ocean", "sea", "wave", "beach", "river", "waterfall", "海浪", "海洋", "河流", "瀑布"),
        "ocean waves water ambience",
        "forest_open",
        -10.0,
    ),
    (
        ("car", "race car", "racing", "drift", "highway", "viaduct", "hairpin", "飙车", "漂移", "赛车", "高架", "发卡弯"),
        "city rain street ambience",
        "cyber_alley",
        -10.5,
    ),
    (
        ("neon", "cyber", "city", "alley", "street", "mech", "赛博", "霓虹", "城市", "机甲", "雨巷"),
        "city rain street ambience",
        "cyber_alley",
        -10.5,
    ),
    (
        ("watch", "clock", "timepiece", "escapement", "tourbillon", "腕表", "手表", "机械表", "钟表", "精密机械"),
        "clockwork ticking mechanical",
        "studio_tight",
        -13.0,
    ),
    (
        ("cathedral", "hall", "castle", "dungeon", "cave", "教堂", "大殿", "洞穴", "地牢"),
        "dark room ambience wind",
        "hall_cathedral",
        -11.5,
    ),
)

_FOLEY_RULES: tuple[tuple[tuple[str, ...], dict[str, Any]], ...] = (
    (
        ("engine", "race car", "sports car", "revving", "exhaust", "v8", "v10", "rally", "引擎", "轰鸣", "排气", "声浪", "赛车"),
        {
            "kind": "engine",
            "query": "car engine",
            "provider_hint": "cc0_sfx",
            "fallback_query": "engine loop",
            "sub_bass_layer": True,
            "reverb_send": 0.28,
            "gain": 1.15,
        },
    ),
    (
        ("tire", "tyre", "skid", "screech", "drift", "burnout", "轮胎", "漂移", "嘶鸣", "打滑"),
        {
            "kind": "skid",
            "query": "tire screech skid",
            "provider_hint": "cc0_sfx",
            "fallback_query": "car brake skid",
            "sub_bass_layer": False,
            "reverb_send": 0.24,
            "gain": 0.95,
        },
    ),
    (
        ("turbo", "backfire", "blow-off", "blow off", "gearshift", "涡轮", "泄压", "回火", "换挡"),
        {
            "kind": "whoosh",
            "query": "whoosh air hiss",
            "provider_hint": "cc0_sfx",
            "fallback_query": "swish whoosh",
            "sub_bass_layer": False,
            "reverb_send": 0.20,
            "gain": 0.88,
        },
    ),
    (
        ("shatter", "fracture", "rbd", "break", "crumble", "debris", "stone", "rock", "破碎", "碎石", "崩裂", "坍塌", "巨石"),
        {
            "kind": "rubble",
            "query": "breaking rock shatter",
            "provider_hint": "cc0_sfx",
            "fallback_query": "stone rock shatter crumble",
            "sub_bass_layer": True,
            "reverb_send": 0.34,
            "gain": 1.15,
        },
    ),
    (
        ("impact", "hit", "slam", "punch", "drop", "crash", "explosion", "blast", "撞击", "落地", "重击", "爆炸", "冲击"),
        {
            "kind": "impact",
            "query": "impact metal heavy",
            "provider_hint": "cc0_sfx",
            "fallback_query": "metal impact explosion",
            "sub_bass_layer": True,
            "reverb_send": 0.32,
            "gain": 1.25,
        },
    ),
    (
        ("metal", "armor", "gauntlet", "sword", "blade", "steel", "anvil", "hammer", "金属", "护手", "盔甲", "刀剑", "铁砧", "钢铁"),
        {
            "kind": "impact",
            "query": "metal hammer clang",
            "provider_hint": "cc0_sfx",
            "fallback_query": "metal clang hit",
            "sub_bass_layer": False,
            "reverb_send": 0.28,
            "gain": 1.0,
        },
    ),
    (
        ("gear", "servo", "mech", "robot", "mechanical", "piston", "clockwork", "watch", "齿轮", "机械", "机甲", "机械臂", "发条", "腕表"),
        {
            "kind": "servo",
            "query": "mechanism click switch",
            "provider_hint": "cc0_sfx",
            "fallback_query": "mechanical gear clock",
            "sub_bass_layer": False,
            "reverb_send": 0.18,
            "gain": 0.85,
        },
    ),
    (
        ("whiskey", "whisky", "scotch", "bourbon", "cocktail", "ice cube", "ice cubes", "tumbler", "威士忌", "冰块", "水晶杯", "鸡尾酒", "酒液"),
        {
            "kind": "glass_ice",
            "query": "ice in glass clink",
            "provider_hint": "openverse_audio",
            "fallback_query": "ice cubes glass",
            "sub_bass_layer": False,
            "reverb_send": 0.18,
            "gain": 0.90,
        },
    ),
    (
        ("water", "splash", "fluid", "flip", "puddle", "liquid", "rain", "水花", "流体", "溅水", "液体", "水洼"),
        {
            "kind": "splash",
            "query": "water splash",
            "provider_hint": "cc0_sfx",
            "fallback_query": "water splash liquid",
            "sub_bass_layer": False,
            "reverb_send": 0.25,
            "gain": 0.95,
        },
    ),
    (
        ("whoosh", "swish", "cloak", "cloth", "cape", "fly", "orbit", "swoosh", "wind", "披风", "斗篷", "挥动", "呼啸", "甩镜", "掠过"),
        {
            "kind": "whoosh",
            "query": "swish whoosh",
            "provider_hint": "cc0_sfx",
            "fallback_query": "whoosh wind swish",
            "sub_bass_layer": False,
            "reverb_send": 0.24,
            "gain": 0.90,
        },
    ),
    (
        ("footstep", "walk", "run", "step", "march", "脚步", "行走", "奔跑", "踏步"),
        {
            "kind": "rubble",
            "query": "footstep concrete",
            "provider_hint": "cc0_sfx",
            "fallback_query": "footstep gravel stone",
            "sub_bass_layer": False,
            "reverb_send": 0.22,
            "gain": 0.80,
        },
    ),
    (
        ("thunder", "lightning", "雷", "雷声", "闪电"),
        {
            "kind": "impact",
            "query": "thunder clap rumble",
            "provider_hint": "openverse_audio",
            "fallback_query": "thunder storm",
            "sub_bass_layer": True,
            "reverb_send": 0.42,
            "gain": 1.10,
        },
    ),
    (
        ("chime", "bell", "crystal", "glass", "sapphire", "magic", "rune", "铃", "钟声", "水晶", "宝石", "符文", "魔法"),
        {
            "kind": "chime",
            "query": "bell chime",
            "provider_hint": "cc0_sfx",
            "fallback_query": "bell chime crystal",
            "sub_bass_layer": False,
            "reverb_send": 0.38,
            "gain": 0.78,
        },
    ),
)

_PRESET_DEFAULT_CUES: dict[str, dict[str, Any]] = {
    "d1_beverage_glass": {
        "room_reverb": "studio_tight",
        "ambience": [],
        "highpass_hz": 120.0,
        "foley": [
            {"kind": "glass_ice", "query": "ice in glass clink", "provider_hint": "openverse_audio", "time_ratio": 0.08, "pos": [-0.08, 0.55, 0.04], "gain": 0.92},
            {"kind": "glass_ice", "query": "ice cubes glass shake", "provider_hint": "openverse_audio", "time_ratio": 0.48, "pos": [0.06, 0.50, 0.05], "gain": 0.84},
            {"kind": "glass_ice", "query": "ice cubes glass", "provider_hint": "openverse_audio", "time_ratio": 0.74, "pos": [-0.04, 0.45, 0.05], "gain": 0.72},
        ],
    },
    "d1_watch": {
        "room_reverb": "studio_tight",
        "ambience": [{"query": "clockwork ticking mechanical", "provider_hint": "openverse_audio", "gain_db": -12.0}],
        "foley": [
            {"kind": "tick", "query": "click mechanism", "provider_hint": "cc0_sfx", "time_ratio": 0.12, "pos": [-0.3, 0.9, 0.0], "gain": 0.75},
            {"kind": "servo", "query": "mechanism switch", "provider_hint": "cc0_sfx", "time_ratio": 0.35, "pos": [0.35, 1.0, 0.1], "gain": 0.85},
            {"kind": "tick", "query": "click mechanism", "provider_hint": "cc0_sfx", "time_ratio": 0.60, "pos": [0.2, 0.9, 0.0], "gain": 0.75},
            {"kind": "chime", "query": "bell chime", "provider_hint": "cc0_sfx", "time_ratio": 0.82, "pos": [0.0, 1.1, 0.2], "gain": 0.65},
        ],
    },
    "d2_nature": {
        "room_reverb": "forest_open",
        "highpass_hz": 95.0,
        "ambience": [
            {"query": "wind leaves forest breeze", "provider_hint": "openverse_audio", "gain_db": -7.0},
            {"query": "creek stream water nature", "provider_hint": "openverse_audio", "gain_db": -9.0},
            {"query": "Spring Birds Forest", "provider_hint": "openverse_audio", "gain_db": -11.5},
        ],
        "foley": [
            {"kind": "wind", "query": "wind leaves forest breeze", "provider_hint": "openverse_audio", "time_ratio": 0.16, "pos": [-2.6, 3.0, 2.0], "gain": 0.36},
            {"kind": "wind", "query": "wind leaves forest breeze", "provider_hint": "openverse_audio", "time_ratio": 0.58, "pos": [2.4, 2.6, 1.5], "gain": 0.32},
        ],
    },
    "d2_ruins": {
        "room_reverb": "forest_open",
        "ambience": [{"query": "forest wind ambience", "provider_hint": "openverse_audio", "gain_db": -10.0}],
        "foley": [
            {"kind": "whoosh", "query": "swish whoosh", "provider_hint": "cc0_sfx", "time_ratio": 0.20, "pos": [-2.2, 2.8, 1.4], "gain": 0.85},
            {"kind": "rubble", "query": "footstep gravel", "provider_hint": "cc0_sfx", "time_ratio": 0.48, "pos": [0.6, 2.0, 0.0], "gain": 0.70},
            {"kind": "chime", "query": "bell chime", "provider_hint": "cc0_sfx", "time_ratio": 0.74, "pos": [2.0, 3.6, 1.8], "gain": 0.60},
        ],
    },
    "d4_mech_drop": {
        "room_reverb": "cyber_alley",
        "ambience": [{"query": "rain storm thunder", "provider_hint": "openverse_audio", "gain_db": -9.5}],
        "foley": [
            {"kind": "whoosh", "query": "swish whoosh", "provider_hint": "cc0_sfx", "time_ratio": 0.18, "pos": [0.0, 2.2, 4.5], "gain": 0.95},
            {"kind": "impact", "query": "impact metal heavy", "provider_hint": "cc0_sfx", "time_ratio": 0.32, "pos": [0.0, 2.0, 0.0], "gain": 1.35, "sub_bass_layer": True},
            {"kind": "splash", "query": "water splash", "provider_hint": "cc0_sfx", "time_ratio": 0.36, "pos": [-1.2, 2.1, 0.2], "gain": 1.0},
            {"kind": "rubble", "query": "breaking rock", "provider_hint": "cc0_sfx", "time_ratio": 0.42, "pos": [0.8, 2.3, 0.1], "gain": 1.05, "sub_bass_layer": True},
            {"kind": "servo", "query": "mechanism click", "provider_hint": "cc0_sfx", "time_ratio": 0.68, "pos": [-0.4, 2.0, 1.5], "gain": 0.85},
        ],
    },
    "d5_mograph": {
        "room_reverb": "studio_tight",
        "ambience": [{"query": "sci-fi computer ambience", "provider_hint": "openverse_audio", "gain_db": -13.0}],
        "foley": [
            {"kind": "impact", "query": "impact punch", "provider_hint": "cc0_sfx", "time_ratio": 0.05, "pos": [0.0, 1.5, 0.0], "gain": 1.0, "sub_bass_layer": True},
            {"kind": "whoosh", "query": "swish whoosh", "provider_hint": "cc0_sfx", "time_ratio": 0.30, "pos": [-1.2, 1.4, 0.3], "gain": 0.90},
            {"kind": "tick", "query": "click interface", "provider_hint": "cc0_sfx", "time_ratio": 0.55, "pos": [0.9, 1.5, 0.2], "gain": 0.80},
            {"kind": "whoosh", "query": "swish whoosh", "provider_hint": "cc0_sfx", "time_ratio": 0.78, "pos": [1.2, 1.4, 0.3], "gain": 0.90},
        ],
    },
    "d4_vehicle_drift": {
        "room_reverb": "cyber_alley",
        "ambience": [{"query": "city rain street ambience", "provider_hint": "openverse_audio", "gain_db": -10.5}],
        "foley": [
            {"kind": "engine", "query": "car engine", "provider_hint": "cc0_sfx", "time_ratio": 0.08, "pos": [1.5, 2.2, 0.4], "gain": 1.15, "sub_bass_layer": True},
            {"kind": "skid", "query": "tire screech skid", "provider_hint": "cc0_sfx", "time_ratio": 0.42, "pos": [-0.8, 1.8, 0.2], "gain": 0.95},
            {"kind": "splash", "query": "water splash", "provider_hint": "cc0_sfx", "time_ratio": 0.56, "pos": [-1.2, 1.6, 0.3], "gain": 0.92},
            {"kind": "whoosh", "query": "whoosh air hiss", "provider_hint": "cc0_sfx", "time_ratio": 0.78, "pos": [-1.8, 2.5, 0.5], "gain": 0.88},
        ],
    },
    "studio_generic": {
        "room_reverb": "studio_tight",
        "ambience": [{"query": "room ambience air", "provider_hint": "openverse_audio", "gain_db": -14.0}],
        "foley": [
            {"kind": "servo", "query": "mechanism click", "provider_hint": "cc0_sfx", "time_ratio": 0.25, "pos": [0.0, 1.4, 0.0], "gain": 0.80},
            {"kind": "chime", "query": "bell chime", "provider_hint": "cc0_sfx", "time_ratio": 0.72, "pos": [0.4, 1.5, 0.3], "gain": 0.65},
        ],
    },
}


def load_audio_file(
    path: str | Path,
    *,
    target_sr: int = SAMPLE_RATE,
    mono: bool = False,
    max_duration_s: float | None = None,
) -> tuple[np.ndarray, int]:
    """Decode WAV/FLAC/OGG/MP3/AIFF into float64 numpy array at `target_sr` (with ffmpeg fallback)."""
    fpath = Path(path).expanduser().resolve()
    if not fpath.is_file():
        raise FileNotFoundError(f"Audio sample file not found: {fpath}")

    data: np.ndarray
    sr: int
    try:
        with sf.SoundFile(str(fpath)) as sfile:
            sr = int(sfile.samplerate)
            read_frames = -1
            if max_duration_s is not None and max_duration_s > 0.0:
                read_frames = max(64, int(round(float(max_duration_s) * sr)))
            raw = sfile.read(frames=read_frames, dtype="float64", always_2d=True)
        data = np.asarray(raw, dtype=np.float64)
    except Exception:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_wav = Path(tf.name)
        try:
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(fpath)]
            if max_duration_s is not None and max_duration_s > 0.0:
                cmd.extend(["-t", f"{float(max_duration_s):.3f}"])
            cmd.extend(["-ar", str(target_sr), "-ac", "2", str(tmp_wav)])
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode != 0 or not tmp_wav.is_file():
                raise RuntimeError(f"ffmpeg decode failed for {fpath}: {proc.stderr[-300:]}")
            raw, sr = sf.read(str(tmp_wav), dtype="float64", always_2d=True)
            data = np.asarray(raw, dtype=np.float64)
        finally:
            tmp_wav.unlink(missing_ok=True)

    if data.size == 0:
        return (np.zeros((0,), dtype=np.float64) if mono else np.zeros((0, 2), dtype=np.float64)), target_sr

    if sr != target_sr:
        g = math.gcd(int(sr), int(target_sr))
        up = int(target_sr) // g
        down = int(sr) // g
        cols = [signal.resample_poly(data[:, ch], up, down) for ch in range(data.shape[1])]
        data = np.stack(cols, axis=1).astype(np.float64)
        sr = target_sr

    if mono:
        return np.mean(data, axis=1).astype(np.float64), sr
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    return data, sr


def search_external_sfx(
    query: str,
    *,
    role: str = "any",
    provider: str | None = None,
    limit: int = 10,
    hub_runtime: Any | None = None,
) -> dict[str, Any]:
    """Search external free CC0 SFX libraries (`openverse_audio`, `cc0_sfx`, `audio`, `local`) with role ranking."""
    from o3d.hub.providers import HubRuntime

    runtime = hub_runtime if hub_runtime is not None else HubRuntime()
    norm_role = (role or "any").strip().lower()
    if provider:
        providers = [provider]
    elif norm_role == "ambience":
        providers = ["local", "openverse_audio", "audio", "cc0_sfx"]
    elif norm_role == "foley":
        providers = ["local", "cc0_sfx", "openverse_audio", "audio"]
    else:
        providers = ["local", "openverse_audio", "cc0_sfx", "audio"]

    items: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    seen: set[str] = set()
    fetch_limit = max(6, int(limit) * 2)

    for prov in providers:
        if len(items) >= fetch_limit:
            break
        res = runtime.registry.search(query, domain="audio", provider=prov, limit=max(4, int(limit)))
        warnings.extend(res.get("warnings") or [])
        for rec in res.get("items") or []:
            key = str(rec.get("url") or rec.get("path") or f"{rec.get('provider')}:{rec.get('id')}").lower()
            if key in seen:
                continue
            seen.add(key)
            extra = rec.get("extra") if isinstance(rec.get("extra"), dict) else {}
            dur_s = extra.get("duration_s")
            rec_role = str(extra.get("role") or "foley")
            # Score role match softly so ambience favors long stems and foley favors crisp clips
            score = 10.0
            if norm_role == "ambience":
                if rec_role == "ambience":
                    score += 8.0
                if isinstance(dur_s, (int, float)):
                    if 6.0 <= dur_s <= 90.0:
                        score += 8.0
                    elif dur_s > 180.0:
                        score -= 7.0
                    elif dur_s < 2.5:
                        score -= 6.0
            elif norm_role == "foley":
                if rec_role == "foley":
                    score += 8.0
                if isinstance(dur_s, (int, float)):
                    if 0.15 <= dur_s <= 8.0:
                        score += 8.0
                    elif dur_s > 25.0:
                        score -= 9.0
            if str(rec.get("license", "")).upper().startswith("CC0"):
                score += 4.0
            rec_copy = dict(rec)
            rec_copy["_rank_score"] = score
            items.append(rec_copy)

    items.sort(key=lambda r: -float(r.get("_rank_score", 0.0)))
    cleaned = []
    for r in items[: max(1, int(limit))]:
        r.pop("_rank_score", None)
        cleaned.append(r)

    return {
        "ok": True,
        "query": query,
        "role": norm_role,
        "count": len(cleaned),
        "items": cleaned,
        "warnings": warnings,
    }


_ASCII_WORD_RE = re.compile(r"^[a-z0-9 _-]+$")
_DURATION_RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[-–—~至到]\s*(\d+(?:\.\d+)?)\s*(?:s\b|sec\b|seconds?\b|秒)", re.I)
_DURATION_SINGLE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:s\b|sec\b|seconds?\b|秒)", re.I)


def _has_cue(text_low: str, cue: str) -> bool:
    """Match English cues on token boundaries (`backfire` != `fire`, `gearshift` != `gear`), CJK by substring."""
    c = cue.strip().lower()
    if not c:
        return False
    if _ASCII_WORD_RE.match(c):
        return re.search(rf"(?<![a-z0-9]){re.escape(c)}(?![a-z0-9])", text_low) is not None
    return c in text_low


def extract_duration_from_prompt(prompt: str) -> float | None:
    """Extract an explicit shot duration (seconds) from a prompt such as '6.5s' or '6.0-7.0 秒'."""
    if not prompt:
        return None
    m_rng = _DURATION_RANGE_RE.search(prompt)
    if m_rng:
        lo, hi = float(m_rng.group(1)), float(m_rng.group(2))
        val = 0.5 * (lo + hi)
        if 1.0 <= val <= 180.0:
            return round(val, 2)
    m_one = _DURATION_SINGLE_RE.search(prompt)
    if m_one:
        val = float(m_one.group(1))
        if 1.0 <= val <= 180.0:
            return round(val, 2)
    return None


def _preset_key_for_domain(domain: str | None) -> str:
    d = (domain or "D1").strip().upper()
    if d == "D1":
        return "d1_watch"
    if d == "D2":
        return "d2_ruins"
    if d in {"D3", "D4"}:
        return "d4_mech_drop"
    if d == "D5":
        return "d5_mograph"
    return "studio_generic"


def plan_audio_cues(
    prompt: str = "",
    *,
    duration_s: float = 12.0,
    domain: str | None = None,
    preset: str | None = None,
    shots: list[dict[str, Any]] | None = None,
    target_lufs: float = -14.0,
    timescale: float | None = None,
) -> dict[str, Any]:
    """Compile a scene prompt/domain/shot list into a 3D spatial CC0 SFX & ambience cue sheet."""
    dur = max(1.0, float(duration_s))
    low = (prompt or "").lower()
    seed = int(hashlib.sha256(f"{domain}:{preset}:{prompt}".encode("utf-8")).hexdigest()[:8], 16) % 100000

    # Detect slow-motion visual timescale (< 0.5x) so acoustic cadence stretches naturally (0.55-0.70x)
    eff_timescale: float | None = float(timescale) if timescale is not None else None
    if eff_timescale is None:
        slow_cues = ("slow-mo", "slow mo", "slow motion", "slow_mo", "慢镜头", "慢动作", "高速摄影", "升格", "0.25x", "0.3x", "0.35x")
        if any(tok in low for tok in slow_cues):
            eff_timescale = 0.35
    auto_time_stretch = (
        round(max(0.55, min(0.70, 0.50 + 0.40 * eff_timescale)), 3)
        if (eff_timescale is not None and eff_timescale < 0.5)
        else 1.0
    )
    auto_pitch_offset = -2.0 if auto_time_stretch < 0.99 else 0.0

    ambience_beds: list[dict[str, Any]] = []
    room_reverb = "studio_tight"
    seen_amb_queries: set[str] = set()

    for cues, query, room, gain_db in _AMBIENCE_RULES:
        if any(_has_cue(low, c) for c in cues):
            if not ambience_beds:
                room_reverb = room
            if query not in seen_amb_queries and len(ambience_beds) < 2:
                seen_amb_queries.add(query)
                ambience_beds.append(
                    {
                        "id": f"amb_{len(ambience_beds) + 1:02d}",
                        "role": "ambience",
                        "query": query,
                        "provider_hint": "openverse_audio",
                        "gain_db": gain_db,
                        "loop_crossfade_s": 0.5,
                    }
                )

    foley_templates: list[dict[str, Any]] = []
    seen_foley_queries: set[str] = set()
    for cues, tmpl in _FOLEY_RULES:
        if any(_has_cue(low, c) for c in cues):
            q = str(tmpl["query"])
            if q not in seen_foley_queries:
                seen_foley_queries.add(q)
                foley_templates.append(dict(tmpl))

    # Fall back to curated preset cues when prompt has few explicit sound words
    is_vehicle_action = any(
        _has_cue(low, tok)
        for tok in ("car", "race car", "sports car", "drift", "racing", "engine", "tire", "exhaust", "飙车", "漂移", "赛车", "引擎")
    )
    is_beverage_macro = any(
        _has_cue(low, tok)
        for tok in ("whiskey", "whisky", "scotch", "bourbon", "cocktail", "ice cube", "tumbler", "beverage", "威士忌", "冰块", "水晶杯", "酒液", "鸡尾酒")
    )
    is_nature_outdoor = (
        any(
            _has_cue(low, tok)
            for tok in ("meadow", "creek", "brook", "stream", "birdsong", "birds", "breeze", "foliage", "wildflower", "grassland", "woodland", "forest", "草甸", "溪谷", "林缘", "晨风", "溪流", "鸟鸣", "森林")
        )
        and not any(_has_cue(low, tok) for tok in ("ruins", "temple", "dungeon", "cathedral", "cave", "遗迹", "神殿", "地牢", "洞穴"))
    )
    if preset:
        preset_key = preset.lower()
    elif is_vehicle_action:
        preset_key = "d4_vehicle_drift"
        if domain is None:
            domain = "D4"
    elif is_beverage_macro and (domain or "D1").upper() == "D1":
        preset_key = "d1_beverage_glass"
    elif is_nature_outdoor and (domain or "").upper() in {"D2", ""}:
        preset_key = "d2_nature"
    else:
        preset_key = _preset_key_for_domain(domain)
    preset_alias = {
        "d1": "d1_beverage_glass" if is_beverage_macro else "d1_watch",
        "beverage": "d1_beverage_glass",
        "whiskey": "d1_beverage_glass",
        "watch": "d1_watch",
        "product": "d1_beverage_glass" if is_beverage_macro else "d1_watch",
        "d2": "d2_nature" if is_nature_outdoor else "d2_ruins",
        "nature": "d2_nature",
        "meadow": "d2_nature",
        "forest": "d2_nature",
        "environment": "d2_nature" if is_nature_outdoor else "d2_ruins",
        "world": "d2_nature" if is_nature_outdoor else "d2_ruins",
        "d3": "d4_mech_drop",
        "d4": "d4_mech_drop",
        "d3_d4": "d4_mech_drop",
        "mech": "d4_mech_drop",
        "vfx": "d4_mech_drop",
        "d5": "d5_mograph",
        "npr": "d5_mograph",
        "mograph": "d5_mograph",
    }.get(preset_key, preset_key)
    pdef = _PRESET_DEFAULT_CUES.get(preset_alias, _PRESET_DEFAULT_CUES["studio_generic"])

    # For curated nature scenes, prefer preset clean nature beds/foley over stray keyword matches (e.g. stone/water splash)
    if preset_alias == "d2_nature" and not preset:
        ambience_beds = []
        foley_templates = []

    if not ambience_beds:
        room_reverb = str(pdef["room_reverb"])
        for idx, ab in enumerate(pdef["ambience"]):
            ambience_beds.append(
                {
                    "id": f"amb_{idx + 1:02d}",
                    "role": "ambience",
                    "query": ab["query"],
                    "provider_hint": ab.get("provider_hint", "openverse_audio"),
                    "gain_db": float(ab.get("gain_db", -11.0)),
                    "loop_crossfade_s": 0.5,
                }
            )

    foley_events: list[dict[str, Any]] = []
    if foley_templates:
        # Spread matched foley events across shots or evenly across scene arc
        anchor_times: list[float] = []
        if shots:
            acc = 0.0
            for sh in shots:
                sh_dur = float(sh.get("duration_s") or 0.0)
                anchor_times.append(round(min(dur - 0.35, acc + max(0.25, sh_dur * 0.25)), 3))
                acc += sh_dur
        count = max(len(foley_templates), min(8, max(3, int(round(dur / 2.2)))))
        for i in range(count):
            tmpl = foley_templates[i % len(foley_templates)]
            if i < len(anchor_times):
                t_s = anchor_times[i]
            else:
                t_s = round(max(0.15, min(dur - 0.3, ((i + 0.65) / (count + 0.4)) * dur)), 3)
            pan_x = round(1.8 * math.sin((i + 1) * 1.35), 2)
            depth_y = round(1.8 + 1.2 * ((i % 3) / 2.0), 2)
            height_z = round(0.4 + 0.7 * ((i + 1) % 2), 2)
            # Deterministic subtle pitch variance for repeated cues
            pitch = round((((seed + i * 37) % 11) - 5) * 0.16, 2)
            foley_events.append(
                {
                    "id": f"sfx_{i + 1:02d}",
                    "role": "foley",
                    "kind": tmpl["kind"],
                    "query": tmpl["query"],
                    "fallback_query": tmpl.get("fallback_query", tmpl["query"]),
                    "provider_hint": tmpl.get("provider_hint", "cc0_sfx"),
                    "time_s": t_s,
                    "duration_s": round(min(3.2, max(0.45, dur * 0.25)), 3),
                    "position": [pan_x, depth_y, height_z],
                    "velocity": [0.0, 0.0, 0.0],
                    "gain": float(tmpl.get("gain", 1.0)),
                    "pitch_semitones": round(pitch + auto_pitch_offset, 2),
                    "time_stretch": auto_time_stretch,
                    "sub_bass_layer": bool(tmpl.get("sub_bass_layer", False)),
                    "reverb_send": float(tmpl.get("reverb_send", 0.25)),
                }
            )
    else:
        for i, pf in enumerate(pdef["foley"]):
            t_s = round(max(0.05, min(dur - 0.2, float(pf["time_ratio"]) * dur)), 3)
            foley_events.append(
                {
                    "id": f"sfx_{i + 1:02d}",
                    "role": "foley",
                    "kind": pf["kind"],
                    "query": pf["query"],
                    "fallback_query": pf["query"],
                    "provider_hint": pf.get("provider_hint", "cc0_sfx"),
                    "time_s": t_s,
                    "duration_s": round(min(2.5, max(0.35, dur * 0.22)), 3),
                    "position": list(pf.get("pos", [0.0, 1.8, 0.2])),
                    "velocity": [0.0, 0.0, 0.0],
                    "gain": float(pf.get("gain", 0.9)),
                    "pitch_semitones": round((((seed + i * 29) % 9) - 4) * 0.15 + auto_pitch_offset, 2),
                    "time_stretch": auto_time_stretch,
                    "sub_bass_layer": bool(pf.get("sub_bass_layer", False)),
                    "reverb_send": 0.22,
                }
            )

    foley_events.sort(key=lambda e: float(e["time_s"]))
    room_cfg = dict(ROOM_REVERB_PRESETS.get(room_reverb, ROOM_REVERB_PRESETS["studio_tight"]))

    result_sheet: dict[str, Any] = {
        "schema_version": "1.0",
        "prompt": prompt,
        "domain": (domain or "D1").upper(),
        "preset": preset_alias,
        "duration_s": round(dur, 3),
        "sample_rate": SAMPLE_RATE,
        "target_lufs": float(target_lufs),
        "seed": seed,
        "room_reverb": {"preset": room_reverb, **room_cfg},
        "ambience_beds": ambience_beds,
        "foley_events": foley_events,
    }
    if pdef.get("highpass_hz"):
        result_sheet["highpass_hz"] = float(pdef["highpass_hz"])
    if eff_timescale is not None and eff_timescale < 0.5:
        result_sheet["slow_mo_timescale"] = round(float(eff_timescale), 3)
        result_sheet["default_time_stretch"] = auto_time_stretch
    return result_sheet


def _pick_and_fetch_cue(
    runtime: Any,
    cue: dict[str, Any],
    *,
    query_cache: dict[tuple[str, str], dict[str, Any] | None],
    allow_network: bool = True,
) -> dict[str, Any] | None:
    """Resolve a single cue to a local/cached/downloaded external CC0 audio file."""
    # Explicit local file (`sample_path` or `local_path`) takes top priority (EP-04 auditioned stem pinning!)
    explicit_path = cue.get("sample_path") or cue.get("local_path")
    if explicit_path and Path(str(explicit_path)).expanduser().is_file():
        p = Path(str(explicit_path)).expanduser().resolve()
        # Enrich provenance metadata from HubCache if this pinned path/asset_id matches a cached CC0 asset
        cached_meta: dict[str, Any] = {}
        try:
            want_aid = str(cue.get("asset_id") or "").strip().lower()
            p_norm = str(p).lower()
            for entry in runtime.cache.list_cached(domain="audio"):
                ep = str(entry.get("path") or "").lower()
                eaid = str(entry.get("id") or "").strip().lower()
                if (ep and ep == p_norm) or (want_aid and eaid and eaid == want_aid) or (p.name.lower() == str(entry.get("name") or "").lower()):
                    cached_meta = dict(entry)
                    break
        except Exception:
            pass
        return {
            "sample_path": str(p),
            "provider": str(cue.get("provider") or cached_meta.get("provider") or cue.get("provider_hint") or "local"),
            "asset_id": str(cue.get("asset_id") or cached_meta.get("id") or p.stem),
            "name": str(cached_meta.get("name") or p.name),
            "source": str(cue.get("source") or cached_meta.get("source") or "Local Audio"),
            "author": str(cue.get("author") or cached_meta.get("author") or "Local Library"),
            "license": str(cue.get("license") or cached_meta.get("license") or "CC0"),
            "sha256": str(cue.get("sha256") or cached_meta.get("sha256") or ""),
            "url": str(cue.get("url") or cached_meta.get("url") or str(p)),
            "resolved_mode": "real_sample",
        }

    # Explicit asset_id (+ provider or provider_hint): check exact cache hit first, then fetch directly!
    explicit_aid = str(cue.get("asset_id") or "").strip()
    explicit_prov = str(cue.get("provider") or cue.get("provider_hint") or "").strip()
    if explicit_aid:
        try:
            for cached_entry in runtime.cache.list_cached(domain="audio"):
                if str(cached_entry.get("id") or "").strip().lower() == explicit_aid.lower():
                    cp = Path(str(cached_entry.get("path") or ""))
                    if cp.is_file():
                        return {
                            "sample_path": str(cp.resolve()),
                            "provider": str(cached_entry.get("provider") or explicit_prov or "cache"),
                            "asset_id": str(cached_entry.get("id") or explicit_aid),
                            "name": str(cached_entry.get("name") or cp.name),
                            "source": str(cached_entry.get("source") or cached_entry.get("provider") or "HubCache"),
                            "author": str(cached_entry.get("author") or "Unknown"),
                            "license": str(cached_entry.get("license") or "CC0"),
                            "sha256": str(cached_entry.get("sha256") or ""),
                            "url": str(cached_entry.get("url") or str(cp.resolve())),
                            "resolved_mode": "real_sample",
                        }
        except Exception:
            pass
        if explicit_prov and allow_network:
            try:
                dl = runtime.fetch_asset(
                    asset_id=explicit_aid,
                    domain="audio",
                    provider=explicit_prov,
                    res="audio",
                )
                return {
                    "sample_path": dl.cache_path or dl.path,
                    "provider": dl.provider,
                    "asset_id": dl.asset_id,
                    "name": dl.name,
                    "source": dl.source or dl.provider,
                    "author": dl.author,
                    "license": dl.license,
                    "sha256": dl.sha256,
                    "url": dl.url,
                    "resolved_mode": "real_sample",
                }
            except Exception:
                pass

    query = str(cue.get("query") or cue.get("kind") or "foley").strip()
    role = str(cue.get("role") or "foley").strip().lower()
    cache_key = (role, query.lower())
    if cache_key in query_cache:
        return dict(query_cache[cache_key]) if query_cache[cache_key] is not None else None

    # 1. Check local mounts first (works offline!)
    try:
        local_res = runtime.registry.search(query, domain="audio", provider="local", limit=3)
        for item in local_res.get("items") or []:
            p = Path(str(item.get("path") or ""))
            if p.is_file():
                resolved = {
                    "sample_path": str(p.resolve()),
                    "provider": "local",
                    "asset_id": str(item.get("id") or p.stem),
                    "name": str(item.get("name") or p.name),
                    "source": str(item.get("source") or "local"),
                    "author": str(item.get("author") or "Local"),
                    "license": str(item.get("license") or "CC0"),
                    "sha256": str(item.get("sha256") or ""),
                    "url": str(p.resolve()),
                    "resolved_mode": "real_sample",
                }
                query_cache[cache_key] = resolved
                return dict(resolved)
    except Exception:
        pass

    # 2. Check already-cached audio in HubCache (works offline!)
    try:
        q_tokens = [tok.lower() for tok in query.split() if len(tok) >= 3]
        for cached_entry in runtime.cache.list_cached(domain="audio"):
            hay = f"{cached_entry.get('name', '')} {cached_entry.get('id', '')} {cached_entry.get('source', '')}".lower()
            if q_tokens and any(tok in hay for tok in q_tokens):
                p = Path(str(cached_entry.get("path") or ""))
                if p.is_file():
                    resolved = {
                        "sample_path": str(p.resolve()),
                        "provider": str(cached_entry.get("provider") or "cache"),
                        "asset_id": str(cached_entry.get("id") or p.stem),
                        "name": str(cached_entry.get("name") or p.name),
                        "source": str(cached_entry.get("source") or cached_entry.get("provider") or "HubCache"),
                        "author": str(cached_entry.get("author") or "Unknown"),
                        "license": str(cached_entry.get("license") or "CC0"),
                        "sha256": str(cached_entry.get("sha256") or ""),
                        "url": str(cached_entry.get("url") or str(p.resolve())),
                        "resolved_mode": "real_sample",
                    }
                    query_cache[cache_key] = resolved
                    return dict(resolved)
    except Exception:
        pass

    if not allow_network:
        query_cache[cache_key] = None
        return None

    # 3. Search external free CC0 SFX providers (Openverse Freesound CC0 + CC0 SFX Pack + AudioProvider)
    queries_to_try = [query]
    fb_q = str(cue.get("fallback_query") or "").strip()
    if fb_q and fb_q.lower() != query.lower():
        queries_to_try.append(fb_q)

    prov_hint = str(cue.get("provider_hint") or "").strip().lower()
    provider_order: list[str] = []
    if prov_hint in {"openverse_audio", "cc0_sfx", "audio"}:
        provider_order.append(prov_hint)
    for p_name in ("openverse_audio", "cc0_sfx") if role == "ambience" else ("cc0_sfx", "openverse_audio"):
        if p_name not in provider_order:
            provider_order.append(p_name)

    for q_try in queries_to_try:
        for prov in provider_order:
            try:
                search_res = search_external_sfx(q_try, role=role, provider=prov, limit=5, hub_runtime=runtime)
            except Exception:
                continue
            for item in search_res.get("items") or []:
                aid = str(item.get("id") or "").strip()
                item_prov = str(item.get("provider") or prov)
                if not aid:
                    continue
                try:
                    dl = runtime.fetch_asset(asset_id=aid, domain="audio", provider=item_prov, res="audio")
                    resolved = {
                        "sample_path": dl.cache_path or dl.path,
                        "provider": dl.provider,
                        "asset_id": dl.asset_id,
                        "name": dl.name,
                        "source": dl.source or dl.provider,
                        "author": dl.author,
                        "license": dl.license,
                        "sha256": dl.sha256,
                        "url": dl.url,
                        "resolved_mode": "real_sample",
                    }
                    query_cache[cache_key] = resolved
                    return dict(resolved)
                except Exception:
                    continue

    query_cache[cache_key] = None
    return None


def resolve_cue_sheet(
    cue_sheet: dict[str, Any],
    *,
    hub_runtime: Any | None = None,
    allow_network: bool = True,
) -> dict[str, Any]:
    """Resolve all ambience beds & foley events in a cue sheet against free external CC0 SFX Hub providers."""
    from o3d.hub.providers import HubRuntime

    runtime = hub_runtime if hub_runtime is not None else HubRuntime()
    resolved_sheet = json.loads(json.dumps(cue_sheet))
    query_cache: dict[tuple[str, str], dict[str, Any] | None] = {}

    total_cues = 0
    real_used = 0
    synthetic_fallbacks = 0
    credits_seen: set[str] = set()
    credits_list: list[dict[str, str]] = []

    def _record_credit(meta: dict[str, Any]) -> None:
        key = f"{meta.get('provider')}:{meta.get('asset_id')}:{meta.get('sha256')}"
        if key in credits_seen:
            return
        credits_seen.add(key)
        credits_list.append(
            {
                "id": str(meta.get("asset_id") or ""),
                "name": str(meta.get("name") or ""),
                "source": str(meta.get("source") or meta.get("provider") or ""),
                "author": str(meta.get("author") or "Unknown"),
                "license": str(meta.get("license") or "CC0"),
                "sha256": str(meta.get("sha256") or ""),
                "url": str(meta.get("url") or ""),
            }
        )

    for bed in resolved_sheet.get("ambience_beds") or []:
        total_cues += 1
        meta = _pick_and_fetch_cue(runtime, bed, query_cache=query_cache, allow_network=allow_network)
        if meta is not None:
            bed.update(meta)
            real_used += 1
            _record_credit(meta)
        else:
            bed["resolved_mode"] = "synthetic_fallback"
            synthetic_fallbacks += 1

    for ev in resolved_sheet.get("foley_events") or []:
        total_cues += 1
        meta = _pick_and_fetch_cue(runtime, ev, query_cache=query_cache, allow_network=allow_network)
        if meta is not None:
            ev.update(meta)
            real_used += 1
            _record_credit(meta)
        else:
            ev["resolved_mode"] = "synthetic_fallback"
            synthetic_fallbacks += 1

    ratio = round(real_used / total_cues, 4) if total_cues > 0 else 0.0
    resolved_sheet["resolution_summary"] = {
        "total_cues": total_cues,
        "real_samples_used": real_used,
        "synthetic_fallbacks": synthetic_fallbacks,
        "real_sample_ratio": ratio,
        "degraded_to_synthetic": bool(total_cues > 0 and real_used == 0),
        "credits": credits_list,
    }
    return resolved_sheet
