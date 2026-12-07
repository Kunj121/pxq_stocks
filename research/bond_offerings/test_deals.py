"""Parser tests built from the wording of real filings.

The size reads are the fragile part of this study, so the cases here are the
ones that actually broke a draft of the parser: the two cover layouts, the
multi-currency deal, and Microsoft's own typo.
"""
from __future__ import annotations

import pandas as pd
import pytest

from research.bond_offerings.deals import (
    CLUSTER_GAP, cluster, plain_text, reconcile, regfee_total, size_estimates,
    tranches, trade_date,
)

# The cover headline of Meta's October 2025 supplement, abridged.
META_FWP = (
    "PRICING TERM SHEET META PLATFORMS, INC. October 30, 2025 "
    "$4,000,000,000 4.200% Senior Notes due 2030 "
    "$4,000,000,000 4.600% Senior Notes due 2032 "
    "$6,500,000,000 4.875% Senior Notes due 2035 "
    "$4,500,000,000 5.500% Senior Notes due 2045 "
    "$6,500,000,000 5.625% Senior Notes due 2055 "
    "$4,500,000,000 5.750% Senior Notes due 2065 "
    "Summary of Terms Issuer: Meta Platforms, Inc. Trade Date: October 30, 2025 "
    "Principal Amount: 2030 Notes: $4,000,000,000 2032 Notes: $4,000,000,000 "
    "2035 Notes: $6,500,000,000 2045 Notes: $4,500,000,000 "
    "2055 Notes: $6,500,000,000 2065 Notes: $4,500,000,000"
)

# Amazon's November 2025 term sheet states titles and amounts apart, so the
# amount never sits next to the words "Notes due".
AMZN_FWP = (
    "Final Term Sheet Dated November 17, 2025 Amazon.com, Inc. "
    "3.900% Notes due 2028 4.100% Notes due 2030 4.350% Notes due 2033 "
    "Size: 2028 Notes: $2,500,000,000 2030 Notes: $2,500,000,000 "
    "2033 Notes: $1,500,000,000 Trade Date: November 17, 2025"
)

# Microsoft's January 2017 supplement. "$2,5000,000,000" is in the filing: a
# stray zero that turns a $2.5bn tranche into $25bn. The fee table's Total and
# the cover headline both contradict it.
MSFT_TYPO = (
    "Calculation of Registration Fee "
    "1.850% Notes due 2020 $1,500,000,000 2.400% Notes due 2022 $1,750,000,000 "
    "2.875% Notes due 2024 $2,250,000,000 3.300% Notes due 2027 $4,000,000,000 "
    "4.100% Notes due 2037 $2,500,000,000 4.250% Notes due 2047 $3,000,000,000 "
    "4.500% Notes due 2057 $2,000,000,000 "
    "Total $17,000,000,000 $16,945,257,500 "
    "Prospectus Supplement $17,000,000,000 Microsoft Corporation "
    "$1,500,000,000 1.850% Notes due 2020 $1,750,000,000 2.400% Notes due 2022 "
    "$2,250,000,000 2.875% Notes due 2024 $4,000,000,000 3.300% Notes due 2027 "
    "$2,500,000,000 4.100% Notes due 2037 $3,000,000,000 4.250% Notes due 2047 "
    "$2,000,000,000 4.500% Notes due 2057 "
    "We are offering $1,500,000,000 aggregate principal amount of 1.850% Notes due 2020, "
    "$1,750,000,000 aggregate principal amount of 2.400% Notes due 2022, "
    "$2,250,000,000 aggregate principal amount of 2.875% Notes due 2024, "
    "$4,000,000,000 aggregate principal amount of 3.300% Notes due 2027, "
    "$2,5000,000,000 aggregate principal amount of 4.100% Notes due 2037, "
    "$3,000,000,000 aggregate principal amount of 4.250% Notes due 2047 and "
    "$2,000,000,000 aggregate principal amount of 4.500% Notes due 2057."
)


def test_inline_layout_sums_every_tranche():
    found = tranches(META_FWP)
    inline = found[found["layout"] == "inline"]
    assert len(inline) == 6
    assert inline["amount"].sum() == pytest.approx(30e9)


def test_labelled_layout_is_read_when_amounts_sit_apart_from_titles():
    found = tranches(AMZN_FWP)
    labelled = found[found["layout"] == "labelled"]
    assert len(labelled) == 3
    assert labelled["amount"].sum() == pytest.approx(6.5e9)


