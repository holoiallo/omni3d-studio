"""Shared E2E fixtures, sandbox isolation, MCP session, and procedural generators."""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .registry import E2ESkipUnimplemented

_UNIMPLEMENTED_RE = re.compile(
    r"\b(not_implemented|NOT_IMPLEMENTED|unimplemented\s+subcommand|command\s+is\s+not\s+implemented|is\s+not\s+installed\s+yet)\b",
    re.IGNORECASE,
)
_MISSING_O3D_RE = re.compile(r"No module named ['\"]?o3d(?:\.|\b|['\"])")


@dataclass
class CmdResult:
    """Captured result of a subprocess CLI invocation."""

    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False

    @property
    def combined_output(self) -> str:
        parts = [p for p in (self.stdout.strip(), self.stderr.strip()) if p]
        return "\n".join(parts)

    @property
    def is_unimplemented(self) -> bool:
        """Return True when command output indicates an unimplemented stub or missing o3d."""
        combined = self.combined_output
        if "NotImplementedError" in combined:
            return True
        if _MISSING_O3D_RE.search(combined):
            return True
        if _UNIMPLEMENTED_RE.search(combined):
            return True
        if self.returncode != 0 or self.stdout.strip().startswith("{"):
            try:
                payload = self.json()
            except ValueError:
                payload = None
            if isinstance(payload, dict):
                err = str(payload.get("error", "")).strip()
                err_code = str(payload.get("error_code", payload.get("code", ""))).strip().upper()
                status = str(payload.get("status", "")).strip().lower()
                if err in ("NotImplementedError", "NOT_IMPLEMENTED"):
                    return True
                if err_code == "NOT_IMPLEMENTED":
                    return True
                if status == "not_implemented":
                    return True
        return False

    def json(self) -> Any:
        """Parse stdout as JSON, recovering trailing JSON payload after log lines if needed."""
        text = self.stdout.strip()
        if not text:
            raise ValueError(f"Empty stdout; cannot parse JSON (rc={self.returncode})")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        decoder = json.JSONDecoder()
        for idx, ch in enumerate(text):
            if ch in "{[":
                try:
                    obj, end = decoder.raw_decode(text[idx:])
                    if text[idx + end :].strip() == "":
                        return obj
                except json.JSONDecodeError:
                    continue

        for idx in range(len(text) - 1, -1, -1):
            if text[idx] in "{[":
                try:
                    obj, _ = decoder.raw_decode(text[idx:])
                    return obj
                except json.JSONDecodeError:
                    continue

        snippet = text[:400]
        raise ValueError(f"Failed to parse JSON from stdout (rc={self.returncode}): {snippet!r}")

    def raise_if_unimplemented(self) -> None:
        if self.is_unimplemented:
            snippet = self.combined_output[:300] or f"rc={self.returncode}"
            raise E2ESkipUnimplemented(f"Target unimplemented ({self.argv}): {snippet}")


