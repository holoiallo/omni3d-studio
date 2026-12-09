"""Modular declarative CLI dispatcher for Omni3D Studio (`o3d`)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib
import importlib.util
import json
import sys
from typing import Any, Callable

from o3d import __version__


def _ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr to UTF-8 so Chinese/Unicode JSON never crashes on cp1252 Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


@dataclass(frozen=True, slots=True)
class SubcommandSpec:
    name: str
    candidates: tuple[str, ...]
    milestone: str
    help: str


SUBCOMMANDS: dict[str, SubcommandSpec] = {
    "doctor": SubcommandSpec("doctor", ("o3d.doctor:register_cli",), "M0", "Check hardware, Blender, remote nodes, and dependencies"),
    "engines": SubcommandSpec("engines", ("o3d.engines.cli:register_engines_cli",), "M0", "Inspect and invoke non-Blender & multi-engine 3D backends"),
    "route": SubcommandSpec("route", ("o3d.engines.cli:register_route_cli",), "M0", "Intelligently select optimal 3D engine(s) for a task by strengths"),
    "prompt": SubcommandSpec("prompt", ("o3d.engines.cli:register_prompt_cli",), "M0", "Expand colloquial requests into a 5-element Engineering Brief & engine table"),
    "setup": SubcommandSpec("setup", ("o3d.setup_cmd:register_cli",), "M0", "Provision Python venv, wheels, and portable tools"),
    "hub": SubcommandSpec("hub", ("o3d.hub.cli:register_cli",), "M0", "Search, fetch, cache, and mount 3D/material/VDB/BVH assets"),
    "install": SubcommandSpec("install", ("o3d.installers.cli:register_cli",), "M0", "Install Omni3D Studio across AI agent harnesses"),
    "director": SubcommandSpec("director", ("o3d.director.cli:register_cli", "o3d.director:register_cli"), "M1", "Compile intent into scene spec, OTIO cuts, and spatial graph"),
    "build": SubcommandSpec("build", ("o3d.build.cli:register_cli", "o3d.director.build_cli:register_cli"), "M1", "Build Blender scenes from compiled specs"),
    "audit": SubcommandSpec("audit", ("o3d.audit.cli:register_cli", "o3d.audit:register_cli"), "M1", "Run zero-token geometric, spatial, and optical hard checks"),
    "comp": SubcommandSpec("comp", ("o3d.comp:register_cli", "o3d.comp.exr_grade:register_cli"), "M1", "Headless Multi-Layer OpenEXR 2.0 AOV grading and breakdown plates"),
    "report": SubcommandSpec("report", ("o3d.report:register_cli",), "M1", "Generate verbatim Cross-DCC Markdown report & CREDITS.md from JSON receipts"),
    "render": SubcommandSpec("render", ("o3d.render.cli:register_cli", "o3d.director.render_cli:register_cli"), "M1", "Render EXR/AgX/EEVEE outputs locally or hybrid-cloud"),
    "foundry": SubcommandSpec("foundry", ("o3d.foundry.cli:register_cli", "o3d.foundry:register_cli"), "M2", "AI-3D generation, retopology, UV unwrap, and cage baking"),
    "motion": SubcommandSpec("motion", ("o3d.motion.cli:register_cli", "o3d.motion:register_cli"), "M3", "Character rigging, retargeting, IK foot-lock, and lip-sync"),
    "vfx": SubcommandSpec("vfx", ("o3d.vfx.cli:register_cli", "o3d.vfx:register_cli"), "M3", "Pyro, fluid, and Voronoi RBD fracture simulations"),
    "audio": SubcommandSpec("audio", ("o3d.audio.cli:register_cli", "o3d.audio:register_cli"), "M3", "3D spatial Foley and -14.0 LUFS mastering"),
    "npr": SubcommandSpec("npr", ("o3d.npr.cli:register_cli", "o3d.npr:register_cli"), "M4", "MoGraph cloners, effectors, and stylized NPR pipelines"),
    "cad": SubcommandSpec("cad", ("o3d.cad.cli:register_cli", "o3d.cad:register_cli"), "M4", "Build123d STEP, manifold STL, and SimReady USD/URDF export"),
    "gs3d": SubcommandSpec("gs3d", ("o3d.gs3d.cli:register_cli", "o3d.gs3d:register_cli"), "M4", "Photogrammetry, 3D Gaussian Splatting, and WebGPU viewer"),
    "export": SubcommandSpec("export", ("o3d.export.cli:register_cli", "o3d.foundry.export_cli:register_cli"), "M2", "Export industrial blend/USD/GLB/FBX/STEP/STL packages"),
    "produce": SubcommandSpec("produce", ("o3d.engines.cli:register_produce_cli",), "M5", "Autonomous end-to-end multi-engine artwork production pipeline"),
    "bridge": SubcommandSpec("bridge", ("o3d.bridge.cli:register_cli", "o3d.bridge.chiaki:register_cli"), "M5", "Bidirectional /chiaki <-> /omni3d asset and plate bridge"),
    "review": SubcommandSpec("review", ("o3d.review:register_cli",), "M5", "Direct Review (亲审模式) HITL gate state machine & full-render guard"),
    "memory": SubcommandSpec("memory", ("o3d.memory:register_cli", "o3d.memory.cli:register_cli"), "M5", "Manage studio preferences and style memory"),
}


def _module_exists(mod_name: str) -> bool:
    parts = mod_name.split(".")
    for idx in range(1, len(parts)):
        parent = ".".join(parts[:idx])
        if importlib.util.find_spec(parent) is None:
            return False
    return importlib.util.find_spec(mod_name) is not None


def resolve_subcommand(name: str) -> Callable[[Any], Any]:
    spec = SUBCOMMANDS.get(name)
    if spec is None:
        raise KeyError(f"Unknown subcommand '{name}'")
    for target in spec.candidates:
        mod_name, _, func_name = target.partition(":")
        if not _module_exists(mod_name):
            continue
        mod = importlib.import_module(mod_name)
        fn = getattr(mod, func_name, None) or getattr(mod, "add_subparser", None)
        if callable(fn):
            return fn
    raise NotImplementedError(
        f"Subcommand '{name}' is not installed yet (scheduled for {spec.milestone})."
    )


def _find_subcommand_token(argv: list[str]) -> str | None:
    for tok in argv:
        if tok.startswith("-"):
            continue
        return tok
    return None


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="o3d",
        description="Omni3D Studio — Cross-harness 3D Agent Skill CLI",
    )
    parser.add_argument("--version", action="version", version=f"omni3d-studio {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    cmd_token = _find_subcommand_token(raw_argv)
    want_help = "-h" in raw_argv or "--help" in raw_argv

    if cmd_token is None or (want_help and cmd_token not in SUBCOMMANDS):
        for name, spec in SUBCOMMANDS.items():
            subparsers.add_parser(name, help=f"[{spec.milestone}] {spec.help}")
        args = parser.parse_args(raw_argv)
        if not args.command:
            parser.print_help()
            return 0

    if cmd_token not in SUBCOMMANDS:
        parser.parse_args(raw_argv)
        return 2

    try:
        register_fn = resolve_subcommand(cmd_token)
    except NotImplementedError as exc:
        if "--json" in raw_argv:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "NotImplementedError",
                        "subcommand": cmd_token,
                        "milestone": SUBCOMMANDS[cmd_token].milestone,
                        "message": str(exc),
                    },
                    indent=2,
                )
            )
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 2

    register_fn(subparsers)
    args = parser.parse_args(raw_argv)
    func = getattr(args, "func", None)
    if not callable(func):
        parser.print_help()
        return 2
    rc = func(args)
    return 0 if rc is None else int(rc)


if __name__ == "__main__":
    raise SystemExit(main())
