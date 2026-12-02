"""Atomic download cache, SHA-256 verification, and catalog management for `o3d hub`."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from typing import Any
import urllib.error
import urllib.request
import zipfile

from o3d.hub.registry import (
    HubNetworkError,
    HubValidationError,
    is_ignored_file,
    sanitize_filename,
)

DEFAULT_USER_AGENT = "Omni3D-Studio-Hub/0.1 (+https://github.com/omni3d-studio)"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path, chunk_size: int = 1024 * 256) -> str:
    """Compute hex SHA-256 digest of a file in streaming chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def atomic_write_text(path: Path, text: str) -> Path:
    """Atomically write UTF-8 text via sibling temporary file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, path)
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return path


def atomic_write_json(path: Path, data: Any) -> Path:
    """Atomically persist formatted UTF-8 JSON."""
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return atomic_write_text(path, payload)


def copy_file_atomic(src: Path, dst: Path) -> Path:
    """Copy `src` to `dst` via a `.part` temp file and atomic replace."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part_path = dst.with_name(f"{dst.name}.part")
    try:
        shutil.copy2(src, part_path)
        os.replace(part_path, dst)
    except BaseException:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise
    return dst


def http_get_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 12.0,
) -> Any:
    """Fetch JSON over HTTP/HTTPS with proxy env support and clean error wrapping."""
    req_headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)

    try:
        import httpx

        with httpx.Client(
            timeout=httpx.Timeout(connect=min(5.0, timeout), read=timeout, write=timeout, pool=5.0),
            follow_redirects=True,
            trust_env=True,
        ) as client:
            resp = client.get(url, headers=req_headers, params=params)
            if resp.status_code >= 400:
                raise HubNetworkError(
                    f"HTTP {resp.status_code} from {url}",
                    hint="Verify the asset ID, provider availability, or network/proxy configuration.",
                )
            try:
                return resp.json()
            except ValueError as exc:
                raise HubNetworkError(
                    f"Upstream returned invalid JSON from {url}: {exc}",
                    hint="Check proxy interception or upstream service status.",
                ) from exc
    except HubNetworkError:
        raise
    except ImportError:
        pass
    except Exception as exc:
        raise HubNetworkError(
            f"Network request failed for {url}: {exc}",
            hint="Check internet connectivity, DNS, and HTTP_PROXY/HTTPS_PROXY environment variables.",
        ) from exc

    # Fallback to urllib if httpx is unavailable
    full_url = url
    if params:
        from urllib.parse import urlencode

        sep = "&" if "?" in full_url else "?"
        full_url = f"{full_url}{sep}{urlencode(params)}"
    req = urllib.request.Request(full_url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise HubNetworkError(
            f"HTTP {exc.code} from {full_url}: {exc.reason}",
            hint="Verify the asset ID, provider availability, or network/proxy configuration.",
        ) from exc
    except Exception as exc:
        raise HubNetworkError(
            f"Network request failed for {full_url}: {exc}",
            hint="Check internet connectivity, DNS, and HTTP_PROXY/HTTPS_PROXY environment variables.",
        ) from exc


def download_file_atomic(
    url: str,
    dest_path: Path,
    *,
    headers: dict[str, str] | None = None,
    expected_sha256: str | None = None,
    timeout: float = 15.0,
) -> tuple[Path, str, int]:
    """Stream-download `url` to `<dest>.part`, verify SHA-256, and atomically rename.

    On ANY error (network, proxy, HTTP status, I/O, checksum mismatch), removes `.part`
    before raising so zero partial files are ever left behind.
    """
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    part_path = dest_path.with_name(f"{dest_path.name}.part")
    hasher = hashlib.sha256()
    total_bytes = 0
    created_part = False

    def _cleanup_part() -> None:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass

    try:
        import httpx

        with httpx.Client(
            timeout=httpx.Timeout(connect=min(5.0, timeout), read=timeout, write=timeout, pool=5.0),
            follow_redirects=True,
            trust_env=True,
        ) as client:
            with client.stream("GET", url, headers=req_headers) as resp:
                if resp.status_code >= 400:
                    raise HubNetworkError(
                        f"HTTP {resp.status_code} downloading {url}",
                        hint="Verify the asset ID/resolution and network or proxy settings.",
                    )
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with part_path.open("wb") as fh:
                    created_part = True
                    for chunk in resp.iter_bytes(chunk_size=1024 * 64):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        hasher.update(chunk)
                        total_bytes += len(chunk)
    except HubNetworkError:
        _cleanup_part()
        raise
    except ImportError:
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with part_path.open("wb") as fh:
                    created_part = True
                    while True:
                        chunk = resp.read(1024 * 64)
                        if not chunk:
                            break
                        fh.write(chunk)
                        hasher.update(chunk)
                        total_bytes += len(chunk)
        except urllib.error.HTTPError as exc:
            _cleanup_part()
            raise HubNetworkError(
                f"HTTP {exc.code} downloading {url}: {exc.reason}",
                hint="Verify the asset ID/resolution and network or proxy settings.",
            ) from exc
        except Exception as exc:
            _cleanup_part()
            raise HubNetworkError(
                f"Download failed for {url}: {exc}",
                hint="Check internet connectivity and HTTP_PROXY/HTTPS_PROXY settings.",
            ) from exc
    except BaseException as exc:
        _cleanup_part()
        if isinstance(exc, HubValidationError):
            raise
        if isinstance(exc, Exception):
            raise HubNetworkError(
                f"Download failed for {url}: {exc}",
                hint="Check internet connectivity and HTTP_PROXY/HTTPS_PROXY settings.",
            ) from exc
        raise

    if not created_part or not part_path.is_file() or total_bytes <= 0:
        _cleanup_part()
        raise HubNetworkError(
            f"Downloaded empty response from {url}",
            hint="Upstream returned 0 bytes; verify asset URL and connectivity.",
        )

    digest = hasher.hexdigest()
    if expected_sha256:
        want = expected_sha256.strip().lower()
        if digest != want:
            _cleanup_part()
            raise HubValidationError(
                f"SHA-256 mismatch for {dest_path.name}: expected {want}, got {digest}",
                hint="Retry the download or check upstream mirror integrity.",
            )

    try:
        os.replace(part_path, dest_path)
    except BaseException:
        _cleanup_part()
        raise

    return dest_path, digest, total_bytes


def extract_zip_safe(
    zip_path: Path,
    dest_dir: Path,
    *,
    max_files: int = 256,
    max_bytes: int = 512 * 1024 * 1024,
) -> list[Path]:
    """Safely extract a zip archive into `dest_dir` with zip-slip and zip-bomb guards."""
    src = Path(zip_path).expanduser().resolve()
    target_root = Path(dest_dir).expanduser().resolve()
    target_root.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    total_size = 0

    with zipfile.ZipFile(src, "r") as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if len(infos) > max_files:
            raise HubValidationError(f"Zip archive {src.name} exceeds max file limit ({len(infos)} > {max_files}).")
        for info in infos:
            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.startswith("/") or raw_name.startswith("__MACOSX/"):
                continue
            rel = Path(raw_name)
            if rel.is_absolute() or ".." in rel.parts:
                raise HubValidationError(f"Unsafe archive entry path rejected: {info.filename!r}")
            if is_ignored_file(rel):
                continue
            total_size += max(0, int(info.file_size))
            if total_size > max_bytes:
                raise HubValidationError(f"Zip archive {src.name} exceeds decompressed size cap ({max_bytes} bytes).")

            dest_file = (target_root / rel).resolve()
            if target_root not in dest_file.parents and dest_file != target_root:
                raise HubValidationError(f"Zip-slip escape rejected: {info.filename!r}")
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            part = dest_file.with_name(f"{dest_file.name}.part")
            try:
                with zf.open(info, "r") as zsrc, part.open("wb") as fout:
                    shutil.copyfileobj(zsrc, fout, length=1024 * 64)
                os.replace(part, dest_file)
            except BaseException:
                if part.exists():
                    part.unlink(missing_ok=True)
                raise
            extracted.append(dest_file)
    return extracted


class HubCache:
    """Manages the on-disk Omni3D asset hub cache and catalog index."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.cache_dir = self.root / "cache"
        self.catalog_path = self.root / "catalog.json"

    def ensure_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.root / "indexes").mkdir(parents=True, exist_ok=True)

    def load_index(self, name: str, *, ttl_seconds: int = 86400) -> tuple[Any | None, str, bool]:
        """Load cached provider index `(data, etag, is_fresh)` from `hub_dir/indexes/<name>.json`."""
        idx_path = self.root / "indexes" / f"{sanitize_filename(name)}.json"
        if not idx_path.is_file():
            return None, "", False
        try:
            wrapper = json.loads(idx_path.read_text(encoding="utf-8"))
        except Exception:
            return None, "", False
        if not isinstance(wrapper, dict) or "data" not in wrapper:
            return None, "", False
        fetched_at = float(wrapper.get("fetched_at", 0.0) or 0.0)
        is_fresh = (time.time() - fetched_at) < max(0, int(ttl_seconds))
        return wrapper.get("data"), str(wrapper.get("etag") or ""), is_fresh

    def save_index(self, name: str, data: Any, *, etag: str = "") -> Path:
        """Persist lightweight provider catalog index atomically with timestamp and ETag."""
        self.ensure_dirs()
        idx_path = self.root / "indexes" / f"{sanitize_filename(name)}.json"
        return atomic_write_json(
            idx_path,
            {
                "schema_version": "1.0",
                "fetched_at": time.time(),
                "etag": etag,
                "data": data,
            },
        )

    def load_catalog(self) -> dict[str, Any]:
        if not self.catalog_path.is_file():
            return {"schema_version": "1.0", "entries": {}}
        try:
            data = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except Exception:
            return {"schema_version": "1.0", "entries": {}}
        if not isinstance(data, dict):
            return {"schema_version": "1.0", "entries": {}}
        entries = data.get("entries")
        if not isinstance(entries, dict):
            entries = {}
        return {"schema_version": str(data.get("schema_version", "1.0")), "entries": entries}

    def save_catalog(self, catalog: dict[str, Any]) -> Path:
        self.ensure_dirs()
        payload = {
            "schema_version": str(catalog.get("schema_version", "1.0")),
            "updated_at": utc_now_iso(),
            "entries": catalog.get("entries", {}),
        }
        return atomic_write_json(self.catalog_path, payload)

    @staticmethod
    def make_key(provider: str, asset_id: str, res: str = "") -> str:
        prov = provider.strip().lower()
        aid = asset_id.strip().lower()
        r = res.strip().lower()
        return f"{prov}:{aid}:{r}" if r else f"{prov}:{aid}"

    def asset_dest_path(self, provider: str, asset_id: str, filename: str, res: str = "") -> Path:
        prov_seg = sanitize_filename(provider.lower(), fallback="provider")
        id_seg = sanitize_filename(asset_id, fallback="asset")
        if res:
            id_seg = sanitize_filename(f"{id_seg}_{res.lower()}", fallback=id_seg)
        file_seg = sanitize_filename(filename, fallback="asset.bin")
        return self.cache_dir / prov_seg / id_seg / file_seg

    def lookup(self, provider: str, asset_id: str, res: str = "") -> dict[str, Any] | None:
        """Return verified cached catalog entry if file exists, is not .part, and matches SHA-256."""
        catalog = self.load_catalog()
        entries = catalog["entries"]
        key = self.make_key(provider, asset_id, res)
        entry = entries.get(key)
        if entry is None and res:
            entry = entries.get(self.make_key(provider, asset_id, ""))
        if not isinstance(entry, dict):
            return None
        path_str = str(entry.get("path", "")).strip()
        if not path_str:
            return None
        fpath = Path(path_str)
        if not fpath.is_file() or is_ignored_file(fpath):
            return None
        stored_sha = str(entry.get("sha256", "")).strip().lower()
        if stored_sha:
            try:
                actual_sha = sha256_file(fpath)
            except OSError:
                return None
            if actual_sha != stored_sha:
                return None
        return entry

    def record(
        self,
        *,
        provider: str,
        asset_id: str,
        name: str,
        domain: str,
        path: Path,
        sha256: str,
        size_bytes: int,
        res: str = "",
        source: str = "",
        author: str = "Unknown",
        license_name: str = "Unknown",
        url: str = "",
        paired_textures: list[str] | None = None,
        pbr_maps: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        catalog = self.load_catalog()
        key = self.make_key(provider, asset_id, res)
        entry: dict[str, Any] = {
            "key": key,
            "id": asset_id,
            "name": name,
            "domain": domain,
            "provider": provider.strip().lower(),
            "source": source or provider,
            "author": author,
            "license": license_name,
            "url": url,
            "path": str(path.resolve()),
            "sha256": sha256,
            "resolution": res,
            "size_bytes": int(size_bytes),
            "paired_textures": list(paired_textures or []),
            "pbr_maps": dict(pbr_maps or {}),
            "cached": True,
            "cached_at": utc_now_iso(),
        }
        catalog["entries"][key] = entry
        self.save_catalog(catalog)
        return entry

    def list_cached(self, *, domain: str | None = None, provider: str | None = None) -> list[dict[str, Any]]:
        """List valid cached assets, strictly ignoring .part/.tmp and missing files."""
        catalog = self.load_catalog()
        items: list[dict[str, Any]] = []
        seen_paths: set[str] = set()

        for entry in catalog["entries"].values():
            if not isinstance(entry, dict):
                continue
            p_str = str(entry.get("path", "")).strip()
            if not p_str:
                continue
            fpath = Path(p_str)
            if not fpath.is_file() or is_ignored_file(fpath):
                continue
            if provider and str(entry.get("provider", "")).lower() != provider.lower():
                continue
            if domain and domain != "all" and str(entry.get("domain", "")).lower() != domain.lower():
                continue
            norm = os.path.normcase(str(fpath.resolve()))
            if norm in seen_paths:
                continue
            seen_paths.add(norm)
            items.append(dict(entry))

        # Also discover any valid non-partial files manually placed inside cache_dir
        if self.cache_dir.is_dir():
            for fpath in sorted(self.cache_dir.rglob("*")):
                if not fpath.is_file() or is_ignored_file(fpath):
                    continue
                if fpath.name.lower() in {"catalog.json", "credits.json"}:
                    continue
                norm = os.path.normcase(str(fpath.resolve()))
                if norm in seen_paths:
                    continue
                rel = fpath.relative_to(self.cache_dir)
                prov_name = rel.parts[0].lower() if len(rel.parts) >= 2 else "cache"
                if provider and prov_name != provider.lower():
                    continue
                from o3d.hub.registry import classify_extension

                dom = classify_extension(fpath) or "models"
                if domain and domain != "all" and dom != domain.lower():
                    continue
                seen_paths.add(norm)
                try:
                    sz = fpath.stat().st_size
                except OSError:
                    sz = 0
                items.append(
                    {
                        "id": fpath.stem,
                        "name": fpath.name,
                        "domain": dom,
                        "provider": prov_name,
                        "source": prov_name,
                        "author": "Unknown",
                        "license": "Unknown",
                        "url": "",
                        "path": str(fpath.resolve()),
                        "sha256": "",
                        "resolution": "",
                        "size_bytes": sz,
                        "paired_textures": [],
                        "cached": True,
                    }
                )

        items.sort(key=lambda x: (str(x.get("provider", "")), str(x.get("name", ""))))
        return items

    def store_local_file(
        self,
        src_path: Path,
        *,
        provider: str,
        asset_id: str,
        name: str,
        domain: str,
        res: str = "",
        source: str = "",
        author: str = "Unknown",
        license_name: str = "CC0",
        url: str = "",
    ) -> tuple[Path, str, int]:
        """Copy a local or built-in asset into cache atomically and record it."""
        dest = self.asset_dest_path(provider, asset_id, src_path.name, res=res)
        copy_file_atomic(src_path, dest)
        digest = sha256_file(dest)
        size_bytes = dest.stat().st_size
        self.record(
            provider=provider,
            asset_id=asset_id,
            name=name,
            domain=domain,
            path=dest,
            sha256=digest,
            size_bytes=size_bytes,
            res=res,
            source=source,
            author=author,
            license_name=license_name,
            url=url,
        )
        return dest, digest, size_bytes
