"""Ratio formulas and the daily as-of assembly, offline."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.fundamental_ls import ratios as R


def _row(**kw):
    base = {"market_cap": 1000.0, "net_income_ttm": 50.0, "revenue_ttm": 500.0, "gross_profit_ttm": 200.0,
            "operating_income_ttm": 80.0, "cfo_ttm": 70.0, "capex_ttm": 20.0, "da_ttm": 10.0,
            "dividends_ttm": 5.0, "buybacks_ttm": 15.0, "equity": 400.0, "total_assets": 900.0,
            "cash": 100.0, "st_investments": 0.0, "debt_long": 300.0, "debt_current": 50.0,
            "preferred": 0.0, "minority_interest": 0.0, "total_assets_lag4q": 800.0,
            "shares_outstanding": 105.0, "shares_outstanding_lag4q": 100.0}
    base.update(kw)
    return pd.DataFrame([base])


def test_add_ratios_price_based_and_accounting():
    f = R.add_ratios(_row()).iloc[0]
    assert f["pe"] == 20 and f["earnings_yield"] == 0.05
    assert f["debt_to_market"] == 0.35 and f["book_to_market"] == 0.4
    assert f["ev"] == 1000 + 350 - 100 and f["ebit_to_ev"] == pytest.approx(80 / 1250)
    assert f["roi_market"] == pytest.approx(50 / 1350)
    assert f["roe"] == 0.125 and f["roa"] == pytest.approx(50 / 900)
    assert f["accruals"] == pytest.approx(-20 / 900) and f["leverage"] == pytest.approx(350 / 900)
    assert f["asset_growth"] == 0.125 and f["net_issuance"] == pytest.approx(0.05)
    assert f["shareholder_yield"] == 0.02 and f["fcf_yield"] == 0.05


def test_price_moves_only_the_price_based_ratios():
    a = R.add_ratios(_row(market_cap=1000.0)).iloc[0]
    b = R.add_ratios(_row(market_cap=2000.0)).iloc[0]
    assert b["pe"] == 2 * a["pe"] and b["debt_to_market"] == a["debt_to_market"] / 2
    assert b["roe"] == a["roe"] and b["accruals"] == a["accruals"] and b["roa"] == a["roa"]


def test_negative_earnings_are_kept_and_zero_denominators_give_nan():
    f = R.add_ratios(_row(net_income_ttm=-50.0, market_cap=0.0, equity=0.0)).iloc[0]
    assert f["pe"] == 0 and np.isnan(f["earnings_yield"]) and np.isnan(f["roe"])
    g = R.add_ratios(_row(net_income_ttm=-50.0)).iloc[0]
    assert g["pe"] == -20 and g["earnings_yield"] == -0.05


def test_assemble_daily_steps_on_the_business_day_after_filing():
    dates = pd.bdate_range("2024-05-20", "2024-06-03")
    prices = pd.DataFrame({"date": dates, "symbol": "TST", "price": 10.0})
    q = pd.DataFrame({
        "cik": 1, "item": ["net_income", "net_income", "shares_outstanding"],
        "kind": ["ttm", "ttm", "instant"], "period_start": pd.NaT,
        "period_end": pd.to_datetime(["2024-01-31", "2024-04-30", "2024-04-30"]),
        "value": [40.0, 50.0, 100.0],
        "filed": pd.to_datetime(["2024-02-20", "2024-05-24", "2024-05-24"]),    # a Friday
        "derived": False, "inputs": "TTM", "form": "10-Q", "concept": "x",
    })
    uni = pd.DataFrame({"symbol": ["TST"], "cik": [1]})
    out = R.assemble_daily(prices, q, uni, pd.DataFrame(), lag_sessions=1).xs("TST", level="symbol")
    assert out.loc["2024-05-24", "net_income_ttm"] == 40.0          # filing day: not yet
    assert out.loc["2024-05-28", "net_income_ttm"] == 50.0          # next session (Monday was a holiday)
    assert out.loc["2024-05-28", "pe"] == pytest.approx(10 * 100 / 50)
    assert out.loc["2024-05-23", "filed_lag_days"] == (pd.Timestamp("2024-05-23") - pd.Timestamp("2024-02-20")).days
