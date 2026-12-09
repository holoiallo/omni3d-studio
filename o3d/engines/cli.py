"""CLI subcommands `o3d engines` and `o3d route`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from o3d.engines.coords import convert_mesh_axes
from o3d.engines.orchestrator import produce_artwork
from o3d.engines.planner import plan_production
from o3d.engines.recipes import list_expert_recipes, run_expert_recipe
from o3d.engines.registry import probe_all_engines, run_engine_smoke_tests
from o3d.engines.router import enrich_prompt_to_brief, route_task
from o3d.engines.runners import (
    EngineRunError,
    exec_engine_script,
    run_after_effects_job,
    run_brush_train,
    run_godot_validate,
    run_houdini_job,
    run_houdini_pyro_to_cycles,
    run_hunyuan3d_shape,
    run_mitsuba_render,
    run_mujoco_sim,
    run_photo_to_pbr,
    run_pycolmap_sfm,
    run_pymeshlab_process,
    run_unreal_job,
    run_vdb_cycles_render,
)


def _emit(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))


def _cmd_engines_status(args: argparse.Namespace) -> int:
    smoke_res = None
    if getattr(args, "smoke", False):
        smoke_res = run_engine_smoke_tests(force=bool(getattr(args, "smoke_force", False)))
    engines = probe_all_engines(use_smoke_cache=True)
    ready = [eid for eid, info in engines.items() if info.get("installed") and info.get("usable", True)]
    smoke_failed = [eid for eid, info in engines.items() if info.get("status") == "smoke_failed"]
    missing = [eid for eid, info in engines.items() if not info.get("installed")]
    payload = {
        "ok": True,
        "ready_count": len(ready),
        "total_count": len(engines),
        "ready_engines": ready,
        "smoke_failed_engines": smoke_failed,
        "missing_engines": missing,
        "smoke_run": smoke_res,
        "engines": engines,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Omni3D Multi-Engine Status ({len(ready)}/{len(engines)} usable, {len(smoke_failed)} smoke_failed):")
        for eid, info in engines.items():
            if info.get("status") == "smoke_failed":
                tag = "SMOKE_FAILED"
            elif info.get("installed"):
                sm = info.get("smoke_status", "unverified")
                tag = "READY (VERIFIED)" if sm == "passed" else "READY"
            else:
                tag = info.get("status", "MISSING").upper()
            lic = f" [{info['license_tier']}]" if info.get("license_tier") else ""
            path = info.get("path") or info.get("hython_path") or info.get("python") or "-"
            print(f"  [{tag:31s}] {eid:15s}{lic} ({info['category']:14s}) domains={','.join(info['domains'])} -> {path}")
    return 0


def _cmd_route(args: argparse.Namespace) -> int:
    res = route_task(
        args.prompt,
        domain=args.domain,
        prefer_open_source=bool(args.prefer_open_source),
        vram_gb=args.vram_gb,
        out_json=args.out,
        tier=getattr(args, "tier", "pro"),
        enrich=bool(getattr(args, "enrich", False)),
    )
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        for line in res.get("user_summary_lines") or []:
            print(line)
        p = res.get("primary_engine") or {}
        fb = res.get("fallback_engine") or {}
        print(f"Domain: {res['domain']} | Tier: {res.get('tier', 'pro')} | Capabilities: {', '.join(res['required_capabilities'])}")
        print(f"Primary : {p.get('engine')} ({p.get('name')}) score={p.get('score')}")
        if fb:
            print(f"Fallback: {fb.get('engine')} ({fb.get('name')}) score={fb.get('score')}")
        if res.get("supporting_tools"):
            print("Support :", ", ".join(s["engine"] for s in res["supporting_tools"]))
        for w in res.get("smoke_warnings") or []:
            print(f"Smoke   : {w}")
        for ln in res.get("license_notes") or []:
            print(f"License : {ln}")
        if res.get("recommended_upgrade"):
            up = res["recommended_upgrade"]
            print(f"Upgrade : {up['engine']} ({up['status']}) -> {up['install_hint']}")
        if res.get("why_blender"):
            print(f"Note    : {res['why_blender']}")
    return 0 if res.get("ok") else 1


def _cmd_prompt(args: argparse.Namespace) -> int:
    res = enrich_prompt_to_brief(
        args.prompt,
        domain=args.domain,
        tier=getattr(args, "tier", "pro"),
        prefer_open_source=bool(getattr(args, "prefer_open_source", False)),
        vram_gb=getattr(args, "vram_gb", None),
    )
    if getattr(args, "out", None):
        out_p = Path(args.out).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        res["prompt_json"] = str(out_p)
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        for line in res.get("user_summary_lines") or []:
            print(line)
        print("Engine Division Table:")
        for row in res.get("engine_division_table") or []:
            print(f"  - [{row['tier_role']:10s}] {row['stage']:20s} -> {row['engine']:14s} ({row['fail_policy']})")
    return 0 if res.get("ok") else 1


def _cmd_run(args: argparse.Namespace) -> int:
    eng = args.engine
    try:
        if eng == "mitsuba":
            res = run_mitsuba_render(args.input, args.out, width=args.width, height=args.height, spp=args.spp)
        elif eng == "mujoco":
            res = run_mujoco_sim(args.input, args.out, steps=args.steps)
        elif eng == "pymeshlab":
            if not args.input:
                raise EngineRunError("--input mesh required for pymeshlab")
            res = run_pymeshlab_process(args.input, args.out, op=args.op or "clean_remesh", target_faces=args.target_faces)
        elif eng == "pbr":
            if not args.input:
                raise EngineRunError("--input image required for pbr")
            res = run_photo_to_pbr(args.input, args.out)
        elif eng == "godot":
            if not args.input:
                raise EngineRunError("--input .glb file required for godot")
            res = run_godot_validate(args.input)
        elif eng == "hunyuan3d":
            if not args.input:
                raise EngineRunError("--input image required for hunyuan3d")
            res = run_hunyuan3d_shape(
                args.input,
                args.out,
                steps=args.steps,
                octree_resolution=args.octree,
                remove_bg=not bool(args.no_remove_bg),
            )
        elif eng == "unreal":
            res = run_unreal_job(
                args.op or "probe",
                {
                    "input_path": args.input,
                    "out_dir": args.out,
                    "out_image": args.out,
                    "width": args.width,
                    "height": args.height,
                },
                uproject=args.uproject,
                render_offscreen=True if getattr(args, "render_offscreen", False) else None,
            )
        elif eng == "houdini":
            res = run_houdini_job(
                args.op or "probe",
                {
                    "input_mesh": args.input,
                    "out_vdb": args.out,
                    "out_mesh": args.out,
                    "out_usd": args.out,
                    "hero_frame": args.steps,
                    "end_frame": args.steps,
                },
            )
        elif eng == "after_effects":
            ae_params: dict[str, Any] = {
                "input_path": args.input,
                "out_path": args.out,
                "aep_path": getattr(args, "aep", None),
                "out_aep": getattr(args, "aep", None),
                "comp_name": getattr(args, "comp", None),
                "width": args.width,
                "height": args.height,
                "fps": getattr(args, "fps", 24),
                "title": getattr(args, "title", None),
                "hud_text": getattr(args, "hud", None),
                "audio_path": getattr(args, "audio", None),
                "mask_rgb_path": getattr(args, "mask_rgb", None),
                "depth_mist_path": getattr(args, "depth_mist", None),
                "ray_center": json.loads(args.ray_center) if getattr(args, "ray_center", None) else None,
                "start_frame": getattr(args, "start_frame", None),
                "end_frame": getattr(args, "end_frame", None),
            }
            res = run_after_effects_job(args.op or "probe", {k: v for k, v in ae_params.items() if v is not None})
        elif eng == "houdini_pyro_cycles":
            res = run_houdini_pyro_to_cycles(
                args.out,
                hero_frame=args.steps,
                width=args.width,
                height=args.height,
                samples=args.spp,
            )
        elif eng == "vdb_cycles":
            if not args.input:
                raise EngineRunError("--input .vdb required for vdb_cycles")
            res = run_vdb_cycles_render(args.input, args.out, width=args.width, height=args.height, samples=args.spp)
        elif eng == "pycolmap":
            if not args.input:
                raise EngineRunError("--input image directory required for pycolmap")
            res = run_pycolmap_sfm(args.input, args.out)
        elif eng == "brush":
            if not args.input:
                raise EngineRunError("--input dataset directory required for brush")
            res = run_brush_train(args.input, args.out, total_steps=args.steps)
        else:
            raise EngineRunError(f"Unsupported engine '{eng}'")
    except Exception as exc:
        err = {"ok": False, "engine": eng, "error": str(exc)}
        if getattr(args, "json", False):
            print(json.dumps(err, indent=2, ensure_ascii=False))
        else:
            print(f"Error [{eng}]: {exc}", file=sys.stderr)
        return 1

    _emit(res, getattr(args, "json", False))
    return 0


def _cmd_exec(args: argparse.Namespace) -> int:
    try:
        if getattr(args, "params_file", None):
            extra_params = json.loads(Path(args.params_file).read_text(encoding="utf-8-sig"))
        elif args.params:
            extra_params = json.loads(args.params)
        else:
            extra_params = {}
        res = exec_engine_script(
            args.engine,
            args.script,
            params=extra_params,
            uproject=args.uproject,
            render_offscreen=bool(args.render_offscreen),
            blend_path=getattr(args, "blend", None),
            silent_ecores=int(getattr(args, "silent_ecores", 4) or 0),
        )
    except Exception as exc:
        err = {"ok": False, "engine": args.engine, "error": str(exc)}
        _emit(err, getattr(args, "json", False))
        return 1
    _emit(res, getattr(args, "json", False))
    return 0 if res.get("ok") else 1


def _cmd_convert_axes(args: argparse.Namespace) -> int:
    try:
        res = convert_mesh_axes(args.input, args.out, src_engine=args.src_engine, dst_engine=args.dst_engine)
    except Exception as exc:
        _emit({"ok": False, "error": str(exc)}, getattr(args, "json", False))
        return 1
    _emit(res, getattr(args, "json", False))
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    try:
        res = plan_production(
            args.prompt,
            domain=args.domain,
            prefer_open_source=bool(args.prefer_open_source),
            vram_gb=args.vram_gb,
            out_json=args.out,
        )
    except Exception as exc:
        _emit({"ok": False, "error": str(exc)}, getattr(args, "json", False))
        return 1
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Omni3D Multi-Stage Production DAG ({res['stage_count']} stages | domain={res['primary_domain']}):")
        for idx, st in enumerate(res["stages"], 1):
            deps = f" <- [{', '.join(st['depends_on'])}]" if st["depends_on"] else ""
            print(f"  {idx}. [{st['engine']:14s}] {st['id']}: {st['stage']}{deps}")
            for h in st.get("coord_handoffs") or []:
                print(f"       ! Axis handoff: {h}")
    return 0


def _cmd_recipe(args: argparse.Namespace) -> int:
    action = getattr(args, "recipe_action", "list") or "list"
    if action == "list":
        items = list_expert_recipes()
        if getattr(args, "json", False):
            print(json.dumps({"ok": True, "recipes": items}, indent=2, ensure_ascii=False))
        else:
            for r in items:
                print(f"  - [{r['engine']:8s}] {r['id']} ({r['domain']}): {r['title']}")
        return 0
    try:
        extra_params = json.loads(args.params) if getattr(args, "params", None) else {}
        res = run_expert_recipe(args.recipe_id, out_dir=args.out, params=extra_params)
    except Exception as exc:
        _emit({"ok": False, "error": str(exc)}, getattr(args, "json", False))
        return 1
    _emit(res, getattr(args, "json", False))
    return 0 if res.get("ok") else 1


def _cmd_produce(args: argparse.Namespace) -> int:
    try:
        res = produce_artwork(
            args.prompt,
            out_dir=args.out,
            target_engine=args.target,
            input_image=args.input_image,
            input_mesh=args.input_mesh,
            width=args.width,
            height=args.height,
            samples=args.samples,
            prefer_open_source=bool(args.prefer_open_source),
        )
    except Exception as exc:
        _emit({"ok": False, "error": str(exc)}, getattr(args, "json", False))
        return 1
    _emit(res, getattr(args, "json", False))
    return 0 if res.get("ok") else 1


def register_engines_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("engines", help="Inspect and invoke non-Blender & multi-engine 3D backends")
    sub = parser.add_subparsers(dest="engines_cmd", metavar="<action>")

    p_stat = sub.add_parser("status", help="Show live availability and smoke-test status of all registered 3D engines")
    p_stat.add_argument("--smoke", action="store_true", help="Run lightweight headless smoke probes and cache results (24h TTL)")
    p_stat.add_argument("--smoke-force", action="store_true", help="Force re-running headless smoke probes even if cache is fresh")
    p_stat.add_argument("--json", action="store_true")
    p_stat.set_defaults(func=_cmd_engines_status)

    p_run = sub.add_parser("run", help="Run a specific non-Blender 3D engine headlessly")
    p_run.add_argument(
        "engine",
        choices=(
            "mitsuba",
            "mujoco",
            "pymeshlab",
            "pbr",
            "godot",
            "hunyuan3d",
            "unreal",
            "houdini",
            "after_effects",
            "houdini_pyro_cycles",
            "vdb_cycles",
            "pycolmap",
            "brush",
        ),
    )
    p_run.add_argument("--input", default=None, help="Input file or directory")
    p_run.add_argument("--out", default="out", help="Output file or directory")
    p_run.add_argument("--op", default=None, help="Engine sub-operation")
    p_run.add_argument("--width", type=int, default=1024)
    p_run.add_argument("--height", type=int, default=768)
    p_run.add_argument("--spp", type=int, default=64)
    p_run.add_argument("--steps", type=int, default=20)
    p_run.add_argument("--octree", type=int, default=256)
    p_run.add_argument("--no-remove-bg", action="store_true")
    p_run.add_argument("--target-faces", type=int, default=12000)
    p_run.add_argument("--target", default="Blender")
    p_run.add_argument("--size", type=int, default=1024)
    p_run.add_argument("--uproject", default=None)
    p_run.add_argument("--render-offscreen", action="store_true")
    p_run.add_argument("--aep", default=None, help="After Effects .aep project path (input for aerender or output for assemble_finishing)")
    p_run.add_argument("--comp", default=None, help="After Effects composition name")
    p_run.add_argument("--fps", type=float, default=24.0, help="Frame rate for After Effects finishing comp")
    p_run.add_argument("--title", default=None, help="Optional kinetic title text for After Effects finishing")
    p_run.add_argument("--hud", default=None, help="Optional cyberpunk/telemetry HUD text overlay for After Effects")
    p_run.add_argument("--audio", default=None, help="Optional master audio WAV path to embed in After Effects comp")
    p_run.add_argument("--mask-rgb", default=None, help="Optional MaskRGB PNG sequence first frame for AE multi-pass Satsuei")
    p_run.add_argument("--depth-mist", default=None, help="Optional 16-bit DepthMist PNG sequence first frame for AE atmospheric mist")
    p_run.add_argument("--ray-center", default=None, help="Optional JSON [x, y] off-screen center for AE CC Light Rays (e.g. '[2080, 1080]')")
    p_run.add_argument("--start-frame", type=int, default=None, help="Optional aerender start frame (-s)")
    p_run.add_argument("--end-frame", type=int, default=None, help="Optional aerender end frame (-e)")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_exec = sub.add_parser("exec", help="Execute a custom Agent-authored script inside Blender, Houdini, UE5, After Effects (.jsx), Godot, PyChrono, Genesis, libuipc, FlowHMR, ACE-Step, AI3D, Mitsuba, or MuJoCo")
    p_exec.add_argument("engine", choices=("blender", "houdini", "unreal", "after_effects", "godot", "pychrono", "genesis", "libuipc", "ai3d", "flowhmr", "ace_step", "mitsuba", "mujoco", "pymeshlab", "open3d", "build123d", "pycolmap"))
    p_exec.add_argument("--script", required=True, help="Path to custom .py, .jsx, or .gd script")
    p_exec.add_argument("--blend", default=None, help="Optional .blend file to open before running a Blender script")
    p_exec.add_argument("--silent-ecores", type=int, default=4, help="Efficiency-core thread pin for quiet queued Blender execution (default: 4)")
    p_exec.add_argument("--params", default=None, help="Optional JSON string passed to script via O3D_PARAMS")
    p_exec.add_argument("--params-file", default=None, help="Optional path to JSON file passed via O3D_PARAMS")
    p_exec.add_argument("--uproject", default=None, help="Optional UE5 .uproject path (auto-creates template if omitted)")
    p_exec.add_argument("--render-offscreen", action="store_true", help="Enable UE5 GPU offscreen rendering (disables -NullRHI)")
    p_exec.add_argument("--json", action="store_true")
    p_exec.set_defaults(func=_cmd_exec)

    p_conv = sub.add_parser("convert-axes", help="Convert mesh coordinate system and units between engines (e.g. houdini -> unreal)")
    p_conv.add_argument("--input", required=True)
    p_conv.add_argument("--out", required=True)
    p_conv.add_argument("--from", dest="src_engine", required=True)
    p_conv.add_argument("--to", dest="dst_engine", required=True)
    p_conv.add_argument("--json", action="store_true")
    p_conv.set_defaults(func=_cmd_convert_axes)

    p_plan = sub.add_parser("plan", help="Decompose a complex 3D brief into a validated multi-stage multi-engine DAG")
    p_plan.add_argument("prompt", help="Natural-language 3D production brief")
    p_plan.add_argument("--domain", default=None, choices=("D1", "D2", "D3", "D4", "D5", "D6", "D7"))
    p_plan.add_argument("--prefer-open-source", action="store_true")
    p_plan.add_argument("--vram-gb", type=float, default=None)
    p_plan.add_argument("--out", default=None, help="Optional path to write plan.json")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=_cmd_plan)

    p_rec = sub.add_parser("recipe", help="List and run built-in expert Houdini/UE5/Mitsuba script recipes")
    rec_sub = p_rec.add_subparsers(dest="recipe_action", metavar="<list|run>")
    p_rec_list = rec_sub.add_parser("list", help="List available expert recipes")
    p_rec_list.add_argument("--json", action="store_true")
    p_rec_list.set_defaults(func=_cmd_recipe)
    p_rec_run = rec_sub.add_parser("run", help="Run an expert recipe by ID")
    p_rec_run.add_argument("recipe_id")
    p_rec_run.add_argument("--out", required=True, help="Output directory")
    p_rec_run.add_argument("--params", default=None, help="Optional JSON overrides")
    p_rec_run.add_argument("--json", action="store_true")
    p_rec_run.set_defaults(func=_cmd_recipe)
    p_rec.set_defaults(func=_cmd_recipe)

    parser.set_defaults(func=_cmd_engines_status)
    return parser


def register_produce_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("produce", help="Autonomous end-to-end multi-engine artwork production pipeline")
    parser.add_argument("prompt", help="Natural-language 3D artwork brief")
    parser.add_argument("--out", required=True, help="Output directory for artwork, scene, audit, and CREDITS.md")
    parser.add_argument("--target", default="auto", choices=("auto", "blender", "unreal", "mitsuba"))
    parser.add_argument("--input-image", default=None, help="Optional concept image for Hunyuan3D-2mini hero generation")
    parser.add_argument("--input-mesh", default=None, help="Optional raw mesh for PyMeshLab cleanup + assembly")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--samples", type=int, default=48)
    parser.add_argument("--prefer-open-source", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(func=_cmd_produce)
    return parser


def register_route_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("route", help="Intelligently choose the best 3D engine(s) for a task by strengths")
    parser.add_argument("prompt", help="Natural-language 3D task description")
    parser.add_argument("--domain", default=None, choices=("D1", "D2", "D3", "D4", "D5", "D6", "D7"))
    parser.add_argument("--tier", default="pro", choices=("lite", "pro", "ultra"), help="Quota tier controlling craft/QA scope (default: pro)")
    parser.add_argument("--enrich", action="store_true", help="Run Layer-2 Prompt Enricher to emit 5-element engineering brief & division table")
    parser.add_argument("--prefer-open-source", action="store_true", help="Exclude proprietary engines (UE5/Houdini)")
    parser.add_argument("--vram-gb", type=float, default=None, help="Override detected GPU VRAM in GB")
    parser.add_argument("--out", default=None, help="Optional path to save auditable route.json")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(func=_cmd_route)
    return parser


def register_prompt_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("prompt", help="Expand a colloquial user prompt into a 5-element Engineering Brief & Engine Division Table")
    parser.add_argument("prompt", help="Colloquial natural-language 3D request")
    parser.add_argument("--domain", default=None, choices=("D1", "D2", "D3", "D4", "D5", "D6", "D7"))
    parser.add_argument("--tier", default="pro", choices=("lite", "pro", "ultra"), help="Quota tier (lite/pro/ultra)")
    parser.add_argument("--prefer-open-source", action="store_true")
    parser.add_argument("--vram-gb", type=float, default=None)
    parser.add_argument("--out", default=None, help="Optional path to save enriched prompt JSON")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(func=_cmd_prompt)
    return parser


register_cli = register_engines_cli
