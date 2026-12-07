"""The GICS crosswalk, offline."""
from __future__ import annotations

import pandas as pd
import pytest

from research.fundamental_ls import gics as G


def _labelled():
    return pd.DataFrame({
        "ticker": ["AAPL", "NVDA", "JPM", "XOM", "PFE", "AMZN", "BRK.B"],
        "name": ["Apple", "Nvidia", "JPMorgan", "Exxon", "Pfizer", "Amazon", "Berkshire"],
        "gics_sector": ["Information Technology", "Information Technology", "Financials", "Energy",
                        "Health Care", "Consumer Discretionary", "Financials"],
        "fund": ["XLK", "XLK", "XLF", "XLE", "XLV", "XLY", "XLF"], "asof": "19-Oct-2026",
    }).assign(symbol_key=lambda d: d["ticker"].str.replace(".", "", regex=False))


def _universe():
    return pd.DataFrame({
        "symbol": ["AAPL", "NVDA", "JPM", "XOM", "PFE", "AMZN", "BRK.B",
                   "AMD", "MU", "WFC", "SMALLPH", "ODDSIC", "NOSIC"],
        "sic": [3571, 3674, 6021, 2911, 2834, 5961, 6331,
                3674, 3674, 6021, 2836, 7372, None],
    })


def test_sector_funds_cover_the_eleven_gics_sectors():
    assert len(G.GICS_SECTORS) == 11 and len(G.SECTOR_FUNDS) == 11


@pytest.mark.parametrize("sic, sector", [
    (2834, "Health Care"), (3674, "Information Technology"), (6798, "Real Estate"),
    (7372, "Information Technology"), (3711, "Consumer Discretionary"), (4911, "Utilities"),
    (5411, "Consumer Staples"), (2911, "Energy"), (6021, "Financials"), (4813, "Communication Services"),
    (None, None), (9999, None),
])
def test_table_sector(sic, sector):
    assert G.table_sector(sic) == sector


def test_assign_gics_uses_exact_labels_then_learned_tiers_then_the_table():
    out = G.assign_gics(_universe(), _labelled()).set_index("symbol")
    assert out.loc["AAPL", "gics_source"] == "ssga" and out.loc["AAPL", "gics_sector"] == "Information Technology"
    assert out.loc["BRK.B", "gics_source"] == "ssga"                      # key joins BRK.B to BRKB
    assert out.loc["AMD", ("gics_sector", "gics_source")].tolist() == ["Information Technology", "sic4"]
    assert out.loc["WFC", ("gics_sector", "gics_source")].tolist() == ["Financials", "sic4"]
    assert out.loc["SMALLPH", ("gics_sector", "gics_source")].tolist() == ["Health Care", "sic3"]  # 283x
    assert out.loc["ODDSIC", ("gics_sector", "gics_source")].tolist() == ["Information Technology", "table"]
    assert pd.isna(out.loc["NOSIC", "gics_sector"]) and out.loc["NOSIC", "gics_source"] == "none"


def test_learned_majority_beats_the_table_when_sp_files_a_code_elsewhere():
    lab = _labelled()
    lab.loc[lab["ticker"] == "AMZN", "sic"] = 5961
    uni = pd.DataFrame({"symbol": ["AMZN", "ETSY"], "sic": [5961, 5961]})
    out = G.assign_gics(uni, lab).set_index("symbol")
    assert out.loc["ETSY", "gics_sector"] == "Consumer Discretionary" and out.loc["ETSY", "gics_source"] == "sic4"


def test_loo_accuracy_reports_per_tier():
    result = G.loo_accuracy(_universe(), _labelled())
    assert result["n"] == 7 and 0 <= result["accuracy"] <= 1
    assert sum(t["n"] for t in result["by_tier"].values()) == 7


def test_parse_holdings_reads_the_state_street_layout(tmp_path):
    rows = [["Fund Name:", "SPDR Technology", None, None, None, None, None, None],
            ["Ticker Symbol:", "XLK"] + [None] * 6,
            ["Holdings:", "As of 19-Oct-2026"] + [None] * 6,
            [None] * 8,
            ["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency"],
            ["NVIDIA CORP", "NVDA", "67066G104", "2379504", 15.1, "-", 100, "USD"],
            ["APPLE INC", "AAPL", "037833100", "2046251", 14.9, "-", 100, "USD"],
            ["US DOLLAR", "-", "-", "-", 0.1, "-", 1, "USD"]]
    path = tmp_path / "xlk.xlsx"
    pd.DataFrame(rows).to_excel(path, header=False, index=False)
    out = G.parse_holdings(path, "XLK", "Information Technology")
    assert list(out["ticker"]) == ["NVDA", "AAPL"] and out["asof"].iloc[0] == "19-Oct-2026"
    assert set(out["gics_sector"]) == {"Information Technology"}
