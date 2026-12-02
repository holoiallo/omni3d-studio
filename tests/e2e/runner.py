"""Standalone zero-dependency E2E test runner for Omni3D Studio."""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from .assertions import assert_no_hardcoded_local_paths, assert_no_import_bpy
from .fixtures import E2EContext, _resolve_default_out_root
from .registry import (
    VALID_MILESTONES,
    VALID_TIERS,
    E2ESkipUnimplemented,
    E2ETestMeta,
    discover_tests,
    filter_tests,
)


def _validate_tier_arg(value: str) -> str:
    raw = value.strip()
    if raw.lower() == "all":
        return "all"
    for part in raw.split(","):
        p = part.strip()
        if not p.isdigit() or int(p) not in VALID_TIERS:
            raise argparse.ArgumentTypeError(f"Invalid --tier value {value!r}; expected 1..4 or 'all'")
    return raw


def _validate_milestone_arg(value: str) -> str:
    raw = value.strip()
    if raw.lower() == "all":
        return "all"
    for part in raw.split(","):
        p = part.strip().upper()
        if p not in VALID_MILESTONES:
            raise argparse.ArgumentTypeError(
                f"Invalid --milestone value {value!r}; expected M0..M5 or 'all'"
            )
    return raw


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for `python -m tests.e2e`."""
    parser = argparse.ArgumentParser(
        prog="python -m tests.e2e",
        description="Omni3D Studio opaque-box E2E test runner.",
    )
    parser.add_argument(
        "--tier",
        type=_validate_tier_arg,
        default="all",
        help="Filter by tier (1, 2, 3, 4, comma-separated, or 'all').",
    )
    parser.add_argument(
        "--feature",
        default="all",
        help="Filter by feature (F01..F19, PAIRWISE, SCENARIO, comma-separated, or 'all').",
    )
    parser.add_argument(
        "--milestone",
        type=_validate_milestone_arg,
        default="all",
        help="Filter by milestone (M0..M5, comma-separated, or 'all').",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Override E2E artifact output root directory.",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Write structured JSON test report to this path.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List matching tests and counts by tier/feature, then exit 0.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate discovery, metadata, and E2E self-hygiene without executing live tests.",
    )
    parser.add_argument(
        "--allow-unimplemented",
        action="store_true",
        help="Record E2ESkipUnimplemented as SKIPPED_UNIMPLEMENTED instead of FAIL.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="Default per-subprocess timeout in seconds (default: 120).",
    )
    parser.add_argument(
        "--tag",
        action="append",
        default=[],
        help="Filter by test tag (repeatable).",
    )
    parser.add_argument(
        "--id",
        dest="test_id_pattern",
        default=None,
        help="Filter by exact test_id, comma-separated IDs, or glob pattern.",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Exclude tests marked slow=True.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print detailed tracebacks and per-test progress.",
    )
    return parser


def _write_json_report(path: Path | None, report: dict[str, Any]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=False), encoding="utf-8")


def _summarize_tiers(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    tiers: dict[str, dict[str, int]] = {}
    for item in results:
        tkey = str(item["tier"])
        bucket = tiers.setdefault(
            tkey,
            {
                "selected": 0,
                "passed": 0,
                "failed": 0,
                "errored": 0,
                "skipped_unimplemented": 0,
                "dry_run": 0,
            },
        )
        bucket["selected"] += 1
        st = item["status"]
        if st == "PASS":
            bucket["passed"] += 1
        elif st == "FAIL":
            bucket["failed"] += 1
        elif st == "ERROR":
            bucket["errored"] += 1
        elif st == "SKIPPED_UNIMPLEMENTED":
            bucket["skipped_unimplemented"] += 1
        elif st == "DRY_RUN":
            bucket["dry_run"] += 1
    return dict(sorted(tiers.items(), key=lambda kv: int(kv[0])))


def _print_list(
    selected: list[tuple[E2ETestMeta, Callable[[Any], None]]],
    total_discovered: int,
) -> None:
    by_tier: dict[int, int] = defaultdict(int)
    by_feature: dict[str, int] = defaultdict(int)
    for meta, _ in selected:
        by_tier[meta.tier] += 1
        by_feature[meta.feature] += 1
        tags_str = f" [{','.join(meta.tags)}]" if meta.tags else ""
        slow_str = " (slow)" if meta.slow else ""
        print(f"{meta.test_id:12s} | T{meta.tier} | {meta.feature:8s} | {meta.milestone} | {meta.title}{tags_str}{slow_str}")
    print("-" * 72)
    tier_summary = ", ".join(f"T{t}={cnt}" for t, cnt in sorted(by_tier.items()))
    feat_summary = ", ".join(f"{f}={cnt}" for f, cnt in sorted(by_feature.items()))
    print(f"Selected: {len(selected)} / {total_discovered} discovered")
    print(f"Tiers:    {tier_summary or 'none'}")
    print(f"Features: {feat_summary or 'none'}")


def _run_dry(
    selected: list[tuple[E2ETestMeta, Callable[[Any], None]]],
    total_discovered: int,
    out_root: Path,
    args: argparse.Namespace,
) -> int:
    t0 = time.perf_counter()
    e2e_dir = Path(__file__).resolve().parent
    assert_no_hardcoded_local_paths(e2e_dir)
    assert_no_import_bpy(e2e_dir)

    seen_ids: set[str] = set()
    results: list[dict[str, Any]] = []
    for meta, _ in selected:
        if meta.test_id in seen_ids:
            raise AssertionError(f"Duplicate test_id discovered: {meta.test_id}")
        seen_ids.add(meta.test_id)
        results.append(
            {
                "test_id": meta.test_id,
                "feature": meta.feature,
                "tier": meta.tier,
                "milestone": meta.milestone,
                "title": meta.title,
                "tags": list(meta.tags),
                "slow": meta.slow,
                "status": "DRY_RUN",
                "duration_s": 0.0,
                "error": None,
            }
        )

    duration = time.perf_counter() - t0
    report = {
        "summary": {
            "mode": "dry_run",
            "total_discovered": total_discovered,
            "selected": len(selected),
            "passed": 0,
            "failed": 0,
            "errored": 0,
            "skipped_unimplemented": 0,
            "dry_run": len(results),
            "duration_s": round(duration, 4),
            "out_root": str(out_root),
        },
        "tiers": _summarize_tiers(results),
        "results": results,
    }
    _write_json_report(args.json_report, report)

    no_filters = (
        args.tier == "all"
        and args.feature == "all"
        and args.milestone == "all"
        and not args.tag
        and not args.test_id_pattern
        and not args.fast
    )
    if no_filters and len(selected) == 0:
        print("DRY-RUN FAIL: 0 E2E tests discovered.", file=sys.stderr)
        return 1

    print(
        f"DRY-RUN PASS: {len(selected)}/{total_discovered} tests validated; "
        "tests/e2e hygiene clean."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    discovered = discover_tests()
    selected = filter_tests(
        discovered,
        tier=args.tier,
        feature=args.feature,
        milestone=args.milestone,
        tags=args.tag,
        fast_only=args.fast,
        test_id_pattern=args.test_id_pattern,
    )

    out_root = (args.out if args.out is not None else _resolve_default_out_root()).resolve()

    if args.list:
        _print_list(selected, len(discovered))
        return 0

    if args.dry_run:
        return _run_dry(selected, len(discovered), out_root, args)

    mode = "allow_unimplemented" if args.allow_unimplemented else "strict"
    run_t0 = time.perf_counter()
    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    errored = 0
    skipped_unimpl = 0

    for meta, fn in selected:
        ctx = E2EContext(
            meta.test_id,
            out_root=out_root,
            default_timeout=args.timeout,
        )
        t0 = time.perf_counter()
        status = "PASS"
        error_msg: str | None = None

        try:
            fn(ctx)
        except E2ESkipUnimplemented as exc:
            if args.allow_unimplemented:
                status = "SKIPPED_UNIMPLEMENTED"
                skipped_unimpl += 1
                error_msg = str(exc)
            else:
                status = "FAIL"
                failed += 1
                error_msg = f"Unimplemented (strict mode): {exc}"
        except AssertionError as exc:
            status = "FAIL"
            failed += 1
            error_msg = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
        except Exception as exc:  # noqa: BLE001
            status = "ERROR"
            errored += 1
            error_msg = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
        else:
            passed += 1

        dur = time.perf_counter() - t0
        results.append(
            {
                "test_id": meta.test_id,
                "feature": meta.feature,
                "tier": meta.tier,
                "milestone": meta.milestone,
                "title": meta.title,
                "tags": list(meta.tags),
                "slow": meta.slow,
                "status": status,
                "duration_s": round(dur, 4),
                "error": error_msg,
            }
        )

        if args.verbose or status in ("FAIL", "ERROR"):
            print(f"[{status:21s}] {meta.test_id} ({dur:.2f}s) - {meta.title}")
            if error_msg and (args.verbose or status in ("FAIL", "ERROR")):
                print(f"    {error_msg.splitlines()[-1]}")

    total_dur = time.perf_counter() - run_t0
    report = {
        "summary": {
            "mode": mode,
            "total_discovered": len(discovered),
            "selected": len(selected),
            "passed": passed,
            "failed": failed,
            "errored": errored,
            "skipped_unimplemented": skipped_unimpl,
            "duration_s": round(total_dur, 4),
            "out_root": str(out_root),
        },
        "tiers": _summarize_tiers(results),
        "results": results,
    }
    _write_json_report(args.json_report, report)

    print(
        f"E2E ({mode}): selected={len(selected)} passed={passed} failed={failed} "
        f"errored={errored} skipped_unimplemented={skipped_unimpl} ({total_dur:.2f}s)"
    )

    if len(selected) == 0:
        return 1
    if failed > 0 or errored > 0:
        return 1
    if not args.allow_unimplemented and skipped_unimpl > 0:
        return 1
    return 0
