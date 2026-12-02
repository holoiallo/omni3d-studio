"""Configuration, path resolution, and multi-source Blender discovery."""

from __future__ import annotations

from dataclasses import dataclass, field
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

_CONFIG_CACHE: O3DConfig | None = None
_BLENDER_VER_RE = re.compile(r"Blender\s+(\d+)\.(\d+)\.(\d+)", re.IGNORECASE)
_EXE_CMD_RE = re.compile(r'"([^"]*blender[^"]*\.exe)"|([^\s"]+blender[^\s"]*\.exe)', re.IGNORECASE)

_SOURCE_PRIORITY: dict[str, int] = {
    "explicit": 100,
    "O3D_BLENDER": 95,
    "BLENDER_PATH": 90,
    "config_json": 85,
    "path": 80,
    "winreg_uninstall": 75,
    "winreg_app_paths": 70,
    "winreg_blendfile": 60,
    "standard_paths": 50,
    "fixed_drive_fallback": 30,
    "CHIAKI_BLENDER": 10,
}


def default_config_path() -> Path:
    env_cfg = os.environ.get("O3D_CONFIG_FILE", "").strip()
    if env_cfg:
        return Path(env_cfg).expanduser()
    return Path.home() / ".omni3d" / "config.json"


def load_user_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg_path = Path(path).expanduser() if path else default_config_path()
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


load_config = load_user_config


def save_user_config(data: dict[str, Any], path: str | Path | None = None) -> Path:
    cfg_path = Path(path).expanduser() if path else default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_name(f"{cfg_path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, cfg_path)
    reset_config_cache()
    return cfg_path


def reset_config_cache() -> None:
    global _CONFIG_CACHE
    _CONFIG_CACHE = None


def _parse_bool_env(val: str | None) -> bool | None:
    if val is None or not val.strip():
        return None
    norm = val.strip().lower()
    if norm in {"1", "true", "yes", "on"}:
        return True
    if norm in {"0", "false", "no", "off"}:
        return False
    return None


def _eevee_engine_for_tuple(ver_tuple: tuple[int, int, int]) -> str:
    if ver_tuple >= (5, 0, 0):
        return "BLENDER_EEVEE"
    if ver_tuple >= (4, 2, 0):
        return "BLENDER_EEVEE_NEXT"
    return "BLENDER_EEVEE"


def _probe_blender_version(exe_path: Path) -> tuple[str | None, tuple[int, int, int]]:
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "timeout": 8,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run([str(exe_path), "--version"], **kwargs)
    except Exception:
        return None, (0, 0, 0)
    combined = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    match = _BLENDER_VER_RE.search(combined)
    if not match:
        return None, (0, 0, 0)
    ver_tuple = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return f"{ver_tuple[0]}.{ver_tuple[1]}.{ver_tuple[2]}", ver_tuple


def _extract_blender_exe_from_command(cmd_text: str) -> Path | None:
    if not cmd_text:
        return None
    match = _EXE_CMD_RE.search(cmd_text)
    if not match:
        return None
    raw = match.group(1) or match.group(2)
    if not raw:
        return None
    p = Path(raw.strip().strip('"'))
    if p.name.lower() == "blender-launcher.exe":
        alt = p.with_name("blender.exe")
        if alt.is_file():
            return alt
    return p


def _gather_winreg_candidates() -> list[tuple[Path, str]]:
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []

    found: list[tuple[Path, str]] = []
    uninstall_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in uninstall_roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for idx in range(count):
                    try:
                        child_name = winreg.EnumKey(key, idx)
                        with winreg.OpenKey(key, child_name) as child:
                            display_name = ""
                            install_loc = ""
                            display_icon = ""
                            try:
                                display_name = str(winreg.QueryValueEx(child, "DisplayName")[0])
                            except OSError:
                                pass
                            if "blender" not in display_name.lower():
                                continue
                            try:
                                install_loc = str(winreg.QueryValueEx(child, "InstallLocation")[0]).strip().strip('"')
                            except OSError:
                                pass
                            if install_loc:
                                found.append((Path(install_loc) / "blender.exe", "winreg_uninstall"))
                            try:
                                display_icon = str(winreg.QueryValueEx(child, "DisplayIcon")[0]).strip().strip('"')
                            except OSError:
                                pass
                            if display_icon:
                                icon_exe = display_icon.split(",")[0].strip().strip('"')
                                p_icon = Path(icon_exe)
                                if p_icon.name.lower() == "blender-launcher.exe":
                                    p_icon = p_icon.with_name("blender.exe")
                                found.append((p_icon, "winreg_uninstall"))
                    except OSError:
                        continue
        except OSError:
            continue

    app_path_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\blender.exe"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\blender.exe"),
    ]
    for hive, subkey in app_path_roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val = str(winreg.QueryValueEx(key, "")[0]).strip().strip('"')
                if val:
                    found.append((Path(val), "winreg_app_paths"))
        except OSError:
            continue

    assoc_roots = [
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\blendfile\shell\open\command"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\blendfile\shell\open\command"),
        (winreg.HKEY_CLASSES_ROOT, r"blendfile\shell\open\command"),
    ]
    for hive, subkey in assoc_roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val = str(winreg.QueryValueEx(key, "")[0])
                exe = _extract_blender_exe_from_command(val)
                if exe:
                    found.append((exe, "winreg_blendfile"))
        except OSError:
            continue

    return found


