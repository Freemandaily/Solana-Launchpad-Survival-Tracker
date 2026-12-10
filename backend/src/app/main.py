"""Tombstone backend: FastAPI app backed exclusively by the ``extract`` schema.

No ORM models and no ``public`` reads. The extraction pipeline in
``backend/src/extraction`` is the single source of truth.

Routes (frontend contract):
  GET /api/health
  GET /api/launchpads
  GET /api/survival-matrix
  GET /api/pools/{address}
  GET /api/cohorts
  GET /api/tokens
  GET /api/token/{address}
  GET /api/token/{address}/ohlcv
  GET /api/findings
  GET /api/insight?period=7
  GET /api/methodology
  GET /api/overview
  GET /api/export/manifest
  GET /api/export/dictionary
  GET /api/export/{dataset}?format=csv|json

Run:  python -m app.server      (uvicorn)
      python -m app.main        (same, local dev)
"""

from __future__ import annotations

import argparse
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import PlainTextResponse, Response, StreamingResponse

from .config import (
    LIQUIDITY_THRESHOLD_USD,
    NETWORK,
)
from . import export_db
from . import extract_db
from . import market_cache

app = FastAPI(title="Tombstone — Solana Launchpad Survival Tracker (extract)")


@app.on_event("startup")
def _start_market_cache():
    """Keep live CoinGecko market data warm in memory (never persisted)."""
    market_cache.start()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(GZipMiddleware, minimum_size=1024)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return extract_db.health()


@app.get("/api/launchpads")
def launchpads():
    return extract_db.fetch_survival_stats()


@app.get("/api/survival-matrix")
def survival_matrix():
    """Alias for /api/launchpads (the survival matrix)."""
    return launchpads()


@app.get("/api/pools/{address}")
def pool_detail(address: str):
    detail = extract_db.fetch_pool_detail(address)
    if not detail:
        raise HTTPException(status_code=404, detail="Pool not found")
    return detail


@app.get("/api/cohorts")
def cohorts(launchpad: Optional[str] = Query(default=None)):
    return extract_db.fetch_cohorts(launchpad=launchpad)


@app.get("/api/tokens")
def tokens(
    launchpad: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    alive_only: bool = Query(default=False),
    died_within_24h: bool = Query(default=False),
    graduated: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="peak_liquidity"),
    order: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    rows, total = extract_db.fetch_tokens(
        launchpad=launchpad,
        status=status,
        alive_only=alive_only,
        died_within_24h=died_within_24h,
        graduated_only=graduated,
        search=search,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )
    return {
        "tokens": rows,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": (total + page_size - 1) // page_size,
    }


@app.get("/api/token/{address}")
def token_detail(address: str, launchpad: Optional[str] = None):
    detail = extract_db.fetch_token_detail(address, launchpad)
    if not detail:
        raise HTTPException(status_code=404, detail="Token not found")
    return detail


@app.get("/api/token/{address}/ohlcv")
def token_ohlcv(
    address: str,
    launchpad: Optional[str] = None,
    days: int = Query(default=30, ge=1, le=30),
):
    """On-demand daily OHLCV from the token's CoinGecko pool (never stored)."""
    return extract_db.fetch_token_ohlcv(address, launchpad, days)


@app.get("/api/findings")
def feed_findings():
    return extract_db.fetch_findings()


@app.get("/api/insight")
def insight(period: int = Query(default=7)):
    """Liquidity-survival snapshot: measured tokens per launchpad at a checkpoint."""
    if period not in (1, 7, 14, 30):
        raise HTTPException(status_code=422, detail="period must be one of 1, 7, 14, 30")
    return extract_db.fetch_insight(period)


