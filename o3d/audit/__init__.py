"""Omni3D Studio Zero-Token Audit Core: optical/geometry checks, 9-grid contact sheet, and CLI/MCP."""

from __future__ import annotations

from o3d.audit.checks import (
    DEFAULT_AUDIT_THRESHOLDS,
    analyze_agx_highlight_clipping,
    analyze_optical_passes,
    audit_multilayer_exr,
    compute_image_metrics,
    detect_magenta_ff00ff,
    evaluate_audit_report,
    load_image_rgb,
    stamp_multilayer_exr_metadata,
)
from o3d.audit.contact_sheet import CONTACT_SHEET_LAYOUT, build_contact_sheet, render_histogram_panel

__all__ = [
    "CONTACT_SHEET_LAYOUT",
    "DEFAULT_AUDIT_THRESHOLDS",
    "analyze_agx_highlight_clipping",
    "analyze_optical_passes",
    "audit_multilayer_exr",
    "build_contact_sheet",
    "compute_image_metrics",
    "detect_magenta_ff00ff",
    "evaluate_audit_report",
    "load_image_rgb",
    "render_histogram_panel",
    "stamp_multilayer_exr_metadata",
]
