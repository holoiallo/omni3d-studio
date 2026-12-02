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

_SEGMENT_SPLIT_RE = re.compile(r"(?:&&|\|\||;)")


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
