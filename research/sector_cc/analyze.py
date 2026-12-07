"""When does selling calls on a sector pay, and does rotating to the best sector help?

One row per (sector, monthly cycle). Everything in the feature block is known at the
entry close; everything in the outcome block happens after it.

Features (ex ante)
  vrp_fc   log(entry ATM IV / EWMA(0.94) realised-vol forecast)  -- PRIMARY, fixed in advance
  vrp_20   log(IV / trailing 20-day realised)
  iv       ATM implied vol
  trend    |63-day log return| / (daily sigma * sqrt 63)  -- low = sideways
  spy_type SPY's Tharp three-band direction at entry

Outcomes (ex post, % of entry spot)
  straddle  short ATM straddle held to expiry: premium - |S_exp - K|
  call_1sd / call_2sd  short call at spot*exp(k IV sqrt T): premium - max(S_exp - K, 0)
  rv_iv     log(realised vol over the hold / IV)
  stock     dividend-adjusted return over the hold
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.aapl_wheel.backtest import implied  # noqa: E402
from research.tharp_regime.tharp import classify  # noqa: E402

DATA = ROOT / "data" / "sector_cc"
OUT = ROOT / "out" / "sector_cc"
HAIRCUT = 0.02
LAM = 0.94
FEATURES = ["vrp_fc", "vrp_20", "iv", "trend"]
OUTCOMES = ["straddle", "call_1sd", "call_2sd", "rv_iv"]


def leg(chain, typ, strike):
    r = chain[(chain.type == typ) & (chain.strike == strike)]
    return None if r.empty else r.iloc[0]


def build() -> pd.DataFrame:
    raw = pd.read_parquet(DATA / "stock_raw_1Day.parquet").pivot(index="date", columns="sym", values="close")
    adj_bars = pd.read_parquet(DATA / "stock_adj_1Day.parquet")
    adj = adj_bars.pivot(index="date", columns="sym", values="close")
    ret = np.log(adj).diff()
    ewma = np.sqrt((ret ** 2).ewm(alpha=1 - LAM, adjust=False).mean() * 252)
    rv20 = ret.rolling(20).std() * math.sqrt(252)
    trend = np.log(adj / adj.shift(63)).abs() / (ret.rolling(63).std() * math.sqrt(63))
    spy = adj_bars[adj_bars.sym == "SPY"].set_index("date")
    tharp = classify(spy[["high", "low", "close"]])
    dir3 = [c for c in tharp.columns if "direction" in c and c != "direction"][0]

    ob = pd.read_parquet(DATA / "option_entry_1Day.parquet")
    rows = []
    for (sym, entry), g in ob.groupby(["sym", "entry"]):
        exp = g.expiry.iloc[0]
        S, T = raw.loc[entry, sym], (exp - entry).days / 365
        if exp not in raw.index:
            continue
        # A split inside the hold (2:1 on XLB/XLE/XLK/XLU/XLY): OCC scales the contract,
        # so settle against the pre-split equivalent price.
        split = (raw.loc[exp, sym] / S) / (adj.loc[exp, sym] / adj.loc[entry, sym])
        split = round(split * 4) / 4 if abs(split - 1) > 0.2 else 1.0
        S_exp = raw.loc[exp, sym] / split
        chain = g.sort_values("date").groupby("occ").first().reset_index()
        same = g[g.date == entry]
        both = same.pivot_table(index="strike", columns="type", values="vw").dropna()
        if both.empty:
            continue
        K = both.index[np.argmin(np.abs(both.index - S))]
        iv = np.mean([implied(both.loc[K, "call"], S, K, T, True), implied(both.loc[K, "put"], S, K, T, False)])
        hold = ret.loc[(ret.index > entry) & (ret.index <= exp), sym]
        r = {"sym": sym, "entry": entry, "expiry": exp, "S": S, "iv": iv,
             "vrp_fc": math.log(iv / ewma.loc[entry, sym]), "vrp_20": math.log(iv / rv20.loc[entry, sym]),
             "trend": trend.loc[entry, sym], "spy_type": tharp[dir3].get(entry, np.nan),
             "straddle": (both.loc[K, "call"] + both.loc[K, "put"] - 2 * HAIRCUT - abs(S_exp - K)) / S,
             "rv_iv": math.log(hold.std() * math.sqrt(252) / iv),
             "stock": adj.loc[exp, sym] / adj.loc[entry, sym] - 1, "split": split}
        calls = chain[chain.type == "call"]
        for k in (1, 2):
            target = S * math.exp(k * iv * math.sqrt(T))
            c = calls[calls.strike >= target]
            if c.empty:
                r[f"call_{k}sd"] = np.nan
                continue
            c = c.loc[c.strike.idxmin()]
            r[f"call_{k}sd"] = (max(c.vw - HAIRCUT, 0) - max(S_exp - c.strike, 0)) / S
            r[f"call_{k}sd_late"] = c.date != entry
        rows.append(r)
    return pd.DataFrame(rows)


def fama_macbeth(df: pd.DataFrame, feat: str, out: str) -> tuple[float, float, int]:
    ics = df.groupby("entry").apply(lambda g: g[feat].corr(g[out], method="spearman") if len(g) >= 6 else np.nan).dropna()
    return ics.mean(), ics.mean() / ics.std(ddof=1) * math.sqrt(len(ics)), len(ics)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    df = build()
    df.to_parquet(OUT / "cycles.parquet", index=False)
    return 0


def report(df: pd.DataFrame) -> None:
    sec = df[df.sym != "SPY"].copy()
    print(f"{len(sec)} sector-cycles, {sec.entry.nunique()} months {sec.entry.min():%Y-%m} -> {sec.expiry.max():%Y-%m}")
    print("\n[1] Cross-sectional rank IC per month (Fama-MacBeth): does the feature pick the sector where selling pays?")
    ic = pd.DataFrame({(f, o): fama_macbeth(sec, f, o)[:2] for f in FEATURES for o in OUTCOMES}, index=["IC", "t"]).T
    print(ic.unstack().round(3).to_string())

    print("\n[2] Primary feature vrp_fc, within-month terciles (low = IV cheap vs forecast)")
    sec["tercile"] = sec.groupby("entry").vrp_fc.transform(lambda x: pd.qcut(x.rank(method="first"), 3, labels=["cheap", "mid", "rich"]))
    print(sec.groupby("tercile", observed=True)[["vrp_fc", "iv"] + OUTCOMES + ["stock"]].mean().mul(
        [1, 1, 100, 100, 100, 1, 100]).round(3).to_string())

    print("\n[3] Time regime: SPY Tharp direction at entry, all sectors pooled (mean, % of spot)")
    g = sec.groupby("spy_type")
    t = g[["straddle", "call_1sd", "call_2sd", "stock"]].mean().mul(100).round(3)
    t["rv_iv"] = g.rv_iv.mean().round(3)
    t["months"] = g.entry.nunique()
    print(t.to_string())
    mkt = sec.groupby("entry").agg(vrp=("vrp_fc", "mean"), straddle=("straddle", "mean"), rv_iv=("rv_iv", "mean"))
    print("  month-level: corr(avg vrp_fc, avg straddle P&L) spearman %.2f over %d months" % (
        mkt.vrp.corr(mkt.straddle, method="spearman"), len(mkt)))

    print("\n[4] Rotation: each month, covered call on the top-N sectors by vrp_fc (equal weight), held to expiry")
    res = {}
    for k in ("1sd", "2sd"):
        ov = sec[f"call_{k}"].fillna(0)  # no print at 2 sigma = nothing to sell
        sec[f"cc_{k}"] = sec.stock + ov
        sec[f"ov_{k}"] = ov
    spy = df[df.sym == "SPY"].set_index("entry")
    for name, pick in {"top1": 1, "top3": 3, "all11": 11, "bottom3": -3}.items():
        sel = sec.sort_values("vrp_fc", ascending=pick < 0).groupby("entry").head(abs(pick))
        m = sel.groupby("entry")[["stock", "cc_1sd", "cc_2sd", "ov_1sd", "ov_2sd", "straddle"]].mean()
        res[name] = m
    res["SPY"] = pd.DataFrame({"stock": spy.stock, "cc_1sd": spy.stock + spy.call_1sd.fillna(0),
                               "cc_2sd": spy.stock + spy.call_2sd.fillna(0), "ov_1sd": spy.call_1sd.fillna(0),
                               "ov_2sd": spy.call_2sd.fillna(0), "straddle": spy.straddle})
    rows = {}
    for name, m in res.items():
        r = {}
        for col in m.columns:
            x = m[col]
            r[col + " cum%"] = 100 * ((1 + x).prod() - 1) if col in ("stock", "cc_1sd", "cc_2sd") else 100 * x.sum()
        r["ov_1sd t"] = m.ov_1sd.mean() / m.ov_1sd.std(ddof=1) * math.sqrt(len(m))
        r["straddle t"] = m.straddle.mean() / m.straddle.std(ddof=1) * math.sqrt(len(m))
        r["months"] = len(m)
        rows[name] = r
    print(pd.DataFrame(rows).T.round(2).to_string())
    print("  (stock/cc = compounded total return; ov/straddle = summed monthly option P&L, % of spot)")
    top = sec.sort_values("vrp_fc", ascending=False).groupby("entry").head(1)
    print("\n  top-1 sector picked, count:", top.sym.value_counts().to_dict())
    h = sorted(sec.entry.unique()); mid = h[len(h) // 2]
    for lab, d in (("first half", sec[sec.entry < mid]), ("second half", sec[sec.entry >= mid])):
        a = fama_macbeth(d, "vrp_fc", "straddle"); b = fama_macbeth(d, "vrp_fc", "call_1sd")
        print(f"  {lab}: vrp_fc IC vs straddle {a[0]:+.3f} (t {a[1]:+.2f}), vs 1sd call {b[0]:+.3f} (t {b[1]:+.2f})")


if __name__ == "__main__":
    if "--report" in sys.argv:
        report(pd.read_parquet(OUT / "cycles.parquet"))
    else:
        raise SystemExit(main())
