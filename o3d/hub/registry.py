"""Asset Hub data models, domain normalization, query hygiene, and provider registry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from typing import Any


class HubError(Exception):
    """Base error for Omni3D Asset Hub operations."""

    error_code: str = "HUB_ERROR"

    def __init__(self, message: str, *, hint: str | None = None, error_code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        if error_code:
            self.error_code = error_code

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "error": self.error_code,
            "message": self.message,
        }
        if self.hint:
            payload["hint"] = self.hint
        return payload


class HubAuthError(HubError):
    """Raised when a provider requires missing or invalid API credentials."""

    error_code = "HUB_AUTH_REQUIRED"


class HubNetworkError(HubError):
    """Raised on network, proxy, DNS, TLS, timeout, or upstream HTTP failures."""

    error_code = "HUB_NETWORK_ERROR"


class HubNotFoundError(HubError):
    """Raised when an asset, provider, or local mount path does not exist."""

    error_code = "HUB_NOT_FOUND"


class HubValidationError(HubError):
    """Raised on invalid CLI arguments, domains, or checksum verification failures."""

    error_code = "HUB_VALIDATION_ERROR"


CANONICAL_DOMAINS: tuple[str, ...] = (
    "all",
    "hdri",
    "textures",
    "materials",
    "models",
    "vdb",
    "bvh",
    "ies",
    "audio",
    "local",
)

DOMAIN_ALIASES: dict[str, str] = {
    "all": "all",
    "any": "all",
    "hdri": "hdri",
    "hdris": "hdri",
    "hdr": "hdri",
    "env": "hdri",
    "environment": "hdri",
    "texture": "textures",
    "textures": "textures",
    "tex": "textures",
    "material": "materials",
    "materials": "materials",
    "mat": "materials",
    "pbr": "materials",
    "model": "models",
    "models": "models",
    "mesh": "models",
    "meshes": "models",
    "3d": "models",
    "vdb": "vdb",
    "openvdb": "vdb",
    "volume": "vdb",
    "volumes": "vdb",
    "bvh": "bvh",
    "mocap": "bvh",
    "motion": "bvh",
    "ies": "ies",
    "light": "ies",
    "lights": "ies",
    "audio": "audio",
    "sound": "audio",
    "sfx": "audio",
    "foley": "audio",
    "local": "local",
    "mount": "local",
    "mounts": "local",
}

KNOWN_PROVIDER_NAMES: tuple[str, ...] = (
    "polyhaven",
    "ambientcg",
    "matsynth",
    "quaternius",
    "materialmaker",
    "khronos",
    "objaverse",
    "openvdb",
    "cmu_bvh",
    "ies",
    "openverse_audio",
    "cc0_sfx",
    "audio",
    "blenderkit",
    "sketchfab",
    "local",
)

_BLEND_BACKUP_RE = re.compile(r"\.blend\d+$", re.IGNORECASE)
_IGNORED_FILENAMES = frozenset({"thumbs.db", ".ds_store", "desktop.ini"})
_IGNORED_SUFFIXES = frozenset({".part", ".tmp", ".temp", ".bak", ".swp", ".swo", ".blend@"})
_SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        "node_modules",
        ".venv",
        "venv",
        ".pytest_cache",
    }
)

TEXTURE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".webp", ".bmp", ".dds", ".ktx2"}
)
HDRI_EXTENSIONS: frozenset[str] = frozenset({".exr", ".hdr"})
MODEL_EXTENSIONS: frozenset[str] = frozenset(
    {".blend", ".fbx", ".glb", ".gltf", ".obj", ".usd", ".usda", ".usdc", ".usdz", ".dae", ".stl", ".ply", ".abc"}
)
VDB_EXTENSIONS: frozenset[str] = frozenset({".vdb"})
BVH_EXTENSIONS: frozenset[str] = frozenset({".bvh", ".amc", ".asf"})
IES_EXTENSIONS: frozenset[str] = frozenset({".ies", ".ldt"})
AUDIO_EXTENSIONS: frozenset[str] = frozenset({".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif"})
MATERIAL_EXTENSIONS: frozenset[str] = frozenset({".mtlx", ".sbsar", ".ptex"})

SUPPORTED_ASSET_EXTENSIONS: frozenset[str] = (
    TEXTURE_EXTENSIONS
    | HDRI_EXTENSIONS
    | MODEL_EXTENSIONS
    | VDB_EXTENSIONS
    | BVH_EXTENSIONS
    | IES_EXTENSIONS
    | AUDIO_EXTENSIONS
    | MATERIAL_EXTENSIONS
)


def normalize_domain(domain: str | None) -> str:
    """Normalize a domain token or alias into a canonical hub domain."""
    if not domain:
        return "all"
    key = domain.strip().lower()
    if key in DOMAIN_ALIASES:
        return DOMAIN_ALIASES[key]
    raise HubValidationError(
        f"Unknown hub domain {domain!r}.",
        hint=f"Valid domains: {', '.join(CANONICAL_DOMAINS)}",
    )


def sanitize_query(query: str | None) -> str:
    """Sanitize a search query against path traversal, null bytes, and control chars."""
    if not query:
        return ""
    cleaned = query.replace("\x00", " ").strip()
    # Neutralize path traversal sequences and query-string separators safely.
    cleaned = re.sub(r"\.\.+", " ", cleaned)
    cleaned = re.sub(r"[\\/?#&;:|<>\"'`]+", " ", cleaned)
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:256]


def sanitize_filename(name: str, fallback: str = "asset") -> str:
    """Produce a safe single-segment filename without traversal or reserved chars."""
    base = Path(name).name.replace("\x00", "")
    base = re.sub(r"[<>:\"/\\|?*\x00-\x1f]+", "_", base).strip(" .")
    if not base or base in {".", ".."}:
        return fallback
    return base[:180]


def is_ignored_file(path: Path) -> bool:
    """Return True for Blender backups (.blend1/.blend2...), partial/temp files, and OS junk."""
    name = path.name
    low = name.lower()
    if low in _IGNORED_FILENAMES:
        return True
    if name.startswith("~$") or low.endswith("~"):
        return True
    if _BLEND_BACKUP_RE.search(low):
        return True
    suffix = path.suffix.lower()
    if suffix in _IGNORED_SUFFIXES:
        return True
    # Also guard multi-suffix partial files like foo.glb.part
    if low.endswith(".part") or low.endswith(".tmp"):
        return True
    return False


def is_skipped_dir(dirname: str) -> bool:
    """Return True if a directory should be skipped during local mount scanning."""
    return dirname in _SKIP_DIR_NAMES or dirname.startswith(".")


def classify_extension(path: Path) -> str | None:
    """Classify an asset file extension into a canonical hub domain."""
    if is_ignored_file(path):
        return None
    ext = path.suffix.lower()
    if ext in MODEL_EXTENSIONS:
        return "models"
    if ext in HDRI_EXTENSIONS:
        return "hdri"
    if ext in TEXTURE_EXTENSIONS:
        return "textures"
    if ext in MATERIAL_EXTENSIONS:
        return "materials"
    if ext in VDB_EXTENSIONS:
        return "vdb"
    if ext in BVH_EXTENSIONS:
        return "bvh"
    if ext in IES_EXTENSIONS:
        return "ies"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    return None


@dataclass(slots=True)
class AssetRecord:
    """Unified asset metadata across online providers, local mounts, and cache."""

    id: str
    name: str
    domain: str
    provider: str
    source: str = ""
    author: str = "Unknown"
    license: str = "Unknown"
    url: str = ""
    path: str = ""
    sha256: str = ""
    resolution: str = ""
    size_bytes: int = 0
    tags: list[str] = field(default_factory=list)
    paired_textures: list[str] = field(default_factory=list)
    mount_name: str = ""
    cached: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if not data["source"]:
            data["source"] = data["provider"]
        return data


@dataclass(slots=True)
class DownloadResult:
    """Structured result returned by `o3d hub get`."""

    ok: bool
    provider: str
    domain: str
    asset_id: str
    name: str
    path: str
    cache_path: str
    sha256: str
    size_bytes: int
    cache_hit: bool
    resolution: str = ""
    source: str = ""
    author: str = "Unknown"
    license: str = "Unknown"
    url: str = ""
    output_path: str = ""
    paired_textures: list[str] = field(default_factory=list)
    pbr_maps: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify_pbr_maps(paths: list[str | Path]) -> dict[str, str]:
    """Classify texture file paths into canonical PBR channel roles (`albedo`, `normal`, `roughness`, etc.)."""
    maps: dict[str, str] = {}
    dx_normal: str | None = None
    for raw in paths:
        p = Path(raw)
        ext = p.suffix.lower()
        if ext not in TEXTURE_EXTENSIONS and ext not in HDRI_EXTENSIONS:
            continue
        stem = p.stem.lower()
        resolved = str(p.resolve()) if p.exists() else str(p)
        if any(tok in stem for tok in ("_diff", "diffuse", "_color", "_albedo", "_basecolor", "base_color")):
            maps.setdefault("albedo", resolved)
        elif any(tok in stem for tok in ("_nor_gl", "normalgl", "_normal_gl")):
            maps["normal"] = resolved
        elif any(tok in stem for tok in ("_nor_dx", "normaldx", "_normal_dx")):
            dx_normal = resolved
        elif "_normal" in stem or stem.endswith("_nrm") or stem.endswith("_nor"):
            maps.setdefault("normal", resolved)
        elif any(tok in stem for tok in ("_rough", "roughness")):
            maps.setdefault("roughness", resolved)
        elif any(tok in stem for tok in ("_metal", "metalness", "metallic")):
            maps.setdefault("metallic", resolved)
        elif any(tok in stem for tok in ("_disp", "displacement", "_height")):
            maps.setdefault("displacement", resolved)
        elif "_arm" in stem or "rough_ao" in stem:
            maps.setdefault("arm", resolved)
        elif stem.endswith("_ao") or "ambientocclusion" in stem or "_ao_" in stem:
            maps.setdefault("ao", resolved)
        elif any(tok in stem for tok in ("_opacity", "_alpha")):
            maps.setdefault("opacity", resolved)
        elif any(tok in stem for tok in ("_emiss", "emissive", "emission")):
            maps.setdefault("emission", resolved)
    if "normal" not in maps and dx_normal:
        maps["normal"] = dx_normal
    return maps


class BaseProvider(ABC):
    """Abstract interface for a federated Omni3D asset provider."""

    name: str = ""
    display_name: str = ""
    domains: tuple[str, ...] = ()
    requires_auth: bool = False

    def supports_domain(self, domain: str) -> bool:
        norm = normalize_domain(domain)
        return norm == "all" or norm in self.domains

    @abstractmethod
    def search(self, query: str, *, domain: str = "all", limit: int = 20) -> list[AssetRecord]:
        """Search this provider for assets matching `query`."""

    @abstractmethod
    def get(
        self,
        asset_id: str,
        *,
        domain: str = "all",
        res: str = "2k",
        out_dir: Path | None = None,
    ) -> DownloadResult:
        """Fetch or resolve an asset into the hub cache (and optional `out_dir`)."""


class ProviderRegistry:
    """Federated registry routing search/get requests across providers."""

    def __init__(self) -> None:
        self._providers: dict[str, BaseProvider] = {}

    def register(self, provider: BaseProvider) -> None:
        key = provider.name.strip().lower()
        if not key:
            raise ValueError("Provider must define a non-empty name")
        self._providers[key] = provider

    def names(self) -> list[str]:
        return list(self._providers.keys())

    def get_provider(self, name: str) -> BaseProvider:
        key = name.strip().lower()
        prov = self._providers.get(key)
        if prov is None:
            raise HubNotFoundError(
                f"Unknown hub provider {name!r}.",
                hint=f"Available providers: {', '.join(self.names())}",
            )
        return prov

    def providers_for(self, domain: str = "all", provider: str | None = None) -> list[BaseProvider]:
        if provider and provider.strip().lower() != "all":
            return [self.get_provider(provider)]
        norm = normalize_domain(domain)
        if norm == "local":
            local_prov = self._providers.get("local")
            return [local_prov] if local_prov is not None else []
        return [p for p in self._providers.values() if p.supports_domain(norm)]

    def search(
        self,
        query: str,
        *,
        domain: str = "all",
        provider: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        norm_domain = normalize_domain(domain)
        eff_limit = max(0, min(int(limit), 500))
        safe_query = sanitize_query(query)
        selected = self.providers_for(domain=norm_domain, provider=provider)

        items: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        explicit_provider = bool(provider and provider.strip().lower() != "all")

        if eff_limit == 0:
            return {
                "ok": True,
                "domain": norm_domain,
                "provider": provider or "all",
                "query": safe_query,
                "limit": eff_limit,
                "count": 0,
                "items": [],
                "warnings": [],
            }

        for prov in selected:
            remaining = eff_limit - len(items)
            if remaining <= 0:
                break
            try:
                hits = prov.search(safe_query, domain=norm_domain, limit=remaining)
            except HubAuthError as exc:
                if explicit_provider:
                    raise
                warnings.append({"provider": prov.name, "error": exc.error_code, "message": exc.message})
                continue
            except HubNetworkError as exc:
                if explicit_provider:
                    raise
                warnings.append({"provider": prov.name, "error": exc.error_code, "message": exc.message})
                continue
            for rec in hits:
                items.append(rec.to_dict())
                if len(items) >= eff_limit:
                    break

        return {
            "ok": True,
            "domain": norm_domain,
            "provider": provider or ("local" if norm_domain == "local" else "all"),
            "query": safe_query,
            "limit": eff_limit,
            "count": len(items),
            "items": items[:eff_limit],
            "warnings": warnings,
        }
