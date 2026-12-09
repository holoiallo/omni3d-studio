"""Environment, hardware, Blender, tool, and queue diagnostics (`o3d doctor`)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import sys
from typing import Any

from o3d import __version__ as O3D_VERSION
from o3d.compute_router import build_compute_plan
from o3d.config import O3DConfig, get_config
from o3d.run_queue import get_status as get_run_queue_status

CORE_PACKAGE_SPECS: tuple[tuple[str, str], ...] = (
    ("trimesh", "trimesh"),
    ("manifold3d", "manifold3d"),
    ("xatlas", "xatlas"),
    ("coacd", "coacd"),
    ("build123d", "build123d"),
    ("usd-core", "pxr"),
    ("opencolorio", "PyOpenColorIO"),
    ("openimageio", "OpenImageIO"),
    ("opentimelineio", "opentimelineio"),
    ("pyloudnorm", "pyloudnorm"),
    ("soundfile", "soundfile"),
    ("mcp", "mcp"),
    ("playwright", "playwright"),
    ("pillow", "PIL"),
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("httpx", "httpx"),
    ("pytest", "pytest"),
)


def _find_tool(name: str, cfg: O3DConfig) -> dict[str, Any]:
    candidates: list[Path] = []
    if sys.platform == "win32":
        exts = (".exe", ".cmd", ".bat", "")
    else:
        exts = ("",)

    for ext in exts:
        candidates.append(cfg.bin_dir / f"{name}{ext}")
        candidates.append(cfg.tools_dir / name / f"{name}{ext}")
    if name == "uv":
        for ext in exts:
            candidates.append(Path.home() / ".local" / "bin" / f"uv{ext}")
            candidates.append(Path.home() / ".cargo" / "bin" / f"uv{ext}")

    for cand in candidates:
        if cand.is_file():
            return {"found": True, "path": str(cand), "source": "local_dir"}

    which_hit = shutil.which(name)
    if which_hit:
        return {"found": True, "path": which_hit, "source": "path"}

    return {"found": False, "path": None, "source": None}


def _probe_tcp(host: str, port: int, timeout: float = 0.2) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def collect_doctor_report(
    simulate_cpu: bool | None = None,
    *,
    smoke: bool = False,
    smoke_force: bool = False,
    smoke_engines: list[str] | None = None,
) -> dict[str, Any]:
    """Collects full environment diagnostics without printing to stdout."""
    cfg = get_config(force_reload=True, probe_blender=False)
    plan = build_compute_plan(simulate_cpu=simulate_cpu)
    hw = plan["hardware"]
    blender = plan["blender"]
    remote = plan["remote_nodes"]

    py_ok = sys.version_info >= (3, 12)
    py_info = {
        "executable": sys.executable,
        "version": platform_python_version(),
        "version_tuple": list(sys.version_info[:3]),
        "ok": py_ok,
    }

    tools = {
        tool_name: _find_tool(tool_name, cfg)
        for tool_name in ("uv", "ffmpeg", "ffprobe", "node", "git", "gcloud", "rhubarb", "gltfpack")
    }

    installed_pkgs: list[str] = []
    missing_pkgs: list[str] = []
    pkg_map: dict[str, dict[str, Any]] = {}
    for pypi_name, import_name in CORE_PACKAGE_SPECS:
        spec = importlib.util.find_spec(import_name)
        is_inst = spec is not None
        pkg_map[pypi_name] = {"import_name": import_name, "installed": is_inst}
        if is_inst:
            installed_pkgs.append(pypi_name)
        else:
            missing_pkgs.append(pypi_name)

    python_packages = {
        "installed": installed_pkgs,
        "missing": missing_pkgs,
        "packages": pkg_map,
        "all_installed": len(missing_pkgs) == 0,
    }

    queue_status = get_run_queue_status(cfg.queue_dir)

    smoke_report: dict[str, Any] | None = None
    try:
        from o3d.engines.registry import probe_all_engines, run_engine_smoke_tests

        if smoke:
            smoke_report = run_engine_smoke_tests(
                cfg,
                engine_ids=smoke_engines,
                force=bool(smoke_force),
            )
        engines_map = probe_all_engines(cfg, use_smoke_cache=True)
    except Exception:
        engines_map = {}

    ready_engines = [eid for eid, info in engines_map.items() if info.get("installed") and info.get("usable", True)]
    smoke_failed_engines = [eid for eid, info in engines_map.items() if info.get("status") == "smoke_failed"]
    smoke_passed_engines = [eid for eid, info in engines_map.items() if info.get("smoke_status") == "passed"]
    smoke_unverified_engines = [eid for eid, info in engines_map.items() if info.get("installed") and info.get("smoke_status") == "unverified"]
    non_blender_ready = [eid for eid in ready_engines if eid != "blender"]
    license_notes = {
        eid: info["license_note"]
        for eid, info in engines_map.items()
        if info.get("license_note")
    }

    mcp_host = os.environ.get("O3D_MCP_HOST", "127.0.0.1")
    try:
        mcp_port = int(
            os.environ.get("O3D_BLENDER_MCP_PORT")
            or os.environ.get("O3D_LIVE_PORT")
            or os.environ.get("O3D_MCP_PORT")
            or "9876"
        )
    except ValueError:
        mcp_port = 9876
    mcp_listening = _probe_tcp(mcp_host, mcp_port, timeout=0.2)

    has_remote = bool(remote["colab"]["count"] > 0 or remote["runpod"]["configured"] or remote["ssh"]["count"] > 0)
    ready_core = bool(py_ok and (blender["supported"] or has_remote))
    ready_all = bool(ready_core and python_packages["all_installed"] and tools["git"]["found"] and tools["uv"]["found"])

    checks: list[dict[str, str]] = [
        {
            "tier": "required",
            "status": "OK" if py_ok else "FAIL",
            "label": "Python >= 3.12",
            "detail": py_info["version"],
        },
        {
            "tier": "required",
            "status": "OK" if blender["supported"] else ("WARN" if has_remote else "FAIL"),
            "label": "Blender >= 4.2",
            "detail": f"{blender['version']} ({blender['eevee_engine_id']}) via {blender['discovery_source']}"
            if blender["found"]
            else "Not found",
        },
        {
            "tier": "required",
            "status": "OK",
            "label": "Compute Tier",
            "detail": f"{plan['tier']} (cluster={plan['effective_cluster_tier']}, backend={plan['preferred_backend']}, tex_cap={plan['texture_cap_px']}px)",
        },
        {
            "tier": "optional",
            "status": "OK" if python_packages["all_installed"] else "WARN",
            "label": "Python 3D/Media Packages",
            "detail": f"{len(installed_pkgs)}/{len(CORE_PACKAGE_SPECS)} installed",
        },
        {
            "tier": "optional",
            "status": "OK" if tools["rhubarb"]["found"] and tools["gltfpack"]["found"] else "WARN",
            "label": "Portable Tools (rhubarb/gltfpack)",
            "detail": f"rhubarb={tools['rhubarb']['found']}, gltfpack={tools['gltfpack']['found']}",
        },
        {
            "tier": "optional",
            "status": "WARN" if smoke_failed_engines else ("OK" if non_blender_ready else "WARN"),
            "label": "Multi-Engine 3D Ecosystem",
            "detail": (
                f"{len(ready_engines)}/{len(engines_map)} engines usable (non-Blender: {', '.join(non_blender_ready) or 'none'})"
                + (f" | SMOKE_FAILED: {', '.join(smoke_failed_engines)}" if smoke_failed_engines else "")
            ),
        },
        {
            "tier": "optional",
            "status": "OK" if mcp_listening else "WARN",
            "label": "Live Blender MCP Bridge",
            "detail": f"{mcp_host}:{mcp_port} listening={mcp_listening}",
        },
    ]

    smoke_summary = {
        "ran_now": bool(smoke),
        "cache_path": str(cfg.cache_dir / "engine_smoke.json"),
        "passed": smoke_passed_engines,
        "failed": smoke_failed_engines,
        "unverified": smoke_unverified_engines,
        "license_notes": license_notes,
        "run_details": smoke_report,
    }

    return {
        "o3d_version": O3D_VERSION,
        "platform": sys.platform,
        "python": py_info,
        "paths": {
            "home_dir": str(cfg.home),
            "cache_dir": str(cfg.cache_dir),
            "hub_dir": str(cfg.hub_dir),
            "queue_dir": str(cfg.queue_dir),
            "bin_dir": str(cfg.bin_dir),
            "tools_dir": str(cfg.tools_dir),
            "venv_dir": str(cfg.venv_dir),
            "hf_home": str(cfg.hf_home),
            "renders_dir": str(cfg.renders_dir),
            "memory_dir": str(cfg.memory_dir),
            "config_path": str(cfg.config_path),
            "repo_root": str(cfg.repo_root),
        },
        "simulate_cpu": bool(plan["simulate_cpu"]),
        "hardware": hw,
        "compute": {
            "tier": plan["tier"],
            "effective_cluster_tier": plan["effective_cluster_tier"],
            "texture_cap_px": plan["texture_cap_px"],
            "max_local_blender_slots": plan["max_local_blender_slots"],
            "cloud_offload_recommended": plan["cloud_offload_recommended"],
            "ai3d_local_models": plan["ai3d_local_models"],
            "preferred_backend": plan["preferred_backend"],
            "cycles_device": plan["cycles_device"],
            "eevee_engine_id": plan["eevee_engine_id"],
        },
        "blender": blender,
        "engines": engines_map,
        "ready_engines": ready_engines,
        "smoke_summary": smoke_summary,
        "remote_nodes": remote,
        "tools": tools,
        "python_packages": python_packages,
        "run_queue": queue_status,
        "mcp_live_bridge": {
            "host": mcp_host,
            "port": mcp_port,
            "listening": mcp_listening,
        },
        "checks": checks,
        "ready_core": ready_core,
        "ready_all": ready_all,
    }


def platform_python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


run_doctor = collect_doctor_report


def _print_human_report(report: dict[str, Any]) -> None:
    print(f"Omni3D Studio v{report['o3d_version']} ({report['platform']})")
    print(f"Home: {report['paths']['home_dir']} | Cache: {report['paths']['cache_dir']}")
    comp = report["compute"]
    print(
        f"Compute: {comp['tier']} (cluster={comp['effective_cluster_tier']}, "
        f"backend={comp['preferred_backend']}, cycles={comp['cycles_device']}, "
        f"tex_cap={comp['texture_cap_px']}px, sim_cpu={report['simulate_cpu']})"
    )
    bl = report["blender"]
    if bl["found"]:
        print(f"Blender: {bl['version']} ({bl['eevee_engine_id']}) -> {bl['path']} [{bl['discovery_source']}]")
    else:
        print("Blender: NOT FOUND")
    rn = report["remote_nodes"]
    print(f"Remote: colab={rn['colab']['count']} runpod={rn['runpod']['configured']} ssh={rn['ssh']['count']}")
    pkgs = report["python_packages"]
    print(f"Packages: {len(pkgs['installed'])}/{len(CORE_PACKAGE_SPECS)} installed (missing={pkgs['missing']})")
    sm = report.get("smoke_summary") or {}
    if sm.get("passed") or sm.get("failed"):
        print(
            f"Smoke Cache: passed={len(sm.get('passed') or [])} failed={sm.get('failed') or []} "
            f"unverified={len(sm.get('unverified') or [])}"
        )
    for eid, note in (sm.get("license_notes") or {}).items():
        print(f"  [LICENSE] {eid}: {note}")
    for chk in report["checks"]:
        print(f"  [{chk['status']}] {chk['label']}: {chk['detail']}")


def _handle_cli(args: argparse.Namespace) -> int:
    sim_flag: bool | None = True if getattr(args, "simulate_cpu", False) else None
    raw_se = getattr(args, "smoke_engines", None)
    smoke_engines = [x.strip() for x in raw_se.split(",") if x.strip()] if raw_se else None
    report = collect_doctor_report(
        simulate_cpu=sim_flag,
        smoke=bool(getattr(args, "smoke", False)),
        smoke_force=bool(getattr(args, "smoke_force", False)),
        smoke_engines=smoke_engines,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_human_report(report)
    if getattr(args, "strict", False):
        return 0 if report["ready_core"] else 1
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser("doctor", help="Inspect hardware, Blender, remote nodes, tools, and dependencies")
    parser.add_argument("--json", action="store_true", help="Output structured JSON diagnostic report")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if core requirements (e.g. Blender >= 4.2) are missing")
    parser.add_argument("--simulate-cpu", action="store_true", help="Simulate CPU-only Tier-B environment")
    parser.add_argument("--smoke", action="store_true", help="Run real headless smoke probes on installed engines and cache results (24h TTL)")
    parser.add_argument("--smoke-force", action="store_true", help="Ignore fresh smoke cache and re-run smoke probes")
    parser.add_argument("--smoke-engines", default=None, help="Comma-separated engine IDs to smoke-test (e.g. houdini,flowhmr,libuipc,ace_step)")
    parser.set_defaults(func=_handle_cli)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="o3d doctor")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--simulate-cpu", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--smoke-force", action="store_true")
    parser.add_argument("--smoke-engines", default=None)
    ns = parser.parse_args(argv)
    return _handle_cli(ns)


if __name__ == "__main__":
    raise SystemExit(main())
