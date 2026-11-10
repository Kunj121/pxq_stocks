"""Tests for the Tharp market-type classifier.

The claims worth guarding are the two that would silently invalidate every
number in ``THARP.md``: that no label peeks at a future bar, and that the
forward-return machinery really starts at the *next* close.  The band edges are
tested too, because the whole method is band edges.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.tharp_regime import evaluate as ev
from research.tharp_regime.tharp import (
    SQN_BANDS,
    TharpConfig,
    _band,
    atr_percent,
    classify,
    market_sqn,
    trailing_percentile,
    true_range,
)


@pytest.fixture
def bars() -> pd.DataFrame:
    """A deterministic random walk long enough to clear every warmup."""
    rng = np.random.default_rng(7)
    n = 1200
    index = pd.bdate_range("2016-01-04", periods=n, name="date")
    close = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n))), index=index)
    span = close * rng.uniform(0.004, 0.02, n)
    return pd.DataFrame(
        {
            "open": close.shift(1).fillna(close.iloc[0]),
            "high": close + span / 2,
            "low": close - span / 2,
            "close": close,
            "volume": 1e6,
        }
    )


def test_market_sqn_is_ten_times_the_window_sharpe(bars):
    sqn = market_sqn(bars["close"], window=100, cap=100)
    returns = bars["close"].pct_change()
    tail = returns.iloc[-100:]
    expected = 10.0 * tail.mean() / tail.std(ddof=1)
    assert sqn.iloc[-1] == pytest.approx(expected)


def test_sqn_cap_limits_the_sqrt_term(bars):
    """A 200-day window with a 100-day cap keeps the sqrt(100) = 10 multiplier."""
    uncapped = market_sqn(bars["close"], window=200, cap=200).iloc[-1]
    capped = market_sqn(bars["close"], window=200, cap=100).iloc[-1]
    assert capped == pytest.approx(uncapped * 10.0 / np.sqrt(200))


def test_true_range_includes_the_overnight_gap():
    frame = pd.DataFrame(
        {"high": [10.0, 12.0], "low": [9.0, 11.5], "close": [9.5, 11.8]},
        index=pd.to_datetime(["2020-01-02", "2020-01-03"]),
    )
    tr = true_range(frame["high"], frame["low"], frame["close"])
    # Day 2's own range is 0.5, but it gapped from a 9.5 close to a 12.0 high.
    assert tr.iloc[1] == pytest.approx(12.0 - 9.5)


def test_atr_percent_scales_with_price_not_level(bars):
    """Doubling every price leaves the ATR *percent* unchanged."""
    doubled = bars[["high", "low", "close"]] * 2.0
    a = atr_percent(bars["high"], bars["low"], bars["close"])
    b = atr_percent(doubled["high"], doubled["low"], doubled["close"])
    pd.testing.assert_series_equal(a.dropna(), b.dropna())


def test_trailing_percentile_never_sees_the_future(bars):
    """Rewriting the tail must not move an earlier day's rank."""
    pct = atr_percent(bars["high"], bars["low"], bars["close"])
    full = trailing_percentile(pct, lookback=756, min_history=500)
    mangled = pct.copy()
    mangled.iloc[-50:] = mangled.iloc[-50:] * 10.0
    after = trailing_percentile(mangled, lookback=756, min_history=500)
    pd.testing.assert_series_equal(full.iloc[:-50], after.iloc[:-50])


def test_trailing_percentile_rank_is_a_percentile(bars):
    pct = atr_percent(bars["high"], bars["low"], bars["close"])
    rank = trailing_percentile(pct, lookback=756, min_history=500).dropna()
    assert rank.between(0.0, 100.0).all()
    assert len(rank) > 0


def test_band_edge_reads_upward():
    """Tharp's '0.70 and above is a bull market' -- the edge belongs to bull."""
    values = pd.Series([-1.47, -1.46, -0.70, 0.0, 0.70, 1.47], index=range(6))
    bands = _band(values, (-1.47, -0.70, 0.70, 1.47), SQN_BANDS).astype(str)
    assert bands.tolist() == [
        "bear",
        "bear",
        "sideways",
        "sideways",
        "bull",
        "strong bull",
    ]


def test_band_rejects_a_mismatched_name_count():
    with pytest.raises(ValueError, match="edges need"):
        _band(pd.Series([0.0]), (0.0, 1.0), ("a", "b"))


def test_classify_labels_are_knowable_at_the_close(bars):
    """Truncating the data must not change any surviving label.

    This is the causality claim for the whole module: if a label on day *t*
    changed when days after *t* were removed, it had been using them.
    """
    full = classify(bars)
    cut = classify(bars.iloc[:-100])
    common = full.index.intersection(cut.index)
    assert len(common) > 100
    for column in ("market_sqn", "atr_pct", "atr_pct_rank", "market_type"):
        pd.testing.assert_series_equal(
            full.loc[common, column], cut.loc[common, column], check_names=False
        )


