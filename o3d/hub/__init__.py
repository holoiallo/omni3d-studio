"""Omni3D Studio Federated Asset Hub (`o3d.hub`)."""

from __future__ import annotations

from o3d.hub.cache import HubCache, download_file_atomic, sha256_file
from o3d.hub.credits import CreditLedger, generate_credits, render_credits_markdown
from o3d.hub.local_mount import LocalMountManager, scan_local_directory
from o3d.hub.providers import HubRuntime, build_default_registry
from o3d.hub.registry import (
    AssetRecord,
    BaseProvider,
    CANONICAL_DOMAINS,
    DownloadResult,
    HubAuthError,
    HubError,
    HubNetworkError,
    HubNotFoundError,
    HubValidationError,
    KNOWN_PROVIDER_NAMES,
    ProviderRegistry,
    normalize_domain,
    sanitize_query,
)

__all__ = [
    "AssetRecord",
    "BaseProvider",
    "CANONICAL_DOMAINS",
    "CreditLedger",
    "DownloadResult",
    "HubAuthError",
    "HubCache",
    "HubError",
    "HubNetworkError",
    "HubNotFoundError",
    "HubRuntime",
    "HubValidationError",
    "KNOWN_PROVIDER_NAMES",
    "LocalMountManager",
    "ProviderRegistry",
    "build_default_registry",
    "download_file_atomic",
    "generate_credits",
    "normalize_domain",
    "render_credits_markdown",
    "sanitize_query",
    "scan_local_directory",
    "sha256_file",
]
