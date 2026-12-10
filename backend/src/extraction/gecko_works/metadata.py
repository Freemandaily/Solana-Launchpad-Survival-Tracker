"""Backfill token name/symbol/image for gecko_works tokens.

Fetches metadata from CoinGecko Pro (up to 30 mints per request) and stores it
in ``<schema>.token_meta`` keyed by ``(launchpad, mint)``.

Mirrors ``helius_backfill/metadata.py`` but targets the gecko_works tables. It
writes to the configured schema (``extract`` by default, same as the pipeline)
and is idempotent / resumable:

* every attempted mint gets a row, including unknown tokens (``matched=false``),
  so reruns do not refetch it;
* existing rows are skipped by default;
* ``--retry-missing`` re-attempts only rows whose ``name`` is still NULL.

Standalone usage (from ``backend/src``):

    python -m extraction.gecko_works.metadata --list-missing
    python -m extraction.gecko_works.metadata --dry-run
    python -m extraction.gecko_works.metadata --limit 60
    python -m extraction.gecko_works.metadata --retry-missing

Or via the main CLI: ``--metadata`` / ``--with-metadata``.
"""

from __future__ import annotations

import argparse
import time
from typing import Dict, List, Optional, Tuple

from sqlalchemy import and_, or_, select

from .coingecko import Client
from .store import Tables, open_db, upsert

BATCH_SIZE = 30                                        # CoinGecko hard limit

Pair = Tuple[str, str]


def fetch_metadata(client: Client, mints: List[str]) -> Dict[str, dict]:
    """Return ``{mint: {name, symbol, image_url}}`` for the given (<=30) mints."""
    out: Dict[str, dict] = {}
    for entry in client.tokens_multi(mints):
        attrs = entry.get("attributes") or {}
        address = attrs.get("address") or entry.get("id")
        if not address:
            continue
        if address.startswith("solana_"):
            address = address[len("solana_"):]
        out[address] = {
            "name": attrs.get("name"),
            "symbol": attrs.get("symbol"),
            "image_url": attrs.get("image_url"),
        }
    return out


def missing_pairs(engine, t: Tables, launchpads: Optional[List[str]] = None,
                  retry_missing: bool = False) -> List[Pair]:
    s, m = t.series, t.token_meta
    joined = s.outerjoin(m, and_(m.c.launchpad == s.c.launchpad,
                                 m.c.mint == s.c.mint))
    condition = (or_(m.c.mint.is_(None), m.c.name.is_(None))
                 if retry_missing else m.c.mint.is_(None))
    query = (select(s.c.launchpad, s.c.mint).select_from(joined)
             .where(condition).distinct().order_by(s.c.launchpad, s.c.mint))
    with engine.connect() as conn:
        rows = [(r[0], r[1]) for r in conn.execute(query)]
    if launchpads:
        wanted = set(launchpads)
        rows = [r for r in rows if r[0] in wanted]
    return rows


def all_pairs(engine, t: Tables,
              launchpads: Optional[List[str]] = None) -> List[Pair]:
    """Every distinct ``(launchpad, mint)`` in ``series`` (the token universe)."""
    s = t.series
    query = (select(s.c.launchpad, s.c.mint).distinct()
             .order_by(s.c.launchpad, s.c.mint))
    with engine.connect() as conn:
        rows = [(r[0], r[1]) for r in conn.execute(query)]
    if launchpads:
        wanted = set(launchpads)
        rows = [r for r in rows if r[0] in wanted]
    return rows


