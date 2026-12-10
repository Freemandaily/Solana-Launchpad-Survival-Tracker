"""Rule-based findings detectors (I1 - I3).

Each detector returns a dict with rule_name, title, description, number,
comparison, sample_size and severity. run_findings() computes all detectors,
clears and repopulates the findings table, and returns the list.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import List

from sqlalchemy.orm import Session

from .config import DAYS_7, DAYS_30
from .db import fetch_survival_stats, fetch_tokens, save_finding, fetch_findings, recompute_tokens, _now, _ensure_aware
from .models import Token


def _pct(num, den):
    return round(100.0 * num / den, 2) if den else 0.0


def _week_key(dt: datetime) -> str:
    return dt.strftime("%G-W%V")


def detector_week_on_week_survival_drop(db: Session) -> dict:
    """I1: Week-on-week D7 survival drop across all tokens.

    Compares D7 survival % of tokens launched in the most recent complete week
    vs the previous week.
    """
    tokens = db.query(Token).all()
    weeks: dict = {}
    for t in tokens:
        if not t.launch_time or t.survived_7d is None:
            continue
        weeks.setdefault(_week_key(t.launch_time), []).append(t)

    sorted_weeks = sorted(weeks)
    if len(sorted_weeks) < 2:
        return {
            "rule_name": "week_on_week_survival_drop",
            "title": "Week-on-week D7 survival",
            "description": "Not enough complete weeks to compare.",
            "number": 0.0,
            "comparison": "N/A",
            "sample_size": 0,
            "severity": "info",
        }

    this_week = weeks[sorted_weeks[-1]]
    prev_week = weeks[sorted_weeks[-2]]
    this_surv = sum(1 for t in this_week if t.survived_7d is True)
    prev_surv = sum(1 for t in prev_week if t.survived_7d is True)
    this_pct = _pct(this_surv, len(this_week))
    prev_pct = _pct(prev_surv, len(prev_week))
    drop = round(prev_pct - this_pct, 2)

    return {
        "rule_name": "week_on_week_survival_drop",
        "title": "Week-on-week D7 survival change",
        "description": (
            f"D7 survival moved from {prev_pct}% (week {sorted_weeks[-2]}) to "
            f"{this_pct}% (week {sorted_weeks[-1]}) — a {drop} point "
            f"{'drop' if drop >= 0 else 'gain'}."
        ),
        "number": drop,
        "comparison": f"week {sorted_weeks[-2]} vs week {sorted_weeks[-1]}",
        "sample_size": len(this_week) + len(prev_week),
        "severity": "warning" if drop >= 10 else "info",
    }


def detector_launchpad_outlier(db: Session) -> dict:
    """I1: Launchpad outlier — D30 survival furthest from the median."""
    stats = fetch_survival_stats(db)
    if len(stats) < 3:
        return {
            "rule_name": "launchpad_outlier",
            "title": "Launchpad D30 survival outlier",
            "description": "Too few launchpads to detect an outlier.",
            "number": 0.0,
            "comparison": "N/A",
            "sample_size": len(stats),
            "severity": "info",
        }

    d30s = [s["survival_30d_pct"] for s in stats if s["reached_30"] if False]
    # Use reached counts already computed; recompute simply:
    pcts = [s["survival_30d_pct"] for s in stats]
    med = median(pcts)
    deviations = [(abs(p - med), s) for p, s in zip(pcts, stats)]
    deviations.sort(key=lambda x: -x[0])
    top_dev, top = deviations[0]
    direction = "above" if top["survival_30d_pct"] >= med else "below"

    return {
        "rule_name": "launchpad_outlier",
        "title": "Launchpad D30 survival outlier",
        "description": (
            f"{top['launchpad']} is the D30 survival outlier at "
            f"{top['survival_30d_pct']}%, {top_dev} points {direction} the "
            f"median of {med}%."
        ),
        "number": top["survival_30d_pct"],
        "comparison": f"{direction} median ({med}%)",
        "sample_size": len(stats),
        "severity": "warning",
    }


def detector_record_cohort(db: Session) -> dict:
    """I1: Record cohort — largest launch cohort observed."""
    tokens = db.query(Token).all()
    if not tokens:
        return {
            "rule_name": "record_cohort",
            "title": "Record launch cohort",
            "description": "No tokens tracked yet.",
            "number": 0.0,
            "comparison": "N/A",
            "sample_size": 0,
            "severity": "info",
        }
    weeks: dict = {}
    for t in tokens:
        if not t.launch_time:
            continue
        weeks.setdefault(_week_key(t.launch_time), 0)
        weeks[_week_key(t.launch_time)] += 1

    best_week = max(weeks, key=weeks.get)
    size = weeks[best_week]

    return {
        "rule_name": "record_cohort",
        "title": "Record launch cohort",
        "description": (
            f"The largest weekly launch cohort was {size} tokens "
            f"(week {best_week})."
        ),
        "number": float(size),
        "comparison": f"weekly cohorts, peak week {best_week}",
        "sample_size": len(tokens),
        "severity": "info",
    }


def detector_time_to_death_24h(db: Session) -> dict:
    """I3: Share of tokens that die within 24h of launch, per launchpad."""
    stats = fetch_survival_stats(db)
    if not stats:
        return {
            "rule_name": "time_to_death_24h",
            "title": "24h death rate",
            "description": "No launchpad data yet.",
            "number": 0.0,
            "comparison": "N/A",
            "sample_size": 0,
            "severity": "info",
        }

    rates = [(s["launchpad"], s) for s in stats]
    # Use overall: tokens dead within 24h / tokens that reached D1.
    tokens = db.query(Token).all()
    reached_d1 = [
        t for t in tokens
        if _ensure_aware(t.launch_time) and (_ensure_aware(t.launch_time) + timedelta(days=1)) <= _now()
    ]
    dead_24h = [
        t
        for t in reached_d1
        if t.status == "dead" and t.days_alive is not None and t.days_alive <= 1
    ]
    rate = _pct(len(dead_24h), len(reached_d1))

    return {
        "rule_name": "time_to_death_24h",
        "title": "Share of tokens dying within 24h",
        "description": (
            f"{_pct(len(dead_24h), len(reached_d1))}% of tokens that reached "
            f"day 1 died within 24 hours ({len(dead_24h)} of {len(reached_d1)})."
        ),
        "number": rate,
        "comparison": "dead within 24h vs reached day 1",
        "sample_size": len(reached_d1),
        "severity": "warning" if rate >= 50 else "info",
    }


def detector_graduation_rate_outlier(db: Session) -> dict:
    """I1: Launchpad with the highest graduation rate (outlier)."""
    stats = fetch_survival_stats(db)
    tokens = db.query(Token).all()
    by_lp: dict = {}
    for t in tokens:
        by_lp.setdefault(t.launchpad or "unknown", []).append(t)

    best = None
    best_rate = -1.0
    for lp, toks in by_lp.items():
        grads = sum(1 for t in toks if t.graduated)
        rate = _pct(grads, len(toks))
        if rate > best_rate:
            best_rate = rate
            best = (lp, grads, len(toks))

    if best is None:
        return {
            "rule_name": "graduation_rate_outlier",
            "title": "Graduation rate outlier",
            "description": "No graduation data yet.",
            "number": 0.0,
            "comparison": "N/A",
            "sample_size": 0,
            "severity": "info",
        }

    lp, grads, size = best
    return {
        "rule_name": "graduation_rate_outlier",
        "title": "Graduation rate outlier",
        "description": (
            f"{lp} has the highest graduation rate at {best_rate}% "
            f"({grads} of {size} tokens)."
        ),
        "number": best_rate,
        "comparison": "graduated vs launched, per launchpad",
        "sample_size": size,
        "severity": "info",
    }


def detector_early_signal_volume(db: Session) -> dict:
    """I2: Early signal — first-24h volume of D30 survivors vs dead tokens.

    Compares median peak liquidity (proxy for early strength) of tokens that
    survived D30 vs those that died.
    """
    tokens = db.query(Token).all()
    survivors = [t for t in tokens if t.survived_30d is True and t.peak_liquidity_usd]
    dead = [t for t in tokens if t.survived_30d is False and t.peak_liquidity_usd]

    if not survivors or not dead:
        return {
            "rule_name": "early_signal_volume",
            "title": "Early signal: survivor vs dead strength",
            "description": "Not enough mature D30 data to compare.",
            "number": 0.0,
            "comparison": "N/A",
            "sample_size": len(survivors) + len(dead),
            "severity": "info",
        }

    med_surv = median([t.peak_liquidity_usd for t in survivors])
    med_dead = median([t.peak_liquidity_usd for t in dead])
    ratio = round(med_surv / med_dead, 2) if med_dead else 0.0

    return {
        "rule_name": "early_signal_volume",
        "title": "Early signal: survivor vs dead peak liquidity",
        "description": (
            f"D30 survivors peak at a median of ${med_surv:,.0f} liquidity vs "
            f"${med_dead:,.0f} for dead tokens — a {ratio}x early-strength gap."
        ),
        "number": ratio,
        "comparison": "median peak liquidity, survivors vs dead",
        "sample_size": len(survivors) + len(dead),
        "severity": "info",
    }


def detector_low_d30_survival(db: Session) -> dict:
    """I3: Overall D30 survival rate across all mature tokens."""
    tokens = db.query(Token).all()
    reached = [
        t for t in tokens
        if _ensure_aware(t.launch_time) and (_ensure_aware(t.launch_time) + timedelta(days=DAYS_30)) <= _now()
    ]
    survived = [t for t in reached if t.survived_30d is True]
    rate = _pct(len(survived), len(reached))

    return {
        "rule_name": "low_d30_survival",
        "title": "Overall D30 survival rate",
        "description": (
            f"Only {rate}% of tokens that reached day 30 are still alive "
            f"({len(survived)} of {len(reached)} mature tokens)."
        ),
        "number": rate,
        "comparison": "alive at D30 vs reached D30",
        "sample_size": len(reached),
        "severity": "critical" if rate < 20 else "warning",
    }


DETECTORS = [
    detector_week_on_week_survival_drop,
    detector_launchpad_outlier,
    detector_record_cohort,
    detector_time_to_death_24h,
    detector_graduation_rate_outlier,
    detector_early_signal_volume,
    detector_low_d30_survival,
]


def run_findings(db: Session) -> List[dict]:
    """Run every detector, replace the findings table, return the findings."""
    # Ensure tokens have computed survival/status before detecting.
    try:
        recompute_tokens(db)
    except Exception:
        pass

    from .models import Finding

    db.query(Finding).delete()

    results: List[dict] = []
    for detector in DETECTORS:
        try:
            finding = detector(db)
        except Exception as exc:  # pragma: no cover - never fail the whole feed
            finding = {
                "rule_name": detector.__name__,
                "title": detector.__name__,
                "description": f"Detector error: {exc}",
                "number": 0.0,
                "comparison": "N/A",
                "sample_size": 0,
                "severity": "info",
            }
        row = save_finding(db, finding)
        results.append(
            {
                "id": row.id,
                "rule_name": row.rule_name,
                "title": row.title,
                "description": row.description,
                "number": row.number,
                "comparison": row.comparison,
                "sample_size": row.sample_size,
                "severity": row.severity,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
        )
    return results
