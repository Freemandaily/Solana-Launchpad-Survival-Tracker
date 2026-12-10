"""
Launchpad liquidity extraction for the D7/D30 survival dashboard.

Discovery window: every token launched in the 200 days before `run_ts`.
Per-token tracking: only that token's first 30 days (D1/D7/D14/D30 checkpoints).
Graduation changes stage (curve -> pool), never the launch clock.

Protocols: pump.fun, Raydium LaunchLab (letsbonk / raydium-launchlab / stonkfun)
and Meteora DBC (meteora-dbc / believe). Blocked launchpads are refused.

  uv run extract.py --list
  uv run extract.py --launchpad pump.fun --days 2          # pilot
  uv run extract.py --all-ready --days 2                   # pilot all runnable
  uv run extract.py --launchpad pump.fun --days 200        # full window

  python extract.py --launchpad raydium-launchlab --days 200 --workers 8 --progress-every 500

Needs HELIUS_API_KEY, COINGECKO_API_KEY, DATABASE_URL in .env
Packages: requests sqlalchemy psycopg2-binary python-dotenv

UNVERIFIED: every protocol address/parser stays untrusted until the playbook's
Solscan card is completed. --verified-only refuses unverified launchpads.
Reruns reuse the saved run_ts, skip finished tokens and retry errors.
"""
from __future__ import annotations

import argparse
import base64
import bisect
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from dotenv import load_dotenv
from sqlalchemy import (BigInteger, Boolean, Column, Float, Integer, MetaData, String, Table, Text,
                        create_engine, inspect, select)

try:                                                   # package import
    from .adapters import adapter_for
    from .registry import BY_NAME, LAUNCHPADS, PROTOCOLS, WSOL, Launchpad, ready_launchpads, runnable
except ImportError:                                    # `uv run extract.py`
    from adapters import adapter_for
    from registry import BY_NAME, LAUNCHPADS, PROTOCOLS, WSOL, Launchpad, ready_launchpads, runnable

# One env file for the whole project: <repo>/.env (legacy backend paths kept
# as fallbacks). Existing environment variables always win. In the container
# there is no repo root; Docker injects the variables directly.
_HERE = Path(__file__).resolve()
_SRC = _HERE.parents[2]           # backend/src (or /app)
_ROOT = next((p for p in _HERE.parents if (p / "backend" / "src").is_dir()), None)
for _candidate in ([_ROOT / ".env"] if _ROOT else []) + [
        _SRC / ".env", _SRC / "app" / ".env"]:
    if _candidate.exists():
        load_dotenv(_candidate, override=False)

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg2://tombstone:tombstone@localhost:5432/tombstone"
)

DAY, WINDOW_DAYS, FUNDED_SOL, TRACK_DAYS = 86400, 200, 0.5, 30
DEFAULT_EXTRACT_SCHEMA = "extract"
# Hackathon scope: survival at D1/D7/D14/D30. No 200-day per-token series.
CHECKPOINTS = {"1d": DAY, "7d": 7 * DAY, "14d": 14 * DAY, "30d": 30 * DAY}

# CoinGecko ids for quote assets seen in launchpad configs. Unknown quote assets
# keep raw reserves but write quality="unsupported" and null USD (playbook rule).
QUOTE_COINS = {
    WSOL: "solana",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "usd-coin",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "tether",
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": "jupiter-exchange-solana",
}

CALLS = {"helius": 0, "coingecko": 0}
LOCK = threading.Lock()


def env(name):
    value = os.getenv(name)
    if not value:
        sys.exit(f"Missing {name} in environment or .env")
    return value


