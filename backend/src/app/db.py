"""Database query helpers.

Upserts, snapshots, survival computation (pool + token level), cohorts,
launchpad stats, token list/detail, and findings. Works on SQLite (local dev)
and PostgreSQL (Supabase).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import or_, func, desc, asc

from .config import (
    LIQUIDITY_THRESHOLD_USD,
    VOLUME_THRESHOLD_USD,
    TX_COUNT_THRESHOLD,
    GRADUATION_RESERVE_USD,
    DAYS_1,
    DAYS_7,
    DAYS_30,
)
from .models import Token, Pool, LiquiditySnapshot, Cohort, Finding


def _now() -> datetime:
    """Current UTC time, timezone-aware."""
    return datetime.now(timezone.utc)


def _ensure_aware(dt: Optional[datetime]) -> Optional[datetime]:
    """Treat a naive datetime as UTC (SQLite drops tz info on read)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# ---------------------------------------------------------------------------
# Upserts
# ---------------------------------------------------------------------------

def upsert_token(db: Session, token_data: dict) -> Token:
    """Insert or update a minimal token record (discovery creates the row)."""
    address = token_data["token_address"]
    existing = db.query(Token).filter(Token.token_address == address).first()
    now = datetime.now(timezone.utc)

    if existing:
        existing.launchpad = token_data.get("launchpad", existing.launchpad)
        if token_data.get("launch_time"):
            existing.launch_time = token_data["launch_time"]
        if token_data.get("first_pool_address"):
            existing.first_pool_address = token_data["first_pool_address"]
        pools = list(existing.all_pool_addresses or [])
        new_pool = token_data.get("pool_address")
        if new_pool and new_pool not in pools:
            pools.append(new_pool)
            existing.all_pool_addresses = pools
        existing.updated_at = now
        db.add(existing)
        db.commit()
        db.refresh(existing)
        return existing

    token = Token(
        token_address=address,
        name=token_data.get("name"),
        symbol=token_data.get("symbol"),
        launchpad=token_data.get("launchpad", "unknown"),
        launch_time=token_data.get("launch_time") or now,
        first_pool_address=token_data.get("first_pool_address") or token_data.get("pool_address"),
        all_pool_addresses=[token_data.get("pool_address")] if token_data.get("pool_address") else [],
        graduated=False,
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    return token


def upsert_pool(db: Session, pool_data: dict) -> Pool:
    """Insert or update a pool. Keeps first-seen values when it already exists."""
    address = pool_data["pool_address"]
    existing = db.query(Pool).filter(Pool.pool_address == address).first()

    if existing:
        existing.token_address = pool_data.get("token_address", existing.token_address)
        existing.launchpad = pool_data.get("launchpad", existing.launchpad)
        existing.pool_created_at = pool_data.get("pool_created_at", existing.pool_created_at)
        if pool_data.get("initial_reserve_usd") is not None:
            existing.initial_reserve_usd = pool_data["initial_reserve_usd"]
        existing.base_token_price_usd = pool_data.get("base_token_price_usd", existing.base_token_price_usd)
        existing.quote_token_price_usd = pool_data.get("quote_token_price_usd", existing.quote_token_price_usd)
        existing.liquidity_threshold_usd = pool_data.get(
            "liquidity_threshold_usd", LIQUIDITY_THRESHOLD_USD
        )
        existing.volume_threshold_usd = pool_data.get(
            "volume_threshold_usd", VOLUME_THRESHOLD_USD
        )
        existing.tx_count_threshold = pool_data.get(
            "tx_count_threshold", TX_COUNT_THRESHOLD
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)
        return existing

    pool = Pool(
        pool_address=address,
        token_address=pool_data.get("token_address"),
        launchpad=pool_data["launchpad"],
        pool_created_at=pool_data["pool_created_at"],
        initial_reserve_usd=pool_data.get("initial_reserve_usd"),
        base_token_price_usd=pool_data.get("base_token_price_usd"),
        quote_token_price_usd=pool_data.get("quote_token_price_usd"),
        liquidity_threshold_usd=pool_data.get("liquidity_threshold_usd", LIQUIDITY_THRESHOLD_USD),
        volume_threshold_usd=pool_data.get("volume_threshold_usd", VOLUME_THRESHOLD_USD),
        tx_count_threshold=pool_data.get("tx_count_threshold", TX_COUNT_THRESHOLD),
    )
    db.add(pool)
    db.commit()
    db.refresh(pool)
    return pool


def insert_snapshot(
    db: Session,
    pool_address: str,
    timestamp: datetime,
    reserve_usd: float,
    source: str,
    label: str = "measured",
) -> LiquiditySnapshot:
    snap = LiquiditySnapshot(
        pool_address=pool_address,
        timestamp=timestamp,
        reserve_usd=reserve_usd,
        source=source,
        label=label,
    )
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return snap


def update_pool_tracking(
    db: Session,
    pool_address: str,
    reserve_usd_1d: Optional[float] = None,
    reserve_usd_7d: Optional[float] = None,
    reserve_usd_30d: Optional[float] = None,
    h24_volume_usd_1d: Optional[float] = None,
    h24_volume_usd_7d: Optional[float] = None,
    h24_volume_usd_30d: Optional[float] = None,
    h24_tx_count_1d: Optional[int] = None,
    h24_tx_count_7d: Optional[int] = None,
    h24_tx_count_30d: Optional[int] = None,
    sol_price_usd: Optional[float] = None,
) -> None:
    pool = db.query(Pool).filter(Pool.pool_address == pool_address).first()
    if not pool:
        return
    for field, value in (
        ("reserve_usd_1d", reserve_usd_1d),
        ("reserve_usd_7d", reserve_usd_7d),
        ("reserve_usd_30d", reserve_usd_30d),
        ("h24_volume_usd_1d", h24_volume_usd_1d),
        ("h24_volume_usd_7d", h24_volume_usd_7d),
        ("h24_volume_usd_30d", h24_volume_usd_30d),
        ("h24_tx_count_1d", h24_tx_count_1d),
        ("h24_tx_count_7d", h24_tx_count_7d),
        ("h24_tx_count_30d", h24_tx_count_30d),
        ("sol_price_usd", sol_price_usd),
    ):
        if value is not None:
            setattr(pool, field, value)
    db.add(pool)
    db.commit()


# ---------------------------------------------------------------------------
# Survival
# ---------------------------------------------------------------------------

def evaluate_pool_survival(
    pool: Pool,
    day: int,
    now: Optional[datetime] = None,
) -> Tuple[Optional[bool], Optional[str]]:
    """Pure survival check for a single pool at a checkpoint.

    Returns (survived, source_label). survived is None when the checkpoint has
    not been reached (no reserve data yet).
    """
    now = now or datetime.now(timezone.utc)
    reserve_field = {1: "reserve_usd_1d", 7: "reserve_usd_7d", 30: "reserve_usd_30d"}[day]
    source_field = {1: "survival_1d_source", 7: "survival_7d_source", 30: "survival_30d_source"}[day]

    reserve = getattr(pool, reserve_field)
    source = getattr(pool, source_field) or "estimated"

    if reserve is None:
        return None, source
    survived = (
        reserve > 0
        and reserve >= pool.liquidity_threshold_usd
        and (getattr(pool, f"h24_volume_usd_{day}d") or 0) >= pool.volume_threshold_usd
        and (getattr(pool, f"h24_tx_count_{day}d") or 0) >= pool.tx_count_threshold
    )
    return bool(survived), source


def compute_and_persist_survival(db: Session) -> int:
    """Recompute survived_1d/7d/30d flags on every pool from stored values."""
    rows = db.query(Pool).all()
    updated = 0
    for p in rows:
        for day in (1, 7, 30):
            survived, source = evaluate_pool_survival(p, day)
            setattr(p, f"survived_{day}d", survived)
            setattr(p, f"survival_{day}d_source", source)
        db.add(p)
        updated += 1
    db.commit()
    return updated


def recompute_tokens(db: Session) -> int:
    """Aggregate pools into token rows: graduated, best-pool survival, status,
    current / peak liquidity, drawdown, days_alive."""
    now = _now()
    tokens = db.query(Token).all()
    updated = 0

    for token in tokens:
        token.launch_time = _ensure_aware(token.launch_time)
        pools = (
            db.query(Pool)
            .filter(Pool.token_address == token.token_address)
            .order_by(Pool.pool_created_at.asc())
            .all()
        )
        if not pools:
            continue

        # Origin launchpad = launchpad of the first pool.
        origin_launchpad = pools[0].launchpad or token.launchpad

        # Graduated: present on a launchpad other than its origin, or a very
        # large best-pool reserve.
        launchpads = {p.launchpad for p in pools if p.launchpad}
        graduated = len(launchpads - {origin_launchpad}) > 0
        best_reserve = max(
            [
                p.reserve_usd_30d or p.reserve_usd_7d or p.reserve_usd_1d or p.initial_reserve_usd or 0
                for p in pools
            ],
            default=0,
        )
        if best_reserve >= GRADUATION_RESERVE_USD:
            graduated = True

        # Best pool = highest known reserve at any checkpoint (fall back to
        # initial reserve / latest). Pools do not store current_liquidity_usd.
        def pool_score(p):
            return (
                p.reserve_usd_30d
                or p.reserve_usd_7d
                or p.reserve_usd_1d
                or p.initial_reserve_usd
                or 0
            )

        best_pool = max(pools, key=pool_score)

        # Token survival = best-pool survival at each checkpoint.
        survived = {}
        source = {}
        for day in (1, 7, 30):
            s, src = evaluate_pool_survival(best_pool, day, now=now)
            survived[day] = s
            source[day] = src

        # Liquidity timeline.
        current_liquidity = (
            best_pool.reserve_usd_30d
            or best_pool.reserve_usd_7d
            or best_pool.reserve_usd_1d
            or best_pool.initial_reserve_usd
            or 0
        )
        peak_liquidity = max(
            [p.reserve_usd_1d or p.reserve_usd_7d or p.reserve_usd_30d or p.initial_reserve_usd or 0 for p in pools],
            default=current_liquidity,
        )
        peak_liquidity = max(peak_liquidity, current_liquidity)
        drawdown = (1 - current_liquidity / peak_liquidity) * 100 if peak_liquidity > 0 else 0

        # Status.
        reached = {day: (token.launch_time + timedelta(days=day)) <= now for day in (1, 7, 30)}
        if graduated:
            status = "graduated"
        elif not any(reached.values()):
            status = "pending"
        elif survived.get(30) is True:
            status = "alive"
        elif survived.get(30) is False:
            status = "dead"
        elif survived.get(7) is True:
            status = "alive"
        elif survived.get(7) is False:
            status = "dead"
        elif survived.get(1) is True:
            status = "alive"
        elif survived.get(1) is False:
            status = "dead"
        else:
            status = "pending"

        # Days alive.
        if status == "dead":
            # Estimate: days from launch to the first snapshot below threshold.
            days_alive = (now - token.launch_time).days
        else:
            days_alive = (now - token.launch_time).days

        token.launchpad = origin_launchpad
        token.graduated = graduated
        token.survived_1d = survived[1]
        token.survived_7d = survived[7]
        token.survived_30d = survived[30]
        token.survival_1d_source = source[1]
        token.survival_7d_source = source[7]
        token.survival_30d_source = source[30]
        token.current_liquidity_usd = round(current_liquidity, 2)
        token.peak_liquidity_usd = round(peak_liquidity, 2)
        token.drawdown_pct = round(drawdown, 2)
        token.days_alive = days_alive
        token.status = status
        token.updated_at = now

        # Keep all_pool_addresses complete.
        pool_addresses = [p.pool_address for p in pools]
        existing = list(token.all_pool_addresses or [])
        for addr in pool_addresses:
            if addr not in existing:
                existing.append(addr)
        token.all_pool_addresses = existing

        db.add(token)
        updated += 1

    db.commit()
    return updated


def fetch_untracked_pools(db: Session) -> List[Pool]:
    """Pools that still need T+1d/T+7d/T+30d tracking."""
    return (
        db.query(Pool)
        .filter(
            (Pool.reserve_usd_1d.is_(None))
            | (Pool.reserve_usd_7d.is_(None))
            | (Pool.reserve_usd_30d.is_(None))
        )
        .order_by(Pool.pool_created_at.desc())
        .all()
    )


# ---------------------------------------------------------------------------
# Launchpad stats (survival matrix)
# ---------------------------------------------------------------------------

def _pct(num: int, den: int) -> float:
    return round(100.0 * num / den, 2) if den else 0.0


def _grade(d30_pct: float, d7_pct: float, d1_pct: float) -> str:
    """Headline launchpad grade (I5). Documented on the methodology page."""
    if d30_pct >= 70:
        return "A"
    if d30_pct >= 50:
        return "B"
    if d30_pct >= 30:
        return "C"
    if d30_pct >= 10:
        return "D"
    return "F"


def fetch_survival_stats(db: Session, now: Optional[datetime] = None) -> List[dict]:
    """Per-launchpad survival matrix: D1/D7/D30 alive %, token counts, pending.

    Only mature cohorts are scored (tokens that have reached the checkpoint).
    """
    now = now or _now()
    tokens = db.query(Token).all()
    by_launchpad: dict = {}
    day_ago = now - timedelta(hours=24)

    # Current 24h trading metrics per launchpad, from the stored pools.
    pool_agg = {
        row[0]: {
            "volume_24h": float(row[1] or 0),
            "transactions_24h": int(row[2] or 0),
            "traders_24h": int(row[3] or 0),
        }
        for row in db.query(
            Pool.launchpad,
            func.sum(Pool.h24_volume_usd_1d),
            func.sum(Pool.h24_transactions_1d),
            func.sum(Pool.h24_tx_count_1d),
        ).group_by(Pool.launchpad).all()
    }

    for t in tokens:
        lt = _ensure_aware(t.launch_time)
        lp = by_launchpad.setdefault(
            t.launchpad or "unknown",
            {
                "launchpad": t.launchpad or "unknown",
                "pools_launched": 0,
                "tokens": [],
                "reached": {1: 0, 7: 0, 30: 0},
                "survived": {1: 0, 7: 0, 30: 0},
                "pending": {1: 0, 7: 0, 30: 0},
                "launched_24h": 0,
                "graduated_24h": 0,
            },
        )
        lp["pools_launched"] += len(t.all_pool_addresses or [])
        lp["tokens"].append(t)
        if lt and lt >= day_ago:
            lp["launched_24h"] += 1
            if t.graduated:
                lp["graduated_24h"] += 1
        for day in (1, 7, 30):
            reached = (lt + timedelta(days=day)) <= now if lt else False
            if reached:
                lp["reached"][day] += 1
                if getattr(t, f"survived_{day}d") is True:
                    lp["survived"][day] += 1
            else:
                lp["pending"][day] += 1

    result: List[dict] = []
    for lp in by_launchpad.values():
        d1_pct = _pct(lp["survived"][1], lp["reached"][1])
        d7_pct = _pct(lp["survived"][7], lp["reached"][7])
        d30_pct = _pct(lp["survived"][30], lp["reached"][30])
        agg = pool_agg.get(lp["launchpad"], {})
        result.append(
            {
                "launchpad": lp["launchpad"],
                "pools_launched": lp["pools_launched"],
                "token_count": len(lp["tokens"]),
                "launched_24h": lp["launched_24h"],
                "graduated_24h": lp["graduated_24h"],
                "volume_24h": agg.get("volume_24h", 0.0),
                "transactions_24h": agg.get("transactions_24h", 0),
                "traders_24h": agg.get("traders_24h", 0),
                "survival_1d_pct": d1_pct,
                "survival_7d_pct": d7_pct,
                "survival_30d_pct": d30_pct,
                "pending_1d": lp["pending"][1],
                "pending_7d": lp["pending"][7],
                "pending_30d": lp["pending"][30],
                "median_liquidity_30d": None,
                "grade": _grade(d30_pct, d7_pct, d1_pct),
            }
        )
    result.sort(key=lambda r: r["pools_launched"], reverse=True)
    return result


# ---------------------------------------------------------------------------
# Pools
# ---------------------------------------------------------------------------

def fetch_pool_detail(db: Session, address: str) -> Optional[dict]:
    pool = db.query(Pool).filter(Pool.pool_address == address).first()
    if not pool:
        return None
    snapshots = (
        db.query(LiquiditySnapshot)
        .filter(LiquiditySnapshot.pool_address == address)
        .order_by(LiquiditySnapshot.timestamp.asc())
        .all()
    )
    created = pool.pool_created_at
    timeline = []
    for s in snapshots:
        if created:
            hours = (s.timestamp - created).total_seconds() / 3600.0
        else:
            hours = 0.0
        timeline.append(
            {
                "t": round(hours, 2),
                "timestamp": s.timestamp.isoformat(),
                "reserve_usd": s.reserve_usd,
                "source": s.source,
                "label": s.label,
            }
        )
    return {
        "pool": {
            "address": pool.pool_address,
            "token_address": pool.token_address,
            "launchpad": pool.launchpad,
            "pool_created_at": pool.pool_created_at.isoformat() if pool.pool_created_at else None,
            "initial_reserve_usd": pool.initial_reserve_usd,
            "reserve_usd_1d": pool.reserve_usd_1d,
            "reserve_usd_7d": pool.reserve_usd_7d,
            "reserve_usd_30d": pool.reserve_usd_30d,
            "survived_1d": pool.survived_1d,
            "survived_7d": pool.survived_7d,
            "survived_30d": pool.survived_30d,
            "survival_1d_source": pool.survival_1d_source,
            "survival_7d_source": pool.survival_7d_source,
            "survival_30d_source": pool.survival_30d_source,
            "h24_volume_usd_1d": pool.h24_volume_usd_1d,
            "h24_volume_usd_7d": pool.h24_volume_usd_7d,
            "h24_volume_usd_30d": pool.h24_volume_usd_30d,
            "h24_tx_count_1d": pool.h24_tx_count_1d,
            "h24_tx_count_7d": pool.h24_tx_count_7d,
            "h24_tx_count_30d": pool.h24_tx_count_30d,
            "liquidity_threshold_usd": pool.liquidity_threshold_usd,
            "volume_threshold_usd": pool.volume_threshold_usd,
            "tx_count_threshold": pool.tx_count_threshold,
            "base_token_price_usd": pool.base_token_price_usd,
            "quote_token_price_usd": pool.quote_token_price_usd,
        },
        "timeline": timeline,
    }


# ---------------------------------------------------------------------------
# Tokens (list + detail)
# ---------------------------------------------------------------------------

def fetch_tokens(
    db: Session,
    launchpad: Optional[str] = None,
    status: Optional[str] = None,
    alive_only: bool = False,
    died_within_24h: bool = False,
    graduated_only: bool = False,
    search: Optional[str] = None,
    sort: str = "peak_liquidity_usd",
    order: str = "desc",
    page: int = 1,
    page_size: int = 50,
) -> Tuple[List[dict], int]:
    query = db.query(Token)
    if launchpad:
        query = query.filter(Token.launchpad == launchpad)
    if status:
        query = query.filter(Token.status == status)
    if alive_only:
        query = query.filter(Token.status == "alive")
    if graduated_only:
        query = query.filter(Token.graduated.is_(True))
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                Token.token_address.ilike(like),
                Token.name.ilike(like),
                Token.symbol.ilike(like),
            )
        )

    total = query.count()

    sort_col = getattr(Token, sort, Token.peak_liquidity_usd)
    if order == "asc":
        query = query.order_by(asc(sort_col))
    else:
        query = query.order_by(desc(sort_col))

    offset = (page - 1) * page_size
    rows = query.offset(offset).limit(page_size).all()

    # Attach current 24h pool metrics (summed across the token's pools; price and
    # price-change from its largest pool).
    addresses = [t.token_address for t in rows]
    pools_by_token: dict = {}
    if addresses:
        for p in db.query(Pool).filter(Pool.token_address.in_(addresses)).all():
            pools_by_token.setdefault(p.token_address, []).append(p)

    out: List[dict] = []
    for t in rows:
        died_24h = False
        lt = _ensure_aware(t.launch_time)
        if lt:
            died_24h = (_now() - lt).total_seconds() <= 86400 and t.status == "dead"

        pools = pools_by_token.get(t.token_address, [])
        best = max(
            pools,
            key=lambda p: p.reserve_usd_1d or p.initial_reserve_usd or p.h24_volume_usd_1d or 0,
            default=None,
        )
        volume_24h = sum((p.h24_volume_usd_1d or 0) for p in pools)
        trades_24h = sum((p.h24_transactions_1d or 0) for p in pools)

        out.append(
            {
                "token_address": t.token_address,
                "name": t.name,
                "symbol": t.symbol,
                "launchpad": t.launchpad,
                "launch_time": t.launch_time.isoformat() if t.launch_time else None,
                "current_liquidity": t.current_liquidity_usd,
                "peak_liquidity": t.peak_liquidity_usd,
                "drawdown_pct": t.drawdown_pct,
                "days_alive": t.days_alive,
                "price": best.base_token_price_usd if best else None,
                "volume_24h": round(volume_24h, 2),
                "trades_24h": trades_24h,
                "price_change_1h": best.price_change_1h if best else None,
                "price_change_2h": best.price_change_2h if best else None,
                "price_change_6h": best.price_change_6h if best else None,
                "price_change_24h": best.price_change_24h if best else None,
                "status": t.status,
                "graduated": t.graduated,
                "survived_1d": t.survived_1d,
                "survived_7d": t.survived_7d,
                "survived_30d": t.survived_30d,
                "survival_1d_source": t.survival_1d_source,
                "survival_7d_source": t.survival_7d_source,
                "survival_30d_source": t.survival_30d_source,
                "pool_count": len(t.all_pool_addresses or []),
                "died_within_24h": died_24h,
            }
        )
    return out, total