class MCPSession:
    """Context manager speaking newline-delimited JSON-RPC 2.0 over stdio."""

    def __init__(
        self,
        cmd: list[str],
        *,
        env: dict[str, str],
        cwd: Path,
        timeout: float = 15.0,
    ) -> None:
        self.cmd = list(cmd)
        self.env = env
        self.cwd = cwd
        self.timeout = timeout
        self.proc: subprocess.Popen[str] | None = None
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._reader_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None

    def __enter__(self) -> "MCPSession":
        self.proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=self.env,
            cwd=str(self.cwd),
        )

        def _read_stdout() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            try:
                for line in self.proc.stdout:
                    self._queue.put(line)
            finally:
                self._queue.put(None)

        def _read_stderr() -> None:
            assert self.proc is not None and self.proc.stderr is not None
            for line in self.proc.stderr:
                self._stderr_lines.append(line.rstrip("\r\n"))

        self._reader_thread = threading.Thread(target=_read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
        self._reader_thread.start()
        self._stderr_thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2.0)

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def stderr_text(self) -> str:
        return "\n".join(self._stderr_lines)

    def send_raw(self, raw_line: str) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise RuntimeError("MCP session is not active")
        if self.proc.poll() is not None:
            raise EOFError(f"MCP server exited early (rc={self.proc.returncode}): {self.stderr_text}")
        line = raw_line if raw_line.endswith("\n") else raw_line + "\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

    def send(self, payload: dict[str, Any]) -> None:
        self.send_raw(json.dumps(payload, separators=(",", ":")))

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)

    def recv(self, timeout: float | None = None) -> dict[str, Any]:
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for MCP JSON-RPC response; stderr={self.stderr_text!r}")
            try:
                line = self._queue.get(timeout=remaining)
            except queue.Empty as exc:
                raise TimeoutError(
                    f"Timed out waiting for MCP JSON-RPC response; stderr={self.stderr_text!r}"
                ) from exc
            if line is None:
                rc = self.proc.returncode if self.proc else None
                raise EOFError(f"MCP server closed stdout (rc={rc}): {self.stderr_text}")
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith("content-length:"):
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        req_id: int | str = 1,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            remaining = max(0.05, deadline - time.monotonic())
            resp = self.recv(timeout=remaining)
            if resp.get("id") == req_id or ("id" not in resp and "error" in resp):
                return resp