def _gather_standard_os_candidates() -> list[tuple[Path, str]]:
    candidates: list[tuple[Path, str]] = []
    if sys.platform == "win32":
        for env_key in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env_key, "").strip()
            if base:
                bf = Path(base) / "Blender Foundation"
                if bf.is_dir():
                    for child in bf.glob("Blender*"):
                        candidates.append((child / "blender.exe", "standard_paths"))
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            bf_local = Path(local_app) / "Programs" / "Blender Foundation"
            if bf_local.is_dir():
                for child in bf_local.glob("Blender*"):
                    candidates.append((child / "blender.exe", "standard_paths"))
    elif sys.platform == "darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            if base.is_dir():
                for app in base.glob("Blender*.app"):
                    candidates.append((app / "Contents" / "MacOS" / "Blender", "standard_paths"))
    else:
        for fixed in (
            Path("/usr/bin/blender"),
            Path("/usr/local/bin/blender"),
            Path("/snap/bin/blender"),
            Path.home() / ".local" / "bin" / "blender",
        ):
            candidates.append((fixed, "standard_paths"))
        opt = Path("/opt")
        if opt.is_dir():
            for child in opt.glob("blender*"):
                candidates.append((child / "blender", "standard_paths"))
    return candidates


def _gather_fixed_drive_fallback_windows() -> list[tuple[Path, str]]:
    if sys.platform != "win32":
        return []
    candidates: list[tuple[Path, str]] = []
    try:
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(512)
        length = kernel32.GetLogicalDriveStringsW(len(buf), buf)
        if not length:
            return []
        drives = [d for d in buf.value.split("\x00") if d]
        skip_names = {"windows", "$recycle.bin", "programdata", "system volume information", "recovery"}
        for drv in drives:
            if kernel32.GetDriveTypeW(drv) != 3:  # DRIVE_FIXED
                continue
            root = Path(drv)
            try:
                for entry in root.iterdir():
                    if not entry.is_dir():
                        continue
                    lname = entry.name.lower()
                    if lname in skip_names or lname.startswith("."):
                        continue
                    if "blender" in lname:
                        candidates.append((entry / "blender.exe", "fixed_drive_fallback"))
                    try:
                        for sub in entry.iterdir():
                            if sub.is_dir() and "blender" in sub.name.lower():
                                candidates.append((sub / "blender.exe", "fixed_drive_fallback"))
                    except OSError:
                        continue
            except OSError:
                continue
    except Exception:
        return []
    return candidates


