"""Server-side export of the ``extract`` schema.

Every dataset is computed from the same read-only tables the API serves, so
exports never invent values and never depend on what the browser happened to
load. Rows are streamed (CSV/JSON) so large tables such as the discovery
funnel do not have to be materialised in memory.

Datasets
--------
tokens      one row per measured token with Day 1/7/14/30 outcomes
series      long checkpoint series (one row per token x label)
launchpads  launchpad-level survival summary
discovery   every discovered mint with its pipeline status
meta        token name/symbol/logo metadata
"""

from __future__ import annotations

import csv
import io
import json
import time
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from sqlalchemy import text

from .config import LIQUIDITY_THRESHOLD_USD
from .database import engine
from .extract_db import DAY, _iso, _iso_dt, _schema, fetch_survival_stats

# ---------------------------------------------------------------------------
# Dataset registry
# ---------------------------------------------------------------------------

TOKENS_COLUMNS = [
    "launchpad", "mint", "name", "symbol", "created_ts", "created_iso",
    "graduated", "grad_ts", "grad_iso", "status", "max_checkpoint_liquidity_usd",
    "sol_reserve_1d", "liquidity_usd_1d", "survived_1d",
    "sol_reserve_7d", "liquidity_usd_7d", "survived_7d",
    "sol_reserve_14d", "liquidity_usd_14d", "survived_14d",
    "sol_reserve_30d", "liquidity_usd_30d", "survived_30d",
    "quality", "threshold_usd",
]

SERIES_COLUMNS = [
    "launchpad", "mint", "name", "symbol", "label", "point_ts", "point_iso",
    "age_seconds", "age_days", "is_checkpoint", "stage", "sol_reserve",
    "quote_reserve", "token_reserve", "quote_mint", "sol_usd", "sol_price_usd",
    "liquidity_usd", "last_trade_ts", "last_trade_iso", "active", "quality",
]

LAUNCHPAD_COLUMNS = [
    "launchpad", "pools_launched", "tracked_tokens", "launched_24h",
    "graduated_24h",
    "measured_1d", "survived_1d", "survival_1d_pct",
    "measured_7d", "survived_7d", "survival_7d_pct",
    "measured_14d", "survived_14d", "survival_14d_pct",
    "measured_30d", "survived_30d", "survival_30d_pct",
    "pending_30d", "median_liquidity_30d", "grade", "threshold_usd",
]

DISCOVERY_COLUMNS = [
    "launchpad", "mint", "created_ts", "created_iso", "status", "funded",
    "graduated", "grad_ts", "removed", "error",
]

META_COLUMNS = [
    "launchpad", "mint", "name", "symbol", "image_url", "matched", "source",
    "updated_at",
]

DATASETS: dict[str, dict[str, Any]] = {
    "tokens": {
        "name": "Token survival snapshot",
        "description": (
            "One row per measured token with Day 1, 7, 14 and 30 liquidity, "
            "survival flags and derived status."
        ),
        "source": "extract.series (quality='measured') + extract.tokens + extract.token_meta",
        "columns": TOKENS_COLUMNS,
        "filters": ["launchpad"],
        "file": "tokens",
    },
    "series": {
        "name": "Checkpoint series (long format)",
        "description": (
            "One row per token and checkpoint label, including graduation. "
            "This is the ground truth behind the survival numbers."
        ),
        "source": "extract.series + extract.token_meta",
        "columns": SERIES_COLUMNS,
        "filters": ["launchpad", "label", "quality"],
        "file": "series",
    },
    "launchpads": {
        "name": "Launchpad summary",
        "description": (
            "Per-launchpad totals and survival percentages for every "
            "checkpoint, using the same measured population as the API."
        ),
        "source": "extract.series (quality='measured') + extract.tokens",
        "columns": LAUNCHPAD_COLUMNS,
        "filters": ["launchpad"],
        "file": "launchpads",
    },
    "discovery": {
        "name": "Discovery funnel",
        "description": (
            "Every discovered mint and its pipeline status. skipped and "
            "pending rows are not dead tokens; they were never measured."
        ),
        "source": "extract.tokens",
        "columns": DISCOVERY_COLUMNS,
        "filters": ["launchpad", "status"],
        "file": "discovery",
    },
    "meta": {
        "name": "Token metadata",
        "description": (
            "Name, symbol, logo URL and match source for discovered mints."
        ),
        "source": "extract.token_meta",
        "columns": META_COLUMNS,
        "filters": ["launchpad"],
        "file": "token-meta",
    },
}