def test_restating_a_tranche_does_not_double_count_it():
    # Meta's cover names each tranche twice; the deal is $30bn, not $60bn.
    assert size_estimates(META_FWP)["usd_notional"] == pytest.approx(30e9)


def test_a_stray_digit_loses_to_the_figures_that_outnumber_it():
    estimates = size_estimates(MSFT_TYPO)
    assert estimates["est_regfee"] == pytest.approx(17e9)
    # The $25bn misprint would make this $39.5bn if a lone statement could win.
    assert estimates["est_inline"] == pytest.approx(17e9)
    assert estimates["usd_notional"] == pytest.approx(17e9)


def test_registration_fee_total_ignores_the_fee_itself():
    assert regfee_total(MSFT_TYPO) == pytest.approx(17e9)


def test_floating_rate_tranche_survives_having_no_coupon():
    text = "$1,000,000,000 Floating Rate Notes due 2027 $2,000,000,000 5.000% Notes due 2030"
    found = tranches(text)
    assert found["amount"].sum() == pytest.approx(3e9)


def test_non_dollar_tranches_are_kept_in_their_own_currency():
    text = "€1,500,000,000 3.250% Notes due 2033 £500,000,000 4.000% Notes due 2035"
    by_ccy = tranches(text).groupby("currency")["amount"].sum()
    assert by_ccy["EUR"] == pytest.approx(1.5e9)
    assert by_ccy["GBP"] == pytest.approx(0.5e9)
    # A euro deal must not leak into the dollar size.
    assert size_estimates(text)["usd_notional"] is None


def test_trade_date_is_the_pricing_date_not_the_filing_date():
    assert trade_date(META_FWP) == pd.Timestamp("2025-10-30")
    assert trade_date("no date here") is None


def test_reconcile_prefers_agreement_then_the_fee_table():
    # Two reads that agree are the answer, even with a third disagreeing.
    assert reconcile(17e9, 17.0e9, 42e9) == pytest.approx(17e9)
    # No agreement: the fee table wins, because a fee was computed from it.
    assert reconcile(17e9, 42e9, None) == pytest.approx(17e9)
    # No fee table: the smaller read wins, since a typo adds digits.
    assert reconcile(None, 42e9, 17e9) == pytest.approx(17e9)
    assert reconcile(None, None, None) is None


def test_reconcile_never_returns_a_midpoint_no_read_supports():
    assert reconcile(17e9, 42e9, None) != pytest.approx(29.5e9)


def test_equity_offering_yields_no_tranches():
    text = ("Prospectus Supplement 150,000,000 Shares Meta Platforms, Inc. Class A "
            "Common Stock We are offering 150,000,000 shares of our Class A common stock.")
    assert tranches(text).empty
    assert size_estimates(text)["usd_notional"] is None


def test_small_retail_notes_are_below_the_floor():
    found = tranches("$50,000 1.000% Notes due 2030")
    assert found.empty


def test_cluster_groups_a_deals_filings_and_splits_the_next_deal():
    filings = pd.DataFrame({
        "symbol": ["META"] * 3 + ["META"] * 2 + ["AMZN"],
        "filing_date": pd.to_datetime(
            ["2025-10-30", "2025-10-30", "2025-11-03",   # one deal: launch, price, final
             "2026-04-30", "2026-05-01",                 # the next deal, months later
             "2025-10-31"]),                             # a different issuer, same week
        "form": ["424B2", "FWP", "424B2", "424B2", "FWP", "424B5"],
    })
    out = cluster(filings)
    assert out["deal_id"].nunique() == 3
    meta = out[out["symbol"] == "META"]
    assert meta.iloc[0]["deal_id"] == meta.iloc[2]["deal_id"]
    assert meta.iloc[2]["deal_id"] != meta.iloc[3]["deal_id"]
    assert (out[out["symbol"] == "META"].iloc[:3]["deal_date"]
            == pd.Timestamp("2025-10-30")).all()


def test_cluster_gap_spans_a_weekend():
    # A Friday launch whose final supplement lands on Tuesday is one deal.
    assert CLUSTER_GAP >= pd.Timedelta(days=4)


def test_plain_text_strips_markup_and_entities():
    out = plain_text("<p>$1,000,000,000&nbsp;5.000%  Notes&amp;due 2030</p><script>x</script>")
    assert "script" not in out and "<" not in out
    assert out == "$1,000,000,000 5.000% Notes&due 2030"


class _FakeFetcher:
    """Serves canned document text, keyed by primary document name."""

    def __init__(self, docs: dict[str, str]):
        self.docs = docs

    def text(self, _cik, _accession, doc):
        return self.docs.get(doc)


