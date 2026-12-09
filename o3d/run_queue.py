"""Cross-process concurrency queue, RAM floor guard, and Job Object process manager."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any

# Bootstrap repo root when invoked directly via `python o3d/run_queue.py`
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _env_slots(name: str, default: int, max_val: int = 2) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return max(1, min(max_val, val))
    except ValueError:
        return default


LANE_ALIASES: dict[str, str] = {
    "web": "browser",
    "ai3d": "gpu",
}

LANES: dict[str, dict[str, Any]] = {
    "blender": {"slots": _env_slots("O3D_BLENDER_SLOTS", 1, max_val=2), "min_free_gb": 4.0},
    "gpu": {"slots": _env_slots("O3D_GPU_SLOTS", _env_slots("O3D_AI3D_SLOTS", 1, max_val=2), max_val=2), "min_free_gb": 4.0},
    "cpu": {"slots": _env_slots("O3D_CPU_SLOTS", 2, max_val=4), "min_free_gb": 2.0},
    "browser": {"slots": _env_slots("O3D_BROWSER_SLOTS", 1, max_val=2), "min_free_gb": 4.0},
}


def canonical_lane(lane: str) -> str:
    norm = str(lane or "blender").strip().lower()
    norm = LANE_ALIASES.get(norm, norm)
    if norm not in LANES:
        raise ValueError(f"Unknown queue lane '{lane}'. Valid lanes: {sorted(LANES)}")
    return norm


def _resolve_queue_dir() -> Path:
    env_dir = os.environ.get("O3D_QUEUE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    try:
        from o3d.config import get_config

        return get_config(probe_blender=False).queue_dir
    except Exception:
        env_home = os.environ.get("O3D_HOME", "").strip()
        if env_home:
            return (Path(env_home).expanduser() / "run_queue").resolve()
        cfg_file = Path.home() / ".omni3d" / "config.json"
        if cfg_file.is_file():
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(cfg, dict) and isinstance(cfg.get("home"), str) and cfg["home"].strip():
                    return (Path(cfg["home"]).expanduser() / "run_queue").resolve()
            except Exception:
                pass
        return (Path.home() / ".omni3d" / "run_queue").resolve()


def _ram_bytes_windows() -> tuple[int, int]:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
        return int(stat.ullTotalPhys), int(stat.ullAvailPhys)
    return 0, 0


def _ram_bytes_linux() -> tuple[int, int]:
    info: dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                parts = line.split(":", 1)
                if len(parts) != 2:
                    continue
                val_parts = parts[1].strip().split()
                if val_parts and val_parts[0].isdigit():
                    info[parts[0].strip()] = int(val_parts[0]) * 1024
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        return total, avail
    except OSError:
        return 0, 0


def _ram_bytes_macos() -> tuple[int, int]:
    total = 0
    avail = 0
    try:
        out_t = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=3).strip()
        total = int(out_t)
    except Exception:
        pass
    try:
        out_v = subprocess.check_output(["vm_stat"], text=True, timeout=3)
        page_size = 4096
        for line in out_v.splitlines():
            if "page size of" in line:
                digits = "".join(ch for ch in line if ch.isdigit())
                if digits:
                    page_size = int(digits)
            elif line.startswith("Pages free:") or line.startswith("Pages inactive:") or line.startswith("Pages speculative:"):
                val = line.split(":", 1)[1].strip().rstrip(".")
                if val.isdigit():
                    avail += int(val) * page_size
    except Exception:
        pass
    return total, avail


def free_ram_gb() -> float:
    if sys.platform == "win32":
        _, avail = _ram_bytes_windows()
    elif sys.platform == "darwin":
        _, avail = _ram_bytes_macos()
    else:
        _, avail = _ram_bytes_linux()
    return round(avail / (1024.0**3), 3) if avail > 0 else 8.0


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        SYNCHRONIZE = 0x00100000
        WAIT_TIMEOUT = 0x00000102
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not handle:
            err = ctypes.GetLastError()
            return err == 5  # ERROR_ACCESS_DENIED means process exists
        try:
            res = kernel32.WaitForSingleObject(handle, 0)
            return res == WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False


def _try_lock_file(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False


def _unlock_file(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


def _create_kill_on_close_job() -> int | None:
    if sys.platform != "win32":
        return None

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        job,
        JobObjectExtendedLimitInformation,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        kernel32.CloseHandle(job)
        return None
    return int(job)


def _assign_process_to_job(job: int | None, proc: subprocess.Popen[Any]) -> None:
    if sys.platform != "win32" or not job:
        return
    try:
        ctypes.windll.kernel32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle)))
    except Exception:
        pass


def _close_win_handle(handle: int | None) -> None:
    if sys.platform != "win32" or not handle:
        return
    try:
        ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))
    except Exception:
        pass


def compute_silent_ecore_mask(num_e_cores: int = 4, total_cpus: int | None = None) -> int:
    """Compute a CPU affinity bitmask targeting efficiency cores (trailing logical CPUs).

    On hybrid Intel 6P+8E (20 logical CPUs: 0..11 P-cores, 12..19 E-cores) or similar
    architectures, selecting trailing E-cores keeps CPU thermals & fan acoustics minimal
    while GPU OptiX handles raytracing.
    """
    n = max(1, int(num_e_cores))
    total = int(total_cpus if total_cpus is not None else (os.cpu_count() or 8))
    if total >= 20 and n <= 8:
        indices = list(range(12, min(total, 12 + n)))
    elif total > n:
        indices = list(range(total - n, total))
    else:
        indices = list(range(total))
    mask = 0
    for idx in indices:
        mask |= 1 << idx
    return mask


def _apply_windows_silent_affinity(proc: subprocess.Popen[Any], num_e_cores: int) -> bool:
    if sys.platform != "win32" or num_e_cores <= 0:
        return False
    try:
        mask = compute_silent_ecore_mask(num_e_cores)
        kernel32 = ctypes.windll.kernel32
        ok_aff = bool(kernel32.SetProcessAffinityMask(wintypes.HANDLE(int(proc._handle)), ctypes.c_size_t(mask)))
        BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
        ok_prio = bool(kernel32.SetPriorityClass(wintypes.HANDLE(int(proc._handle)), BELOW_NORMAL_PRIORITY_CLASS))
        return ok_aff and ok_prio
    except Exception:
        return False


class Slot:
    """Cross-process FIFO slot lock context manager for a queue lane."""

    def __init__(
        self,
        lane: str = "blender",
        label: str = "",
        min_free_gb: float | None = None,
        acquire_timeout: float | None = None,
        queue_dir: str | Path | None = None,
    ) -> None:
        self.lane = canonical_lane(lane)
        self.label = label or f"pid:{os.getpid()}"
        lane_cfg = LANES[self.lane]
        self.num_slots = int(lane_cfg["slots"])
        self.min_free_gb = float(lane_cfg["min_free_gb"] if min_free_gb is None else min_free_gb)
        self.acquire_timeout = acquire_timeout
        self.queue_dir = Path(queue_dir).resolve() if queue_dir else _resolve_queue_dir()
        self.lane_dir = self.queue_dir / self.lane
        self.wait_dir = self.lane_dir / "wait"
        self.slot_name: str | None = None
        self._lock_fd: int | None = None
        self._who_path: Path | None = None
        self._ticket_path: Path | None = None
        self._reentrant = False
        self._prev_held: str | None = None

    def _prune_dead_tickets(self) -> list[Path]:
        tickets: list[Path] = []
        if not self.wait_dir.is_dir():
            return tickets
        for tk in sorted(self.wait_dir.glob("*.tk")):
            try:
                data = json.loads(tk.read_text(encoding="utf-8"))
                tk_pid = int(data.get("pid", 0))
                if not _pid_alive(tk_pid):
                    tk.unlink(missing_ok=True)
                    continue
                tickets.append(tk)
            except Exception:
                try:
                    if time.time() - tk.stat().st_mtime > 30.0:
                        tk.unlink(missing_ok=True)
                except OSError:
                    pass
        return tickets

    def _try_acquire_any_slot(self) -> bool:
        for idx in range(self.num_slots):
            lock_path = self.lane_dir / f"slot{idx}.lock"
            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
            try:
                # Ensure 1 byte exists for Windows msvcrt byte-range locking
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"0")
                if _try_lock_file(fd):
                    self._lock_fd = fd
                    self.slot_name = f"slot{idx}"
                    self._who_path = self.lane_dir / f"slot{idx}.who"
                    meta = {
                        "pid": os.getpid(),
                        "lane": self.lane,
                        "slot": self.slot_name,
                        "label": self.label,
                        "since": time.time(),
                        "cwd": os.getcwd(),
                    }
                    self._who_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
                    return True
            except Exception:
                pass
            os.close(fd)
        return False

    @staticmethod
    def _parse_held_lanes(raw: str | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for tok in (raw or "").split(","):
            tok = tok.strip()
            if not tok or ":" not in tok:
                continue
            lane_name = tok.split(":", 1)[0].strip()
            if lane_name:
                out[lane_name] = tok
        return out

    def __enter__(self) -> "Slot":
        held_map = self._parse_held_lanes(os.environ.get("O3D_QUEUE_HELD"))
        if self.lane in held_map:
            self._reentrant = True
            parts = held_map[self.lane].split(":", 2)
            self.slot_name = parts[1] if len(parts) > 1 else "reentrant"
            return self

        self.lane_dir.mkdir(parents=True, exist_ok=True)
        self.wait_dir.mkdir(parents=True, exist_ok=True)

        tk_name = f"{time.time_ns():020d}_{os.getpid()}.tk"
        self._ticket_path = self.wait_dir / tk_name
        self._ticket_path.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "label": self.label,
                    "since": time.time(),
                    "cwd": os.getcwd(),
                }
            )
            + "\n",
            encoding="utf-8",
        )

        deadline = None if self.acquire_timeout is None else (time.monotonic() + max(0.0, self.acquire_timeout))
        try:
            while True:
                tickets = self._prune_dead_tickets()
                head_ok = (not tickets) or (tickets[0] == self._ticket_path)
                ram_ok = free_ram_gb() >= self.min_free_gb
                if head_ok and ram_ok and self._try_acquire_any_slot():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"Timed out waiting for queue slot on lane '{self.lane}' "
                        f"(free_ram_gb={free_ram_gb()}, min_free_gb={self.min_free_gb})"
                    )
                time.sleep(0.25)
        except Exception:
            if self._ticket_path:
                self._ticket_path.unlink(missing_ok=True)
                self._ticket_path = None
            raise

        if self._ticket_path:
            self._ticket_path.unlink(missing_ok=True)
            self._ticket_path = None

        self._prev_held = os.environ.get("O3D_QUEUE_HELD")
        updated_map = self._parse_held_lanes(self._prev_held)
        updated_map[self.lane] = f"{self.lane}:{self.slot_name}:{os.getpid()}"
        os.environ["O3D_QUEUE_HELD"] = ",".join(updated_map.values())
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._ticket_path:
            self._ticket_path.unlink(missing_ok=True)
            self._ticket_path = None

        if self._reentrant:
            return

        if self._prev_held is None:
            os.environ.pop("O3D_QUEUE_HELD", None)
        else:
            os.environ["O3D_QUEUE_HELD"] = self._prev_held

        if self._who_path:
            self._who_path.unlink(missing_ok=True)
            self._who_path = None

        if self._lock_fd is not None:
            _unlock_file(self._lock_fd)
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None

    def run(
        self,
        cmd: list[str] | str,
        *,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
        cwd: str | Path | None = None,
        capture: bool = False,
        below_normal: bool = False,
        silent_ecores: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        child_env = os.environ.copy()
        if env:
            child_env.update(env)
        child_held = self._parse_held_lanes(child_env.get("O3D_QUEUE_HELD"))
        child_held[self.lane] = f"{self.lane}:{self.slot_name or 'slot0'}:{os.getpid()}"
        child_env["O3D_QUEUE_HELD"] = ",".join(child_held.values())

        popen_kwargs: dict[str, Any] = {
            "env": child_env,
            "cwd": str(cwd) if cwd else None,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if capture:
            popen_kwargs["stdout"] = subprocess.PIPE
            popen_kwargs["stderr"] = subprocess.PIPE

        use_below_normal = bool(below_normal or int(silent_ecores or 0) > 0)
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if capture else 0
            if use_below_normal:
                flags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
            if flags:
                popen_kwargs["creationflags"] = flags
        else:
            popen_kwargs["start_new_session"] = True

        job = _create_kill_on_close_job()
        proc = subprocess.Popen(cmd, shell=isinstance(cmd, str), **popen_kwargs)
        _assign_process_to_job(job, proc)
        if int(silent_ecores or 0) > 0:
            _apply_windows_silent_affinity(proc, int(silent_ecores))
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            if sys.platform == "win32":
                try:
                    proc.kill()
                except Exception:
                    pass
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            try:
                stdout, stderr = proc.communicate(timeout=5)
            except Exception:
                stdout, stderr = "", ""
            raise subprocess.TimeoutExpired(cmd, timeout or 0, output=stdout, stderr=stderr)
        finally:
            _close_win_handle(job)


def slot(
    lane: str = "blender",
    label: str = "",
    min_free_gb: float | None = None,
    acquire_timeout: float | None = None,
    queue_dir: str | Path | None = None,
) -> Slot:
    return Slot(
        lane=lane,
        label=label,
        min_free_gb=min_free_gb,
        acquire_timeout=acquire_timeout,
        queue_dir=queue_dir,
    )


def run(
    cmd: list[str] | str,
    *,
    lane: str = "blender",
    label: str = "",
    timeout: float | None = None,
    env: dict[str, str] | None = None,
    cwd: str | Path | None = None,
    capture: bool = False,
    min_free_gb: float | None = None,
    acquire_timeout: float | None = None,
    queue_dir: str | Path | None = None,
    below_normal: bool = False,
    silent_ecores: int = 0,
) -> subprocess.CompletedProcess[str]:
    with Slot(
        lane=lane,
        label=label,
        min_free_gb=min_free_gb,
        acquire_timeout=acquire_timeout,
        queue_dir=queue_dir,
    ) as active_slot:
        return active_slot.run(
            cmd,
            timeout=timeout,
            env=env,
            cwd=cwd,
            capture=capture,
            below_normal=below_normal,
            silent_ecores=silent_ecores,
        )


def get_status(queue_dir: str | Path | None = None) -> dict[str, Any]:
    qdir = Path(queue_dir).resolve() if queue_dir else _resolve_queue_dir()
    lanes_out: dict[str, Any] = {}
    for lane_name, cfg in LANES.items():
        ldir = qdir / lane_name
        wdir = ldir / "wait"
        holders: list[dict[str, Any]] = []
        for idx in range(int(cfg["slots"])):
            who_path = ldir / f"slot{idx}.who"
            lock_path = ldir / f"slot{idx}.lock"
            busy = False
            holder_info: dict[str, Any] | None = None
            if lock_path.is_file():
                fd = os.open(str(lock_path), os.O_RDWR, 0o666)
                try:
                    if _try_lock_file(fd):
                        _unlock_file(fd)
                    else:
                        busy = True
                finally:
                    os.close(fd)
            if who_path.is_file():
                try:
                    data = json.loads(who_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and _pid_alive(int(data.get("pid", 0))):
                        holder_info = data
                except Exception:
                    pass
            if busy or holder_info is not None:
                holders.append(holder_info or {"slot": f"slot{idx}", "busy": True})

        waiting = 0
        if wdir.is_dir():
            for tk in wdir.glob("*.tk"):
                try:
                    data = json.loads(tk.read_text(encoding="utf-8"))
                    if _pid_alive(int(data.get("pid", 0))):
                        waiting += 1
                except Exception:
                    pass

        lanes_out[lane_name] = {
            "slots": int(cfg["slots"]),
            "min_free_gb": float(cfg["min_free_gb"]),
            "active": len(holders),
            "holders": holders,
            "waiting": waiting,
        }

    return {
        "queue_dir": str(qdir),
        "free_ram_gb": free_ram_gb(),
        "lanes": lanes_out,
    }


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    cmd_args: list[str] = []
    if "--" in raw_args:
        idx = raw_args.index("--")
        opt_args = raw_args[:idx]
        cmd_args = raw_args[idx + 1 :]
    else:
        opt_args = raw_args

    parser = argparse.ArgumentParser(prog="o3d.run_queue", description="Omni3D cross-process queue runner")
    parser.add_argument("positional_lane", nargs="?", help="Optional positional lane before --")
    parser.add_argument("--lane", default=None, help="Queue lane: blender, ai3d, browser (or web)")
    parser.add_argument("--label", default="", help="Human-readable label for queue ticket")
    parser.add_argument("--min-free-gb", type=float, default=None, help="Minimum free RAM in GB")
    parser.add_argument("--timeout", type=float, default=None, help="Command execution timeout in seconds")
    parser.add_argument("--acquire-timeout", type=float, default=None, help="Slot wait timeout in seconds")
    parser.add_argument(
        "--silent-ecores",
        type=int,
        default=0,
        help="Pin child process to N efficiency cores + BELOW_NORMAL priority for quiet GPU rendering",
    )
    parser.add_argument("--status", action="store_true", help="Print queue status and exit")
    parser.add_argument("--json", action="store_true", help="Format --status output as JSON")
    ns = parser.parse_args(opt_args)

    if ns.status:
        st = get_status()
        if ns.json:
            print(json.dumps(st, indent=2))
        else:
            print(f"Queue dir: {st['queue_dir']} | Free RAM: {st['free_ram_gb']} GB")
            for lname, linfo in st["lanes"].items():
                print(
                    f"  - {lname}: active={linfo['active']}/{linfo['slots']} "
                    f"waiting={linfo['waiting']} min_free_gb={linfo['min_free_gb']}"
                )
        return 0

    if not cmd_args:
        parser.error("Command required after '--' unless --status is specified")

    lane_name = ns.lane or ns.positional_lane or "blender"
    try:
        lane_name = canonical_lane(lane_name)
    except ValueError as exc:
        parser.error(str(exc))
    proc = run(
        cmd_args,
        lane=lane_name,
        label=ns.label or Path(cmd_args[0]).name,
        timeout=ns.timeout,
        min_free_gb=ns.min_free_gb,
        acquire_timeout=ns.acquire_timeout,
        capture=False,
        silent_ecores=int(ns.silent_ecores or 0),
    )
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())