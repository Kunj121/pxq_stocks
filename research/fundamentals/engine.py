"""Orchestration — one ticker in, a scored panel and a dashboard payload out.

    from research.fundamentals import engine
    payload = engine.run("NVDA")

Writes three artefacts:

* `data/fundamentals/<TICKER>/panel_<date>.parquet` — the quarterly fundamental
  panel with the derived per-quarter ratios. Parquet, per the repo default.
* `data/fundamentals/<TICKER>/valuation_<date>.parquet` — the reconstructed
  daily multiple history.
* `out/fundamentals/<TICKER>_<date>.json` — the dashboard payload.

The payload carries a `limits` list. It is not decoration: every one of those
entries is a place where the honest answer is "this number is weaker than it
looks", and the dashboard renders them alongside the score rather than in a
footnote nobody opens.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from . import attribution, factors, score as scoring, sources as S, valuation
from .sources import ROOT

OUT = ROOT / "out" / "fundamentals"

#: Weekly is enough resolution for a multi-year multiple chart and keeps the
#: payload small enough to embed in the page rather than fetch.
CHART_FREQ = "W-FRI"


def _clean(obj):
    """JSON-safe: numpy scalars to python, NaN/inf to None, timestamps to ISO."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        return float(obj) if np.isfinite(obj) else None
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if obj is pd.NA or obj is pd.NaT:
        return None
    return obj


def quarterly_panel(ticker: str) -> pd.DataFrame:
    """Reported quarters with the derived ratios, oldest first."""
    q = S.financials(ticker, "quarterly")
    if q.empty:
        return q
    panel = valuation.known_as_of(q, S.earnings(ticker))
    panel["gross_margin"] = panel.gross_profit / panel.revenue * 100
    panel["revenue_yoy"] = panel.revenue.pct_change(4) * 100
    panel["net_income_yoy"] = panel.net_income.pct_change(4) * 100
    panel["revenue_ttm"] = panel.revenue.rolling(4).sum()
    panel["net_income_ttm"] = panel.net_income.rolling(4).sum()
    panel["net_margin_ttm"] = panel.net_income_ttm / panel.revenue_ttm * 100
    return panel


def label_events(events: list[dict], earnings: pd.DataFrame,
                 news: pd.DataFrame) -> list[dict]:
    """Attach a probable cause to each idiosyncratic day.

    An unexplained residual is only half an answer. Earnings take precedence
    over news because the timing is unambiguous: a report published after the
    close on day T moves day T+1, so the window is the event date or the session
    before it. Failing that, the day's own headlines are offered — as a
    *candidate*, not a cause. Correlating a move with the day's news does not
    establish that the news caused it, and the label says "headline that day"
    rather than asserting more than the data supports.
    """
    if not events:
        return events
    reported = (earnings[earnings.eps_actual.notna()]
                if not earnings.empty else pd.DataFrame())
    by_day: dict[str, list[str]] = {}
    if news is not None and not news.empty:
        for row in news.itertuples():
            by_day.setdefault(str(row.ts.date()), []).append(row.title)

    out = []
    for ev in events:
        day = pd.Timestamp(ev["date"])
        cause, kind = None, None
        if len(reported):
            gap = (day - reported.report_date).dt.days
            near = reported[(gap >= 0) & (gap <= 1)]
            if len(near):
                r = near.iloc[-1]
                cause = (f"Q{int(r.quarter)} FY{int(r.fiscal_year)} reported "
                         f"{r.report_date.date()} — EPS {r.eps_actual:.2f} vs "
                         f"{r.eps_estimate:.2f} est ({r.surprise_pct:+.1f}%)")
                kind = "earnings"
        if cause is None:
            heads = by_day.get(ev["date"]) or by_day.get(
                str((day - pd.Timedelta(days=1)).date())) or []
            if heads:
                cause, kind = heads[0], "headline that day"
        out.append({**ev, "cause": cause, "cause_kind": kind})
    return out


def _limits(ticker: str, val: dict, buckets: dict, attrib: dict,
            news_scored: dict, absent: list[str], check: dict) -> list[str]:
    """Every material weakness in the inputs behind this run."""
    out = []
    if check.get("ok") is False:
        bad = ", ".join(f"{m['period_end']} (off {m['delta']:,.0f})"
                        for m in check["mismatches"])
        out.append(f"INPUTS DISAGREE: SEC net income does not reconcile to the "
                   f"vendor annuals for {bad}. Treat every figure here as suspect "
                   f"until the store is re-pulled.")
    elif check.get("ok") is None:
        out.append(f"Inputs unverified: {check.get('reason', 'cross-check unavailable')}.")
    out += [
        "Weights are judgement, not fitted to forward returns — the score is a "
        "structured opinion, not evidence of future performance.",
        "Sub-scores are absolute (anchor tables), not peer-relative. A single-ticker "
        "run has no universe to rank against.",
        "News direction comes from topic tags. The vendor's per-ticker sentiment field "
        "is effectively unpopulated and is deliberately unused.",
    ]
    if absent:
        out.append(f"Store is missing {', '.join(absent)} — affected sub-metrics are "
                   "excluded, not scored as zero.")
    thin = [b for b, v in buckets.items() if v["covered"] < v["total"]]
    if thin:
        out.append("Partial coverage in " + ", ".join(
            f"{b} ({buckets[b]['coverage']})" for b in thin) + ".")
    if val.get("available"):
        out.append(f"Valuation history is reconstructed, not vendor-served: "
                   f"{val['shares_basis']}.")
        if val.get("split_corrections"):
            out.append("Share counts were rebased across a detected split; as-reported "
                       "SEC facts arrived on a mixed basis.")
        out.append(val["pb_note"])
    else:
        out.append(f"No valuation history: {val.get('reason', 'unavailable')}.")
    if attrib.get("peer") is None:
        out.append("No sector ETF mapped for this name — attribution is market-only "
                   "and the sector term is identically zero.")
    out.append(f"Cash-flow and balance-sheet facts come from annual 10-K filings only, "
               f"so working-capital and FCF metrics are year-over-year, not quarterly.")
    if news_scored.get("articles"):
        out.append(f"News window carries {news_scored['articles']} articles; a busy "
                   "mega-cap saturates the page limit, so the window may be shorter "
                   "than requested.")
    n_events = len(attrib.get("events", []))
    unexplained = sum(1 for e in attrib.get("events", []) if not e.get("cause"))
    if n_events:
        out.append(f"{unexplained} of {n_events} idiosyncratic days carry no candidate "
                   "cause: earnings are matched across the full reported history, but "
                   "headline matching only reaches back as far as the news window.")
        out.append("A headline on the same day as a move is a candidate, not a proven "
                   "cause — the engine never claims the former implies the latter.")
    return out


