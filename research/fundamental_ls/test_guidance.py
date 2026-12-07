"""The guidance parser, the session mapping and the event study, offline."""
from __future__ import annotations

import gzip
import json

import numpy as np
import pandas as pd
import pytest

from research.fundamental_ls import guidance as G


@pytest.mark.parametrize("headline, kind, direction, metric, consensus, vs_consensus, vs_prior", [
    ("WEX Raises FY2018 EPS Guidance from $7.30-7.70 to $7.75-8.15 vs $7.68 Est", "raises", 1, "eps", 7.68, 1, 1),
    ("Apple Sees Q1 Sales $84B-$87B vs $85.3B Est.", "sees", np.nan, "revenue", 85.3e9, 1, np.nan),
    ("NVIDIA Sees Q2 2024 Revenue $11B +/- 2% Vs $7.15B Est", "sees", np.nan, "revenue", 7.15e9, 1, np.nan),
    ("Ingredion Sees FY2018 EPS $7.90-8.20 vs $8.29 Est", "sees", np.nan, "eps", 8.29, -1, np.nan),
    ("Home Depot Reiterates FY24 Outlook: GAAP EPS $15.26 vs $15.32 Est; Sales $154.196B vs $154.39B Est",
     "reiterates", 0, "eps", 15.32, -1, np.nan),
    ("Cigna Raises 2024 Adjusted EPS Guidance To At Least $28.40 Versus Prior Guidance Of $28.25 And Consensus Of $28.44",
     "raises", 1, "eps", 28.44, -1, 1),
    ("Target Cuts FY22 Operating Margin Outlook To About 6%", "cuts", -1, "other", None, np.nan, np.nan),
    ("Acme Withdraws FY2020 Guidance Citing COVID-19", "withdraws", None, "other", None, np.nan, np.nan),
])
def test_parse_headline_guidance_lines(headline, kind, direction, metric, consensus, vs_consensus, vs_prior):
    p = G.parse_headline(headline)
    assert p is not None and p["kind"] == kind and p["metric"] == metric
    if direction is None or (isinstance(direction, float) and np.isnan(direction)):
        assert p["direction"] is None or np.isnan(p["direction"])
    else:
        assert p["direction"] == direction
    if consensus is None:
        assert p["consensus"] is None
    else:
        assert p["consensus"] == pytest.approx(consensus)
    assert (np.isnan(vs_consensus) and np.isnan(p["vs_consensus"])) or p["vs_consensus"] == vs_consensus
    assert (np.isnan(vs_prior) and np.isnan(p["vs_prior"])) or p["vs_prior"] == vs_prior


@pytest.mark.parametrize("headline", [
    "Citigroup Maintains Buy on NVIDIA, Raises Price Target to $363",
    "Benzinga's Top Ratings Upgrades, Downgrades For August 4, 2023",
    "Why Nvidia Stock Is Losing Ground Premarket Ahead Of Q1 Results",
    "Earnings Scheduled For May 24, 2023",
    "Apple Reports Q4 EPS $2.07 vs $1.87 Est., Sales $52.6B vs $50.7B Est.",
])
def test_parse_headline_rejects_non_guidance(headline):
    assert G.parse_headline(headline) is None


def test_reaction_session_rules():
    ts = pd.Series(pd.to_datetime(["2024-05-14T10:05:00Z",    # 06:05 ET Tuesday: same day
                                   "2023-05-24T20:21:00Z",    # 16:21 ET Wednesday: next day
                                   "2024-05-17T21:00:00Z",    # Friday after close: Monday
                                   "2024-05-18T14:00:00Z"],   # Saturday: Monday
                                  utc=True)).dt.tz_convert(G.MARKET_TZ)
    out = G.reaction_session(ts)
    assert list(out.dt.strftime("%Y-%m-%d")) == ["2024-05-14", "2023-05-25", "2024-05-20", "2024-05-20"]


def test_daily_events_labels():
    events = pd.DataFrame({
        "symbol": ["A", "A", "B", "C", "D"], "id": [1, 2, 3, 4, 5], "created_at": "x", "headline": "h",
        "kind": ["raises", "sees", "lowers", "reiterates", "withdraws"],
        "direction": [1, np.nan, -1, 0, np.nan], "vs_consensus": [1, 1, -1, np.nan, np.nan],
        "session": pd.to_datetime(["2024-05-01"] * 5),
    })
    days = G.daily_events(events).set_index("symbol")
    assert days.loc["A", "label"] == "raise" and days.loc["A", "n_lines"] == 2 and days.loc["A", "vs_consensus"] == 1
    assert days.loc["B", "label"] == "lower" and days.loc["C", "label"] == "reaffirm" and days.loc["D", "label"] == "withdraw"


