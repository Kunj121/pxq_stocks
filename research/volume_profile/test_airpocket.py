"""Offline checks for the air-pocket backtest on synthetic minute bars."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.volume_profile.airpocket_bt import (
    Params, apply_hedge, composite, daily_pockets, earnings_calendar,
    find_pockets, resample, run, simulate, to_frame,
)

ET = "America/New_York"


def _session(day: str, path: np.ndarray, vol: float = 1000.0) -> pd.DataFrame:
    idx = pd.date_range(f"{day} 09:30", periods=len(path), freq="1min", tz=ET)
    c = np.asarray(path, float)
    o = np.r_[c[0], c[:-1]]
    d = pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.01,
                      "low": np.minimum(o, c) - 0.01, "close": c,
                      "volume": vol, "vwap": (o + c) / 2}, index=idx)
    d["session"] = idx.normalize()
    return d


def _two_shelves(n: int, start: str = "2024-01-02") -> list[pd.DataFrame]:
    """n sessions alternating between a shelf at ~100 and one at ~104."""
    days = pd.bdate_range(start, periods=n)
    rng = np.random.default_rng(0)
    out = []
    for k, day in enumerate(days):
        base = 100.0 if k % 2 == 0 else 104.0
        out.append(_session(str(day.date()), base + rng.uniform(-0.6, 0.6, 390)))
    return out


def _traverse(day: str, a: float = 99.5, b: float = 105.0) -> pd.DataFrame:
    return _session(day, np.linspace(a, b, 390))


P = Params(lookback=10, bin_bp=25, min_width_bp=50, max_hold=1, hedge="none")


def test_pocket_found_between_shelves():
    d = pd.concat(_two_shelves(10))
    w = 0.25
    pk = find_pockets(composite(d, w), w, P)
    assert len(pk) == 1
    lo, hi = pk[0]
    assert 100.5 <= lo <= 101.0 and 103.0 <= hi <= 103.5


def test_trend_tail_is_not_a_pocket():
    # a single shelf with a thin tail on one side has no flank above it
    d = pd.concat([_session(str(x.date()), 100 + np.random.default_rng(1).uniform(-.5, .5, 390))
                   for x in pd.bdate_range("2024-01-02", periods=10)])
    assert find_pockets(composite(d, 0.25), 0.25, P) == []


def test_pockets_use_prior_sessions_only():
    s = _two_shelves(10)
    last = str((s[-1].index[0] + pd.offsets.BDay(1)).date())
    d = pd.concat(s + [_traverse(last)])
    pk = daily_pockets(d, P)
    # the traverse session's own volume must not affect its own pockets
    d2 = pd.concat(s + [_session(last, np.full(390, 102.0), vol=1e7)])
    pk2 = daily_pockets(d2, P)
    a = pk[pk["kind"] == "real"][["lo", "hi"]].to_numpy()
    b = pk2[pk2["kind"] == "real"][["lo", "hi"]].to_numpy()
    assert np.array_equal(a, b)


def test_long_enters_from_below_and_exits_at_far_edge():
    s = _two_shelves(10)
    last = str((s[-1].index[0] + pd.offsets.BDay(1)).date())
    d = pd.concat(s + [_traverse(last)])
    pockets = daily_pockets(d, P)
    trades = to_frame(simulate(resample(d, P.bar), pockets, P, "real"))
    assert len(trades) == 1
    t = trades.iloc[0]
    assert t["side"] == "long" and t["reason"] == "target"
    assert t["lo"] < t["entry"] < t["hi"]
    assert t["exit"] == pytest.approx(t["hi"])
    assert t["gross"] > 0


def test_earnings_blackout_blocks_entries():
    s = _two_shelves(10)
    last = str((s[-1].index[0] + pd.offsets.BDay(1)).date())
    d = pd.concat(s + [_traverse(last)])
    pockets = daily_pockets(d, P)
    sess = pd.Timestamp(last, tz=ET)
    out = simulate(resample(d, P.bar), pockets, P, "real", {sess}, {sess})
    assert out == []


def test_earnings_forces_flat_at_report_close():
    p = Params(lookback=10, bin_bp=25, min_width_bp=50, max_hold=5, hedge="none")
    s = _two_shelves(10)
    d1 = str((s[-1].index[0] + pd.offsets.BDay(1)).date())
    d2 = str((pd.Timestamp(d1) + pd.offsets.BDay(1)).date())
    # enters the pocket and stalls inside it, then the report day comes
    stall = _session(d1, np.r_[np.linspace(99.5, 101.8, 60), np.full(330, 101.8)])
    rep = _session(d2, np.full(390, 101.9))
    d = pd.concat(s + [stall, rep])
    pockets = daily_pockets(d, p)
    rep_s = pd.Timestamp(d2, tz=ET)
    t = to_frame(simulate(resample(d, p.bar), pockets, p, "real", {rep_s}, {rep_s}))
    assert len(t) == 1 and t.iloc[0]["reason"] == "earnings"
    assert t.iloc[0]["exit_time"].normalize() == rep_s


def test_earnings_calendar_maps_report_and_reaction():
    sess = list(pd.bdate_range("2026-10-19", "2026-10-27", tz=ET))
    report, blocked = earnings_calendar("META", sess)
    assert report == {pd.Timestamp("2026-10-21", tz=ET)}
    assert blocked == {pd.Timestamp("2026-10-21", tz=ET), pd.Timestamp("2026-10-22", tz=ET)}


def test_hedge_removes_market_move():
    """Stock = 1.5 x SPY exactly: the hedged return must be ~0 minus costs."""
    days = pd.bdate_range("2024-01-02", periods=80)
    rng = np.random.default_rng(3)
    spy_rets = rng.normal(0, 0.01, len(days))
    spy_px, stk_px = 400 * np.cumprod(1 + spy_rets), 100 * np.cumprod(1 + 1.5 * spy_rets)
    spy = pd.concat([_session(str(x.date()), np.full(390, v)) for x, v in zip(days, spy_px)])
    stk = pd.concat([_session(str(x.date()), np.full(390, v)) for x, v in zip(days, stk_px)])
    e, x = days[70], days[72]
    t = pd.DataFrame([{
        "kind": "real", "side": "long", "session": pd.Timestamp(e, tz=ET),
        "entry_time": pd.Timestamp(f"{e.date()} 09:35", tz=ET),
        "exit_time": pd.Timestamp(f"{x.date()} 15:55", tz=ET), "reason": "time",
        "net": stk_px[72] / stk_px[70] - 1}])
    p = Params(hedge="spy", beta_lookback=60, hedge_cost_bp=0.0)
    h = apply_hedge(t, stk, spy, p)
    assert h["beta"].iloc[0] == pytest.approx(1.5, rel=0.02)
    assert abs(h["net"].iloc[0]) < 0.002


def test_run_end_to_end_reports_placebo():
    s = _two_shelves(10)
    days = pd.bdate_range(s[-1].index[0].date() + pd.offsets.BDay(1), periods=4)
    d = pd.concat(s + [_traverse(str(x.date())) if k % 2 == 0
                       else _traverse(str(x.date()), 105.0, 99.5)
                       for k, x in enumerate(days)])
    res = run(d, Params(lookback=10, bin_bp=25, min_width_bp=50, max_hold=1,
                        side="both", hedge="none", earnings=False))
    assert res["summary"]["real"]["n"] >= 1
    assert "placebo" in res["summary"]


def test_max_width_drops_wide_pockets():
    d = pd.concat(_two_shelves(10))
    w = 0.25
    h = composite(d, w)
    assert len(find_pockets(h, w, P)) == 1
    from dataclasses import replace
    assert find_pockets(h, w, replace(P, max_width_bp=100)) == []


def test_atr_cap_tightens_the_stop():
    from dataclasses import replace
    s = _two_shelves(10)
    last = str((s[-1].index[0] + pd.offsets.BDay(1)).date())
    # enter the pocket, then sag just below its low edge and stay there
    path = np.r_[np.linspace(99.5, 101.5, 40), np.linspace(101.5, 99.9, 40), np.full(310, 99.9)]
    d = pd.concat(s + [_session(last, path)])
    pockets = daily_pockets(d, P)
    bars = resample(d, P.bar)
    loose = to_frame(simulate(bars, pockets, P, "real"))
    tight = to_frame(simulate(bars, pockets, replace(P, stop_atr=0.3), "real"))
    assert loose.iloc[0]["reason"] == "time"          # quarter-width stop never hit
    assert tight.iloc[0]["reason"] == "stop"          # ATR-capped stop is
    assert tight.iloc[0]["stop_dist"] < loose.iloc[0]["stop_dist"]
