"""Standardise, quarterlise, TTM, the frontier and the point-in-time join."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.fundamental_ls import edgar as E
from research.fundamental_ls import panel as PN
from research.fundamental_ls.conftest import fact, payload


def _std(p):
    return PN.standardise(E.first_filed(E.facts_to_frame(p)))


# -- standardise --------------------------------------------------------------


def test_standardise_resolves_concepts_per_period_across_an_asc606_switch():
    p = payload(1, {
        "SalesRevenueNet": [fact("2017-01-01", "2017-12-31", 100, "2018-02-01")],
        "RevenueFromContractWithCustomerExcludingAssessedTax": [
            fact("2018-01-01", "2018-12-31", 110, "2019-02-01")],
    })
    rev = _std(p).query("item == 'revenue'").sort_values("end")
    assert list(rev["val"]) == [100, 110]
    assert list(rev["concept"]) == ["SalesRevenueNet",
                                    "RevenueFromContractWithCustomerExcludingAssessedTax"]


def test_standardise_prefers_the_higher_priority_concept_when_both_exist():
    p = payload(1, {
        "Revenues": [fact("2018-01-01", "2018-12-31", 110, "2019-02-01")],
        "SalesRevenueNet": [fact("2018-01-01", "2018-12-31", 999, "2019-02-01")],
    })
    rev = _std(p).query("item == 'revenue'")
    assert len(rev) == 1 and rev.iloc[0]["val"] == 110


def test_standardise_filters_units_and_derives_and_adds():
    p = payload(1, {
        "Revenues": [fact("2018-01-01", "2018-12-31", 100, "2019-02-01")],
        "CostOfRevenue": [fact("2018-01-01", "2018-12-31", 60, "2019-02-05")],
        "SellingAndMarketingExpense": [fact("2018-01-01", "2018-12-31", 7, "2019-02-01")],
        "GeneralAndAdministrativeExpense": [fact("2018-01-01", "2018-12-31", 3, "2019-02-01")],
        "SellingGeneralAndAdministrativeExpense": [fact("2017-01-01", "2017-12-31", 9, "2018-02-01")],
        "EarningsPerShareDiluted": [fact("2018-01-01", "2018-12-31", 1.5, "2019-02-01")],
        "LiabilitiesAndStockholdersEquity": [fact(None, "2018-12-31", 500, "2019-02-01")],
        "StockholdersEquity": [fact(None, "2018-12-31", 200, "2019-02-01")],
    }, units={"EarningsPerShareDiluted": "USD/shares"})
    std = _std(p).set_index(["item", "end"])
    gp = std.loc[("gross_profit", pd.Timestamp("2018-12-31"))]
    assert gp["val"] == 40 and gp["concept"] == "derived" and gp["filed"] == pd.Timestamp("2019-02-05")
    sga = std.loc["sga"].sort_index()
    assert list(sga["val"]) == [9, 10] and sga.iloc[1]["concept"] == "additive"
    assert std.loc[("eps_diluted", pd.Timestamp("2018-12-31")), "val"] == 1.5
    tl = std.loc[("total_liabilities", pd.Timestamp("2018-12-31"))]
    assert tl["val"] == 300 and tl["kind"] == "instant"


def test_standardise_drops_wrong_units():
    p = payload(1, {"Revenues": [fact("2018-01-01", "2018-12-31", 100, "2019-02-01")]},
                units={"Revenues": "shares"})
    assert _std(p).empty


# -- quarterlise --------------------------------------------------------------


def test_quarterlise_differences_ytd_rows_and_stamps_the_later_filing(apple_facts):
    q, stats = PN.quarterlise(PN.standardise(apple_facts))
    ni = q[q["item"] == "net_income"].set_index("period_end").sort_index()
    assert list(ni["value"]) == [100, 90, 80, 120]
    assert list(ni["derived"]) == [False, False, False, True]
    q4 = ni.loc[pd.Timestamp("2024-09-28")]
    assert q4["inputs"] == "FY-9M" and q4["period_start"] == pd.Timestamp("2024-06-30")
    assert q4["filed"] == pd.Timestamp("2024-10-31")           # the 8-K, first public FY
    assert q4["form"] == "8-K"
    cfo = q[q["item"] == "cfo"].set_index("period_end").sort_index()
    assert list(cfo["value"]) == [150, 130, 120, 160]
    assert list(cfo["inputs"]) == ["Q", "H-Q", "9M-H", "FY-9M"]
    assert cfo.loc[pd.Timestamp("2024-03-30"), "filed"] == pd.Timestamp("2024-05-03")
    assert stats["standalone"] == 4 and stats["derived"] == 4      # NI 3+1, CFO 1+3


def test_quarterlise_prefers_a_standalone_quarter_over_a_derived_one(apple_facts):
    q, _ = PN.quarterlise(PN.standardise(apple_facts))
    q2 = q[(q["item"] == "net_income") & (q["period_end"] == pd.Timestamp("2024-03-30"))]
    assert len(q2) == 1 and not q2.iloc[0]["derived"]


def test_quarterlise_drops_out_of_band_durations_and_keeps_53_week_years():
    p = payload(1, {"NetIncomeLoss": [
        fact("2023-01-01", "2023-05-15", 1, "2023-06-01"),       # 135 d transition period
        fact("2022-01-02", "2022-12-31", 400, "2023-02-01"),     # 364 d FY
        fact("2022-01-02", "2022-10-01", 300, "2022-11-01"),     # 273 d 9M
        fact("2023-01-01", "2024-01-06", 410, "2024-02-01"),     # 371 d 53-week FY
        fact("2023-01-01", "2023-09-30", 310, "2023-11-01"),     # 273 d 9M
    ]})
    q, stats = PN.quarterlise(_std(p))
    assert stats["out_of_band"] == 1
    assert sorted(q["value"]) == [100, 100]


def test_quarterlise_falls_back_to_summing_standalone_quarters():
    p = payload(1, {"NetIncomeLoss": [
        fact("2023-01-01", "2023-03-31", 10, "2023-05-01"),      # Q1
        fact("2023-04-01", "2023-06-30", 20, "2023-08-01"),      # Q2 standalone, no H1
        fact("2023-01-01", "2023-09-30", 60, "2023-11-01"),      # 9M
    ]})
    q, stats = PN.quarterlise(_std(p))
    q3 = q[q["period_end"] == pd.Timestamp("2023-09-30")].iloc[0]
    assert q3["value"] == 30 and q3["inputs"] == "9M-sumQ" and q3["derived"]
    assert q3["period_start"] == pd.Timestamp("2023-07-01") and stats["fallback"] == 1


def test_quarterlise_groups_by_start_not_fiscal_year_labels():
    """A 10-K's comparative rows carry the current fy; grouping by start keeps years apart."""
    p = payload(1, {"NetIncomeLoss": [
        fact("2022-01-01", "2022-12-31", 400, "2024-02-01", fy=2023, fp="FY"),   # comparative in FY23 10-K
        fact("2022-01-01", "2022-09-30", 300, "2022-11-01", fy=2022, fp="Q3"),
        fact("2023-01-01", "2023-12-31", 440, "2024-02-01", fy=2023, fp="FY"),
        fact("2023-01-01", "2023-09-30", 330, "2023-11-01", fy=2023, fp="Q3"),
    ]})
    q, _ = PN.quarterlise(_std(p))
    assert sorted(q["value"]) == [100, 110]


