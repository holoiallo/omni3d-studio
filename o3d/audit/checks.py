"""Pure-Python optical and geometric hard-gate checks for Omni3D Studio (`o3d audit`)."""

from __future__ import annotations

from pathlib import Path
import hashlib
import json
import re
from typing import Any

import numpy as np
from PIL import Image

DEFAULT_AUDIT_THRESHOLDS: dict[str, Any] = {
    "max_floating_objects": 0,
    "max_interpenetrations": 0,
    "max_missing_textures_ff00ff": 0,
    "max_subject_occlusion_ratio": 0.25,
    "max_agx_highlight_clipping_pct": 1.5,
    "max_non_manifold_fatal": 0,
}


def load_image_rgb(source: str | Path | Image.Image | np.ndarray) -> np.ndarray:
    """Load an image (PNG/JPG/TIFF/EXR path, PIL Image, or ndarray) into float32 RGB in `[0.0, 1.0+]`."""
    if isinstance(source, np.ndarray):
        arr = source
        if arr.ndim == 2:
            arr = np.stack([arr, arr, arr], axis=-1)
        elif arr.ndim == 3 and arr.shape[2] >= 3:
            arr = arr[:, :, :3]
        else:
            raise ValueError(f"Unsupported ndarray shape for RGB image: {arr.shape}")
        if np.issubdtype(arr.dtype, np.integer):
            max_v = float(np.iinfo(arr.dtype).max)
            return (arr.astype(np.float32) / max_v).astype(np.float32)
        return arr.astype(np.float32)

    if isinstance(source, Image.Image):
        rgb = source.convert("RGB")
        return np.asarray(rgb, dtype=np.float32) / 255.0

    path = Path(source).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {path}")

    if path.suffix.lower() == ".exr":
        try:
            import OpenImageIO as oiio  # type: ignore[import-not-found]

            inp = oiio.ImageInput.open(str(path))
            if inp is not None:
                try:
                    spec = inp.spec()
                    pixels = inp.read_image("float")
                finally:
                    inp.close()
                if pixels is not None:
                    arr = np.asarray(pixels, dtype=np.float32)
                    if arr.ndim == 2:
                        arr = np.stack([arr, arr, arr], axis=-1)
                    elif arr.ndim == 3 and arr.shape[2] >= 3:
                        arr = arr[:, :, :3]
                    # Apply a lightweight AgX-like shoulder display transform for linear HDR EXR values.
                    arr = np.maximum(arr, 0.0)
                    mapped = arr / (1.0 + arr)
                    return np.clip(mapped ** (1.0 / 2.2), 0.0, 1.0).astype(np.float32)
        except ImportError:
            pass
        raise RuntimeError(f"Cannot decode OpenEXR without OpenImageIO installed: {path}")

    with Image.open(path) as img:
        rgb = img.convert("RGB")
        return np.asarray(rgb, dtype=np.float32) / 255.0


def detect_magenta_ff00ff(
    image: str | Path | Image.Image | np.ndarray,
    *,
    tolerance: int = 12,
    include_tonemapped: bool = True,
) -> dict[str, Any]:
    """Detect Blender missing-texture `#FF00FF` magenta pixels in an image.

    Matches both exact/near-exact `#FF00FF` (within `tolerance` in 0-255 sRGB)
    and optionally AgX-tonemapped hot magenta (high R & B, near-zero G, strong R-G & B-G margin)
    while avoiding false positives on red ruby/crimson surfaces (where B is low).
    """
    rgb = load_image_rgb(image)
    rgb_u8 = np.clip(np.rint(rgb * 255.0), 0, 255).astype(np.int16)
    r = rgb_u8[:, :, 0]
    g = rgb_u8[:, :, 1]
    b = rgb_u8[:, :, 2]

    tol = max(0, int(tolerance))
    exact_mask = (r >= (255 - tol)) & (g <= tol) & (b >= (255 - tol))
    exact_count = int(np.count_nonzero(exact_mask))

    if include_tonemapped:
        # Blender missing texture under AgX / sRGB compresses to strong magenta with high R, high B, low G.
        tm_mask = (
            (r >= 210)
            & (b >= 195)
            & (g <= 42)
            & ((r - g) >= 175)
            & ((b - g) >= 160)
            & (np.abs(r - b) <= 45)
        )
        combined_mask = exact_mask | tm_mask
    else:
        combined_mask = exact_mask

    magenta_pixels = int(np.count_nonzero(combined_mask))
    total_pixels = int(rgb.shape[0] * rgb.shape[1])
    magenta_pct = round((magenta_pixels / total_pixels) * 100.0, 6) if total_pixels > 0 else 0.0

    return {
        "magenta_pixels": magenta_pixels,
        "exact_ff00ff_pixels": exact_count,
        "total_pixels": total_pixels,
        "magenta_pct": magenta_pct,
        "detected": magenta_pixels > 0,
    }


def analyze_agx_highlight_clipping(
    image: str | Path | Image.Image | np.ndarray,
    *,
    clip_threshold: float = 0.992,
) -> dict[str, Any]:
    """Compute blown-white AgX highlight clipping percentage on an image.

    A pixel counts as AgX-clipped when all three RGB channels exceed `clip_threshold`
    (default `0.992`, equivalent to `>= 253/255` in 8-bit sRGB).
    """
    rgb = load_image_rgb(image)
    total_pixels = int(rgb.shape[0] * rgb.shape[1])
    if total_pixels <= 0:
        return {
            "clipped_pixels": 0,
            "any_channel_clipped_pixels": 0,
            "total_pixels": 0,
            "agx_highlight_clipping_pct": 0.0,
            "any_channel_clipping_pct": 0.0,
        }

    thr = float(clip_threshold)
    all_clipped = (rgb[:, :, 0] >= thr) & (rgb[:, :, 1] >= thr) & (rgb[:, :, 2] >= thr)
    any_clipped = (rgb[:, :, 0] >= thr) | (rgb[:, :, 1] >= thr) | (rgb[:, :, 2] >= thr)

    clipped_pixels = int(np.count_nonzero(all_clipped))
    any_pixels = int(np.count_nonzero(any_clipped))

    return {
        "clipped_pixels": clipped_pixels,
        "any_channel_clipped_pixels": any_pixels,
        "total_pixels": total_pixels,
        "agx_highlight_clipping_pct": round((clipped_pixels / total_pixels) * 100.0, 4),
        "any_channel_clipping_pct": round((any_pixels / total_pixels) * 100.0, 4),
    }


def compute_image_metrics(
    image: str | Path | Image.Image | np.ndarray,
    *,
    include_histogram: bool = False,
) -> dict[str, Any]:
    """Compute Rec.709 luminance, contrast, true-black coverage, and HSV saturation metrics."""
    rgb = np.clip(load_image_rgb(image), 0.0, 1.0)
    luma = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
    cmax = np.max(rgb, axis=2)
    cmin = np.min(rgb, axis=2)
    sat = np.where(cmax > 1e-6, (cmax - cmin) / np.maximum(cmax, 1e-6), 0.0)

    p05, p50, p95 = np.percentile(luma, [5.0, 50.0, 95.0])
    true_black_pct = float(np.mean(luma < 0.04) * 100.0)

    out: dict[str, Any] = {
        "width": int(rgb.shape[1]),
        "height": int(rgb.shape[0]),
        "luma_mean": round(float(np.mean(luma)), 4),
        "luma_std": round(float(np.std(luma)), 4),
        "luma_p05": round(float(p05), 4),
        "luma_p50": round(float(p50), 4),
        "luma_p95": round(float(p95), 4),
        "contrast_p95_p05": round(float(p95 - p05), 4),
        "true_black_pct": round(true_black_pct, 3),
        "sat_mean": round(float(np.mean(sat)), 4),
        "sat_p95": round(float(np.percentile(sat, 95.0)), 4),
    }

    if include_histogram:
        hist, _ = np.histogram(np.clip(luma * 255.0, 0.0, 255.0), bins=64, range=(0.0, 256.0))
        out["luma_histogram_64"] = [int(v) for v in hist.tolist()]

    return out


def analyze_optical_passes(
    pass_paths: dict[str, str | Path | None],
    *,
    magenta_tolerance: int = 12,
    clip_threshold: float = 0.992,
) -> dict[str, Any]:
    """Run optical verification across rendered audit passes (beauty, clay, lighting, ortho views)."""
    per_pass_magenta: dict[str, dict[str, Any]] = {}
    total_magenta_pixels = 0
    passes_with_magenta: list[str] = []

    # Check beauty + shading passes where missing textures manifest as #FF00FF.
    magenta_check_keys = ("beauty", "lighting", "top_ortho", "front_ortho", "right_ortho")
    for key in magenta_check_keys:
        raw_p = pass_paths.get(key)
        if not raw_p:
            continue
        p = Path(raw_p)
        if not p.is_file():
            continue
        res = detect_magenta_ff00ff(p, tolerance=magenta_tolerance)
        per_pass_magenta[key] = res
        if res["magenta_pixels"] > 0:
            total_magenta_pixels += int(res["magenta_pixels"])
            passes_with_magenta.append(key)

    beauty_raw = pass_paths.get("beauty") or pass_paths.get("lighting")
    clip_res: dict[str, Any] = {
        "clipped_pixels": 0,
        "any_channel_clipped_pixels": 0,
        "total_pixels": 0,
        "agx_highlight_clipping_pct": 0.0,
        "any_channel_clipping_pct": 0.0,
    }
    img_metrics: dict[str, Any] = {}

    if beauty_raw and Path(beauty_raw).is_file():
        beauty_rgb = load_image_rgb(beauty_raw)
        clip_res = analyze_agx_highlight_clipping(beauty_rgb, clip_threshold=clip_threshold)
        img_metrics = compute_image_metrics(beauty_rgb, include_histogram=False)

    return {
        "beauty_analyzed": bool(beauty_raw and Path(beauty_raw).is_file()),
        "optical_magenta_pixels": total_magenta_pixels,
        "passes_with_magenta": passes_with_magenta,
        "per_pass_magenta": per_pass_magenta,
        "agx_highlight_clipping_pct": clip_res["agx_highlight_clipping_pct"],
        "highlight_clipping": clip_res,
        "image_metrics": img_metrics,
    }


