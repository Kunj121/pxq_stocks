"""Offline checks for the SVI sidecar. No network: chains are synthesised from a
known smile and the fit must recover it."""
from __future__ import annotations

import json
import math
from datetime import datetime

import pytest

import research.quantdata.svi_logger as sl

ET = sl.ET
NOW = datetime(2026, 12, 8, 11, 0, tzinfo=ET)
TRUE = (0.0004, 0.010, -0.45, 0.01, 0.05)       # a, b, rho, m, sigma


def occ(t, exp, right, k):
    return f"{t}{exp[2:4]}{exp[5:7]}{exp[8:]}{right}{int(round(k*1000)):08d}"


def make_chain(spot=100.0, exp="2026-12-18", params=TRUE, spread=0.02, strikes=None):
    t = sl.years_to_expiry(exp, NOW)
    out = {}
    for k in strikes or [spot + d for d in range(-15, 16)]:
        w = sl.svi_w(math.log(k / spot), *params)
        vol = math.sqrt(w / t)
        for r in "CP":
            px = sl.black(spot, k, t, vol, r)
            if px < 0.02:
                continue
            out[occ("XYZ", exp, r, k)] = {
                "latestQuote": {"bp": px * (1 - spread / 2), "ap": px * (1 + spread / 2)},
                "impliedVolatility": vol, "greeks": {"delta": 0.5 if r == "C" else -0.5}}
    return out, t


def test_iv_round_trip():
    for r, k in (("C", 105), ("P", 95), ("C", 95)):
        px = sl.black(100, k, 0.05, 0.35, r)
        assert sl.implied_vol(px, 100, k, 0.05, r) == pytest.approx(0.35, abs=1e-4)


def test_iv_rejects_impossible_prices():
    assert sl.implied_vol(0.0, 100, 105, 0.05, "C") is None
    assert sl.implied_vol(4.0, 100, 95, 0.05, "C") is None       # below intrinsic


def test_parse_occ():
    assert sl.parse_occ("AAPL260116C00250000") == ("AAPL", "2026-01-16", "C", 250.0)
    assert sl.parse_occ("SPY261218P00612500") == ("SPY", "2026-12-18", "P", 612.5)


def test_fit_recovers_a_known_smile():
    chain, t = make_chain(spread=0.002)
    sm = sl.smile(chain, 100.0, t)
    assert sm["params"] is not None and sm["n"] >= 12
    assert sm["fwd"] == pytest.approx(100.0, abs=0.01)
    for k in (90, 97, 100, 104, 112):
        true = math.sqrt(sl.svi_w(math.log(k / 100), *TRUE) / t)
        assert sl.iv_at(sm, k, t) == pytest.approx(true, abs=0.005)
    assert sm["rmse"] < 0.003


def test_too_few_strikes_gives_no_fit():
    chain, t = make_chain(strikes=[99, 100, 101])
    assert sl.smile(chain, 100.0, t)["params"] is None


def test_rich_strike_shows_positive_residual():
    chain, t = make_chain(spread=0.002)
    sym = occ("XYZ", "2026-12-18", "C", 105)
    q = chain[sym]["latestQuote"]
    bumped = sl.black(100, 105, t, sl.implied_vol(q["bp"], 100, 105, t, "C") + 0.05, "C")
    chain[sym]["latestQuote"] = {"bp": bumped * 0.999, "ap": bumped * 1.001}     # +5 vol pts on one strike
    rec = sl.analyse(sym, bumped, chain, 100.0, NOW, lot={"route": "AUTO", "dte": 1})
    assert rec["fit_ok"] and rec["residual"] > 0.03


def test_touch_probability_sane():
    assert sl.p_touch(100, 100, 0.3, 0.01) == pytest.approx(1.0)
    near, far = sl.p_touch(100, 101, 0.3, 0.01), sl.p_touch(100, 105, 0.3, 0.01)
    assert 0 < far < near < 1


def test_analyse_mirrors_trader_target_rules():
    chain, t = make_chain()
    sym = occ("XYZ", "2026-12-18", "C", 102)
    px = chain[sym]["latestQuote"]["ap"]
    short = sl.analyse(sym, px, chain, 100.0, NOW, lot={"route": "AUTO", "dte": 1})
    longer = sl.analyse(sym, px, chain, 100.0, NOW, lot={"route": "AUTO", "dte": 5})
    assert short["z"] == 0.3 and longer["z"] == 0.2
    assert short["target_fit"] == pytest.approx(1.5 * longer["target_fit"])
    assert short["sigma_1h_snapshot"] == pytest.approx(
        100 * chain[sym]["impliedVolatility"] * math.sqrt(60 / (252 * 390)) * 0.5 / px)


def test_log_fill_writes_only_its_own_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sl, "STATE_DIR", tmp_path)
    monkeypatch.setattr(sl, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(sl, "EVENTS_FILE", tmp_path / "events.jsonl")
    chain, _ = make_chain()
    sym = occ("XYZ", "2026-12-18", "C", 102)
    state = {"lots": {"L1": {"id": "L1", "route": "AUTO", "dte": 1, "target_pct": 0.05,
                             "sigma_1h": 0.2, "target_basis": "snapshot"}}}
    (tmp_path / "state.json").write_text(json.dumps(state))
    (tmp_path / "events.jsonl").write_text(json.dumps(
        {"event": "target", "id": "L1", "basis": "snapshot", "target": "5.00%", "z": 0.3}) + "\n")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}

    class FakeApi:
        def chain(self, ticker, expiry):
            return chain

        def spot(self, ticker):
            return 100.0

    rec = sl.log_fill(FakeApi(), {"event": "buy_filled", "leg": "in", "id": "L1",
                                  "symbol": sym, "price": chain[sym]["latestQuote"]["ap"]}, NOW)
    assert rec["fit_ok"] and rec["target_live"] == 0.05 and rec["target_event"]["z"] == 0.3
    # trader's files byte-identical; exactly one new file, ours
    for name, data in before.items():
        assert (tmp_path / name).read_bytes() == data
    new = {p.name for p in tmp_path.iterdir()} - set(before)
    assert new == {"svi_2026-12-08.jsonl"}