def run(engine, t: Tables, client: Client, launchpads: Optional[List[str]] = None,
        limit: int = 0, batch_size: int = BATCH_SIZE, delay: float = 0.3,
        retry_missing: bool = False, dry_run: bool = False,
        list_missing: bool = False) -> dict:
    total = len(all_pairs(engine, t, launchpads))
    pairs = missing_pairs(engine, t, launchpads, retry_missing)
    skipped = max(0, total - len(pairs))
    if limit:
        pairs = pairs[:limit]
    batch_size = max(1, min(batch_size, BATCH_SIZE))

    scope = ", ".join(launchpads) if launchpads else "all launchpads"
    print(f"[metadata] scope={scope} tokens={total} already={skipped}"
          f" missing={len(pairs)} batch={batch_size}"
          f" retry_missing={retry_missing}", flush=True)
    if list_missing:
        for lp, mint in pairs:
            print(f"{lp}\t{mint}", flush=True)
        return {"total": total, "already": skipped, "targeted": len(pairs),
                "fetched": 0, "matched": 0, "unmatched": 0, "stored": 0}
    if not pairs:
        print("[metadata] nothing to do: every token already has metadata",
              flush=True)
        return {"total": total, "already": skipped, "targeted": 0,
                "fetched": 0, "matched": 0, "unmatched": 0, "stored": 0}
    if dry_run:
        print(f"[metadata] dry-run: would fetch {len(pairs)} mint(s)", flush=True)
        return {"total": total, "already": skipped, "targeted": len(pairs),
                "fetched": 0, "matched": 0, "unmatched": 0, "stored": 0}

    fetched = matched = unmatched = stored = 0
    batches = (len(pairs) + batch_size - 1) // batch_size
    for idx, start in enumerate(range(0, len(pairs), batch_size), 1):
        chunk = pairs[start:start + batch_size]
        mints = [m for _, m in chunk]
        print(f"[metadata] batch {idx}/{batches}: {len(mints)} mint(s)", flush=True)
        try:
            found = fetch_metadata(client, mints)
        except Exception as exc:                       # Client already retried
            print(f"[metadata] batch {idx}/{batches} failed: {exc}", flush=True)
            continue

        fetched += len(mints)
        rows = []
        for lp, mint in chunk:
            meta = found.get(mint)
            name = meta.get("name") if meta else None
            symbol = meta.get("symbol") if meta else None
            ok = bool(meta and (name or symbol))
            if ok:
                matched += 1
                print(f"[metadata]   {mint} -> {name} ({symbol})", flush=True)
            else:
                unmatched += 1
                print(f"[metadata]   {mint} -> not found (stored unmatched)",
                      flush=True)
            rows.append({
                "launchpad": lp,
                "mint": mint,
                "name": name,
                "symbol": symbol,
                "image_url": meta.get("image_url") if meta else None,
                "matched": ok,
                "source": "coingecko",
            })
        with engine.begin() as conn:
            upsert(conn, t.token_meta, rows)
        stored += len(rows)

        done = min(start + batch_size, len(pairs))
        print(f"[metadata] {done}/{len(pairs)} fetched, matched {matched},"
              f" unmatched {unmatched}, stored {stored}", flush=True)
        if done < len(pairs) and delay:
            time.sleep(delay)

    return {"total": total, "already": skipped, "targeted": len(pairs),
            "fetched": fetched, "matched": matched, "unmatched": unmatched,
            "stored": stored}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Backfill token name/symbol for gecko_works series")
    ap.add_argument("--launchpad", action="append",
                    help="repeatable; only these launchpads (default: all)")
    ap.add_argument("--limit", type=int, default=0,
                    help="max mints this run (0 = all)")
    ap.add_argument("--batch-size", type=int, default=BATCH_SIZE,
                    help=f"mints per CoinGecko call (max {BATCH_SIZE})")
    ap.add_argument("--delay", type=float, default=0.3,
                    help="seconds between batches (default 0.3)")
    ap.add_argument("--retry-missing", action="store_true",
                    help="re-attempt rows stored with no name")
    ap.add_argument("--dry-run", action="store_true",
                    help="count only, no network/writes")
    ap.add_argument("--list-missing", action="store_true",
                    help="print missing mints and exit")
    ap.add_argument("--schema", default=None)
    ap.add_argument("--database-url", default=None)
    args = ap.parse_args(argv)

    engine, tables = open_db(args.database_url, args.schema)
    client = Client()
    summary = run(engine, tables, client, launchpads=args.launchpad,
                  limit=args.limit, batch_size=args.batch_size,
                  delay=args.delay, retry_missing=args.retry_missing,
                  dry_run=args.dry_run, list_missing=args.list_missing)
    print(f"[metadata] done: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