# -- ttm ----------------------------------------------------------------------


def _quarters(values, ends, item="net_income", cik=1):
    return pd.DataFrame({"cik": cik, "item": item, "period_start": pd.NaT,
                         "period_end": pd.to_datetime(ends), "value": values,
                         "filed": pd.to_datetime(ends) + pd.Timedelta(days=30), "derived": False,
                         "inputs": "Q", "form": "10-Q", "concept": "x"})


def test_ttm_needs_four_consecutive_quarters():
    ends = ["2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31", "2024-06-30", "2024-09-30",
            "2024-12-31", "2025-03-31"]
    t = PN.ttm(_quarters([1, 2, 3, 4, 6, 7, 8, 9], ends))
    assert list(t["period_end"].dt.strftime("%Y-%m-%d")) == ["2023-12-31", "2025-03-31"]
    assert list(t["value"]) == [10, 30]
    assert t.iloc[0]["filed"] == pd.Timestamp("2024-01-30")


def test_ttm_averages_share_counts():
    ends = ["2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31"]
    t = PN.ttm(_quarters([100, 100, 110, 110], ends, item="shares_diluted_wavg"))
    assert t.iloc[0]["value"] == 105


# -- frontier / as-of ---------------------------------------------------------


def test_frontier_drops_an_old_period_amended_after_a_newer_one():
    rows = pd.DataFrame({"cik": 1, "item": "x", "period_end": pd.to_datetime(
        ["2023-12-31", "2024-03-31", "2023-12-31"]),
        "filed": pd.to_datetime(["2024-02-01", "2024-05-01", "2024-06-01"]), "value": [1, 2, 3]})
    kept = PN.frontier(rows)
    assert list(kept["value"]) == [1, 2]