# ---------------- API access: a failure always raises, never returns empty ----------------
def request_json(kind, method, url, **kw):
    last = "no attempt"
    for attempt in range(6):
        with LOCK:
            CALLS[kind] += 1
        try:
            r = requests.request(method, url, timeout=60, **kw)
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}"
            elif r.status_code != 200:
                raise RuntimeError(f"{kind} HTTP {r.status_code}")   # never include the URL (it holds the key)
            else:
                j = r.json()
                if "error" not in j:
                    return j
                last = json.dumps(j["error"])[:200]
                if "429" not in last and "rate" not in last.lower():
                    raise RuntimeError(f"{kind}: {last}")
        except (requests.RequestException, ValueError) as e:
            last = type(e).__name__
        time.sleep(min(2 ** attempt, 30))
    raise RuntimeError(f"{kind} failed after retries: {last}")


def rpc(method, params):
    url = f"https://mainnet.helius-rpc.com/?api-key={env('HELIUS_API_KEY')}"
    j = request_json("helius", "POST", url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    return j["result"]


def tx_page(address, gte=None, lte=None, order="asc", limit=100, token=None):
    flt = {k: v for k, v in (("gte", gte), ("lte", lte)) if v is not None}
    opts = {"transactionDetails": "full", "sortOrder": order, "limit": limit, "encoding": "jsonParsed",
            "maxSupportedTransactionVersion": 1, "filters": {"blockTime": flt, "status": "succeeded"}}
    if token:
        opts["paginationToken"] = token
    res = rpc("getTransactionsForAddress", [address, opts])
    return res["data"], res.get("paginationToken")


def all_txs(address, gte=None, lte=None, progress=None):
    token, pages, seen = None, 0, 0
    while True:
        data, token = tx_page(address, gte, lte, "asc", 100, token)
        pages += 1
        seen += len(data)
        if progress:
            progress(pages, seen)
        yield from data
        if not token:
            return


# ---------------- Prices ----------------
class AssetPrices:
    """Hourly USD prices for one asset, fetched in <=80-day chunks."""

    def __init__(self, coin_id, t0, t1):
        points, start = set(), t0 - DAY
        while start < t1:
            end = min(start + 80 * DAY, t1)
            j = request_json("coingecko", "GET",
                             f"https://pro-api.coingecko.com/api/v3/coins/{coin_id}/market_chart/range",
                             params={"vs_currency": "usd", "from": min(start, end - 2 * DAY), "to": end},
                             headers={"x-cg-pro-api-key": env("COINGECKO_API_KEY")})
            points.update((p[0] / 1000, p[1]) for p in j["prices"])
            start = end
        self.points = sorted(points)
        self.times = [p[0] for p in self.points]

    def at(self, ts):
        if not self.points:
            raise RuntimeError("No price points returned")
        i = bisect.bisect_left(self.times, ts)
        near = min(self.points[max(i - 1, 0):i + 1], key=lambda p: abs(p[0] - ts))
        if abs(near[0] - ts) > 7200:
            raise RuntimeError(f"No price within 2h of {ts}")
        return near[1]


class PriceBook:
    def __init__(self, t0, t1):
        self.t0, self.t1, self.assets, self.lock = t0, t1, {}, threading.Lock()

    def usd(self, mint, ts):
        coin_id = QUOTE_COINS.get(mint)
        if not coin_id:
            return None                    # unsupported quote asset: keep raw reserve only
        with self.lock:
            asset = self.assets.get(mint)
            if asset is None:
                asset = AssetPrices(coin_id, self.t0, self.t1)
                self.assets[mint] = asset
        return asset.at(ts)


# ---------------- Grid ----------------
def build_grid(created, stop_ts, grad_ts=None):
    """Only the survival checkpoints within the token's first 30 days.

    Ages are measured from creation. D1/D7/D14/D30 are written only when reached;
    graduation is kept as a stage-change point but does not reset the clock.
    """
    grid = {}
    for label, a in CHECKPOINTS.items():
        t = created + a
        if t <= stop_ts:
            grid[t] = (label, True)
    if grad_ts and grad_ts <= stop_ts:
        grid[grad_ts] = ("graduation", False)
    return dict(sorted(grid.items()))


# ---------------- One token ----------------
def latest_tx(address, gte, lte, limit=1):
    """Newest transaction(s) on an account inside [gte, lte], newest first."""
    data, _ = tx_page(address, gte=gte, lte=lte, order="desc", limit=limit, token=None)
    return data


def batch_accounts(addresses, chunk=100):
    """Fetch many accounts at once (getMultipleAccounts, up to 100 per call)."""
    out = {}
    addrs = [a for a in dict.fromkeys(addresses) if a]
    for i in range(0, len(addrs), chunk):
        part = addrs[i:i + chunk]
        res = rpc("getMultipleAccounts", [part, {"encoding": "base64"}])
        for addr, val in zip(part, res.get("value") or []):
            out[addr] = val
    return out


def graduated_mints(adapter, todo):
    """Cheaply flag graduated tokens from their on-chain state accounts.

    `state_account` is the protocol state account saved at discovery (pump's
    bonding curve, LaunchLab's PoolState, DBC's VirtualPool). Legacy rows may
    only carry `curve_account`, which for pump is the same state account.
    """
    if not getattr(adapter, "can_batch_graduation", False):
        return set()

    def state_address(t):
        addr = t.get("state_account")
        if not addr and adapter.key == "pump":
            addr = t.get("curve")
        return addr

    accounts = batch_accounts([state_address(t) for t in todo if state_address(t)])
    out = set()
    for t in todo:
        val = accounts.get(state_address(t))
        if not val or not isinstance(val.get("data"), list):
            continue
        try:
            raw = base64.b64decode(val["data"][0])
        except Exception:
            continue
        if adapter.graduated_from_account(raw):
            out.add(t["mint"])
    return out


def process_token(tok, run_ts, prices, rent_sol, adapter, lp):
    """Sample reserve state at D1/D7/D14/D30 instead of replaying all history.

    Account balances only change in transactions, so the newest transaction at
    or before a checkpoint *is* the state at that checkpoint. One targeted
    descending query per checkpoint replaces the full transaction replay.
    """
    mint, created = tok["mint"], tok["created_ts"]
    # Track only this token's first 30 days, never its whole 200-day life.
    cutoff = min(created + TRACK_DAYS * DAY, run_ts)

    # Graduation is the terminal event of the curve, so probe its most recent
    # transactions rather than scanning forward.
    pool, grad_tx = None, None
    for tx in latest_tx(tok["curve"], created, cutoff, limit=10):
        found = adapter.find_graduation(tx, tok)
        if found:
            pool, grad_tx = found, tx
            pool["token_mint"] = mint
            break
    grad_ts = grad_tx["blockTime"] if grad_tx else None

    grid = build_grid(created, cutoff, grad_ts)
    states = {}   # point -> (stage, state, last_trade_ts)
    state, stage, prev_ts, last_trade = None, "curve", created, None

    def remember(s):
        nonlocal state, last_trade
        state = s
        if s.get("traded") and s.get("ts"):
            last_trade = s["ts"] if last_trade is None else max(last_trade, s["ts"])

    for t in sorted(grid):
        if pool and t >= grad_ts:
            if stage != "pool":
                # Crossing into the pool: seed from the migration tx itself.
                seed = adapter.pool_state(grad_tx, pool)
                if seed:
                    remember(seed)
                stage, prev_ts = "pool", grad_ts
            txs = latest_tx(adapter.pool_query_address(pool), prev_ts, t)
            for tx in txs:
                s = adapter.pool_state(tx, pool)
                if s:
                    remember(s)
                    break
        else:
            txs = latest_tx(tok["curve"], prev_ts, t)
            for tx in txs:
                s = adapter.curve_state(tx, tok, rent_sol)
                if s:
                    remember(s)
                    break
        if state is None:
            raise RuntimeError(f"No curve balance at {t}")
        states[t] = (stage, state, last_trade)
        prev_ts = t

    rows = []
    quote = tok["quote_mint"]
    for t, (label, is_ck) in grid.items():
        if t not in states:
            raise RuntimeError(f"No state for point {t}")
        stage, s, traded_at = states[t]
        # ``s["sol"]`` is the quote vault balance (only SOL when SOL-quoted).
        # Price it with the quote asset, then normalise to a SOL-equivalent so
        # ``sol_reserve`` is comparable across every quote asset.
        quote_reserve = s["sol"]
        quote_usd = prices.usd(quote, t)
        sol_price_usd = prices.usd(WSOL, t)
        sol_reserve = quote_reserve
        multiplier = 2 if stage == "pool" else 1
        liquidity_usd = (None if quote_usd is None
                         else quote_reserve * quote_usd * multiplier)
        rows.append({"launchpad": lp.name, "mint": mint, "point_ts": t, "age_seconds": t - created,
                     "label": label, "is_checkpoint": is_ck, "stage": stage,
                     "sol_reserve": sol_reserve, "quote_reserve": quote_reserve,
                     "token_reserve": s["tokens"], "quote_mint": quote, "sol_usd": quote_usd,
                     "sol_price_usd": sol_price_usd,
                     "liquidity_usd": liquidity_usd,
                     "last_trade_ts": traded_at,
                     "active": traded_at is not None and t - traded_at <= DAY,
                     "quality": "measured" if liquidity_usd is not None else "unsupported"})

    curve_sols = [r["sol_reserve"] for r in rows
                  if r["stage"] == "curve" and r["sol_reserve"] is not None]
    pool_sols = [r["sol_reserve"] for r in rows
                 if r["stage"] == "pool" and r["sol_reserve"] is not None]
    peak_curve = max(curve_sols) if curve_sols else 0.0
    peak_pool = max(pool_sols) if pool_sols else None        # from sampled points only
    stage_peak = peak_pool if pool else peak_curve
    # ``sol_reserve`` is in native quote units, so the 0.5-SOL funding test
    # uses the SOL-equivalent value (USD quote side / SOL price) instead.
    curve_sol_eq = [r["liquidity_usd"] / r["sol_price_usd"]
                    for r in rows
                    if r["stage"] == "curve"
                    and r["liquidity_usd"] is not None and r["sol_price_usd"]]
    funded = (max(curve_sol_eq) if curve_sol_eq else 0.0) >= FUNDED_SOL
    unsupported = quote not in QUOTE_COINS or not lp.pool_usd_supported
    status = ("unsupported" if unsupported else
              "graduated" if pool else "curve" if funded else "never_funded")
    summary = {"graduated": bool(pool), "grad_ts": grad_ts,
               "pool": pool["pool"] if pool else None,
               "pool_vault": pool["vault"] if pool else None,
               "pool_kind": pool["vault_kind"] if pool else None,
               "pool_venue": pool["venue"] if pool else None,
               "funded": funded, "peak_curve_sol": peak_curve, "peak_pool_sol": peak_pool,
               "sol_at_1h": None,
               "last_trade_ts": max((r["last_trade_ts"] for r in rows if r["last_trade_ts"]), default=None),
               "removed": bool(funded and stage_peak and rows and
                               rows[-1]["sol_reserve"] is not None and
                               rows[-1]["sol_reserve"] < 0.1 * stage_peak),
               "status": status, "error": None}
    return summary, rows


# ---------------- Storage ----------------
def _build_tables(schema=None):
    meta = MetaData(schema=schema)
    runs = Table("runs", meta, Column("launchpad", String, primary_key=True),
                 Column("run_ts", BigInteger, nullable=False))
    days_done = Table("days_done", meta, Column("launchpad", String, primary_key=True),
                      Column("day_start", BigInteger, primary_key=True), Column("created_count", Integer))
    discovery_progress = Table("discovery_progress", meta,
        Column("launchpad", String, primary_key=True), Column("day_start", BigInteger, primary_key=True),
        Column("next_token", Text), Column("pages", Integer), Column("txs_seen", BigInteger),
        Column("tokens_found", Integer), Column("done", Boolean))
    tokens = Table("tokens", meta,
        Column("launchpad", String, primary_key=True), Column("mint", String, primary_key=True),
        Column("run_ts", BigInteger), Column("created_ts", BigInteger), Column("curve_account", String),
        Column("state_account", String),
        Column("protocol", String), Column("quote_mint", String), Column("curve_kind", String),
        Column("graduated", Boolean), Column("grad_ts", BigInteger), Column("pool", String),
        Column("pool_vault", String), Column("pool_kind", String), Column("pool_venue", String),
        Column("funded", Boolean),
        Column("peak_curve_sol", Float), Column("peak_pool_sol", Float), Column("sol_at_1h", Float),
        Column("last_trade_ts", BigInteger), Column("removed", Boolean), Column("status", String),
        Column("error", Text))
    series = Table("series", meta,
        Column("launchpad", String, primary_key=True), Column("mint", String, primary_key=True),
        Column("point_ts", BigInteger, primary_key=True), Column("age_seconds", BigInteger),
        Column("label", String), Column("is_checkpoint", Boolean), Column("stage", String),
        Column("sol_reserve", Float), Column("quote_reserve", Float),
        Column("token_reserve", Float), Column("quote_mint", String),
        Column("sol_usd", Float), Column("sol_price_usd", Float),
        Column("liquidity_usd", Float), Column("last_trade_ts", BigInteger),
        Column("active", Boolean), Column("quality", String))
    return meta, runs, days_done, discovery_progress, tokens, series


meta, runs, days_done, discovery_progress, tokens, series = _build_tables()


def upsert(conn, table, rows):
    if not rows:
        return
    if conn.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    keys = [c.name for c in table.primary_key]
    for i in range(0, len(rows), 500):
        stmt = insert(table).values(rows[i:i + 500])
        update = {c: stmt.excluded[c] for c in rows[0] if c not in keys}
        conn.execute(stmt.on_conflict_do_update(index_elements=keys, set_=update) if update
                     else stmt.on_conflict_do_nothing(index_elements=keys))


def open_db(url):
    global meta, runs, days_done, discovery_progress, tokens, series
    engine = create_engine(url, echo=False)

    # Postgres: keep the existing `public` schema untouched and use a dedicated
    # schema for extraction. SQLite has no user schemas, so schema stays None.
    schema = None
    if engine.dialect.name == "postgresql":
        schema = os.getenv("EXTRACT_SCHEMA", DEFAULT_EXTRACT_SCHEMA).strip() or None
        if schema:
            with engine.begin() as c:
                c.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            print(f"note: using Postgres schema '{schema}' (public untouched)", flush=True)
    meta, runs, days_done, discovery_progress, tokens, series = _build_tables(schema)
    meta.create_all(engine)

    found = inspect(engine)
    names = set(found.get_table_names(schema=schema))
    for table in (tokens, series):
        if table.name not in names:
            continue
        expected = {c.name for c in table.primary_key}
        actual = set(found.get_pk_constraint(table.name, schema=schema).get("constrained_columns") or [])
        if actual != expected:
            # Incompatible legacy table (e.g. an `id` PK from another pipeline).
            # Keep its data, but move it aside so this pipeline can own the name.
            legacy = f"{table.name}_legacy_{int(time.time())}"
            with engine.begin() as c:
                c.exec_driver_sql(f'ALTER TABLE {table.fullname} RENAME TO {legacy}')
            table.create(engine)
            print(f"note: {table.fullname} had PK {sorted(actual)}; renamed to {legacy}", flush=True)
            continue
        # Add newly introduced columns to a compatible existing DB.
        existing = {c["name"] for c in found.get_columns(table.name, schema=schema)}
        for col in table.columns:
            if col.name in existing:
                continue
            ddl = f'ALTER TABLE {table.fullname} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'
            with engine.begin() as c:
                c.exec_driver_sql(ddl)
    return engine


# ---------------- Run ----------------
def run_launchpad(engine, lp: Launchpad, days: int, workers: int, progress_every: int = 500,
                  max_tokens: int = 0, max_discover: int = 0):
    adapter = adapter_for(lp)
    with engine.begin() as c:
        run_ts = c.execute(select(runs.c.run_ts).where(runs.c.launchpad == lp.name)).scalar()
        if run_ts is None:
            run_ts = int(time.time())
            upsert(c, runs, [{"launchpad": lp.name, "run_ts": run_ts}])
    window_start = run_ts - WINDOW_DAYS * DAY
    prices = PriceBook(window_start, run_ts)
    rent_cache = {}

    def rent_for(curve):
        info = rpc("getAccountInfo", [curve, {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}}])
        value = info.get("value")
        if not value or "space" not in value:
            raise RuntimeError("Cannot read curve account size for rent baseline")
        size = value["space"]
        if size not in rent_cache:
            rent_cache[size] = rpc("getMinimumBalanceForRentExemption", [size]) / 1e9
        return rent_cache[size]

    def one(tok):
        base = {"launchpad": lp.name, "mint": tok["mint"], "run_ts": run_ts,
                "created_ts": tok["created_ts"], "curve_account": tok["curve"],
                "state_account": tok.get("state_account"),
                "protocol": lp.protocol, "quote_mint": tok["quote_mint"],
                "curve_kind": tok["curve_kind"]}
        try:
            rent = rent_for(tok["curve"]) if tok["curve_kind"] == "native" else 0.0
            summary, rows = process_token(tok, run_ts, prices, rent, adapter, lp)
        except Exception as e:
            summary, rows = {"status": "error", "error": f"{type(e).__name__}: {e}"[:500]}, []
        with engine.begin() as c:
            upsert(c, series, rows)
            upsert(c, tokens, [{**base, **summary}])
        return summary["status"]

    started, counts = time.time(), {}
    for n in range(days):
        day_start = window_start + n * DAY
        day_end = min(day_start + DAY, run_ts + 1)
        # 1. List every creation of the day (all pages) and save them as pending.
        with engine.begin() as c:
            listed = c.execute(select(days_done.c.created_count).where(
                days_done.c.launchpad == lp.name, days_done.c.day_start == day_start)).scalar()
        if listed is None:
            # Resume page-by-page from the last committed cursor, if any.
            with engine.begin() as c:
                prog = c.execute(select(discovery_progress).where(
                    discovery_progress.c.launchpad == lp.name,
                    discovery_progress.c.day_start == day_start)).mappings().first()
            next_token = prog["next_token"] if prog else None
            pages = prog["pages"] if prog else 0
            txs_seen = prog["txs_seen"] if prog else 0
            tokens_found = prog["tokens_found"] if prog else 0
            if pages:
                print(f"[{lp.name}] day {n + 1}/{days}: resuming discovery at page "
                      f"{pages + 1} ({txs_seen} txs, {tokens_found} tokens)", flush=True)
            else:
                print(f"[{lp.name}] day {n + 1}/{days}: discovering "
                      f"{day_start}..{day_end - 1}", flush=True)
            address = adapter.discover_address(lp)
            while True:
                data, page_token = tx_page(address, gte=day_start, lte=day_end - 1,
                                           order="asc", limit=100, token=next_token)
                pages += 1
                txs_seen += len(data)
                page_tokens = {}
                for tx in data:
                    tok = adapter.parse_creation(tx)
                    if tok and adapter.accept(tx, lp):
                        page_tokens[tok["mint"]] = tok
                capped = False
                if max_discover and tokens_found + len(page_tokens) >= max_discover:
                    # Stop discovery at the daily cap; trim this page to fit.
                    remaining = max(max_discover - tokens_found, 0)
                    page_tokens = dict(list(page_tokens.items())[:remaining])
                    capped = True
                tokens_found += len(page_tokens)
                done = (not page_token) or capped
                # Commit this page's tokens and the cursor atomically, so an
                # interruption resumes from the next page on the following run.
                with engine.begin() as c:
                    upsert(c, tokens, [{"launchpad": lp.name, "mint": t["mint"], "run_ts": run_ts,
                                        "created_ts": t["created_ts"], "curve_account": t["curve"],
                                        "state_account": t.get("pool_account"),
                                        "protocol": lp.protocol, "quote_mint": t["quote_mint"],
                                        "curve_kind": t["curve_kind"], "status": "pending"}
                                       for t in page_tokens.values()])
                    upsert(c, discovery_progress, [{
                        "launchpad": lp.name, "day_start": day_start, "next_token": page_token,
                        "pages": pages, "txs_seen": txs_seen, "tokens_found": tokens_found,
                        "done": done}])
                    if done:
                        upsert(c, days_done, [{"launchpad": lp.name, "day_start": day_start,
                                               "created_count": tokens_found}])
                next_token = page_token
                if pages % 10 == 0 or done:
                    print(f"[{lp.name}] day {n + 1}/{days}: discovery page {pages}, "
                          f"{txs_seen} txs, {tokens_found} tokens", flush=True)
                if done:
                    suffix = f" (capped at {max_discover})" if capped else ""
                    print(f"[{lp.name}] day {n + 1}/{days}: discovered "
                          f"{tokens_found} tokens{suffix}", flush=True)
                    break
        else:
            print(f"[{lp.name}] day {n + 1}/{days}: discovery cached ({listed} tokens)", flush=True)
        # 2. Process what is pending or failed.
        with engine.begin() as c:
            todo = [{"mint": r.mint, "curve": r.curve_account, "state_account": r.state_account,
                     "created_ts": r.created_ts,
                     "quote_mint": r.quote_mint or WSOL, "curve_kind": r.curve_kind or "native"}
                    for r in c.execute(select(tokens).where(
                        tokens.c.launchpad == lp.name, tokens.c.created_ts >= day_start,
                        tokens.c.created_ts < day_end, tokens.c.created_ts <= run_ts - DAY,
                        tokens.c.status.in_(["pending", "error"])))]
        print(f"[{lp.name}] day {n + 1}/{days}: {len(todo)} tokens to process", flush=True)
        if max_tokens and todo:
            # Prefer graduated tokens; fill the rest with a deterministic sample
            # of the day. Tokens beyond the cap are deferred so reruns skip them.
            graduated = graduated_mints(adapter, todo)
            rng = random.Random(f"{lp.name}:{day_start}")
            grad_todo = [t for t in todo if t["mint"] in graduated]
            rest = [t for t in todo if t["mint"] not in graduated]
            rng.shuffle(grad_todo)
            rng.shuffle(rest)
            ordered = grad_todo + rest
            todo, deferred = ordered[:max_tokens], ordered[max_tokens:]
            if deferred:
                with engine.begin() as c:
                    for i in range(0, len(deferred), 500):
                        c.execute(tokens.update().where(
                            tokens.c.launchpad == lp.name,
                            tokens.c.mint.in_([t["mint"] for t in deferred[i:i + 500]])
                        ).values(status="skipped"))
            print(f"[{lp.name}] day {n + 1}/{days}: cap {max_tokens} "
                  f"(graduated {len(grad_todo)}, processing {len(todo)}, "
                  f"deferred {len(deferred)})", flush=True)
        day_started, done_day, day_counts = time.time(), 0, {}
        with ThreadPoolExecutor(workers) as ex:
            for status in ex.map(one, todo):
                counts[status] = counts.get(status, 0) + 1
                day_counts[status] = day_counts.get(status, 0) + 1
                done_day += 1
                if progress_every and done_day % progress_every == 0:
                    elapsed = max(time.time() - day_started, 1e-9)
                    rate = done_day / elapsed * 60
                    left = (len(todo) - done_day) / rate if rate else 0
                    print(f"[{lp.name}] day {n + 1}/{days}: {done_day}/{len(todo)} processed "
                          f"({rate:.0f}/min, ~{left:.0f} min left) {day_counts}", flush=True)
        if todo and (not progress_every or done_day % progress_every):
            print(f"[{lp.name}] day {n + 1}/{days}: done {done_day}/{len(todo)} "
                  f"in {(time.time() - day_started) / 60:.1f} min {day_counts}", flush=True)

    done = sum(counts.values())
    hours = (time.time() - started) / 3600
    report = {"launchpad": lp.name, "protocol": lp.protocol, "run_ts": run_ts, "days": days,
              "tokens_processed": done, "status_counts": counts,
              "error_share": round(counts.get("error", 0) / done, 4) if done else None,
              "api_calls": dict(CALLS), "hours": round(hours, 2)}
    if days < WINDOW_DAYS and done:
        f = WINDOW_DAYS / days
        report["projected_200_days"] = {"tokens": int(done * f), "helius_calls": int(CALLS["helius"] * f),
                                        "hours": round(hours * f, 1)}
    print(json.dumps(report, indent=2), flush=True)
    return report


