"""Federated online, built-in, and local asset providers for Omni3D Studio Hub."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlparse

from o3d.config import O3DConfig, get_config
from o3d.hub.cache import (
    HubCache,
    atomic_write_text,
    copy_file_atomic,
    download_file_atomic,
    extract_zip_safe,
    http_get_json,
    sha256_file,
)
from o3d.hub.credits import CreditLedger
from o3d.hub.local_mount import LocalMountManager
from o3d.hub.registry import (
    MODEL_EXTENSIONS,
    TEXTURE_EXTENSIONS,
    AssetRecord,
    BaseProvider,
    DownloadResult,
    HubAuthError,
    HubNetworkError,
    HubNotFoundError,
    HubValidationError,
    ProviderRegistry,
    classify_pbr_maps,
    normalize_domain,
    sanitize_filename,
    sanitize_query,
)

_OPENVDB_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": "smoke",
        "name": "smoke.vdb.zip",
        "url": "https://artifacts.aswf.io/io/aswf/openvdb/models/smoke.vdb.zip/1.0.0/smoke.vdb.zip-1.0.0.zip",
        "author": "ASWF OpenVDB",
        "license": "CC-BY-SA-3.0",
        "tags": "smoke plume pyro volume vdb",
    },
    {
        "id": "bunny_cloud",
        "name": "bunny_cloud.vdb.zip",
        "url": "https://artifacts.aswf.io/io/aswf/openvdb/models/bunny_cloud.vdb.zip/1.0.0/bunny_cloud.vdb.zip-1.0.0.zip",
        "author": "ASWF OpenVDB",
        "license": "CC-BY-SA-3.0",
        "tags": "cloud bunny fog volume vdb",
    },
    {
        "id": "explosion",
        "name": "explosion.vdb.zip",
        "url": "https://artifacts.aswf.io/io/aswf/openvdb/models/explosion.vdb.zip/1.0.0/explosion.vdb.zip-1.0.0.zip",
        "author": "ASWF OpenVDB",
        "license": "CC-BY-SA-3.0",
        "tags": "explosion fireball pyro blast vdb",
    },
    {
        "id": "fire",
        "name": "fire.vdb.zip",
        "url": "https://artifacts.aswf.io/io/aswf/openvdb/models/fire.vdb.zip/1.0.0/fire.vdb.zip-1.0.0.zip",
        "author": "ASWF OpenVDB",
        "license": "CC-BY-SA-3.0",
        "tags": "fire flame pyro combustion vdb",
    },
    {
        "id": "dragon",
        "name": "dragon.vdb.zip",
        "url": "https://artifacts.aswf.io/io/aswf/openvdb/models/dragon.vdb.zip/1.0.0/dragon.vdb.zip-1.0.0.zip",
        "author": "ASWF OpenVDB",
        "license": "CC-BY-SA-3.0",
        "tags": "dragon levelset sdf mesh vdb",
    },
    {
        "id": "armadillo",
        "name": "armadillo.vdb.zip",
        "url": "https://artifacts.aswf.io/io/aswf/openvdb/models/armadillo.vdb.zip/1.0.0/armadillo.vdb.zip-1.0.0.zip",
        "author": "ASWF OpenVDB",
        "license": "CC-BY-SA-3.0",
        "tags": "armadillo levelset sdf vdb",
    },
)

_CMU_BVH_CATALOG: tuple[dict[str, str], ...] = (
    {
        "id": "07_01_walk",
        "name": "07_01_walk.bvh",
        "url": "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/07/07_01.bvh",
        "author": "CMU Graphics Lab",
        "license": "CMU-MoCap-Free",
        "tags": "walk locomotion human gait cycle",
    },
    {
        "id": "09_01_run",
        "name": "09_01_run.bvh",
        "url": "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/09/09_01.bvh",
        "author": "CMU Graphics Lab",
        "license": "CMU-MoCap-Free",
        "tags": "run sprint jog locomotion",
    },
    {
        "id": "13_11_jump",
        "name": "13_11_jump.bvh",
        "url": "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/13/13_11.bvh",
        "author": "CMU Graphics Lab",
        "license": "CMU-MoCap-Free",
        "tags": "jump leap hop action",
    },
    {
        "id": "05_02_dance",
        "name": "05_02_dance.bvh",
        "url": "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/05/05_02.bvh",
        "author": "CMU Graphics Lab",
        "license": "CMU-MoCap-Free",
        "tags": "dance ballet rhythm performance",
    },
    {
        "id": "02_01_walk_turn",
        "name": "02_01_walk_turn.bvh",
        "url": "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/02/02_01.bvh",
        "author": "CMU Graphics Lab",
        "license": "CMU-MoCap-Free",
        "tags": "walk turn idle human",
    },
    {
        "id": "14_01_boxing",
        "name": "14_01_boxing.bvh",
        "url": "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/14/14_01.bvh",
        "author": "CMU Graphics Lab",
        "license": "CMU-MoCap-Free",
        "tags": "boxing punch combat action",
    },
)

_BUILTIN_IES_PROFILES: dict[str, dict[str, Any]] = {
    "spot_narrow_15deg": {
        "name": "spot_narrow_15deg.ies",
        "description": "15-degree narrow architectural spotlight",
        "angles": [0, 5, 10, 15, 20, 30, 45, 60, 90],
        "candela": [4200, 3900, 2600, 1200, 350, 60, 10, 0, 0],
        "lumens": 1200,
        "watts": 15.0,
    },
    "spot_medium_30deg": {
        "name": "spot_medium_30deg.ies",
        "description": "30-degree studio key spotlight",
        "angles": [0, 10, 20, 30, 40, 50, 60, 75, 90],
        "candela": [2400, 2250, 1750, 1050, 420, 120, 25, 0, 0],
        "lumens": 1800,
        "watts": 22.0,
    },
    "downlight_soft": {
        "name": "downlight_soft.ies",
        "description": "Recessed architectural ceiling downlight",
        "angles": [0, 10, 20, 30, 45, 60, 75, 85, 90],
        "candela": [1100, 1060, 960, 810, 520, 220, 45, 5, 0],
        "lumens": 1450,
        "watts": 16.0,
    },
    "wall_washer_asym": {
        "name": "wall_washer_asym.ies",
        "description": "Asymmetric gallery wall washer profile",
        "angles": [0, 15, 30, 45, 55, 65, 75, 85, 90],
        "candela": [900, 1150, 1480, 1320, 890, 410, 110, 15, 0],
        "lumens": 1600,
        "watts": 20.0,
    },
    "museum_gallery_accent": {
        "name": "museum_gallery_accent.ies",
        "description": "Crisp museum track accent luminaire",
        "angles": [0, 8, 16, 24, 32, 45, 60, 75, 90],
        "candela": [3600, 3300, 2100, 820, 210, 30, 5, 0, 0],
        "lumens": 1350,
        "watts": 18.0,
    },
    "stadium_flood_wide": {
        "name": "stadium_flood_wide.ies",
        "description": "High-output wide floodlight luminaire",
        "angles": [0, 15, 30, 45, 60, 70, 80, 85, 90],
        "candela": [8500, 8200, 7400, 5900, 3400, 1500, 320, 40, 0],
        "lumens": 12000,
        "watts": 120.0,
    },
}


def _render_ies_lm63(profile: dict[str, Any]) -> str:
    angles = profile["angles"]
    candela = profile["candela"]
    lines = [
        "IESNA:LM-63-2002",
        f"[TEST] Omni3D Studio Photometric Profile ({profile['name']})",
        "[MANUFAC] Omni3D Studio (CC0)",
        f"[LUMINAIRE] {profile['description']}",
        "TILT=NONE",
        f"1 {profile['lumens']} 1.0 {len(angles)} 1 1 2 0.10 0.10 0.05",
        f"1.0 1.0 {profile['watts']:.1f}",
        " ".join(str(a) for a in angles),
        "0",
        " ".join(str(c) for c in candela),
        "",
    ]
    return "\n".join(lines)


def _finalize_output_copy(
    cache_path: Path,
    out_dir: Path | None,
    *,
    paired_textures: list[str] | None = None,
) -> str:
    if out_dir is None:
        return ""
    dest_root = Path(out_dir).expanduser().resolve()
    target = dest_root / cache_path.name
    copy_file_atomic(cache_path, target)
    cache_parent = cache_path.parent.resolve()
    for raw_comp in paired_textures or []:
        comp = Path(raw_comp)
        if not comp.is_file():
            continue
        comp_res = comp.resolve()
        if comp_res == cache_path.resolve():
            continue
        try:
            rel = comp_res.relative_to(cache_parent)
        except ValueError:
            rel = Path("Textures") / comp_res.name
        copy_file_atomic(comp_res, dest_root / rel)
    return str(target)


def _safe_rel_path(rel_str: str, root_dir: Path) -> Path:
    """Validate and resolve a relative companion path inside `root_dir` against traversal."""
    cleaned = rel_str.replace("\\", "/").lstrip("/")
    rel = Path(cleaned)
    if not cleaned or rel.is_absolute() or ".." in rel.parts:
        raise HubValidationError(f"Unsafe companion path rejected: {rel_str!r}")
    root_resolved = root_dir.resolve()
    dest = (root_resolved / rel).resolve()
    if root_resolved not in dest.parents and dest != root_resolved:
        raise HubValidationError(f"Companion path escapes asset cache dir: {rel_str!r}")
    return dest


def _matches_tokens(tokens: list[str], *fields: str) -> bool:
    if not tokens:
        return True
    blob = " ".join(fields).lower()
    return all(tok in blob for tok in tokens)


class _CachingProvider(BaseProvider):
    """Shared helper mixin for cache reuse, credits recording, and output copying."""

    def __init__(self, cache: HubCache, credits: CreditLedger) -> None:
        self.cache = cache
        self.credits = credits

    def _from_cache(
        self,
        asset_id: str,
        *,
        domain: str,
        res: str,
        out_dir: Path | None,
    ) -> DownloadResult | None:
        cached = self.cache.lookup(self.name, asset_id, res)
        if cached is None:
            return None
        cache_path = Path(str(cached["path"]))
        paired = list(cached.get("paired_textures", []))
        pbr_maps = dict(cached.get("pbr_maps", {}))
        output_path = _finalize_output_copy(cache_path, out_dir, paired_textures=paired)
        self.credits.record(
            name=str(cached.get("name", cache_path.name)),
            source=str(cached.get("source", self.display_name or self.name)),
            author=str(cached.get("author", "Unknown")),
            license_name=str(cached.get("license", "Unknown")),
            sha256=str(cached.get("sha256", "")),
            url=str(cached.get("url", "")),
            asset_id=asset_id,
        )
        return DownloadResult(
            ok=True,
            provider=self.name,
            domain=str(cached.get("domain", domain)),
            asset_id=asset_id,
            name=str(cached.get("name", cache_path.name)),
            path=output_path or str(cache_path),
            cache_path=str(cache_path),
            sha256=str(cached.get("sha256", "")),
            size_bytes=int(cached.get("size_bytes", cache_path.stat().st_size)),
            cache_hit=True,
            resolution=str(cached.get("resolution", res)),
            source=str(cached.get("source", self.display_name or self.name)),
            author=str(cached.get("author", "Unknown")),
            license=str(cached.get("license", "Unknown")),
            url=str(cached.get("url", "")),
            output_path=output_path,
            paired_textures=paired,
            pbr_maps=pbr_maps,
        )

    def _record_bundle(
        self,
        *,
        saved_path: Path,
        digest: str,
        size_bytes: int,
        url: str,
        asset_id: str,
        domain: str,
        res: str,
        out_dir: Path | None,
        author: str,
        license_name: str,
        paired_textures: list[str] | None = None,
        pbr_maps: dict[str, str] | None = None,
    ) -> DownloadResult:
        source_label = self.display_name or self.name
        paired = list(paired_textures or [])
        maps = dict(pbr_maps or {})
        self.cache.record(
            provider=self.name,
            asset_id=asset_id,
            name=saved_path.name,
            domain=domain,
            path=saved_path,
            sha256=digest,
            size_bytes=size_bytes,
            res=res,
            source=source_label,
            author=author,
            license_name=license_name,
            url=url,
            paired_textures=paired,
            pbr_maps=maps,
        )
        self.credits.record(
            name=saved_path.name,
            source=source_label,
            author=author,
            license_name=license_name,
            sha256=digest,
            url=url,
            asset_id=asset_id,
        )
        output_path = _finalize_output_copy(saved_path, out_dir, paired_textures=paired)
        return DownloadResult(
            ok=True,
            provider=self.name,
            domain=domain,
            asset_id=asset_id,
            name=saved_path.name,
            path=output_path or str(saved_path),
            cache_path=str(saved_path),
            sha256=digest,
            size_bytes=size_bytes,
            cache_hit=False,
            resolution=res,
            source=source_label,
            author=author,
            license=license_name,
            url=url,
            output_path=output_path,
            paired_textures=paired,
            pbr_maps=maps,
        )

    def _finish_download(
        self,
        *,
        url: str,
        asset_id: str,
        filename: str,
        domain: str,
        res: str,
        out_dir: Path | None,
        author: str,
        license_name: str,
        headers: dict[str, str] | None = None,
        expected_sha256: str | None = None,
        paired_textures: list[str] | None = None,
        pbr_maps: dict[str, str] | None = None,
    ) -> DownloadResult:
        dest = self.cache.asset_dest_path(self.name, asset_id, filename, res=res)
        saved_path, digest, size_bytes = download_file_atomic(
            url,
            dest,
            headers=headers,
            expected_sha256=expected_sha256,
        )
        return self._record_bundle(
            saved_path=saved_path,
            digest=digest,
            size_bytes=size_bytes,
            url=url,
            asset_id=asset_id,
            domain=domain,
            res=res,
            out_dir=out_dir,
            author=author,
            license_name=license_name,
            paired_textures=paired_textures,
            pbr_maps=pbr_maps,
        )


class PolyHavenProvider(_CachingProvider):
    """Poly Haven CC0 HDRIs, PBR textures, and 3D models (`api.polyhaven.com`)."""

    name = "polyhaven"
    display_name = "Poly Haven"
    domains = ("hdri", "textures", "materials", "models")

    _API_BASE = "https://api.polyhaven.com"

    @staticmethod
    def _domain_to_type(domain: str) -> str | None:
        return {
            "hdri": "hdris",
            "textures": "textures",
            "materials": "textures",
            "models": "models",
        }.get(domain)

    @staticmethod
    def _type_int_to_domain(type_code: Any) -> str:
        return {0: "hdri", 1: "textures", 2: "models"}.get(type_code, "models")

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        norm_domain = normalize_domain(domain)
        params: dict[str, Any] = {}
        t_param = self._domain_to_type(norm_domain)
        if t_param:
            params["t"] = t_param

        data = http_get_json(f"{self._API_BASE}/assets", params=params)
        if not isinstance(data, dict):
            return []

        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        for aid, info in data.items():
            if not isinstance(info, dict):
                continue
            name = str(info.get("name") or aid)
            tags = [str(t) for t in info.get("tags", []) if isinstance(t, str)]
            cats = [str(c) for c in info.get("categories", []) if isinstance(c, str)]
            if not _matches_tokens(tokens, aid, name, " ".join(tags), " ".join(cats)):
                continue
            authors = info.get("authors")
            if isinstance(authors, dict) and authors:
                author = ", ".join(str(k) for k in authors.keys())
            else:
                author = "Poly Haven"
            dom = self._type_int_to_domain(info.get("type"))
            hits.append(
                AssetRecord(
                    id=str(aid),
                    name=name,
                    domain=dom,
                    provider=self.name,
                    source=self.display_name,
                    author=author,
                    license="CC0",
                    url=f"https://polyhaven.com/a/{aid}",
                    tags=tags + cats,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    @staticmethod
    def _pick_file_url(files_payload: dict[str, Any], domain: str, res: str) -> tuple[str, str]:
        res_order = [res.lower(), "2k", "1k", "4k", "8k"]
        sections: list[tuple[str, tuple[str, ...]]] = []
        if domain == "hdri":
            sections.append(("hdri", ("exr", "hdr")))
        elif domain in {"textures", "materials"}:
            sections.extend([("blend", ("blend",)), ("Diffuse", ("png", "jpg")), ("gltf", ("gltf",))])
        elif domain == "models":
            sections.extend([("blend", ("blend",)), ("gltf", ("gltf",)), ("fbx", ("fbx",))])
        else:
            sections.extend(
                [
                    ("hdri", ("exr", "hdr")),
                    ("blend", ("blend",)),
                    ("gltf", ("gltf",)),
                    ("Diffuse", ("png", "jpg")),
                ]
            )

        for section_name, fmts in sections:
            sec = files_payload.get(section_name)
            if not isinstance(sec, dict):
                continue
            for r in res_order:
                res_obj = sec.get(r)
                if not isinstance(res_obj, dict):
                    continue
                for fmt in fmts:
                    fmt_obj = res_obj.get(fmt)
                    if isinstance(fmt_obj, dict) and isinstance(fmt_obj.get("url"), str):
                        return fmt_obj["url"], section_name
                for fmt_obj in res_obj.values():
                    if isinstance(fmt_obj, dict) and isinstance(fmt_obj.get("url"), str):
                        return fmt_obj["url"], section_name

        # Generic fallback walk for any nested {"url": "https://..."}
        for sec_name, sec in files_payload.items():
            if not isinstance(sec, dict):
                continue
            for res_obj in sec.values():
                if not isinstance(res_obj, dict):
                    continue
                for fmt_obj in res_obj.values():
                    if isinstance(fmt_obj, dict) and isinstance(fmt_obj.get("url"), str):
                        return fmt_obj["url"], str(sec_name)
        raise HubNotFoundError("Poly Haven files payload contained no downloadable URL for requested resolution.")

    @staticmethod
    def _pick_pbr_map_urls(files_payload: dict[str, Any], res: str) -> list[tuple[str, str]]:
        """Collect all available PBR texture map URLs `(section_name, url)` for `res`."""
        res_order = [res.lower(), "2k", "1k", "4k"]
        pbr_sections = ("Diffuse", "nor_gl", "Rough", "arm", "Displacement", "AO", "Metal", "Specular", "Bump")
        collected: list[tuple[str, str]] = []
        for sec_name in pbr_sections:
            sec = files_payload.get(sec_name)
            if not isinstance(sec, dict):
                continue
            for r in res_order:
                res_obj = sec.get(r)
                if not isinstance(res_obj, dict):
                    continue
                chosen_url = ""
                for fmt in ("png", "jpg", "exr"):
                    fmt_obj = res_obj.get(fmt)
                    if isinstance(fmt_obj, dict) and isinstance(fmt_obj.get("url"), str):
                        chosen_url = fmt_obj["url"]
                        break
                if not chosen_url:
                    for fmt_obj in res_obj.values():
                        if isinstance(fmt_obj, dict) and isinstance(fmt_obj.get("url"), str):
                            chosen_url = fmt_obj["url"]
                            break
                if chosen_url:
                    collected.append((sec_name, chosen_url))
                    break
        return collected

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="asset")
        norm_domain = normalize_domain(domain)
        cached = self._from_cache(aid, domain=norm_domain, res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        files_payload = http_get_json(f"{self._API_BASE}/files/{quote(aid, safe='')}")
        if not isinstance(files_payload, dict) or not files_payload:
            raise HubNotFoundError(f"Poly Haven asset not found: {aid!r}")

        res_order = [res.lower(), "2k", "1k", "4k"]

        # 1. PBR texture/material bundle: fetch Diffuse, Normal, Roughness, ARM, Displacement, AO
        if norm_domain in {"textures", "materials"}:
            map_urls = self._pick_pbr_map_urls(files_payload, res)
            if map_urls:
                downloaded: list[Path] = []
                primary_url = map_urls[0][1]
                for _, m_url in map_urls:
                    fname = sanitize_filename(Path(urlparse(m_url).path).name or f"{aid}_{res}.png")
                    dest = self.cache.asset_dest_path(self.name, aid, fname, res=res)
                    sp, _, _ = download_file_atomic(m_url, dest)
                    downloaded.append(sp)
                pbr_maps = classify_pbr_maps(downloaded)
                primary_path = Path(pbr_maps["albedo"]) if "albedo" in pbr_maps else downloaded[0]
                digest = sha256_file(primary_path)
                total_bytes = sum(p.stat().st_size for p in downloaded if p.is_file())
                return self._record_bundle(
                    saved_path=primary_path,
                    digest=digest,
                    size_bytes=total_bytes,
                    url=primary_url,
                    asset_id=aid,
                    domain=norm_domain,
                    res=res,
                    out_dir=out_dir,
                    author="Poly Haven",
                    license_name="CC0",
                    paired_textures=[str(p) for p in downloaded],
                    pbr_maps=pbr_maps,
                )

        # 2. glTF 3D model bundle: download .gltf plus all `include` companion .bin/textures preserving layout
        if norm_domain in {"models", "all"} and isinstance(files_payload.get("gltf"), dict):
            gltf_sec = files_payload["gltf"]
            for r in res_order:
                r_obj = gltf_sec.get(r)
                gltf_entry = r_obj.get("gltf") if isinstance(r_obj, dict) else None
                if isinstance(gltf_entry, dict) and isinstance(gltf_entry.get("url"), str):
                    main_url = gltf_entry["url"]
                    main_fname = sanitize_filename(Path(urlparse(main_url).path).name or f"{aid}.gltf")
                    main_dest = self.cache.asset_dest_path(self.name, aid, main_fname, res=res)
                    asset_root = main_dest.parent
                    saved_main, digest, total_bytes = download_file_atomic(main_url, main_dest)
                    companions: list[str] = []
                    includes = gltf_entry.get("include")
                    if isinstance(includes, dict):
                        for rel_key, inc_meta in includes.items():
                            if not isinstance(inc_meta, dict) or not isinstance(inc_meta.get("url"), str):
                                continue
                            inc_dest = _safe_rel_path(str(rel_key), asset_root)
                            sp, _, sz = download_file_atomic(inc_meta["url"], inc_dest)
                            companions.append(str(sp))
                            total_bytes += sz
                    pbr_maps = classify_pbr_maps(companions)
                    return self._record_bundle(
                        saved_path=saved_main,
                        digest=digest,
                        size_bytes=total_bytes,
                        url=main_url,
                        asset_id=aid,
                        domain="models",
                        res=res,
                        out_dir=out_dir,
                        author="Poly Haven",
                        license_name="CC0",
                        paired_textures=companions,
                        pbr_maps=pbr_maps,
                    )

        url, sec_name = self._pick_file_url(files_payload, norm_domain, res)
        eff_domain = "hdri" if sec_name == "hdri" else (norm_domain if norm_domain != "all" else "models")
        fname = sanitize_filename(Path(urlparse(url).path).name or f"{aid}_{res}.bin")
        return self._finish_download(
            url=url,
            asset_id=aid,
            filename=fname,
            domain=eff_domain,
            res=res,
            out_dir=out_dir,
            author="Poly Haven",
            license_name="CC0",
        )


class AmbientCGProvider(_CachingProvider):
    """ambientCG CC0 PBR materials, textures, HDRIs, and models (`ambientcg.com/api/v2/full_json`)."""

    name = "ambientcg"
    display_name = "ambientCG"
    domains = ("textures", "materials", "hdri", "models")

    _API_URL = "https://ambientcg.com/api/v2/full_json"

    @staticmethod
    def _domain_to_type(domain: str) -> str | None:
        return {
            "textures": "Material",
            "materials": "Material",
            "hdri": "HDRI",
            "models": "3DModel",
        }.get(domain)

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        norm_domain = normalize_domain(domain)
        params: dict[str, Any] = {
            "q": sanitize_query(query),
            "limit": max(1, min(int(limit), 100)),
            "include": "tagData,downloadData",
        }
        t_val = self._domain_to_type(norm_domain)
        if t_val:
            params["type"] = t_val

        data = http_get_json(self._API_URL, params=params)
        found = data.get("foundAssets", []) if isinstance(data, dict) else []
        hits: list[AssetRecord] = []
        for item in found:
            if not isinstance(item, dict):
                continue
            aid = str(item.get("assetId") or "").strip()
            if not aid:
                continue
            dt = str(item.get("dataType") or "").lower()
            dom = "hdri" if "hdri" in dt else ("models" if "model" in dt else "materials")
            tags = [str(t) for t in item.get("tags", []) if isinstance(t, str)]
            hits.append(
                AssetRecord(
                    id=aid,
                    name=str(item.get("displayName") or aid),
                    domain=dom,
                    provider=self.name,
                    source=self.display_name,
                    author="Lennart Demes",
                    license="CC0",
                    url=str(item.get("shortLink") or f"https://ambientcg.com/view?id={aid}"),
                    tags=tags,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    @staticmethod
    def _pick_download(asset: dict[str, Any], res: str) -> tuple[str, str]:
        res_upper = res.strip().upper()
        dl_folders = asset.get("downloadFolders", {})
        candidates: list[tuple[int, str, str]] = []
        if isinstance(dl_folders, dict):
            for folder in dl_folders.values():
                if not isinstance(folder, dict):
                    continue
                categories = folder.get("downloadFiletypeCategories", {})
                if not isinstance(categories, dict):
                    continue
                for cat in categories.values():
                    if not isinstance(cat, dict):
                        continue
                    for dl in cat.get("downloads", []):
                        if not isinstance(dl, dict):
                            continue
                        link = str(dl.get("fullDownloadPath") or dl.get("downloadLink") or "").strip()
                        if not link:
                            continue
                        attr = str(dl.get("attribute") or "")
                        fname = str(dl.get("fileName") or Path(urlparse(link).path).name or "asset.zip")
                        score = 0
                        if res_upper in attr.upper() or res_upper in fname.upper():
                            score += 50
                        if "PNG" in attr.upper() or "EXR" in attr.upper():
                            score += 15
                        elif "JPG" in attr.upper():
                            score += 10
                        candidates.append((score, fname, link))
        if not candidates:
            raise HubNotFoundError(f"No downloadable files found for ambientCG asset {asset.get('assetId')!r}")
        candidates.sort(key=lambda x: -x[0])
        _, fname, link = candidates[0]
        return link, sanitize_filename(fname, fallback="ambientcg_asset.zip")

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="asset")
        norm_domain = normalize_domain(domain)
        cached = self._from_cache(aid, domain=norm_domain, res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        data = http_get_json(self._API_URL, params={"id": aid, "include": "downloadData"})
        found = data.get("foundAssets", []) if isinstance(data, dict) else []
        if not found or not isinstance(found[0], dict):
            raise HubNotFoundError(f"ambientCG asset not found: {aid!r}")

        asset = found[0]
        dt = str(asset.get("dataType") or "").lower()
        eff_domain = "hdri" if "hdri" in dt else ("models" if "model" in dt else (norm_domain if norm_domain != "all" else "materials"))
        url, fname = self._pick_download(asset, res)
        dest = self.cache.asset_dest_path(self.name, aid, fname, res=res)
        saved_path, digest, size_bytes = download_file_atomic(url, dest)

        if saved_path.suffix.lower() == ".zip":
            unpack_dir = saved_path.parent / "unpacked"
            extracted = extract_zip_safe(saved_path, unpack_dir)
            if extracted:
                img_files = [p for p in extracted if p.suffix.lower() in TEXTURE_EXTENSIONS]
                model_files = [p for p in extracted if p.suffix.lower() in MODEL_EXTENSIONS]
                hdri_files = [p for p in extracted if p.suffix.lower() in {".exr", ".hdr"}]
                pbr_maps = classify_pbr_maps(img_files)
                if eff_domain == "models" and model_files:
                    primary_path = model_files[0]
                elif eff_domain == "hdri" and hdri_files:
                    primary_path = hdri_files[0]
                elif "albedo" in pbr_maps:
                    primary_path = Path(pbr_maps["albedo"])
                elif img_files:
                    primary_path = img_files[0]
                else:
                    primary_path = extracted[0]
                p_digest = sha256_file(primary_path)
                total_sz = sum(p.stat().st_size for p in extracted if p.is_file())
                return self._record_bundle(
                    saved_path=primary_path,
                    digest=p_digest,
                    size_bytes=total_sz,
                    url=url,
                    asset_id=aid,
                    domain=eff_domain,
                    res=res,
                    out_dir=out_dir,
                    author="Lennart Demes",
                    license_name="CC0",
                    paired_textures=[str(p) for p in img_files],
                    pbr_maps=pbr_maps,
                )

        return self._record_bundle(
            saved_path=saved_path,
            digest=digest,
            size_bytes=size_bytes,
            url=url,
            asset_id=aid,
            domain=eff_domain,
            res=res,
            out_dir=out_dir,
            author="Lennart Demes",
            license_name="CC0",
        )


class MatSynthProvider(_CachingProvider):
    """MatSynth PBR material dataset on Hugging Face (`gvecchio/MatSynth`)."""

    name = "matsynth"
    display_name = "MatSynth"
    domains = ("materials", "textures")

    _HF_SEARCH_URL = "https://datasets-server.huggingface.co/search"
    _HF_ROWS_URL = "https://datasets-server.huggingface.co/rows"

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        safe_q = sanitize_query(query)
        eff_limit = max(1, min(int(limit), 50))
        if safe_q:
            data = http_get_json(
                self._HF_SEARCH_URL,
                params={
                    "dataset": "gvecchio/MatSynth",
                    "config": "default",
                    "split": "train",
                    "query": safe_q,
                    "offset": 0,
                    "length": eff_limit,
                },
            )
        else:
            data = http_get_json(
                self._HF_ROWS_URL,
                params={
                    "dataset": "gvecchio/MatSynth",
                    "config": "default",
                    "split": "train",
                    "offset": 0,
                    "length": eff_limit,
                },
            )

        rows = data.get("rows", []) if isinstance(data, dict) else []
        hits: list[AssetRecord] = []
        for entry in rows:
            row = entry.get("row", {}) if isinstance(entry, dict) else {}
            if not isinstance(row, dict):
                continue
            mat_name = str(row.get("name") or f"matsynth_{entry.get('row_idx', len(hits))}")
            meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            tags_raw = meta.get("tags", []) if isinstance(meta, dict) else []
            tags = [str(t) for t in tags_raw if isinstance(t, str)]
            basecolor = row.get("basecolor")
            src_url = str(basecolor.get("src", "")) if isinstance(basecolor, dict) else ""
            map_urls: dict[str, str] = {}
            for col_name, role_name in (
                ("basecolor", "albedo"),
                ("diffuse", "albedo"),
                ("normal", "normal"),
                ("roughness", "roughness"),
                ("metallic", "metallic"),
                ("height", "displacement"),
                ("displacement", "displacement"),
            ):
                col_val = row.get(col_name)
                if isinstance(col_val, dict) and isinstance(col_val.get("src"), str) and col_val["src"].startswith("http"):
                    map_urls.setdefault(role_name, str(col_val["src"]))
            hits.append(
                AssetRecord(
                    id=mat_name,
                    name=mat_name,
                    domain="materials",
                    provider=self.name,
                    source=self.display_name,
                    author="MatSynth Contributors",
                    license=str(meta.get("license") or "CC0"),
                    url=src_url or "https://huggingface.co/datasets/gvecchio/MatSynth",
                    tags=tags,
                    extra={"map_urls": map_urls},
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="matsynth_material")
        cached = self._from_cache(aid, domain="materials", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        hits = self.search(aid, domain="materials", limit=5)
        match = next((h for h in hits if h.id.lower() == aid.lower() or aid.lower() in h.name.lower()), None)
        map_urls = dict((match.extra or {}).get("map_urls", {})) if match else {}
        if match is None or (not match.url.startswith("http") and not map_urls):
            raise HubNotFoundError(
                f"MatSynth material {aid!r} not found or lacks direct map URL.",
                hint="Try `o3d hub search materials <query> --provider matsynth` first.",
            )
        if not map_urls and match.url.startswith("http"):
            map_urls = {"albedo": match.url}

        downloaded: list[Path] = []
        pbr_maps: dict[str, str] = {}
        total_bytes = 0
        for role, m_url in map_urls.items():
            fname = sanitize_filename(f"{aid}_{role}.png")
            dest = self.cache.asset_dest_path(self.name, aid, fname, res=res)
            sp, _, sz = download_file_atomic(m_url, dest)
            downloaded.append(sp)
            pbr_maps[role] = str(sp.resolve())
            total_bytes += sz
        primary_path = Path(pbr_maps.get("albedo") or downloaded[0])
        return self._record_bundle(
            saved_path=primary_path,
            digest=sha256_file(primary_path),
            size_bytes=total_bytes,
            url=match.url,
            asset_id=aid,
            domain="materials",
            res=res,
            out_dir=out_dir,
            author=match.author,
            license_name=match.license,
            paired_textures=[str(p) for p in downloaded],
            pbr_maps=pbr_maps,
        )


class ObjaverseProvider(_CachingProvider):
    """Objaverse open-license 3D object catalog (`allenai/objaverse`)."""

    name = "objaverse"
    display_name = "Objaverse"
    domains = ("models",)

    _SEARCH_URL = "https://api.sketchfab.com/v3/search"
    _HF_FILE_TEMPLATE = "https://huggingface.co/datasets/allenai/objaverse/resolve/main/glbs/{bucket}/{uid}.glb"

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        safe_q = sanitize_query(query)
        data = http_get_json(
            self._SEARCH_URL,
            params={
                "type": "models",
                "downloadable": "true",
                "licenses": "cc0,by",
                "q": safe_q,
                "count": max(1, min(int(limit), 24)),
            },
        )
        results = data.get("results", []) if isinstance(data, dict) else []
        hits: list[AssetRecord] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            uid = str(item.get("uid") or "").strip()
            if not uid:
                continue
            user = item.get("user") if isinstance(item.get("user"), dict) else {}
            lic = item.get("license") if isinstance(item.get("license"), dict) else {}
            hits.append(
                AssetRecord(
                    id=uid,
                    name=str(item.get("name") or uid),
                    domain="models",
                    provider=self.name,
                    source=self.display_name,
                    author=str(user.get("displayName") or user.get("username") or "Objaverse Contributor"),
                    license=str(lic.get("slug") or "CC-BY-4.0"),
                    url=str(item.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        uid = sanitize_filename(asset_id, fallback="objaverse_model")
        cached = self._from_cache(uid, domain="models", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        # Query Hugging Face Objaverse object-paths index to resolve exact GLB path
        paths_map = http_get_json("https://huggingface.co/datasets/allenai/objaverse/resolve/main/object-paths.json")
        if not isinstance(paths_map, dict) or uid not in paths_map:
            raise HubNotFoundError(
                f"Objaverse UID {uid!r} not found in allenai/objaverse index.",
                hint="Pass a valid 32-char Objaverse UID from `o3d hub search models <query> --provider objaverse`.",
            )
        rel_glb = str(paths_map[uid]).lstrip("/")
        url = f"https://huggingface.co/datasets/allenai/objaverse/resolve/main/{rel_glb}"
        return self._finish_download(
            url=url,
            asset_id=uid,
            filename=f"{uid}.glb",
            domain="models",
            res=res,
            out_dir=out_dir,
            author="Objaverse / AllenAI",
            license_name="ODC-BY-1.0",
        )


class OpenVDBProvider(_CachingProvider):
    """Open-license ASWF OpenVDB volumetric smoke/fire/cloud catalog."""

    name = "openvdb"
    display_name = "ASWF OpenVDB"
    domains = ("vdb",)

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        for entry in _OPENVDB_CATALOG:
            if not _matches_tokens(tokens, entry["id"], entry["name"], entry["tags"]):
                continue
            hits.append(
                AssetRecord(
                    id=entry["id"],
                    name=entry["name"],
                    domain="vdb",
                    provider=self.name,
                    source=self.display_name,
                    author=entry["author"],
                    license=entry["license"],
                    url=entry["url"],
                    tags=entry["tags"].split(),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="smoke")
        cached = self._from_cache(aid, domain="vdb", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        entry = next(
            (e for e in _OPENVDB_CATALOG if e["id"].lower() == aid.lower() or aid.lower() in e["name"].lower()),
            None,
        )
        if entry is None:
            raise HubNotFoundError(
                f"OpenVDB volume {aid!r} not found in catalog.",
                hint=f"Available OpenVDB volumes: {', '.join(e['id'] for e in _OPENVDB_CATALOG)}",
            )
        return self._finish_download(
            url=entry["url"],
            asset_id=entry["id"],
            filename=entry["name"],
            domain="vdb",
            res=res,
            out_dir=out_dir,
            author=entry["author"],
            license_name=entry["license"],
        )


class CMUBVHProvider(_CachingProvider):
    """CMU Motion Capture BVH animation library."""

    name = "cmu_bvh"
    display_name = "CMU MoCap BVH"
    domains = ("bvh",)

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        for entry in _CMU_BVH_CATALOG:
            if not _matches_tokens(tokens, entry["id"], entry["name"], entry["tags"]):
                continue
            hits.append(
                AssetRecord(
                    id=entry["id"],
                    name=entry["name"],
                    domain="bvh",
                    provider=self.name,
                    source=self.display_name,
                    author=entry["author"],
                    license=entry["license"],
                    url=entry["url"],
                    tags=entry["tags"].split(),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="walk")
        cached = self._from_cache(aid, domain="bvh", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        tokens = [t.lower() for t in sanitize_query(asset_id).split() if t]
        entry = next(
            (
                e
                for e in _CMU_BVH_CATALOG
                if e["id"].lower() == aid.lower()
                or _matches_tokens(tokens, e["id"], e["name"], e["tags"])
            ),
            None,
        )
        if entry is None:
            raise HubNotFoundError(
                f"CMU BVH clip {aid!r} not found in catalog.",
                hint=f"Available clips: {', '.join(e['id'] for e in _CMU_BVH_CATALOG)}",
            )
        return self._finish_download(
            url=entry["url"],
            asset_id=entry["id"],
            filename=entry["name"],
            domain="bvh",
            res=res,
            out_dir=out_dir,
            author=entry["author"],
            license_name=entry["license"],
        )


class IESProvider(_CachingProvider):
    """Built-in repo `assets/ies/` files + photometric IESNA LM-63-2002 profile catalog."""

    name = "ies"
    display_name = "Omni3D IES Photometrics"
    domains = ("ies",)

    def __init__(self, cache: HubCache, credits: CreditLedger, repo_root: Path) -> None:
        super().__init__(cache, credits)
        self.ies_dir = Path(repo_root) / "assets" / "ies"

    def _repo_ies_files(self) -> list[Path]:
        if not self.ies_dir.is_dir():
            return []
        return sorted(p for p in self.ies_dir.rglob("*.ies") if p.is_file())

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        seen_ids: set[str] = set()

        for fpath in self._repo_ies_files():
            aid = fpath.stem
            if not _matches_tokens(tokens, aid, fpath.name, "ies photometric light"):
                continue
            seen_ids.add(aid.lower())
            hits.append(
                AssetRecord(
                    id=aid,
                    name=fpath.name,
                    domain="ies",
                    provider=self.name,
                    source=self.display_name,
                    author="Omni3D Studio",
                    license="CC0",
                    path=str(fpath.resolve()),
                    size_bytes=fpath.stat().st_size,
                    tags=["ies", "photometric", "builtin"],
                    cached=True,
                )
            )
            if len(hits) >= limit:
                return hits

        for pid, prof in _BUILTIN_IES_PROFILES.items():
            if pid.lower() in seen_ids:
                continue
            if not _matches_tokens(tokens, pid, prof["name"], prof["description"], "ies light"):
                continue
            hits.append(
                AssetRecord(
                    id=pid,
                    name=prof["name"],
                    domain="ies",
                    provider=self.name,
                    source=self.display_name,
                    author="Omni3D Studio",
                    license="CC0",
                    tags=["ies", "photometric", "catalog"],
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="spot_medium_30deg")
        cached = self._from_cache(aid, domain="ies", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        # 1. Check built-in repo assets/ies/
        aid_low = aid.lower().removesuffix(".ies")
        for fpath in self._repo_ies_files():
            if fpath.stem.lower() == aid_low or fpath.name.lower() == aid.lower():
                dest, digest, size_bytes = self.cache.store_local_file(
                    fpath,
                    provider=self.name,
                    asset_id=fpath.stem,
                    name=fpath.name,
                    domain="ies",
                    res=res,
                    source=self.display_name,
                    author="Omni3D Studio",
                    license_name="CC0",
                )
                self.credits.record(
                    name=fpath.name,
                    source=self.display_name,
                    author="Omni3D Studio",
                    license_name="CC0",
                    sha256=digest,
                    url=str(fpath),
                    asset_id=fpath.stem,
                )
                out_path = _finalize_output_copy(dest, out_dir)
                return DownloadResult(
                    ok=True,
                    provider=self.name,
                    domain="ies",
                    asset_id=fpath.stem,
                    name=fpath.name,
                    path=out_path or str(dest),
                    cache_path=str(dest),
                    sha256=digest,
                    size_bytes=size_bytes,
                    cache_hit=False,
                    resolution=res,
                    source=self.display_name,
                    author="Omni3D Studio",
                    license="CC0",
                    output_path=out_path,
                )

        # 2. Check built-in photometric catalog
        prof = _BUILTIN_IES_PROFILES.get(aid_low)
        if prof is None:
            prof = next((p for k, p in _BUILTIN_IES_PROFILES.items() if aid_low in k), None)
        if prof is None:
            raise HubNotFoundError(
                f"IES profile {aid!r} not found.",
                hint=f"Available IES profiles: {', '.join(sorted(_BUILTIN_IES_PROFILES.keys()))}",
            )

        dest = self.cache.asset_dest_path(self.name, aid_low, prof["name"], res=res)
        atomic_write_text(dest, _render_ies_lm63(prof))
        digest = sha256_file(dest)
        size_bytes = dest.stat().st_size
        self.cache.record(
            provider=self.name,
            asset_id=aid_low,
            name=prof["name"],
            domain="ies",
            path=dest,
            sha256=digest,
            size_bytes=size_bytes,
            res=res,
            source=self.display_name,
            author="Omni3D Studio",
            license_name="CC0",
        )
        self.credits.record(
            name=prof["name"],
            source=self.display_name,
            author="Omni3D Studio",
            license_name="CC0",
            sha256=digest,
            asset_id=aid_low,
        )
        out_path = _finalize_output_copy(dest, out_dir)
        return DownloadResult(
            ok=True,
            provider=self.name,
            domain="ies",
            asset_id=aid_low,
            name=prof["name"],
            path=out_path or str(dest),
            cache_path=str(dest),
            sha256=digest,
            size_bytes=size_bytes,
            cache_hit=False,
            resolution=res,
            source=self.display_name,
            author="Omni3D Studio",
            license="CC0",
            output_path=out_path,
        )


_SFX_BILINGUAL_MAP: tuple[tuple[str, str], ...] = (
    ("暴雨", "rain storm"),
    ("大雨", "heavy rain"),
    ("雨声", "rain"),
    ("下雨", "rain"),
    ("雷声", "thunder"),
    ("打雷", "thunder"),
    ("闪电", "thunder lightning"),
    ("风声", "wind whoosh"),
    ("狂风", "strong wind"),
    ("呼啸", "whoosh wind"),
    ("火焰", "fire crackle"),
    ("篝火", "campfire fire crackle"),
    ("燃烧", "fire burning"),
    ("爆炸", "explosion blast"),
    ("破碎", "shatter break debris"),
    ("碎石", "rock stone crumble"),
    ("坍塌", "collapse rubble"),
    ("岩石", "stone rock impact"),
    ("金属", "metal clang impact"),
    ("钢铁", "steel metal hit"),
    ("撞击", "impact hit"),
    ("机械", "mechanical servo click"),
    ("齿轮", "gear clockwork click"),
    ("钟表", "clock watch tick"),
    ("手表", "watch tick mechanical"),
    ("滴答", "tick clock"),
    ("水花", "water splash"),
    ("溅水", "water splash"),
    ("水流", "water stream"),
    ("森林", "forest ambience wind"),
    ("鸟鸣", "forest birds ambience"),
    ("脚步", "footstep"),
    ("披风", "cloth whoosh swish"),
    ("布料", "cloth rustle"),
    ("刀剑", "sword blade clang"),
    ("铃声", "bell chime"),
    ("钟声", "bell chime"),
    ("科幻", "sci-fi synth laser"),
    ("蒸汽", "steam hiss"),
    ("电机", "motor servo hum"),
)

_NON_SFX_TITLE_TERMS: frozenset[str] = frozenset(
    {
        "podcast",
        "interview",
        "audiobook",
        "lecture",
        "speech",
        "pronunciation",
        "karaoke",
        "acapella",
        "symphony",
        "concerto",
        "sonata",
        "serenade",
        "vocal",
        "singing",
        "rap beat",
        "hip hop",
        "bgm",
        "soundtrack",
        "jingle",
    }
)

_WIKIMEDIA_SPEECH_RE = re.compile(
    r"^(?:[a-z]{2}(?:-[a-z]{2,4})?[-_]|ll-q\d+|pronunciation|de-|en-|fr-|es-|ru-|zh-|ja-)",
    re.IGNORECASE,
)

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def normalize_sfx_query(query: str) -> str:
    """Translate Chinese/bilingual Foley descriptions into clean English SFX search tokens."""
    raw = sanitize_query(query)
    if not raw:
        return "foley"
    translated_parts: list[str] = []
    remaining = raw
    for cn, en in _SFX_BILINGUAL_MAP:
        if cn in remaining:
            translated_parts.append(en)
            remaining = remaining.replace(cn, " ")
    # Keep ASCII alphanumeric tokens from the original query
    ascii_tokens = re.findall(r"[a-zA-Z0-9_-]+", remaining)
    tokens: list[str] = []
    seen: set[str] = set()
    for chunk in translated_parts + ascii_tokens:
        for tok in chunk.split():
            low = tok.lower()
            if low and low not in seen:
                seen.add(low)
                tokens.append(tok)
    return " ".join(tokens) if tokens else raw


def _is_non_sfx_title(title: str, query_low: str = "") -> bool:
    """Filter out music tracks, podcasts, and spoken pronunciation clips unless explicitly queried."""
    low = (title or "").lower()
    for term in _NON_SFX_TITLE_TERMS:
        if term in low and term not in query_low:
            return True
    return False


def _infer_audio_role(duration_s: float | None, name: str = "") -> str:
    low = (name or "").lower()
    if any(k in low for k in ("ambience", "ambient", "loop", "rain", "forest", "wind", "storm", "atmos", "roomtone", "city")):
        if duration_s is None or duration_s >= 4.0:
            return "ambience"
    if duration_s is not None and duration_s >= 8.0:
        return "ambience"
    return "foley"


class OpenverseAudioProvider(_CachingProvider):
    """Keyless WordPress Openverse Audio API indexing Freesound CC0 & Public Domain recordings."""

    name = "openverse_audio"
    display_name = "Openverse / Freesound CC0"
    domains = ("audio",)

    _API_BASE = "https://api.openverse.org/v1/audio"

    def _record_from_item(self, item: dict[str, Any]) -> AssetRecord | None:
        url = str(item.get("url") or "").strip()
        aid = str(item.get("id") or "").strip()
        if not url or not aid:
            return None
        title = str(item.get("title") or aid).strip()
        dur_ms = item.get("duration")
        dur_s = round(float(dur_ms) / 1000.0, 2) if isinstance(dur_ms, (int, float)) and dur_ms > 0 else None
        raw_tags = item.get("tags") or []
        tags: list[str] = []
        for t in raw_tags:
            if isinstance(t, dict) and t.get("name"):
                tags.append(str(t["name"]))
            elif isinstance(t, str) and t:
                tags.append(t)
        lic = str(item.get("license") or "cc0").upper()
        if lic == "PDM":
            lic = "CC0/PDM"
        role = _infer_audio_role(dur_s, title)
        return AssetRecord(
            id=aid,
            name=title,
            domain="audio",
            provider=self.name,
            source=f"Openverse ({item.get('source') or 'freesound'})",
            author=str(item.get("creator") or "Freesound Contributor"),
            license=lic,
            url=url,
            size_bytes=int(item.get("filesize") or 0),
            tags=tags[:12],
            extra={
                "duration_s": dur_s,
                "role": role,
                "filetype": str(item.get("filetype") or "mp3"),
                "bit_rate": item.get("bit_rate"),
                "landing_url": str(item.get("foreign_landing_url") or ""),
            },
        )

    def _search_local_cache(self, q_low: str, limit: int) -> list[AssetRecord]:
        """Search previously downloaded local Openverse CC0 audio stems when anonymous API returns 401/403."""
        tokens = [tok for tok in re.findall(r"[a-z0-9]+", q_low) if len(tok) >= 2]
        roots: list[Path] = []
        for attr in ("cache_dir", "root"):
            cand = getattr(self.cache, attr, None)
            if cand:
                p = Path(cand)
                for sub in (p / "cache" / self.name, p / self.name):
                    if sub.is_dir() and sub not in roots:
                        roots.append(sub)
        if not roots:
            return []
        audio_exts = {".mp3", ".wav", ".ogg", ".flac"}
        scored: list[tuple[int, AssetRecord]] = []
        for root in roots:
            for fp in root.rglob("*"):
                if not fp.is_file() or fp.suffix.lower() not in audio_exts:
                    continue
                stem_low = fp.stem.lower()
                hits_n = sum(1 for tok in tokens if tok in stem_low) if tokens else 1
                if hits_n <= 0:
                    continue
                aid = fp.parent.name.removesuffix("_audio")
                role = _infer_audio_role(None, fp.stem)
                rec = AssetRecord(
                    id=aid,
                    name=fp.stem,
                    domain="audio",
                    provider=self.name,
                    source="Openverse (local cache)",
                    author="Freesound Contributor",
                    license="CC0",
                    url="",
                    path=str(fp),
                    size_bytes=int(fp.stat().st_size),
                    tags=tokens[:8],
                    cached=True,
                    extra={
                        "role": role,
                        "filetype": fp.suffix.lstrip(".").lower(),
                        "local_cache_fallback": True,
                    },
                )
                scored.append((hits_n, rec))
        scored.sort(key=lambda pair: (-pair[0], pair[1].name.lower()))
        return [rec for _, rec in scored[: max(1, int(limit))]]

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        safe_q = normalize_sfx_query(query)
        q_low = safe_q.lower()
        page_size = max(1, min(int(limit) * 2, 30))
        try:
            data = http_get_json(
                f"{self._API_BASE}/",
                params={
                    "q": safe_q,
                    "source": "freesound",
                    "license": "cc0,pdm",
                    "page_size": page_size,
                },
            )
        except HubNetworkError as exc:
            msg = str(exc)
            if "HTTP 401" in msg or "HTTP 403" in msg or "Unauthorized" in msg:
                # Openverse anonymous endpoint now requires OAuth; fall back gracefully to local cache
                # so federated callers (`o3d audio mix` / `o3d hub search`) cleanly use cached stems + cc0_sfx.
                return self._search_local_cache(q_low, limit)
            raise
        hits: list[AssetRecord] = []
        for item in data.get("results", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "")
            if _is_non_sfx_title(title, q_low):
                continue
            rec = self._record_from_item(item)
            if rec is not None:
                hits.append(rec)
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        raw_id = asset_id.strip()
        if raw_id.lower().startswith("openverse:"):
            raw_id = raw_id.split(":", 1)[1].strip()
        aid = sanitize_filename(raw_id, fallback="openverse_sfx")
        cached = self._from_cache(aid, domain="audio", res="audio", out_dir=out_dir)
        if cached is not None:
            return cached

        match: AssetRecord | None = None
        if _UUID_RE.match(raw_id):
            try:
                detail = http_get_json(f"{self._API_BASE}/{raw_id}/")
                if isinstance(detail, dict):
                    match = self._record_from_item(detail)
            except HubNetworkError:
                match = None

        if match is None:
            hits = self.search(raw_id, domain="audio", limit=5)
            match = next((h for h in hits if h.id.lower() == raw_id.lower() or h.url), None)

        if match is None or not match.url:
            raise HubNotFoundError(
                f"Openverse CC0 audio asset {raw_id!r} not found.",
                hint="Run `o3d hub search audio <query> --provider openverse_audio` to inspect valid CC0 IDs.",
            )
        ext = Path(urlparse(match.url).path).suffix.lower() or ".mp3"
        fname = sanitize_filename(f"{Path(match.name).stem}_{match.id[:8]}{ext}", fallback=f"{aid}{ext}")
        return self._finish_download(
            url=match.url,
            asset_id=match.id,
            filename=fname,
            domain="audio",
            res="audio",
            out_dir=out_dir,
            author=match.author,
            license_name=match.license,
        )


class CC0SFXPackProvider(_CachingProvider):
    """Curated 4,000+ CC0 1.0 Foley/Impact/Mechanical/UI SFX library via cached GitHub tree index.

    Includes Kenney Impact/RPG/Interface/Sci-Fi/UI packs, 100-CC0-wood-metal,
    75-breaking-falling-hit, 40-water-splash, Smol Mechanisms, and Organic Wooshes.
    """

    name = "cc0_sfx"
    display_name = "CC0 Public Domain SFX Pack"
    domains = ("audio",)

    _TREE_URL = "https://api.github.com/repos/lavenderdotpet/CC0-Public-Domain-Sounds/git/trees/main?recursive=1"
    _RAW_BASE = "https://raw.githubusercontent.com/lavenderdotpet/CC0-Public-Domain-Sounds/main/"
    _AUDIO_EXTS = (".wav", ".ogg", ".mp3", ".flac")
    _SKIP_PACK_HINTS = ("musicjingles", "voiceoverpack", "voiceoverfighter", "warfork-cc0/music")
    # Verified direct raw.githubusercontent.com CC0 1.0 seed fallback (immune to api.github.com 60 req/hr rate limits).
    _SEED_PATHS: tuple[tuple[str, str], ...] = (
        ("kenney_impactsounds/Audio/impactMetal_heavy_000.ogg", "impact metal heavy hit clang steel"),
        ("kenney_impactsounds/Audio/impactMetal_heavy_001.ogg", "impact metal heavy hit clang steel"),
        ("kenney_impactsounds/Audio/impactMetal_medium_000.ogg", "impact metal medium clang armor"),
        ("kenney_impactsounds/Audio/impactMining_000.ogg", "impact rock stone mining hit"),
        ("kenney_impactsounds/Audio/impactPlate_heavy_000.ogg", "impact plate armor metal heavy"),
        ("kenney_impactsounds/Audio/impactPunch_heavy_000.ogg", "impact punch heavy hit thud"),
        ("kenney_impactsounds/Audio/impactWood_heavy_000.ogg", "impact wood heavy hit"),
        ("kenney_impactsounds/Audio/impactGlass_heavy_000.ogg", "impact glass shatter break"),
        ("kenney_impactsounds/Audio/footstep_concrete_000.ogg", "footstep concrete stone walk step"),
        ("kenney_impactsounds/Audio/footstep_concrete_001.ogg", "footstep concrete stone walk step"),
        ("kenney_impactsounds/Audio/footstep_wood_000.ogg", "footstep wood walk step"),
        ("kenney_impactsounds/Audio/footstep_grass_000.ogg", "footstep grass forest walk step"),
        ("kenney_impactsounds/Audio/footstep_snow_000.ogg", "footstep snow crunch walk"),
        ("75-cc0-breaking-falling-hit-sfx/bfh1_breaking_01.ogg", "breaking rock stone shatter debris crumble"),
        ("75-cc0-breaking-falling-hit-sfx/bfh1_breaking_02.ogg", "breaking rock stone shatter debris crumble"),
        ("75-cc0-breaking-falling-hit-sfx/bfh1_breaking_03.ogg", "breaking rock stone shatter debris crumble"),
        ("100-CC0-wood-metal-SFX/hammer_01.ogg", "metal hammer clang anvil forge hit"),
        ("100-CC0-wood-metal-SFX/hammer_02.ogg", "metal hammer clang anvil forge hit"),
        ("100-CC0-wood-metal-SFX/door_open_01.ogg", "wood door open creak"),
        ("40-cc0-water-splash-slime-sfx/bubble_01.ogg", "water splash bubble liquid drop"),
        ("40-cc0-water-splash-slime-sfx/bubble_02.ogg", "water splash bubble liquid drop"),
        ("bb - Smol Mechanisms (May 2021)/Cable Coiler 1.wav", "mechanism mechanical gear click servo coiler watch"),
        ("bb - Smol Mechanisms (May 2021)/Cable Coiler 2.wav", "mechanism mechanical gear click servo coiler watch"),
        ("bb - Smol Mechanisms (May 2021)/Cable Coiler 3.wav", "mechanism mechanical gear click servo switch"),
        ("Micro Pack - Organic Wooshes/Classic Swish 1.wav", "swish whoosh wind cloak cape cloth air"),
        ("Micro Pack - Organic Wooshes/Classic Swish 2.wav", "swish whoosh wind cloak cape cloth air"),
        ("Micro Pack - Organic Wooshes/Classic Swish 3.wav", "swish whoosh wind cloak cape cloth air"),
        ("kenney_rpgaudio/Audio/metalLatch.ogg", "metal latch mechanical click armor lock"),
        ("kenney_rpgaudio/Audio/beltHandle1.ogg", "leather belt cloth armor rustle"),
        ("kenney_rpgaudio/Audio/bookClose.ogg", "book paper close thud"),
        ("80-CC0-RPG-SFX/blade_01.ogg", "blade sword metal slash whoosh"),
        ("80-CC0-RPG-SFX/blade_02.ogg", "blade sword metal slash whoosh"),
        ("100-CC0-SFX/bell_01.ogg", "bell chime crystal ring tone"),
        ("100-CC0-SFX/bell_02.ogg", "bell chime crystal ring tone"),
        ("100-cc0-sfx-2/sfx100v2_air_01.ogg", "air whoosh steam hiss gust"),
        ("kenney_uiaudio/Audio/click1.ogg", "click ui interface switch tick"),
        ("kenney_interfacesounds/Audio/back_001.ogg", "interface click ui switch"),
        ("sci-fi-sounds/Audio/computerNoise_000.ogg", "sci-fi computer electronic hum ambience"),
        ("kenney_digitalaudio/Audio/laser1.ogg", "sci-fi laser digital synth zap"),
        ("MMRetroArcadeSoundsPack1_0_5/Explosions/ogg/Explosion1.ogg", "explosion blast impact boom"),
    )

    def _seed_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for rel_path, extra_tags in self._SEED_PATHS:
            p = Path(rel_path)
            pack = p.parts[0] if len(p.parts) >= 2 else "cc0_sfx"
            stem = p.stem
            aid = sanitize_filename(f"{pack}__{stem}".replace(" ", "_"), fallback=stem)
            tags = [
                tok
                for tok in re.split(r"[^a-zA-Z0-9]+", f"{pack} {p.parent.name} {stem} {extra_tags}".lower())
                if len(tok) >= 2
            ]
            entries.append(
                {
                    "id": aid,
                    "name": stem,
                    "pack": pack,
                    "rel_path": rel_path,
                    "ext": p.suffix.lower(),
                    "size_bytes": 0,
                    "tags": sorted(set(tags)),
                    "non_sfx_pack": False,
                }
            )
        return entries

    def _load_entries(self) -> list[dict[str, Any]]:
        mem = getattr(self, "_entries_mem", None)
        if isinstance(mem, list) and mem:
            return mem
        cached_idx, _, is_fresh = self.cache.load_index("cc0_sfx_tree_v1", ttl_seconds=86400)
        if isinstance(cached_idx, list) and is_fresh:
            self._entries_mem = cached_idx
            return cached_idx
        gh_headers: dict[str, str] | None = None
        gh_token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
        if gh_token:
            gh_headers = {"Authorization": f"Bearer {gh_token}"}
        try:
            payload = http_get_json(self._TREE_URL, headers=gh_headers)
        except HubNetworkError:
            if isinstance(cached_idx, list) and cached_idx:
                self._entries_mem = cached_idx
                return cached_idx
            seed = self._seed_entries()
            self._entries_mem = seed
            return seed
        tree = payload.get("tree", []) if isinstance(payload, dict) else []
        entries: list[dict[str, Any]] = []
        for node in tree:
            if not isinstance(node, dict) or node.get("type") != "blob":
                continue
            rel_path = str(node.get("path") or "")
            low_path = rel_path.lower()
            if not low_path.endswith(self._AUDIO_EXTS):
                continue
            p = Path(rel_path)
            pack = p.parts[0] if len(p.parts) >= 2 else "cc0_sfx"
            stem = p.stem
            aid = sanitize_filename(f"{pack}__{stem}".replace(" ", "_"), fallback=stem)
            is_non_sfx_pack = any(skip in low_path for skip in self._SKIP_PACK_HINTS)
            tags = [
                tok
                for tok in re.split(r"[^a-zA-Z0-9]+", f"{pack} {p.parent.name} {stem}".lower())
                if len(tok) >= 2
            ]
            entries.append(
                {
                    "id": aid,
                    "name": stem,
                    "pack": pack,
                    "rel_path": rel_path,
                    "ext": p.suffix.lower(),
                    "size_bytes": int(node.get("size") or 0),
                    "tags": sorted(set(tags)),
                    "non_sfx_pack": is_non_sfx_pack,
                }
            )
        if entries:
            self.cache.save_index("cc0_sfx_tree_v1", entries)
            return entries
        return self._seed_entries()

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        norm_q = normalize_sfx_query(query)
        tokens = [t.lower() for t in norm_q.split() if t]
        allow_music_voice = any(t in {"music", "jingle", "voice", "vocal", "announcer"} for t in tokens)
        scored: list[tuple[float, dict[str, Any]]] = []
        for item in self._load_entries():
            if item.get("non_sfx_pack") and not allow_music_voice:
                continue
            hay_name = item["name"].lower()
            hay_pack = item["pack"].lower()
            hay_tags = " ".join(item.get("tags") or [])
            hay_all = f"{hay_name} {hay_pack} {hay_tags}"
            if tokens:
                matched = sum(1 for tok in tokens if tok in hay_all)
                if matched == 0:
                    continue
                score = matched * 10.0
                if all(tok in hay_all for tok in tokens):
                    score += 15.0
                if any(tok in hay_name for tok in tokens):
                    score += 8.0
                if item.get("ext") == ".wav":
                    score += 2.0
            else:
                score = 1.0
            scored.append((score, item))

        scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
        hits: list[AssetRecord] = []
        for _, item in scored[: max(0, int(limit))]:
            raw_url = f"{self._RAW_BASE}{quote(item['rel_path'], safe='/')}"
            hits.append(
                AssetRecord(
                    id=item["id"],
                    name=item["name"],
                    domain="audio",
                    provider=self.name,
                    source=f"CC0 SFX ({item['pack']})",
                    author="CC0 Public Domain Contributors",
                    license="CC0",
                    url=raw_url,
                    size_bytes=int(item.get("size_bytes") or 0),
                    tags=list(item.get("tags") or []),
                    extra={"pack": item["pack"], "role": _infer_audio_role(None, item["name"]), "filetype": item.get("ext", ".ogg").lstrip(".")},
                )
            )
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        raw_id = asset_id.strip()
        if raw_id.lower().startswith("cc0_sfx:"):
            raw_id = raw_id.split(":", 1)[1].strip()
        aid = sanitize_filename(raw_id, fallback="cc0_sfx_clip")
        cached = self._from_cache(aid, domain="audio", res="audio", out_dir=out_dir)
        if cached is not None:
            return cached

        entries = self._load_entries()
        low_target = raw_id.lower()
        match = next(
            (e for e in entries if e["id"].lower() == low_target or e["name"].lower() == low_target),
            None,
        )
        if match is None:
            hits = self.search(raw_id, domain="audio", limit=1)
            if hits:
                top_id = hits[0].id.lower()
                match = next((e for e in entries if e["id"].lower() == top_id), None)
        if match is None:
            raise HubNotFoundError(
                f"CC0 SFX clip {raw_id!r} not found.",
                hint="Run `o3d hub search audio <query> --provider cc0_sfx` to find curated CC0 Foley clips.",
            )
        raw_url = f"{self._RAW_BASE}{quote(match['rel_path'], safe='/')}"
        fname = sanitize_filename(Path(match["rel_path"]).name, fallback=f"{match['id']}{match.get('ext', '.ogg')}")
        return self._finish_download(
            url=raw_url,
            asset_id=match["id"],
            filename=fname,
            domain="audio",
            res="audio",
            out_dir=out_dir,
            author="CC0 Public Domain Contributors",
            license_name="CC0",
        )


class AudioProvider(_CachingProvider):
    """Federated CC0/open-license Foley & ambience provider.

    Priority chain:
      1. Freesound API v2 (when `FREESOUND_API_KEY` is set; CC0 filtered by default)
      2. Openverse Audio API (keyless Freesound CC0 & Public Domain field recordings)
      3. CC0 SFX Pack (`cc0_sfx`: 4,000+ Kenney/Foley/Impact/Mechanical CC0 clips)
      4. Wikimedia Commons Audio (last-resort fallback, excluding pronunciation/speech clips)
    """

    name = "audio"
    display_name = "Federated Free CC0 Audio (Openverse / CC0-SFX / Freesound)"
    domains = ("audio",)

    _WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
    _FREESOUND_API = "https://freesound.org/apiv2"

    def __init__(self, cache: HubCache, credits: CreditLedger) -> None:
        super().__init__(cache, credits)
        self._openverse = OpenverseAudioProvider(cache, credits)
        self._cc0_pack = CC0SFXPackProvider(cache, credits)

    def _search_freesound(self, query: str, limit: int, token: str) -> list[AssetRecord]:
        data = http_get_json(
            f"{self._FREESOUND_API}/search/text/",
            params={
                "query": query,
                "filter": 'license:"Creative Commons 0"',
                "page_size": max(1, min(int(limit), 30)),
                "fields": "id,name,username,license,previews,tags,duration",
            },
            headers={"Authorization": f"Token {token}"},
        )
        hits: list[AssetRecord] = []
        for item in data.get("results", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            previews = item.get("previews") if isinstance(item.get("previews"), dict) else {}
            url = str(previews.get("preview-hq-mp3") or previews.get("preview-hq-ogg") or "")
            if not url:
                continue
            dur_s = round(float(item["duration"]), 2) if isinstance(item.get("duration"), (int, float)) else None
            title = str(item.get("name") or item.get("id"))
            hits.append(
                AssetRecord(
                    id=f"freesound:{item.get('id')}",
                    name=title,
                    domain="audio",
                    provider=self.name,
                    source="Freesound",
                    author=str(item.get("username") or "Freesound"),
                    license=str(item.get("license") or "CC0"),
                    url=url,
                    tags=[str(t) for t in item.get("tags", []) if isinstance(t, str)],
                    extra={"duration_s": dur_s, "role": _infer_audio_role(dur_s, title)},
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def _search_wikimedia(self, query: str, limit: int) -> list[AssetRecord]:
        q_low = query.lower()
        data = http_get_json(
            self._WIKIMEDIA_API,
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": f"{query} filetype:audio",
                "gsrlimit": max(1, min(int(limit) * 3, 25)),
                "prop": "imageinfo",
                "iiprop": "url|user|extmetadata",
            },
        )
        pages = data.get("query", {}).get("pages", {}) if isinstance(data, dict) else {}
        hits: list[AssetRecord] = []
        for page in pages.values() if isinstance(pages, dict) else []:
            if not isinstance(page, dict):
                continue
            ii_list = page.get("imageinfo", [])
            ii = ii_list[0] if isinstance(ii_list, list) and ii_list else {}
            url = str(ii.get("url") or "")
            if not url:
                continue
            title = str(page.get("title") or "").removeprefix("File:")
            if _WIKIMEDIA_SPEECH_RE.match(title) or _is_non_sfx_title(title, q_low):
                continue
            extmeta = ii.get("extmetadata") if isinstance(ii.get("extmetadata"), dict) else {}
            lic = str(extmeta.get("LicenseShortName", {}).get("value") or "CC-BY-SA")
            hits.append(
                AssetRecord(
                    id=title,
                    name=title,
                    domain="audio",
                    provider=self.name,
                    source="Wikimedia Commons Audio",
                    author=str(ii.get("user") or "Wikimedia Contributor"),
                    license=lic,
                    url=url,
                    extra={"role": _infer_audio_role(None, title)},
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        safe_q = normalize_sfx_query(query)
        eff_limit = max(1, int(limit))
        results: list[AssetRecord] = []
        seen_urls: set[str] = set()
        last_err: HubNetworkError | None = None

        def _extend_unique(items: list[AssetRecord]) -> None:
            for rec in items:
                key = (rec.url or rec.id).lower()
                if key in seen_urls:
                    continue
                seen_urls.add(key)
                results.append(rec)
                if len(results) >= eff_limit:
                    break

        fs_token = os.environ.get("FREESOUND_API_KEY", "").strip()
        if fs_token:
            try:
                _extend_unique(self._search_freesound(safe_q, eff_limit, fs_token))
            except HubNetworkError as exc:
                last_err = exc

        if len(results) < eff_limit:
            half = max(1, min(eff_limit - len(results), max(3, eff_limit // 2)))
            try:
                ov_hits = self._openverse.search(safe_q, domain="audio", limit=half)
                for h in ov_hits:
                    h.id = f"openverse:{h.id}"
                _extend_unique(ov_hits)
            except HubNetworkError as exc:
                last_err = exc

        if len(results) < eff_limit:
            rem = eff_limit - len(results)
            try:
                pack_hits = self._cc0_pack.search(safe_q, domain="audio", limit=rem)
                for h in pack_hits:
                    h.id = f"cc0_sfx:{h.id}"
                _extend_unique(pack_hits)
            except HubNetworkError as exc:
                last_err = exc

        if not results:
            try:
                _extend_unique(self._search_wikimedia(safe_q, eff_limit))
            except HubNetworkError as exc:
                if last_err is None:
                    last_err = exc

        if not results and last_err is not None:
            raise last_err
        return results[:eff_limit]

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        raw_id = asset_id.strip()
        low = raw_id.lower()
        if low.startswith("openverse:") or _UUID_RE.match(raw_id):
            return self._openverse.get(raw_id, domain="audio", res="audio", out_dir=out_dir)
        if low.startswith("cc0_sfx:"):
            return self._cc0_pack.get(raw_id, domain="audio", res="audio", out_dir=out_dir)

        aid = sanitize_filename(raw_id, fallback="audio_clip")
        cached = self._from_cache(aid, domain="audio", res="audio", out_dir=out_dir)
        if cached is not None:
            return cached

        hits = self.search(raw_id, domain="audio", limit=5)
        match = next((h for h in hits if h.id.lower() == low or h.url), None)
        if match is None or not match.url:
            raise HubNotFoundError(
                f"Audio asset {raw_id!r} not found.",
                hint="Try `o3d hub search audio <query>` (uses keyless Openverse Freesound CC0 + CC0 SFX Pack) or set FREESOUND_API_KEY.",
            )
        if match.id.lower().startswith("openverse:"):
            return self._openverse.get(match.id, domain="audio", res="audio", out_dir=out_dir)
        if match.id.lower().startswith("cc0_sfx:"):
            return self._cc0_pack.get(match.id, domain="audio", res="audio", out_dir=out_dir)

        fname = sanitize_filename(Path(urlparse(match.url).path).name or f"{aid}.mp3")
        return self._finish_download(
            url=match.url,
            asset_id=aid,
            filename=fname,
            domain="audio",
            res="audio",
            out_dir=out_dir,
            author=match.author,
            license_name=match.license,
        )


class BlenderKitProvider(_CachingProvider):
    """BlenderKit online asset library (`www.blenderkit.com/api/v1`)."""

    name = "blenderkit"
    display_name = "BlenderKit"
    domains = ("models", "materials", "hdri", "textures")

    _API_BASE = "https://www.blenderkit.com/api/v1"

    @staticmethod
    def _token() -> str:
        return os.environ.get("BLENDERKIT_API_KEY", "").strip()

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        norm_domain = normalize_domain(domain)
        type_map = {"models": "model", "materials": "material", "textures": "material", "hdri": "hdr"}
        q_parts = [sanitize_query(query)] if sanitize_query(query) else []
        if norm_domain in type_map:
            q_parts.append(f"asset_type:{type_map[norm_domain]}")
        q_parts.append("is_free:true")

        headers: dict[str, str] = {}
        tok = self._token()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

        data = http_get_json(
            f"{self._API_BASE}/search/",
            params={"query": "+".join(q_parts), "page_size": max(1, min(int(limit), 30))},
            headers=headers,
        )
        hits: list[AssetRecord] = []
        for item in data.get("results", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            aid = str(item.get("assetBaseId") or item.get("id") or "").strip()
            if not aid:
                continue
            atype = str(item.get("assetType") or "model").lower()
            dom = "hdri" if atype == "hdr" else ("materials" if atype == "material" else "models")
            author_obj = item.get("author") if isinstance(item.get("author"), dict) else {}
            hits.append(
                AssetRecord(
                    id=aid,
                    name=str(item.get("name") or aid),
                    domain=dom,
                    provider=self.name,
                    source=self.display_name,
                    author=str(author_obj.get("fullName") or author_obj.get("firstName") or "BlenderKit Author"),
                    license=str(item.get("license") or "RF/CC0"),
                    url=f"https://www.blenderkit.com/asset-gallery-detail/{aid}/",
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        tok = self._token()
        if not tok:
            raise HubAuthError(
                "BlenderKit downloads require authentication. Set the BLENDERKIT_API_KEY environment variable.",
                hint="Obtain a free BlenderKit API key from your BlenderKit profile and export BLENDERKIT_API_KEY.",
            )
        aid = sanitize_filename(asset_id, fallback="blenderkit_asset")
        norm_domain = normalize_domain(domain)
        cached = self._from_cache(aid, domain=norm_domain, res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        headers = {"Authorization": f"Bearer {tok}"}
        meta = http_get_json(f"{self._API_BASE}/assets/{quote(aid, safe='')}/", headers=headers)
        files = meta.get("files", []) if isinstance(meta, dict) else []
        dl_url = ""
        for fobj in files:
            if isinstance(fobj, dict) and fobj.get("downloadUrl"):
                dl_url = str(fobj["downloadUrl"])
                break
        if not dl_url:
            raise HubNotFoundError(f"BlenderKit asset {aid!r} has no accessible download URL.")

        dl_info = http_get_json(dl_url, headers=headers)
        file_url = str(dl_info.get("filePath") or dl_info.get("url") or "") if isinstance(dl_info, dict) else ""
        if not file_url:
            raise HubNetworkError(f"BlenderKit download link resolution failed for {aid!r}.")

        fname = sanitize_filename(Path(urlparse(file_url).path).name or f"{aid}.blend")
        return self._finish_download(
            url=file_url,
            asset_id=aid,
            filename=fname,
            domain=norm_domain if norm_domain != "all" else "models",
            res=res,
            out_dir=out_dir,
            author="BlenderKit",
            license_name=str(meta.get("license") or "CC0") if isinstance(meta, dict) else "CC0",
        )


class SketchfabProvider(_CachingProvider):
    """Sketchfab 3D model provider requiring `SKETCHFAB_API_TOKEN` / `SKETCHFAB_TOKEN`."""

    name = "sketchfab"
    display_name = "Sketchfab"
    domains = ("models",)
    requires_auth = True

    _API_BASE = "https://api.sketchfab.com/v3"

    @staticmethod
    def _require_token() -> str:
        tok = (
            os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
            or os.environ.get("SKETCHFAB_TOKEN", "").strip()
        )
        if not tok:
            raise HubAuthError(
                "Sketchfab API token is missing. Set SKETCHFAB_API_TOKEN (or SKETCHFAB_TOKEN) before fetching Sketchfab assets.",
                hint="Create a personal API token in Sketchfab account settings and export SKETCHFAB_API_TOKEN.",
            )
        return tok

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tok = self._require_token()
        data = http_get_json(
            f"{self._API_BASE}/search",
            params={
                "type": "models",
                "downloadable": "true",
                "q": sanitize_query(query),
                "count": max(1, min(int(limit), 24)),
            },
            headers={"Authorization": f"Token {tok}"},
        )
        hits: list[AssetRecord] = []
        for item in data.get("results", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            uid = str(item.get("uid") or "").strip()
            if not uid:
                continue
            user = item.get("user") if isinstance(item.get("user"), dict) else {}
            lic = item.get("license") if isinstance(item.get("license"), dict) else {}
            hits.append(
                AssetRecord(
                    id=uid,
                    name=str(item.get("name") or uid),
                    domain="models",
                    provider=self.name,
                    source=self.display_name,
                    author=str(user.get("displayName") or user.get("username") or "Sketchfab Author"),
                    license=str(lic.get("slug") or "CC-BY-4.0"),
                    url=str(item.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        # Validate token FIRST so missing token NEVER creates cache dirs or .part files
        tok = self._require_token()
        uid = sanitize_filename(asset_id, fallback="sketchfab_model")
        cached = self._from_cache(uid, domain="models", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        headers = {"Authorization": f"Token {tok}"}
        dl_meta = http_get_json(f"{self._API_BASE}/models/{quote(uid, safe='')}/download", headers=headers)
        if not isinstance(dl_meta, dict):
            raise HubNotFoundError(f"Sketchfab download metadata unavailable for {uid!r}.")

        url = ""
        ext = "zip"
        for fmt_key in ("glb", "gltf", "source", "usdz"):
            obj = dl_meta.get(fmt_key)
            if isinstance(obj, dict) and isinstance(obj.get("url"), str):
                url = obj["url"]
                ext = "glb" if fmt_key == "glb" else "zip"
                break
        if not url:
            raise HubNotFoundError(f"No downloadable archive available for Sketchfab model {uid!r}.")

        return self._finish_download(
            url=url,
            asset_id=uid,
            filename=f"{uid}.{ext}",
            domain="models",
            res=res,
            out_dir=out_dir,
            author="Sketchfab Contributor",
            license_name="CC-BY-4.0",
        )


class QuaterniusProvider(_CachingProvider):
    """Quaternius CC0 stylized/modular GLB model library via cached GitHub index (lazy single-file download)."""

    name = "quaternius"
    display_name = "Quaternius CC0"
    domains = ("models",)

    _TREE_URL = "https://api.github.com/repos/trebeljahr/quaternius-showcase/git/trees/main?recursive=1"
    _RAW_BASE = "https://raw.githubusercontent.com/trebeljahr/quaternius-showcase/main/"

    def _load_entries(self) -> list[dict[str, Any]]:
        cached_idx, _, is_fresh = self.cache.load_index("quaternius_tree", ttl_seconds=86400)
        if isinstance(cached_idx, list) and is_fresh:
            return cached_idx
        try:
            payload = http_get_json(self._TREE_URL)
        except HubNetworkError:
            if isinstance(cached_idx, list):
                return cached_idx
            raise
        tree = payload.get("tree", []) if isinstance(payload, dict) else []
        entries: list[dict[str, Any]] = []
        for node in tree:
            if not isinstance(node, dict) or node.get("type") != "blob":
                continue
            rel_path = str(node.get("path") or "")
            if not rel_path.lower().endswith(".glb"):
                continue
            p = Path(rel_path)
            pack = p.parent.name if p.parent.name else "quaternius"
            stem = p.stem
            aid = f"{pack}__{stem}"
            entries.append(
                {
                    "id": aid,
                    "name": stem,
                    "pack": pack,
                    "rel_path": rel_path,
                    "size_bytes": int(node.get("size") or 0),
                    "tags": [pack.replace("_", " "), stem.replace("_", " "), "cc0", "glb"],
                }
            )
        if entries:
            self.cache.save_index("quaternius_tree", entries)
        return entries

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        for item in self._load_entries():
            if not _matches_tokens(tokens, item["id"], item["name"], item["pack"], " ".join(item["tags"])):
                continue
            raw_url = f"{self._RAW_BASE}{quote(item['rel_path'], safe='/')}"
            hits.append(
                AssetRecord(
                    id=item["id"],
                    name=item["name"],
                    domain="models",
                    provider=self.name,
                    source=self.display_name,
                    author="Quaternius",
                    license="CC0",
                    url=raw_url,
                    size_bytes=int(item.get("size_bytes") or 0),
                    tags=list(item.get("tags") or []),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="quaternius_model")
        cached = self._from_cache(aid, domain="models", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        low = asset_id.strip().lower()
        entries = self._load_entries()
        match = next(
            (
                e
                for e in entries
                if e["id"].lower() == low
                or e["name"].lower() == low
                or e["rel_path"].lower() == low
            ),
            None,
        )
        if match is None:
            tokens = [t for t in sanitize_query(asset_id).lower().split() if t]
            match = next((e for e in entries if _matches_tokens(tokens, e["id"], e["name"], e["pack"])), None)
        if match is None:
            raise HubNotFoundError(
                f"Quaternius model {asset_id!r} not found.",
                hint="Try `o3d hub search models <query> --provider quaternius` first.",
            )
        raw_url = f"{self._RAW_BASE}{quote(match['rel_path'], safe='/')}"
        fname = sanitize_filename(Path(match["rel_path"]).name or f"{aid}.glb")
        return self._finish_download(
            url=raw_url,
            asset_id=match["id"],
            filename=fname,
            domain="models",
            res=res,
            out_dir=out_dir,
            author="Quaternius",
            license_name="CC0",
        )


class MaterialMakerProvider(_CachingProvider):
    """Material Maker online community procedural `.ptex` library (`www.materialmaker.org`)."""

    name = "materialmaker"
    display_name = "Material Maker Library"
    domains = ("materials", "textures")

    _LIST_URL = "https://www.materialmaker.org/api/getMaterials"
    _ITEM_URL = "https://www.materialmaker.org/api/getMaterial"

    def _load_catalog(self) -> list[dict[str, Any]]:
        cached_idx, _, is_fresh = self.cache.load_index("materialmaker_catalog", ttl_seconds=86400)
        if isinstance(cached_idx, list) and is_fresh:
            return cached_idx
        try:
            data = http_get_json(self._LIST_URL)
        except HubNetworkError:
            if isinstance(cached_idx, list):
                return cached_idx
            raise
        if isinstance(data, list):
            self.cache.save_index("materialmaker_catalog", data)
            return data
        return []

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        for item in self._load_catalog():
            if not isinstance(item, dict) or int(item.get("type", 0) or 0) != 0:
                continue
            mid = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip() or f"material_{mid}"
            tags_raw = str(item.get("tags") or "")
            desc = str(item.get("description") or "")
            if not _matches_tokens(tokens, mid, name, tags_raw, desc):
                continue
            hits.append(
                AssetRecord(
                    id=mid,
                    name=name,
                    domain="materials",
                    provider=self.name,
                    source=self.display_name,
                    author=str(item.get("author") or "Material Maker Community"),
                    license=str(item.get("license") or "CC0"),
                    url=f"https://www.materialmaker.org/material?id={mid}",
                    tags=[t.strip() for t in tags_raw.split(",") if t.strip()],
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        raw_id = asset_id.strip()
        aid = sanitize_filename(raw_id, fallback="material")
        cached = self._from_cache(aid, domain="materials", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        catalog = self._load_catalog()
        meta = next((m for m in catalog if isinstance(m, dict) and str(m.get("id")) == raw_id), None)
        if meta is None:
            low = raw_id.lower()
            meta = next(
                (m for m in catalog if isinstance(m, dict) and low in str(m.get("name") or "").lower()),
                None,
            )
        if meta is None:
            raise HubNotFoundError(
                f"Material Maker asset {asset_id!r} not found.",
                hint="Try `o3d hub search materials <query> --provider materialmaker` first.",
            )

        num_id = str(meta["id"])
        item_payload = http_get_json(self._ITEM_URL, params={"id": num_id})
        graph_json = item_payload.get("json") if isinstance(item_payload, dict) else None
        if not isinstance(graph_json, str) or not graph_json.strip():
            raise HubNotFoundError(f"Material Maker asset {num_id!r} returned empty .ptex graph.")

        slug = sanitize_filename(str(meta.get("name") or f"material_{num_id}").replace(" ", "_"))
        dest = self.cache.asset_dest_path(self.name, aid, f"{slug}.ptex", res=res)
        atomic_write_text(dest, graph_json)
        digest = sha256_file(dest)
        return self._record_bundle(
            saved_path=dest,
            digest=digest,
            size_bytes=dest.stat().st_size,
            url=f"https://www.materialmaker.org/material?id={num_id}",
            asset_id=aid,
            domain="materials",
            res=res,
            out_dir=out_dir,
            author=str(meta.get("author") or "Material Maker Community"),
            license_name=str(meta.get("license") or "CC0"),
        )


class KhronosAssetsProvider(_CachingProvider):
    """Khronos Group glTF-Sample-Assets PBR showcase models (on-demand .glb download)."""

    name = "khronos"
    display_name = "Khronos glTF-Sample-Assets"
    domains = ("models",)

    _INDEX_URL = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/model-index.json"
    _RAW_BASE = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/"

    def _load_index(self) -> list[dict[str, Any]]:
        cached_idx, _, is_fresh = self.cache.load_index("khronos_models", ttl_seconds=86400)
        if isinstance(cached_idx, list) and is_fresh:
            return cached_idx
        try:
            data = http_get_json(self._INDEX_URL)
        except HubNetworkError:
            if isinstance(cached_idx, list):
                return cached_idx
            raise
        if isinstance(data, list):
            self.cache.save_index("khronos_models", data)
            return data
        return []

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        tokens = [t.lower() for t in sanitize_query(query).split() if t]
        hits: list[AssetRecord] = []
        for item in self._load_index():
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            label = str(item.get("label") or name)
            variants = item.get("variants") if isinstance(item.get("variants"), dict) else {}
            if "glTF-Binary" not in variants:
                continue
            tags = [str(t) for t in item.get("tags", []) if isinstance(t, str)]
            if not _matches_tokens(tokens, name, label, " ".join(tags)):
                continue
            glb_file = str(variants["glTF-Binary"])
            hits.append(
                AssetRecord(
                    id=name,
                    name=label,
                    domain="models",
                    provider=self.name,
                    source=self.display_name,
                    author="Khronos Contributors",
                    license="CC0 / CC-BY-4.0",
                    url=f"{self._RAW_BASE}{quote(name)}/glTF-Binary/{quote(glb_file)}",
                    tags=tags,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        aid = sanitize_filename(asset_id, fallback="khronos_model")
        cached = self._from_cache(aid, domain="models", res=res, out_dir=out_dir)
        if cached is not None:
            return cached

        low = asset_id.strip().lower()
        entries = self._load_index()
        match = next(
            (
                e
                for e in entries
                if isinstance(e, dict)
                and "glTF-Binary" in (e.get("variants") or {})
                and (str(e.get("name") or "").lower() == low or str(e.get("label") or "").lower() == low)
            ),
            None,
        )
        if match is None:
            raise HubNotFoundError(
                f"Khronos glTF model {asset_id!r} not found.",
                hint="Try `o3d hub search models <query> --provider khronos` first.",
            )
        mname = str(match["name"])
        glb_file = str(match["variants"]["glTF-Binary"])
        raw_url = f"{self._RAW_BASE}{quote(mname)}/glTF-Binary/{quote(glb_file)}"
        return self._finish_download(
            url=raw_url,
            asset_id=mname,
            filename=sanitize_filename(glb_file, fallback=f"{mname}.glb"),
            domain="models",
            res=res,
            out_dir=out_dir,
            author="Khronos Contributors",
            license_name="CC0 / CC-BY-4.0",
        )


class LocalMountProvider(BaseProvider):
    """Searches and resolves assets from locally mounted directories."""

    name = "local"
    display_name = "Local Mounts"
    domains = ("local", "hdri", "textures", "materials", "models", "vdb", "bvh", "ies", "audio")

    def __init__(self, mounts: LocalMountManager, credits: CreditLedger) -> None:
        self.mounts = mounts
        self.credits = credits

    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        return self.mounts.search(query, domain=domain, limit=limit)

    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        raw_id = asset_id.strip()
        if not raw_id:
            raise HubValidationError("Asset ID or query is required for `o3d hub get local <id>`.")

        candidates = self.mounts.list_assets(domain=domain)
        low = raw_id.lower()
        match = next(
            (
                a
                for a in candidates
                if str(a.get("id", "")).lower() == low
                or str(a.get("rel_path", "")).lower() == low
                or str(a.get("name", "")).lower() == low
                or str(a.get("stem", "")).lower() == low
            ),
            None,
        )
        if match is None:
            hits = self.mounts.search(raw_id, domain=domain, limit=1)
            if hits:
                match = hits[0].to_dict()
        if match is None:
            raise HubNotFoundError(
                f"Local mounted asset not found: {raw_id!r}",
                hint="Run `o3d hub search --source local <query>` or `o3d hub mount <dir>`.",
            )

        src_path = Path(str(match["path"]))
        if not src_path.is_file():
            raise HubNotFoundError(
                f"Mounted asset file no longer exists on disk: {src_path}",
                hint="Re-run `o3d hub mount <dir>` to refresh the mount index.",
            )

        digest = sha256_file(src_path)
        size_bytes = src_path.stat().st_size
        paired = list(match.get("paired_textures", []))

        output_path = ""
        if out_dir is not None:
            dest_root = Path(out_dir).expanduser().resolve()
            copied = copy_file_atomic(src_path, dest_root / src_path.name)
            output_path = str(copied)
            if paired:
                tex_dest = dest_root / "Textures"
                for tp in paired:
                    tp_path = Path(tp)
                    if tp_path.is_file():
                        copy_file_atomic(tp_path, tex_dest / tp_path.name)

        self.credits.record(
            name=str(match.get("name", src_path.name)),
            source=str(match.get("source", "local")),
            author=str(match.get("author", "Local")),
            license_name=str(match.get("license", "Local")),
            sha256=digest,
            url=str(src_path),
            asset_id=str(match.get("id", src_path.name)),
        )

        return DownloadResult(
            ok=True,
            provider="local",
            domain=str(match.get("domain", "models")),
            asset_id=str(match.get("id", src_path.name)),
            name=str(match.get("name", src_path.name)),
            path=output_path or str(src_path),
            cache_path=str(src_path),
            sha256=digest,
            size_bytes=size_bytes,
            cache_hit=True,
            resolution=res,
            source=str(match.get("source", "local")),
            author=str(match.get("author", "Local")),
            license=str(match.get("license", "Local")),
            output_path=output_path,
            paired_textures=paired,
        )


class HubRuntime:
    """Wired runtime bundling config, cache, credits, local mounts, and provider registry."""

    def __init__(self, cfg: O3DConfig | None = None) -> None:
        self.cfg = cfg if cfg is not None else get_config(force_reload=True, probe_blender=False)
        self.cache = HubCache(self.cfg.hub_dir)
        self.credits = CreditLedger(self.cfg.hub_dir / "credits.json")
        self.mounts = LocalMountManager(
            self.cfg.home / "hub_mounts.json",
            extra_asset_dirs=self.cfg.asset_dirs,
        )
        self.registry = build_default_registry(self.cfg, self.cache, self.credits, self.mounts)

    def default_provider_for_domain(self, domain: str) -> str:
        norm = normalize_domain(domain)
        return {
            "hdri": "polyhaven",
            "textures": "ambientcg",
            "materials": "ambientcg",
            "models": "polyhaven",
            "vdb": "openvdb",
            "bvh": "cmu_bvh",
            "ies": "ies",
            "audio": "audio",
            "local": "local",
            "all": "polyhaven",
        }.get(norm, "polyhaven")

    def list_all_assets(self, *, domain: str = "all", provider: str | None = None) -> dict[str, Any]:
        norm_domain = normalize_domain(domain)
        items: list[dict[str, Any]] = []
        seen: set[str] = set()

        def _add(entry: dict[str, Any]) -> None:
            p = str(entry.get("path", ""))
            key = os.path.normcase(p) if p else f"{entry.get('provider')}:{entry.get('id')}"
            if key in seen:
                return
            seen.add(key)
            items.append(entry)

        if not provider or provider.lower() != "local":
            for cached in self.cache.list_cached(domain=norm_domain, provider=provider):
                _add(cached)

        if not provider or provider.lower() in {"local", "all"}:
            for mounted in self.mounts.list_assets(domain=norm_domain):
                _add(mounted)

        return {
            "ok": True,
            "domain": norm_domain,
            "provider": provider or "all",
            "count": len(items),
            "items": items,
            "mounts": self.mounts.list_mounts(),
        }

    def fetch_asset(
        self,
        *,
        asset_id: str,
        domain: str = "all",
        provider: str | None = None,
        res: str = "2k",
        out_dir: str | Path | None = None,
    ) -> DownloadResult:
        norm_domain = normalize_domain(domain)
        prov_name = provider.strip().lower() if provider else self.default_provider_for_domain(norm_domain)
        prov = self.registry.get_provider(prov_name)
        out_path = Path(out_dir).expanduser() if out_dir else None
        return prov.get(asset_id, domain=norm_domain, res=res, out_dir=out_path)


def build_default_registry(
    cfg: O3DConfig,
    cache: HubCache,
    credits: CreditLedger,
    mounts: LocalMountManager,
) -> ProviderRegistry:
    """Register all 16 standard Omni3D federated hub providers (zero-auth CC0 sources first)."""
    reg = ProviderRegistry()
    reg.register(LocalMountProvider(mounts, credits))
    reg.register(PolyHavenProvider(cache, credits))
    reg.register(AmbientCGProvider(cache, credits))
    reg.register(QuaterniusProvider(cache, credits))
    reg.register(MaterialMakerProvider(cache, credits))
    reg.register(KhronosAssetsProvider(cache, credits))
    reg.register(MatSynthProvider(cache, credits))
    reg.register(ObjaverseProvider(cache, credits))
    reg.register(OpenVDBProvider(cache, credits))
    reg.register(CMUBVHProvider(cache, credits))
    reg.register(IESProvider(cache, credits, cfg.repo_root))
    reg.register(OpenverseAudioProvider(cache, credits))
    reg.register(CC0SFXPackProvider(cache, credits))
    reg.register(AudioProvider(cache, credits))
    reg.register(BlenderKitProvider(cache, credits))
    reg.register(SketchfabProvider(cache, credits))
    return reg
