"""Tests for paper_trader.py: the pure helpers and both rule sets against a
fake Alpaca. No network."""
from __future__ import annotations

import json
import math
import statistics
from datetime import datetime, timedelta, timezone

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pathlib import Path

import paper_trader as T

ET = T.ET
NOW = datetime(2026, 11, 13, 11, 10, tzinfo=ET)
SESSION = "2026-11-13"


# -- pure helpers -------------------------------------------------------------

def test_occ_symbol():
    assert T.occ_symbol("AMD", "2026-11-20", "PUT", 600) == "AMD261120P00600000"
    assert T.occ_symbol("TSLA", "2026-11-18", "CALL", 392.5) == "TSLA261118C00392500"


def test_route():
    assert T.route_of("ISO") == "ISO"
    assert T.route_of("AUCT_ISO") == "ISO"
    for t in ("AUTO", "M2S_AUTO", "AUCT", None):
        assert T.route_of(t) == "AUTO"


def test_ticks_and_limits():
    assert T.tick_size(1.0, True) == 0.01
    assert T.tick_size(1.0, False) == 0.05
    assert T.tick_size(4.0, False) == 0.10
    assert T.entry_limit(4.43, True) == 4.52
    assert T.entry_limit(4.43, False) == 4.60
    assert T.exit_limit(3.47, True) == 3.40
    assert T.exit_limit(0.01, True) == 0.01


def test_kelly():
    assert T.kelly_fraction(0.36, 2.34) == pytest.approx(0.0865, abs=1e-3)
    assert T.kelly_fraction(0.30, 1.0) == 0.0                 # negative edge floors at zero
    # full Kelly on $93k at f*=0.0865 is ~$8,080; the default stake is twice that
    assert T.kelly_contracts(93_448, 14.70, frac=1.0) == 5          # 5.5 rounds down
    assert T.kelly_contracts(93_448, 45.90, frac=1.0) == 2          # 1.76 rounds up, not floored to 1
    assert T.kelly_contracts(93_448, 1.00, frac=1.0) == 81
    assert T.kelly_contracts(93_448, 14.70, frac=0.5) == 3          # 2.75
    assert T.kelly_contracts(93_448, 14.70) == 11                   # default: twice Kelly
    assert T.kelly_contracts(93_448, 200.0) == 1                    # never below one
    assert T.kelly_contracts(93_448, 0) == 0


def test_half():
    assert T.half(1) == 1 and T.half(2) == 1 and T.half(3) == 2 and T.half(6) == 3


def bars(closes, end=NOW):
    """1-min bars ending at `end`, oldest first."""
    n = len(closes)
    return [{"t": (end - timedelta(minutes=n - 1 - i)).astimezone(timezone.utc)
             .strftime("%Y-%m-%dT%H:%M:%SZ"), "c": c} for i, c in enumerate(closes)]


def test_momentum():
    up = bars([100 + 0.1 * i for i in range(16)])
    down = bars([100 - 0.1 * i for i in range(16)])
    assert T.momentum_agrees(up, "BULL", NOW)
    assert not T.momentum_agrees(up, "BEAR", NOW)
    assert T.momentum_agrees(down, "BEAR", NOW)
    # up over 15 min but down over the last 5: the two horizons disagree
    mixed = bars([100 + 0.1 * i for i in range(11)] + [101 - 0.1 * i for i in range(1, 6)])
    assert not T.momentum_agrees(mixed, "BULL", NOW)
    assert not T.momentum_agrees(up[:5], "BULL", NOW)          # too few bars


def test_client_id_is_short():
    cid = T.client_id("fd39faeb-6cc5-4acb-a819-19745f9dc178", "add2")
    assert cid == "pxqsig-fd39faeb-add2" and len(cid) <= 48


# -- fake broker --------------------------------------------------------------

class FakeAlpaca:
    def __init__(self, ask=4.43, bid=3.47, tradable=True, bp=90_000.0, equity=93_448.0):
        self.ask, self.bid, self.tradable, self.bp, self.equity = ask, bid, tradable, bp, equity
        self.orders: dict[str, dict] = {}
        self.pos: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.bars: list[dict] = []
        self.deltas: dict[str, float] = {}
        self.spots: dict[str, float] = {"SPY": 750.0}

    def account(self):
        return {"options_buying_power": str(self.bp), "equity": str(self.equity)}

    def contract(self, symbol):
        return {"symbol": symbol, "tradable": self.tradable, "ppind": True}

    adv = 10_000_000_000.0                                     # $10B a day: a $1.5M print is 1.5 bp

    def daily_dollar_volume(self, ticker, sessions=20):
        return self.adv

    def sessions(self, start, end):
        return ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18",
                "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24"]

    # 26 sessions of SPY closes ending on SESSION; a gentle wobble so vol is not zero
    closes = [((datetime(2026, 11, 13) - timedelta(days=d)).strftime("%Y-%m-%d"), 700.0 + (i % 4) * 1.5 + i * 0.2)
              for i, d in enumerate(reversed([0, 1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18,
                                              21, 22, 23, 24, 25, 28, 29, 30, 31, 32, 35]))]

    def daily_closes(self, ticker, sessions=26):
        return list(self.closes)[-sessions:]

    def quote(self, symbol):
        return {"ap": self.ask, "bp": self.bid}

    quote_batches = 0

    def quotes(self, symbols):
        self.quote_batches += 1
        return {s: {"ap": self.ask, "bp": self.bid} for s in symbols}

    def minute_bars(self, ticker, minutes):
        return self.bars

    def daily_bars(self, ticker, sessions=22):
        return []

    def positions(self):
        return {k: dict(v) for k, v in self.pos.items()}

    ivs: dict[str, float] = {}

    def option_snapshots(self, symbols):
        out = {}
        for sym in symbols:
            if sym in self.deltas or sym in self.ivs:
                out[sym] = {"greeks": {"delta": self.deltas.get(sym)}, "impliedVolatility": self.ivs.get(sym)}
        return out

    def stock_spots(self, tickers):
        return {t: self.spots[t] for t in tickers if t in self.spots}

    def submit_stock(self, symbol, side, qty, cid):
        o = self.submit(symbol, side, qty, "", cid)
        o["stock"] = True
        # paper fills a SPY market order at once
        o.update(status="filled", filled_qty=str(qty), filled_avg_price=str(self.spots[symbol]))
        p = self.pos.get(symbol)
        signed = qty if side == "buy" else -qty
        held = int(p["qty"]) if p else 0
        new = held + signed
        if new == 0:
            self.pos.pop(symbol, None)
        else:
            self.pos[symbol] = {"symbol": symbol, "qty": str(new), "avg_entry_price": str(self.spots[symbol]),
                                "current_price": str(self.spots[symbol]), "unrealized_plpc": "0",
                                "market_value": str(new * self.spots[symbol])}
        return o

    def order(self, oid):
        return self.orders.get(oid)

    def submit(self, symbol, side, qty, intent, cid, limit_price=None):
        oid = f"o{len(self.orders)+1}"
        self.orders[oid] = {"id": oid, "symbol": symbol, "side": side, "qty": str(qty),
                            "status": "new", "filled_qty": "0", "filled_avg_price": None,
                            "limit_price": limit_price, "client_order_id": cid}
        return self.orders[oid]

    def cancel(self, oid):
        self.cancelled.append(oid)
        self.orders[oid]["status"] = "canceled"

    def fills(self, symbol, after=None):
        """Every filled order on the contract, oldest fill first — what the real one asks /v2/orders for."""
        out = [o for o in self.orders.values()
               if o["symbol"] == symbol and float(o.get("filled_qty") or 0) > 0]
        return sorted(out, key=lambda o: o.get("filled_at") or "")

    def hand_sell(self, symbol, qty, price, at=None):
        """A sale made outside the trader — the Alpaca UI, say: no pxqsig client id, filled at once."""
        o = self.submit(symbol, "sell", qty, "sell_to_close", f"hand-{len(self.orders)+1}")
        self.fill(o["id"], price, at)
        return o

    def hand_buy(self, symbol, qty, price, at=None):
        o = self.submit(symbol, "buy", qty, "buy_to_open", f"hand-{len(self.orders)+1}")
        self.fill(o["id"], price, at)
        return o

    def fill(self, oid, price, at=None):
        o = self.orders[oid]
        o.update(status="filled", filled_qty=o["qty"], filled_avg_price=str(price))
        if at is not None:
            o["filled_at"] = at.isoformat()
        q = int(o["qty"])
        p = self.pos.get(o["symbol"])
        if o["side"] == "buy":
            if p:
                tot = int(p["qty"]) + q
                avg = (int(p["qty"]) * float(p["avg_entry_price"]) + q * price) / tot
                p.update(qty=str(tot), avg_entry_price=str(avg))
            else:
                self.pos[o["symbol"]] = {"symbol": o["symbol"], "qty": str(q),
                                         "avg_entry_price": str(price), "current_price": str(price),
                                         "unrealized_plpc": "0"}
            self.mark(o["symbol"], price)
        else:
            left = int(p["qty"]) - q
            if left <= 0:
                del self.pos[o["symbol"]]
            else:
                p["qty"] = str(left)

    def mark(self, symbol, price):
        """Move both the last-trade mark and the bid, the way a traded quote does."""
        p = self.pos[symbol]
        p["current_price"] = str(price)
        p["unrealized_plpc"] = str(price / float(p["avg_entry_price"]) - 1)
        self.bid = price

    def last(self):
        return self.orders[f"o{len(self.orders)}"]


def signal(**over):
    base = {"id": "fd39faeb-6cc5-4acb-a819-19745f9dc178", "ts": NOW - timedelta(minutes=2),
            "ticker": "AVGO", "contractType": "CALL", "strikePrice": 365.0,
            "expirationDate": "2026-11-23", "dte": 11.0, "direction": "BULL",
            "tradeSideCode": "ASK", "tradeType": "AUTO", "premium": 1_458_039.0,
            "optionPrice": 3.95, "stockPrice": 362.19, "size": 1210}
    base.update(over)
    return base


SID = signal()["id"]
LEGACY = dict(auto_frac=None, spread_max=None, mid_min=None)   # ISO-sized AUTO, no spread gate, crossing


@pytest.fixture
def trader(tmp_path):
    api = FakeAlpaca()
    state = T.State(tmp_path / "state.json", tmp_path / "events.jsonl")
    # the legacy entry (Kelly-sized AUTO, no spread gate, always crossing): the fake quote is
    # 24 % wide, which the 2026-11-23 defaults would skip. Those defaults have their own tests.
    t = T.Trader(api, state, alert_dir=tmp_path, kelly_frac=0.5, long_dte=99,   # sizes below assume half-Kelly;
                 # long_dte=99 keeps the 11-dte test print on the target/band rules (the week rule has its own tests)
                 **LEGACY)
    t.said = []
    t.poster = FakePoster(t.said)
    return t, api, state


def events(state, kind):
    recs = [json.loads(l) for l in state.events.read_text().splitlines()]
    return [r for r in recs if r["event"] == kind]


def last_skip(state):
    s = events(state, "skip")
    return s[-1]["why"] if s else None


def opened(t, api, state, **over):
    """Signal → entry filled at 4.50; returns the lot."""
    t.consider(signal(**over), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    return state.lots[SID]


# -- entries ------------------------------------------------------------------

def test_buys_the_printed_contract_at_kelly_size(trader):
    t, api, state = trader
    t.consider(signal(), NOW, SESSION)
    (o,) = api.orders.values()
    assert o["symbol"] == "AVGO261123C00365000" and o["side"] == "buy"
    assert o["qty"] == "9" and o["limit_price"] == 4.52       # ~$4,040 / $443
    assert o["client_order_id"] == "pxqsig-fd39faeb-in"
    assert state.lots[SID]["status"] == "pending" and state.lots[SID]["route"] == "AUTO"


def test_default_trader_sizes_iso_at_twice_kelly(tmp_path):
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, alert_dir=tmp_path).consider(signal(tradeType="ISO"), NOW, SESSION)
    assert api.last()["qty"] == "36"                          # $16,160 / $443, four times the half-Kelly 9
    assert api.last()["limit_price"] == 4.52                  # ISO still crosses, whatever the spread


# -- the 2026-11-23 AUTO entry: one contract, spread gate, rest at the mid ----

def fresh(tmp_path, api):
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    t = T.Trader(api, state, alert_dir=tmp_path)
    t.said = []
    t.poster = FakePoster(t.said)
    return t, state


def test_auto_put_is_quarter_kelly_resting_at_the_mid(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)                      # 2.6 % spread
    t, state = fresh(tmp_path, api)
    t.consider(signal(contractType="PUT", direction="BEAR", dte=5.0), NOW, SESSION)
    o = api.last()
    assert o["qty"] == "5" and o["limit_price"] == 3.90       # 0.25 x 0.0865 x $93,448 = $2,021 / $390
    lot = state.lots[SID]
    assert lot["size"] == 5 and lot["entry_style"] == "mid"
    assert lot["spread_first"] == pytest.approx(0.0256, abs=1e-3) and lot["spread_entry"] == lot["spread_first"]
    assert events(state, "size")[-1]["style"] == "mid" and events(state, "buy_submitted")[-1]["style"] == "mid"
    api.fill("o1", 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    assert "spread 2.6%, rested at the mid" in t.said[-1] and "bought 5 " in t.said[-1]


def test_tight_spread_crosses_the_ask(tmp_path):
    api = FakeAlpaca(bid=3.92, ask=3.95)                      # 0.8 % spread
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    o = api.last()
    assert o["qty"] == "5" and o["limit_price"] == 4.03       # call at a quarter Kelly; ask + 2 %, up to the tick
    assert state.lots[SID]["entry_style"] == "cross"


def test_wide_spread_is_parked_then_entered_when_it_narrows(tmp_path):
    api = FakeAlpaca(bid=3.47, ask=4.43)                      # 24 % spread
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    lot = state.lots[SID]
    assert not api.orders and lot["status"] == "waiting" and lot["wait_on"] == "spread"
    assert "spread 24.3% of mid, over 4%" in t.said[-1] and "waiting up to 20 min" in t.said[-1]
    assert events(state, "wait")[-1]["on"] == "spread" and not events(state, "skip")
    t.manage(NOW + timedelta(minutes=2), SESSION)              # still 24 %: keep waiting
    assert lot["status"] == "waiting" and not api.orders
    api.bid, api.ask = 3.85, 3.95                              # 2.6 %: in, resting at the mid
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["status"] == "pending" and api.last()["side"] == "buy" and api.last()["limit_price"] == 3.90
    assert lot["entry_style"] == "mid" and lot["spread_first"] == pytest.approx(0.243, abs=1e-3)
    assert lot["spread_entry"] == pytest.approx(0.0256, abs=1e-3) and 240 <= lot["waited_s"] <= 320
    assert lot["best_ask"] == 3.95                             # the tape's low ask before the entry


def test_no_bid_parks_and_a_wide_spread_is_dropped_when_stale(tmp_path):
    api = FakeAlpaca(bid=0.0, ask=4.43)
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    assert state.lots[SID]["status"] == "waiting" and "no bid yet" in t.said[-1]
    api.bid = 3.47                                             # a bid now, still 24 % wide
    t.manage(NOW + timedelta(minutes=17), SESSION)             # print is 19 min old
    assert state.lots[SID]["status"] == "waiting" and not api.orders
    t.manage(NOW + timedelta(minutes=19), SESSION)             # 21 min: stale
    assert state.lots[SID]["status"] == "skipped" and not api.orders
    assert "spread never came under 4% of mid" in last_skip(state) and "last 24.3%" in last_skip(state)
    assert "dropped" in t.said[-1]


def test_mid_limit_unfilled_is_dropped_after_the_timeout(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    t.manage(NOW + timedelta(minutes=11), SESSION)
    assert api.cancelled == ["o1"] and state.lots[SID]["status"] == "skipped"


def test_mid_limit_rounds_to_the_tick_and_never_above_the_ask():
    assert T.mid_limit(3.85, 3.95, penny=True) == 3.90
    assert T.mid_limit(2.40, 2.56, penny=False) == 2.50       # 0.05 ticks under $3
    assert T.mid_limit(10.00, 10.02, penny=False) == 10.00    # 0.10 ticks: never above the ask
    assert T.spread_of(3.85, 3.95) == pytest.approx(0.0256, abs=1e-3) and T.spread_of(0, 3.95) is None


def test_auto_frac_none_sizes_auto_like_iso(tmp_path):
    api = FakeAlpaca(bid=3.92, ask=3.95)
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, alert_dir=tmp_path, auto_frac=None).consider(signal(), NOW, SESSION)
    assert api.last()["qty"] == "41"                          # 2.0 x Kelly = $16,166 / $395


def test_auto_half_kelly_flag(tmp_path):
    api = FakeAlpaca(bid=3.92, ask=3.95)
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, alert_dir=tmp_path, auto_frac=0.5, auto_call_frac=None).consider(signal(), NOW, SESSION)
    assert api.last()["qty"] == "10"                          # 0.5 x Kelly = $4,042 / $395


def test_auto_calls_and_puts_both_quarter_kelly(tmp_path):
    api = FakeAlpaca(bid=3.92, ask=3.95)
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, alert_dir=tmp_path).consider(signal(), NOW, SESSION)
    assert api.last()["qty"] == "5"                           # call: 0.25 x Kelly = $2,021 / $395
    api = FakeAlpaca(bid=3.92, ask=3.95)
    state = T.State(tmp_path / "s1.json", tmp_path / "e1.jsonl")
    T.Trader(api, state, alert_dir=tmp_path, auto_call_frac=0.5).consider(signal(), NOW, SESSION)
    assert api.last()["qty"] == "10"                          # the flag still sizes calls apart
    api = FakeAlpaca(bid=3.92, ask=3.95)
    state = T.State(tmp_path / "s2.json", tmp_path / "e2.jsonl")
    T.Trader(api, state, alert_dir=tmp_path).consider(
        signal(contractType="PUT", direction="BEAR", dte=5.0), NOW, SESSION)
    assert api.last()["qty"] == "5"                           # put: 0.25 x Kelly = $2,021 / $395


def test_a_row_is_considered_once(trader):
    t, api, state = trader
    t.consider(signal(), NOW, SESSION)
    t.consider(signal(), NOW, SESSION)
    assert len(api.orders) == 1


@pytest.mark.parametrize("over, why", [
    ({"tradeSideCode": "BID"}, "on the bid"),
    ({"tradeType": "MULTI_AUTO_COB"}, "multi-leg"),
    ({"ts": NOW - timedelta(minutes=25)}, "stale"),
])
def test_skips(trader, over, why):
    t, api, state = trader
    t.consider(signal(**over), NOW, SESSION)
    assert not api.orders and why in last_skip(state)


def test_late_entry_cutoffs_differ_by_route(trader):
    t, api, state = trader
    late = datetime(2026, 11, 13, 15, 40, tzinfo=ET)
    t.consider(signal(ts=late - timedelta(minutes=1)), late, SESSION)
    assert not api.orders and "AUTO print after 15:30" in last_skip(state)
    t.consider(signal(id="iso-print", tradeType="ISO", ts=late - timedelta(minutes=1)), late, SESSION)
    assert len(api.orders) == 1                                 # ISO still joins at 15:40