def discover_all_blenders(
    explicit_path: str | Path | None = None,
    user_cfg: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    cfg = user_cfg if user_cfg is not None else load_user_config()
    raw_candidates: list[tuple[Path, str]] = []

    if explicit_path:
        raw_candidates.append((Path(explicit_path).expanduser(), "explicit"))

    env_o3d_blender = os.environ.get("O3D_BLENDER", "").strip()
    if env_o3d_blender:
        raw_candidates.append((Path(env_o3d_blender).expanduser(), "O3D_BLENDER"))

    env_blender_path = os.environ.get("BLENDER_PATH", "").strip()
    if env_blender_path:
        raw_candidates.append((Path(env_blender_path).expanduser(), "BLENDER_PATH"))

    for cfg_key in ("blender_exe", "blender_path"):
        val = cfg.get(cfg_key)
        if isinstance(val, str) and val.strip():
            raw_candidates.append((Path(val.strip()).expanduser(), "config_json"))

    which_blender = shutil.which("blender")
    if which_blender:
        raw_candidates.append((Path(which_blender), "path"))

    raw_candidates.extend(_gather_winreg_candidates())
    raw_candidates.extend(_gather_standard_os_candidates())

    def _collect_unique(items: list[tuple[Path, str]]) -> dict[str, tuple[Path, str]]:
        seen: dict[str, tuple[Path, str]] = {}
        for path_obj, source in items:
            try:
                if not path_obj.is_file():
                    continue
                resolved = Path(os.path.realpath(path_obj))
                key = os.path.normcase(str(resolved))
            except OSError:
                continue
            prio = _SOURCE_PRIORITY.get(source, 0)
            if key not in seen or prio > _SOURCE_PRIORITY.get(seen[key][1], 0):
                seen[key] = (resolved, source)
        return seen

    unique_map = _collect_unique(raw_candidates)

    results: list[dict[str, Any]] = []
    probed_keys: set[str] = set()

    def _probe_map(umap: dict[str, tuple[Path, str]]) -> None:
        for key, (exe, source) in umap.items():
            if key in probed_keys:
                continue
            probed_keys.add(key)
            ver_str, ver_tuple = _probe_blender_version(exe)
            supported = ver_tuple >= (4, 2, 0)
            results.append(
                {
                    "path": str(exe),
                    "version": ver_str,
                    "version_tuple": list(ver_tuple),
                    "supported": supported,
                    "eevee_engine_id": _eevee_engine_for_tuple(ver_tuple),
                    "discovery_source": source,
                    "_sort_key": (
                        1 if source in {"explicit", "O3D_BLENDER"} else 0,
                        1 if supported else 0,
                        ver_tuple,
                        _SOURCE_PRIORITY.get(source, 0),
                    ),
                }
            )

    _probe_map(unique_map)

    if not any(item["supported"] for item in results) and sys.platform == "win32":
        fallback_items = _gather_fixed_drive_fallback_windows()
        _probe_map(_collect_unique(fallback_items))

    env_chiaki = os.environ.get("CHIAKI_BLENDER", "").strip()
    if env_chiaki:
        _probe_map(_collect_unique([(Path(env_chiaki).expanduser(), "CHIAKI_BLENDER")]))

    results.sort(key=lambda item: item["_sort_key"], reverse=True)
    for item in results:
        item.pop("_sort_key", None)
    return results


def discover_blender(
    explicit_path: str | Path | None = None,
    user_cfg: dict[str, Any] | None = None,
) -> Path | None:
    candidates = discover_all_blenders(explicit_path=explicit_path, user_cfg=user_cfg)
    if not candidates:
        return None
    return Path(candidates[0]["path"])


def _resolve_path_setting(
    env_names: tuple[str, ...],
    cfg: dict[str, Any],
    cfg_key: str,
    default: Path,
) -> Path:
    for env_name in env_names:
        val = os.environ.get(env_name, "").strip()
        if val:
            return Path(val).expanduser().resolve()
    cfg_val = cfg.get(cfg_key)
    if isinstance(cfg_val, str) and cfg_val.strip():
        return Path(cfg_val.strip()).expanduser().resolve()
    return default.expanduser().resolve()


def _resolve_asset_dirs(cfg: dict[str, Any]) -> list[Path]:
    raw_dirs: list[str] = []
    env_dirs = os.environ.get("O3D_ASSET_DIRS", "").strip()
    if env_dirs:
        raw_dirs.extend([p for p in env_dirs.split(os.pathsep) if p.strip()])

    cfg_dirs = cfg.get("asset_dirs")
    if isinstance(cfg_dirs, list):
        raw_dirs.extend([str(p) for p in cfg_dirs if str(p).strip()])

    cfg_mounts = cfg.get("mounts")
    if isinstance(cfg_mounts, list):
        for m in cfg_mounts:
            if isinstance(m, str) and m.strip():
                raw_dirs.append(m.strip())
            elif isinstance(m, dict) and isinstance(m.get("path"), str) and m["path"].strip():
                raw_dirs.append(m["path"].strip())

    dedup: list[Path] = []
    seen: set[str] = set()
    for raw in raw_dirs:
        p = Path(raw).expanduser()
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            dedup.append(p)
    return dedup


@dataclass(slots=True)
class O3DConfig:
    repo_root: Path
    config_path: Path
    home: Path
    cache_dir: Path
    hub_dir: Path
    queue_dir: Path
    bin_dir: Path
    tools_dir: Path
    venv_dir: Path
    hf_home: Path
    renders_dir: Path
    memory_dir: Path
    blender_exe: Path | None
    asset_dirs: list[Path] = field(default_factory=list)
    colab_mcp_config: Path | None = None
    simulate_cpu: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_root": str(self.repo_root),
            "config_path": str(self.config_path),
            "home": str(self.home),
            "cache_dir": str(self.cache_dir),
            "hub_dir": str(self.hub_dir),
            "queue_dir": str(self.queue_dir),
            "bin_dir": str(self.bin_dir),
            "tools_dir": str(self.tools_dir),
            "venv_dir": str(self.venv_dir),
            "hf_home": str(self.hf_home),
            "renders_dir": str(self.renders_dir),
            "memory_dir": str(self.memory_dir),
            "blender_exe": str(self.blender_exe) if self.blender_exe else None,
            "asset_dirs": [str(p) for p in self.asset_dirs],
            "colab_mcp_config": str(self.colab_mcp_config) if self.colab_mcp_config else None,
            "simulate_cpu": self.simulate_cpu,
        }


