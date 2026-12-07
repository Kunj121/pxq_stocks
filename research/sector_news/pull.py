"""Every Benzinga wire article (via Quant Data) tagged with a current S&P 500 name, 2021 -> now.

Quant Data's news history starts in January 2021. Each article carries a per-ticker
sentiment label and Benzinga topic tags. Pulled in weekly windows, tickers in chunks of
100, each window paged to the end; resumable by week.

    python research/sector_news/pull.py

Output: data/sector_news/articles.parquet (one row per article) and
        data/sector_news/mentions.parquet (one row per article x tagged ticker).
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research" / "quantdata"))
import news_watch as NW  # noqa: E402
from client import QuantData  # noqa: E402

OUT = ROOT / "data" / "sector_news"
START = datetime(2021, 1, 1, tzinfo=NW.ET)


def fetch_retry(qd, syms, cur, nxt, tries: int = 6):
    for i in range(tries):
        try:
            return NW.fetch(qd, syms, cur, nxt, max_pages=200)
        except Exception:  # noqa: BLE001 - read timeouts from the MCP gateway; back off and retry
            if i == tries - 1:
                raise
            time.sleep(5 * 2 ** i)


def universe() -> list[str]:
    p = pd.read_parquet(ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet", columns=["gics_source"])
    last = p.xs(p.index.get_level_values(0).max(), level=0)
    return sorted(last[last.gics_source == "ssga"].index)


def main() -> int:
    qd, syms = QuantData(), universe()
    parts = OUT / "weeks"
    parts.mkdir(parents=True, exist_ok=True)
    cur, end = START, datetime.now(NW.ET)
    while cur < end:
        nxt = min(cur + timedelta(days=7), end)
        f = parts / f"{cur:%Y-%m-%d}.parquet"
        if not f.exists() or nxt >= end - timedelta(days=7):
            items = {}
            for i in range(0, len(syms), 100):
                for it in fetch_retry(qd, syms[i:i + 100], cur, nxt):
                    items[it.id] = it
            pd.DataFrame([{"id": it.id, "ts_ms": it.ts_ms, "title": it.title,
                           "tickers": ";".join(f"{k}:{v}" for k, v in it.tickers.items()),
                           "topics": ";".join(it.topics)} for it in items.values()]).to_parquet(f, index=False)
            print(f"{cur:%Y-%m-%d} {len(items):5d}", flush=True)
        cur = nxt
    art = pd.concat([pd.read_parquet(f) for f in sorted(parts.glob("*.parquet"))], ignore_index=True)
    art = art.drop_duplicates("id")
    art["ts"] = pd.to_datetime(art.ts_ms, unit="ms", utc=True).dt.tz_convert("America/New_York")
    art["n_tickers"] = art.tickers.str.count(";") + 1
    art.to_parquet(OUT / "articles.parquet", index=False)
    m = art[["id", "ts", "n_tickers", "topics", "tickers"]].assign(tk=art.tickers.str.split(";")).explode("tk")
    m[["ticker", "sentiment"]] = m.tk.str.rsplit(":", n=1, expand=True)
    m.drop(columns=["tk", "tickers"]).to_parquet(OUT / "mentions.parquet", index=False)
    print(f"{len(art):,} articles, {len(m):,} mentions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
