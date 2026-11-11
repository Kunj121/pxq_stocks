"""Tests for the desk builder — the pure pieces, no network."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.desk import build as B


def test_vol_pts_is_vix_units():
    assert B.vol_pts(np.log(0.15 ** 2 / 252)) == pytest.approx(15.0)
    assert B.vol_pts(float("nan")) is None


def test_move_is_a_horizon_move_not_annualised():
    assert B.move(100.0, 0.50, 5) == pytest.approx(100 * 0.5 * np.sqrt(5 / 252))
    assert B.move(None, 0.5) is None


def test_bdays_counts_sessions():
    assert B.bdays("2026-10-23", "2026-10-26") == 1
    assert B.bdays("2026-10-23", "2026-11-06") == 10


def test_occ_symbol_matches_the_exit_monitor():
    assert B.occ_symbol("NVDA", "2026-10-16", "PUT", 230) == "NVDA261016P00230000"


def test_default_expiry_is_the_monthly_with_real_time_left():
    assert B.default_expiry("2026-10-23") == "2026-11-20"     # Nov third Friday
    assert B.default_expiry("2026-11-16") == "2026-12-18"     # Nov 20 is only 4 days out -> skip to Dec
    assert B.default_expiry("2026-12-01") == "2026-12-18"


def _daily(n=320, seed=0):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    idx = pd.bdate_range("2025-01-02", periods=n)
    d = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
                      "volume": rng.integers(1e6, 2e6, n)}, index=idx)
    return B.enrich(d)


def test_enrich_cross_age_resets_on_the_flip():
    d = _daily()
    sign = d["ema_above"].dropna()
    flips = sign.index[sign.ne(sign.shift()).to_numpy() & sign.shift().notna().to_numpy()]
    assert len(flips) > 0 and (d.loc[flips, "cross_age"] == 0).all()


def test_ma_state_reads_the_prior_close():
    idx = pd.to_datetime(["2026-10-20", "2026-10-21", "2026-10-22"])
    d = pd.DataFrame({"cross_age": [5.0, 0.0, 1.0], "ema_above": [1.0, 0.0, 0.0]}, index=idx)
    assert B.ma_state(d, "2026-10-22", "BEAR") == {"cross_age": 0, "aligned": True, "fresh_aligned": True}
    assert B.ma_state(d, "2026-10-22", "BULL")["fresh_aligned"] is False
    assert B.ma_state(d, "2026-10-20", "BULL")["cross_age"] is None


def test_tech_checks_run_in_the_trade_direction():
    tech = {"close": 105.0, "sma50": 100.0, "ema_above_now": True, "rsi14": 55.0, "bb_pctb": 0.8}
    bull = B.tech_checks(tech, "BULL")
    assert bull["passed"] == 4 and bull["fraction"] == 1.0
    bear = B.tech_checks(tech, "BEAR")
    assert bear["passed"] == 2                 # RSI 55 sits in the bear band too; trend and cross fail


LEVELS = [{"name": "prior VAL", "price": 98.0}, {"name": "prior VAH", "price": 104.0}, {"name": "prior POC", "price": 101.0},
          {"name": "composite VAH", "price": 108.0}, {"name": "naked POC 10-02", "price": 92.0}]


def test_nearest_edge_at_support_for_a_bullish_print():
    e = B.nearest_edge(98.1, LEVELS, atr=2.0, direction="BULL")
    assert e["level"] == "prior VAL" and e["status"] == "at" and e["setup"] == "support"
    assert e["dist_atr"] == pytest.approx(0.05)
    assert B.nearest_edge(98.3, LEVELS, 2.0, "BULL")["status"] == "near"        # 0.15 ATR


def test_nearest_edge_resistance_breakout_and_none():
    assert B.nearest_edge(103.8, LEVELS, 2.0, "BEAR")["setup"] == "resistance"
    assert B.nearest_edge(104.2, LEVELS, 2.0, "BULL")["setup"] == "breakout"
    far = B.nearest_edge(95.5, LEVELS, 2.0, "BULL")      # 1.25 ATR from prior VAL, 1.75 from the naked POC
    assert B.nearest_edge(98.5, LEVELS, 2.0, "BULL")["status"] == "none"        # 0.25 ATR is no longer 'near'
    assert far["status"] == "none" and far["setup"] == "none"
    assert B.nearest_edge(100.0, [], 2.0, "BULL") is None
    assert B.nearest_edge(100.0, LEVELS, float("nan"), "BULL") is None


def test_poc_is_a_balance_when_on_it_and_sided_otherwise():
    assert B.nearest_edge(101.1, LEVELS, 2.0, "BULL")["setup"] == "balance"
    assert B.level_side("prior POC", 101.0, 99.5, 2.0) == "upper"


def test_plan_puts_the_stop_through_the_edge_and_the_target_at_the_next_level():
    e = B.nearest_edge(98.1, LEVELS, 2.0, "BULL")
    p = B.plan_for(98.1, LEVELS, 2.0, "BULL", e)
    assert p["invalidation"] == pytest.approx(98.0 - 1.0)              # 0.5 ATR through prior VAL
    assert p["target"]["name"] == "prior POC" and p["target"]["price"] == 101.0
    assert p["rr"] == pytest.approx((101.0 - 98.1) / 1.1)
    e2 = B.nearest_edge(104.2, LEVELS, 2.0, "BULL")
    p2 = B.plan_for(104.2, LEVELS, 2.0, "BULL", e2)
    assert p2["invalidation"] == pytest.approx(104.0 - 0.5)            # a failed breakout: 0.25 ATR back through
    assert p2["target"]["name"] == "composite VAH"
    bear = B.plan_for(103.8, LEVELS, 2.0, "BEAR", B.nearest_edge(103.8, LEVELS, 2.0, "BEAR"))
    assert bear["target"]["name"] == "prior POC" and bear["invalidation"] > 104.0


def _row(**kw):
    base = {"side": "ASK", "direction": "BULL", "premium": 1.5e6, "trade_type": "AUTO", "expired": False, "dte_now": 20, "now": {"spread_pct": 0.02}}
    base.update(kw)
    return base


def test_score_requires_buy_side_and_an_edge_to_be_a_play():
    nb = {"tech": {"close": 105.0, "sma50": 100.0, "ema_above_now": True, "rsi14": 55.0, "bb_pctb": 0.8},
          "fund": {"composite": 0.7}, "guidance": {"vs_consensus": 1, "sessions_ago": 5},
          "earnings": {"next": {"date": "2026-11-05", "sessions_away": 9, "verified": True}, "last": {"beat": True}},
          "news": {"n": 3}, "vol": {"iv_rank": {"call": {"rank": 0.3}}, "skew30": {"skew": 2.0}}}
    at = B.nearest_edge(98.1, LEVELS, 2.0, "BULL")
    s = B.score_print(_row(), nb, at)
    assert s["is_play"] and s["parts"]["edge"] == 1.0 and s["parts"]["tech"] == 1.0 and s["parts"]["fund"] == 1.0
    assert s["parts"]["catalyst"] == 1.0 and "inside the contract" in s["catalyst_why"]
    # sweep: bought, <$2M, not ISO · burst: a lone print earns none of it
    assert s["total"] == pytest.approx(sum(B.WEIGHTS.values()) - B.WEIGHTS["sweep"] * 0.5 - B.WEIGHTS["burst"])
    tentative = dict(nb, earnings={"next": {"date": "2026-11-05", "sessions_away": 9, "verified": False}, "last": {"beat": True}})
    s_t = B.score_print(_row(), tentative, at)
    assert s_t["parts"]["catalyst"] == 0.7 and "unconfirmed" in s_t["catalyst_why"]   # a placeholder date counts less
    sold = B.score_print(_row(side="BID"), nb, at)
    assert not sold["is_play"] and sold["parts"]["sweep"] == 0.0
    nowhere = B.score_print(_row(), nb, B.nearest_edge(95.5, LEVELS, 2.0, "BULL"))
    assert not nowhere["is_play"] and nowhere["parts"]["edge"] == 0.0
    assert not B.score_print(_row(expired=True), nb, at)["is_play"]
    assert not B.score_print(_row(dte_now=1), nb, at)["is_play"]           # a contract with one session left is no play


def test_score_cost_penalties_read_the_side_bought():
    nb = {"tech": {}, "vol": {"iv_rank": {"put": {"rank": 0.9}}, "skew30": {"skew": 8.0}}}
    s = B.score_print(_row(direction="BEAR", side="ASK", now={"spread_pct": 0.08}), nb, None)
    assert s["parts"]["cost"] == pytest.approx(0.0) and len(s["cost_why"]) == 3
    s2 = B.score_print(_row(direction="BULL", now={"spread_pct": 0.01}), {"tech": {}, "vol": {"iv_rank": {"put": {"rank": 0.9}}, "skew30": {"skew": 8.0}}}, None)
    assert s2["parts"]["cost"] == 1.0            # the put side being rich does not tax a call buyer


def test_lot_read_precedence():
    plan = {"invalidation": 97.0, "target": {"name": "prior POC", "price": 101.0}}
    st = {"direction": "BULL"}
    assert B.lot_read(st, {"stop50": 1}, plan, 99.0)["verdict"] == "SELL"
    assert B.lot_read(st, {}, plan, 96.5)["verdict"] == "SELL"            # through the invalidation
    r = B.lot_read(st, {"tp30": 1, "iv_crush": 1}, plan, 99.0)
    assert r["verdict"] == "TRIM" and [k for k, _ in r["reasons"]] == ["tp30", "iv_crush"]
    assert B.lot_read(st, {}, plan, 101.5)["verdict"] == "TRIM"           # target reached
    h = B.lot_read(st, {"dte21": 1, "model": "SELL"}, plan, 99.0)
    assert h["verdict"] == "HOLD" and {k for k, _ in h["reasons"]} == {"dte21", "model"}
    bear = B.lot_read({"direction": "BEAR"}, {}, {"invalidation": 103.0, "target": {"name": "x", "price": 95.0}}, 103.5)
    assert bear["verdict"] == "SELL"


def test_earnings_block_reads_next_and_last_with_beat():
    e = pd.DataFrame({"symbol": ["MU"] * 3, "date": pd.to_datetime(["2026-06-24", "2026-10-30", "2026-12-16"]),
                      "timing": ["pm"] * 3, "verified": [True, True, False],
                      "eps_estimate": [20.2, 1.0, 2.0], "eps_actual": [25.11, None, None]})
    b = B.earnings_block(e, "MU", "2026-10-23")
    assert b["next"]["date"] == "2026-10-30" and b["next"]["sessions_away"] == 5
    assert b["last"]["beat"] is True
    assert B.earnings_block(e, "XYZ", "2026-10-23") is None


def test_clean_makes_json_safe():
    out = B._clean({"a": np.float64("nan"), "b": np.int64(3), "c": np.bool_(True), "d": pd.Timestamp("2026-10-23")})
    assert out == {"a": None, "b": 3, "c": True, "d": "2026-10-23T00:00:00"}


def _minutes(ref=100.0):
    idx = pd.date_range("2026-10-27 09:30", periods=120, freq="1min", tz="America/New_York")
    # drifts up to +3%, back down to -2%, ends at +1%
    path = np.concatenate([np.linspace(ref, ref * 1.03, 40), np.linspace(ref * 1.03, ref * 0.98, 40),
                           np.linspace(ref * 0.98, ref * 1.01, 40)])
    return pd.DataFrame({"open": path, "high": path * 1.0005, "low": path * 0.9995,
                         "close": path, "volume": 1000.0}, index=idx)


def test_since_print_water_marks_and_direction():
    m = _minutes()
    ts = m.index[0]
    q = B.since_print(m, ts, 100.0, "BULL")
    assert q["now_pct"] == pytest.approx(0.01, abs=2e-3)
    assert q["max_pct"] == pytest.approx(0.0305, abs=1e-3)      # the high water mark
    assert q["min_pct"] == pytest.approx(-0.0205, abs=1e-3)     # the low water mark
    # a bull's best is the high, its worst the low; a bear's are mirrored
    assert q["best_pct"] == pytest.approx(q["max_pct"]) and q["worst_pct"] == pytest.approx(q["min_pct"])
    assert q["fav_pct"] == pytest.approx(q["now_pct"])
    b = B.since_print(m, ts, 100.0, "BEAR")
    assert b["best_pct"] == pytest.approx(-b["min_pct"]) and b["worst_pct"] == pytest.approx(-b["max_pct"])
    assert b["fav_pct"] == pytest.approx(-b["now_pct"])
    assert b["max_pct"] == pytest.approx(q["max_pct"])          # the raw range is direction-free


def test_since_print_folds_in_the_live_spot_and_handles_edges():
    m = _minutes()
    ts = m.index[0]
    q = B.since_print(m, ts, 100.0, "BULL", live=105.0)         # beyond every bar
    assert q["now_pct"] == pytest.approx(0.05) and q["max_pct"] == pytest.approx(0.05)
    assert q["basis"] == "live"
    fresh = B.since_print(m, m.index[-1], 100.0, "BULL")        # a print after the last bar
    assert fresh["bars"] == 0 and fresh["now_pct"] is None
    assert B.since_print(None, ts, 100.0, "BULL") is None
    assert B.since_print(m, ts, None, "BULL") is None


def _daily_bars(closes, start="2026-10-19"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = np.array(closes, float)
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                         "volume": 1e6}, index=idx)


def test_forward_path_counts_days_from_the_signal_session():
    d = _daily_bars([100, 102, 101, 104, 103, 106, 108])
    path = B.forward_path(d, "2026-10-19", 100.0, "BULL")
    assert [r["day"] for r in path] == [0, 1, 2, 3, 4, 5]          # day 0 is the signal's own close
    assert path[0]["pct"] == pytest.approx(0.0)
    assert path[5]["pct"] == pytest.approx(0.06)
    assert path[5]["fav"] == pytest.approx(0.06)
    # a bear reads the same path with the sign flipped
    bear = B.forward_path(d, "2026-10-19", 100.0, "BEAR")
    assert bear[5]["pct"] == pytest.approx(0.06) and bear[5]["fav"] == pytest.approx(-0.06)


def test_forward_path_is_short_until_five_sessions_have_settled():
    d = _daily_bars([100, 102, 101])
    path = B.forward_path(d, "2026-10-19", 100.0, "BULL")
    assert len(path) == 3 and path[-1]["day"] == 2                 # incomplete: a position, not a result
    assert B.forward_path(d, "2026-11-30", 100.0, "BULL") is None  # a signal after the last settled bar
    assert B.forward_path(None, "2026-10-19", 100.0, "BULL") is None
    assert B.forward_path(d, "2026-10-19", None, "BULL") is None


def test_forward_path_measures_from_the_print_spot_not_the_close():
    d = _daily_bars([100, 110])
    path = B.forward_path(d, "2026-10-19", 95.0, "BULL")           # printed at 95, closed 100
    assert path[0]["pct"] == pytest.approx(100 / 95 - 1)
    assert path[1]["pct"] == pytest.approx(110 / 95 - 1)


def test_forward_path_gives_todays_signal_a_provisional_day_zero():
    d = _daily_bars([100, 102])                                   # settled through the 2nd bar only
    live = B.forward_path(d, "2026-11-30", 100.0, "BULL", live=103.0)
    assert len(live) == 1 and live[0]["day"] == 0 and live[0]["provisional"] is True
    assert live[0]["pct"] == pytest.approx(0.03) and live[0]["fav"] == pytest.approx(0.03)
    bear = B.forward_path(d, "2026-11-30", 100.0, "BEAR", live=103.0)
    assert bear[0]["fav"] == pytest.approx(-0.03)
    # no live mark and no settled bar is still nothing to show
    assert B.forward_path(d, "2026-11-30", 100.0, "BULL") is None
    # a settled session ignores the live mark entirely
    settled = B.forward_path(d, "2026-10-19", 100.0, "BULL", live=999.0)
    assert len(settled) == 2 and not settled[0].get("provisional")


# ---------------------------------------------------------------- market type, as an overlay
def test_tharp_block_reports_the_current_band_and_its_run():
    import pandas as pd
    idx = pd.date_range("2026-10-01", periods=6, freq="B")
    lab = pd.DataFrame({
        "market_sqn": [0.2, 0.3, 0.8, 0.9, 1.0, 1.1],
        "atr_pct": [2.0] * 6, "atr_pct_rank": [40.0] * 6,
        "direction": ["sideways", "sideways", "bull", "bull", "bull", "bull"],
        "direction_3": ["sideways", "sideways", "bull", "bull", "bull", "bull"],
        "volatility": ["normal"] * 6, "volatility_2": ["quiet"] * 6,
        "market_type": ["x"] * 6,
        "market_type_6": ["sideways quiet", "sideways quiet", "bull quiet", "bull quiet", "bull quiet", "bull quiet"],
    }, index=idx)
    b = B.tharp_block(lab, sessions=3)
    assert b["type_6"] == "bull quiet" and b["direction_3"] == "bull"
    assert b["run"] == 4                                    # four sessions in the band, including today
    assert len(b["history"]) == 3 and b["history"][-1]["date"] == idx[-1].strftime("%Y-%m-%d")
    assert B.tharp_block(None) is None and B.tharp_block(lab.iloc[:0]) is None


def test_a_same_direction_burst_scores_and_a_sold_one_scores_half():
    nb = {"tech": {}, "vol": {}}
    at = B.nearest_edge(98.1, LEVELS, 2.0, "BULL")
    lone = B.score_print(_row(), nb, at)
    assert lone["parts"]["burst"] == 0.0 and lone["score_burst_why" if False else "burst_why"] == "a lone print"

    # four bought prints inside the window: full agreement, before any premium kicker
    full = B.score_print(_row(cluster={"n": 4, "bought": 4, "premium": 4e6, "span_min": 8}), nb, at)
    assert full["parts"]["burst"] == 1.0

    # three prints but two of them sold: 1 + 0.5 + 0.5 = 2 units of agreement, a third of the way
    mixed = B.score_print(_row(cluster={"n": 3, "bought": 1, "premium": 4.9e6, "span_min": 12}), nb, at)
    assert mixed["parts"]["burst"] == pytest.approx(1 / 3)
    assert "2 sold" in mixed["burst_why"]

    # the premium kicker, and it never runs past 1
    rich = B.score_print(_row(cluster={"n": 3, "bought": 1, "premium": 6e6, "span_min": 12}), nb, at)
    assert rich["parts"]["burst"] == pytest.approx(1 / 3 + 0.25)
    assert B.score_print(_row(cluster={"n": 6, "bought": 6, "premium": 9e6, "span_min": 3}), nb, at)["parts"]["burst"] == 1.0

    # it is a component, not a gate: a burst cannot make a sold print or an edgeless one a play
    assert not B.score_print(_row(side="BID", cluster={"n": 4, "bought": 0, "premium": 9e6, "span_min": 3}), nb, at)["is_play"]


def _two_regime_closes(n_calm=700, n_stress=150, seed=3):
    rng = np.random.default_rng(seed)
    r = np.concatenate([rng.normal(0, 0.010, n_calm), rng.normal(0, 0.035, n_stress), rng.normal(0, 0.010, n_calm)])
    idx = pd.bdate_range("2018-01-02", periods=len(r))
    return pd.Series(100 * np.exp(np.cumsum(r)), index=idx)


def test_hmm_core_recovers_two_vols_with_zero_means():
    close = _two_regime_closes()
    r = np.log(close).diff().dropna().to_numpy()
    pi, A, var, ll = B.H.fit(r, restarts=3, max_iter=200)
    vols = np.sqrt(var)
    assert 0.008 < vols[0] < 0.012 and 0.028 < vols[1] < 0.042      # calm then stress, ordered by variance
    assert A[0, 0] > 0.95 and A[1, 1] > 0.9                           # both states sticky
    one_day, five_day = B.H.horizon_variance(np.array([0.0, 1.0]), A, var, 5)
    assert var[0] < five_day < one_day <= var[1] + 1e-12              # from stress, the mix decays towards calm


def test_hmm_block_forecast_sits_between_the_states_and_is_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "CACHE", tmp_path)
    B._HMM.clear()
    close = _two_regime_closes()
    settled = close.index[-1].strftime("%Y-%m-%d")
    blk = B.hmm_block("TEST", close, settled)
    assert blk and blk["fit_on"] == settled and blk["n"] == len(close) - 1
    assert blk["vol_calm"] < blk["vol5"] < blk["vol_stress"]
    assert blk["state"] == "calm" and blk["p_stress"] < 0.5           # the series ends in the calm regime
    assert 0.12 < blk["vol_calm"] < 0.20 and 0.40 < blk["vol_stress"] < 0.70   # annualised
    assert len(blk["history"]) == B.COUNT_SESSIONS
    on_disk = __import__("json").loads((tmp_path / "TEST.json").read_text())["hmm"]
    assert on_disk["fit_on"] == settled and len(on_disk["params"]["var"]) == 2
    # a second call in the same session is the memory cache, and a new session warm-starts from the file
    assert B.hmm_block("TEST", close, settled) is blk
    nxt = close.index[-1] + pd.offsets.BDay(1)
    close2 = pd.concat([close, pd.Series([close.iloc[-1] * 1.004], index=[nxt])])
    blk2 = B.hmm_block("TEST", close2, nxt.strftime("%Y-%m-%d"))
    assert blk2["fit_on"] == nxt.strftime("%Y-%m-%d") and abs(blk2["vol_calm"] - blk["vol_calm"]) < 0.01


def test_hmm_block_refuses_short_history_and_degrades_without_the_core(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "CACHE", tmp_path)
    B._HMM.clear()
    short = _two_regime_closes(n_calm=100, n_stress=50)
    assert B.hmm_block("SHORT", short, short.index[-1].strftime("%Y-%m-%d")) is None
    assert B.hmm_block("NONE", None, "2026-01-02") is None
    monkeypatch.setattr(B, "H", None)
    assert "error" in B.hmm_block("X", short, "2026-01-02")


def test_hmm_block_fits_after_a_halt_and_refuses_a_flat_tape(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "CACHE", tmp_path)
    B._HMM.clear()
    close = _two_regime_closes()                                    # 1550 sessions
    # two dark years in the middle, then a relisting: the fit must use only the sessions after the gap
    idx = list(close.index[:600]) + list(pd.bdate_range(close.index[600] + pd.Timedelta(days=730), periods=len(close) - 600))
    halted = pd.Series(close.to_numpy(), index=pd.DatetimeIndex(idx))
    blk = B.hmm_block("HALT", halted, halted.index[-1].strftime("%Y-%m-%d"))
    assert blk and blk["n"] == len(close) - 600 - 1 and blk["first"] == halted.index[601].strftime("%Y-%m-%d")   # the first RETURN after the gap
    assert all(np.isfinite(blk[k]) for k in ("p_stress", "vol5", "vol_calm", "vol_stress"))
    flat = pd.Series(100.0, index=pd.bdate_range("2018-01-02", periods=900))   # a dead tape: nothing to fit
    assert B.hmm_block("FLAT", flat, flat.index[-1].strftime("%Y-%m-%d")) is None
