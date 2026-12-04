"""CLI and orchestrator for `o3d audit` (Blender geometric/spatial audit + optical checks + 9-grid + 720p preview)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

from o3d.audit.checks import (
    analyze_aov_visibility,
    analyze_optical_passes,
    audit_audio_deliverable,
    audit_dynamics_telemetry,
    audit_multilayer_exr,
    audit_pipeline_integrity,
    audit_sequence_exposure,
    audit_sim_cache_integrity,
    audit_temporal_stability,
    evaluate_audit_report,
    render_los_telemetry_plate,
)
from o3d.audit.contact_sheet import build_contact_sheet, build_reference_comparison_sheet
from o3d.config import get_config
from o3d.core.blender_runner import BlenderJobError, run_blender_job
from o3d.director.render_cli import encode_frames_to_mp4


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def audit_scene(
    scene_path: str | Path,
    *,
    spec_path: str | Path | None = None,
    out_dir: str | Path | None = None,
    preview_frames: int = 24,
    blender_exe: str | Path | None = None,
    timeout: float = 600.0,
) -> dict[str, Any]:
    """Run full zero-token geometric, spatial, and optical hard audit on a `.blend` scene.

    IPC Contract with `bridges/blender/audit_scene.py` (`op="audit_scene"`):
      Input `job["scene_path"]`: absolute path to `.blend`
      Input `job["params"]`:
        - `spec_path`: optional absolute path to `spec.json`
        - `passes_dir`: absolute directory for the 8 static audit passes
        - `preview_frames_dir`: absolute directory for 720p preview sequence frames
        - `preview_frames`: int count of preview frames to render (e.g. 24; 0 skips preview frames)
        - `pass_resolution`: `[640, 360]`
        - `preview_resolution`: `[1280, 720]`
      Expected `result.json`:
        - `ok`: bool
        - `artifacts.passes`: dict mapping `top_ortho`, `front_ortho`, `right_ortho`,
          `beauty`, `clay`, `normal`, `depth`, `lighting` to PNG paths
        - `artifacts.preview_frames_dir`, `artifacts.preview_frames`: list of PNG paths
        - `metrics`: `floating_objects`, `interpenetrations`, `missing_textures_ff00ff`,
          `missing_image_files`, `subject_occlusion_ratio`, `non_manifold_fatal`,
          `non_manifold_objects`, `mesh_count`, `total_triangles`, `fps`
    """
    src_blend = Path(scene_path).expanduser().resolve()
    if not src_blend.is_file():
        raise FileNotFoundError(f"Scene .blend file not found: {src_blend}")

    spec_thresholds: dict[str, Any] | None = None
    resolved_spec: Path | None = None
    if spec_path:
        resolved_spec = Path(spec_path).expanduser().resolve()
        if not resolved_spec.is_file():
            raise FileNotFoundError(f"Spec file not found: {resolved_spec}")
        raw_spec = json.loads(resolved_spec.read_text(encoding="utf-8"))
        if isinstance(raw_spec, dict) and isinstance(raw_spec.get("audit_thresholds"), dict):
            spec_thresholds = raw_spec["audit_thresholds"]

    cfg = get_config(probe_blender=False)
    audit_bridge = cfg.repo_root / "bridges" / "blender" / "audit_scene.py"
    resolved_out = Path(out_dir).expanduser().resolve() if out_dir else (src_blend.parent / "audit_out")
    passes_dir = resolved_out / "passes"
    preview_frames_dir = resolved_out / "preview_frames"
    passes_dir.mkdir(parents=True, exist_ok=True)
    preview_frames_dir.mkdir(parents=True, exist_ok=True)

    params: dict[str, Any] = {
        "spec_path": str(resolved_spec) if resolved_spec else None,
        "passes_dir": str(passes_dir),
        "preview_frames_dir": str(preview_frames_dir),
        "preview_frames": max(0, int(preview_frames)),
        "pass_resolution": [640, 360],
        "preview_resolution": [1280, 720],
    }

    job_res = run_blender_job(
        audit_bridge,
        "audit_scene",
        params=params,
        scene_path=src_blend,
        output_dir=resolved_out / "audit_job",
        blender_exe=blender_exe,
        timeout=timeout,
        label="blender:audit_scene",
    )

    art = job_res.get("artifacts") or {}
    passes: dict[str, str | Path | None] = dict(art.get("passes") or {})
    # Auto-discover standard pass filenames in passes_dir if bridge omitted explicit mapping.
    for pass_name in (
        "top_ortho",
        "front_ortho",
        "right_ortho",
        "beauty",
        "clay",
        "normal",
        "depth",
        "lighting",
        "wireframe",
        "uv_checker",
    ):
        if not passes.get(pass_name):
            cand = passes_dir / f"{pass_name}.png"
            if cand.is_file():
                passes[pass_name] = str(cand)

    geometry_metrics = dict(job_res.get("metrics") or {})
    optical_metrics = analyze_optical_passes(passes)
    report = evaluate_audit_report(geometry_metrics, optical_metrics, thresholds=spec_thresholds)

    contact_sheet_path = build_contact_sheet(
        passes,
        resolved_out / "contact_sheet.png",
        title=f"OMNI3D AUDIT 9-GRID — {src_blend.name}",
        audit_report=report,
    )

    preview_frame_paths: list[Path] = []
    if isinstance(art.get("preview_frames"), list) and art["preview_frames"]:
        preview_frame_paths = [Path(p) for p in art["preview_frames"] if Path(p).is_file()]
    if not preview_frame_paths:
        preview_frame_paths = sorted(preview_frames_dir.glob("*.png"))

    fps = int(geometry_metrics.get("fps", 24))
    mp4_info: dict[str, Any] = {"ok": False, "mp4_path": None}
    if preview_frame_paths:
        mp4_info = encode_frames_to_mp4(
            preview_frame_paths,
            resolved_out / "preview_720p.mp4",
            fps=fps,
            scale=(1280, 720),
            crf=20,
        )

    final_payload: dict[str, Any] = {
        "ok": True,
        "passed": bool(report["passed"]),
        "scene_blend": str(src_blend),
        "spec_path": str(resolved_spec) if resolved_spec else None,
        "artifacts": {
            "out_dir": str(resolved_out),
            "audit_json": str(resolved_out / "audit.json"),
            "contact_sheet": str(contact_sheet_path),
            "preview_720p_mp4": mp4_info.get("mp4_path"),
            "passes": {k: str(v) for k, v in passes.items() if v},
        },
        "preview_mp4": mp4_info,
        **report,
    }
    _atomic_write_json(resolved_out / "audit.json", final_payload)
    return final_payload


def audit_timeline_los(
    scene_path: str | Path,
    *,
    hero_name: str | None = None,
    frames: list[int] | None = None,
    frame_start: int | None = None,
    frame_end: int | None = None,
    frame_step: int = 1,
    ignore_patterns: list[str] | None = None,
    max_major_occluded: int = 0,
    max_out_of_frame: int = 0,
    plate_out: str | Path | None = None,
    out_json: str | Path | None = None,
    blender_exe: str | Path | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Run full-timeline solid-mesh BVH raycast LOS & viewport framing audit (pure CPU, 0% GPU)."""
    src_blend = Path(scene_path).expanduser().resolve()
    if not src_blend.is_file():
        raise FileNotFoundError(f"Scene .blend file not found: {src_blend}")

    cfg = get_config(probe_blender=False)
    bridge = cfg.repo_root / "bridges" / "blender" / "audit_timeline_los.py"
    params: dict[str, Any] = {
        "hero_name": hero_name,
        "frames": frames,
        "frame_start": frame_start,
        "frame_end": frame_end,
        "frame_step": max(1, int(frame_step)),
        "ignore_patterns": list(ignore_patterns or []),
        "max_major_occluded": int(max_major_occluded),
        "max_out_of_frame": int(max_out_of_frame),
    }
    res = run_blender_job(
        bridge,
        "audit_timeline_los",
        params=params,
        scene_path=src_blend,
        output_dir=src_blend.parent / "_o3d_los_audit_job",
        blender_exe=blender_exe,
        timeout=timeout,
        label="blender:audit_timeline_los",
    )
    res["scene_blend"] = str(src_blend)
    if plate_out:
        res["telemetry_plate"] = render_los_telemetry_plate(res, plate_out)
    if out_json:
        jp = _atomic_write_json(Path(out_json).expanduser().resolve(), res)
        res["receipt_path"] = str(jp)
    return res


