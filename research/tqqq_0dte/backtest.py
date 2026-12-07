"""Sell TQQQ 0DTE vol at 12:00 CT (13:00 ET), hold to the 16:00 ET close.

Days are organised by what the morning did by 13:00 ET: the open-to-13:00 move and the
morning range, read against the afternoon move the 13:00 ATM straddle implies.

Entry price of each leg = volume-weighted price of its trade bars 12:58-13:04 ET
(Alpaca has no historical option quotes), less SLIP per leg. Settlement = intrinsic at
TQQQ's 15:59 bar close. Half-days (close 13:00 ET) are dropped.

Structures (1 lot each, dollars):
  straddle   short ATM call + put
  fly        straddle + long wings at ATM +- implied move (rounded out)
  strangle   short call/put at ATM +- implied move
  condor     strangle + long wings WING dollars further out
  straddle_stop  straddle bought back if its 1-min mark reaches 2x credit
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "tqqq_0dte"
OUT = ROOT / "out" / "tqqq_0dte"
SLIP = 0.01
WING = 2.0
ENTRY = ("12:58", "13:05")


def entry_prices(ob: pd.DataFrame) -> pd.Series:
    t = ob.ts.dt.time
    w = ob[(t >= pd.Timestamp(ENTRY[0]).time()) & (t < pd.Timestamp(ENTRY[1]).time())]
    w = w.assign(pv=w.vw * w.v)
    g = w.groupby("occ")[["pv", "v"]].sum()
    return g.pv / g.v


def day_rows(day, st, ob, prev_close):
    s13 = st[st.ts.dt.time < pd.Timestamp("13:00").time()]
    if s13.empty or st.ts.dt.time.max() < pd.Timestamp("15:59").time():
        return None
    spot = s13.iloc[-1].c
    o = st.iloc[0].o
    hi, lo = s13.h.max(), s13.l.min()
    close = st[st.ts.dt.time <= pd.Timestamp("15:59").time()].iloc[-1].c
    aft = st[st.ts.dt.time >= pd.Timestamp("13:00").time()]
    px = entry_prices(ob)
    k = ob.drop_duplicates("occ").set_index("occ")[["type", "strike"]].join(px.rename("px"), how="inner")
    calls = k[k.type == "call"].set_index("strike").px
    puts = k[k.type == "put"].set_index("strike").px
    both = sorted(set(calls.index) & set(puts.index), key=lambda x: abs(x - spot))
    if not both:
        return None
    K = both[0]
    straddle = calls[K] + puts[K]
    imp = straddle  # dollar move the straddle implies

    def leg(typ, strike):
        s = calls if typ == "call" else puts
        return s.get(strike, np.nan)

    def intrinsic(typ, strike):
        return max(close - strike, 0) if typ == "call" else max(strike - close, 0)

    def pnl(legs):  # legs: (sign, type, strike); sign -1 = short
        prem = [leg(t, k) for _, t, k in legs]
        if any(pd.isna(p) for p in prem):
            return np.nan, np.nan
        cash = sum(-s * p - SLIP for (s, _, _), p in zip(legs, prem))
        settle = sum(s * intrinsic(t, k) for s, t, k in legs)
        return 100 * (cash + settle), 100 * cash

    kc = math.ceil(K + imp)
    kp = math.floor(K - imp)
    r = {"date": day, "spot13": spot, "close": close, "atm": K, "straddle_px": straddle,
         "implied_pct": imp / spot, "aft_move_pct": (close - spot) / spot,
         "aft_abs_vs_implied": abs(close - K) / imp,
         "aft_range_pct": (aft.h.max() - aft.l.min()) / spot,
         "gap_pct": o / prev_close - 1 if prev_close else np.nan,
         "morning_move_pct": spot / o - 1, "morning_range_pct": (hi - lo) / o,
         "morning_eff": abs(spot - o) / (hi - lo) if hi > lo else 0,
         "morning_range_vs_implied": (hi - lo) / imp}
    for name, legs in {
        "straddle": [(-1, "call", K), (-1, "put", K)],
        "fly": [(-1, "call", K), (-1, "put", K), (1, "call", kc), (1, "put", kp)],
        "strangle": [(-1, "call", kc), (-1, "put", kp)],
        "condor": [(-1, "call", kc), (-1, "put", kp), (1, "call", kc + WING), (1, "put", kp - WING)],
    }.items():
        r[name], r[name + "_credit"] = pnl(legs)
    r["fly_risk"] = 100 * (kc - K) - r["fly_credit"]
    r["condor_risk"] = 100 * WING - r["condor_credit"]

    # 2x-credit stop on the straddle, marked on 1-min leg closes (ffilled), after entry
    a = ob[(ob.strike == K) & (ob.ts.dt.time >= pd.Timestamp(ENTRY[1]).time())]
    m = a.pivot_table(index="ts", columns="type", values="c").ffill()
    credit = straddle - 2 * SLIP
    r["straddle_stop"] = r["straddle"]
    if {"call", "put"} <= set(m.columns):
        mark = (m.call + m.put).dropna()
        hit = mark[mark >= 2 * straddle]
        if len(hit):
            r["straddle_stop"] = 100 * (credit - hit.iloc[0] - 2 * SLIP)
            r["stop_time"] = hit.index[0].strftime("%H:%M")
    return r


def bucket(r):
    if r.morning_eff >= 0.6:
        return "trend " + ("up" if r.morning_move_pct > 0 else "down")
    return "range"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    st = pd.read_parquet(DATA / "stock_1Min.parquet")
    ob = pd.read_parquet(DATA / "option_1Min.parquet")
    ob = ob[ob.ts.dt.normalize().dt.tz_localize(None) == ob.expiry]
    st["d"] = st.ts.dt.normalize().dt.tz_localize(None)
    daily_close = st.groupby("d").c.last()
    rows = []
    sys.path.insert(0, str(ROOT))
    from backtest.client import AlpacaClient
    cal = AlpacaClient().calendar(f"{st.d.min():%Y-%m-%d}", f"{st.d.max():%Y-%m-%d}")
    half = {pd.Timestamp(x["date"]) for x in cal if x["close"] != "16:00"}
    for day, g in ob.groupby("expiry"):
        if day in half:
            continue
        prev = daily_close[daily_close.index < day]
        r = day_rows(day, st[st.d == day], g, prev.iloc[-1] if len(prev) else None)
        if r:
            rows.append(r)
    df = pd.DataFrame(rows)
    from research.tqqq_0dte.events import build
    ev = build(pd.DatetimeIndex(sorted(st.d.unique())))
    tags = ev.groupby("date").apply(lambda g: "; ".join(g.time_et + " " + g.event))
    df["events"] = df.date.map(tags).fillna("")
    df["bucket"] = df.apply(bucket, axis=1)
    df.to_parquet(OUT / "days.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
