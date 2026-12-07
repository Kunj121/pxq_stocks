"""Tests for the dislocation model.

The ones that matter are the causality tests. Everything this module claims
rests on betas fitted strictly before the day they attribute and on a z-score
whose scale does not include the day being scored; both are easy to break with
an off-by-one in a rolling window and neither shows up as an error — it shows up
as an edge.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from . import base_rates as B, panel as P


@pytest.fixture
def synthetic() -> dict:
    """A name built to known betas: y = 0.0002 + 1.5*mkt + 0.8*sec_resid + e."""
    rng = np.random.default_rng(0)
    n = 900
    mkt = rng.normal(0, 0.01, n)
    sec = 1.1 * mkt + rng.normal(0, 0.008, n)
    noise = rng.normal(0, 0.006, n)
    y = 0.0002 + 1.5 * mkt + 0.8 * (sec - 1.1 * mkt) + noise
    return {"y": y, "mkt": mkt, "sec": sec}


# -- rolling machinery ------------------------------------------------------- #

def test_rolling_sums_window_ends_one_before():
    a = np.arange(10.0)
    out = P._rolling_sums(a, 3)
    assert np.isnan(out[:3]).all()
    # At t=3 the window is indices 0,1,2.
    assert out[3] == pytest.approx(0 + 1 + 2)
    assert out[9] == pytest.approx(6 + 7 + 8)


def test_attribute_recovers_known_betas(synthetic):
    fit = P.attribute(synthetic["y"], synthetic["mkt"], synthetic["sec"], w=500)
    # `beta_market` is the total market effect, b1 + b2*gamma, which for the
    # generating process is 1.5 - 0.8*1.1 + 0.8*1.1 = 1.5.
    assert fit["beta_market"][-1] == pytest.approx(1.5, abs=0.08)
    assert fit["beta_sector"][-1] == pytest.approx(0.8, abs=0.08)
    assert fit["gamma"][-1] == pytest.approx(1.1, abs=0.08)


def test_decomposition_reconciles(synthetic):
    fit = P.attribute(synthetic["y"], synthetic["mkt"], synthetic["sec"], w=200)
    rebuilt = (fit["alpha"] + fit["market_part"] + fit["sector_part"]
               + fit["resid"])
    ok = np.isfinite(rebuilt)
    assert ok.sum() > 500
    assert np.abs(rebuilt[ok] - synthetic["y"][ok]).max() < 1e-12


def test_betas_do_not_see_the_day_they_attribute(synthetic):
    """Perturbing day t must not move day t's beta — only later days'."""
    t = 700
    base = P.attribute(synthetic["y"], synthetic["mkt"], synthetic["sec"], w=120)
    shocked = synthetic["y"].copy()
    shocked[t] -= 0.25                      # a 25% own-news gap down
    after = P.attribute(shocked, synthetic["mkt"], synthetic["sec"], w=120)

    assert after["beta_market"][t] == pytest.approx(base["beta_market"][t])
    assert after["resid_sd"][t] == pytest.approx(base["resid_sd"][t])
    # The shock lands in that day's residual, essentially undamped.
    assert after["resid"][t] - base["resid"][t] == pytest.approx(-0.25, abs=1e-9)
    # And it does move the next day's fit, which is what makes the test sharp.
    assert after["beta_market"][t + 1] != pytest.approx(base["beta_market"][t + 1])


def test_z_scale_excludes_the_scored_day():
    """A spike on day t must not widen its own denominator."""
    rng = np.random.default_rng(1)
    cum = rng.normal(0, 1.0, 600)
    t = 500
    spiked = cum.copy()
    spiked[t] = -40.0
    z_base = P._z(cum, 20)
    z_spike = P._z(spiked, 20)
    # Same scale on day t, so the z moves in full proportion to the spike.
    assert z_spike[t] / spiked[t] == pytest.approx(z_base[t] / cum[t])
    # The following day's scale does widen.
    assert abs(z_spike[t + 1]) < abs(z_base[t + 1]) * 1.01


# -- statistics -------------------------------------------------------------- #

def test_newey_west_matches_plain_se_at_zero_lag():
    rng = np.random.default_rng(2)
    x = pd.Series(rng.normal(0.1, 1.0, 400))
    mu, se, t = B.newey_west_mean(x, lag=0)
    assert t == 400
    assert mu == pytest.approx(x.mean())
    assert se == pytest.approx(x.std(ddof=0) / np.sqrt(400), rel=1e-9)


def test_newey_west_widens_on_positively_autocorrelated_series():
    """Overlapping horizons inflate a naive SE; the correction must undo it."""
    rng = np.random.default_rng(3)
    e = rng.normal(0, 1, 2000)
    x = pd.Series(np.convolve(e, np.ones(5) / 5, mode="same"))   # 5-day overlap
    _, se0, _ = B.newey_west_mean(x, lag=0)
    _, se4, _ = B.newey_west_mean(x, lag=4)
    assert se4 > se0 * 1.5


def test_newey_west_refuses_a_short_series():
    _, se, n = B.newey_west_mean(pd.Series([0.1] * 10), lag=4)
    assert n == 10 and np.isnan(se)


def test_excess_is_cross_sectionally_neutral():
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2020-01-02"] * 3 + ["2020-01-03"] * 3),
        "fwd5": [1.0, 2.0, 6.0, -4.0, 0.0, 1.0],
    })
    ex = B._excess(frame, "fwd5")
    assert frame.assign(ex=ex).groupby("date").ex.sum().abs().max() < 1e-12


def test_table_clusters_by_date_not_by_row():
    """The reported `days` must be the date count, which is what sets the SE."""
    rng = np.random.default_rng(4)
    dates = pd.to_datetime("2020-01-01") + pd.to_timedelta(
        np.repeat(np.arange(200), 50), unit="D")
    frame = pd.DataFrame({"date": dates,
                          "fwd1_5": rng.normal(0, 1, len(dates))})
    frame["fwd1_5"] += frame.groupby("date").fwd1_5.transform("mean") * 0
    group = pd.Series(["all"] * len(frame))
    out = B.table(frame, group, h=5, entry="t1", benchmark="raw")
    assert out.n.iloc[0] == 10_000
    assert out.days.iloc[0] == 200


def test_z_bins_and_labels_line_up():
    assert len(B.Z_BINS) == len(B.Z_LABELS) + 1
    assert np.all(np.diff(B.Z_BINS) > 0)
    # The digitize used by `live.quote` must map a value into the right label.
    # Boundaries included: `pandas.cut` is right-closed, so -3.0 belongs to the
    # bucket below it, and `live.quote`'s digitize must agree or the report
    # quotes a neighbouring row.
    for value, want in [(-5.0, "< -3"), (-3.0, "< -3"), (-2.5, "-3 to -2"),
                        (-2.0, "-3 to -2"), (0.0, "-0.5 to 0.5"),
                        (3.0, "2 to 3"), (4.0, "> 3")]:
        idx = int(np.digitize([value], B.Z_BINS[1:-1], right=True)[0])
        assert B.Z_LABELS[idx] == want, value
        # And it must agree with the bucketer the grid was built with.
        assert str(pd.cut([value], bins=B.Z_BINS, labels=B.Z_LABELS)[0]) == want


def test_sector_etf_map_covers_every_gics_sector():
    _, sector = P.membership()
    missing = set(sector.unique()) - set(P.SECTOR_ETF)
    assert not missing, f"unmapped GICS sectors: {missing}"


def test_total_market_beta_equals_the_univariate_beta(synthetic):
    """`beta_market` must be the plain one-factor beta, not the partial b1.

    The orthogonal regrouping claims the market term is the *total* market
    effect. That is only true if `b1 + b2*gamma` equals `cov(y,m)/var(m)` — the
    sector residual has to be exactly orthogonal to the market inside the
    window. If it holds, a reader can take `beta_market` as the hedge ratio;
    if it drifts, the market and sector terms are not separately readable and
    the whole decomposition stops meaning what the docstring says.
    """
    y, m, s = synthetic["y"], synthetic["mkt"], synthetic["sec"]
    w = 120
    fit = P.attribute(y, m, s, w=w)
    for t in (300, 500, 899):
        est_y, est_m = y[t - w:t], m[t - w:t]
        uni = np.cov(est_y, est_m, ddof=1)[0, 1] / np.var(est_m, ddof=1)
        assert fit["beta_market"][t] == pytest.approx(uni, rel=1e-10)


def test_screen_sides_select_opposite_tails():
    frame = pd.DataFrame({
        "symbol": ["DN", "UP", "FLAT"], "sector": ["Energy"] * 3,
        "close": [10.0] * 3, "cum_r20": [-20.0, 20.0, 0.0],
        "cum_idio20": [-15.0, 15.0, 0.0], "z_idio20": [-2.5, 2.5, 0.0],
        "z_tot20": [-2.0, 2.0, 0.0], "idio_share20": [0.7, 0.7, 0.0],
        "beta_market": [1.0] * 3, "r2": [0.4] * 3,
    })
    from . import screen
    assert list(screen.rank(frame, side="down").symbol) == ["DN"]
    assert list(screen.rank(frame, side="up").symbol) == ["UP"]


# -- universe ---------------------------------------------------------------- #

def test_restrict_drops_financials_and_keeps_exactly_top_n():
    dates = pd.to_datetime(["2020-01-02", "2020-01-03"])
    frame = pd.DataFrame({
        "date": list(dates) * 4,
        "symbol": ["BIG", "BIG", "MID", "MID", "SMALL", "SMALL", "BANK", "BANK"],
        "sector": (["Information Technology"] * 6) + ["Financials"] * 2,
        "market_cap": [9e11, 9e11, 5e11, 5e11, 1e10, 1e10, 8e11, 8e11],
    })
    out = B.restrict(frame)
    assert set(out.symbol) == {"BIG", "MID", "SMALL"}, "Financials must be dropped"

    top2 = B.restrict(frame, top_n=2)
    # The bank is the second largest by cap but must not consume a slot: the
    # ranking is taken *after* the sector drop, so top_n is always top_n names.
    assert set(top2.symbol) == {"BIG", "MID"}
    assert (top2.groupby("date").size() == 2).all()


def test_restrict_does_not_rank_a_missing_market_cap():
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2020-01-02"] * 3),
        "symbol": ["A", "B", "C"], "sector": ["Industrials"] * 3,
        "market_cap": [5e11, np.nan, 1e11],
    })
    out = B.restrict(frame, top_n=2)
    assert set(out.symbol) == {"A", "C"}


def test_sp500_members_is_the_index_not_the_broad_universe():
    members = P.sp500_members()
    assert 480 <= len(members) <= 520, len(members)
    # The `is_member` screen costs index names to filer-matching artefacts; the
    # S&P 500 universe must not inherit that.
    keep, sector = P.sp500_universe()
    assert {"META", "CMCSA", "EL", "SPG"} <= set(sector.index)
