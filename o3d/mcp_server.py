"""Standard stdio MCP server for Omni3D Studio (`omni3d-mcp`)."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import pkgutil
import sys
from typing import Any

import anyio

from o3d import __version__
from o3d.doctor import collect_doctor_report
from o3d.run_queue import get_status as get_run_queue_status

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - fallback for mcp < 2.0
    from mcp.server.fastmcp import FastMCP as MCPServer

ORDERED_TOOL_MODULES: tuple[str, ...] = (
    "o3d.engines.mcp_tools",
    "o3d.hub.mcp_tools",
    "o3d.installers.mcp_tools",
    "o3d.director.mcp_tools",
    "o3d.audit.mcp_tools",
    "o3d.foundry.mcp_tools",
    "o3d.motion.mcp_tools",
    "o3d.vfx.mcp_tools",
    "o3d.audio.mcp_tools",
    "o3d.npr.mcp_tools",
    "o3d.cad.mcp_tools",
    "o3d.gs3d.mcp_tools",
    "o3d.bridge.mcp_tools",
    "o3d.review",
    "o3d.memory",
)


def _module_exists(mod_name: str) -> bool:
    parts = mod_name.split(".")
    for idx in range(1, len(parts)):
        parent = ".".join(parts[:idx])
        if importlib.util.find_spec(parent) is None:
            return False
    return importlib.util.find_spec(mod_name) is not None


def discover_tool_modules() -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for mod_name in ORDERED_TOOL_MODULES:
        if _module_exists(mod_name) and mod_name not in seen:
            seen.add(mod_name)
            found.append(mod_name)

    try:
        import o3d as o3d_pkg

        for info in pkgutil.iter_modules(o3d_pkg.__path__, prefix="o3d."):
            if not info.ispkg:
                continue
            cand = f"{info.name}.mcp_tools"
            if cand not in seen and _module_exists(cand):
                seen.add(cand)
                found.append(cand)
    except Exception as exc:
        print(f"[omni3d-mcp] package scan warning: {exc}", file=sys.stderr)
    return found


def create_server() -> MCPServer:
    try:
        server = MCPServer(
            name="omni3d-studio",
            version=__version__,
            instructions="Omni3D Studio MCP server for hardware/Blender diagnostics, queue status, and 3D tools.",
        )
    except TypeError:
        server = MCPServer(name="omni3d-studio")

    @server.tool(
        name="o3d_doctor",
        description="Inspect local hardware, GPU tier, Blender version/EEVEE ID, remote Colab/RunPod/SSH nodes, tools, and Python dependencies.",
    )
    def o3d_doctor(simulate_cpu: bool = False) -> dict[str, Any]:
        return collect_doctor_report(simulate_cpu=True if simulate_cpu else None)

    @server.tool(
        name="o3d_run_queue_status",
        description="Inspect Omni3D cross-process run_queue slot holders, waiting tickets, and free RAM.",
    )
    def o3d_run_queue_status() -> dict[str, Any]:
        return get_run_queue_status()

    @server.tool(
        name="o3d_blender_live_ping",
        description="Ping the live Blender TCP JSON-RPC viewport bridge (fails fast with structured error when closed).",
    )
    def o3d_blender_live_ping(
        host: str = "127.0.0.1",
        port: int | None = None,
        timeout_s: float = 1.5,
    ) -> dict[str, Any]:
        import os
        import socket

        target_port = int(
            port
            if port is not None
            else os.environ.get("O3D_BLENDER_MCP_PORT", os.environ.get("O3D_LIVE_PORT", "9876"))
        )
        t_out = max(0.2, min(4.0, float(timeout_s)))
        try:
            with socket.create_connection((host, target_port), timeout=t_out) as sock:
                sock.settimeout(t_out)
                sock.sendall(b'{"method":"ping"}\n')
                raw = sock.recv(65536).decode("utf-8", "replace").strip()
                data = json.loads(raw) if raw else {}
                return {"ok": True, "host": host, "port": target_port, "response": data}
        except Exception as exc:
            return {
                "ok": False,
                "error": "live_bridge_unavailable",
                "host": host,
                "port": target_port,
                "message": f"Live Blender bridge unreachable at {host}:{target_port}: {exc}",
            }

    if not hasattr(server, "register_tool"):
        def _register_tool(
            name: str,
            description: str,
            handler: Any,
            schema: dict[str, Any] | None = None,
        ) -> Any:
            return server.tool(name=name, description=description)(handler)

        setattr(server, "register_tool", _register_tool)

    for mod_name in discover_tool_modules():
        try:
            mod = importlib.import_module(mod_name)
            reg = getattr(mod, "register_mcp_tools", None)
            if callable(reg):
                reg(server)
        except Exception as exc:
            print(f"[omni3d-mcp] failed to load {mod_name}: {exc}", file=sys.stderr)

    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="omni3d-mcp", description="Omni3D Studio stdio MCP server")
    parser.add_argument("--check", action="store_true", help="Verify server initialization and registered tools as JSON")
    ns = parser.parse_args(argv)

    server = create_server()
    if ns.check:
        tools = anyio.run(server.list_tools)
        tool_names = [getattr(t, "name", str(t)) for t in tools]
        print(
            json.dumps(
                {
                    "ok": True,
                    "server": "omni3d-studio",
                    "version": __version__,
                    "tools": tool_names,
                },
                indent=2,
            )
        )
        return 0

    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
