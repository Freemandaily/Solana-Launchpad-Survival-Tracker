"""Orchestration: CoinGecko discovery + Helius checkpoint series.

Example:
    python -m extraction.gecko_works --launchpad pump.fun --days 30 \
        --rediscover --pools-per-day 10 --series-per-day 10 --total-pools 100

OHLCV is intentionally not stored here; the UI fetches it per token on demand.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict

from sqlalchemy import select

from . import coingecko, helius
from .config import DAY, MAX_WINDOW_DAYS, WINDOW_DAYS
from .launchpads import LaunchpadConfig
from .prices import PriceBook
from .sampler import sample_token
from .store import Tables, upsert

try:                                                   # package import
    from ..helius_backfill.adapters import adapter_for
    from ..helius_backfill.registry import Launchpad
except ImportError:                                    # direct invocation
    from extraction.helius_backfill.adapters import adapter_for
    from extraction.helius_backfill.registry import Launchpad


def _registry_lp(cfg: LaunchpadConfig) -> Launchpad:
    return Launchpad(name=cfg.name, protocol=cfg.protocol, id_kind="program",
                     pool_usd_supported=cfg.pool_usd_supported)


def _discover(engine, t: Tables, client: coingecko.Client, cfg: LaunchpadConfig,
              run_ts: int, days: int, max_pages: int, max_pools: int,
              rediscover: bool = False, pools_per_day: int = 0) -> int:
    window_start = run_ts - days * DAY
    with engine.begin() as c:
        progress = c.execute(select(t.discovery_progress).where(
            t.discovery_progress.c.launchpad == cfg.name,
            t.discovery_progress.c.window_start == window_start,
        )).mappings().first()
    if progress and progress["done"] and not rediscover:
        print(f"[{cfg.name}] discovery cached ({progress['pools_found']} pools)", flush=True)
        return int(progress["pools_found"] or 0)

    with engine.begin() as c:
        existing = {r[0] for r in c.execute(
            select(t.tokens.c.mint).where(t.tokens.c.launchpad == cfg.name))}

    found, pages = 0, 0
    parts = []
    if max_pools:
        parts.append(f"max {max_pools} total")
    if pools_per_day:
        parts.append(f"max {pools_per_day}/day")
    target = ", ".join(parts) if parts else "all pools"
    print(f"[{cfg.name}] discovery start: {days}d window, {target}, oldest first",
          flush=True)

    def on_page(p: int, seen: int, high: float, total_hours: float) -> None:
        nonlocal pages
        pages = p
        age_hi = high / 24.0
        age_lo = max(0.0, high - 24) / 24.0
        print(f"[{cfg.name}] discover day {age_lo:4.1f}-{age_hi:4.1f}"
              f" page {p} ({seen} pools seen, {found} stored)", flush=True)

    for raw in client.iter_pools_oldest_first(
            cfg.dex, days, per_bucket_limit=pools_per_day, progress=on_page):
        fields = coingecko.pool_fields(raw)
        pool = fields.get("pool_address")
        mint = fields.get("mint")
        if not pool or not mint:
            continue
        found += 1
        with engine.begin() as c:
            upsert(c, t.pools, [{
                "pool_address": pool, "launchpad": cfg.name, "mint": mint,
                "quote_mint": fields.get("quote_mint"), "dex": fields.get("dex"),
                "name": fields.get("name"), "created_ts": fields.get("created_ts"),
                "reserve_usd": fields.get("reserve_usd"),
                "price_usd": fields.get("price_usd"),
                "volume_24h": fields.get("volume_24h"),
                "updated_ts": run_ts,
            }])
            upsert(c, t.snapshots, [{
                "pool_address": pool, "ts": run_ts,
                "reserve_usd": fields.get("reserve_usd"),
                "price_usd": fields.get("price_usd"),
                "volume_24h": fields.get("volume_24h"),
            }])
            if mint not in existing:
                existing.add(mint)
                upsert(c, t.tokens, [{
                    "launchpad": cfg.name, "mint": mint, "run_ts": run_ts,
                    "created_ts": fields.get("created_ts"),
                    "protocol": cfg.protocol or None,
                    "quote_mint": fields.get("quote_mint"),
                    "status": "pending" if cfg.protocol else "discovery_only",
                }])
        if max_pools and found >= max_pools:
            print(f"[{cfg.name}] overall pool cap reached ({found}/{max_pools})"
                  f" -> stopping discovery", flush=True)
            break
    with engine.begin() as c:
        upsert(c, t.discovery_progress, [{
            "launchpad": cfg.name, "window_start": window_start,
            "pages": pages, "pools_found": found, "done": True,
        }])
    print(f"[{cfg.name}] discovery done: {found} pools, {pages} pages", flush=True)
    return found


def _sample(engine, t: Tables, client: coingecko.Client, cfg: LaunchpadConfig,
            run_ts: int, days: int, workers: int, limit: int = 0,
            series_per_day: int = 0) -> Dict[str, int]:
    if not cfg.protocol:
        print(f"[{cfg.name}] no Helius adapter -> skipping checkpoints", flush=True)
        return {}
    adapter = adapter_for(_registry_lp(cfg))
    window_start = run_ts - days * DAY
    conds = [t.tokens.c.launchpad == cfg.name,
             t.tokens.c.status.in_(["pending", "error"])]
    if not getattr(adapter, "created_at_from_chain", False):
        # CoinGecko dates are only reliable for some launchpads. When the
        # adapter reads creation onchain, the stored date is a re-indexed
        # value and must not decide which tokens are sampled.
        conds += [
            (t.tokens.c.created_ts >= window_start) | (t.tokens.c.created_ts.is_(None)),
            (t.tokens.c.created_ts <= run_ts - DAY) | (t.tokens.c.created_ts.is_(None)),
        ]
    with engine.begin() as c:
        todo = [dict(r._mapping) for r in c.execute(select(t.tokens).where(*conds))]
    todo.sort(key=lambda r: r.get("created_ts") or 0)
    if series_per_day:
        per_day: Dict[int, int] = {}
        picked = []
        for row in todo:
            created = row.get("created_ts")
            day = int(created // DAY) if created is not None else -1
            if per_day.get(day, 0) >= series_per_day:
                continue
            per_day[day] = per_day.get(day, 0) + 1
            picked.append(row)
        todo = picked
    if limit:
        todo = todo[:limit]
    if not todo:
        print(f"[{cfg.name}] checkpoints: nothing to sample", flush=True)
        return {}

    cap = f", max {series_per_day}/day" if series_per_day else ""
    print(f"[{cfg.name}] checkpoints start: {len(todo)} tokens"
          f" ({cfg.protocol} adapter, {workers} workers{cap})", flush=True)
    prices = PriceBook(client, window_start, run_ts)
    rent_cache: Dict[int, float] = {}
    counts: Dict[str, int] = {}

    def one(row: dict):
        cfg_lp = cfg
        try:
            summary, series_rows, fields = sample_token(
                row["mint"], row.get("created_ts"), adapter, cfg_lp,
                run_ts, prices, rent_cache)
        except Exception as exc:
            summary, series_rows, fields = (
                {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:500]}, [], {})
        return row, summary, series_rows, fields

    done = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futures = [ex.submit(one, row) for row in todo]
        for fut in as_completed(futures):
            row, summary, series_rows, fields = fut.result()
            status = summary.get("status", "error")
            counts[status] = counts.get(status, 0) + 1
            base = {"launchpad": cfg.name, "mint": row["mint"], "run_ts": run_ts,
                    "protocol": cfg.protocol}
            base.update({k: v for k, v in fields.items() if v is not None})
            with engine.begin() as c:
                upsert(c, t.series, series_rows)
                upsert(c, t.tokens, [{**base, **summary}])
            done += 1
            if status == "error":
                print(f"[{cfg.name}] checkpoint error {row['mint'][:12]}... "
                      f"{summary.get('error')}", flush=True)
            if done % 10 == 0:
                print(f"[{cfg.name}] checkpoints {done}/{len(todo)} {counts}", flush=True)
    print(f"[{cfg.name}] checkpoints done: {done}/{len(todo)} {counts}", flush=True)
    return counts


def run_launchpad(engine, t: Tables, client: coingecko.Client,
                  cfg: LaunchpadConfig, days: int = WINDOW_DAYS,
                  workers: int = 4, max_pages: int = 1000, max_pools: int = 0,
                  skip_checkpoints: bool = False,
                  limit: int = 0, rediscover: bool = False,
                  pools_per_day: int = 0, series_per_day: int = 0) -> dict:
    started = time.time()
    days = max(1, min(days, MAX_WINDOW_DAYS))
    with engine.begin() as c:
        run_ts = c.execute(select(t.runs.c.run_ts).where(
            t.runs.c.launchpad == cfg.name)).scalar()
        if run_ts is None:
            run_ts = int(time.time())
            upsert(c, t.runs, [{"launchpad": cfg.name, "run_ts": run_ts}])
    print(f"=== {cfg.name} ({cfg.dex}, protocol={cfg.protocol or 'none'}) ===", flush=True)

    pools = _discover(engine, t, client, cfg, run_ts, days, max_pages, max_pools,
                      rediscover, pools_per_day)
    if skip_checkpoints:
        print(f"[{cfg.name}] checkpoints skipped (Helius not called)", flush=True)
        counts = {}
    else:
        print(f"[{cfg.name}] discovery complete -> starting checkpoints "
              f"(Helius series)", flush=True)
        counts = _sample(engine, t, client, cfg, run_ts, days, workers, limit,
                         series_per_day)

    report = {
        "launchpad": cfg.name, "dex": cfg.dex, "protocol": cfg.protocol,
        "run_ts": run_ts, "days": days, "pools": pools,
        "pools_per_day": pools_per_day, "series_per_day": series_per_day,
        "checkpoint_status": counts, "helius_calls": helius.CALLS["helius"],
        "hours": round((time.time() - started) / 3600, 3),
    }
    print(report, flush=True)
    return report
