"""Checkpoint sampling, ported from ``helius_backfill/extract.py``.

The only difference from the original is where tokens come from: discovery is
CoinGecko, and each token's creation transaction is located by mint instead of
scanning a program-wide transaction feed. For pump tokens the checkpoint state
is read from the curve's Token-2022 account so the base-token reserve is not
lost. The checkpoint grid, reserve reads, peak/removed/status logic and USD
conversion are identical.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .config import (CHECKPOINTS, DAY, FUNDED_SOL, QUOTE_COINS, SOL_MINT,
                     TRACK_DAYS)
from .helius import find_creation, latest_tx, rent_for, token_account_for
from .prices import PriceBook

try:                                                   # package import
    from ..helius_backfill.adapters import account_token_balance, tx_keys
except ImportError:                                    # direct invocation
    from extraction.helius_backfill.adapters import account_token_balance, tx_keys

GRADUATION_PROBE = 10


def _safe_usd(prices: PriceBook, mint: str, ts: int) -> Optional[float]:
    """Quote USD price, or None when the asset/time is unsupported."""
    try:
        return prices.usd(mint, ts)
    except Exception:
        return None


def _curve_state(tx: dict, tok: dict, rent_sol: float, adapter):
    """Reserve state at a tx.

    Pump token balances live in a Token-2022 account. When that account is
    known, read it by account index (the RPC omits some token balances when a
    tx is fetched via the curve address), keeping SOL from the curve lamports.
    """
    token_account = tok.get("token_account")
    if not token_account:
        return adapter.curve_state(tx, tok, rent_sol)
    keys = tx_keys(tx)
    curve = tok["curve"]
    if curve not in keys:
        return adapter.curve_state(tx, tok, rent_sol)
    i = keys.index(curve)
    pre = tx["meta"]["preBalances"][i] / 1e9
    post = tx["meta"]["postBalances"][i] / 1e9
    tokens = account_token_balance(tx, "postTokenBalances", token_account)
    if tokens is None:
        tokens = account_token_balance(tx, "preTokenBalances", token_account)
    return {"ts": tx["blockTime"], "sol": max(post - rent_sol, 0.0),
            "tokens": tokens, "traded": abs(post - pre) > 1e-9 and pre > 0}


def build_grid(created: int, stop_ts: int, grad_ts: Optional[int] = None) -> Dict[int, Tuple[str, bool]]:
    """Only the survival checkpoints within the token's tracked window."""
    grid: Dict[int, Tuple[str, bool]] = {}
    for label, age in CHECKPOINTS.items():
        t = created + age
        if t <= stop_ts:
            grid[t] = (label, True)
    if grad_ts and grad_ts <= stop_ts:
        grid[grad_ts] = ("graduation", False)
    return dict(sorted(grid.items()))


