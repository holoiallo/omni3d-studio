"""F03 Opaque-Box E2E Tests: `o3d` CLI Registry & `omni3d-mcp` Stdio JSON-RPC Server."""

from __future__ import annotations

import json
import time
from typing import Any

from .fixtures import E2EContext
from .registry import E2ESkipUnimplemented, e2e_test

_INIT_PARAMS = {
    "protocolVersion": "2024-11-05",
    "capabilities": {},
    "clientInfo": {"name": "omni3d-e2e", "version": "1.0"},
}


def _mcp_handshake(sess: Any) -> list[dict[str, Any]]:
    init_resp = sess.request("initialize", _INIT_PARAMS, req_id=1)
    assert "result" in init_resp, f"MCP initialize failed: {init_resp}"
    res = init_resp["result"]
    assert "protocolVersion" in res
    assert isinstance(res.get("serverInfo"), dict) and res["serverInfo"].get("name")
    sess.notify("notifications/initialized", {})
    tools_resp = sess.request("tools/list", {}, req_id=2)
    assert "result" in tools_resp, f"MCP tools/list failed: {tools_resp}"
    tools = tools_resp["result"].get("tools", [])
    assert isinstance(tools, list) and len(tools) > 0
    return tools


def _extract_tool_payload(call_resp: dict[str, Any]) -> tuple[bool, Any]:
    if "error" in call_resp:
        return True, call_resp["error"]
    res = call_resp.get("result", {})
    is_err = bool(res.get("isError", False))
    content = res.get("content", [])
    text_parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
    joined = "\n".join(text_parts).strip()
    if joined:
        try:
            return is_err, json.loads(joined)
        except json.JSONDecodeError:
            return is_err, joined
    return is_err, res


@e2e_test(
    test_id="F03_T1_01",
    feature="F03",
    tier=1,
    milestone="M0",
    title="o3d --help exits 0 and lists modular subcommands",
    tags=("m0", "cli"),
)
def test_f03_t1_01_o3d_help_subcommands(ctx: E2EContext) -> None:
    ctx.require_o3d()
    res = ctx.run_o3d(["--help"], env=ctx.sandbox_env())
    assert res.returncode == 0, f"o3d --help failed: {res.combined_output}"
    for sub in ("doctor", "setup", "hub", "build", "audit", "render", "export"):
        assert sub in res.stdout, f"Subcommand {sub!r} missing from o3d --help"


