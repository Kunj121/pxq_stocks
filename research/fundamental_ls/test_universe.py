"""Filters, name normalisation, the CIK mapping and the industry map."""
from __future__ import annotations

import pandas as pd
import pytest

from research.fundamental_ls import universe as U


def test_fund_words_mirror_the_hf_selector():
    from research.hf_risk_mispricing import select_universe as hf
    assert U.FUND_WORDS == hf.FUND_WORDS


@pytest.mark.parametrize("raw, norm", [
    ("Apple Inc.", "APPLE"),
    ("ACTIVISION BLIZZARD,\xa0INC.", "ACTIVISION BLIZZARD"),
    ("The Kroger Co.", "KROGER"),
    ("Alphabet Inc. Class A Common Stock", "ALPHABET"),
    ("SVB FINANCIAL GROUP", "SVB FINANCIAL"),
    ("Twitter, Inc. Common Stock", "TWITTER"),
    ("AT&T Inc.", "AT AND T"),
    ("Williams-Sonoma, Inc.", "WILLIAMS SONOMA"),
])
def test_normalise_name(raw, norm):
    assert U.normalise_name(raw) == norm


def test_symbol_key_joins_alpaca_and_sec_spellings():
    assert U.symbol_key("BRK.B") == U.symbol_key("BRK-B") == "BRKB"


@pytest.mark.parametrize("symbol, name, expected", [
    ("ABC.WS", "ABC Corp Warrant", True),
    ("ABC", "ABC Corp 7.5% Senior Notes due 2027", True),
    ("ABC", "ABC Acquisition Corp Units", True),
    ("ABC", "ABC Corp Rights", True),
    ("URI", "United Rentals Inc. Common Stock", False),
    ("BRK.B", "Berkshire Hathaway Inc. Class B", False),
])
def test_is_non_common(symbol, name, expected):
    assert U.is_non_common(symbol, name) is expected


@pytest.mark.parametrize("sic, industry", [(3674, 6), (6021, 11), (2834, 10), (2911, 4), (5411, 9),
                                           (3571, 6), (None, 12), (9999, 12)])
def test_ff12(sic, industry):
    assert U.ff12(sic) == industry


def _assets():
    return pd.DataFrame({
        "symbol": ["AAPL", "SPY", "ABC.WS", "OTCX", "DEAD", "GOOGL"],
        "name": ["Apple Inc. Common Stock", "SPDR S&P 500 ETF Trust", "ABC Warrant",
                 "OTC Thing", "Dead Co Common Stock", "Alphabet Inc. Class A Common Stock"],
        "exchange": ["NASDAQ", "ARCA", "NYSE", "OTC", "NYSE", "NASDAQ"],
        "status": ["active", "active", "active", "active", "inactive", "active"],
        "tradable": [True, True, True, True, False, True],
        "shortable": [True, True, False, False, False, True],
        "symbol_reused": [False] * 6,
    })


def test_candidates_keep_common_stock_on_the_three_exchanges():
    cands = U.candidates(_assets())
    assert list(cands["symbol"]) == ["AAPL", "DEAD", "GOOGL"]
    assert cands.set_index("symbol").loc["DEAD", "name_norm"] == "DEAD"


def test_map_by_ticker_then_manual_override(monkeypatch):
    cands = U.candidates(_assets())
    sec = pd.DataFrame({"cik": [320193, 1652044], "name": ["Apple Inc.", "Alphabet Inc."],
                        "ticker": ["AAPL", "GOOGL"], "exchange": ["Nasdaq", "Nasdaq"]})
    monkeypatch.setattr(U, "MANUAL_CIK", {"DEAD": 999})
    uni = U.map_by_ticker(cands, sec).set_index("symbol")
    assert uni.loc["AAPL", "cik"] == 320193 and uni.loc["AAPL", "match_method"] == "ticker"
    assert uni.loc["DEAD", "cik"] == 999 and uni.loc["DEAD", "match_method"] == "manual"


class FakeEdgar:
    """Submissions only, from a dict. Enough for confirm_filer."""

    def __init__(self, subs: dict[int, dict]) -> None:
        self.subs = subs

    def submissions(self, cik, force=False):
        return self.subs.get(int(cik), {"_not_found": True})


def _sub(cik, tickers, dates):
    return {"cik": cik, "name": "X", "tickers": tickers, "exchanges": [],
            "filings": {"recent": {"form": ["10-Q"] * len(dates), "filingDate": dates}}}