@app.get("/api/methodology")
def methodology():
    return {
        "checkpoints": [1, 7, 14, 30],
        "tracking_unit": "token (original launchpad + mint); graduation does not affect checkpoint scoring",
        "source_schema": "extract",
        "alive_definition": {
            "description": (
                "A token is alive at day N when its measured liquidity at that "
                "checkpoint is at least the minimum threshold. Liquidity is the "
                "real quote-side reserves converted at the historical quote asset price, "
                "doubled for graduated pools under the extraction methodology."
            ),
            "thresholds": {
                "min_liquidity_usd": LIQUIDITY_THRESHOLD_USD,
            },
            "liquidity_only": True,
        },
        "mature_cohort": {
            "description": (
                "Survival percentages use measured checkpoints only. Tokens younger than the "
                "checkpoint are pending; mature tokens without a measurement are reported separately."
            ),
        },
        "graduation": {
            "description": (
                "Graduation is read from the protocol state account and the "
                "terminal curve transaction. It changes the stage (curve → pool); "
                "the launch clock never resets."
            ),
        },
        "measured_vs_estimated": {
            "measured": "Liquidity read from on-chain balances at the checkpoint.",
            "unsupported": "Quote asset without a USD price: raw reserves are kept, USD is null.",
        },
        "sources": {
            "helius": "Solana RPC (transaction + account history) for reserves and graduation.",
            "coingecko": "Quote-asset USD price at each checkpoint (e.g. SOL/USD).",
            "schema": "extract (tokens, series, runs, days_done, discovery_progress).",
        },
        "survival_formula": {
            "survived_N": "liquidity_usd_N >= min_liquidity_usd AND liquidity_usd_N > 0",
        },
        "launchpad_grade": {
            "A": "D30 survival >= 70%",
            "B": "D30 survival >= 50%",
            "C": "D30 survival >= 30%",
            "D": "D30 survival >= 10%",
            "F": "D30 survival < 10%",
        },
        "coverage": health().get("last_synced"),
        "network": NETWORK,
    }


@app.get("/api/overview")
def overview():
    return extract_db.overview()


# ---------------------------------------------------------------------------
# Data export (server-generated, streamed from ``extract``)
# ---------------------------------------------------------------------------

@app.get("/api/export/manifest")
def export_manifest():
    """Dataset catalogue with live row counts, columns and provenance."""
    try:
        return export_db.manifest()
    except Exception as exc:  # pragma: no cover - surfaced to the client
        raise HTTPException(status_code=503, detail=f"export unavailable: {exc}")


@app.get("/api/export/dictionary")
def export_dictionary():
    return PlainTextResponse(
        export_db.dictionary_markdown(),
        media_type="text/markdown; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/export/{dataset}")
def export_dataset(
    dataset: str,
    format: str = Query("csv", pattern="^(csv|json|parquet)$"),
    launchpad: Optional[str] = None,
    quality: Optional[str] = None,
    label: Optional[str] = None,
    status: Optional[str] = None,
):
    """Stream a dataset as CSV/JSON or return a Parquet file.

    Filters mirror the manifest: launchpad, quality (series), label (series)
    and status (discovery). Unknown datasets return 404, bad filter values 422.
    """
    if dataset not in export_db.DATASETS:
        raise HTTPException(status_code=404, detail=f"unknown dataset '{dataset}'")

    filters = {
        "launchpad": launchpad,
        "quality": quality,
        "label": label,
        "status": status,
    }
    try:
        export_db.validate_filters(dataset, filters)
        spec = export_db.DATASETS[dataset]
        filename = f"tombstone-{spec['file']}.{format}"
        common = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Data-Source": "CoinGecko API",
        }
        if format == "parquet":
            data = export_db.parquet_bytes(dataset, filters)
            return Response(
                content=data,
                media_type="application/vnd.apache.parquet",
                headers=common,
            )
        if format == "json":
            body = export_db.stream_json(dataset, filters)
            media = "application/json; charset=utf-8"
        else:
            body = export_db.stream_csv(dataset, filters)
            media = "text/csv; charset=utf-8"
        return StreamingResponse(body, media_type=media, headers=common)
    except export_db.ExportFilterError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except export_db.ParquetUnavailable as exc:
        raise HTTPException(status_code=501, detail=str(exc))


# ---------------------------------------------------------------------------
# Local entry point
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description="Tombstone backend (extract schema)")
    parser.add_argument("--check", action="store_true", help="print health and exit")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.check:
        import json

        print(json.dumps({"health": health(), "launchpads": launchpads()}, indent=2, default=str))
        return

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