def evaluate_audit_report(
    geometry_metrics: dict[str, Any] | None,
    optical_metrics: dict[str, Any] | None,
    *,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate all hard geometric, spatial, and optical gates and produce a pass/fail audit report.

    Hard-fail gates:
      1. `floating_objects` non-empty
      2. unintended `interpenetrations` non-empty
      3. `missing_textures_ff00ff > 0` (from Blender scan OR optical `#FF00FF` pixel detector)
      4. `subject_occlusion_ratio > 0.25`
      5. `agx_highlight_clipping_pct >= 1.5`
      6. `non_manifold_fatal > 0`
    """
    geo = dict(geometry_metrics or {})
    opt = dict(optical_metrics or {})
    limits = {**DEFAULT_AUDIT_THRESHOLDS, **(thresholds or {})}

    floating_items = list(geo.get("floating_objects") or [])
    raw_inter = list(geo.get("interpenetrations") or [])
    # Allow explicit `intended: True` entries to be filtered while flagging all unintended pairs.
    interpenetration_items = [
        item for item in raw_inter
        if not (isinstance(item, dict) and item.get("intended") is True)
    ]

    reported_missing_tex = int(geo.get("missing_textures_ff00ff", 0))
    missing_image_files = list(geo.get("missing_image_files") or [])
    optical_magenta_pixels = int(opt.get("optical_magenta_pixels", 0))
    missing_textures_ff00ff = max(
        reported_missing_tex,
        len(missing_image_files),
        1 if optical_magenta_pixels > 0 else 0,
    )

    subject_occlusion_ratio = float(geo.get("subject_occlusion_ratio", 0.0))
    agx_clip_pct = float(
        opt.get("agx_highlight_clipping_pct", geo.get("agx_highlight_clipping_pct", 0.0))
    )
    non_manifold_objects = list(geo.get("non_manifold_objects") or [])
    non_manifold_fatal = max(int(geo.get("non_manifold_fatal", 0)), len(non_manifold_objects))

    max_floating = int(limits["max_floating_objects"])
    max_inter = int(limits["max_interpenetrations"])
    max_missing_tex = int(limits["max_missing_textures_ff00ff"])
    max_occlusion = float(limits["max_subject_occlusion_ratio"])
    max_clip_pct = float(limits["max_agx_highlight_clipping_pct"])
    max_non_manifold = int(limits["max_non_manifold_fatal"])

    checks: dict[str, dict[str, Any]] = {
        "floating_objects": {
            "passed": len(floating_items) <= max_floating,
            "count": len(floating_items),
            "limit": max_floating,
            "items": floating_items,
        },
        "interpenetrations": {
            "passed": len(interpenetration_items) <= max_inter,
            "count": len(interpenetration_items),
            "limit": max_inter,
            "items": interpenetration_items,
        },
        "missing_textures_ff00ff": {
            "passed": missing_textures_ff00ff <= max_missing_tex and optical_magenta_pixels <= 0,
            "count": missing_textures_ff00ff,
            "limit": max_missing_tex,
            "optical_magenta_pixels": optical_magenta_pixels,
            "missing_image_files": missing_image_files,
        },
        "subject_occlusion_ratio": {
            "passed": subject_occlusion_ratio <= max_occlusion,
            "value": round(subject_occlusion_ratio, 4),
            "limit": max_occlusion,
        },
        "agx_highlight_clipping_pct": {
            "passed": agx_clip_pct < max_clip_pct,
            "value": round(agx_clip_pct, 4),
            "limit_exclusive": max_clip_pct,
        },
        "non_manifold_fatal": {
            "passed": non_manifold_fatal <= max_non_manifold,
            "count": non_manifold_fatal,
            "limit": max_non_manifold,
            "items": non_manifold_objects,
        },
    }

    hard_failures: list[dict[str, Any]] = []
    if not checks["floating_objects"]["passed"]:
        hard_failures.append(
            {
                "check": "floating_objects",
                "actual": len(floating_items),
                "limit": max_floating,
                "message": f"Detected {len(floating_items)} floating object(s): {floating_items[:5]}",
            }
        )
    if not checks["interpenetrations"]["passed"]:
        hard_failures.append(
            {
                "check": "interpenetrations",
                "actual": len(interpenetration_items),
                "limit": max_inter,
                "message": f"Detected {len(interpenetration_items)} unintended interpenetration(s)",
            }
        )
    if not checks["missing_textures_ff00ff"]["passed"]:
        hard_failures.append(
            {
                "check": "missing_textures_ff00ff",
                "actual": {"count": missing_textures_ff00ff, "optical_magenta_pixels": optical_magenta_pixels},
                "limit": max_missing_tex,
                "message": (
                    f"Missing texture #FF00FF failure: count={missing_textures_ff00ff}, "
                    f"optical_magenta_pixels={optical_magenta_pixels}"
                ),
            }
        )
    if not checks["subject_occlusion_ratio"]["passed"]:
        hard_failures.append(
            {
                "check": "subject_occlusion_ratio",
                "actual": round(subject_occlusion_ratio, 4),
                "limit": max_occlusion,
                "message": f"Subject occlusion ratio {subject_occlusion_ratio:.3f} exceeds limit {max_occlusion:.3f}",
            }
        )
    if not checks["agx_highlight_clipping_pct"]["passed"]:
        hard_failures.append(
            {
                "check": "agx_highlight_clipping_pct",
                "actual": round(agx_clip_pct, 4),
                "limit": max_clip_pct,
                "message": f"AgX highlight clipping {agx_clip_pct:.3f}% >= hard fail limit {max_clip_pct:.2f}%",
            }
        )
    if not checks["non_manifold_fatal"]["passed"]:
        hard_failures.append(
            {
                "check": "non_manifold_fatal",
                "actual": non_manifold_fatal,
                "limit": max_non_manifold,
                "message": f"Detected {non_manifold_fatal} fatal non-manifold mesh issue(s)",
            }
        )

    warnings: list[str] = []
    img_metrics = opt.get("image_metrics") or {}
    if img_metrics:
        if img_metrics.get("luma_mean", 0.5) < 0.02:
            warnings.append(f"Very dark beauty render (luma_mean={img_metrics['luma_mean']})")
        if img_metrics.get("contrast_p95_p05", 1.0) < 0.08:
            warnings.append(f"Low tonal contrast (p95-p05={img_metrics['contrast_p95_p05']})")

    return {
        "passed": len(hard_failures) == 0,
        "hard_failure_count": len(hard_failures),
        "hard_failures": hard_failures,
        "warnings": warnings,
        "checks": checks,
        "thresholds": limits,
        "geometry": geo,
        "optical": opt,
    }


def analyze_aov_visibility(
    aov_passes: dict[str, str | Path | Image.Image | np.ndarray | None],
    *,
    expected_non_empty: list[str] | tuple[str, ...] | None = None,
    min_active_pct: float = 0.05,
    energy_threshold: float = 0.015,
    min_depth_range: float = 0.02,
) -> dict[str, Any]:
    """Verify AOV pass visibility & dynamic range (catches 'simulated on paper, invisible in render').

    Inspects Volume/Emit/Specular/Diffuse/MotionVector/Z-Depth passes (PNG or EXR) so that
    dead/black Volume or Emit passes, flat Z-Depth passes, or zero MotionVector passes are
    flagged automatically before full-sequence final rendering.
    """
    expected = set(k.lower() for k in (expected_non_empty or ()))
    per_pass: dict[str, dict[str, Any]] = {}
    invisible_passes: list[str] = []
    warnings: list[str] = []

    for name, src in aov_passes.items():
        if src is None:
            continue
        if isinstance(src, (str, Path)) and not Path(src).expanduser().is_file():
            per_pass[name] = {"exists": False, "passed": name.lower() not in expected}
            if name.lower() in expected:
                invisible_passes.append(name)
            continue

        rgb = load_image_rgb(src)
        luma = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
        lname = name.lower()
        p05, p50, p95 = [float(v) for v in np.percentile(luma, [5.0, 50.0, 95.0])]
        dyn_range = round(p95 - p05, 5)
        mean_val = round(float(np.mean(luma)), 5)

        if "depth" in lname or lname in ("z", "zdepth", "z_depth", "z-depth"):
            # Depth is valid when it carries non-flat spatial separation across foreground/mid/background.
            active_pct = round(float(np.mean((luma > 0.01) & (luma < 0.99)) * 100.0), 4)
            is_visible = dyn_range >= float(min_depth_range) and active_pct >= float(min_active_pct)
        elif "vector" in lname or "motion" in lname:
            # Motion vector PNGs often encode zero motion around 0.5 grey or 0.0 black -> measure spread.
            spread = float(np.std(rgb))
            active_pct = round(float(np.mean(np.max(np.abs(rgb - np.median(rgb, axis=(0, 1))), axis=2) > energy_threshold) * 100.0), 4)
            is_visible = spread > 0.005 and active_pct >= float(min_active_pct)
        else:
            max_ch = np.max(rgb, axis=2)
            active_pct = round(float(np.mean(max_ch > float(energy_threshold)) * 100.0), 4)
            is_visible = active_pct >= float(min_active_pct)

        passed = is_visible or (lname not in expected)
        per_pass[name] = {
            "exists": True,
            "active_pixel_pct": active_pct,
            "mean_energy": mean_val,
            "p05": round(p05, 5),
            "p95": round(p95, 5),
            "dynamic_range": dyn_range,
            "visible": bool(is_visible),
            "expected_non_empty": lname in expected,
            "passed": bool(passed),
        }
        if not is_visible:
            msg = f"AOV '{name}' has negligible visibility (active_pct={active_pct}%, dyn_range={dyn_range})"
            if lname in expected:
                invisible_passes.append(name)
            else:
                warnings.append(msg)

    for req_name in expected:
        if not any(k.lower() == req_name for k in per_pass):
            invisible_passes.append(req_name)

    return {
        "passed": len(invisible_passes) == 0,
        "invisible_passes": invisible_passes,
        "warnings": warnings,
        "passes": per_pass,
    }


def audit_sim_cache_integrity(
    cache_dir: str | Path,
    *,
    pattern: str = "*.vdb",
    expected_frames: int | None = None,
    min_bytes: int = 1024,
    max_consecutive_duplicates: int = 1,
) -> dict[str, Any]:
    """Audit simulation cache sequences (.vdb / .obj) for duplicate freeze-frames, empty files, and 0-face meshes.

    Catches a common slow-motion pipeline failure where a 24fps solver output is copied across
    multiple frames via `shutil.copy2` (creating byte-identical stepped freeze-frames during 0.25x slow-mo)
    or where Houdini `blast` attribute mismatch writes 0-face OBJ shards.
    """
    root = Path(cache_dir).expanduser().resolve()
    if not root.is_dir():
        return {
            "passed": False,
            "cache_dir": str(root),
            "file_count": 0,
            "issues": [f"Cache directory not found: {root}"],
            "undersized_files": [],
            "duplicate_runs": [],
            "max_duplicate_run": 0,
            "zero_face_objs": [],
        }

    files = sorted(p for p in root.glob(pattern) if p.is_file())
    undersized: list[str] = []
    zero_face_objs: list[str] = []
    duplicate_runs: list[dict[str, Any]] = []
    issues: list[str] = []

    prev_hash: str | None = None
    run_start_name: str | None = None
    run_len = 0
    max_run = 0

    def _flush_run(end_name: str | None) -> None:
        nonlocal max_run
        if run_len > max_run:
            max_run = run_len
        if run_len > max(1, int(max_consecutive_duplicates)):
            duplicate_runs.append(
                {
                    "start_file": run_start_name,
                    "end_file": end_name,
                    "identical_frames": run_len,
                }
            )

    prev_name: str | None = None
    for p in files:
        sz = p.stat().st_size
        if sz < int(min_bytes):
            undersized.append(p.name)

        if p.suffix.lower() == ".obj":
            has_face = False
            try:
                with p.open("r", encoding="utf-8", errors="ignore") as fh:
                    for line in fh:
                        if line.startswith("f "):
                            has_face = True
                            break
            except OSError:
                has_face = False
            if not has_face:
                zero_face_objs.append(p.name)

        h = hashlib.sha256(p.read_bytes()).hexdigest()
        if h == prev_hash:
            run_len += 1
        else:
            if prev_hash is not None:
                _flush_run(prev_name)
            prev_hash = h
            run_start_name = p.name
            run_len = 1
        prev_name = p.name

    if prev_hash is not None:
        _flush_run(prev_name)

    if expected_frames is not None and len(files) < int(expected_frames):
        issues.append(f"Expected at least {expected_frames} cache files matching '{pattern}', found {len(files)}")
    if undersized:
        issues.append(f"Found {len(undersized)} undersized cache file(s) (< {min_bytes}B): {undersized[:5]}")
    if zero_face_objs:
        issues.append(f"Found {len(zero_face_objs)} zero-face OBJ mesh file(s): {zero_face_objs[:5]}")
    if duplicate_runs:
        issues.append(
            f"Detected {len(duplicate_runs)} byte-identical consecutive frame run(s) (max_run={max_run} > {max_consecutive_duplicates}); "
            "indicates stepped frame copying instead of true sub-stepped slow-mo simulation"
        )

    return {
        "passed": len(issues) == 0 and len(files) > 0,
        "cache_dir": str(root),
        "pattern": pattern,
        "file_count": len(files),
        "undersized_files": undersized,
        "zero_face_objs": zero_face_objs,
        "duplicate_runs": duplicate_runs,
        "max_duplicate_run": max_run,
        "issues": issues,
    }


def audit_pipeline_integrity(
    *,
    texture_dir: str | Path | None = None,
    scene_scripts: list[str | Path] | None = None,
    usd_path: str | Path | None = None,
    mtlx_path: str | Path | None = None,
    actual_focal_range_mm: tuple[float, float] | None = None,
    focal_tolerance_mm: float = 5.0,
    route_json: str | Path | None = None,
    planned_engines: list[str] | None = None,
    artifact_manifest: str | Path | dict[str, Any] | None = None,
    blend_consumed_paths: list[str] | None = None,
) -> dict[str, Any]:
    """Single-Source-of-Truth (SSOT) & Upstream Engine Consumption Audit.

    Checks:
      1. Orphan textures: image files generated in `texture_dir` (e.g. UDIM 1001-1003) that are never
         referenced by any look-dev/assembly script in `scene_scripts`.
      2. USD camera focal-length drift: compares `focalLength` time-samples in `.usda` against the
         actual rendered focal-length range `(min_mm, max_mm)`.
      3. MaterialX texture binding check: flags constant-only `materials.mtlx` files with zero `<image>` nodes.
      4. Upstream engine artifact consumption & tiered anti-silent-fallback audit:
         - Verifies every planned upstream engine (from `route_json` or `planned_engines`) has a record in `artifact_manifest`.
         - Hard-fails undocumented silent fallbacks and unapproved primary-engine downgrades (`user_approved_fallback != true`).
         - Allows logged supporting-tool fallbacks (with `fallback_reason` + `fallback_to`) and records them in `fallback_disclosures`.
         - Verifies every declared upstream artifact exists, is non-empty, AND is genuinely referenced/consumed by `scene_scripts` or `blend_consumed_paths`.
    """
    issues: list[str] = []
    warnings: list[str] = []
    orphan_textures: list[str] = []
    referenced_textures: list[str] = []
    usd_focal_range: list[float] | None = None
    mtlx_image_nodes = 0
    consumed_upstream_artifacts: list[dict[str, str]] = []
    unconsumed_upstream_artifacts: list[dict[str, str]] = []
    fallback_disclosures: list[dict[str, Any]] = []
    checked_planned_engines: list[str] = []

    corpus = ""
    for sp in scene_scripts or []:
        p = Path(sp).expanduser()
        if p.is_file():
            corpus += "\n" + p.read_text(encoding="utf-8", errors="ignore")
    if blend_consumed_paths:
        corpus += "\n" + "\n".join(str(x) for x in blend_consumed_paths)

    if texture_dir is not None:
        tdir = Path(texture_dir).expanduser().resolve()
        if tdir.is_dir():
            img_exts = {".png", ".jpg", ".jpeg", ".exr", ".tif", ".tiff"}
            for f in sorted(tdir.iterdir()):
                if f.is_file() and f.suffix.lower() in img_exts:
                    if corpus and (f.name in corpus or f.stem in corpus):
                        referenced_textures.append(f.name)
                    elif corpus:
                        orphan_textures.append(f.name)
            if orphan_textures:
                issues.append(
                    f"Orphan/unused textures in {tdir.name} ({len(orphan_textures)}): {orphan_textures[:8]}"
                )

    if usd_path is not None:
        up = Path(usd_path).expanduser().resolve()
        if up.is_file() and up.suffix.lower() == ".usda":
            utext = up.read_text(encoding="utf-8", errors="ignore")
            m_block = re.search(r"float\s+focalLength\.timeSamples\s*=\s*\{([^}]+)\}", utext)
            if m_block:
                vals = [float(x) for x in re.findall(r":\s*([0-9]+(?:\.[0-9]+)?)", m_block.group(1))]
                if vals:
                    usd_focal_range = [round(min(vals), 2), round(max(vals), 2)]
                    if actual_focal_range_mm is not None:
                        a_min, a_max = min(actual_focal_range_mm), max(actual_focal_range_mm)
                        if (
                            abs(usd_focal_range[0] - a_min) > focal_tolerance_mm
                            or abs(usd_focal_range[1] - a_max) > focal_tolerance_mm
                        ):
                            issues.append(
                                f"USD-vs-Render camera focalLength drift: USD={usd_focal_range}mm vs actual=[{a_min}, {a_max}]mm"
                            )

    if mtlx_path is not None:
        mp = Path(mtlx_path).expanduser().resolve()
        if mp.is_file():
            mtext = mp.read_text(encoding="utf-8", errors="ignore")
            mtlx_image_nodes = len(re.findall(r"<\s*(?:image|tiledimage)\b", mtext, flags=re.IGNORECASE))
            if mtlx_image_nodes == 0:
                warnings.append(
                    f"MaterialX file '{mp.name}' defines constant parameters only (0 <image>/<tiledimage> texture nodes)."
                )

    # 4. Planned engine execution, tiered fail-fast disclosure, and upstream artifact consumption check
    planned_role_map: dict[str, str] = {}
    if route_json is not None:
        rp = Path(route_json).expanduser().resolve()
        if not rp.is_file():
            issues.append(f"Route JSON not found: {rp}")
        else:
            try:
                rdata = json.loads(rp.read_text(encoding="utf-8"))
                div_table = rdata.get("engine_division_table") or []
                if isinstance(div_table, list) and div_table:
                    for row in div_table:
                        if isinstance(row, dict) and row.get("engine"):
                            eng = str(row["engine"])
                            if eng != "blender":
                                planned_role_map[eng] = str(row.get("tier_role") or "supporting")
                else:
                    pe = (rdata.get("primary_engine") or {}).get("engine")
                    if pe and pe != "blender":
                        planned_role_map[str(pe)] = "primary"
                    for sup in rdata.get("supporting_tools") or []:
                        se = sup.get("engine") if isinstance(sup, dict) else None
                        if se and se != "blender" and se not in planned_role_map:
                            planned_role_map[str(se)] = "supporting"
            except Exception as exc:
                issues.append(f"Failed to parse route_json '{rp.name}': {exc}")

    for eng in planned_engines or []:
        e_clean = str(eng).strip()
        if e_clean and e_clean not in planned_role_map:
            planned_role_map[e_clean] = "primary"

    manifest_base_dir: Path | None = None
    manifest_engines: dict[str, dict[str, Any]] = {}
    if artifact_manifest is not None:
        if isinstance(artifact_manifest, dict):
            raw_m = artifact_manifest
        else:
            amp = Path(artifact_manifest).expanduser().resolve()
            manifest_base_dir = amp.parent
            if not amp.is_file():
                issues.append(f"Artifact manifest not found: {amp}")
                raw_m = {}
            else:
                try:
                    raw_m = json.loads(amp.read_text(encoding="utf-8"))
                except Exception as exc:
                    issues.append(f"Failed to parse artifact_manifest '{amp.name}': {exc}")
                    raw_m = {}
        if isinstance(raw_m, dict):
            eng_block = raw_m.get("engines") if isinstance(raw_m.get("engines"), dict) else raw_m
            for k, v in eng_block.items():
                if isinstance(v, dict):
                    manifest_engines[str(k)] = v

    checked_planned_engines = sorted(set(planned_role_map.keys()) | set(manifest_engines.keys()))
    has_consumer_corpus = bool(corpus.strip())

    def _resolve_artifact_path(raw_path: str) -> Path:
        cand = Path(raw_path).expanduser()
        if cand.is_file() or cand.is_dir():
            return cand.resolve()
        if manifest_base_dir is not None:
            rel_cand = (manifest_base_dir / raw_path).resolve()
            if rel_cand.is_file() or rel_cand.is_dir():
                return rel_cand
        return cand

    for eng in checked_planned_engines:
        rec = manifest_engines.get(eng)
        if rec is None:
            issues.append(
                f"Planned upstream engine '{eng}' has no execution record in artifact_manifest (possible silent bypass)."
            )
            continue

        tier_role = str(rec.get("tier_role") or planned_role_map.get(eng) or "supporting").strip().lower()
        fallback_used = bool(rec.get("fallback_used", False))
        if fallback_used:
            fb_to = str(rec.get("fallback_to") or "").strip()
            fb_reason = str(rec.get("fallback_reason") or "").strip()
            user_approved = bool(rec.get("user_approved_fallback", False))
            if not fb_to or not fb_reason:
                issues.append(
                    f"Silent/undocumented fallback detected for engine '{eng}': must record non-empty 'fallback_to' and 'fallback_reason'."
                )
            elif tier_role == "primary" and not user_approved:
                issues.append(
                    f"Primary engine '{eng}' fell back to '{fb_to}' without user_approved_fallback=true "
                    "(primary engine failure requires hard-stop & explicit user approval)."
                )
            else:
                disclosure = {
                    "engine": eng,
                    "tier_role": tier_role,
                    "fallback_to": fb_to,
                    "fallback_reason": fb_reason,
                    "user_approved_fallback": user_approved,
                }
                fallback_disclosures.append(disclosure)
                warnings.append(
                    f"Disclosed fallback [{tier_role}]: '{eng}' -> '{fb_to}' (reason: {fb_reason})"
                )
            art_list = list(rec.get("fallback_artifacts") or [])
        else:
            art_list = list(rec.get("artifacts") or [])
            if not art_list:
                issues.append(f"Upstream engine '{eng}' declared no output artifacts in artifact_manifest.")

        for raw_art in art_list:
            art_p = _resolve_artifact_path(str(raw_art))
            if not art_p.exists():
                issues.append(f"Upstream artifact from '{eng}' is missing on disk: {raw_art}")
                continue
            if art_p.is_file() and art_p.stat().st_size <= 0:
                issues.append(f"Upstream artifact from '{eng}' is 0 bytes (empty): {art_p.name}")
                continue
            if has_consumer_corpus:
                norm_str = str(raw_art).replace("\\", "/")
                is_consumed = (
                    art_p.name in corpus
                    or art_p.stem in corpus
                    or norm_str in corpus.replace("\\", "/")
                )
                if is_consumed:
                    consumed_upstream_artifacts.append({"engine": eng, "artifact": art_p.name})
                else:
                    unconsumed_upstream_artifacts.append({"engine": eng, "artifact": art_p.name})
                    issues.append(
                        f"Unconsumed upstream artifact from '{eng}': '{art_p.name}' exists on disk "
                        "but is never referenced by any assembly script or scene."
                    )

    return {
        "passed": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
        "referenced_textures": referenced_textures,
        "orphan_textures": orphan_textures,
        "usd_focal_range_mm": usd_focal_range,
        "mtlx_image_nodes": mtlx_image_nodes,
        "planned_engines_checked": checked_planned_engines,
        "consumed_upstream_artifacts": consumed_upstream_artifacts,
        "unconsumed_upstream_artifacts": unconsumed_upstream_artifacts,
        "fallback_disclosures": fallback_disclosures,
    }


def audit_audio_deliverable(
    media_path: str | Path,
    *,
    manifest_path: str | Path | None = None,
    require_real_sfx: bool = True,
    min_real_sample_ratio: float = 0.5,
    target_lufs: float = -14.0,
    lufs_tolerance: float = 1.5,
) -> dict[str, Any]:
    """Zero-token audio hard-gate audit for rendered WAVs or final MP4/MOV video deliverables.

    Enforces:
      1. Video files MUST contain a non-empty audio stream (bans silent MP4 delivery).
      2. Integrated loudness within `target_lufs +- lufs_tolerance` (default `-14.0 +- 1.5 LUFS`) and peak <= -0.2 dBFS.
      3. Spectral sanity check flagging pure static sine drones or flat unmodulated noise.
      4. External CC0 SFX provenance (`audio_manifest.json`): `real_samples_used >= 1`,
         `real_sample_ratio >= min_real_sample_ratio`, and not `degraded_to_synthetic` when `require_real_sfx=True`.
    """
    import json as _json
    import math as _math
    import shutil as _shutil
    import subprocess as _subprocess
    import tempfile as _tempfile

    from o3d.audio.sfx_library import SAMPLE_RATE as _AUDIO_SR, load_audio_file as _load_audio_file
    from o3d.audio.spatial_foley import measure_lufs as _measure_lufs

    target = Path(media_path).expanduser().resolve()
    if not target.is_file():
        return {
            "ok": False,
            "passed": False,
            "media_path": str(target),
            "issues": [f"Media file not found: {target}"],
            "warnings": [],
        }

    issues: list[str] = []
    warnings: list[str] = []
    video_exts = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
    is_video = target.suffix.lower() in video_exts
    has_audio_stream = True
    tmp_wav: Path | None = None
    audio_source = target

    try:
        if is_video:
            ffmpeg = _shutil.which("ffmpeg")
            if not ffmpeg:
                return {
                    "ok": False,
                    "passed": False,
                    "media_path": str(target),
                    "issues": ["ffmpeg not found on PATH; cannot inspect MP4/MOV audio stream."],
                    "warnings": [],
                }
            with _tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_wav = Path(tf.name)
            proc = _subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(target),
                    "-vn",
                    "-ac",
                    "2",
                    "-ar",
                    str(_AUDIO_SR),
                    str(tmp_wav),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode != 0 or not tmp_wav.is_file() or tmp_wav.stat().st_size < 128:
                has_audio_stream = False
                issues.append(
                    f"Video '{target.name}' contains NO audio stream (silent video delivery is forbidden). "
                    "Run `o3d audio plan` -> `o3d audio mix` -> `o3d audio mux`."
                )
            else:
                audio_source = tmp_wav

        duration_s = 0.0
        integrated_lufs: float | None = None
        peak_dbfs: float | None = None
        rms_dbfs: float | None = None
        crest_factor_db: float | None = None
        narrowband_tone_ratio: float | None = None
        spectral_flatness_mean: float | None = None
        low_freq_rumble_ratio: float | None = None
        high_freq_detail_ratio: float | None = None

        if has_audio_stream:
            data, sr = _load_audio_file(audio_source, target_sr=_AUDIO_SR, mono=False)
            n = data.shape[0]
            duration_s = round(n / max(1, sr), 3)
            if n < int(0.1 * sr):
                issues.append(f"Audio stream is too short or empty ({duration_s}s).")
            else:
                rms = float(np.sqrt(np.mean(data * data)))
                peak = float(np.max(np.abs(data)))
                rms_dbfs = round(20.0 * _math.log10(max(1e-9, rms)), 2)
                peak_dbfs = round(20.0 * _math.log10(max(1e-9, peak)), 2)
                crest_factor_db = round(peak_dbfs - rms_dbfs, 2)
                lufs_val = _measure_lufs(data, sr=sr)
                integrated_lufs = round(lufs_val, 2) if _math.isfinite(lufs_val) else None

                if rms_dbfs < -55.0 or integrated_lufs is None:
                    issues.append(f"Audio track is effectively silent (RMS={rms_dbfs} dBFS, LUFS={integrated_lufs}).")
                else:
                    if abs(integrated_lufs - target_lufs) > lufs_tolerance:
                        issues.append(
                            f"Integrated loudness {integrated_lufs} LUFS outside target {target_lufs} +- {lufs_tolerance} LUFS."
                        )
                    if peak_dbfs > -0.2:
                        issues.append(f"Peak level {peak_dbfs} dBFS exceeds -0.2 dBFS ceiling (risk of clipping).")

                # Spectral anti-pure-sine / anti-static-white-noise / anti-unintended-rumble heuristics
                mono = np.mean(data, axis=1)
                full_spec = np.abs(np.fft.rfft(mono)) ** 2
                full_freqs = np.fft.rfftfreq(len(mono), 1.0 / max(1, sr))
                full_tot = float(np.sum(full_spec)) + 1e-12
                low_freq_rumble_ratio = round(float(np.sum(full_spec[full_freqs < 250.0]) / full_tot), 4)
                high_freq_detail_ratio = round(float(np.sum(full_spec[full_freqs >= 2000.0]) / full_tot), 4)
                if low_freq_rumble_ratio > 0.65:
                    warnings.append(
                        f"High low-frequency rumble energy (<250Hz={low_freq_rumble_ratio * 100:.1f}%); "
                        "audition individual CC0 stems via read_file to ensure no unintended table-scraping/mic rumble or synthetic bass bed was amplified by LUFS mastering."
                    )
                frame_len = 2048
                hop = 1024
                flatness_vals: list[float] = []
                tone_ratios: list[float] = []
                win = np.hanning(frame_len)
                for start in range(0, max(1, len(mono) - frame_len), hop):
                    seg = mono[start : start + frame_len]
                    if len(seg) < frame_len:
                        break
                    if float(np.sqrt(np.mean(seg * seg))) < 1e-4:
                        continue
                    mag = np.abs(np.fft.rfft(seg * win)) + 1e-12
                    power = mag * mag
                    total_p = float(np.sum(power))
                    if total_p <= 1e-12:
                        continue
                    gmean = float(np.exp(np.mean(np.log(mag))))
                    amean = float(np.mean(mag))
                    flatness_vals.append(gmean / max(1e-12, amean))
                    # Fraction of energy in top 3 FFT bins detects pure sine-wave drones
                    top3 = float(np.sum(np.sort(power)[-3:]))
                    tone_ratios.append(top3 / total_p)

                if flatness_vals:
                    spectral_flatness_mean = round(float(np.mean(flatness_vals)), 4)
                    narrowband_tone_ratio = round(float(np.mean(tone_ratios)), 4)
                    if narrowband_tone_ratio > 0.72:
                        issues.append(
                            f"Audio spectrum is dominated by pure narrowband sine waves (tone_ratio={narrowband_tone_ratio}); "
                            "layer real CC0 Foley stems via `o3d audio mix`."
                        )
                    if spectral_flatness_mean > 0.62 and (crest_factor_db or 0.0) < 9.0:
                        warnings.append(
                            f"Audio exhibits flat noise-like spectrum (flatness={spectral_flatness_mean}, crest={crest_factor_db} dB); "
                            "verify real CC0 ambience & dynamic Foley transients are present."
                        )

        # Resolve audio_manifest.json provenance
        resolved_manifest: Path | None = None
        if manifest_path:
            mp = Path(manifest_path).expanduser().resolve()
            if mp.is_file():
                resolved_manifest = mp
        else:
            for cand in (
                target.with_name(f"{target.stem}_audio_manifest.json"),
                target.with_name("audio_manifest.json"),
                target.with_suffix(".audio_manifest.json"),
                target.parent / "audio" / "audio_manifest.json",
            ):
                if cand.is_file():
                    resolved_manifest = cand
                    break

        manifest_summary: dict[str, Any] = {
            "found": resolved_manifest is not None,
            "path": str(resolved_manifest) if resolved_manifest else None,
            "real_samples_used": 0,
            "real_sample_ratio": 0.0,
            "degraded_to_synthetic": None,
            "credits_count": 0,
        }

        if resolved_manifest is not None:
            try:
                mdata = _json.loads(resolved_manifest.read_text(encoding="utf-8"))
                source_mode = str(mdata.get("source_mode") or "cc0_mix").strip().lower()
                real_used = int(mdata.get("real_samples_used", 0))
                real_ratio = float(mdata.get("real_sample_ratio", 0.0))
                degraded = bool(mdata.get("degraded_to_synthetic", real_used == 0))
                credits = mdata.get("credits") or []
                manifest_summary.update(
                    {
                        "source_mode": source_mode,
                        "v2a_backend": mdata.get("v2a_backend"),
                        "v2a_license": mdata.get("v2a_license"),
                        "real_samples_used": real_used,
                        "real_sample_ratio": round(real_ratio, 4),
                        "degraded_to_synthetic": degraded,
                        "credits_count": len(credits),
                    }
                )
                if source_mode == "v2a":
                    if mdata.get("commercial_safe") is False:
                        warnings.append(
                            f"V2A backend '{mdata.get('v2a_backend')}' uses non-commercial weights "
                            f"({mdata.get('v2a_license')}); switch to ThinkSound (Apache-2.0), "
                            "HunyuanVideo-Foley/API, or CC0 SFX mix for commercial distribution."
                        )
                elif require_real_sfx:
                    if degraded or real_used < 1:
                        issues.append(
                            "Audio manifest reports pure synthetic fallback (real_samples_used=0); "
                            "fetch & mix real CC0 SFX via `o3d audio plan` + `o3d audio mix`, or generate frame-synced audio via `o3d audio v2a`."
                        )
                    elif real_ratio < float(min_real_sample_ratio):
                        issues.append(
                            f"External real CC0 SFX ratio {real_ratio:.2f} below required threshold {min_real_sample_ratio:.2f}."
                        )
            except Exception as exc:
                issues.append(f"Failed to parse audio_manifest.json ({resolved_manifest}): {exc}")
        elif require_real_sfx:
            issues.append(
                "Missing `audio_manifest.json` proving external CC0 SFX usage. "
                "Mix spatial audio via `o3d audio mix` (or pass `--audio-manifest <path>` / `--allow-synthetic` for offline tests)."
            )

        return {
            "ok": True,
            "passed": len(issues) == 0,
            "media_path": str(target),
            "is_video": is_video,
            "has_audio_stream": has_audio_stream,
            "duration_s": duration_s,
            "target_lufs": target_lufs,
            "integrated_lufs": integrated_lufs,
            "rms_dbfs": rms_dbfs,
            "peak_dbfs": peak_dbfs,
            "crest_factor_db": crest_factor_db,
            "spectral_flatness_mean": spectral_flatness_mean,
            "narrowband_tone_ratio": narrowband_tone_ratio,
            "low_freq_rumble_ratio": low_freq_rumble_ratio,
            "high_freq_detail_ratio": high_freq_detail_ratio,
            "manifest": manifest_summary,
            "issues": issues,
            "warnings": warnings,
        }
    finally:
        if tmp_wav is not None:
            tmp_wav.unlink(missing_ok=True)


def audit_temporal_stability(
    source_path: str | Path,
    *,
    max_chroma_mad: float = 0.045,
    max_chroma_p995: float = 0.34,
    max_chromatic_firefly_pct: float = 0.35,
    max_frames: int = 24,
) -> dict[str, Any]:
    """Zero-token temporal flicker & chromatic dispersion noise audit across consecutive PNG frames or MP4.

    Catches single-wavelength Cycles spectral dispersion confetti, unclamped refractive fireflies,
    and single-frame denoiser shimmer BEFORE committing to a full-sequence 1080p/4K render.
    """
    import shutil as _shutil
    import subprocess as _subprocess
    import tempfile as _tempfile

    target = Path(source_path).expanduser().resolve()
    if not target.exists():
        return {
            "ok": False,
            "passed": False,
            "source_path": str(target),
            "issues": [f"Temporal audit target not found: {target}"],
            "warnings": [],
        }

    tmp_dir: Path | None = None
    frame_paths: list[Path] = []
    try:
        if target.is_dir():
            frame_paths = sorted(
                [p for p in target.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}]
            )[: max(2, int(max_frames))]
        else:
            ffmpeg = _shutil.which("ffmpeg")
            if not ffmpeg:
                return {
                    "ok": False,
                    "passed": False,
                    "source_path": str(target),
                    "issues": ["ffmpeg not found on PATH; cannot decode video for temporal stability audit."],
                    "warnings": [],
                }
            tmp_dir = Path(_tempfile.mkdtemp(prefix="o3d_temporal_"))
            proc = _subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(target),
                    "-vframes",
                    str(max(2, int(max_frames))),
                    str(tmp_dir / "frame_%04d.png"),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "passed": False,
                    "source_path": str(target),
                    "issues": [f"ffmpeg failed decoding '{target.name}': {proc.stderr[-300:]}"],
                    "warnings": [],
                }
            frame_paths = sorted(tmp_dir.glob("frame_*.png"))

        if len(frame_paths) < 2:
            return {
                "ok": False,
                "passed": False,
                "source_path": str(target),
                "frames_analyzed": len(frame_paths),
                "issues": ["Need at least 2 consecutive frames to measure temporal flicker stability."],
                "warnings": [],
            }

        imgs: list[np.ndarray] = []
        for fp in frame_paths:
            arr = np.asarray(Image.open(fp).convert("RGB"), dtype=np.float32) / 255.0
            imgs.append(arr)

        chroma_mads: list[float] = []
        chroma_p995s: list[float] = []
        isolated_delta_p995s: list[float] = []
        luma_mads: list[float] = []
        firefly_pcts: list[float] = []

        # Isolated high-frequency chromatic firefly detector (deviates from 4-neighbor average in R-G / G-B)
        for im in imgs:
            rg = im[:, :, 0] - im[:, :, 1]
            gb = im[:, :, 1] - im[:, :, 2]
            if rg.shape[0] >= 4 and rg.shape[1] >= 4:
                nb_rg = 0.25 * (rg[:-2, 1:-1] + rg[2:, 1:-1] + rg[1:-1, :-2] + rg[1:-1, 2:])
                nb_gb = 0.25 * (gb[:-2, 1:-1] + gb[2:, 1:-1] + gb[1:-1, :-2] + gb[1:-1, 2:])
                spike = (np.abs(rg[1:-1, 1:-1] - nb_rg) > 0.14) | (np.abs(gb[1:-1, 1:-1] - nb_gb) > 0.14)
                firefly_pcts.append(round(float(np.mean(spike) * 100.0), 4))
            else:
                firefly_pcts.append(0.0)

        for a, b in zip(imgs[:-1], imgs[1:]):
            if a.shape != b.shape:
                continue
            ca = np.stack([a[:, :, 0] - a[:, :, 1], a[:, :, 1] - a[:, :, 2]], axis=-1)
            cb = np.stack([b[:, :, 0] - b[:, :, 1], b[:, :, 1] - b[:, :, 2]], axis=-1)
            diff_c = np.abs(ca - cb)
            chroma_mads.append(round(float(np.mean(diff_c)), 5))
            chroma_p995s.append(round(float(np.percentile(diff_c, 99.5)), 5))
            # High-pass isolated delta distinguishes 1px stochastic rainbow fireflies from smooth moving foliage edges
            if diff_c.shape[0] >= 4 and diff_c.shape[1] >= 4:
                nb_d = 0.25 * (diff_c[:-2, 1:-1] + diff_c[2:, 1:-1] + diff_c[1:-1, :-2] + diff_c[1:-1, 2:])
                iso = np.maximum(0.0, diff_c[1:-1, 1:-1] - nb_d)
                isolated_delta_p995s.append(round(float(np.percentile(iso, 99.5)), 5))
            else:
                isolated_delta_p995s.append(0.0)
            la = 0.2126 * a[:, :, 0] + 0.7152 * a[:, :, 1] + 0.0722 * a[:, :, 2]
            lb = 0.2126 * b[:, :, 0] + 0.7152 * b[:, :, 1] + 0.0722 * b[:, :, 2]
            luma_mads.append(round(float(np.mean(np.abs(la - lb))), 5))

        mean_chroma_mad = round(float(np.mean(chroma_mads)), 5) if chroma_mads else 0.0
        max_p995 = round(float(np.max(chroma_p995s)), 5) if chroma_p995s else 0.0
        max_isolated_delta_p995 = round(float(np.max(isolated_delta_p995s)), 5) if isolated_delta_p995s else 0.0
        mean_luma_mad = round(float(np.mean(luma_mads)), 5) if luma_mads else 0.0
        mean_firefly_pct = round(float(np.mean(firefly_pcts)), 4) if firefly_pcts else 0.0

        issues: list[str] = []
        warnings: list[str] = []
        if mean_chroma_mad > float(max_chroma_mad):
            issues.append(
                f"High frame-to-frame chromatic flicker detected (chroma_mad={mean_chroma_mad} > {max_chroma_mad}). "
                "Disable stochastic spectral dispersion (Transmission Dispersion Scale=0.0), lock use_animated_seed=False, "
                "clamp indirect<=8.0, set blur_glossy=0.5-0.7, and use OPENIMAGEDENOISE ACCURATE + RGB_ALBEDO_NORMAL."
            )
        if max_p995 > float(max_chroma_p995):
            # Distinguish isolated 1px chromatic firefly impulses from smooth coherent moving foliage/particle edges
            if max_isolated_delta_p995 > 0.14 or max_p995 > 0.55:
                issues.append(
                    f"Severe per-frame chromatic firefly spike detected (chroma_p995={max_p995} > {max_chroma_p995}, "
                    f"isolated_delta_p995={max_isolated_delta_p995}). "
                    "Clamp indirect bounces (sample_clamp_indirect=6.0) and disable single-wavelength spectral sampling on animated glass."
                )
            else:
                warnings.append(
                    f"Elevated coherent high-chroma motion delta (chroma_p995={max_p995} > {max_chroma_p995}, "
                    f"but isolated_delta_p995={max_isolated_delta_p995} <= 0.14 indicates smooth moving foliage/particles rather than 1px RGB fireflies). "
                    "Verify consecutive frames visually."
                )
        if mean_firefly_pct > float(max_chromatic_firefly_pct):
            warnings.append(
                f"Elevated isolated chromatic speckle density ({mean_firefly_pct:.3f}% > {max_chromatic_firefly_pct:.3f}%). "
                "Inspect refractive highlights at 100% scale for RGB confetti."
            )

        return {
            "ok": True,
            "passed": len(issues) == 0,
            "source_path": str(target),
            "frames_analyzed": len(imgs),
            "mean_chroma_mad": mean_chroma_mad,
            "max_chroma_p995": max_p995,
            "max_isolated_delta_p995": max_isolated_delta_p995,
            "mean_luma_mad": mean_luma_mad,
            "mean_chromatic_firefly_pct": mean_firefly_pct,
            "per_pair_chroma_mad": chroma_mads,
            "per_pair_chroma_p995": chroma_p995s,
            "per_pair_isolated_delta_p995": isolated_delta_p995s,
            "issues": issues,
            "warnings": warnings,
        }
    finally:
        if tmp_dir is not None:
            _shutil.rmtree(tmp_dir, ignore_errors=True)


def audit_multilayer_exr(
    exr_path: str | Path,
    *,
    expect_layers: list[str] | None = None,
    max_firefly_peak: float = 60.0,
    match_image: str | Path | None = None,
    expected_size: tuple[int, int] | None = None,
    require_camera: bool = False,
) -> dict[str, Any]:
    """Audit single-part or OpenEXR 2.0 multi-part EXR (Blender 5.x) via OpenImageIO subimage iteration.

    Verifies all expected layers (e.g. Beauty, Specular, Transmission, Z-Depth), zero NaNs/Infs,
    non-zero energy, exact resolution parity against a paired Beauty PNG (`match_image` / `expected_size`),
    camera & colorInteropID metadata integrity, and warns on extreme HDR firefly spikes (> max_firefly_peak).
    """
    target = Path(exr_path).expanduser().resolve()
    if not target.is_file():
        return {
            "ok": False,
            "passed": False,
            "exr_path": str(target),
            "issues": [f"EXR file not found: {target}"],
            "warnings": [],
        }

    try:
        import OpenImageIO as oiio  # type: ignore[import-not-found]
    except Exception as exc:
        return {
            "ok": False,
            "passed": False,
            "exr_path": str(target),
            "issues": [f"OpenImageIO is required to audit Multi-Layer EXRs: {exc}"],
            "warnings": [],
        }

    resolved_expected_size: tuple[int, int] | None = (
        (int(expected_size[0]), int(expected_size[1])) if expected_size is not None else None
    )
    match_image_str: str | None = None
    issues: list[str] = []
    warnings: list[str] = []

    if match_image is not None:
        mpath = Path(match_image).expanduser().resolve()
        match_image_str = str(mpath)
        if not mpath.is_file():
            issues.append(f"Paired beauty image for --match-image not found: {mpath}")
        else:
            try:
                from PIL import Image

                with Image.open(mpath) as bim:
                    resolved_expected_size = (int(bim.width), int(bim.height))
            except Exception as exc:
                issues.append(f"Failed reading --match-image dimensions from {mpath}: {exc}")

    inp = oiio.ImageInput.open(str(target))
    if inp is None:
        return {
            "ok": False,
            "passed": False,
            "exr_path": str(target),
            "issues": [f"OpenImageIO failed to open EXR: {oiio.geterror()}"],
            "warnings": [],
        }

    subimages: list[dict[str, Any]] = []
    discovered_layers: set[str] = set()
    exr_metadata: dict[str, Any] = {}

    try:
        s = 0
        while inp.seek_subimage(s, 0):
            sp = inp.spec()
            if s == 0:
                cam_attr = sp.get_string_attribute("Camera") or sp.get_string_attribute("camera") or ""
                rtime_attr = sp.get_string_attribute("RenderTime") or ""
                cinterop = sp.get_string_attribute("colorInteropID") or ""
                exr_metadata = {
                    "camera": cam_attr or None,
                    "render_time": rtime_attr or None,
                    "color_interop_id": cinterop or None,
                }
            arr = inp.read_image("float")
            if arr is None:
                issues.append(f"Failed reading subimage {s} pixels in {target.name}.")
                s += 1
                continue
            name = str(sp.get_string_attribute("name") or f"subimage_{s}")
            channels = list(sp.channelnames)
            discovered_layers.add(name.lower())
            for ch in channels:
                discovered_layers.add(ch.lower())
                if "." in ch:
                    discovered_layers.add(ch.split(".", 1)[0].lower())

            nan_cnt = int(np.isnan(arr).sum())
            inf_cnt = int(np.isinf(arr).sum())
            finite = arr[np.isfinite(arr)]
            pmin = round(float(finite.min()), 5) if finite.size else 0.0
            pmax = round(float(finite.max()), 5) if finite.size else 0.0
            # Cast to float64 before mean reduction so Cryptomatte MurmurHash3 float32 IDs (1e30+) never overflow to NaN/Inf
            pmean = round(float(np.mean(finite.astype(np.float64))), 5) if finite.size else 0.0

            lname = name.lower()
            is_non_radiometric = (
                lname in {"z-depth", "zdepth", "depth", "z", "mist", "motionvector", "vector", "cryptomatte"}
                or lname.startswith("crypto")
            )

            if nan_cnt > 0 or inf_cnt > 0:
                issues.append(f"EXR subimage '{name}' contains invalid floats (NaN={nan_cnt}, Inf={inf_cnt}).")
            if abs(pmax) < 1e-6 and abs(pmin) < 1e-6:
                issues.append(f"EXR subimage '{name}' is completely empty/zero.")
            if resolved_expected_size is not None and (int(sp.width), int(sp.height)) != resolved_expected_size:
                issues.append(
                    f"EXR subimage '{name}' resolution {(int(sp.width), int(sp.height))} does not match "
                    f"expected beauty resolution {resolved_expected_size} "
                    "(verify CompositorNodeOutputFile was muted before saving .blend / running o3d audit)."
                )
            if not is_non_radiometric and pmax > float(max_firefly_peak):
                warnings.append(
                    f"EXR layer '{name}' has extreme HDR peak {pmax} (> {max_firefly_peak}); "
                    "clamping sample_clamp_indirect <= 8.0 reduces single-frame denoiser flicker."
                )

            subimages.append(
                {
                    "subimage": s,
                    "name": name,
                    "width": int(sp.width),
                    "height": int(sp.height),
                    "format": str(sp.format),
                    "channels": channels,
                    "min": pmin,
                    "max": pmax,
                    "mean": pmean,
                    "nans": nan_cnt,
                    "infs": inf_cnt,
                }
            )
            s += 1
    finally:
        inp.close()

    cam_val = str(exr_metadata.get("camera") or "").strip()
    cam_explicit_none = cam_val.lower() in {"<none>", "none", "null"}
    cam_missing = (not cam_val) or cam_explicit_none
    if require_camera and cam_missing:
        issues.append(
            f"EXR '{target.name}' has empty/missing Camera metadata ('{cam_val or '<missing>'}'); "
            "confirm active scene.camera was bound during EXR render."
        )
    elif cam_explicit_none:
        warnings.append(
            f"EXR '{target.name}' has explicit empty Camera metadata ('{cam_val}'); "
            "confirm active scene.camera was bound during EXR render."
        )

    missing_layers: list[str] = []
    for req in expect_layers or []:
        r_low = req.strip().lower()
        if not r_low:
            continue
        if not any(r_low == dl or r_low in dl for dl in discovered_layers):
            missing_layers.append(req.strip())
    if missing_layers:
        issues.append(f"Missing expected EXR layers in '{target.name}': {missing_layers}")

    return {
        "ok": True,
        "passed": len(issues) == 0,
        "exr_path": str(target),
        "match_image": match_image_str,
        "expected_size": list(resolved_expected_size) if resolved_expected_size else None,
        "metadata": exr_metadata,
        "size_bytes": int(target.stat().st_size),
        "subimage_count": len(subimages),
        "subimages": subimages,
        "missing_layers": missing_layers,
        "issues": issues,
        "warnings": warnings,
    }


def stamp_multilayer_exr_metadata(
    exr_path: str | Path,
    *,
    camera_name: str,
    render_time: str | None = None,
    frame: int | None = None,
    color_interop_id: str | None = None,
) -> dict[str, Any]:
    """Stamp Camera / RenderTime / Frame metadata onto a single- or multi-part OpenEXR 2.0 via OpenImageIO.

    Fixes Blender 5.x `CompositorNodeOutputFile` emitting `Camera: <none>` while preserving every
    32-bit/16-bit subimage layer losslessly using OpenImageIO's multipart `AppendSubimage` API.
    """
    import os as _os

    target = Path(exr_path).expanduser().resolve()
    if not target.is_file():
        return {"ok": False, "exr_path": str(target), "error": f"EXR file not found: {target}"}

    try:
        import OpenImageIO as oiio  # type: ignore[import-not-found]
    except Exception as exc:
        return {"ok": False, "exr_path": str(target), "error": f"OpenImageIO unavailable: {exc}"}

    inp = oiio.ImageInput.open(str(target))
    if inp is None:
        return {"ok": False, "exr_path": str(target), "error": f"Failed to open EXR: {oiio.geterror()}"}

    specs: list[Any] = []
    pixels: list[Any] = []
    try:
        s = 0
        while inp.seek_subimage(s, 0):
            sp = oiio.ImageSpec(inp.spec())
            sp.attribute("Camera", str(camera_name))
            if render_time:
                sp.attribute("RenderTime", str(render_time))
            if frame is not None:
                sp.attribute("Frame", int(frame))
            if color_interop_id:
                sp.attribute("colorInteropID", str(color_interop_id))
            arr = inp.read_image(sp.format)
            if arr is None:
                return {"ok": False, "exr_path": str(target), "error": f"Failed reading subimage {s}"}
            specs.append(sp)
            pixels.append(arr)
            s += 1
    finally:
        inp.close()

    if not specs:
        return {"ok": False, "exr_path": str(target), "error": "EXR contained 0 subimages"}

    tmp_path = target.with_name(f".{target.stem}.stamp.{_os.getpid()}.exr")
    out = oiio.ImageOutput.create(str(tmp_path))
    if out is None:
        return {"ok": False, "exr_path": str(target), "error": f"OIIO ImageOutput.create failed: {oiio.geterror()}"}

    try:
        if len(specs) > 1:
            ok_open = out.open(str(tmp_path), tuple(specs))
            if not ok_open:
                raise RuntimeError(f"OIIO multipart open failed: {out.geterror()}")
            for idx, (sp, arr) in enumerate(zip(specs, pixels)):
                if idx > 0:
                    if not out.open(str(tmp_path), sp, "AppendSubimage"):
                        raise RuntimeError(f"OIIO AppendSubimage {idx} failed: {out.geterror()}")
                if not out.write_image(arr):
                    raise RuntimeError(f"OIIO write_image subimage {idx} failed: {out.geterror()}")
        else:
            if not out.open(str(tmp_path), specs[0]):
                raise RuntimeError(f"OIIO open failed: {out.geterror()}")
            if not out.write_image(pixels[0]):
                raise RuntimeError(f"OIIO write_image failed: {out.geterror()}")
    except Exception as exc:
        out.close()
        tmp_path.unlink(missing_ok=True)
        return {"ok": False, "exr_path": str(target), "error": str(exc)}
    out.close()
    _os.replace(tmp_path, target)

    return {
        "ok": True,
        "exr_path": str(target),
        "subimage_count": len(specs),
        "camera": str(camera_name),
        "render_time": render_time,
        "frame": frame,
    }


_SURFACE_MU_LIMITS: dict[str, tuple[float, float]] = {
    "wet_asphalt": (0.80, 0.85),
    "dry_asphalt": (1.25, 0.0),
    "hydroplane_water": (0.55, 1.0),
    "gravel_dirt": (0.70, 0.1),
    "snow_ice": (0.40, 0.35),
}


def audit_dynamics_telemetry(
    dynamics_path: str | Path,
    *,
    surface: str | None = None,
    mu_max: float | None = None,
    audio_cue_sheet: str | Path | None = None,
    max_unloaded_pitch_hold_s: float = 0.25,
    max_flat_pitch_clamp_s: float = 0.50,
    min_cam_dist_delta_m: float = 0.15,
) -> dict[str, Any]:
    """Zero-token physical & perceptual dynamics gate (`o3d audit --dynamics`).

    Enforces four hard invariants learned from high-speed 3D action shots (generalizable to
    vehicles, aircraft, characters, and moving dynamic bodies):
      1. `FRICTION_ENVELOPE`: Longitudinal acceleration |a_long| must respect surface friction μ_eff * g.
      2. `BODY_ODE_COUPLING`: Pitch/secondary tilt must be ODE-driven by actual acceleration, never
         stuck unloaded (|a_long| < 0.08g with |pitch| > 1.2 deg) or flat-clamped with zero rebound.
      3. `CAMERA_INERTIAL_LAG`: Chase/tracking cameras during heavy braking/acceleration (|a| >= 0.5g,
         |Δv| >= 6 m/s) must show measurable relative distance swing (|Δcam_dist| >= min_cam_dist_delta_m)
         rather than rigid velocity locking.
      4. `SURFACE_AUDIO_MATCH`: Optional cross-check ensuring wet surfaces (wetness > 0.4) do not
         schedule dry-asphalt high-Q rubber screech cues in audio_cue_sheet.json.
    """
    import json as _json
    import math as _math

    dyn_p = Path(dynamics_path).expanduser().resolve()
    if not dyn_p.is_file():
        return {
            "ok": False,
            "passed": False,
            "dynamics_path": str(dyn_p),
            "issues": [f"Dynamics telemetry file not found: {dyn_p}"],
            "warnings": [],
        }

    raw = _json.loads(dyn_p.read_text(encoding="utf-8-sig"))
    meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
    frames = raw.get("frames") if isinstance(raw.get("frames"), list) else []
    if len(frames) < 4:
        return {
            "ok": False,
            "passed": False,
            "dynamics_path": str(dyn_p),
            "issues": [f"Dynamics telemetry requires at least 4 frames (got {len(frames)})."],
            "warnings": [],
        }

    fps = float(meta.get("fps") or 24.0)
    surf_key = str(surface or meta.get("surface_class") or "").strip().lower()
    default_mu, default_wet = _SURFACE_MU_LIMITS.get(surf_key, (1.25, 0.0))
    eff_mu = float(mu_max if mu_max is not None else meta.get("mu_max", default_mu))
    wetness = float(meta.get("surface_wetness", default_wet))
    friction_override = bool(meta.get("friction_override"))

    speeds: list[float] = []
    pitches_deg: list[float] = []
    cam_dists: list[float | None] = []
    for fr in frames:
        v = fr.get("speed_ms")
        if v is None and fr.get("speed_kmh") is not None:
            v = float(fr["speed_kmh"]) / 3.6
        if v is None:
            vel = fr.get("car_vel") or fr.get("vel")
            if isinstance(vel, (list, tuple)) and len(vel) >= 2:
                v = _math.sqrt(sum(float(c) ** 2 for c in vel))
            else:
                v = 0.0
        speeds.append(float(v))

        if fr.get("pitch_deg") is not None:
            p_deg = float(fr["pitch_deg"])
        elif fr.get("car_pitch") is not None:
            p_deg = _math.degrees(float(fr["car_pitch"]))
        else:
            p_deg = 0.0
        pitches_deg.append(p_deg)

        pos = fr.get("car_pos") or fr.get("pos")
        cam = fr.get("camera") if isinstance(fr.get("camera"), dict) else None
        cpos = cam.get("pos") if cam else None
        if isinstance(pos, (list, tuple)) and isinstance(cpos, (list, tuple)) and len(pos) >= 3 and len(cpos) >= 3:
            cam_dists.append(_math.dist([float(x) for x in pos[:3]], [float(x) for x in cpos[:3]]))
        else:
            cam_dists.append(None)

    accel_g = [0.0] + [((speeds[i] - speeds[i - 1]) * fps) / 9.81 for i in range(1, len(speeds))]
    peak_decel_g = round(abs(min(accel_g)), 3)
    peak_accel_g = round(max(accel_g), 3)
    peak_long_g = round(max(abs(a) for a in accel_g), 3)

    issues: list[str] = []
    warnings: list[str] = []
    gates: dict[str, dict[str, Any]] = {}

    # 1. FRICTION_ENVELOPE
    mu_limit_with_tol = eff_mu + 0.08
    friction_ok = friction_override or (peak_long_g <= mu_limit_with_tol)
    gates["FRICTION_ENVELOPE"] = {
        "passed": friction_ok,
        "surface_class": surf_key or "unspecified",
        "mu_max": round(eff_mu, 3),
        "peak_long_g": peak_long_g,
        "peak_decel_g": peak_decel_g,
        "peak_accel_g": peak_accel_g,
        "friction_override": friction_override,
    }
    if not friction_ok:
        issues.append(
            f"[FRICTION_ENVELOPE] Peak longitudinal acceleration {peak_long_g:.2f}G exceeds "
            f"surface friction envelope μ={eff_mu:.2f} (+0.08G tol) for '{surf_key or 'default'}'. "
            "Use a real physics solver (Houdini Bullet / PyChrono / Genesis) or clamp acceleration to physical tire traction."
        )

    # 2. BODY_ODE_COUPLING (unloaded pitch hold & flat-clamped plateau detector)
    max_unloaded_run = 0
    cur_unloaded = 0
    for a, p_deg in zip(accel_g, pitches_deg):
        if abs(a) < 0.08 and abs(p_deg) > 1.2:
            cur_unloaded += 1
            max_unloaded_run = max(max_unloaded_run, cur_unloaded)
        else:
            cur_unloaded = 0
    unloaded_hold_s = round(max_unloaded_run / max(1.0, fps), 3)

    max_flat_run = 0
    cur_flat = 0
    for i in range(1, len(pitches_deg)):
        if abs(pitches_deg[i]) > 0.8 and abs(pitches_deg[i] - pitches_deg[i - 1]) < 0.015:
            cur_flat += 1
            max_flat_run = max(max_flat_run, cur_flat)
        else:
            cur_flat = 0
    flat_clamp_s = round(max_flat_run / max(1.0, fps), 3)

    ode_ok = (unloaded_hold_s <= max_unloaded_pitch_hold_s) and (flat_clamp_s <= max_flat_pitch_clamp_s)
    gates["BODY_ODE_COUPLING"] = {
        "passed": ode_ok,
        "unloaded_pitch_hold_s": unloaded_hold_s,
        "max_unloaded_pitch_hold_s": max_unloaded_pitch_hold_s,
        "flat_pitch_clamp_s": flat_clamp_s,
        "max_flat_pitch_clamp_s": max_flat_pitch_clamp_s,
    }
    if not ode_ok:
        issues.append(
            f"[BODY_ODE_COUPLING] Non-physical chassis pitch detected (unloaded_hold={unloaded_hold_s:.2f}s, "
            f"flat_clamp={flat_clamp_s:.2f}s). Drive pitch/roll via a 2nd-order sprung-mass ODE from actual a_long/a_lat "
            "or a real physics engine (PyChrono / Houdini Bullet / Genesis) instead of direct pedal clamping."
        )

    # 3. CAMERA_INERTIAL_LAG (anti-velocity-lock during braking/accel events)
    braking_windows: list[dict[str, Any]] = []
    i = 1
    while i < len(accel_g):
        if abs(accel_g[i]) >= 0.45:
            j = i
            while j < len(accel_g) and abs(accel_g[j]) >= 0.25:
                j += 1
            dv = abs(speeds[j - 1] - speeds[max(0, i - 1)])
            if dv >= 5.5:
                d_slice = [d for d in cam_dists[max(0, i - 1) : j] if d is not None]
                d_delta = round(max(d_slice) - min(d_slice), 4) if len(d_slice) >= 2 else None
                peak_rel_rate = (
                    round(max(abs(d_slice[k] - d_slice[k - 1]) * fps for k in range(1, len(d_slice))), 3)
                    if len(d_slice) >= 2
                    else None
                )
                rel_ratio = round(peak_rel_rate / max(0.1, dv), 4) if peak_rel_rate is not None else None
                braking_windows.append(
                    {
                        "start_frame": i,
                        "end_frame": j,
                        "delta_v_ms": round(dv, 2),
                        "peak_g": round(max(abs(a) for a in accel_g[i:j]), 2),
                        "cam_dist_delta_m": d_delta,
                        "peak_rel_closing_ms": peak_rel_rate,
                        "rel_closing_ratio": rel_ratio,
                    }
                )
            i = j
        else:
            i += 1

    locked_windows = [
        w
        for w in braking_windows
        if w["cam_dist_delta_m"] is not None
        and (w["cam_dist_delta_m"] < min_cam_dist_delta_m or (w["rel_closing_ratio"] is not None and w["rel_closing_ratio"] < 0.08))
    ]
    cam_lag_ok = len(locked_windows) == 0
    gates["CAMERA_INERTIAL_LAG"] = {
        "passed": cam_lag_ok,
        "min_cam_dist_delta_m": min_cam_dist_delta_m,
        "dynamic_windows_checked": len(braking_windows),
        "locked_windows": locked_windows,
    }
    if not cam_lag_ok:
        w0 = locked_windows[0]
        issues.append(
            f"[CAMERA_INERTIAL_LAG] Chase camera is velocity-locked during heavy dynamics "
            f"(F{w0['start_frame']}..F{w0['end_frame']}, Δv={w0['delta_v_ms']} m/s @ {w0['peak_g']}G, "
            f"Δcam_dist={w0['cam_dist_delta_m']}m [min {min_cam_dist_delta_m}m], "
            f"rel_closing_ratio={w0.get('rel_closing_ratio')} [min 0.08]). "
            "Apply a 2nd-order inertial spring-damper follower to the chase camera so braking visually compresses distance."
        )

    # 4. SURFACE_AUDIO_MATCH (optional cross-check with audio_cue_sheet.json)
    surf_audio_ok = True
    mismatched_cues: list[str] = []
    if audio_cue_sheet:
        acp = Path(audio_cue_sheet).expanduser().resolve()
        if acp.is_file() and wetness > 0.4:
            ac_raw = _json.loads(acp.read_text(encoding="utf-8-sig"))
            for ev in ac_raw.get("foley_events") or []:
                blob = " ".join(
                    str(ev.get(k) or "") for k in ("id", "kind", "query", "name", "sample_path")
                ).lower()
                has_dry_skid = any(w in blob for w in ("skid", "screech", "squeal"))
                has_wet_qual = any(w in blob for w in ("wet", "hydroplane", "water", "rain", "splash", "puddle"))
                if has_dry_skid and not has_wet_qual:
                    mismatched_cues.append(str(ev.get("id") or ev.get("query") or "skid_cue"))
            if mismatched_cues:
                surf_audio_ok = False
                issues.append(
                    f"[SURFACE_AUDIO_MATCH] Dry-asphalt tire screech cue(s) {mismatched_cues} scheduled on wet surface "
                    f"(surface='{surf_key}', wetness={wetness:.2f}). Use `o3d audio v2a --surface wet_asphalt` "
                    "or replace with wet hydroplane scrub / water-sheet spray stems."
                )
    gates["SURFACE_AUDIO_MATCH"] = {
        "passed": surf_audio_ok,
        "wetness": round(wetness, 2),
        "mismatched_cues": mismatched_cues,
    }

    return {
        "ok": True,
        "passed": len(issues) == 0,
        "dynamics_path": str(dyn_p),
        "frames_analyzed": len(frames),
        "fps": fps,
        "gates": gates,
        "issues": issues,
        "warnings": warnings,
    }


def audit_sequence_exposure(
    frames_dir: str | Path,
    *,
    pattern: str = "*.png",
    max_black_ratio: float = 0.80,
    max_white_ratio: float = 0.04,
    max_luma_jump: float = 0.22,
    sample_stride: int = 1,
) -> dict[str, Any]:
    """Zero-token per-frame exposure / crushed-black / blowout / flicker histogram pre-flight across rendered PNGs."""
    src_dir = Path(frames_dir).expanduser().resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Frames directory not found: {src_dir}")
    all_imgs = sorted(p for p in src_dir.glob(pattern) if p.is_file())
    if not all_imgs:
        raise FileNotFoundError(f"No frames matching {pattern!r} in {src_dir}")
    stride = max(1, int(sample_stride))
    selected = all_imgs[::stride]

    per_frame: list[dict[str, Any]] = []
    crushed_frames: list[str] = []
    blown_frames: list[str] = []
    jump_frames: list[str] = []
    prev_mean: float | None = None

    for fp in selected:
        with Image.open(fp) as im:
            # Fast downscale to <=320px wide preserves exact histogram ratios at 20x speed
            w, h = im.size
            if w > 320:
                nh = max(16, int(round(h * 320.0 / w)))
                im = im.resize((320, nh), Image.Resampling.BILINEAR)
            arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
        luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        mean_l = float(np.mean(luma))
        p99_l = float(np.percentile(luma, 99))
        black_ratio = float(np.mean(luma < 0.03))
        white_ratio = float(np.mean(luma > 0.985))
        jump = abs(mean_l - prev_mean) if prev_mean is not None else 0.0
        prev_mean = mean_l

        if black_ratio > float(max_black_ratio):
            crushed_frames.append(fp.name)
        if white_ratio > float(max_white_ratio):
            blown_frames.append(fp.name)
        if jump > float(max_luma_jump):
            jump_frames.append(fp.name)

        per_frame.append(
            {
                "file": fp.name,
                "mean_luma": round(mean_l, 4),
                "p99_luma": round(p99_l, 4),
                "black_ratio": round(black_ratio, 4),
                "white_ratio": round(white_ratio, 4),
                "luma_jump": round(jump, 4),
            }
        )

    issues: list[str] = []
    warnings: list[str] = []
    if crushed_frames:
        issues.append(
            f"[EXPOSURE_CRUSHED_BLACK] {len(crushed_frames)}/{len(selected)} frames exceed {max_black_ratio*100:.0f}% "
            f"pitch-black pixels (e.g. {crushed_frames[:6]})."
        )
    if blown_frames:
        issues.append(
            f"[EXPOSURE_HIGHLIGHT_BLOWOUT] {len(blown_frames)}/{len(selected)} frames exceed {max_white_ratio*100:.1f}% "
            f"clipped white pixels (e.g. {blown_frames[:6]})."
        )
    if jump_frames:
        warnings.append(
            f"[EXPOSURE_LUMA_JUMP] {len(jump_frames)} frames show mean luma jump > {max_luma_jump:.2f}: {jump_frames[:6]}"
        )

    return {
        "ok": True,
        "passed": len(issues) == 0,
        "frames_dir": str(src_dir),
        "frames_checked": len(selected),
        "crushed_black_count": len(crushed_frames),
        "blown_highlight_count": len(blown_frames),
        "luma_jump_count": len(jump_frames),
        "worst_black_ratio": round(max(r["black_ratio"] for r in per_frame), 4),
        "worst_white_ratio": round(max(r["white_ratio"] for r in per_frame), 4),
        "min_mean_luma": round(min(r["mean_luma"] for r in per_frame), 4),
        "max_mean_luma": round(max(r["mean_luma"] for r in per_frame), 4),
        "issues": issues,
        "warnings": warnings,
        "per_frame": per_frame,
    }


def render_los_telemetry_plate(
    los_result: dict[str, Any],
    out_png: str | Path,
) -> str:
    """Render a zero-matplotlib 3-panel Timeline LOS, Screen Coverage & Framing engineering plate via Pillow."""
    from PIL import ImageDraw, ImageFont

    per_frame = list(los_result.get("per_frame") or [])
    metrics = dict(los_result.get("metrics") or {})
    w, h = 1440, 860
    canvas = Image.new("RGB", (w, h), (14, 17, 23))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    status_txt = "PASSED" if los_result.get("passed") else "FAILED"
    status_col = (72, 224, 145) if los_result.get("passed") else (255, 92, 92)
    draw.text(
        (24, 16),
        f"O3D TIMELINE RAYCAST LOS & FRAMING AUDIT [{status_txt}]  |  hero={metrics.get('hero_source','?')}  "
        f"|  frames={metrics.get('total_frames', len(per_frame))}  |  major_occ={metrics.get('major_occluded_frames',0)}  "
        f"|  out_of_frame={metrics.get('out_of_frame_frames',0)}",
        fill=status_col,
        font=font,
    )

    if not per_frame:
        dst = Path(out_png).expanduser().resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(str(dst))
        return str(dst)

    n = len(per_frame)

    def _draw_box(x0: int, y0: int, x1: int, y1: int, title: str) -> None:
        draw.rectangle([x0, y0, x1, y1], fill=(22, 26, 35), outline=(60, 72, 92), width=1)
        draw.text((x0 + 10, y0 + 8), title, fill=(212, 224, 240), font=font)

    # Panel 1: Solid Occlusion Probe Count (0..5) across timeline
    p1 = (24, 52, w - 24, 270)
    _draw_box(*p1, "1. SOLID-MESH RAYCAST OCCLUSION (probes blocked out of 5; red >= 3 = HARD FAIL)")
    gx0, gy0, gx1, gy1 = p1[0] + 44, p1[1] + 34, p1[2] - 20, p1[3] - 24
    # Threshold line at 3/5
    y_thr = gy1 - int((3.0 / 5.0) * (gy1 - gy0))
    draw.line([(gx0, y_thr), (gx1, y_thr)], fill=(230, 80, 80), width=1)
    for idx, row in enumerate(per_frame):
        x = gx0 + int(idx * (gx1 - gx0) / max(1, n - 1))
        occ = int(row.get("occluded_probes", 0))
        y_top = gy1 - int((occ / 5.0) * (gy1 - gy0))
        col = (245, 78, 78) if occ >= 3 else ((240, 190, 72) if occ >= 1 else (70, 200, 145))
        draw.line([(x, gy1), (x, y_top)], fill=col, width=max(1, (gx1 - gx0) // max(1, n)))

    # Panel 2: Hero Screen Coverage % & Camera Distance
    p2 = (24, 290, w - 24, 540)
    _draw_box(*p2, "2. HERO SCREEN COVERAGE % (cyan) & CAMERA DISTANCE m (amber)")
    gx0, gy0, gx1, gy1 = p2[0] + 44, p2[1] + 34, p2[2] - 20, p2[3] - 24
    max_cov = max(25.0, max(float(r.get("screen_coverage_pct", 0.0)) for r in per_frame))
    max_dist = max(10.0, max(float(r.get("cam_dist_m", 1.0)) for r in per_frame))
    cov_pts: list[tuple[int, int]] = []
    dist_pts: list[tuple[int, int]] = []
    for idx, row in enumerate(per_frame):
        x = gx0 + int(idx * (gx1 - gx0) / max(1, n - 1))
        yc = gy1 - int((float(row.get("screen_coverage_pct", 0.0)) / max_cov) * (gy1 - gy0))
        yd = gy1 - int((float(row.get("cam_dist_m", 0.0)) / max_dist) * (gy1 - gy0))
        cov_pts.append((x, yc))
        dist_pts.append((x, yd))
    if len(cov_pts) >= 2:
        draw.line(cov_pts, fill=(85, 220, 255), width=2)
        draw.line(dist_pts, fill=(245, 185, 78), width=2)

    # Panel 3: Viewport Framing Scatter (Rule of Thirds Grid)
    p3 = (24, 560, w - 24, h - 24)
    _draw_box(*p3, "3. HERO VIEWPORT FRAMING TRAJECTORY (NDC X/Y with Rule-of-Thirds Grid; green=in-frame, red=out)")
    vx0, vy0, vx1, vy1 = p3[0] + 220, p3[1] + 34, p3[2] - 220, p3[3] - 20
    draw.rectangle([vx0, vy0, vx1, vy1], outline=(110, 130, 160), width=2)
    for frac in (1.0 / 3.0, 2.0 / 3.0):
        tx = vx0 + int(frac * (vx1 - vx0))
        ty = vy0 + int(frac * (vy1 - vy0))
        draw.line([(tx, vy0), (tx, vy1)], fill=(55, 68, 88), width=1)
        draw.line([(vx0, ty), (vx1, ty)], fill=(55, 68, 88), width=1)
    for row in per_frame:
        nx, ny = row.get("center_ndc") or [0.5, 0.5]
        px = vx0 + int(max(-0.15, min(1.15, float(nx))) * (vx1 - vx0))
        py = vy1 - int(max(-0.15, min(1.15, float(ny))) * (vy1 - vy0))
        col = (72, 224, 145) if row.get("in_frame") else (255, 82, 82)
        draw.ellipse([px - 2, py - 2, px + 2, py + 2], fill=col)

    dst = Path(out_png).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(dst))
    return str(dst)
