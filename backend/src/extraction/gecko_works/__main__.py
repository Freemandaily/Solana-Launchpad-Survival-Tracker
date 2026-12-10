"""CLI for the gecko_works pipeline.

Examples (run from ``backend/src``):

  python -m extraction.gecko_works --list
  python -m extraction.gecko_works --all --days 30
  python -m extraction.gecko_works --launchpad pump.fun --days 30
  python -m extraction.gecko_works --all --discover-only
  python -m extraction.gecko_works --all --skip-checkpoints
  python -m extraction.gecko_works --launchpad pump.fun --with-metadata
  python -m extraction.gecko_works --launchpad pump.fun --metadata

Only this package is touched; data is written to the ``extract`` Postgres schema
by default. Pass ``--schema gecko`` to use the isolated gecko schema instead.
"""

from __future__ import annotations

import argparse
import sys

from . import coingecko, metadata
from .config import MAX_WINDOW_DAYS, SCHEMA, WINDOW_DAYS
from .launchpads import describe, load as load_launchpads, select as select_launchpads
from .pipeline import run_launchpad
from .store import open_db


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CoinGecko-core launchpad survival pipeline")
    ap.add_argument("--launchpad", action="append", default=[],
                    help="repeatable; e.g. --launchpad pump.fun")
    ap.add_argument("--all", action="store_true", help="run every enabled launchpad")
    ap.add_argument("--list", action="store_true", help="show the registry and exit")
    ap.add_argument("--days", type=int, default=WINDOW_DAYS,
                    help=f"discovery/tracking window in days (default {WINDOW_DAYS}, "
                         f"max {MAX_WINDOW_DAYS}); values over 30 work")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--schema", default=SCHEMA, help=f"Postgres schema (default {SCHEMA})")
    ap.add_argument("--database-url", default=None)
    ap.add_argument("--max-pages", type=int, default=1000)
    ap.add_argument("--pools", "--pool", "--total-pools", type=int, default=0,
                    dest="pools",
                    help="overall number of pools to extract per launchpad, "
                         "oldest first; stop discovery when reached (0 = all)")
    ap.add_argument("--max-pools", type=int, default=0,
                    help="alias for --pools")
    ap.add_argument("--pools-per-day", type=int, default=0,
                    help="number of pools to extract per day bucket "
                         "(0 = no per-day cap)")
    ap.add_argument("--series-per-day", "--samples-per-day", type=int,
                    default=0, dest="series_per_day",
                    help="number of tokens to sample (checkpoint series) "
                         "per day (0 = no per-day cap)")
    ap.add_argument("--limit", type=int, default=0,
                    help="cap tokens sampled per launchpad (0 = all)")
    ap.add_argument("--skip-checkpoints", action="store_true")
    ap.add_argument("--discover-only", action="store_true",
                    help="discovery only (implies --skip-checkpoints)")
    ap.add_argument("--rediscover", action="store_true", help="ignore cached discovery")
    ap.add_argument("--fresh-run", action="store_true",
                    help="start a new run_ts/window for the selected launchpads")
    ap.add_argument("--launchpads-file", default=None,
                    help="JSON file overriding the launchpad registry")
    ap.add_argument("--metadata", action="store_true",
                    help="backfill token metadata only (no discovery/checkpoints)")
    ap.add_argument("--with-metadata", action="store_true",
                    help="after each launchpad, backfill token metadata")
    ap.add_argument("--retry-missing", action="store_true",
                    help="metadata: re-attempt rows stored with no name")
    ap.add_argument("--list-missing", action="store_true",
                    help="metadata: print missing mints and exit")
    ap.add_argument("--dry-run", action="store_true",
                    help="metadata: count only, no network/writes")
    ap.add_argument("--batch-size", type=int, default=metadata.BATCH_SIZE,
                    help=f"metadata: mints per CoinGecko call (max {metadata.BATCH_SIZE})")
    ap.add_argument("--metadata-delay", type=float, default=0.3,
                    help="metadata: seconds between batches (default 0.3)")
    ap.add_argument("--metadata-limit", type=int, default=0,
                    help="metadata: max mints per launchpad (0 = all)")
    args = ap.parse_args(argv)

    if args.list:
        for lp in load_launchpads(args.launchpads_file):
            print(describe(lp))
        return 0

    # Metadata-only runs do not need a launchpad: default to every token mint
    # already stored in the configured schema (across all launchpads).
    if args.metadata and not args.launchpad and not args.all:
        engine, tables = open_db(args.database_url, args.schema)
        client = coingecko.Client()
        result = metadata.run(
            engine, tables, client, launchpads=None,
            limit=args.metadata_limit, batch_size=args.batch_size,
            delay=args.metadata_delay, retry_missing=args.retry_missing,
            dry_run=args.dry_run, list_missing=args.list_missing)
        print(f"[metadata] done: {result}", flush=True)
        return 0

    launchpads = select_launchpads(args.launchpad, all_enabled=args.all,
                                  path=args.launchpads_file)
    if not launchpads:
        print("Nothing selected. Use --list, --all or --launchpad NAME.", file=sys.stderr)
        return 2

    engine, tables = open_db(args.database_url, args.schema)
    if args.fresh_run:
        from sqlalchemy import delete
        with engine.begin() as c:
            for lp in launchpads:
                c.execute(delete(tables.runs).where(tables.runs.c.launchpad == lp.name))
                c.execute(delete(tables.discovery_progress).where(
                    tables.discovery_progress.c.launchpad == lp.name))
    client = coingecko.Client()
    skip_checkpoints = args.skip_checkpoints or args.discover_only
    max_pools = args.pools or args.max_pools

    enabled = [lp for lp in launchpads if lp.enabled]
    for lp in launchpads:
        if not lp.enabled:
            print(f"skip {lp.name}: disabled in registry", flush=True)

    def run_metadata(lp_names: list[str]) -> dict:
        return metadata.run(
            engine, tables, client, launchpads=lp_names,
            limit=args.metadata_limit, batch_size=args.batch_size,
            delay=args.metadata_delay, retry_missing=args.retry_missing,
            dry_run=args.dry_run, list_missing=args.list_missing)

    if args.metadata:
        result = run_metadata([lp.name for lp in enabled])
        print(f"[metadata] done: {result}", flush=True)
        return 0

    reports = []
    for lp in enabled:
        reports.append(run_launchpad(
            engine, tables, client, lp, days=args.days, workers=args.workers,
            max_pages=args.max_pages, max_pools=max_pools,
            skip_checkpoints=skip_checkpoints,
            limit=args.limit, rediscover=args.rediscover,
            pools_per_day=args.pools_per_day,
            series_per_day=args.series_per_day,
        ))
        if args.with_metadata:
            run_metadata([lp.name])
    print(f"done: {len(reports)} launchpad(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
