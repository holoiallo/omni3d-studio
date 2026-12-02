"""CLI entrypoint for `o3d install` and root `install.py`."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from o3d.installers.harnesses import (
    HARNESS_ORDER,
    install_harnesses,
    uninstall_harnesses,
)


def _add_install_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--target",
        default="all",
        help=(
            "Target harness(es): 'all' or comma-separated subset of "
            + ", ".join(HARNESS_ORDER)
        ),
    )
    parser.add_argument(
        "--dest",
        default=None,
        help="Override destination home root (default: current user HOME; manifest written to <dest>/.omni3d/install-manifest.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned install/uninstall operations without modifying any files",
    )
    parser.add_argument(
        "--detected-only",
        action="store_true",
        help="Install only into harnesses whose config directories are already present",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove manifest-tracked Omni3D files and prune Omni3D MCP/hook entries while preserving user configs",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force overwrite/removal even if managed files were locally modified",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON summary",
    )


def _format_human_output(result: dict[str, Any]) -> str:
    action = result.get("action", "install")
    dry = bool(result.get("dry_run"))
    prefix = "[DRY-RUN] " if dry else ""
    lines: list[str] = [
        f"{prefix}Omni3D Studio {action}: targets={', '.join(result.get('harnesses', [])) or '(none)'}",
        f"  base_home: {result.get('base_home')}",
        f"  manifest:  {result.get('manifest')}",
    ]
    if dry:
        planned = result.get("planned_actions", [])
        lines.append(f"  planned_operations: {len(planned)}")
        for item in planned:
            lines.append(f"    - {item['action']} [{item['harness']}] {item['path']}")
    elif action == "install":
        lines.append(f"  written_files:   {len(result.get('written_files', []))}")
        lines.append(f"  patched_configs: {len(result.get('patched_configs', []))}")
    else:
        if result.get("message"):
            lines.append(f"  {result['message']}")
        lines.append(f"  removed_files:    {len(result.get('removed_files', []))}")
        lines.append(f"  pruned_configs:   {len(result.get('pruned_configs', []))}")
        if result.get("already_missing"):
            lines.append(f"  already_missing:  {len(result['already_missing'])}")
        if result.get("skipped_modified"):
            lines.append(f"  skipped_modified: {len(result['skipped_modified'])} (pass --force to remove)")
    return "\n".join(lines)


def _run_install_args(args: argparse.Namespace) -> int:
    try:
        if args.uninstall:
            result = uninstall_harnesses(
                targets=args.target,
                dest=args.dest,
                dry_run=bool(args.dry_run),
                force=bool(args.force),
            )
        else:
            result = install_harnesses(
                targets=args.target,
                dest=args.dest,
                dry_run=bool(args.dry_run),
                detected_only=bool(args.detected_only),
                force=bool(args.force),
            )
    except ValueError as exc:
        if getattr(args, "as_json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 2

    if getattr(args, "as_json", False):
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(_format_human_output(result))
    return 0


def register_cli(subparsers: Any) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "install",
        help="Install or uninstall Omni3D Studio across AI agent harnesses",
        description="Install, dry-run, or uninstall Omni3D Studio adapters across 8 AI coding harnesses.",
    )
    _add_install_arguments(parser)
    parser.set_defaults(func=_run_install_args)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Omni3D Studio Multi-Harness Installer (8 harnesses, SHA-256 manifest, atomic uninstall)",
    )
    _add_install_arguments(parser)
    args = parser.parse_args(argv)
    return _run_install_args(args)


if __name__ == "__main__":
    raise SystemExit(main())