QUALITIES = {"measured", "unsupported", "all"}
LABELS = {"1d", "7d", "14d", "30d", "graduation"}
STATUSES = {
    "skipped", "never_funded", "graduated", "unsupported", "pending", "curve",
    "error", "alive", "dead", "fading",
}


class ExportFilterError(ValueError):
    """Raised when a caller supplies an unsupported filter value."""


class ParquetUnavailable(RuntimeError):
    """Raised when pyarrow is not installed in the runtime."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _value(v: Any) -> Any:
    """Normalise a value for CSV/JSON output."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _value(v) for k, v in row.items()}


def _parquet_value(v: Any) -> Any:
    """Keep native booleans for Parquet; normalise datetimes only."""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _filter_clause(
    alias: str,
    filters: dict[str, Optional[str]],
    *,
    launchpad_col: str = "launchpad",
) -> tuple[str, dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    lp = filters.get("launchpad")
    if lp:
        clauses.append(f"{alias}{launchpad_col} = :launchpad")
        params["launchpad"] = lp
    status = filters.get("status")
    if status:
        clauses.append(f"{alias}status = :status")
        params["status"] = status
    quality = filters.get("quality")
    if quality and quality != "all":
        clauses.append(f"{alias}quality = :quality")
        params["quality"] = quality
    label = filters.get("label")
    if label:
        clauses.append(f"{alias}label = :label")
        params["label"] = label
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def _validate_filters(filters: dict[str, Optional[str]]) -> None:
    quality = filters.get("quality")
    if quality and quality not in QUALITIES:
        raise ExportFilterError("quality must be one of measured, unsupported, all")
    label = filters.get("label")
    if label and label not in LABELS:
        raise ExportFilterError("label must be one of 1d, 7d, 14d, 30d, graduation")
    status = filters.get("status")
    if status and status not in STATUSES:
        raise ExportFilterError("unsupported status filter")


def validate_filters(dataset: str, filters: dict[str, Optional[str]]) -> None:
    """Public validation used by the API route."""
    if dataset not in DATASETS:
        raise ExportFilterError(f"unknown dataset '{dataset}'")
    allowed = set(DATASETS[dataset]["filters"])
    for key, value in filters.items():
        if value and key not in allowed:
            raise ExportFilterError(f"dataset '{dataset}' does not accept filter '{key}'")
    _validate_filters(filters)


def _dataset_where(dataset: str, filters: dict[str, Optional[str]]) -> tuple[str, dict[str, Any]]:
    _validate_filters(filters)
    if dataset == "series":
        where, params = _filter_clause("s.", filters)
        # Default to measured rows; the API only scores measured checkpoints.
        if not filters.get("quality"):
            where = where + (" AND" if where else " WHERE") + " s.quality = 'measured'"
        return where, params
    if dataset == "tokens":
        return _filter_clause("s.", filters)
    return _filter_clause("", filters)


# ---------------------------------------------------------------------------
# Row generators
# ---------------------------------------------------------------------------

def _iter_tokens(filters: dict[str, Optional[str]]) -> Iterator[dict[str, Any]]:
    schema = _schema()
    where, params = _dataset_where("tokens", filters)
    if where:
        where += " AND s.quality = 'measured'"
    else:
        where = " WHERE s.quality = 'measured'"
    sql = f"""
SELECT s.launchpad,
       s.mint,
       m.name,
       m.symbol,
       t.created_ts,
       t.graduated,
       t.grad_ts,
       MAX(CASE WHEN s.label = '1d' THEN s.sol_reserve END) AS sol_1d,
       MAX(CASE WHEN s.label = '1d' THEN s.liquidity_usd END) AS liq_1d,
       MAX(CASE WHEN s.label = '7d' THEN s.sol_reserve END) AS sol_7d,
       MAX(CASE WHEN s.label = '7d' THEN s.liquidity_usd END) AS liq_7d,
       MAX(CASE WHEN s.label = '14d' THEN s.sol_reserve END) AS sol_14d,
       MAX(CASE WHEN s.label = '14d' THEN s.liquidity_usd END) AS liq_14d,
       MAX(CASE WHEN s.label = '30d' THEN s.sol_reserve END) AS sol_30d,
       MAX(CASE WHEN s.label = '30d' THEN s.liquidity_usd END) AS liq_30d
FROM {schema}.series s
LEFT JOIN {schema}.tokens t
  ON t.launchpad = s.launchpad AND t.mint = s.mint
LEFT JOIN {schema}.token_meta m
  ON m.launchpad = s.launchpad AND m.mint = s.mint
{where}
GROUP BY s.launchpad, s.mint, m.name, m.symbol,
         t.created_ts, t.graduated, t.grad_ts
ORDER BY s.launchpad, liq_7d DESC NULLS LAST
"""
    threshold = float(LIQUIDITY_THRESHOLD_USD)
    now = int(time.time())
    with engine.connect() as conn:
        result = conn.execution_options(stream_results=True).execute(text(sql), params)
        for raw in result.mappings():
            r = dict(raw)
            created = r["created_ts"]
            liq = {d: r[f"liq_{d}d"] for d in (1, 7, 14, 30)}

            def reached(day: int) -> bool:
                return created is not None and int(created) + day * DAY <= now

            def survived(day: int) -> Optional[bool]:
                v = liq[day]
                if not reached(day) or v is None:
                    return None
                return bool(float(v) >= threshold)

            if r["graduated"]:
                status = "graduated"
            elif not reached(30):
                status = "pending"
            elif liq[30] is None:
                status = "pending"
            elif float(liq[30]) >= threshold:
                status = "alive"
            else:
                status = "dead"

            peaks = [float(v) for v in liq.values() if v is not None]
            yield {
                "launchpad": r["launchpad"],
                "mint": r["mint"],
                "name": r["name"],
                "symbol": r["symbol"],
                "created_ts": created,
                "created_iso": _iso(created),
                "graduated": bool(r["graduated"]) if r["graduated"] is not None else None,
                "grad_ts": r["grad_ts"],
                "grad_iso": _iso(r["grad_ts"]),
                "status": status,
                "max_checkpoint_liquidity_usd": round(max(peaks), 6) if peaks else None,
                "sol_reserve_1d": r["sol_1d"],
                "liquidity_usd_1d": liq[1],
                "survived_1d": survived(1),
                "sol_reserve_7d": r["sol_7d"],
                "liquidity_usd_7d": liq[7],
                "survived_7d": survived(7),
                "sol_reserve_14d": r["sol_14d"],
                "liquidity_usd_14d": liq[14],
                "survived_14d": survived(14),
                "sol_reserve_30d": r["sol_30d"],
                "liquidity_usd_30d": liq[30],
                "survived_30d": survived(30),
                "quality": "measured",
                "threshold_usd": threshold,
            }


def _iter_series(filters: dict[str, Optional[str]]) -> Iterator[dict[str, Any]]:
    schema = _schema()
    where, params = _dataset_where("series", filters)
    sql = f"""
SELECT s.launchpad,
       s.mint,
       m.name,
       m.symbol,
       s.label,
       s.point_ts,
       s.age_seconds,
       s.is_checkpoint,
       s.stage,
       s.sol_reserve,
       s.token_reserve,
       s.quote_mint,
       s.sol_usd,
       s.liquidity_usd,
       s.last_trade_ts,
       s.active,
       s.quality
FROM {schema}.series s
LEFT JOIN {schema}.token_meta m
  ON m.launchpad = s.launchpad AND m.mint = s.mint
{where}
ORDER BY s.launchpad, s.point_ts, s.mint
"""
    with engine.connect() as conn:
        result = conn.execution_options(stream_results=True).execute(text(sql), params)
        for raw in result.mappings():
            r = dict(raw)
            age = r.get("age_seconds")
            yield {
                "launchpad": r["launchpad"],
                "mint": r["mint"],
                "name": r.get("name"),
                "symbol": r.get("symbol"),
                "label": r.get("label"),
                "point_ts": r.get("point_ts"),
                "point_iso": _iso(r.get("point_ts")),
                "age_seconds": age,
                "age_days": round(age / DAY, 4) if age is not None else None,
                "is_checkpoint": r.get("is_checkpoint"),
                "stage": r.get("stage"),
                "sol_reserve": r.get("sol_reserve"),
                "quote_reserve": r.get("quote_reserve"),
                "token_reserve": r.get("token_reserve"),
                "quote_mint": r.get("quote_mint"),
                "sol_usd": r.get("sol_usd"),
                "sol_price_usd": r.get("sol_price_usd"),
                "liquidity_usd": r.get("liquidity_usd"),
                "last_trade_ts": r.get("last_trade_ts"),
                "last_trade_iso": _iso(r.get("last_trade_ts")),
                "active": r.get("active"),
                "quality": r.get("quality"),
            }


def _iter_launchpads(filters: dict[str, Optional[str]]) -> Iterator[dict[str, Any]]:
    lp = filters.get("launchpad")
    for row in fetch_survival_stats():
        if lp and row["launchpad"] != lp:
            continue
        cp = row.get("liquidity_checkpoints") or {}
        out: dict[str, Any] = {
            "launchpad": row["launchpad"],
            "pools_launched": row.get("pools_launched"),
            "tracked_tokens": row.get("token_count"),
            "launched_24h": row.get("launched_24h"),
            "graduated_24h": row.get("graduated_24h"),
            "pending_30d": row.get("pending_30d"),
            "median_liquidity_30d": row.get("median_liquidity_30d"),
            "grade": row.get("grade"),
            "threshold_usd": row.get("threshold_usd"),
        }
        for day in (1, 7, 14, 30):
            summary = cp.get(day) or {}
            out[f"measured_{day}d"] = summary.get("measured")
            out[f"survived_{day}d"] = summary.get("survived")
            out[f"survival_{day}d_pct"] = summary.get("alive_pct")
        yield out


def _iter_discovery(filters: dict[str, Optional[str]]) -> Iterator[dict[str, Any]]:
    schema = _schema()
    where, params = _filter_clause("", filters)
    sql = f"""
SELECT launchpad, mint, created_ts, status, funded, graduated, grad_ts,
       removed, error
FROM {schema}.tokens
{where}
ORDER BY launchpad, created_ts DESC NULLS LAST
"""
    with engine.connect() as conn:
        result = conn.execution_options(stream_results=True).execute(text(sql), params)
        for raw in result.mappings():
            r = dict(raw)
            yield {
                "launchpad": r["launchpad"],
                "mint": r["mint"],
                "created_ts": r.get("created_ts"),
                "created_iso": _iso(r.get("created_ts")),
                "status": r.get("status"),
                "funded": r.get("funded"),
                "graduated": r.get("graduated"),
                "grad_ts": r.get("grad_ts"),
                "removed": r.get("removed"),
                "error": r.get("error"),
            }


def _iter_meta(filters: dict[str, Optional[str]]) -> Iterator[dict[str, Any]]:
    schema = _schema()
    where, params = _filter_clause("", filters)
    sql = f"""
SELECT launchpad, mint, name, symbol, image_url, matched, source, updated_at
FROM {schema}.token_meta
{where}
ORDER BY launchpad, symbol NULLS LAST
"""
    with engine.connect() as conn:
        result = conn.execution_options(stream_results=True).execute(text(sql), params)
        for raw in result.mappings():
            r = dict(raw)
            yield {
                "launchpad": r["launchpad"],
                "mint": r["mint"],
                "name": r.get("name"),
                "symbol": r.get("symbol"),
                "image_url": r.get("image_url"),
                "matched": r.get("matched"),
                "source": r.get("source"),
                "updated_at": _iso_dt(r.get("updated_at")),
            }


_ITERATORS = {
    "tokens": _iter_tokens,
    "series": _iter_series,
    "launchpads": _iter_launchpads,
    "discovery": _iter_discovery,
    "meta": _iter_meta,
}


def iter_rows(dataset: str, filters: dict[str, Optional[str]]) -> Iterator[dict[str, Any]]:
    if dataset not in DATASETS:
        raise KeyError(dataset)
    return _ITERATORS[dataset](filters)


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def _count(sql: str, params: Optional[dict[str, Any]] = None) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql), params or {}).scalar() or 0)


