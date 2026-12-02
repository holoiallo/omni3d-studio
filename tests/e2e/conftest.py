"""Pytest integration hooks and `ctx` fixture for Omni3D Studio E2E tests."""

from __future__ import annotations

import inspect
import os
from pathlib import Path
from typing import Any

from .fixtures import E2EContext, _resolve_default_out_root
from .registry import E2ESkipUnimplemented

try:
    import pytest as _pytest
except ImportError:  # pragma: no cover - pytest is optional in standalone stdlib runs
    _pytest = None  # type: ignore[assignment]


def _fixture(fn: Any) -> Any:
    if _pytest is not None:
        return _pytest.fixture(fn)
    return fn


def _hookimpl_tryfirst(fn: Any) -> Any:
    if _pytest is not None:
        return _pytest.hookimpl(tryfirst=True)(fn)
    return fn


def pytest_addoption(parser: Any) -> None:
    """Register E2E-specific pytest CLI options."""
    group = parser.getgroup("omni3d-e2e")
    group.addoption(
        "--allow-unimplemented",
        action="store_true",
        default=False,
        help="Treat E2ESkipUnimplemented as pytest.skip instead of test failure.",
    )
    group.addoption(
        "--e2e-out",
        action="store",
        default=None,
        help="Override output root directory for E2E test artifacts.",
    )


def pytest_configure(config: Any) -> None:
    """Register custom markers used by Omni3D Studio E2E tests."""
    markers = [
        "e2e: Omni3D Studio opaque-box end-to-end test",
        "tier1: Tier 1 happy-path equivalence-class test",
        "tier2: Tier 2 boundary/negative/error-contract test",
        "tier3: Tier 3 pairwise cross-feature combination test",
        "tier4: Tier 4 full real-world application scenario test",
        "slow: Long-running test (e.g. render/sim/browser)",
    ]
    for marker in markers:
        config.addinivalue_line("markers", marker)


def pytest_collection_modifyitems(config: Any, items: list[Any]) -> None:
    """Attach pytest markers from `@e2e_test` metadata onto collected items."""
    if _pytest is None:
        return
    for item in items:
        meta = getattr(item.obj, "_e2e_meta", None)
        if meta is None:
            continue
        item.add_marker(_pytest.mark.e2e)
        item.add_marker(getattr(_pytest.mark, f"tier{meta.tier}"))
        if meta.slow:
            item.add_marker(_pytest.mark.slow)


@_fixture
def ctx(request: Any, tmp_path: Path) -> E2EContext:
    """Provide an isolated `E2EContext` per test case."""
    meta = getattr(request.function, "_e2e_meta", None)
    test_id = meta.test_id if meta is not None else request.node.name

    cli_out = request.config.getoption("--e2e-out", default=None)
    if cli_out:
        out_root = Path(cli_out)
    elif os.environ.get("O3D_E2E_OUT", "").strip() or os.environ.get("O3D_HOME", "").strip():
        out_root = _resolve_default_out_root()
    else:
        out_root = tmp_path.parent
    return E2EContext(test_id=test_id, out_root=out_root)


@_hookimpl_tryfirst
def pytest_pyfunc_call(pyfuncitem: Any) -> bool | None:
    """Intercept `E2ESkipUnimplemented` for `@e2e_test` functions when `--allow-unimplemented` is set."""
    fn = pyfuncitem.obj
    if not hasattr(fn, "_e2e_meta"):
        return None

    sig = inspect.signature(fn)
    kwargs = {name: pyfuncitem.funcargs[name] for name in sig.parameters if name in pyfuncitem.funcargs}
    try:
        fn(**kwargs)
    except E2ESkipUnimplemented as exc:
        if _pytest is not None and pyfuncitem.config.getoption("--allow-unimplemented", default=False):
            _pytest.skip(f"SKIPPED_UNIMPLEMENTED: {exc}")
        raise
    return True
