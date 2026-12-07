"""Session volume profile for one symbol — levels, nodes, developing POC.

    python research/volume_profile/levels.py META
    python research/volume_profile/levels.py META --asof 2026-09-04 --chart

Prints the profile you would read off a chart, plus the three things a chart
does not tell you: how much volume the POC bin actually holds (a POC under
~7% of session volume is an argmax over near-ties, not a level), whether the
session traded two distributions, and which prior POCs are still naked.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Runnable both as `python research/volume_profile/levels.py` (which puts only
# this directory on sys.path) and as `python -m research.volume_profile.levels`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backtest.data import _last_settled_date
from research.volume_profile.profile import (
    _hist, dense, developing, grid_width, load_minutes, nodes, session_levels,
    session_table,
)

OUT = "data/volume_profile"


def text_profile(hist: pd.Series, width: float, lv, px: float,
                 rows: int = 34) -> str:
    """The histogram, sideways, with the levels marked."""
    h = dense(hist, width).sort_index(ascending=False)
    if len(h) > rows:                       # fold to `rows` bands to stay legible
        k = int(np.ceil(len(h) / rows))
        idx = h.index.to_numpy()
        h = h.groupby(np.arange(len(h)) // k).sum()
        h.index = idx[::k][:len(h)] - width * (k - 1)   # fold DOWNWARD: label the band's low edge
        width = width * k
    peak = h.max()
    out = []
    for lo, v in h.items():
        hi = lo + width
        bar = "#" * int(round(40 * v / peak))
        marks = []
        if lo <= lv.poc < hi:
            marks.append("POC")
        if lo <= lv.vah < hi:
            marks.append("VAH")
        if lo <= lv.val < hi:
            marks.append("VAL")
        if lo <= lv.vwap < hi:
            marks.append("vwap")
        if lo <= px < hi:
            marks.append("<<< price")
        out.append(f"  {lo:8.2f} {bar:<40s} {v/1e3:7.0f}k  {' '.join(marks)}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol", nargs="?", default="META")
    ap.add_argument("--asof", default=None, help="session to report (default: last)")
    ap.add_argument("--lookback", type=int, default=252,
                    help="sessions of context; also the grid calibration window, "
                         "so shortening it can move every level")
    ap.add_argument("--adjustment", default="raw",
                    help="raw keeps levels on the prices that traded; 'all' "
                         "back-scales by dividends (~88bp on META by 2023)")
    ap.add_argument("--target-bins", type=int, default=40)
    ap.add_argument("--width", type=float, default=None)
    ap.add_argument("--chart", action="store_true", help="draw the histogram")
    ap.add_argument("--live", type=float, default=None, help="live price, from Robinhood")
    ap.add_argument("--save", action="store_true", help="write the session table to parquet")
    a = ap.parse_args()

    # Default to the last SETTLED session, not today. The cache only stores
    # settled bars, so asking for today sends every run to Alpaca for an
    # unsettled tail -- which turned a 16s run into two minutes.
    end = a.asof or _last_settled_date().isoformat()
    start = (pd.Timestamp(end) - pd.Timedelta(days=int(a.lookback * 1.6))).strftime("%Y-%m-%d")
    d = load_minutes(a.symbol, start, end, adjustment=a.adjustment)
    if d.empty:
        raise SystemExit(f"no bars for {a.symbol} in {start}..{end}")

    w = a.width or grid_width(d, a.target_bins)
    t = session_table(d, width=w)
    day = t.index[-1]
    bars = d[d["session"] == day]
    lv = session_levels(bars, width=w)
    px = a.live if a.live is not None else float(bars["close"].iloc[-1])
    tag = "live" if a.live is not None else "session close"

    print(f"=== {a.symbol} — session volume profile {day:%Y-%m-%d} ===")
    print(f"bars: {len(bars)} regular-session minutes  |  grid ${w:g} "
          f"({lv.bins} bins)  |  adjustment={a.adjustment}")
    if a.width is None:
        print(f"  grid calibrated on {min(len(t), 252)} sessions "
              f"(median range ${(t['hi']-t['lo']).tail(252).median():.2f} / "
              f"{a.target_bins} bins) — pin --width {w:g} to freeze it")
    if len(t) < 2:
        print("WARNING: no prior session in range; reference levels unavailable")
    print(f"price {px:.2f} ({tag})   open {bars['open'].iloc[0]:.2f}  "
          f"range {lv.lo:.2f}-{lv.hi:.2f}")

    print(f"\n--- levels ---\n  {lv}")
    print(f"  POC holds {lv.poc_share*100:.1f}% of session volume"
          + ("  [THIN — argmax over near-ties, treat the VA edges as the levels]"
             if lv.poc_share < 0.07 else ""))
    if np.isfinite(lv.dip):
        print(f"  2nd shelf {lv.poc2:.2f} ({lv.poc2_share*100:.1f}%), "
              f"valley/smaller-shelf = {lv.dip:.2f}"
              + ("  <- two distributions, middle rejected" if lv.bimodal() else ""))

    h = _hist(bars, w, "vwap")
    hvn, lvn = nodes(h, w)
    print(f"  HVN: {', '.join(f'{x:.2f}' for x in hvn) or '-'}")
    print(f"  LVN: {', '.join(f'{x:.2f}' for x in lvn) or '-'}")

    r = t.iloc[-1]
    if len(t) > 1:
        print(f"\n--- prior session {t.index[-2]:%Y-%m-%d} ---")
        print(f"  POC {r.prior_poc:.2f}  VA {r.prior_val:.2f}-{r.prior_vah:.2f}  "
              f"VWAP {r.prior_vwap:.2f}")
        o = float(bars["open"].iloc[0])
        where = ("ABOVE prior value" if o > r.prior_vah else
                 "BELOW prior value" if o < r.prior_val else "INSIDE prior value")
        print(f"  open {o:.2f} -> {where}")
        acc = ("accepted above" if px > r.prior_vah else
               "accepted below" if px < r.prior_val else "back inside")
        print(f"  {tag} {px:.2f} -> {acc}")

    ib = bars.iloc[:60]
    print(f"\n--- initial balance (first 60 min) ---")
    print(f"  {ib['low'].min():.2f}-{ib['high'].max():.2f}  "
          f"= {100*(ib['high'].max()-ib['low'].min())/(lv.hi-lv.lo):.0f}% of the day's range")

    dev = developing(bars, width=w, every=30)
    print(f"\n--- developing POC (every 30 min) ---")
    for ts, row in dev.iterrows():
        print(f"  {ts:%H:%M}  POC {row.poc:8.2f}  VA {row.val:8.2f}-{row.vah:8.2f}"
              f"  {row.volume/1e6:5.1f}M")
    full = developing(bars, width=w)          # every minute, for the path
    path = full["poc"]
    print(f"  POC migration {path.iloc[-1] - path.iloc[0]:+.2f} net, "
          f"path {path.min():.2f}-{path.max():.2f}, "
          f"{int((path.diff() != 0).sum())} changes")
    print(f"  NOTE the first ~30 min of developing value area is degenerate "
          f"(too few bins populated to mean anything)")

    naked = []
    for i in range(max(0, len(t) - 41), len(t) - 1):
        p = t["poc"].iloc[i]
        later = t.iloc[i + 1:]
        if not ((later["lo"] <= p) & (later["hi"] >= p)).any():
            naked.append((t.index[i], p))
    print(f"\n--- naked prior POCs (last 40 sessions, never revisited) ---")
    for dt, p in naked[-8:]:
        print(f"  {dt:%Y-%m-%d}  {p:8.2f}  ({p-px:+.2f} from price)")
    if not naked:
        print("  none")

    va_w = (t["vah"] - t["val"])
    print(f"\n--- context ({len(t)} sessions) ---")
    print(f"  value-area width {va_w.iloc[-1]:.2f} = "
          f"{100*(va_w.rank(pct=True).iloc[-1]):.0f}th pct of the sample")
    print(f"  POC share median {t['poc_share'].median()*100:.1f}%  |  "
          f"sessions flagged two-distribution: {int(t['bimodal'].sum())}/{len(t)}"
          f"  (cut is UNVALIDATED — see README)")

    if a.chart:
        print(f"\n--- profile ---")
        print(text_profile(h, w, lv, px))

    if a.save:
        import pathlib
        pathlib.Path(OUT).mkdir(parents=True, exist_ok=True)
        f = f"{OUT}/{a.symbol}_sessions.parquet"
        t.to_parquet(f)
        print(f"\nwrote {f}  ({len(t)} sessions)")


if __name__ == "__main__":
    main()