def _cmd_audit(args: argparse.Namespace) -> int:
    # Standalone Gate-V Reference Comparison mode (no Blender launch needed)
    if getattr(args, "compare_ref", None) and getattr(args, "render_img", None):
        try:
            out_cmp = args.out or str(Path(args.render_img).with_name("ref_vs_render_compare.png"))
            res = build_reference_comparison_sheet(args.compare_ref, args.render_img, out_cmp)
        except Exception as exc:
            if args.json:
                print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, indent=2))
            else:
                print(f"Error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"[o3d audit compare] {res['out_path']}  deltas={res['deltas']}")
        return 0

    # Standalone Timeline Raycast LOS Pre-Flight mode (pure CPU BVH across all frames)
    if getattr(args, "los", False):
        if not args.scene_blend:
            print("Error: --los requires a scene_blend .blend file.", file=sys.stderr)
            return 2
        try:
            from o3d.director.render_cli import parse_frame_spec

            los_frames = parse_frame_spec(args.los_frames) if getattr(args, "los_frames", None) else None
            ignore_pats = [x.strip() for x in (getattr(args, "los_ignore", None) or "").split(",") if x.strip()]
            res = audit_timeline_los(
                args.scene_blend,
                hero_name=getattr(args, "hero", None),
                frames=los_frames,
                frame_step=int(getattr(args, "los_step", 1) or 1),
                ignore_patterns=ignore_pats,
                plate_out=getattr(args, "los_plate", None),
                out_json=getattr(args, "out_json", None),
                blender_exe=args.blender,
                timeout=args.timeout,
            )
        except Exception as exc:
            if args.json:
                print(json.dumps({"ok": False, "passed": False, "error": type(exc).__name__, "message": str(exc)}, indent=2))
            else:
                print(f"Error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            m = res.get("metrics") or {}
            print(
                f"[o3d audit --los] {'PASSED' if res.get('passed') else 'FAILED'} — "
                f"frames={m.get('total_frames')} major_occ={m.get('major_occluded_frames')} "
                f"out_of_frame={m.get('out_of_frame_frames')} ({m.get('elapsed_s')}s)"
            )
        return 0 if res.get("passed") else 1

    # Standalone VFX Cache / SSOT / Audio / Temporal / EXR / Exposure Integrity mode (zero-token pure Python)
    if not args.scene_blend and (
        getattr(args, "sim_cache_dir", None)
        or getattr(args, "texture_dir", None)
        or getattr(args, "usd", None)
        or getattr(args, "mtlx", None)
        or getattr(args, "route_json", None)
        or getattr(args, "planned_engines", None)
        or getattr(args, "artifact_manifest", None)
        or getattr(args, "aov_dir", None)
        or getattr(args, "audio", None)
        or getattr(args, "temporal", None)
        or getattr(args, "exr", None)
        or getattr(args, "dynamics", None)
        or getattr(args, "exposure_dir", None)
    ):
        report: dict[str, Any] = {"ok": True}
        if args.aov_dir:
            adir = Path(args.aov_dir).expanduser().resolve()
            aov_map = {p.stem: str(p) for p in sorted(adir.glob("*.png"))} if adir.is_dir() else {}
            expected = [x.strip() for x in (args.expect_aov or "").split(",") if x.strip()]
            report["aov_visibility"] = analyze_aov_visibility(aov_map, expected_non_empty=expected)
        if args.sim_cache_dir:
            report["sim_cache"] = audit_sim_cache_integrity(args.sim_cache_dir, pattern=args.cache_pattern)
        if (
            args.texture_dir
            or args.usd
            or args.mtlx
            or getattr(args, "route_json", None)
            or getattr(args, "planned_engines", None)
            or getattr(args, "artifact_manifest", None)
        ):
            raw_scripts = getattr(args, "scene_scripts", None) or []
            if isinstance(raw_scripts, str):
                raw_scripts = [raw_scripts]
            scripts = [s.strip() for chunk in raw_scripts for s in str(chunk).split(",") if s.strip()]
            planned = [e.strip() for e in (getattr(args, "planned_engines", None) or "").split(",") if e.strip()]
            report["pipeline_ssot"] = audit_pipeline_integrity(
                texture_dir=args.texture_dir,
                scene_scripts=scripts,
                usd_path=args.usd,
                mtlx_path=args.mtlx,
                route_json=getattr(args, "route_json", None),
                planned_engines=planned or None,
                artifact_manifest=getattr(args, "artifact_manifest", None),
            )
        if getattr(args, "audio", None):
            report["audio_quality"] = audit_audio_deliverable(
                args.audio,
                manifest_path=getattr(args, "audio_manifest", None),
                require_real_sfx=not bool(getattr(args, "allow_synthetic", False)),
            )
        if getattr(args, "temporal", None):
            report["temporal_stability"] = audit_temporal_stability(args.temporal)
        if getattr(args, "exr", None):
            exp_layers = [x.strip() for x in (getattr(args, "expect_layers", None) or "").split(",") if x.strip()]
            report["multilayer_exr"] = audit_multilayer_exr(
                args.exr,
                expect_layers=exp_layers or None,
                match_image=getattr(args, "match_image", None),
                require_camera=bool(getattr(args, "require_camera", False)),
            )
        if getattr(args, "dynamics", None):
            report["dynamics_physics"] = audit_dynamics_telemetry(
                args.dynamics,
                surface=getattr(args, "surface", None),
                mu_max=getattr(args, "mu_max", None),
                audio_cue_sheet=getattr(args, "cue_sheet", None),
            )
        if getattr(args, "exposure_dir", None):
            report["sequence_exposure"] = audit_sequence_exposure(
                args.exposure_dir,
                max_black_ratio=float(getattr(args, "max_black_ratio", 0.80)),
                max_white_ratio=float(getattr(args, "max_white_ratio", 0.04)),
            )
        checks = [v for v in report.values() if isinstance(v, dict) and "passed" in v]
        report["passed"] = all(bool(c["passed"]) for c in checks) if checks else True
        if getattr(args, "out_json", None):
            out_jp = _atomic_write_json(Path(args.out_json).expanduser().resolve(), report)
            report["receipt_path"] = str(out_jp)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print(f"[o3d audit verify] {'PASSED' if report['passed'] else 'FAILED'}")
            if "audio_quality" in report:
                aq = report["audio_quality"]
                print(
                    f"  audio: lufs={aq.get('integrated_lufs')} peak={aq.get('peak_dbfs')} "
                    f"real_sfx={aq.get('manifest', {}).get('real_samples_used', 0)}"
                )
                for iss in aq.get("issues") or []:
                    print(f"  [AUDIO FAIL] {iss}", file=sys.stderr)
        return 0 if report["passed"] else 1

    if not args.scene_blend:
        print(
            "Error: scene_blend is required unless using --compare-ref, --audio, or --sim-cache-dir/--aov-dir/--usd.",
            file=sys.stderr,
        )
        return 2

    try:
        res = audit_scene(
            args.scene_blend,
            spec_path=args.spec,
            out_dir=args.out,
            preview_frames=args.preview_frames,
            blender_exe=args.blender,
            timeout=args.timeout,
        )
    except (FileNotFoundError, ValueError, BlenderJobError, OSError) as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "passed": False,
                        "error": type(exc).__name__,
                        "message": str(exc),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        status = "PASSED" if res["passed"] else "FAILED"
        print(f"[o3d audit] {status} — {res['scene_blend']}")
        print(f"  audit.json:        {res['artifacts']['audit_json']}")
        print(f"  contact_sheet.png: {res['artifacts']['contact_sheet']}")
        if res["artifacts"].get("preview_720p_mp4"):
            print(f"  preview_720p.mp4:  {res['artifacts']['preview_720p_mp4']}")
        for fail in res.get("hard_failures") or []:
            print(f"  [HARD FAIL] {fail['check']}: {fail['message']}", file=sys.stderr)

    return 0 if res.get("passed") is True else 1


def register_cli(subparsers: Any) -> Any:
    """Register `o3d audit` subcommand parser."""
    parser = subparsers.add_parser(
        "audit",
        help="Run zero-token geometric, spatial, AOV, SSOT, and Reference-Critic hard checks",
    )
    parser.add_argument("scene_blend", nargs="?", default=None, help="Path to input .blend scene file")
    parser.add_argument("--spec", default=None, help="Optional spec.json for domain thresholds and spatial graph")
    parser.add_argument("--out", default=None, help="Output directory (or output PNG path for --compare-ref)")
    parser.add_argument(
        "--preview-frames",
        type=int,
        default=24,
        help="Number of 720p preview frames to render for preview_720p.mp4 (default: 24, 0 to skip)",
    )
    parser.add_argument("--compare-ref", default=None, help="2D Style Frame anchor image path (pairs with --render-img)")
    parser.add_argument(
        "--render-img",
        "--compare-render",
        dest="render_img",
        default=None,
        help="3D rendered keyframe image path (pairs with --compare-ref)",
    )
    parser.add_argument("--aov-dir", default=None, help="Directory of exported AOV PNG passes for visibility audit")
    parser.add_argument("--expect-aov", default=None, help="Comma-separated AOV pass stems required to be non-empty")
    parser.add_argument("--sim-cache-dir", default=None, help="Simulation cache dir (.vdb/.obj) for duplicate/0-face audit")
    parser.add_argument("--cache-pattern", default="*.vdb", help="Glob pattern inside --sim-cache-dir (default: *.vdb)")
    parser.add_argument("--texture-dir", default=None, help="Texture/UDIM directory for orphan-texture SSOT check")
    parser.add_argument("--scene-scripts", action="append", default=None, help="Scene assembly script(s) for SSOT check (comma-separated or repeatable)")
    parser.add_argument("--out-json", default=None, help="Optional path to persist a clean UTF-8 audit receipt JSON (for independent o3d-supervisor verification)")
    parser.add_argument("--usd", default=None, help="Master .usda file for SSOT camera/asset check")
    parser.add_argument("--mtlx", default=None, help="MaterialX .mtlx file for texture-binding check")
    parser.add_argument("--route-json", default=None, help="Saved route.json from `o3d route --out` for planned-engine audit")
    parser.add_argument("--planned-engines", default=None, help="Comma-separated planned upstream engines expected in --artifact-manifest")
    parser.add_argument("--artifact-manifest", default=None, help="Upstream artifact & fallback disclosure manifest JSON for consumption audit")
    parser.add_argument("--audio", default=None, help="Rendered WAV or MP4/MOV file for -14 LUFS & real CC0 SFX audit")
    parser.add_argument("--audio-manifest", default=None, help="Optional audio_manifest.json path for SFX provenance check")
    parser.add_argument("--allow-synthetic", action="store_true", help="Allow synthetic-only audio without real external CC0 SFX")
    parser.add_argument("--temporal", default=None, help="Directory of consecutive PNG frames or MP4/MOV for temporal chromatic flicker audit")
    parser.add_argument("--exr", default=None, help="Single-part or multi-part OpenEXR file to audit via OpenImageIO")
    parser.add_argument("--expect-layers", default=None, help="Comma-separated layer names required inside --exr (e.g. Beauty,Specular,Transmission,Z-Depth)")
    parser.add_argument("--match-image", default=None, help="Paired beauty PNG/JPG whose (width, height) MUST match every subimage inside --exr")
    parser.add_argument("--require-camera", action="store_true", help="Hard-fail --exr audit if Camera binary metadata is missing or '<none>'")
    parser.add_argument("--dynamics", default=None, help="dynamics.json telemetry file for FRICTION_ENVELOPE, BODY_ODE_COUPLING, CAMERA_INERTIAL_LAG & SURFACE_AUDIO_MATCH audit")
    parser.add_argument("--surface", default=None, help="Physical surface class for --dynamics (wet_asphalt|dry_asphalt|hydroplane_water|gravel_dirt|snow_ice)")
    parser.add_argument("--mu-max", type=float, default=None, help="Optional explicit friction coefficient upper bound override for --dynamics")
    parser.add_argument("--cue-sheet", default=None, help="Optional audio_cue_sheet.json for cross-modal surface/audio validation with --dynamics")
    parser.add_argument("--los", action="store_true", help="Run full-timeline solid-mesh BVH raycast LOS & viewport framing pre-flight on scene_blend")
    parser.add_argument("--hero", default=None, help="Hero object/collection name or substring for --los (auto-detected if omitted)")
    parser.add_argument("--los-frames", default=None, help="Optional explicit frame spec for --los (e.g. '1-576', '1-240:2')")
    parser.add_argument("--los-step", type=int, default=1, help="Frame stride for --los when --los-frames is omitted (default: 1)")
    parser.add_argument("--los-ignore", default=None, help="Comma-separated extra mesh name substrings to ignore as non-solid occluders")
    parser.add_argument("--los-plate", default=None, help="Optional PNG path to render 3-panel Timeline LOS & Framing telemetry plate")
    parser.add_argument("--exposure-dir", default=None, help="Directory of rendered PNG frames for crushed-black / highlight blowout / luma jump pre-flight")
    parser.add_argument("--max-black-ratio", type=float, default=0.80, help="Max allowed pitch-black pixel ratio for --exposure-dir (default: 0.80)")
    parser.add_argument("--max-white-ratio", type=float, default=0.04, help="Max allowed clipped-white pixel ratio for --exposure-dir (default: 0.04)")
    parser.add_argument("--blender", default=None, help="Explicit Blender executable path override")
    parser.add_argument("--timeout", type=float, default=600.0, help="Blender audit timeout in seconds (default: 600)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    parser.set_defaults(func=_cmd_audit)
    return parser
