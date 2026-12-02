"""Test registration, discovery, and filtering for Omni3D Studio E2E tests."""

from __future__ import annotations

import fnmatch
import importlib
import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

VALID_TIERS: tuple[int, ...] = (1, 2, 3, 4)
VALID_MILESTONES: tuple[str, ...] = ("M0", "M1", "M2", "M3", "M4", "M5")
VALID_FEATURES: tuple[str, ...] = tuple(f"F{i:02d}" for i in range(1, 20)) + (
    "PAIRWISE",
    "SCENARIO",
)


class E2ESkipUnimplemented(Exception):
    """Raised when a target M0-M5 feature or CLI subcommand is not yet implemented."""


@dataclass(frozen=True)
class E2ETestMeta:
    """Immutable metadata attached to every registered E2E test function."""

    test_id: str
    feature: str
    tier: int
    milestone: str
    title: str
    tags: tuple[str, ...] = ()
    slow: bool = False
    module: str = ""
    qualname: str = ""


_REGISTRY: dict[str, tuple[E2ETestMeta, Callable[[Any], None]]] = {}


def e2e_test(
    test_id: str,
    feature: str,
    tier: int,
    milestone: str,
    title: str,
    tags: tuple[str, ...] | list[str] = (),
    slow: bool = False,
) -> Callable[[Callable[[Any], None]], Callable[[Any], None]]:
    """Decorator registering an E2E test without altering its call signature."""
    if not isinstance(test_id, str) or not test_id.strip() or any(ch.isspace() for ch in test_id):
        raise ValueError(f"Invalid test_id: {test_id!r}")

    norm_feature = feature.strip().upper()
    if norm_feature not in VALID_FEATURES:
        raise ValueError(f"Invalid feature {feature!r}; expected one of {VALID_FEATURES}")

    if tier not in VALID_TIERS:
        raise ValueError(f"Invalid tier {tier!r}; expected one of {VALID_TIERS}")

    norm_milestone = milestone.strip().upper()
    if norm_milestone not in VALID_MILESTONES:
        raise ValueError(f"Invalid milestone {milestone!r}; expected one of {VALID_MILESTONES}")

    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"Invalid title for {test_id}: {title!r}")

    norm_tags = tuple(str(t).strip() for t in tags if str(t).strip())

    def decorator(fn: Callable[[Any], None]) -> Callable[[Any], None]:
        meta = E2ETestMeta(
            test_id=test_id,
            feature=norm_feature,
            tier=tier,
            milestone=norm_milestone,
            title=title.strip(),
            tags=norm_tags,
            slow=bool(slow),
            module=getattr(fn, "__module__", ""),
            qualname=getattr(fn, "__qualname__", getattr(fn, "__name__", "")),
        )
        existing = _REGISTRY.get(test_id)
        if existing is not None:
            old_meta, _ = existing
            if (old_meta.module, old_meta.qualname) != (meta.module, meta.qualname):
                raise ValueError(
                    f"Duplicate test_id {test_id!r}: "
                    f"{old_meta.module}.{old_meta.qualname} vs {meta.module}.{meta.qualname}"
                )
        setattr(fn, "_e2e_meta", meta)
        _REGISTRY[test_id] = (meta, fn)
        return fn

    return decorator


def get_registry() -> dict[str, tuple[E2ETestMeta, Callable[[Any], None]]]:
    """Return a shallow copy of the current E2E test registry."""
    return dict(_REGISTRY)


def clear_registry() -> None:
    """Clear the global E2E test registry (intended for runner self-tests)."""
    _REGISTRY.clear()


def discover_tests(
    package_dir: Path | None = None,
) -> list[tuple[E2ETestMeta, Callable[[Any], None]]]:
    """Import all `test_*.py` modules under `package_dir` and return sorted entries."""
    pkg_dir = Path(package_dir) if package_dir is not None else Path(__file__).resolve().parent
    default_dir = Path(__file__).resolve().parent
    use_pkg_import = pkg_dir.resolve() == default_dir.resolve()

    for path in sorted(pkg_dir.glob("test_*.py")):
        if use_pkg_import:
            importlib.import_module(f"tests.e2e.{path.stem}")
        else:
            mod_name = f"_e2e_discovered_{path.stem}"
            spec = importlib.util.spec_from_file_location(mod_name, path)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)

    return sorted(_REGISTRY.values(), key=lambda item: (item[0].tier, item[0].feature, item[0].test_id))


def _parse_csv_filter(value: str | int | None) -> set[str] | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "all":
        return None
    parts = {part.strip().upper() for part in text.split(",") if part.strip()}
    return parts or None


def filter_tests(
    entries: Iterable[tuple[E2ETestMeta, Callable[[Any], None]]],
    *,
    tier: int | str = "all",
    feature: str = "all",
    milestone: str = "all",
    tags: tuple[str, ...] | list[str] = (),
    fast_only: bool = False,
    test_id_pattern: str | None = None,
) -> list[tuple[E2ETestMeta, Callable[[Any], None]]]:
    """Filter discovered tests by tier, feature, milestone, tags, speed, and ID pattern."""
    tier_filter_raw = _parse_csv_filter(tier)
    tier_filter: set[int] | None = None
    if tier_filter_raw is not None:
        tier_filter = {int(t) for t in tier_filter_raw}

    feature_filter = _parse_csv_filter(feature)
    milestone_filter = _parse_csv_filter(milestone)
    tag_filter = {str(t).strip().lower() for t in tags if str(t).strip()}

    id_patterns: list[str] = []
    if test_id_pattern:
        id_patterns = [p.strip().upper() for p in test_id_pattern.split(",") if p.strip()]

    selected: list[tuple[E2ETestMeta, Callable[[Any], None]]] = []
    for meta, fn in entries:
        if tier_filter is not None and meta.tier not in tier_filter:
            continue
        if feature_filter is not None and meta.feature.upper() not in feature_filter:
            continue
        if milestone_filter is not None and meta.milestone.upper() not in milestone_filter:
            continue
        if fast_only and meta.slow:
            continue
        if tag_filter:
            meta_tags = {t.lower() for t in meta.tags}
            if not (meta_tags & tag_filter):
                continue
        if id_patterns:
            upper_id = meta.test_id.upper()
            if not any(fnmatch.fnmatchcase(upper_id, pat) for pat in id_patterns):
                continue
        selected.append((meta, fn))

    return sorted(selected, key=lambda item: (item[0].tier, item[0].feature, item[0].test_id))