def get_config(force_reload: bool = False, probe_blender: bool = True) -> O3DConfig:
    global _CONFIG_CACHE
    env_home_cur = os.environ.get("O3D_HOME", "").strip()
    if _CONFIG_CACHE is not None and not force_reload:
        if env_home_cur and Path(env_home_cur).expanduser() != _CONFIG_CACHE.home:
            force_reload = True
    if _CONFIG_CACHE is not None and not force_reload:
        if probe_blender and _CONFIG_CACHE.blender_exe is None:
            _CONFIG_CACHE.blender_exe = discover_blender(user_cfg=load_user_config(_CONFIG_CACHE.config_path))
        return _CONFIG_CACHE

    cfg_path = default_config_path()
    cfg = load_user_config(cfg_path)
    default_home = Path.home() / ".omni3d"
    home = _resolve_path_setting(("O3D_HOME",), cfg, "home", default_home)

    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    if (
        sys.platform != "win32"
        and xdg_cache
        and not os.environ.get("O3D_HOME")
        and not cfg.get("home")
    ):
        default_cache = Path(xdg_cache).expanduser() / "omni3d" / "hub-cache"
    else:
        default_cache = home / "hub-cache"

    cache_dir = _resolve_path_setting(("O3D_CACHE_DIR",), cfg, "cache_dir", default_cache)
    hub_dir = _resolve_path_setting(("O3D_HUB_DIR",), cfg, "hub_dir", cache_dir)
    queue_dir = _resolve_path_setting(("O3D_QUEUE_DIR",), cfg, "queue_dir", home / "run_queue")
    bin_dir = _resolve_path_setting(("O3D_BIN_DIR",), cfg, "bin_dir", home / "bin")
    tools_dir = _resolve_path_setting(("O3D_TOOLS_DIR",), cfg, "tools_dir", home / "tools")
    venv_dir = _resolve_path_setting(("O3D_VENV_DIR",), cfg, "venv_dir", home / "venv")
    hf_home = _resolve_path_setting(("O3D_HF_HOME", "HF_HOME"), cfg, "hf_home", home / "hf-cache")
    renders_dir = _resolve_path_setting(("O3D_RENDERS_DIR",), cfg, "renders_dir", home / "renders")
    memory_dir = _resolve_path_setting(("O3D_MEMORY_DIR",), cfg, "memory_dir", home / "memory")

    blender_exe = discover_blender(user_cfg=cfg) if probe_blender else None

    default_colab = Path.home() / ".gemini" / "config" / "plugins" / "colab" / "mcp_config.json"
    colab_env = os.environ.get("O3D_COLAB_MCP_CONFIG", "").strip()
    if colab_env:
        colab_mcp_config: Path | None = Path(colab_env).expanduser()
    elif isinstance(cfg.get("colab_mcp_config"), str) and cfg["colab_mcp_config"].strip():
        colab_mcp_config = Path(cfg["colab_mcp_config"].strip()).expanduser()
    elif default_colab.is_file():
        colab_mcp_config = default_colab
    else:
        colab_mcp_config = None

    sim_env = _parse_bool_env(os.environ.get("O3D_SIMULATE_CPU"))
    simulate_cpu = sim_env if sim_env is not None else bool(cfg.get("simulate_cpu", False))

    resolved = O3DConfig(
        repo_root=Path(__file__).resolve().parent.parent,
        config_path=cfg_path,
        home=home,
        cache_dir=cache_dir,
        hub_dir=hub_dir,
        queue_dir=queue_dir,
        bin_dir=bin_dir,
        tools_dir=tools_dir,
        venv_dir=venv_dir,
        hf_home=hf_home,
        renders_dir=renders_dir,
        memory_dir=memory_dir,
        blender_exe=blender_exe,
        asset_dirs=_resolve_asset_dirs(cfg),
        colab_mcp_config=colab_mcp_config,
        simulate_cpu=simulate_cpu,
    )
    _CONFIG_CACHE = resolved
    return resolved