def test_event_study_sums_abnormal_returns_after_the_session():
    sessions = pd.bdate_range("2024-01-02", periods=80)
    ar = pd.DataFrame({"A": 0.01, "B": -0.01}, index=sessions)
    ar.loc[sessions[10], "A"] = 0.05
    days = pd.DataFrame({"symbol": ["A", "B"], "session": [sessions[10], sessions[10] + pd.Timedelta(days=1)],
                         "label": ["raise", "lower"], "direction": [1, -1], "vs_consensus": [1, -1]})
    study = G.event_study(days, ar).set_index("symbol")
    assert study.loc["A", "ar_0"] == pytest.approx(0.05)
    assert study.loc["A", "car_1_5"] == pytest.approx(0.05) and study.loc["A", "car_1_20"] == pytest.approx(0.20)
    assert study.loc["B", "car_1_60"] == pytest.approx(-0.60)
    summ = G.summarise(study)
    assert summ.loc["raise", "n"] == 1 and summ.loc["lower", "car_1_60_mean"] == pytest.approx(-0.60)


def test_earnings_dates_from_cached_submissions(tmp_path):
    payload = {"filings": {"recent": {"form": ["8-K", "8-K", "10-Q", "8-K/A"],
                                      "filingDate": ["2024-05-02", "2024-03-01", "2024-05-03", "2024-02-01"],
                                      "items": ["2.02,9.01", "5.02", "", "2.02"]}}}
    (tmp_path / "CIK0000000007.json.gz").write_bytes(gzip.compress(json.dumps(payload).encode()))
    dates = G.earnings_dates(7, cache_dir=tmp_path)
    assert list(dates.strftime("%Y-%m-%d")) == ["2024-02-01", "2024-05-02"]
    # an older-filings archive named by the main file extends the list
    payload["filings"]["files"] = [{"name": "CIK0000000007-submissions-001.json"}]
    (tmp_path / "CIK0000000007.json.gz").write_bytes(gzip.compress(json.dumps(payload).encode()))
    old = {"form": ["8-K", "8-K"], "filingDate": ["2017-05-02", "2017-03-01"], "items": ["2.02,9.01", "8.01"]}
    (tmp_path / "CIK0000000007-submissions-001.json.gz").write_bytes(gzip.compress(json.dumps(old).encode()))
    dates = G.earnings_dates(7, cache_dir=tmp_path)
    assert list(dates.strftime("%Y-%m-%d")) == ["2017-05-02", "2024-02-01", "2024-05-02"]
    windows = G.release_windows(dates)
    assert windows[1] == ("2024-01-31T12:00:00Z", "2024-02-03T00:00:00Z")


def test_sector_relative_abnormal_returns():
    idx = pd.bdate_range("2024-01-02", periods=5)
    ret = pd.DataFrame({"A": 0.02, "B": 0.00, "C": 0.03, "SPY": 0.01}, index=idx)
    sectors = pd.Series({"A": "Tech", "B": "Tech", "C": "Energy"})
    ar = G.abnormal_returns(["A", "B", "C"], "x", "y", returns=ret, sectors=sectors)
    assert ar["A"].iloc[0] == pytest.approx(0.01) and ar["B"].iloc[0] == pytest.approx(-0.01)
    assert ar["C"].iloc[0] == pytest.approx(0.0)                      # alone in its sector
    spy = G.abnormal_returns(["A", "B", "C"], "x", "y", returns=ret)
    assert spy["C"].iloc[0] == pytest.approx(0.02)


def test_monthly_signal_takes_the_latest_guidance_within_the_lookback():
    days = pd.DataFrame({"symbol": ["A", "A", "B"], "session": pd.to_datetime(["2024-02-01", "2024-05-02", "2023-10-01"]),
                         "direction": [1, -1, 1], "vs_consensus": [1, -1, 1], "label": ["raise", "lower", "raise"]})
    ends = pd.DatetimeIndex(["2024-02-29", "2024-04-30", "2024-05-31", "2024-08-30"])
    sig = G.monthly_signal(days, ends)
    assert sig.loc[("2024-02-29", "A"), "guidance_vs_consensus"] == 1
    assert sig.loc[("2024-04-30", "A"), "guidance_vs_consensus"] == 1            # Feb event still within 92 days
    assert sig.loc[("2024-05-31", "A"), "guidance_direction"] == -1
    assert ("2024-08-30", "A") not in sig.index                                   # May event has aged out
    assert "B" not in sig.index.get_level_values("symbol")                        # 2023 event too old
