"""Daily Kalshi Yes bid / ask closes (the mid in data/predmkt/daily/ hides the spread), for the resolved markets
used by calibration.py.  Public candlesticks endpoint, parallel, resumable.

    python research/predmkt/kalshi_ba.py

Output: data/predmkt/daily_ks_ba/<ticker>.parquet  (t: UTC; bid, ask in dollars; NaN when that side was empty)
"""
from __future__ import annotations

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.predmkt.calibration import markets  # noqa: E402
from research.predmkt.history import KALSHI, get  # noqa: E402

OUT = ROOT / "data" / "predmkt" / "daily_ks_ba"


def one(r) -> None:
    f = OUT / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', r.id)[:120]}.parquet"
    if f.exists():
        return
    series = r.series
    rows, s, stop = [], int((r.close - pd.Timedelta(days=4000)).timestamp()), int(r.close.timestamp()) + 86400
    s = max(s, int(pd.Timestamp("2021-01-01", tz="UTC").timestamp()))
    while s < stop:
        e = min(s + 4000 * 86400, stop)
        for c in get(f"{KALSHI}/series/{series}/markets/{r.id}/candlesticks?start_ts={s}&end_ts={e}&period_interval=1440").get("candlesticks", []) or []:
            b, a = (c.get("yes_bid") or {}).get("close_dollars"), (c.get("yes_ask") or {}).get("close_dollars")
            rows.append((c["end_period_ts"], float(b) if b not in (None, "") else None, float(a) if a not in (None, "") else None))
        s = e
    pd.DataFrame(rows, columns=["ts", "bid", "ask"]).assign(t=lambda d: pd.to_datetime(d.ts, unit="s", utc=True)).drop(columns="ts").to_parquet(f)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    mk = markets()
    mk = mk[mk.venue == "kalshi"]
    # only markets that sit in a tested zone (10-35c or 65-95c on the mid) on some Friday snapshot
    snap = pd.read_parquet(ROOT / "out" / "predmkt" / "calibration_snapshots.parquet")
    snap = snap[(snap.venue == "kalshi") & (((snap.p >= .10) & (snap.p < .35)) | ((snap.p >= .65) & (snap.p < .95)))]
    mk = mk[mk.id.isin(snap.id)]
    print(f"{len(mk)} Kalshi markets", flush=True)
    with ThreadPoolExecutor(8) as ex:
        for i, _ in enumerate(ex.map(one, mk.itertuples())):
            if i % 1000 == 0:
                print(i, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
