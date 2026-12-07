"""Sector rotation on news: Benzinga guidance headlines rolled up to GICS sectors.

The stock-level signal is research/fundamental_ls's guidance_vs_consensus: the sign of each
name's latest guidance line against the consensus estimate in the headline, within 92 days
(+1 above, -1 below). It carries IC +0.022 (t 3.7) across names. Here it is aggregated per
sector and month-end and traded through the sector SPDR. Fixed before looking:

  N1  breadth   = equal-weight mean of guidance_vs_consensus over the sector's guided names
  N2  revision  = breadth - breadth three months earlier

Outcome: next-month SPDR return minus the average of the covered SPDRs. Coverage is the
modelling universe, so 8 sectors (no Financials, Real Estate, Utilities); XLC from 2018-07.
A sector-month needs >= MIN_NAMES guided names.

    python research/sector_mom/news_rotation.py
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out" / "sector_mom"
SIGNAL = ROOT / "out" / "fundamental_ls" / "guidance_signal_model.parquet"
CLOSE = ROOT / "data" / "sector_mom" / "close_adj_1Day.parquet"
ETF = {"Information Technology": "XLK", "Health Care": "XLV", "Industrials": "XLI", "Energy": "XLE",
       "Consumer Discretionary": "XLY", "Consumer Staples": "XLP", "Materials": "XLB",
       "Communication Services": "XLC"}
MIN_NAMES = 10
TOP = 2
COST = 0.0005


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return x.mean() / x.std(ddof=1) * math.sqrt(len(x)) if len(x) > 2 else np.nan


def perf(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    return {"CAGR %": 100 * (eq.iloc[-1] ** (12 / len(r)) - 1), "vol %": 100 * r.std() * math.sqrt(12),
            "Sharpe": r.mean() / r.std() * math.sqrt(12), "MDD %": 100 * (eq / eq.cummax() - 1).min(), "months": len(r)}


def build() -> pd.DataFrame:
    g = pd.read_parquet(SIGNAL).reset_index()
    g = g[g.gics_sector.isin(ETF)]
    agg = g.groupby(["month_end", "gics_sector"]).agg(
        breadth=("guidance_vs_consensus", "mean"), n_guided=("guidance_vs_consensus", "count"),
        n_names=("symbol", "size"), up=("guidance_vs_consensus", lambda x: (x > 0).sum()),
        down=("guidance_vs_consensus", lambda x: (x < 0).sum())).reset_index()
    agg.loc[agg.n_guided < MIN_NAMES, "breadth"] = np.nan
    agg = agg.sort_values("month_end")
    agg["revision"] = agg.breadth - agg.groupby("gics_sector").breadth.shift(3)
    agg["sym"] = agg.gics_sector.map(ETF)

    close = pd.read_parquet(CLOSE)
    m = close.groupby(close.index.to_period("M")).last()
    m.index = m.index.to_timestamp("M")
    fwd = (m.shift(-1) / m - 1).stack().rename("fwd").reset_index().rename(columns={"level_0": "month", "level_1": "sym"})
    fwd.columns = ["month", "sym", "fwd"]
    spy = (m.SPY.shift(-1) / m.SPY - 1).rename("spy_fwd")
    agg["month"] = agg.month_end.dt.to_period("M").dt.to_timestamp("M")
    p = agg.merge(fwd, on=["month", "sym"], how="inner").join(spy, on="month")
    p = p[~((p.sym == "XLC") & (p.month < "2018-07-31"))].dropna(subset=["fwd"])
    p["fwd_rel"] = p.fwd - p.groupby("month").fwd.transform("mean")
    return p


def main() -> int:
    p = build()
    p.to_parquet(OUT / "news_rotation_panel.parquet", index=False)
    print(f"{p.month.nunique()} months {p.month.min():%Y-%m} -> {p.month.max():%Y-%m}; "
          f"median guided names per sector-month {int(p.n_guided.median())}")
    print("\nCoverage / average breadth by sector:")
    print(p.groupby("sym").agg(months=("month", "nunique"), guided=("n_guided", "median"),
                               breadth=("breadth", "mean")).round(3).to_string())
    for f in ("breadth", "revision"):
        ic = p.dropna(subset=[f]).groupby("month").apply(
            lambda g: g[f].corr(g.fwd_rel, method="spearman") if g[f].notna().sum() >= 5 else np.nan).dropna()
        def sp(g):
            g = g.dropna(subset=[f]).sort_values(f)
            return g.fwd.tail(TOP).mean() - g.fwd.head(TOP).mean() if len(g) >= 2 * TOP else np.nan
        s = p.groupby("month").apply(sp).dropna()
        h = s.index[len(s) // 2]
        print(f"\n{f}: rank IC {ic.mean():+.3f} (t {tstat(ic):+.2f}, {len(ic)} mo, hit {(ic > 0).mean():.0%})   "
              f"top{TOP}-bottom{TOP} {100 * s.mean():+.2f}%/mo (t {tstat(s):+.2f})   "
              f"halves {100 * s[s.index < h].mean():+.2f} / {100 * s[s.index >= h].mean():+.2f}")
        yr = s.groupby(s.index.year).mean().mul(100).round(2)
        print("   by year %/mo:", yr.to_dict())

    print(f"\nRotation: long the top {TOP} sectors by guidance breadth, monthly, {COST * 1e4:.0f} bp per one-way turnover")
    rets, ew, spy_r, prev, picks = {}, {}, {}, None, {}
    for d, g in p.dropna(subset=["breadth"]).groupby("month"):
        g = g.sort_values("breadth", ascending=False)
        w = pd.Series(1 / TOP, index=g.sym.head(TOP))
        turn = 0.5 * (w.reindex(g.sym, fill_value=0) - (prev.reindex(g.sym, fill_value=0) if prev is not None else 0)).abs().sum()
        rets[d] = (g.set_index("sym").fwd.reindex(w.index) * w).sum() - 2 * COST * turn
        ew[d], spy_r[d], prev, picks[d] = g.fwd.mean(), g.spy_fwd.iloc[0], w, ",".join(w.index)
    res = pd.DataFrame({f"top{TOP} by guidance breadth": rets, "equal-weight covered sectors": ew, "SPY": spy_r})
    print(pd.DataFrame({k: perf(v) for k, v in res.items()}).T.round(2).to_string())
    x = res.iloc[:, 0] - res.iloc[:, 1]
    print(f"  top{TOP} - EW: {100 * x.mean():+.2f}%/mo (t {tstat(x):+.2f})")
    print("  most-picked:", pd.Series(",".join(picks.values()).split(",")).value_counts().to_dict())
    last = p[p.month == p.month.max()].sort_values("breadth", ascending=False)
    print(f"\nLatest month-end in the signal ({p.month.max():%Y-%m}):")
    print(last[["sym", "gics_sector", "breadth", "up", "down", "n_guided", "revision"]].round(3).to_string(index=False))
    res.to_parquet(OUT / "news_rotation.parquet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
