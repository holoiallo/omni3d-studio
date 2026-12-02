"""Zero-dependency live Blender TCP JSON-RPC viewport bridge (`127.0.0.1`)."""

from __future__ import annotations

import json
import os
import queue
import socket
import threading
import traceback
from typing import Any

import bpy

DEFAULT_PORT = int(os.environ.get("O3D_LIVE_PORT", "9876"))


class LiveBridgeServer:
    """Non-blocking loopback TCP server executing Blender ops on the main timer thread."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = int(port)
        self._sock: socket.socket | None = None
        self._running = False
        self._req_q: queue.Queue[tuple[dict[str, Any], queue.Queue[dict[str, Any]]]] = queue.Queue()

    def _handle_on_main_thread(self, req: dict[str, Any]) -> dict[str, Any]:
        method = str(req.get("method", "ping"))
        params = dict(req.get("params") or {})
        if method == "ping":
            return {"ok": True, "blender_version": list(bpy.app.version[:3]), "scene": bpy.context.scene.name}
        if method == "get_scene_info":
            sc = bpy.context.scene
            return {
                "ok": True,
                "scene": sc.name,
                "engine": sc.render.engine,
                "frame_range": [sc.frame_start, sc.frame_end],
                "objects": [
                    {"name": o.name, "type": o.type, "location": [round(v, 4) for v in o.location]}
                    for o in sc.objects
                ],
            }
        if method == "set_camera":
            cam = bpy.context.scene.camera
            if cam is None:
                return {"ok": False, "error": "No active camera in scene"}
            if "location" in params:
                cam.location = tuple(float(v) for v in params["location"][:3])
            if "lens" in params and cam.data:
                cam.data.lens = float(params["lens"])
            return {"ok": True, "camera": cam.name, "location": list(cam.location)}
        if method == "execute_code":
            code = str(params.get("code", ""))
            ns: dict[str, Any] = {"bpy": bpy, "result": None}
            exec(compile(code, "<o3d_live_bridge>", "exec"), ns)
            return {"ok": True, "result": ns.get("result")}
        return {"ok": False, "error": f"Unknown method '{method}'"}

    def _timer_pump(self) -> float | None:
        if not self._running:
            return None
        while not self._req_q.empty():
            req, resp_q = self._req_q.get_nowait()
            try:
                res = self._handle_on_main_thread(req)
            except Exception as exc:
                res = {"ok": False, "error": str(exc), "traceback": traceback.format_exc()[-1000:]}
            resp_q.put(res)
        return 0.05

    def _serve_client(self, conn: socket.socket) -> None:
        with conn:
            buf = b""
            while self._running:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    try:
                        req = json.loads(line.decode("utf-8"))
                    except json.JSONDecodeError as exc:
                        conn.sendall((json.dumps({"ok": False, "error": f"Invalid JSON: {exc}"}) + "\n").encode("utf-8"))
                        continue
                    resp_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
                    self._req_q.put((req, resp_q))
                    resp = resp_q.get(timeout=30.0)
                    conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    def start(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.listen(4)
        self._running = True
        bpy.app.timers.register(self._timer_pump, persistent=True)

        def _accept_loop() -> None:
            assert self._sock is not None
            while self._running:
                try:
                    conn, _ = self._sock.accept()
                except OSError:
                    break
                threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()

        threading.Thread(target=_accept_loop, daemon=True).start()

    def stop(self) -> None:
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


_INSTANCE: LiveBridgeServer | None = None


def start_live_bridge(port: int = DEFAULT_PORT) -> LiveBridgeServer:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = LiveBridgeServer(port=port)
        _INSTANCE.start()
    return _INSTANCE


if __name__ == "__main__":
    start_live_bridge()
