"""Sector rotation on the whole Benzinga news wire, 2021 -> now.

Unit: a ticker mention in an article that tags at most MAX_TICKERS names (roundups and
market wraps tag dozens and say nothing about any one). Each mention carries Benzinga's
own sentiment label. Weeks end at Friday 16:00 ET; the signal for week t uses only
articles stamped up to that Friday's close and is traded at that close.

Fixed before looking:
  PRIMARY   tone_ex  = mean graded sentiment per mention (-3..+3), earnings & guidance news removed
  secondary tone     = the same over all news
            tone_chg = tone_ex minus its own trailing 13-week mean
            attn     = log(mentions) minus its own trailing 26-week mean
Outcome: next week's sector SPDR return minus the 11-SPDR average (also the next 4 weeks).
Diagnostic: the same tone at stock level, next-week return, raw and sector-demeaned.

    python research/sector_news/test.py
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "data" / "sector_news"
OUT = ROOT / "out" / "sector_news"
MAX_TICKERS = 3
EARN = re.compile(r"Earnings|Guidance")
ETF = {"Information Technology": "XLK", "Health Care": "XLV", "Industrials": "XLI", "Energy": "XLE",
       "Consumer Discretionary": "XLY", "Consumer Staples": "XLP", "Materials": "XLB", "Utilities": "XLU",
       "Financials": "XLF", "Real Estate": "XLRE", "Communication Services": "XLC"}
TOP, COST = 3, 0.0005


def nw_t(x: pd.Series, lags: int = 0) -> float:
    x = x.dropna()
    if len(x) < 10:
        return np.nan
    return float(sm.OLS(x.values, np.ones(len(x))).fit(cov_type="HAC", cov_kwds={"maxlags": lags}).tvalues[0])


def week_of(ts: pd.Series) -> pd.Series:
    return (ts + pd.Timedelta(hours=8)).dt.tz_localize(None).dt.to_period("W-FRI").dt.end_time.dt.normalize()


def mentions() -> pd.DataFrame:
    m = pd.read_parquet(DATA / "mentions.parquet")
    m = m[m.n_tickers <= MAX_TICKERS].copy()
    p = pd.read_parquet(ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet", columns=["gics_sector", "gics_source"])
    last = p.xs(p.index.get_level_values(0).max(), level=0)
    m["sector"] = m.ticker.map(last[last.gics_source == "ssga"].gics_sector)
    m = m.dropna(subset=["sector"])
    m["week"] = week_of(m.ts)
    # Benzinga grades sentiment; score it -3..+3 by grade (neutral 0)
    grade = {"SLIGHTLY": 1, "MODERATELY": 2, "EXTREMELY": 3}
    m["s"] = m.sentiment.fillna("NEUTRAL").map(
        lambda x: 0 if x == "NEUTRAL" else grade.get(x.split("_")[0], 1) * (1 if x.endswith("BULLISH") else -1))
    m["earn"] = m.topics.fillna("").str.contains(EARN)
    return m


def sector_week(m: pd.DataFrame) -> pd.DataFrame:
    def agg(x):
        return pd.Series({"n": len(x), "tone": x.s.mean()})
    a = m.groupby(["sector", "week"]).apply(agg).unstack("sector")
    b = m[~m.earn].groupby(["sector", "week"]).apply(agg).unstack("sector")
    tone_ex, n_ex = b["tone"], b["n"]
    sig = {"tone_ex": tone_ex, "tone": a["tone"],
           "tone_chg": tone_ex - tone_ex.rolling(13, min_periods=8).mean().shift(1),
           "attn": np.log(n_ex) - np.log(n_ex).rolling(26, min_periods=13).mean().shift(1)}
    return pd.concat({k: v.stack() for k, v in sig.items()}, axis=1).rename_axis(["week", "sector"]).reset_index()


def weekly_returns() -> pd.DataFrame:
    close = pd.read_parquet(ROOT / "data" / "sector_mom" / "close_adj_1Day.parquet")
    w = close.resample("W-FRI").last()
    return w


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    m = mentions()
    print(f"{m.id.nunique():,} articles / {len(m):,} mentions (<= {MAX_TICKERS} tickers), "
          f"{m.week.min():%Y-%m-%d} -> {m.week.max():%Y-%m-%d}; sentiment mix {m.sentiment.value_counts(normalize=True).round(3).to_dict()}; "
          f"earnings/guidance share {m.earn.mean():.0%}")
    sw = sector_week(m)
    sw["sym"] = sw.sector.map(ETF)
    w = weekly_returns()
    f1 = (w.shift(-1) / w - 1)
    f4 = (w.shift(-4) / w - 1)
    sw["fwd1"] = [f1.at[d, s] if d in f1.index else np.nan for d, s in zip(sw.week, sw.sym)]
    sw["fwd4"] = [f4.at[d, s] if d in f4.index else np.nan for d, s in zip(sw.week, sw.sym)]
    sw = sw.dropna(subset=["fwd1"])
    for h in ("fwd1", "fwd4"):
        sw[h + "_rel"] = sw[h] - sw.groupby("week")[h].transform("mean")
    sw.to_parquet(OUT / "sector_week.parquet", index=False)
    print(f"{sw.week.nunique()} weeks x {sw.sector.nunique()} sectors; median mentions/sector-week "
          f"{int(m[~m.earn].groupby(['sector', 'week']).size().median())}")

    print("\nSector level: weekly rank IC vs next-period relative SPDR return; top3-bottom3 spread")
    rows = {}
    for f in ("tone_ex", "tone", "tone_chg", "attn"):
        for h, lag in (("fwd1", 0), ("fwd4", 3)):
            d = sw.dropna(subset=[f, h])
            ic = d.groupby("week").apply(lambda g: g[f].corr(g[h + "_rel"], method="spearman"))
            sp = d.groupby("week").apply(lambda g: g.nlargest(TOP, f)[h].mean() - g.nsmallest(TOP, f)[h].mean())
            half = sp.index[len(sp) // 2]
            rows[(f, h)] = {"IC": ic.mean(), "IC t": nw_t(ic, lag), "hit": (ic > 0).mean(),
                            "spread %": 100 * sp.mean(), "spread t": nw_t(sp, lag),
                            "1st half %": 100 * sp[sp.index < half].mean(), "2nd half %": 100 * sp[sp.index >= half].mean(),
                            "weeks": len(ic)}
    print(pd.DataFrame(rows).T.round(3).to_string())

    print(f"\nRotation: weekly, long top {TOP} sectors by tone_ex, {COST * 1e4:.0f} bp per one-way turnover")
    rets, ew, spy, prev, picks = {}, {}, {}, None, []
    spy_f = (w.SPY.shift(-1) / w.SPY - 1)
    for d, g in sw.dropna(subset=["tone_ex"]).groupby("week"):
        wt = pd.Series(1 / TOP, index=g.nlargest(TOP, "tone_ex").sym)
        turn = 0.5 * (wt.reindex(g.sym, fill_value=0) - (prev.reindex(g.sym, fill_value=0) if prev is not None else 0)).abs().sum()
        rets[d] = (g.set_index("sym").fwd1.reindex(wt.index) * wt).sum() - 2 * COST * turn
        ew[d], spy[d], prev = g.fwd1.mean(), spy_f.get(d), wt
        picks += list(wt.index)
    res = pd.DataFrame({"top3 tone_ex": rets, "equal-weight 11": ew, "SPY": spy}).dropna()
    perf = {}
    for k, r in res.items():
        eq = (1 + r).cumprod()
        perf[k] = {"CAGR %": 100 * (eq.iloc[-1] ** (52 / len(r)) - 1), "vol %": 100 * r.std() * math.sqrt(52),
                   "Sharpe": r.mean() / r.std() * math.sqrt(52), "MDD %": 100 * (eq / eq.cummax() - 1).min()}
    print(pd.DataFrame(perf).T.round(2).to_string())
    x = res.iloc[:, 0] - res.iloc[:, 1]
    print(f"  top3 - EW {100 * x.mean() * 52:+.2f}%/yr (t {nw_t(x):+.2f}); picks {pd.Series(picks).value_counts().to_dict()}")
    res.to_parquet(OUT / "rotation.parquet")

    print("\nDiagnostic, stock level: ticker tone_ex in week t vs next-week return (S&P 500 names with news)")
    st = m[~m.earn].groupby(["week", "ticker"]).agg(tone=("s", "mean"), n=("s", "size"), sector=("sector", "first")).reset_index()
    tick = sorted(st.ticker.unique())
    from backtest.client import AlpacaClient
    px_path = DATA / "stock_weekly.parquet"
    if not px_path.exists():
        c = AlpacaClient()
        rows = []
        for i in range(0, len(tick), 100):
            b = c.stock_bars(tick[i:i + 100], "1Week", "2020-12-20", f"{pd.Timestamp.now() - pd.Timedelta(days=1):%Y-%m-%d}",
                                 adjustment="all", feed="sip")
            rows += [{"ticker": s, "t": x["t"], "c": x["c"]} for s, bs in b.items() for x in bs]
        px = pd.DataFrame(rows)
        px.to_parquet(px_path, index=False)
    px = pd.read_parquet(px_path)
    # Alpaca weekly bars are stamped on the Monday; the close is that week's Friday close
    px["week"] = pd.to_datetime(px.t).dt.tz_convert("America/New_York").dt.tz_localize(None).dt.to_period("W-FRI").dt.end_time.dt.normalize()
    wk = px.pivot_table(index="week", columns="ticker", values="c")
    fwd = (wk.shift(-1) / wk - 1).stack().rename("fwd").reset_index()
    st = st.merge(fwd, on=["week", "ticker"], how="inner")
    st = st[st.n >= 2]
    for lab, col in (("raw", "fwd"), ("sector-demeaned", "fwd_dm")):
        st["fwd_dm"] = st.fwd - st.groupby(["week", "sector"]).fwd.transform("mean")
        ic = st.groupby("week").apply(lambda g: g.tone.corr(g[col], method="spearman"))
        print(f"  {lab:16s} IC {ic.mean():+.4f} (t {nw_t(ic):+.2f}, {len(ic)} weeks, ~{int(st.groupby('week').size().median())} names/wk)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
