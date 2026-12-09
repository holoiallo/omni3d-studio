"""CLI subcommand registration for `o3d audio`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from o3d.audio.sfx_library import (
    ROOM_REVERB_PRESETS,
    extract_duration_from_prompt,
    plan_audio_cues,
    search_external_sfx,
)
from o3d.audio.spatial_foley import (
    inspect_audio_stem,
    load_events_json,
    measure_lufs,
    mux_audio_video,
    render_cue_sheet,
    synthesize_soundscape,
)
from o3d.audio.v2a import (
    SURFACE_ACOUSTIC_PROFILES,
    discover_v2a_backends,
    generate_v2a_audio,
)
from o3d.audit.checks import audit_audio_deliverable

try:
    import soundfile as sf  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional [audio] extra
    sf = None  # type: ignore[assignment]


def _cmd_search(args: argparse.Namespace) -> int:
    query = " ".join(args.query).strip()
    res = search_external_sfx(
        query,
        role=args.role,
        provider=args.provider,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Found {res['count']} external CC0 SFX clip(s) for {query!r} (role={res['role']}):")
        for item in res["items"]:
            dur = (item.get("extra") or {}).get("duration_s")
            dur_s = f" {dur}s" if dur else ""
            print(
                f"  - [{item['provider']}] {item['name']} (id={item['id']}, license={item['license']}{dur_s})"
            )
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    prompt = " ".join(args.prompt).strip()
    shots = None
    if args.spec:
        sp = Path(args.spec).expanduser().resolve()
        if sp.is_file():
            sdata = json.loads(sp.read_text(encoding="utf-8-sig"))
            shots = sdata.get("shots")
            proj_raw = sdata.get("project")
            proj_dict = proj_raw if isinstance(proj_raw, dict) else {}
            if not prompt:
                prompt = str(
                    proj_dict.get("prompt")
                    or sdata.get("prompt")
                    or sdata.get("title")
                    or (proj_raw if isinstance(proj_raw, str) else "")
                )
            if args.duration is None:
                rp = sdata.get("render_profile") if isinstance(sdata.get("render_profile"), dict) else {}
                tl = sdata.get("timeline") if isinstance(sdata.get("timeline"), dict) else {}
                dur_val = rp.get("duration_s") or tl.get("duration_sec") or tl.get("duration_s")
                if dur_val is not None:
                    args.duration = float(dur_val)
                else:
                    args.duration = 12.0
            if not args.domain:
                args.domain = str(proj_dict.get("domain") or sdata.get("domain") or "") or None
    if args.duration is not None:
        dur = float(args.duration)
    else:
        parsed_dur = extract_duration_from_prompt(prompt)
        dur = float(parsed_dur) if parsed_dur is not None else 12.0
    sheet = plan_audio_cues(
        prompt,
        duration_s=dur,
        domain=args.domain,
        preset=args.preset,
        shots=shots,
        target_lufs=args.target_lufs,
    )
    if args.out:
        out_p = Path(args.out).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sheet["saved_to"] = str(out_p)
    if args.json:
        print(json.dumps(sheet, indent=2, ensure_ascii=False))
    else:
        print(
            f"Planned audio cue sheet: {len(sheet['ambience_beds'])} ambience bed(s), "
            f"{len(sheet['foley_events'])} 3D foley cue(s), reverb={sheet['room_reverb']['preset']}"
        )
        if sheet.get("saved_to"):
            print(f"  Saved to: {sheet['saved_to']}")
    return 0


def _cmd_mix(args: argparse.Namespace) -> int:
    extra_events = load_events_json(args.events) if args.events else None
    result = render_cue_sheet(
        args.cue_sheet,
        args.out,
        resolve_hub=not bool(args.no_resolve),
        allow_network=not bool(args.offline),
        target_lufs=args.target_lufs,
        seed=args.seed,
        ir_path=args.ir,
        manifest_out=args.manifest,
        extra_events=extra_events,
        allow_synthetic_fallback=not bool(getattr(args, "strict_real", False)),
    )
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            f"Mixed {result['wav_path']} ({result['duration_s']}s, {result['measured_lufs']} LUFS, "
            f"peak {result['peak_dbfs']} dBFS, real_sfx={result['real_samples_used']} "
            f"({result['real_sample_ratio'] * 100:.0f}%))"
        )
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    target = Path(args.path).expanduser().resolve()
    audio_exts = {".wav", ".mp3", ".ogg", ".flac", ".aif", ".aiff"}
    files = (
        sorted(p for p in target.iterdir() if p.is_file() and p.suffix.lower() in audio_exts)
        if target.is_dir()
        else [target]
    )
    items = [inspect_audio_stem(p) for p in files]
    payload = {"ok": all(it.get("ok") for it in items) and len(items) > 0, "count": len(items), "stems": items}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for it in items:
            if not it.get("ok"):
                print(f"  [ERR] {it.get('path')}: {it.get('error')}")
            else:
                fl = f" FLAGS={it['flags']}" if it["flags"] else " CLEAN"
                print(
                    f"  {it['name']:36s} | {it['duration_s']:5.2f}s | centroid={it['spectral_centroid_hz']:6.0f}Hz | "
                    f"low={it['low_freq_rumble_ratio']:.2f} | spike2s={it['early_2s_spike_db']:+5.1f}dB |{fl}"
                )
    return 0 if payload["ok"] else 1


def _cmd_render(args: argparse.Namespace) -> int:
    extra_events = load_events_json(args.events) if args.events else None
    if args.cue_sheet:
        result = render_cue_sheet(
            args.cue_sheet,
            args.out,
            resolve_hub=not bool(args.synthetic_only),
            allow_network=not bool(args.offline),
            target_lufs=args.target_lufs,
            seed=args.seed,
            ir_path=args.ir,
            extra_events=extra_events,
        )
    else:
        result = synthesize_soundscape(
            args.out,
            preset=args.preset,
            duration_s=args.duration,
            events=extra_events,
            target_lufs=args.target_lufs,
            seed=args.seed,
            prompt=args.prompt,
            use_hub_sfx=not bool(args.synthetic_only),
            room_reverb=args.reverb,
            allow_network=not bool(args.offline),
        )
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            f"Mastered {result['wav_path']} ({result['duration_s']}s, "
            f"{result['measured_lufs']} LUFS, peak {result['peak_dbfs']} dBFS, "
            f"real_sfx={result.get('real_samples_used', 0)})"
        )
    return 0


def _cmd_mux(args: argparse.Namespace) -> int:
    result = mux_audio_video(args.video, args.audio, args.out)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"Muxed {result['output_mp4']} ({result['size_bytes']} bytes)")
    return 0


def _cmd_measure(args: argparse.Namespace) -> int:
    data, sr = sf.read(str(Path(args.wav).expanduser().resolve()), always_2d=True)
    lufs = measure_lufs(data, sr=sr)
    payload = {
        "ok": True,
        "wav": str(Path(args.wav).expanduser().resolve()),
        "sample_rate": sr,
        "channels": data.shape[1],
        "duration_s": round(data.shape[0] / sr, 3),
        "integrated_lufs": round(lufs, 2),
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"{payload['wav']}: {payload['integrated_lufs']} LUFS ({payload['duration_s']}s @ {sr}Hz)")
    return 0


def _cmd_v2a(args: argparse.Namespace) -> int:
    if getattr(args, "list_backends", False):
        res = discover_v2a_backends()
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"V2A backends (recommended={res['recommended'] or 'none'}):")
            for bid, info in res["backends"].items():
                mark = "READY" if info["installed"] else "not_installed"
                print(f"  - {bid:14s} [{mark:13s}] {info['name']} ({info['license']}, >= {info['vram_min_gb']} GB VRAM)")
        return 0

    if not args.video or not args.out:
        print("Error: --video and --out are required unless using --list-backends.", file=sys.stderr)
        return 2

    res = generate_v2a_audio(
        args.video,
        args.out,
        prompt=args.prompt or "",
        surface=args.surface,
        negative_prompt=args.negative_prompt,
        backend=args.backend,
        target_lufs=args.target_lufs,
        manifest_out=args.manifest,
        custom_cmd=args.cmd,
        dry_run=bool(args.dry_run),
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        tag = "DRY-RUN" if res.get("dry_run") else "GENERATED"
        print(
            f"[o3d audio v2a] {tag} backend={res['backend']} surface={res['surface_class']} "
            f"out={res['out_wav']}"
        )
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    res = audit_audio_deliverable(
        args.media,
        manifest_path=args.manifest,
        require_real_sfx=not bool(args.allow_synthetic),
        target_lufs=args.target_lufs,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        status = "PASSED" if res.get("passed") else "FAILED"
        print(
            f"[o3d audio audit] {status} — {res.get('media_path')} "
            f"(lufs={res.get('integrated_lufs')}, peak={res.get('peak_dbfs')}, "
            f"real_sfx={res.get('manifest', {}).get('real_samples_used', 0)})"
        )
        for iss in res.get("issues") or []:
            print(f"  [FAIL] {iss}", file=sys.stderr)
    return 0 if res.get("passed") else 1


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "audio",
        help="External CC0 SFX search, 3D spatial Foley mixing, convolution reverb & -14.0 LUFS mastering",
    )
    sub = parser.add_subparsers(dest="audio_cmd", metavar="<action>")

    p_search = sub.add_parser("search", help="Search external free CC0 SFX libraries (Openverse Freesound CC0 / CC0-SFX Pack)")
    p_search.add_argument("query", nargs="+", help="Bilingual CN/EN SFX search terms")
    p_search.add_argument("--role", choices=("any", "foley", "ambience"), default="any")
    p_search.add_argument("--provider", default=None, help="openverse_audio|cc0_sfx|audio|local")
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument("--json", action="store_true")
    p_search.set_defaults(func=_cmd_search)

    p_plan = sub.add_parser("plan", help="Generate a 3D spatial CC0 SFX & ambience cue sheet from a scene prompt or spec.json")
    p_plan.add_argument("prompt", nargs="*", help="Scene/action description (CN or EN)")
    p_plan.add_argument("--spec", default=None, help="Optional director spec.json to extract shots, duration, and prompt")
    p_plan.add_argument("--duration", type=float, default=None, help="Duration in seconds (default 12.0 or from spec)")
    p_plan.add_argument("--domain", default=None, help="Optional domain D1-D7")
    p_plan.add_argument("--preset", default=None, help="Optional fallback preset")
    p_plan.add_argument("--target-lufs", type=float, default=-14.0)
    p_plan.add_argument("--out", "-o", default=None, help="Output audio_cue_sheet.json path")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=_cmd_plan)

    p_mix = sub.add_parser("mix", help="Resolve external free CC0 SFX stems, mix 3D spatial Foley + convolution reverb, and master to -14 LUFS")
    p_mix.add_argument("--cue-sheet", required=True, help="Input audio_cue_sheet.json path")
    p_mix.add_argument("--out", required=True, help="Output mastered 48kHz 24-bit WAV path")
    p_mix.add_argument("--events", default=None, help="Optional extra spatial events JSON")
    p_mix.add_argument("--ir", default=None, help="Optional custom room Impulse Response WAV path")
    p_mix.add_argument("--manifest", default=None, help="Optional output audio_manifest.json path")
    p_mix.add_argument("--target-lufs", type=float, default=None)
    p_mix.add_argument("--seed", type=int, default=None)
    p_mix.add_argument("--offline", action="store_true", help="Use local mounts & HubCache only without network fetch")
    p_mix.add_argument("--no-resolve", action="store_true", help="Skip Hub resolution and use sample_path fields as-is")
    p_mix.add_argument("--strict-real", action="store_true", help="Fail loudly if zero real audio samples resolve")
    p_mix.add_argument("--json", action="store_true")
    p_mix.set_defaults(func=_cmd_mix)

    p_ins = sub.add_parser("inspect", help="Acoustic pre-mix triage on an audio file or folder (centroid, rumble, early spikes)")
    p_ins.add_argument("path", help="Audio file (.wav/.mp3/.ogg/.flac) or directory of candidate stems")
    p_ins.add_argument("--json", action="store_true")
    p_ins.set_defaults(func=_cmd_inspect)

    p_ren = sub.add_parser("render", help="Render mastered 48kHz 24-bit spatial audio WAV (auto-fetches CC0 SFX by default)")
    p_ren.add_argument("--preset", default="d1_watch", help="d1_watch|d2_ruins|d4_mech_drop|d5_mograph|d6_cad|d7_showroom")
    p_ren.add_argument("--prompt", default=None, help="Optional scene brief to auto-plan & fetch matching external CC0 SFX")
    p_ren.add_argument("--cue-sheet", default=None, help="Optional audio_cue_sheet.json to mix instead of preset")
    p_ren.add_argument("--reverb", default=None, help=f"Room reverb preset ({'|'.join(ROOM_REVERB_PRESETS)})")
    p_ren.add_argument("--ir", default=None, help="Optional custom room Impulse Response WAV path")
    p_ren.add_argument("--duration", type=float, default=4.0, help="Duration in seconds")
    p_ren.add_argument("--events", default=None, help="Optional JSON file of 3D spatial Foley events")
    p_ren.add_argument("--target-lufs", type=float, default=-14.0, help="Target integrated loudness (default -14.0)")
    p_ren.add_argument("--seed", type=int, default=42)
    p_ren.add_argument("--offline", action="store_true", help="Restrict Hub resolution to local mounts & cache")
    p_ren.add_argument("--synthetic-only", action="store_true", help="Disable external CC0 SFX fetch (for offline tests only)")
    p_ren.add_argument("--out", required=True, help="Output WAV path")
    p_ren.add_argument("--json", action="store_true")
    p_ren.set_defaults(func=_cmd_render)

    p_mux = sub.add_parser("mux", help="Mux video MP4 and mastered WAV into final MP4")
    p_mux.add_argument("--video", required=True)
    p_mux.add_argument("--audio", required=True)
    p_mux.add_argument("--out", required=True)
    p_mux.add_argument("--json", action="store_true")
    p_mux.set_defaults(func=_cmd_mux)

    p_m = sub.add_parser("measure", help="Measure integrated LUFS of a WAV file")
    p_m.add_argument("wav")
    p_m.add_argument("--json", action="store_true")
    p_m.set_defaults(func=_cmd_measure)

    p_v2a = sub.add_parser(
        "v2a",
        help="Frame-synchronized Video-to-Audio (AI Foley: ThinkSound / MMAudio V2 / HunyuanVideo-Foley) + -14 LUFS mastering",
    )
    p_v2a.add_argument("--list-backends", action="store_true", help="List available local/configured V2A engines")
    p_v2a.add_argument("--video", default=None, help="Input silent rendered MP4/MOV video")
    p_v2a.add_argument("--out", default=None, help="Output mastered 48kHz 24-bit WAV path")
    p_v2a.add_argument("--prompt", default="", help="Scene acoustic description (augmented automatically by --surface)")
    p_v2a.add_argument(
        "--surface",
        default=None,
        choices=sorted(SURFACE_ACOUSTIC_PROFILES.keys()),
        help="Physical contact surface class for automatic acoustic & negative-prompt guardrails",
    )
    p_v2a.add_argument("--negative-prompt", default=None, help="Additional acoustic exclusions")
    p_v2a.add_argument("--backend", default="auto", choices=("auto", "thinksound", "mmaudio_v2", "hunyuan_foley", "custom_cmd"))
    p_v2a.add_argument("--cmd", default=None, help="Optional custom V2A command template ({video}, {out}, {prompt}, {negative_prompt})")
    p_v2a.add_argument("--manifest", default=None, help="Optional output audio_manifest.json path")
    p_v2a.add_argument("--target-lufs", type=float, default=-14.0)
    p_v2a.add_argument("--dry-run", action="store_true", help="Resolve backend and surface-grounded prompts without executing")
    p_v2a.add_argument("--json", action="store_true")
    p_v2a.set_defaults(func=_cmd_v2a)

    p_aud = sub.add_parser("audit", help="Audit WAV or MP4 for non-silent audio track, -14 LUFS compliance & real CC0 SFX provenance")
    p_aud.add_argument("media", help="Path to mastered WAV or final MP4/MOV video")
    p_aud.add_argument("--manifest", default=None, help="Optional audio_manifest.json path")
    p_aud.add_argument("--target-lufs", type=float, default=-14.0)
    p_aud.add_argument("--allow-synthetic", action="store_true", help="Do not fail on synthetic-only tracks")
    p_aud.add_argument("--json", action="store_true")
    p_aud.set_defaults(func=_cmd_audit)

    def _cmd_bgm(args: argparse.Namespace) -> int:
        from o3d.audio.bgm import generate_acestep_bgm

        res = generate_acestep_bgm(
            args.prompt,
            args.out,
            duration_s=args.duration,
            bpm=args.bpm,
            lyrics=args.lyrics,
            offload_to_cpu=not args.no_offload,
            seed=args.seed,
            dry_run=bool(args.dry_run),
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    def _cmd_beat_align(args: argparse.Namespace) -> int:
        from o3d.audio.bgm import align_events_to_bpm, detect_bgm_drop_and_beats

        if args.analyze_wav:
            res = detect_bgm_drop_and_beats(args.analyze_wav, bpm_hint=args.bpm)
        else:
            ev_list = [float(x) for x in args.events.split(",") if x.strip()]
            res = align_events_to_bpm(
                ev_list,
                float(args.bpm) if args.bpm is not None else 80.0,
                beat_offset_s=args.offset,
                subdivision=args.subdivision,
                max_shift_s=args.max_shift,
                lead_ms=args.lead_ms,
            )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    p_bgm = sub.add_parser("bgm", help="On-demand local original BGM synthesis via ACE-Step-1.5 (with transformers compat patches)")
    p_bgm.add_argument("prompt", help="Musical style/mood caption")
    p_bgm.add_argument("--out", required=True, help="Output WAV path")
    p_bgm.add_argument("--duration", type=float, default=30.0)
    p_bgm.add_argument("--bpm", type=int, default=None)
    p_bgm.add_argument("--lyrics", default="[Instrumental]")
    p_bgm.add_argument("--no-offload", action="store_true")
    p_bgm.add_argument("--seed", type=int, default=42)
    p_bgm.add_argument("--dry-run", action="store_true")
    p_bgm.add_argument("--json", action="store_true")
    p_bgm.set_defaults(func=_cmd_bgm)

    p_ba = sub.add_parser("beat-align", help="Snap SFX/footstep/cut timestamps to a BPM beat grid or detect BGM drop")
    p_ba.add_argument("--events", default="", help="Comma-separated event times in seconds (e.g. '0.4,1.15,1.9')")
    p_ba.add_argument("--bpm", type=float, default=None, help="Target BPM (auto-estimated when --analyze-wav is used without --bpm)")
    p_ba.add_argument("--offset", type=float, default=0.0)
    p_ba.add_argument("--subdivision", type=float, default=1.0)
    p_ba.add_argument("--max-shift", type=float, default=0.35)
    p_ba.add_argument("--lead-ms", type=float, default=0.0)
    p_ba.add_argument("--analyze-wav", default=None, help="Optional BGM WAV to detect drop time and BPM")
    p_ba.add_argument("--json", action="store_true")
    p_ba.set_defaults(func=_cmd_beat_align)

    return parser
