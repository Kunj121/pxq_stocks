"""Event-study tests on synthetic prices, where the right answer is known.

A market model and a placebo null are easy to write and easy to get subtly
wrong -- an off-by-one in the event window, a beta fitted on data the event
already moved, a null that is narrower than the sample it is meant to bound.
These tests plant a known effect and check it comes back, and plant none and
check nothing does.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.bond_offerings import eventstudy as es


def _prices(n: int = 900, beta: float = 1.5, seed: int = 7,
            symbols=("AAA", "BBB")) -> tuple[pd.DataFrame, pd.DatetimeIndex]:
    """Market plus beta-exposed stocks, no abnormal returns anywhere."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2017-01-02", periods=n)
    market = rng.normal(0.0003, 0.01, n)
    frame = pd.DataFrame({"SPY": 100 * np.cumprod(1 + market)}, index=dates)
    for i, symbol in enumerate(symbols):
        own = beta * market + rng.normal(0, 0.008, n)
        frame[symbol] = 50 * np.cumprod(1 + own)
    frame.index.name = "date"
    return frame, dates


def test_market_model_recovers_the_beta_it_was_given():
    frame, _ = _prices(beta=1.5)
    returns = frame.pct_change()
    fit = es.market_model(returns["AAA"], returns["SPY"], loc=700)
    assert fit is not None
    _alpha, beta, sigma = fit
    assert beta == pytest.approx(1.5, abs=0.12)
    assert 0.004 < sigma < 0.013


def test_no_abnormal_return_where_none_was_planted():
    frame, dates = _prices()
    events = pd.DataFrame({"symbol": ["AAA", "BBB"] * 20,
                           "event_date": list(dates[400:440])})
    scored = es.run(events, frame)
    assert scored["fit"].all()
    # 40 draws of noise: the mean three-day CAR should sit near zero.
    assert abs(scored["car_ann"].mean()) < 0.004


def test_a_planted_drop_comes_back_at_the_size_it_was_planted():
    frame, dates = _prices()
    returns = frame.pct_change()
    shock_day = 500
    returns.iloc[shock_day, returns.columns.get_loc("AAA")] -= 0.05
    rebuilt = 50 * (1 + returns["AAA"].fillna(0)).cumprod()
    frame = frame.assign(AAA=rebuilt)
    events = pd.DataFrame({"symbol": ["AAA"], "event_date": [dates[shock_day]]})
    scored = es.run(events, frame)
    assert scored["car_day0"].iloc[0] == pytest.approx(-0.05, abs=0.01)
    assert scored["car_ann"].iloc[0] == pytest.approx(-0.05, abs=0.015)
    # A window that ends before the shock must not see it. The bound is on the
    # standardised return, not the raw one: four days of this stock's noise sum
    # to about 1.6%, so a raw threshold tight enough to be meaningful would fail
    # on an ordinary draw.
    assert abs(scored["scar_pre"].iloc[0]) < 3.0
    assert abs(scored["scar_day0"].iloc[0]) > 4.0


def test_estimation_window_ends_before_the_event():
    # A shock inside what would be the estimation window must not change the
    # fitted beta used for the event, or the event's own move gets absorbed.
    assert es.EST_END < 0
    assert es.EST_START < es.EST_END
    frame, dates = _prices()
    returns = frame.pct_change()
    clean = es.market_model(returns["AAA"], returns["SPY"], loc=600)
    returns.iloc[600, returns.columns.get_loc("AAA")] -= 0.25
    dirty = es.market_model(returns["AAA"], returns["SPY"], loc=600)
    assert clean is not None and dirty is not None
    assert clean[1] == pytest.approx(dirty[1], abs=1e-9)


def test_event_on_a_non_session_rolls_to_the_next_session():
    frame, dates = _prices()
    # dates are business days; a Saturday must land on the following Monday.
    saturday = dates[500] + pd.Timedelta(days=1) if dates[500].weekday() == 4 \
        else pd.Timestamp("2018-06-02")
    events = pd.DataFrame({"symbol": ["AAA"], "event_date": [saturday]})
    scored = es.run(events, frame)
    assert scored["event_loc_date"].iloc[0] >= saturday


def test_unknown_symbol_is_recorded_as_unfitted_not_dropped():
    frame, dates = _prices()
    events = pd.DataFrame({"symbol": ["AAA", "NOPE"], "event_date": [dates[500]] * 2})
    scored = es.run(events, frame)
    assert len(scored) == 2
    assert scored["fit"].tolist() == [True, False]


