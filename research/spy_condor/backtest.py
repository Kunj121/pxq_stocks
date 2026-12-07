"""SPY iron condor, held to expiry, traded only in premium-rich regimes.  Rules fixed before the first run (2026-12-06):

  schedule  monthly (expiry -> next monthly, >= 21 DTE) and weekly (Friday -> next Friday), non-overlapping
  sigma     ATM implied vol on the entry day: Black-Scholes inverted on the entry-day VWAP of the strike nearest
            the SPY VWAP, call and put averaged; stated as a move over the hold, sigma * sqrt(T)
  strikes   short put / call at S exp(-/+ K_SHORT sigma sqrt T), long wings at K_LONG, rounded outward to listed strikes
  prices    entry-day VWAP of each leg (next session if it did not trade), less SLIP per leg per share
  exit      held to expiry, settled on the raw SPY close; early assignment ignored
  gate      premium-rich: VIX close / SPY 20-day realised vol >= its median over the prior 252 sessions
  return    P&L / max loss (wing width - credit), per condor

    python research/spy_condor/backtest.py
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

DATA = ROOT / "data" / "spy_condor"
OUT = ROOT / "out" / "spy_condor"
K_SHORT, K_LONG = 1.0, 1.5
SLIP = 0.03          # $0.02 slippage + ~$0.01 commission, per leg per share
RISK = 0.05          # equity curve: max loss sized to 5% of equity per condor


def gate(st: pd.DataFrame) -> pd.DataFrame:
    vix = pd.read_csv(ROOT / "research" / "regime_detection" / "raw" / "vix_history.csv", parse_dates=["DATE"])
    vix = vix.set_index("DATE").CLOSE.rename("vix")
    rv = np.log(st.c).diff().rolling(20).std() * math.sqrt(252) * 100
    g = pd.concat([vix, rv.rename("rv20")], axis=1).dropna()
    g["ratio"] = g.vix / g.rv20
    g["med"] = g.ratio.rolling(252).median().shift(1)
    g["rich"] = g.ratio >= g.med
    return g


def strike(chain: pd.DataFrame, typ: str, target: float, outward_from: float | None = None):
    c = chain[chain.type == typ]
    c = c[c.strike >= target] if typ == "call" else c[c.strike <= target]
    if outward_from is not None:
        c = c[c.strike > outward_from] if typ == "call" else c[c.strike < outward_from]
    if c.empty:
        return None
    return c.loc[c.strike.idxmin()] if typ == "call" else c.loc[c.strike.idxmax()]


def trades(st, ob, g, ks=K_SHORT, kl=K_LONG) -> pd.DataFrame:
    rows = []
    for (sched, entry), x in ob.groupby(["schedule", "entry"]):
        exp = x.expiry.iloc[0]
        if exp not in st.index or entry not in g.index:
            continue
        S, T = st.loc[entry, "vw"], (exp - entry).days / 365
        first = x.sort_values("date").groupby("occ").first().reset_index()
        same = x[x.date == entry]
        atm = same[(same.strike - S).abs() == (same.strike - S).abs().min()]
        if atm.empty:
            continue
        sig = float(np.mean([implied(r.vw, S, r.strike, T, r.type == "call") for r in atm.itertuples()]))
        m = sig * math.sqrt(T)
        ps, cs = strike(first, "put", S * math.exp(-ks * m)), strike(first, "call", S * math.exp(ks * m))
        if ps is None or cs is None:
            continue
        pl, cl = strike(first, "put", S * math.exp(-kl * m), ps.strike), strike(first, "call", S * math.exp(kl * m), cs.strike)
        if pl is None or cl is None:
            continue
        credit = ps.vw + cs.vw - pl.vw - cl.vw - 4 * SLIP
        width = max(ps.strike - pl.strike, cl.strike - cs.strike)
        ST = st.loc[exp, "c"]
        payoff = (max(0, ps.strike - ST) - max(0, pl.strike - ST) + max(0, ST - cs.strike) - max(0, ST - cl.strike))
        pnl = credit - payoff
        rows.append({"schedule": sched, "entry": entry, "expiry": exp, "S": S, "S_exp": ST, "iv": sig, "move_1sd": m,
                     "pl": pl.strike, "ps": ps.strike, "cs": cs.strike, "cl": cl.strike, "credit": credit,
                     "max_loss": width - credit, "pnl": pnl, "ror": pnl / (width - credit), "rich": bool(g.loc[entry, "rich"]),
                     "ratio": g.loc[entry, "ratio"], "vix": g.loc[entry, "vix"], "rv20": g.loc[entry, "rv20"]})
    return pd.DataFrame(rows)


def summary(t: pd.DataFrame, lab: str) -> str:
    if len(t) < 2:
        return f"   {lab:22s} n {len(t)}"
    r = t.ror
    eq = (1 + RISK * r).cumprod()
    return (f"   {lab:22s} n {len(t):3d}  mean RoR {100 * r.mean():+6.1f}% (t {r.mean() / r.std() * math.sqrt(len(r)):+.2f})  "
            f"win {100 * (t.pnl > 0).mean():3.0f}%  avg credit ${t.credit.mean():.2f} / max loss ${t.max_loss.mean():.2f}  "
            f"worst {100 * r.min():+.0f}%  $/lot {100 * t.pnl.sum():+,.0f}  equity@{RISK:.0%} {100 * (eq.iloc[-1] - 1):+.1f}%  "
            f"MDD {100 * (eq / eq.cummax() - 1).min():.1f}%")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    st = pd.read_parquet(DATA / "stock_raw_1Day.parquet")
    ob = pd.read_parquet(DATA / "option_entry_1Day.parquet")
    g = gate(st)
    t = trades(st, ob, g)
    t.to_parquet(OUT / "trades.parquet", index=False)
    print(f"short {K_SHORT}sd / wings {K_LONG}sd, held to expiry, ${SLIP:.2f}/leg costs; RoR = P&L / max loss\n")
    for sched in ("monthly", "weekly"):
        x = t[t.schedule == sched].sort_values("entry")
        print(f"{sched}: {x.entry.min():%Y-%m-%d} -> {x.expiry.max():%Y-%m-%d}, {x.rich.mean():.0%} of entries premium-rich")
        print(summary(x[x.rich], "PREMIUM-RICH (the trade)"))
        print(summary(x[~x.rich], "not rich (skipped)"))
        print(summary(x, "every cycle (baseline)"))
        h = x[x.rich]
        mid = len(h) // 2
        print(f"   rich halves: {100 * h.ror.iloc[:mid].mean():+.1f}% / {100 * h.ror.iloc[mid:].mean():+.1f}% RoR;  "
              f"breaches: put side {(h.S_exp < h.ps).sum()}, call side {(h.S_exp > h.cs).sum()}")
    print("\nsensitivity, premium-rich only (not the pre-registered spec):")
    for ks, kl in ((0.75, 1.25), (1.0, 2.0), (1.25, 1.75)):
        s = trades(st, ob, g, ks, kl)
        for sched in ("monthly", "weekly"):
            print(summary(s[(s.schedule == sched) & s.rich].sort_values("entry"), f"{sched} {ks}/{kl}sd"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
