"""Composite, weights, backtest arithmetic and the macro split, on synthetic data."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.fundamental_ls import macro as M
from research.fundamental_ls import strategy as S


def _frame(n_months=30, n_names=600, seed=3):
    rng = np.random.default_rng(seed)
    months = pd.bdate_range("2016-01-01", periods=n_months * 22)[21::22][:n_months]
    rows = []
    for i, m in enumerate(months):
        true = rng.normal(0, 1, n_names)
        ret = 0.02 * true + rng.normal(0, 0.06, n_names)
        if i == n_months - 1:
            ret = np.full(n_names, np.nan)            # last month: no forward return yet
        mcap = rng.lognormal(21, 1.2, n_names)
        rows.append(pd.DataFrame({
            "month_end": m, "symbol": [f"S{k}" for k in range(n_names)],
            "gics_sector": rng.choice(["A", "B", "C"], n_names), "market_cap": mcap,
            "ret_fwd": ret, "roa": true + rng.normal(0, 0.5, n_names),
            "ebit_to_ev": true + rng.normal(0, 0.5, n_names),
            "shareholder_yield": true + rng.normal(0, 0.7, n_names),
            "earnings_growth": true + rng.normal(0, 1.0, n_names),
            "earnings_yield": true + rng.normal(0, 0.5, n_names),
            "size": -np.log(mcap), "momentum_12_1": rng.normal(0, 1, n_names),
            "gics_source": rng.choice(["ssga", "sic4", "sic2"], n_names), "filed_lag_days": 40,
            "symbol_reused": False,
        }))
    return pd.concat(rows).set_index(["month_end", "symbol"]).sort_index()


def test_composite_is_a_percentile_rank_needing_enough_components():
    f = _frame(n_months=3)
    cfg = S.Config()
    score = S.composite(f, cfg)
    assert score.max() <= 1.0 and score.min() > 0
    f2 = f.copy()
    f2.loc[f2.index[0], ["roa", "ebit_to_ev"]] = np.nan          # only 2 of 4 left
    assert np.isnan(S.composite(f2, cfg).iloc[0])


def test_legs_are_dollar_neutral_and_the_floor_holds():
    f = _frame(n_months=3)
    cfg = S.Config()
    w = S.leg_weights(f, S.composite(f, cfg), cfg)
    months = w.index.get_level_values("month_end")
    for m, g in w.groupby(months):
        assert g[g > 0].sum() == pytest.approx(1.0) and g[g < 0].sum() == pytest.approx(-1.0)
    shorts = f.loc[w[w < 0].index]
    assert (shorts["earnings_yield"] >= 0).all()
    mcap_rank = f["market_cap"].groupby(months).rank(pct=True)
    assert (mcap_rank.loc[shorts.index] >= 0.2).all()
    # cap-capped: no single name above the equal-weight-of-top-20% ceiling by much
    long_w = w[w > 0]
    assert long_w.max() < 0.1


def test_weighting_variants_and_tilt():
    f = _frame(n_months=2)
    cfg = S.Config(weighting="ew")
    w = S.leg_weights(f, S.composite(f, cfg), cfg)
    first = w[w.index.get_level_values("month_end") == w.index.get_level_values("month_end")[0]]
    longs = first[first > 0]
    assert longs.nunique() == 1                                      # equal weights
    cfg2 = S.Config(weighting="ew", tilt_extreme=2.0)
    w2 = S.leg_weights(f, S.composite(f, cfg2), cfg2)
    longs2 = w2[(w2 > 0) & (w2.index.get_level_values("month_end") == first.index.get_level_values("month_end")[0])]
    assert longs2.nunique() == 2 and longs2.max() == pytest.approx(2 * longs2.min())


def test_backtest_arithmetic_costs_and_last_month():
    f = _frame(n_months=6)
    cfg = S.Config(cost_bps=10.0, borrow_annual=0.012)
    w = S.leg_weights(f, S.composite(f, cfg), cfg)
    bt = S.backtest(f, w, cfg)
    assert len(bt) == 5                                              # the last month has no return
    assert bt.iloc[0]["turnover"] == pytest.approx(2.0)              # from cash into two legs
    assert bt.iloc[0]["borrow"] == pytest.approx(0.001)
    assert (bt["net"] == bt["gross"] - bt["cost"] - bt["borrow"]).all()
    assert bt["gross"].mean() > 0.01                                 # the synthetic signal is real
    assert bt["long_median"].notna().all()


def test_stats_and_benchmark_regression():
    r = pd.Series(np.r_[0.01, 0.02, -0.01, 0.03, 0.0, 0.01, 0.02, -0.02], index=pd.bdate_range("2020-01-31", periods=8, freq="BME"))
    b = pd.Series(np.r_[0.02, 0.01, -0.03, 0.02, 0.01, 0.0, 0.03, -0.01], index=r.index)
    st = S.stats(r, b, turnover=pd.Series(0.5, index=r.index))
    assert st["months"] == 8 and st["ann_return"] == pytest.approx(r.mean() * 12)
    assert "beta" in st and st["avg_turnover"] == 0.5 and st["max_drawdown"] <= 0


def test_conditional_split():
    idx = pd.bdate_range("2016-01-31", periods=24, freq="BME")
    rng = np.random.default_rng(1)
    state = pd.Series(rng.integers(0, 2, 24).astype(bool), index=idx)
    ret = pd.DataFrame({"x": np.where(state, 0.02, -0.01) + rng.normal(0, 0.005, 24)}, index=idx)
    macro = pd.DataFrame({"rates_rising": state}, index=idx)
    out = M.conditional(ret, macro, flags=("rates_rising",))
    assert len(out) == 1 and out.iloc[0]["diff_ann"] > 0.2 and out.iloc[0]["diff_t"] > 3


def test_quarterly_hold_keeps_the_book_on_off_months():
    f = _frame(n_months=8)
    cfg = S.Config(hold_months=3)
    w = S.leg_weights(f, S.composite(f, cfg), cfg)
    bt = S.backtest(f, w, cfg)
    assert bt.iloc[0]["turnover"] == pytest.approx(2.0)
    assert bt.iloc[1]["turnover"] == pytest.approx(0.0) and bt.iloc[2]["turnover"] == pytest.approx(0.0)
    assert bt.iloc[3]["turnover"] > 0.0                              # rebalanced again
    assert bt.iloc[1]["n_long"] == bt.iloc[0]["n_long"]


def test_rank_weighting_uses_the_whole_cross_section_with_the_floor():
    f = _frame(n_months=2)
    cfg = S.Config(weighting="rank")
    w = S.leg_weights(f, S.composite(f, cfg), cfg)
    first = w[w.index.get_level_values("month_end") == w.index.get_level_values("month_end")[0]]
    assert (first > 0).sum() > 100 and (first < 0).sum() > 50          # far more than a decile each side
    assert first[first > 0].sum() == pytest.approx(1.0) and first[first < 0].sum() == pytest.approx(-1.0)
    shorts = f.loc[first[first < 0].index]
    assert (shorts["earnings_yield"] >= 0).all()


def _guidance_frame(n_months=24, n_names=600, seed=5):
    """Panel where names guided above consensus really do outperform."""
    rng = np.random.default_rng(seed)
    months = pd.bdate_range("2017-01-01", periods=n_months * 22)[21::22][:n_months]
    rows = []
    for i, m in enumerate(months):
        sig = rng.choice([1.0, -1.0, np.nan], n_names, p=[0.17, 0.16, 0.67])
        edge = np.nan_to_num(sig) * 0.01
        ret = edge + rng.normal(0, 0.06, n_names)
        if i == n_months - 1:
            ret = np.full(n_names, np.nan)
        rows.append(pd.DataFrame({
            "month_end": m, "symbol": [f"S{k}" for k in range(n_names)], "ret_fwd": ret,
            "market_cap": rng.lognormal(21, 1.2, n_names), "gics_sector": "A",
            "guidance_vs_consensus": sig, "days_since": rng.integers(1, 92, n_names).astype(float),
        }))
    return pd.concat(rows).set_index(["month_end", "symbol"]).sort_index()


def test_sleeve_default_is_every_covered_name():
    """The size rule and the short lookback both cost money in portfolio form,
    so the defaults are every covered name and a quarter's lookback."""
    cfg = S.SleeveConfig()
    assert cfg.size_terciles is False and cfg.lookback_days == 92