def manifest() -> dict[str, Any]:
    schema = _schema()
    asof = None
    launchpads: list[str] = []
    with engine.connect() as conn:
        row = conn.execute(
            text(f"SELECT MAX(point_ts) FROM {schema}.series WHERE quality = 'measured'")
        ).first()
        if row:
            asof = _iso(row[0])
        launchpads = [
            r[0]
            for r in conn.execute(
                text(
                    f"SELECT DISTINCT launchpad FROM {schema}.series "
                    "WHERE quality = 'measured' ORDER BY launchpad"
                )
            )
        ]

    counts = {
        "tokens": _count(
            f"SELECT COUNT(*) FROM (SELECT launchpad, mint FROM {schema}.series "
            "WHERE quality = 'measured' GROUP BY launchpad, mint) x"
        ),
        "series": _count(
            f"SELECT COUNT(*) FROM {schema}.series WHERE quality = 'measured'"
        ),
        "launchpads": len(launchpads),
        "discovery": _count(f"SELECT COUNT(*) FROM {schema}.tokens"),
        "meta": _count(f"SELECT COUNT(*) FROM {schema}.token_meta"),
    }

    datasets = []
    for key, spec in DATASETS.items():
        datasets.append({
            "key": key,
            "name": spec["name"],
            "description": spec["description"],
            "source": spec["source"],
            "columns": spec["columns"],
            "column_count": len(spec["columns"]),
            "rows": counts.get(key, 0),
            "filters": spec["filters"],
            "file": spec["file"],
        })

    return {
        "asof": asof,
        "generated_at": _now_iso(),
        "threshold_usd": float(LIQUIDITY_THRESHOLD_USD),
        "launchpads": launchpads,
        "datasets": datasets,
        "notes": [
            "Only 5,951 of 158,045 discovered mints have measured liquidity; "
            "skipped and pending tokens are not dead.",
            "Market fields (price, market cap, 24h volume/trades) are live "
            "CoinGecko data and are not stored in extract.",
            "Exports must carry CoinGecko attribution.",
        ],
    }


