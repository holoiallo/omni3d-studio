"""Hardware/cloud compute router and cross-platform Python Colab hybrid chunk renderer."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any
import urllib.parse
import uuid
import zipfile

from o3d.config import O3DConfig, discover_all_blenders, get_config, load_user_config
from o3d.run_queue import Slot

COLAB_DEFAULT_ENDPOINT = "https://colaboratory.googleapis.com/mcp"

COLAB_SPECS: dict[str, dict[str, str]] = {
    "gpu_t4": {"accelerator": "T4", "shape": "SHAPE_STANDARD", "variant": "VARIANT_GPU"},
    "gpu_t4_highmem": {"accelerator": "T4", "shape": "SHAPE_HIGHMEM", "variant": "VARIANT_GPU"},
    "gpu_l4": {"accelerator": "L4", "shape": "SHAPE_STANDARD", "variant": "VARIANT_GPU"},
    "gpu_a100": {"accelerator": "A100", "shape": "SHAPE_STANDARD", "variant": "VARIANT_GPU"},
    "cpu": {"accelerator": "NONE", "shape": "SHAPE_STANDARD", "variant": "VARIANT_CPU"},
}

AUTO_SPEC_ORDER: tuple[str, ...] = ("gpu_a100", "gpu_l4", "gpu_t4_highmem", "gpu_t4")

# Uses __import__("bpy") so o3d/ contains zero literal bpy-import statement.
INNER_RENDER_PY = r"""
import math
import os
import sys
import time

bpy = __import__("bpy")


def main():
    t0 = time.time()
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    opts = dict(a.split("=", 1) for a in argv if "=" in a)
    frames = [int(x) for x in opts["frames"].split(",") if x.strip()]
    out_dir = opts["out_dir"]
    smoke = opts.get("smoke", "0") == "1"
    force_cuda = opts.get("force_cuda", "0") == "1"
    output_format = opts.get("format", "PNG").strip().upper()
    depth = opts.get("depth", "").strip()
    exr_codec = opts.get("exr_codec", "ZIP").strip().upper()

    os.makedirs(out_dir, exist_ok=True)

    if smoke:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        bpy.ops.mesh.primitive_plane_add(size=10)
        bpy.ops.mesh.primitive_monkey_add(location=(0, 0, 1.1))
        mo = bpy.context.object
        mo.rotation_euler = (0, 0, 0)
        mo.keyframe_insert(data_path="rotation_euler", frame=1)
        mo.rotation_euler = (0, 0, math.radians(360))
        mo.keyframe_insert(data_path="rotation_euler", frame=120)
        bpy.ops.object.light_add(type="AREA", location=(3, -3, 5))
        bpy.context.object.data.energy = 800
        bpy.ops.object.camera_add(location=(4.5, -4.5, 3.0))
        cam = bpy.context.object
        cam.rotation_euler = (math.radians(66), 0, math.radians(45))
        sc.camera = cam

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    if opts.get("samples"):
        sc.cycles.samples = int(opts["samples"])
    elif smoke:
        sc.cycles.samples = 8
    sc.cycles.use_denoising = opts.get("denoise", "1") != "0"

    if opts.get("res"):
        rx, ry = [int(v) for v in opts["res"].split("x")]
        sc.render.resolution_x, sc.render.resolution_y = rx, ry
    elif smoke:
        sc.render.resolution_x, sc.render.resolution_y = 480, 270

    img = sc.render.image_settings
    if output_format == "OPEN_EXR_MULTILAYER":
        if hasattr(img, "media_type"):
            img.media_type = "MULTI_LAYER_IMAGE"
        img.file_format = "OPEN_EXR_MULTILAYER"
        img.color_depth = depth or "16"
        if hasattr(img, "exr_codec"):
            img.exr_codec = exr_codec or "ZIP"
        ext = "exr"
    else:
        if hasattr(img, "media_type"):
            img.media_type = "IMAGE"
        img.file_format = "PNG"
        if depth:
            img.color_depth = depth
        ext = "png"

    sc.render.use_file_extension = True
    sc.render.use_persistent_data = True
    if hasattr(sc.render, "compositor_device"):
        sc.render.compositor_device = "CPU"

    chosen = None
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        candidates = ("CUDA",) if force_cuda else ("OPTIX", "CUDA")
        for backend in candidates:
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                devs = [d for d in prefs.devices if d.type == backend]
                if devs:
                    for d in prefs.devices:
                        d.use = d.type == backend
                    chosen = backend
                    break
            except Exception:
                continue
        sc.cycles.device = "GPU" if chosen else "CPU"
        print("CYCLE_DEVICE", sc.cycles.device, chosen, flush=True)
    except Exception as exc:
        print("GPU_FALLBACK_CPU", exc, flush=True)
        sc.cycles.device = "CPU"

    for idx, frame_num in enumerate(frames, 1):
        sc.frame_set(frame_num)
        sc.render.filepath = os.path.join(out_dir, f"frame_{frame_num:06d}.{ext}")
        bpy.ops.render.render(write_still=True)
        if idx == 1 or idx % 10 == 0 or idx == len(frames):
            print(f"FRAME_OK {idx}/{len(frames)} f={frame_num:06d}", flush=True)

    print(f"RENDER_DONE count={len(frames)} render_s={round(time.time() - t0, 2)}", flush=True)


if __name__ == "__main__":
    main()
"""

CHUNK_WORKER_PY = r"""
import base64
import glob
import os
import re
import shutil
import subprocess
import tarfile
import time
import urllib.request
import zipfile

MIRROR = "https://download.blender.org/release"
DRIVE = "/content/drive/MyDrive"
APPS = os.path.join(DRIVE, "omni3d/apps") if os.path.isdir(DRIVE) else "/content/omni3d/apps"
DEFAULT_SERIES = ("Blender5.3", "Blender5.0", "Blender4.5", "Blender4.2")


def sh(cmd_list, check=True):
    p = subprocess.run(cmd_list, capture_output=True, text=True)
    if p.returncode != 0 and check:
        print("STDOUT:", (p.stdout or "")[-800:])
        print("STDERR:", (p.stderr or "")[-1200:])
        raise RuntimeError(f"command failed ({p.returncode}): {cmd_list[:4]}")
    return p


