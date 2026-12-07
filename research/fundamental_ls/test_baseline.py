"""Signal construction and the evaluation, on synthetic panels."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.fundamental_ls import baseline as B
from research.fundamental_ls import factors as F


def _synthetic(n_months=36, n_names=400, seed=7):
    """A panel-shaped frame where one signal is the future return plus noise,
    one is a pure sector bet, and one is noise."""
    rng = np.random.default_rng(seed)
    months = pd.bdate_range("2016-01-01", periods=n_months * 22)[21::22][:n_months]
    rows = []
    sectors = np.array(["A", "B", "C", "D"])
    for m in months:
        sec = sectors[rng.integers(0, 4, n_names)]
        sector_ret = pd.Series({"A": 0.03, "B": 0.01, "C": -0.01, "D": -0.03})
        ret = rng.normal(0, 0.08, n_names) + sec_map(sector_ret, sec)
        good = ret + rng.normal(0, 0.08, n_names)
        rows.append(pd.DataFrame({"month_end": m, "symbol": [f"S{i}" for i in range(n_names)],
                                  "gics_sector": sec, "ret_fwd": ret, "good": good,
                                  "sector_bet": sec_map(sector_ret, sec),
                                  "market_cap": rng.lognormal(20, 1, n_names),
                                  "noise": rng.normal(0, 1, n_names)}))
    return pd.concat(rows).set_index(["month_end", "symbol"])


def sec_map(series, keys):
    return np.array([series[k] for k in keys])


SIGS = {"good": ("good", +1, "t", "level"), "sector_bet": ("sector_bet", +1, "t", "level"),
        "noise": ("noise", +1, "t", "level")}


def test_ic_finds_signal_and_neutralisation_kills_a_sector_bet():
    f = _synthetic()
    table = B.ic_table(f, SIGS)
    assert table.loc["good", "ic_raw_mean"] > 0.3 and table.loc["good", "ic_neutral_t"] > 5
    assert table.loc["sector_bet", "ic_raw_mean"] > 0.1
    assert abs(table.loc["sector_bet", "ic_neutral_mean"]) < 0.03
    assert abs(table.loc["noise", "ic_neutral_mean"]) < 0.03 and abs(table.loc["noise", "ic_neutral_t"]) < 2.5
    assert table.loc["good", "spread_ew_m"] > 0.05 and table.loc["good", "spread_ew_t"] > 5
    assert table.loc["good", "spread_vw_m"] > 0.05 and table.loc["good", "spread_median_m"] > 0.05
    prof = B.decile_profile(f, "good")
    assert list(prof.index) == list(range(10)) and prof["ew"].is_monotonic_increasing


def test_months_below_the_minimum_coverage_are_dropped():
    f = _synthetic(n_months=6, n_names=100)
    assert B.monthly_ic(f, "good").empty
    assert len(B.monthly_ic(f, "good", min_names=50)) == 6


def test_by_year_and_correlation_shapes():
    f = _synthetic(n_months=24)
    years = B.by_year(f, SIGS)
    assert set(years.columns) == set(SIGS) and len(years) >= 2
    corr = B.correlation(f, SIGS)
    assert corr.loc["good", "good"] == pytest.approx(1.0) and abs(corr.loc["good", "noise"]) < 0.1


def _panel_rows():
    """Three months for one symbol, enough to check forward return and lags."""
    months = pd.to_datetime(["2023-01-31", "2023-02-28", "2024-01-31", "2024-02-29"])
    base = {"cik": 1, "gics_sector": "Industrials", "ff12": 3, "in_model": True, "primary_symbol": True,
            "gics_source": "ssga", "derived_any": False, "filed_lag_days": 30, "symbol_reused": False,
            "equity": 100.0, "total_assets": 300.0, "cash": 10.0, "st_investments": 0.0,
            "debt_long": 50.0, "debt_current": 0.0, "preferred": 0.0, "minority_interest": 0.0,
            "gross_profit_ttm": 60.0, "operating_income_ttm": 30.0, "cfo_ttm": 25.0, "capex_ttm": 5.0,
            "da_ttm": 3.0, "dividends_ttm": 2.0, "buybacks_ttm": 1.0, "shares_outstanding": 10.0,
            "total_assets_lag4q": 280.0, "shares_outstanding_lag4q": 10.0}
    rows = []
    for m, price, ni, rev, mcap in zip(months, [10.0, 11.0, 12.0, 15.0], [8.0, 8.0, 10.0, 10.0],
                                       [100.0, 100.0, 120.0, 120.0], [100.0, 110.0, 120.0, 150.0]):
        rows.append({"month_end": m, "symbol": "TST", "price_adj": price, "market_cap": mcap,
                     "net_income_ttm": ni, "revenue_ttm": rev, **base})
    return pd.DataFrame(rows).set_index(["month_end", "symbol"])


def test_build_forward_return_and_twelve_month_changes():
    out = F.build(_panel_rows()).xs("TST", level="symbol")
    assert out.loc["2023-01-31", "ret_fwd"] == pytest.approx(0.1)        # 10 -> 11 next month
    assert np.isnan(out.loc["2023-02-28", "ret_fwd"])                     # no March row
    assert out.loc["2024-01-31", "earnings_growth"] == pytest.approx(0.25)  # 8 -> 10 a year on
    assert out.loc["2024-01-31", "revenue_growth"] == pytest.approx(0.2)
    assert out.loc["2024-01-31", "d_roe"] == pytest.approx(0.02)          # 10/100 - 8/100
    assert np.isnan(out.loc["2023-01-31", "earnings_growth"])             # nothing a year earlier
    assert out.loc["2024-02-29", "reversal_1m"] == pytest.approx(-(15 / 12 - 1))   # oriented negative
    assert out.loc["2024-01-31", "accruals"] == pytest.approx(-((10 - 25) / 300))  # oriented negative


def test_build_keeps_only_modelling_members():
    p = _panel_rows()
    p.loc[("2024-02-29", "TST"), "in_model"] = False
    out = F.build(p)
    assert pd.Timestamp("2024-02-29") not in out.index.get_level_values("month_end")
