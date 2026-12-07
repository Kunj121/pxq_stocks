"""GICS sectors for the universe.

GICS is proprietary (MSCI and S&P) and none of the repo's data sources serve
it. What is public is the constituent list of each Select Sector SPDR: State
Street publishes the holdings of XLK, XLF, XLV, ... daily, and membership in
one of those eleven funds *is* the fund's GICS sector. Together they hold the
S&P 500, so that gives an exact sector for the large caps.

Everything else gets a sector inferred from its SIC code, in three tiers:

``sic4`` / ``sic3`` / ``sic2``
    The majority GICS sector among the labelled names that share the 4-, 3-
    or 2-digit SIC prefix — learned from the data, so a code that S&P files
    under an unexpected sector follows S&P, not a textbook.
``table``
    A hand-written map from SIC major groups to GICS for codes with no
    labelled representative.

``gics_source`` records which tier each name came from, and
:func:`loo_accuracy` says how often the inferred tiers reproduce the exact
label on the names that have one. The mapping is today's: GICS has been
restructured twice in the sample (Communication Services in 2018, the 2023
reshuffle), and a point-in-time sector history is not available for free.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import httpx
import pandas as pd

from backtest.writers import write_frame

from . import DATA
from .universe import symbol_key

log = logging.getLogger(__name__)

SECTOR_FUNDS = {
    "XLK": "Information Technology", "XLF": "Financials", "XLV": "Health Care",
    "XLY": "Consumer Discretionary", "XLP": "Consumer Staples", "XLE": "Energy",
    "XLI": "Industrials", "XLB": "Materials", "XLU": "Utilities", "XLRE": "Real Estate",
    "XLC": "Communication Services",
}
GICS_SECTORS = tuple(dict.fromkeys(SECTOR_FUNDS.values()))
HOLDINGS_URL = ("https://www.ssga.com/us/en/intermediary/library-content/products/"
                "fund-data/etfs/us/holdings-daily-us-en-{fund}.xlsx")
_TICKER = re.compile(r"^[A-Z][A-Z.]{0,6}$")

#: SIC major group (first two digits) -> GICS sector, the textbook crosswalk,
#: used only where no labelled name shares the code. Overrides below catch the
#: 4-digit codes that cut across a major group.
SIC_MAJOR_GROUP = {
    1: "Consumer Staples", 2: "Consumer Staples", 7: "Consumer Staples", 8: "Materials",
    9: "Consumer Staples", 10: "Materials", 12: "Energy", 13: "Energy", 14: "Materials",
    15: "Industrials", 16: "Industrials", 17: "Industrials",
    20: "Consumer Staples", 21: "Consumer Staples", 22: "Consumer Discretionary",
    23: "Consumer Discretionary", 24: "Materials", 25: "Consumer Discretionary", 26: "Materials",
    27: "Communication Services", 28: "Materials", 29: "Energy", 30: "Consumer Discretionary",
    31: "Consumer Discretionary", 32: "Materials", 33: "Materials", 34: "Industrials",
    35: "Industrials", 36: "Information Technology", 37: "Industrials",
    38: "Health Care", 39: "Consumer Discretionary",
    40: "Industrials", 41: "Industrials", 42: "Industrials", 44: "Industrials", 45: "Industrials",
    46: "Energy", 47: "Industrials", 48: "Communication Services", 49: "Utilities",
    50: "Industrials", 51: "Consumer Staples", 52: "Consumer Discretionary",
    53: "Consumer Discretionary", 54: "Consumer Staples", 55: "Consumer Discretionary",
    56: "Consumer Discretionary", 57: "Consumer Discretionary", 58: "Consumer Discretionary",
    59: "Consumer Discretionary",
    60: "Financials", 61: "Financials", 62: "Financials", 63: "Financials", 64: "Financials",
    65: "Real Estate", 67: "Financials",
    70: "Consumer Discretionary", 72: "Consumer Discretionary", 73: "Information Technology",
    75: "Industrials", 76: "Industrials", 78: "Communication Services",
    79: "Consumer Discretionary", 80: "Health Care", 81: "Industrials",
    82: "Consumer Discretionary", 83: "Health Care", 87: "Industrials", 89: "Industrials",
}
#: 4-digit ranges that belong elsewhere than their major group.
SIC_OVERRIDES = (
    ((2830, 2839), "Health Care"),          # pharma, biotech
    ((3570, 3579), "Information Technology"),  # computers, peripherals
    ((3600, 3629), "Industrials"),          # electrical equipment
    ((3690, 3699), "Industrials"),
    ((3711, 3716), "Consumer Discretionary"),  # autos, parts
    ((3720, 3729), "Industrials"),          # aerospace
    ((3790, 3799), "Consumer Discretionary"),  # RVs, trailers
    ((3812, 3812), "Industrials"),          # defense electronics
    ((3820, 3829), "Information Technology"),  # instruments
    ((3840, 3851), "Health Care"),          # medical devices
    ((3860, 3873), "Consumer Discretionary"),
    ((4812, 4813), "Communication Services"),
    ((4911, 4961), "Utilities"),
    ((5000, 5099), "Industrials"),
    ((5047, 5047), "Health Care"),          # medical distributors
    ((5122, 5122), "Health Care"),          # drug distributors
    ((5140, 5149), "Consumer Staples"),
    ((5900, 5912), "Consumer Staples"),     # drug stores
    ((6035, 6036), "Financials"),
    ((6798, 6798), "Real Estate"),          # REITs
    ((7370, 7379), "Information Technology"),  # software, IT services
    ((7310, 7319), "Communication Services"),  # advertising
    ((7812, 7841), "Communication Services"),  # movies, media
    ((7990, 7999), "Consumer Discretionary"),  # casinos, leisure
    ((8700, 8749), "Industrials"),
)


# -- labelled names from State Street ------------------------------------------


def fetch_sector_holdings(cache_dir: Path | None = None, *, force: bool = False,
                          timeout: float = 60.0) -> pd.DataFrame:
    """Constituents of the eleven Select Sector SPDRs: ``ticker, name, gics_sector, fund, asof``."""
    cache_dir = Path(cache_dir or DATA / "gics")
    cache_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True,
                      timeout=timeout) as client:
        for fund, sector in SECTOR_FUNDS.items():
            path = cache_dir / f"{fund.lower()}_{date.today().isoformat()}.xlsx"
            if not path.is_file() or force:
                response = client.get(HOLDINGS_URL.format(fund=fund.lower()))
                response.raise_for_status()
                path.write_bytes(response.content)
            rows.append(parse_holdings(path, fund, sector))
    out = pd.concat(rows, ignore_index=True)
    out["symbol_key"] = out["ticker"].map(symbol_key)
    log.info("gics: %d constituents across %d sector funds as of %s", len(out),
             out["fund"].nunique(), out["asof"].iloc[0] if len(out) else "n/a")
    return out


def parse_holdings(path: Path, fund: str, sector: str) -> pd.DataFrame:
    """One State Street holdings workbook -> equity rows with the fund's sector."""
    raw = pd.read_excel(path, header=None)
    first = raw.iloc[:, 0].astype(str).str.strip().str.lower()
    asof = ""
    if (first == "holdings:").any():
        asof = str(raw.loc[first == "holdings:"].iloc[0, 1]).replace("As of ", "").strip()
    header = raw.index[first == "name"][0]
    frame = pd.read_excel(path, header=header)
    frame = frame[frame["Ticker"].astype(str).str.match(_TICKER)]
    return pd.DataFrame({"ticker": frame["Ticker"].astype(str), "name": frame["Name"].astype(str),
                         "gics_sector": sector, "fund": fund, "asof": asof})