def test_sleeve_is_dollar_neutral_and_only_holds_covered_names():
    f = _guidance_frame()
    cfg = S.SleeveConfig()
    w = S.sleeve_weights(f, cfg)
    held = w[w != 0]
    for m, g in held.groupby(held.index.get_level_values("month_end")):
        assert g[g > 0].sum() == pytest.approx(1.0) and g[g < 0].sum() == pytest.approx(-1.0)
    held = f.loc[w[w != 0].index]
    assert held["guidance_vs_consensus"].notna().all()
    assert (np.sign(held["guidance_vs_consensus"]) == np.sign(w[w != 0])).all()
    assert len(w[w != 0]) < len(f) * 0.4                      # only the covered third


def test_sleeve_size_rule_restricts_each_leg():
    f = _guidance_frame()
    cfg = S.SleeveConfig(size_terciles=True, long_sizes=("small",), short_sizes=("large",))
    w = S.sleeve_weights(f, cfg)
    bucket = S.size_bucket(f)
    assert set(bucket.loc[w[w > 0].index].unique()) == {"small"}
    assert set(bucket.loc[w[w < 0].index].unique()) == {"large"}


def test_sleeve_lookback_drops_stale_guidance():
    f = _guidance_frame()
    wide = S.sleeve_weights(f, S.SleeveConfig())
    tight = S.sleeve_weights(f, S.SleeveConfig(lookback_days=31))
    assert (tight != 0).sum() < (wide != 0).sum()
    held = f.loc[tight[tight != 0].index]
    assert (held["days_since"] <= 31).all()


def test_sleeve_backtest_earns_the_synthetic_edge_and_combines():
    f = _guidance_frame()
    cfg = S.SleeveConfig()
    bt = S.backtest(f, S.sleeve_weights(f, cfg), cfg)
    assert bt["gross"].mean() > 0.01 and (bt["net"] < bt["gross"]).all()
    other = bt.copy(); other["net"] = 0.0
    half = S.combine({"a": bt, "b": other})
    assert half.iloc[0] == pytest.approx(bt["net"].iloc[0] / 2)
    full = S.combine({"a": bt, "b": other}, {"a": 1.0, "b": 0.0})
    assert full.iloc[0] == pytest.approx(bt["net"].iloc[0])