def print_registry(allow_unverified: bool = True):
    for lp in LAUNCHPADS:
        ok, why = runnable(lp, allow_unverified)
        print(f"{lp.name:18} {lp.protocol:10} {lp.id_kind:16} "
              f"{'READY(pilot)' if ok else 'BLOCKED: ' + why}")


def select_launchpads(args) -> list[Launchpad]:
    if args.all_ready:
        names = [lp.name for lp in ready_launchpads(allow_unverified=not args.verified_only)]
    else:
        names = args.launchpad or ["pump.fun"]
    selected = []
    for name in names:
        lp = BY_NAME.get(name)
        if not lp:
            sys.exit(f"Unknown launchpad '{name}'. Use --list.")
        ok, why = runnable(lp, allow_unverified=not args.verified_only)
        if not ok:
            print(f"skip {lp.name}: {why}", file=sys.stderr)
            if not args.all_ready:
                sys.exit(2)
            continue
        selected.append(lp)
    if not selected:
        sys.exit("No runnable launchpads selected")
    return selected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--launchpad", action="append", help="repeatable, e.g. --launchpad pump.fun")
    ap.add_argument("--all-ready", action="store_true", help="pilot every runnable launchpad")
    ap.add_argument("--list", action="store_true", help="show registry status and exit")
    ap.add_argument("--days", type=int, default=2, help="days of the window (default 2 = pilot)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--progress-every", type=int, default=500,
                    help="log processing progress every N tokens (0 = only end of day)")
    ap.add_argument("--max-tokens-per-day", type=int, default=50,
                    help="process at most N tokens per day, graduated first "
                         "(0 = unlimited)")
    ap.add_argument("--max-discover-per-day", type=int, default=1000,
                    help="stop discovery after N tokens for a day, then process "
                         "(0 = unlimited)")
    ap.add_argument("--verified-only", action="store_true",
                    help="refuse launchpads without a completed Solscan card")
    ap.add_argument("--reset", action="store_true",
                    help="delete the selected launchpad(s) before running (fresh run_ts)")
    a = ap.parse_args()
    if a.list:
        print_registry(allow_unverified=not a.verified_only)
        return
    launchpads = select_launchpads(a)
    engine = open_db(DATABASE_URL or env("DATABASE_URL"))
    if a.reset:
        with engine.begin() as c:
            for lp in launchpads:
                for table in (series, tokens, discovery_progress, days_done, runs):
                    c.execute(table.delete().where(table.c.launchpad == lp.name))
                print(f"reset {lp.name}", flush=True)
    for lp in launchpads:
        print(f"=== {lp.name} ({lp.protocol}) ===", flush=True)
        run_launchpad(engine, lp, max(1, min(a.days, WINDOW_DAYS)), a.workers, a.progress_every,
                      a.max_tokens_per_day, a.max_discover_per_day)


if __name__ == "__main__":
    main()
