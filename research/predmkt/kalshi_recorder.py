"""Kalshi index-contract recorder: books, trades and catalogue, beside the matching option chains.

Read-only. Records the raw data the options-anchored strategy needs (spec:
`OPTIONS_ANCHORED_STRATEGY.md` §3-4) so calibration, the taker edge at real prices,
gap half-life and a maker simulation can all be tested offline later. It places no
orders, holds no Kalshi credentials (every Kalshi call here is a public market-data
endpoint) and touches no other process's files.

What it records, per ET trading day, under `data/predmkt/kalshi/<YYYY-MM-DD>/<stream>/`:

  catalog     every market in the recorded series: strike type and edges, times, rules
              text, the series' settlement sources and fee settings; refreshed hourly
  results     settled markets: result and `expiration_value` (the official index close,
              which also calibrates the SPX/SPY and NDX/QQQ basis offline)
  tops        top of book for EVERY open market, every `tops_every` s (one paged list call
              per series, not one call per market)
  depth       full order book (yes bids and no bids, as Kalshi gives them) for the FOCUS
              markets every `depth_every` s: events closing within `focus_days`, priced
              between `focus_lo` and `focus_hi`
  trades      every print in the focus events: price, size, taker side, trade id
  chain       option snapshots (bid/ask/sizes/quote time/IV/delta) for the matching ETF,
              every `chain_every` s, expiries matching the open events, strikes within
              ±`strike_band` of spot. Needs Alpaca paper keys; skipped with a warning
              without them. Alpaca's option feed is "indicative": quote timestamps are kept
              so its lag can be measured, and it is not a substitute for OPRA.
  underlying  SPY/QQQ last trade and quote, every `tops_every` s (Alpaca; same keys)

Index vs ETF: Kalshi settles on the S&P 500 / Nasdaq-100 index level; Alpaca carries
SPY/QQQ options, not SPX/NDX. The basis is reconstructed offline from `results`.

    python -m research.predmkt.kalshi_recorder run            # the recorder (Ctrl-C to stop)
    python -m research.predmkt.kalshi_recorder once --out /tmp/k   # one pass of every stream
    python -m research.predmkt.kalshi_recorder series         # what would be recorded now

Resource use is small: about 1 Kalshi request a second averaged, files flushed every
`flush_every` s as small parquet parts. If it is ever run on a shared box, give it its
own systemd unit with the caps the predmkt notes list (MemoryMax 350M, Nice 15,
CPUWeight 10, IO idle) — this file does not install anything.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[2]
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
ALPACA_DATA = "https://data.alpaca.markets"


@dataclass
class Config:
    # series ticker -> the ETF whose options price it. *Z are the up/down dailies (the
    # control: the earlier test found no edge there).
    series: dict = field(default_factory=lambda: {
        "KXINX": "SPY", "KXINXU": "SPY", "KXINXW": "SPY", "KXINXZ": "SPY",
        "KXNASDAQ100": "QQQ", "KXNASDAQ100U": "QQQ", "KXNASDAQ100Z": "QQQ",
    })
    out: Path = ROOT / "data" / "predmkt" / "kalshi"
    tops_every: float = 30.0
    depth_every: float = 60.0
    trades_every: float = 60.0
    chain_every: float = 60.0
    catalog_every: float = 3600.0
    flush_every: float = 300.0
    max_buffer: int = 5000       # flush early once this many rows are buffered (bounds RAM)
    min_free_mb: int = 2048      # stop writing (and say so) if the disk has less free than this
    focus_days: int = 1          # depth/trades for events closing today or next session
    focus_lo: float = 0.02       # skip markets already decided (yes mid outside lo..hi)
    focus_hi: float = 0.98
    max_depth: int = 300         # full-book polls per pass, nearest 50c first
    strike_band: float = 0.05    # option strikes within ±5% of spot
    kalshi_rps: float = 8.0      # stay well under the public rate limit
    session_start: str = "09:00"  # ET; record from shortly before the open...
    session_end: str = "16:30"    # ...to after the 16:00 settlement prints
    results_at: str = "17:15"     # ET; fetch settled markets once a day


# ---------------------------------------------------------------- HTTP

class Http:
    def __init__(self, rps: float = 8.0, headers: dict | None = None) -> None:
        import requests
        self.s = requests.Session()
        self.s.headers.update({"accept": "application/json", "user-agent": "pxq-research-recorder"})
        if headers:
            self.s.headers.update(headers)
        self.gap = 1.0 / rps if rps > 0 else 0.0
        self.last = 0.0
        self.calls = 0

    def get(self, url: str, params: dict | None = None, tries: int = 4) -> dict:
        for attempt in range(tries):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.calls += 1
            try:
                r = self.s.get(url, params=params, timeout=20)
            except Exception as exc:  # noqa: BLE001 — network blips are retried, then raised
                if attempt == tries - 1:
                    raise
                time.sleep(2 ** attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(2 ** attempt + 1)
                continue
            r.raise_for_status()
            return r.json() if r.text else {}
        return {}


def alpaca_headers() -> dict | None:
    key = os.environ.get("ALPACA_API_KEY") or os.environ.get("APCA_API_KEY_ID")
    sec = os.environ.get("ALPACA_SECRET_KEY") or os.environ.get("APCA_API_SECRET_KEY")
    if not key or not sec:
        return None
    return {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec}


# ---------------------------------------------------------------- parsing (pure)

def _f(x) -> float | None:
    try:
        return None if x in (None, "") else float(x)
    except (TypeError, ValueError):
        return None


_EV_DATE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})")
_MON = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}


def event_date(event_ticker: str) -> date | None:
    """KXINX-26DEC10H1600 -> 2026-12-10."""
    m = _EV_DATE.search(event_ticker or "")
    if not m or m.group(2) not in _MON:
        return None
    return date(2000 + int(m.group(1)), _MON[m.group(2)], int(m.group(3)))


def catalog_row(m: dict, series: dict, now: datetime) -> dict:
    return {
        "recv_ts": now.isoformat(), "ticker": m.get("ticker"), "event": m.get("event_ticker"),
        "series": series.get("ticker"), "title": m.get("title"), "subtitle": m.get("subtitle"),
        "yes_sub_title": m.get("yes_sub_title"), "no_sub_title": m.get("no_sub_title"),
        "market_type": m.get("market_type"), "strike_type": m.get("strike_type"),
        "floor_strike": _f(m.get("floor_strike")), "cap_strike": _f(m.get("cap_strike")),
        "custom_strike": json.dumps(m.get("custom_strike")),
        "open_time": m.get("open_time"), "close_time": m.get("close_time"),
        "occurrence_datetime": m.get("occurrence_datetime"),
        "expected_expiration_time": m.get("expected_expiration_time"),
        "latest_expiration_time": m.get("latest_expiration_time"),
        "can_close_early": m.get("can_close_early"), "status": m.get("status"),
        "result": m.get("result"), "expiration_value": m.get("expiration_value"),
        "rules_primary": m.get("rules_primary"), "rules_secondary": m.get("rules_secondary"),
        "price_ranges": json.dumps(m.get("price_ranges")),
        "price_level_structure": m.get("price_level_structure"),
        "notional_value": _f(m.get("notional_value_dollars")),
        "settlement_timer_seconds": m.get("settlement_timer_seconds"),
        "settlement_sources": json.dumps(series.get("settlement_sources")),
        "fee_type": series.get("fee_type"), "fee_multiplier": _f(series.get("fee_multiplier")),
        "frequency": series.get("frequency"),
    }


def top_row(m: dict, now: datetime) -> dict:
    return {
        "recv_ts": now.isoformat(), "ticker": m.get("ticker"), "event": m.get("event_ticker"),
        "status": m.get("status"),
        "yes_bid": _f(m.get("yes_bid_dollars")), "yes_ask": _f(m.get("yes_ask_dollars")),
        "yes_bid_size": _f(m.get("yes_bid_size_fp")), "yes_ask_size": _f(m.get("yes_ask_size_fp")),
        "no_bid": _f(m.get("no_bid_dollars")), "no_ask": _f(m.get("no_ask_dollars")),
        "last": _f(m.get("last_price_dollars")), "volume": _f(m.get("volume_fp")),
        "volume_24h": _f(m.get("volume_24h_fp")), "open_interest": _f(m.get("open_interest_fp")),
        "updated_time": m.get("updated_time"),
    }


def depth_rows(ticker: str, ob: dict, now: datetime) -> list[dict]:
    """Kalshi books are YES bids and NO bids. Stored as given; asks are derived offline
    (yes ask = 1 - best no bid). Level 0 is the best (highest) bid on each side."""
    book = ob.get("orderbook_fp") or ob.get("orderbook") or {}
    out = []
    for side in ("yes", "no"):
        lv = book.get(f"{side}_dollars") or book.get(side) or []
        lv = sorted(((float(p), float(q)) for p, q in lv), key=lambda x: -x[0])
        for i, (p, q) in enumerate(lv):
            if p > 1.0:                      # legacy cent books
                p = p / 100.0
            out.append({"recv_ts": now.isoformat(), "ticker": ticker, "side": side,
                        "level": i, "price": p, "qty": q})
    return out


def trade_row(t: dict, now: datetime) -> dict:
    return {
        "recv_ts": now.isoformat(), "trade_id": t.get("trade_id"), "ticker": t.get("ticker"),
        "created_time": t.get("created_time"), "yes_price": _f(t.get("yes_price_dollars")),
        "no_price": _f(t.get("no_price_dollars")), "count": _f(t.get("count_fp") or t.get("count")),
        "taker_side": t.get("taker_side"), "taker_book_side": t.get("taker_book_side"),
        "taker_outcome_side": t.get("taker_outcome_side"), "is_block_trade": t.get("is_block_trade"),
    }


def chain_rows(und: str, snaps: dict, now: datetime) -> list[dict]:
    out = []
    for sym, s in (snaps or {}).items():
        q = s.get("latestQuote") or {}
        tr = s.get("latestTrade") or {}
        g = s.get("greeks") or {}
        out.append({
            "recv_ts": now.isoformat(), "underlying": und, "symbol": sym,
            "expiry": f"20{sym[-15:-13]}-{sym[-13:-11]}-{sym[-11:-9]}", "right": sym[-9],
            "strike": int(sym[-8:]) / 1000,
            "bid": _f(q.get("bp")), "ask": _f(q.get("ap")), "bid_size": _f(q.get("bs")),
            "ask_size": _f(q.get("as")), "quote_ts": q.get("t"),
            "last": _f(tr.get("p")), "last_size": _f(tr.get("s")), "last_ts": tr.get("t"),
            "iv": _f(s.get("impliedVolatility")), "delta": _f(g.get("delta")),
            "gamma": _f(g.get("gamma")), "vega": _f(g.get("vega")),
        })
    return out


def next_sessions(today: date, n: int) -> set[date]:
    """Today (if a weekday) plus the next `n` weekdays. Holidays are not excluded: an
    event on a holiday simply has no markets."""
    out, d = set(), today
    while len(out) < n + (1 if today.weekday() < 5 else 0):
        if d.weekday() < 5:
            out.add(d)
        d += timedelta(days=1)
    return out


def is_focus(top: dict, ev_date: date | None, today: date, cfg: Config) -> bool:
    if ev_date is None or ev_date not in next_sessions(today, cfg.focus_days):
        return False
    bid, ask = top.get("yes_bid") or 0.0, top.get("yes_ask") or 0.0
    if bid <= 0 or ask <= 0 or ask < bid:       # one-sided book: nothing to price yet
        return False
    return cfg.focus_lo <= (bid + ask) / 2 <= cfg.focus_hi


def _mid(top: dict) -> float:
    return ((top.get("yes_bid") or 0.0) + (top.get("yes_ask") or 0.0)) / 2


# ---------------------------------------------------------------- storage

class Sink:
    """Buffers rows per stream; flushes each as a small parquet part file."""

    def __init__(self, out: Path, max_buffer: int = 5000, min_free_mb: int = 2048) -> None:
        self.out = Path(out)
        self.buf: dict[str, list[dict]] = {}
        self.max_buffer = max_buffer
        self.min_free_mb = min_free_mb
        self.dropped = 0

    def pending(self) -> int:
        return sum(len(v) for v in self.buf.values())

    def add(self, stream: str, rows: list[dict]) -> None:
        if rows:
            self.buf.setdefault(stream, []).extend(rows)
            if self.max_buffer and self.pending() >= self.max_buffer:
                self.flush()

    def free_mb(self) -> float:
        p = self.out
        while not p.exists() and p != p.parent:
            p = p.parent
        return shutil.disk_usage(p).free / 2**20

    def flush(self, now: datetime | None = None) -> dict[str, int]:
        now = (now or datetime.now(ET)).astimezone(ET)
        if self.min_free_mb and self.free_mb() < self.min_free_mb:
            n = self.pending()
            self.dropped += n
            self.buf = {}
            print(f"recorder: disk free < {self.min_free_mb} MB, dropped {n} rows "
                  f"({self.dropped} total); not writing", file=sys.stderr, flush=True)
            return {}
        import pandas as pd
        wrote = {}
        for stream, rows in list(self.buf.items()):
            if not rows:
                continue
            d = self.out / f"{now:%Y-%m-%d}" / stream
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{now:%H%M%S}-{os.getpid()}.parquet"
            pd.DataFrame(rows).to_parquet(p, index=False)
            wrote[stream] = len(rows)
            self.buf[stream] = []
        return wrote


# ---------------------------------------------------------------- the recorder

class Recorder:
    def __init__(self, cfg: Config, kalshi: Http | None = None, alpaca: Http | None = None,
                 sink: Sink | None = None) -> None:
        self.cfg = cfg
        self.k = kalshi or Http(cfg.kalshi_rps)
        ah = alpaca_headers()
        self.a = alpaca if alpaca is not None else (Http(5.0, ah) if ah else None)
        if self.a is None:
            print("recorder: no Alpaca keys -> chain/underlying streams skipped", file=sys.stderr)
        self.sink = sink or Sink(cfg.out, cfg.max_buffer, cfg.min_free_mb)
        self.series_meta: dict[str, dict] = {}
        self.tops: dict[str, dict] = {}            # ticker -> latest top row
        self.events: dict[str, set] = {}           # series -> open event tickers
        self.trade_ts: dict[str, int] = {}          # event -> last min_ts seen
        self.seen_trades: set[str] = set()

    # -- Kalshi
    def _markets(self, **params) -> list[dict]:
        out, cursor = [], None
        for _ in range(50):
            p = dict(params, limit=1000)
            if cursor:
                p["cursor"] = cursor
            j = self.k.get(f"{KALSHI}/markets", p)
            out += j.get("markets") or []
            cursor = j.get("cursor")
            if not cursor:
                break
        return out

    def load_series(self) -> None:
        for s in self.cfg.series:
            try:
                self.series_meta[s] = self.k.get(f"{KALSHI}/series/{s}").get("series") or {"ticker": s}
            except Exception as exc:  # noqa: BLE001
                print(f"  series {s}: {exc}", file=sys.stderr)
                self.series_meta[s] = {"ticker": s}

    def catalog(self, now: datetime) -> int:
        if not self.series_meta:
            self.load_series()
        rows = []
        for s in self.cfg.series:
            ms = self._markets(series_ticker=s, status="open")
            self.events[s] = {m.get("event_ticker") for m in ms}
            rows += [catalog_row(m, self.series_meta.get(s, {"ticker": s}), now) for m in ms]
        self.sink.add("catalog", rows)
        return len(rows)

    def results(self, now: datetime, days: int = 4) -> int:
        """Settled markets that closed in the last `days`: result and the settlement value."""
        since = int((now - timedelta(days=days)).timestamp())
        rows = []
        for s in self.cfg.series:
            ms = self._markets(series_ticker=s, status="settled", min_close_ts=since)
            rows += [catalog_row(m, self.series_meta.get(s, {"ticker": s}), now) for m in ms]
        self.sink.add("results", rows)
        return len(rows)

    def snapshot_tops(self, now: datetime) -> int:
        rows = []
        for s in self.cfg.series:
            for m in self._markets(series_ticker=s, status="open"):
                r = top_row(m, now)
                r["series"] = s
                self.tops[r["ticker"]] = r
                rows.append(r)
        self.sink.add("tops", rows)
        return len(rows)

    def focus(self, now: datetime) -> list[str]:
        today = now.astimezone(ET).date()
        return sorted(t for t, r in self.tops.items()
                      if is_focus(r, event_date(r.get("event") or ""), today, self.cfg))

    def depth_targets(self, now: datetime) -> list[str]:
        """The focus markets most worth a full book: tightest and nearest 50c first, capped."""
        f = self.focus(now)
        def score(t):                    # tight books first, then nearest 50c
            r = self.tops[t]
            return (r["yes_ask"] - r["yes_bid"]) + abs(_mid(r) - 0.5)
        return sorted(f, key=score)[:self.cfg.max_depth]

    def snapshot_depth(self, now: datetime) -> int:
        rows = []
        for t in self.depth_targets(now):
            try:
                rows += depth_rows(t, self.k.get(f"{KALSHI}/markets/{t}/orderbook"), now)
            except Exception as exc:  # noqa: BLE001 — one market never stops the pass
                print(f"  depth {t}: {exc}", file=sys.stderr)
        self.sink.add("depth", rows)
        return len(rows)

    def snapshot_trades(self, now: datetime) -> int:
        evs = sorted({self.tops[t]["event"] for t in self.focus(now)})
        rows = []
        for ev in evs:
            since = self.trade_ts.get(ev, int((now - timedelta(hours=1)).timestamp()))
            cursor, newest = None, since
            for _ in range(20):
                p = {"event_ticker": ev, "min_ts": since, "limit": 1000}
                if cursor:
                    p["cursor"] = cursor
                try:
                    j = self.k.get(f"{KALSHI}/markets/trades", p)
                except Exception as exc:  # noqa: BLE001
                    print(f"  trades {ev}: {exc}", file=sys.stderr)
                    break
                for t in j.get("trades") or []:
                    if t.get("trade_id") in self.seen_trades:
                        continue
                    self.seen_trades.add(t.get("trade_id"))
                    rows.append(trade_row(t, now))
                    ts = datetime.fromisoformat(t["created_time"].replace("Z", "+00:00")).timestamp()
                    newest = max(newest, int(ts))
                cursor = j.get("cursor")
                if not cursor:
                    break
            self.trade_ts[ev] = max(since, newest - 1)    # overlap a second; ids dedupe
        if len(self.seen_trades) > 500_000:
            self.seen_trades.clear()
        self.sink.add("trades", rows)
        return len(rows)

    # -- Alpaca (optional)
    def snapshot_underlying(self, now: datetime) -> dict[str, float]:
        if self.a is None:
            return {}
        unds = sorted(set(self.cfg.series.values()))
        j = self.a.get(f"{ALPACA_DATA}/v2/stocks/snapshots", {"symbols": ",".join(unds), "feed": "iex"})
        rows, spots = [], {}
        for u in unds:
            v = (j or {}).get(u) or {}
            tr, q = v.get("latestTrade") or {}, v.get("latestQuote") or {}
            rows.append({"recv_ts": now.isoformat(), "symbol": u, "last": _f(tr.get("p")),
                         "last_ts": tr.get("t"), "bid": _f(q.get("bp")), "ask": _f(q.get("ap")),
                         "quote_ts": q.get("t")})
            if _f(tr.get("p")):
                spots[u] = float(tr["p"])
        self.sink.add("underlying", rows)
        return spots

    def snapshot_chain(self, now: datetime, spots: dict[str, float]) -> int:
        if self.a is None or not spots:
            return 0
        today = now.astimezone(ET).date()
        need: dict[str, set] = {}
        for s, und in self.cfg.series.items():
            for ev in self.events.get(s, ()):
                d = event_date(ev or "")
                if d and today <= d <= today + timedelta(days=7):
                    need.setdefault(und, set()).add(d.isoformat())
        rows = []
        for und, exps in need.items():
            spot = spots.get(und)
            if not spot:
                continue
            for exp in sorted(exps):
                token = None
                for _ in range(10):
                    p = {"feed": "indicative", "expiration_date": exp, "limit": 1000,
                         "strike_price_gte": round(spot * (1 - self.cfg.strike_band), 2),
                         "strike_price_lte": round(spot * (1 + self.cfg.strike_band), 2)}
                    if token:
                        p["page_token"] = token
                    try:
                        j = self.a.get(f"{ALPACA_DATA}/v1beta1/options/snapshots/{und}", p)
                    except Exception as exc:  # noqa: BLE001
                        print(f"  chain {und} {exp}: {exc}", file=sys.stderr)
                        break
                    rows += chain_rows(und, j.get("snapshots") or {}, now)
                    token = j.get("next_page_token")
                    if not token:
                        break
        self.sink.add("chain", rows)
        return len(rows)

    # -- loop
    def once(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(ET)
        n = {"catalog": self.catalog(now), "tops": self.snapshot_tops(now),
             "depth": self.snapshot_depth(now), "trades": self.snapshot_trades(now)}
        spots = self.snapshot_underlying(now)
        n["chain"] = self.snapshot_chain(now, spots)
        n["results"] = self.results(now)
        n["wrote"] = self.sink.flush(now)
        n["kalshi_calls"] = self.k.calls
        return n

    def run(self, until: str | None = None) -> None:
        """Record until killed, or until `until` (HH:MM ET) today, then flush and return."""
        cfg = self.cfg
        due = {k: 0.0 for k in ("catalog", "tops", "depth", "trades", "chain", "flush")}
        every = {"catalog": cfg.catalog_every, "tops": cfg.tops_every, "depth": cfg.depth_every,
                 "trades": cfg.trades_every, "chain": cfg.chain_every, "flush": cfg.flush_every}
        results_day = None
        spots: dict[str, float] = {}
        print(f"kalshi_recorder: {', '.join(cfg.series)} -> {cfg.out}", flush=True)
        while True:
            now = datetime.now(ET)
            hm = now.strftime("%H:%M")
            live = now.weekday() < 5 and cfg.session_start <= hm <= cfg.session_end
            mono = time.monotonic()
            if until and hm >= until:
                print(f"  {hm} stop time reached; flushed {self.sink.flush(now)}", flush=True)
                return
            try:
                if live:
                    for job in ("catalog", "tops", "depth", "trades", "chain"):
                        if mono < due[job]:
                            continue
                        due[job] = mono + every[job]
                        if job == "catalog":
                            n = self.catalog(now)
                        elif job == "tops":
                            n = self.snapshot_tops(now)
                            spots = self.snapshot_underlying(now) or spots
                        elif job == "depth":
                            n = self.snapshot_depth(now)
                        elif job == "trades":
                            n = self.snapshot_trades(now)
                        else:
                            n = self.snapshot_chain(now, spots)
                        if job in ("catalog",):
                            print(f"  {hm} {job}: {n}", flush=True)
                if now.weekday() < 5 and hm >= cfg.results_at and results_day != now.date():
                    print(f"  {hm} results: {self.results(now)}", flush=True)
                    results_day = now.date()
                if mono >= due["flush"]:
                    due["flush"] = mono + every["flush"]
                    w = self.sink.flush(now)
                    if w:
                        print(f"  {hm} flushed {w} · kalshi calls {self.k.calls}", flush=True)
            except Exception as exc:  # noqa: BLE001 — keep recording through any one failure
                print(f"recorder: {exc}", file=sys.stderr, flush=True)
            time.sleep(1.0 if live else 30.0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["run", "once", "series"])
    ap.add_argument("--out", default=None)
    ap.add_argument("--until", default=None, help="HH:MM ET: stop cleanly then (run only)")
    ap.add_argument("--rps", type=float, default=None, help="Kalshi requests/s cap")
    a = ap.parse_args()
    cfg = Config()
    if a.out:
        cfg.out = Path(a.out)
    if a.rps:
        cfg.kalshi_rps = a.rps
    rec = Recorder(cfg)
    if a.cmd == "run":
        try:
            rec.run(a.until)
        except KeyboardInterrupt:
            print("flushed on exit:", rec.sink.flush())
    elif a.cmd == "once":
        print(json.dumps(rec.once(), indent=1, default=str))
    else:
        now = datetime.now(ET)
        rec.catalog(now)
        rec.snapshot_tops(now)
        for s, evs in rec.events.items():
            print(f"{s}: {len(evs)} open events {sorted(e for e in evs if e)[:4]}")
        f = rec.focus(now)
        print(f"focus markets now: {len(f)}  e.g. {f[:5]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
