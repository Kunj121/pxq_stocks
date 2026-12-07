"""The composite score, its weights, and the flags that survive aggregation.

**Everything tunable lives in `WEIGHTS` and `factors.ANCHORS`.** Nothing else in
the engine encodes a preference.

What this score is: a structured, reproducible opinion. Same inputs, same number,
and every point traceable to a sub-metric and an anchor.

What it is not: a validated edge. These weights were set by judgement, not fitted
to forward returns, and no claim is made that a high score has predicted
anything. Earning that claim means building a cross-sectional panel and testing
out of sample — the alternative this engine deliberately did not take. Read the
bucket contributions and the flags; the headline number is a summary of them, not
evidence about the future.

A bucket with no data does not score zero — it drops out and the remaining
weights renormalise, with `weight_coverage` reporting how much of the intended
weight was actually available.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import attribution

WEIGHTS: dict[str, float] = {
    "growth":    0.25,
    "quality":   0.25,
    "valuation": 0.20,
    "surprise":  0.15,
    "news":      0.15,
}

BANDS = [(80, "strong"), (65, "good"), (50, "fair"), (35, "weak"), (0, "poor")]

#: An upcoming report inside this many days is flagged: it is the single largest
#: scheduled source of idiosyncratic risk and it dwarfs any of these factors.
EARNINGS_WARN_DAYS = 21


def composite(buckets: dict) -> dict:
    """Weight the bucket scores into 0-100, keeping every contribution visible."""
    available = {b: v for b, v in buckets.items() if v.get("score") is not None}
    if not available:
        return {"score": None, "band": "no data", "contributions": [],
                "weight_coverage": 0.0}
    total_w = sum(WEIGHTS[b] for b in available)
    score = sum(WEIGHTS[b] * available[b]["score"] for b in available) / total_w

    contributions = []
    for b, w in WEIGHTS.items():
        entry = buckets.get(b, {})
        contributions.append({
            "bucket": b, "weight": w,
            "score": entry.get("score"),
            "coverage": entry.get("coverage", "0/0"),
            "effective_weight": (w / total_w) if b in available else 0.0,
            "points": (w / total_w) * available[b]["score"] if b in available else 0.0,
        })
    band = next(name for cut, name in BANDS if score >= cut)
    return {"score": float(score), "band": band, "contributions": contributions,
            "weight_coverage": float(total_w)}


def flags(metrics: dict, buckets: dict, val: dict, attrib: dict,
          earnings: pd.DataFrame, rat: dict, snap: dict,
          news_scored: dict) -> list[dict]:
    """Concrete observations worth reading past the score.

    Each is `{level, text}` with `level` in `{"red", "amber", "green"}`. These
    are written against raw values, not sub-scores, because averaging inside a
    bucket is exactly what hides them: inventory outgrowing revenue by 40 points
    can be smoothed away by a strong margin in the same bucket.
    """
    out: list[dict] = []

    def add(level: str, text: str) -> None:
        out.append({"level": level, "text": text})

    inv = metrics.get("inventory_excess")
    if inv is not None:
        if inv > 25:
            add("red", f"Inventory grew {inv:+.0f}pp faster than revenue — "
                       "either demand is being front-run or it is a write-down risk")
        elif inv < -10:
            add("green", f"Inventory grew {abs(inv):.0f}pp slower than revenue — "
                         "shipping faster than restocking")

    ar = metrics.get("receivable_excess")
    if ar is not None and ar > 25:
        add("amber", f"Receivables grew {ar:+.0f}pp faster than revenue — "
                     "revenue is being recognised well ahead of cash collection")

    mt = metrics.get("margin_trend")
    if mt is not None:
        if mt <= -3:
            add("red", f"Net margin is {abs(mt):.1f}pp below its prior four-quarter median")
        elif mt >= 3:
            add("green", f"Net margin is {mt:.1f}pp above its prior four-quarter median")

    fc = metrics.get("fcf_conversion")
    if fc is not None:
        if fc < 0.5:
            add("red", f"Free cash flow is only {fc:.2f}x net income — "
                       "reported profit is not converting to cash")
        elif fc >= 0.9:
            add("green", f"Free cash flow is {fc:.2f}x net income — earnings are cash")

    accel = metrics.get("rev_accel")
    if accel is not None and accel < -20:
        add("amber", f"Revenue growth decelerated {abs(accel):.0f}pp year on year — "
                     "still growing, but off its own prior pace")

    if val.get("available") and val["pe"].get("available"):
        pe = val["pe"]
        if pe["percentile"] >= 85:
            add("amber", f"P/E of {pe['current']:.1f} sits at the {_ord(pe['percentile'])} "
                         f"percentile of its own {pe['observations']}-session history")
        elif pe["percentile"] <= 20:
            add("green", f"P/E of {pe['current']:.1f} sits at the {_ord(pe['percentile'])} "
                         f"percentile of its own {pe['observations']}-session history")
    for corr in val.get("split_corrections", []):
        add("amber", f"Share count before {corr['before']} was rebased for a "
                     f"{corr['note']} — as-reported facts were on a mixed split basis")

    br, avg = metrics.get("beat_rate"), metrics.get("avg_surprise")
    if br is not None and br >= 0.99 and avg is not None:
        add("green", f"Beat every reported quarter in the window, average {avg:+.1f}%")
    elif br is not None and br <= 0.4:
        add("red", f"Beat only {br:.0%} of reported quarters")

    if not earnings.empty:
        upcoming = earnings[earnings.eps_actual.isna()]
        if len(upcoming):
            when = upcoming.report_date.iloc[0]
            days = (when.normalize() - pd.Timestamp.now().normalize()).days
            if 0 <= days <= EARNINGS_WARN_DAYS:
                add("amber", f"Reports in {days} days ({when.date()}) — a scheduled "
                             "idiosyncratic event larger than any factor here")

    # Attribution: the point of the whole exercise is that a beta move is fine —
    # and that beta over-predicting the move is not fine, which is why the green
    # band is bounded above by OVERSHOOT rather than open-ended.
    for label in ("1m", "3m", "1y"):
        w = attrib.get("windows", {}).get(label)
        if not w or w.get("explained_share") is None:
            continue
        e, total, idio = w["explained_share"], w["total_pct"], w["idio_pct"]
        implied = w["market_pct"] + w["sector_pct"]
        if e > attribution.OVERSHOOT:
            add("red", f"{label}: market and sector implied {implied:+.0f}% but the name "
                       f"delivered {total:+.1f}% — {idio:+.1f}pp of own-name "
                       "underperformance against its own risk profile")
        elif e >= 0.8:
            add("green", f"{label} move of {total:+.1f}% is {e:.0%} market and sector "
                         "beta — no company-specific story required")
        elif e <= 0.2:
            add("amber", f"{label} move of {total:+.1f}% is {idio:+.1f}pp "
                         "idiosyncratic — this one is about the company")

    if rat and np.isfinite(rat.get("mean_price_target", np.nan)):
        price = _last_price(snap)
        if price:
            gap = (rat["mean_price_target"] / price - 1) * 100
            if gap < -5:
                add("amber", f"Trading {abs(gap):.0f}% above the mean analyst target of "
                             f"${rat['mean_price_target']:.0f}")
            elif gap > 25:
                add("green", f"Mean analyst target of ${rat['mean_price_target']:.0f} is "
                             f"{gap:.0f}% above the current price")

    for art in news_scored.get("material", [])[:3]:
        level = "green" if art["weight"] > 0 else "red"
        add(level, f"{art['date']}: {art['title'][:110]}")

    return out


def _ord(value: float) -> str:
    """`2` -> `2nd`. `f"{x:.0f}th"` renders the 2nd percentile as "2th"."""
    n = int(round(value))
    if n % 100 in (11, 12, 13):
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def _last_price(snap: dict) -> float | None:
    """Best available current price from the snapshot's session fields."""
    for key in ("close", "open", "high"):
        v = snap.get(key)
        if v and np.isfinite(v):
            return float(v)
    return None
