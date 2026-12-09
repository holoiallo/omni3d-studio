"""8-harness adapter compiler, SHA-256 manifest tracker, and atomic uninstaller."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tomllib
from typing import Any

from o3d import __version__

HARNESS_ORDER: tuple[str, ...] = (
    "antigravity",
    "claude",
    "codex",
    "cursor",
    "windsurf",
    "cline",
    "opencode",
    "workbuddy",
)

_HARNESS_MARKERS: dict[str, tuple[str, ...]] = {
    "antigravity": (".gemini/antigravity", ".gemini/config"),
    "claude": (".claude", ".claude.json"),
    "codex": (".codex",),
    "cursor": (".cursor",),
    "windsurf": (".codeium/windsurf", ".windsurf"),
    "cline": (".cline", ".roo"),
    "opencode": (".config/opencode", ".opencode"),
    "workbuddy": (".workbuddy",),
}

_TOML_START_MARKER = "# >>> omni3d-studio mcp >>>"
_TOML_END_MARKER = "# <<< omni3d-studio mcp <<<"
_TOML_INLINE_MCP_RE = re.compile(
    r"^[ \t]*mcp_servers[ \t]*=[ \t]*\{[^\n]*\}[ \t]*(?:#[^\n]*)?$",
    re.MULTILINE,
)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def resolve_base_home(dest: str | Path | None = None) -> Path:
    if dest is not None and str(dest).strip():
        return Path(dest).expanduser().resolve()
    env_home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if env_home and env_home.strip():
        return Path(env_home).expanduser().resolve()
    return Path.home().resolve()


def manifest_path_for(base_home: Path) -> Path:
    return base_home / ".omni3d" / "install-manifest.json"


def parse_targets(target_spec: str | None) -> list[str]:
    """Validate and expand `--target` (`all` or comma-separated harness names)."""
    if not target_spec or not target_spec.strip():
        return list(HARNESS_ORDER)

    raw_tokens = [t.strip().lower() for t in target_spec.split(",") if t.strip()]
    if not raw_tokens:
        return list(HARNESS_ORDER)

    invalid = [t for t in raw_tokens if t != "all" and t not in HARNESS_ORDER]
    if invalid:
        valid_str = ", ".join(("all", *HARNESS_ORDER))
        raise ValueError(f"Invalid target harness(es): {', '.join(invalid)}. Valid targets: {valid_str}")

    if "all" in raw_tokens:
        return list(HARNESS_ORDER)

    ordered: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    return ordered


def detect_harnesses(base_home: Path) -> list[str]:
    """Return harnesses whose config markers already exist under `base_home`."""
    detected: list[str] = []
    for harness in HARNESS_ORDER:
        markers = _HARNESS_MARKERS.get(harness, ())
        if any((base_home / rel).exists() for rel in markers):
            detected.append(harness)
    return detected


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _expand_skill_dir(text: str, skill_dir: Path) -> str:
    return text.replace("<SKILL_DIR>", skill_dir.as_posix())


def _read_source_text(src_root: Path, rel: str) -> str:
    return (src_root / rel).read_text(encoding="utf-8")


def _mcp_server_entry(src_root: Path, python_exe: str) -> dict[str, Any]:
    return {
        "command": python_exe,
        "args": ["-X", "utf8", "-m", "o3d.mcp_server"],
        "env": {
            "PYTHONPATH": str(src_root),
        },
    }


def _opencode_mcp_entry(src_root: Path, python_exe: str) -> dict[str, Any]:
    return {
        "type": "local",
        "command": [python_exe, "-X", "utf8", "-m", "o3d.mcp_server"],
        "enabled": True,
        "environment": {
            "PYTHONPATH": str(src_root),
        },
    }


def _build_cursor_mdc(rules_md: str) -> str:
    return (
        "---\n"
        "description: Omni3D Studio 3D production guardrails (queued Blender, GPL isolation, read-only supervisor)\n"
        "globs:\n"
        "alwaysApply: false\n"
        "---\n\n"
        + rules_md.lstrip()
    )


def _build_antigravity_hooks_json(python_exe: str, installed_guard: Path) -> str:
    cmd = f'"{python_exe}" -X utf8 "{installed_guard.as_posix()}"'
    payload = {
        "omni3d-guard": {
            "PreToolUse": [
                {
                    "matcher": "run_command|Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": cmd,
                        }
                    ],
                }
            ]
        }
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _build_harness_plan(
    harness: str,
    base_home: Path,
    src_root: Path,
    python_exe: str,
) -> tuple[list[tuple[Path, bytes]], list[dict[str, Any]]]:
    """Return `(owned_files, config_patches)` for one harness (single unified `omni3d` skill)."""
    skill_md = _expand_skill_dir(_read_source_text(src_root, "SKILL.md"), src_root)
    cmd_md = _expand_skill_dir(_read_source_text(src_root, "commands/omni3d/SKILL.md"), src_root)
    rules_md = _expand_skill_dir(_read_source_text(src_root, "rules/AGENTS.md"), src_root)
    guard_bytes = (src_root / "hooks" / "omni3d_guard.py").read_bytes()
    plugin_data = json.loads((src_root / "plugin.json").read_text(encoding="utf-8"))
    if isinstance(plugin_data, dict):
        plugin_data["mcp_servers"] = {"omni3d": _mcp_server_entry(src_root, python_exe)}
        if harness == "antigravity":
            plugin_data["skills"] = ["skills/omni3d/SKILL.md"]
            plugin_data["commands"] = ["skills/omni3d/SKILL.md"]
    plugin_bytes = (json.dumps(plugin_data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    refs_dir = src_root / "references"
    ref_files: list[tuple[Path, bytes]] = []
    if refs_dir.is_dir():
        for rp in sorted(refs_dir.rglob("*.md")):
            rel_rp = rp.relative_to(refs_dir)
            ref_files.append((rel_rp, _expand_skill_dir(rp.read_text(encoding="utf-8"), src_root).encode("utf-8")))

    agents_dir = src_root / "agents"
    agent_files: list[tuple[str, str]] = []
    if agents_dir.is_dir():
        for ap in sorted(agents_dir.glob("*.md")):
            agent_files.append((ap.name, _expand_skill_dir(ap.read_text(encoding="utf-8"), src_root)))

    owned: list[tuple[Path, bytes]] = []
    patches: list[dict[str, Any]] = []

    if harness == "antigravity":
        plug_root = base_home / ".gemini" / "config" / "plugins" / "omni3d-studio"
        guard_dest = plug_root / "hooks" / "omni3d_guard.py"
        owned.append((plug_root / "plugin.json", plugin_bytes))
        owned.append((guard_dest, guard_bytes))
        owned.append((plug_root / "hooks.json", _build_antigravity_hooks_json(python_exe, guard_dest).encode("utf-8")))
        owned.append((plug_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((plug_root / "rules" / "AGENTS.md", rules_md.encode("utf-8")))
        for name, content in agent_files:
            owned.append((plug_root / "agents" / name, content.encode("utf-8")))
        for rel_rp, ref_bytes in ref_files:
            owned.append((plug_root / "references" / rel_rp, ref_bytes))
        patches.append(
            {
                "path": base_home / ".gemini" / "antigravity" / "mcp_config.json",
                "harness": harness,
                "kind": "json_mcp",
                "key": "omni3d",
            }
        )

    elif harness == "claude":
        claude_root = base_home / ".claude"
        guard_dest = claude_root / "hooks" / "omni3d_guard.py"
        owned.append((claude_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((claude_root / "commands" / "omni3d.md", cmd_md.encode("utf-8")))
        owned.append((guard_dest, guard_bytes))
        for name, content in agent_files:
            owned.append((claude_root / "agents" / name, content.encode("utf-8")))
        patches.append(
            {
                "path": base_home / ".claude.json",
                "harness": harness,
                "kind": "json_mcp",
                "key": "omni3d",
            }
        )
        patches.append(
            {
                "path": claude_root / "settings.json",
                "harness": harness,
                "kind": "json_claude_hooks",
                "key": "omni3d",
                "guard_path": guard_dest,
            }
        )

    elif harness == "codex":
        codex_root = base_home / ".codex"
        owned.append((codex_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((codex_root / "rules" / "omni3d-rules.md", rules_md.encode("utf-8")))
        patches.append(
            {
                "path": codex_root / "config.toml",
                "harness": harness,
                "kind": "toml_mcp",
                "key": "omni3d",
            }
        )

    elif harness == "cursor":
        cursor_root = base_home / ".cursor"
        owned.append((cursor_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((cursor_root / "rules" / "omni3d-rules.mdc", _build_cursor_mdc(rules_md).encode("utf-8")))
        owned.append((cursor_root / "commands" / "omni3d.md", cmd_md.encode("utf-8")))
        patches.append(
            {
                "path": cursor_root / "mcp.json",
                "harness": harness,
                "kind": "json_mcp",
                "key": "omni3d",
            }
        )

    elif harness == "windsurf":
        ws_root = base_home / ".codeium" / "windsurf"
        owned.append((ws_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((ws_root / "rules" / "omni3d-rules.md", rules_md.encode("utf-8")))
        owned.append((ws_root / "workflows" / "omni3d.md", cmd_md.encode("utf-8")))
        patches.append(
            {
                "path": ws_root / "mcp_config.json",
                "harness": harness,
                "kind": "json_mcp",
                "key": "omni3d",
            }
        )

    elif harness == "cline":
        cline_root = base_home / ".cline"
        owned.append((cline_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((cline_root / "rules" / "omni3d-rules.md", rules_md.encode("utf-8")))
        owned.append((cline_root / "workflows" / "omni3d.md", cmd_md.encode("utf-8")))
        patches.append(
            {
                "path": cline_root / "mcp_settings.json",
                "harness": harness,
                "kind": "json_mcp",
                "key": "omni3d",
            }
        )

    elif harness == "opencode":
        oc_root = base_home / ".config" / "opencode"
        owned.append((oc_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((oc_root / "commands" / "omni3d.md", cmd_md.encode("utf-8")))
        owned.append((oc_root / "rules" / "omni3d-rules.md", rules_md.encode("utf-8")))
        patches.append(
            {
                "path": oc_root / "opencode.json",
                "harness": harness,
                "kind": "json_opencode_mcp",
                "key": "omni3d",
            }
        )

    elif harness == "workbuddy":
        wb_root = base_home / ".workbuddy"
        owned.append((wb_root / "skills" / "omni3d" / "SKILL.md", skill_md.encode("utf-8")))
        owned.append((wb_root / "rules" / "omni3d-rules.md", rules_md.encode("utf-8")))
        for name, content in agent_files:
            owned.append((wb_root / "agents" / name, content.encode("utf-8")))
        patches.append(
            {
                "path": wb_root / "mcp_config.json",
                "harness": harness,
                "kind": "json_mcp",
                "key": "omni3d",
            }
        )

    else:
        raise ValueError(f"Unsupported harness: {harness}")

    return owned, patches


def _legacy_superseded_paths(harness: str, base_home: Path) -> list[Path]:
    """Return obsolete pre-consolidation skill directories/files to prune cleanly on reinstall."""
    roots: dict[str, Path] = {
        "antigravity": base_home / ".gemini" / "config" / "plugins" / "omni3d-studio",
        "claude": base_home / ".claude",
        "codex": base_home / ".codex",
        "cursor": base_home / ".cursor",
        "windsurf": base_home / ".codeium" / "windsurf",
        "cline": base_home / ".cline",
        "opencode": base_home / ".config" / "opencode",
        "workbuddy": base_home / ".workbuddy",
    }
    root = roots.get(harness)
    if root is None:
        return []
    return [
        root / "skills" / "omni3d-studio",
        root / "skills" / "npr-anime",
    ]


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, list):
        return "[" + ", ".join(_format_toml_value(v) for v in val) + "]"
    return json.dumps(str(val), ensure_ascii=False)


def _format_toml_key(key: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]+", key):
        return key
    return json.dumps(key, ensure_ascii=False)


def _render_toml_table(header: str, mapping: dict[str, Any]) -> str:
    lines = [f"[{header}]"]
    nested: list[tuple[str, dict[str, Any]]] = []
    for k, v in mapping.items():
        if isinstance(v, dict):
            nested.append((k, v))
        else:
            lines.append(f"{_format_toml_key(k)} = {_format_toml_value(v)}")
    out = "\n".join(lines) + "\n"
    for nk, nv in nested:
        out += "\n" + _render_toml_table(f"{header}.{_format_toml_key(nk)}", nv)
    return out


def _strip_omni3d_toml_sections(text: str) -> str:
    # Remove managed marker block if present
    pattern = re.compile(
        re.escape(_TOML_START_MARKER) + r".*?" + re.escape(_TOML_END_MARKER) + r"\s*",
        re.DOTALL,
    )
    cleaned = pattern.sub("", text)

    # Also remove any standalone [mcp_servers.omni3d] or [mcp_servers.omni3d.*] sections
    lines = cleaned.splitlines(keepends=True)
    out: list[str] = []
    skipping = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and not stripped.startswith("[["):
            hdr = stripped.strip("[] \t")
            if hdr == "mcp_servers.omni3d" or hdr.startswith("mcp_servers.omni3d."):
                skipping = True
                continue
            skipping = False
        if not skipping:
            out.append(line)
    return "".join(out)


def _patch_toml_mcp(path: Path, entry: dict[str, Any]) -> bool:
    """Merge `[mcp_servers.omni3d]` into TOML file, handling closed inline `mcp_servers = {}`."""
    existed = path.is_file()
    existing_text = path.read_text(encoding="utf-8") if existed else ""

    parsed: dict[str, Any] = {}
    if existing_text.strip():
        try:
            parsed = tomllib.loads(existing_text)
        except Exception:
            parsed = {}

    working = _strip_omni3d_toml_sections(existing_text)

    # Expand closed inline table `mcp_servers = { ... }` so [mcp_servers.omni3d] is valid TOML
    if _TOML_INLINE_MCP_RE.search(working):
        inline_servers = parsed.get("mcp_servers")
        expanded_parts: list[str] = []
        if isinstance(inline_servers, dict):
            for srv_name, srv_cfg in inline_servers.items():
                if srv_name == "omni3d":
                    continue
                if isinstance(srv_cfg, dict):
                    expanded_parts.append(
                        _render_toml_table(f"mcp_servers.{_format_toml_key(str(srv_name))}", srv_cfg)
                    )
        replacement = "\n".join(expanded_parts).rstrip("\n")
        working = _TOML_INLINE_MCP_RE.sub(replacement, working, count=1)

    omni_block = (
        f"{_TOML_START_MARKER}\n"
        + _render_toml_table("mcp_servers.omni3d", entry).rstrip("\n")
        + f"\n{_TOML_END_MARKER}\n"
    )

    working_stripped = working.rstrip()
    if working_stripped:
        new_text = working_stripped + "\n\n" + omni_block
    else:
        new_text = omni_block

    # Validate syntax strictly before writing
    tomllib.loads(new_text)
    _atomic_write_text(path, new_text)
    return existed


def _unpatch_toml_mcp(path: Path, created_by_omni3d: bool) -> str:
    if not path.is_file():
        return "already_missing"
    text = path.read_text(encoding="utf-8")
    remaining = _strip_omni3d_toml_sections(text).strip()
    if not remaining:
        if created_by_omni3d:
            path.unlink(missing_ok=True)
            return "removed"
        _atomic_write_text(path, "")
        return "pruned"
    # Ensure remaining TOML is valid
    tomllib.loads(remaining + "\n")
    _atomic_write_text(path, remaining + "\n")
    return "pruned"


def _load_json_dict(path: Path) -> tuple[dict[str, Any], bool]:
    if not path.is_file():
        return {}, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data, True
    except Exception:
        pass
    return {}, True


def _patch_json_mcp(path: Path, key: str, entry: dict[str, Any], root_field: str = "mcpServers") -> bool:
    data, existed = _load_json_dict(path)
    servers = data.get(root_field)
    if not isinstance(servers, dict):
        servers = {}
        data[root_field] = servers
    servers[key] = entry
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return existed


def _unpatch_json_mcp(path: Path, key: str, created_by_omni3d: bool, root_field: str = "mcpServers") -> str:
    if not path.is_file():
        return "already_missing"
    data, _ = _load_json_dict(path)
    servers = data.get(root_field)
    if isinstance(servers, dict):
        servers.pop(key, None)
        if not servers:
            data.pop(root_field, None)
    if not data and created_by_omni3d:
        path.unlink(missing_ok=True)
        return "removed"
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return "pruned"


def _is_omni3d_hook_entry(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    hooks_list = item.get("hooks")
    if isinstance(hooks_list, list):
        for h in hooks_list:
            if isinstance(h, dict) and "omni3d_guard.py" in str(h.get("command", "")):
                return True
    return "omni3d_guard.py" in str(item.get("command", ""))


def _patch_claude_hooks(path: Path, python_exe: str, guard_path: Path) -> bool:
    data, existed = _load_json_dict(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks
    pre = hooks.get("PreToolUse")
    if not isinstance(pre, list):
        pre = []
    pre = [entry for entry in pre if not _is_omni3d_hook_entry(entry)]
    pre.append(
        {
            "matcher": "Bash|run_command",
            "hooks": [
                {
                    "type": "command",
                    "command": f'"{python_exe}" -X utf8 "{guard_path.as_posix()}"',
                }
            ],
        }
    )
    hooks["PreToolUse"] = pre
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return existed


def _unpatch_claude_hooks(path: Path, created_by_omni3d: bool) -> str:
    if not path.is_file():
        return "already_missing"
    data, _ = _load_json_dict(path)
    hooks = data.get("hooks")
    if isinstance(hooks, dict):
        pre = hooks.get("PreToolUse")
        if isinstance(pre, list):
            filtered = [entry for entry in pre if not _is_omni3d_hook_entry(entry)]
            if filtered:
                hooks["PreToolUse"] = filtered
            else:
                hooks.pop("PreToolUse", None)
        if not hooks:
            data.pop("hooks", None)
    if not data and created_by_omni3d:
        path.unlink(missing_ok=True)
        return "removed"
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return "pruned"


def _load_manifest(mpath: Path) -> dict[str, Any]:
    if not mpath.is_file():
        return {
            "schema_version": "1.0",
            "version": __version__,
            "repo_root": str(repo_root()),
            "files": [],
            "patched_configs": [],
        }
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("files", [])
            data.setdefault("patched_configs", [])
            return data
    except Exception:
        pass
    return {
        "schema_version": "1.0",
        "version": __version__,
        "repo_root": str(repo_root()),
        "files": [],
        "patched_configs": [],
    }


def _prune_empty_parents(path: Path, stop_at: Path) -> None:
    cur = path.parent
    stop_resolved = stop_at.resolve()
    while cur != stop_resolved and stop_resolved in cur.parents:
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def _resolve_preferred_python(base_home: Path) -> str:
    """Prefer the provisioned Omni3D venv Python (which has `mcp` installed) when available."""
    candidates: list[Path] = []
    env_home = os.environ.get("O3D_HOME", "").strip()
    if env_home:
        candidates.append(Path(env_home).expanduser())
    cfg_path = base_home / ".omni3d" / "config.json"
    if cfg_path.is_file():
        try:
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg_data, dict) and cfg_data.get("home"):
                candidates.append(Path(str(cfg_data["home"])).expanduser())
        except Exception:
            pass
    candidates.append(base_home / ".omni3d")

    rel_py = Path("venv") / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    for root in candidates:
        cand = root / rel_py
        if cand.is_file():
            return str(cand.resolve())
    return sys.executable


def install_harnesses(
    *,
    targets: str | list[str] | None = "all",
    dest: str | Path | None = None,
    dry_run: bool = False,
    detected_only: bool = False,
    force: bool = False,
    python_exe: str | None = None,
) -> dict[str, Any]:
    """Install Omni3D Studio adapters into selected harnesses and write SHA-256 manifest."""
    selected = parse_targets(targets) if isinstance(targets, (str, type(None))) else parse_targets(",".join(targets))
    base_home = resolve_base_home(dest)
    src_root = repo_root()
    py_exe = python_exe or _resolve_preferred_python(base_home)

    if detected_only:
        detected = set(detect_harnesses(base_home))
        selected = [h for h in selected if h in detected]

    mpath = manifest_path_for(base_home)
    existing_manifest = _load_manifest(mpath)

    # Index existing manifest records so re-installs preserve creation ownership and other harnesses
    files_by_path: dict[str, dict[str, Any]] = {
        os.path.normcase(str(e["path"])): dict(e)
        for e in existing_manifest.get("files", [])
        if isinstance(e, dict) and e.get("path")
    }
    patches_by_key: dict[tuple[str, str], dict[str, Any]] = {
        (os.path.normcase(str(e["path"])), str(e.get("kind", ""))): dict(e)
        for e in existing_manifest.get("patched_configs", [])
        if isinstance(e, dict) and e.get("path")
    }

    planned_actions: list[dict[str, str]] = []
    written_files: list[str] = []
    pruned_files: list[str] = []
    patched_files: list[str] = []

    mcp_std = _mcp_server_entry(src_root, py_exe)
    mcp_oc = _opencode_mcp_entry(src_root, py_exe)

    for harness in selected:
        owned, patches = _build_harness_plan(harness, base_home, src_root, py_exe)
        new_keys = {os.path.normcase(str(tp)) for tp, _ in owned}

        # Prune stale previously-owned files for this harness no longer in the active plan
        stale_keys = [
            k for k, rec in list(files_by_path.items())
            if rec.get("harness") == harness and k not in new_keys
        ]
        for sk in stale_keys:
            stale_p = Path(str(files_by_path[sk]["path"]))
            planned_actions.append({"action": "prune_stale", "harness": harness, "path": str(stale_p)})
            if dry_run:
                continue
            if stale_p.is_file():
                stale_p.unlink(missing_ok=True)
                _prune_empty_parents(stale_p, base_home)
                pruned_files.append(str(stale_p))
            files_by_path.pop(sk, None)

        # Also clean known legacy pre-consolidation skill dirs (e.g. skills/omni3d-studio, skills/npr-anime)
        for legacy_dir in _legacy_superseded_paths(harness, base_home):
            if legacy_dir.exists():
                for lp in sorted(legacy_dir.rglob("*"), reverse=True):
                    if lp.is_file() and os.path.normcase(str(lp)) not in new_keys:
                        planned_actions.append({"action": "prune_legacy", "harness": harness, "path": str(lp)})
                        if not dry_run:
                            lp.unlink(missing_ok=True)
                            pruned_files.append(str(lp))
                    elif lp.is_dir() and not dry_run:
                        try:
                            lp.rmdir()
                        except OSError:
                            pass
                if not dry_run:
                    try:
                        legacy_dir.rmdir()
                    except OSError:
                        pass

        for target_path, content in owned:
            planned_actions.append({"action": "write", "harness": harness, "path": str(target_path)})
            if dry_run:
                continue
            _atomic_write_bytes(target_path, content)
            digest = _sha256_bytes(content)
            written_files.append(str(target_path))
            files_by_path[os.path.normcase(str(target_path))] = {
                "path": str(target_path),
                "sha256": digest,
                "harness": harness,
            }

        for patch in patches:
            cfg_path: Path = patch["path"]
            kind: str = patch["kind"]
            planned_actions.append({"action": f"patch:{kind}", "harness": harness, "path": str(cfg_path)})
            if dry_run:
                continue

            pkey = (os.path.normcase(str(cfg_path)), kind)
            prev_record = patches_by_key.get(pkey)

            if kind == "json_mcp":
                existed = _patch_json_mcp(cfg_path, patch["key"], mcp_std, root_field="mcpServers")
            elif kind == "json_opencode_mcp":
                existed = _patch_json_mcp(cfg_path, patch["key"], mcp_oc, root_field="mcp")
            elif kind == "json_claude_hooks":
                existed = _patch_claude_hooks(cfg_path, py_exe, patch["guard_path"])
            elif kind == "toml_mcp":
                existed = _patch_toml_mcp(cfg_path, mcp_std)
            else:
                raise ValueError(f"Unknown patch kind: {kind}")

            created_by_omni3d = (
                bool(prev_record.get("created_by_omni3d", False))
                if prev_record is not None
                else (not existed)
            )
            patches_by_key[pkey] = {
                "path": str(cfg_path),
                "harness": harness,
                "kind": kind,
                "key": patch.get("key", "omni3d"),
                "created_by_omni3d": created_by_omni3d,
            }
            patched_files.append(str(cfg_path))

    if not dry_run and selected:
        manifest_out = {
            "schema_version": "1.0",
            "version": __version__,
            "repo_root": str(src_root),
            "base_home": str(base_home),
            "harnesses": sorted({e.get("harness", "") for e in files_by_path.values() if e.get("harness")}),
            "files": sorted(files_by_path.values(), key=lambda x: str(x["path"])),
            "patched_configs": sorted(patches_by_key.values(), key=lambda x: (str(x["path"]), str(x["kind"]))),
        }
        _atomic_write_text(mpath, json.dumps(manifest_out, indent=2, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "action": "install",
        "dry_run": dry_run,
        "force": force,
        "detected_only": detected_only,
        "base_home": str(base_home),
        "manifest": str(mpath),
        "harnesses": selected,
        "planned_count": len(planned_actions),
        "planned_actions": planned_actions,
        "written_files": written_files,
        "pruned_files": pruned_files,
        "patched_configs": patched_files,
    }


def uninstall_harnesses(
    *,
    targets: str | list[str] | None = "all",
    dest: str | Path | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Atomically uninstall manifest-tracked files and prune Omni3D entries from shared configs."""
    selected = parse_targets(targets) if isinstance(targets, (str, type(None))) else parse_targets(",".join(targets))
    selected_set = set(selected)
    base_home = resolve_base_home(dest)
    mpath = manifest_path_for(base_home)

    if not mpath.is_file():
        return {
            "ok": True,
            "action": "uninstall",
            "dry_run": dry_run,
            "base_home": str(base_home),
            "manifest": str(mpath),
            "harnesses": selected,
            "removed_files": [],
            "skipped_modified": [],
            "already_missing": [],
            "pruned_configs": [],
            "message": "No install manifest found; nothing to uninstall.",
        }

    manifest = _load_manifest(mpath)
    remaining_files: list[dict[str, Any]] = []
    remaining_patches: list[dict[str, Any]] = []

    removed_files: list[str] = []
    skipped_modified: list[str] = []
    already_missing: list[str] = []
    pruned_configs: list[str] = []
    planned_actions: list[dict[str, str]] = []

    for entry in manifest.get("files", []):
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        harness = str(entry.get("harness", ""))
        if harness and harness not in selected_set:
            remaining_files.append(entry)
            continue

        fpath = Path(entry["path"])
        planned_actions.append({"action": "remove", "harness": harness, "path": str(fpath)})
        if dry_run:
            continue

        if not fpath.exists():
            already_missing.append(str(fpath))
            continue

        expected_sha = str(entry.get("sha256", "")).lower()
        actual_sha = _sha256_bytes(fpath.read_bytes()).lower()
        if expected_sha and actual_sha != expected_sha and not force:
            skipped_modified.append(str(fpath))
            continue

        try:
            fpath.unlink()
            _prune_empty_parents(fpath, base_home)
            removed_files.append(str(fpath))
        except OSError:
            skipped_modified.append(str(fpath))

    for patch in manifest.get("patched_configs", []):
        if not isinstance(patch, dict) or not patch.get("path"):
            continue
        harness = str(patch.get("harness", ""))
        if harness and harness not in selected_set:
            remaining_patches.append(patch)
            continue

        cfg_path = Path(patch["path"])
        kind = str(patch.get("kind", ""))
        key = str(patch.get("key", "omni3d"))
        created_by_omni3d = bool(patch.get("created_by_omni3d", False))

        planned_actions.append({"action": f"unpatch:{kind}", "harness": harness, "path": str(cfg_path)})
        if dry_run:
            continue

        if kind == "json_mcp":
            status = _unpatch_json_mcp(cfg_path, key, created_by_omni3d, root_field="mcpServers")
        elif kind == "json_opencode_mcp":
            status = _unpatch_json_mcp(cfg_path, key, created_by_omni3d, root_field="mcp")
        elif kind == "json_claude_hooks":
            status = _unpatch_claude_hooks(cfg_path, created_by_omni3d)
        elif kind == "toml_mcp":
            status = _unpatch_toml_mcp(cfg_path, created_by_omni3d)
        else:
            status = "skipped"

        if status in ("pruned", "removed"):
            pruned_configs.append(str(cfg_path))
        elif status == "already_missing":
            already_missing.append(str(cfg_path))

    if not dry_run:
        if not remaining_files and not remaining_patches:
            mpath.unlink(missing_ok=True)
            _prune_empty_parents(mpath, base_home)
        else:
            manifest["files"] = remaining_files
            manifest["patched_configs"] = remaining_patches
            manifest["harnesses"] = sorted({e.get("harness", "") for e in remaining_files if e.get("harness")})
            _atomic_write_text(mpath, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "action": "uninstall",
        "dry_run": dry_run,
        "force": force,
        "base_home": str(base_home),
        "manifest": str(mpath),
        "harnesses": selected,
        "planned_count": len(planned_actions),
        "planned_actions": planned_actions,
        "removed_files": removed_files,
        "skipped_modified": skipped_modified,
        "already_missing": already_missing,
        "pruned_configs": pruned_configs,
    }
