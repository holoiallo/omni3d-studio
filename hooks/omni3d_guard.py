"""Dual-protocol PreToolUse guard hook for Omni3D Studio.

Supports both:
  1. Antigravity protocol: stdin JSON containing `toolCall` -> stdout JSON
     `{"decision": "allow"}` or `{"decision": "deny", "reason": "..."}` with exit 0.
  2. Claude Code protocol: stdin JSON containing `tool_name` -> exit 0 on allow,
     or reason printed to stderr with exit 2 on block.

Blocks raw unqueued `blender -b` / `blender --background` invocations and
`taskkill /IM blender.exe` commands while always allowing `o3d` CLI,
`o3d.run_queue`, `run_queue.py`, `blender --version`, and normal shell commands.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_SHELL_TOOLS = frozenset(
    {
        "run_command",
        "bash",
        "execute_command",
        "terminal",
        "shell",
        "run_shell_command",
        "exec_command",
    }
)

# Match `taskkill` targeting blender (any flag order or case)
_TASKKILL_BLENDER_RE = re.compile(
    r"\btaskkill(?:\.exe)?\b(?=[^\n]*?(?:/|-)\s*im\b)(?=[^\n]*?\bblender(?:\.exe)?\b)",
    re.IGNORECASE,
)

# Match PowerShell Stop-Process targeting blender
_STOP_PROCESS_BLENDER_RE = re.compile(
    r"\bstop-process\b(?=[^\n]*?\bblender\b)",
    re.IGNORECASE,
)

# Match raw `blender -b` or `blender --background` (including quoted/wrapped forms)
_RAW_BLENDER_BG_RE = re.compile(
    r"""(?:^|[\s"'/\\;|&(])blender(?:\.exe)?["']?\s+(?:[^\n|;&]*?\s)?(?:-b|--background)(?:\s|$|["';|&)])""",
    re.IGNORECASE,
)

# Allowlisted queue wrappers or o3d CLI invocations
_QUEUE_ALLOW_RE = re.compile(
    r"\b(?:o3d\.run_queue|run_queue\.py)\b",
    re.IGNORECASE,
)

_O3D_CLI_RE = re.compile(
    r"""(?:^|[\s;&|("'])(?:python(?:\d(?:\.\d+)?)?(?:\.exe)?\s+(?:-[^\s]+\s+)*-m\s+o3d(?:\.[\w.]+)?|o3d(?:\.exe)?)\b""",
    re.IGNORECASE,
)

_SEGMENT_SPLIT_RE = re.compile(r"(?:\r?\n|&&|\|\||;)")

# Full-sequence production render patterns gated by `work/review_state.json` when Direct Review Mode is active
_FULL_SEQ_RENDER_PATTERNS = (
    re.compile(r"--mode\s+sequence\b", re.IGNORECASE),
    re.compile(r"\bblender_render_batch\.mjs\b", re.IGNORECASE),
    re.compile(r"\bo3d\s+render\b", re.IGNORECASE),
    re.compile(r"-m\s+o3d(?:\.cli)?\s+render\b", re.IGNORECASE),
    re.compile(r"\bo3d\s+npr\s+render\b", re.IGNORECASE),
    re.compile(r"-m\s+o3d(?:\.cli)?\s+npr\s+render\b", re.IGNORECASE),
    re.compile(r"\bafter_effects\b[^\n]*--op\s+build_and_render\b", re.IGNORECASE),
)
_PREVIEW_EXEMPT_RE = re.compile(
    r"(?:--clay\b|--dry-run\b|--mode\s+(?:keyframes|clay_animatic|qa_plates|temporal|stills)\b)",
    re.IGNORECASE,
)
_PATH_TOKEN_RE = re.compile(r"""(?:[A-Za-z]:[/\\][^"'\s;|&]+|/[^"'\s;|&]+|\.[/\\][^"'\s;|&]+)""")


def _find_review_state_files(cmd: str) -> list[Path]:
    """Locate active `review_state.json` files referenced by paths inside `cmd` or CWD."""
    found: list[Path] = []
    seen: set[str] = set()

    def _probe(p: Path) -> None:
        cur = p if p.is_dir() else p.parent
        for cand_dir in (cur, cur / "work", cur.parent, cur.parent / "work"):
            st = cand_dir / "review_state.json"
            try:
                key = str(st.resolve()).lower()
            except Exception:
                key = str(st).lower()
            if key not in seen and st.is_file():
                seen.add(key)
                found.append(st)

    for tok in _PATH_TOKEN_RE.findall(cmd):
        cleaned = tok.strip("\"'`,;")
        if not cleaned:
            continue
        try:
            _probe(Path(cleaned))
        except Exception:
            continue

    try:
        _probe(Path.cwd())
    except Exception:
        pass
    return found


def _check_direct_review_gate(cmd: str) -> tuple[bool, str]:
    """Enforce `work/review_state.json` hard stop before full-sequence renders when Direct Review Mode is active."""
    if _PREVIEW_EXEMPT_RE.search(cmd):
        return True, ""
    if not any(pat.search(cmd) for pat in _FULL_SEQ_RENDER_PATTERNS):
        return True, ""

    for st_file in _find_review_state_files(cmd):
        try:
            state = json.loads(st_file.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if not isinstance(state, dict) or state.get("mode") != "direct_review":
            continue
        gates = state.get("gates") or {}
        missing: list[str] = []
        for gname, gobj in gates.items():
            if isinstance(gobj, dict) and gobj.get("required", True) and gobj.get("status") != "approved":
                missing.append(f"{gname}={gobj.get('status', 'pending')}")
        if missing:
            return (
                False,
                f"[omni3d_guard] Blocked by Direct Review Mode (亲审模式): {st_file} has unapproved required gate(s): "
                f"{', '.join(missing)}. Pause and present pending gate deliverables to the user, then run "
                "`o3d review approve <gate>` after explicit user sign-off before launching full-sequence renders.",
            )
    return True, ""


def _detect_protocol(payload: dict[str, Any]) -> str:
    if isinstance(payload.get("toolCall"), dict):
        return "antigravity"
    if "tool_name" in payload or "tool_input" in payload:
        return "claude"
    return "antigravity"


def _extract_tool_and_command(payload: dict[str, Any]) -> tuple[str, str]:
    tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = str(tc.get("name") or payload.get("tool_name") or payload.get("tool") or "").strip()

    raw_args: Any = (
        tc.get("args")
        or tc.get("arguments")
        or payload.get("tool_input")
        or payload.get("input")
        or {}
    )
    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args)
        except Exception:
            raw_args = {}
    if not isinstance(raw_args, dict):
        return tool_name, ""

    cmd = ""
    for key in ("CommandLine", "command", "cmd", "script"):
        val = raw_args.get(key)
        if isinstance(val, str) and val.strip():
            cmd = val.strip()
            break
    return tool_name, cmd


def evaluate_command(cmd: str) -> tuple[bool, str]:
    """Return `(allowed, reason)` for a shell command string."""
    if not cmd or not cmd.strip():
        return True, ""

    # Never allow force-killing Blender globally across processes
    if _TASKKILL_BLENDER_RE.search(cmd) or _STOP_PROCESS_BLENDER_RE.search(cmd):
        return (
            False,
            "[omni3d_guard] Blocked: terminating Blender via taskkill/Stop-Process is forbidden. "
            "Use managed `o3d` CLI / `o3d.run_queue` process lifecycle controls instead.",
        )

    # Check each chained command segment independently
    for segment in _SEGMENT_SPLIT_RE.split(cmd):
        seg = segment.strip()
        if not seg:
            continue
        if _QUEUE_ALLOW_RE.search(seg):
            continue
        if _O3D_CLI_RE.match(seg):
            continue
        if _RAW_BLENDER_BG_RE.search(seg):
            return (
                False,
                "[omni3d_guard] Blocked: raw unqueued `blender -b` / `--background` is forbidden. "
                "Route headless Blender work through `o3d` CLI or `python -m o3d.run_queue blender -- ...`.",
            )

    # Direct Review Mode (亲审模式) hard gate check on full-sequence renders
    dr_ok, dr_reason = _check_direct_review_gate(cmd)
    if not dr_ok:
        return False, dr_reason

    return True, ""


def evaluate_payload(payload: Any) -> tuple[str, bool, str]:
    """Return `(protocol, allowed, reason)` for a decoded hook payload."""
    if not isinstance(payload, dict):
        return "antigravity", True, ""

    protocol = _detect_protocol(payload)
    tool_name, cmd = _extract_tool_and_command(payload)
    if not cmd:
        return protocol, True, ""

    if tool_name and tool_name.lower() not in _SHELL_TOOLS:
        return protocol, True, ""

    allowed, reason = evaluate_command(cmd)
    return protocol, allowed, reason


def _emit(protocol: str, allowed: bool, reason: str) -> int:
    if protocol == "claude":
        if allowed:
            return 0
        print(reason, file=sys.stderr)
        return 2

    if allowed:
        print(json.dumps({"decision": "allow"}))
    else:
        print(json.dumps({"decision": "deny", "reason": reason}))
    return 0


def _self_test() -> int:
    cases = [
        ({"toolCall": {"name": "run_command", "args": {"CommandLine": "blender -b scene.blend"}}}, False),
        ({"toolCall": {"name": "run_command", "args": {"CommandLine": "TaskKill /F /im BLENDER.EXE"}}}, False),
        ({"tool_name": "Bash", "tool_input": {"command": 'powershell -c "blender -b scene.blend"'}}, False),
        ({"toolCall": {"name": "run_command", "args": {"CommandLine": "python -m o3d.run_queue blender -- echo hi"}}}, True),
        ({"toolCall": {"name": "run_command", "args": {"CommandLine": "blender --version"}}}, True),
        ({"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}}, True),
    ]
    for payload, expected_allow in cases:
        _, allowed, reason = evaluate_payload(payload)
        if allowed != expected_allow:
            print(f"FAIL: payload={payload} expected={expected_allow} got={allowed} reason={reason}", file=sys.stderr)
            return 1
    print("omni3d_guard self-test passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if "--self-test" in args:
        return _self_test()

    raw = sys.stdin.read()
    if not raw or not raw.strip():
        return _emit("antigravity", True, "")

    try:
        payload = json.loads(raw)
    except Exception:
        # Fail-open on malformed stdin payloads
        return _emit("antigravity", True, "")

    protocol, allowed, reason = evaluate_payload(payload)
    return _emit(protocol, allowed, reason)


if __name__ == "__main__":
    raise SystemExit(main())
