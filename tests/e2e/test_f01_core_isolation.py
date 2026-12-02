"""F01 Opaque-Box E2E Tests: MIT Core, GPL Subprocess Isolation & Zero Hardcoding."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .assertions import (
    assert_no_hardcoded_local_paths,
    assert_no_import_bpy,
    assert_repo_size_under,
)
from .fixtures import E2EContext
from .registry import e2e_test

_BLENDER_MODULES = ("bpy", "bmesh", "mathutils", "gpu", "aud")
_WORKSTATION_TOKENS = (
    "Admin" + "istrator",
    "New " + "Folder",
    "01_Blender_" + "Assets",
    "Chiaki" + "Studio",
    "Omni3D" + "Studio",
)


@e2e_test(
    test_id="F01_T1_01",
    feature="F01",
    tier=1,
    milestone="M0",
    title="Repository total size under 50 MB and core layout present",
    tags=("m0", "hygiene", "layout"),
)
def test_f01_t1_01_repo_size_and_layout(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d")
    ctx.require_repo_path("pyproject.toml")
    for required_dir in ("o3d", "bridges", "references", "assets"):
        ctx.require_repo_path(required_dir)
        assert (ctx.repo_root / required_dir).is_dir(), f"Missing core directory: {required_dir}"
    size_mb = assert_repo_size_under(ctx.repo_root, max_mb=50.0)
    assert 0.0 < size_mb < 50.0


@e2e_test(
    test_id="F01_T1_02",
    feature="F01",
    tier=1,
    milestone="M0",
    title="MIT LICENSE and THIRD_PARTY_NOTICES.md validity",
    tags=("m0", "license"),
)
def test_f01_t1_02_license_and_notices(ctx: E2EContext) -> None:
    lic_path = ctx.require_repo_path("LICENSE")
    notices_path = ctx.require_repo_path("THIRD_PARTY_NOTICES.md")

    lic_text = lic_path.read_text(encoding="utf-8")
    notices_text = notices_path.read_text(encoding="utf-8")

    assert "MIT" in lic_text, "LICENSE must declare MIT license"
    assert "Permission is hereby granted, free of charge" in lic_text
    assert notices_text.strip(), "THIRD_PARTY_NOTICES.md must be non-empty"
    low = notices_text.lower()
    assert "blender" in low and ("gpl" in low or "subprocess" in low), (
        "THIRD_PARTY_NOTICES.md must document Blender/GPL subprocess boundary"
    )


@e2e_test(
    test_id="F01_T1_03",
    feature="F01",
    tier=1,
    milestone="M0",
    title="Zero static import bpy or Blender modules inside o3d/",
    tags=("m0", "isolation", "gpl"),
)
def test_f01_t1_03_zero_static_import_bpy(ctx: E2EContext) -> None:
    o3d_dir = ctx.require_repo_path("o3d")
    assert_no_import_bpy(o3d_dir)


@e2e_test(
    test_id="F01_T1_04",
    feature="F01",
    tier=1,
    milestone="M0",
    title="Zero hardcoded local drive letters or user paths in codebase",
    tags=("m0", "hygiene", "portability"),
)
def test_f01_t1_04_zero_hardcoded_paths(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d")
    assert_no_hardcoded_local_paths(ctx.repo_root)


@e2e_test(
    test_id="F01_T1_05",
    feature="F01",
    tier=1,
    milestone="M0",
    title="External Python o3d CLI runs cleanly without bpy installed",
    tags=("m0", "cli", "isolation"),
)
def test_f01_t1_05_o3d_runs_without_bpy(ctx: E2EContext) -> None:
    ctx.require_o3d()
    res = ctx.run_o3d(["--help"], env=ctx.sandbox_env())
    assert res.returncode == 0, f"o3d --help failed: {res.combined_output}"
    assert res.stdout.strip(), "o3d --help produced empty stdout"
    assert "No module named 'bpy'" not in res.combined_output


@e2e_test(
    test_id="F01_T1_06",
    feature="F01",
    tier=1,
    milestone="M0",
    title="Subprocess IPC bridge separation and O3D_HOME env isolation",
    tags=("m0", "isolation", "ipc"),
)
def test_f01_t1_06_bridge_separation_and_env_overrides(ctx: E2EContext) -> None:
    bridges_dir = ctx.require_repo_path("bridges/blender")
    ctx.require_o3d()

    bridge_py = list(bridges_dir.glob("*.py"))
    assert bridge_py, "bridges/blender must contain Python bridge scripts"

    env = ctx.sandbox_env()
    before_repo_files = {str(p.relative_to(ctx.repo_root)) for p in ctx.repo_root.rglob("*") if p.is_file()}
    res = ctx.run_o3d(["doctor", "--json"], env=env)
    assert res.returncode == 0, f"o3d doctor --json failed: {res.combined_output}"
    data = res.json()
    assert isinstance(data, dict)

    after_repo_files = {
        str(p.relative_to(ctx.repo_root))
        for p in ctx.repo_root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    new_in_repo = {f for f in (after_repo_files - before_repo_files) if "__pycache__" not in f}
    assert not new_in_repo, f"o3d doctor mutated repo_root instead of O3D_HOME: {sorted(new_in_repo)}"


@e2e_test(
    test_id="F01_T2_01",
    feature="F01",
    tier=2,
    milestone="M0",
    title="Dynamic bpy import evasion detection in o3d/",
    tags=("m0", "isolation", "bva"),
)
def test_f01_t2_01_no_dynamic_bpy_evasion(ctx: E2EContext) -> None:
    o3d_dir = ctx.require_repo_path("o3d")
    assert_no_import_bpy(o3d_dir)

    hits: list[str] = []
    for py_file in sorted(o3d_dir.rglob("*.py")):
        src = py_file.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src, filename=str(py_file))
        rel = str(py_file.relative_to(o3d_dir))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn_name = ""
                if isinstance(node.func, ast.Name):
                    fn_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    fn_name = node.func.attr
                if fn_name in ("__import__", "import_module", "find_spec") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        root_mod = arg0.value.split(".", 1)[0]
                        if root_mod in _BLENDER_MODULES:
                            hits.append(f"{rel}:{node.lineno}: {fn_name}({arg0.value!r})")
    assert not hits, "Dynamic Blender import evasion detected:\n" + "\n".join(hits)


@e2e_test(
    test_id="F01_T2_02",
    feature="F01",
    tier=2,
    milestone="M0",
    title="Zero workstation-specific token leakage in skills, references & configs",
    tags=("m0", "hygiene", "negative"),
)
def test_f01_t2_02_no_workstation_leakage_in_docs_configs(ctx: E2EContext) -> None:
    ctx.require_repo_path("SKILL.md")

    scan_targets: list[Path] = []
    for name in ("SKILL.md", "pyproject.toml", "plugin.json", "hooks.json"):
        p = ctx.repo_root / name
        if p.is_file():
            scan_targets.append(p)
    for folder in ("commands", "agents", "rules", "references"):
        d = ctx.repo_root / folder
        if d.is_dir():
            scan_targets.extend(sorted(d.rglob("*.md")))

    drive_file_uri_re = re.compile(r"file:///[A-Za-z]" + chr(58) + r"[/\\]")
    leaks: list[str] = []
    for path in scan_targets:
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = str(path.relative_to(ctx.repo_root))
        for idx, line in enumerate(text.splitlines(), start=1):
            if drive_file_uri_re.search(line):
                leaks.append(f"{rel}:{idx}: file:/// drive URI")
            for tok in _WORKSTATION_TOKENS:
                if tok in line:
                    leaks.append(f"{rel}:{idx}: workstation token {tok!r}")
    assert not leaks, "Workstation-specific tokens leaked in docs/configs:\n" + "\n".join(leaks[:20])


@e2e_test(
    test_id="F01_T2_03",
    feature="F01",
    tier=2,
    milestone="M0",
    title="Poisoned bpy.py on PYTHONPATH is never imported by o3d",
    tags=("m0", "isolation", "negative"),
)
def test_f01_t2_03_poisoned_bpy_never_imported(ctx: E2EContext) -> None:
    ctx.require_o3d()
    poison_dir = ctx.out_dir / "poison_bpy"
    poison_dir.mkdir(parents=True, exist_ok=True)
    (poison_dir / "bpy.py").write_text('raise RuntimeError("GPL_LEAK")\n', encoding="utf-8")

    env = ctx.sandbox_env()
    env["PYTHONPATH"] = f"{poison_dir};{env['PYTHONPATH']}" if ";" in env["PYTHONPATH"] else f"{poison_dir}:{env['PYTHONPATH']}"

    for args in (["--help"], ["doctor", "--json"]):
        res = ctx.run_o3d(args, env=env)
        assert "GPL_LEAK" not in res.combined_output, f"o3d {args} attempted to import bpy!"
        assert res.returncode == 0, f"o3d {args} failed with poisoned bpy on PYTHONPATH: {res.combined_output}"


@e2e_test(
    test_id="F01_T2_04",
    feature="F01",
    tier=2,
    milestone="M0",
    title="Repository bloat and forbidden binary/cache artifact BVA",
    tags=("m0", "hygiene", "bva"),
)
def test_f01_t2_04_repo_bloat_and_forbidden_artifacts(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d")
    max_single = 15 * 1024 * 1024
    forbidden_exts = {".blend1", ".blend2", ".exr", ".mp4"}
    forbidden_dirs = {"e2e_runs", "hf-cache"}
    skip = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}

    violations: list[str] = []
    for path in ctx.repo_root.rglob("*"):
        if any(part in skip for part in path.parts):
            continue
        rel = str(path.relative_to(ctx.repo_root))
        if path.is_dir() and path.name in forbidden_dirs:
            violations.append(f"Forbidden directory committed: {rel}")
            continue
        if path.is_file():
            if path.suffix.lower() in forbidden_exts:
                violations.append(f"Forbidden artifact committed: {rel}")
            sz = path.stat().st_size
            if sz >= max_single:
                violations.append(f"Single file >= 15 MB ({sz} bytes): {rel}")

    assert not violations, "Repository artifact violations:\n" + "\n".join(violations)


@e2e_test(
    test_id="F01_T2_05",
    feature="F01",
    tier=2,
    milestone="M0",
    title="Invalid O3D_BLENDER over IPC boundary handled without traceback",
    tags=("m0", "isolation", "error-contract"),
)
def test_f01_t2_05_invalid_o3d_blender_error_contract(ctx: E2EContext) -> None:
    ctx.require_o3d()
    missing_exe = ctx.out_dir / "missing_blender.exe"
    env = ctx.sandbox_env({"O3D_BLENDER": str(missing_exe)})
    res = ctx.run_o3d(["doctor", "--json"], env=env)
    assert "Traceback (most recent call last)" not in res.combined_output
    payload = res.json()
    assert isinstance(payload, dict)
    blender_info = payload.get("blender", {})
    if isinstance(blender_info, dict) and "available" in blender_info:
        assert blender_info["available"] is False


@e2e_test(
    test_id="F01_T2_06",
    feature="F01",
    tier=2,
    milestone="M0",
    title="tests/e2e self-hygiene invariant (zero hardcoded paths and zero bpy)",
    tags=("m0", "hygiene", "self-test"),
)
def test_f01_t2_06_e2e_self_hygiene(ctx: E2EContext) -> None:
    e2e_dir = ctx.repo_root / "tests" / "e2e"
    assert e2e_dir.is_dir(), f"Expected tests/e2e directory at {e2e_dir}"
    assert_no_hardcoded_local_paths(e2e_dir)
    assert_no_import_bpy(e2e_dir)