def test_classify_emits_no_missing_labels(bars):
    labels = classify(bars)
    assert not labels[["market_sqn", "atr_pct", "atr_pct_rank"]].isna().any().any()
    assert labels["direction"].notna().all()
    assert labels["volatility"].notna().all()
    assert labels["market_type_6"].str.count(" ").eq(1).all()


def test_config_edges_change_the_shares(bars):
    """Widening the sideways band must shrink the directional shares."""
    tight = classify(bars, TharpConfig(sqn_edges=(-0.3, -0.1, 0.1, 0.3)))
    wide = classify(bars, TharpConfig(sqn_edges=(-3.0, -2.0, 2.0, 3.0)))
    assert (tight["direction_3"].astype(str) == "sideways").mean() < (
        wide["direction_3"].astype(str) == "sideways"
    ).mean()


def test_forward_return_starts_at_the_next_close():
    close = pd.Series(
        [100.0, 110.0, 121.0, 133.1],
        index=pd.bdate_range("2020-01-01", periods=4),
    )
    fwd = ev.forward_return(close, horizon=1)
    # Labelled on day 0: enter at day 1's close (110), exit at day 2's (121).
    assert fwd.iloc[0] == pytest.approx(121.0 / 110.0 - 1.0)
    assert np.isnan(fwd.iloc[-1])


def test_forward_vol_window_is_the_days_after_the_entry():
    """One nonzero return, at day 20.  Only the anchors whose window covers it
    may report any volatility, and that window is t+2 .. t+1+horizon."""
    n, spike, horizon = 40, 20, 5
    returns = pd.Series(0.0, index=pd.bdate_range("2020-01-01", periods=n))
    returns.iloc[spike] = 0.05
    close = 100.0 * (1.0 + returns).cumprod()
    out = ev.forward_vol(close, horizon=horizon)

    nonzero = out[out.fillna(0.0) > 0].index
    expected = out.index[spike - horizon - 1 : spike - 1]
    assert list(nonzero) == list(expected)


def test_overlay_exposure_is_lagged(bars):
    labels = classify(bars)
    result = ev.overlay(labels, {"bull"})
    signal = labels["direction_3"].astype(str).isin({"bull"}).astype(float)
    pd.testing.assert_series_equal(
        result["exposure"], signal.shift(1).fillna(0.0), check_names=False
    )
    assert result["exposure"].iloc[0] == 0.0


def test_overlay_charges_for_turnover(bars):
    labels = classify(bars)
    free = ev.overlay(labels, {"bull"}, cost_bps=0.0)
    costly = ev.overlay(labels, {"bull"}, cost_bps=50.0)
    assert costly["strategy_equity"].iloc[-1] < free["strategy_equity"].iloc[-1]


def test_placebo_null_is_centred_on_zero(bars):
    """Rotation must destroy the alignment, not introduce a drift."""
    labels = classify(bars)
    result = ev.placebo_gap(labels, "direction_3", "bull", "sideways", horizon=20, draws=400)
    assert abs(result["null_mean"]) < 0.5 * result["null_sd"]
    assert 0.0 <= result["p_two_sided"] <= 1.0


def test_placebo_returns_nan_when_a_state_is_too_rare(bars):
    labels = classify(bars)
    result = ev.placebo_gap(labels, "direction_3", "bull", "not a state", horizon=20, draws=100)
    assert np.isnan(result["p_two_sided"])


def test_hac_gap_recovers_a_planted_difference():
    rng = np.random.default_rng(3)
    n = 2000
    index = pd.bdate_range("2015-01-01", periods=n)
    mask = pd.Series(rng.random(n) < 0.3, index=index)
    values = pd.Series(rng.normal(0.0, 0.01, n), index=index) + mask * 0.02
    gap, t_stat = ev.hac_gap(values, mask, lag=1)
    assert gap == pytest.approx(0.02, abs=0.002)
    assert t_stat > 10.0


def test_episode_summary_counts_runs():
    labels = pd.Series(
        ["bull", "bull", "bear", "bull", "bull", "bull"],
        index=pd.bdate_range("2020-01-01", periods=6),
    )
    summary = ev.episode_summary(labels).set_index("state")
    assert summary.loc["bull", "episodes"] == 2
    assert summary.loc["bear", "episodes"] == 1
    assert summary.loc["bull", "max_days"] == 3


def test_transition_matrix_rows_sum_to_one(bars):
    labels = classify(bars)
    table = ev.transition_matrix(labels["market_type_6"])
    assert np.allclose(table.sum(axis=1), 1.0)
