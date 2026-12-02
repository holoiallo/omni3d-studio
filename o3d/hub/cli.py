"""CLI subcommands for `o3d hub` (search, get, list, mount, unmount, list-mounts, credits)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from o3d.hub.bootstrap import ASSET_PACKS, bootstrap_asset_packs, list_bootstrap_packs
from o3d.hub.credits import generate_credits
from o3d.hub.providers import HubRuntime
from o3d.hub.registry import (
    CANONICAL_DOMAINS,
    DOMAIN_ALIASES,
    HubError,
    HubValidationError,
    KNOWN_PROVIDER_NAMES,
    normalize_domain,
)


def _safe_print(text: str, *, stream: Any = None) -> None:
    target = stream if stream is not None else sys.stdout
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "utf-8"
        safe = text.encode(enc, errors="replace").decode(enc, errors="replace")
        print(safe, file=target)


def _emit_json(payload: Any) -> None:
    _safe_print(json.dumps(payload, indent=2, ensure_ascii=False))


def _emit_error(exc: HubError, *, as_json: bool) -> int:
    if as_json:
        _emit_json(exc.to_dict())
    else:
        msg = f"Error [{exc.error_code}]: {exc.message}"
        if exc.hint:
            msg = f"{msg}\nHint: {exc.hint}"
        _safe_print(msg, stream=sys.stderr)
    return 1


def _resolve_search_args(
    terms: list[str],
    *,
    domain_flag: str | None,
    provider_flag: str | None,
) -> tuple[str, str | None, str]:
    """Support both `hub search <domain> <query>` and `hub search --source local <query>`."""
    provider = provider_flag.strip().lower() if provider_flag else None
    domain = normalize_domain(domain_flag) if domain_flag else None

    if not terms:
        eff_domain = domain or ("local" if provider == "local" else "all")
        return eff_domain, provider, ""

    if len(terms) == 1:
        tok = terms[0]
        tok_low = tok.strip().lower()
        if domain is not None:
            return domain, provider, tok
        if provider is not None:
            eff_domain = "local" if provider == "local" else "all"
            return eff_domain, provider, tok
        if tok_low in DOMAIN_ALIASES:
            return normalize_domain(tok_low), provider, ""
        return "all", provider, tok

    # Two or more positional tokens: `<domain> <query...>` or `<provider> <query...>`
    first_low = terms[0].strip().lower()
    if domain is None and first_low in DOMAIN_ALIASES:
        eff_domain = normalize_domain(first_low)
        eff_provider = provider or ("local" if eff_domain == "local" else None)
        return eff_domain, eff_provider, " ".join(terms[1:])
    if provider is None and first_low in KNOWN_PROVIDER_NAMES:
        eff_domain = domain or ("local" if first_low == "local" else "all")
        return eff_domain, first_low, " ".join(terms[1:])

    eff_domain = domain or ("local" if provider == "local" else "all")
    return eff_domain, provider, " ".join(terms)


def _resolve_get_args(
    target: str,
    asset_id: str | None,
    *,
    domain_flag: str | None,
    provider_flag: str | None,
) -> tuple[str, str | None, str]:
    """Support both `hub get <domain> <id>` and `hub get <provider> <id>` and `hub get <provider>:<id>`."""
    provider = provider_flag.strip().lower() if provider_flag else None
    domain = normalize_domain(domain_flag) if domain_flag else None

    if asset_id is None:
        if ":" in target:
            left, _, right = target.partition(":")
            left_low = left.strip().lower()
            if right.strip():
                if left_low in KNOWN_PROVIDER_NAMES:
                    return domain or "all", provider or left_low, right.strip()
                if left_low in DOMAIN_ALIASES:
                    return normalize_domain(left_low), provider, right.strip()
        raise HubValidationError(
            "Missing asset ID. Expected `o3d hub get <domain|provider> <asset_id>`.",
            hint="Example: `o3d hub get polyhaven barrel_01 --res 1k` or `o3d hub get ies spot_medium_30deg`.",
        )

    t_low = target.strip().lower()
    if t_low in KNOWN_PROVIDER_NAMES:
        eff_provider = provider or t_low
        if domain is None:
            domain_map = {
                "ies": "ies",
                "audio": "audio",
                "openverse_audio": "audio",
                "cc0_sfx": "audio",
                "openvdb": "vdb",
                "cmu_bvh": "bvh",
                "local": "local",
            }
            eff_domain = domain_map.get(eff_provider, "all")
        else:
            eff_domain = domain
        return eff_domain, eff_provider, asset_id

    if t_low in DOMAIN_ALIASES:
        eff_domain = domain or normalize_domain(t_low)
        return eff_domain, provider, asset_id

    raise HubValidationError(
        f"Unknown domain or provider {target!r}.",
        hint=(
            f"Valid domains: {', '.join(CANONICAL_DOMAINS)} | "
            f"Valid providers: {', '.join(KNOWN_PROVIDER_NAMES)}"
        ),
    )


def _cmd_search(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        domain, provider, query = _resolve_search_args(
            list(args.terms or []),
            domain_flag=args.domain,
            provider_flag=args.provider,
        )
        runtime = HubRuntime()
        result = runtime.registry.search(
            query,
            domain=domain,
            provider=provider,
            limit=args.limit,
        )
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    if as_json:
        _emit_json(result)
        return 0

    items = result["items"]
    _safe_print(f"Found {len(items)} asset(s) (domain={result['domain']}, provider={result['provider']})")
    for item in items:
        paired_note = f" [+{len(item['paired_textures'])} textures]" if item.get("paired_textures") else ""
        _safe_print(
            f"  - [{item['provider']}/{item['domain']}] {item['name']} (id={item['id']}, license={item['license']}){paired_note}"
        )
    for warn in result.get("warnings", []):
        _safe_print(f"  ! {warn['provider']}: {warn['message']}", stream=sys.stderr)
    return 0


def _cmd_get(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        domain, provider, asset_id = _resolve_get_args(
            args.target,
            args.asset_id,
            domain_flag=args.domain,
            provider_flag=args.provider,
        )
        runtime = HubRuntime()
        res = runtime.fetch_asset(
            asset_id=asset_id,
            domain=domain,
            provider=provider,
            res=args.res,
            out_dir=args.out,
        )
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    payload = res.to_dict()
    if as_json:
        _emit_json(payload)
        return 0

    hit_label = "cache hit" if res.cache_hit else "downloaded"
    _safe_print(
        f"[{res.provider}/{res.domain}] {res.name} ({hit_label})\n"
        f"  Path:    {res.path}\n"
        f"  SHA-256: {res.sha256}\n"
        f"  License: {res.license} ({res.author})"
    )
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        runtime = HubRuntime()
        result = runtime.list_all_assets(domain=args.domain or "all", provider=args.provider)
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    if as_json:
        _emit_json(result)
        return 0

    items = result["items"]
    _safe_print(f"Hub assets: {len(items)} item(s) across {len(result['mounts'])} mount(s)")
    for item in items:
        paired_note = f" [+{len(item['paired_textures'])} textures]" if item.get("paired_textures") else ""
        _safe_print(f"  - [{item.get('provider')}/{item.get('domain')}] {item.get('name')} -> {item.get('path')}{paired_note}")
    return 0


def _cmd_mount(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        runtime = HubRuntime()
        result = runtime.mounts.mount(args.directory, name=args.name)
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    if as_json:
        _emit_json(result)
        return 0

    verb = "Refreshed" if result["updated"] else "Mounted"
    _safe_print(
        f"{verb} local library '{result['name']}' -> {result['path']} "
        f"({result['asset_count']} asset(s), {result['paired_model_count']} paired model(s))"
    )
    return 0


def _cmd_unmount(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        runtime = HubRuntime()
        result = runtime.mounts.unmount(args.target)
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    if as_json:
        _emit_json(result)
        return 0

    rem = result["removed"]
    _safe_print(f"Unmounted '{rem['name']}' ({rem['path']}); {result['remaining_mounts']} mount(s) remaining.")
    return 0


def _cmd_list_mounts(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        runtime = HubRuntime()
        mounts = runtime.mounts.list_mounts()
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    payload = {"ok": True, "count": len(mounts), "mounts": mounts}
    if as_json:
        _emit_json(payload)
        return 0

    _safe_print(f"Mounted local libraries ({len(mounts)}):")
    for m in mounts:
        status = "ok" if m["exists"] else "missing"
        _safe_print(
            f"  - {m['name']} [{status}]: {m['path']} "
            f"({m['asset_count']} asset(s), {m['paired_model_count']} paired)"
        )
    return 0


def _cmd_credits(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        runtime = HubRuntime()
        proj = Path(args.project).expanduser() if args.project else None
        out = Path(args.out).expanduser() if args.out else None
        result = generate_credits(
            project_or_ledger=proj,
            out_path=out,
            hub_ledger=runtime.credits,
            catalog_entries=runtime.cache.list_cached(),
        )
    except HubError as exc:
        return _emit_error(exc, as_json=as_json)

    if as_json:
        _emit_json(result)
        return 0

    if result["output_path"]:
        _safe_print(f"Wrote {result['count']} attribution entry(ies) to {result['output_path']}")
    else:
        _safe_print(result["markdown"])
    return 0


def register_cli(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register `o3d hub` subcommand group on the root CLI parser."""
    hub_parser = subparsers.add_parser(
        "hub",
        help="Search, fetch, cache, mount, and attribute federated 3D/material/VDB/BVH/IES/audio assets",
        description=(
            "Federated Omni3D Asset Hub supporting Poly Haven, ambientCG, MatSynth, Objaverse, "
            "OpenVDB, CMU BVH, IES photometrics, open audio, BlenderKit, Sketchfab, and local mounts."
        ),
    )
    hub_sub = hub_parser.add_subparsers(dest="hub_command", metavar="<hub-command>")

    def _hub_help(_args: argparse.Namespace) -> int:
        hub_parser.print_help()
        return 0

    hub_parser.set_defaults(func=_hub_help)

    # search
    p_search = hub_sub.add_parser(
        "search",
        help="Search federated providers or local mounts (`o3d hub search <domain> <query>`)",
    )
    p_search.add_argument(
        "terms",
        nargs="*",
        help="Optional `<domain> <query>` or `<query>` when using `--provider`/`--source`",
    )
    p_search.add_argument("--domain", default=None, help=f"Asset domain ({', '.join(CANONICAL_DOMAINS)})")
    p_search.add_argument(
        "--provider",
        "--source",
        dest="provider",
        default=None,
        help=f"Provider filter ({', '.join(KNOWN_PROVIDER_NAMES)})",
    )
    p_search.add_argument("--limit", type=int, default=20, help="Maximum results to return (default: 20)")
    p_search.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_search.set_defaults(func=_cmd_search)

    # get
    p_get = hub_sub.add_parser(
        "get",
        help="Download or resolve an asset atomically with SHA-256 verification",
    )
    p_get.add_argument("target", help="Domain (hdri/textures/models/ies/...) or provider (polyhaven/sketchfab/...)")
    p_get.add_argument("asset_id", nargs="?", default=None, help="Asset ID or search query")
    p_get.add_argument("--res", "--resolution", dest="res", default="2k", help="Resolution tier (1k, 2k, 4k, 8k)")
    p_get.add_argument("--out", "-o", dest="out", default=None, help="Optional output directory to copy asset into")
    p_get.add_argument("--provider", "--source", dest="provider", default=None, help="Explicit provider override")
    p_get.add_argument("--domain", dest="domain", default=None, help="Explicit domain override")
    p_get.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_get.set_defaults(func=_cmd_get)

    # list
    p_list = hub_sub.add_parser(
        "list",
        help="List cached hub assets and indexed local mount assets",
    )
    p_list.add_argument("--domain", default="all", help="Filter by domain")
    p_list.add_argument("--provider", "--source", dest="provider", default=None, help="Filter by provider")
    p_list.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_list.set_defaults(func=_cmd_list)

    # mount
    p_mount = hub_sub.add_parser(
        "mount",
        help="Mount and index a local asset directory idempotently",
    )
    p_mount.add_argument("directory", help="Path to local asset directory")
    p_mount.add_argument("--name", default=None, help="Optional alias name for this mount")
    p_mount.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_mount.set_defaults(func=_cmd_mount)

    # unmount
    p_unmount = hub_sub.add_parser(
        "unmount",
        help="Remove a previously mounted local asset directory",
    )
    p_unmount.add_argument("target", help="Mount alias name or directory path")
    p_unmount.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_unmount.set_defaults(func=_cmd_unmount)

    # list-mounts
    p_lm = hub_sub.add_parser(
        "list-mounts",
        help="List all configured local asset directory mounts",
    )
    p_lm.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_lm.set_defaults(func=_cmd_list_mounts)

    # credits
    p_credits = hub_sub.add_parser(
        "credits",
        help="Generate Markdown CREDITS.md attribution ledger with source, author, license, and SHA-256",
    )
    p_credits.add_argument(
        "project",
        nargs="?",
        default=None,
        help="Optional project directory (with assets_used.json) or JSON ledger file",
    )
    p_credits.add_argument("--out", "-o", dest="out", default=None, help="Output Markdown path (e.g. CREDITS.md)")
    p_credits.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_credits.set_defaults(func=_cmd_credits)

    # bootstrap
    def _cmd_bootstrap(args: argparse.Namespace) -> int:
        as_json = bool(args.json)
        if args.list:
            catalog = list_bootstrap_packs()
            if as_json:
                _emit_json({"ok": True, "packs": catalog})
            else:
                _safe_print("Available CC0 starter asset packs (stored in <O3D_HOME>/hub-cache):")
                for pack in catalog:
                    _safe_print(
                        f"  - {pack['name']:15s} [{pack['license']}] ({pack['approx_size_mb']}): {pack['description']}"
                    )
                _safe_print("\nUsage: o3d hub bootstrap studio-hdri pbr-essentials --res 1k")
                _safe_print("Mount your own local library: o3d hub mount <path-to-assets> --name my_lib")
            return 0

        raw_packs = list(args.packs or []) or ["studio-hdri", "pbr-essentials"]
        try:
            res = bootstrap_asset_packs(raw_packs, res=args.res, dry_run=bool(args.dry_run))
        except ValueError as exc:
            if as_json:
                _emit_json({"ok": False, "error": str(exc)})
            else:
                _safe_print(f"Error: {exc}", stream=sys.stderr)
            return 2

        if as_json:
            _emit_json(res)
        else:
            mode = "[DRY-RUN] " if res.get("dry_run") else ""
            _safe_print(f"{mode}Omni3D Asset Hub bootstrap ({', '.join(res['packs'])}) -> {res['cache_dir']}")
            if res.get("dry_run"):
                for it in res.get("planned_items", []):
                    _safe_print(
                        f"  - [{it['pack']}] {it['label']} ({it['domain']} / {it['provider']} query={it['query']!r} res={it['res']})"
                    )
            else:
                for it in res.get("downloaded", []):
                    _safe_print(f"  + [{it['pack']}] {it['name']} -> {it.get('local_path')}")
                for it in res.get("failed", []):
                    _safe_print(f"  ! [{it['pack']}] {it['label']}: {it.get('error')}", stream=sys.stderr)
        return 0 if res.get("ok") else 1

    p_boot = hub_sub.add_parser(
        "bootstrap",
        help="Download curated CC0 starter asset packs (HDRI, PBR, SFX, VDB) into O3D_HOME cache",
    )
    p_boot.add_argument(
        "packs",
        nargs="*",
        help=f"Pack name(s) or 'all' (available: {', '.join(ASSET_PACKS.keys())}; default: studio-hdri pbr-essentials)",
    )
    p_boot.add_argument("--list", action="store_true", help="List available curated CC0 starter asset packs")
    p_boot.add_argument("--res", "--resolution", dest="res", default="1k", help="Texture/HDRI resolution (1k or 2k; default: 1k)")
    p_boot.add_argument("--dry-run", action="store_true", help="Preview planned pack downloads without network access")
    p_boot.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_boot.set_defaults(func=_cmd_bootstrap)
