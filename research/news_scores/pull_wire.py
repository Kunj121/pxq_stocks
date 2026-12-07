"""Pull the Benzinga wire (via Quant Data) for the watchlist into data/news_scores/wire.parquet.

    python research/news_scores/pull_wire.py                 # 2024-01-01 to now
    python research/news_scores/pull_wire.py --start 2026-11-01

One row per article. `tickers` keeps every tag, so the roundup rule can be
applied downstream. Monthly windows, each paginated to the end.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "research" / "quantdata"))
import news_watch as NW  # noqa: E402
from client import QuantData  # noqa: E402

OUT = REPO / "data" / "news_scores" / "wire.parquet"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--tickers", nargs="+", default=list(NW.WATCHLIST))
    a = p.parse_args()
    qd = QuantData()
    start = datetime.fromisoformat(a.start).replace(tzinfo=NW.ET)
    end = datetime.now(NW.ET)
    rows = []
    cur = start
    while cur < end:
        nxt = min((cur.replace(day=1) + timedelta(days=32)).replace(day=1), end)
        items = NW.fetch(qd, a.tickers, cur, nxt, max_pages=400)
        rows += [{"id": i.id, "ts": i.when, "ts_ms": i.ts_ms, "title": i.title,
                  "tickers": ";".join(i.tickers), "n_tickers": len(i.tickers),
                  "topics": ";".join(i.topics)} for i in items]
        print(f"{cur:%Y-%m} {len(items):6d}", flush=True)
        cur = nxt
    df = pd.DataFrame(rows).drop_duplicates("id").sort_values("ts_ms").reset_index(drop=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists() and a.start != "2024-01-01":
        old = pd.read_parquet(OUT)
        df = pd.concat([old, df]).drop_duplicates("id").sort_values("ts_ms").reset_index(drop=True)
    df.to_parquet(OUT, index=False)
    print(f"{len(df)} articles -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
