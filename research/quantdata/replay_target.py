"""Replay the AUTO target rule on every buy-side signal of the given sessions.

    python research/quantdata/replay_target.py 2026-11-16 2026-11-17
    python research/quantdata/replay_target.py 2026-11-17 --z 0.1 0.25 0.5

For each ledger row that passes the entry gates (ASK/ABOVE_ASK, no COB, printed
by 15:30 ET): entry = our fill if the lot was traded (`data/paper_trades/state.json`,
scp'd from the droplet), else the first 1-minute bar close after the print; sigma_1h
from the ledger's IV, delta and spot; then walk the option's 1-minute bars under each
rule — target hit when a bar HIGH touches it, after one hour a close below entry
sells, 15:50 sells at the close. Prints the per-signal table and the totals at a
flat stake per signal and at the sizes actually run.

**Trade bars, not quotes.** Alpaca keeps no option quote history, so a target counts
as hit when a trade printed there, which flatters thin contracts (one lifted offer
is a "hit") and starves them (a quote that moved without a trade is invisible). On
2026-11-17 BIDU 70C and DELL 355P were wrong in opposite directions for exactly
these reasons. From 2026-11-18 the trader records `max_gain` — the best bid-based
gain it saw during each hold — and that column, shown by `paper_trader.py gaps`,
is the exact replay; this script is the approximation for the lots before it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]
import paper_trader as T  # noqa: E402

ET = "America/New_York"
STATE = ROOT / "data" / "paper_trades" / "state.json"
STAKE = 16_000.0


def replay(path: pd.DataFrame, entry: float, t_in: pd.Timestamp, target: float,
           band_unit: float | None = None) -> tuple[float, str]:
    """`band_unit` None: the 11-17 rule, any red after the hour sells. Otherwise the
    clock-scaled band: after the hour sell when a close is below
    entry x (1 - band_unit x sqrt(hours left to 15:50))."""
    px_t = entry * (1 + target)
    for bar in path.itertuples():
        if bar.h >= px_t:
            return px_t, "t"
        if bar.t.strftime("%H:%M") >= T.AUTO_EOD:
            return bar.c, "e"
        if bar.t >= t_in + pd.Timedelta(hours=1):
            if band_unit is None:
                if bar.c < entry:
                    return bar.c, "r"
            else:
                band = T.stop_band(band_unit, T.hours_left(bar.t.to_pydatetime()))
                if bar.c <= entry * (1 - band):
                    return bar.c, "b"
    return (path.c.iloc[-1], "l") if len(path) else (entry, "-")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("sessions", nargs="+", metavar="YYYY-MM-DD")
    p.add_argument("--z", nargs="*", type=float, default=[0.05, 0.1, 0.15, 0.25, 0.35, 0.5])
    p.add_argument("--stake", type=float, default=STAKE)
    a = p.parse_args()
    api = T.Alpaca()
    led = pd.concat([pd.read_parquet(ROOT / "data" / "sweep_alerts" / f"alerts_{d}.parquet")
                     for d in a.sessions], ignore_index=True)
    led["id"] = led["id"].astype(str)
    lots = json.loads(STATE.read_text()).get("lots", {}) if STATE.is_file() else {}
    sig = led[led["tradeSideCode"].isin(T.BUY_SIDES) & ~led["tradeType"].str.contains("COB")]
    rows, skipped = [], []
    for r in sig.itertuples():
        name = f"{r.ticker} {r.strikePrice:g}{r.contractType[0]}"
        ts = pd.Timestamp(r.ts).tz_convert(ET)
        day = ts.strftime("%Y-%m-%d")
        if ts.strftime("%H:%M") > T.AUTO_LAST_ENTRY:
            skipped.append(f"{name} {day[5:]} (after {T.AUTO_LAST_ENTRY})")
            continue
        sym = T.occ_symbol(r.ticker, r.expirationDate, r.contractType, r.strikePrice)
        # without an OPRA agreement the bars endpoint refuses any window that touches
        # the last 15 minutes, so cap the end of a live session at now - 16 min
        cap = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")
        out = api.get("/v1beta1/options/bars", base=T.DATA_BASE, symbols=sym, timeframe="1Min",
                      start=ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
                      end=min(f"{day}T21:00:00Z", cap), limit=1000)
        b = pd.DataFrame((out or {}).get("bars", {}).get(sym, []))
        if not len(b):
            skipped.append(f"{name} {day[5:]} (no bars)")
            continue
        b["t"] = pd.to_datetime(b["t"]).dt.tz_convert(ET)
        lot = lots.get(r.id)
        if lot and lot.get("entry_price"):
            entry, t_in, size, src = lot["entry_price"], pd.Timestamp(lot["opened_at"]), lot["size"], "fill"
        else:
            after = b[b.t >= ts + pd.Timedelta(minutes=1)]
            if not len(after):
                skipped.append(f"{name} {day[5:]} (no bar after print)")
                continue
            entry, t_in, src = after.c.iloc[0], after.t.iloc[0], "bar"
            size = max(1, round(a.stake / (entry * 100)))
        s1h = T.sigma_1h(r.stockPrice, r.impliedVolatility / 100, r.absdelta, entry) or 0.0
        path = b[b.t > t_in]
        rec = {"sig": name, "day": day[5:], "entry": entry, "src": src, "size": size, "s1h": s1h,
               "bars": len(path), "actual": (lot or {}).get("pnl"), "n_stake": max(1, round(a.stake / (entry * 100)))}
        for z in a.z:
            px, how = replay(path, entry, t_in, z * s1h)
            rec[("z", z)], rec[("h", z)] = (px / entry - 1) * 100, how
            px, how = replay(path, entry, t_in, z * s1h, band_unit=z * s1h if s1h else T.AUTO_STOP)
            rec[("z", f"{z}b")], rec[("h", f"{z}b")] = (px / entry - 1) * 100, how
        px, how = replay(path, entry, t_in, T.AUTO_TARGET)
        rec[("z", "fix")], rec[("h", "fix")] = (px / entry - 1) * 100, how
        rows.append(rec)
    if not rows:
        print("nothing to replay")
        return 1
    cols = [k for z in a.z for k in (z, f"{z}b")]
    print(f"{'signal':14s} {'day':5s} {'entry':>6s} {'src':>4s} {'σ1h':>4s} {'bars':>4s} {'fixed':>8s} | "
          + " ".join(f"{('z='+str(z)) if isinstance(z, float) else z.replace('b', '+band'):>10s}" for z in cols)
          + f" | {'actual $':>8s}")
    for r in rows:
        cells = " ".join(f"{r[('z', z)]:+8.1f}%{r[('h', z)]}" for z in cols)
        act = "" if r["actual"] is None else f"{r['actual']:+.0f}"
        print(f"{r['sig']:14s} {r['day']:5s} {r['entry']:6.2f} {r['src']:>4s} {r['s1h']*100:3.0f}% {r['bars']:4d} "
              f"{r[('z', 'fix')]:+6.1f}%{r[('h', 'fix')]} | {cells} | {act:>8s}")
    print("\nexit: t = target hit, r = red after 1h, b = below the clock-scaled band after 1h, e = 15:50 close, l = last bar\n")
    print(f"{'rule':12s} {'hits':>5s} {'mean':>7s} {'median':>7s} {'$ @ stake':>11s} {'$ @ actual':>11s}")
    for label, key in [(f"fixed {T.AUTO_TARGET*100:g}%", "fix")] + [(f"z={z}", z) for z in a.z] + [(f"z={z}+band", f"{z}b") for z in a.z]:
        rets = sorted(r[("z", key)] for r in rows)
        hits = sum(r[("h", key)] == "t" for r in rows)
        p_stake = sum(r[("z", key)] / 100 * r["entry"] * 100 * r["n_stake"] for r in rows)
        p_act = sum(r[("z", key)] / 100 * r["entry"] * 100 * r["size"] for r in rows)
        print(f"{label:12s} {hits:2d}/{len(rows):<2d} {sum(rets)/len(rets):+6.1f}% {rets[len(rets)//2]:+6.1f}% "
              f"{p_stake:+11,.0f} {p_act:+11,.0f}")
    if skipped:
        print("\nnot replayed: " + "; ".join(skipped))
    print("\ntrade bars only, no quote history: a target counts as hit when a bar HIGH touches it "
          "(optimistic on thin contracts); red/15:50 exits use bar closes. See the module docstring.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
