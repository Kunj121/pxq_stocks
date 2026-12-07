"""AAPL wheel at k sigma: hold 100 shares and sell monthly covered calls; once called away,
sell cash-secured puts until assigned, then calls again.

Every cycle opens on a monthly expiry close (the first on 2025-01-02) and sells the next
monthly (>= 21 DTE). sigma is the ATM implied vol on the entry day (Black-Scholes inverted
on the daily VWAP of the ATM call and put), stated as a move over the hold: strike =
spot * exp(+-k sigma sqrt(T)), rounded outward to a listed strike. Premium = that
contract's entry-day VWAP less HAIRCUT per share (next day's bar if it did not trade).
Held to expiry; exercised iff the expiry close is through the strike. Dividends paid on
shares held at the ex-date. Idle cash earns nothing.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "aapl_wheel"
OUT = ROOT / "out" / "aapl_wheel"
R, Q = 0.04, 0.004
HAIRCUT = 0.03


def bs(S, K, T, vol, call):
    d1 = (math.log(S / K) + (R - Q + vol * vol / 2) * T) / (vol * math.sqrt(T))
    d2 = d1 - vol * math.sqrt(T)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    if call:
        return S * math.exp(-Q * T) * N(d1) - K * math.exp(-R * T) * N(d2)
    return K * math.exp(-R * T) * N(-d2) - S * math.exp(-Q * T) * N(-d1)


def implied(price, S, K, T, call):
    lo, hi = 0.01, 3.0
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs(S, K, T, mid, call) < price else (lo, mid)
    return (lo + hi) / 2


def cycles(st: pd.DataFrame, ob: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for entry, g in ob.groupby("entry"):
        S, exp = st.loc[entry, "c"], g.expiry.iloc[0]
        T = (exp - entry).days / 365
        first = g.sort_values("date").groupby("occ").first()  # entry day, else next day
        same = g[g.date == entry].set_index("occ")
        atm = same.loc[(same.strike - S).abs() == (same.strike - S).abs().min()]
        ivs = [implied(r.vw, S, r.strike, T, r.type == "call") for r in atm.itertuples()]
        rows.append({"entry": entry, "expiry": exp, "S": S, "T": T, "iv": float(np.mean(ivs)),
                     "S_exp": st.loc[exp, "c"], "chain": first})
    return pd.DataFrame(rows)


def pick(chain: pd.DataFrame, typ: str, target: float):
    c = chain[chain.type == typ]
    c = c[c.strike >= target] if typ == "call" else c[c.strike <= target]
    if c.empty:
        return None
    r = c.loc[c.strike.idxmin() if typ == "call" else c.strike.idxmax()]
    return r


def run(cy: pd.DataFrame, divs: pd.DataFrame, st: pd.DataFrame, k: float):
    shares, cash = 100, 0.0
    basis = st.loc[cy.entry.iloc[0], "c"]
    log = []
    for c in cy.itertuples():
        move = k * c.iv * math.sqrt(c.T)
        typ = "call" if shares else "put"
        target = c.S * math.exp(move if shares else -move)
        r = pick(c.chain, typ, target)
        prem = max(r.vw - HAIRCUT, 0.0) if r is not None else 0.0
        cash += 100 * prem
        d = divs[(divs.ex_date > c.entry) & (divs.ex_date <= c.expiry)]
        if shares:
            cash += 100 * d.rate.sum()
        K = r.strike if r is not None else np.nan
        event = ""
        if r is not None and typ == "call" and c.S_exp > K:
            shares, cash, event = 0, cash + 100 * K, "called away"
        elif r is not None and typ == "put" and c.S_exp < K:
            shares, cash, event = 100, cash - 100 * K, "put assigned"
        log.append({"entry": c.entry, "expiry": c.expiry, "S": c.S, "iv": c.iv, "move_pct": math.exp(move) - 1,
                    "type": typ, "strike": K, "otm_pct": K / c.S - 1, "premium": prem,
                    "late": r is not None and r.date != c.entry, "S_exp": c.S_exp, "event": event,
                    "equity": shares * c.S_exp + cash - 100 * basis})
    return pd.DataFrame(log)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    st = pd.read_parquet(DATA / "stock_1Day.parquet")
    ob = pd.read_parquet(DATA / "option_entry_1Day.parquet")
    divs = pd.read_parquet(DATA / "dividends.parquet")
    divs["ex_date"] = pd.to_datetime(divs.ex_date)
    cy = cycles(st, ob)
    for k in (1.0, 1.5, 2.0):
        run(cy, divs, st, k).to_parquet(OUT / f"wheel_{k:g}sd.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
