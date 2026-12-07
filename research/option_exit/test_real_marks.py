"""Unit checks for the real-mark evaluator — the booking rules, not the data.

    source .venv/bin/activate && python -m pytest research/option_exit/test_real_marks.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_marks as R  # noqa: E402


def _trade_and_path(marks, highs, settle, entry=10.0):
    n = len(marks)
    p = {"mark": np.array(marks, float), "settle": settle, "entry": entry, "sess": np.arange(n)}
    trades = pd.DataFrame({"ticker": ["X"], "direction": ["BULL"], "expiry": ["2026-01-16"]}, index=[0])
    Xm = np.zeros((n, len(R.STATE_COLS)))
    Xm[:, R.CI["ret"]] = np.array(marks) / entry - 1
    Xm[:, R.CI["sess_high_ret"]] = np.array(highs) / entry - 1
    Xm[:, R.CI["dte"]] = np.arange(n, 0, -1) * 5
    Xm[:, R.CI["iv_rel"]] = 0.0
    Xm[:, R.CI["opp_cum"]] = 0
    Xm[:, R.CI["runmax"]] = np.maximum.accumulate(Xm[:, R.CI["ret"]])
    Xm[:, R.CI["dd"]] = Xm[:, R.CI["runmax"]] - Xm[:, R.CI["ret"]]
    prep = {0: (np.arange(n), Xm, R.STATE_COLS)}
    return {0: p}, trades, prep


def test_numpy_bool_is_a_close_exit_not_a_limit_fill():
    # np.bool_(True) is not `True`; the old evaluator booked it as a +100% limit fill
    assert R.norm_answer(np.bool_(True)) is True
    assert R.norm_answer(np.bool_(False)) is False
    assert R.norm_answer(None) is False
    assert R.norm_answer(0.3) == 0.3


def test_close_exit_pays_the_half_spread_and_limit_fill_does_not():
    paths, trades, prep = _trade_and_path(marks=[10, 14, 12], highs=[10, 14, 12], settle=0.0)
    close = R.evaluate(paths, trades, [0], prep, R.tp_close(30), cost=0.02)
    assert close.reason.iloc[0] == "close"
    assert close.ret.iloc[0] == pytest.approx(1.4 * 0.98 - 1)
    limit = R.evaluate(paths, trades, [0], prep, R.tp_limit(30), cost=0.02)
    assert limit.reason.iloc[0] == "limit"
    assert limit.ret.iloc[0] == pytest.approx(0.30)


def test_limit_needs_a_print_through_the_level_not_at_it():
    # high exactly at +30% does not fill; the contract must trade THROUGH the limit
    paths, trades, prep = _trade_and_path(marks=[10, 12, 12], highs=[10, 13.0, 12], settle=0.0)
    r = R.evaluate(paths, trades, [0], prep, R.tp_limit(30))
    assert r.reason.iloc[0] == "expiry"
    paths, trades, prep = _trade_and_path(marks=[10, 12, 12], highs=[10, 13.01, 12], settle=0.0)
    r = R.evaluate(paths, trades, [0], prep, R.tp_limit(30))
    assert r.reason.iloc[0] == "limit" and r.k.iloc[0] == 1


def test_hold_settles_at_intrinsic_with_no_cost():
    paths, trades, prep = _trade_and_path(marks=[10, 20, 30], highs=[10, 20, 30], settle=25.0)
    r = R.evaluate(paths, trades, [0], prep, R.hold())
    assert r.reason.iloc[0] == "expiry" and r.ret.iloc[0] == pytest.approx(1.5)


def test_any_of_takes_the_first_answer_in_order():
    # both a limit fill and a time stop are true at k=1 (dte 200 -> 50 -> 10, stop at 60);
    # whichever is listed first wins
    paths, trades, prep = _trade_and_path(marks=[10, 14, 12], highs=[10, 14, 12], settle=0.0)
    prep[0][1][:, R.CI["dte"]] = [200, 50, 10]
    r = R.evaluate(paths, trades, [0], prep, R.any_of(R.tp_limit(30), R.time_dte(60)))
    assert r.reason.iloc[0] == "limit" and r.k.iloc[0] == 1
    r = R.evaluate(paths, trades, [0], prep, R.any_of(R.time_dte(60), R.tp_limit(30)))
    assert r.reason.iloc[0] == "close" and r.k.iloc[0] == 1


def test_implied_vol_round_trips_black_scholes():
    S, K, tau, sig = 100.0, 100.0, 30 / 365, 0.45
    for is_call in (True, False):
        p = R.bs_vec(S, K, tau, sig, is_call)
        iv = R.implied_vol_vec(np.array([p]), np.array([S]), K, np.array([tau]), is_call)[0]
        assert iv == pytest.approx(sig, abs=1e-6)
    # below intrinsic -> undefined
    assert np.isnan(R.implied_vol_vec(np.array([0.5]), np.array([110.0]), K, np.array([tau]), True)[0])


def test_ffill_carries_the_initial_value_until_the_first_print():
    out = R.ffill(np.array([np.nan, np.nan, 3.0, np.nan, 5.0]), initial=1.0)
    assert out.tolist() == [1.0, 1.0, 3.0, 3.0, 5.0]
