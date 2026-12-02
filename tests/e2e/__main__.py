"""Module entrypoint for `python -m tests.e2e`."""

import sys

from .runner import main

if __name__ == "__main__":
    raise SystemExit(main())
