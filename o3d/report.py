"""Verbatim Cross-DCC Technical Report & Asset Credits Generator (`o3d report`).

Reads persisted JSON manifests and audit receipts directly from a project's `work/` and
`deliverables/` directories to emit zero-drift Markdown documentation (eliminating manual
transcription discrepancies between receipts and reports per EP-07 / EP-09).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _load_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _summarize_audit_receipt(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized PASS/FAIL status, issue count, and key verbatim metrics from any o3d audit JSON."""
    passed = data.get("passed")
    issues: list[str] = []
    metrics: list[str] = []

    if "temporal_stability" in data and isinstance(data["temporal_stability"], dict):
        ts = data["temporal_stability"]
        passed = ts.get("passed", passed)
        issues = list(ts.get("issues") or [])
        metrics.append(f"frames={ts.get('frames_analyzed')}")
        metrics.append(f"chroma_mad={ts.get('mean_chroma_mad')}")
        metrics.append(f"firefly_pct={ts.get('mean_chromatic_firefly_pct')}%")
    elif "multilayer_exr" in data and isinstance(data["multilayer_exr"], dict):
        ex = data["multilayer_exr"]
        passed = ex.get("passed", passed)
        issues = list(ex.get("issues") or [])
        subs = ex.get("subimages") or []
        dims = f"{subs[0].get('width')}x{subs[0].get('height')}" if subs else "n/a"
        cam = (ex.get("metadata") or {}).get("Camera") or ex.get("camera")
        metrics.append(f"res={dims}")
        metrics.append(f"subimages={len(subs)}")
        if cam:
            metrics.append(f"Camera={cam}")
    elif "audio_quality" in data and isinstance(data["audio_quality"], dict):
        aq = data["audio_quality"]
        passed = aq.get("passed", passed)
        issues = list(aq.get("issues") or [])
        metrics.append(f"LUFS={aq.get('integrated_lufs')}")
        metrics.append(f"peak={aq.get('peak_dbfs')} dBFS")
        mf = aq.get("manifest") or {}
        if mf.get("found"):
            metrics.append(f"real_ratio={mf.get('real_sample_ratio')}")
    elif "pipeline_ssot" in data and isinstance(data["pipeline_ssot"], dict):
        ps = data["pipeline_ssot"]
        passed = ps.get("passed", passed)
        issues = list(ps.get("issues") or [])
        metrics.append(f"consumed={len(ps.get('consumed_upstream_artifacts') or [])}")
        metrics.append(f"unconsumed={len(ps.get('unconsumed_upstream_artifacts') or [])}")
        metrics.append(f"fallbacks={len(ps.get('fallback_disclosures') or [])}")
    elif "checks" in data and isinstance(data["checks"], dict):
        ch = data["checks"]
        opt = data.get("optical") or {}
        issues = [str(f.get("message") or f.get("check")) for f in (data.get("hard_failures") or [])]
        metrics.append(f"floating={(ch.get('floating_objects') or {}).get('count', 0)}")
        metrics.append(f"magenta={opt.get('optical_magenta_pixels', 0)}")
        if opt.get("agx_highlight_clipping_pct") is not None:
            metrics.append(f"agx_clip={opt.get('agx_highlight_clipping_pct')}%")

    return {
        "file": path.name,
        "path": str(path),
        "passed": bool(passed) if passed is not None else (len(issues) == 0),
        "issue_count": len(issues),
        "metrics": ", ".join(metrics) if metrics else "ok",
    }


