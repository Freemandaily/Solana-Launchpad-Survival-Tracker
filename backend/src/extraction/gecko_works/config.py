"""Configuration for the CoinGecko-core / Helius-checkpoint pipeline.

Discovery and market data come from CoinGecko (Megafilter, pools/multi).
Helius is used only to sample on-chain reserves at the survival checkpoints
(D1/D7/D14/D30), mirroring ``helius_backfill/extract.py``. Pool OHLCV is not
stored here; the UI fetches it per token on demand.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# One env file for the whole project: <repo>/.env. Legacy backend paths are
# kept as fallbacks. In the container there is no repo root; env vars are
# injected by Docker, so these candidates simply resolve to /app paths.
_HERE = Path(__file__).resolve()
_SRC = _HERE.parents[2]                # backend/src (or /app)
_ROOT = next((p for p in _HERE.parents if (p / "backend" / "src").is_dir()), None)
_candidates = ([_ROOT / ".env"] if _ROOT else []) + [
    _SRC / ".env", _SRC / "app" / ".env",
]
for candidate in _candidates:
    if candidate.exists():
        load_dotenv(candidate, override=False)

# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
# Local default: the Docker Compose Postgres publishes on localhost:5432,
# so a bare `uv run python extract.py ...` finds it without extra setup.
# Override with DATABASE_URL (or the --database-url CLI flag) when needed.
DATABASE_URL: str = os.getenv(
    "DATABASE_URL", "postgresql+psycopg2://tombstone:tombstone@localhost:5432/tombstone"
)
# Postgres schema used by this pipeline. Defaults to the old `extract` schema
# so the existing dashboard reads these results; set GECKO_SCHEMA=gecko (or
# --schema gecko) to keep them isolated.
SCHEMA: str = (os.getenv("GECKO_SCHEMA", "extract").strip() or "extract")
# Discovery-progress table name. `extract.discovery_progress` has a different
# shape, so targeting the extract schema uses a namespaced table instead.
# Override with GECKO_PROGRESS_TABLE.
PROGRESS_TABLE: str = os.getenv("GECKO_PROGRESS_TABLE", "").strip()

# ---------------------------------------------------------------------------
# CoinGecko (core data source)
# ---------------------------------------------------------------------------
COINGECKO_API_KEY: str = os.getenv("COINGECKO_API_KEY", "")
COINGECKO_BASE_URL: str = os.getenv(
    "COINGECKO_BASE_URL", "https://pro-api.coingecko.com/api/v3"
)
NETWORK: str = os.getenv("GECKO_NETWORK", "solana")
REQUEST_DELAY_SECONDS: float = float(os.getenv("REQUEST_DELAY_SECONDS", "0.3"))

# ---------------------------------------------------------------------------
# Helius (checkpoint reserve sampler only)
# ---------------------------------------------------------------------------
HELIUS_API_KEY: str = os.getenv("HELIUS_API_KEY", "")
HELIUS_RPC_URL: str = os.getenv(
    "HELIUS_RPC_URL", "https://mainnet.helius-rpc.com"
)

# ---------------------------------------------------------------------------
# Study window / checkpoints
# ---------------------------------------------------------------------------
DAY = 86400


def _parse_age(label: str) -> int:
    """Parse ``30d`` / ``12h`` / ``4w`` into seconds."""
    s = label.strip().lower()
    if not s:
        raise ValueError("empty age")
    unit = s[-1]
    n = int(s[:-1]) if unit.isalpha() else int(s)
    if not unit.isalpha():
        return n * DAY
    if unit == "d":
        return n * DAY
    if unit == "h":
        return n * 3600
    if unit == "w":
        return n * 7 * DAY
    raise ValueError(f"unknown age unit in '{label}'")


def _checkpoints(raw: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for part in raw.split(","):
        part = part.strip()
        if part:
            out[part.lower()] = _parse_age(part)
    return dict(sorted(out.items(), key=lambda kv: kv[1]))


# Discovery window: defaults to 30 days, can go beyond via GECKO_WINDOW_DAYS
# or the CLI's --days (clamped to GECKO_MAX_WINDOW_DAYS).
WINDOW_DAYS = int(os.getenv("GECKO_WINDOW_DAYS", "30"))
MAX_WINDOW_DAYS = int(os.getenv("GECKO_MAX_WINDOW_DAYS", "365"))
# Track a token's first N days. The CLI's --days wins when sampling.
TRACK_DAYS = int(os.getenv("GECKO_TRACK_DAYS", str(WINDOW_DAYS)))
FUNDED_SOL = 0.5
# Survival checkpoints used by the dashboard: D1/D7/D14/D30 only.
# Override with e.g. GECKO_CHECKPOINTS="1d,7d,14d,30d,60d" if ever needed.
CHECKPOINTS = _checkpoints(os.getenv(
    "GECKO_CHECKPOINTS", "1d,7d,14d,30d"))

# Solana's wrapped-SOL mint. Reserves are normalised to SOL using this asset's
# USD price so ``sol_reserve`` means the same thing for every quote asset.
SOL_MINT = "So11111111111111111111111111111111111111112"

# Quote assets with a known CoinGecko coin id for historical USD pricing.
QUOTE_COINS = {
    "So11111111111111111111111111111111111111112": "solana",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "usd-coin",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "tether",
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": "jupiter-exchange-solana",
}

# Optional JSON file to customise the launchpad registry (see launchpads.py).
LAUNCHPADS_FILE: str = os.getenv("GECKO_LAUNCHPADS_FILE", "")