def process_token(tok: dict, run_ts: int, prices: PriceBook, rent_sol: float,
                  adapter, lp, track_days: int = TRACK_DAYS) -> Tuple[dict, List[dict]]:
    """Sample reserve state at D1/D7/D14/D30 instead of replaying all history.

    Account balances only change in transactions, so the newest transaction at
    or before a checkpoint *is* the state at that checkpoint. One targeted
    descending query per checkpoint replaces a full transaction replay.
    """
    mint, created = tok["mint"], int(tok["created_ts"])
    cutoff = min(created + track_days * DAY, run_ts)

    pool, grad_tx = None, None
    for tx in latest_tx(tok["curve"], created, cutoff, limit=GRADUATION_PROBE):
        found = adapter.find_graduation(tx, tok)
        if found:
            pool, grad_tx = found, tx
            pool["token_mint"] = mint
            break
    grad_ts = grad_tx["blockTime"] if grad_tx else None

    grid = build_grid(created, cutoff, grad_ts)
    states: Dict[int, Tuple[str, dict, Optional[int]]] = {}
    state, stage, prev_ts, last_trade = None, "curve", created, None

    def remember(s: dict) -> None:
        nonlocal state, last_trade
        # A tx that does not touch the token account leaves its balance
        # unchanged, so carry the last known token reserve forward.
        if s.get("tokens") is None and state and state.get("tokens") is not None:
            s["tokens"] = state["tokens"]
        state = s
        if s.get("traded") and s.get("ts"):
            last_trade = s["ts"] if last_trade is None else max(last_trade, s["ts"])

    query_address = tok.get("query_address") or tok["curve"]
    for t in sorted(grid):
        if pool and t >= grad_ts:
            if stage != "pool":
                seed = adapter.pool_state(grad_tx, pool)
                if seed:
                    remember(seed)
                stage, prev_ts = "pool", grad_ts
            txs = latest_tx(adapter.pool_query_address(pool), prev_ts, t)
            for tx in txs:
                s = adapter.pool_state(tx, pool)
                if s:
                    remember(s)
                    break
        else:
            txs = latest_tx(query_address, prev_ts, t)
            for tx in txs:
                s = _curve_state(tx, tok, rent_sol, adapter)
                if s:
                    remember(s)
                    break
        if state is None:
            raise RuntimeError(f"no curve balance at {t}")
        states[t] = (stage, state, last_trade)
        prev_ts = t

    rows: List[dict] = []
    quote = tok["quote_mint"]
    for t, (label, is_ck) in grid.items():
        if t not in states:
            raise RuntimeError(f"no state for point {t}")
        stage, s, traded_at = states[t]
        # ``s["sol"]`` is the *quote* vault balance. Keep the reserve in its
        # native quote asset (SOL, USDC, JUP, ...) — the UI labels it with the
        # quote symbol. USD liquidity is always quote_reserve * quote price.
        quote_reserve = s["sol"]
        quote_usd = _safe_usd(prices, quote, t)
        sol_price_usd = _safe_usd(prices, SOL_MINT, t)
        sol_reserve = quote_reserve
        multiplier = 2 if stage == "pool" else 1
        liquidity_usd = (None if quote_usd is None
                         else quote_reserve * quote_usd * multiplier)
        rows.append({
            "launchpad": lp.name, "mint": mint, "point_ts": t,
            "age_seconds": t - created, "label": label, "is_checkpoint": is_ck,
            "stage": stage, "sol_reserve": sol_reserve,
            "quote_reserve": quote_reserve, "token_reserve": s["tokens"],
            "quote_mint": quote, "sol_usd": quote_usd,
            "sol_price_usd": sol_price_usd,
            "liquidity_usd": liquidity_usd,
            "last_trade_ts": traded_at,
            "active": traded_at is not None and t - traded_at <= DAY,
            "quality": ("measured"
                        if liquidity_usd is not None else "unsupported"),
        })

    curve_sols = [r["sol_reserve"] for r in rows
                  if r["stage"] == "curve" and r["sol_reserve"] is not None]
    pool_sols = [r["sol_reserve"] for r in rows
                 if r["stage"] == "pool" and r["sol_reserve"] is not None]
    peak_curve = max(curve_sols) if curve_sols else 0.0
    peak_pool = max(pool_sols) if pool_sols else None
    stage_peak = peak_pool if pool else peak_curve
    # ``sol_reserve`` is in native quote units, so the 0.5-SOL funding test
    # uses the SOL-equivalent value (USD quote side / SOL price) instead.
    curve_sol_eq = [r["liquidity_usd"] / r["sol_price_usd"]
                    for r in rows
                    if r["stage"] == "curve"
                    and r["liquidity_usd"] is not None and r["sol_price_usd"]]
    funded = (max(curve_sol_eq) if curve_sol_eq else 0.0) >= FUNDED_SOL
    unsupported = quote not in QUOTE_COINS or not lp.pool_usd_supported
    status = ("unsupported" if unsupported else
              "graduated" if pool else "curve" if funded else "never_funded")
    summary = {
        "graduated": bool(pool), "grad_ts": grad_ts,
        "pool": pool["pool"] if pool else None,
        "pool_vault": pool["vault"] if pool else None,
        "pool_kind": pool["vault_kind"] if pool else None,
        "pool_venue": pool["venue"] if pool else None,
        "funded": funded, "peak_curve_sol": peak_curve, "peak_pool_sol": peak_pool,
        "sol_at_1h": None,
        "last_trade_ts": max((r["last_trade_ts"] for r in rows if r["last_trade_ts"]),
                            default=None),
        "removed": bool(funded and stage_peak and rows and
                        rows[-1]["sol_reserve"] is not None and
                        rows[-1]["sol_reserve"] < 0.1 * stage_peak),
        "status": status, "error": None,
    }
    return summary, rows


def sample_token(mint: str, created_ts: Optional[int], adapter, lp,
                 run_ts: int, prices: PriceBook,
                 rent_cache: Optional[dict] = None,
                 track_days: int = TRACK_DAYS) -> Tuple[dict, List[dict], dict]:
    """Find the token's creation then run the checkpoint sampler.

    Returns ``(summary, series_rows, token_fields)``.
    """
    tok = find_creation(mint, created_ts, adapter)
    if not tok:
        return ({"status": "error", "error": "creation transaction not found"},
                [], {})
    if int(tok["created_ts"]) > run_ts - DAY:
        # Created less than a day ago, so no survival checkpoint exists yet.
        return ({"status": "pending", "created_ts": tok["created_ts"],
                 "curve_account": tok.get("curve"),
                 "quote_mint": tok.get("quote_mint"),
                 "curve_kind": tok.get("curve_kind")}, [], {})
    if getattr(adapter, "key", "") == "pump":
        token_account = token_account_for(tok["curve"], tok["mint"])
        if token_account:
            tok["token_account"] = token_account
            tok["query_address"] = token_account
    rent = rent_for(tok["curve"], rent_cache) if tok.get("curve_kind") == "native" else 0.0
    summary, rows = process_token(tok, run_ts, prices, rent, adapter, lp, track_days)
    fields = {
        "created_ts": tok["created_ts"],
        "curve_account": tok["curve"],
        "state_account": tok.get("state_account"),
        "quote_mint": tok["quote_mint"],
        "curve_kind": tok.get("curve_kind"),
    }
    return summary, rows, fields
