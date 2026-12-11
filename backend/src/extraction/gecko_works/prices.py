"""Historical USD prices for quote assets, from CoinGecko.

Ported from ``extract.py`` so checkpoint USD values are computed the same way.
"""

from __future__ import annotations

import bisect
import threading
from typing import Dict, List, Optional, Tuple

from .config import DAY, QUOTE_COINS
from .coingecko import Client


class AssetPrices:
    """Hourly USD prices for one asset, fetched in <=80-day chunks."""

    def __init__(self, client: Client, coin_id: str, t0: int, t1: int):
        points: set[Tuple[float, float]] = set()
        start = t0 - DAY
        while start < t1:
            end = min(start + 80 * DAY, t1)
            for pair in client.market_chart_range(coin_id, min(start, end - 2 * DAY), end):
                points.add((pair[0], pair[1]))
            start = end
        self.points: List[Tuple[float, float]] = sorted(points)
        self.times = [p[0] for p in self.points]

    def covers(self, ts: int) -> bool:
        return bool(self.points) and (self.times[0] - 2 * DAY <= ts
                                      <= self.times[-1] + 2 * DAY)

    def at(self, ts: int) -> float:
        if not self.points:
            raise RuntimeError("no price points returned")
        i = bisect.bisect_left(self.times, ts)
        near = min(self.points[max(i - 1, 0):i + 1], key=lambda p: abs(p[0] - ts))
        if abs(near[0] - ts) > 7200:
            raise RuntimeError(f"no price within 2h of {ts}")
        return near[1]


class PriceBook:
    def __init__(self, client: Client, t0: int, t1: int):
        self.client = client
        self.t0, self.t1 = t0, t1
        self.assets: Dict[str, AssetPrices] = {}
        self.lock = threading.Lock()

    def usd(self, mint: str, ts: int) -> Optional[float]:
        coin_id = QUOTE_COINS.get(mint)
        if not coin_id:
            return None                    # unsupported quote: raw reserve only
        with self.lock:
            asset = self.assets.get(mint)
            if asset is None or not asset.covers(ts):
                # Re-indexed launchpads can produce checkpoints older than the
                # requested discovery window, so extend the price history to
                # cover the token's real creation date.
                lo = min(self.t0, ts - DAY)
                hi = max(self.t1, ts + DAY)
                asset = AssetPrices(self.client, coin_id, lo, hi)
                self.assets[mint] = asset
        return asset.at(ts)