# ---------------------------------------------------------------------------
# Streams
# ---------------------------------------------------------------------------

def _banner(dataset: str, filters: dict[str, Optional[str]]) -> str:
    spec = DATASETS[dataset]
    lines = [
        "# Tombstone data export",
        f"# dataset: {dataset}",
        f"# source: {spec['source']}",
        f"# generated_at: {_now_iso()}",
        f"# threshold_usd: {float(LIQUIDITY_THRESHOLD_USD)}",
    ]
    active = {k: v for k, v in filters.items() if v}
    if active:
        lines.append("# filters: " + ", ".join(f"{k}={v}" for k, v in active.items()))
    lines.append("# Data: CoinGecko API")
    return "\n".join(lines) + "\n"


def stream_csv(dataset: str, filters: dict[str, Optional[str]]) -> Iterator[str]:
    spec = DATASETS[dataset]
    columns = spec["columns"]
    yield _banner(dataset, filters)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    pending = 0
    for row in iter_rows(dataset, filters):
        writer.writerow([_value(row.get(c)) for c in columns])
        pending += 1
        if pending >= 1000:
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)
            pending = 0
    if pending:
        yield buf.getvalue()


def stream_json(dataset: str, filters: dict[str, Optional[str]]) -> Iterator[str]:
    spec = DATASETS[dataset]
    meta = {
        "dataset": dataset,
        "source": spec["source"],
        "generated_at": _now_iso(),
        "threshold_usd": float(LIQUIDITY_THRESHOLD_USD),
        "filters": {k: v for k, v in filters.items() if v},
    }
    yield json.dumps(meta)[:-1] + ',"rows":['
    parts: list[str] = []
    count = 0
    for row in iter_rows(dataset, filters):
        parts.append(("" if count == 0 else ",") + json.dumps(_jsonable(row), default=str))
        count += 1
        if len(parts) >= 1000:
            yield "".join(parts)
            parts = []
    if parts:
        yield "".join(parts)
    yield '],"count":' + str(count) + "}"