def _cluster_rows(forms_docs):
    rows = [{"symbol": "META", "cik": 1326801, "group": "tech",
             "deal_date": pd.Timestamp("2025-10-30"), "form": form,
             "filing_date": pd.Timestamp(date), "accession": f"0001193125-25-{i:06d}",
             "primary_doc": doc}
            for i, (form, date, doc) in enumerate(forms_docs)]
    return pd.DataFrame(rows)


def test_one_deal_filed_three_times_is_not_counted_three_times():
    from research.bond_offerings.deals import parse_cluster
    # The preliminary supplement states no amounts; the term sheet and the final
    # supplement each state the whole $30bn deal.
    preliminary = ("Prospectus Supplement META PLATFORMS, INC. $ aggregate principal "
                   "amount of Senior Notes due 2030")
    rows = _cluster_rows([("424B5", "2025-10-30", "prelim.htm"),
                          ("FWP", "2025-10-30", "fwp.htm"),
                          ("424B2", "2025-11-03", "final.htm")])
    out = parse_cluster(rows, _FakeFetcher({
        "prelim.htm": preliminary, "fwp.htm": META_FWP, "final.htm": META_FWP}))
    assert out["usd_notional"] == pytest.approx(30e9)
    assert out["n_tranches"] == 6


def test_the_two_cover_layouts_do_not_double_the_deal():
    from research.bond_offerings.deals import parse_cluster
    # META_FWP carries both layouts for the same six bonds. The inline layout
    # records a coupon and the labelled layout does not, so no key over
    # (currency, coupon, maturity) can collapse them -- which is exactly how an
    # earlier draft turned this $30bn deal into $60bn across 12 tranches.
    both = tranches(META_FWP)
    assert set(both["layout"]) == {"inline", "labelled"}
    assert both["amount"].sum() == pytest.approx(60e9)   # the trap
    out = parse_cluster(_cluster_rows([("FWP", "2025-10-30", "fwp.htm")]),
                        _FakeFetcher({"fwp.htm": META_FWP}))
    assert out["usd_notional"] == pytest.approx(30e9)    # not 60e9
    assert out["n_tranches"] == 6                        # not 12


def test_a_euro_tranche_is_never_added_to_the_dollar_size():
    from research.bond_offerings.deals import parse_cluster
    dollars = "PRICING TERM SHEET $10,000,000,000 4.000% Notes due 2030"
    euros = "PRICING TERM SHEET €3,000,000,000 3.000% Notes due 2033"
    out = parse_cluster(
        _cluster_rows([("424B5", "2025-11-03", "usd.htm"),
                       ("424B5", "2025-11-03", "eur.htm")]),
        _FakeFetcher({"usd.htm": dollars, "eur.htm": euros}))
    assert out["usd_notional"] == pytest.approx(10e9)
    assert "EUR:3000000000" in out["notional_by_ccy"]
    assert "USD:10000000000" in out["notional_by_ccy"]


def test_trade_date_beats_the_filing_date_as_the_event_date():
    from research.bond_offerings.deals import parse_cluster
    # The final supplement is filed on 3 November; the deal priced on 30 October.
    rows = _cluster_rows([("FWP", "2025-11-03", "fwp.htm")])
    out = parse_cluster(rows, _FakeFetcher({"fwp.htm": META_FWP}))
    assert out["trade_date"] == pd.Timestamp("2025-10-30")
    assert out["event_date"] == pd.Timestamp("2025-10-30")


def test_without_a_trade_date_the_first_filing_is_the_event_date():
    from research.bond_offerings.deals import parse_cluster
    out = parse_cluster(
        _cluster_rows([("424B2", "2025-10-30", "d.htm")]),
        _FakeFetcher({"d.htm": "$5,000,000,000 4.000% Notes due 2030"}))
    assert pd.isna(out["trade_date"])
    assert out["event_date"] == pd.Timestamp("2025-10-30")


def test_two_separate_offerings_in_one_cluster_are_flagged():
    from research.bond_offerings.deals import parse_cluster
    out = parse_cluster(
        _cluster_rows([("424B5", "2025-11-03", "a.htm"), ("424B5", "2025-11-05", "b.htm")]),
        _FakeFetcher({"a.htm": "$10,000,000,000 4.000% Notes due 2030",
                      "b.htm": "$6,000,000,000 5.000% Notes due 2040"}))
    # Only the larger is reported, but the shortfall is recorded rather than lost.
    assert out["usd_notional"] == pytest.approx(10e9)
    assert out["size_disagreement"] == pytest.approx(0.6)


