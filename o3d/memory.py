"""Persistent cross-project studio aesthetic & preference memory (`o3d memory`)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from o3d.config import get_config


def memory_file_path() -> Path:
    cfg = get_config(probe_blender=False)
    mem_dir = cfg.memory_dir
    mem_dir.mkdir(parents=True, exist_ok=True)
    return mem_dir / "studio_memory.json"


def _default_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "mode": "on",
        "default_tier": "pro",
        "color_management": "AgX",
        "preferences": {
            "lens_style": "anamorphic_or_cine_prime",
            "lighting_contrast": "high_key_rim_negative_fill",
            "target_lufs": -14.0,
            "review_mode": "ask",
        },
        "domain_lessons": {},
        "review_history": [],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def load_memory() -> dict[str, Any]:
    p = memory_file_path()
    if not p.is_file():
        return _default_state()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return _default_state()


def save_memory(state: dict[str, Any]) -> Path:
    p = memory_file_path()
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def record_review(
    domain: str,
    score: float,
    notes: str,
    *,
    passed: bool = True,
    lesson: str | None = None,
) -> dict[str, Any]:
    state = load_memory()
    if state.get("mode") in ("off", "readonly"):
        return state
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "domain": domain,
        "score": round(float(score), 2),
        "passed": bool(passed),
        "notes": notes,
    }
    state.setdefault("review_history", []).append(entry)
    if lesson:
        lessons = state.setdefault("domain_lessons", {}).setdefault(domain, [])
        if lesson not in lessons:
            lessons.append(lesson)
    save_memory(state)
    return state


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("memory", help="Manage persistent Omni3D Studio aesthetic memory")
    sub = parser.add_subparsers(dest="memory_cmd", metavar="<action>")

    p_st = sub.add_parser("status", help="Show current studio memory state")
    p_st.add_argument("--json", action="store_true")

    def _do_status(args: argparse.Namespace) -> int:
        state = load_memory()
        if args.json:
            print(json.dumps(state, indent=2, ensure_ascii=False))
        else:
            print(f"Memory mode={state.get('mode')} tier={state.get('default_tier')} reviews={len(state.get('review_history', []))}")
        return 0

    p_st.set_defaults(func=_do_status)

    p_set = sub.add_parser("set", help="Set a preference key/value")
    p_set.add_argument("key")
    p_set.add_argument("value")
    p_set.add_argument("--json", action="store_true")

    def _do_set(args: argparse.Namespace) -> int:
        state = load_memory()
        if args.key in ("mode", "default_tier", "color_management"):
            state[args.key] = args.value
        else:
            state.setdefault("preferences", {})[args.key] = args.value
        save_memory(state)
        if args.json:
            print(json.dumps(state, indent=2, ensure_ascii=False))
        else:
            print(f"Updated {args.key}={args.value}")
        return 0

    p_set.set_defaults(func=_do_set)

    p_rec = sub.add_parser("record-review", help="Record an independent VFX supervisor review result")
    p_rec.add_argument("--domain", required=True)
    p_rec.add_argument("--score", type=float, required=True)
    p_rec.add_argument("--notes", required=True)
    p_rec.add_argument("--lesson", default=None)
    p_rec.add_argument("--failed", action="store_true")
    p_rec.add_argument("--json", action="store_true")

    def _do_rec(args: argparse.Namespace) -> int:
        state = record_review(args.domain, args.score, args.notes, passed=not args.failed, lesson=args.lesson)
        if args.json:
            print(json.dumps(state, indent=2, ensure_ascii=False))
        else:
            print(f"Recorded review for {args.domain}: {args.score}/10")
        return 0

    p_rec.set_defaults(func=_do_rec)

    p_rst = sub.add_parser("reset", help="Reset studio memory to defaults")
    p_rst.add_argument("--json", action="store_true")

    def _do_reset(args: argparse.Namespace) -> int:
        state = _default_state()
        save_memory(state)
        if args.json:
            print(json.dumps(state, indent=2, ensure_ascii=False))
        else:
            print("Studio memory reset to defaults.")
        return 0

    p_rst.set_defaults(func=_do_reset)
    return parser


def register_mcp_tools(server: Any) -> None:
    if hasattr(server, "register_tool"):
        server.register_tool(
            name="o3d_memory_status",
            description="Read persistent Omni3D Studio aesthetic memory and past review lessons.",
            handler=lambda: load_memory(),
            schema={"type": "object", "properties": {}},
        )
        server.register_tool(
            name="o3d_memory_record",
            description="Record a completed VFX supervisor review score and lesson.",
            handler=lambda domain, score, notes, passed=True, lesson=None: record_review(
                domain, score, notes, passed=passed, lesson=lesson
            ),
            schema={
                "type": "object",
                "properties": {
                    "domain": {"type": "string"},
                    "score": {"type": "number"},
                    "notes": {"type": "string"},
                    "passed": {"type": "boolean", "default": True},
                    "lesson": {"type": "string"},
                },
                "required": ["domain", "score", "notes"],
            },
        )
