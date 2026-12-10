"""Helius Solana transactions client (fallback / verification layer).

GET /v0/addresses/{address}/transactions?api-key=...&limit=100

Parses each transaction's accountData[*].nativeBalanceChange (signed lamports)
scoped to the pool account to detect SOL deposits/withdrawals, converts
lamports -> SOL -> USD using the CoinGecko SOL price, and reconstructs the
reserve curve.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from .config import HELIUS_API_KEY, HELIUS_BASE_URL, REQUEST_DELAY_SECONDS

LAMPORTS_PER_SOL = 1_000_000_000


class HeliusClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        delay: Optional[float] = None,
        sol_price_usd: Optional[float] = None,
    ):
        self.api_key = api_key or HELIUS_API_KEY
        self.base_url = base_url or HELIUS_BASE_URL
        self.delay = delay if delay is not None else REQUEST_DELAY_SECONDS
        self.sol_price_usd = sol_price_usd
        self.session = requests.Session()

    # ------------------------------------------------------------------ #
    # internal
    # ------------------------------------------------------------------ #
    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        url = f"{self.base_url}{path}"
        resp = self.session.get(url, params=params, timeout=30)
        resp.raise_for_status()
        time.sleep(self.delay)
        return resp.json()

    @staticmethod
    def _parse_ts(value: Any) -> Optional[datetime]:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None

    # ------------------------------------------------------------------ #
    # public API
    # ------------------------------------------------------------------ #
    def get_pool_transactions(
        self, pool_address: str, limit: int = 100
    ) -> List[Dict[str, Any]]:
        """Return raw transaction list for a pool address."""
        params = {"api-key": self.api_key, "limit": limit}
        data = self._get(f"/addresses/{pool_address}/transactions", params=params)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("transactions", "data", "result"):
                if isinstance(data.get(key), list):
                    return data[key]
        return []

    def get_sol_flow_events(
        self,
        pool_address: str,
        limit: int = 100,
        sol_price_usd: Optional[float] = None,
    ) -> Tuple[float, List[Dict[str, Any]]]:
        """Reconstruct SOL flow for the pool account.

        Returns (total_delta_usd, events) where each event is
        {timestamp, delta_lamports, delta_sol, delta_usd}. Sorted ascending
        by timestamp.
        """
        price = sol_price_usd or self.sol_price_usd
        if price is None or price == 0:
            raise ValueError("sol_price_usd is required for Helius reconstruction")

        txs = self.get_pool_transactions(pool_address, limit=limit)
        events: List[Dict[str, Any]] = []
        total_delta_usd = 0.0

        for tx in txs:
            ts = self._parse_ts(tx.get("timestamp"))
            for acct in tx.get("accountData", []) or []:
                if acct.get("account") != pool_address:
                    continue
                delta_lamports = int(acct.get("nativeBalanceChange", 0) or 0)
                if delta_lamports == 0:
                    continue
                delta_sol = delta_lamports / LAMPORTS_PER_SOL
                delta_usd = delta_sol * price
                total_delta_usd += delta_usd
                events.append(
                    {
                        "timestamp": ts,
                        "delta_lamports": delta_lamports,
                        "delta_sol": delta_sol,
                        "delta_usd": delta_usd,
                    }
                )

        min_dt = datetime.min.replace(tzinfo=timezone.utc)
        events.sort(key=lambda e: (e["timestamp"] or min_dt).isoformat())
        return total_delta_usd, events

    def reconstruct_reserve_over_time(
        self,
        pool_address: str,
        initial_reserve_usd: float,
        limit: int = 100,
        sol_price_usd: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Return cumulative reserve samples (timestamp, reserve_usd, source='helius')."""
        _, events = self.get_sol_flow_events(
            pool_address, limit=limit, sol_price_usd=sol_price_usd
        )
        samples: List[Dict[str, Any]] = []
        running = initial_reserve_usd
        for ev in events:
            running += ev["delta_usd"]
            samples.append(
                {
                    "timestamp": ev["timestamp"],
                    "reserve_usd": running,
                    "source": "helius",
                }
            )
        return samples

# -- run_full_pipeline (for FastAPI backend compatibility) --
import asyncio
from typing import Optional

async def run_full_pipeline(
    *,
    program_id: str,
    create_instruction: str = "create",
    days_back: int = 200,
    db_session,
    checkpoints: Optional[tuple] = None,
) -> dict:
    """Stub pipeline for backend compatibility; extraction now runs independently."""
    from .extraction import run_extraction
    # Note: extraction is independent; this just delegates if needed.
    # Full implementation lives in backend/src/extraction/cli.py
    return {"status": "stub", "note": "extraction-independent"}
