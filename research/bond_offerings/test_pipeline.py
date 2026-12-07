"""Sample-filter and scaling tests.

``attach_scale`` is the one place in this study where a lookahead could hide,
because it joins a monthly fundamentals panel onto daily event dates. The tests
below pin the direction of that join.
"""
from __future__ import annotations

import pandas as pd
import pytest

from research.bond_offerings import pipeline as P


def _raw(**overrides) -> pd.DataFrame:
    base = {"symbol": "META", "usd_notional": 3e10, "is_exchange_offer": False,
            "is_structured": False, "event_date": pd.Timestamp("2025-10-30")}
    base.update(overrides)
    return pd.DataFrame([base])


def test_sample_keeps_an_ordinary_benchmark_deal():
    assert len(P.sample(_raw())) == 1


@pytest.mark.parametrize("overrides", [
    {"usd_notional": None},                      # preliminary supplement, no amounts
    {"usd_notional": 5e7},                       # retail note programme
    {"is_exchange_offer": True},                 # raises no cash
    {"is_structured": True},                     # equity-linked retail note
    {"event_date": pd.Timestamp("2014-03-01")},  # before the price history
])
def test_sample_drops_what_is_not_a_funding_event(overrides):
    assert P.sample(_raw(**overrides)).empty


def test_min_notional_sits_below_a_real_benchmark_deal():
    # The smallest genuine deal from an issuer this size is a few hundred
    # million; the floor must not cut into those.
    assert P.MIN_NOTIONAL <= 5e8


def _panel(tmp_path) -> str:
    frame = pd.DataFrame({
        "month_end": pd.to_datetime(["2025-09-30", "2025-10-31", "2025-11-28"]),
        "symbol": ["META"] * 3,
        "market_cap": [1.5e12, 1.6e12, 1.7e12],
        "cash": [4e10, 4.4e10, 3e10],
        "debt_long": [2.8e10, 2.9e10, 5.9e10],
        "debt_current": [0.0, 0.0, 0.0],
        "capex_ttm": [-7e10, -7.2e10, -7.5e10],
        "revenue_ttm": [1.8e11] * 3,
        "operating_income_ttm": [7e10] * 3,
        "cfo_ttm": [9e10] * 3,
        "buybacks_ttm": [-3e10] * 3,
        "price": [600.0, 620.0, 640.0],
        "shares_diluted_wavg_q": [2.5e9] * 3,
    }).set_index(["month_end", "symbol"])
    path = tmp_path / "panel.parquet"
    frame.to_parquet(path)
    return path


def test_scale_uses_the_month_before_the_deal_not_after(tmp_path):
    # A deal on 30 October must see September's balance sheet. October's month
    # end falls after it, and November's already contains the deal's own debt.
    out = P.attach_scale(_raw(), panel_path=_panel(tmp_path))
    assert out["market_cap"].iloc[0] == pytest.approx(1.5e12)
    assert out["notional_to_mcap"].iloc[0] == pytest.approx(3e10 / 1.5e12)
    assert out["notional_to_debt"].iloc[0] == pytest.approx(3e10 / 2.8e10)


def test_scale_never_matches_a_month_end_on_the_deal_date(tmp_path):
    # Exact matches are disallowed: a panel row stamped the same day as the
    # deal cannot be assumed to predate it.
    out = P.attach_scale(_raw(event_date=pd.Timestamp("2025-10-31")),
                         panel_path=_panel(tmp_path))
    assert out["market_cap"].iloc[0] == pytest.approx(1.5e12)


def test_net_cash_is_signed_so_a_levered_issuer_is_negative(tmp_path):
    out = P.attach_scale(_raw(), panel_path=_panel(tmp_path))
    # Meta before the deal: more cash than debt.
    assert out["net_cash_to_mcap"].iloc[0] > 0
    assert out["net_cash_to_mcap"].iloc[0] == pytest.approx((4e10 - 2.8e10) / 1.5e12)


def test_capex_scaling_ignores_the_sign_convention(tmp_path):
    # Capex is reported negative in the cash flow statement; the ratio must not
    # come back negative because of it.
    out = P.attach_scale(_raw(), panel_path=_panel(tmp_path))
    assert out["notional_to_capex"].iloc[0] > 0


def test_issuer_absent_from_the_panel_scales_to_missing_not_zero(tmp_path):
    out = P.attach_scale(_raw(symbol="NEWCO"), panel_path=_panel(tmp_path))
    assert pd.isna(out["notional_to_mcap"].iloc[0])


