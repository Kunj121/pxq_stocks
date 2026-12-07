"""Weekly news-tone sector rotation: long-only and long/short, 1x and 2x per side, with costs.

Uses out/sector_news/sector_week.parquet (built by test.py). Each Friday close: rank the
11 sector SPDRs by tone_ex, long the top 3, short the bottom 3, equal weight, hold a week.
No-signal weeks (fewer than MIN_DISTINCT distinct sector tones -- Benzinga's graded labels
thin out to <1% non-neutral from 2026 Q3) hold equal-weight sectors long-only and cash L/S.

Costs per week, on equity E:
  trading   COST per unit of one-way turnover, on each leg's gross
  margin    leverage above 1x on the long side is borrowed at fed funds + MARGIN_SPREAD
  borrow    short ETF borrow fee BORROW_FEE/yr on the short gross
  short cash rebate: none (retail-style; the proceeds earn nothing)
Fed funds is FRED DFF (data/sector_mom/dff.csv).

    python research/sector_news/levered.py   -> out/sector_news/levered.json
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out" / "sector_news"
TOP = 3
MIN_DISTINCT = 6
COST = 0.0005
MARGIN_SPREAD = 0.015
BORROW_FEE = 0.003


def legs(sw: pd.DataFrame) -> pd.DataFrame:
    rows, prev_l, prev_s = [], None, None
    for d, g in sw.dropna(subset=["tone_ex", "fwd1"]).groupby("week"):
        g = g.set_index("sym")
        active = g.tone_ex.nunique() >= MIN_DISTINCT
        if active:
            lw = pd.Series(1 / TOP, index=g.tone_ex.nlargest(TOP).index)
            sw_ = pd.Series(1 / TOP, index=g.tone_ex.nsmallest(TOP).index)
        else:
            lw, sw_ = pd.Series(1 / len(g), index=g.index), pd.Series(dtype=float)
        tl = 0.5 * (lw.reindex(g.index, fill_value=0) - (prev_l.reindex(g.index, fill_value=0) if prev_l is not None else 0)).abs().sum()
        ts = 0.5 * (sw_.reindex(g.index, fill_value=0) - (prev_s.reindex(g.index, fill_value=0) if prev_s is not None else 0)).abs().sum()
        rows.append({"week": d, "active": active, "long": (g.fwd1.reindex(lw.index) * lw).sum(), "short": (g.fwd1.reindex(sw_.index) * sw_).sum(),
                     "ew": g.fwd1.mean(), "turn_l": tl, "turn_s": ts,
                     "long_names": ",".join(lw.index) if active else "equal-weight (no signal)",
                     "short_names": ",".join(sw_.index) if active else "none (no signal)"})
        prev_l, prev_s = lw, sw_
    return pd.DataFrame(rows).set_index("week")


def strategy(lg: pd.DataFrame, ff: pd.Series, lev_long: float, lev_short: float) -> pd.Series:
    wk = 7 / 365
    rate = ff.reindex(lg.index, method="ffill").fillna(0) / 100
    ls = lev_short > 0
    # L/S books stand aside in no-signal weeks; long-only books hold equal weight
    r = np.where(ls & ~lg.active, 0.0, lev_long * lg["long"] - lev_short * lg["short"])
    r = pd.Series(r, index=lg.index)
    on = (lg.active | (not ls)).astype(float)
    r -= 2 * COST * (lev_long * lg.turn_l + lev_short * lg.turn_s) * on
    r -= max(lev_long - 1, 0) * (rate + MARGIN_SPREAD) * wk * on
    r -= lev_short * BORROW_FEE * wk * on
    return r


def stats(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    n = len(r)
    return {"cagr": eq.iloc[-1] ** (52 / n) - 1, "vol": r.std() * math.sqrt(52), "sharpe": r.mean() / r.std() * math.sqrt(52),
            "mdd": (eq / eq.cummax() - 1).min(), "total": eq.iloc[-1] - 1, "worst_week": r.min(), "best_week": r.max(),
            "t": r.mean() / r.std(ddof=1) * math.sqrt(n), "hit": (r > 0).mean()}


def main() -> int:
    sw = pd.read_parquet(OUT / "sector_week.parquet")
    lg = legs(sw)
    w = pd.read_parquet(ROOT / "data" / "sector_mom" / "close_adj_1Day.parquet").resample("W-FRI").last()
    spy = (w.SPY.shift(-1) / w.SPY - 1).reindex(lg.index)
    ff = pd.read_csv(ROOT / "data" / "sector_mom" / "dff.csv", parse_dates=["observation_date"]).set_index("observation_date").DFF
    ff.index = ff.index.normalize()
    lg = lg[spy.notna()]
    spy = spy.dropna()
    series = {
        "Long top 3 (1x)": strategy(lg, ff, 1, 0),
        "Long top 3 (2x)": strategy(lg, ff, 2, 0),
        "Long/short 1x each side": strategy(lg, ff, 1, 1),
        "Long/short 2x each side": strategy(lg, ff, 2, 2),
        "Equal-weight 11 sectors": lg.ew,
        "SPY": spy,
    }
    df = pd.DataFrame(series)
    eq = (1 + df).cumprod()
    dd = eq / eq.cummax() - 1
    yearly = df.groupby(df.index.year).apply(lambda x: (1 + x).prod() - 1)
    half = df.index[len(df) // 2]
    out = {
        "dates": [d.strftime("%Y-%m-%d") for d in eq.index],
        "equity": {k: [round(v, 4) for v in eq[k]] for k in eq},
        "drawdown": {k: [round(v, 4) for v in dd[k]] for k in dd},
        "stats": {k: {m: round(float(x), 4) for m, x in stats(df[k]).items()} for k in df},
        "halves": {k: [round(float((1 + df[k][df.index < half]).prod() ** (52 / (df.index < half).sum()) - 1), 4),
                       round(float((1 + df[k][df.index >= half]).prod() ** (52 / (df.index >= half).sum()) - 1), 4)] for k in df},
        "half_split": half.strftime("%Y-%m-%d"),
        "yearly": {str(y): {k: round(float(yearly.loc[y, k]), 4) for k in df} for y in yearly.index},
        "latest": {"week": lg.index[-1].strftime("%Y-%m-%d"), "long": lg.long_names.iloc[-1], "short": lg.short_names.iloc[-1]},
        "active_weeks": int(lg.active.sum()), "inactive_weeks": int((~lg.active).sum()),
        "inactive_since": [d.strftime("%Y-%m-%d") for d in lg.index[~lg.active]][-12:],
        "start": df.index[0].strftime("%Y-%m-%d"), "end": df.index[-1].strftime("%Y-%m-%d"), "weeks": len(df),
        "assumptions": {"cost_bp": COST * 1e4, "margin_spread": MARGIN_SPREAD, "borrow_fee": BORROW_FEE},
    }
    (OUT / "levered.json").write_text(json.dumps(out))
    print(pd.DataFrame(out["stats"]).T.round(3).to_string())
    print("halves (CAGR first / second):", out["halves"])
    print(pd.DataFrame(out["yearly"]).T.round(3).to_string())
    print(out["latest"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
