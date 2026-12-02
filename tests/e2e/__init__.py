"""Opaque-box E2E test suite and standalone runner for Omni3D Studio."""

from .fixtures import CmdResult, E2EContext, MCPSession
from .registry import (
    E2ESkipUnimplemented,
    E2ETestMeta,
    clear_registry,
    discover_tests,
    e2e_test,
    filter_tests,
    get_registry,
)

__all__ = [
    "CmdResult",
    "E2EContext",
    "E2ESkipUnimplemented",
    "E2ETestMeta",
    "MCPSession",
    "clear_registry",
    "discover_tests",
    "e2e_test",
    "filter_tests",
    "get_registry",
]
