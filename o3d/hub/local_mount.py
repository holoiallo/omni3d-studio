"""Idempotent local asset directory mounts with backup filtering and texture pairing."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from o3d.hub.cache import atomic_write_json, utc_now_iso
from o3d.hub.registry import (
    AssetRecord,
    HubNotFoundError,
    HubValidationError,
    TEXTURE_EXTENSIONS,
    classify_extension,
    is_ignored_file,
    is_skipped_dir,
    normalize_domain,
    sanitize_query,
)

_MESH_PAIR_EXTS = frozenset({".fbx", ".obj", ".gltf", ".glb", ".dae"})
_EXPORT_DIR_NAMES = frozenset({"export", "exports", "fbx", "mesh", "meshes", "model", "models"})
_TEXTURE_DIR_NAMES = frozenset({"textures", "texture", "tex", "maps", "map", "materials", "images"})


def _canonical_path_key(path: Path) -> str:
    return os.path.normcase(str(path.expanduser().resolve()))


def _collect_textures_in_dir(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    found: list[str] = []
    try:
        for entry in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file() or is_ignored_file(entry):
                continue
            if entry.suffix.lower() in TEXTURE_EXTENSIONS:
                found.append(str(entry.resolve()))
    except OSError:
        return []
    return found


def _pair_textures_for_model(model_path: Path, mount_root: Path) -> list[str]:
    """Find matching textures in same folder, child Textures/, or sibling Textures/ (e.g. Rocketbox)."""
    if model_path.suffix.lower() not in _MESH_PAIR_EXTS:
        return []

    paired: list[str] = []
    seen: set[str] = set()

    def _add(paths: list[str]) -> None:
        for p in paths:
            k = os.path.normcase(p)
            if k not in seen:
                seen.add(k)
                paired.append(p)

    parent = model_path.parent
    stem_low = model_path.stem.lower()
    root_resolved = mount_root.resolve()

    # 1. Textures in same directory (matching stem prefix/substring, or all if dedicated asset folder)
    same_dir_tex = _collect_textures_in_dir(parent)
    if same_dir_tex:
        stem_matches = [p for p in same_dir_tex if stem_low in Path(p).stem.lower()]
        if stem_matches:
            _add(stem_matches)
        elif parent != root_resolved:
            # Dedicated subdirectory containing this mesh + its textures
            sibling_meshes = [
                c for c in parent.iterdir() if c.is_file() and c.suffix.lower() in _MESH_PAIR_EXTS and not is_ignored_file(c)
            ]
            if len(sibling_meshes) <= 2:
                _add(same_dir_tex)

    # 2. Child texture folders directly beneath model's parent (e.g. <Asset>/Textures/)
    try:
        for child in sorted(parent.iterdir(), key=lambda p: p.name.lower()):
            if child.is_dir() and child.name.lower() in _TEXTURE_DIR_NAMES:
                _add(_collect_textures_in_dir(child))
    except OSError:
        pass

    # 3. Sibling texture folders under grandparent (Rocketbox pattern: <Char>/Export/<Char>.fbx + <Char>/Textures/*.tga)
    grandparent = parent.parent
    if grandparent != parent and parent != root_resolved:
        try:
            in_mount = grandparent == root_resolved or root_resolved in grandparent.parents
        except Exception:
            in_mount = False
        if in_mount:
            # Prefer sibling texture folders when parent is Export/Mesh/Models or shares the asset name
            check_sibling = (
                parent.name.lower() in _EXPORT_DIR_NAMES
                or grandparent.name.lower() == stem_low
                or stem_low.startswith(grandparent.name.lower())
            )
            if check_sibling:
                try:
                    for sib in sorted(grandparent.iterdir(), key=lambda p: p.name.lower()):
                        if sib.is_dir() and sib.name.lower() in _TEXTURE_DIR_NAMES:
                            _add(_collect_textures_in_dir(sib))
                except OSError:
                    pass

    return paired


def scan_local_directory(root: Path, mount_name: str) -> list[dict[str, Any]]:
    """Recursively scan `root` for supported assets, filtering backups and pairing textures."""
    resolved_root = root.expanduser().resolve()
    assets: list[dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(resolved_root):
        dirnames[:] = sorted(d for d in dirnames if not is_skipped_dir(d))
        base = Path(dirpath)
        for fname in sorted(filenames):
            fpath = base / fname
            if is_ignored_file(fpath):
                continue
            domain = classify_extension(fpath)
            if domain is None:
                continue
            try:
                resolved = fpath.resolve()
                size_bytes = resolved.stat().st_size
            except OSError:
                continue
            try:
                rel = resolved.relative_to(resolved_root).as_posix()
            except ValueError:
                rel = resolved.name
            paired = _pair_textures_for_model(resolved, resolved_root)
            tags = [part.lower() for part in Path(rel).parent.parts if part and part != "."]
            tags.append(resolved.suffix.lstrip(".").lower())

            assets.append(
                {
                    "id": f"{mount_name}/{rel}",
                    "name": resolved.name,
                    "stem": resolved.stem,
                    "rel_path": rel,
                    "domain": domain,
                    "provider": "local",
                    "source": f"local:{mount_name}",
                    "author": "Local",
                    "license": "Local",
                    "url": "",
                    "path": str(resolved),
                    "sha256": "",
                    "resolution": "",
                    "size_bytes": int(size_bytes),
                    "tags": tags,
                    "paired_textures": paired,
                    "mount_name": mount_name,
                    "cached": True,
                }
            )
    return assets


class LocalMountManager:
    """Manages persistent, idempotent local asset mounts in `<O3D_HOME>/hub_mounts.json`."""

    def __init__(self, mounts_file: Path, extra_asset_dirs: list[Path] | None = None) -> None:
        self.mounts_file = Path(mounts_file).expanduser().resolve()
        self.extra_asset_dirs = list(extra_asset_dirs or [])

    def _load_raw(self) -> dict[str, Any]:
        if not self.mounts_file.is_file():
            return {"schema_version": "1.0", "mounts": []}
        try:
            data = json.loads(self.mounts_file.read_text(encoding="utf-8"))
        except Exception:
            return {"schema_version": "1.0", "mounts": []}
        if not isinstance(data, dict):
            return {"schema_version": "1.0", "mounts": []}
        mounts = data.get("mounts")
        if not isinstance(mounts, list):
            mounts = []
        return {"schema_version": str(data.get("schema_version", "1.0")), "mounts": mounts}

    def _save_raw(self, mounts: list[dict[str, Any]]) -> Path:
        # Deduplicate defensively by canonical path before saving
        dedup: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in mounts:
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            key = _canonical_path_key(Path(str(entry["path"])))
            if key in seen:
                continue
            seen.add(key)
            dedup.append(entry)
        return atomic_write_json(
            self.mounts_file,
            {
                "schema_version": "1.0",
                "updated_at": utc_now_iso(),
                "mounts": dedup,
            },
        )

    def _unique_name(self, base_name: str, existing_mounts: list[dict[str, Any]], exclude_key: str) -> str:
        taken = {
            str(m.get("name", "")).lower()
            for m in existing_mounts
            if _canonical_path_key(Path(str(m.get("path", "")))) != exclude_key
        }
        cand = base_name.strip() or "local_assets"
        if cand.lower() not in taken:
            return cand
        idx = 2
        while f"{cand}_{idx}".lower() in taken:
            idx += 1
        return f"{cand}_{idx}"

    def mount(self, directory: str | Path, *, name: str | None = None) -> dict[str, Any]:
        """Mount and index a local directory idempotently (zero duplicate entries)."""
        raw_path = Path(directory).expanduser()
        if not raw_path.exists():
            raise HubNotFoundError(
                f"Local mount directory does not exist: {raw_path}",
                hint="Pass an existing directory path to `o3d hub mount <dir>`.",
            )
        if not raw_path.is_dir():
            raise HubValidationError(
                f"Local mount path is not a directory: {raw_path}",
                hint="Pass a directory path rather than a single file.",
            )

        resolved = raw_path.resolve()
        path_key = _canonical_path_key(resolved)

        state = self._load_raw()
        mounts: list[dict[str, Any]] = [m for m in state["mounts"] if isinstance(m, dict) and m.get("path")]

        existing_idx: int | None = None
        for idx, entry in enumerate(mounts):
            if _canonical_path_key(Path(str(entry["path"]))) == path_key:
                existing_idx = idx
                break

        if name and name.strip():
            mount_name = name.strip()
        elif existing_idx is not None and mounts[existing_idx].get("name"):
            mount_name = str(mounts[existing_idx]["name"])
        else:
            mount_name = self._unique_name(resolved.name or "local_lib", mounts, exclude_key=path_key)

        assets = scan_local_directory(resolved, mount_name=mount_name)
        paired_count = sum(1 for a in assets if a.get("paired_textures"))

        record: dict[str, Any] = {
            "name": mount_name,
            "path": str(resolved),
            "mounted_at": mounts[existing_idx].get("mounted_at", utc_now_iso()) if existing_idx is not None else utc_now_iso(),
            "indexed_at": utc_now_iso(),
            "asset_count": len(assets),
            "paired_model_count": paired_count,
            "assets": assets,
        }

        updated = existing_idx is not None
        if existing_idx is not None:
            mounts[existing_idx] = record
        else:
            mounts.append(record)

        self._save_raw(mounts)
        return {
            "ok": True,
            "name": mount_name,
            "path": str(resolved),
            "updated": updated,
            "asset_count": len(assets),
            "paired_model_count": paired_count,
            "mounts_file": str(self.mounts_file),
        }

    def unmount(self, target: str) -> dict[str, Any]:
        """Remove a mounted directory by alias name or path."""
        tok = target.strip()
        if not tok:
            raise HubValidationError("Mount name or path is required for unmount.")

        state = self._load_raw()
        mounts: list[dict[str, Any]] = [m for m in state["mounts"] if isinstance(m, dict) and m.get("path")]
        tok_low = tok.lower()
        try:
            tok_path_key = _canonical_path_key(Path(tok))
        except Exception:
            tok_path_key = ""

        kept: list[dict[str, Any]] = []
        removed: dict[str, Any] | None = None
        for entry in mounts:
            entry_name = str(entry.get("name", "")).lower()
            entry_path_key = _canonical_path_key(Path(str(entry["path"])))
            if removed is None and (entry_name == tok_low or (tok_path_key and entry_path_key == tok_path_key)):
                removed = entry
            else:
                kept.append(entry)

        if removed is None:
            raise HubNotFoundError(
                f"No mounted directory matches {target!r}.",
                hint="Run `o3d hub list-mounts` to see active mounts.",
            )

        self._save_raw(kept)
        return {
            "ok": True,
            "removed": {
                "name": removed.get("name"),
                "path": removed.get("path"),
                "asset_count": removed.get("asset_count", 0),
            },
            "remaining_mounts": len(kept),
        }

    def list_mounts(self) -> list[dict[str, Any]]:
        """List persisted local mounts with summary stats."""
        state = self._load_raw()
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in state["mounts"]:
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            p = Path(str(entry["path"]))
            key = _canonical_path_key(p)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "name": str(entry.get("name") or p.name),
                    "path": str(p),
                    "exists": p.is_dir(),
                    "asset_count": int(entry.get("asset_count", len(entry.get("assets", [])))),
                    "paired_model_count": int(entry.get("paired_model_count", 0)),
                    "mounted_at": entry.get("mounted_at"),
                    "indexed_at": entry.get("indexed_at"),
                    "source": "hub_mounts",
                }
            )
        return out

    def list_assets(self, *, domain: str = "all") -> list[dict[str, Any]]:
        """Return deduplicated assets across all mounted directories."""
        norm_domain = normalize_domain(domain)
        state = self._load_raw()
        items: list[dict[str, Any]] = []
        seen_paths: set[str] = set()

        for entry in state["mounts"]:
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            raw_assets = entry.get("assets")
            if not isinstance(raw_assets, list):
                mount_path = Path(str(entry["path"]))
                if mount_path.is_dir():
                    raw_assets = scan_local_directory(mount_path, str(entry.get("name") or mount_path.name))
                else:
                    raw_assets = []
            for asset in raw_assets:
                if not isinstance(asset, dict):
                    continue
                apath = Path(str(asset.get("path", "")))
                if not apath.name or is_ignored_file(apath):
                    continue
                if norm_domain not in {"all", "local"} and str(asset.get("domain", "")).lower() != norm_domain:
                    continue
                key = os.path.normcase(str(apath))
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                items.append(dict(asset))

        return items

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        """Search all mounted local assets safely with scoring and strict limit enforcement."""
        eff_limit = max(0, min(int(limit), 500))
        if eff_limit == 0:
            return []

        norm_domain = normalize_domain(domain)
        safe_q = sanitize_query(query)
        tokens = [t.lower() for t in safe_q.split() if t]
        all_assets = self.list_assets(domain=norm_domain)

        scored: list[tuple[int, str, dict[str, Any]]] = []
        for asset in all_assets:
            name = str(asset.get("name", ""))
            stem = str(asset.get("stem", Path(name).stem))
            rel = str(asset.get("rel_path", ""))
            mount_name = str(asset.get("mount_name", ""))
            tags = " ".join(str(t) for t in asset.get("tags", []))
            paired_names = " ".join(Path(p).name for p in asset.get("paired_textures", []))
            haystack = f"{name} {stem} {rel} {mount_name} {tags} {paired_names}".lower()

            if not tokens:
                score = 1
            else:
                if not all(tok in haystack for tok in tokens):
                    continue
                score = 10
                name_low = name.lower()
                stem_low = stem.lower()
                joined = " ".join(tokens)
                if stem_low == joined or name_low == joined:
                    score += 50
                elif joined in name_low:
                    score += 25
                if asset.get("paired_textures"):
                    score += 5
            scored.append((score, rel.lower(), asset))

        scored.sort(key=lambda item: (-item[0], item[1]))
        results: list[AssetRecord] = []
        for _, _, asset in scored[:eff_limit]:
            results.append(
                AssetRecord(
                    id=str(asset.get("id", asset.get("name", ""))),
                    name=str(asset.get("name", "")),
                    domain=str(asset.get("domain", "models")),
                    provider="local",
                    source=str(asset.get("source", "local")),
                    author=str(asset.get("author", "Local")),
                    license=str(asset.get("license", "Local")),
                    url="",
                    path=str(asset.get("path", "")),
                    sha256=str(asset.get("sha256", "")),
                    resolution=str(asset.get("resolution", "")),
                    size_bytes=int(asset.get("size_bytes", 0)),
                    tags=list(asset.get("tags", [])),
                    paired_textures=list(asset.get("paired_textures", [])),
                    mount_name=str(asset.get("mount_name", "")),
                    cached=True,
                )
            )
        return results