def test_market_cap_falls_back_to_diluted_shares(tmp_path):
    # Meta and Comcast report no plain shares-outstanding fact, so the panel's
    # market cap is empty for them; price times diluted shares recovers it.
    frame = pd.DataFrame({
        "month_end": pd.to_datetime(["2025-09-30"]), "symbol": ["META"],
        "market_cap": [float("nan")], "cash": [4e10], "debt_long": [2.8e10],
        "debt_current": [0.0], "capex_ttm": [-7e10], "revenue_ttm": [1.8e11],
        "operating_income_ttm": [7e10], "cfo_ttm": [9e10], "buybacks_ttm": [-3e10],
        "price": [705.44], "shares_diluted_wavg_q": [2.566e9],
    }).set_index(["month_end", "symbol"])
    path = tmp_path / "p.parquet"
    frame.to_parquet(path)
    out = P.attach_scale(_raw(), panel_path=path)
    assert out["market_cap"].iloc[0] == pytest.approx(705.44 * 2.566e9)
    assert out["mcap_basis"].iloc[0] == "diluted_shares"
    assert out["notional_to_mcap"].iloc[0] == pytest.approx(3e10 / (705.44 * 2.566e9))


def test_the_panel_market_cap_is_preferred_when_present(tmp_path):
    out = P.attach_scale(_raw(), panel_path=_panel(tmp_path))
    assert out["mcap_basis"].iloc[0] == "panel"
    # Not the $1.5tn the fallback would give from 600 x 2.5bn shares.
    assert out["market_cap"].iloc[0] == pytest.approx(1.5e12)


def test_a_panel_without_share_columns_still_scales(tmp_path):
    frame = pd.DataFrame({
        "month_end": pd.to_datetime(["2025-09-30"]), "symbol": ["META"],
        "market_cap": [1.5e12], "cash": [4e10], "debt_long": [2.8e10],
        "debt_current": [0.0], "capex_ttm": [-7e10],
    }).set_index(["month_end", "symbol"])
    path = tmp_path / "thin.parquet"
    frame.to_parquet(path)
    out = P.attach_scale(_raw(), panel_path=path)
    assert out["notional_to_mcap"].iloc[0] == pytest.approx(3e10 / 1.5e12)


def test_no_share_count_either_is_recorded_as_missing(tmp_path):
    frame = pd.DataFrame({
        "month_end": pd.to_datetime(["2025-09-30"]), "symbol": ["META"],
        "market_cap": [float("nan")], "cash": [4e10], "debt_long": [2.8e10],
        "debt_current": [0.0], "capex_ttm": [-7e10], "revenue_ttm": [1.8e11],
        "operating_income_ttm": [7e10], "cfo_ttm": [9e10], "buybacks_ttm": [-3e10],
        "price": [705.44], "shares_diluted_wavg_q": [float("nan")],
    }).set_index(["month_end", "symbol"])
    path = tmp_path / "p.parquet"
    frame.to_parquet(path)
    out = P.attach_scale(_raw(), panel_path=path)
    assert out["mcap_basis"].iloc[0] == "missing"
    assert pd.isna(out["notional_to_mcap"].iloc[0])


def test_a_negative_share_count_is_never_used(tmp_path):
    # The panel's quarterly diluted share count is a derived figure that goes
    # negative where its inputs disagree. Meta reads -4,000,000 shares for the
    # months around its April 2026 deal, which would make the deal -1092% of
    # market cap. The last positive count before the deal is used instead.
    frame = pd.DataFrame({
        "month_end": pd.to_datetime(["2025-11-28", "2026-01-30", "2026-03-31"]),
        "symbol": ["META"] * 3,
        "market_cap": [float("nan")] * 3,
        "cash": [3.5e10] * 3, "debt_long": [5.8e10] * 3, "debt_current": [0.0] * 3,
        "capex_ttm": [-7e10] * 3, "revenue_ttm": [1.8e11] * 3,
        "operating_income_ttm": [7e10] * 3, "cfo_ttm": [9e10] * 3,
        "buybacks_ttm": [-3e10] * 3,
        "price": [600.0, 716.50, 572.13],
        "shares_diluted_wavg_q": [2.55e9, -4e6, -4e6],
    }).set_index(["month_end", "symbol"])
    path = tmp_path / "neg.parquet"
    frame.to_parquet(path)
    out = P.attach_scale(_raw(event_date=pd.Timestamp("2026-04-30"),
                              usd_notional=2.5e10), panel_path=path)
    assert out["notional_to_mcap"].iloc[0] > 0
    # Priced off March's price and November's share count, the last positive one.
    assert out["market_cap"].iloc[0] == pytest.approx(572.13 * 2.55e9)


def test_a_non_positive_panel_market_cap_is_discarded(tmp_path):
    frame = pd.DataFrame({
        "month_end": pd.to_datetime(["2025-09-30"]), "symbol": ["META"],
        "market_cap": [-1.0], "cash": [4e10], "debt_long": [2.8e10],
        "debt_current": [0.0], "capex_ttm": [-7e10],
    }).set_index(["month_end", "symbol"])
    path = tmp_path / "bad.parquet"
    frame.to_parquet(path)
    out = P.attach_scale(_raw(), panel_path=path)
    assert pd.isna(out["notional_to_mcap"].iloc[0])
    assert out["mcap_basis"].iloc[0] == "missing"
