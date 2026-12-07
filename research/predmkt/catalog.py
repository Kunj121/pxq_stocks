"""Catalogue the news-bearing Polymarket and Kalshi events (open and closed).

Polymarket: events under the TAGS below (paging the whole venue is mostly sports).
Kalshi: every event of every series in CATEGORIES (Financials is left out: it is mostly
daily index-range markets that track prices, not news).

Public, unauthenticated endpoints; read-only. One row per event with its creation/start
date, end date, status, volume, liquidity, category/tags and the child market ids needed
to pull price history later.

    python research/predmkt/catalog.py

Output: data/predmkt/{polymarket_events,kalshi_events}.parquet
"""
from __future__ import annotations

import gzip
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[2] / "data" / "predmkt"
TAGS = ["politics", "economy", "business", "geopolitics", "finance", "tech", "world", "elections"]
CATEGORIES = {"Politics", "Economics", "Companies", "World", "Commodities", "Health", "Science and Technology", "Elections"}
GAMMA = "https://gamma-api.polymarket.com/events/keyset"  # /events caps offset; keyset pages by after_cursor
KALSHI = "https://api.elections.kalshi.com/trade-api/v2/events"


def get(url: str, params: dict, tries: int = 5) -> object:
    u = url + "?" + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            # Gamma serves /events pages above 50 rows gzip-only (406 "gzip_required" otherwise)
            req = urllib.request.Request(u, headers={"User-Agent": "pxq-research", "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return json.loads(body)
        except Exception:  # noqa: BLE001 - transient HTTP/timeouts: back off and retry
            time.sleep(2 ** i)
    raise RuntimeError(f"failed: {u}")


def polymarket() -> pd.DataFrame:
    rows = []
    for tag in TAGS:
      for closed in ("true", "false"):
        cursor, n = None, 0
        while True:
            params = {"limit": 500, "closed": closed, "tag_slug": tag}
            if cursor:
                params["after_cursor"] = cursor
            d = get(GAMMA, params)
            page = d.get("events") or []
            for e in page:
                mk = e.get("markets") or []
                rows.append({
                    "id": e.get("id"), "slug": e.get("slug"), "title": e.get("title"),
                    "created": e.get("createdAt"), "start": e.get("startDate"), "end": e.get("endDate"),
                    "closed": e.get("closed"), "volume": float(e.get("volume") or 0),
                    "liquidity": float(e.get("liquidity") or 0),
                    "tags": ";".join(t.get("label", "") for t in (e.get("tags") or [])),
                    "n_markets": len(mk),
                    "markets": json.dumps([{"q": m.get("question"), "tokens": m.get("clobTokenIds"),
                                            "outcomes": m.get("outcomes"), "conditionId": m.get("conditionId"),
                                            "volume": m.get("volume"), "closedTime": m.get("closedTime"),
                                            "outcomePrices": m.get("outcomePrices")} for m in mk]),
                })
            n += len(page)
            if n % 2000 < 100:
                print(f"polymarket {tag} closed={closed} {n}", flush=True)
            cursor = d.get("next_cursor")
            if not page or not cursor:
                break
            time.sleep(0.15)
    return pd.DataFrame(rows).drop_duplicates("id")


def kalshi() -> pd.DataFrame:
    rows = []
    series = [x for x in get(KALSHI.replace("/events", "/series"), {}).get("series", []) if x.get("category") in CATEGORIES]
    print(f"kalshi: {len(series)} series in {sorted(CATEGORIES)}", flush=True)
    for k, ser in enumerate(series):
        cursor, status = None, "any"
        while True:
            params = {"limit": 200, "series_ticker": ser["ticker"], "with_nested_markets": "true"}
            if cursor:
                params["cursor"] = cursor
            d = get(KALSHI, params)
            for e in d.get("events") or []:
                mk = e.get("markets") or []
                opens = [m.get("open_time") for m in mk if m.get("open_time")]
                rows.append({
                    "event_ticker": e.get("event_ticker"), "series": e.get("series_ticker"), "title": e.get("title"),
                    "sub_title": e.get("sub_title"), "category": e.get("category") or ser.get("category"), "status": status,
                    "open": min(opens) if opens else None,
                    "close": max((m.get("close_time") for m in mk if m.get("close_time")), default=None),
                    "volume": sum(float(m.get("volume") or m.get("volume_fp") or 0) for m in mk), "n_markets": len(mk),
                    "markets": json.dumps([{"ticker": m.get("ticker"), "title": m.get("title") or m.get("yes_sub_title"),
                                            "result": m.get("result"), "volume": m.get("volume") or m.get("volume_fp"),
                                            "open_time": m.get("open_time"), "close_time": m.get("close_time")} for m in mk]),
                })
            cursor = d.get("cursor")
            if not cursor:
                break
            time.sleep(0.05)
        if k % 250 == 0:
            print(f"kalshi series {k}/{len(series)} events {len(rows)}", flush=True)
        time.sleep(0.05)
    return pd.DataFrame(rows).drop_duplicates("event_ticker")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    if "--kalshi-only" in sys.argv:
        ks = kalshi()
        ks.to_parquet(OUT / "kalshi_events.parquet", index=False)
        print(f"kalshi: {len(ks):,} events")
        return 0
    pm = polymarket()
    pm.to_parquet(OUT / "polymarket_events.parquet", index=False)
    print(f"polymarket: {len(pm):,} events")
    ks = kalshi()
    ks.to_parquet(OUT / "kalshi_events.parquet", index=False)
    print(f"kalshi: {len(ks):,} events")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