@e2e_test(
    test_id="F03_T1_02",
    feature="F03",
    tier=1,
    milestone="M0",
    title="Subcommand --help equivalence across M0 CLI commands",
    tags=("m0", "cli"),
)
def test_f03_t1_02_subcommand_help_equivalence(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    for sub in ("doctor", "setup", "hub"):
        res = ctx.run_o3d([sub, "--help"], env=env)
        assert res.returncode == 0, f"o3d {sub} --help failed: {res.combined_output}"
        assert res.stdout.strip(), f"o3d {sub} --help produced empty stdout"


@e2e_test(
    test_id="F03_T1_03",
    feature="F03",
    tier=1,
    milestone="M0",
    title="omni3d-mcp stdio JSON-RPC 2.0 initialize handshake",
    tags=("m0", "mcp"),
)
def test_f03_t1_03_mcp_initialize_handshake(ctx: E2EContext) -> None:
    ctx.require_o3d()
    with ctx.mcp_session(env=ctx.sandbox_env()) as sess:
        resp = sess.request("initialize", _INIT_PARAMS, req_id=1)
        assert resp.get("jsonrpc") == "2.0"
        assert resp.get("id") == 1
        result = resp.get("result")
        assert isinstance(result, dict), f"Expected initialize result, got {resp}"
        assert result.get("protocolVersion")
        server_info = result.get("serverInfo", {})
        assert isinstance(server_info, dict) and server_info.get("name")


@e2e_test(
    test_id="F03_T1_04",
    feature="F03",
    tier=1,
    milestone="M0",
    title="omni3d-mcp tools/list returns valid JSON schemas",
    tags=("m0", "mcp", "schema"),
)
def test_f03_t1_04_mcp_tools_list_schemas(ctx: E2EContext) -> None:
    ctx.require_o3d()
    with ctx.mcp_session(env=ctx.sandbox_env()) as sess:
        tools = _mcp_handshake(sess)
        for tool in tools:
            assert isinstance(tool.get("name"), str) and tool["name"].strip()
            assert isinstance(tool.get("description"), str) and tool["description"].strip()
            schema = tool.get("inputSchema")
            assert isinstance(schema, dict), f"Missing inputSchema on tool {tool}"
            assert schema.get("type") == "object"


@e2e_test(
    test_id="F03_T1_05",
    feature="F03",
    tier=1,
    milestone="M0",
    title="omni3d-mcp tools/call executes read-only doctor tool",
    tags=("m0", "mcp", "doctor"),
)
def test_f03_t1_05_mcp_tools_call_doctor(ctx: E2EContext) -> None:
    ctx.require_o3d()
    with ctx.mcp_session(env=ctx.sandbox_env()) as sess:
        tools = _mcp_handshake(sess)
        doctor_tools = [t["name"] for t in tools if "doctor" in t["name"].lower()]
        assert doctor_tools, f"No doctor tool found in MCP tools/list: {[t['name'] for t in tools]}"

        resp = sess.request(
            "tools/call",
            {"name": doctor_tools[0], "arguments": {}},
            req_id=3,
        )
        is_err, payload = _extract_tool_payload(resp)
        assert not is_err, f"MCP doctor tool returned error: {payload}"
        assert isinstance(payload, dict), f"Expected JSON dict from doctor tool, got {type(payload)}"
        assert any(k in payload for k in ("os", "python", "tier", "blender", "platform")), (
            f"Doctor payload missing expected environment keys: {list(payload.keys())}"
        )


@e2e_test(
    test_id="F03_T1_06",
    feature="F03",
    tier=1,
    milestone="M0",
    title="Live Blender bridge closed returns structured error JSON without crashing MCP",
    tags=("m0", "mcp", "ipc", "error-contract"),
)
def test_f03_t1_06_live_bridge_closed_structured_error(ctx: E2EContext) -> None:
    ctx.require_o3d()
    closed_port = ctx.get_closed_port()
    env = ctx.sandbox_env({"O3D_BLENDER_MCP_PORT": str(closed_port)})

    with ctx.mcp_session(env=env) as sess:
        tools = _mcp_handshake(sess)
        live_tools = [
            t
            for t in tools
            if any(tok in t["name"].lower() for tok in ("live", "blender", "scene_info", "ping"))
        ]
        if not live_tools:
            raise E2ESkipUnimplemented("No live Blender bridge tool registered in omni3d-mcp yet")

        tool = live_tools[0]
        props = tool.get("inputSchema", {}).get("properties", {})
        args: dict[str, Any] = {}
        if "port" in props:
            args["port"] = closed_port
        if "host" in props:
            args["host"] = "127.0.0.1"

        resp = sess.request("tools/call", {"name": tool["name"], "arguments": args}, req_id=4)
        is_err, payload = _extract_tool_payload(resp)
        if isinstance(payload, dict):
            has_err_flag = (
                is_err
                or payload.get("ok") is False
                or str(payload.get("status", "")).lower() == "error"
                or bool(payload.get("error"))
            )
            assert has_err_flag, f"Expected structured error for closed bridge port: {payload}"
            msg = str(payload.get("error") or payload.get("message") or "")
            assert msg.strip(), f"Expected non-empty error message: {payload}"
        else:
            assert is_err or "error" in str(payload).lower()

        assert sess.is_alive(), "MCP server crashed after closed live bridge call"
        ping_resp = sess.request("tools/list", {}, req_id=5)
        assert "result" in ping_resp


@e2e_test(
    test_id="F03_T2_01",
    feature="F03",
    tier=2,
    milestone="M0",
    title="Unknown CLI subcommand returns clean non-zero error without traceback",
    tags=("m0", "cli", "negative"),
)
def test_f03_t2_01_unknown_cli_subcommand(ctx: E2EContext) -> None:
    ctx.require_o3d()
    res = ctx.run_o3d(["totally-unknown-subcommand"], env=ctx.sandbox_env())
    assert res.returncode != 0
    assert "Traceback (most recent call last)" not in res.combined_output


@e2e_test(
    test_id="F03_T2_02",
    feature="F03",
    tier=2,
    milestone="M0",
    title="Invalid CLI arguments return non-zero error cleanly",
    tags=("m0", "cli", "negative"),
)
def test_f03_t2_02_invalid_cli_arguments(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()

    res1 = ctx.run_o3d(["doctor", "--nonexistent-flag"], env=env)
    assert res1.returncode != 0
    assert "Traceback (most recent call last)" not in res1.combined_output

    res2 = ctx.run_o3d(["hub", "get"], env=env)
    assert res2.returncode != 0
    assert "Traceback (most recent call last)" not in res2.combined_output


@e2e_test(
    test_id="F03_T2_03",
    feature="F03",
    tier=2,
    milestone="M0",
    title="Lazy subcommand registry boundary for M1-M5 modules",
    tags=("m0", "cli", "registry"),
)
def test_f03_t2_03_lazy_subcommand_registry_boundary(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    for sub in ("director", "build", "audit", "motion", "vfx", "npr", "cad", "gs3d", "bridge"):
        res = ctx.run_o3d([sub, "--help"], env=env, raise_on_unimplemented=True)
        assert res.returncode == 0, f"Unexpected failure for implemented subcommand {sub}: {res.combined_output}"
        assert "AttributeError" not in res.combined_output
        assert "KeyError" not in res.combined_output


@e2e_test(
    test_id="F03_T2_04",
    feature="F03",
    tier=2,
    milestone="M0",
    title="omni3d-mcp recovers cleanly from malformed JSON and unknown methods",
    tags=("m0", "mcp", "error-contract"),
)
def test_f03_t2_04_mcp_malformed_json_and_unknown_method(ctx: E2EContext) -> None:
    ctx.require_o3d()
    with ctx.mcp_session(env=ctx.sandbox_env()) as sess:
        _mcp_handshake(sess)

        sess.send_raw("{not valid json")
        # Send unknown method and verify server recovers even if parse error wasn't emitted
        resp = sess.request("nonexistent/method", {}, req_id=10)
        if "error" not in resp:
            resp = sess.request("nonexistent/method", {}, req_id=10)
        assert "error" in resp, f"Expected JSON-RPC error for unknown method, got {resp}"
        assert resp["error"].get("code") in (-32601, -32602, -32700, -32600)

        ok_resp = sess.request("tools/list", {}, req_id=11)
        assert "result" in ok_resp and isinstance(ok_resp["result"].get("tools"), list)


@e2e_test(
    test_id="F03_T2_05",
    feature="F03",
    tier=2,
    milestone="M0",
    title="omni3d-mcp tools/call with unknown tool name returns error cleanly",
    tags=("m0", "mcp", "negative"),
)
def test_f03_t2_05_mcp_unknown_tool_name(ctx: E2EContext) -> None:
    ctx.require_o3d()
    with ctx.mcp_session(env=ctx.sandbox_env()) as sess:
        _mcp_handshake(sess)
        resp = sess.request(
            "tools/call",
            {"name": "nonexistent_tool_xyz", "arguments": {}},
            req_id=20,
        )
        is_err, _ = _extract_tool_payload(resp)
        assert is_err, f"Expected error or isError=True for unknown tool, got {resp}"
        assert sess.is_alive()
        ok_resp = sess.request("tools/list", {}, req_id=21)
        assert "result" in ok_resp


@e2e_test(
    test_id="F03_T2_06",
    feature="F03",
    tier=2,
    milestone="M0",
    title="Live bridge closed connection fails fast (< 5s) without hanging",
    tags=("m0", "mcp", "latency", "bva"),
)
def test_f03_t2_06_live_bridge_closed_fast_fail(ctx: E2EContext) -> None:
    ctx.require_o3d()
    closed_port = ctx.get_closed_port()
    env = ctx.sandbox_env({"O3D_BLENDER_MCP_PORT": str(closed_port)})

    with ctx.mcp_session(env=env, timeout=10.0) as sess:
        tools = _mcp_handshake(sess)
        live_tools = [
            t
            for t in tools
            if any(tok in t["name"].lower() for tok in ("live", "blender", "scene_info", "ping"))
        ]
        if not live_tools:
            raise E2ESkipUnimplemented("No live Blender bridge tool registered in omni3d-mcp yet")

        tool = live_tools[0]
        props = tool.get("inputSchema", {}).get("properties", {})
        args: dict[str, Any] = {}
        if "port" in props:
            args["port"] = closed_port
        if "host" in props:
            args["host"] = "127.0.0.1"

        t0 = time.perf_counter()
        resp = sess.request("tools/call", {"name": tool["name"], "arguments": args}, req_id=30)
        elapsed = time.perf_counter() - t0
        assert elapsed < 5.0, f"Closed live bridge call took {elapsed:.2f}s (>= 5.0s)"
        is_err, payload = _extract_tool_payload(resp)
        assert is_err or (isinstance(payload, dict) and (payload.get("ok") is False or payload.get("error") or payload.get("status") == "error"))