def fetch_token_detail(db: Session, address: str) -> Optional[dict]:
    token = db.query(Token).filter(Token.token_address == address).first()
    if not token:
        return None
    pools = (
        db.query(Pool)
        .filter(Pool.token_address == address)
        .order_by(Pool.pool_created_at.asc())
        .all()
    )
    pool_details = []
    for p in pools:
        snapshots = (
            db.query(LiquiditySnapshot)
            .filter(LiquiditySnapshot.pool_address == p.pool_address)
            .order_by(LiquiditySnapshot.timestamp.asc())
            .all()
        )
        created = p.pool_created_at
        timeline = []
        for s in snapshots:
            hours = (s.timestamp - created).total_seconds() / 3600.0 if created else 0.0
            timeline.append(
                {
                    "t": round(hours, 2),
                    "timestamp": s.timestamp.isoformat(),
                    "reserve_usd": s.reserve_usd,
                    "source": s.source,
                    "label": s.label,
                }
            )
        pool_details.append(
            {
                "pool_address": p.pool_address,
                "launchpad": p.launchpad,
                "pool_created_at": p.pool_created_at.isoformat() if p.pool_created_at else None,
                "initial_reserve_usd": p.initial_reserve_usd,
                "reserve_usd_1d": p.reserve_usd_1d,
                "reserve_usd_7d": p.reserve_usd_7d,
                "reserve_usd_30d": p.reserve_usd_30d,
                "survived_1d": p.survived_1d,
                "survived_7d": p.survived_7d,
                "survived_30d": p.survived_30d,
                "survival_1d_source": p.survival_1d_source,
                "survival_7d_source": p.survival_7d_source,
                "survival_30d_source": p.survival_30d_source,
                "h24_volume_usd_1d": p.h24_volume_usd_1d,
                "h24_volume_usd_7d": p.h24_volume_usd_7d,
                "h24_volume_usd_30d": p.h24_volume_usd_30d,
                "h24_tx_count_1d": p.h24_tx_count_1d,
                "h24_tx_count_7d": p.h24_tx_count_7d,
                "h24_tx_count_30d": p.h24_tx_count_30d,
                "timeline": timeline,
            }
        )
    return {
        "token": {
            "token_address": token.token_address,
            "name": token.name,
            "symbol": token.symbol,
            "launchpad": token.launchpad,
            "launch_time": token.launch_time.isoformat() if token.launch_time else None,
            "first_pool_address": token.first_pool_address,
            "all_pool_addresses": token.all_pool_addresses or [],
            "graduated": token.graduated,
            "survived_1d": token.survived_1d,
            "survived_7d": token.survived_7d,
            "survived_30d": token.survived_30d,
            "survival_1d_source": token.survival_1d_source,
            "survival_7d_source": token.survival_7d_source,
            "survival_30d_source": token.survival_30d_source,
            "current_liquidity": token.current_liquidity_usd,
            "peak_liquidity": token.peak_liquidity_usd,
            "drawdown_pct": token.drawdown_pct,
            "days_alive": token.days_alive,
            "status": token.status,
        },
        "pools": pool_details,
    }


