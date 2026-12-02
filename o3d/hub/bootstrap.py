"""On-demand CC0 starter asset pack bootstrapper (`o3d hub bootstrap`)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from o3d.config import get_config


@dataclass(frozen=True, slots=True)
class StarterAssetQuery:
    label: str
    domain: str
    query: str
    provider: str | None = None


@dataclass(frozen=True, slots=True)
class AssetPackSpec:
    name: str
    description: str
    license: str
    approx_size_mb: str
    items: tuple[StarterAssetQuery, ...]


ASSET_PACKS: dict[str, AssetPackSpec] = {
    "studio-hdri": AssetPackSpec(
        name="studio-hdri",
        description="3 versatile CC0 HDRI environments (studio softbox, natural overcast sky, night mood) via Poly Haven",
        license="CC0",
        approx_size_mb="15-40 MB (1k) / 40-120 MB (2k)",
        items=(
            StarterAssetQuery(label="Studio Neutral Softbox", domain="hdri", query="studio", provider="polyhaven"),
            StarterAssetQuery(label="Outdoor Overcast Sky", domain="hdri", query="overcast", provider="polyhaven"),
            StarterAssetQuery(label="Night Dramatic Sky", domain="hdri", query="night", provider="polyhaven"),
        ),
    ),
    "pbr-essentials": AssetPackSpec(
        name="pbr-essentials",
        description="4 core CC0 PBR material sets (concrete, brushed metal, natural wood, stone/rock) via ambientCG / Poly Haven",
        license="CC0",
        approx_size_mb="25-60 MB (1k) / 70-180 MB (2k)",
        items=(
            StarterAssetQuery(label="Architectural Concrete", domain="texture", query="concrete", provider="polyhaven"),
            StarterAssetQuery(label="Metal Surface", domain="texture", query="metal", provider="polyhaven"),
            StarterAssetQuery(label="Wood Planks", domain="texture", query="wood", provider="polyhaven"),
            StarterAssetQuery(label="Rough Rock / Stone", domain="texture", query="rock", provider="polyhaven"),
        ),
    ),
    "sfx-starter": AssetPackSpec(
        name="sfx-starter",
        description="4 CC0 Foley & ambience audio clips (impact, whoosh, rain, footsteps) via Kenney CC0 / Openverse",
        license="CC0",
        approx_size_mb="2-15 MB",
        items=(
            StarterAssetQuery(label="Impact Hit", domain="audio", query="impact", provider="cc0_sfx"),
            StarterAssetQuery(label="Air Whoosh", domain="audio", query="whoosh", provider="cc0_sfx"),
            StarterAssetQuery(label="Rain Ambience", domain="audio", query="rain", provider="openverse_audio"),
            StarterAssetQuery(label="Footstep Foley", domain="audio", query="footstep", provider="cc0_sfx"),
        ),
    ),
    "vdb-starter": AssetPackSpec(
        name="vdb-starter",
        description="CC0 OpenVDB volumetric smoke/cloud reference asset for fog & VFX lighting tests",
        license="CC0",
        approx_size_mb="10-35 MB",
        items=(
            StarterAssetQuery(label="Volumetric Cloud / Smoke VDB", domain="vdb", query="cloud", provider="openvdb"),
        ),
    ),
}


def expand_pack_names(packs: str | list[str] | tuple[str, ...]) -> list[str]:
    """Expand comma-separated or list pack tokens (supporting `all`) into ordered unique pack names."""
    if isinstance(packs, str):
        raw = [tok.strip().lower() for tok in packs.split(",") if tok.strip()]
    else:
        raw = []
        for item in packs:
            raw.extend(tok.strip().lower() for tok in str(item).split(",") if tok.strip())

    if not raw or "all" in raw:
        return list(ASSET_PACKS.keys())

    invalid = [p for p in raw if p not in ASSET_PACKS]
    if invalid:
        valid = ", ".join(("all", *ASSET_PACKS.keys()))
        raise ValueError(f"Unknown asset pack(s): {', '.join(invalid)}. Valid packs: {valid}")

    ordered: list[str] = []
    seen: set[str] = set()
    for p in raw:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def list_bootstrap_packs() -> list[dict[str, Any]]:
    """Return structured metadata for all curated CC0 starter asset packs."""
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "license": spec.license,
            "approx_size_mb": spec.approx_size_mb,
            "item_count": len(spec.items),
            "items": [
                {
                    "label": it.label,
                    "domain": it.domain,
                    "query": it.query,
                    "provider": it.provider,
                }
                for it in spec.items
            ],
        }
        for spec in ASSET_PACKS.values()
    ]


def bootstrap_asset_packs(
    packs: str | list[str] | tuple[str, ...],
    *,
    res: str = "1k",
    dry_run: bool = False,
    home_dir: str | Path | None = None,
    runtime: Any | None = None,
) -> dict[str, Any]:
    """Download curated CC0 starter packs into `<O3D_HOME>/hub-cache` via `HubRuntime`."""
    selected = expand_pack_names(packs)
    if home_dir is not None:
        cache_dir = Path(home_dir).expanduser().resolve() / "hub-cache"
    else:
        cfg = get_config(force_reload=False, probe_blender=False)
        cache_dir = Path(cfg.home) / "hub-cache"

    planned: list[dict[str, Any]] = []
    for pack_name in selected:
        spec = ASSET_PACKS[pack_name]
        for item in spec.items:
            planned.append(
                {
                    "pack": pack_name,
                    "label": item.label,
                    "domain": item.domain,
                    "provider": item.provider,
                    "query": item.query,
                    "res": res,
                }
            )

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "packs": selected,
            "res": res,
            "cache_dir": str(cache_dir),
            "planned_items": planned,
            "downloaded": [],
            "failed": [],
        }

    if runtime is None:
        from o3d.hub.providers import HubRuntime

        runtime = HubRuntime()

    downloaded: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for entry in planned:
        try:
            search_res = runtime.registry.search(
                entry["query"],
                domain=entry["domain"],
                provider=entry["provider"],
                limit=5,
            )
            items = search_res.get("items") or []
            if not items and entry["provider"]:
                # Retry across all providers in the same domain if preferred provider returned empty
                search_res = runtime.registry.search(
                    entry["query"],
                    domain=entry["domain"],
                    provider=None,
                    limit=5,
                )
                items = search_res.get("items") or []
            if not items:
                failed.append({**entry, "error": "No matching CC0 assets found"})
                continue

            pick = items[0]
            asset_id = str(pick.get("id") or "")
            picked_provider = str(pick.get("provider") or entry["provider"] or "")
            get_res = runtime.registry.get(
                asset_id,
                domain=entry["domain"],
                provider=picked_provider or None,
                res=res,
            )
            downloaded.append(
                {
                    **entry,
                    "asset_id": asset_id,
                    "provider": picked_provider,
                    "name": pick.get("name", asset_id),
                    "license": pick.get("license", "CC0"),
                    "local_path": get_res.get("local_path") or get_res.get("path"),
                    "cached": bool(get_res.get("cached", False)),
                }
            )
        except Exception as exc:
            failed.append({**entry, "error": str(exc)})

    return {
        "ok": len(failed) == 0,
        "dry_run": False,
        "packs": selected,
        "res": res,
        "cache_dir": str(cache_dir),
        "downloaded": downloaded,
        "failed": failed,
    }
