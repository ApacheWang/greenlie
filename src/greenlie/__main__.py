"""Allow running greenlie via `python -m greenlie`."""

from __future__ import annotations

from greenlie.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
