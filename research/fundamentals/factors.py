"""Factors — raw fundamentals into bucket sub-scores on a 0-100 scale.

Every sub-metric passes through `scale()` against explicit anchor points. The
anchors are the opinion in this engine, and keeping them in one visible table is
the point: a reader who disagrees can move a number and see what it does, which
is impossible when the judgement is buried in a z-score.

Why anchors and not cross-sectional ranks: this engine scores **one name at a
time**. A z-score needs a universe, and a universe pulled through a
manual-two-step MCP lane is not something a single-ticker run can assemble. So a
sub-score is "good against an absolute yardstick", not "good against peers" —
and that is a real limitation, stated rather than papered over. Valuation is the
exception: it scores against the name's *own* history, which needs no universe.

A metric the store cannot supply is `None`, never zero. A bucket renormalises
over the sub-metrics it actually has and reports its own coverage, so a missing
SEC lane reads as "quality measured on 2 of 6 inputs" instead of a quietly
terrible quality score.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import sources as S

# --------------------------------------------------------------------------- #
# The opinion: anchor tables. (raw metric value, score out of 100), ascending.
# --------------------------------------------------------------------------- #

ANCHORS: dict[str, list[tuple[float, float]]] = {
    # Growth — percent year on year unless noted.
    "rev_yoy":        [(-25, 0), (-5, 20), (5, 40), (20, 60), (45, 80), (90, 95), (150, 100)],
    "rev_cagr_3y":    [(-10, 0), (0, 20), (10, 45), (25, 65), (50, 85), (100, 100)],
    "rev_accel":      [(-50, 5), (-20, 25), (-5, 42), (0, 50), (10, 65), (30, 85), (60, 100)],
    "ni_yoy":         [(-40, 0), (-10, 22), (5, 42), (25, 62), (60, 82), (120, 97)],
    # Quality — percent, ratio for conversion.
    "net_margin":     [(-5, 0), (2, 18), (8, 35), (15, 50), (25, 68), (40, 85), (60, 100)],
    "margin_trend":   [(-10, 5), (-3, 28), (0, 50), (2, 65), (6, 85), (12, 100)],
    "fcf_conversion": [(-0.2, 0), (0.2, 20), (0.5, 40), (0.75, 60), (0.95, 80), (1.2, 95)],
    "roe":            [(-5, 0), (5, 22), (12, 42), (20, 60), (35, 80), (60, 97)],
    # Working-capital discipline: inventory or receivables growing faster than
    # revenue is the classic early warning, so these are excess-growth in
    # percentage points and score *down*.
    "inventory_excess": [(-30, 90), (-10, 75), (0, 60), (15, 42), (40, 22), (80, 5)],
    "receivable_excess": [(-30, 88), (-10, 72), (0, 58), (15, 42), (40, 24), (80, 8)],
    # Valuation — own-history percentile (cheap = low percentile = high score).
    "pe_percentile":  [(0, 100), (20, 82), (40, 62), (60, 42), (80, 22), (100, 0)],
    "ps_percentile":  [(0, 100), (20, 82), (40, 62), (60, 42), (80, 22), (100, 0)],
    "fcf_yield":      [(-1, 0), (0.5, 18), (1.5, 35), (3, 55), (5, 75), (8, 95)],
    # Surprise.
    "beat_rate":      [(0, 0), (0.4, 30), (0.6, 50), (0.8, 72), (1.0, 92)],
    "avg_surprise":   [(-12, 0), (-2, 28), (2, 48), (6, 66), (12, 84), (25, 98)],
    "surprise_trend": [(-15, 8), (-5, 30), (0, 50), (5, 68), (12, 88)],
    # News — net signed topic weight per 10 articles. A *density*, not a total:
    # a raw sum scales with coverage, so a mega-cap carrying 300 mostly-neutral
    # articles out-scored a small cap with two genuine upgrades purely on volume.
    "news_net":       [(-3, 5), (-1.2, 25), (-0.2, 44), (0.2, 56), (1.2, 74), (3, 92), (6, 100)],
}

#: Signed weight per news topic. Only topics that carry a direction get one;
#: `Tech`, `News`, `Equities` and the other shelf tags are 0 by omission.
#:
#: `guidance` is deliberately 0. The tag says a company said something about the
#: future, not whether it was raised or cut, and guessing the sign from a tag is
#: exactly the sort of invented signal the degenerate vendor-sentiment field
#: already demonstrated. Direction there has to come from reading the headline.
TOPIC_WEIGHTS: dict[str, float] = {
    "buybacks": 2.0, "earnings beats": 2.0, "upgrades": 1.5, "contracts": 1.0,
    "dividends": 0.6, "initiation": 0.5, "long ideas": 0.4, "reiteration": 0.2,
    "price target": 0.3, "m&a": 0.3,
    "guidance": 0.0,
    "short ideas": -0.5, "regulations": -0.8, "short sellers": -0.8,
    "legal": -1.0, "termination": -1.0, "offerings": -1.5, "downgrades": -1.5,
    "earnings misses": -2.0,
}

BUCKET_METRICS = {
    "growth": ["rev_yoy", "rev_cagr_3y", "rev_accel", "ni_yoy"],
    "quality": ["net_margin", "margin_trend", "fcf_conversion", "roe",
                "inventory_excess", "receivable_excess"],
    "valuation": ["pe_percentile", "ps_percentile", "fcf_yield"],
    "surprise": ["beat_rate", "avg_surprise", "surprise_trend"],
    "news": ["news_net"],
}

LABELS = {
    "rev_yoy": "Revenue YoY", "rev_cagr_3y": "Revenue 3y CAGR",
    "rev_accel": "Revenue acceleration", "ni_yoy": "Net income YoY",
    "net_margin": "Net margin", "margin_trend": "Margin trend",
    "fcf_conversion": "FCF conversion", "roe": "Return on equity",
    "inventory_excess": "Inventory vs revenue", "receivable_excess": "Receivables vs revenue",
    "pe_percentile": "P/E vs own history", "ps_percentile": "P/S vs own history",
    "fcf_yield": "FCF yield", "beat_rate": "EPS beat rate",
    "avg_surprise": "Average surprise", "surprise_trend": "Surprise trend",
    "news_net": "Net topic signal",
}

UNITS = {
    "rev_yoy": "%", "rev_cagr_3y": "%", "rev_accel": "pp", "ni_yoy": "%",
    "net_margin": "%", "margin_trend": "pp", "fcf_conversion": "x", "roe": "%",
    "inventory_excess": "pp", "receivable_excess": "pp",
    "pe_percentile": "pct", "ps_percentile": "pct", "fcf_yield": "%",
    "beat_rate": "", "avg_surprise": "%", "surprise_trend": "pp", "news_net": "",
}


def scale(value: float | None, anchors: list[tuple[float, float]]) -> float | None:
    """Piecewise-linear map onto 0-100, clamped at both ends."""
    if value is None or not np.isfinite(value):
        return None
    xs = [a[0] for a in anchors]
    ys = [a[1] for a in anchors]
    return float(np.clip(np.interp(value, xs, ys), 0, 100))


def _yoy(series: pd.Series, periods: int = 4) -> float | None:
    """Percent change over `periods` steps, guarding a non-positive base."""
    if len(series) <= periods:
        return None
    now, then = series.iloc[-1], series.iloc[-1 - periods]
    if not (then > 0) or not np.isfinite(now):
        return None
    return float((now / then - 1) * 100)


def _ttm(series: pd.Series, offset: int = 0) -> float | None:
    """Sum of four consecutive quarters ending `offset` back from the latest."""
    end = len(series) - offset
    if end < 4:
        return None
    return float(series.iloc[end - 4:end].sum())


def _latest(series: pd.Series) -> float | None:
    clean = series.dropna()
    return float(clean.iloc[-1]) if len(clean) else None


def raw_metrics(ticker: str, snap: dict, val: dict, news: pd.DataFrame) -> dict:
    """Every sub-metric's raw value, before scaling. `None` where unavailable."""
    q = S.financials(ticker, "quarterly")
    facts = S.sec_facts(ticker)
    earn = S.earnings(ticker)
    m: dict[str, float | None] = {}

    # ---- Growth -----------------------------------------------------------
    if not q.empty:
        rev, ni = q.revenue, q.net_income
        m["rev_yoy"] = _yoy(rev)
        m["ni_yoy"] = _yoy(ni)
        ttm_now, ttm_3y = _ttm(rev), _ttm(rev, offset=12)
        m["rev_cagr_3y"] = (float(((ttm_now / ttm_3y) ** (1 / 3) - 1) * 100)
                            if ttm_now and ttm_3y and ttm_3y > 0 else None)
        prior = _yoy(rev.iloc[:-4]) if len(rev) > 8 else None
        m["rev_accel"] = (m["rev_yoy"] - prior
                          if m.get("rev_yoy") is not None and prior is not None else None)
        # ---- Quality (income statement) -----------------------------------
        m["net_margin"] = _latest(q.net_margin)
        if len(q) >= 5:
            base = float(q.net_margin.iloc[-5:-1].median())
            m["margin_trend"] = (m["net_margin"] - base
                                 if m["net_margin"] is not None else None)

    # ---- Quality (cash flow and balance sheet, SEC lane) ------------------
    ocf = S.fact_series(facts, "NetCashProvidedByUsedInOperatingActivities")
    capex = S.fact_series_any(facts, S.CAPEX_CONCEPTS)
    ni_fy = S.fact_series(facts, "NetIncomeLoss")
    equity = S.fact_series(facts, "StockholdersEquity")

    fcf = None
    if len(ocf) and len(capex):
        common = ocf.index.intersection(capex.index)
        if len(common):
            last = sorted(common)[-1]
            fcf = float(ocf[last] - capex[last])
            base_ni = float(ni_fy[last]) if last in ni_fy.index else None
            m["fcf_conversion"] = (fcf / base_ni if base_ni and base_ni > 0 else None)
    elif len(ocf):
        m["fcf_conversion"] = None

    if len(equity):
        ttm_ni = _ttm(q.net_income) if not q.empty else None
        book = float(equity.iloc[-1])
        m["roe"] = float(ttm_ni / book * 100) if ttm_ni and book > 0 else None

    # Working-capital discipline compares a balance-sheet level against revenue
    # over the same two fiscal years. Revenue comes from the *vendor annuals*,
    # not the facts: AMD tags no `Revenues` concept at all, so keying this on the
    # SEC series dropped both metrics for that filer with no error raised. The
    # annuals are normalised across filers and their period ends line up with
    # the instant facts exactly.
    annual = S.financials(ticker, "annual")
    rev_at = ({pd.Timestamp(r.period_end_date).normalize(): r.revenue
               for r in annual.itertuples()} if not annual.empty else {})
    inv = S.fact_series(facts, "InventoryNet")
    ar = S.fact_series(facts, "AccountsReceivableNetCurrent")
    for key, series in (("inventory_excess", inv), ("receivable_excess", ar)):
        if len(series) < 2:
            continue
        now_d = pd.Timestamp(series.index[-1]).normalize()
        prev_d = pd.Timestamp(series.index[-2]).normalize()
        if now_d not in rev_at or prev_d not in rev_at:
            continue
        if not (series.iloc[-2] > 0 and rev_at[prev_d] > 0):
            continue
        g = (series.iloc[-1] / series.iloc[-2] - 1) * 100
        r = (rev_at[now_d] / rev_at[prev_d] - 1) * 100
        m[key] = float(g - r)

    # ---- Valuation --------------------------------------------------------
    if val.get("available"):
        if val["pe"].get("available"):
            m["pe_percentile"] = val["pe"]["percentile"]
        if val["ps"].get("available"):
            m["ps_percentile"] = val["ps"]["percentile"]
    mcap = snap.get("market_cap")
    m["fcf_yield"] = (float(fcf / mcap * 100)
                      if fcf is not None and mcap and mcap > 0 else None)

    # ---- Surprise ---------------------------------------------------------
    reported = earn[earn.eps_actual.notna()] if not earn.empty else pd.DataFrame()
    if len(reported):
        m["beat_rate"] = float(reported.beat.astype(float).mean())
        sur = reported.surprise_pct.dropna()
        m["avg_surprise"] = float(sur.mean()) if len(sur) else None
        if len(sur) >= 6:
            m["surprise_trend"] = float(sur.iloc[-3:].mean() - sur.iloc[:-3].mean())

    # ---- News -------------------------------------------------------------
    scored = score_news(news)
    m["news_net"] = scored["density"] if scored["articles"] else None
    return m, scored