def test_as_of_never_shows_a_value_before_it_was_filed():
    left = pd.DataFrame({"month_end": pd.to_datetime(["2024-04-30", "2024-05-31"]), "cik": [1, 1]})
    rows = pd.DataFrame({"cik": [1], "period_end": [pd.Timestamp("2024-03-31")],
                         "filed": [pd.Timestamp("2024-05-03")], "value": [42.0]})
    out = PN.as_of(left, rows, {"value": "x"}).set_index("month_end")
    assert np.isnan(out.loc["2024-04-30", "x"]) and out.loc["2024-05-31", "x"] == 42.0


def test_with_lag4q_matches_a_year_earlier_within_tolerance():
    rows = pd.DataFrame({"cik": 1, "item": "total_assets",
                         "period_end": pd.to_datetime(["2023-09-30", "2024-09-28"]),
                         "value": [100.0, 130.0],
                         "filed": pd.to_datetime(["2023-11-01", "2024-11-01"])})
    out = PN.with_lag4q(rows).set_index("period_end")
    assert out.loc["2024-09-28", "value_lag4q"] == 100.0
    assert out.loc["2024-09-28", "avail"] == pd.Timestamp("2024-11-01")
    assert np.isnan(out.loc["2023-09-30", "value_lag4q"])


# -- build_panel --------------------------------------------------------------


def _universe(sector="Information Technology"):
    return pd.DataFrame({"symbol": ["TST", "NOCIK"], "cik": pd.array([1, pd.NA], dtype="Int64"),
                         "sec_name": ["TEST CO", None], "exchange": ["NASDAQ", "NYSE"],
                         "status": ["active", "active"], "sic": pd.array([3571, pd.NA], dtype="Int64"),
                         "ff12": [6, 12], "gics_sector": [sector, None], "gics_source": ["ssga", "none"],
                         "match_method": ["ticker", "none"],
                         "has_usgaap": [True, False], "symbol_reused": [False, False]})


def _prices(ends, price_tst):
    idx = pd.MultiIndex.from_product([pd.to_datetime(ends), ["TST", "NOCIK"]],
                                     names=["month_end", "symbol"])
    table = pd.DataFrame(index=idx)
    table["price"] = [p for p in price_tst for _ in range(2)]
    table["price_adj"] = table["price"]
    table["dollar_volume_63d"] = 5e6
    table["n_days_63d"] = 63
    table["first_date"] = pd.Timestamp("2016-01-04")
    table["last_date"] = pd.Timestamp("2025-01-31")
    return table


