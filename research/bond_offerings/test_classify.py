"""Tests for the proceeds label and the earnings-proximity flag.

The proceeds label exists to separate deals that fund something new from deals
that move money around, so the cases that matter are the ones where a single
keyword would mislead: boilerplate that mentions capital expenditure without
committing to it, and a refinancing that mentions an acquisition in passing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.bond_offerings.classify import (
    EARNINGS_EXCLUSION, flag_earnings, use_of_proceeds,
)

BOILERPLATE = ("Use of Proceeds We intend to use the net proceeds from this offering "
               "for general corporate purposes, which may include capital expenditures, "
               "working capital and the repayment of outstanding indebtedness.")
EARMARKED = ("Use of Proceeds We intend to use the net proceeds to fund the design, "
             "construction and equipping of data center facilities and related "
             "capital expenditures.")
ACQUISITION = ("Use of Proceeds We intend to use the net proceeds to finance a portion "
               "of the cash consideration for our pending acquisition of Activision "
               "Blizzard, Inc.")
REFI = ("Use of Proceeds The net proceeds will be used to repay at maturity our "
        "outstanding 3.500% notes due 2026 and to repay commercial paper.")


def test_boilerplate_capex_is_not_an_earmark():
    # Nearly every supplement says this. Reading it as a capex deal would
    # label the whole sample capex and leave nothing to compare against.
    label, _evidence, mentions = use_of_proceeds(BOILERPLATE)
    assert label == "general"
    # The mention is still recorded, because the two questions are different.
    assert mentions["mentions_capex"]


def test_an_actual_earmark_is_labelled_capex():
    label, evidence, _ = use_of_proceeds(EARMARKED)
    assert label == "capex"
    assert "data center" in evidence


def test_acquisition_outranks_the_boilerplate_it_sits_next_to():
    text = ACQUISITION + " and for general corporate purposes."
    label, _evidence, mentions = use_of_proceeds(text)
    assert label == "acquisition"
    assert mentions["mentions_acquisition"]


def test_refinancing_is_separated_from_new_money():
    label, _evidence, mentions = use_of_proceeds(REFI)
    assert label == "refinancing"
    assert mentions["mentions_refi"]
    assert not mentions["mentions_capex"]


def test_label_reads_the_section_not_the_whole_document():
    # "acquisition" appears in a risk factor far from the proceeds section; the
    # deal is a refinancing and must be labelled one.
    text = ("Risk Factors Our pending acquisition may not close on the expected terms. "
            + REFI)
    assert use_of_proceeds(text)[0] == "refinancing"


def test_missing_section_falls_back_to_the_cover():
    label, _evidence, _ = use_of_proceeds(
        "PRICING TERM SHEET $1,000,000,000 5.000% Notes due 2030 "
        "Proceeds will be applied to general corporate purposes.")
    assert label == "general"


def test_unknown_when_nothing_states_a_use():
    label, evidence, mentions = use_of_proceeds("$1,000,000,000 5.000% Notes due 2030")
    assert label == "unknown" and evidence == ""
    assert not any(mentions.values())


def test_earnings_distance_is_counted_in_sessions_not_calendar_days():
    sessions = pd.bdate_range("2025-10-01", periods=60)
    # Friday print, Monday deal: one session apart, three calendar days.
    friday, monday = pd.Timestamp("2025-10-24"), pd.Timestamp("2025-10-27")
    out = flag_earnings(
        pd.DataFrame({"symbol": ["META"], "event_date": [monday]}),
        {"META": pd.DatetimeIndex([friday])}, sessions)
    assert out["days_from_earnings"].iloc[0] == 1
    assert bool(out["near_earnings"].iloc[0])


def test_a_deal_well_clear_of_a_print_is_not_flagged():
    sessions = pd.bdate_range("2025-01-01", periods=300)
    out = flag_earnings(
        pd.DataFrame({"symbol": ["AAPL"], "event_date": [pd.Timestamp("2025-06-02")]}),
        {"AAPL": pd.DatetimeIndex([pd.Timestamp("2025-01-30")])}, sessions)
    assert out["days_from_earnings"].iloc[0] > EARNINGS_EXCLUSION
    assert not bool(out["near_earnings"].iloc[0])


def test_distance_is_signed_so_before_and_after_can_be_told_apart():
    sessions = pd.bdate_range("2025-01-01", periods=300)
    print_day = pd.Timestamp("2025-04-30")
    events = pd.DataFrame({"symbol": ["MSFT", "MSFT"],
                           "event_date": [pd.Timestamp("2025-04-28"),
                                          pd.Timestamp("2025-05-02")]})
    out = flag_earnings(events, {"MSFT": pd.DatetimeIndex([print_day])}, sessions)
    assert out["days_from_earnings"].iloc[0] < 0   # priced before the print
    assert out["days_from_earnings"].iloc[1] > 0   # priced after it


def test_nearest_print_wins_when_several_are_in_range():
    sessions = pd.bdate_range("2025-01-01", periods=300)
    out = flag_earnings(
        pd.DataFrame({"symbol": ["X"], "event_date": [pd.Timestamp("2025-05-01")]}),
        {"X": pd.DatetimeIndex([pd.Timestamp("2025-01-30"),
                                pd.Timestamp("2025-04-30")])}, sessions)
    assert out["days_from_earnings"].iloc[0] == 1


def test_issuer_with_no_cached_prints_is_nan_not_flagged():
    sessions = pd.bdate_range("2025-01-01", periods=300)
    out = flag_earnings(
        pd.DataFrame({"symbol": ["NEW"], "event_date": [pd.Timestamp("2025-06-02")]}),
        {}, sessions)
    assert np.isnan(out["days_from_earnings"].iloc[0])
    assert not bool(out["near_earnings"].iloc[0])


def test_the_purpose_stated_first_is_the_operative_one():
    # Same two categories in both sentences, opposite order, opposite label.
    general_first = ("Use of Proceeds for general corporate purposes, which may "
                     "include the repayment of outstanding indebtedness.")
    refi_first = ("Use of Proceeds to repay outstanding indebtedness and for "
                  "general corporate purposes.")
    assert use_of_proceeds(general_first)[0] == "general"
    assert use_of_proceeds(refi_first)[0] == "refinancing"


# A prospectus names the section in two tables of contents before the section
# itself. Reading from the first occurrence yields page numbers.
WITH_TOC = (
    "Table of Contents Prospectus Supplement Summary S-1 Risk Factors S-5 "
    "Use of Proceeds S-8 Capitalization S-9 Description of Notes S-10 Underwriting S-22 "
    "Use of Proceeds 4 Description of Debt Securities 5 Plan of Distribution 16 "
    "NOTICE TO INVESTORS We have not authorized anyone to provide information. "
    "Use of Proceeds We intend to use the net proceeds from the offering to fund the "
    "construction of data center facilities and related capital expenditures."
)


def test_table_of_contents_entries_are_skipped():
    from research.bond_offerings.classify import proceeds_passage
    passage = proceeds_passage(WITH_TOC)
    assert passage.lstrip().startswith("We intend to use")
    assert "Capitalization S-9" not in passage


def test_the_real_section_is_what_gets_labelled():
    # Reading from the first heading returns page numbers and no label at all.
    assert use_of_proceeds(WITH_TOC)[0] == "capex"


def test_a_general_purpose_deal_behind_a_toc_is_still_general():
    text = ("Use of Proceeds S-8 Capitalization S-9 "
            "Use of Proceeds We intend to use the net proceeds from the offering "
            "for general corporate purposes.")
    assert use_of_proceeds(text)[0] == "general"


def test_a_contents_line_is_recognised_by_its_page_reference():
    from research.bond_offerings.classify import proceeds_passage
    # Distance cannot be the test: here the contents line sits a few words from
    # the section, as it does in an abridged filing.
    for reference in ("S-8", "4", "iv", "... 12"):
        text = (f"Use of Proceeds {reference} Capitalization S-9 "
                "Use of Proceeds The net proceeds will be used for general corporate purposes.")
        assert proceeds_passage(text).lstrip().startswith("The net proceeds"), reference


def test_a_cross_reference_does_not_become_the_passage():
    # "See 'Use of Proceeds.'" is prose about proceeds but states nothing.
    text = ('Use of Proceeds We intend to use the net proceeds for general corporate '
            'purposes. See “Use of Proceeds.” Governing Law State of New York.')
    from research.bond_offerings.classify import proceeds_passage
    assert proceeds_passage(text).lstrip().startswith("We intend to use")
