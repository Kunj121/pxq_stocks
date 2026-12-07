"""calibration.py at prices you could have traded, one snapshot per market.

Kalshi: buy Yes at the ask, No at 1 - bid (daily closes from kalshi_ba.py, same 00:00 ET stamp as the mid), plus the
taker fee ceil(7 * P * (1 - P)) cents per contract.  A snapshot with an empty side is not tradeable and is dropped.
Polymarket: the history is a single price; pay HALF_SPREAD each way and keep markets with >= PM_MIN_VOL traded.

Rules fixed before the run (from the mid-price pass, so this is the confirmation, not the search):
  LONG_YES  price in [0.10, 0.35): buy Yes        SHORT_YES  price in [0.65, 0.95): buy No
  zone membership is judged on the mid; the fill is the ask / bid.  One snapshot per market: the first Friday in the zone.

    python research/predmkt/calib_exec.py
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "predmkt"
OUT = ROOT / "out" / "predmkt"
HALF_SPREAD = 0.01
PM_MIN_VOL = 100_000
ZONES = {"LONG_YES 10-35c": (0.10, 0.35, 1), "SHORT_YES 65-95c": (0.65, 0.95, -1)}


def tstat(x) -> float:
    return x.mean() / x.std() * math.sqrt(len(x)) if len(x) > 2 else np.nan


def ks_quotes(ids) -> pd.DataFrame:
    out = []
    for i in ids:
        f = DATA / "daily_ks_ba" / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', i)[:120]}.parquet"
        if f.exists():
            q = pd.read_parquet(f)
            out.append(q.assign(id=i))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["t", "bid", "ask", "id"])


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from research.predmkt.calibration import markets
    s = pd.read_parquet(OUT / "calibration_snapshots.parquet")
    vol = markets().set_index("id").volume
    s["volume"] = s.id.map(vol)
    q = ks_quotes(s[s.venue == "kalshi"].id.unique())
    s = s.merge(q, on=["id", "t"], how="left")
    rows = []
    for name, (lo, hi, side) in ZONES.items():
        z = s[(s.p >= lo) & (s.p < hi)].sort_values("t").groupby("id").first().reset_index()
        pm = z[(z.venue == "polymarket") & (z.volume >= PM_MIN_VOL)].copy()
        pm["fill"] = np.where(side == 1, pm.p + HALF_SPREAD, 1 - pm.p + HALF_SPREAD)
        pm["fee"] = 0.0
        ks = z[(z.venue == "kalshi")].dropna(subset=["bid", "ask"]).copy()
        ks = ks[(ks.bid > 0) & (ks.ask < 1)]
        ks["fill"] = np.where(side == 1, ks.ask, 1 - ks.bid)
        ks["fee"] = np.ceil(7 * ks.fill * (1 - ks.fill) - 1e-9) / 100
        for venue, g in (("polymarket", pm), ("kalshi", ks), ("both", pd.concat([pm, ks]))):
            won = g.y if side == 1 else 1 - g.y
            g = g.assign(pnl=won - g.fill - g.fee)
            ev = g.groupby("event").pnl.mean()
            mid = g.t.quantile(0.5)
            rows.append({"zone": name, "venue": venue, "markets": len(g), "events": len(ev), "avg_fill": g.fill.mean(),
                         "win": won.mean(), "pnl_c": 100 * g.pnl.mean(), "roi": g.pnl.sum() / g.fill.sum(), "t_event": tstat(ev),
                         "half1_c": 100 * g[g.t < mid].pnl.mean(), "half2_c": 100 * g[g.t >= mid].pnl.mean(),
                         "spread_c": 100 * (g.ask - g.bid).median() if venue == "kalshi" else np.nan})
    r = pd.DataFrame(rows)
    r.to_parquet(OUT / "calibration_exec.parquet", index=False)
    pd.set_option("display.width", 220)
    print(r.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