def test_event_too_early_for_an_estimation_window_is_not_fitted():
    frame, dates = _prices()
    events = pd.DataFrame({"symbol": ["AAA"], "event_date": [dates[10]]})
    assert not es.run(events, frame)["fit"].iloc[0]


def test_placebo_dates_avoid_the_real_events():
    frame, dates = _prices(n=1500)
    events = pd.DataFrame({"symbol": ["AAA"], "event_date": [dates[800]]})
    samples = es.placebo_dates(events, frame, draws=300)
    assert len(samples) == 300
    gaps = np.abs(dates.searchsorted(pd.DatetimeIndex(samples["event_date"])) - 800)
    assert gaps.min() > es.PLACEBO_EXCLUSION


def test_placebo_draws_keep_the_issuer_mix():
    frame, dates = _prices(n=1500)
    events = pd.DataFrame({"symbol": ["AAA", "AAA", "BBB"],
                           "event_date": [dates[700], dates[900], dates[800]]})
    samples = es.placebo_dates(events, frame, draws=50)
    counts = samples[samples["draw"] == 0]["symbol"].value_counts()
    assert counts["AAA"] == 2 and counts["BBB"] == 1


def test_placebo_null_brackets_a_sample_with_no_effect():
    frame, dates = _prices(n=1400)
    events = pd.DataFrame({"symbol": ["AAA"] * 10,
                           "event_date": list(dates[600:700:10])})
    scored = es.run(events, frame)
    null = es.placebo_null(events, frame, draws=120)
    summary = es.summarise(scored, null)
    row = summary.set_index("window").loc["ann"]
    # Nothing was planted, so the observed mean must not clear its own null.
    assert row["p_placebo"] > 0.05


def test_summarise_reports_every_window_and_its_span():
    frame, dates = _prices()
    events = pd.DataFrame({"symbol": ["AAA"] * 5, "event_date": list(dates[500:505])})
    summary = es.summarise(es.run(events, frame))
    assert set(summary["window"]) == set(es.WINDOWS)
    assert summary.set_index("window").loc["ann", "days"] == "-1..1"
    assert (summary["n"] == 5).all()


def test_local_placebo_draws_stay_near_the_event_they_replace():
    frame, dates = _prices(n=1500)
    events = pd.DataFrame({"symbol": ["AAA"], "event_date": [dates[800]]})
    samples = es.placebo_dates(events, frame, draws=200, local_sessions=90)
    locs = dates.searchsorted(pd.DatetimeIndex(samples["event_date"]))
    gaps = np.abs(locs - 800)
    assert gaps.max() <= 90
    # Still clear of the event itself.
    assert gaps.min() > es.PLACEBO_EXCLUSION


def test_global_placebo_ranges_over_the_whole_history():
    frame, dates = _prices(n=1500)
    events = pd.DataFrame({"symbol": ["AAA"], "event_date": [dates[800]]})
    samples = es.placebo_dates(events, frame, draws=300)
    locs = dates.searchsorted(pd.DatetimeIndex(samples["event_date"]))
    # Without a locality constraint the draws must reach far from the event.
    assert np.abs(locs - 800).max() > 300


def test_a_local_placebo_absorbs_a_regime_a_global_one_would_not():
    # A stock that drifts down for a year, with events inside that year. A
    # global null calls the events abnormal; a local null does not, because the
    # drift is in the neighbours too. This is the distinction the 2025-26
    # technology deals turn on.
    rng = np.random.default_rng(3)
    n = 1500
    dates = pd.bdate_range("2017-01-02", periods=n)
    market = rng.normal(0.0003, 0.009, n)
    own = market + rng.normal(0, 0.007, n)
    own[1000:1250] -= 0.0025          # a bad stretch, nothing to do with events
    frame = pd.DataFrame({"SPY": 100 * np.cumprod(1 + market),
                          "AAA": 50 * np.cumprod(1 + own)}, index=dates)
    events = pd.DataFrame({"symbol": ["AAA"] * 8,
                           "event_date": list(dates[1020:1220:25])})
    scored = es.run(events, frame)
    glob = es.summarise(scored, es.placebo_null(events, frame, draws=400))
    local = es.summarise(scored, es.placebo_null(events, frame, draws=400,
                                                 local_sessions=120))
    p_global = glob.set_index("window").loc["ann", "p_placebo"]
    p_local = local.set_index("window").loc["ann", "p_placebo"]
    assert p_local > p_global
