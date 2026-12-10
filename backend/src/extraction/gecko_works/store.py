"""Postgres storage for the gecko_works pipeline.

Writes into the ``extract`` schema by default (the schema the dashboard reads).
Set ``GECKO_SCHEMA=gecko`` (or ``--schema gecko``) to keep results isolated.
Tables ``runs``, ``tokens`` and ``series`` mirror ``helius_backfill/extract.py``;
``pools`` and ``snapshots`` hold the CoinGecko market data. OHLCV is not stored
(the UI fetches it per token on demand).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from sqlalchemy import (BigInteger, Boolean, Column, DateTime, Float, Integer,
                        Index, MetaData, String, Table, Text, create_engine,
                        func, inspect)

from .config import DATABASE_URL, PROGRESS_TABLE, SCHEMA


def progress_table_name(schema: Optional[str]) -> str:
    """Discovery-progress table for a schema.

    ``extract.discovery_progress`` already exists with a different shape, so
    writing into the ``extract`` schema uses a namespaced table by default.
    ``GECKO_PROGRESS_TABLE`` overrides this for any schema.
    """
    if PROGRESS_TABLE:
        return PROGRESS_TABLE
    if schema == "extract":
        return "gecko_discovery_progress"
    return "discovery_progress"


@dataclass
class Tables:
    meta: MetaData
    runs: Table
    discovery_progress: Table
    tokens: Table
    series: Table
    pools: Table
    snapshots: Table
    token_meta: Table


def build(schema: Optional[str]) -> Tables:
    meta = MetaData(schema=schema)

    runs = Table("runs", meta,
                 Column("launchpad", String, primary_key=True),
                 Column("run_ts", BigInteger, nullable=False))

    discovery_progress = Table(
        progress_table_name(schema), meta,
        Column("launchpad", String, primary_key=True),
        Column("window_start", BigInteger, primary_key=True),
        Column("pages", Integer),
        Column("pools_found", Integer),
        Column("done", Boolean),
    )

    pools = Table(
        "pools", meta,
        Column("pool_address", String, primary_key=True),
        Column("launchpad", String),
        Column("mint", String),
        Column("quote_mint", String),
        Column("dex", String),
        Column("name", Text),
        Column("created_ts", BigInteger),
        Column("reserve_usd", Float),
        Column("price_usd", Float),
        Column("volume_24h", Float),
        Column("updated_ts", BigInteger),
    )
    Index("ix_pools_launchpad", pools.c.launchpad)
    Index("ix_pools_mint", pools.c.mint)

    tokens = Table(
        "tokens", meta,
        Column("launchpad", String, primary_key=True),
        Column("mint", String, primary_key=True),
        Column("run_ts", BigInteger),
        Column("created_ts", BigInteger),
        Column("curve_account", String),
        Column("state_account", String),
        Column("protocol", String),
        Column("quote_mint", String),
        Column("curve_kind", String),
        Column("graduated", Boolean),
        Column("grad_ts", BigInteger),
        Column("pool", String),
        Column("pool_vault", String),
        Column("pool_kind", String),
        Column("pool_venue", String),
        Column("funded", Boolean),
        Column("peak_curve_sol", Float),
        Column("peak_pool_sol", Float),
        Column("sol_at_1h", Float),
        Column("last_trade_ts", BigInteger),
        Column("removed", Boolean),
        Column("status", String),
        Column("error", Text),
    )
    Index("ix_tokens_launchpad", tokens.c.launchpad)

    series = Table(
        "series", meta,
        Column("launchpad", String, primary_key=True),
        Column("mint", String, primary_key=True),
        Column("point_ts", BigInteger, primary_key=True),
        Column("age_seconds", BigInteger),
        Column("label", String),
        Column("is_checkpoint", Boolean),
        Column("stage", String),
        Column("sol_reserve", Float),
        Column("quote_reserve", Float),
        Column("token_reserve", Float),
        Column("quote_mint", String),
        Column("sol_usd", Float),
        Column("sol_price_usd", Float),
        Column("liquidity_usd", Float),
        Column("last_trade_ts", BigInteger),
        Column("active", Boolean),
        Column("quality", String),
    )
    Index("ix_series_mint", series.c.mint)

    snapshots = Table(
        "snapshots", meta,
        Column("pool_address", String, primary_key=True),
        Column("ts", BigInteger, primary_key=True),
        Column("reserve_usd", Float),
        Column("price_usd", Float),
        Column("volume_24h", Float),
    )

    token_meta = Table(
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

    return Tables(meta, runs, discovery_progress, tokens, series,
                  pools, snapshots, token_meta)


def open_db(url: Optional[str] = None, schema: Optional[str] = None):
    """Create the engine, schema and tables. Returns ``(engine, tables)``."""
    url = url or DATABASE_URL
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    engine = create_engine(url, echo=False)

    schema = schema if schema is not None else SCHEMA
    if engine.dialect.name != "postgresql":
        schema = None                   # SQLite has no user schemas
    elif schema:
        with engine.begin() as c:
            c.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        print(f"note: using Postgres schema '{schema}'", flush=True)
        print(f"note: discovery progress table "
              f"'{progress_table_name(schema)}'", flush=True)

    tables = build(schema)
    tables.meta.create_all(engine)

    # Add new columns to a compatible existing table (mirrors extract.py).
    found = inspect(engine)
    names = set(found.get_table_names(schema=schema))
    for table in (tables.tokens, tables.series, tables.pools,
                  tables.token_meta, tables.discovery_progress):
        if table.name not in names:
            continue
        existing = {c["name"] for c in found.get_columns(table.name, schema=schema)}
        for col in table.columns:
            if col.name in existing:
                continue
            ddl = f'ALTER TABLE {table.fullname} ADD COLUMN {col.name} ' \
                  f'{col.type.compile(engine.dialect)}'
            with engine.begin() as c:
                c.exec_driver_sql(ddl)
    return engine, tables


def upsert(conn, table: Table, rows: List[dict]) -> None:
    if not rows:
        return
    if conn.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    keys = [c.name for c in table.primary_key]
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        stmt = insert(table).values(chunk)
        update = {c: stmt.excluded[c] for c in chunk[0] if c not in keys}
        conn.execute(stmt.on_conflict_do_update(
            index_elements=keys, set_=update) if update else
            stmt.on_conflict_do_nothing(index_elements=keys))