def generate_technical_report(
    work_dir: str | Path,
    *,
    deliverables_dir: str | Path | None = None,
    title: str | None = None,
    out_report: str | Path | None = None,
    out_credits: str | Path | None = None,
) -> dict[str, Any]:
    """Generate a verbatim Markdown technical report (and optional CREDITS.md) from on-disk receipts."""
    wdir = Path(work_dir).expanduser().resolve()
    ddir = Path(deliverables_dir).expanduser().resolve() if deliverables_dir else (wdir.parent / "deliverables")
    proj_name = title or wdir.parent.name

    cad = _load_json_safe(wdir / "cad_manifest.json")
    hou = _load_json_safe(wdir / "houdini_sim_manifest.json")
    scene_stats = _load_json_safe(wdir / "scene_build_stats.json")
    anim_rec = _load_json_safe(wdir / "anim_render_receipt.json")

    # Prefer the freshest still render receipt (`render_all_receipt.json` or `render_stills_receipt.json`)
    still_candidates = [p for p in (wdir / "render_all_receipt.json", wdir / "render_stills_receipt.json") if p.is_file()]
    still_candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    still_rec = _load_json_safe(still_candidates[0]) if still_candidates else None

    ffp_files = sorted(wdir.glob("ffprobe*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    ffp = _load_json_safe(ffp_files[0]) if ffp_files else None

    audio_mf = _load_json_safe(ddir / "audio_manifest.json") or _load_json_safe(wdir / "audio_manifest.json")

    # Collect all persisted audit receipts
    audit_files = sorted(wdir.glob("audit_*.json"))
    blend_audit = wdir / "audit_blend_out" / "audit.json"
    if blend_audit.is_file():
        audit_files.append(blend_audit)
    audits = []
    fallback_disclosures: list[dict[str, Any]] = []
    for af in audit_files:
        adata = _load_json_safe(af)
        if adata is None:
            continue
        audits.append(_summarize_audit_receipt(af, adata))
        if isinstance(adata.get("pipeline_ssot"), dict):
            fallback_disclosures.extend(adata["pipeline_ssot"].get("fallback_disclosures") or [])

    lines: list[str] = [
        f"# Cross-DCC Technical Report — {proj_name}",
        "",
        f"> Generated verbatim by `o3d report` from persisted receipts under `{wdir}`.",
        "",
    ]

    if ffp and isinstance(ffp.get("format"), dict):
        fmt = ffp["format"]
        streams = ffp.get("streams") or []
        v_s = next((s for s in streams if s.get("codec_type") == "video"), {})
        a_s = next((s for s in streams if s.get("codec_type") == "audio"), {})
        lines.extend([
            "## 1. Delivered Media Telemetry (`ffprobe`)",
            "",
            f"- **Resolution & Frame Rate**: `{v_s.get('width')}x{v_s.get('height')}` @ `{v_s.get('r_frame_rate')}` fps (`{fmt.get('duration')} s`)",
            f"- **Video Stream**: `{v_s.get('codec_name')}` ({v_s.get('profile')}, level `{v_s.get('level')}`, `{v_s.get('pix_fmt')}`, `{int(v_s.get('bit_rate') or 0) / 1e6:.2f} Mbps`)",
            f"- **Audio Stream**: `{a_s.get('codec_name')}` (`{a_s.get('sample_rate')} Hz`, `{a_s.get('channels')} ch`, `{int(a_s.get('bit_rate') or 0) / 1e3:.1f} kbps`)" if a_s else "- **Audio Stream**: none",
            f"- **Container Size & Total Bitrate**: `{int(fmt.get('size') or 0):,} bytes` (`{int(fmt.get('bit_rate') or 0) / 1e6:.2f} Mbps`)",
            "",
        ])

    lines.extend(["## 2. Geometry, Physics & Render Telemetry", ""])
    if cad:
        lines.append(
            f"- **Parametric CAD (`cad_manifest.json`)**: `{cad.get('total_hero_parts')}` hero parts, "
            f"`{int(cad.get('total_hero_vertices') or 0):,}` vertices, `{int(cad.get('total_hero_faces') or 0):,}` faces, "
            f"`non_manifold = {cad.get('total_non_manifold')}`"
        )
    if hou:
        flip = hou.get("flip") or {}
        if flip:
            lines.append(
                f"- **Houdini FLIP (`houdini_sim_manifest.json`)**: `{flip.get('frames')}` frames, "
                f"`particlesep = {flip.get('particlesep_m')} m`, peak `{int(flip.get('peak_particles') or 0):,}` particles, "
                f"peak `{int(flip.get('peak_mesh_faces') or 0):,}` faces/frame, peak `|v| = {flip.get('peak_velocity_mps')} m/s`"
            )
        vel = hou.get("vellum") or {}
        if vel and vel.get("banners"):
            lines.append(f"- **Houdini Vellum**: `{len(vel['banners'])}` simulated cloth assets (`{vel.get('frames')}` frames)")
    if scene_stats:
        lines.append(
            f"- **Assembled Scene (`scene_build_stats.json`)**: `{scene_stats.get('mesh_objects')}` mesh objects, "
            f"`{int(scene_stats.get('total_vertices') or 0):,}` vertices, `{int(scene_stats.get('total_polygons') or 0):,}` polygons"
        )
    if anim_rec:
        lines.append(
            f"- **Animation Render (`anim_render_receipt.json`)**: `{anim_rec.get('total_frames')}` frames "
            f"(`{anim_rec.get('resolution')}`, `{anim_rec.get('samples')} spp`), avg **`{anim_rec.get('avg_frame_time_s')} s/frame`** "
            f"(`{anim_rec.get('min_frame_time_s')}–{anim_rec.get('max_frame_time_s')} s`), total `{anim_rec.get('total_elapsed_s')} s`, "
            f"Peak VRAM **`{anim_rec.get('peak_vram_mib')} MiB`**"
        )
    if still_rec:
        for k, v in still_rec.items():
            if isinstance(v, dict) and v.get("png"):
                lines.append(
                    f"- **Hero Still `{k}`**: `{Path(v['png']).name}` (`{v.get('width')}x{v.get('height')}`, "
                    f"`{v.get('samples')} spp`, `{v.get('render_time_s')} s`, Peak VRAM `{v.get('peak_vram_mib')} MiB`)"
                )
    lines.append("")

    if audits:
        lines.extend([
            "## 3. Persisted Hard Audit Receipts",
            "",
            "| Receipt | Status | Issues | Verbatim Metrics |",
            "| :--- | :---: | :---: | :--- |",
        ])
        for a in audits:
            st = "**PASS**" if a["passed"] else "FAIL/NOTE"
            lines.append(f"| `{a['file']}` | {st} | {a['issue_count']} | {a['metrics']} |")
        lines.append("")

    if fallback_disclosures:
        lines.extend(["## 4. Disclosed Supporting-Tool Fallbacks (EP-08)", ""])
        for fb in fallback_disclosures:
            lines.append(
                f"- **`{fb.get('engine')}`** (`{fb.get('tier_role')}`) -> `{fb.get('fallback_to')}`: {fb.get('fallback_reason')}"
            )
        lines.append("")

    report_md = "\n".join(lines).strip() + "\n"
    if out_report:
        rp = Path(out_report).expanduser().resolve()
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(report_md, encoding="utf-8")

    credits_written = None
    if out_credits and audio_mf:
        clines = [
            f"# Asset & Audio Provenance Credits — {proj_name}",
            "",
            "## Audio Stems (`audio_manifest.json`)",
            "",
            "| Role | Name | Provider | Author | License | Source |",
            "| :--- | :--- | :--- | :--- | :---: | :--- |",
        ]
        for src in audio_mf.get("credits") or audio_mf.get("sources") or []:
            if isinstance(src, dict):
                clines.append(
                    f"| {src.get('role', 'audio')} | `{src.get('name', src.get('id', ''))}` | "
                    f"{src.get('provider', 'hub')} | {src.get('author', 'Unknown')} | "
                    f"{src.get('license', 'CC0')} | {src.get('url', src.get('path', ''))} |"
                )
        clines.append("")
        cp = Path(out_credits).expanduser().resolve()
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text("\n".join(clines), encoding="utf-8")
        credits_written = str(cp)

    return {
        "ok": True,
        "report_path": str(Path(out_report).expanduser().resolve()) if out_report else None,
        "credits_path": credits_written,
        "audits_summarized": len(audits),
        "all_audits_passed": all(a["passed"] for a in audits) if audits else True,
        "audits": audits,
    }


def _cmd_report(args: argparse.Namespace) -> int:
    res = generate_technical_report(
        args.work,
        deliverables_dir=args.deliverables,
        title=args.title,
        out_report=args.out,
        out_credits=args.credits,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"Generated verbatim report -> {res['report_path']} "
            f"(audits={res['audits_summarized']}, all_passed={res['all_audits_passed']})"
        )
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "report",
        help="Generate verbatim Cross-DCC Markdown report & CREDITS.md from persisted JSON receipts",
    )
    p.add_argument("--work", required=True, help="Project work/ directory containing manifests and audit_*.json")
    p.add_argument("--deliverables", default=None, help="Optional deliverables/ directory (default: <work>/../deliverables)")
    p.add_argument("--title", default=None, help="Optional project display title")
    p.add_argument("--out", "-o", required=True, help="Output Markdown technical report path")
    p.add_argument("--credits", default=None, help="Optional output CREDITS.md path")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_report)
    return p