def pick_blender(series):
    try:
        req = urllib.request.Request(f"{MIRROR}/{series}/", headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    except Exception:
        return None
    ver = series.replace("Blender", "")
    names = sorted(set(re.findall(rf"blender-{re.escape(ver)}\.\d+-linux-x64\.tar\.xz", html)))
    return names[-1] if names else None


def ensure_blender(preferred_series=""):
    if preferred_series:
        ver = preferred_series.replace("Blender", "")
        got = sorted(glob.glob(f"/content/blender-{ver}*/blender"))
        if got:
            return got[-1], "reuse"
    got = sorted(glob.glob("/content/blender-*/blender"))
    if got and not preferred_series:
        return got[-1], "reuse"

    os.makedirs(APPS, exist_ok=True)
    candidates = [preferred_series] + [s for s in DEFAULT_SERIES if s != preferred_series] if preferred_series else list(DEFAULT_SERIES)
    picked_series, picked_name = None, None
    for s in candidates:
        n = pick_blender(s)
        if n:
            picked_series, picked_name = s, n
            break

    if not picked_name:
        sh(["apt-get", "-qq", "update"], check=False)
        sh(["apt-get", "-qq", "install", "-y", "blender"], check=False)
        b = shutil.which("blender")
        if not b:
            raise RuntimeError("failed to install blender via mirror or apt")
        return b, "apt"

    tarball = os.path.join(APPS, picked_name)
    if not os.path.exists(tarball) or os.path.getsize(tarball) < 100_000_000:
        url = f"{MIRROR}/{picked_series}/{picked_name}"
        part = tarball + ".part"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(part, "wb") as out_f:
            while True:
                buf = resp.read(2 * 1024 * 1024)
                if not buf:
                    break
                out_f.write(buf)
        os.replace(part, tarball)

    with tarfile.open(tarball, mode="r:*") as tf:
        tf.extractall("/content")
    ver_prefix = picked_series.replace("Blender", "")
    got = sorted(glob.glob(f"/content/blender-{ver_prefix}*/blender")) or sorted(glob.glob("/content/blender-*/blender"))
    if not got:
        raise RuntimeError("Blender binary missing after extraction")
    b = got[-1]
    os.chmod(b, 0o755)
    return b, "downloaded"


def main():
    t0 = time.time()
    blend_path = os.environ.get("O3D_BLEND_PATH", "").strip()
    frames_csv = os.environ.get("O3D_FRAMES", "").strip()
    frames = [int(x) for x in frames_csv.split(",") if x.strip()]
    out_zip = os.environ.get("O3D_OUT_ZIP", "/content/job/chunk.zip")
    preferred_series = os.environ.get("O3D_BLENDER_SERIES", "").strip()
    samples = os.environ.get("O3D_SAMPLES", "").strip()
    res = os.environ.get("O3D_RES", "").strip()
    depth = os.environ.get("O3D_DEPTH", "").strip()
    output_format = os.environ.get("O3D_FORMAT", "PNG").strip().upper()
    exr_codec = os.environ.get("O3D_EXR_CODEC", "ZIP").strip().upper()
    min_bytes = int(os.environ.get("O3D_MIN_BYTES", "500"))
    inner_b64 = os.environ.get("O3D_INNER_PY_B64", "").strip()
    if not inner_b64:
        raise RuntimeError("O3D_INNER_PY_B64 missing")

    smoke = not blend_path
    bl, how = ensure_blender(preferred_series)
    print("BLENDER", bl, how, "frames=", len(frames), flush=True)

    frames_dir = f"/content/job/frames_{os.path.splitext(os.path.basename(out_zip))[0]}"
    worker_py = "/content/job/inner_render_run.py"
    os.makedirs(os.path.dirname(worker_py), exist_ok=True)
    os.makedirs(os.path.dirname(out_zip), exist_ok=True)
    with open(worker_py, "wb") as f:
        f.write(base64.b64decode(inner_b64))

    def _run_blender(force_cuda):
        shutil.rmtree(frames_dir, ignore_errors=True)
        os.makedirs(frames_dir, exist_ok=True)
        args = [
            f"frames={frames_csv}",
            f"out_dir={frames_dir}",
            f"smoke={1 if smoke else 0}",
            f"force_cuda={1 if force_cuda else 0}",
            f"format={output_format}",
            f"exr_codec={exr_codec}",
        ]
        if samples:
            args.append(f"samples={samples}")
        if res:
            args.append(f"res={res}")
        if depth:
            args.append(f"depth={depth}")
        cmd = [bl, "-b"]
        cmd.append("--factory-startup" if smoke else blend_path)
        cmd.extend(["-P", worker_py, "--", *args])
        p = sh(cmd, check=True)
        print((p.stdout or "")[-1200:], flush=True)

    try:
        _run_blender(force_cuda=False)
    except Exception as exc:
        print("OPTIX_RETRY_WITH_CUDA:", exc, flush=True)
        _run_blender(force_cuda=True)

    ext = "exr" if output_format == "OPEN_EXR_MULTILAYER" else "png"
    expected = [f"frame_{f:06d}.{ext}" for f in frames]
    bad = [
        n for n in expected
        if not os.path.exists(os.path.join(frames_dir, n)) or os.path.getsize(os.path.join(frames_dir, n)) < min_bytes
    ]
    if bad:
        raise RuntimeError(f"missing/corrupt rendered frames: {bad[:10]}")

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_STORED) as zf:
        for n in expected:
            zf.write(os.path.join(frames_dir, n), arcname=n)

    shutil.rmtree(frames_dir, ignore_errors=True)
    print(f"CHUNK_OK {out_zip} {len(expected)} {os.path.getsize(out_zip)} elapsed={round(time.time() - t0, 1)}s", flush=True)


if __name__ == "__main__":
    main()
