"""Are prediction-market prices calibrated?  Where retail misprices, buying the other side pays.

Sample: every market with a daily history in data/predmkt/daily/ (pulled for the news / ticker work, so it leans
to liquid politics / economy / company / war markets) that resolved cleanly (Polymarket outcomePrices 1/0,
Kalshi result yes/no).  p = price of the outcome we hold history for (Polymarket first token, Kalshi Yes).

Snapshots: the price at 00:00 UTC every Friday while the market is open, dropping the last SKIP_DAYS before
it closed (a decided market waiting on resolution is not a bet).  A trader can take every snapshot in real
time; no close date or outcome is used to pick them.

Fixed before looking:
  K1  calibration: outcome rate vs price, by price bucket.  Favourite-longshot bias = longshots win less
      often than priced, favourites more.  t-stats cluster by event (one mean per event per bucket).
  K2  the trade: in each bucket, hold the cheap side to resolution; edge per contract = |y - p| on the side
      bought, less COST per contract (spread on Polymarket, fee on Kalshi, ~1c at the tails).
  K3  where it lives: venue, "by / before <date>" deadline markets vs the rest, first vs second half of time.

    python research/predmkt/calibration.py
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "predmkt"
OUT = ROOT / "out" / "predmkt"
SKIP_DAYS = 2
COST = 0.01
BUCKETS = [0, .02, .05, .10, .20, .35, .50, .65, .80, .90, .95, .98, 1.0001]
DEADLINE = r"\bby\b|before|\bin 20\d\d\b|end of"


def fname(venue: str, mid: str) -> Path:
    return DATA / "daily" / f"{venue}_{re.sub(r'[^A-Za-z0-9_.-]', '_', mid)[:120]}.parquet"


def markets() -> pd.DataFrame:
    rows = []
    for e in pd.read_parquet(DATA / "polymarket_events.parquet").itertuples():
        for m in json.loads(e.markets):
            op = m.get("outcomePrices")
            op = json.loads(op) if isinstance(op, str) else op
            if not op or len(op) != 2 or sorted(op) != ["0", "1"]:
                continue
            rows.append({"venue": "polymarket", "id": m.get("conditionId"), "event": f"pm{e.id}", "y": int(op[0] == "1"),
                         "text": f"{e.title} | {m.get('q') or ''}", "volume": float(m.get("volume") or 0),
                         "close": m.get("closedTime") or e.end})
    for e in pd.read_parquet(DATA / "kalshi_events.parquet").itertuples():
        for m in json.loads(e.markets):
            if m.get("result") not in ("yes", "no"):
                continue
            rows.append({"venue": "kalshi", "id": m["ticker"], "event": f"ks{e.event_ticker}", "series": e.series, "y": int(m["result"] == "yes"),
                         "text": f"{e.title} | {m.get('title') or ''}", "volume": float(m.get("volume") or 0),
                         "close": m.get("close_time") or e.close})
    df = pd.DataFrame(rows).drop_duplicates("id")
    df["close"] = pd.to_datetime(df.close, utc=True, errors="coerce", format="mixed")
    df = df[df.close.notna()]
    return df[[fname(v, i).exists() for v, i in zip(df.venue, df.id)]].reset_index(drop=True)


def snapshots(mk: pd.DataFrame) -> pd.DataFrame:
    out = []
    for r in mk.itertuples():
        p = pd.read_parquet(fname(r.venue, r.id)).p
        if p.empty:
            continue
        p = p[p.index <= r.close - pd.Timedelta(days=SKIP_DAYS)]
        p = p[p.index.dayofweek == 4]
        if p.empty:
            continue
        out.append(pd.DataFrame({"t": p.index, "p": p.values, "id": r.id, "event": r.event, "venue": r.venue, "y": r.y,
                                 "deadline": bool(re.search(DEADLINE, r.text.lower())),
                                 "days_left": (r.close - p.index).days}))
    s = pd.concat(out, ignore_index=True)
    s = s[(s.p > 0) & (s.p < 1)]
    s["bucket"] = pd.cut(s.p, BUCKETS, right=False)
    return s


def table(s: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for b, g in s.groupby("bucket", observed=True):
        ev = g.groupby("event").apply(lambda x: (x.y - x.p).mean())
        # the trade: buy Yes when it is under-priced on average, else buy No; edge per contract after cost
        side = 1 if (g.y - g.p).mean() > 0 else -1
        pay = side * (g.y - g.p) - COST
        cost_side = np.where(side == 1, g.p, 1 - g.p)
        evp = (side * ev - COST)
        rows.append({"bucket": str(b), "obs": len(g), "markets": g.id.nunique(), "events": len(ev), "price": g.p.mean(),
                     "won": g.y.mean(), "y-p": (g.y - g.p).mean(),
                     "t_event": ev.mean() / ev.std() * math.sqrt(len(ev)) if len(ev) > 2 else np.nan,
                     "buy": "YES" if side == 1 else "NO", "edge_c": 100 * pay.mean(), "roi": pay.sum() / cost_side.sum(),
                     "t_trade": evp.mean() / evp.std() * math.sqrt(len(evp)) if len(evp) > 2 else np.nan})
    return pd.DataFrame(rows)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    mk = markets()
    s = snapshots(mk)
    s.drop(columns="bucket").to_parquet(OUT / "calibration_snapshots.parquet", index=False)
    print(f"{len(mk):,} resolved markets with history ({mk.venue.value_counts().to_dict()}), {mk.event.nunique():,} events; "
          f"{len(s):,} Friday snapshots, {s.id.nunique():,} markets, {s.t.min():%Y-%m-%d} -> {s.t.max():%Y-%m-%d}")
    pd.set_option("display.width", 220)
    fmt = {"price": "{:.3f}".format, "won": "{:.3f}".format, "y-p": "{:+.3f}".format, "t_event": "{:+.2f}".format,
           "edge_c": "{:+.2f}".format, "roi": "{:+.1%}".format, "t_trade": "{:+.2f}".format}
    print("\nK1/K2 all snapshots (edge_c = cents per contract after 1c cost, roi = per $ staked, t by event):")
    t = table(s)
    t.to_parquet(OUT / "calibration_table.parquet", index=False)
    print(t.to_string(index=False, formatters=fmt))
    cuts = {"polymarket": s[s.venue == "polymarket"], "kalshi": s[s.venue == "kalshi"],
            "deadline (by/before)": s[s.deadline], "not deadline": s[~s.deadline]}
    mid = s.t.quantile(0.5)
    cuts.update({f"first half (< {mid:%Y-%m-%d})": s[s.t < mid], "second half": s[s.t >= mid],
                 "> 30 days left": s[s.days_left > 30], "<= 30 days left": s[s.days_left <= 30]})
    print("\nK3 tails by cut: y - p (t by event) in the longshot (<10c) and favourite (>90c) zones")
    for lab, g in cuts.items():
        parts = []
        for lo, hi, nm in ((0, .05, "<5c"), (.05, .10, "5-10c"), (.90, .95, "90-95c"), (.95, 1, ">95c")):
            x = g[(g.p >= lo) & (g.p < hi)]
            ev = x.groupby("event").apply(lambda z: (z.y - z.p).mean())
            tt = ev.mean() / ev.std() * math.sqrt(len(ev)) if len(ev) > 2 else np.nan
            parts.append(f"{nm} {100 * (x.y - x.p).mean():+5.1f}c (t {tt:+.1f}, {len(ev)} ev)")
        print(f"   {lab:28s} " + "   ".join(parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