# ---------------------------------------------------------------------------
# Cohorts
# ---------------------------------------------------------------------------

def fetch_cohorts(db: Session, launchpad: Optional[str] = None) -> List[dict]:
    query = db.query(Cohort)
    if launchpad:
        query = query.filter(Cohort.launchpad == launchpad)
    rows = query.order_by(Cohort.launchpad, Cohort.launch_week).all()
    out: List[dict] = []
    for c in rows:
        curve = []
        for day, key in ((1, "survived_1d"), (7, "survived_7d"), (30, "survived_30d")):
            mature = getattr(c, f"mature_{day}d")
            if not mature:
                continue
            curve.append(
                {
                    "day": day,
                    "alive_pct": _pct(getattr(c, key), c.cohort_size),
                    "survived": getattr(c, key),
                    "cohort_size": c.cohort_size,
                    "mature": mature,
                }
            )
        out.append(
            {
                "launchpad": c.launchpad,
                "launch_week": c.launch_week,
                "cohort_size": c.cohort_size,
                "survived_1d": c.survived_1d,
                "survived_7d": c.survived_7d,
                "survived_30d": c.survived_30d,
                "mature_1d": c.mature_1d,
                "mature_7d": c.mature_7d,
                "mature_30d": c.mature_30d,
                "survival_curve": curve,
            }
        )
    return out


