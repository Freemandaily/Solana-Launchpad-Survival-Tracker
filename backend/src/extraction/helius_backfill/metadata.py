"""Fetch token name/symbol metadata for every token in ``extract.series``.

CoinGecko Pro onchain endpoint (up to 30 addresses per request):
    GET /onchain/networks/solana/tokens/multi/{addr1,addr2,...}

Results are stored in ``<schema>.token_meta`` keyed by ``(launchpad, mint)``.
The script is idempotent / resumable:

* a row is written for every mint it attempts, including tokens CoinGecko does
  not know (``matched=false``), so a rerun never refetches the same mint;
* by default existing rows are skipped entirely;
* ``--retry-missing`` re-attempts only rows whose ``name`` is still NULL.

Usage (from backend/src/extraction, venv active):
    python metadata.py                     # fill all missing metadata
    python metadata.py --dry-run           # show how many mints would be fetched
    python metadata.py --launchpad pump.fun --limit 60
    python metadata.py --retry-missing     # retry previously unmatched tokens
    python metadata.py --list-missing      # print the missing mints only

Needs COINGECKO_API_KEY and DATABASE_URL in .env (same as extract.py).
"""

from __future__ import annotations

import argparse
import os
import time

from sqlalchemy import (Boolean, Column, DateTime, MetaData, String, Table, Text,
                        func, text)

try:                                                   # package import
    from . import extract as E
except ImportError:                                    # `python metadata.py`
    import extract as E

BATCH_SIZE = 30                                        # CoinGecko hard limit
COINGECKO_URL = "https://pro-api.coingecko.com/api/v3/onchain/networks/solana/tokens/multi/"


# ---------------------------------------------------------------------------
# Schema / storage
# ---------------------------------------------------------------------------

def resolve_schema(engine) -> str | None:
    """Same schema rule as extract.py: Postgres -> EXTRACT_SCHEMA, else None."""
    if engine.dialect.name != "postgresql":
        return None
    return os.getenv("EXTRACT_SCHEMA", E.DEFAULT_EXTRACT_SCHEMA).strip() or None


def build_meta_table(schema: str | None):
    meta = MetaData(schema=schema)
    table = Table(
        "token_meta", meta,
        Column("launchpad", String, primary_key=True),
        Column("mint", String, primary_key=True),
        Column("name", String),
        Column("symbol", String),
        Column("image_url", Text),
        Column("matched", Boolean),
        Column("source", String),
        Column("updated_at", DateTime, server_default=func.now()),
    )
    return meta, table


# ---------------------------------------------------------------------------
# CoinGecko
# ---------------------------------------------------------------------------

def fetch_metadata(mints: list[str]) -> dict[str, dict]:
    """Return {mint: {name, symbol, image_url}} for the given (<=30) mints."""
    url = COINGECKO_URL + ",".join(mints)
    payload = E.request_json(
        "coingecko", "GET", url,
        headers={"x-cg-pro-api-key": E.env("COINGECKO_API_KEY")},
    )
    out: dict[str, dict] = {}
    for entry in payload.get("data") or []:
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


# ---------------------------------------------------------------------------
# Target selection
# ---------------------------------------------------------------------------

def missing_pairs(engine, schema: str | None, launchpads: list[str] | None,
                  retry_missing: bool) -> list[tuple[str, str]]:
    qualified = f'"{schema}".' if schema else ""
    condition = "m.mint IS NULL"
    if retry_missing:
        condition = "(m.mint IS NULL OR m.name IS NULL)"
    sql = (
        f"SELECT DISTINCT s.launchpad, s.mint "
        f"FROM {qualified}series s "
        f"LEFT JOIN {qualified}token_meta m "
        f"  ON m.launchpad = s.launchpad AND m.mint = s.mint "
        f"WHERE {condition} "
        f"ORDER BY s.launchpad, s.mint"
    )
    with engine.connect() as conn:
        rows = [(r[0], r[1]) for r in conn.execute(text(sql))]
    if launchpads:
        wanted = set(launchpads)
        rows = [r for r in rows if r[0] in wanted]
    return rows


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(engine, schema: str | None, table, args) -> dict:
    pairs = missing_pairs(engine, schema, args.launchpad, args.retry_missing)
    if args.limit:
        pairs = pairs[:args.limit]

    print(f"schema={schema or 'default'}  missing={len(pairs)}  "
          f"batch={args.batch_size}  retry_missing={args.retry_missing}", flush=True)
    if args.list_missing:
        for lp, mint in pairs:
            print(f"{lp}\t{mint}")
        return {"targeted": len(pairs), "fetched": 0, "matched": 0, "stored": 0}
    if args.dry_run or not pairs:
        return {"targeted": len(pairs), "fetched": 0, "matched": 0, "stored": 0}

    fetched = matched = stored = 0
    for start in range(0, len(pairs), args.batch_size):
        chunk = pairs[start:start + args.batch_size]
        mints = [m for _, m in chunk]
        try:
            found = fetch_metadata(mints)
        except Exception as exc:                       # request_json already retried
            print(f"batch {start // args.batch_size + 1} failed: {exc}", flush=True)
            continue

        fetched += len(mints)
        rows = []
        for lp, mint in chunk:
            meta = found.get(mint)
            rows.append({
                "launchpad": lp,
                "mint": mint,
                "name": meta.get("name") if meta else None,
                "symbol": meta.get("symbol") if meta else None,
                "image_url": meta.get("image_url") if meta else None,
                "matched": bool(meta and (meta.get("name") or meta.get("symbol"))),
                "source": "coingecko",
            })
        matched += sum(1 for r in rows if r["matched"])
        with engine.begin() as conn:
            E.upsert(conn, table, rows)
        stored += len(rows)

        done = min(start + args.batch_size, len(pairs))
        print(f"{done}/{len(pairs)} fetched, matched {matched}, stored {stored}", flush=True)
        if done < len(pairs) and args.delay:
            time.sleep(args.delay)

    return {"targeted": len(pairs), "fetched": fetched, "matched": matched, "stored": stored}


def main():
    ap = argparse.ArgumentParser(description="Backfill name/symbol for extract.series tokens")
    ap.add_argument("--launchpad", action="append",
                    help="repeatable; only fetch these launchpads (default: all)")
    ap.add_argument("--limit", type=int, default=0, help="max mints this run (0 = all)")
    ap.add_argument("--batch-size", type=int, default=BATCH_SIZE,
                    help=f"mints per CoinGecko call (max {BATCH_SIZE})")
    ap.add_argument("--delay", type=float, default=0.3,
                    help="seconds between batches (default 0.3)")
    ap.add_argument("--retry-missing", action="store_true",
                    help="re-attempt rows that were stored with no name")
    ap.add_argument("--dry-run", action="store_true", help="count only, no network/writes")
    ap.add_argument("--list-missing", action="store_true", help="print missing mints and exit")
    args = ap.parse_args()
    args.batch_size = max(1, min(args.batch_size, BATCH_SIZE))

    engine = E.open_db(E.DATABASE_URL or E.env("DATABASE_URL"))
    schema = resolve_schema(engine)
    meta, token_meta = build_meta_table(schema)
    meta.create_all(engine)

    summary = run(engine, schema, token_meta, args)
    print(f"done: {summary}", flush=True)


if __name__ == "__main__":
    main()
