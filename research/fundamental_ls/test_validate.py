"""The validation checks on synthetic data."""
from __future__ import annotations

import pandas as pd

from research.fundamental_ls import edgar as E
from research.fundamental_ls import panel as PN
from research.fundamental_ls import validate as V
from research.fundamental_ls.test_panel import _prices, _universe


def _build(apple_facts):
    std = PN.standardise(apple_facts)
    quarters, _ = PN.quarterlise(std)
    ends = ["2024-10-31", "2024-11-29", "2024-12-31"]
    prices = _prices(ends, [10.0, 10.0, 10.0])
    splits = pd.DataFrame({"symbol": ["TST"], "ex_date": [pd.Timestamp("2024-10-10")],
                           "old_rate": [1], "new_rate": [10], "ratio": [10.0]})
    panel = PN.build_panel(prices, _universe(), quarters, PN.ttm(quarters), PN.instants(std),
                           splits, E.filings_from_facts(apple_facts), today="2025-01-01")
    return std, quarters, panel, splits


def test_no_lookahead_passes_on_the_panel(apple_facts):
    std, quarters, panel, _ = _build(apple_facts)
    assert V.no_lookahead(panel, quarters)["ok"]


def test_no_lookahead_catches_a_leak(apple_facts):
    std, quarters, panel, _ = _build(apple_facts)
    leaked = panel.copy()
    leaked.loc[("2024-10-31", "TST"), "filed_latest"] = pd.Timestamp("2024-11-05")
    assert not V.no_lookahead(leaked, quarters)["ok"]


def test_quarter_identity_holds_and_flags_a_broken_year(apple_facts):
    std, quarters, _, _ = _build(apple_facts)
    bad, summary = V.quarter_identity(quarters, std)
    assert summary["ok"] and summary["years_checked"] == 2 and bad.empty
    broken = quarters.copy()
    broken.loc[(broken["item"] == "cfo") & (broken["inputs"] == "Q"), "value"] += 5e6
    bad, summary = V.quarter_identity(broken, std)
    assert summary["violations"] == 1 and bad.iloc[0]["item"] == "cfo"


def test_share_jumps_are_explained_by_the_split_table(apple_facts):
    _, _, panel, splits = _build(apple_facts)
    jumps = V.share_jumps(panel, splits)
    assert jumps.empty                     # shares already rebased, so no jump at all
    unbased = panel.copy()
    unbased.loc[("2024-11-29", "TST"), "shares_outstanding"] = 980
    jumps = V.share_jumps(unbased, splits)
    assert len(jumps) == 2 and jumps["snapped"].tolist() == [10, 10]
    assert list(jumps["explained"]) == [False, False]      # the split was in October


def test_duplicates_and_coverage(apple_facts):
    _, quarters, panel, _ = _build(apple_facts)
    assert V.duplicates(quarters, panel)["ok"]
    cov = V.coverage_by_year(panel)
    assert list(cov["year"]) == [2024] and cov.iloc[0]["with_cik"] == 1