def recompute_cohorts(db: Session, now: Optional[datetime] = None) -> int:
    """Build / refresh Cohort rows: launchpad + launch week."""
    now = now or _now()
    db.query(Cohort).delete()
    tokens = db.query(Token).all()
    groups: dict = {}
    for t in tokens:
        lt = _ensure_aware(t.launch_time)
        if not lt:
            continue
        week = lt.strftime("%G-W%V")  # ISO week
        key = (t.launchpad or "unknown", week)
        g = groups.setdefault(key, {"launchpad": t.launchpad or "unknown", "launch_week": week, "tokens": []})
        g["tokens"].append(t)

    count = 0
    for key, g in groups.items():
        tokens_ = g["tokens"]
        size = len(tokens_)
        c = Cohort(
            launchpad=g["launchpad"],
            launch_week=g["launch_week"],
            cohort_size=size,
        )
        for day in (1, 7, 30):
            reached = [
                t for t in tokens_
                if _ensure_aware(t.launch_time) and (_ensure_aware(t.launch_time) + timedelta(days=day)) <= now
            ]
            survived = [t for t in reached if getattr(t, f"survived_{day}d") is True]
            setattr(c, f"survived_{day}d", len(survived))
            setattr(c, f"mature_{day}d", len(reached) == size)
        db.add(c)
        count += 1
    db.commit()
    return count


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

def save_finding(db: Session, finding: dict) -> Finding:
    row = Finding(
        rule_name=finding["rule_name"],
        title=finding["title"],
        description=finding["description"],
        number=finding["number"],
        comparison=finding["comparison"],
        sample_size=finding["sample_size"],
        severity=finding.get("severity", "info"),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def fetch_findings(db: Session) -> List[dict]:
    rows = db.query(Finding).order_by(desc(Finding.created_at)).all()
    return [
        {
            "id": r.id,
            "rule_name": r.rule_name,
            "title": r.title,
            "description": r.description,
            "number": r.number,
            "comparison": r.comparison,
            "sample_size": r.sample_size,
            "severity": r.severity,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