def test_build_panel_is_point_in_time_and_rebases_shares(apple_facts):
    std = PN.standardise(apple_facts)
    quarters, _ = PN.quarterlise(std)
    ttms, insts = PN.ttm(quarters), PN.instants(std)
    filings = E.filings_from_facts(apple_facts)
    ends = ["2024-01-31", "2024-02-29", "2024-10-31", "2024-11-29"]
    prices = _prices(ends, [100.0, 100.0, 10.0, 10.0])
    splits = pd.DataFrame({"symbol": ["TST"], "ex_date": [pd.Timestamp("2024-10-10")],
                           "old_rate": [1], "new_rate": [10], "ratio": [10.0]})
    panel = PN.build_panel(prices, _universe(), quarters, ttms, insts, splits, filings,
                           today="2025-01-01")
    tst = panel.xs("TST", level="symbol")

    # Q1 was filed 2024-02-02: invisible at January month-end, visible at February's.
    assert np.isnan(tst.loc["2024-01-31", "net_income_q"])
    assert tst.loc["2024-02-29", "net_income_q"] == 100
    assert tst.loc["2024-02-29", "filed_lag_days"] == 27
    # The 8-K on 2024-10-31 makes Q4 net income public that day; cfo waits for the 10-K.
    assert tst.loc["2024-10-31", "net_income_q"] == 120 and tst.loc["2024-10-31", "derived_any"]
    assert tst.loc["2024-10-31", "cfo_q"] == 120 and tst.loc["2024-11-29", "cfo_q"] == 160
    assert tst.loc["2024-11-29", "net_income_ttm"] == 390
    # Shares filed 2024-08-02 on a pre-split basis; a 10:1 on 2024-10-10 restates them.
    assert tst.loc["2024-10-31", "shares_reported"] == 980
    assert tst.loc["2024-10-31", "shares_outstanding"] == pytest.approx(9800)
    assert tst.loc["2024-10-31", "market_cap"] == pytest.approx(98_000)
    assert tst.loc["2024-02-29", "cum_split_adj"] == pytest.approx(10.0)
    assert tst.loc["2024-11-29", "cum_split_adj"] == pytest.approx(1.0)
    assert tst.loc["2024-11-29", "total_assets"] == 1300
    assert bool(tst.loc["2024-11-29", "has_recent_filing"])
    assert bool(tst.loc["2024-11-29", "primary_symbol"])
    assert tst.loc["2024-11-29", "ff12"] == 6 and not tst.loc["2024-11-29", "is_financial"]

    nocik = panel.xs("NOCIK", level="symbol")
    assert not nocik["has_cik"].any() and not nocik["is_member"].any()
    assert np.isnan(nocik.loc["2024-11-29", "net_income_q"])


def test_build_panel_membership_requires_every_screen(apple_facts):
    std = PN.standardise(apple_facts)
    quarters, _ = PN.quarterlise(std)
    ends = ["2024-11-29"]
    prices = _prices(ends, [1_000.0])                     # 1000 x 980 shares = $980k cap: too small
    panel = PN.build_panel(prices, _universe(), quarters, PN.ttm(quarters), PN.instants(std),
                           pd.DataFrame(), E.filings_from_facts(apple_facts), today="2025-01-01")
    row = panel.loc[("2024-11-29", "TST")]
    assert row["price_ok"] and row["liquid_ok"] and row["has_recent_filing"]
    assert not row["size_ok"] and not row["is_member"]


def test_standardise_keeps_the_first_filed_value_over_a_later_higher_priority_concept():
    """AMD FY2016: SalesRevenueNet filed 2017 (4.272B); the FY2018 10-K re-tagged the
    comparative under Revenues (4.319B, restated). The 2017 number is the PIT truth."""
    p = payload(1, {
        "SalesRevenueNet": [fact("2016-01-01", "2016-12-31", 4.272e9, "2017-02-21", form="10-K")],
        "Revenues": [fact("2016-01-01", "2016-12-31", 4.319e9, "2019-02-26", form="10-K")],
    })
    rev = _std(p).query("item == 'revenue'")
    assert len(rev) == 1 and rev.iloc[0]["val"] == 4.272e9 and rev.iloc[0]["concept"] == "SalesRevenueNet"


def test_standardise_prefers_the_concept_with_more_coverage_on_the_same_filing_date():
    p = payload(1, {
        "ProfitLoss": [fact("2016-01-01", "2016-12-31", 110, "2017-02-21"),
                       fact("2015-01-01", "2015-12-31", 100, "2016-02-21")],
        "NetIncomeLoss": [fact("2016-01-01", "2016-12-31", 105, "2017-02-21")],
    })
    ni = _std(p).query("item == 'net_income'").sort_values("end")
    assert list(ni["concept"]) == ["ProfitLoss", "ProfitLoss"] and list(ni["val"]) == [100, 110]


