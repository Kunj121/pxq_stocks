"""Offline checks for the Kalshi recorder: parsing, focus selection, trade dedupe, and
that a pass writes only under its own output folder. No network."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

import research.predmkt.kalshi_recorder as kr

ET = kr.ET
NOW = datetime(2026, 12, 10, 11, 0, tzinfo=ET)


def mk(ticker, event, bid, ask, strike=7250.0, st="greater_or_equal"):
    return {"ticker": ticker, "event_ticker": event, "status": "active", "strike_type": st,
            "floor_strike": strike, "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
            "yes_bid_size_fp": "10.00", "yes_ask_size_fp": "20.00", "no_bid_dollars": f"{1-ask:.4f}",
            "no_ask_dollars": f"{1-bid:.4f}", "last_price_dollars": "0.5000", "volume_fp": "100.00",
            "close_time": "2026-12-10T21:00:00Z", "rules_primary": "If the S&P 500 ...",
            "price_ranges": [{"start": "0", "end": "1", "step": "0.01"}]}


class FakeKalshi:
    def __init__(self, markets, books=None, trades=None):
        self.markets, self.books, self.trades = markets, books or {}, trades or []
        self.calls = 0

    def get(self, url, params=None):
        self.calls += 1
        params = params or {}
        if url.endswith("/orderbook"):
            return self.books.get(url.split("/markets/")[1].split("/")[0], {"orderbook_fp": {}})
        if url.endswith("/markets/trades"):
            ev = params.get("event_ticker")
            return {"trades": [t for t in self.trades if t["ticker"].startswith(ev)], "cursor": ""}
        if "/series/" in url:
            s = url.rsplit("/", 1)[1]
            return {"series": {"ticker": s, "fee_type": "quadratic", "fee_multiplier": 1,
                               "settlement_sources": [{"name": "S&P DJI"}]}}
        if url.endswith("/markets"):
            s = params.get("series_ticker")
            if params.get("status") == "settled":
                return {"markets": []}
            return {"markets": [m for m in self.markets if m["ticker"].startswith(s + "-")], "cursor": ""}
        raise AssertionError(url)


def test_event_date():
    assert kr.event_date("KXINX-26DEC10H1600") == date(2026, 12, 10)
    assert kr.event_date("KXNASDAQ100U-27JAN04H1100") == date(2027, 1, 4)
    assert kr.event_date("nonsense") is None


def test_depth_rows_sorted_best_first_and_cent_books_scaled():
    ob = {"orderbook_fp": {"yes_dollars": [["0.4000", "5"], ["0.4500", "7"]],
                           "no_dollars": [["0.5000", "3"]]}}
    r = kr.depth_rows("T", ob, NOW)
    yes = [x for x in r if x["side"] == "yes"]
    assert yes[0]["price"] == 0.45 and yes[0]["level"] == 0 and yes[1]["price"] == 0.40
    legacy = kr.depth_rows("T", {"orderbook": {"yes": [[45, 7]], "no": []}}, NOW)
    assert legacy[0]["price"] == 0.45


def test_focus_needs_two_sided_live_market_in_window():
    cfg = kr.Config(focus_days=1)
    today = date(2026, 12, 10)                       # Thursday
    good = {"yes_bid": 0.40, "yes_ask": 0.44}
    assert kr.is_focus(good, date(2026, 12, 10), today, cfg)
    assert kr.is_focus(good, date(2026, 12, 11), today, cfg)
    assert not kr.is_focus(good, date(2026, 12, 14), today, cfg)       # 2 sessions out
    assert not kr.is_focus({"yes_bid": 0.0, "yes_ask": 0.98}, date(2026, 12, 10), today, cfg)
    assert not kr.is_focus({"yes_bid": 0.99, "yes_ask": 1.0}, date(2026, 12, 10), today, cfg)
    friday = date(2026, 12, 11)                       # next session after Friday is Monday
    assert kr.is_focus(good, date(2026, 12, 14), friday, cfg)


def test_one_pass_writes_only_its_own_folder(tmp_path):
    ms = [mk("KXINX-26DEC10H1600-T7250", "KXINX-26DEC10H1600", 0.40, 0.44),
          mk("KXINX-26DEC10H1600-T7400", "KXINX-26DEC10H1600", 0.00, 0.02, 7400),
          mk("KXINX-26DEC10H1600-B7212", "KXINX-26DEC10H1600", 0.10, 0.20, 7200, "between")]
    books = {"KXINX-26DEC10H1600-T7250": {"orderbook_fp": {"yes_dollars": [["0.40", "10"]],
                                                           "no_dollars": [["0.56", "20"]]}}}
    trades = [{"trade_id": "a", "ticker": "KXINX-26DEC10H1600-T7250", "created_time": "2026-12-10T15:59:00Z",
               "yes_price_dollars": "0.42", "no_price_dollars": "0.58", "count_fp": "5", "taker_side": "yes"}]
    cfg = kr.Config(series={"KXINX": "SPY"}, out=tmp_path / "rec")
    k = FakeKalshi(ms, books, trades)
    rec = kr.Recorder(cfg, kalshi=k, alpaca=None)
    rec.a = None
    n = rec.once(NOW)
    assert n["tops"] == 3 and n["catalog"] == 3 and n["trades"] == 1
    assert set(rec.depth_targets(NOW)) == {"KXINX-26DEC10H1600-T7250", "KXINX-26DEC10H1600-B7212"}
    # a second pass must not re-record the same trade
    assert rec.snapshot_trades(NOW) == 0
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert files and all(str(p).startswith(str(tmp_path / "rec")) for p in files)
    tops = pd.concat(pd.read_parquet(p) for p in (tmp_path / "rec").rglob("tops/*.parquet"))
    assert set(tops.columns) >= {"recv_ts", "ticker", "yes_bid", "yes_ask", "yes_bid_size"}
    cat = pd.concat(pd.read_parquet(p) for p in (tmp_path / "rec").rglob("catalog/*.parquet"))
    assert cat["settlement_sources"].str.contains("S&P").all()


def test_chain_rows_parse_occ():
    r = kr.chain_rows("SPY", {"SPY261210C00725000": {"latestQuote": {"bp": 1.0, "ap": 1.1, "t": "x"},
                                                     "greeks": {"delta": 0.5}, "impliedVolatility": 0.2}}, NOW)[0]
    assert (r["expiry"], r["right"], r["strike"], r["bid"], r["delta"]) == ("2026-12-10", "C", 725.0, 1.0, 0.5)


def test_sink_flushes_early_at_buffer_cap(tmp_path):
    s = kr.Sink(tmp_path, max_buffer=3, min_free_mb=0)
    s.add("tops", [{"a": 1}, {"a": 2}])
    assert s.pending() == 2
    s.add("tops", [{"a": 3}])
    assert s.pending() == 0
    assert list(tmp_path.rglob("*.parquet"))


def test_sink_refuses_to_write_when_disk_low(tmp_path):
    s = kr.Sink(tmp_path, max_buffer=0, min_free_mb=10**12)
    s.add("tops", [{"a": 1}])
    assert s.flush() == {}
    assert s.dropped == 1 and s.pending() == 0
    assert not list(tmp_path.rglob("*.parquet"))