def parquet_bytes(dataset: str, filters: dict[str, Optional[str]]) -> bytes:
    """Serialise a dataset to Parquet using pyarrow.

    Parquet needs a complete schema, so this materialises the filtered rows
    (all datasets are modest in size). Raises ``ParquetUnavailable`` when
    pyarrow is not installed.
    """
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:  # pragma: no cover - deployment dependent
        raise ParquetUnavailable("parquet export requires pyarrow") from exc

    columns = DATASETS[dataset]["columns"]
    rows = [
        {c: _parquet_value(row.get(c)) for c in columns}
        for row in iter_rows(dataset, filters)
    ]
    if rows:
        table = pa.Table.from_pylist(rows)
    else:
        table = pa.table({c: pa.array([], type=pa.string()) for c in columns})

    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    return buf.getvalue()


def dictionary_markdown() -> str:
    schema = _schema()
    return f"""# Tombstone data dictionary

Source schema: `{schema}` · threshold: ${float(LIQUIDITY_THRESHOLD_USD):,.0f} · generated {_now_iso()}

## Definitions

- **Measured token** — a token with at least one `series` row of
  `quality = 'measured'`. Only measured tokens are scored.
- **Alive at day N** — measured `liquidity_usd` at that checkpoint is at least
  the threshold. Graduated tokens are still alive and never counted dead.
- **Survived flag** — `true`/`false` when the checkpoint was reached and
  measured, otherwise empty (pending / no data). Never inferred.
- **quality** — `measured` (quote asset priced), or `unsupported` (for example a
  non-SOL quote asset) and therefore excluded from survival percentages.
- **status (tokens export)** — `alive`, `dead`, `pending` or `graduated`,
  derived from the Day 30 checkpoint and graduation flag.
- **discovery status** — pipeline state from `extract.tokens`: `skipped`,
  `never_funded`, `graduated`, `unsupported`, `pending`, `curve`, `error`.
  `skipped` and `pending` are **not** dead tokens.

## Datasets

| Dataset | Rows | Source |
|---|---:|---|
| tokens | 5,951 | series (measured) + tokens + token_meta |
| series | 26,048 | series (measured) + token_meta |
| launchpads | 5 | series (measured) + tokens |
| discovery | 158,045 | tokens |
| meta | 7,076 | token_meta |

## Live-only fields

Price, market cap, FDV, 24h volume, trades, traders and price change come from
the in-memory CoinGecko cache. They are not stored in `{schema}` and are not
part of historical exports.

## Attribution

Data: CoinGecko API.
"""
