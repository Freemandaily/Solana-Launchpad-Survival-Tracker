"""CoinGecko Pro client for the gecko_works pipeline.

Discovery uses the Megafilter (30-day window, per launchpad DEX). Market data
comes from ``pools/multi``. Historical USD prices for quote assets come from
``/coins/{id}/market_chart/range``. Pool OHLCV is not fetched here anymore; the
UI requests it per token on demand.

This module is self-contained (own requests session) so the pipeline does not
depend on the served app's client. It reads keys from ``config``.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, Iterator, List, Optional

import requests

from .config import (
    COINGECKO_API_KEY,
    COINGECKO_BASE_URL,
    NETWORK,
    REQUEST_DELAY_SECONDS,
)

PAGE_SIZE = 20


class CoingeckoError(RuntimeError):
    pass


class Client:
    def __init__(self, api_key: Optional[str] = None,
                 base_url: Optional[str] = None,
                 delay: Optional[float] = None):
        self.api_key = api_key or COINGECKO_API_KEY
        self.base_url = (base_url or COINGECKO_BASE_URL).rstrip("/")
        self.delay = REQUEST_DELAY_SECONDS if delay is None else delay
        if not self.api_key:
            raise CoingeckoError("COINGECKO_API_KEY is not set")
        self.session = requests.Session()
        self.session.headers.update({
            "x-cg-pro-api-key": self.api_key,
            "Accept": "application/json",
        })

    # ------------------------------------------------------------------ #
    def _get(self, path: str, params: Optional[Dict[str, Any]] = None,
             retries: int = 4) -> Any:
        url = f"{self.base_url}{path}"
        last: Optional[Exception] = None
        for attempt in range(retries):
            try:
                resp = self.session.get(url, params=params, timeout=40)
                if resp.status_code == 429:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                if self.delay:
                    time.sleep(self.delay)
                return data
            except requests.RequestException as exc:
                last = exc
                time.sleep(1.5 * (attempt + 1))
        raise CoingeckoError(f"GET {path} failed after {retries} tries: {last}")

    # ------------------------------------------------------------------ #
    # Discovery (Megafilter)
    # ------------------------------------------------------------------ #
    def megafilter_page(self, dex: str, hour_min: int, hour_max: int,
                        page: int = 1) -> List[Dict[str, Any]]:
        data = self._get("/onchain/pools/megafilter", params={
            "networks": NETWORK,
            "dexes": dex,
            "pool_created_hour_min": hour_min,
            "pool_created_hour_max": hour_max,
            "sort": "pool_created_at_desc",
            "include": "dex",
            "page": page,
        }) or {}
        return data.get("data") or []

    def iter_pools(self, dex: str, days: int, max_pages: int = 1000,
                   progress=None) -> Iterator[Dict[str, Any]]:
        """Yield raw pool resources created within the last ``days`` days."""
        hour_max = max(0, days) * 24
        seen = 0
        for page in range(1, max_pages + 1):
            items = self.megafilter_page(dex, 0, hour_max, page)
            if not items:
                return
            for item in items:
                yield item
            seen += len(items)
            if progress:
                progress(page, seen)
            if len(items) < PAGE_SIZE:
                return

    def iter_pools_oldest_first(self, dex: str, days: int,
                                max_pages_per_bucket: int = 500,
                                per_bucket_limit: int = 0,
                                progress=None) -> Iterator[Dict[str, Any]]:
        """Yield pools oldest-first, one 24h age bucket at a time.

        Megafilter sorts by pool age, so a single newest-first scan never
        reaches the day-30 cohorts when capped. Walking buckets from
        ``[days-1, days]`` down to ``[0, 1]`` guarantees older pools come first.
        Within a bucket the sort stays ``pool_created_at_desc`` (proven fast).

        ``per_bucket_limit`` caps how many pools are yielded per 24h bucket
        (0 = no per-day cap), then moves on to the next older-adjacent day.
        """
        total_hours = max(1, days) * 24
        pages = seen = 0
        high = total_hours
        while high > 0:
            low = max(0, high - 24)
            bucket_yielded = 0
            for page in range(1, max_pages_per_bucket + 1):
                items = self.megafilter_page(dex, low, high, page)
                if not items:
                    break
                pages += 1
                seen += len(items)
                if progress:
                    progress(pages, seen, high, total_hours)
                for item in items:
                    yield item
                    bucket_yielded += 1
                    if per_bucket_limit and bucket_yielded >= per_bucket_limit:
                        break
                if per_bucket_limit and bucket_yielded >= per_bucket_limit:
                    break
                if len(items) < PAGE_SIZE:
                    break
            high = low


    # ------------------------------------------------------------------ #
    # Market data
    # ------------------------------------------------------------------ #
    def pools_multi(self, addresses: List[str]) -> List[Dict[str, Any]]:
        addresses = [a for a in addresses if a]
        if not addresses:
            return []
        data = self._get(
            f"/onchain/networks/{NETWORK}/pools/multi/" + ",".join(addresses),
            params={"include": "dex", "include_composition": "true"},
        ) or {}
        return data.get("data") or []

    def tokens_multi(self, addresses: List[str]) -> List[Dict[str, Any]]:
        addresses = [a for a in addresses if a]
        if not addresses:
            return []
        data = self._get(
            f"/onchain/networks/{NETWORK}/tokens/multi/" + ",".join(addresses),
            params={"include": "top_pools"},
        ) or {}
        return data.get("data") or []

    def market_chart_range(self, coin_id: str, t0: int, t1: int) -> List[List[float]]:
        data = self._get(
            f"/coins/{coin_id}/market_chart/range",
            params={"vs_currency": "usd", "from": t0, "to": t1},
        ) or {}
        return [[p[0] / 1000.0, p[1]] for p in data.get("prices") or []]

    def sol_price_usd(self) -> float:
        data = self._get("/simple/price",
                         params={"ids": "solana", "vs_currencies": "usd"}) or {}
        try:
            return float((data.get("solana") or {}).get("usd") or 0.0)
        except (TypeError, ValueError):
            return 0.0


# ---------------------------------------------------------------------------
# Field helpers (raw CoinGecko resources)
# ---------------------------------------------------------------------------
def _strip(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return value[len("solana_"):] if value.startswith("solana_") else value


def parse_ts(value: Any) -> Optional[int]:
    """Parse an ISO-8601 timestamp (e.g. pool_created_at) to unix seconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except (TypeError, ValueError):
        return None


def pool_fields(item: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise a raw pool resource into pipeline fields."""
    attrs = item.get("attributes") or {}
    rels = item.get("relationships") or {}
    base = _strip(((rels.get("base_token") or {}).get("data") or {}).get("id"))
    quote = _strip(((rels.get("quote_token") or {}).get("data") or {}).get("id"))
    dex = ((rels.get("dex") or {}).get("data") or {}).get("id")
    return {
        "pool_address": attrs.get("address") or _strip(item.get("id")),
        "mint": base,
        "quote_mint": quote,
        "dex": dex,
        "name": attrs.get("name"),
        "created_ts": parse_ts(attrs.get("pool_created_at")),
        "reserve_usd": _to_float(attrs.get("reserve_in_usd")),
        "price_usd": _to_float(attrs.get("base_token_price_usd")),
        "volume_24h": _to_float((attrs.get("volume_usd") or {}).get("h24")),
    }


def _to_float(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
