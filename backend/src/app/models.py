"""SQLAlchemy ORM models.

Token, Pool, LiquiditySnapshot, Cohort, Finding.

Tracking unit is the *token*, mapped to all of its pools. A token that has
graduated (e.g. pump.fun -> Raydium) is not counted as dead.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, List

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    DateTime,
    Boolean,
    Index,
    func,
    JSON,
)
from .database import Base


class Token(Base):
    """One row per tracked token. Tracking unit = token (mapped to all pools)."""

    __tablename__ = "tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identity
    token_address = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=True)
    symbol = Column(String, nullable=True)

    # Launch
    launchpad = Column(String, nullable=False, index=True)  # origin launchpad / dex id
    launch_time = Column(DateTime(timezone=True), nullable=False, index=True)
    first_pool_address = Column(String, nullable=True)
    all_pool_addresses = Column(JSON, nullable=True, default=list)  # list[str]

    # Outcome
    graduated = Column(Boolean, nullable=False, default=False, index=True)

    # Survival flags at D1 / D7 / D30 (token = best pool)
    survived_1d = Column(Boolean, nullable=True, index=True)
    survived_7d = Column(Boolean, nullable=True, index=True)
    survived_30d = Column(Boolean, nullable=True, index=True)
    survival_1d_source = Column(String, nullable=True)  # measured | estimated
    survival_7d_source = Column(String, nullable=True)
    survival_30d_source = Column(String, nullable=True)

    # Liquidity timeline summary
    current_liquidity_usd = Column(Float, nullable=True)
    peak_liquidity_usd = Column(Float, nullable=True)
    drawdown_pct = Column(Float, nullable=True)

    # Lifecycle
    days_alive = Column(Integer, nullable=True)
    status = Column(String, nullable=True, index=True)  # alive | dead | pending | graduated

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def __repr__(self):  # pragma: no cover
        return f"<Token(token_address={self.token_address}, launchpad={self.launchpad})>"


class Pool(Base):
    """One row per discovered Solana liquidity pool."""

    __tablename__ = "pools"

    id = Column(Integer, primary_key=True, autoincrement=True)

    pool_address = Column(String, unique=True, index=True, nullable=False)
    token_address = Column(String, index=True, nullable=False)  # base token (mint)
    launchpad = Column(String, nullable=False, index=True)  # dex id

    pool_created_at = Column(DateTime(timezone=True), nullable=False, index=True)

    initial_reserve_usd = Column(Float, nullable=True)  # reserve at discovery (approx. launch)
    base_token_price_usd = Column(Float, nullable=True)
    quote_token_price_usd = Column(Float, nullable=True)
    sol_price_usd = Column(Float, nullable=True)  # SOL/USD at tracking time

    # Reconstructed reserve at checkpoints
    reserve_usd_1d = Column(Float, nullable=True)
    reserve_usd_7d = Column(Float, nullable=True)
    reserve_usd_30d = Column(Float, nullable=True)

    # 24h volume / tx count ending at each checkpoint (measured or estimated)
    h24_volume_usd_1d = Column(Float, nullable=True)
    h24_volume_usd_7d = Column(Float, nullable=True)
    h24_volume_usd_30d = Column(Float, nullable=True)
    h24_tx_count_1d = Column(Integer, nullable=True)
    h24_tx_count_7d = Column(Integer, nullable=True)
    h24_tx_count_30d = Column(Integer, nullable=True)

    # Current 24h trade count (buys + sells) from the megafilter
    h24_transactions_1d = Column(Integer, nullable=True)

    # Current spot price and price change windows (percent)
    price_change_1h = Column(Float, nullable=True)
    price_change_2h = Column(Float, nullable=True)
    price_change_6h = Column(Float, nullable=True)
    price_change_24h = Column(Float, nullable=True)

    # Survival flags at checkpoints
    survived_1d = Column(Boolean, nullable=True, index=True)
    survived_7d = Column(Boolean, nullable=True, index=True)
    survived_30d = Column(Boolean, nullable=True, index=True)
    survival_1d_source = Column(String, nullable=True)  # measured | estimated
    survival_7d_source = Column(String, nullable=True)
    survival_30d_source = Column(String, nullable=True)

    liquidity_threshold_usd = Column(Float, nullable=False, default=500)
    volume_threshold_usd = Column(Float, nullable=False, default=100)
    tx_count_threshold = Column(Integer, nullable=False, default=5)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # token and snapshots are accessed via manual queries (no FK constraints,
    # so discovery/upsert order never breaks).


class LiquiditySnapshot(Base):
    """Time-series reserve sample per pool (used by the dashboard for charts)."""

    __tablename__ = "liquidity_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)

    pool_address = Column(
        String,
        index=True,
        nullable=False,
    )
    timestamp = Column(DateTime(timezone=True), nullable=False, index=True)
    reserve_usd = Column(Float, nullable=False)
    source = Column(String, nullable=False)  # coingecko | helius
    label = Column(String, nullable=False, default="measured")  # measured | estimated

    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Cohort(Base):
    """Aggregated cohort: launchpad + launch week, with survival counts."""

    __tablename__ = "cohorts"

    id = Column(Integer, primary_key=True, autoincrement=True)

    launchpad = Column(String, nullable=False, index=True)
    launch_week = Column(String, nullable=False, index=True)  # ISO week "YYYY-Www"
    cohort_size = Column(Integer, nullable=False, default=0)

    survived_1d = Column(Integer, nullable=False, default=0)
    survived_7d = Column(Integer, nullable=False, default=0)
    survived_30d = Column(Integer, nullable=False, default=0)

    mature_1d = Column(Boolean, nullable=False, default=False)
    mature_7d = Column(Boolean, nullable=False, default=False)
    mature_30d = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("idx_cohorts_launchpad_week", "launchpad", "launch_week"),)


class Finding(Base):
    """One auto-written, rule-based finding (I1 - I3)."""

    __tablename__ = "findings"

    id = Column(Integer, primary_key=True, autoincrement=True)

    rule_name = Column(String, nullable=False, index=True)
    title = Column(String, nullable=False)
    description = Column(String, nullable=False)
    number = Column(Float, nullable=False)
    comparison = Column(String, nullable=False)
    sample_size = Column(Integer, nullable=False)
    severity = Column(String, nullable=False, default="info")  # info | warning | critical

    created_at = Column(DateTime(timezone=True), server_default=func.now())


__all__ = ["Token", "Pool", "LiquiditySnapshot", "Cohort", "Finding"]
