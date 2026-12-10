#!/usr/bin/env python3
"""Run the extraction pipelines from the repository root.

No need to ``cd`` into ``backend/src`` first. The script puts that directory on
``sys.path`` and dispatches to the real entry points.

Examples::

    python extract.py gecko --list
    python extract.py gecko --all --days 30
    python extract.py gecko --launchpad pump.fun --days 30
    python extract.py helius --list
    python extract.py helius --launchpad pump.fun --days 2

Env is read from the repo-root ``.env`` (see ``.env.example``).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "backend" / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

USAGE = __doc__


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in {"-h", "--help", "help"}:
        print(USAGE)
        return 0

    command, rest = args[0].lower(), args[1:]
    if command in {"gecko", "gecko-works", "geckoworks", "coingecko"}:
        from extraction.gecko_works.__main__ import main as run
        result = run(rest)
        return int(result or 0)

    if command in {"helius", "helius-backfill", "backfill"}:
        from extraction.helius_backfill.extract import main as run
        # The legacy CLI reads sys.argv directly.
        saved = sys.argv
        sys.argv = ["extract.py", *rest]
        try:
            run()
        finally:
            sys.argv = saved
        return 0

    print(f"Unknown pipeline '{args[0]}'.\n\n{USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
