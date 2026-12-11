"""Minimal Helius RPC helpers.

Only used to sample on-chain reserves at checkpoints. The checkpoint logic
lives in ``sampler.py`` and reuses the protocol adapters from
``extraction.helius_backfill.adapters`` exactly as ``extract.py`` does.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterator, Optional, Tuple

import requests

from .config import HELIUS_API_KEY, HELIUS_RPC_URL

CALLS = {"helius": 0}
_LOCK = None


class HeliusError(RuntimeError):
    pass


def _rpc_url() -> str:
    if not HELIUS_API_KEY:
        raise HeliusError("HELIUS_API_KEY is not set")
    return f"{HELIUS_RPC_URL.rstrip('/')}/?api-key={HELIUS_API_KEY}"


def _post(payload: Dict[str, Any], retries: int = 4) -> Dict[str, Any]:
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            resp = requests.post(_rpc_url(), json=payload, timeout=60)
            if resp.status_code == 429:
                time.sleep(2.0 * (attempt + 1))
                continue
            resp.raise_for_status()
            data = resp.json()
            CALLS["helius"] += 1
            if data.get("error"):
                raise HeliusError(str(data["error"]))
            return data
        except (requests.RequestException, HeliusError) as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise HeliusError(f"Helius RPC failed after {retries} tries: {last}")


def rpc(method: str, params: list) -> Any:
    data = _post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    return data.get("result")


def tx_page(address: str, gte: Optional[int] = None, lte: Optional[int] = None,
            order: str = "asc", limit: int = 100,
            token: Optional[str] = None) -> Tuple[list, Optional[str]]:
    flt = {k: v for k, v in (("gte", gte), ("lte", lte)) if v is not None}
    opts: Dict[str, Any] = {
        "transactionDetails": "full",
        "sortOrder": order,
        "limit": limit,
        "encoding": "jsonParsed",
        "maxSupportedTransactionVersion": 1,
        "filters": {"blockTime": flt, "status": "succeeded"},
    }
    if token:
        opts["paginationToken"] = token
    res = rpc("getTransactionsForAddress", [address, opts]) or {}
    return res.get("data") or [], res.get("paginationToken")


def all_txs(address: str, gte: Optional[int] = None, lte: Optional[int] = None,
            max_pages: int = 20) -> Iterator[dict]:
    token, pages = None, 0
    while pages < max_pages:
        data, token = tx_page(address, gte, lte, "asc", 100, token)
        pages += 1
        yield from data
        if not token:
            return


def latest_tx(address: str, gte: int, lte: int, limit: int = 1) -> list:
    """Newest transaction(s) on an account inside [gte, lte], newest first."""
    data, _ = tx_page(address, gte=gte, lte=lte, order="desc", limit=limit, token=None)
    return data


def rent_for(curve: str, cache: Optional[Dict[int, float]] = None) -> float:
    """Rent-exempt baseline (SOL) for an account, by account size."""
    info = rpc("getAccountInfo", [curve, {"encoding": "base64",
                                          "dataSlice": {"offset": 0, "length": 0}}])
    value = (info or {}).get("value")
    if not value or "space" not in value:
        raise HeliusError("cannot read curve account size for rent baseline")
    size = int(value["space"])
    cache = cache if cache is not None else {}
    if size not in cache:
        lamports = rpc("getMinimumBalanceForRentExemption", [size])
        cache[size] = float(lamports) / 1e9
    return cache[size]


def token_account_for(owner: str, mint: str) -> Optional[str]:
    """Return the SPL token account address held by ``owner`` for ``mint``.

    Pump bonding curves hold their token side in a Token-2022 associated
    account. Querying that token account (instead of the curve account) makes
    the RPC expose the token balances, which it omits for some curve-only txs.
    """
    res = rpc("getTokenAccountsByOwner",
              [owner, {"mint": mint}, {"encoding": "jsonParsed"}]) or {}
    values = res.get("value") or []
    return values[0].get("pubkey") if values else None


def oldest_tx(address: str) -> Optional[dict]:
    """Earliest succeeded transaction touching ``address``."""
    data, _ = tx_page(address, gte=0, lte=int(time.time()), order="asc", limit=1)
    return data[0] if data else None


def find_creation(mint: str, created_ts: Optional[int], adapter,
                  span: int = 6 * 3600, max_pages: int = 12) -> Optional[dict]:
    """Locate a token's creation transaction and parse its curve state.

    Mirrors how ``extract.py`` parses creations, but is seeded with a single
    mint discovered from CoinGecko instead of scanning a program-wide feed.

    Adapters whose CoinGecko creation date is re-indexed (``created_at_from_chain``)
    read the mint's oldest transaction instead of trusting ``created_ts``.
    """
    now = int(time.time())
    if getattr(adapter, "created_at_from_chain", False):
        tx = oldest_tx(mint)
        if tx:
            tok = adapter.parse_creation(tx)
            if tok and tok.get("mint") == mint:
                tok["created_ts"] = tx.get("blockTime") or created_ts or now
                tok.setdefault("state_account", tok.get("pool_account"))
                return tok
    base = created_ts or now
    lo = max(0, base - 3600)
    hi = min(now, base + max(span, 3600))
    for tx in all_txs(mint, gte=lo, lte=hi, max_pages=max_pages):
        tok = adapter.parse_creation(tx)
        if not tok:
            continue
        if tok.get("mint") != mint:
            continue
        tok["created_ts"] = tx.get("blockTime") or base
        tok.setdefault("state_account", tok.get("pool_account"))
        return tok
    return None