def test_one_contract_when_dear_and_skip_when_no_cash(trader):
    t, api, state = trader
    api.ask = 45.90
    t.consider(signal(optionPrice=24.69), NOW, SESSION)
    assert api.last()["qty"] == "1"
    api.bp = 100.0
    t.consider(signal(id="second", strikePrice=370.0, optionPrice=24.69), NOW, SESSION)
    assert "buying power" in last_skip(state)


def test_one_lot_per_contract(trader):
    t, api, state = trader
    t.consider(signal(), NOW, SESSION)
    t.consider(signal(id="same-contract-again"), NOW, SESSION)
    assert len(api.orders) == 1 and "already long" in last_skip(state)


# -- the price gap -------------------------------------------------------------

def test_gap_scale():
    assert T.gap_scale(0.0) == 1.0 and T.gap_scale(-0.01) == 1.0 and T.gap_scale(0.01) == 1.0
    assert T.gap_scale(0.02) == pytest.approx(0.5)
    assert T.gap_scale(-0.025) == 1.0 and T.gap_scale(-0.5) == 1.0   # below the print: full stake
    assert T.gap_scale(0.03) == 0.0 and T.gap_scale(0.5) == 0.0
    assert T.kelly_contracts(93_448, 4.43, scale=0.5, frac=0.5) == 5  # 4.56; 9 at full scale


def test_tight_gap_takes_the_full_stake_and_records_it(trader):
    t, api, state = trader
    t.consider(signal(optionPrice=3.93), NOW, SESSION)                # mid 3.95: +0.5%
    lot = state.lots[SID]
    assert api.last()["qty"] == "9" and lot["scale"] == 1.0 and lot["waited_s"] == 0
    assert lot["gap_first"] == pytest.approx(0.0051, abs=1e-3) and lot["mid_first"] == 3.95
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    assert lot["fill_gap"] == pytest.approx(4.50 / 3.93 - 1)
    assert "sweep paid 3.93, we paid +14.5% · scale 1.00" in t.said[-1]


def test_two_percent_gap_halves_the_stake(trader):
    t, api, state = trader
    t.consider(signal(optionPrice=3.95 / 1.02), NOW, SESSION)
    assert api.last()["qty"] == "5" and state.lots[SID]["scale"] == pytest.approx(0.5, abs=0.01)


def test_wide_gap_parks_then_enters_when_the_mid_comes_back(trader):
    t, api, state = trader
    t.consider(signal(optionPrice=3.95 / 1.06), NOW, SESSION)         # mid +6% over the print
    lot = state.lots[SID]
    assert lot["status"] == "waiting" and not api.orders
    assert "over 3%, waiting" in t.said[-1] and events(state, "wait")
    t.manage(NOW + timedelta(minutes=2), SESSION)                      # still +6%: keep waiting
    assert lot["status"] == "waiting" and not api.orders
    api.bid, api.ask = 3.47 * 0.96, 4.43 * 0.96                        # mid back to +1.8%
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["status"] == "pending" and api.last()["side"] == "buy"
    assert lot["scale"] == pytest.approx(T.gap_scale(lot["gap_entry"]))
    assert 240 <= lot["waited_s"] <= 320 and lot["gap_first"] == pytest.approx(0.06, abs=1e-3)


def test_parked_signal_is_dropped_when_stale(trader):
    t, api, state = trader
    t.consider(signal(optionPrice=3.95 / 1.06), NOW, SESSION)
    t.manage(NOW + timedelta(minutes=17), SESSION)                     # print is 19 min old
    assert state.lots[SID]["status"] == "waiting"
    t.manage(NOW + timedelta(minutes=19), SESSION)                     # 21 min: stale
    assert state.lots[SID]["status"] == "skipped" and "never came within 3%" in last_skip(state)
    assert "dropped" in t.said[-1] and not api.orders


def test_parked_signal_respects_the_entry_cutoff(trader):
    t, api, state = trader
    late = datetime(2026, 11, 13, 15, 25, tzinfo=ET)
    t.consider(signal(optionPrice=3.95 / 1.06, ts=late - timedelta(minutes=1)), late, SESSION)
    api.bid, api.ask = 3.47 * 0.96, 4.43 * 0.96
    t.manage(datetime(2026, 11, 13, 15, 31, tzinfo=ET), SESSION)
    assert state.lots[SID]["status"] == "skipped" and not api.orders


def test_a_mid_far_below_the_print_enters_at_full_size(trader):
    t, api, state = trader
    t.consider(signal(optionPrice=3.95 / 0.90), NOW, SESSION)         # mid 10% under the print
    lot = state.lots[SID]
    assert lot["status"] == "pending" and lot["scale"] == 1.0 and api.last()["qty"] == "9"


def test_waiting_blocks_a_duplicate_contract(trader):
    t, api, state = trader
    t.consider(signal(optionPrice=3.95 / 1.06), NOW, SESSION)
    t.consider(signal(id="same-contract-again", optionPrice=3.95), NOW, SESSION)
    assert "already long or waiting" in last_skip(state)


def test_gaps_report(trader, capsys):
    t, api, state = trader
    t.consider(signal(optionPrice=3.93), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    api.bid = 4.50 * 1.04
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill("o2", 4.68)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    state.save()
    assert T.gaps(state.path) == 0
    out = capsys.readouterr().out
    assert "AVGO 365C 11-23" in out and "closed" in out and ">3%" in out and "n=1" in out


def test_every_fill_is_measured_against_the_touch(trader):
    t, api, state = trader
    t.consider(signal(), NOW, SESSION)                         # crosses: limit 4.52 on a 4.43 ask
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    lot = state.lots[SID]
    (buy,) = lot["exec"]
    assert buy["side"] == "buy" and buy["ask_submit"] == 4.43 and buy["bid_submit"] == 3.47
    assert buy["vs_touch"] == pytest.approx(4.50 / 4.43 - 1) and buy["vs_mid"] == pytest.approx(4.50 / 3.95 - 1)
    assert buy["secs"] == 15 and buy["style"] == "cross" and buy["limit"] == 4.52
    assert "vs ask 4.43 at submit: +1.6%, filled in 15 s" in t.said[-1]
    assert lot["best_ask"] == 4.43                             # no better ask before the fill
    api.bid = 4.50 * 1.04                                      # +4 %: past the 3 % target
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill("o2", 4.68)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    sell = lot["exec"][-1]
    assert sell["side"] == "sell" and sell["bid_submit"] == pytest.approx(4.68)
    assert sell["vs_touch"] == pytest.approx(0.0) and sell["secs"] == 60 and sell["style"] == "limit"
    assert "vs bid 4.68 at submit: +0.0%, filled in 60 s" in t.said[-1]
    assert lot["best_bid"] == pytest.approx(4.68) and len(events(state, "exec")) == 2
    phases = [json.loads(l)["phase"] for l in state.path.with_name(f"tape_{SESSION}.jsonl").read_text().splitlines()]
    assert phases[0] == "entry" and "hold" in phases and phases[-1] == "exit"


def test_exec_report(trader, capsys):
    t, api, state = trader
    opened(t, api, state)
    api.bid = 4.50 * 1.04
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill("o2", 4.68)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    state.save()
    assert T.exec_report(state.path) == 0
    out = capsys.readouterr().out
    assert "AVGO 365C 11-23" in out and "buy  in" in out and "sell x1" in out
    assert "execution cost vs the touch at submit: $+63" in out      # 9 x (4.50 - 4.43) x 100


def test_parse_ts_handles_alpaca_nanoseconds():
    assert T.parse_ts("2026-11-30T16:10:05.381468312Z").isoformat() == "2026-11-30T16:10:05.381468+00:00"
    assert T.parse_ts(None) is None and T.parse_ts("garbage") is None


def test_dry_run_places_nothing(tmp_path):
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, dry_run=True, alert_dir=tmp_path, **LEGACY).consider(signal(), NOW, SESSION)
    assert not api.orders and state.lots[SID]["status"] == "dry"


def test_unfilled_entry_is_cancelled_after_timeout(trader):
    t, api, state = trader
    t.consider(signal(), NOW, SESSION)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert not api.cancelled
    t.manage(NOW + timedelta(minutes=11), SESSION)
    assert api.cancelled == ["o1"] and state.lots[SID]["status"] == "skipped"


# -- AUTO rules ---------------------------------------------------------------