def _sanitize_id(test_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", test_id.strip()) or "e2e_test"


def _resolve_default_out_root() -> Path:
    env_out = os.environ.get("O3D_E2E_OUT", "").strip()
    if env_out:
        return Path(env_out)
    o3d_home = os.environ.get("O3D_HOME", "").strip()
    if o3d_home:
        return Path(o3d_home) / "e2e_runs"
    return Path(tempfile.gettempdir()) / "o3d_e2e"


def _resolve_o3d_python(repo_root: Path) -> str:
    explicit = os.environ.get("O3D_PYTHON", "").strip()
    if explicit:
        return explicit
    o3d_home = os.environ.get("O3D_HOME", "").strip()
    if o3d_home and os.environ.get("O3D_USE_VENV", "1") != "0":
        for rel in ("venv/Scripts/python.exe", "venv/bin/python"):
            candidate = Path(o3d_home) / rel
            if candidate.is_file():
                return str(candidate)
    return sys.executable


class E2EContext:
    """Isolated runtime context, sandbox environment, and procedural generators for one E2E test."""

    def __init__(
        self,
        test_id: str,
        *,
        out_root: Path | None = None,
        repo_root: Path | None = None,
        default_timeout: int = 120,
    ) -> None:
        self.test_id = test_id
        self.repo_root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
        self.out_root = (out_root if out_root is not None else _resolve_default_out_root()).resolve()
        self.out_dir = (self.out_root / _sanitize_id(test_id)).resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.default_timeout = default_timeout
        self.python_executable = _resolve_o3d_python(self.repo_root)

    def sandbox_env(self, extra: dict[str, str | None] | None = None) -> dict[str, str]:
        """Return an isolated env dict whose HOME/APPDATA/O3D_* dirs live inside `self.out_dir`."""
        sb = self.out_dir / "_sandbox"
        dirs = {
            "home": sb / "home",
            "appdata": sb / "appdata",
            "localappdata": sb / "localappdata",
            "xdg_config": sb / "xdg_config",
            "xdg_cache": sb / "xdg_cache",
            "xdg_data": sb / "xdg_data",
            "o3d_home": sb / "o3d_home",
            "o3d_cache": sb / "o3d_cache",
            "o3d_hub": sb / "o3d_hub",
            "o3d_memory": sb / "o3d_memory",
            "o3d_queue": sb / "o3d_queue",
        }
        for d in dirs.values():
            d.mkdir(parents=True, exist_ok=True)

        env = os.environ.copy()
        for key in list(env.keys()):
            if key.startswith("CHIAKI_"):
                env.pop(key, None)
            elif key.startswith("O3D_") and key not in ("O3D_BLENDER", "O3D_PYTHON"):
                env.pop(key, None)

        env.update(
            {
                "HOME": str(dirs["home"]),
                "USERPROFILE": str(dirs["home"]),
                "APPDATA": str(dirs["appdata"]),
                "LOCALAPPDATA": str(dirs["localappdata"]),
                "XDG_CONFIG_HOME": str(dirs["xdg_config"]),
                "XDG_CACHE_HOME": str(dirs["xdg_cache"]),
                "XDG_DATA_HOME": str(dirs["xdg_data"]),
                "O3D_HOME": str(dirs["o3d_home"]),
                "O3D_CACHE_DIR": str(dirs["o3d_cache"]),
                "O3D_HUB_DIR": str(dirs["o3d_hub"]),
                "O3D_MEMORY_DIR": str(dirs["o3d_memory"]),
                "O3D_QUEUE_DIR": str(dirs["o3d_queue"]),
                "SKETCHFAB_TOKEN": "",
                "BLENDERKIT_API_KEY": "",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
            }
        )

        existing_pp = env.get("PYTHONPATH", "")
        pp_parts = [p for p in existing_pp.split(os.pathsep) if p]
        repo_str = str(self.repo_root)
        if repo_str not in pp_parts:
            pp_parts.insert(0, repo_str)
        env["PYTHONPATH"] = os.pathsep.join(pp_parts)

        if extra:
            for k, v in extra.items():
                if v is None:
                    env.pop(k, None)
                else:
                    env[k] = str(v)

        return env

    def require_repo_path(self, rel_path: str | Path) -> Path:
        """Ensure a repo artifact exists; otherwise raise E2ESkipUnimplemented."""
        target = self.repo_root / rel_path
        if not target.exists():
            raise E2ESkipUnimplemented(f"Missing M0/target repo artifact: {rel_path}")
        return target

    def require_o3d(self) -> Path:
        """Ensure core `o3d` CLI entrypoint exists in repo; otherwise raise E2ESkipUnimplemented."""
        o3d_dir = self.repo_root / "o3d"
        has_cli = (o3d_dir / "__main__.py").is_file() or (o3d_dir / "cli.py").is_file()
        if not o3d_dir.is_dir() or not has_cli:
            raise E2ESkipUnimplemented("o3d CLI (__main__.py/cli.py) is not yet implemented in repo")
        return o3d_dir

    def get_closed_port(self) -> int:
        """Return an ephemeral loopback TCP port guaranteed to be closed on return."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def run_python(
        self,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        timeout: int | None = None,
        stdin_text: str | None = None,
        python_exe: str | None = None,
    ) -> CmdResult:
        """Run Python subprocess cleanly, capturing UTF-8 stdout/stderr."""
        run_env = self.sandbox_env() if env is None else dict(env)
        if "PYTHONPATH" not in run_env:
            run_env["PYTHONPATH"] = str(self.repo_root)
        run_env.setdefault("PYTHONUTF8", "1")
        run_env.setdefault("PYTHONIOENCODING", "utf-8")

        argv = [python_exe or self.python_executable, *args]
        eff_timeout = self.default_timeout if timeout is None else timeout
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                argv,
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=run_env,
                cwd=str(cwd or self.repo_root),
                timeout=eff_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"Command timed out after {eff_timeout}s: {argv}") from exc

        return CmdResult(
            argv=argv,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            duration_s=time.perf_counter() - t0,
            timed_out=False,
        )

    def run_o3d(
        self,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        timeout: int | None = None,
        stdin_text: str | None = None,
        raise_on_unimplemented: bool = True,
        use_console_script: bool = False,
    ) -> CmdResult:
        """Invoke `o3d` CLI subprocess (`python -m o3d ...` or installed script)."""
        run_env = self.sandbox_env() if env is None else dict(env)
        if use_console_script:
            exe = shutil.which("o3d", path=run_env.get("PATH"))
            if not exe:
                raise E2ESkipUnimplemented("Console script 'o3d' not found on PATH")
            argv = [exe, *args]
            eff_timeout = self.default_timeout if timeout is None else timeout
            t0 = time.perf_counter()
            try:
                proc = subprocess.run(
                    argv,
                    input=stdin_text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=run_env,
                    cwd=str(cwd or self.repo_root),
                    timeout=eff_timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError(f"Command timed out after {eff_timeout}s: {argv}") from exc
            res = CmdResult(
                argv=argv,
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                duration_s=time.perf_counter() - t0,
            )
        else:
            if raise_on_unimplemented and not (self.repo_root / "o3d").is_dir():
                raise E2ESkipUnimplemented("o3d package is not yet implemented in repo")
            res = self.run_python(
                ["-m", "o3d", *args],
                env=run_env,
                cwd=cwd or self.repo_root,
                timeout=timeout,
                stdin_text=stdin_text,
            )

        if raise_on_unimplemented:
            res.raise_if_unimplemented()
        return res

    def mcp_session(
        self,
        *,
        env: dict[str, str] | None = None,
        timeout: float = 15.0,
        use_console_script: bool = False,
    ) -> MCPSession:
        """Open a live stdio JSON-RPC 2.0 session with `omni3d-mcp`."""
        run_env = self.sandbox_env() if env is None else dict(env)
        if use_console_script:
            exe = shutil.which("omni3d-mcp", path=run_env.get("PATH"))
            if not exe:
                raise E2ESkipUnimplemented("Console script 'omni3d-mcp' not found on PATH")
            cmd = [exe]
        else:
            self.require_repo_path("o3d/mcp_server.py")
            cmd = [self.python_executable, "-m", "o3d.mcp_server"]
        return MCPSession(cmd, env=run_env, cwd=self.repo_root, timeout=timeout)

    # ------------------------------------------------------------------
    # Procedural Geometry & Media Generators (zero committed binary blobs)
    # ------------------------------------------------------------------

    def make_box_stl(
        self,
        path: Path | str | None = None,
        size: tuple[float, float, float] = (1.0, 1.0, 1.0),
        center: tuple[float, float, float] = (0.0, 0.0, 0.5),
        binary: bool = True,
    ) -> Path:
        """Generate a 100% watertight outward-oriented 12-triangle box STL."""
        target = Path(path) if path is not None else (self.out_dir / ("box.stl" if binary else "box_ascii.stl"))
        target.parent.mkdir(parents=True, exist_ok=True)

        sx, sy, sz = (float(size[0]), float(size[1]), float(size[2]))
        cx, cy, cz = (float(center[0]), float(center[1]), float(center[2]))
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        x0, x1 = cx - hx, cx + hx
        y0, y1 = cy - hy, cy + hy
        z0, z1 = cz - hz, cz + hz

        verts = [
            (x0, y0, z0),  # 0
            (x1, y0, z0),  # 1
            (x1, y1, z0),  # 2
            (x0, y1, z0),  # 3
            (x0, y0, z1),  # 4
            (x1, y0, z1),  # 5
            (x1, y1, z1),  # 6
            (x0, y1, z1),  # 7
        ]
        tris = [
            ((0, 0, -1), (0, 3, 2)),
            ((0, 0, -1), (0, 2, 1)),
            ((0, 0, 1), (4, 5, 6)),
            ((0, 0, 1), (4, 6, 7)),
            ((0, -1, 0), (0, 1, 5)),
            ((0, -1, 0), (0, 5, 4)),
            ((0, 1, 0), (2, 3, 7)),
            ((0, 1, 0), (2, 7, 6)),
            ((-1, 0, 0), (3, 0, 4)),
            ((-1, 0, 0), (3, 4, 7)),
            ((1, 0, 0), (1, 2, 6)),
            ((1, 0, 0), (1, 6, 5)),
        ]

        if binary:
            header = b"Omni3D E2E Watertight Box STL".ljust(80, b"\x00")[:80]
            chunks = [header, struct.pack("<I", len(tris))]
            for norm, (ia, ib, ic) in tris:
                va, vb, vc = verts[ia], verts[ib], verts[ic]
                chunks.append(struct.pack("<12fH", *norm, *va, *vb, *vc, 0))
            target.write_bytes(b"".join(chunks))
        else:
            lines = ["solid e2e_box"]
            for norm, (ia, ib, ic) in tris:
                va, vb, vc = verts[ia], verts[ib], verts[ic]
                lines.append(f"  facet normal {norm[0]:.6f} {norm[1]:.6f} {norm[2]:.6f}")
                lines.append("    outer loop")
                lines.append(f"      vertex {va[0]:.6f} {va[1]:.6f} {va[2]:.6f}")
                lines.append(f"      vertex {vb[0]:.6f} {vb[1]:.6f} {vb[2]:.6f}")
                lines.append(f"      vertex {vc[0]:.6f} {vc[1]:.6f} {vc[2]:.6f}")
                lines.append("    endloop")
                lines.append("  endfacet")
            lines.append("endsolid e2e_box\n")
            target.write_text("\n".join(lines), encoding="utf-8")
        return target

    def make_non_manifold_obj(self, path: Path | str | None = None) -> Path:
        """Generate an OBJ with a 3-face non-manifold fin edge and open boundary edges."""
        target = Path(path) if path is not None else (self.out_dir / "non_manifold.obj")
        target.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(
            [
                "# Procedural non-manifold fin mesh",
                "o NonManifoldFin",
                "v 0.0 0.0 0.0",
                "v 1.0 0.0 0.0",
                "v 0.5 1.0 0.0",
                "v 0.5 -1.0 0.0",
                "v 0.5 0.0 1.0",
                "f 1 2 3",
                "f 1 2 4",
                "f 1 2 5",
                "",
            ]
        )
        target.write_text(content, encoding="utf-8")
        return target

    def make_uv_overlap_obj(self, path: Path | str | None = None) -> Path:
        """Generate an OBJ containing two distinct 3D faces sharing identical overlapping UVs."""
        target = Path(path) if path is not None else (self.out_dir / "uv_overlap.obj")
        target.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(
            [
                "# Procedural 100% UV overlap mesh",
                "o UVOverlap",
                "v 0.0 0.0 0.0",
                "v 1.0 0.0 0.0",
                "v 0.0 1.0 0.0",
                "v 0.0 0.0 1.0",
                "v 1.0 0.0 1.0",
                "v 0.0 1.0 1.0",
                "vt 0.1 0.1",
                "vt 0.9 0.1",
                "vt 0.1 0.9",
                "f 1/1 2/2 3/3",
                "f 4/1 5/2 6/3",
                "",
            ]
        )
        target.write_text(content, encoding="utf-8")
        return target

    def make_floating_scene_spec(
        self,
        path: Path | str | None = None,
        float_z: float = 2.5,
    ) -> Path:
        """Write a synthetic JSON scene spec containing an unsupported floating object."""
        target = Path(path) if path is not None else (self.out_dir / "floating_scene_spec.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        spec = {
            "schema_version": "1.0",
            "domain": "D1",
            "units": "meters",
            "up_axis": "Z",
            "forward_axis": "-Y",
            "ground": {"id": "ground_plane", "z": 0.0},
            "objects": [
                {
                    "id": "ground_plane",
                    "kind": "plane",
                    "position": [0.0, 0.0, 0.0],
                    "size": [10.0, 10.0, 0.0],
                    "relation": "ground",
                },
                {
                    "id": "floating_cube",
                    "kind": "cube",
                    "position": [0.0, 0.0, float(float_z)],
                    "size": [1.0, 1.0, 1.0],
                    "support": None,
                    "relation": "stands_on",
                    "target": "ground_plane",
                },
            ],
        }
        target.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        return target

    def make_sample_wav(
        self,
        path: Path | str | None = None,
        duration_s: float = 2.0,
        sample_rate: int = 48000,
        freq_hz: float = 440.0,
        target_lufs: float | None = -14.0,
    ) -> Path:
        """Generate a 48 kHz 16-bit PCM WAV tone scaled near target integrated LUFS."""
        target = Path(path) if path is not None else (self.out_dir / "sample_48k.wav")
        target.parent.mkdir(parents=True, exist_ok=True)

        total_frames = max(1, int(round(duration_s * sample_rate)))
        if target_lufs is None:
            amp = 0.5
        else:
            amp = min(0.98, 10.0 ** ((float(target_lufs) + 3.0103) / 20.0))

        fade_samples = min(int(0.01 * sample_rate), total_frames // 10)
        pcm = bytearray(total_frames * 2)
        two_pi_f = 2.0 * math.pi * float(freq_hz)
        for i in range(total_frames):
            env = 1.0
            if fade_samples > 0:
                if i < fade_samples:
                    env = i / fade_samples
                elif i >= total_frames - fade_samples:
                    env = (total_frames - 1 - i) / fade_samples
            val = amp * env * math.sin(two_pi_f * (i / sample_rate))
            sample = max(-32767, min(32767, int(round(val * 32767.0))))
            struct.pack_into("<h", pcm, i * 2, sample)

        with wave.open(str(target), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(bytes(pcm))
        return target

    def make_rgba_cutout_and_depth(
        self,
        out_dir: Path | str | None = None,
        width: int = 128,
        height: int = 128,
    ) -> tuple[Path, Path]:
        """Generate RGBA cutout PNG (zero #FF00FF) and 16-bit grayscale depth PNG."""
        dest = Path(out_dir) if out_dir is not None else self.out_dir
        dest.mkdir(parents=True, exist_ok=True)
        cutout_path = dest / "cutout_rgba.png"
        depth_path = dest / "depth_16bit.png"

        try:
            from PIL import Image

            rgba = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            depth = Image.new("I;16", (width, height), 0)
            cx, cy = width / 2.0, height / 2.0
            rad = min(width, height) * 0.35
            rgba_px = rgba.load()
            depth_px = depth.load()
            for y in range(height):
                for x in range(width):
                    dx = x - cx
                    dy = y - cy
                    dist = math.hypot(dx, dy)
                    if dist <= rad:
                        r = int(40 + 180 * (x / max(1, width - 1)))
                        g = int(120 + 100 * (y / max(1, height - 1)))
                        b = 200
                        rgba_px[x, y] = (r, g, b, 255)
                        dval = int(60000 - 40000 * (dist / max(1.0, rad)))
                        depth_px[x, y] = max(1000, min(60000, dval))
                    else:
                        depth_px[x, y] = 1000
            rgba.save(cutout_path, format="PNG")
            depth.save(depth_path, format="PNG")
            return cutout_path, depth_path
        except ImportError:
            pass

        rgba_rows: list[bytes] = []
        depth_rows: list[bytes] = []
        cx, cy = width / 2.0, height / 2.0
        rad = min(width, height) * 0.35
        for y in range(height):
            r_row = bytearray([0])
            d_row = bytearray([0])
            for x in range(width):
                dist = math.hypot(x - cx, y - cy)
                if dist <= rad:
                    r = int(40 + 180 * (x / max(1, width - 1)))
                    g = int(120 + 100 * (y / max(1, height - 1)))
                    r_row.extend((r, g, 200, 255))
                    dval = max(1000, min(60000, int(60000 - 40000 * (dist / max(1.0, rad)))))
                else:
                    r_row.extend((0, 0, 0, 0))
                    dval = 1000
                d_row.extend(struct.pack(">H", dval))
            rgba_rows.append(bytes(r_row))
            depth_rows.append(bytes(d_row))

        cutout_path.write_bytes(_encode_png(width, height, 8, 6, b"".join(rgba_rows)))
        depth_path.write_bytes(_encode_png(width, height, 16, 0, b"".join(depth_rows)))
        return cutout_path, depth_path


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _encode_png(width: int, height: int, bit_depth: int, color_type: int, raw_scanlines: bytes) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    idat = zlib.compress(raw_scanlines, level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