# -- SIC crosswalk -------------------------------------------------------------


def table_sector(sic: int | float | None) -> str | None:
    """The hand-written SIC -> GICS sector, overrides first."""
    if sic is None or pd.isna(sic):
        return None
    code = int(sic)
    for (lo, hi), sector in SIC_OVERRIDES:
        if lo <= code <= hi:
            return sector
    return SIC_MAJOR_GROUP.get(code // 100)


def learn_crosswalk(sic: pd.Series, sector: pd.Series) -> dict[str, dict[int, str]]:
    """Majority sector per 4-, 3- and 2-digit SIC prefix among labelled names."""
    frame = pd.DataFrame({"sic": pd.to_numeric(sic, errors="coerce"), "sector": sector}).dropna()
    frame["sic"] = frame["sic"].astype(int)
    out: dict[str, dict[int, str]] = {}
    for level, divisor in (("sic4", 1), ("sic3", 10), ("sic2", 100)):
        key = frame["sic"] // divisor
        majority = (frame.groupby(key)["sector"]
                         .agg(lambda s: s.value_counts().idxmax()))
        out[level] = majority.to_dict()
    return out


def infer_sector(sic: int | float | None, crosswalk: dict[str, dict[int, str]]) -> tuple[str | None, str]:
    """Sector and the tier it came from, for one SIC code."""
    if sic is None or pd.isna(sic):
        return None, "none"
    code = int(sic)
    for level, divisor in (("sic4", 1), ("sic3", 10), ("sic2", 100)):
        hit = crosswalk.get(level, {}).get(code // divisor)
        if hit is not None:
            return hit, level
    table = table_sector(code)
    return (table, "table") if table else (None, "none")


def assign_gics(universe: pd.DataFrame, labelled: pd.DataFrame) -> pd.DataFrame:
    """Add ``gics_sector`` and ``gics_source`` to the universe.

    Exact labels first (``ssga``), then the learned SIC tiers, then the table.
    """
    uni = universe.copy()
    exact = labelled.drop_duplicates("symbol_key").set_index("symbol_key")["gics_sector"]
    keys = uni["symbol"].map(symbol_key)
    uni["gics_sector"] = keys.map(exact)
    uni["gics_source"] = uni["gics_sector"].notna().map({True: "ssga", False: None})
    known = uni["gics_sector"].notna()
    crosswalk = learn_crosswalk(uni.loc[known, "sic"], uni.loc[known, "gics_sector"])
    inferred = [infer_sector(s, crosswalk) for s in uni.loc[~known, "sic"]]
    uni.loc[~known, "gics_sector"] = [s for s, _ in inferred]
    uni.loc[~known, "gics_source"] = [src for _, src in inferred]
    return uni


def loo_accuracy(universe: pd.DataFrame, labelled: pd.DataFrame) -> dict:
    """How often the SIC tiers reproduce the exact sector, leaving each name out."""
    exact = labelled.drop_duplicates("symbol_key").set_index("symbol_key")["gics_sector"]
    keys = universe["symbol"].map(symbol_key)
    lab = universe.assign(symbol_key=keys)
    lab = lab[lab["symbol_key"].isin(exact.index) & lab["sic"].notna()].copy()
    lab["gics_sector"] = lab["symbol_key"].map(exact)
    hits, by_tier = 0, {}
    for i in lab.index:
        rest = lab.drop(index=i)
        crosswalk = learn_crosswalk(rest["sic"], rest["gics_sector"])
        pred, tier = infer_sector(lab.at[i, "sic"], crosswalk)
        ok = pred == lab.at[i, "gics_sector"]
        hits += ok
        n, k = by_tier.get(tier, (0, 0))
        by_tier[tier] = (n + 1, k + ok)
    return {"n": int(len(lab)), "accuracy": hits / len(lab) if len(lab) else None,
            "by_tier": {t: {"n": n, "accuracy": k / n} for t, (n, k) in by_tier.items()}}


def write_snapshot(labelled: pd.DataFrame, path: Path | None = None) -> Path:
    return write_frame(labelled, path or DATA / "gics_ssga.parquet", index=False)