# Comcast's October 2018 term sheet, abridged: each tranche states its
# principal and, in a later column, the net proceeds to the issuer.
CMCSA_PROCEEDS = (
    "PRICING TERM SHEET COMCAST CORPORATION "
    "$2,500,000,000 3.700% Notes due 2024 $2,493,600,000 Notes due 2024 "
    "$3,000,000,000 3.950% Notes due 2025 $2,985,810,000 Notes due 2025 "
    "$4,000,000,000 4.150% Notes due 2028 $3,982,000,000 Notes due 2028"
)


def test_a_net_proceeds_column_is_not_a_second_tranche():
    found = tranches(CMCSA_PROCEEDS)
    inline = found[found["layout"] == "inline"]
    assert len(inline) == 3
    assert inline["amount"].sum() == pytest.approx(9.5e9)
    assert inline["coupon"].notna().all()


def test_a_floating_rate_tranche_at_its_own_maturity_still_survives():
    text = ("$1,000,000,000 Floating Rate Notes due 2027 "
            "$2,000,000,000 5.000% Notes due 2030 $1,990,000,000 Notes due 2030")
    found = tranches(text)
    inline = found[found["layout"] == "inline"]
    assert len(inline) == 2
    assert inline["amount"].sum() == pytest.approx(3e9)


def test_floating_and_fixed_at_the_same_maturity_both_survive():
    # CVS's 2018 Aetna financing paired floating and fixed notes at 2020 and
    # 2021. Reading the pair as a duplicated column loses $2bn of a $40bn deal.
    text = ("$1,000,000,000 Floating Rate Notes due 2020 "
            "$3,000,000,000 3.350% Notes due 2020 "
            "$1,000,000,000 Floating Rate Notes due 2021 "
            "$2,000,000,000 3.875% Notes due 2021")
    inline = tranches(text).query("layout == 'inline'")
    assert len(inline) == 4
    assert inline["amount"].sum() == pytest.approx(7e9)
    assert int(inline["floating"].sum()) == 2


def test_a_fee_table_with_no_tranches_does_not_become_a_deal():
    from research.bond_offerings.deals import parse_cluster
    # A subtotal with no tranche list behind it cannot be checked, so it is
    # not reported as a deal size.
    out = parse_cluster(
        _cluster_rows([("424B5", "2025-11-03", "a.htm")]),
        _FakeFetcher({"a.htm": "Calculation of Registration Fee Total $18,000,000,000"}))
    assert out["usd_notional"] is None


# Alphabet's November 2025 term sheet states four money columns in the same
# labelled shape. Only the principal-amount one is the deal.
GOOGL_COLUMNS = (
    "PRICING TERM SHEET Alphabet Inc. Trade Date: November 3, 2025 "
    "Aggregate Principal Amount: 2028 Notes: $1,000,000,000 "
    "2030 Notes: $2,500,000,000 2035 Notes: $3,500,000,000 "
    "Public Offering Price: 2028 Notes: 99.812% of principal amount "
    "Underwriting Discounts: 2028 Notes: 0.150% of the principal amount "
    "Proceeds Net of Aggregate Underwriting Discount (before expenses): "
    "2028 Notes: $997,640,000 2030 Notes: $2,494,075,000 2035 Notes: $3,484,740,000"
)


def test_labelled_layout_reads_principal_not_net_proceeds():
    labelled = tranches(GOOGL_COLUMNS).query("layout == 'labelled'")
    assert len(labelled) == 3
    assert labelled["amount"].sum() == pytest.approx(7e9)
    # The proceeds column is $20.6m lower in total; picking it up would shade
    # every tranche down by its own underwriting fee.
    assert 997_640_000 not in set(labelled["amount"])


def test_an_identified_tranche_list_outranks_a_stray_total():
    # Alphabet's final supplement sums to the $17.5bn deal while a Total
    # elsewhere on the page reads $3.97bn. The tranche list must win.
    assert reconcile(3.974e9, 17.5e9, None, inline_identified=True) == pytest.approx(17.5e9)
    # Without that identification the fee table still wins, as before.
    assert reconcile(17e9, 42e9, None, inline_identified=False) == pytest.approx(17e9)


def test_identification_requires_every_tranche_to_be_named():
    identified = size_estimates(META_FWP)["inline_identified"]
    assert identified is True
    # A bare amount next to "Notes due" is not an identified tranche.
    assert size_estimates("$5,000,000,000 Notes due 2030")["inline_identified"] is False
