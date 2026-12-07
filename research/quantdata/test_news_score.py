"""Tests for the headline sentiment and impact scorer. No network.

    python -m pytest research/quantdata/test_news_score.py -q
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import news_score as S  # noqa: E402

TABLE = {"pooled": 0.7, "c_prior24": 0.05,
         "kinds": {"earnings": {"a": 4.2, "b": 0.0}, "target": {"a": 0.8, "b": 0.0},
                   "other": {"a": 0.5, "b": 0.0}}}


@pytest.mark.parametrize("text, want", [
    ("$233.348M", 233.348e6), ("$(0.01)", -0.01), ("$1.2B", 1.2e9), ("$1,350.50", 1350.5),
    ("$-0.05", -0.05), (None, None), ("$abc", None)])
def test_money(text, want):
    got = S.money(text)
    assert got == pytest.approx(want) if want is not None else got is None


@pytest.mark.parametrize("title, topics, n, kind", [
    ("Netskope Q3 Adj. EPS $(0.01) Beats $(0.03) Estimate, Sales $233.348M Beat $228.282M Estimate", [], 1, "earnings"),
    ("NVIDIA Sees Q2 Sales $44.100B-$45.900B vs $45.78B Est", [], 1, "guidance"),
    ("Cerebras Systems Raises FY2026 Sales Guidance from $855.000M-$865.000M to $880.000M-$890.000M vs $867.685M Est", [], 1, "guidance"),
    ("Craig-Hallum Downgrades NVIDIA to Hold, Announces $180 Price Target", [], 1, "rating"),
    ("Wells Fargo Maintains Overweight on Netskope, Raises Price Target to $34", [], 1, "target"),
    ("Why Is Nebius Stock Falling Wednesday?", ["Movers"], 2, "move"),
    ("Netskope shares are trading higher after the company reported better results.", ["WIIM"], 1, "move"),
    ("Shares of AI cloud services companies are trading lower.", ["WIIM"], 6, "move"),
    ("Netskope Appoints Greg Kitchener As CFO", ["Management", "News"], 1, "corporate"),
    ("NVIDIA Officials Subpoenaed by US Department of Justice", ["Legal"], 1, "legal"),
    ("Nvidia Stock Enters Its Coldest Month With Jensen Huang in the Spotlight", ["Tech"], 3, "other"),
    ("Here Are 20 Stocks Moving Premarket", ["Movers"], 9, "roundup"),
])
def test_classify(title, topics, n, kind):
    assert S.classify(title, topics, n) == kind


def test_earnings_sentiment_uses_eps_sign_and_sales_surprise():
    r = S.score("Netskope Q3 Adj. EPS $(0.01) Beats $(0.03) Estimate, Sales $233.348M Beat $228.282M Estimate",
                [], "NTSK", 1, table=TABLE)
    surp = 233.348 / 228.282 - 1
    assert r.sentiment == pytest.approx(0.5 + 0.5 * math.tanh(surp / 0.03), abs=1e-4)
    miss = S.score("Cerebras Systems Q3 Adj. EPS $(0.67) Misses $(0.14) Estimate, Sales $210.800M Miss $214.702M Estimate",
                   [], "CBRS", 1, table=TABLE)
    assert miss.sentiment < -0.5


def test_guidance_prefers_sales_over_eps():
    r = S.score("Netskope Sees Q4 Adj EPS $(0.01) vs $(0.02) Est; Sees Sales $244.000M-$246.000M vs $240.146M Est",
                ["Guidance"], "NTSK", 1, table=TABLE)
    assert r.parts["on_sales"] is True
    assert r.parts["guide_surprise"] == pytest.approx(245 / 240.146 - 1)
    affirm_below = S.score("Nebius Group Affirms FY2026 Sales Guidance of $3.000B-$3.400B vs $3.392B Est",
                           [], "NBIS", 1, table=TABLE)
    assert affirm_below.kind == "guidance" and affirm_below.sentiment < -0.8


def test_target_uses_prior_pt_when_known():
    t = "Wells Fargo Maintains Overweight on Netskope, Raises Price Target to $34"
    assert S.score(t, [], "NTSK", 1, prev_pt=25.0, table=TABLE).sentiment == pytest.approx(
        0.6 * math.tanh((34 / 25 - 1) / 0.25), abs=1e-4)
    assert S.score(t, [], "NTSK", 1, prev_pt=None, table=TABLE).sentiment == 0.3
    keep = S.score("Rosenblatt Reiterates Buy on Nebius Group, Maintains $304 Price Target", [], "NBIS", 1,
                   prev_pt=304.0, table=TABLE)
    assert keep.sentiment == 0.0


def test_lexicon_and_negation():
    assert S.lexicon("Nebius Expands Partner Ecosystem")[0] > 0
    assert S.lexicon("Stock Plunges On Probe")[0] < 0
    assert S.lexicon("Company says it did not miss")[0] > 0       # negator flips the hit
    assert S.lexicon("Jensen Huang Sworn In To Congress")[0] == 0


def test_impact_table_lookup_and_prior_count():
    e = S.score("NVIDIA Q1 Adj. EPS $1.87 Beats $1.76 Estimate, Sales $81.615B Beat $78.796B Estimate",
                [], "NVDA", 1, table=TABLE)
    assert e.impact == pytest.approx(4.2)
    busy = S.score("NVIDIA Q1 Adj. EPS $1.87 Beats $1.76 Estimate, Sales $81.615B Beat $78.796B Estimate",
                   [], "NVDA", 1, table=TABLE, prior24=9)
    assert busy.impact == pytest.approx(4.2 + 0.05 * math.log(10), abs=1e-4)
    assert S.score("Here Are 20 Stocks Moving", [], "NVDA", 9, table=TABLE).impact == 0.0
    # a kind missing from the table falls back to the pooled mean
    assert S.score("NVIDIA Officials Subpoenaed", ["Legal"], "NVDA", 1, table=TABLE).impact == pytest.approx(0.7)
    assert S.expected_impact("other", 0.0, {}) == 0.0              # no table at all


def test_sentiment_is_clipped():
    r = S.score("Beat beats tops record strong surge soars jumps rally", [], "X", 1, table=TABLE)
    assert -1.0 <= r.sentiment <= 1.0
