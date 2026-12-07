"""Hourly price history for selected Polymarket markets (the "Yes" token) and Kalshi markets.

clob.polymarket.com/prices-history returns hourly points (fidelity=60) only for windows of
about two weeks; longer windows 400, and interval=max is daily only. So each market's
life is paged in WINDOW_DAYS chunks. Public and read-only.

    python research/predmkt/history.py            # markets listed in data/predmkt/selected.parquet

Kalshi: /series/{series}/markets/{ticker}/candlesticks?period_interval=60 (public; the
/markets/{ticker}/candlesticks path 404s), paged in KALSHI_WINDOW_DAYS chunks; p is the
bid/ask midpoint at the hour's close, with the last trade kept beside it.

    python research/predmkt/history.py --kalshi   # markets in data/predmkt/selected_kalshi.parquet

Output: data/predmkt/hourly/<conditionId>.parquet  (t: UTC, p: Yes price)
        data/predmkt/hourly_kalshi/<ticker>.parquet (t, p, bid, ask, last, volume)
"""
from __future__ import annotations

import gzip
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "predmkt"
CLOB = "https://clob.polymarket.com/prices-history"
WINDOW_DAYS = 14
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
KALSHI_WINDOW_DAYS = 30


def get(url: str, tries: int = 5):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "pxq-research", "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
                return json.loads(gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                return {"history": []}
            time.sleep(2 ** i)
        except Exception:  # noqa: BLE001 - timeouts; back off
            time.sleep(2 ** i)
    return {"history": []}


def hourly(token: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    rows, s = [], int(start.timestamp())
    stop = int(end.timestamp())
    while s < stop:
        e = min(s + WINDOW_DAYS * 86400, stop)
        rows += get(f"{CLOB}?market={token}&startTs={s}&endTs={e}&fidelity=60").get("history", [])
        s = e
        time.sleep(0.05)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["t"] = pd.to_datetime(df.t, unit="s", utc=True)
    return df.drop_duplicates("t").sort_values("t")


def kalshi_hourly(series: str, ticker: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    rows, s = [], int(start.timestamp())
    stop = int(end.timestamp())
    f = lambda d, k: float(d[k]) if d and d.get(k) not in (None, "") else None  # noqa: E731
    while s < stop:
        e = min(s + KALSHI_WINDOW_DAYS * 86400, stop)
        url = f"{KALSHI}/series/{series}/markets/{ticker}/candlesticks?start_ts={s}&end_ts={e}&period_interval=60"
        for c in get(url).get("candlesticks", []) or []:
            bid, ask = f(c.get("yes_bid"), "close_dollars"), f(c.get("yes_ask"), "close_dollars")
            rows.append({"t": c["end_period_ts"], "bid": bid, "ask": ask, "last": f(c.get("price"), "close_dollars"),
                         "volume": float(c.get("volume_fp") or 0)})
        s = e
        time.sleep(0.08)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["t"] = pd.to_datetime(df.t, unit="s", utc=True)
    df["p"] = (df.bid + df.ask) / 2
    return df.drop_duplicates("t").sort_values("t")


def main_kalshi() -> int:
    sel = pd.read_parquet(DATA / "selected_kalshi.parquet")
    out = DATA / "hourly_kalshi"
    out.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(sel.itertuples()):
        f = out / f"{r.ticker}.parquet"
        if f.exists():
            continue
        h = kalshi_hourly(r.series, r.ticker, pd.Timestamp(r.start), pd.Timestamp(r.end))
        h.to_parquet(f, index=False)
        if i % 25 == 0:
            print(f"kalshi {i}/{len(sel)} {r.ticker} {len(h)} pts", flush=True)
    return 0


def main() -> int:
    if "--kalshi" in sys.argv:
        return main_kalshi()
    sel = pd.read_parquet(DATA / "selected.parquet")
    out = DATA / "hourly"
    out.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(sel.itertuples()):
        f = out / f"{r.conditionId}.parquet"
        if f.exists():
            continue
        h = hourly(r.token_yes, pd.Timestamp(r.start), pd.Timestamp(r.end))
        h.to_parquet(f, index=False)
        if i % 25 == 0:
            print(f"{i}/{len(sel)} {r.question[:60]} {len(h)} pts", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