def test_map_by_name_confirms_against_the_filing_window():
    unmatched = pd.DataFrame({"symbol": ["TWTR", "AMBI", "LIVE"],
                              "symbol_key": ["TWTR", "AMBI", "LIVE"],
                              "name_norm": ["TWITTER", "AMBIGUOUS", "LIVE CO"]})
    index = pd.DataFrame({"cik": [1418091, 11, 12, 13], "name": ["TWITTER, INC.", "AMBIGUOUS INC",
                                                                  "AMBIGUOUS CORP", "LIVE CO INC"],
                          "name_norm": ["TWITTER", "AMBIGUOUS", "AMBIGUOUS", "LIVE CO"]})
    windows = pd.DataFrame({"first_date": pd.to_datetime(["2016-01-04"] * 3),
                            "last_date": pd.to_datetime(["2022-10-27", "2020-01-01", "2020-01-01"])},
                           index=["TWTR", "AMBI", "LIVE"])
    edgar = FakeEdgar({1418091: _sub(1418091, [], ["2022-07-26", "2022-10-27"]),
                       11: _sub(11, [], ["2019-05-01"]), 12: _sub(12, [], ["2019-05-01"]),
                       13: _sub(13, ["OTHR"], ["2019-05-01"])})
    out = U.map_by_name(unmatched, index, edgar, windows).set_index("symbol")
    assert out.loc["TWTR", "cik"] == 1418091 and out.loc["TWTR", "match_method"] == "name_exact"
    assert out.loc["AMBI", "match_method"] == "none" and "ambiguous" in out.loc["AMBI", "candidates"]
    assert out.loc["LIVE", "match_method"] == "none" and "files under" in out.loc["LIVE", "candidates"]


def test_map_by_name_rejects_a_filer_with_no_report_in_the_window():
    unmatched = pd.DataFrame({"symbol": ["OLD"], "symbol_key": ["OLD"], "name_norm": ["OLD CO"]})
    index = pd.DataFrame({"cik": [5], "name": ["OLD CO INC"], "name_norm": ["OLD CO"]})
    windows = pd.DataFrame({"first_date": [pd.Timestamp("2016-01-04")],
                            "last_date": [pd.Timestamp("2017-01-01")]}, index=["OLD"])
    edgar = FakeEdgar({5: _sub(5, [], ["2010-05-01"])})
    out = U.map_by_name(unmatched, index, edgar, windows)
    assert out.iloc[0]["match_method"] == "none"


def test_closest_names_uses_the_cutoff():
    pool = ["TWITTER", "TWITTER MEDIA", "AMAZON"]
    hits = U.closest_names("TWITER", pool, cutoff=0.8)       # one typo away
    assert hits and hits[0][0] == "TWITTER"
    assert U.closest_names("ZZZ", pool) == []


def test_frames_name_index_unions_periods():
    class Edgar:
        def frame(self, concept, period):
            rows = {"CY2015Q4I": [(1, "FIRST NAME INC")], "CY2020Q4I": [(1, "SECOND NAME INC"), (2, "B CO")]}
            data = rows.get(period, [])
            return pd.DataFrame(data, columns=["cik", "entityName"]).assign(end=None, val=None, accn=None, period=period)
    index = U.frames_name_index(Edgar(), years=(2015, 2020), quarters=("Q4I",))
    assert set(zip(index["cik"], index["name_norm"])) == {(1, "FIRST NAME"), (1, "SECOND NAME"), (2, "B")}


# -- document-derived tickers --------------------------------------------------


def test_ticker_from_documents_votes_across_reports():
    meta = {"primary_docs": [("10-K", "sivb-20221231.htm"), ("10-Q", "sivb-20220930.htm"),
                             ("10-Q", "form10q.htm"), ("10-K", "dish-20241231x10k.htm")]}
    assert U.ticker_from_documents(meta) == ("SIVB", 2)
    assert U.ticker_from_documents({"primary_docs": [("10-K", "none-20221231.htm")]}) == (None, 0)
    assert U.ticker_from_documents({}) == (None, 0)


@pytest.mark.parametrize("doc, ticker", [
    ("rht-10kq4fy19.htm", "RHT"),              # Red Hat
    ("esrx-12312017x10k.htm", "ESRX"),         # Express Scripts
    ("andv201710-k.htm", "ANDV"),              # Andeavor
    ("agn-10q_20191231.htm", "AGN"),           # Allergan
    ("mon-20170831x10k.htm", "MON"),           # Monsanto
    ("wp-20181231x10k.htm", "WP"),             # Worldpay
    ("apc201810k-10k.htm", "APC"),             # Anadarko 2018
    ("a12312018new10-k.htm", None),            # First Data: generic prefix
    ("a10k2018.htm", None),                    # Tableau: generic prefix
    ("d123456d10k.htm", None),                 # printer-style name
    ("form10-k.htm", None),
    ("fy2019-10k.htm", None),
    ("ck0001234567-10k.htm", None),
    ("tsla-10k_20201231.htm", "TSLA"),
])
def test_ticker_from_documents_variants(doc, ticker):
    meta = {"primary_docs": [("10-K", doc), ("10-K", doc)]}
    assert U.ticker_from_documents(meta)[0] == ticker


