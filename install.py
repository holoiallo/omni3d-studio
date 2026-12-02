#!/usr/bin/env python3
"""Root installer entrypoint for Omni3D Studio (`python install.py`)."""

from __future__ import annotations

from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from o3d.installers.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