def test_auto_exits_whole_lot_at_3pct(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    assert lot["status"] == "open" and lot["qty"] == 9 and lot["opened_at"]
    api.mark(lot["symbol"], 4.50 * 1.025)
    t.manage(NOW + timedelta(minutes=10), SESSION)
    assert lot["sell_order"] is None                              # under +3%: hold
    api.mark(lot["symbol"], 4.50 * 1.031)
    t.manage(NOW + timedelta(minutes=12), SESSION)
    o2 = api.last()
    assert o2["side"] == "sell" and o2["qty"] == "9" and "target +3.0%" in lot["sell_order"]["why"]
    assert o2["limit_price"] == T.exit_limit(api.bid, True)
    api.fill("o2", 4.64)
    t.manage(NOW + timedelta(minutes=13), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx((4.64 - 4.50) * 9 * 100)


def test_gain_is_the_bid_not_the_last_trade(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    # last trade stale at entry, bid through the target: sell
    api.mark(lot["symbol"], 4.50)
    api.bid = 4.50 * 1.031
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert "target +3.0%" in lot["sell_order"]["why"]


def test_a_stale_high_print_does_not_trigger_without_the_bid(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.50 * 1.10)                          # one print at +10%
    api.bid = 4.50 * 1.01                                          # but nobody bids it
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["sell_order"] is None


def test_gain_falls_back_to_the_mark_without_a_bid(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.50 * 1.05)
    api.bid = 0
    assert t.gain(lot, api.positions()[lot["symbol"]]) == pytest.approx(0.05)


def test_band_scales_with_hours_left():
    assert T.hours_left(datetime(2026, 11, 13, 10, 50, tzinfo=ET)) == pytest.approx(5.0)
    assert T.hours_left(datetime(2026, 11, 13, 14, 50, tzinfo=ET)) == pytest.approx(1.0)
    assert T.hours_left(datetime(2026, 11, 13, 15, 55, tzinfo=ET)) == 0.0
    assert T.stop_band(0.098, 5.0) == pytest.approx(0.219, abs=0.001)      # NVDA put at 10:50: 22%
    assert T.stop_band(0.098, 1.0) == pytest.approx(0.098)                 # one hour left: the unit itself
    assert T.stop_band(0.098, 0.0) == 0.0


def test_auto_window_sells_only_below_the_band(trader):
    t, api, state = trader                                        # no sigma: fixed 3% unit
    lot = opened(t, api, state)                                   # filled 11:10 ET
    api.mark(lot["symbol"], 4.50 * 0.9)
    t.manage(NOW + timedelta(minutes=59), SESSION)
    assert lot["sell_order"] is None                              # inside the window: no stop
    # 12:11, 3.65 h left: band = 3% x sqrt(3.65) = 5.7%; -10% is below it
    t.manage(NOW + timedelta(minutes=61), SESSION)
    assert api.last()["qty"] == "9" and "below the -5.7% band (fixed × √3.6h)" in lot["sell_order"]["why"]


def test_auto_near_entry_waits_and_the_band_narrows_into_the_close(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.50 * 0.96)                          # -4%: inside the 5.7% band at 12:11
    t.manage(NOW + timedelta(minutes=61), SESSION)
    assert lot["sell_order"] is None
    t.manage(datetime(2026, 11, 13, 14, 50, tzinfo=ET), SESSION)  # 1 h left: band 3.0%, -4% is below
    assert "below the -3.0% band (fixed × √1.0h)" in lot["sell_order"]["why"]


def test_band_is_sigma_scaled_like_the_target(trader):
    t, api, state = trader
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 1.35, 0.47, 678.86
    lot = opened(t, api, state)                                   # target ~0.2 x 49%/4.5-scale
    unit = lot["target_pct"]
    api.mark(lot["symbol"], 4.50 * (1 - unit * 1.5))              # below one unit, inside sqrt(3.65) units
    t.manage(NOW + timedelta(minutes=61), SESSION)
    assert lot["sell_order"] is None
    api.mark(lot["symbol"], 4.50 * (1 - unit * 2.0))              # below the 1.9-unit band
    t.manage(NOW + timedelta(minutes=62), SESSION)
    assert "0.2σ × √3.6h" in lot["sell_order"]["why"]


def test_auto_green_lot_after_window_still_takes_the_target(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.50 * 1.01)
    t.manage(NOW + timedelta(minutes=61), SESSION)
    api.mark(lot["symbol"], 4.50 * 1.031)
    t.manage(NOW + timedelta(minutes=70), SESSION)
    assert "target +3.0%" in lot["sell_order"]["why"]


# -- big + long-dated prints -----------------------------------------------------

def test_big_long_dated_auto_print_is_held_under_iso_rules(trader):
    t, api, state = trader
    api.adv = 180_000_000.0                                    # BIDU-sized name: $1.25M is 69 bp
    lot = opened(t, api, state, premium=1_250_000.0, dte=59.3, expirationDate="2027-01-15")
    assert lot["big"] is True and lot["route"] == "ISO" and lot["prem_bp"] == pytest.approx(69.4, abs=0.1)
    assert events(state, "big") and "69 bp" in t.said[0] and "held under the ISO rules" in t.said[0]
    api.mark(lot["symbol"], 4.50 * 0.9)
    t.manage(NOW + timedelta(minutes=61), SESSION)
    assert lot["sell_order"] is None                           # no 1h window: ISO has no stop
    t.manage(datetime(2026, 11, 13, 15, 50, tzinfo=ET), SESSION)
    assert lot["sell_order"] is None                           # no 15:50 close either
    api.mark(lot["symbol"], 4.50 * 0.55)
    t.manage(datetime(2026, 11, 13, 15, 45, tzinfo=ET), SESSION)
    assert api.last()["side"] == "buy" and api.last()["client_order_id"].endswith("-add1")


def test_big_but_short_dated_stays_a_day_trade(trader):
    t, api, state = trader
    api.adv = 695_000_000.0                                    # TTWO: 71 bp but 3 dte
    lot = opened(t, api, state, premium=4_970_000.0, dte=3.2)
    assert lot["big"] is False and lot["route"] == "AUTO" and lot["prem_bp"] == pytest.approx(71.5, abs=0.1)


def test_long_dated_but_small_stays_a_day_trade(trader):
    t, api, state = trader
    lot = opened(t, api, state, dte=25.0, expirationDate="2026-12-11")   # 1.5 bp on $10B
    assert lot["big"] is False and lot["route"] == "AUTO" and lot["prem_bp"] == pytest.approx(1.5, abs=0.05)   # rounded to a tenth


def test_no_daily_volume_means_no_override(trader):
    t, api, state = trader
    api.adv = None
    lot = opened(t, api, state, premium=5_000_000.0, dte=40.0, expirationDate="2026-12-18")
    assert lot["big"] is False and lot["prem_bp"] is None


def test_auto_closes_at_end_of_day_before_the_window(trader):
    t, api, state = trader
    late = datetime(2026, 11, 13, 15, 20, tzinfo=ET)
    t.consider(signal(ts=late - timedelta(minutes=1)), late, SESSION)
    api.fill("o1", 4.50)
    t.manage(late + timedelta(seconds=15), SESSION)
    t.manage(datetime(2026, 11, 13, 15, 49, tzinfo=ET), SESSION)
    assert state.lots[SID]["sell_order"] is None
    t.manage(datetime(2026, 11, 13, 15, 50, tzinfo=ET), SESSION)
    assert "end of day" in state.lots[SID]["sell_order"]["why"]


def test_unfilled_exit_falls_back_to_market(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    eod = datetime(2026, 11, 13, 15, 50, tzinfo=ET)
    t.manage(eod, SESSION)
    t.manage(eod + timedelta(minutes=4), SESSION)
    assert api.cancelled == ["o2"]
    o3 = api.last()
    assert o3["limit_price"] is None and o3["client_order_id"] == "pxqsig-fd39faeb-x2"


# -- ISO rules ----------------------------------------------------------------

def test_iso_trims_then_gives_back(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO")
    assert lot["route"] == "ISO" and lot["qty"] == 9
    api.mark(lot["symbol"], 4.50 * 1.21)
    t.manage(NOW + timedelta(minutes=30), SESSION)
    o2 = api.last()
    assert o2["side"] == "sell" and o2["qty"] == "5" and "first trim" in lot["sell_order"]["why"]
    api.fill("o2", 5.45)
    t.manage(NOW + timedelta(minutes=31), SESSION)
    assert lot["status"] == "open" and lot["qty"] == 4 and lot["stage"] == 1
    assert "4 left" in t.said[-1]
    api.mark(lot["symbol"], 4.50 * 1.41)
    t.manage(NOW + timedelta(minutes=40), SESSION)
    o3 = api.last()
    assert o3["qty"] == "2" and "second trim" in lot["sell_order"]["why"]
    api.fill("o3", 6.35)
    t.manage(NOW + timedelta(minutes=41), SESSION)
    assert lot["qty"] == 2 and lot["stage"] == 2
    # the rest rides until it gives back under +10%
    api.mark(lot["symbol"], 4.50 * 1.30)
    t.manage(NOW + timedelta(minutes=50), SESSION)
    assert lot["sell_order"] is None
    api.mark(lot["symbol"], 4.50 * 1.08)
    t.manage(NOW + timedelta(minutes=60), SESSION)
    assert api.last()["qty"] == "2" and "gave back" in lot["sell_order"]["why"]
    api.fill("o4", 4.86)
    t.manage(NOW + timedelta(minutes=61), SESSION)
    assert lot["status"] == "closed"
    assert lot["pnl"] == pytest.approx((5 * 5.45 + 2 * 6.35 + 2 * 4.86 - 9 * 4.50) * 100)


def test_iso_no_stop_before_trim_and_holds_to_expiry(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO", expirationDate="2026-11-18")
    api.mark(lot["symbol"], 4.50 * 0.5)
    t.manage(NOW + timedelta(hours=1), SESSION)
    assert lot["sell_order"] is None                              # no stop loss
    t.manage(datetime(2026, 11, 18, 15, 29, tzinfo=ET), "2026-11-18")
    assert lot["sell_order"] is None
    t.manage(datetime(2026, 11, 18, 15, 30, tzinfo=ET), "2026-11-18")
    assert lot["sell_order"]["why"] == "expiry day" and api.last()["qty"] == "9"


def test_iso_adds_at_the_close_when_down_40(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO")
    api.mark(lot["symbol"], 4.50 * 0.55)
    t.manage(datetime(2026, 11, 13, 15, 44, tzinfo=ET), SESSION)
    assert len(api.orders) == 1
    t.manage(datetime(2026, 11, 13, 15, 45, tzinfo=ET), SESSION)
    o2 = api.last()
    assert o2["side"] == "buy" and o2["qty"] == "9" and o2["client_order_id"].endswith("-add1")
    t.manage(datetime(2026, 11, 13, 15, 46, tzinfo=ET), SESSION)
    assert len(api.orders) == 2                                   # once a session
    api.fill("o2", 2.50)
    t.manage(datetime(2026, 11, 13, 15, 47, tzinfo=ET), SESSION)
    assert lot["qty"] == 18 and lot["adds"] == 1
    assert "added add1: 9" in t.said[-1]
    # next session, still down on the blended cost: adds again; blended avg is 3.50
    assert float(api.pos[lot["symbol"]]["avg_entry_price"]) == pytest.approx(3.50)
    api.mark(lot["symbol"], 3.50 * 0.59)
    t.manage(datetime(2026, 11, 16, 15, 45, tzinfo=ET), "2026-11-16")
    assert api.last()["client_order_id"].endswith("-add2")


def test_iso_add_cap(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO")
    lot["adds"] = T.MAX_ADDS
    api.mark(lot["symbol"], 1.0)
    t.manage(datetime(2026, 11, 13, 15, 45, tzinfo=ET), SESSION)
    assert len(api.orders) == 1


# -- plumbing -----------------------------------------------------------------

def test_position_gone_closes_the_lot(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO", expirationDate="2026-11-18")
    del api.pos[lot["symbol"]]
    t.manage(datetime(2026, 11, 19, 10, 0, tzinfo=ET), "2026-11-19")
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(-9 * 4.50 * 100)


def test_state_round_trip_survives_restart(tmp_path):
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, alert_dir=tmp_path, **LEGACY).consider(signal(), NOW, SESSION)
    state.save()
    again = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    assert again.seen == {SID} and again.lots[SID]["buy_order"]["id"] == "o1"
    T.Trader(api, again, alert_dir=tmp_path).consider(signal(), NOW, SESSION)
    assert len(api.orders) == 1


def test_read_ledger_sorts_and_localises(tmp_path):
    rows = [signal(id="b", ts=NOW), signal(id="a", ts=NOW - timedelta(minutes=5))]
    pq.write_table(pa.Table.from_pylist(rows), tmp_path / f"alerts_{SESSION}.parquet")
    out = T.read_ledger(SESSION, tmp_path)
    assert [r["id"] for r in out] == ["a", "b"]
    assert out[0]["ts"].astimezone(ET).hour == 11
    assert T.read_ledger("2026-01-01", tmp_path) == []


def test_pass_once_reads_ledger_and_trades(tmp_path):
    pq.write_table(pa.Table.from_pylist([signal()]), tmp_path / f"alerts_{SESSION}.parquet")
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    T.Trader(api, state, alert_dir=tmp_path, **LEGACY).pass_once(NOW)
    assert len(api.orders) == 1 and (tmp_path / "s.json").is_file()


def test_paper_key_guard(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "AKLIVEKEY")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "x")
    with pytest.raises(T.TraderError, match="paper key"):
        T.Alpaca()


# -- exposure and hedge -------------------------------------------------------

BETAS = {"AVGO": (1.5, datetime(2026, 11, 10)), "OLD": (1.0, datetime(2026, 9, 1))}
CLOSE = datetime(2026, 11, 13, 15, 52, tzinfo=ET)


def iso_book(tmp_path, hedge, floor=T.HEDGE_FLOOR, **over):
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    t = T.Trader(api, state, alert_dir=tmp_path, hedge=hedge, hedge_floor=floor, betas=BETAS,
                 kelly_frac=0.5)                                   # exposure figures assume 9 contracts
    t.said = []
    t.poster = FakePoster(t.said)
    lot = opened(t, api, state, tradeType="ISO", **over)
    api.deltas[lot["symbol"]] = 0.5
    api.spots["AVGO"] = 360.0
    return t, api, state, lot


def test_pure_exposure_and_target():
    assert T.lot_exposure(1.5, 0.5, 9, 360.0) == pytest.approx(243_000)
    assert T.lot_exposure(1.5, -0.5, 9, 360.0) == pytest.approx(-243_000)
    assert T.hedge_target(243_000, 750.0) == -324
    assert T.hedge_target(-243_000, 750.0) == 324
    assert T.hedge_target(5_000, 750.0) == 0                 # under the floor
    assert T.hedge_target(5_000, 750.0, floor=0) == -7


def test_exposure_is_logged_once_at_the_close_without_hedging(tmp_path):
    t, api, state, lot = iso_book(tmp_path, hedge=False)
    t.pass_once(datetime(2026, 11, 13, 15, 51, tzinfo=ET))
    assert not events(state, "exposure")
    t.pass_once(CLOSE)
    (x,) = events(state, "exposure")
    assert x["net"] == "+243,000" and x["lots"] == 1 and x["unhedged"] == 0
    assert "open book net $+243,000" in t.said[-1]
    t.pass_once(CLOSE + timedelta(minutes=3))
    assert len(events(state, "exposure")) == 1               # once a session
    assert not [o for o in api.orders.values() if o.get("stock")]


def test_closed_lots_are_not_in_the_exposure(tmp_path):
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    t = T.Trader(api, state, alert_dir=tmp_path, betas=BETAS, **LEGACY)
    lot = opened(t, api, state)                               # short-dated AUTO
    t.manage(datetime(2026, 11, 13, 15, 50, tzinfo=ET), SESSION)
    api.fill("o2", 4.40)
    t.manage(datetime(2026, 11, 13, 15, 51, tzinfo=ET), SESSION)
    x = t.exposure(api.positions(), CLOSE)
    assert lot["status"] == "closed" and x["lots"] == [] and x["net"] == 0


def test_hedge_shorts_spy_against_a_long_call_book(tmp_path):
    t, api, state, lot = iso_book(tmp_path, hedge=True)
    t.pass_once(CLOSE)
    (o,) = [o for o in api.orders.values() if o.get("stock")]
    assert o["symbol"] == "SPY" and o["side"] == "sell" and o["qty"] == "324"
    assert o["client_order_id"] == "pxqhedge-2026-11-13-1"
    assert api.pos["SPY"]["qty"] == "-324"
    assert "SPY +0 → -324 shares" in t.said[-1]


def test_hedge_rebalances_only_on_a_real_change_and_flips_in_two_orders(tmp_path):
    t, api, state, lot = iso_book(tmp_path, hedge=True)
    t.pass_once(CLOSE)
    # next session: delta drifts a touch, target -330 vs held -324: under 5 shares, hold
    api.deltas[lot["symbol"]] = 0.505                        # target -327 vs held -324: hold
    nxt = datetime(2026, 11, 16, 15, 52, tzinfo=ET)
    t.pass_once(nxt)
    assert events(state, "hedge_hold") and api.pos["SPY"]["qty"] == "-324"
    # a put book now: exposure flips sign, so close the short, then go long
    api.deltas[lot["symbol"]] = -0.5
    t.pass_once(datetime(2026, 11, 17, 15, 52, tzinfo=ET))
    stock = [o for o in api.orders.values() if o.get("stock")]
    assert [(o["side"], o["qty"]) for o in stock[-2:]] == [("buy", "324"), ("buy", "324")]
    assert api.pos["SPY"]["qty"] == "324"


def test_hedge_flattens_when_the_book_is_gone(tmp_path):
    t, api, state, lot = iso_book(tmp_path, hedge=True)
    t.pass_once(CLOSE)
    assert api.pos["SPY"]["qty"] == "-324"
    del api.pos[lot["symbol"]]                                # lot closed by hand / expired
    lot["status"] = "closed"
    t.pass_once(datetime(2026, 11, 16, 15, 52, tzinfo=ET))
    assert "SPY" not in api.pos
    assert api.last()["side"] == "buy" and api.last()["qty"] == "324"


def test_no_beta_is_counted_not_hedged(tmp_path):
    t, api, state, lot = iso_book(tmp_path, hedge=True, ticker="ZZZZ")
    api.spots["ZZZZ"] = 360.0
    t.pass_once(CLOSE)
    (x,) = events(state, "exposure")
    assert x["unhedged"] == 1 and x["lots"] == 0
    assert "unhedgeable: ZZZZ" in t.said[-1]
    assert "SPY" not in api.pos                               # nothing to hedge, nothing bought


def test_stale_beta_is_flagged(tmp_path):
    t, api, state, lot = iso_book(tmp_path, hedge=False, ticker="OLD")
    api.spots["OLD"] = 360.0
    t.pass_once(CLOSE)
    assert "beta stale: OLD 73d" in t.said[-1]


def test_dry_run_hedge_places_nothing(tmp_path):
    api = FakeAlpaca()
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    t = T.Trader(api, state, alert_dir=tmp_path, hedge=True, betas=BETAS)
    lot = {"id": "x", "status": "open", "route": "ISO", "symbol": "AVGO261123C00365000",
           "ticker": "AVGO", "strike": 365.0, "right": "CALL", "expiry": "2026-11-23"}
    state.lots["x"] = lot
    api.pos[lot["symbol"]] = {"symbol": lot["symbol"], "qty": "9"}
    api.deltas[lot["symbol"]] = 0.5
    api.spots["AVGO"] = 360.0
    t.dry_run = True
    t.close_of_day(CLOSE, SESSION, api.positions())
    assert events(state, "dry_hedge") and not [o for o in api.orders.values() if o.get("stock")]


def test_load_betas(tmp_path):
    pq.write_table(pa.Table.from_pylist([{"ticker": "nvda", "beta": 1.9, "sessions": 120,
                                          "asof_date": datetime(2026, 11, 10)}]),
                   tmp_path / "b.parquet")
    b = T.load_betas(tmp_path / "b.parquet")
    assert b["NVDA"][0] == 1.9 and b["NVDA"][1].year == 2026
    assert T.load_betas(tmp_path / "missing.parquet") == {}


# -- the close summary ---------------------------------------------------------

def test_daily_summary_table_and_totals(trader):
    t, api, state = trader
    lot = opened(t, api, state)                                   # 9 @ 4.50
    api.mark(lot["symbol"], 4.50 * 1.031)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill("o2", 4.64)
    t.manage(NOW + timedelta(minutes=6), SESSION)                 # closed +126
    t.consider(signal(id="iso-print", tradeType="ISO", strikePrice=370.0, optionPrice=4.55), NOW, SESSION)  # mid 4.53 after the mark
    api.fill("o3", 4.50)
    t.manage(NOW + timedelta(minutes=7), SESSION)
    iso = state.lots["iso-print"]
    api.mark(iso["symbol"], 4.30)                                 # open, -180 on 9
    t.consider(signal(id="too-late", strikePrice=380.0, ts=NOW), datetime(2026, 11, 13, 15, 40, tzinfo=ET), SESSION)
    text = t.daily_summary(SESSION)
    assert text is not None and "📊 paper · 2026-11-13 close" in text
    assert "AVGO 365C 11-23" in text and "+126" in text and "closed" in text
    assert "AVGO 370C 11-23" in text and "-180" in text and "marked 4.30 vs 4.50" in text
    assert "day: realised +126 · open -180 · *total -54*" in text
    assert "1 closed, 1 open, 1 skipped" in text
    assert "since start: +126 realised over 1 lots" in text
    assert t.said[-1] == text
    assert t.daily_summary(SESSION) is None                       # once a session


def test_daily_summary_with_nothing(trader):
    t, api, state = trader
    text = t.daily_summary(SESSION)
    assert "no lots today" in text and "*total +0*" in text


# -- the sigma target ------------------------------------------------------------

def test_sigma_1h_numbers():
    assert T.sigma_1h(71.26, 0.45, 0.59, 6.45) == pytest.approx(0.0725, abs=0.001)     # BIDU 70C
    assert T.sigma_1h(678.86, 1.35, -0.47, 21.70) == pytest.approx(0.490, abs=0.002)   # MU 677.5P, signed delta
    assert T.sigma_1h(0, 0.45, 0.59, 6.45) is None and T.sigma_1h(71, None, 0.59, 6.45) is None
    assert T.auto_target(0.493) == (pytest.approx(0.0986), "sigma")
    assert T.auto_target(None) == (0.03, "fixed")
    assert T.auto_target(0.08, z=0.1) == (pytest.approx(0.008), "sigma")


def test_target_from_the_snapshot_at_fill(trader):
    t, api, state = trader
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 1.35, 0.47, 678.86
    lot = opened(t, api, state)                                   # fill 4.50
    assert lot["target_basis"] == "snapshot"
    assert lot["sigma_1h"] == pytest.approx(678.86 * 1.35 * (60 / 98280) ** 0.5 * 0.47 / 4.50)
    assert lot["target_pct"] == pytest.approx(0.2 * lot["sigma_1h"])
    assert "target +" in t.said[0] and "0.2σ" in t.said[0] and "snapshot" in t.said[0]
    assert events(state, "target")[0]["basis"] == "snapshot"


def test_target_falls_back_to_the_print_then_to_fixed(trader):
    t, api, state = trader
    lot = opened(t, api, state, impliedVolatility=45.0, absdelta=0.59, stockPrice=71.26)
    assert lot["target_basis"] == "print"
    assert lot["sigma_1h"] == pytest.approx(T.sigma_1h(71.26, 0.45, 0.59, 4.50))
    t2, api2, state2 = T.Trader(FakeAlpaca(), T.State(Path(state.path).with_name("s2.json"),
                                                     Path(state.path).with_name("e2.jsonl")),
                                alert_dir=state.path.parent, kelly_frac=0.5, long_dte=99, **LEGACY), None, None
    lot2 = opened(t2, t2.api, t2.state)                           # no IV anywhere
    assert lot2["target_basis"] == "fixed" and lot2["target_pct"] == 0.03 and lot2["sigma_1h"] is None


def test_auto_exits_at_the_sigma_target_not_three_percent(trader):
    t, api, state = trader
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 1.35, 0.47, 678.86
    lot = opened(t, api, state)                                   # sigma ~ 49%/4.5 scale → target ~ 17%
    tgt = lot["target_pct"]
    assert tgt > 0.10
    api.mark(lot["symbol"], 4.50 * 1.05)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["sell_order"] is None                              # +5% is under this contract's target
    api.mark(lot["symbol"], 4.50 * (1 + tgt + 0.001))
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert f"target +{tgt*100:.1f}% (0.2σ)" in lot["sell_order"]["why"]


def test_low_sigma_contract_gets_a_small_target(trader):
    t, api, state = trader
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 0.45, 0.59, 71.26
    lot = opened(t, api, state)
    assert lot["target_pct"] < 0.03                               # BIDU-like: ~2.6% on a 4.50 option
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["sell_order"] is not None


def test_best_and_worst_bid_are_tracked(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.50 * 1.02)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.mark(lot["symbol"], 4.50 * 0.98)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert lot["max_gain"] == pytest.approx(0.02) and lot["max_gain_at"].startswith("2026-11-13T11:15")
    assert lot["min_gain"] == pytest.approx(-0.02) and lot["min_gain_at"].startswith("2026-11-13T11:16")


def test_z_flag(tmp_path):
    api = FakeAlpaca()
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 1.35, 0.47, 678.86
    state = T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    t = T.Trader(api, state, alert_dir=tmp_path, kelly_frac=0.5, z=0.1, long_dte=99, **LEGACY)   # 11-dte print, 1h unit
    lot = opened(t, api, state)
    assert lot["target_pct"] == pytest.approx(0.1 * lot["sigma_1h"])


# -- the market's vol beside each day's P&L ---------------------------------------

def test_spy_iv_symbols_pick_the_first_monthly_at_least_three_weeks_out():
    assert T.third_friday(2026, 12).strftime("%Y-%m-%d") == "2026-12-18"
    assert T.spy_iv_symbols(703.4, NOW) == ["SPY261218C00703000", "SPY261218P00703000"]
    # on 1 Dec the December monthly is 17 days out, so January's
    assert T.spy_iv_symbols(703.4, datetime(2026, 12, 1, tzinfo=ET))[0] == "SPY270115C00703000"


def test_daily_summary_logs_market_vol(trader):
    t, api, state = trader
    spot = api.closes[-1][1]
    api.ivs = {s: 0.22 for now in (NOW, datetime.now(ET)) for s in T.spy_iv_symbols(spot, now)}
    text = t.daily_summary(SESSION)
    v = state.meta["vol_log"][SESSION]
    assert set(v) >= {"spy_ret", "rv5", "rv20", "iv30", "realised", "open", "day"}
    assert v["iv30"] == 22.0 and v["rv5"] > 0 and v["rv20"] > 0
    assert abs(v["spy_ret"] - (api.closes[-1][1] / api.closes[-2][1] - 1)) < 1e-5   # stored to 5 dp
    assert "market: SPY " in text and "RV20" in text and "IV30 22%" in text
    assert T.vol_line({}) == ""                                   # nothing measured, no line


def test_vol_report_tables_sessions_and_correlates_after_ten(tmp_path, capsys, monkeypatch):
    def offline(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(T.requests, "get", offline)               # no Cboe in tests
    sessions = [f"2026-11-{d:02d}" for d in range(2, 14)]
    lots = {f"l{i}": {"status": "closed", "exit_session": s, "pnl": 100.0 * i}
            for i, s in enumerate(sessions)}
    log = {s: {"spy_ret": 0.001 * i, "rv5": 15.0, "rv20": 30.0 - i, "iv30": 20.0 + i, "day": 100.0 * i}
           for i, s in enumerate(sessions)}
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"lots": lots, "meta": {"vol_log": log}}))
    assert T.vol_report(path, api=None) == 0
    out = capsys.readouterr().out
    assert "session" in out and "2026-11-13" in out and "+1,100" in out
    assert "rank correlation" in out and "IV30       rho +1.00" in out and "RV20       rho -1.00" in out
    assert "VIX        —" in out                                   # no Cboe, no VIX column values
    short = {k: v for k, v in list(lots.items())[:5]}
    path.write_text(json.dumps({"lots": short, "meta": {"vol_log": {}}}))
    T.vol_report(path, api=None)
    assert "5 sessions — the rank correlation waits for 10" in capsys.readouterr().out


# -- a week or more out: the sigma rules on a three-hour unit -----------------------

def _own(tmp_path, **kw):
    api, state = FakeAlpaca(), T.State(tmp_path / "s.json", tmp_path / "e.jsonl")
    t = T.Trader(api, state, alert_dir=tmp_path, kelly_frac=0.5, **LEGACY, **kw)   # long_dte 7, window 3h
    t.said = []
    t.poster = FakePoster(t.said)
    return t, api, state


def test_auto_over_a_week_out_waits_three_hours_and_widens_the_band(tmp_path):
    t, api, state = _own(tmp_path)
    lot = opened(t, api, state)                                   # 11 dte; no σ, so the fixed 3% unit x √3
    assert lot["window_h"] == 3.0 and abs(lot["target_pct"] - 0.03 * 3 ** 0.5) < 1e-9
    assert any("over a week out — 3h window" in m for m in t.said)
    api.mark(lot["symbol"], 4.50 * 1.04)                          # +4%: past the 1h target, short of the 3h one
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["sell_order"] is None
    api.mark(lot["symbol"], 4.50 * 0.92)                          # -8% at 13:10: the 1h rule's 4.9% band would sell
    t.manage(NOW + timedelta(hours=2), SESSION)
    assert lot["sell_order"] is None                              # inside the 3h window
    t.manage(NOW + timedelta(hours=3, minutes=5), SESSION)        # 14:15, 1.6h left: 5.2% x √1.58 = 6.5%
    assert "after the 3h window, below the -6.5% band (fixed·√3h × √1.6h)" in lot["sell_order"]["why"]


def test_auto_over_a_week_out_still_exits_on_the_wider_target(tmp_path):
    t, api, state = _own(tmp_path)
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.50 * 1.06)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert "target +5.2% (fixed·√3h)" in lot["sell_order"]["why"]


def test_auto_inside_a_week_keeps_the_one_hour_rules(tmp_path):
    t, api, state = _own(tmp_path)
    lot = opened(t, api, state, dte=5.0, expirationDate="2026-11-18")
    assert lot["window_h"] == 1.0 and abs(lot["target_pct"] - 0.03) < 1e-9
    assert not any("over a week out" in m for m in t.said)
    api.mark(lot["symbol"], 4.50 * 1.031)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert "target +3.0% (fixed)" in lot["sell_order"]["why"]


def test_long_window_flag_sets_the_unit(tmp_path):
    t, api, state = _own(tmp_path, long_window=2.0)
    lot = opened(t, api, state)
    assert lot["window_h"] == 2.0 and abs(lot["target_pct"] - 0.03 * 2 ** 0.5) < 1e-9


# -- the tape at the print (2026-12-01): logged on every lot, never a gate ------

def closes_1112(ticker, sessions=26):
    """Prior close 355 on 11-12; the 11-13 row is the session's own partial bar and must not be the base."""
    return [("2026-11-11", 350.0), ("2026-11-12", 355.0), ("2026-11-13", 360.0)]


def test_tape_is_logged_on_each_lot_and_said_on_the_bought_line(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = closes_1112
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)                        # a call printed at 362.19, a +2.03 % day
    lot = state.lots[SID]
    assert lot["prev_close"] == 355.0 and lot["tape_spot"] == 362.19
    assert lot["tape"] == pytest.approx(0.02025, abs=1e-4) and lot["tape_signed"] == lot["tape"]
    ev = events(state, "tape")[-1]
    assert ev["side"] == "with" and ev["day"] == "+2.03%" and ev["signed"] == "+2.03%"
    api.fill("o1", 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    assert "tape: AVGO +2.0% on the day, with the call" in t.said[-1]


def test_a_put_into_an_up_day_is_against_the_tape(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = closes_1112
    t, state = fresh(tmp_path, api)
    t.consider(signal(contractType="PUT", direction="BEAR", dte=5.0), NOW, SESSION)
    lot = state.lots[SID]
    assert lot["tape"] == pytest.approx(0.02025, abs=1e-4)
    assert lot["tape_signed"] == pytest.approx(-0.02025, abs=1e-4)
    assert events(state, "tape")[-1]["side"] == "against"
    api.fill("o1", 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    assert "tape: AVGO +2.0% on the day, against the put" in t.said[-1]
    assert T.tape_side(0.004, edge=0.01) == "flat" and T.tape_side(-0.02, edge=0.01) == "against"


def test_tape_without_a_prior_close_or_spot_never_blocks_the_entry(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = lambda ticker, sessions=26: []
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    lot = state.lots[SID]
    assert lot["status"] == "pending" and lot["tape"] is None and not events(state, "tape")
    api.fill("o1", 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    assert "tape:" not in t.said[-1]
    # no spot on the print: the latest trade stands in
    api2 = FakeAlpaca(bid=3.85, ask=3.95)
    api2.daily_closes = closes_1112
    api2.spots["AVGO"] = 351.45
    (tmp_path / "b").mkdir()
    t2, s2 = fresh(tmp_path / "b", api2)
    t2.consider(signal(stockPrice=None), NOW, SESSION)
    assert s2.lots[SID]["tape"] == pytest.approx(-0.01, abs=1e-4) and events(s2, "tape")[-1]["side"] == "against"


def test_backfill_tapes_the_lots_from_before_it_was_logged(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = closes_1112
    t, state = fresh(tmp_path, api)
    old = {"id": "old1", "symbol": "AVGO261123C00365000", "ticker": "AVGO", "right": "CALL",
           "strike": 365.0, "expiry": "2026-11-23", "route": "AUTO", "direction": "BULL",
           "signal_spot": 362.19, "entry_session": SESSION, "status": "closed", "fills": [], "pnl": 0}
    older = {**old, "id": "old2", "signal_spot": None}         # no spot kept: left alone, marked tried
    state.lots = {"old1": old, "old2": older}
    api.spots.pop("AVGO", None)
    assert t.backfill_tape() == 1
    assert old["tape_signed"] == pytest.approx(0.02025, abs=1e-4) and old["prev_close"] == 355.0
    assert older["tape"] is None and "tape" in older
    assert t.backfill_tape() == 0                              # idempotent: nothing left to fill


def test_tape_report(tmp_path, capsys):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = closes_1112
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    api.fill("o1", 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    api.bid = 3.90 * 1.06
    t.manage(NOW + timedelta(minutes=5), SESSION)              # over the +5.2 % (fixed, √3h) target
    api.fill("o2", 4.13)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    state.save()
    assert T.tape_report(state.path) == 0
    out = capsys.readouterr().out
    assert "AVGO 365C 11-23" in out and "+2.0%" in out and "with" in out and "target" in out
    assert "closed AUTO lots by the tape at the print" in out and "2026 replay" in out
    assert T.tape_report(tmp_path / "missing.json") == 1


def test_backfill_takes_a_missing_spot_from_the_ledger_never_from_todays_tape(tmp_path):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = closes_1112
    api.spots["AVGO"] = 999.0                                  # today's trade: must not be used for a past print
    pq.write_table(pa.Table.from_pylist([signal()]), tmp_path / f"alerts_{SESSION}.parquet")
    t, state = fresh(tmp_path, api)
    old = {"id": SID, "symbol": "AVGO261123C00365000", "ticker": "AVGO", "right": "CALL",
           "strike": 365.0, "expiry": "2026-11-23", "route": "AUTO", "direction": "BULL",
           "entry_session": SESSION, "status": "closed", "fills": [], "pnl": 0}
    state.lots = {SID: old}
    assert t.backfill_tape() == 1
    assert old["signal_spot"] == 362.19 and old["tape_signed"] == pytest.approx(0.02025, abs=1e-4)


def test_tape_report_leaves_hand_exited_lots_out_of_the_buckets(tmp_path, capsys):
    api = FakeAlpaca(bid=3.85, ask=3.95)
    api.daily_closes = closes_1112
    t, state = fresh(tmp_path, api)
    t.consider(signal(), NOW, SESSION)
    api.fill(api.last()["id"], 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    lot = state.lots[SID]
    api.hand_sell(lot["symbol"], lot["qty"], 4.20, at=NOW + timedelta(minutes=30))   # booked at the next poll
    t.manage(NOW + timedelta(minutes=31), SESSION)
    assert lot["status"] == "closed" and lot["fills"][-1]["leg"] == "hand"
    other = signal(id="0b0b0b0b-0000-4000-8000-000000000000", strikePrice=370.0)
    t.consider(other, NOW, SESSION)
    api.fill(api.last()["id"], 3.90)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    # the legacy defect: closed at expiry with no sell fill at all, booked -100 %
    state.lots[other["id"]].update(status="closed", pnl=-1950.0)
    state.save()
    assert T.tape_report(state.path) == 0
    out = capsys.readouterr().out
    assert " hand " in out and "hand?" in out
    assert "2 closed AUTO lots sold by hand left out of the buckets" in out
    assert "  with " not in out.split("closed AUTO lots by the tape")[-1]


# -- hand exits, and fills the state missed -------------------------------------

def test_hand_sale_is_booked_at_the_next_poll(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_sell(lot["symbol"], 9, 5.00, at=NOW + timedelta(minutes=20))
    assert lot["symbol"] not in api.pos
    t.manage(NOW + timedelta(minutes=21), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(450.0)
    assert lot["exit_session"] == SESSION and lot["qty"] == 0
    (f,) = [f for f in lot["fills"] if f["side"] == "sell"]
    assert f["leg"] == "hand" and f["why"] == "sold by hand" and f["qty"] == 9 and f["order"]
    assert events(state, "hand_exit")[-1]["price"] == 5.0 and not events(state, "gone")
    assert t.said[-1] == ("📄 paper · sold 9 AVGO 365C 11-23 @ 5.00 · +450 (+11% vs 4.50) · sold by hand "
                          "at 11:30 · flat · lot P&L +450 · booked from the account's fills")


def test_position_gone_with_no_fill_waits_for_expiry_and_asks_once_a_minute(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    del api.pos[lot["symbol"]]
    calls = []
    real = api.fills
    api.fills = lambda symbol, after=None: calls.append(after) or real(symbol, after)
    for s in range(0, 120, 15):
        t.manage(NOW + timedelta(minutes=1, seconds=s), SESSION)
    assert lot["status"] == "open" and len(calls) == 2            # at 11:11:00 and 11:12:00
    assert calls[0] == "2026-11-13T16:10:00Z"                       # from first sight, in UTC
    t.manage(datetime(2026, 11, 24, 10, 0, tzinfo=ET), "2026-11-24")
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(-9 * 4.50 * 100)
    assert "expired" in events(state, "gone")[-1]["why"]


def test_partial_hand_sale_books_the_part_and_the_rules_keep_the_rest(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_sell(lot["symbol"], 4, 5.00, at=NOW + timedelta(minutes=20))
    t.manage(NOW + timedelta(minutes=21), SESSION)
    assert lot["status"] == "open" and lot["qty"] == 5 and api.pos[lot["symbol"]]["qty"] == "5"
    assert [f["qty"] for f in lot["fills"] if f["side"] == "sell"] == [4]
    assert "sold 4 AVGO 365C 11-23 @ 5.00 · +200 (+11% vs 4.50) · sold by hand at 11:30 · 5 left" in t.said[-1]
    assert not [o for o in sells(api) if o["client_order_id"].startswith("pxqsig")]
    api.mark(lot["symbol"], 5.00)                                   # the target takes the rest
    t.manage(NOW + timedelta(minutes=22), SESSION)
    (so,) = [o for o in sells(api) if o["client_order_id"].startswith("pxqsig")]
    assert so["qty"] == "5"
    api.fill(so["id"], 5.00)
    t.manage(NOW + timedelta(minutes=23), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(450.0)


def test_our_own_fill_lost_from_the_state_is_recovered(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    # the sell went out and filled, then the process died before the state was saved (11-23)
    o = api.submit(lot["symbol"], "sell", 9, "sell_to_close", "pxqsig-fd39faeb-x1")
    api.fill(o["id"], 6.00, at=NOW + timedelta(minutes=30))
    t.manage(NOW + timedelta(minutes=31), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(1350.0)
    (f,) = [f for f in lot["fills"] if f["side"] == "sell"]
    assert f["leg"] == "x1" and "lost from the state" in f["why"]
    assert events(state, "fill_recovered")[-1]["leg"] == "x1" and not events(state, "hand_exit")


def test_hand_buys_are_not_the_lots(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_buy(lot["symbol"], 5, 4.00, at=NOW + timedelta(minutes=5))        # the account holds 14
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert lot["status"] == "open" and lot["qty"] == 9                           # the lot manages its own 9, never the hand 5 (2026-12-16)
    assert events(state, "position_extra")[-1]["account"] == 14
    api.hand_sell(lot["symbol"], 14, 5.00, at=NOW + timedelta(minutes=20))
    t.manage(NOW + timedelta(minutes=21), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(450.0)      # 9 sold against the 9 bought
    (f,) = [f for f in lot["fills"] if f["side"] == "sell"]
    assert f["qty"] == 9 and events(state, "hand_buy")[-1]["qty"] == 5


def test_startup_rebooks_a_write_off_from_the_accounts_fills(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_sell(lot["symbol"], 9, 4.60, at=datetime(2026, 11, 13, 14, 50, tzinfo=ET))
    # the defect as it stood: no position at expiry, written off at -100 % on 11-24
    lot.update(status="closed", exit_session="2026-11-24", pnl=-4050.0)
    state.meta["vol_log"] = {"2026-11-24": {"realised": -4050.0, "day": -4050.0, "open": 0.0},
                             SESSION: {"realised": 0.0, "day": 0.0, "open": 0.0}}
    assert t.reconcile_book(datetime(2026, 11, 25, 9, 0, tzinfo=ET)) == 1
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(90.0) and lot["exit_session"] == SESSION
    assert state.meta["vol_log"]["2026-11-24"]["realised"] == 0.0
    assert state.meta["vol_log"][SESSION] == {"realised": 90.0, "day": 90.0, "open": 0.0}
    assert events(state, "rebooked")[-1]["was"] == "-4,050"
    assert t.said[-1] == ("📄 paper · AVGO 365C 11-23 rebooked · lot P&L +90, was -4,050 written off at expiry · "
                          "the account's fills say otherwise")
    assert "sold by hand at 11-13 14:50 · flat" in t.said[-2]
    assert t.reconcile_book(datetime(2026, 11, 25, 9, 1, tzinfo=ET)) == 0      # nothing to do twice


def test_startup_closes_an_open_lot_whose_position_is_gone(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_sell(lot["symbol"], 9, 4.60, at=datetime(2026, 11, 13, 14, 50, tzinfo=ET))
    state.meta["vol_log"] = {SESSION: {"realised": 0.0, "day": 0.0, "open": 0.0}}
    assert t.reconcile_book(datetime(2026, 11, 16, 9, 0, tzinfo=ET)) == 1
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(90.0) and lot["exit_session"] == SESSION
    assert state.meta["vol_log"][SESSION]["realised"] == 90.0                  # that session's row learns of it
    assert not events(state, "rebooked")


def test_startup_leaves_a_true_expiry_alone(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    del api.pos[lot["symbol"]]
    assert t.reconcile_book(datetime(2026, 11, 16, 9, 0, tzinfo=ET)) == 0
    assert lot["status"] == "open" and lot["qty"] == 9


# -- the channel's buttons ----------------------------------------------------

class FakePoster:
    """Records every post with its blocks and answers like the bot-token path."""

    def __init__(self, said):
        self.said, self.blocks, self.updated, self.n = said, [], [], 0

    def post(self, text, blocks=None, **kw):
        self.said.append(text)
        self.blocks.append(blocks)
        self.n += 1
        return {"ok": True, "channel": "C1", "ts": f"{self.n}.0"}

    def update(self, channel, ts, text, blocks=None):
        self.updated.append((channel, ts, text, blocks))
        return {"ok": True}


class FakeListener:
    """What the trader sees of Socket Mode: a queue of presses, and respond()."""

    def __init__(self):
        self.queue, self.responses = [], []

    def push(self, action, value, user="kunj", user_id="U1", ts="1.0"):
        msg = {"text": "bought", "blocks": [T.section("bought"),
                                            T.actions(T.button("Exit", "exit", value))]}
        self.queue.append(T.Click(action, value, user_id, user,
                                  "https://hooks.slack.com/actions/T/1/x",
                                  channel="C1", ts=ts, message=msg))

    def drain(self):
        out, self.queue = self.queue, []
        return out

    def respond(self, click, **kw):
        self.responses.append((click, kw))


def armed(trader):
    t, api, state = trader
    t.listener = FakeListener()
    t.buttons = True
    return t, api, state, t.listener


def sells(api):
    return [o for o in api.orders.values() if o["side"] == "sell"]


def test_bought_line_is_plain_text_when_nothing_listens(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    assert t.poster.blocks[-1] is None and "slack" not in lot


def test_bought_line_carries_the_buttons_and_is_remembered(trader):
    t, api, state, _ = armed(trader)
    lot = opened(t, api, state)
    blocks = t.poster.blocks[-1]
    assert [b["type"] for b in blocks] == ["section", "actions"]
    assert blocks[0]["text"]["text"].startswith("📄 paper · bought 9 AVGO 365C 11-23 @ 4.50")
    ex, pnl = blocks[1]["elements"]
    assert (ex["action_id"], ex["value"], ex["style"]) == ("exit", SID, "danger")
    assert "Exit AVGO 365C 11-23?" in ex["confirm"]["title"]["text"]
    assert (pnl["action_id"], pnl["value"]) == ("pnl", SID) and "confirm" not in pnl
    assert blocks[1]["block_id"] == f"lot:{SID}"
    assert lot["slack"] == [{"channel": "C1", "ts": f"{t.poster.n}.0", "text": t.said[-1]}]


def test_exit_press_sells_the_lot_and_says_the_pnl_then_the_fill(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state)
    bought_ts = lot["slack"][0]["ts"]
    api.mark(lot["symbol"], 5.00)                                     # bid 5.00 vs 4.50 in
    listener.push("exit", SID, ts=bought_ts)
    assert t.handle_clicks(NOW + timedelta(minutes=1), SESSION) == 1

    (so,) = sells(api)
    assert so["qty"] == "9" and so["limit_price"] == 4.90 and so["client_order_id"] == "pxqsig-fd39faeb-x1"
    assert lot["sell_order"]["why"] == "exit button (@kunj)" and lot["exit_by"] == "@kunj"
    line = t.said[-1]
    assert line.startswith("🔘 paper · exit @kunj · AVGO 365C 11-23: 9 held at 4.50, bid 5.00 → +450 (+11.1%)")
    assert "selling 9 at limit 4.90, market after 3 min" in line
    # the pressed message lost its buttons through the response_url, nothing else was edited
    (click, kw), = listener.responses
    assert kw["replace_original"] and [b["type"] for b in kw["blocks"]] == ["section", "context"]
    assert "exit requested by @kunj at 11:11 ET" in kw["blocks"][-1]["elements"][0]["text"]
    assert t.poster.updated == [] and lot["slack"] == []
    assert events(state, "click")[-1]["user"] == "kunj"

    api.fill(so["id"], 4.90)
    t.manage(NOW + timedelta(minutes=2), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(360.0)
    assert "sold 9 AVGO 365C 11-23 @ 4.90 · +360 (+9% vs 4.50) · exit button (@kunj) · flat · lot P&L +360" in t.said[-1]


def test_exit_press_on_a_closed_or_selling_lot_places_nothing(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state)
    eod = datetime(2026, 11, 13, 15, 50, tzinfo=ET)
    t.manage(eod, SESSION)                                            # the rules are already selling
    listener.push("exit", SID)
    t.handle_clicks(eod, SESSION)
    assert len(sells(api)) == 1 and "already selling 9 (end of day at +0%)" in t.said[-1]

    api.fill(sells(api)[0]["id"], 3.40)
    t.manage(eod + timedelta(seconds=15), SESSION)
    assert lot["status"] == "closed"
    listener.push("exit", SID)
    t.handle_clicks(eod + timedelta(minutes=1), SESSION)
    assert len(sells(api)) == 1 and "already closed · lot P&L -990" in t.said[-1]


def test_exit_press_while_the_entry_rests_cancels_then_sells_what_filled(trader):
    t, api, state, listener = armed(trader)
    t.consider(signal(), NOW, SESSION)
    lot = state.lots[SID]
    assert lot["status"] == "pending"
    listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(seconds=30), SESSION)
    assert api.cancelled == ["o1"] and lot["exit_request"]["why"] == "exit button (@kunj)"
    assert "cancelled the resting in order (9 at 4.52); whatever filled sells at the next poll" in t.said[-1]

    # four contracts had filled before the cancel landed
    o1 = api.orders["o1"]
    o1.update(filled_qty="4", filled_avg_price="4.50")
    api.pos[lot["symbol"]] = {"symbol": lot["symbol"], "qty": "4", "avg_entry_price": "4.5",
                              "current_price": "4.5", "unrealized_plpc": "0"}
    t.manage(NOW + timedelta(seconds=45), SESSION)
    assert lot["status"] == "open" and "exit_request" not in lot
    (so,) = sells(api)
    assert so["qty"] == "4" and lot["sell_order"]["why"] == "exit button (@kunj)"
    assert "4 filled before the cancel, selling it" in t.said[-1]


def test_exit_press_on_an_entry_that_never_filled_just_drops_it(trader):
    t, api, state, listener = armed(trader)
    t.consider(signal(), NOW, SESSION)
    listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(seconds=30), SESSION)
    t.manage(NOW + timedelta(seconds=45), SESSION)
    lot = state.lots[SID]
    assert lot["status"] == "skipped" and "exit_request" not in lot and not sells(api)


def test_exit_press_on_a_parked_print_drops_it(tmp_path):
    api = FakeAlpaca(ask=4.43, bid=4.40)
    api.ask, api.bid = 4.60, 4.57                                      # mid 4.585 vs 3.95 printed: +16 %, parked
    t, state = fresh(tmp_path, api)
    t.listener, t.buttons = FakeListener(), True
    t.consider(signal(), NOW, SESSION)
    lot = state.lots[SID]
    assert lot["status"] == "waiting"
    t.listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(seconds=30), SESSION)
    assert lot["status"] == "skipped" and not api.orders and "parked, never bought — dropped" in t.said[-1]


def test_exit_press_is_refused_off_the_exit_list(trader):
    t, api, state, listener = armed(trader)
    opened(t, api, state)
    t.exit_users = {"U9", "someone"}
    listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(minutes=1), SESSION)
    assert not sells(api) and "refused: not on the exit list" in t.said[-1]
    assert events(state, "click_refused")[-1]["user"] == "kunj"
    t.exit_users = {"kunj"}                                            # a handle works as well as an id
    listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(minutes=1), SESSION)
    assert len(sells(api)) == 1


def test_pnl_press_marks_the_lot_and_the_book_without_selling(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 4.95)
    listener.push("pnl", SID, user="monitor", user_id="U7")
    t.handle_clicks(NOW + timedelta(minutes=1), SESSION)
    assert not sells(api) and listener.responses == []
    line = t.said[-1]
    assert line.startswith("🔎 paper · AVGO 365C 11-23: 9 held at 4.50, bid 4.95 → +405 (+10.0%)")
    assert "book: 1 open, open P&L +405 · today realised +0" in line and line.endswith("asked by @monitor")


def test_press_on_an_unknown_lot_is_answered_not_crashed(trader):
    t, api, state, listener = armed(trader)
    listener.push("exit", "nope-0000")
    assert t.handle_clicks(NOW, SESSION) == 1
    assert "a lot this book does not know (nope-000…)" in t.said[-1] and not api.orders


def test_exit_press_outside_market_hours_sends_nothing(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 3.47)
    listener.push("exit", SID)
    t.handle_clicks(NOW, SESSION, market_open=False)
    assert not sells(api) and "market closed, nothing sent · AVGO 365C 11-23: 9 held at 4.50, bid 3.47 → -927 (-22.9%)" in t.said[-1]


def test_board_posts_lots_that_predate_the_buttons_once(trader):
    t, api, state = trader
    lot = opened(t, api, state)                                       # bought before the buttons existed
    assert "slack" not in lot
    api.mark(lot["symbol"], 3.47)
    t.listener, t.buttons = FakeListener(), True
    assert t.post_board() == 1
    assert t.said[-1].startswith("📋 paper · open · AVGO 365C 11-23: 9 held at 4.50, bid 3.47 → -927 (-22.9%) · *AUTO* · in since 2026-11-13 11:10")
    assert t.poster.blocks[-1][1]["type"] == "actions" and len(lot["slack"]) == 1
    assert t.post_board() == 0                                        # not again


def test_a_rule_exit_takes_the_buttons_down(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state)
    (msg,) = lot["slack"]
    eod = datetime(2026, 11, 13, 15, 50, tzinfo=ET)
    t.manage(eod, SESSION)
    api.fill(sells(api)[0]["id"], 4.60)
    t.manage(eod + timedelta(seconds=15), SESSION)
    assert lot["status"] == "closed" and lot["slack"] == []
    ((ch, ts, text, blocks),) = t.poster.updated
    assert (ch, ts, text) == ("C1", msg["ts"], msg["text"])
    assert [b["type"] for b in blocks] == ["section", "context"]
    assert blocks[1]["elements"][0]["text"].startswith("closed · lot P&L +90 · end of day at")
    assert listener.responses == []


def test_a_trimmed_lot_reports_what_it_banked(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state, tradeType="ISO")
    api.mark(lot["symbol"], 5.50)                                     # +22 %: first trim, 5 of 9
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill(sells(api)[0]["id"], 5.50)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert lot["qty"] == 4
    listener.push("pnl", SID)
    t.handle_clicks(NOW + timedelta(minutes=7), SESSION)
    assert "4 held at 4.50, bid 5.50 → +400 (+22.2%) · banked +500 on earlier sells · lot +900" in t.said[-1]


def test_book_report_tables_the_open_lots(trader, capsys):
    t, api, state = trader
    lot = opened(t, api, state)
    api.mark(lot["symbol"], 3.47)
    state.save()
    assert T.book_report(state.path, api=api) == 0
    out = capsys.readouterr().out
    assert "AVGO 365C 11-23  AUTO     9    4.50    3.47     -927  -22.9%       +0" in out
    assert "book: 1 open, open P&L -927" in out


def test_exit_press_on_a_hand_sold_lot_books_it(trader):
    t, api, state, listener = armed(trader)
    lot = opened(t, api, state)
    api.hand_sell(lot["symbol"], 9, 5.00, at=NOW + timedelta(minutes=1))
    listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(minutes=2), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(450.0)
    assert t.said[-1] == "🔘 paper · AVGO 365C 11-23: already sold by hand · lot P&L +450 · @kunj"
    assert not [o for o in sells(api) if o["client_order_id"].startswith("pxqsig")]
    assert lot["slack"] == []                                        # the buttons came down with the close


# -- 0-1 dte calls: 0.3σ traded, 0.2σ shadow (logged, never traded) ------------

def short_call(t, api, state, dte=1.0):
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 1.35, 0.47, 678.86
    return opened(t, api, state, dte=dte)


def test_short_dated_call_targets_0_3_sigma_with_the_0_2_band(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    assert lot["target_z"] == 0.3
    assert lot["target_pct"] == pytest.approx(0.3 * lot["sigma_1h"])
    assert lot["band_pct"] == pytest.approx(0.2 * lot["sigma_1h"])
    assert "(0.3σ," in t.said[0]
    sh = lot["shadow"]
    assert sh["z"] == 0.2 and sh["target_pct"] == pytest.approx(0.2 * lot["sigma_1h"])
    k2 = T.kelly_contracts(lot["kelly_equity"], 4.50, frac=2.0, scale=lot["scale"])
    assert sh["qty_kelly"] == k2 > lot["size"] and sh["cost_kelly"] == pytest.approx(k2 * 450)


def test_further_out_call_keeps_0_2_sigma_and_no_shadow(trader):
    t, api, state = trader
    lot = short_call(t, api, state, dte=11.0)
    assert lot["target_z"] == 0.2 and lot["band_pct"] == pytest.approx(lot["target_pct"])
    assert "shadow" not in lot


def test_shadow_logs_0_2_sigma_while_the_lot_runs_to_0_3(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    sh = lot["shadow"]
    api.mark(lot["symbol"], 4.50 * (1 + sh["target_pct"] + 0.001))   # past 0.2σ, short of 0.3σ
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert sh["status"] == "closed" and sh["why"] == "target" and lot["sell_order"] is None
    assert events(state, "shadow")[0]["live_open"] is True
    assert sh["pnl_kelly"] == pytest.approx(sh["cost_kelly"] * sh["gain"], abs=0.5)
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=9), SESSION)
    assert "(0.3σ)" in lot["sell_order"]["why"]


def test_band_on_a_short_call_uses_the_0_2_unit(trader):
    t, api, state = trader
    lot = short_call(t, api, state, dte=0.5)
    now = NOW + timedelta(minutes=70)
    b2 = T.stop_band(lot["band_pct"], T.hours_left(now))
    b3 = T.stop_band(lot["target_pct"], T.hours_left(now))
    assert b2 < 1 < b3                                            # only the 0.2σ band can fire on this contract
    api.mark(lot["symbol"], 4.50 * (1 - b2 - 0.01))
    t.manage(now, SESSION)
    assert "band" in lot["sell_order"]["why"] and lot["shadow"]["why"] == "band"


def test_shadow_keeps_watching_after_the_live_lot_sells(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    sh = lot["shadow"]
    sh["target_pct"] = 5.0                                        # an old-style shadow above the live target
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill(lot["sell_order"]["id"], api.bid)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert lot["status"] == "closed" and sh["status"] == "open"
    api.bid = 4.50 * 6.01
    t.track_shadows(NOW + timedelta(minutes=20), SESSION)
    assert sh["status"] == "closed" and sh["why"] == "target"


def test_shadow_report_reads_the_state(trader, capsys):
    t, api, state = trader
    lot = short_call(t, api, state)
    api.mark(lot["symbol"], 4.50 * (1 + lot["shadow"]["target_pct"] + 0.001))   # 0.2σ first
    t.manage(NOW + timedelta(minutes=3), SESSION)
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))             # then 0.3σ
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill(lot["sell_order"]["id"], api.bid)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    state.save()
    assert T.shadow_report(state.path) == 0
    out = capsys.readouterr().out
    assert "1 closed: 0.3σ minus 0.2σ +" in out and "at 2x full Kelly on those 1" in out


# -- run-up into the print (logged, never a gate) --------------------------------

def _bar(minute_et, c, h=None, l=None):
    t = datetime(2026, 11, 13, 9, 30, tzinfo=ET) + timedelta(minutes=minute_et)
    return {"t": t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "c": c, "h": h or c, "l": l or c}


def test_runup_and_range_are_logged_at_first_sight(trader):
    t, api, state = trader
    # print at 11:08 (NOW - 2 min): 98 min after the open; 30 min before it is 10:38 = minute 68
    api.bars = [_bar(0, 360.0, 361.0, 355.0), _bar(68, 359.0), _bar(97, 362.0, 366.0, 361.0)]
    t.consider(signal(stockPrice=362.19), NOW, SESSION)
    lot = state.lots[SID]
    assert lot["runup_30m"] == pytest.approx(362.19 / 359.0 - 1, abs=1e-5)
    assert lot["range_pos"] == pytest.approx((362.19 - 355.0) / (366.0 - 355.0), abs=1e-3)
    ev = events(state, "runup")[0]
    assert ev["flag"] is True and ev["runup_30m"].startswith("+0.89")


def test_runup_is_skipped_quietly_without_bars(trader):
    t, api, state = trader
    t.consider(signal(), NOW, SESSION)
    lot = state.lots[SID]
    assert lot["runup_30m"] is None and lot["range_pos"] is None and not events(state, "runup")


# -- top of book around entries ----------------------------------------------------

class BookApi:
    def __init__(self):
        self.q = {"bp": 4.40, "bs": 50, "bx": "C", "ap": 4.50, "as": 20, "ax": "X", "t": "x"}
        self.calls = 0

    def quotes(self, symbols):
        self.calls += 1
        return {s: dict(self.q) for s in symbols}


def test_book_records_from_submit_through_two_minutes_after_the_fill(trader, tmp_path):
    t, api, state = trader
    bapi = BookApi()
    t.book = T.BookRecorder(bapi, lambda s: tmp_path / f"book_{s}.jsonl")
    t.consider(signal(), NOW, SESSION)                            # crosses: 9 contracts
    lot = state.lots[SID]
    assert t.book.watch[SID]["phase"] == "crossing" and t.book.watch[SID]["qty"] == 9
    assert t.book.sample(NOW + timedelta(seconds=1)) == 1
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    w = t.book.watch[SID]
    assert w["phase"] == "after_fill" and w["until"] == NOW + timedelta(seconds=15 + T.BOOK_AFTER + 5)
    t.book.sample(NOW + timedelta(seconds=16))
    assert t.book.sample(NOW + timedelta(seconds=15 + T.BOOK_AFTER + 6)) == 0   # done, dropped
    assert SID not in t.book.watch
    lines = [json.loads(x) for x in (tmp_path / f"book_{SESSION}.jsonl").read_text().splitlines()]
    assert [r["phase"] for r in lines] == ["crossing", "after_fill"]
    assert lines[0]["as"] == 20 and lines[0]["bs"] == 50 and lines[0]["ax"] == "X"


def test_one_request_a_sample_for_every_followed_contract(tmp_path):
    bapi = BookApi()
    b = T.BookRecorder(bapi, lambda s: tmp_path / f"book_{s}.jsonl")
    for i in range(3):
        b.follow({"id": f"x{i}", "symbol": f"S{i}", "entry_session": SESSION}, NOW + timedelta(minutes=2), "resting", 4)
    assert b.sample(NOW) == 3 and bapi.calls == 1


def test_depth_report(trader, tmp_path, capsys):
    t, api, state = trader
    bapi = BookApi()
    t.book = T.BookRecorder(bapi, lambda s: state.path.with_name(f"book_{s}.jsonl"))
    t.consider(signal(), NOW, SESSION)
    t.book.sample(NOW + timedelta(seconds=1))
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    for sec, ap in ((16, 4.50), (22, 4.60), (46, 4.70), (136, 4.80)):
        bapi.q["ap"] = ap
        t.book.sample(NOW + timedelta(seconds=sec))
    state.save()
    assert T.depth_report(state.path) == 0
    row = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("AVGO"))
    cells = row.split()
    assert cells[3] == "crossing" and cells[4] == "9" and cells[5] == "20" and cells[6] == "yes"
    assert cells[8:12] == ["4.45", "+112", "+225", "+337"]           # mid 4.45 → 4.50 / 4.55 / 4.60


# -- AUTO puts only out to 7 dte --------------------------------------------------

def test_auto_put_past_seven_days_is_skipped(trader):
    t, api, state = trader
    t.consider(signal(contractType="PUT", direction="BEAR", dte=11.0), NOW, SESSION)
    assert SID not in state.lots and not api.orders
    assert "AUTO put 11.0 dte, over 7" in last_skip(state)


def test_auto_put_at_seven_days_and_calls_past_it_still_trade(trader):
    t, api, state = trader
    t.consider(signal(contractType="PUT", direction="BEAR", dte=7.0), NOW, SESSION)
    assert state.lots[SID]["right"] == "PUT"
    t2, api2, state2 = T.Trader(FakeAlpaca(), T.State(Path(state.path).with_name("s3.json"), Path(state.path).with_name("e3.jsonl")),
                                alert_dir=state.path.parent, kelly_frac=0.5, long_dte=99), None, None
    t2.consider(signal(dte=11.0), NOW, SESSION)
    assert t2.state.lots[SID]["right"] == "CALL"


def test_iso_put_past_seven_days_is_not_touched(trader):
    t, api, state = trader
    t.consider(signal(contractType="PUT", direction="BEAR", dte=40.0, tradeType="ISO"), NOW, SESSION)
    assert state.lots[SID]["route"] == "ISO"


# -- runner shadow and IV/RV tag (logged, never traded) -----------------------------

def _tbar(minute, c, v=1000.0, o=None):
    t = datetime(2026, 11, 13, 9, 30, tzinfo=ET) + timedelta(minutes=minute)
    return {"t": t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "o": o if o is not None else c, "h": c + 0.05, "l": c - 0.05, "c": c, "v": v}


def _daily(n=22, rng=2.0):
    out, c = [], 100.0
    for i in range(n):
        out.append({"t": f"2026-10-{i + 1:02d}T04:00:00Z", "h": c + rng / 2, "l": c - rng / 2, "c": c})
    return out


def test_trend_score_reads_a_clean_up_day():
    now = datetime(2026, 11, 13, 12, 30, tzinfo=ET)
    bars = [_tbar(m, 100 + m * 0.02) for m in range(180)]          # steady climb, 100 -> 103.6
    spy = [_tbar(m, 700 + m * 0.01, o=700.0) for m in range(180)]  # SPY +0.26 %
    tr = T.trend_score(bars, spy, _daily(), "BULL", now)
    assert tr["er_ok"] and tr["vwap_ok"] and tr["spy_ok"] and tr["rng_ok"] and tr["score"] == 4
    down = T.trend_score(bars, spy, _daily(), "BEAR", now)
    assert down["score"] == 0


def test_trend_score_is_causal_and_needs_bars():
    now = datetime(2026, 11, 13, 9, 35, tzinfo=ET)
    assert T.trend_score([_tbar(m, 100) for m in range(5)], [], _daily(), "BULL", now) is None
    now = datetime(2026, 11, 13, 12, 0, tzinfo=ET)
    late = [_tbar(m, 100 + m * 0.02) for m in range(150)] + [_tbar(200, 50.0)]   # a bar after now
    assert T.trend_score(late, [], _daily(), "BULL", now)["vwap_gap"] > 0


def test_runner_rule():
    noon = datetime(2026, 11, 13, 12, 0, tzinfo=ET)
    three = {"score": 3, "vwap_ok": True}
    assert T.runner_qualifies(three, "NVDA", noon)
    assert not T.runner_qualifies(three, "TSLA", noon)
    assert not T.runner_qualifies(three, "NVDA", datetime(2026, 11, 13, 10, 40, tzinfo=ET))
    assert not T.runner_qualifies({"score": 4, "vwap_ok": True}, "NVDA", noon)
    assert not T.runner_qualifies({"score": 3, "vwap_ok": False}, "NVDA", noon)
    assert not T.runner_qualifies(None, "NVDA", noon)


def test_realized_vol():
    assert T.realized_vol([100.0] * 10) is None
    flat = T.realized_vol([100.0, 101.0] * 15)
    assert flat == pytest.approx(statistics.stdev(
        [math.log(101 / 100), math.log(100 / 101)] * 10) * math.sqrt(252), rel=0.05)


def test_target_hit_opens_a_runner_and_still_sells_it_all(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    rn = lot["runner"]
    assert rn["status"] == "open" and rn["frac"] == T.RUNNER_FRAC
    assert lot["sell_order"]["qty"] == lot["size"]                 # the live sale is the whole lot
    assert events(state, "runner_open")


def test_runner_trails_out_after_the_live_sale(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill(lot["sell_order"]["id"], api.bid)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    rn = lot["runner"]
    assert lot["status"] == "closed" and rn["status"] == "open"
    peak = rn["sold_gain"] + 0.30
    api.bid = 4.50 * (1 + peak)                                    # runs 30 pts past the target
    t.track_runners(NOW + timedelta(minutes=30), SESSION)
    assert rn["peak"] == pytest.approx(peak, abs=1e-4) and rn["status"] == "open"
    out = peak * 0.5 - 0.01
    api.bid = 4.50 * (1 + out)                                     # under half the peak
    t.track_runners(NOW + timedelta(minutes=60), SESSION)
    assert rn["status"] == "closed" and rn["why"] == "trail"
    assert rn["blended"] == pytest.approx(0.75 * rn["sold_gain"] + 0.25 * out, abs=1e-4)
    q, k = rn["qty"], rn["keep"]
    assert q == lot["size"] and k == round(q * 0.25)
    assert rn["vs_target_whole"] == pytest.approx(k / q * (out - rn["sold_gain"]), abs=1e-4)
    assert rn["vs_target_all"] == pytest.approx(out - rn["sold_gain"], abs=1e-4)


def test_runner_closes_at_eod_and_stale_ones_are_lost(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    lot["runner"] = {"status": "open", "frac": 0.25, "trail": 0.5, "sold_gain": 0.05, "peak": 0.05,
                     "qualifies": False}
    lot["status"] = "closed"
    t.track_runners(datetime(2026, 11, 13, 15, 51, tzinfo=ET), SESSION)
    assert lot["runner"]["why"] == "eod"
    lot["runner"].update(status="open")
    t.track_runners(NOW + timedelta(days=3), "2026-11-16")
    assert lot["runner"]["why"] == "lost"


def test_iv_rv_logged_at_the_fill(trader):
    t, api, state = trader
    lot = short_call(t, api, state)                                # IV 135 % on a calm name
    assert lot["iv_used"] == pytest.approx(1.35) and lot["rv20"] > 0
    assert lot["event_iv"] is True
    assert lot["target_rv_pct"] == pytest.approx(lot["target_pct"] * T.RV_CAP * lot["rv20"] / 1.35, rel=1e-3)
    assert events(state, "iv_rv")


def test_a_failing_trend_read_never_blocks_the_sale(trader, monkeypatch):
    t, api, state = trader
    lot = short_call(t, api, state)
    monkeypatch.setattr(api, "minute_bars", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["sell_order"] is not None and lot["runner"]["trend"] is None


def test_runner_report_reads_the_state(trader, capsys):
    t, api, state = trader
    lot = short_call(t, api, state)
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill(lot["sell_order"]["id"], api.bid)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    api.bid = 4.50 * 2.0
    t.track_runners(NOW + timedelta(minutes=30), SESSION)
    api.bid = 4.50 * 1.10
    t.track_runners(NOW + timedelta(minutes=40), SESSION)
    state.save()
    assert T.runner_report(state.path) == 0
    out = capsys.readouterr().out
    assert "not qualifying: 1 closed" in out and "hold the whole lot" in out and "IV/RV20 on 1 lots; 1 at 1.5x" in out


def test_runners_share_one_quote_call_a_poll(trader):
    t, api, state = trader
    lot = short_call(t, api, state)
    lot["status"] = "closed"
    base = {"status": "open", "frac": 0.25, "trail": 0.5, "sold_gain": 0.05, "peak": 0.05, "qualifies": False}
    lot["runner"] = dict(base)
    for i in range(5):                                             # five more open runners
        twin = json.loads(json.dumps(lot))
        twin["id"], twin["symbol"] = f"x{i}", f"AVGO261123C0036{i}000"
        state.lots[twin["id"]] = twin
    api.quote_batches = 0
    api.bid = 4.50 * 1.06
    t.track_runners(NOW + timedelta(minutes=30), SESSION)
    assert api.quote_batches == 1
    assert all(l["runner"]["peak"] == pytest.approx(0.06, abs=1e-4) for l in state.lots.values())


# -- earnings exit for swings ------------------------------------------------------

def _prev(date):
    return {"2026-11-16": "2026-11-13", "2026-11-17": "2026-11-16", "2026-11-18": "2026-11-17",
            "2026-11-13": "2026-11-12"}[date]


def test_earnings_exit_pure():
    now = datetime(2026, 11, 13, 11, 0, tzinfo=ET)
    pm = T.earnings_exit([["2026-11-17", "pm", True]], now, "2026-11-23", _prev)
    assert pm["session"] == "2026-11-17" and pm["deadline"] == datetime(2026, 11, 17, 15, 45, tzinfo=ET)
    am = T.earnings_exit([["2026-11-17", "am", True]], now, "2026-11-23", _prev)
    assert am["session"] == "2026-11-16"
    unknown = T.earnings_exit([["2026-11-17", None, False]], now, "2026-11-23", _prev)
    assert unknown["session"] == "2026-11-16" and "unconfirmed" in T.earnings_words(unknown)
    assert T.earnings_exit([["2026-11-30", "pm", True]], now, "2026-11-23", _prev) is None   # after expiry
    assert T.earnings_exit(None, now, "2026-11-23", _prev) is None
    # this morning's report is already out: the next one counts
    out = T.earnings_exit([["2026-11-13", "am", True], ["2026-11-18", "am", True]], now, "2026-11-23", _prev)
    assert out["date"] == "2026-11-18" and out["session"] == "2026-11-17"
    # a report after today's close is still ahead
    tonight = T.earnings_exit([["2026-11-13", "pm", True]], now, "2026-11-23", _prev)
    assert tonight["session"] == "2026-11-13"


def _iso(t, api, state, cal):
    t.cal = {"asof": "2026-11-13T00:00:00Z", "window": ["2026-11-13", "2027-01-13"], "reports": cal}
    return opened(t, api, state, tradeType="ISO")


def test_swing_sells_at_15_45_on_an_after_close_report_day(trader):
    t, api, state = trader
    lot = _iso(t, api, state, {"AVGO": [["2026-11-17", "pm", True]]})
    t.manage(datetime(2026, 11, 16, 15, 50, tzinfo=ET), "2026-11-16")
    t.manage(datetime(2026, 11, 17, 15, 44, tzinfo=ET), "2026-11-17")
    assert lot["sell_order"] is None
    t.manage(datetime(2026, 11, 17, 15, 45, tzinfo=ET), "2026-11-17")
    so = lot["sell_order"]
    assert so["qty"] == lot["qty"] and "earnings 2026-11-17 after the close: out before the report" in so["why"]


def test_swing_sells_the_session_before_a_before_open_report(trader):
    t, api, state = trader
    lot = _iso(t, api, state, {"AVGO": [["2026-11-17", "am", True]]})
    t.manage(datetime(2026, 11, 16, 15, 45, tzinfo=ET), "2026-11-16")
    assert "before the open" in lot["sell_order"]["why"]


def test_swing_left_late_still_sells_before_the_report(trader):
    t, api, state = trader                                       # trader was down at 15:45
    lot = _iso(t, api, state, {"AVGO": [["2026-11-17", "pm", True]]})
    t.manage(datetime(2026, 11, 17, 15, 55, tzinfo=ET), "2026-11-17")
    assert "earnings" in lot["sell_order"]["why"]


def test_swing_without_a_report_before_expiry_is_untouched(trader):
    t, api, state = trader
    lot = _iso(t, api, state, {"AVGO": [["2026-11-30", "am", True]], "NVDA": [["2026-11-16", "am", True]]})
    t.manage(datetime(2026, 11, 16, 15, 50, tzinfo=ET), "2026-11-16")
    assert lot["sell_order"] is None


def test_auto_lots_ignore_the_calendar(trader):
    t, api, state = trader
    t.cal = {"asof": "2026-11-13T00:00:00Z", "reports": {"AVGO": [["2026-11-13", "pm", True]]}}
    lot = opened(t, api, state)
    assert lot["route"] == "AUTO"
    t.manage(datetime(2026, 11, 13, 15, 46, tzinfo=ET), SESSION)
    assert lot["sell_order"] is None


def test_iso_print_skipped_when_its_exit_is_today(trader):
    t, api, state = trader
    t.cal = {"asof": "2026-11-13T00:00:00Z", "reports": {"AVGO": [["2026-11-13", "pm", True]]}}
    t.consider(signal(tradeType="ISO"), NOW, SESSION)
    assert not api.orders and "earnings 2026-11-13 after the close" in last_skip(state)


def test_iso_print_taken_when_the_exit_is_another_day(trader):
    t, api, state = trader
    t.cal = {"asof": "2026-11-13T00:00:00Z", "reports": {"AVGO": [["2026-11-17", "pm", True]]}}
    t.consider(signal(tradeType="ISO"), NOW, SESSION)
    assert len(api.orders) == 1


def test_big_print_with_a_report_today_trades_as_the_day_trade(trader):
    t, api, state = trader
    api.adv = 180_000_000.0
    t.cal = {"asof": "2026-11-13T00:00:00Z", "reports": {"AVGO": [["2026-11-16", "am", True]]}}
    lot = opened(t, api, state, premium=1_250_000.0, dte=59.3, expirationDate="2027-01-15")
    assert lot["route"] == "AUTO" and lot["big"] is False and events(state, "big_earnings")


def test_calendar_local_copy_stale_warning_and_swing_list(trader):
    t, api, state = trader
    lot = _iso(t, api, state, {"AVGO": [["2026-11-17", "pm", True]]})
    t.cal["asof"] = "2026-10-01T00:00:00Z"
    (state.path.parent / "earnings_calendar.json").write_text(json.dumps(t.cal))
    t.cal = None
    t.said.clear()
    t.refresh_calendar(NOW, SESSION)
    assert t.cal is not None
    assert any("days old" in s for s in t.said)
    assert any("AVGO 365C 11-23: earnings 2026-11-17 after the close → sell 2026-11-17 15:45" in s for s in t.said)
    n = len(t.said)
    t._cal_at = None
    t.refresh_calendar(NOW + timedelta(hours=7), SESSION)          # once a session
    assert len(t.said) == n


def test_calendar_download_saves_a_copy_and_failure_falls_back(trader, monkeypatch):
    t, api, state = trader
    doc = {"asof": "2026-11-12T00:00:00Z", "window": ["2026-11-12", "2027-01-12"],
           "reports": {"AVGO": [["2026-11-17", "pm", True]]}}

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return doc
    t.earnings_url = "https://example.invalid/cal.json"
    monkeypatch.setattr(T.requests, "get", lambda *a, **k: R())
    t.refresh_calendar(NOW, SESSION)
    assert t.cal == doc and json.loads((state.path.parent / "earnings_calendar.json").read_text()) == doc
    t.cal, t._cal_at = None, None

    def boom(*a, **k):
        raise T.requests.ConnectionError("down")
    monkeypatch.setattr(T.requests, "get", boom)
    t.refresh_calendar(NOW + timedelta(days=1), "2026-11-16")
    assert t.cal == doc                                            # the copy beside the state


def test_no_calendar_changes_nothing(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO")
    t.refresh_calendar(NOW, SESSION)                               # no url, no copy
    assert t.cal is None and not any("calendar" in s for s in t.said)
    t.manage(datetime(2026, 11, 16, 15, 50, tzinfo=ET), "2026-11-16")
    assert lot["sell_order"] is None


# -- skips are posted to the channel ------------------------------------------------

def test_a_candidate_skip_is_posted_with_its_reason(trader):
    t, api, state = trader
    api.tradable = False
    t.consider(signal(), NOW, SESSION)
    assert any("⏭️ paper · AVGO 365C 11-23" in s and "not tradable on Alpaca" in s for s in t.said)


def test_no_ask_skip_is_posted(trader):
    t, api, state = trader
    api.ask = 0
    t.consider(signal(), NOW, SESSION)
    assert any("skipped: no ask for AVGO261123C00365000" in s for s in t.said)


def test_bid_multileg_and_stale_skips_stay_quiet(trader):
    t, api, state = trader
    t.consider(signal(id="a", tradeSideCode="BID"), NOW, SESSION)
    t.consider(signal(id="b", tradeType="MULTI_LEG_COB"), NOW, SESSION)
    t.consider(signal(id="c", ts=NOW - timedelta(hours=2)), NOW, SESSION)
    assert len(events(state, "skip")) == 3 and not any("⏭️" in s for s in t.said)


def test_buying_power_skip_is_posted(trader):
    t, api, state = trader
    api.bp = 10.0
    t.consider(signal(), NOW, SESSION)
    assert any("skipped: options buying power $10" in s for s in t.said)


def test_a_broker_error_on_entry_is_posted_not_silent(tmp_path, monkeypatch):
    api = FakeAlpaca()
    state = T.State(tmp_path / "state.json", tmp_path / "events.jsonl")
    pq.write_table(pa.Table.from_pylist([signal()]), tmp_path / f"alerts_{SESSION}.parquet")
    t = T.Trader(api, state, alert_dir=tmp_path, **LEGACY)
    t.said = []
    t.poster = FakePoster(t.said)

    def boom(symbol):
        raise T.TraderError("GET /v2/options/contracts: 500 gave up")
    monkeypatch.setattr(api, "contract", boom)
    t.pass_once(NOW)
    assert any("⚠️ paper · AVGO 365C 11-23" in s and "broker error" in s for s in t.said)
    assert "error: GET" in events(state, "skip")[-1]["why"]


def test_close_summary_reports_what_the_shadow_logs_recorded(trader):
    t, api, state = trader
    t.cal = {"asof": "2026-11-13T00:00:00Z", "reports": {}}
    lot = short_call(t, api, state)
    api.mark(lot["symbol"], 4.50 * (1 + lot["target_pct"] + 0.001))
    t.manage(NOW + timedelta(minutes=5), SESSION)
    api.fill(lot["sell_order"]["id"], api.bid)
    t.manage(NOW + timedelta(minutes=6), SESSION)
    t.track_runners(datetime(2026, 11, 13, 15, 51, tzinfo=ET), SESSION)
    text = t.daily_summary(SESSION, post=False)
    assert "logging: iv/rv 1/1 fills (1 event-iv) · runner 1/1 target hits, 0 qualifying, trailed" in text
    assert "earnings calendar 2026-11-13" in text


def test_close_summary_flags_a_missing_calendar(trader):
    t, api, state = trader
    t.earnings_url = "https://example.invalid/cal.json"
    text = t.daily_summary(SESSION, post=False)
    assert "logging: earnings calendar MISSING" in text


# -- Slack threading: every line about an alert replies under that alert ----------
# The alerter writes each alert's Slack ts into the ledger (slack_channel, slack_ts);
# the trader keeps it on the lot and threads skips, waits, fills, sells and button
# answers there. Book-wide lines (summary, calendar, book listings) stay top-level.

ALERT_TS, ALERT_CH = "1765800000.000777", "C0C43B7KDEH"


class ThreadPoster:
    """Records where every post went. Answers like the bot-token path."""

    def __init__(self, said, fail_threads=False):
        self.said, self.posts, self.updated, self.n = said, [], [], 0
        self.fail_threads = fail_threads
        self.blocks = []

    def post(self, text, channel=None, thread_ts=None, blocks=None):
        if thread_ts and self.fail_threads:
            raise RuntimeError("thread_not_found")
        self.n += 1
        self.said.append(text)
        self.blocks.append(blocks)
        self.posts.append({"text": text, "channel": channel, "thread_ts": thread_ts, "blocks": blocks})
        return {"ok": True, "channel": channel or ALERT_CH, "ts": f"1765800100.{self.n:06d}"}

    def update(self, channel, ts, text, blocks=None):
        self.updated.append((channel, ts, text, blocks))
        return {"ok": True}

    def where(self, needle):
        """thread_ts of the last post containing `needle`."""
        hits = [p for p in self.posts if needle in p["text"]]
        assert hits, f"nothing posted containing {needle!r}: {[p['text'] for p in self.posts]}"
        return hits[-1]["thread_ts"]


def threaded(**over):
    return signal(slack_channel=ALERT_CH, slack_ts=ALERT_TS, **over)


@pytest.fixture
def tt(trader):
    t, api, state = trader
    t.poster = ThreadPoster(t.said)
    return t, api, state, t.poster


# thread_of ------------------------------------------------------------------

def test_thread_of_a_ledger_row():
    assert T.thread_of(threaded()) == {"channel": ALERT_CH, "ts": ALERT_TS}


@pytest.mark.parametrize("ts", [None, "", "   ", 1765800000.000777, 1765800000, b"1.0", ["1.0"]])
def test_thread_of_rejects_a_missing_or_non_string_ts(ts):
    assert T.thread_of(signal(slack_channel=ALERT_CH, slack_ts=ts)) is None


def test_thread_of_a_row_from_before_the_alerter_wrote_ts():
    # `ts` on a ledger row is the print's time, never a Slack ts
    assert T.thread_of(signal()) is None


def test_thread_of_keeps_a_ts_without_a_channel():
    assert T.thread_of(signal(slack_ts=ALERT_TS)) == {"channel": None, "ts": ALERT_TS}
    assert T.thread_of(signal(slack_ts=ALERT_TS, slack_channel="")) == {"channel": None, "ts": ALERT_TS}


def test_thread_of_lots_and_dicts():
    assert T.thread_of({"symbol": "X", "thread": {"channel": "C1", "ts": "1.2"}}) == {"channel": "C1", "ts": "1.2"}
    assert T.thread_of({"symbol": "X", "thread": None}) is None
    assert T.thread_of({"symbol": "X", "signal_ts": "2026-11-13T11:08"}) is None   # lot from before threading
    assert T.thread_of({"channel": "C1", "ts": "1.2"}) == {"channel": "C1", "ts": "1.2"}
    assert T.thread_of({"channel": "C1", "ts": 1.2}) is None
    for x in (None, "1.2", 1.2, [], ()):
        assert T.thread_of(x) is None


def test_thread_of_strips_whitespace():
    assert T.thread_of(signal(slack_ts=f" {ALERT_TS} ", slack_channel=ALERT_CH)) == {"channel": ALERT_CH, "ts": ALERT_TS}


# say ------------------------------------------------------------------------

def test_say_without_a_thread_posts_top_level(tt):
    t, _, _, p = tt
    t.say("hello")
    assert p.posts[-1]["thread_ts"] is None and p.posts[-1]["channel"] is None


def test_say_with_a_thread_replies_in_it(tt):
    t, _, _, p = tt
    res = t.say("hello", thread=threaded())
    assert (p.posts[-1]["channel"], p.posts[-1]["thread_ts"]) == (ALERT_CH, ALERT_TS)
    assert res["ts"] == f"1765800100.{p.n:06d}"


def test_say_falls_back_to_top_level_when_the_reply_is_refused(trader, capsys):
    t, _, _ = trader
    t.poster = p = ThreadPoster(t.said, fail_threads=True)
    res = t.say("hello", thread=threaded())
    assert res is not None and p.posts[-1]["thread_ts"] is None and p.said == ["hello"]
    assert "posting top-level" in capsys.readouterr().err


def test_say_never_raises_when_slack_is_down(trader):
    t, _, _ = trader

    class Down:
        def post(self, *a, **k):
            raise RuntimeError("down")
    t.poster = Down()
    assert t.say("hello", thread=threaded()) is None
    assert t.say("hello") is None


def test_say_with_no_poster(trader):
    t, _, _ = trader
    t.poster = None
    assert t.say("hello", thread=threaded()) is None


def test_say_with_the_real_slack_class_token_path(trader, monkeypatch):
    from execution.slack import Slack
    for var in ("SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL", "SLACK_CHANNEL"):
        monkeypatch.delenv(var, raising=False)
    s = Slack(token="xoxb-t", channel="#pxq-options-signals")
    sent = []
    monkeypatch.setattr(s, "_api", lambda m, payload, form=False: sent.append((m, payload)) or
                        {"ok": True, "channel": ALERT_CH, "ts": "9.9"})
    t, _, _ = trader
    t.poster = s
    t.say("hello", thread=threaded())
    t.say("top")
    assert sent[0] == ("chat.postMessage", {"channel": ALERT_CH, "text": "hello", "thread_ts": ALERT_TS})
    assert sent[1] == ("chat.postMessage", {"channel": "#pxq-options-signals", "text": "top"})


def test_say_with_the_real_slack_class_thread_without_channel_uses_the_default(trader, monkeypatch):
    from execution.slack import Slack
    for var in ("SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL", "SLACK_CHANNEL"):
        monkeypatch.delenv(var, raising=False)
    s = Slack(token="xoxb-t", channel="#pxq-options-signals")
    sent = []
    monkeypatch.setattr(s, "_api", lambda m, payload, form=False: sent.append(payload) or {"ok": True})
    t, _, _ = trader
    t.poster = s
    t.say("hello", thread=signal(slack_ts=ALERT_TS))
    assert sent == [{"channel": "#pxq-options-signals", "text": "hello", "thread_ts": ALERT_TS}]


def test_say_with_the_real_slack_class_webhook_only_falls_back(trader, monkeypatch):
    # A webhook cannot reply in a thread: Slack.post raises, the line goes top-level.
    from execution.slack import Slack
    for var in ("SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL", "SLACK_CHANNEL"):
        monkeypatch.delenv(var, raising=False)
    s = Slack(webhook="https://hooks.slack.com/x")
    hooked = []
    monkeypatch.setattr(s, "_post_webhook", lambda text, blocks=None: hooked.append(text) or
                        {"ok": True, "via": "webhook"})
    t, _, _ = trader
    t.poster = s
    t.say("hello", thread=threaded())
    assert hooked == ["hello"]


# the lot's messages -----------------------------------------------------------

def test_the_lot_keeps_its_alerts_thread(tt):
    t, api, state, _ = tt
    t.consider(threaded(), NOW, SESSION)
    assert state.lots[SID]["thread"] == {"channel": ALERT_CH, "ts": ALERT_TS}


def test_a_lot_from_an_old_ledger_row_has_no_thread(tt):
    t, api, state, p = tt
    lot = opened(t, api, state)
    assert lot["thread"] is None
    assert all(x["thread_ts"] is None for x in p.posts)


def test_the_thread_survives_a_restart(tt, tmp_path):
    t, api, state, _ = tt
    t.consider(threaded(), NOW, SESSION)
    state.save()
    again = T.State(state.path, state.events)
    assert again.lots[SID]["thread"] == {"channel": ALERT_CH, "ts": ALERT_TS}
    t2 = T.Trader(api, again, alert_dir=tmp_path, **LEGACY)
    t2.said = []
    t2.poster = p2 = ThreadPoster(t2.said)
    t2.say("after restart", thread=again.lots[SID])
    assert p2.posts[-1]["thread_ts"] == ALERT_TS


def test_bought_and_sold_reply_in_the_alerts_thread(tt):
    t, api, state, p = tt
    t.consider(threaded(), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    lot = state.lots[SID]
    assert p.where("📄 paper · bought 9 AVGO 365C 11-23") == ALERT_TS
    api.mark(lot["symbol"], 4.50 * 1.031)
    t.manage(NOW + timedelta(minutes=12), SESSION)
    api.fill("o2", 4.64)
    t.manage(NOW + timedelta(minutes=13), SESSION)
    assert lot["status"] == "closed"
    assert p.where("📄 paper · sold 9 AVGO 365C 11-23") == ALERT_TS
    assert all(x["channel"] == ALERT_CH for x in p.posts if x["thread_ts"])


def test_buttons_ride_in_the_thread_and_come_down_from_there(tt):
    t, api, state, p = tt
    t.listener, t.buttons = FakeListener(), True
    t.consider(threaded(), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    lot = state.lots[SID]
    bought = [x for x in p.posts if "bought" in x["text"]][-1]
    assert bought["thread_ts"] == ALERT_TS and [b["type"] for b in bought["blocks"]] == ["section", "actions"]
    reply_ts = f"1765800100.{p.n:06d}"
    assert lot["slack"] == [{"channel": ALERT_CH, "ts": reply_ts, "text": bought["text"]}]
    api.mark(lot["symbol"], 4.50 * 1.031)
    t.manage(NOW + timedelta(minutes=12), SESSION)
    api.fill("o2", 4.64)
    t.manage(NOW + timedelta(minutes=13), SESSION)
    # the reply itself is edited: its own ts, in the alert's channel
    assert p.updated and p.updated[-1][:2] == (ALERT_CH, reply_ts)
    assert [b["type"] for b in p.updated[-1][3]] == ["section", "context"]


def test_button_answers_reply_in_the_lots_thread(tt):
    t, api, state, p = tt
    t.listener, t.buttons = FakeListener(), True
    t.consider(threaded(), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    t.listener.push("pnl", SID)
    t.handle_clicks(NOW + timedelta(minutes=1), SESSION)
    assert p.where("🔎 paper ·") == ALERT_TS
    t.listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(minutes=2), SESSION)
    assert p.where("🔘 paper · exit @kunj") == ALERT_TS
    t.listener.push("exit", "nope-not-a-lot")
    t.handle_clicks(NOW + timedelta(minutes=3), SESSION)
    assert p.where("on a lot this book does not know") is None          # no lot, no thread


def test_refused_exit_replies_in_the_thread(tt):
    t, api, state, p = tt
    t.listener, t.buttons = FakeListener(), True
    t.exit_users = {"someone-else"}
    t.consider(threaded(), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    t.listener.push("exit", SID)
    t.handle_clicks(NOW + timedelta(minutes=1), SESSION)
    assert p.where("✋ paper") == ALERT_TS


def test_a_failed_click_replies_in_the_lots_thread(tt, monkeypatch):
    t, api, state, p = tt
    t.listener, t.buttons = FakeListener(), True
    t.consider(threaded(), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)

    def boom(*a, **k):
        raise T.TraderError("positions 500")
    monkeypatch.setattr(api, "positions", boom)
    t.listener.push("pnl", SID)
    t.handle_clicks(NOW + timedelta(minutes=1), SESSION)
    assert p.where("pnl by @kunj failed") == ALERT_TS


def test_skips_reply_in_the_alerts_thread(tt):
    t, api, state, p = tt
    api.ask = 0
    t.consider(threaded(), NOW, SESSION)
    assert p.where("⏭️ paper · ") == ALERT_TS


def test_quiet_skips_post_nothing_anywhere(tt):
    t, api, state, p = tt
    t.consider(threaded(id="a", tradeSideCode="BID"), NOW, SESSION)
    t.consider(threaded(id="b", tradeType="MULTI_LEG_COB"), NOW, SESSION)
    assert p.posts == []


def test_buying_power_and_refused_buy_skips_reply_in_the_thread(tt, monkeypatch):
    t, api, state, p = tt
    api.bp = 10.0
    t.consider(threaded(id="bp"), NOW, SESSION)
    assert p.where("skipped: options buying power") == ALERT_TS
    api.bp = 90_000.0

    def refuse(*a, **k):
        raise T.TraderError("403 insufficient")
    monkeypatch.setattr(api, "submit", refuse)
    t.consider(threaded(id="refused", strikePrice=370.0), NOW, SESSION)
    assert p.where("the buy order was refused") == ALERT_TS


def test_waits_and_drops_reply_in_the_thread(tt):
    t, api, state, p = tt
    t.consider(threaded(optionPrice=3.95 / 1.06), NOW, SESSION)
    assert p.where("⏳ paper · ") == ALERT_TS
    t.manage(NOW + timedelta(minutes=19), SESSION)
    assert state.lots[SID]["status"] == "skipped"
    assert p.where("dropped:") == ALERT_TS


def test_big_and_week_notes_reply_in_the_thread(tt):
    t, api, state, p = tt
    t.long_dte = 7
    api.adv = 1_000_000_000.0                                   # the $1.5M print is 15 bp
    t.consider(threaded(dte=30.0, expirationDate="2026-12-18"), NOW, SESSION)
    notes = [x for x in p.posts if x["text"].startswith(("📏", "📅"))]
    assert notes and all(x["thread_ts"] == ALERT_TS for x in notes)


def test_broker_error_replies_in_the_thread(tmp_path, monkeypatch):
    api = FakeAlpaca()
    state = T.State(tmp_path / "state.json", tmp_path / "events.jsonl")
    pq.write_table(pa.Table.from_pylist([threaded()]), tmp_path / f"alerts_{SESSION}.parquet")
    t = T.Trader(api, state, alert_dir=tmp_path, **LEGACY)
    t.said = []
    t.poster = p = ThreadPoster(t.said)

    def boom(symbol):
        raise T.TraderError("GET /v2/options/contracts: 500 gave up")
    monkeypatch.setattr(api, "contract", boom)
    t.pass_once(NOW)
    assert p.where("broker error") == ALERT_TS


def test_whole_path_from_the_ledger_file_to_the_thread(tmp_path):
    """The alerter's parquet, the trader's read, the entry and the reply."""
    api = FakeAlpaca()
    state = T.State(tmp_path / "state.json", tmp_path / "events.jsonl")
    rows = [threaded(), signal(id="legacy-row", strikePrice=370.0)]
    table = pa.Table.from_pylist([dict(r, slack_ts=r.get("slack_ts"), slack_channel=r.get("slack_channel"))
                                  for r in rows])
    pq.write_table(table, tmp_path / f"alerts_{SESSION}.parquet")
    t = T.Trader(api, state, alert_dir=tmp_path, kelly_frac=0.5, long_dte=99, **LEGACY)
    t.said = []
    t.poster = p = ThreadPoster(t.said)
    t.pass_once(NOW)
    assert state.lots[SID]["thread"] == {"channel": ALERT_CH, "ts": ALERT_TS}
    assert state.lots["legacy-row"]["thread"] is None
    api.fill("o1", 4.50)
    api.fill("o2", 4.50)
    t.pass_once(NOW + timedelta(seconds=15))
    assert p.where("bought 9 AVGO 365C") == ALERT_TS
    assert p.where("AVGO 370C") is None


def test_read_ledger_with_and_without_the_slack_columns(tmp_path):
    pq.write_table(pa.Table.from_pylist([signal()]), tmp_path / f"alerts_{SESSION}.parquet")
    (r,) = T.read_ledger(SESSION, tmp_path)
    assert "slack_ts" not in r and T.thread_of(r) is None
    pq.write_table(pa.Table.from_pylist([threaded()]), tmp_path / f"alerts_{SESSION}.parquet")
    (r,) = T.read_ledger(SESSION, tmp_path)
    assert T.thread_of(r) == {"channel": ALERT_CH, "ts": ALERT_TS}


def test_read_ledger_with_all_null_slack_columns(tmp_path):
    table = pa.Table.from_pylist([signal()]).append_column(
        "slack_ts", pa.nulls(1)).append_column("slack_channel", pa.nulls(1))
    assert table.schema.field("slack_ts").type == pa.null()
    pq.write_table(table, tmp_path / f"alerts_{SESSION}.parquet")
    (r,) = T.read_ledger(SESSION, tmp_path)
    assert r["slack_ts"] is None and T.thread_of(r) is None


def test_book_wide_lines_stay_top_level(tt):
    t, api, state, p = tt
    t.listener, t.buttons = FakeListener(), True
    t.consider(threaded(), NOW, SESSION)
    api.fill("o1", 4.50)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    state.lots[SID].pop("slack")                       # as if the bought line never reached Slack
    assert t.post_board() == 1
    listing = [x for x in p.posts if x["text"].startswith("📋 paper · open")]
    assert listing and all(x["thread_ts"] is None for x in listing)
    t.daily_summary(SESSION, post=True)
    assert p.posts[-1]["thread_ts"] is None


# -- bookkeeping cap (2026-12-16) ------------------------------------------------
# A lot sells at most what its own fills bought less sold; it reads only its own
# pxqsig-<id>- orders. The MU 662.5C bug: bought 1, the account held 2, it sold 2
# and booked +4,010 for a +205 trade.

def quote_at(api, sym, px, spread=0.01):
    """Bid at px, ask `spread` above it: a tight market the shadow stop will read."""
    api.mark(sym, px)
    api.ask = round(px * (1 + spread), 2)


def test_mu_662_5c_replay_sells_only_the_one_it_bought(trader):
    t, api, state = trader
    api.ask, api.bid = 36.00, 35.90
    t.consider(signal(optionPrice=36.0), NOW, SESSION)
    api.fill("o1", 36.00)
    t.manage(NOW + timedelta(seconds=15), SESSION)
    lot = state.lots[SID]
    assert lot["status"] == "open" and held_of_lot(lot) == 1
    api.hand_buy(lot["symbol"], 1, 35.00, at=NOW + timedelta(minutes=1))   # the account now holds 2
    quote_at(api, lot["symbol"], 38.76)                                    # through the 3 % target
    t.manage(NOW + timedelta(minutes=2), SESSION)
    so = api.last()
    assert so["side"] == "sell" and so["qty"] == "1"                       # was "2" before the fix
    api.fill(so["id"], 38.05)
    t.manage(NOW + timedelta(minutes=3), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(205.0)
    assert api.positions()[lot["symbol"]]["qty"] == "1"                    # the other one is untouched


def held_of_lot(lot):
    return T.held_of(lot)


def test_a_sell_that_fills_more_than_the_lot_held_books_only_the_lots_share(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_buy(lot["symbol"], 9, 4.00, at=NOW + timedelta(minutes=1))
    quote_at(api, lot["symbol"], 4.65)
    t.manage(NOW + timedelta(minutes=2), SESSION)
    so = api.last()
    assert so["qty"] == "9"
    so["qty"] = "18"                                                        # the broker fills 18 anyway
    api.fill(so["id"], 4.64)
    t.manage(NOW + timedelta(minutes=3), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx((4.64 - 4.50) * 9 * 100)
    assert sum(f["qty"] for f in lot["fills"] if f["side"] == "sell") == 9
    assert events(state, "oversold")[-1]["filled"] == 18
    assert any("sell filled 18 but the lot held 9" in s for s in t.said)


def test_the_extra_contracts_are_announced_once_and_forgotten_when_gone(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_buy(lot["symbol"], 3, 4.00, at=NOW + timedelta(minutes=1))
    for m in (2, 3, 4):
        t.manage(NOW + timedelta(minutes=m), SESSION)
    warn = [s for s in t.said if "the account holds 12" in s]
    assert len(warn) == 1 and "managing 9, the other 3 is left alone" in warn[0]
    assert len(events(state, "position_extra")) == 1 and lot["qty"] == 9
    api.hand_sell(lot["symbol"], 3, 4.10, at=NOW + timedelta(minutes=5))   # the extra goes away by hand
    # 9 left on the account = the lot's 9: the hand sale closes what the signal bought, oldest first,
    # exactly as before the fix (the reconcile books it on the lot) — that rule is unchanged
    t.manage(NOW + timedelta(minutes=7), SESSION)
    assert lot["extra_seen"] is None and lot["status"] == "open" and lot["qty"] == 9


def test_reconcile_never_books_another_lots_order_on_the_same_contract(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    other = api.submit(lot["symbol"], "sell", 9, "sell_to_close", T.client_id("deadbeef-0000-1111", "x1"))
    api.fill(other["id"], 4.60, at=NOW + timedelta(minutes=5))             # another lot's exit
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert not [f for f in lot["fills"] if f["side"] == "sell"]            # was booked as our x1 before
    assert not events(state, "fill_recovered") and not events(state, "hand_exit")
    assert lot["status"] == "open"


def test_our_own_lost_sell_is_still_recovered(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    mine = api.submit(lot["symbol"], "sell", 9, "sell_to_close", T.client_id(SID, "x1"))
    api.fill(mine["id"], 4.60, at=NOW + timedelta(minutes=5))              # ours, lost from the state
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(90.0)
    assert events(state, "fill_recovered")


def test_a_lost_buy_fill_of_ours_is_recovered_when_the_account_holds_more(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    add = api.submit(lot["symbol"], "buy", 9, "buy_to_open", T.client_id(SID, "add1"))
    api.fill(add["id"], 4.00, at=NOW + timedelta(minutes=5))               # the state never heard of it
    t.manage(NOW + timedelta(minutes=6), SESSION)
    assert lot["qty"] == 18 and T.held_of(lot) == 18
    assert [f["leg"] for f in lot["fills"]] == ["in", "add1"]
    assert not events(state, "position_extra")


def test_a_resting_add_is_not_counted_twice(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    t.buy(lot, 9, "add1", NOW + timedelta(minutes=10))
    oid = lot["buy_order"]["id"]
    api.fill(oid, 4.00, at=NOW + timedelta(minutes=10))
    api.orders[oid]["status"] = "partially_filled"                          # filled on the account, not done
    t.manage(NOW + timedelta(minutes=10, seconds=20), SESSION)
    assert lot["qty"] == 9 and not events(state, "position_extra")         # no warning for our own add
    api.orders[oid]["status"] = "filled"
    t.manage(NOW + timedelta(minutes=11), SESSION)
    assert [f["leg"] for f in lot["fills"]].count("add1") == 1
    assert lot["qty"] == 18


def test_exit_button_sells_only_the_lots_own(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.hand_buy(lot["symbol"], 5, 4.00, at=NOW + timedelta(minutes=1))
    t._exit_lot(lot, "@kunj", NOW + timedelta(minutes=2), SESSION, True)
    assert api.last()["side"] == "sell" and api.last()["qty"] == "9"
    assert "selling 9 at" in t.said[-1]


def test_exit_button_with_no_contracts_of_its_own_sells_nothing(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    lot["fills"] = []                                                       # the lot's fills say nothing
    n = len(api.orders)
    t._exit_lot(lot, "@kunj", NOW + timedelta(minutes=2), SESSION, True)
    assert len(api.orders) == n and "nothing sold" in t.said[-1]


def test_a_lot_with_nothing_of_its_own_is_not_traded(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    lot["fills"], lot["reconciled_at"] = [], (NOW + timedelta(minutes=2)).isoformat()
    quote_at(api, lot["symbol"], 5.00)                                      # far through the target
    n = len(api.orders)
    t.manage(NOW + timedelta(minutes=2, seconds=30), SESSION)
    assert len(api.orders) == n and lot["qty"] == 0 and lot["status"] == "open"


def test_iso_trims_use_the_lots_own_count(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO")
    api.hand_buy(lot["symbol"], 11, 4.00, at=NOW + timedelta(minutes=1))   # 20 on the account
    quote_at(api, lot["symbol"], 4.50 * 1.21)
    t.manage(NOW + timedelta(minutes=2), SESSION)
    assert api.last()["side"] == "sell" and api.last()["qty"] == str(T.half(9))


# -- shadow stop (logged, never traded) ----------------------------------------

def stop_polls(t, api, lot, px, start, n=3, every=15, spread=0.01):
    quote_at(api, lot["symbol"], px, spread)
    for i in range(n):
        t.manage(start + timedelta(seconds=i * every), SESSION)


def test_shadow_stop_fires_after_two_polls_over_30s_and_trades_nothing(trader):
    t, api, state = trader
    lot = opened(t, api, state)                                             # fixed 3 % target: stop -6 %
    n = len(api.orders)
    quote_at(api, lot["symbol"], 4.14)                                      # -8 %
    t.manage(NOW + timedelta(minutes=5), SESSION)
    assert lot["shadow_stop"]["status"] == "watching" and lot["shadow_stop"]["below"] == 1
    t.manage(NOW + timedelta(minutes=5, seconds=15), SESSION)              # 2 polls, only 15 s
    assert lot["shadow_stop"]["status"] == "watching"
    t.manage(NOW + timedelta(minutes=5, seconds=30), SESSION)
    st = lot["shadow_stop"]
    assert st["status"] == "fired" and st["pct"] == pytest.approx(0.06)
    assert st["bid"] == 4.14 and st["qty"] == 9 and st["pnl"] == pytest.approx(-324.0)
    assert st["gain"] == pytest.approx(-0.08, abs=1e-4)
    assert len(api.orders) == n and lot["sell_order"] is None and lot["status"] == "open"
    assert t.said[-1] == ("🔸 paper · shadow stop · AVGO 365C 11-23 · would have sold 9 at 4.14 "
                          "(-8.0%, stop -6.0% = 2x target) at 11:15 → -324 · not traded")
    assert events(state, "shadow_stop")[-1]["pnl"] == "-324"


def test_shadow_stop_does_not_change_the_real_band_exit(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5))
    assert lot["shadow_stop"]["status"] == "fired" and lot["sell_order"] is None
    t.manage(NOW + timedelta(minutes=59), SESSION)
    assert lot["sell_order"] is None                                        # inside the window, as before
    quote_at(api, lot["symbol"], 4.05)                                      # -10 %
    t.manage(NOW + timedelta(minutes=61), SESSION)
    assert "below the -5.7% band (fixed × √3.6h)" in lot["sell_order"]["why"]


def test_shadow_stop_resets_when_the_bid_recovers(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    quote_at(api, lot["symbol"], 4.14)
    t.manage(NOW + timedelta(minutes=5), SESSION)
    quote_at(api, lot["symbol"], 4.40)
    t.manage(NOW + timedelta(minutes=5, seconds=15), SESSION)
    assert lot["shadow_stop"]["below"] == 0 and lot["shadow_stop"]["below_since"] is None
    quote_at(api, lot["symbol"], 4.14)
    t.manage(NOW + timedelta(minutes=5, seconds=45), SESSION)
    assert lot["shadow_stop"]["status"] == "watching"                       # the count restarted


def test_shadow_stop_ignores_a_wide_spread_and_no_bid(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5), n=4, spread=0.07)
    assert lot["shadow_stop"]["status"] == "watching" and lot["shadow_stop"]["below"] == 0
    api.bid = 0
    t.manage(NOW + timedelta(minutes=7), SESSION)
    assert lot["shadow_stop"]["status"] == "watching"


def test_shadow_stop_at_exactly_the_level_counts(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    stop_polls(t, api, lot, 4.50 * 0.94, NOW + timedelta(minutes=5))
    assert lot["shadow_stop"]["status"] == "fired"


def test_shadow_stop_just_inside_the_level_does_not(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    stop_polls(t, api, lot, 4.50 * 0.9405, NOW + timedelta(minutes=5), n=5)
    assert lot["shadow_stop"]["status"] == "watching"


def test_shadow_stop_fires_once(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5), n=6)
    quote_at(api, lot["symbol"], 4.00)
    t.manage(NOW + timedelta(minutes=8), SESSION)
    assert len(events(state, "shadow_stop")) == 1
    assert sum("shadow stop" in s for s in t.said) == 1 and lot["shadow_stop"]["bid"] == 4.14


def test_shadow_stop_is_twice_a_sigma_target_with_the_long_window(trader):
    t, api, state = trader
    sym = "AVGO261123C00365000"
    api.ivs[sym], api.deltas[sym], api.spots["AVGO"] = 1.35, 0.47, 678.86
    lot = opened(t, api, state)
    tgt = lot["target_pct"]
    stop_polls(t, api, lot, 4.50 * (1 - 1.9 * tgt), NOW + timedelta(minutes=5))
    assert lot["shadow_stop"]["status"] == "watching"
    assert lot["shadow_stop"]["pct"] == pytest.approx(2 * tgt, abs=1e-5)
    stop_polls(t, api, lot, 4.50 * (1 - 2.05 * tgt), NOW + timedelta(minutes=6))
    assert lot["shadow_stop"]["status"] == "fired"


def test_shadow_stop_posts_in_the_alerts_thread(tt):
    t, api, state, p = tt
    lot = opened(t, api, state, slack_channel=ALERT_CH, slack_ts=ALERT_TS)
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5))
    assert p.where("shadow stop") == ALERT_TS


def test_iso_lots_get_no_shadow_exits(trader):
    t, api, state = trader
    lot = opened(t, api, state, tradeType="ISO")
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5))
    t.manage(NOW + timedelta(minutes=40), SESSION)
    assert "shadow_stop" not in lot and "shadow_time" not in lot and "shadow_cap" not in lot


def test_a_broken_shadow_never_touches_the_real_exit(trader, capsys):
    t, api, state = trader
    lot = opened(t, api, state)
    def boom(*a, **k):
        raise ZeroDivisionError("shadow bug")
    t._shadow_exits = boom
    quote_at(api, lot["symbol"], 4.65)
    t.manage(NOW + timedelta(minutes=2), SESSION)
    assert "target +3.0%" in lot["sell_order"]["why"]
    assert "shadow exits for AVGO 365C 11-23: shadow bug" in capsys.readouterr().err


def test_shadow_stop_on_a_lot_missing_its_target_is_skipped(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    lot.pop("target_pct")
    lot.pop("shadow_stop", None)                                            # as a lot from before both existed
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5))
    assert "shadow_stop" not in lot


# -- shadow time exit ------------------------------------------------------------

def opened_at(lot):
    return datetime.fromisoformat(lot["opened_at"])


def test_shadow_time_exit_at_half_the_one_hour_window(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    o = opened_at(lot)
    quote_at(api, lot["symbol"], 4.32)                                      # -4 %
    t.manage(o + timedelta(minutes=29, seconds=50), SESSION)
    assert "shadow_time" not in lot
    t.manage(o + timedelta(minutes=30), SESSION)
    te = lot["shadow_time"]
    assert te["minutes"] == 30.0 and te["bid"] == 4.32 and te["qty"] == 9
    assert te["pnl"] == pytest.approx(-162.0) and te["gain"] == pytest.approx(-0.04, abs=1e-4)
    assert t.said[-1] == ("⏱ paper · shadow time exit · AVGO 365C 11-23 · halfway (30 min), no target yet: "
                          "would have sold 9 at 4.32 (-4.0%) → -162 · not traded")
    t.manage(o + timedelta(minutes=31), SESSION)
    assert len(events(state, "shadow_time")) == 1 and lot["sell_order"] is None


def test_shadow_time_exit_at_90_min_on_a_three_hour_lot(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    lot["window_h"] = 3.0
    o = opened_at(lot)
    quote_at(api, lot["symbol"], 4.55)
    t.manage(o + timedelta(minutes=60), SESSION)
    assert "shadow_time" not in lot
    t.manage(o + timedelta(minutes=90), SESSION)
    assert lot["shadow_time"]["minutes"] == 90.0
    assert "halfway (90 min)" in t.said[-1]


def test_shadow_time_exit_missed_while_down_is_not_guessed(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    quote_at(api, lot["symbol"], 4.32)
    t.manage(opened_at(lot) + timedelta(minutes=45), SESSION)               # first look 15 min late
    assert lot["shadow_time"]["missed"] is True and "pnl" not in lot["shadow_time"]
    assert not any("shadow time exit" in s for s in t.said)


def test_no_shadow_time_exit_when_the_target_came_first(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    quote_at(api, lot["symbol"], 4.65)
    t.manage(opened_at(lot) + timedelta(minutes=10), SESSION)
    api.fill(api.last()["id"], 4.64)
    t.manage(opened_at(lot) + timedelta(minutes=11), SESSION)
    t.manage(opened_at(lot) + timedelta(minutes=31), SESSION)
    assert lot["status"] == "closed" and "shadow_time" not in lot


def test_shadow_time_exit_waits_for_a_bid(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    api.bid = 0
    t.manage(opened_at(lot) + timedelta(minutes=30), SESSION)
    assert "shadow_time" not in lot
    quote_at(api, lot["symbol"], 4.40)
    t.manage(opened_at(lot) + timedelta(minutes=33), SESSION)
    assert lot["shadow_time"]["minutes"] == 33.0


# -- shadow cost cap -------------------------------------------------------------

def test_cost_cap_logs_what_4k_would_have_bought(trader):
    t, api, state = trader
    lot = opened(t, api, state)                                             # 9 x 4.50 = $4,050
    assert lot["shadow_cap"] == {"cap": 4000.0, "qty": 8, "of": 9, "cost": 4050.0}
    bought = [s for s in t.said if "bought 9" in s][-1]
    assert bought.endswith(" · cost cap $4,000: would have bought 8, not 9 (logged only)")
    assert lot["size"] == 9 and lot["qty"] == 9                             # the real size is unchanged


def test_cost_cap_silent_under_the_cap_and_on_iso(trader, tmp_path):
    t, api, state = trader
    t.kelly["frac"] = 0.25                                                  # 4 x 4.50 = $1,800
    lot = opened(t, api, state)
    assert "shadow_cap" not in lot and "cost cap" not in [s for s in t.said if "bought" in s][-1]
    api2 = FakeAlpaca()
    st2 = T.State(tmp_path / "s2.json", tmp_path / "e2.jsonl")
    t2 = T.Trader(api2, st2, alert_dir=tmp_path, kelly_frac=0.5, long_dte=99, **LEGACY)
    t2.said = []
    t2.poster = FakePoster(t2.said)
    iso = opened(t2, api2, st2, tradeType="ISO")
    assert "shadow_cap" not in iso


def test_cost_cap_never_below_one_contract():
    class S:
        def event(self, *a, **k):
            pass
    t = T.Trader.__new__(T.Trader)
    t.state = S()
    lot = {"route": "AUTO", "id": "x", "symbol": "X"}
    assert t._shadow_cap(lot, 1, 55.0) == "" and "shadow_cap" not in lot   # 1 at $5,500: the cap cannot go lower
    lot2 = {"route": "AUTO", "id": "y", "symbol": "Y"}
    note = t._shadow_cap(lot2, 3, 55.0)
    assert lot2["shadow_cap"]["qty"] == 1 and "would have bought 1, not 3" in note


# -- shadow exits in the close summary -------------------------------------------

def test_summary_nets_the_shadow_stop_against_the_real_band_exit(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    stop_polls(t, api, lot, 4.14, NOW + timedelta(minutes=5))              # shadow: -324
    quote_at(api, lot["symbol"], 3.80)
    t.manage(NOW + timedelta(minutes=61), SESSION)                          # real: band
    api.fill(api.last()["id"], 3.80)
    t.manage(NOW + timedelta(minutes=62), SESSION)
    assert lot["status"] == "closed" and lot["pnl"] == pytest.approx(-630.0)
    text = t.daily_summary(SESSION, post=False)
    line = [l for l in text.splitlines() if l.startswith("shadow exits:")]
    assert line == ["shadow exits: stop 1/1 fired · saved $306 / cost $0 (net +306) · "
                    "cost cap $4,000 on 1: saved $70"]
    assert text.splitlines()[-1].startswith("since start:")


def fake_lot(i, pnl, cost_qty=1, price=10.0, **extra):
    sell = price + pnl / (cost_qty * 100)
    lot = {"id": f"lot{i}", "symbol": f"S{i}", "ticker": f"T{i}", "strike": 100.0 + i, "right": "CALL",
           "expiry": "2026-12-18", "route": "AUTO", "status": "closed", "entry_session": SESSION,
           "exit_session": SESSION, "pnl": pnl, "target_pct": 0.05, "size": cost_qty, "qty": 0,
           "fills": [{"leg": "in", "side": "buy", "qty": cost_qty, "price": price, "session": SESSION},
                     {"leg": "x1", "side": "sell", "qty": cost_qty, "price": sell, "session": SESSION,
                      "why": "target"}]}
    lot.update(extra)
    return lot


def test_shadow_exits_line_saved_and_cost_both_counted(trader):
    t, api, state = trader
    state.lots.clear()
    state.lots.update({
        "w": fake_lot(1, 200.0, shadow_stop={"status": "fired", "pnl": -300.0},
                      shadow_time={"gain": 0.01, "pnl": 50.0}),
        "l": fake_lot(2, -800.0, shadow_stop={"status": "fired", "pnl": -400.0},
                      shadow_time={"gain": -0.02, "pnl": -100.0}),
        "q": fake_lot(3, 100.0, shadow_stop={"status": "watching"}, shadow_time={"missed": True}),
    })
    assert t.shadow_exits_line(SESSION) == (
        "shadow exits: stop 2/3 fired · saved $400 / cost $500 (net -100) · "
        "halfway exit 2 reached: all saved $550, only the 1 red saved $700\n")


def test_shadow_exits_line_quiet_without_auto_lots_and_survives_bad_data(trader):
    t, api, state = trader
    state.lots.clear()
    assert t.shadow_exits_line(SESSION) == ""
    state.lots["bad"] = fake_lot(1, 10.0, shadow_stop={"status": "fired"})   # no pnl recorded
    assert t.shadow_exits_line(SESSION) == ""                               # logged, summary stands
    state.lots["bad"] = fake_lot(1, 10.0)
    assert t.shadow_exits_line(SESSION) == "shadow exits: stop 0/1 fired\n"


# -- stop replay and the extremes post ---------------------------------------------

def replay_lots():
    w = fake_lot(1, 345.0, cost_qty=2, price=20.75, target_pct=0.078, min_gain=-0.14, max_gain=0.083)
    l = fake_lot(2, -820.0, cost_qty=4, price=9.45, target_pct=0.0575, min_gain=-0.22, max_gain=0.01)
    blind = fake_lot(3, 50.0)                                               # no recorded low
    return [w, l, blind]


def test_stop_replay_on_the_december_shapes():
    rows, missing = T.stop_replay(replay_lots())
    by = {r["label"]: r for r in rows}
    assert missing == 1 and by["2x target"]["n"] == 2
    assert by["2x target"]["actual"] == pytest.approx(-475.0)
    # 1.5x: the MU-put winner (-14 % low, stop -11.7 %) is stopped, the MSFT loser too
    assert by["1.5x target"]["total"] == pytest.approx(-(0.117 + 0.01) * 4150 - (0.08625 + 0.01) * 3780, abs=0.01)
    assert by["1.5x target"]["winners_stopped"] == 1
    # 2x: the winner survives (stop -15.6 %), MSFT stops at -11.5 %
    assert by["2x target"]["total"] == pytest.approx(345.0 - 0.125 * 3780)
    assert by["2x target"]["winners_stopped"] == 0 and by["2x target"]["stopped"] == 1
    assert by["2x target"]["saved"] == pytest.approx(820 - 472.5)
    assert by["-15%"]["total"] == pytest.approx(345.0 - 0.16 * 3780)
    assert by["-8%"]["stopped"] == 2 and by["-8%"]["cost"] == pytest.approx(345 + 0.09 * 4150)


def test_stop_replay_skips_iso_open_and_unbought_lots():
    lots = replay_lots()
    lots.append(fake_lot(4, -999.0, route="ISO", min_gain=-0.5))
    lots.append(fake_lot(5, -999.0, status="open", min_gain=-0.5))
    unbought = fake_lot(6, 0.0, min_gain=-0.5)
    unbought["fills"] = []
    lots.append(unbought)
    rows, missing = T.stop_replay(lots)
    assert rows[0]["n"] == 2 and missing == 1


def test_extremes_rows_and_text():
    lots = replay_lots()
    lots[0].update(opened_at="2026-12-15T12:18:00-05:00", min_gain_at="2026-12-15T13:05:30-05:00")
    rows = T.extremes_rows(lots)
    assert [r["lot"] for r in rows] == ["T1 101C 12-18", "T2 102C 12-18", "T3 103C 12-18"]
    assert rows[0]["low_min"] == 48 and rows[0]["cost"] == 4150.0 and rows[0]["entry"] == 20.75
    assert rows[0]["ret"] == pytest.approx(345 / 4150) and rows[1]["low_min"] is None
    msgs = T.extremes_text(lots)
    assert len(msgs) == 2 and msgs[0].startswith("📈 paper · every lot's lowest and highest bid in the hold (1/1)")
    assert "  -14.0%   48" in msgs[0] and "+8.3%" in msgs[0]
    assert msgs[1].startswith("🧪 paper · stop replay on 2 closed AUTO lots (real total -475)")
    assert "1 closed AUTO lot(s) have no recorded low" in msgs[1]


def test_extremes_text_chunks_a_long_book():
    lots = [fake_lot(i, 10.0 * (i % 3 - 1), min_gain=-0.01 * (i % 7)) for i in range(65)]
    msgs = T.extremes_text(lots)
    assert len(msgs) == 4
    assert [m.split("\n")[0][-5:] for m in msgs[:3]] == ["(1/3)", "(2/3)", "(3/3)"]
    assert msgs[0].count("\n") == 30 + 3 and msgs[2].count("\n") == 5 + 3
    assert all(len(m) < 4000 for m in msgs)


def test_extremes_text_with_no_lots():
    msgs = T.extremes_text([])
    assert len(msgs) == 1 and "no lots with fills" in msgs[0]


def test_post_extremes_once_even_if_slack_fails(trader):
    t, api, state = trader
    state.lots.clear()
    state.lots.update({l["id"]: l for l in replay_lots()})
    assert t.post_extremes() == 2 and t.said[-1].startswith("🧪 paper · stop replay")
    assert state.meta["extremes_posted"]
    assert t.post_extremes() == 0                                           # never twice
    reloaded = T.State(state.path, state.events)
    assert reloaded.meta.get("extremes_posted")                            # saved before posting
    state.meta.pop("extremes_posted")

    class Broken:
        def post(self, *a, **k):
            raise RuntimeError("slack down")
    t.poster = Broken()
    t.post_extremes()                                                       # say() swallows the failure
    assert state.meta["extremes_posted"] and t.post_extremes() == 0


def test_extremes_report_reads_and_never_writes(trader, capsys):
    t, api, state = trader
    state.lots.clear()
    state.lots.update({l["id"]: l for l in replay_lots()})
    state.save()
    before = state.path.read_bytes()
    assert T.extremes_report(state.path) == 0
    out = capsys.readouterr().out
    assert "stop replay on 2 closed AUTO lots" in out and "T1 101C 12-18" in out
    assert state.path.read_bytes() == before
    assert T.extremes_report(state.path.with_name("nope.json")) == 1


def test_legacy_state_without_any_new_field_loads_and_trades(trader):
    t, api, state = trader
    lot = opened(t, api, state)
    for k in ("shadow_stop", "shadow_time", "shadow_cap", "extra_seen"):
        lot.pop(k, None)
    state.save()
    st2 = T.State(state.path, state.events)
    t2 = T.Trader(api, st2, alert_dir=t.alert_dir, kelly_frac=0.5, long_dte=99, **LEGACY)
    t2.said = []
    t2.poster = FakePoster(t2.said)
    quote_at(api, lot["symbol"], 4.65)
    t2.manage(NOW + timedelta(minutes=2), SESSION)
    assert "target +3.0%" in st2.lots[SID]["sell_order"]["why"]


def test_cli_lists_extremes():
    import subprocess, sys
    out = subprocess.run([sys.executable, str(Path(T.__file__)), "--help"], capture_output=True, text=True)
    assert "extremes" in out.stdout