def _sub_docs(cik, name, docs, dates, tickers=()):
    return {"cik": cik, "name": name, "tickers": list(tickers), "exchanges": [],
            "filings": {"recent": {"form": ["10-K"] * len(docs), "filingDate": dates,
                                   "primaryDocument": docs}}}


def test_discover_delisted_derives_confirms_and_rejects():
    index = pd.DataFrame({"cik": [719739, 5, 6, 7], "name": ["SVB FINANCIAL GROUP", "REUSED CO",
                                                             "SHELL CO", "ALSO SIVB CO"],
                          "name_norm": ["SVB FINANCIAL", "REUSED", "SHELL", "ALSO SIVB"]})
    edgar = FakeEdgar({
        719739: _sub_docs(719739, "SVB FINANCIAL GROUP", ["sivb-20221231.htm", "sivb-20211231.htm"],
                          ["2023-02-24", "2022-03-01"]),
        5: _sub_docs(5, "REUSED CO", ["aapl-20151231.htm", "aapl-20141231.htm"], ["2016-02-01", "2015-02-01"]),
        6: _sub_docs(6, "SHELL CO", ["form10k.htm"], ["2019-01-01"]),
        7: _sub_docs(7, "ALSO SIVB CO", ["sivb-20101231.htm", "sivb-20091231.htm"], ["2011-02-01", "2010-02-01"]),
    })
    cands, rejected = U.discover_delisted(edgar, index, known_ciks=[320193], known_symbols=["AAPL"])
    assert list(cands["symbol"]) == ["SIVB"] and cands.iloc[0]["cik"] == 719739
    assert cands.iloc[0]["last_report"] == pd.Timestamp("2023-02-24")
    reasons = dict(zip(rejected["cik"], rejected["reason"]))
    assert "owned by a mapped filer" in reasons[5]
    assert "no ticker" in reasons[6]
    assert "another delisted filer" in reasons[7]


def test_discover_delisted_honours_a_symbol_subset():
    index = pd.DataFrame({"cik": [1, 2], "name": ["A CO", "B CO"], "name_norm": ["A", "B"]})
    edgar = FakeEdgar({1: _sub_docs(1, "A CO", ["aaa-20201231.htm"] * 2, ["2021-02-01", "2020-02-01"]),
                       2: _sub_docs(2, "B CO", ["bbb-20201231.htm"] * 2, ["2021-02-01", "2020-02-01"])})
    cands, _ = U.discover_delisted(edgar, index, known_ciks=[], known_symbols=[], symbols=["BBB"])
    assert list(cands["symbol"]) == ["BBB"]


def test_confirm_with_bars_needs_overlap_with_the_reporting_window():
    cands = pd.DataFrame({"symbol": ["SIVB", "GONE", "WRONG"],
                          "first_report": pd.to_datetime(["2010-01-01", "2010-01-01", "2010-01-01"]),
                          "last_report": pd.to_datetime(["2023-02-24", "2012-01-01", "2012-01-01"])})
    spans = pd.DataFrame({"first_date": pd.to_datetime(["2016-01-04", "2018-01-04"]),
                          "last_date": pd.to_datetime(["2023-03-09", "2026-01-01"])},
                         index=["SIVB", "WRONG"])
    ok = U.confirm_with_bars(cands, spans)
    assert list(ok) == [True, False, False]


def test_discover_delisted_skips_live_filers_outside_the_candidate_set():
    index = pd.DataFrame({"cik": [9], "name": ["OTC LIVE CO"], "name_norm": ["OTC LIVE"]})
    edgar = FakeEdgar({9: _sub_docs(9, "OTC LIVE CO", ["otcl-20231231.htm"] * 2,
                                    ["2024-02-01", "2023-02-01"], tickers=["OTCL"])})
    cands, rejected = U.discover_delisted(edgar, index, known_ciks=[], known_symbols=[])
    assert cands.empty and "live filer" in rejected.iloc[0]["reason"]


@pytest.mark.parametrize("symbol, name", [
    ("003CVR016", "CONTRA ABIOMED INC"),
    ("004ESC018", "ESC ACETO CHEM INC COM"),
    ("007975113", "WTS AETERNA ZENTARIS INC"),
    ("0029900E0", "ATI Physical Therapy, Inc. Contra (underlying symbol ATIP; DTC CA ID 147476171)"),
    ("78500B403", "SVB FINANCIAL GROUP"),
])
def test_placeholder_symbols_are_not_common_stock(symbol, name):
    assert U.is_non_common(symbol, name)


def test_real_tickers_pass_the_symbol_check():
    for symbol, name in [("AAPL", "Apple Inc. Common Stock"), ("BRK.B", "Berkshire Hathaway Inc. Class B"),
                         ("XEC", "CIMAREX ENERGY CO")]:
        assert not U.is_non_common(symbol, name)
