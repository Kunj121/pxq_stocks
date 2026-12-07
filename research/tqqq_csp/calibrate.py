"""Calibrate the proxy layer: TQQQ 30-DTE put IV against VIX, on the real option bars.

For every trading day 2024-01-18 -> 2026-11-27: the 25-35 DTE expiry nearest 30, the
at-the-money put's implied vol, and the implied vol of the strike the rule would sell
(lowest strike <= spot paying >= 5% of strike). Output: data/tqqq_csp/iv_daily.parquet.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine import DATA, RealChain, implied_vol_put, load_inputs  # noqa: E402

df = load_inputs()
ch = RealChain()
rows = []
for date, row in df.loc[ch.first:ch.last_expiry].iterrows():
    S = row.raw
    e = ch.expiry_for(date)
    if e is None:
        continue
    T = (e - date).days / 365.0
    c = ch.chain(date, e)
    c = c[c.c > 0.02]
    if c.empty:
        continue
    atm = c.iloc[(c.strike - S).abs().argsort().iloc[:1]]
    iv_atm = implied_vol_put(atm.c.values, S, atm.strike.values, T)[0]
    cand = c[(c.strike <= S) & (c.c / c.strike >= 0.05)]
    iv_sel = k_sel = y_sel = np.nan
    if len(cand):
        r0 = cand.iloc[0]
        k_sel, y_sel = r0.strike, r0.c / r0.strike
        iv_sel = float(implied_vol_put(r0.c, S, r0.strike, T))
    # 10% OTM put IV for a skew read
    tgt = c.iloc[(c.strike - 0.9 * S).abs().argsort().iloc[:1]]
    iv_90 = implied_vol_put(tgt.c.values, S, tgt.strike.values, T)[0]
    rows.append({"date": date, "spot": S, "expiry": e, "dte": (e - date).days, "vix": row.vix, "iv_atm": iv_atm,
                 "iv_sel": iv_sel, "k_sel": k_sel, "money_sel": k_sel / S, "yield_sel": y_sel, "iv_90": iv_90,
                 "atm_strike": float(atm.strike.iloc[0]), "n_strikes": len(c)})
iv = pd.DataFrame(rows).set_index("date")
iv.to_parquet(DATA / "iv_daily.parquet")
ok = iv.dropna(subset=["iv_atm"])
print(f"{len(iv)} days, {len(ok)} with an ATM IV; ATM IV median {ok.iv_atm.median():.3f}, p10 {ok.iv_atm.quantile(.1):.3f}, p90 {ok.iv_atm.quantile(.9):.3f}")
print(f"IV > 50% on {(ok.iv_atm > .5).mean():.1%} of days; VIX median {ok.vix.median():.3f}")
for col in ["iv_atm", "iv_sel", "iv_90"]:
    s = ok.dropna(subset=[col])
    b, a = np.polyfit(s.vix, s[col], 1)
    resid = s[col] - (a + b * s.vix)
    ratio = (s[col] / s.vix)
    print(f"{col}: iv = {a:.3f} + {b:.2f}*vix  R2 {1 - resid.var() / s[col].var():.3f}  resid sd {resid.std():.3f} | ratio median {ratio.median():.2f} iqr {ratio.quantile(.25):.2f}-{ratio.quantile(.75):.2f}")
sel = ok.dropna(subset=["iv_sel"])
print(f"selected strike exists on {len(sel)}/{len(ok)} days; moneyness median {sel.money_sel.median():.3f} (p10 {sel.money_sel.quantile(.1):.3f}, p90 {sel.money_sel.quantile(.9):.3f}); yield median {sel.yield_sel.median():.4f}")
print("skew iv_sel/iv_atm median", (sel.iv_sel / sel.iv_atm).median().round(3), "| iv_90/iv_atm", (ok.iv_90 / ok.iv_atm).median().round(3))
print(ok.groupby(ok.index.to_period("Q"))[["iv_atm", "vix"]].median().round(3).T.to_string())
