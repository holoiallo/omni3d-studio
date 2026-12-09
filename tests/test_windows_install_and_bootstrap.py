"""Tests for Windows onboarding, uv-free pip fallback, on-demand software, and CC0 asset bootstrap."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from o3d.cli import main as o3d_main
from o3d.hub.bootstrap import ASSET_PACKS, bootstrap_asset_packs, expand_pack_names, list_bootstrap_packs
from o3d.installers.harnesses import _resolve_preferred_python, install_harnesses
from o3d.setup_cmd import (
    SOFTWARE_CATALOG,
    SOFTWARE_PRESETS,
    expand_software_tokens,
    list_software_catalog,
    run_setup,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_software_preset_expansion_and_validation() -> None:
    expanded = expand_software_tokens("core,cad,py-sim")
    assert "blender" in expanded
    assert "ffmpeg" in expanded
    assert "gltfpack" in expanded
    assert "py-cad" in expanded
    assert "py-sim" in expanded
    assert len(expanded) == len(set(expanded))

    with pytest.raises(ValueError, match="Unknown software/preset"):
        expand_software_tokens("core,nonexistent_dcc_xyz")


def test_setup_dry_run_without_uv_falls_back_to_pip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("o3d.setup_cmd._find_uv_optional", lambda: None)
    res = run_setup(
        profile="lite",
        home=tmp_path / "o3d_home",
        software="core,vfx",
        assets="studio-hdri,sfx-starter",
        add_to_path=True,
        dry_run=True,
        quiet=True,
    )
    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["uv_exe"] is None
    assert res["installer_backend"] == "pip"
    assert set(res["software"].keys()) >= {"blender", "ffmpeg", "gltfpack", "py-sim", "houdini"}
    assert res["assets"]["dry_run"] is True
    assert res["assets"]["packs"] == ["studio-hdri", "sfx-starter"]
    assert res["path_update"]["ok"] is True


def test_hub_bootstrap_expand_and_dry_run() -> None:
    assert expand_pack_names("all") == list(ASSET_PACKS.keys())
    assert expand_pack_names(["studio-hdri", "pbr-essentials"]) == ["studio-hdri", "pbr-essentials"]
    with pytest.raises(ValueError, match="Unknown asset pack"):
        expand_pack_names("studio-hdri,unknown-pack")

    catalog = list_bootstrap_packs()
    assert len(catalog) == len(ASSET_PACKS)
    res = bootstrap_asset_packs("all", res="1k", dry_run=True)
    assert res["ok"] is True
    assert res["dry_run"] is True
    assert len(res["planned_items"]) >= 8


def test_cli_setup_list_software_and_hub_bootstrap_list(capsys: pytest.CaptureFixture[str]) -> None:
    rc1 = o3d_main(["setup", "--list-software", "--json"])
    assert rc1 == 0
    data1 = json.loads(capsys.readouterr().out)
    assert data1["ok"] is True
    assert set(SOFTWARE_PRESETS.keys()).issubset(set(data1["presets"].keys()))
    assert len(data1["software"]) == len(SOFTWARE_CATALOG)

    rc2 = o3d_main(["hub", "bootstrap", "--list", "--json"])
    assert rc2 == 0
    data2 = json.loads(capsys.readouterr().out)
    assert data2["ok"] is True
    assert len(data2["packs"]) == len(ASSET_PACKS)


def test_installer_prefers_provisioned_o3d_venv_python(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("O3D_HOME", raising=False)
    fake_home = tmp_path / "user_home"
    venv_py = (
        fake_home / ".omni3d" / "venv" / "Scripts" / "python.exe"
        if sys.platform == "win32"
        else fake_home / ".omni3d" / "venv" / "bin" / "python"
    )
    venv_py.parent.mkdir(parents=True, exist_ok=True)
    venv_py.write_bytes(b"")

    resolved = _resolve_preferred_python(fake_home)
    assert Path(resolved).resolve() == venv_py.resolve()

    # Plant pre-consolidation legacy skills & stale orphan file to verify automatic pruning on install
    plug_dir = fake_home / ".gemini" / "config" / "plugins" / "omni3d-studio"
    for orphan in (
        plug_dir / "skills" / "omni3d-studio" / "SKILL.md",
        plug_dir / "skills" / "omni3d-studio" / "references" / "guardrails-full.md",
        plug_dir / "skills" / "npr-anime" / "SKILL.md",
    ):
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("stale legacy content\n", encoding="utf-8")

    res = install_harnesses(targets="antigravity", dest=fake_home, dry_run=False, force=True)
    assert res["harnesses"] == ["antigravity"]
    plug_json = json.loads((plug_dir / "plugin.json").read_text(encoding="utf-8"))
    assert Path(plug_json["mcp_servers"]["omni3d"]["command"]).resolve() == venv_py.resolve()
    assert plug_json["skills"] == ["skills/omni3d/SKILL.md"]
    assert plug_json["commands"] == ["skills/omni3d/SKILL.md"]
    installed_skills = sorted(p.relative_to(plug_dir / "skills").as_posix() for p in (plug_dir / "skills").rglob("SKILL.md"))
    assert installed_skills == ["omni3d/SKILL.md"]
    assert not (plug_dir / "skills" / "omni3d-studio").exists()
    assert not (plug_dir / "skills" / "npr-anime").exists()


def test_windows_ps1_installer_exists_and_parses() -> None:
    ps1 = REPO_ROOT / "scripts" / "install-windows.ps1"
    assert ps1.is_file()
    text = ps1.read_text(encoding="utf-8")
    assert "o3d" in text and "install.py" in text
    if sys.platform == "win32":
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            (
                "$e = $null; "
                f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1}', [ref]$null, [ref]$e); "
                "if ($e.Count -gt 0) { $e | ForEach-Object { Write-Error $_.Message }; exit 1 }"
            ),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"PowerShell syntax error: {proc.stderr}"
