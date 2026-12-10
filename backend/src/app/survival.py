"""Survival computation: survived_1d / survived_7d / survived_30d flags.

Alive at day N = the token's best pool meets ALL of at day N:
  minimum liquidity  AND  24h volume  AND  24h transaction count.

Each checkpoint value carries a label:
  * measured  - read directly from CoinGecko at that point in time
  * estimated - derived from OHLCV / price behavior where no direct history
    exists (Helius reconstruction or current-reserve proxy).

Only mature cohorts are scored (every token in the cohort has reached day N).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from .config import (
    LIQUIDITY_THRESHOLD_USD,
    VOLUME_THRESHOLD_USD,
    TX_COUNT_THRESHOLD,
    DAYS_1,
    DAYS_7,
    DAYS_30,
)
from .db import compute_and_persist_survival, recompute_tokens, recompute_cohorts


CHECKPOINTS = (1, 7, 30)
DAY_FIELD = {1: DAYS_1, 7: DAYS_7, 30: DAYS_30}


def evaluate_survival(reserve_usd, threshold) -> bool:
    """Single-pool liquidity survival check (pure function, easy to unit-test)."""
    if reserve_usd is None:
        return False
    return reserve_usd > 0 and reserve_usd >= threshold


def pool_is_alive_at(
    pool,
    day: int,
    now: Optional[datetime] = None,
) -> tuple[Optional[bool], str]:
    """Whether a pool is alive at a checkpoint, with the value's label.

    Returns (alive, label). alive is None when the checkpoint data is missing
    (immature / not yet measured).
    """
    now = now or datetime.now(timezone.utc)
    reserve = getattr(pool, f"reserve_usd_{day}d", None)
    label = getattr(pool, f"survival_{day}d_source", None) or "estimated"

    if reserve is None:
        return None, label

    volume = getattr(pool, f"h24_volume_usd_{day}d", None) or 0
    tx_count = getattr(pool, f"h24_tx_count_{day}d", None) or 0

    alive = (
        reserve > 0
        and reserve >= pool.liquidity_threshold_usd
        and volume >= pool.volume_threshold_usd
        and tx_count >= pool.tx_count_threshold
    )
    return bool(alive), label


def token_reached_day(token, day: int, now: Optional[datetime] = None) -> bool:
    """True if the token's launch_time + day has already occurred."""
    now = now or datetime.now(timezone.utc)
    if not token.launch_time:
        return False
    return (token.launch_time + timedelta(days=day)) <= now


def run_survival(db=None) -> dict:
    """Recompute survival flags for all pools, then roll up to tokens +
    cohorts. Returns a small summary."""
    close_db = False
    if db is None:
        from .database import SessionLocal

        db = SessionLocal()
        close_db = True

    updated_pools = compute_and_persist_survival(db)
    updated_tokens = recompute_tokens(db)
    updated_cohorts = recompute_cohorts(db)

    if close_db:
        db.close()

    return {
        "updated_pools": updated_pools,
        "updated_tokens": updated_tokens,
        "updated_cohorts": updated_cohorts,
    }
