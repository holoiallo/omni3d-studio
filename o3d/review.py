"""Direct Review / Human-in-the-Loop (亲审模式) Gate State Machine & CLI (`o3d review`).

Persists `work/review_state.json` so context compaction or subagent delegation can NEVER bypass
user review checkpoints. Paired with `hooks/omni3d_guard.py` for hard pre-tool enforcement.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from o3d.memory import load_memory, save_memory

STATE_FILENAME = "review_state.json"
SCHEMA_VERSION = "o3d.review_state.v1"

GATE_ALIASES: dict[str, str] = {
    "1": "gate1_style_frames",
    "gate1": "gate1_style_frames",
    "style": "gate1_style_frames",
    "style_frames": "gate1_style_frames",
    "gate1_style_frames": "gate1_style_frames",
    "2": "gate2_clay_blocking",
    "gate2": "gate2_clay_blocking",
    "clay": "gate2_clay_blocking",
    "blocking": "gate2_clay_blocking",
    "gate2_clay_blocking": "gate2_clay_blocking",
    "3": "gate3_keyframes",
    "gate3": "gate3_keyframes",
    "keyframes": "gate3_keyframes",
    "lookdev": "gate3_keyframes",
    "gate3_keyframes": "gate3_keyframes",
    "audio": "gate3_audio_rough",
    "gate3_audio": "gate3_audio_rough",
    "gate3_audio_rough": "gate3_audio_rough",
}

REQUIRED_GATES: tuple[str, ...] = (
    "gate1_style_frames",
    "gate2_clay_blocking",
    "gate3_keyframes",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_gate_name(raw: str) -> str:
    key = str(raw or "").strip().lower()
    if key not in GATE_ALIASES:
        raise ValueError(f"Unknown gate '{raw}'. Expected one of: gate1, gate2, gate3, audio.")
    return GATE_ALIASES[key]


def state_path_for(work_dir: str | Path) -> Path:
    wd = Path(work_dir).expanduser().resolve()
    if wd.name == STATE_FILENAME:
        return wd
    return wd / STATE_FILENAME


def load_review_state(work_dir: str | Path) -> dict[str, Any] | None:
    p = state_path_for(work_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        return None
    return None


def save_review_state(work_dir: str | Path, state: dict[str, Any]) -> Path:
    p = state_path_for(work_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = _now_iso()
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def init_review_state(
    work_dir: str | Path,
    *,
    mode: str = "direct_review",
    tier: str = "pro",
    kind: str = "video",
    include_audio_gate: bool = False,
    remember_default: bool = False,
) -> dict[str, Any]:
    mode_norm = "direct_review" if str(mode).lower() in ("direct_review", "review", "hitl", "on") else "auto"
    tier_norm = str(tier or "pro").lower()
    kind_norm = str(kind or "video").lower()

    def _gate_obj(required: bool = True) -> dict[str, Any]:
        return {
            "required": required,
            "status": "pending",
            "artifacts": [],
            "notes": "",
            "estimated_full_render_min": None,
            "updated_at": _now_iso(),
        }

    state: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "mode": mode_norm,
        "tier": tier_norm,
        "kind": kind_norm,
        "gates": {
            "gate1_style_frames": _gate_obj(required=True),
            "gate2_clay_blocking": _gate_obj(required=True),
            "gate3_keyframes": _gate_obj(required=True),
            "gate3_audio_rough": _gate_obj(required=bool(include_audio_gate and kind_norm == "video")),
        },
        "history": [
            {
                "timestamp": _now_iso(),
                "action": "init",
                "mode": mode_norm,
                "tier": tier_norm,
                "kind": kind_norm,
            }
        ],
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    save_review_state(work_dir, state)

    if remember_default:
        mem = load_memory()
        mem.setdefault("preferences", {})["review_mode"] = mode_norm
        save_memory(mem)

    return state


def submit_gate(
    work_dir: str | Path,
    gate: str,
    *,
    artifacts: list[str] | None = None,
    note: str = "",
    est_render_min: float | None = None,
) -> dict[str, Any]:
    state = load_review_state(work_dir)
    if state is None:
        state = init_review_state(work_dir, mode="direct_review")
    gname = resolve_gate_name(gate)
    gobj = state["gates"][gname]
    gobj["status"] = "submitted"
    if artifacts:
        gobj["artifacts"] = [str(Path(a).expanduser().resolve()) if Path(a).exists() else str(a) for a in artifacts]
    if note:
        gobj["notes"] = note
    if est_render_min is not None:
        gobj["estimated_full_render_min"] = round(float(est_render_min), 2)
    gobj["updated_at"] = _now_iso()
    state.setdefault("history", []).append(
        {"timestamp": _now_iso(), "action": "submit", "gate": gname, "artifacts": gobj["artifacts"], "note": note}
    )
    save_review_state(work_dir, state)
    return state


def approve_gate(work_dir: str | Path, gate: str, *, note: str = "") -> dict[str, Any]:
    state = load_review_state(work_dir)
    if state is None:
        raise FileNotFoundError(f"No {STATE_FILENAME} found in {work_dir}")
    gname = resolve_gate_name(gate)
    gobj = state["gates"][gname]
    gobj["status"] = "approved"
    if note:
        gobj["notes"] = note
    gobj["updated_at"] = _now_iso()
    state.setdefault("history", []).append(
        {"timestamp": _now_iso(), "action": "approve", "gate": gname, "note": note}
    )
    save_review_state(work_dir, state)
    return state


def reject_gate(
    work_dir: str | Path,
    gate: str,
    *,
    reason: str,
    rollback_to: str | None = None,
) -> dict[str, Any]:
    state = load_review_state(work_dir)
    if state is None:
        raise FileNotFoundError(f"No {STATE_FILENAME} found in {work_dir}")
    gname = resolve_gate_name(gate)
    state["gates"][gname]["status"] = "rejected"
    state["gates"][gname]["notes"] = reason
    state["gates"][gname]["updated_at"] = _now_iso()

    reset_gates: list[str] = []
    if rollback_to:
        target = resolve_gate_name(rollback_to)
        order = ["gate1_style_frames", "gate2_clay_blocking", "gate3_keyframes", "gate3_audio_rough"]
        if target in order:
            idx = order.index(target)
            for dn in order[idx:]:
                if dn in state["gates"]:
                    state["gates"][dn]["status"] = "pending"
                    state["gates"][dn]["updated_at"] = _now_iso()
                    reset_gates.append(dn)

    state.setdefault("history", []).append(
        {
            "timestamp": _now_iso(),
            "action": "reject",
            "gate": gname,
            "reason": reason,
            "rollback_to": rollback_to,
            "reset_gates": reset_gates,
        }
    )
    save_review_state(work_dir, state)
    return state


def switch_mode(work_dir: str | Path, mode: str) -> dict[str, Any]:
    state = load_review_state(work_dir)
    if state is None:
        return init_review_state(work_dir, mode=mode)
    mode_norm = "direct_review" if str(mode).lower() in ("direct_review", "review", "hitl", "on") else "auto"
    state["mode"] = mode_norm
    state.setdefault("history", []).append({"timestamp": _now_iso(), "action": "switch", "mode": mode_norm})
    save_review_state(work_dir, state)
    return state


def check_full_render_allowed(work_dir: str | Path) -> tuple[bool, str, dict[str, Any]]:
    state = load_review_state(work_dir)
    if state is None:
        return True, "No review_state.json present (zero-touch default).", {"mode": "auto", "missing_gates": []}
    if state.get("mode") != "direct_review":
        return True, f"Review mode is '{state.get('mode')}' (full render allowed).", {"mode": state.get("mode"), "missing_gates": []}

    gates = state.get("gates", {})
    missing: list[str] = []
    for gname, gobj in gates.items():
        if not isinstance(gobj, dict):
            continue
        if gobj.get("required", gname in REQUIRED_GATES) and gobj.get("status") != "approved":
            missing.append(f"{gname} ({gobj.get('status', 'pending')})")

    if missing:
        msg = (
            f"Direct Review Mode (亲审模式) active in {state_path_for(work_dir)}: "
            f"full-sequence render BLOCKED until user approves: {', '.join(missing)}. "
            "Pause and present the pending gate deliverable(s) to the user, or run "
            "`o3d review approve <gate> --work-dir ...` after explicit user sign-off."
        )
        return False, msg, {"mode": "direct_review", "missing_gates": missing}
    return True, "All required Direct Review gates approved.", {"mode": "direct_review", "missing_gates": []}


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("review", help="Manage Direct Review (亲审模式) HITL gate state machine")
    sub = parser.add_subparsers(dest="review_cmd", metavar="<action>")

    p_init = sub.add_parser("init", help="Initialize work/review_state.json for a project")
    p_init.add_argument("--work-dir", default="./work")
    p_init.add_argument("--mode", choices=["direct_review", "auto"], default="direct_review")
    p_init.add_argument("--tier", choices=["lite", "pro", "ultra"], default="pro")
    p_init.add_argument("--kind", choices=["video", "still", "cad"], default="video")
    p_init.add_argument("--audio-gate", action="store_true", help="Also require audio rough-mix sign-off at Gate 3")
    p_init.add_argument("--remember", action="store_true", help="Persist chosen mode as default in o3d memory")
    p_init.add_argument("--json", action="store_true")

    def _do_init(args: argparse.Namespace) -> int:
        st = init_review_state(
            args.work_dir,
            mode=args.mode,
            tier=args.tier,
            kind=args.kind,
            include_audio_gate=args.audio_gate,
            remember_default=args.remember,
        )
        if args.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
        else:
            print(f"Initialized {state_path_for(args.work_dir)} (mode={st['mode']}, tier={st['tier']}, kind={st['kind']})")
        return 0

    p_init.set_defaults(func=_do_init)

    p_sub = sub.add_parser("submit", help="Mark a gate as submitted to the user with artifacts")
    p_sub.add_argument("gate", help="gate1 | gate2 | gate3 | audio")
    p_sub.add_argument("--work-dir", default="./work")
    p_sub.add_argument("--artifact", action="append", default=[])
    p_sub.add_argument("--note", default="")
    p_sub.add_argument("--est-render-min", type=float, default=None)
    p_sub.add_argument("--json", action="store_true")

    def _do_sub(args: argparse.Namespace) -> int:
        st = submit_gate(
            args.work_dir,
            args.gate,
            artifacts=args.artifact,
            note=args.note,
            est_render_min=args.est_render_min,
        )
        if args.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
        else:
            print(f"Submitted {resolve_gate_name(args.gate)} for user review.")
        return 0

    p_sub.set_defaults(func=_do_sub)

    p_app = sub.add_parser("approve", help="Record explicit user approval for a gate")
    p_app.add_argument("gate", help="gate1 | gate2 | gate3 | audio")
    p_app.add_argument("--work-dir", default="./work")
    p_app.add_argument("--note", default="")
    p_app.add_argument("--json", action="store_true")

    def _do_app(args: argparse.Namespace) -> int:
        st = approve_gate(args.work_dir, args.gate, note=args.note)
        if args.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
        else:
            print(f"Approved {resolve_gate_name(args.gate)}.")
        return 0

    p_app.set_defaults(func=_do_app)

    p_rej = sub.add_parser("reject", help="Record user rejection and optionally roll back downstream gates")
    p_rej.add_argument("gate", help="gate1 | gate2 | gate3 | audio")
    p_rej.add_argument("--work-dir", default="./work")
    p_rej.add_argument("--reason", required=True)
    p_rej.add_argument("--rollback-to", default=None, help="Optional earlier gate (e.g. gate2) to reset")
    p_rej.add_argument("--json", action="store_true")

    def _do_rej(args: argparse.Namespace) -> int:
        st = reject_gate(args.work_dir, args.gate, reason=args.reason, rollback_to=args.rollback_to)
        if args.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
        else:
            print(f"Rejected {resolve_gate_name(args.gate)} (rollback_to={args.rollback_to}).")
        return 0

    p_rej.set_defaults(func=_do_rej)

    p_sw = sub.add_parser("switch", help="Hot-switch between direct_review and auto mid-project")
    p_sw.add_argument("--work-dir", default="./work")
    p_sw.add_argument("--mode", choices=["direct_review", "auto"], required=True)
    p_sw.add_argument("--json", action="store_true")

    def _do_sw(args: argparse.Namespace) -> int:
        st = switch_mode(args.work_dir, args.mode)
        if args.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
        else:
            print(f"Switched review mode to {st['mode']}.")
        return 0

    p_sw.set_defaults(func=_do_sw)

    p_st = sub.add_parser("status", help="Show current gate statuses")
    p_st.add_argument("--work-dir", default="./work")
    p_st.add_argument("--json", action="store_true")

    def _do_st(args: argparse.Namespace) -> int:
        st = load_review_state(args.work_dir)
        allowed, msg, detail = check_full_render_allowed(args.work_dir)
        out = {"found": st is not None, "full_render_allowed": allowed, "message": msg, "state": st, **detail}
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(msg)
        return 0

    p_st.set_defaults(func=_do_st)

    p_chk = sub.add_parser("check-full-render", help="Exit 0 if full-sequence render is allowed, 2 if blocked")
    p_chk.add_argument("--work-dir", default="./work")
    p_chk.add_argument("--json", action="store_true")

    def _do_chk(args: argparse.Namespace) -> int:
        allowed, msg, detail = check_full_render_allowed(args.work_dir)
        out = {"allowed": allowed, "message": msg, **detail}
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(msg, file=(sys.stdout if allowed else sys.stderr))
        return 0 if allowed else 2

    p_chk.set_defaults(func=_do_chk)
    return parser


def register_mcp_tools(server: Any) -> None:
    """Register Direct Review (亲审模式) HITL state-machine tools on the MCP server."""

    @server.tool(
        name="o3d_review_status",
        description="Inspect Direct Review (亲审模式) gate approval state and whether full-sequence rendering is allowed.",
    )
    def o3d_review_status(work_dir: str = "./work") -> dict[str, Any]:
        st = load_review_state(work_dir)
        allowed, msg, detail = check_full_render_allowed(work_dir)
        return {"ok": True, "found": st is not None, "full_render_allowed": allowed, "message": msg, "state": st, **detail}

    @server.tool(
        name="o3d_review_init",
        description="Initialize work/review_state.json for Direct Review (亲审模式) or auto mode.",
    )
    def o3d_review_init(
        work_dir: str = "./work",
        mode: str = "direct_review",
        tier: str = "pro",
        kind: str = "video",
        include_audio_gate: bool = False,
    ) -> dict[str, Any]:
        st = init_review_state(
            work_dir,
            mode=mode,
            tier=tier,
            kind=kind,
            include_audio_gate=bool(include_audio_gate),
        )
        return {"ok": True, "state_path": str(state_path_for(work_dir)), "state": st}