def score_news(news: pd.DataFrame) -> dict:
    """Net signed topic weight over the window, plus the articles that carried it.

    Topic strings arrive as HTML-escaped display names (`M&amp;A`, `Econ #s`),
    not the UPPER_SNAKE filter values, so they are unescaped and lowercased
    before lookup.
    """
    if news is None or news.empty:
        return {"net": 0.0, "density": 0.0, "articles": 0,
                "material": [], "topic_counts": {}}
    material, counts, net = [], {}, 0.0
    for row in news.itertuples():
        weight, hit = 0.0, []
        for topic in str(row.topics or "").split(";"):
            key = topic.strip().replace("&amp;", "&").lower()
            if not key:
                continue
            w = TOPIC_WEIGHTS.get(key)
            if w is None:
                continue
            counts[key] = counts.get(key, 0) + 1
            if w != 0.0:
                weight += w
                hit.append(key)
        net += weight
        if weight != 0.0:
            material.append({"id": int(row.id), "ts": row.ts.isoformat(),
                             "date": str(row.ts.date()), "title": row.title,
                             "weight": round(weight, 2), "topics": hit})
    # Ordered by how much each article actually moved the score, then recency —
    # the flag list takes the top few, and sorting by recency alone buried a
    # $150B buyback under three same-day "Long Ideas" pieces.
    material.sort(key=lambda a: (-abs(a["weight"]), a["ts"]), reverse=False)
    return {"net": float(net),
            "density": float(net / len(news) * 10),
            "articles": int(len(news)), "material": material,
            "topic_counts": dict(sorted(counts.items(), key=lambda kv: -kv[1]))}


def buckets(metrics: dict) -> dict:
    """Sub-scores grouped into buckets, each with its own coverage."""
    out = {}
    for bucket, keys in BUCKET_METRICS.items():
        rows = []
        for k in keys:
            raw = metrics.get(k)
            rows.append({"key": k, "label": LABELS[k], "unit": UNITS[k],
                         "raw": raw, "score": scale(raw, ANCHORS[k])})
        have = [r["score"] for r in rows if r["score"] is not None]
        out[bucket] = {
            "score": float(np.mean(have)) if have else None,
            "coverage": f"{len(have)}/{len(rows)}",
            "covered": len(have), "total": len(rows), "metrics": rows,
        }
    return out
