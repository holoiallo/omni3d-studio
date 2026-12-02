"""Environment, portable tool, on-demand 3D software, and CC0 asset provisioning (`o3d setup`)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
import urllib.request
import zipfile

from o3d.config import default_config_path, get_config, load_user_config, save_user_config
from o3d.hub.bootstrap import ASSET_PACKS, bootstrap_asset_packs, list_bootstrap_packs
from o3d.run_queue import run as queue_run

STANDARD_PACKAGES: tuple[str, ...] = (
    "trimesh",
    "manifold3d",
    "xatlas",
    "coacd",
    "build123d",
    "usd-core",
    "opencolorio",
    "openimageio",
    "opentimelineio",
    "pyloudnorm",
    "soundfile",
    "mcp",
    "playwright",
    "pillow",
    "numpy",
    "scipy",
    "httpx",
    "pytest",
)

LITE_PACKAGES: tuple[str, ...] = ("mcp", "httpx", "pillow", "numpy", "pytest")

PROFILE_PACKAGES: dict[str, tuple[str, ...]] = {
    "lite": LITE_PACKAGES,
    "cloud": LITE_PACKAGES,
    "standard": STANDARD_PACKAGES,
    "studio": STANDARD_PACKAGES + ("huggingface-hub",),
}

GLTFPACK_FALLBACK_TAG = "v1.3"
RHUBARB_FALLBACK_TAG = "v1.14.0"


@dataclass(frozen=True, slots=True)
class SoftwareSpec:
    name: str
    display_name: str
    category: str  # core | dcc | portable | python_engine | guided
    install_method: str  # winget | portable_github | pip | guided
    license: str
    description: str
    winget_id: str | None = None
    github_repo: str | None = None
    asset_keywords_win: tuple[str, ...] = ()
    pip_packages: tuple[str, ...] = ()
    official_url: str | None = None
    non_win_hint: str | None = None


SOFTWARE_CATALOG: dict[str, SoftwareSpec] = {
    # Essential core
    "blender": SoftwareSpec(
        name="blender",
        display_name="Blender (>= 4.2)",
        category="core",
        install_method="winget",
        license="GPL-3.0",
        description="Core 3D modeling, Cycles/EEVEE rendering, Grease Pencil, Geometry Nodes",
        winget_id="BlenderFoundation.Blender",
        official_url="https://www.blender.org/download/",
        non_win_hint="brew install --cask blender  # or download from https://www.blender.org/download/",
    ),
    "ffmpeg": SoftwareSpec(
        name="ffmpeg",
        display_name="FFmpeg",
        category="core",
        install_method="winget",
        license="LGPL / GPL",
        description="Required for MP4 encoding, audio mastering, and A/V muxing",
        winget_id="Gyan.FFmpeg",
        official_url="https://ffmpeg.org/download.html",
        non_win_hint="brew install ffmpeg  # or sudo apt install ffmpeg",
    ),
    "uv": SoftwareSpec(
        name="uv",
        display_name="uv (Fast Python Package Manager)",
        category="core",
        install_method="winget",
        license="MIT / Apache-2.0",
        description="Optional fast Python venv/wheel manager (pip fallback works without it)",
        winget_id="astral-sh.uv",
        official_url="https://docs.astral.sh/uv/",
        non_win_hint="curl -LsSf https://astral.sh/uv/install.sh | sh",
    ),
    # Optional open-source desktop DCCs
    "freecad": SoftwareSpec(
        name="freecad",
        display_name="FreeCAD",
        category="dcc",
        install_method="winget",
        license="LGPL-2.0+",
        description="Parametric BREP CAD & STEP/IGES engineering workflows (D6)",
        winget_id="FreeCAD.FreeCAD",
        official_url="https://www.freecad.org/downloads.php",
        non_win_hint="brew install --cask freecad  # or download AppImage/deb from freecad.org",
    ),
    "godot": SoftwareSpec(
        name="godot",
        display_name="Godot Engine 4",
        category="dcc",
        install_method="winget",
        license="MIT",
        description="Lightweight MIT real-time 3D engine & interactive scenes (D7)",
        winget_id="GodotEngine.GodotEngine",
        official_url="https://godotengine.org/download/",
        non_win_hint="brew install --cask godot  # or download from godotengine.org",
    ),
    "natron": SoftwareSpec(
        name="natron",
        display_name="Natron",
        category="dcc",
        install_method="winget",
        license="GPL-2.0",
        description="Node-based 32-bit Multi-Layer OpenEXR optical compositor",
        winget_id="Natron.Natron",
        official_url="https://natrongithub.github.io/",
        non_win_hint="Download macOS/Linux installer from https://natrongithub.github.io/",
    ),
    # Portable tools extracted into <O3D_HOME>/tools & <O3D_HOME>/bin
    "gltfpack": SoftwareSpec(
        name="gltfpack",
        display_name="gltfpack (meshoptimizer)",
        category="portable",
        install_method="portable_github",
        license="MIT",
        description="GLB/glTF meshopt compression and LOD optimization",
        github_repo="zeux/meshoptimizer",
        asset_keywords_win=("windows", ".zip"),
        official_url="https://github.com/zeux/meshoptimizer/releases",
    ),
    "rhubarb": SoftwareSpec(
        name="rhubarb",
        display_name="Rhubarb Lip Sync",
        category="portable",
        install_method="portable_github",
        license="MIT",
        description="Offline audio-to-phoneme lip-sync extractor (D3)",
        github_repo="DanielSWolf/rhubarb-lip-sync",
        asset_keywords_win=("windows", ".zip"),
        official_url="https://github.com/DanielSWolf/rhubarb-lip-sync/releases",
    ),
    "material_maker": SoftwareSpec(
        name="material_maker",
        display_name="Material Maker",
        category="portable",
        install_method="portable_github",
        license="MIT",
        description="Node-based procedural PBR material & texture author",
        github_repo="RodZill4/material-maker",
        asset_keywords_win=("windows", ".zip"),
        official_url="https://github.com/RodZill4/material-maker/releases",
    ),
    "instant_meshes": SoftwareSpec(
        name="instant_meshes",
        display_name="Instant Meshes",
        category="portable",
        install_method="portable_github",
        license="BSD-3-Clause",
        description="Field-aligned automatic quad retopology CLI/GUI",
        github_repo="wjakob/instant-meshes",
        asset_keywords_win=("windows", ".zip"),
        official_url="https://github.com/wjakob/instant-meshes/releases",
    ),
    "brush": SoftwareSpec(
        name="brush",
        display_name="Brush (WGPU 3DGS)",
        category="portable",
        install_method="portable_github",
        license="Apache-2.0",
        description="Rust/WGPU 3D Gaussian Splatting trainer & viewer (D7)",
        github_repo="ArthurBrussee/brush",
        asset_keywords_win=("windows", ".zip"),
        official_url="https://github.com/ArthurBrussee/brush/releases",
    ),
    # On-demand Python 3D engine bundles (installed into <O3D_HOME>/venv)
    "py-cad": SoftwareSpec(
        name="py-cad",
        display_name="Python CAD Bundle (Build123d + Manifold3D + CoACD)",
        category="python_engine",
        install_method="pip",
        license="Apache-2.0 / MIT",
        description="Parametric STEP/STL CAD & SimReady convex decomposition",
        pip_packages=("build123d", "manifold3d", "coacd"),
    ),
    "py-mesh": SoftwareSpec(
        name="py-mesh",
        display_name="Python Mesh Bundle (PyMeshLab + Open3D + Trimesh + xatlas)",
        category="python_engine",
        install_method="pip",
        license="MIT / GPL-3.0 wheel",
        description="Quad/surface remeshing, repair, point clouds, and UV unwrapping",
        pip_packages=("pymeshlab", "open3d", "trimesh", "xatlas"),
    ),
    "py-sim": SoftwareSpec(
        name="py-sim",
        display_name="Python Physics Bundle (MuJoCo + NVIDIA Warp)",
        category="python_engine",
        install_method="pip",
        license="Apache-2.0",
        description="Robotics rigid-body physics (MuJoCo) & GPU MPM/cloth/fluid kernels (Warp)",
        pip_packages=("mujoco", "warp-lang"),
    ),
    "py-render": SoftwareSpec(
        name="py-render",
        display_name="Mitsuba 3 (Differentiable Path Tracer)",
        category="python_engine",
        install_method="pip",
        license="BSD-3-Clause",
        description="Spectral / differentiable headless path tracer",
        pip_packages=("mitsuba",),
    ),
    "py-sfm": SoftwareSpec(
        name="py-sfm",
        display_name="pycolmap (COLMAP Photogrammetry)",
        category="python_engine",
        install_method="pip",
        license="BSD-3-Clause",
        description="Structure-from-Motion camera calibration for 3DGS / photogrammetry",
        pip_packages=("pycolmap",),
    ),
    "py-ai3d": SoftwareSpec(
        name="py-ai3d",
        display_name="AI-3D & Photo-to-PBR Helpers",
        category="python_engine",
        install_method="pip",
        license="Apache-2.0",
        description="HuggingFace Hub + OpenCV Photo-to-PBR utilities",
        pip_packages=("huggingface-hub", "opencv-python-headless"),
    ),
    # Account-gated / official installer guided DCCs
    "houdini": SoftwareSpec(
        name="houdini",
        display_name="SideFX Houdini (Apprentice Free / Indie / FX)",
        category="guided",
        install_method="guided",
        license="SideFX EULA",
        description="Industry-standard FLIP fluids, Pyro, Vellum cloth, RBD, Solaris USD",
        official_url="https://www.sidefx.com/products/houdini-apprentice/",
    ),
    "ue5": SoftwareSpec(
        name="ue5",
        display_name="Unreal Engine 5 (via Epic Games Launcher)",
        category="guided",
        install_method="guided",
        license="Unreal Engine EULA",
        description="Real-time Lumen / Nanite / Movie Render Queue cinematics",
        official_url="https://www.unrealengine.com/download",
    ),
}

SOFTWARE_PRESETS: dict[str, tuple[str, ...]] = {
    "core": ("blender", "ffmpeg", "gltfpack"),
    "cad": ("freecad", "py-cad"),
    "mesh": ("instant_meshes", "py-mesh"),
    "lookdev": ("material_maker", "natron"),
    "vfx": ("py-sim", "natron", "houdini"),
    "realtime": ("godot", "brush", "gltfpack"),
    "character": ("rhubarb", "instant_meshes", "py-mesh"),
    "photogrammetry": ("py-sfm", "brush"),
}


def _find_uv_optional() -> Path | None:
    exe_names = ("uv.exe", "uv") if sys.platform == "win32" else ("uv",)
    for name in exe_names:
        hit = shutil.which(name)
        if hit:
            return Path(hit)
    for base in (Path.home() / ".local" / "bin", Path.home() / ".cargo" / "bin"):
        for name in exe_names:
            cand = base / name
            if cand.is_file():
                return cand
    return None


def _find_uv() -> Path:
    found = _find_uv_optional()
    if found is None:
        raise FileNotFoundError("Could not find 'uv' on PATH or in ~/.local/bin. Install uv first.")
    return found


def _venv_python_path(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _run_cmd(cmd: list[str], *, cwd: Path | None = None, quiet: bool = False) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, Any] = {
        "cwd": str(cwd) if cwd else None,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if quiet:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.PIPE
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0:
        tail = ((proc.stderr or "") + "\n" + (proc.stdout or ""))[-1000:]
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd[:6])}\n{tail}")
    return proc


def _resolve_github_release_asset(
    repo: str,
    asset_name: str | None = None,
    fallback_url: str | None = None,
    *,
    match_keywords: tuple[str, ...] = (),
) -> tuple[str | None, str | None]:
    """Return `(download_url, asset_filename)` from GitHub latest release, falling back if provided."""
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": "omni3d-studio-setup", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assets = data.get("assets") or []
        if asset_name:
            for asset in assets:
                if asset.get("name") == asset_name and asset.get("browser_download_url"):
                    return str(asset["browser_download_url"]), str(asset["name"])
        if match_keywords:
            kws = [k.lower() for k in match_keywords]
            for asset in assets:
                name = str(asset.get("name") or "")
                low = name.lower()
                if all(k in low for k in kws) and asset.get("browser_download_url"):
                    return str(asset["browser_download_url"]), name
    except Exception:
        pass
    if fallback_url:
        return fallback_url, asset_name or Path(fallback_url).name
    return None, None


def _download_atomic(url: str, dest_path: Path, timeout: float = 120.0) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_name(f".{dest_path.name}.{os.getpid()}.part")
    req = urllib.request.Request(url, headers={"User-Agent": "omni3d-studio-setup"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(part_path, "wb") as out_f:
        shutil.copyfileobj(resp, out_f)
    os.replace(part_path, dest_path)
    return dest_path


def _install_gltfpack(bin_dir: Path) -> dict[str, Any]:
    if sys.platform == "win32":
        asset = "gltfpack-windows.zip"
        exe_name = "gltfpack.exe"
    elif sys.platform == "darwin":
        asset = "gltfpack-macos.zip"
        exe_name = "gltfpack"
    else:
        asset = "gltfpack-ubuntu.zip"
        exe_name = "gltfpack"

    target_exe = bin_dir / exe_name
    if target_exe.is_file() and target_exe.stat().st_size > 10_000:
        return {"ok": True, "status": "already_installed", "path": str(target_exe)}

    fallback = f"https://github.com/zeux/meshoptimizer/releases/download/{GLTFPACK_FALLBACK_TAG}/{asset}"
    url, _ = _resolve_github_release_asset("zeux/meshoptimizer", asset, fallback)
    assert url is not None
    zip_path = bin_dir / f".{asset}"
    try:
        _download_atomic(url, zip_path)
        with zipfile.ZipFile(zip_path, "r") as zf:
            matched = [m for m in zf.infolist() if Path(m.filename).name.lower() == exe_name.lower()]
            if not matched:
                raise RuntimeError(f"{exe_name} missing inside {asset}")
            with zf.open(matched[0], "r") as src, open(target_exe, "wb") as dst:
                shutil.copyfileobj(src, dst)
        if sys.platform != "win32":
            os.chmod(target_exe, 0o755)
        return {"ok": True, "status": "installed", "path": str(target_exe), "url": url}
    except Exception as exc:
        return {"ok": False, "status": "skipped_network_error", "error": str(exc)}
    finally:
        zip_path.unlink(missing_ok=True)


def _install_rhubarb(bin_dir: Path, tools_dir: Path) -> dict[str, Any]:
    ver_num = RHUBARB_FALLBACK_TAG.lstrip("v")
    if sys.platform == "win32":
        asset = f"Rhubarb-Lip-Sync-{ver_num}-Windows.zip"
        exe_name = "rhubarb.exe"
        shim_path = bin_dir / "rhubarb.cmd"
    elif sys.platform == "darwin":
        asset = f"Rhubarb-Lip-Sync-{ver_num}-macOS.zip"
        exe_name = "rhubarb"
        shim_path = bin_dir / "rhubarb"
    else:
        asset = f"Rhubarb-Lip-Sync-{ver_num}-Linux.zip"
        exe_name = "rhubarb"
        shim_path = bin_dir / "rhubarb"

    rhubarb_dir = tools_dir / "rhubarb"
    target_exe = rhubarb_dir / exe_name
    if target_exe.is_file() and (rhubarb_dir / "res").is_dir():
        return {"ok": True, "status": "already_installed", "path": str(target_exe), "shim": str(shim_path)}

    fallback = f"https://github.com/DanielSWolf/rhubarb-lip-sync/releases/download/{RHUBARB_FALLBACK_TAG}/{asset}"
    url, _ = _resolve_github_release_asset("DanielSWolf/rhubarb-lip-sync", asset, fallback)
    assert url is not None
    zip_path = tools_dir / f".{asset}"
    try:
        tools_dir.mkdir(parents=True, exist_ok=True)
        _download_atomic(url, zip_path)
        rhubarb_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                parts = Path(member.filename).parts
                rel_parts = parts[1:] if len(parts) > 1 and parts[0].lower().startswith("rhubarb-lip-sync") else parts
                if not rel_parts:
                    continue
                dest = rhubarb_dir.joinpath(*rel_parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        if not target_exe.is_file():
            raise RuntimeError(f"{exe_name} missing after extracting {asset}")

        if sys.platform == "win32":
            shim_path.write_text('@echo off\r\n"%~dp0..\\tools\\rhubarb\\rhubarb.exe" %*\r\n', encoding="utf-8")
        else:
            os.chmod(target_exe, 0o755)
            shim_path.unlink(missing_ok=True)
            os.symlink(Path("..") / "tools" / "rhubarb" / "rhubarb", shim_path)

        return {"ok": True, "status": "installed", "path": str(target_exe), "shim": str(shim_path), "url": url}
    except Exception as exc:
        return {"ok": False, "status": "skipped_network_error", "error": str(exc)}
    finally:
        zip_path.unlink(missing_ok=True)


def _install_portable_github_zip(spec: SoftwareSpec, tools_dir: Path) -> dict[str, Any]:
    """Download and extract a portable GitHub release zip into `<O3D_HOME>/tools/<spec.name>`."""
    if spec.name == "gltfpack":
        return _install_gltfpack(tools_dir.parent / "bin")
    if spec.name == "rhubarb":
        return _install_rhubarb(tools_dir.parent / "bin", tools_dir)

    dest_dir = tools_dir / spec.name
    if dest_dir.is_dir() and any(dest_dir.rglob("*.exe" if sys.platform == "win32" else "*")):
        return {"ok": True, "status": "already_installed", "path": str(dest_dir)}

    if sys.platform != "win32":
        return {
            "ok": False,
            "status": "manual_required",
            "hint": f"Download latest release from {spec.official_url} and extract into {dest_dir}",
            "url": spec.official_url,
        }

    assert spec.github_repo is not None
    url, asset_name = _resolve_github_release_asset(
        spec.github_repo,
        match_keywords=spec.asset_keywords_win or ("win", ".zip"),
    )
    if not url or not asset_name:
        return {
            "ok": False,
            "status": "manual_required",
            "hint": f"Could not auto-match a Windows zip asset. Download manually from {spec.official_url} into {dest_dir}",
            "url": spec.official_url,
        }

    zip_path = tools_dir / f".{asset_name}"
    try:
        tools_dir.mkdir(parents=True, exist_ok=True)
        _download_atomic(url, zip_path, timeout=180.0)
        dest_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(dest_dir)
        return {"ok": True, "status": "installed", "path": str(dest_dir), "url": url, "asset": asset_name}
    except Exception as exc:
        return {"ok": False, "status": "failed", "error": str(exc), "url": spec.official_url}
    finally:
        zip_path.unlink(missing_ok=True)


def expand_software_tokens(tokens: str | list[str] | tuple[str, ...]) -> list[str]:
    """Expand software names and preset groups (e.g. `core,cad,py-sim`) into ordered unique software IDs."""
    raw: list[str] = []
    if isinstance(tokens, str):
        raw = [t.strip().lower() for t in tokens.split(",") if t.strip()]
    else:
        for item in tokens:
            raw.extend(t.strip().lower() for t in str(item).split(",") if t.strip())

    ordered: list[str] = []
    seen: set[str] = set()
    invalid: list[str] = []

    for tok in raw:
        if tok in SOFTWARE_PRESETS:
            for member in SOFTWARE_PRESETS[tok]:
                if member not in seen:
                    seen.add(member)
                    ordered.append(member)
        elif tok in SOFTWARE_CATALOG:
            if tok not in seen:
                seen.add(tok)
                ordered.append(tok)
        else:
            invalid.append(tok)

    if invalid:
        valid_names = ", ".join(sorted(SOFTWARE_CATALOG))
        valid_presets = ", ".join(sorted(SOFTWARE_PRESETS))
        raise ValueError(
            f"Unknown software/preset(s): {', '.join(invalid)}. "
            f"Valid presets: {valid_presets} | Valid software: {valid_names}"
        )
    return ordered


def list_software_catalog() -> dict[str, Any]:
    """Return structured catalog of on-demand 3D software and domain presets."""
    return {
        "presets": {k: list(v) for k, v in SOFTWARE_PRESETS.items()},
        "software": [
            {
                "name": s.name,
                "display_name": s.display_name,
                "category": s.category,
                "install_method": s.install_method,
                "license": s.license,
                "description": s.description,
                "winget_id": s.winget_id,
                "pip_packages": list(s.pip_packages),
                "official_url": s.official_url,
            }
            for s in SOFTWARE_CATALOG.values()
        ],
    }


def _install_python_packages(
    packages: list[str],
    *,
    venv_python: Path,
    uv_exe: Path | None,
    quiet: bool = False,
) -> None:
    if not packages:
        return
    if uv_exe is not None:
        try:
            _run_cmd(
                [str(uv_exe), "pip", "install", "--python", str(venv_python), "--only-binary", ":all:", *packages],
                quiet=quiet,
            )
            return
        except Exception:
            _run_cmd(
                [str(uv_exe), "pip", "install", "--python", str(venv_python), *packages],
                quiet=quiet,
            )
            return

    # Native pip fallback (works on fresh Windows Python 3.12+ without uv)
    try:
        _run_cmd(
            [str(venv_python), "-m", "pip", "install", "--prefer-binary", *packages],
            quiet=quiet,
        )
    except Exception:
        _run_cmd([str(venv_python), "-m", "pip", "install", *packages], quiet=quiet)


def install_software_items(
    software: str | list[str] | tuple[str, ...],
    *,
    home_dir: Path,
    venv_python: Path,
    uv_exe: Path | None = None,
    dry_run: bool = False,
    quiet: bool = False,
) -> dict[str, dict[str, Any]]:
    """Install requested optional 3D software / engines on demand."""
    items = expand_software_tokens(software)
    tools_dir = home_dir / "tools"
    bin_dir = home_dir / "bin"
    results: dict[str, dict[str, Any]] = {}

    for name in items:
        spec = SOFTWARE_CATALOG[name]
        if dry_run:
            action = (
                f"winget install --id {spec.winget_id} -e"
                if spec.install_method == "winget" and spec.winget_id
                else f"pip install {' '.join(spec.pip_packages)}"
                if spec.install_method == "pip"
                else f"download portable release ({spec.github_repo})"
                if spec.install_method == "portable_github"
                else f"guided download: {spec.official_url}"
            )
            results[name] = {
                "ok": True,
                "status": "planned",
                "display_name": spec.display_name,
                "method": spec.install_method,
                "action": action,
                "official_url": spec.official_url,
            }
            continue

        if spec.install_method == "guided":
            results[name] = {
                "ok": True,
                "status": "guided_manual",
                "display_name": spec.display_name,
                "official_url": spec.official_url,
                "note": (
                    f"{spec.display_name} requires an official account/launcher installer. "
                    f"Download from {spec.official_url} — after installing, run `o3d doctor` to auto-detect it."
                ),
            }
            continue

        if spec.install_method == "pip":
            try:
                _install_python_packages(
                    list(spec.pip_packages),
                    venv_python=venv_python,
                    uv_exe=uv_exe,
                    quiet=quiet,
                )
                results[name] = {
                    "ok": True,
                    "status": "installed",
                    "display_name": spec.display_name,
                    "packages": list(spec.pip_packages),
                }
            except Exception as exc:
                results[name] = {
                    "ok": False,
                    "status": "failed",
                    "display_name": spec.display_name,
                    "error": str(exc),
                }
            continue

        if spec.install_method == "portable_github":
            bin_dir.mkdir(parents=True, exist_ok=True)
            tools_dir.mkdir(parents=True, exist_ok=True)
            results[name] = _install_portable_github_zip(spec, tools_dir)
            continue

        if spec.install_method == "winget":
            if sys.platform != "win32":
                results[name] = {
                    "ok": True,
                    "status": "manual_hint",
                    "display_name": spec.display_name,
                    "hint": spec.non_win_hint or spec.official_url,
                }
                continue
            winget = shutil.which("winget")
            if not winget or not spec.winget_id:
                results[name] = {
                    "ok": False,
                    "status": "winget_unavailable",
                    "display_name": spec.display_name,
                    "official_url": spec.official_url,
                    "hint": f"winget not found. Download manually from {spec.official_url}",
                }
                continue
            try:
                _run_cmd(
                    [
                        winget,
                        "install",
                        "--id",
                        spec.winget_id,
                        "-e",
                        "--accept-package-agreements",
                        "--accept-source-agreements",
                    ],
                    quiet=quiet,
                )
                results[name] = {
                    "ok": True,
                    "status": "installed",
                    "display_name": spec.display_name,
                    "winget_id": spec.winget_id,
                }
            except Exception as exc:
                # winget exits non-zero if package is already installed with no upgrade; keep error informative
                results[name] = {
                    "ok": False,
                    "status": "winget_error_or_already_installed",
                    "display_name": spec.display_name,
                    "winget_id": spec.winget_id,
                    "official_url": spec.official_url,
                    "error": str(exc)[-400:],
                }

    return results


def ensure_windows_user_path(dirs: list[Path], *, dry_run: bool = False) -> dict[str, Any]:
    """Safely append directories to Windows User PATH via .NET Environment API (never setx)."""
    if sys.platform != "win32":
        return {"ok": True, "status": "skipped_non_windows", "added": []}

    resolved = [str(Path(d).expanduser().resolve()) for d in dirs]
    if dry_run:
        return {"ok": True, "status": "planned", "dirs": resolved}

    ps_script = (
        "$targets = @(" + ", ".join("'" + p.replace("'", "''") + "'" for p in resolved) + "); "
        "$cur = [Environment]::GetEnvironmentVariable('Path', 'User'); "
        "$parts = @(); if ($cur) { $parts = $cur -split ';' | Where-Object { $_ -ne '' } }; "
        "$added = @(); "
        "foreach ($t in $targets) { "
        "  $exists = $false; "
        "  foreach ($p in $parts) { if ($p.TrimEnd('\\').ToLowerInvariant() -eq $t.TrimEnd('\\').ToLowerInvariant()) { $exists = $true; break } }; "
        "  if (-not $exists) { $parts += $t; $added += $t } "
        "}; "
        "if ($added.Count -gt 0) { [Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'User') }; "
        "ConvertTo-Json @{ added = $added } -Compress"
    )
    try:
        proc = _run_cmd(["powershell", "-NoProfile", "-Command", ps_script], quiet=True)
        parsed = json.loads((proc.stdout or "{}").strip() or "{}")
        added = parsed.get("added") or []
        if isinstance(added, str):
            added = [added]
        return {"ok": True, "status": "updated" if added else "already_present", "added": added}
    except Exception as exc:
        return {"ok": False, "status": "failed", "error": str(exc), "dirs": resolved}


def run_setup(
    *,
    profile: str = "standard",
    home: str | Path | None = None,
    blender: str | Path | None = None,
    skip_tools: bool = False,
    install_playwright: bool = False,
    software: str | list[str] | None = None,
    software_only: bool = False,
    assets: str | list[str] | None = None,
    asset_res: str = "1k",
    add_to_path: bool = False,
    dry_run: bool = False,
    quiet: bool = False,
) -> dict[str, Any]:
    if profile not in PROFILE_PACKAGES:
        raise ValueError(f"Unknown setup profile '{profile}'. Valid: {sorted(PROFILE_PACKAGES)}")

    cfg = get_config(force_reload=True, probe_blender=False)
    default_home = (Path.home() / ".omni3d").resolve()
    env_home = os.environ.get("O3D_HOME", "").strip()
    if home:
        home_dir = Path(home).expanduser().resolve()
    elif env_home:
        home_dir = Path(env_home).expanduser().resolve()
    else:
        home_dir = cfg.home

    venv_dir = home_dir / "venv"
    bin_dir = home_dir / "bin"
    tools_dir = home_dir / "tools"
    subdirs = [
        venv_dir,
        home_dir / "hub-cache",
        home_dir / "hf-cache",
        bin_dir,
        tools_dir,
        home_dir / "run_queue",
        home_dir / "renders",
        home_dir / "memory",
        home_dir / "logs",
    ]
    packages = list(PROFILE_PACKAGES[profile])
    uv_exe = _find_uv_optional()
    venv_python = _venv_python_path(venv_dir)
    installer_backend = "uv" if uv_exe is not None else "pip"

    result: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "profile": profile,
        "home_dir": str(home_dir),
        "venv_dir": str(venv_dir),
        "venv_python": str(venv_python),
        "repo_root": str(cfg.repo_root),
        "uv_exe": str(uv_exe) if uv_exe is not None else None,
        "installer_backend": installer_backend,
        "packages": [] if software_only else packages,
        "config_path": str(default_config_path()),
        "tools": {},
        "software": {},
        "assets": None,
        "path_update": None,
    }

    if software:
        # Validate software tokens eagerly before mutating disk
        expand_software_tokens(software)

    if dry_run:
        if software:
            result["software"] = install_software_items(
                software,
                home_dir=home_dir,
                venv_python=venv_python,
                uv_exe=uv_exe,
                dry_run=True,
                quiet=quiet,
            )
        if assets:
            result["assets"] = bootstrap_asset_packs(assets, res=asset_res, dry_run=True, home_dir=home_dir)
        if add_to_path:
            path_dirs = [venv_dir / ("Scripts" if sys.platform == "win32" else "bin"), bin_dir]
            result["path_update"] = ensure_windows_user_path(path_dirs, dry_run=True)
        return result

    for d in subdirs:
        d.mkdir(parents=True, exist_ok=True)

    # Persist non-default home or explicit --home / --blender without clobbering existing keys
    user_cfg = load_user_config()
    cfg_dirty = False
    if home or (env_home and home_dir != default_home):
        if user_cfg.get("home") != str(home_dir):
            user_cfg["home"] = str(home_dir)
            cfg_dirty = True
    if blender:
        user_cfg["blender_exe"] = str(Path(blender).expanduser().resolve())
        cfg_dirty = True
    if cfg_dirty:
        save_user_config(user_cfg)

    if not software_only or not venv_python.is_file():
        if uv_exe is not None:
            _run_cmd([str(uv_exe), "venv", str(venv_dir), "--python", "3.12", "--seed", "--allow-existing"], quiet=quiet)
        else:
            if not venv_python.is_file():
                _run_cmd([sys.executable, "-m", "venv", str(venv_dir)], quiet=quiet)

        if not software_only:
            _install_python_packages(packages, venv_python=venv_python, uv_exe=uv_exe, quiet=quiet)

        if uv_exe is not None:
            _run_cmd(
                [str(uv_exe), "pip", "install", "--python", str(venv_python), "-e", str(cfg.repo_root)],
                cwd=cfg.repo_root,
                quiet=quiet,
            )
        else:
            _run_cmd(
                [str(venv_python), "-m", "pip", "install", "--no-deps", "-e", str(cfg.repo_root)],
                cwd=cfg.repo_root,
                quiet=quiet,
            )

        if not skip_tools and not software_only:
            result["tools"]["gltfpack"] = _install_gltfpack(bin_dir)
            result["tools"]["rhubarb"] = _install_rhubarb(bin_dir, tools_dir)

    if install_playwright:
        proc = queue_run(
            [str(venv_python), "-m", "playwright", "install", "chromium"],
            lane="browser",
            label="setup:playwright",
            capture=quiet,
        )
        result["playwright_chromium"] = {"ok": proc.returncode == 0, "returncode": proc.returncode}

    if software:
        result["software"] = install_software_items(
            software,
            home_dir=home_dir,
            venv_python=venv_python,
            uv_exe=uv_exe,
            dry_run=False,
            quiet=quiet,
        )

    if assets:
        result["assets"] = bootstrap_asset_packs(assets, res=asset_res, dry_run=False, home_dir=home_dir)

    if add_to_path:
        path_dirs = [venv_dir / ("Scripts" if sys.platform == "win32" else "bin"), bin_dir]
        result["path_update"] = ensure_windows_user_path(path_dirs, dry_run=False)

    return result


def _handle_cli(args: argparse.Namespace) -> int:
    if args.list_software:
        cat = list_software_catalog()
        if args.json:
            print(json.dumps({"ok": True, **cat}, indent=2, ensure_ascii=False))
        else:
            print("On-demand 3D software presets (--software <preset>):")
            for pname, members in cat["presets"].items():
                print(f"  {pname:15s} -> {', '.join(members)}")
            print("\nIndividual software / engine packages (--software <name1,name2>):")
            for item in cat["software"]:
                print(
                    f"  {item['name']:15s} [{item['category']:13s} | {item['install_method']:15s}] "
                    f"{item['display_name']} — {item['description']}"
                )
        return 0

    if args.list_assets:
        packs = list_bootstrap_packs()
        if args.json:
            print(json.dumps({"ok": True, "packs": packs}, indent=2, ensure_ascii=False))
        else:
            print("Curated CC0 starter asset packs (--assets <pack1,pack2> or --assets all):")
            for p in packs:
                print(f"  {p['name']:15s} [{p['license']}] ({p['approx_size_mb']}): {p['description']}")
        return 0

    try:
        res = run_setup(
            profile=args.profile,
            home=args.home,
            blender=args.blender,
            skip_tools=args.skip_tools,
            install_playwright=args.install_playwright,
            software=args.software,
            software_only=args.software_only,
            assets=args.assets,
            asset_res=args.asset_res,
            add_to_path=args.add_to_path,
            dry_run=args.dry_run,
            quiet=bool(args.json),
        )
    except ValueError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        mode = "[DRY-RUN] " if res.get("dry_run") else ""
        print(
            f"{mode}Omni3D Studio setup ({res['profile']}, backend={res['installer_backend']}) -> {res['home_dir']}"
        )
        print(f"  venv:   {res['venv_python']}")
        print(f"  config: {res['config_path']}")
        for tname, tinfo in res.get("tools", {}).items():
            print(f"  tool {tname}: {tinfo.get('status')} ({tinfo.get('path') or tinfo.get('error', '')})")
        for sname, sinfo in res.get("software", {}).items():
            detail = sinfo.get("action") or sinfo.get("note") or sinfo.get("path") or sinfo.get("hint") or sinfo.get("error") or ""
            print(f"  software {sname}: {sinfo.get('status')} {f'({detail})' if detail else ''}")
        if res.get("assets"):
            ares = res["assets"]
            print(f"  assets ({', '.join(ares.get('packs', []))}): cache -> {ares.get('cache_dir')}")
        if res.get("path_update"):
            pu = res["path_update"]
            print(f"  user PATH: {pu.get('status')} {pu.get('added') or pu.get('dirs') or ''}")
    return 0 if res.get("ok") else 1


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "setup",
        help="Provision Omni3D Studio Python venv, portable tools, optional 3D software, and CC0 starter assets",
    )
    parser.add_argument(
        "--profile",
        choices=sorted(PROFILE_PACKAGES),
        default="standard",
        help="Dependency profile to install (default: standard)",
    )
    parser.add_argument("--home", default=None, help="Target O3D_HOME directory (persisted in ~/.omni3d/config.json)")
    parser.add_argument("--blender", default=None, help="Explicit Blender executable path to persist in config.json")
    parser.add_argument("--skip-tools", action="store_true", help="Skip downloading default gltfpack & rhubarb")
    parser.add_argument("--install-playwright", action="store_true", help="Install Playwright Chromium browser")
    parser.add_argument(
        "--software",
        default=None,
        help="Comma-separated optional 3D software or presets to install on demand (e.g. core,cad,py-sim). See --list-software",
    )
    parser.add_argument(
        "--software-only",
        action="store_true",
        help="Only install requested --software / --assets without reinstalling base profile wheels",
    )
    parser.add_argument("--list-software", action="store_true", help="List available on-demand 3D software and domain presets")
    parser.add_argument(
        "--assets",
        default=None,
        help=f"Comma-separated CC0 starter asset packs to download ({', '.join(ASSET_PACKS.keys())}, or all). See --list-assets",
    )
    parser.add_argument("--list-assets", action="store_true", help="List available curated CC0 starter asset packs")
    parser.add_argument("--asset-res", default="1k", help="Starter asset pack resolution (1k or 2k; default: 1k)")
    parser.add_argument(
        "--add-to-path",
        action="store_true",
        help="Windows: safely append <O3D_HOME>/venv/Scripts and <O3D_HOME>/bin to User PATH",
    )
    parser.add_argument("--dry-run", action="store_true", help="Show planned setup actions without mutating disk")
    parser.add_argument("--json", action="store_true", help="Output structured JSON setup report")
    parser.set_defaults(func=_handle_cli)
    return parser
