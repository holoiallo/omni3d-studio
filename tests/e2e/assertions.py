"""External artifact and repository hygiene assertions for Omni3D Studio E2E tests."""

from __future__ import annotations

import ast
import gzip
import http.server
import json
import math
import os
import re
import shutil
import socketserver
import struct
import subprocess
import threading
import time
import zipfile
from functools import partial
from pathlib import Path
from typing import Any, Iterable

_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        "e2e_runs",
        "_sandbox",
    }
)

_BLENDER_MODULES = frozenset({"bpy", "bmesh", "mathutils", "gpu", "aud"})

_PATH_SCAN_EXTS = frozenset(
    {
        ".py",
        ".js",
        ".mjs",
        ".ts",
        ".tsx",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".sh",
        ".ps1",
        ".bat",
        ".cmd",
        ".mdc",
        ".md",
    }
)

# Construct path/workstation regexes dynamically so this file contains zero literal
# local drive letters or machine-specific paths.
_DRIVE_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z])" + chr(58) + r"(?:/|\\(?![nr][\"'\s]))")
_UNIX_HOME_RE = re.compile(
    r"(?<![A-Za-z0-9_])/(?:" + "Users" + "|" + "home" + r")/(?!<)[A-Za-z0-9._-]+/"
)
_WORKSTATION_TOKENS: tuple[str, ...] = (
    "Admin" + "istrator",
    "New " + "Folder",
    "01_Blender_" + "Assets",
    "Chiaki" + "Studio",
    "stars" + "hip",
)


def _iter_files(root: Path, *, skip_dirs: frozenset[str] = _SKIP_DIRS) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        base = Path(dirpath)
        for name in filenames:
            yield base / name


def assert_repo_size_under(repo_root: Path | str, max_mb: float = 50.0) -> float:
    """Assert repository footprint (excluding transient dirs) is strictly under `max_mb`."""
    root = Path(repo_root)
    if not root.is_dir():
        raise AssertionError(f"Repository root does not exist: {root}")

    total_bytes = 0
    sizes: list[tuple[int, str]] = []
    for fpath in _iter_files(root):
        try:
            sz = fpath.stat().st_size
        except OSError:
            continue
        total_bytes += sz
        sizes.append((sz, str(fpath.relative_to(root))))

    size_mb = total_bytes / (1024.0 * 1024.0)
    if total_bytes <= 0:
        raise AssertionError(f"Repository appears empty (0 bytes) at {root}")
    if size_mb >= max_mb:
        top5 = sorted(sizes, reverse=True)[:5]
        top_desc = ", ".join(f"{rel} ({sz / (1024*1024):.2f} MB)" for sz, rel in top5)
        raise AssertionError(
            f"Repo size {size_mb:.2f} MB >= {max_mb:.2f} MB limit. Largest files: {top_desc}"
        )
    return size_mb


def _is_blender_module_name(name: str | None) -> bool:
    if not name:
        return False
    root = name.split(".", 1)[0]
    return root in _BLENDER_MODULES


def assert_no_import_bpy(o3d_dir: Path | str) -> None:
    """AST-scan all Python files under `o3d_dir` for static or dynamic Blender imports."""
    target = Path(o3d_dir)
    if not target.is_dir():
        raise AssertionError(f"Target directory does not exist: {target}")

    violations: list[str] = []
    for py_file in sorted(_iter_files(target)):
        if py_file.suffix != ".py":
            continue
        src = py_file.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(src, filename=str(py_file))
        except SyntaxError as exc:
            raise AssertionError(f"Syntax error while scanning {py_file}: {exc}") from exc

        rel = str(py_file.relative_to(target))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _is_blender_module_name(alias.name):
                        violations.append(f"{rel}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if _is_blender_module_name(node.module):
                    violations.append(f"{rel}:{node.lineno}: from {node.module} import ...")
            elif isinstance(node, ast.Call):
                fn_name = ""
                if isinstance(node.func, ast.Name):
                    fn_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    fn_name = node.func.attr
                if fn_name in ("__import__", "import_module") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        if _is_blender_module_name(arg0.value):
                            violations.append(f"{rel}:{node.lineno}: {fn_name}({arg0.value!r})")
                elif fn_name in ("exec", "eval") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        for mod in _BLENDER_MODULES:
                            if re.search(rf"\b(?:import|from)\s+{mod}\b", arg0.value):
                                violations.append(f"{rel}:{node.lineno}: {fn_name} dynamic {mod} import")

    if violations:
        raise AssertionError("Forbidden Blender module imports detected:\n" + "\n".join(violations))


def assert_no_hardcoded_local_paths(target_path: Path | str) -> None:
    """Scan code/config files under `target_path` for hardcoded local drives or workstation paths."""
    root = Path(target_path)
    if not root.is_dir():
        raise AssertionError(f"Target directory does not exist: {root}")

    is_full_repo = (root / "o3d").is_dir() or (root / "pyproject.toml").is_file()
    allowed_top_dirs = frozenset(
        {"o3d", "bridges", "hooks", "tests", "commands", "agents", "rules", "assets"}
    )
    allowed_root_files = frozenset({"install.py", "SKILL.md", "plugin.json", "hooks.json", "pyproject.toml"})

    violations: list[str] = []
    for fpath in sorted(_iter_files(root)):
        if fpath.suffix.lower() not in _PATH_SCAN_EXTS:
            continue
        rel_parts = fpath.relative_to(root).parts
        if is_full_repo:
            if len(rel_parts) == 1:
                if rel_parts[0] not in allowed_root_files:
                    continue
            else:
                top = rel_parts[0]
                if top not in allowed_top_dirs:
                    continue
                if top == "assets" and (len(rel_parts) < 2 or rel_parts[1] != "webgpu_viewer"):
                    continue

        text = fpath.read_text(encoding="utf-8", errors="replace")
        rel = "/".join(rel_parts)
        for lineno, line in enumerate(text.splitlines(), start=1):
            if _DRIVE_PATH_RE.search(line):
                violations.append(f"{rel}:{lineno}: hardcoded Windows drive path -> {line.strip()[:120]}")
            if _UNIX_HOME_RE.search(line):
                violations.append(f"{rel}:{lineno}: hardcoded Unix home path -> {line.strip()[:120]}")
            for tok in _WORKSTATION_TOKENS:
                if tok in line:
                    violations.append(f"{rel}:{lineno}: workstation token {tok!r} -> {line.strip()[:120]}")

    if violations:
        raise AssertionError(
            "Hardcoded local paths or workstation tokens detected:\n" + "\n".join(violations[:25])
        )


def assert_valid_json_schema(path: Path | str, required_keys: Iterable[str]) -> dict[str, Any]:
    """Validate UTF-8 JSON file is a dict containing every key or dotted path in `required_keys`."""
    fpath = Path(path)
    if not fpath.is_file():
        raise AssertionError(f"JSON file does not exist: {fpath}")
    try:
        data = json.loads(fpath.read_text(encoding="utf-8"))
    except Exception as exc:
        raise AssertionError(f"Invalid JSON in {fpath}: {exc}") from exc
    if not isinstance(data, dict):
        raise AssertionError(f"Expected JSON object in {fpath}, got {type(data).__name__}")

    missing: list[str] = []
    for key_path in required_keys:
        cur: Any = data
        ok = True
        for part in str(key_path).split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False
                break
        if not ok:
            missing.append(str(key_path))

    if missing:
        raise AssertionError(f"Missing required JSON keys in {fpath}: {missing}")
    return data


def assert_valid_png(path: Path | str, min_width: int = 64, min_height: int = 64) -> tuple[int, int]:
    """Verify PNG signature, decode integrity, and minimum pixel dimensions."""
    fpath = Path(path)
    if not fpath.is_file():
        raise AssertionError(f"PNG file does not exist: {fpath}")
    raw = fpath.read_bytes()
    if len(raw) < 24 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError(f"Invalid PNG signature in {fpath}")

    try:
        from PIL import Image

        with Image.open(fpath) as im:
            im.verify()
        with Image.open(fpath) as im:
            im.load()
            w, h = im.size
    except ImportError:
        if raw[12:16] != b"IHDR" or b"IEND" not in raw[-16:]:
            raise AssertionError(f"Malformed PNG chunk structure in {fpath}")
        w, h = struct.unpack(">II", raw[16:24])
    except Exception as exc:
        raise AssertionError(f"Corrupted PNG {fpath}: {exc}") from exc

    if w < min_width or h < min_height:
        raise AssertionError(f"PNG {fpath} too small: {w}x{h} < {min_width}x{min_height}")
    return int(w), int(h)


def assert_no_ff00ff_blocks(png_path: Path | str, max_ratio: float = 0.001) -> float:
    """Check rendered PNG does not contain missing-texture magenta (#FF00FF) blocks."""
    fpath = Path(png_path)
    assert_valid_png(fpath, min_width=1, min_height=1)

    try:
        from PIL import Image
    except ImportError as exc:
        raise AssertionError("PIL (Pillow) is required for #FF00FF pixel inspection") from exc

    with Image.open(fpath) as im:
        rgba = im.convert("RGBA")
        w, h = rgba.size
        total = w * h
        try:
            import numpy as np

            arr = np.asarray(rgba)
            opaque = arr[:, :, 3] > 0
            magenta = opaque & (arr[:, :, 0] >= 250) & (arr[:, :, 1] <= 10) & (arr[:, :, 2] >= 250)
            bad = int(magenta.sum())
        except ImportError:
            bad = sum(
                1
                for r, g, b, a in rgba.getdata()
                if a > 0 and r >= 250 and g <= 10 and b >= 250
            )

    ratio = bad / max(1, total)
    if ratio > max_ratio:
        raise AssertionError(
            f"Detected #FF00FF missing-texture pixels in {fpath}: {bad}/{total} ({ratio:.4%} > {max_ratio:.4%})"
        )
    return float(ratio)


def assert_valid_video(mp4_path: Path | str, min_duration_s: float = 0.2) -> dict[str, Any]:
    """Verify MP4/video stream integrity and duration using `ffprobe`."""
    fpath = Path(mp4_path)
    if not fpath.is_file() or fpath.stat().st_size <= 0:
        raise AssertionError(f"Video file missing or empty: {fpath}")

    ffprobe = os.environ.get("O3D_FFPROBE") or shutil.which("ffprobe")
    if not ffprobe:
        raise AssertionError("ffprobe executable not found on PATH or O3D_FFPROBE")

    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(fpath)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if proc.returncode != 0:
        raise AssertionError(f"ffprobe failed on {fpath} (rc={proc.returncode}): {proc.stderr.strip()}")

    try:
        probe = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"Invalid ffprobe JSON output for {fpath}: {exc}") from exc

    v_streams = [s for s in probe.get("streams", []) if s.get("codec_type") == "video"]
    if not v_streams:
        raise AssertionError(f"No video stream found in {fpath}")

    v0 = v_streams[0]
    width = int(v0.get("width") or 0)
    height = int(v0.get("height") or 0)
    if width <= 0 or height <= 0:
        raise AssertionError(f"Invalid video dimensions {width}x{height} in {fpath}")

    dur_raw = probe.get("format", {}).get("duration") or v0.get("duration") or "0"
    try:
        duration = float(dur_raw)
    except (TypeError, ValueError) as exc:
        raise AssertionError(f"Unparseable duration {dur_raw!r} in {fpath}") from exc

    if duration < min_duration_s:
        raise AssertionError(f"Video duration {duration:.3f}s < {min_duration_s:.3f}s in {fpath}")
    return probe


def assert_audio_lufs(media_path: Path | str, target_lufs: float = -14.0, tol: float = 1.5) -> float:
    """Verify integrated loudness of audio/video stream is within `tol` LU of `target_lufs`."""
    fpath = Path(media_path)
    if not fpath.is_file() or fpath.stat().st_size <= 0:
        raise AssertionError(f"Media file missing or empty: {fpath}")

    measured: float | None = None
    ffmpeg = os.environ.get("O3D_FFMPEG") or shutil.which("ffmpeg")
    if ffmpeg:
        proc = subprocess.run(
            [
                ffmpeg,
                "-nostats",
                "-i",
                str(fpath),
                "-filter_complex",
                "ebur128=framelog=verbose",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if proc.returncode == 0:
            summary_idx = proc.stderr.rfind("Summary:")
            tail = proc.stderr[summary_idx:] if summary_idx != -1 else proc.stderr
            matches = re.findall(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS\b", tail)
            if matches:
                val = float(matches[-1])
                if math.isfinite(val):
                    measured = val

    if measured is None:
        try:
            import pyloudnorm as pyln
            import soundfile as sf

            data, rate = sf.read(str(fpath))
            meter = pyln.Meter(rate)
            val = float(meter.integrated_loudness(data))
            if math.isfinite(val):
                measured = val
        except ImportError:
            pass

    if measured is None or not math.isfinite(measured):
        raise AssertionError(f"Unable to measure integrated LUFS for {fpath}")

    if abs(measured - target_lufs) > tol:
        raise AssertionError(
            f"Audio LUFS {measured:.2f} outside target {target_lufs:.2f} +/- {tol:.2f} LU in {fpath}"
        )
    return float(measured)


def _quantize_v(v: tuple[float, float, float]) -> tuple[int, int, int]:
    return (int(round(v[0] * 1_000_000)), int(round(v[1] * 1_000_000)), int(round(v[2] * 1_000_000)))


def _parse_stl_triangles(raw: bytes) -> list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]:
    if len(raw) >= 84:
        tri_count = struct.unpack_from("<I", raw, 80)[0]
        if 84 + 50 * tri_count == len(raw):
            prefix = raw[: min(512, len(raw))].lstrip().lower()
            if not (prefix.startswith(b"solid") and b"facet" in prefix and b"vertex" in prefix):
                tris = []
                offset = 84
                for _ in range(tri_count):
                    vals = struct.unpack_from("<12fH", raw, offset)
                    offset += 50
                    tris.append(((vals[3], vals[4], vals[5]), (vals[6], vals[7], vals[8]), (vals[9], vals[10], vals[11])))
                return tris

    text = raw.decode("utf-8", errors="replace")
    verts: list[tuple[float, float, float]] = []
    for m in re.finditer(
        r"vertex\s+([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s+([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s+([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)",
        text,
    ):
        verts.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
    if len(verts) < 12 or len(verts) % 3 != 0:
        raise AssertionError(f"Malformed STL file: found {len(verts)} vertices")
    return [(verts[i], verts[i + 1], verts[i + 2]) for i in range(0, len(verts), 3)]


def assert_watertight_stl(stl_path: Path | str) -> dict[str, Any]:
    """Verify STL is a closed, outward-oriented manifold with zero boundary or non-manifold edges."""
    fpath = Path(stl_path)
    if not fpath.is_file() or fpath.stat().st_size < 84:
        raise AssertionError(f"STL file missing or too small: {fpath}")

    tris = _parse_stl_triangles(fpath.read_bytes())
    if len(tris) < 4:
        raise AssertionError(f"STL has fewer than 4 triangles ({len(tris)}): {fpath}")

    undirected: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}
    directed: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = {}
    signed_vol6 = 0.0

    for v0, v1, v2 in tris:
        q0, q1, q2 = _quantize_v(v0), _quantize_v(v1), _quantize_v(v2)
        if len({q0, q1, q2}) < 3:
            raise AssertionError(f"Degenerate triangle detected in STL {fpath}")
        for a, b in ((q0, q1), (q1, q2), (q2, q0)):
            u_edge = (a, b) if a < b else (b, a)
            undirected[u_edge] = undirected.get(u_edge, 0) + 1
            directed[(a, b)] = directed.get((a, b), 0) + 1
        cross_x = v1[1] * v2[2] - v1[2] * v2[1]
        cross_y = v1[2] * v2[0] - v1[0] * v2[2]
        cross_z = v1[0] * v2[1] - v1[1] * v2[0]
        signed_vol6 += v0[0] * cross_x + v0[1] * cross_y + v0[2] * cross_z

    boundary_edges = sum(1 for c in undirected.values() if c == 1)
    non_manifold_edges = sum(1 for c in undirected.values() if c > 2)
    if boundary_edges > 0 or non_manifold_edges > 0:
        raise AssertionError(
            f"STL {fpath} is not watertight manifold: boundary_edges={boundary_edges}, non_manifold_edges={non_manifold_edges}"
        )

    for (a, b), cnt in directed.items():
        if directed.get((b, a), 0) != cnt:
            raise AssertionError(f"Inconsistent triangle winding along edge in STL {fpath}")

    if signed_vol6 <= 0.0:
        raise AssertionError(f"STL {fpath} has non-positive signed volume ({signed_vol6 / 6.0:.6f})")

    try:
        import trimesh

        mesh = trimesh.load(str(fpath), force="mesh")
        if not mesh.is_watertight or not mesh.is_winding_consistent:
            raise AssertionError(
                f"trimesh check failed on {fpath}: watertight={mesh.is_watertight}, winding={mesh.is_winding_consistent}"
            )
    except ImportError:
        pass

    try:
        import manifold3d
        import numpy as np

        v_map: dict[tuple[int, int, int], int] = {}
        v_list: list[tuple[float, float, float]] = []
        f_list: list[tuple[int, int, int]] = []
        for v0, v1, v2 in tris:
            idxs = []
            for v in (v0, v1, v2):
                qv = _quantize_v(v)
                if qv not in v_map:
                    v_map[qv] = len(v_list)
                    v_list.append(v)
                idxs.append(v_map[qv])
            f_list.append((idxs[0], idxs[1], idxs[2]))
        m = manifold3d.Manifold(
            manifold3d.Mesh(
                vert_properties=np.asarray(v_list, dtype=np.float32),
                tri_verts=np.asarray(f_list, dtype=np.uint32),
            )
        )
        if m.status() != manifold3d.Error.NoError:
            raise AssertionError(f"manifold3d rejected STL {fpath}: {m.status()}")
    except ImportError:
        pass

    return {
        "triangles": len(tris),
        "non_manifold_edges": 0,
        "boundary_edges": 0,
        "watertight": True,
        "volume": signed_vol6 / 6.0,
    }


def assert_usd_valid(usd_path: Path | str) -> dict[str, Any]:
    """Validate `.usd`, `.usda`, `.usdc`, or `.usdz` header/container and optional `pxr` Stage."""
    fpath = Path(usd_path)
    if not fpath.is_file() or fpath.stat().st_size <= 0:
        raise AssertionError(f"USD file missing or empty: {fpath}")

    ext = fpath.suffix.lower()
    raw = fpath.read_bytes()
    fmt = "unknown"
    if ext == ".usda":
        if not raw.lstrip().startswith(b"#usda "):
            raise AssertionError(f"Invalid .usda header in {fpath}")
        fmt = "usda"
    elif ext == ".usdc":
        if not raw.startswith(b"PXR-USDC"):
            raise AssertionError(f"Invalid .usdc binary header in {fpath}")
        fmt = "usdc"
    elif ext == ".usd":
        if raw.startswith(b"PXR-USDC"):
            fmt = "usdc"
        elif raw.lstrip().startswith(b"#usda "):
            fmt = "usda"
        else:
            raise AssertionError(f"Invalid .usd header (neither #usda nor PXR-USDC) in {fpath}")
    elif ext == ".usdz":
        if not zipfile.is_zipfile(fpath):
            raise AssertionError(f"Invalid .usdz zip container: {fpath}")
        with zipfile.ZipFile(fpath, "r") as zf:
            members = [m for m in zf.namelist() if m.lower().endswith((".usd", ".usda", ".usdc"))]
            if not members:
                raise AssertionError(f"No USD layer inside .usdz archive: {fpath}")
        fmt = "usdz"
    else:
        raise AssertionError(f"Unsupported USD extension {ext!r} for {fpath}")

    try:
        from pxr import Usd

        stage = Usd.Stage.Open(str(fpath))
        if stage is None or stage.GetRootLayer() is None:
            raise AssertionError(f"pxr.Usd.Stage.Open returned empty stage for {fpath}")
    except ImportError:
        pass

    return {"path": str(fpath), "format": fmt, "bytes": len(raw)}


def assert_glb_valid(glb_path: Path | str) -> dict[str, Any]:
    """Validate binary glTF 2.0 (.glb) header, chunk boundaries, and JSON asset version."""
    fpath = Path(glb_path)
    if not fpath.is_file() or fpath.stat().st_size < 20:
        raise AssertionError(f"GLB file missing or too small: {fpath}")

    raw = fpath.read_bytes()
    magic, version, total_length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise AssertionError(f"Invalid GLB magic 0x{magic:08X} in {fpath}")
    if version != 2:
        raise AssertionError(f"Unsupported GLB version {version} in {fpath}")
    if total_length != len(raw):
        raise AssertionError(f"GLB length mismatch ({total_length} != {len(raw)}) in {fpath}")

    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A:
        raise AssertionError(f"GLB first chunk is not JSON (0x{chunk_type:08X}) in {fpath}")
    json_end = 20 + chunk_len
    if json_end > total_length:
        raise AssertionError(f"GLB JSON chunk overflows file length in {fpath}")

    try:
        gltf = json.loads(raw[20:json_end].decode("utf-8"))
    except Exception as exc:
        raise AssertionError(f"Invalid JSON chunk in GLB {fpath}: {exc}") from exc
    if not isinstance(gltf, dict):
        raise AssertionError(f"GLB JSON root is not an object in {fpath}")

    asset_ver = str(gltf.get("asset", {}).get("version", ""))
    if not asset_ver.startswith("2."):
        raise AssertionError(f"Unexpected glTF asset version {asset_ver!r} in {fpath}")

    if json_end < total_length:
        if json_end + 8 > total_length:
            raise AssertionError(f"Truncated GLB trailing BIN chunk header in {fpath}")
        bin_len, bin_type = struct.unpack_from("<II", raw, json_end)
        if bin_type != 0x004E4942:
            raise AssertionError(f"Expected BIN chunk (0x004E4942), got 0x{bin_type:08X} in {fpath}")
        if json_end + 8 + bin_len != total_length:
            raise AssertionError(f"GLB BIN chunk size mismatch in {fpath}")

    return gltf


def assert_step_valid(step_path: Path | str) -> None:
    """Validate ISO-10303-21 STEP file structure."""
    fpath = Path(step_path)
    if not fpath.is_file() or fpath.stat().st_size <= 0:
        raise AssertionError(f"STEP file missing or empty: {fpath}")

    text = fpath.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff \t\r\n")
    if not text.startswith("ISO-10303-21;"):
        raise AssertionError(f"STEP file missing 'ISO-10303-21;' header: {fpath}")

    idx_hdr = text.find("HEADER;")
    idx_data = text.find("DATA;")
    idx_end = text.find("END-ISO-10303-21;")
    if not (0 <= idx_hdr < idx_data < idx_end):
        raise AssertionError(f"STEP file missing ordered HEADER;/DATA;/END-ISO-10303-21; sections: {fpath}")


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


def _find_playwright_chromium_fallback() -> Path | None:
    roots: list[Path] = []
    pb_env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if pb_env and pb_env != "0":
        roots.append(Path(pb_env))
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        roots.append(Path(local_app) / "ms-playwright")
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg_cache:
        roots.append(Path(xdg_cache) / "ms-playwright")
    roots.append(Path.home() / ".cache" / "ms-playwright")
    roots.append(Path.home() / "AppData" / "Local" / "ms-playwright")

    exe_names = (
        "chrome-headless-shell.exe",
        "chrome.exe",
        "headless_shell",
        "chrome",
    )
    for root in roots:
        if not root.is_dir():
            continue
        candidates = sorted(
            [p for p in root.iterdir() if p.is_dir() and p.name.startswith(("chromium_headless_shell-", "chromium-"))],
            reverse=True,
        )
        for cand in candidates:
            for name in exe_names:
                hits = list(cand.rglob(name))
                if hits:
                    return hits[0]
    return None


def assert_webgpu_first_paint_under(
    url_or_html: Path | str,
    max_seconds: float = 3.0,
) -> dict[str, Any]:
    """Measure headless Chromium load/first-paint time and verify zero console/page errors."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise AssertionError("playwright is required for WebGPU headless verification") from exc

    server: socketserver.TCPServer | None = None
    thread: threading.Thread | None = None
    target_str = str(url_or_html)

    if target_str.startswith(("http://", "https://")):
        target_url = target_str
    else:
        local_path = Path(url_or_html)
        if local_path.is_dir():
            local_path = local_path / "index.html"
        if not local_path.is_file():
            raise AssertionError(f"WebGPU HTML file does not exist: {local_path}")
        handler = partial(_QuietHandler, directory=str(local_path.parent))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        target_url = f"http://127.0.0.1:{port}/{local_path.name}"

    console_errors: list[str] = []
    page_errors: list[str] = []
    elapsed = 0.0
    launch_args = [
        "--enable-unsafe-webgpu",
        "--use-gl=angle",
        "--use-angle=swiftshader-webgl",
        "--ignore-gpu-blocklist",
    ]

    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True, args=launch_args)
            except Exception as launch_exc:
                if "Executable doesn't exist" not in str(launch_exc):
                    raise
                fallback_exe = _find_playwright_chromium_fallback()
                if fallback_exe is not None:
                    browser = p.chromium.launch(
                        headless=True,
                        executable_path=str(fallback_exe),
                        args=launch_args,
                    )
                else:
                    browser = p.chromium.launch(headless=True, channel="msedge", args=launch_args)
            try:
                page = browser.new_page()
                page.on(
                    "console",
                    lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
                )
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                t0 = time.perf_counter()
                resp = page.goto(target_url, wait_until="load", timeout=int(max(10.0, max_seconds * 4) * 1000))
                page.wait_for_function(
                    "() => document.readyState === 'complete' && "
                    "(!!document.querySelector('canvas') || (document.body && document.body.innerText.trim().length > 0))",
                    timeout=int(max(10.0, max_seconds * 4) * 1000),
                )
                elapsed = time.perf_counter() - t0
                if resp is not None and resp.status >= 400:
                    raise AssertionError(f"HTTP {resp.status} loading {target_url}")
            finally:
                browser.close()
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()

    if console_errors or page_errors:
        raise AssertionError(
            f"Browser errors on {target_url}: console_errors={console_errors}, page_errors={page_errors}"
        )
    if elapsed >= max_seconds:
        raise AssertionError(f"WebGPU first paint {elapsed:.3f}s >= {max_seconds:.3f}s for {target_url}")

    return {"elapsed_s": elapsed, "console_errors": [], "page_errors": []}


def assert_valid_blend_header(path: Path | str) -> str:
    """Validate `.blend` file magic supporting uncompressed, gzip, and zstd compression."""
    fpath = Path(path)
    if not fpath.is_file() or fpath.stat().st_size < 12:
        raise AssertionError(f"Blend file missing or too small: {fpath}")

    raw = fpath.read_bytes()
    if raw.startswith(b"BLENDER"):
        return "raw"
    if raw.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=__import__("io").BytesIO(raw)) as gz:
                head = gz.read(12)
        except Exception as exc:
            raise AssertionError(f"Corrupted gzip .blend {fpath}: {exc}") from exc
        if not head.startswith(b"BLENDER"):
            raise AssertionError(f"Gzip file does not contain BLENDER header: {fpath}")
        return "gzip"
    if raw.startswith(b"\x28\xb5\x2f\xfd"):
        try:
            import zstandard as zstd

            dctx = zstd.ZstdDecompressor()
            with dctx.stream_reader(__import__("io").BytesIO(raw)) as reader:
                head = reader.read(12)
            if not head.startswith(b"BLENDER"):
                raise AssertionError(f"Zstd file does not contain BLENDER header: {fpath}")
        except ImportError:
            pass
        return "zstd"

    raise AssertionError(f"Unrecognized .blend magic {raw[:12]!r} in {fpath}")


def assert_valid_ies_file(path: Path | str) -> dict[str, Any]:
    """Validate IESNA photometric file header, TILT directive, angles, and candela values."""
    fpath = Path(path)
    if not fpath.is_file() or fpath.stat().st_size <= 0:
        raise AssertionError(f"IES file missing or empty: {fpath}")

    raw = fpath.read_bytes()
    if b"\x00" in raw:
        raise AssertionError(f"IES file contains null bytes: {fpath}")

    text = raw.decode("utf-8", errors="strict")
    lines = text.splitlines()
    if not lines or not lines[0].strip().upper().startswith("IESNA"):
        raise AssertionError(f"IES file missing IESNA header on line 1: {fpath}")

    tilt_idx = None
    for idx, line in enumerate(lines):
        if line.strip().upper().startswith("TILT="):
            tilt_idx = idx
            break
    if tilt_idx is None:
        raise AssertionError(f"IES file missing TILT= directive: {fpath}")

    tilt_val = lines[tilt_idx].strip().upper().split("=", 1)[1].strip()
    start_data_idx = tilt_idx + 1
    if tilt_val == "INCLUDE":
        if start_data_idx + 3 >= len(lines):
            raise AssertionError(f"Incomplete TILT=INCLUDE block in {fpath}")
        n_pairs = int(float(lines[start_data_idx + 1].split()[0]))
        tokens_seen = 0
        idx = start_data_idx + 2
        while idx < len(lines) and tokens_seen < n_pairs * 2:
            tokens_seen += len(lines[idx].split())
            idx += 1
        start_data_idx = idx

    nums: list[float] = []
    for line in lines[start_data_idx:]:
        for tok in line.split():
            try:
                val = float(tok)
            except ValueError as exc:
                raise AssertionError(f"Non-numeric IES photometric token {tok!r} in {fpath}") from exc
            if not math.isfinite(val):
                raise AssertionError(f"Non-finite IES value {tok!r} in {fpath}")
            nums.append(val)

    if len(nums) < 13:
        raise AssertionError(f"IES photometric header truncated ({len(nums)} values < 13) in {fpath}")

    n_lamps = int(round(nums[0]))
    lumens = nums[1]
    multiplier = nums[2]
    n_vert = int(round(nums[3]))
    n_horiz = int(round(nums[4]))

    if n_lamps < 1 or n_vert < 1 or n_horiz < 1 or multiplier <= 0.0:
        raise AssertionError(
            f"Invalid IES photometric counts in {fpath}: lamps={n_lamps}, mult={multiplier}, nv={n_vert}, nh={n_horiz}"
        )

    expected_total = 13 + n_vert + n_horiz + (n_vert * n_horiz)
    if len(nums) < expected_total:
        raise AssertionError(
            f"Truncated IES data in {fpath}: got {len(nums)} values, expected {expected_total}"
        )

    candela_start = 13 + n_vert + n_horiz
    candelas = nums[candela_start : candela_start + (n_vert * n_horiz)]
    if any(c < 0.0 for c in candelas):
        raise AssertionError(f"Negative candela value in IES file {fpath}")

    return {
        "n_lamps": n_lamps,
        "lumens": lumens,
        "multiplier": multiplier,
        "n_vert": n_vert,
        "n_horiz": n_horiz,
        "candela_count": len(candelas),
    }
