"""The issuer universe, and the EDGAR filing index for each.

Two groups. ``tech`` is the question the user asked: the mega-cap technology
issuers now funding AI capex in the bond market. ``control`` is a set of
comparably large, investment-grade, frequent non-tech issuers, there so a
measured reaction can be read against what any large issuer's stock does.

Banks and insurers are excluded from both. Debt issuance is their raw material;
a bond deal carries no news about a lender's investment plans the way it does
about a cash-rich software company's. The same exclusion the fundamentals panel
makes for Financials, for the same reason.
"""
from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path
from typing import Iterable

import pandas as pd

from . import DATA

log = logging.getLogger(__name__)

#: Mega-cap technology issuers. The AI-capex borrowers first, then the rest of
#: large-cap tech that has used the IG market over the sample.
TECH = [
    "MSFT", "GOOGL", "META", "AMZN", "ORCL", "AAPL",
    "NVDA", "AVGO", "CRM", "ADBE", "INTC", "IBM", "CSCO", "QCOM", "TXN",
    "AMAT", "MU", "DELL", "HPQ", "HPE", "NOW", "NFLX", "TSLA", "UBER",
    "INTU", "ADI", "NXPI", "KLAC", "LRCX", "PANW", "ACN", "PYPL", "EBAY",
    "BKNG", "ABNB", "DASH", "WDC", "STX", "GLW", "MSI", "ANET", "FTNT",
    "SNPS", "CDNS", "ROP", "APH", "TEL", "KEYS", "ZBRA", "NTAP", "JNPR",
]

#: Non-tech large-cap IG issuers, for the comparison. No banks or insurers.
CONTROL = [
    "JNJ", "PG", "KO", "PEP", "WMT", "HD", "MCD", "DIS", "CMCSA", "VZ", "T",
    "CVX", "XOM", "UNH", "ABBV", "MRK", "PFE", "LLY", "AMGN", "GILD", "BMY",
    "CAT", "DE", "BA", "HON", "GE", "MMM", "UPS", "LOW", "TGT", "COST",
    "NKE", "SBUX", "MO", "PM", "CL", "KMB", "GIS", "K", "SYK", "BDX", "MDT",
    "TMO", "DHR", "ABT", "CVS", "CI", "ELV", "RTX", "LMT", "GD", "NOC",
    "EMR", "ETN", "ITW", "PH", "ROK", "CSX", "UNP", "NSC", "FDX", "DOW",
    "LIN", "APD", "SHW", "ECL", "NEM", "FCX", "NUE", "KR", "DG", "DLTR",
    "YUM", "CMG", "MAR", "HLT", "LVS", "F", "GM", "CMI", "PCAR", "WM", "RSG",
]

#: Debt shelf takedowns price under these rules. 424B2 and 424B5 are the
#: pricing prospectus supplements; FWP is the pricing term sheet, filed the
#: same afternoon and so the closest filing to the announcement.
PRICING_FORMS = ("424B2", "424B5", "424B3", "FWP")

FILING_COLUMNS = ["symbol", "cik", "form", "filing_date", "accession", "primary_doc",
                  "items", "description"]


def resolve_ciks(symbols: Iterable[str], edgar) -> pd.DataFrame:
    """Map tickers to CIKs off EDGAR's own ticker file. Columns ``symbol, cik, name``."""
    table = edgar.company_tickers_exchange()
    table["ticker"] = table["ticker"].astype(str).str.upper()
    wanted = pd.DataFrame({"symbol": [s.upper() for s in symbols]})
    merged = wanted.merge(table, left_on="symbol", right_on="ticker", how="left")
    missing = merged.loc[merged["cik"].isna(), "symbol"].tolist()
    if missing:
        log.warning("no CIK on EDGAR's ticker file for: %s", ", ".join(missing))
    out = merged.dropna(subset=["cik"]).copy()
    out["cik"] = out["cik"].astype("int64")
    return out[["symbol", "cik", "name"]].drop_duplicates("symbol").reset_index(drop=True)


def _blocks(cik: int, cache_dir: Path) -> list[dict]:
    """The filer's ``filings.recent`` block plus every cached archive block.

    The main submissions file caps at 1,000 filings, which for a mega-cap with
    hundreds of Form 4s a year reaches back only a year or two. The archives
    named in ``filings.files`` carry the rest.
    """
    path = cache_dir / f"CIK{int(cik):010d}.json.gz"
    if not path.is_file():
        return []
    payload = json.loads(gzip.decompress(path.read_bytes()))
    filings = payload.get("filings") or {}
    out = [filings.get("recent") or {}]
    for archive in filings.get("files") or []:
        apath = cache_dir / (str(archive.get("name", "")).replace(".json", "") + ".json.gz")
        if apath.is_file():
            out.append(json.loads(gzip.decompress(apath.read_bytes())))
        else:
            log.warning("CIK %d names archive %s but it is not cached", cik,
                        archive.get("name"))
    return out


def filing_index(cik: int, symbol: str, *, forms: Iterable[str] = PRICING_FORMS,
                 cache_dir: Path | None = None) -> pd.DataFrame:
    """Every filing of the given forms for one filer, from the cached submissions."""
    cache_dir = Path(cache_dir or DATA / "edgar" / "submissions")
    forms = {f.upper() for f in forms}
    rows = []
    for block in _blocks(cik, cache_dir):
        n = len(block.get("accessionNumber", []))
        get = lambda key: block.get(key) or [None] * n  # noqa: E731
        for form, date, accn, doc, items, desc in zip(
            get("form"), get("filingDate"), get("accessionNumber"),
            get("primaryDocument"), get("items"), get("primaryDocDescription"),
        ):
            if str(form).upper() in forms:
                rows.append({"symbol": symbol, "cik": int(cik), "form": str(form).upper(),
                             "filing_date": date, "accession": accn, "primary_doc": doc,
                             "items": items or "", "description": desc or ""})
    frame = pd.DataFrame(rows, columns=FILING_COLUMNS)
    # Coerce even when empty, so concatenating filers keeps a datetime column.
    frame["filing_date"] = pd.to_datetime(frame["filing_date"])
    if frame.empty:
        return frame
    return (frame.drop_duplicates(["accession"])
                 .sort_values("filing_date")
                 .reset_index(drop=True)[FILING_COLUMNS])
