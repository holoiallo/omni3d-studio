"""F02 Opaque-Box E2E Tests: Unified Source, 8-Harness Installer & Guard Hooks."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

from .fixtures import E2EContext
from .registry import e2e_test

_EXPECTED_HARNESSES = (
    "antigravity",
    "claude",
    "codex",
    "cursor",
    "windsurf",
    "cline",
    "opencode",
    "workbuddy",
)


def _snapshot_tree(root: Path) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    if not root.exists():
        return snap
    for p in sorted(root.rglob("*")):
        if p.is_file():
            data = p.read_bytes()
            snap[str(p.relative_to(root))] = (len(data), hashlib.sha256(data).hexdigest())
    return snap


def _sandbox_root(env: dict[str, str]) -> Path:
    return Path(env["HOME"]).parent


def _run_hook(ctx: E2EContext, hook_path: Path, payload: str, env: dict[str, str]):
    return ctx.run_python(["-X", "utf8", str(hook_path)], env=env, stdin_text=payload, timeout=20)


@e2e_test(
    test_id="F02_T1_01",
    feature="F02",
    tier=1,
    milestone="M0",
    title="Unified source files and install.py --help contract",
    tags=("m0", "installer", "cli"),
)
def test_f02_t1_01_unified_source_and_install_help(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    for rel in (
        "SKILL.md",
        "commands/omni3d/SKILL.md",
        "hooks/omni3d_guard.py",
        "rules/AGENTS.md",
        "plugin.json",
    ):
        p = ctx.require_repo_path(rel)
        assert p.stat().st_size > 0, f"Empty source file: {rel}"

    agents_dir = ctx.require_repo_path("agents")
    assert any(agents_dir.glob("*.md")), "agents/ must contain agent definitions"

    res = ctx.run_python([str(install_py), "--help"], env=ctx.sandbox_env())
    assert res.returncode == 0, f"install.py --help failed: {res.combined_output}"
    for flag in ("--target", "--dry-run", "--uninstall"):
        assert flag in res.stdout, f"install.py --help missing {flag}"


@e2e_test(
    test_id="F02_T1_02",
    feature="F02",
    tier=1,
    milestone="M0",
    title="install.py --target all installs all 8 harnesses in sandbox",
    tags=("m0", "installer", "harnesses"),
)
def test_f02_t1_02_install_all_8_harnesses_sandbox(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    res = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res.returncode == 0, f"install.py --target all failed: {res.combined_output}"

    sb = _sandbox_root(env)
    installed_files = [p for p in sb.rglob("*") if p.is_file()]
    assert installed_files, "install.py --target all created zero files in sandbox"

    joined_paths = "\n".join(str(p.relative_to(sb)).lower() for p in installed_files)
    for harness in _EXPECTED_HARNESSES:
        token = "roo" if harness == "cline" else harness
        assert (harness in joined_paths) or (token in joined_paths), (
            f"Missing installed adapter artifacts for harness {harness!r}"
        )

    for md_file in installed_files:
        if md_file.suffix.lower() == ".md":
            txt = md_file.read_text(encoding="utf-8", errors="replace")
            assert "<SKILL_DIR>" not in txt, f"Unexpanded <SKILL_DIR> placeholder in {md_file}"


@e2e_test(
    test_id="F02_T1_03",
    feature="F02",
    tier=1,
    milestone="M0",
    title="install.py --target all --dry-run writes zero files",
    tags=("m0", "installer", "dry-run"),
)
def test_f02_t1_03_install_dry_run_writes_zero_files(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    sb = _sandbox_root(env)
    before = _snapshot_tree(sb)

    res = ctx.run_python([str(install_py), "--target", "all", "--dry-run"], env=env)
    assert res.returncode == 0, f"install.py --dry-run failed: {res.combined_output}"
    assert res.stdout.strip(), "install.py --dry-run should output planned actions"

    after = _snapshot_tree(sb)
    assert before == after, "install.py --dry-run modified sandbox filesystem"


@e2e_test(
    test_id="F02_T1_04",
    feature="F02",
    tier=1,
    milestone="M0",
    title="SHA-256 install manifest verification and atomic --uninstall",
    tags=("m0", "installer", "manifest"),
)
def test_f02_t1_04_manifest_sha256_and_uninstall(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    sb = _sandbox_root(env)

    res_inst = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res_inst.returncode == 0, f"Install failed: {res_inst.combined_output}"

    manifests = list(sb.rglob("*install*manifest*.json")) or list(sb.rglob("*manifest*.json"))
    assert manifests, "Expected install manifest JSON in sandbox"
    manifest_path = manifests[0]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)

    entries = manifest.get("files") or manifest.get("installed") or manifest.get("entries")
    assert entries, f"Manifest contains no tracked file entries: {manifest}"

    tracked_paths: list[Path] = []
    items = entries.items() if isinstance(entries, dict) else [(e.get("path"), e) for e in entries if isinstance(e, dict)]
    for raw_p, meta in items:
        if not raw_p:
            continue
        fpath = Path(raw_p)
        assert fpath.is_file(), f"Manifest tracked file missing on disk: {fpath}"
        tracked_paths.append(fpath)
        digest = meta.get("sha256") if isinstance(meta, dict) else str(meta)
        if isinstance(digest, str) and len(digest) == 64:
            actual = hashlib.sha256(fpath.read_bytes()).hexdigest()
            assert actual == digest.lower(), f"SHA-256 mismatch for {fpath}"

    assert tracked_paths, "No valid file paths resolved from install manifest"

    res_uninst = ctx.run_python([str(install_py), "--target", "all", "--uninstall"], env=env)
    assert res_uninst.returncode == 0, f"Uninstall failed: {res_uninst.combined_output}"

    remaining = [p for p in tracked_paths if p.exists() and p != manifest_path]
    assert not remaining, f"Files remained after --uninstall: {remaining}"


@e2e_test(
    test_id="F02_T1_05",
    feature="F02",
    tier=1,
    milestone="M0",
    title="Installed harness configs pass JSON, TOML, and YAML frontmatter validation",
    tags=("m0", "installer", "schema"),
)
def test_f02_t1_05_installed_config_syntax_validation(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    res = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res.returncode == 0, f"Install failed: {res.combined_output}"

    sb = _sandbox_root(env)
    json_files = list(sb.rglob("*.json"))
    toml_files = list(sb.rglob("*.toml"))
    assert json_files, "Expected installed JSON configs across harnesses"
    assert toml_files, "Expected installed Codex TOML config"

    for jf in json_files:
        parsed = json.loads(jf.read_text(encoding="utf-8"))
        assert isinstance(parsed, (dict, list)), f"Invalid JSON root in {jf}"

    for tf in toml_files:
        parsed_toml = tomllib.loads(tf.read_text(encoding="utf-8"))
        assert isinstance(parsed_toml, dict), f"Invalid TOML root in {tf}"

    skill_mds = [p for p in sb.rglob("SKILL.md") if p.is_file()]
    assert skill_mds, "Expected installed SKILL.md files"
    for md in skill_mds:
        text = md.read_text(encoding="utf-8")
        assert text.startswith("---"), f"Missing YAML frontmatter in {md}"
        assert text.count("---") >= 2, f"Unclosed YAML frontmatter in {md}"


@e2e_test(
    test_id="F02_T1_06",
    feature="F02",
    tier=1,
    milestone="M0",
    title="hooks/omni3d_guard.py dual-protocol allow and block behavior",
    tags=("m0", "hooks", "guard"),
)
def test_f02_t1_06_guard_hook_dual_protocol(ctx: E2EContext) -> None:
    hook = ctx.require_repo_path("hooks/omni3d_guard.py")
    env = ctx.sandbox_env()

    # (a) Antigravity raw blender -b -> deny
    agy_raw = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "blender -b scene.blend"}}})
    res_a = _run_hook(ctx, hook, agy_raw, env)
    assert res_a.returncode == 0
    assert json.loads(res_a.stdout).get("decision") == "deny"

    # (b) Antigravity taskkill /IM blender.exe -> deny
    agy_tk = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "taskkill /IM blender.exe /F"}}})
    res_b = _run_hook(ctx, hook, agy_tk, env)
    assert res_b.returncode == 0
    assert json.loads(res_b.stdout).get("decision") == "deny"

    # (c) Claude Code raw blender -b -> exit 2 + stderr
    claude_raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "blender -b scene.blend"}})
    res_c = _run_hook(ctx, hook, claude_raw, env)
    assert res_c.returncode == 2, f"Expected Claude block exit 2, got {res_c.returncode}: {res_c.combined_output}"
    assert res_c.stderr.strip()

    # (d) Antigravity queued o3d render / run_queue -> allow
    agy_ok = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "python -m o3d.run_queue blender -- echo hi"}}})
    res_d = _run_hook(ctx, hook, agy_ok, env)
    assert res_d.returncode == 0
    assert json.loads(res_d.stdout).get("decision") == "allow"

    # (e) Unrelated git status -> allow
    agy_git = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}})
    res_e = _run_hook(ctx, hook, agy_git, env)
    assert res_e.returncode == 0
    assert json.loads(res_e.stdout).get("decision") == "allow"


@e2e_test(
    test_id="F02_T2_01",
    feature="F02",
    tier=2,
    milestone="M0",
    title="Invalid --target rejected cleanly with zero filesystem mutations",
    tags=("m0", "installer", "negative"),
)
def test_f02_t2_01_invalid_target_rejected(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    sb = _sandbox_root(env)
    before = _snapshot_tree(sb)

    res = ctx.run_python([str(install_py), "--target", "nonexistent_ide"], env=env)
    assert res.returncode != 0, "Invalid --target should return non-zero exit code"
    assert "nonexistent_ide" in res.combined_output or "invalid" in res.combined_output.lower()
    assert _snapshot_tree(sb) == before, "Invalid --target should not write files"


@e2e_test(
    test_id="F02_T2_02",
    feature="F02",
    tier=2,
    milestone="M0",
    title="Pre-existing user MCP configs preserved across install and uninstall",
    tags=("m0", "installer", "preservation"),
)
def test_f02_t2_02_preserve_existing_user_configs(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    home = Path(env["HOME"])

    agy_mcp = home / ".gemini" / "antigravity" / "mcp_config.json"
    agy_mcp.parent.mkdir(parents=True, exist_ok=True)
    agy_mcp.write_text(json.dumps({"mcpServers": {"keep_me": {"command": "node"}}}), encoding="utf-8")

    claude_cfg = home / ".claude.json"
    claude_cfg.write_text(json.dumps({"mcpServers": {"keep_me": {"command": "node"}}}), encoding="utf-8")

    codex_cfg = home / ".codex" / "config.toml"
    codex_cfg.parent.mkdir(parents=True, exist_ok=True)
    codex_cfg.write_text('[mcp_servers.keep_me]\ncommand = "node"\n', encoding="utf-8")

    res_inst = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res_inst.returncode == 0, f"Install failed: {res_inst.combined_output}"

    assert "keep_me" in json.loads(agy_mcp.read_text(encoding="utf-8")).get("mcpServers", {})
    assert "keep_me" in json.loads(claude_cfg.read_text(encoding="utf-8")).get("mcpServers", {})
    assert "keep_me" in tomllib.loads(codex_cfg.read_text(encoding="utf-8")).get("mcp_servers", {})

    res_un = ctx.run_python([str(install_py), "--target", "all", "--uninstall"], env=env)
    assert res_un.returncode == 0, f"Uninstall failed: {res_un.combined_output}"

    assert "keep_me" in json.loads(agy_mcp.read_text(encoding="utf-8")).get("mcpServers", {})
    assert "keep_me" in json.loads(claude_cfg.read_text(encoding="utf-8")).get("mcpServers", {})
    assert "keep_me" in tomllib.loads(codex_cfg.read_text(encoding="utf-8")).get("mcp_servers", {})


@e2e_test(
    test_id="F02_T2_03",
    feature="F02",
    tier=2,
    milestone="M0",
    title="Codex closed inline TOML mcp_servers = {} edge case",
    tags=("m0", "installer", "toml", "bva"),
)
def test_f02_t2_03_codex_inline_toml_edge_case(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    codex_cfg = Path(env["HOME"]) / ".codex" / "config.toml"
    codex_cfg.parent.mkdir(parents=True, exist_ok=True)
    codex_cfg.write_text("mcp_servers = {}\n", encoding="utf-8")

    res = ctx.run_python([str(install_py), "--target", "codex"], env=env)
    assert "Traceback (most recent call last)" not in res.combined_output
    parsed = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)


@e2e_test(
    test_id="F02_T2_04",
    feature="F02",
    tier=2,
    milestone="M0",
    title="Uninstall resilience when managed files are missing or modified",
    tags=("m0", "installer", "error-contract"),
)
def test_f02_t2_04_uninstall_resilience_missing_modified_files(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    sb = _sandbox_root(env)

    res_inst = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res_inst.returncode == 0

    candidates = [p for p in sb.rglob("SKILL.md") if p.is_file()]
    assert len(candidates) >= 1
    candidates[0].unlink()
    if len(candidates) >= 2:
        candidates[1].write_text("# user modified\n", encoding="utf-8")

    res_u1 = ctx.run_python([str(install_py), "--target", "all", "--uninstall"], env=env)
    assert res_u1.returncode == 0, f"First uninstall crashed: {res_u1.combined_output}"
    assert "Traceback (most recent call last)" not in res_u1.combined_output

    res_u2 = ctx.run_python([str(install_py), "--target", "all", "--uninstall"], env=env)
    assert res_u2.returncode == 0, f"Repeated uninstall crashed: {res_u2.combined_output}"


@e2e_test(
    test_id="F02_T2_05",
    feature="F02",
    tier=2,
    milestone="M0",
    title="omni3d_guard.py malformed inputs and case-insensitive taskkill edge cases",
    tags=("m0", "hooks", "bva"),
)
def test_f02_t2_05_guard_hook_edge_cases(ctx: E2EContext) -> None:
    hook = ctx.require_repo_path("hooks/omni3d_guard.py")
    env = ctx.sandbox_env()

    for benign in ("", "{bad", json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "blender --version"}}}), json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "chiaki status"}}})):
        res = _run_hook(ctx, hook, benign, env)
        assert res.returncode == 0, f"Guard unexpectedly blocked/crashed on {benign!r}: {res.combined_output}"

    tk_upper = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "TaskKill /F /im BLENDER.EXE"}}})
    res_tk = _run_hook(ctx, hook, tk_upper, env)
    assert res_tk.returncode == 0
    assert json.loads(res_tk.stdout).get("decision") == "deny"

    ps_raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": 'powershell -c "blender -b scene.blend"'}})
    res_ps = _run_hook(ctx, hook, ps_raw, env)
    assert res_ps.returncode == 2, f"Expected Claude hook to block wrapped blender -b: {res_ps.combined_output}"


@e2e_test(
    test_id="F02_T2_06",
    feature="F02",
    tier=2,
    milestone="M0",
    title="install.py --target all idempotency on repeated install",
    tags=("m0", "installer", "idempotency"),
)
def test_f02_t2_06_install_idempotency(ctx: E2EContext) -> None:
    install_py = ctx.require_repo_path("install.py")
    env = ctx.sandbox_env()
    sb = _sandbox_root(env)

    res1 = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res1.returncode == 0, res1.combined_output
    res2 = ctx.run_python([str(install_py), "--target", "all"], env=env)
    assert res2.returncode == 0, res2.combined_output

    for jf in sb.rglob("*.json"):
        json.loads(jf.read_text(encoding="utf-8"))
    for tf in sb.rglob("*.toml"):
        tomllib.loads(tf.read_text(encoding="utf-8"))

    for md in sb.rglob("*rules*.md"):
        txt = md.read_text(encoding="utf-8")
        assert txt.count("Omni3D") <= 6, f"Possible duplicated Omni3D block in {md}"