def run(ticker: str, *, news_days: int = 30, write: bool = True) -> dict:
    """Pull, derive, score and package one ticker."""
    ticker = ticker.upper()
    S.require(ticker)
    absent = S.missing(ticker)

    snap = S.snapshot(ticker)
    peer = S.peer_etf(snap)
    earn = S.earnings(ticker)
    rat = S.ratings(ticker)

    check = S.validate(ticker)
    val = valuation.history(ticker, snap)
    attrib = attribution.decompose(ticker, peer)

    try:
        news = S.news(ticker, days=news_days)
    except Exception as exc:                       # the feed must not sink the run
        news = pd.DataFrame(columns=["id", "ts", "title", "topics"])
        absent = absent + [f"news ({type(exc).__name__})"]

    metrics, news_scored = factors.raw_metrics(ticker, snap, val, news)
    buckets = factors.buckets(metrics)
    total = scoring.composite(buckets)

    price = None
    if val.get("available"):
        price = float(val["series"].close.dropna().iloc[-1])
        snap = dict(snap, close=price)
    flags = scoring.flags(metrics, buckets, val, attrib, earn, rat, snap, news_scored)

    panel = quarterly_panel(ticker)
    today = date.today().isoformat()

    # Chart series: revenue and margin per quarter, multiples weekly.
    rev_chart = [] if panel.empty else [
        {"period_end": str(r.period_end_date.date()),
         "label": f"FY{int(r.fiscal_year)}Q{int(r.fiscal_quarter)}"
                  if pd.notna(r.fiscal_quarter) else f"FY{int(r.fiscal_year)}",
         "revenue": r.revenue, "net_margin": r.net_margin,
         "gross_margin": r.gross_margin, "revenue_yoy": r.revenue_yoy}
        for r in panel.itertuples()]

    mult_chart = []
    if val.get("available"):
        weekly = val["series"].resample(CHART_FREQ).last().dropna(subset=["close"])
        mult_chart = [{"date": str(i.date()), "close": r.close,
                       "pe": r.pe if np.isfinite(r.pe) else None,
                       "ps": r.ps if np.isfinite(r.ps) else None}
                      for i, r in weekly.iterrows()]

    news_daily: dict[str, int] = {}
    if not news.empty:
        counts = news.groupby(news.ts.dt.date).size()
        news_daily = {str(k): int(v) for k, v in counts.items()}

    payload = {
        "ticker": ticker,
        "generated": today,
        "profile": {
            "sector": snap.get("sector"), "industry": snap.get("industry"),
            "ceo": snap.get("ceo"), "employees": snap.get("num_employees"),
            "market_cap": snap.get("market_cap"), "price": price,
            "peer_etf": peer, "market_date": snap.get("market_date"),
            "high_52": snap.get("high_52_weeks"), "low_52": snap.get("low_52_weeks"),
            "vendor_pe": snap.get("pe_ratio"), "vendor_pb": snap.get("pb_ratio"),
            "dividend_yield": snap.get("dividend_yield"),
        },
        "score": total,
        "weights": scoring.WEIGHTS,
        "buckets": buckets,
        "metrics": metrics,
        "attribution": {**attrib,
                        "events": label_events(attrib.get("events", []), earn, news)},
        "valuation": {k: v for k, v in val.items() if k != "series"},
        "revenue_history": rev_chart,
        "multiple_history": mult_chart,
        "earnings": [] if earn.empty else [
            {"label": f"FY{int(r.fiscal_year)}Q{int(r.quarter)}",
             "report_date": str(r.report_date.date()),
             "estimate": r.eps_estimate, "actual": r.eps_actual,
             "surprise_pct": r.surprise_pct,
             "beat": None if pd.isna(r.beat) else bool(r.beat)}
            for r in earn.itertuples()],
        "ratings": rat,
        "news": {"window_days": news_days, **news_scored, "daily": news_daily},
        "flags": flags,
        "integrity": check,
        "limits": _limits(ticker, val, buckets, attrib, news_scored, absent, check),
    }

    if write:
        store = S.dir_for(ticker)
        if not panel.empty:
            panel.to_parquet(store / f"panel_{today}.parquet", index=False)
        if val.get("available"):
            val["series"].to_parquet(store / f"valuation_{today}.parquet")
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{ticker}_{today}.json").write_text(json.dumps(_clean(payload), indent=1))

    return payload