"""


def eevee_engine_for_version(ver_tuple: tuple[int, int, int] | list[int] | None) -> str:
    if not ver_tuple or len(ver_tuple) < 2:
        return "BLENDER_EEVEE"
    t = (tuple(int(x) for x in ver_tuple[:3]) + (0, 0, 0))[:3]
    if t >= (5, 0, 0):
        return "BLENDER_EEVEE"
    if t >= (4, 2, 0):
        return "BLENDER_EEVEE_NEXT"
    return "BLENDER_EEVEE"


def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                val = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
                if val:
                    return val
        except OSError:
            pass
    elif sys.platform == "darwin":
        try:
            out = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True, timeout=3).strip()
            if out:
                return out
        except Exception:
            pass
    else:
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.lower().startswith("model name") and ":" in line:
                        return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine() or "unknown"


def _ram_total_free_bytes() -> tuple[int, int]:
    if sys.platform == "win32":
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
    if sys.platform == "darwin":
        total = 0
        avail = 0
        try:
            total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=3).strip())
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
                elif line.startswith(("Pages free:", "Pages inactive:", "Pages speculative:")):
                    val = line.split(":", 1)[1].strip().rstrip(".")
                    if val.isdigit():
                        avail += int(val) * page_size
        except Exception:
            pass
        return total, avail
    info: dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if ":" in line:
                    k, v = line.split(":", 1)
                    tok = v.strip().split()
                    if tok and tok[0].isdigit():
                        info[k.strip()] = int(tok[0]) * 1024
        return info.get("MemTotal", 0), info.get("MemAvailable", info.get("MemFree", 0))
    except OSError:
        return 0, 0


def _win_program_files() -> str | None:
    if sys.platform != "win32":
        return None
    for k in ("ProgramFiles", "PROGRAMFILES", "ProgramW6432", "PROGRAMW6432"):
        val = os.environ.get(k, "").strip()
        if val:
            return val
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_PROGRAM_FILES = 0x0026
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0026, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    sys_root = os.environ.get("SystemRoot", "").strip()
    if sys_root:
        return str(Path(Path(sys_root).anchor) / "Program Files")
    return None


def _probe_nvidia_gpus() -> list[dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe and sys.platform == "win32":
        sys_root = os.environ.get("SystemRoot", "").strip()
        if sys_root:
            cand = Path(sys_root) / "System32" / "nvidia-smi.exe"
            if cand.is_file():
                exe = str(cand)
    if not exe:
        return []
    env = os.environ.copy()
    if sys.platform == "win32":
        pf = _win_program_files()
        if pf:
            env.setdefault("ProgramFiles", pf)
            env.setdefault("PROGRAMFILES", pf)
            env.setdefault("ProgramW6432", pf)
            env.setdefault("PROGRAMW6432", pf)
    kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "timeout": 5, "env": env}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                exe,
                "--query-gpu=name,memory.total,memory.free,driver_version,compute_cap",
                "--format=csv,noheader,nounits",
            ],
            **kwargs,
        )
        if proc.returncode != 0:
            return []
    except Exception:
        return []

    gpus: list[dict[str, Any]] = []
    for idx, line in enumerate((proc.stdout or "").splitlines()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        try:
            vram_total = int(float(parts[1]))
            vram_free = int(float(parts[2]))
        except ValueError:
            vram_total = 0
            vram_free = 0
        cap_str = parts[4]
        try:
            cap_val = float(cap_str)
        except ValueError:
            cap_val = 0.0
        backends = ["OPTIX", "CUDA"] if cap_val >= 5.0 else ["CUDA"]
        gpus.append(
            {
                "index": idx,
                "name": parts[0],
                "vendor": "nvidia",
                "vram_total_mib": vram_total,
                "vram_free_mib": vram_free,
                "driver_version": parts[3],
                "compute_cap": cap_str,
                "backends": backends,
            }
        )
    return gpus


def _probe_apple_metal_gpus(ram_total_mib: int) -> list[dict[str, Any]]:
    if sys.platform != "darwin" or platform.machine().lower() not in {"arm64", "aarch64"}:
        return []
    name = "Apple Silicon GPU"
    try:
        out = subprocess.check_output(["system_profiler", "SPDisplaysDataType", "-json"], text=True, timeout=5)
        data = json.loads(out)
        displays = data.get("SPDisplaysDataType") or []
        if displays and isinstance(displays[0], dict):
            name = str(displays[0].get("sppci_model") or name)
    except Exception:
        pass
    budget_mib = int(ram_total_mib * 0.65)
    return [
        {
            "index": 0,
            "name": name,
            "vendor": "apple",
            "vram_total_mib": budget_mib,
            "vram_free_mib": budget_mib,
            "driver_version": platform.mac_ver()[0],
            "compute_cap": "metal",
            "backends": ["METAL"],
        }
    ]


def _probe_other_gpus() -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    if shutil.which("rocm-smi") or shutil.which("amd-smi"):
        gpus.append(
            {
                "index": 0,
                "name": "AMD ROCm GPU",
                "vendor": "amd",
                "vram_total_mib": 8192,
                "vram_free_mib": 8192,
                "driver_version": "",
                "compute_cap": "hip",
                "backends": ["HIP"],
            }
        )
    elif shutil.which("sycl-ls"):
        gpus.append(
            {
                "index": 0,
                "name": "Intel oneAPI GPU",
                "vendor": "intel",
                "vram_total_mib": 8192,
                "vram_free_mib": 8192,
                "driver_version": "",
                "compute_cap": "oneapi",
                "backends": ["ONEAPI"],
            }
        )
    return gpus


def probe_hardware(simulate_cpu: bool | None = None) -> dict[str, Any]:
    if simulate_cpu is None:
        env_sim = os.environ.get("O3D_SIMULATE_CPU", "").strip().lower()
        if env_sim in {"1", "true", "yes", "on"}:
            sim_cpu = True
        elif env_sim in {"0", "false", "no", "off"}:
            sim_cpu = False
        else:
            sim_cpu = get_config(probe_blender=False).simulate_cpu
    else:
        sim_cpu = bool(simulate_cpu)

    ram_total_b, ram_free_b = _ram_total_free_bytes()
    ram_total_mib = int(ram_total_b / (1024 * 1024)) if ram_total_b else 0
    ram_free_mib = int(ram_free_b / (1024 * 1024)) if ram_free_b else 0

    if sim_cpu:
        gpus: list[dict[str, Any]] = []
    else:
        gpus = _probe_nvidia_gpus()
        if not gpus:
            gpus = _probe_apple_metal_gpus(ram_total_mib)
        if not gpus:
            gpus = _probe_other_gpus()

    if gpus:
        preferred_backend = gpus[0]["backends"][0]
        cycles_device = "GPU"
    else:
        preferred_backend = "CPU"
        cycles_device = "CPU"

    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "arch": platform.machine(),
        "cpu_name": _cpu_name(),
        "cpu_logical_cores": os.cpu_count() or 1,
        "ram_total_gb": round(ram_total_b / (1024.0**3), 2) if ram_total_b else 0.0,
        "ram_free_gb": round(ram_free_b / (1024.0**3), 2) if ram_free_b else 0.0,
        "ram_total_mib": ram_total_mib,
        "ram_free_mib": ram_free_mib,
        "simulate_cpu": sim_cpu,
        "gpus": gpus,
        "preferred_backend": preferred_backend,
        "cycles_device": cycles_device,
    }


def discover_blender_info(
    explicit_path: str | Path | None = None,
    probe_all: bool = True,
) -> dict[str, Any]:
    candidates = discover_all_blenders(explicit_path=explicit_path)
    if not candidates:
        return {
            "found": False,
            "path": None,
            "version": None,
            "version_tuple": [0, 0, 0],
            "supported": False,
            "eevee_engine_id": "BLENDER_EEVEE",
            "discovery_source": None,
            "all_candidates": [],
        }
    best = candidates[0]
    return {
        "found": True,
        "path": best["path"],
        "version": best["version"],
        "version_tuple": best["version_tuple"],
        "supported": best["supported"],
        "eevee_engine_id": eevee_engine_for_version(best["version_tuple"]),
        "discovery_source": best["discovery_source"],
        "all_candidates": candidates if probe_all else [best],
    }


def discover_remote_nodes(config: O3DConfig | dict[str, Any] | None = None) -> dict[str, Any]:
    cfg_obj = config if isinstance(config, O3DConfig) else get_config(probe_blender=False)
    user_cfg = config if isinstance(config, dict) else load_user_config(cfg_obj.config_path)

    colab_profiles: list[dict[str, Any]] = []
    colab_cfg_path: Path | None = cfg_obj.colab_mcp_config
    if isinstance(user_cfg.get("colab_mcp_config"), str) and user_cfg["colab_mcp_config"].strip():
        colab_cfg_path = Path(user_cfg["colab_mcp_config"].strip()).expanduser()
    env_colab = os.environ.get("O3D_COLAB_MCP_CONFIG", "").strip()
    if env_colab:
        colab_cfg_path = Path(env_colab).expanduser()

    if colab_cfg_path and colab_cfg_path.is_file():
        try:
            raw = json.loads(colab_cfg_path.read_text(encoding="utf-8"))
            servers = raw.get("mcpServers") or {}
            if isinstance(servers, dict):
                for name, entry in servers.items():
                    if not isinstance(entry, dict):
                        continue
                    env = entry.get("env") or {}
                    args_str = " ".join(str(x) for x in (entry.get("args") or []))
                    if "COLAB_PROJECT" in env or "colab" in name.lower() or "colab" in args_str.lower():
                        sdk_cfg = str(env.get("CLOUDSDK_CONFIG", "")).strip()
                        gcloud_cmd = str(env.get("GCLOUD_CMD", "")).strip()
                        colab_profiles.append(
                            {
                                "name": name,
                                "quota_project": str(env.get("COLAB_PROJECT") or os.environ.get("COLAB_PROJECT", "")).strip(),
                                "cloud_sdk_config": sdk_cfg,
                                "gcloud_cmd": gcloud_cmd,
                                "state_dir": str(env.get("COLAB_STATE_DIR", "")).strip(),
                                "cloudsdk_config_exists": bool(sdk_cfg and Path(sdk_cfg).exists()),
                                "gcloud_available": bool(
                                    (gcloud_cmd and Path(gcloud_cmd).is_file()) or shutil.which("gcloud")
                                ),
                            }
                        )
        except Exception:
            pass

    runpod_cfg_file = Path.home() / ".runpod" / "config.toml"
    runpod_configured = bool(
        os.environ.get("RUNPOD_API_KEY", "").strip()
        or runpod_cfg_file.is_file()
        or user_cfg.get("runpod")
    )

    ssh_nodes: list[Any] = []
    env_ssh = os.environ.get("O3D_SSH_NODES", "").strip()
    if env_ssh:
        if env_ssh.startswith("["):
            try:
                parsed = json.loads(env_ssh)
                if isinstance(parsed, list):
                    ssh_nodes.extend(parsed)
            except Exception:
                pass
        else:
            ssh_nodes.extend([s.strip() for s in env_ssh.split(",") if s.strip()])
    ssh_file = Path.home() / ".omni3d" / "ssh_nodes.json"
    if ssh_file.is_file():
        try:
            parsed = json.loads(ssh_file.read_text(encoding="utf-8"))
            if isinstance(parsed, list):
                ssh_nodes.extend(parsed)
        except Exception:
            pass
    if isinstance(user_cfg.get("ssh_nodes"), list):
        ssh_nodes.extend(user_cfg["ssh_nodes"])

    return {
        "colab": {
            "config_path": str(colab_cfg_path) if colab_cfg_path else None,
            "count": len(colab_profiles),
            "profiles": colab_profiles,
        },
        "runpod": {
            "configured": runpod_configured,
            "api_key_present": bool(os.environ.get("RUNPOD_API_KEY", "").strip()),
        },
        "ssh": {
            "count": len(ssh_nodes),
            "nodes": ssh_nodes,
        },
    }


def build_compute_plan(
    simulate_cpu: bool | None = None,
    explicit_blender: str | Path | None = None,
) -> dict[str, Any]:
    hw = probe_hardware(simulate_cpu=simulate_cpu)
    blender = discover_blender_info(explicit_path=explicit_blender, probe_all=True)
    remote = discover_remote_nodes()

    gpus = hw["gpus"]
    max_vram_mib = max((int(g.get("vram_total_mib", 0)) for g in gpus), default=0)
    total_vram_mib = sum(int(g.get("vram_total_mib", 0)) for g in gpus)
    sim_cpu = bool(hw["simulate_cpu"])

    if not sim_cpu and (max_vram_mib >= 19500 or (len(gpus) >= 2 and total_vram_mib >= 22000)):
        tier = "Tier-S"
    elif not sim_cpu and (max_vram_mib >= 5500 or hw["preferred_backend"] == "METAL"):
        tier = "Tier-A"
    else:
        tier = "Tier-B"

    if tier == "Tier-B":
        texture_cap_px = 1024
        ai3d_local_models: list[str] = []
        cloud_offload_recommended = True
    elif max_vram_mib >= 11500:
        texture_cap_px = 4096
        if tier == "Tier-S":
            ai3d_local_models = ["Hunyuan3D-2", "Hunyuan3D-Paint", "TRELLIS", "PartCrafter", "TripoSG", "UniRig"]
        else:
            ai3d_local_models = ["TripoSG", "PartCrafter", "UniRig", "Hunyuan3D-2(offload)", "TRELLIS(512)"]
        cloud_offload_recommended = False
    else:
        texture_cap_px = 2048
        ai3d_local_models = ["TripoSG", "UniRig"]
        cloud_offload_recommended = False

    colab_count = int(remote["colab"]["count"])
    if tier == "Tier-S" or (colab_count >= 2 and tier in {"Tier-A", "Tier-B"}):
        effective_cluster_tier = "Tier-S"
    else:
        effective_cluster_tier = tier

    max_local_blender_slots = 2 if (tier in {"Tier-S", "Tier-A"} and hw["ram_total_gb"] >= 24.0) else 1

    return {
        "tier": tier,
        "effective_cluster_tier": effective_cluster_tier,
        "simulate_cpu": sim_cpu,
        "preferred_backend": hw["preferred_backend"],
        "cycles_device": hw["cycles_device"],
        "texture_cap_px": texture_cap_px,
        "max_local_blender_slots": max_local_blender_slots,
        "cloud_offload_recommended": cloud_offload_recommended,
        "ai3d_local_models": ai3d_local_models,
        "eevee_engine_id": blender["eevee_engine_id"],
        "hardware": hw,
        "blender": blender,
        "remote_nodes": remote,
    }


def _windows_proxy_url() -> str | None:
    if os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"):
        return os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            enabled = int(winreg.QueryValueEx(key, "ProxyEnable")[0])
            server = str(winreg.QueryValueEx(key, "ProxyServer")[0]).strip()
            if enabled == 1 and server:
                if "=" in server:
                    for part in server.split(";"):
                        if part.lower().startswith("https="):
                            server = part.split("=", 1)[1].strip()
                            break
                if not re.match(r"^https?://", server, re.IGNORECASE):
                    server = f"http://{server}"
                return server
    except Exception:
        return None
    return None


def _find_gcloud(preferred: str = "") -> str:
    candidates = [
        preferred,
        os.environ.get("GCLOUD_CMD", "").strip(),
        shutil.which("gcloud") or "",
    ]
    if sys.platform == "win32":
        for base_env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            base = os.environ.get(base_env, "").strip()
            if base:
                candidates.append(str(Path(base) / "Google" / "Cloud SDK" / "google-cloud-sdk" / "bin" / "gcloud.cmd"))
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return "gcloud"


def is_transient_or_timeout_error(msg: str) -> bool:
    return bool(
        re.search(
            r"timeout|timed out|deadline|504|ETIMEDOUT|terminated|fetch failed|socket|closed|ECONNRESET",
            str(msg or ""),
            re.IGNORECASE,
        )
    )


def parse_eligible_specs(specs_res: dict[str, Any]) -> list[str]:
    obj = specs_res.get("structured")
    if not obj and specs_res.get("text"):
        txt = str(specs_res["text"])
        try:
            obj = json.loads(txt)
        except Exception:
            m = re.search(r"\{[\s\S]*\}", txt)
            if m:
                try:
                    obj = json.loads(m.group(0))
                except Exception:
                    obj = None
    raw_list = None
    if isinstance(obj, dict):
        raw_list = obj.get("runtimeSpecs") or obj.get("eligibleRuntimeSpecs") or obj.get("specs")
    elif isinstance(obj, list):
        raw_list = obj
    if not isinstance(raw_list, list) or not raw_list:
        return ["gpu_t4"]

    eligible: list[str] = []
    for key in AUTO_SPEC_ORDER:
        target = COLAB_SPECS[key]
        for item in raw_list:
            if not isinstance(item, dict) or item.get("eligible") is not True:
                continue
            rs = item.get("runtimeSpec") or item.get("key") or item
            if not isinstance(rs, dict):
                continue
            if (
                str(rs.get("accelerator", "")).upper() == target["accelerator"]
                and str(rs.get("shape", "")).upper() == target["shape"]
                and str(rs.get("variant", "")).upper() == target["variant"]
            ):
                eligible.append(key)
                break
    return eligible or ["gpu_t4"]


def _normalize_remote_rel_path(remote_path: str) -> str:
    p = str(remote_path or "").replace("\\", "/").strip()
    if not p or ".." in p:
        raise ValueError(f"Invalid remotePath: {remote_path}")
    if p.startswith("/"):
        p = p.lstrip("/")
    elif not p.startswith("content/"):
        p = f"content/{p}"
    return p


class ColabClient:
    """Pure Python Colab MCP JSON-RPC 2.0 + Jupyter Contents transfer client (uses httpx)."""

    _token_cache: dict[str, tuple[str, float]] = {}
    _token_lock = threading.Lock()

    def __init__(
        self,
        *,
        quota_project: str = "",
        cloud_sdk_config: str = "",
        gcloud_cmd: str = "",
        manual_token: str = "",
        endpoint: str = "",
    ) -> None:
        self.endpoint = endpoint or os.environ.get("COLAB_MCP_URL", COLAB_DEFAULT_ENDPOINT)
        self.quota_project = quota_project or os.environ.get("COLAB_PROJECT", "")
        self.cloud_sdk_config = cloud_sdk_config
        self.gcloud_cmd = gcloud_cmd
        self.manual_token = manual_token
        self.session_id: str | None = None
        self._proxy = _windows_proxy_url()

    def _http_client(self, timeout: float = 120.0) -> Any:
        import httpx

        kwargs: dict[str, Any] = {"timeout": timeout}
        if self._proxy:
            kwargs["proxy"] = self._proxy
        return httpx.Client(**kwargs)

    def get_access_token(self) -> str:
        if self.manual_token:
            return self.manual_token
        cache_key = self.cloud_sdk_config or "__default__"
        now = time.time()
        with self._token_lock:
            hit = self._token_cache.get(cache_key)
            if hit and now < hit[1]:
                return hit[0]

        gcloud = _find_gcloud(self.gcloud_cmd)
        env = os.environ.copy()
        if self.cloud_sdk_config:
            env["CLOUDSDK_CONFIG"] = self.cloud_sdk_config
        kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 45, "env": env}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run([gcloud, "auth", "application-default", "print-access-token"], **kwargs)
        token = (proc.stdout or "").strip()
        if proc.returncode != 0 or not token:
            raise RuntimeError(f"Failed to obtain gcloud ADC token: {(proc.stderr or '')[:300]}")
        with self._token_lock:
            self._token_cache[cache_key] = (token, now + 45 * 60)
        return token

    def rpc(self, method: str, params: dict[str, Any] | None = None, *, notify: bool = False) -> dict[str, Any] | None:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            body["id"] = str(uuid.uuid4())
        headers = {
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            "authorization": f"Bearer {self.get_access_token()}",
        }
        if self.quota_project:
            headers["x-goog-user-project"] = self.quota_project
        if self.session_id:
            headers["mcp-session-id"] = self.session_id

        with self._http_client(timeout=180.0) as client:
            res = client.post(self.endpoint, headers=headers, json=body)
        sid = res.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        text = res.text
        if res.status_code >= 400:
            raise RuntimeError(f"Colab MCP HTTP {res.status_code}: {text[:400]}")

        stripped = text.lstrip()
        if stripped.startswith("event:") or "\ndata:" in text:
            for line in text.splitlines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict) and ("id" in payload or "result" in payload or "error" in payload):
                    if payload.get("error"):
                        raise RuntimeError(payload["error"].get("message") or json.dumps(payload["error"]))
                    return payload
            return None

        payload = json.loads(text)
        if payload.get("error"):
            raise RuntimeError(payload["error"].get("message") or json.dumps(payload["error"]))
        return payload

    def ensure_upstream(self) -> None:
        if self.session_id:
            return
        self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "omni3d-studio", "version": "0.1.0"},
            },
        )
        try:
            self.rpc("notifications/initialized", {}, notify=True)
        except Exception:
            pass

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        self.ensure_upstream()
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}}) or {}
        result = res.get("result") or {}
        text = "\n".join(c.get("text", "") for c in (result.get("content") or []) if isinstance(c, dict))
        return {
            "text": text,
            "structured": result.get("structuredContent"),
            "isError": bool(result.get("isError")),
        }

    def get_connection_info(self, runtime_name: str) -> dict[str, Any]:
        name = runtime_name if runtime_name.startswith("runtimes/") else f"runtimes/{runtime_name}"
        res = self.call_tool("get_runtime", {"name": name})
        ci = (res.get("structured") or {}).get("connectionInfo") or {}
        if not ci.get("url") or not ci.get("token"):
            raise RuntimeError(f"get_runtime missing connectionInfo for {name}: {res.get('text', '')[:300]}")
        return {"url": str(ci["url"]).rstrip("/"), "token": str(ci["token"]), "expireTime": ci.get("expireTime")}

    def ensure_remote_dir(self, conn: dict[str, Any], rel_dir: str) -> None:
        if not rel_dir or rel_dir == ".":
            return
        cur = ""
        headers = {
            "content-type": "application/json",
            "X-Colab-Runtime-Proxy-Token": conn["token"],
            "Authorization": f"token {conn['token']}",
        }
        with self._http_client(timeout=60.0) as client:
            for part in [p for p in rel_dir.split("/") if p]:
                cur = f"{cur}/{part}" if cur else part
                enc = "/".join(urllib.parse.quote(seg, safe="") for seg in cur.split("/"))
                res = client.put(f"{conn['url']}/api/contents/{enc}", headers=headers, json={"type": "directory"})
                if res.status_code not in (200, 201, 409):
                    raise RuntimeError(f"mkdir {cur} failed ({res.status_code}): {res.text[:200]}")

    def upload_file(self, runtime_name: str, local_path: str | Path, remote_path: str) -> dict[str, Any]:
        abs_path = Path(local_path).resolve()
        if not abs_path.is_file():
            raise FileNotFoundError(f"Local file not found: {abs_path}")
        rel = _normalize_remote_rel_path(remote_path)
        conn = self.get_connection_info(runtime_name)
        rel_dir = rel.rsplit("/", 1)[0] if "/" in rel else ""
        self.ensure_remote_dir(conn, rel_dir)

        raw = abs_path.read_bytes()
        enc = "/".join(urllib.parse.quote(seg, safe="") for seg in rel.split("/"))
        api_url = f"{conn['url']}/api/contents/{enc}"
        headers = {
            "content-type": "application/json",
            "X-Colab-Runtime-Proxy-Token": conn["token"],
            "Authorization": f"token {conn['token']}",
        }
        chunk_bytes = 4 * 1024 * 1024
        with self._http_client(timeout=180.0) as client:
            if len(raw) <= chunk_bytes:
                res = client.put(
                    api_url,
                    headers=headers,
                    json={"type": "file", "format": "base64", "content": base64.b64encode(raw).decode("ascii")},
                )
                if res.status_code >= 400:
                    raise RuntimeError(f"Upload {rel} failed ({res.status_code}): {res.text[:300]}")
            else:
                total_chunks = (len(raw) + chunk_bytes - 1) // chunk_bytes
                for idx in range(total_chunks):
                    chunk_slice = raw[idx * chunk_bytes : min((idx + 1) * chunk_bytes, len(raw))]
                    chunk_num = -1 if idx == total_chunks - 1 else idx + 1
                    res = client.put(
                        api_url,
                        headers=headers,
                        json={
                            "type": "file",
                            "format": "base64",
                            "chunk": chunk_num,
                            "content": base64.b64encode(chunk_slice).decode("ascii"),
                        },
                    )
                    if res.status_code >= 400:
                        raise RuntimeError(
                            f"Upload chunk {idx + 1}/{total_chunks} for {rel} failed ({res.status_code}): {res.text[:300]}"
                        )
        return {"ok": True, "remotePath": f"/{rel}", "bytes": len(raw)}

    def download_file(self, runtime_name: str, remote_path: str, local_path: str | Path) -> dict[str, Any]:
        rel = _normalize_remote_rel_path(remote_path)
        abs_path = Path(local_path).resolve()
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        conn = self.get_connection_info(runtime_name)
        headers = {
            "X-Colab-Runtime-Proxy-Token": conn["token"],
            "Authorization": f"token {conn['token']}",
        }
        enc = "/".join(urllib.parse.quote(seg, safe="") for seg in rel.split("/"))
        with self._http_client(timeout=180.0) as client:
            files_res = client.get(f"{conn['url']}/files/{enc}", headers=headers)
            if files_res.status_code < 400:
                abs_path.write_bytes(files_res.content)
                return {"ok": True, "remotePath": f"/{rel}", "localPath": str(abs_path), "bytes": len(files_res.content), "via": "files"}
            api_res = client.get(f"{conn['url']}/api/contents/{enc}?content=1", headers=headers)
            if api_res.status_code >= 400:
                raise RuntimeError(f"Download {rel} failed (files={files_res.status_code}, contents={api_res.status_code})")
            j = api_res.json()
            out_bytes = base64.b64decode(j.get("content") or "") if j.get("format") == "base64" else str(j.get("content") or "").encode("utf-8")
            abs_path.write_bytes(out_bytes)
            return {"ok": True, "remotePath": f"/{rel}", "localPath": str(abs_path), "bytes": len(out_bytes), "via": "contents"}

    def execute_with_reattach(self, session: str, code: str, *, max_attempts: int = 6) -> dict[str, Any]:
        exec_id = str(uuid.uuid4())
        last_err: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                res = self.call_tool("execute_code", {"session": session, "code": code, "executionId": exec_id})
                if res.get("isError"):
                    raise RuntimeError(res.get("text") or "execute_code returned error")
                return res
            except Exception as exc:
                last_err = exc
                if attempt >= max_attempts or not is_transient_or_timeout_error(str(exc)):
                    raise
                time.sleep(min(8.0, 2.0 * attempt))
        raise RuntimeError(f"execute_with_reattach failed: {last_err}")


def resolve_blend_for_cloud(
    blend_path: str | Path,
    work_dir: str | Path,
    blender_exe: str | Path | None = None,
) -> Path:
    """Packs external assets into a portable .blend copy via o3d.run_queue (zero direct bpy import)."""
    src = Path(blend_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Blend file not found: {src}")
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out_blend = work / f"packed_{src.name}"

    cfg = get_config(probe_blender=(blender_exe is None))
    exe = Path(blender_exe).resolve() if blender_exe else cfg.blender_exe
    if exe is None or not exe.is_file():
        return src

    pack_script = work / "_pack_for_cloud.py"
    pack_script.write_text(
        "\n".join(
            [
                "import sys",
                'bpy = __import__("bpy")',
                "out = sys.argv[sys.argv.index('--') + 1]",
                "try:",
                "    bpy.ops.file.pack_all()",
                "except Exception:",
                "    pass",
                "bpy.ops.wm.save_as_mainfile(filepath=out)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with Slot(lane="blender", label="cloud_pack", min_free_gb=4.0) as active:
        proc = active.run(
            [str(exe), "-b", str(src), "--python-exit-code", "1", "--python", str(pack_script), "--", str(out_blend)],
            timeout=300.0,
            capture=True,
        )
    if proc.returncode == 0 and out_blend.is_file():
        return out_blend
    return src


class HybridRenderCoordinator:
    """Cross-platform Head/Tail hybrid renderer (Local GPU tail + Multi-Colab head)."""

    def __init__(
        self,
        *,
        out_dir: str | Path,
        frames: list[int],
        blend_path: str | Path | None = None,
        mode: str = "auto",
        output_format: str = "PNG",
        depth: str = "",
        exr_codec: str = "ZIP",
        samples: int | None = None,
        res: str = "",
        fps: int = 24,
        cloud_threshold: int = 60,
        min_bytes: int = 500,
    ) -> None:
        self.out_dir = Path(out_dir).resolve()
        self.frames_dir = self.out_dir / "frames"
        self.chunks_dir = self.out_dir / "chunks"
        self.manifest_path = self.out_dir / "manifest.json"
        self.status_path = self.out_dir / "cluster_status.json"
        self.timing_path = self.out_dir / "timing.json"
        self.frames = sorted(set(int(f) for f in frames))
        self.blend_path = Path(blend_path).resolve() if blend_path else None
        self.mode = mode
        self.output_format = output_format.upper()
        self.depth = depth
        self.exr_codec = exr_codec.upper()
        self.samples = samples
        self.res = res
        self.fps = fps
        self.cloud_threshold = cloud_threshold
        self.min_bytes = min_bytes

        self._lock = threading.Lock()
        self._pending = list(self.frames)
        self._in_flight: dict[str, dict[str, Any]] = {}
        self._node_states: dict[str, dict[str, Any]] = {}
        self._chunks: list[dict[str, Any]] = []
        self._seq_id = 0

    def _ext(self) -> str:
        return "exr" if self.output_format == "OPEN_EXR_MULTILAYER" else "png"

    def _frame_path(self, frame_num: int) -> Path:
        return self.frames_dir / f"frame_{frame_num:06d}.{self._ext()}"

    def _is_frame_present(self, frame_num: int) -> bool:
        p = self._frame_path(frame_num)
        return p.is_file() and p.stat().st_size >= self.min_bytes

    def _extract_zip_into_frames(self, zip_path: Path) -> None:
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                name = Path(member.filename).name
                if not name:
                    continue
                target = self.frames_dir / name
                with zf.open(member, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)

    def _save_manifest_locked(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "blend": str(self.blend_path) if self.blend_path else None,
            "mode": self.mode,
            "output_format": self.output_format,
            "fps": self.fps,
            "frameList": self.frames,
            "chunks": self._chunks,
            "pendingCount": len(self._pending),
        }
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.manifest_path)

    def _save_status_locked(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        online_cloud = sum(
            1 for n in self._node_states.values() if not n.get("isLocal") and n.get("state") in {"online_rendering", "uploading", "starting"}
        )
        standby_cloud = sum(
            1 for n in self._node_states.values() if not n.get("isLocal") and n.get("state") in {"standby", "probing"}
        )
        offline_cloud = sum(
            1 for n in self._node_states.values() if not n.get("isLocal") and n.get("state") in {"offline", "stopped"}
        )
        online_local = sum(
            1 for n in self._node_states.values() if n.get("isLocal") and n.get("state") in {"online_rendering", "starting"}
        )
        payload = {
            "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "pendingFrames": len(self._pending),
            "inFlightChunks": len(self._in_flight),
            "summary": {
                "totalCloud": online_cloud + standby_cloud + offline_cloud,
                "onlineCloud": online_cloud,
                "standbyCloud": standby_cloud,
                "offlineCloud": offline_cloud,
                "onlineLocal": online_local,
            },
            "nodes": self._node_states,
        }
        tmp = self.status_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.status_path)

    def _claim_chunk(self, worker: str, desired_size: int, *, from_tail: bool) -> dict[str, Any] | None:
        with self._lock:
            if not self._pending:
                best_id = None
                best_len = 3
                for cid, c in self._in_flight.items():
                    if len(c["frames"]) > best_len:
                        best_len = len(c["frames"])
                        best_id = cid
                if best_id is None:
                    return None
                victim = self._in_flight[best_id]
                half = len(victim["frames"]) // 2
                taken = victim["frames"][half:]
                victim["frames"] = victim["frames"][:half]
            else:
                n = max(1, min(desired_size, len(self._pending)))
                if from_tail:
                    taken = self._pending[-n:]
                    del self._pending[-n:]
                else:
                    taken = self._pending[:n]
                    del self._pending[:n]
            self._seq_id += 1
            cid = f"c{self._seq_id:04d}_{worker}"
            chunk = {"id": cid, "worker": worker, "frames": taken, "startedAt": time.time()}
            self._in_flight[cid] = chunk
            self._save_status_locked()
            return chunk

    def _finish_chunk(self, cid: str, ok: bool, zip_path: Path | None = None, elapsed: float = 0.0) -> None:
        with self._lock:
            chunk = self._in_flight.pop(cid, None)
            if not chunk:
                return
            remaining = [f for f in chunk["frames"] if not self._is_frame_present(f)]
            if ok and not remaining:
                self._chunks.append(
                    {
                        "id": cid,
                        "worker": chunk["worker"],
                        "status": "done",
                        "frames": chunk["frames"],
                        "zipFile": str(zip_path) if zip_path else None,
                        "elapsedSec": round(elapsed, 2),
                    }
                )
            else:
                self._pending = sorted(set(self._pending + remaining))
            self._save_manifest_locked()
            self._save_status_locked()

    def _run_local_worker(self, blender_exe: Path) -> None:
        self._node_states["local"] = {"isLocal": True, "state": "starting"}
        inner_py = self.out_dir / "_inner_render_local.py"
        inner_py.write_text(INNER_RENDER_PY.lstrip(), encoding="utf-8")
        batch = 16
        ewma_rate: float | None = None
        while True:
            chunk = self._claim_chunk("local", batch, from_tail=True)
            if chunk is None:
                break
            self._node_states["local"] = {"isLocal": True, "state": "online_rendering"}
            t0 = time.time()
            frames_csv = ",".join(str(f) for f in chunk["frames"])
            cmd = [str(blender_exe), "-b"]
            cmd.append("--factory-startup" if self.blend_path is None else str(self.blend_path))
            cmd.extend(
                [
                    "--python-exit-code",
                    "1",
                    "-P",
                    str(inner_py),
                    "--",
                    f"frames={frames_csv}",
                    f"out_dir={self.frames_dir}",
                    f"smoke={1 if self.blend_path is None else 0}",
                    f"format={self.output_format}",
                    f"exr_codec={self.exr_codec}",
                ]
            )
            if self.samples is not None:
                cmd.append(f"samples={self.samples}")
            if self.res:
                cmd.append(f"res={self.res}")
            if self.depth:
                cmd.append(f"depth={self.depth}")
            with Slot(lane="blender", label="hybrid_local", min_free_gb=4.0) as active:
                proc = active.run(cmd, timeout=1800.0, capture=True, below_normal=True)
            elapsed = max(0.1, time.time() - t0)
            ok = proc.returncode == 0
            self._finish_chunk(chunk["id"], ok=ok, elapsed=elapsed)
            if ok:
                rate = len(chunk["frames"]) / elapsed
                ewma_rate = rate if ewma_rate is None else (0.55 * rate + 0.45 * ewma_rate)
                batch = max(4, min(80, int(round(ewma_rate * 45.0))))
        self._node_states["local"] = {"isLocal": True, "state": "stopped"}

    def _run_cloud_worker(self, profile: dict[str, Any], idx: int, packed_blend: Path | None) -> None:
        time.sleep(idx * 6.0)
        name = str(profile["name"])
        self._node_states[name] = {"isLocal": False, "state": "probing", "spec": None}
        client = ColabClient(
            quota_project=profile.get("quota_project", ""),
            cloud_sdk_config=profile.get("cloud_sdk_config", ""),
            gcloud_cmd=profile.get("gcloud_cmd", ""),
        )
        inner_b64 = base64.b64encode(INNER_RENDER_PY.lstrip().encode("utf-8")).decode("ascii")
        runtime_name = None
        session_name = None
        try:
            specs = parse_eligible_specs(client.call_tool("list_runtime_specs", {}))
            for spec_key in specs:
                spec_cfg = COLAB_SPECS[spec_key]
                res = client.call_tool("create_runtime", spec_cfg)
                m_rt = re.search(r"runtimes/[A-Za-z0-9._-]+", res.get("text", ""))
                if m_rt:
                    runtime_name = m_rt.group(0)
                    self._node_states[name] = {"isLocal": False, "state": "uploading", "spec": spec_key}
                    break
            if not runtime_name:
                self._node_states[name] = {"isLocal": False, "state": "standby", "spec": None}
                return

            remote_blend = ""
            if packed_blend and packed_blend.is_file():
                remote_blend = f"/content/job/{packed_blend.name}"
                client.upload_file(runtime_name, packed_blend, remote_blend)

            sess_res = client.call_tool("create_session", {"runtime": runtime_name})
            m_sess = re.search(r"runtimes/[A-Za-z0-9._-]+/sessions/[A-Za-z0-9._-]+", sess_res.get("text", ""))
            session_name = m_sess.group(0) if m_sess else None
            if not session_name:
                self._node_states[name] = {"isLocal": False, "state": "offline", "spec": None}
                return

            batch = 10
            ewma_rate: float | None = None
            while True:
                chunk = self._claim_chunk(name, batch, from_tail=False)
                if chunk is None:
                    break
                self._node_states[name]["state"] = "online_rendering"
                t0 = time.time()
                remote_zip = f"/content/job/{chunk['id']}.zip"
                env_assign = "\n".join(
                    [
                        "import os",
                        f"os.environ['O3D_BLEND_PATH'] = {json.dumps(remote_blend)}",
                        f"os.environ['O3D_FRAMES'] = {json.dumps(','.join(str(f) for f in chunk['frames']))}",
                        f"os.environ['O3D_OUT_ZIP'] = {json.dumps(remote_zip)}",
                        f"os.environ['O3D_FORMAT'] = {json.dumps(self.output_format)}",
                        f"os.environ['O3D_EXR_CODEC'] = {json.dumps(self.exr_codec)}",
                        f"os.environ['O3D_SAMPLES'] = {json.dumps(str(self.samples or ''))}",
                        f"os.environ['O3D_RES'] = {json.dumps(self.res)}",
                        f"os.environ['O3D_DEPTH'] = {json.dumps(self.depth)}",
                        f"os.environ['O3D_MIN_BYTES'] = {json.dumps(str(self.min_bytes))}",
                        f"os.environ['O3D_INNER_PY_B64'] = {json.dumps(inner_b64)}",
                    ]
                )
                try:
                    client.execute_with_reattach(session_name, env_assign + "\n" + CHUNK_WORKER_PY)
                    local_zip = self.chunks_dir / f"{chunk['id']}.zip"
                    client.download_file(runtime_name, remote_zip, local_zip)
                    self._extract_zip_into_frames(local_zip)
                    elapsed = max(0.1, time.time() - t0)
                    self._finish_chunk(chunk["id"], ok=True, zip_path=local_zip, elapsed=elapsed)
                except Exception:
                    self._finish_chunk(chunk["id"], ok=False)
                    raise
                rate = len(chunk["frames"]) / elapsed
                ewma_rate = rate if ewma_rate is None else (0.55 * rate + 0.45 * ewma_rate)
                batch = max(4, min(40, int(round(ewma_rate * 55.0))))
        except Exception as exc:
            self._node_states[name] = {"isLocal": False, "state": "offline", "error": str(exc)[:200]}
        finally:
            if runtime_name:
                try:
                    client.call_tool("delete_runtime", {"name": runtime_name})
                except Exception:
                    pass

    def package_outputs(self) -> dict[str, Any]:
        frames_all_zip = self.out_dir / "frames_all.zip"
        ext = self._ext()
        with zipfile.ZipFile(frames_all_zip, "w", compression=zipfile.ZIP_STORED) as zf:
            for f in self.frames:
                fp = self._frame_path(f)
                if fp.is_file():
                    zf.write(fp, arcname=fp.name)
        return {"frames_all_zip": str(frames_all_zip), "format": ext}

    def execute(self) -> dict[str, Any]:
        t0 = time.time()
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        self._pending = [f for f in self.frames if not self._is_frame_present(f)]

        remote = discover_remote_nodes()
        colab_profiles = remote["colab"]["profiles"]
        cfg = get_config(probe_blender=True)
        use_cloud = False
        use_local = cfg.blender_exe is not None

        if self.mode == "cloud-only":
            use_cloud = bool(colab_profiles)
            use_local = False
        elif self.mode == "local-only":
            use_cloud = False
        elif self.mode == "on":
            use_cloud = bool(colab_profiles)
        else:
            use_cloud = bool(colab_profiles) and len(self._pending) > self.cloud_threshold

        packed_blend = None
        if use_cloud and self.blend_path:
            packed_blend = resolve_blend_for_cloud(self.blend_path, self.out_dir, cfg.blender_exe)

        futures = []
        with ThreadPoolExecutor(max_workers=max(1, (1 if use_local else 0) + (len(colab_profiles) if use_cloud else 0))) as pool:
            if use_local and cfg.blender_exe:
                futures.append(pool.submit(self._run_local_worker, cfg.blender_exe))
            if use_cloud:
                for i, prof in enumerate(colab_profiles):
                    futures.append(pool.submit(self._run_cloud_worker, prof, i, packed_blend))
            for fut in futures:
                fut.result()

        packaged = self.package_outputs()
        timing = {
            "elapsedSec": round(time.time() - t0, 2),
            "renderedFrames": sum(1 for f in self.frames if self._is_frame_present(f)),
            "totalFrames": len(self.frames),
            "mode": self.mode,
            **packaged,
        }
        self.timing_path.write_text(json.dumps(timing, indent=2) + "\n", encoding="utf-8")
        return timing