def test_quarterlise_never_differences_across_concepts():
    p = payload(1, {
        "NetIncomeLoss": [fact("2023-01-01", "2023-09-30", 60, "2023-11-01")],      # 9M under one concept
        "ProfitLoss": [fact("2023-01-01", "2023-12-31", 100, "2024-02-01")],        # FY under another
    })
    q, _ = PN.quarterlise(_std(p))
    assert q.empty


def test_clean_share_counts_rescales_an_isolated_scale_error_and_keeps_real_changes():
    ends = pd.date_range("2016-03-31", periods=10, freq="QE")
    values = [100.0, 101, 102, 103e6, 104, 105, 106, 210, 211, 212]   # one x1e6 error, then a merger
    insts = pd.DataFrame({"cik": 1, "item": "shares_outstanding", "period_end": ends, "value": values,
                          "filed": ends + pd.Timedelta(days=30), "form": "10-Q", "concept": "dei:X"})
    out = PN.clean_share_counts(insts).set_index("period_end")
    assert out.loc[ends[3], "value"] == 103.0 and out.loc[ends[3], "concept"].endswith(":rescaled")
    assert out.loc[ends[7], "value"] == 210.0            # persistent change left alone
    assert len(out) == 10


def test_clean_share_counts_drops_an_error_no_rescaling_fits():
    ends = pd.date_range("2016-03-31", periods=6, freq="QE")
    values = [100.0, 101, 5.0e4, 103, 104, 105]           # x500: no power of 1,000 fits
    insts = pd.DataFrame({"cik": 1, "item": "shares_outstanding", "period_end": ends, "value": values,
                          "filed": ends + pd.Timedelta(days=30), "form": "10-Q", "concept": "dei:X"})
    out = PN.clean_share_counts(insts)
    assert len(out) == 5 and ends[2] not in set(out["period_end"])


def test_clean_share_counts_ignores_other_items():
    insts = pd.DataFrame({"cik": 1, "item": "total_assets", "period_end": pd.to_datetime(["2016-03-31", "2016-06-30"]),
                          "value": [1.0, 1e9], "filed": pd.NaT, "form": "10-Q", "concept": "Assets"})
    assert len(PN.clean_share_counts(insts)) == 2


@pytest.mark.parametrize("sector, expected", [("Information Technology", True), ("Financials", False),
                                              ("Real Estate", False), ("Utilities", False), (None, False)])
def test_in_model_excludes_the_hard_to_read_sectors_and_unlabelled(apple_facts, sector, expected):
    std = PN.standardise(apple_facts)
    quarters, _ = PN.quarterlise(std)
    prices = _prices(["2024-11-29"], [1_000_000.0])          # big enough cap to be a member
    panel = PN.build_panel(prices, _universe(sector), quarters, PN.ttm(quarters), PN.instants(std),
                           pd.DataFrame(), E.filings_from_facts(apple_facts), today="2025-01-01")
    row = panel.loc[("2024-11-29", "TST")]
    assert bool(row["is_member"]) and bool(row["in_model"]) is expected
    assert not panel.loc[("2024-11-29", "NOCIK"), "in_model"]


def test_standardise_derives_parent_equity_from_the_total_including_minority_interest():
    p = payload(1, {
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": [
            fact(None, "2024-03-31", 120, "2024-05-02"), fact(None, "2023-12-31", 110, "2024-02-23")],
        "MinorityInterest": [fact(None, "2024-03-31", 20, "2024-05-02")],
    })
    eq = _std(p).query("item == 'equity'").set_index("end")["val"]
    assert eq.loc["2024-03-31"] == 100 and eq.loc["2023-12-31"] == 110
    p2 = payload(1, {"StockholdersEquity": [fact(None, "2024-03-31", 95, "2024-05-02")],
                     "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": [
                         fact(None, "2024-03-31", 120, "2024-05-02")]})
    eq2 = _std(p2).query("item == 'equity'")
    assert len(eq2) == 1 and eq2.iloc[0]["val"] == 95          # the tagged value wins
