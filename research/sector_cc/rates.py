"""Fed funds as a regime indicator for selling sector vol, beside the 3-state HMM.

Rate features are common to every sector in a month, so the unit of test is the month
(34-35 of them), not the sector-cycle. Per entry close:
  ff        effective fed funds (FRED DFF), last print on or before entry
  ff_chg    change over the prior 63 sessions: cutting < -10 bp, hiking > +10 bp, else hold
  fomc      an FOMC decision falls inside (entry, expiry]

Also: rate-sensitive sectors (XLU, XLRE, XLF) vs the rest by rate regime, and the HMM
normal-vs-calm contrast paired by month.

    python research/sector_cc/rates.py     # needs out/sector_cc/cycles_hmm_3s_2022.parquet
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "sector_cc"
OUT = ROOT / "out" / "sector_cc"
RATE_SENSITIVE = ["XLU", "XLRE", "XLF"]
# Decision days, federalreserve.gov/monetarypolicy/fomccalendars.htm (fetched 2026-12-04)
FOMC = pd.to_datetime([
    "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
    "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
])


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return x.mean() / x.std(ddof=1) * math.sqrt(len(x)) if len(x) > 2 else np.nan


def welch(a: pd.Series, b: pd.Series) -> tuple[float, float]:
    a, b = a.dropna(), b.dropna()
    d = a.mean() - b.mean()
    return d, d / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))


def main() -> int:
    df = pd.read_parquet(OUT / "cycles_hmm_3s_2022.parquet")
    df = df[(df.sym != "SPY") & df.straddle.notna()].copy()
    dff = pd.read_csv(DATA / "raw" / "dff.csv", parse_dates=["observation_date"]).set_index("observation_date").DFF
    dff = dff.asfreq("D").ffill()
    df["ff"] = df.entry.map(dff)
    df["ff_chg"] = df.entry.map(lambda d: dff[d] - dff[d - pd.Timedelta(days=91)])
    df["rate_regime"] = np.select([df.ff_chg < -0.10, df.ff_chg > 0.10], ["cutting", "hiking"], "hold")
    df["fomc"] = [bool(((FOMC > e) & (FOMC <= x)).any()) for e, x in zip(df.entry, df.expiry)]

    m = df.groupby("entry").agg(ff=("ff", "first"), ff_chg=("ff_chg", "first"), regime=("rate_regime", "first"),
                                fomc=("fomc", "first"), straddle=("straddle", "mean"), rv_iv=("rv_iv", "mean"),
                                call_1sd=("call_1sd", "mean"), iv=("iv", "mean"))
    print(f"{len(m)} months; fed funds {m.ff.min():.2f}% -> {m.ff.max():.2f}%, now {dff.iloc[-1]:.2f}%")
    print("\nRate path at each entry (63-session change):")
    print(m[["ff", "ff_chg", "regime", "fomc"]].assign(ff_chg=lambda d: (100 * d.ff_chg).round(0).astype(int).astype(str) + "bp")
          .reset_index().assign(entry=lambda d: d.entry.dt.strftime("%y-%m")).T.to_string(header=False))

    print("\n[1] Month-level: all 11 sectors averaged (straddle / call % of spot, rv_iv log)")
    for col in ("regime", "fomc"):
        g = m.groupby(col)
        t = g[["straddle", "call_1sd"]].mean().mul(100)
        t["rv_iv"], t["iv"], t["months"] = g.rv_iv.mean(), g.iv.mean(), g.size()
        t["straddle t"] = g.straddle.apply(tstat)
        print(t.round(3).to_string(), "\n")
    for a, b, col in (("cutting", "hold", "regime"), (True, False, "fomc")):
        for o in ("straddle", "rv_iv"):
            d, t = welch(m[m[col] == a][o], m[m[col] == b][o])
            print(f"  {col} {a} - {b}, {o}: {d:+.4f} (Welch t {t:+.2f})")
    print("  spearman(ff level, straddle) %.2f; (ff_chg, straddle) %.2f" % (
        m.ff.corr(m.straddle, method="spearman"), m.ff_chg.corr(m.straddle, method="spearman")))

    print("\n[2] Rate-sensitive (XLU XLRE XLF) minus the other 8, by rate regime, paired by month")
    df["rs"] = df.sym.isin(RATE_SENSITIVE)
    p = df.groupby(["entry", "rs"])[["straddle", "rv_iv"]].mean().unstack()
    gap = pd.DataFrame({o: p[(o, True)] - p[(o, False)] for o in ("straddle", "rv_iv")}).join(m.regime)
    for reg, g in gap.groupby("regime"):
        print(f"  {reg:8s} months {len(g):2d}  straddle gap {100 * g.straddle.mean():+.3f}% (t {tstat(g.straddle):+.2f})"
              f"  rv_iv gap {g.rv_iv.mean():+.3f} (t {tstat(g.rv_iv):+.2f})")

    print("\n[3] 3-state HMM: normal - calm, paired by month")
    for o in ("straddle", "rv_iv"):
        q = df[df.own.isin(["calm", "normal"])].groupby(["entry", "own"])[o].mean().unstack().dropna()
        d = q.normal - q.calm
        print(f"  {o}: {d.mean():+.4f} (t {tstat(d):+.2f}, {len(d)} months)")
    print("\n[4] HMM state x rate regime, straddle % of spot (n)")
    print(df.pivot_table(index="state", columns="rate_regime", values="straddle",
                         aggfunc=lambda x: f"{100 * x.mean():+.2f} ({len(x)})").to_string())
    print("\n[5] Rotation: short straddle, all 11, only in a given rate regime / FOMC condition (summed % of spot)")
    rows = {}
    for name, keep in {"always": m.index == m.index, "cutting only": m.regime == "cutting",
                       "hold only": m.regime == "hold", "no FOMC in cycle": ~m.fomc, "FOMC in cycle": m.fomc}.items():
        x = m.straddle[keep]
        rows[name] = {"months": len(x), "sum %": 100 * x.sum(), "mean %/mo": 100 * x.mean(), "t": tstat(x),
                      "worst %": 100 * x.min()}
    print(pd.DataFrame(rows).T.round(2).to_string())
    df.to_parquet(OUT / "cycles_rates.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
