"""The investable universe and its mapping onto SEC filers.

Prices are keyed by Alpaca symbol, fundamentals by SEC CIK, and nothing joins
the two for free. Current tickers map exactly through the SEC's own
``company_tickers_exchange.json``. Delisted names do not appear there, and
their submissions record carries an empty ``tickers`` list, so they are
recovered by name: the frames API lists every XBRL filer under the name it
used at the time, and a normalised-name match confirmed against the filer's
own 10-K/10-Q dates is the best that public data allows. Every match records
how it was made so a wrong one can be found and overridden.

Survivorship: the asset master is active ∪ inactive, and Alpaca serves bars for
delisted symbols once they are named, so the bias is in discovery only — and
discovery here starts from the inactive list.
"""
from __future__ import annotations

import difflib
import logging
import re
import unicodedata
from datetime import date
from typing import Iterable

import pandas as pd

from backtest.client import AlpacaClient
from backtest.config import Settings, get_settings

from .edgar import EdgarClient, submissions_meta

log = logging.getLogger(__name__)

EXCHANGES = ("NYSE", "NASDAQ", "AMEX")

#: Mirrors research/hf_risk_mispricing/select_universe.py::FUND_WORDS. Copied,
#: not imported: that module configures logging at import time. A test pins
#: the two tuples together so they cannot drift.
FUND_WORDS = (" ETF", " ETN", "ETF ", "Trust", " Fund", "Index Shares",
              "iShares", "SPDR", "Vanguard", "Invesco", "ProShares", "Direxion",
              "VanEck", "Global X", "WisdomTree", "First Trust", "Schwab U.S.",
              "Select Sector", "Ultra", "Bear ", "Bull ", "Depositary Receipt")

#: Alpaca suffixes for warrants, units, rights, when-issued and preferreds.
NON_COMMON_RE = re.compile(r"[.\-](WS|WSA|WSB|U|UN|RT|WI|PR[A-Z]?)$")
#: A real ticker: letters, optionally a class suffix (BRK.B). The inactive
#: list also carries CUSIP-style placeholders for contra, CVR, escrow and
#: tender-offer entries (``003CVR016``), which the bars API rejects with a 400.
TICKER_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z]{1,2})?$")
NON_COMMON_NAME_RE = re.compile(
    r"\b(Preferred|Warrants?|Units?|Rights?|Debentures?|Notes? due|Senior Notes|"
    r"Subordinated|Depositary Shares?|Contra|CVR|Escrow|Tender|Contingent Value|"
    r"WTS|CNT|ESC|DTC CA ID)\b|\d+(\.\d+)?%",
    re.IGNORECASE,
)

#: Words that describe the security, not the company.
_SECURITY_WORDS = re.compile(
    r"\b(COMMON STOCK|COMMON SHARES|ORDINARY SHARES|CLASS [A-C]|SERIES [A-C]|"
    r"ADR|ADS|AMERICAN DEPOSITARY SHARES?|NEW|VOTING|NON-VOTING|SHS|SHARES|STOCK)\b"
)
#: Legal suffixes, stripped from the tail repeatedly ("THE KROGER CO" -> "KROGER").
_LEGAL_SUFFIX = re.compile(
    r"\s+(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|LLC|LP|L P|"
    r"HOLDINGS?|HLDGS?|GROUP|GRP|NV|N V|SA|S A|AG|SE|DE|TRUST|BANCORP)$"
)
_PUNCT = re.compile(r"[^A-Z0-9 ]")
_SPACES = re.compile(r"\s+")

#: Overrides for names the matcher cannot settle. Symbol -> CIK. Checked first.
MANUAL_CIK: dict[str, int] = {}

#: Fama-French 12 industries by SIC range, from Ken French's Siccodes12.
FF12_RANGES: dict[int, tuple[tuple[int, int], ...]] = {
    1: ((100, 999), (2000, 2399), (2700, 2749), (2770, 2799), (3100, 3199), (3940, 3989)),
    2: ((2500, 2519), (2590, 2599), (3630, 3659), (3710, 3711), (3714, 3714), (3716, 3716),
        (3750, 3751), (3792, 3792), (3900, 3939), (3990, 3999)),
    3: ((2520, 2589), (2600, 2699), (2750, 2769), (3000, 3099), (3200, 3569), (3580, 3629),
        (3700, 3709), (3712, 3713), (3715, 3715), (3717, 3749), (3752, 3791), (3793, 3799),
        (3830, 3839), (3860, 3899)),
    4: ((1200, 1399), (2900, 2999)),
    5: ((2800, 2829), (2840, 2899)),
    6: ((3570, 3579), (3660, 3692), (3694, 3699), (3810, 3829), (7370, 7379)),
    7: ((4800, 4899),),
    8: ((4900, 4949),),
    9: ((5000, 5999), (7200, 7299), (7600, 7699)),
    10: ((2830, 2839), (3693, 3693), (3840, 3859), (8000, 8099)),
    11: ((6000, 6999),),
}
FF12_NAMES = {1: "NoDur", 2: "Durbl", 3: "Manuf", 4: "Enrgy", 5: "Chems", 6: "BusEq",
              7: "Telcm", 8: "Utils", 9: "Shops", 10: "Hlth", 11: "Money", 12: "Other"}


def ff12(sic: int | float | None) -> int:
    """Fama-French 12 industry for a SIC code; 12 (Other) when unknown."""
    if sic is None or pd.isna(sic):
        return 12
    code = int(sic)
    for industry, ranges in FF12_RANGES.items():
        if any(lo <= code <= hi for lo, hi in ranges):
            return industry
    return 12


# -- filters ------------------------------------------------------------------


def is_fund(name: str) -> bool:
    n = str(name or "")
    return any(w.lower() in n.lower() for w in FUND_WORDS)


def is_non_common(symbol: str, name: str) -> bool:
    sym = str(symbol or "").upper()
    return (not TICKER_RE.match(sym)) or bool(NON_COMMON_RE.search(sym)) or bool(
        NON_COMMON_NAME_RE.search(str(name or "")))


def symbol_key(symbol: str) -> str:
    """``BRK.B`` (Alpaca) and ``BRK-B`` (SEC) are the same key."""
    return re.sub(r"[.\-/ ]", "", str(symbol or "").upper())


def normalise_name(name: str) -> str:
    """Reduce a company name to the part that identifies the company.

    NFKC folds non-breaking spaces and accented letters; security words and
    legal suffixes go; what is left is upper-case words. Two names that
    normalise equal are the same company for matching purposes.
    """
    text = unicodedata.normalize("NFKC", str(name or "")).upper()
    text = text.replace("&", " AND ")
    text = _PUNCT.sub(" ", text)
    text = _SECURITY_WORDS.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    if text.startswith("THE "):
        text = text[4:]
    while True:
        stripped = _LEGAL_SUFFIX.sub("", text)
        if stripped == text or not stripped:
            break
        text = stripped
    return _SPACES.sub(" ", text).strip()


# -- asset master -------------------------------------------------------------


def fetch_assets(client: AlpacaClient | None = None, settings: Settings | None = None) -> pd.DataFrame:
    """Alpaca's asset master, active and inactive, one row per symbol."""
    settings = settings or get_settings()
    owns = client is None
    client = client or AlpacaClient(settings)
    try:
        rows = client.assets(status="active") + client.assets(status="inactive")
    finally:
        if owns:
            client.close()
    frame = pd.DataFrame(rows)
    keep = ["symbol", "name", "exchange", "status", "tradable", "shortable"]
    for col in keep:
        if col not in frame:
            frame[col] = None
    frame = frame[keep].copy()
    frame["asof"] = pd.Timestamp(date.today())
    # A symbol can be both active and inactive (reused after a delisting).
    frame = frame.sort_values(["symbol", "status"])   # 'active' < 'inactive'
    frame["symbol_reused"] = frame.duplicated("symbol", keep=False)
    frame = frame.drop_duplicates("symbol", keep="first")
    return frame.reset_index(drop=True)


def candidates(assets: pd.DataFrame, exchanges: Iterable[str] = EXCHANGES) -> pd.DataFrame:
    """Operating-company common stock on the listed exchanges."""
    wanted = {e.upper() for e in exchanges}
    frame = assets[assets["exchange"].str.upper().isin(wanted)].copy()
    frame = frame[~frame["name"].map(is_fund).astype(bool)]
    non_common = pd.Series([is_non_common(s, n) for s, n in zip(frame["symbol"], frame["name"])],
                           index=frame.index, dtype=bool)
    frame = frame[~non_common]
    frame["symbol_key"] = frame["symbol"].map(symbol_key)
    frame["name_norm"] = frame["name"].map(normalise_name)
    return frame.reset_index(drop=True)


# -- CIK mapping --------------------------------------------------------------

MATCH_COLUMNS = ["cik", "sec_name", "match_method", "match_score"]


def map_by_ticker(cands: pd.DataFrame, tickers_exchange: pd.DataFrame) -> pd.DataFrame:
    """Exact ticker match against the SEC's current map; manual overrides first."""
    out = cands.copy()
    for col in MATCH_COLUMNS:
        out[col] = None
    out["match_method"] = "none"
    out["match_score"] = 0.0
    sec = tickers_exchange.copy()
    sec["symbol_key"] = sec["ticker"].map(symbol_key)
    sec = sec.drop_duplicates("symbol_key").set_index("symbol_key")
    hit = out["symbol_key"].isin(sec.index)
    out.loc[hit, "cik"] = out.loc[hit, "symbol_key"].map(sec["cik"]).astype("int64").values
    out.loc[hit, "sec_name"] = out.loc[hit, "symbol_key"].map(sec["name"]).values
    out.loc[hit, "match_method"] = "ticker"
    out.loc[hit, "match_score"] = 1.0
    manual = out["symbol"].isin(MANUAL_CIK)
    out.loc[manual, "cik"] = out.loc[manual, "symbol"].map(MANUAL_CIK).values
    out.loc[manual, "match_method"] = "manual"
    out.loc[manual, "match_score"] = 1.0
    out["cik"] = out["cik"].astype("Int64")
    return out


def frames_name_index(
    edgar: EdgarClient, years: Iterable[int] = range(2015, 2026),
    quarters: Iterable[str] = ("Q2I", "Q4I"), concept: str = "Assets",
) -> pd.DataFrame:
    """Every XBRL filer by the name it reported under, from instant frames.

    Columns ``cik, name, name_norm, first_period, last_period``. A CIK that
    renamed itself appears once per name.
    """
    pieces = []
    for year in years:
        for quarter in quarters:
            period = f"CY{year}{quarter}"
            frame = edgar.frame(concept, period)
            if frame.empty:
                continue
            pieces.append(frame[["cik", "entityName"]].assign(period=period))
    if not pieces:
        return pd.DataFrame(columns=["cik", "name", "name_norm", "first_period", "last_period"])
    index = pd.concat(pieces, ignore_index=True).rename(columns={"entityName": "name"})
    index["name_norm"] = index["name"].map(normalise_name)
    index = (index.groupby(["cik", "name_norm"], sort=False)
                  .agg(name=("name", "first"), first_period=("period", "min"),
                       last_period=("period", "max"))
                  .reset_index())
    return index[index["name_norm"] != ""].reset_index(drop=True)


def closest_names(name_norm: str, pool: list[str], n: int = 3, cutoff: float = 0.90) -> list[tuple[str, float]]:
    """Fuzzy candidates from ``pool`` above ``cutoff`` similarity, best first."""
    if not name_norm:
        return []
    hits = difflib.get_close_matches(name_norm, pool, n=n, cutoff=cutoff)
    return [(h, difflib.SequenceMatcher(None, name_norm, h).ratio()) for h in hits]


def confirm_filer(
    edgar: EdgarClient, cik: int, symbol_key_: str, first_date, last_date,
    *, before_days: int = 400, after_days: int = 120,
) -> tuple[bool, str]:
    """Does this CIK's own filing record agree it was listed over the price window?

    Requires at least one 10-K/10-Q filed inside ``[first − before, last + after]``
    and that the filer's current tickers are empty or contain the symbol —
    a live filer trading under another ticker is a different company.
    """
    meta = submissions_meta(edgar.submissions(cik))
    if not meta:
        return False, "no submissions"
    current = {symbol_key(t) for t in meta["tickers"]}
    if current and symbol_key_ not in current:
        return False, f"files under {sorted(current)}"
    lo = pd.Timestamp(first_date) - pd.Timedelta(days=before_days)
    hi = pd.Timestamp(last_date) + pd.Timedelta(days=after_days)
    dates = pd.to_datetime(pd.Series(meta["report_dates"]))
    inside = dates[(dates >= lo) & (dates <= hi)]
    if inside.empty:
        return False, "no 10-K/10-Q inside the price window"
    return True, f"{len(inside)} reports in window"


def map_by_name(
    unmatched: pd.DataFrame, name_index: pd.DataFrame, edgar: EdgarClient,
    windows: pd.DataFrame, *, cutoff: float = 0.90,
) -> pd.DataFrame:
    """Name-match symbols that have bars but no ticker match.

    ``windows`` is indexed by symbol with ``first_date, last_date`` from the
    price history. Returns the matched subset with :data:`MATCH_COLUMNS` and a
    ``candidates`` column listing what was considered, for the review file.
    """
    by_norm = name_index.groupby("name_norm")["cik"].agg(lambda s: sorted(set(s)))
    pool = list(by_norm.index)
    rows = []
    for row in unmatched.itertuples():
        if row.symbol not in windows.index:
            continue
        first, last = windows.loc[row.symbol, ["first_date", "last_date"]]
        tried: list[str] = []
        result = {"symbol": row.symbol, "cik": None, "sec_name": None,
                  "match_method": "none", "match_score": 0.0}
        options: list[tuple[str, float, str]] = []
        if row.name_norm in by_norm.index:
            options.append((row.name_norm, 1.0, "name_exact"))
        for hit, score in closest_names(row.name_norm, pool, cutoff=cutoff):
            if hit != row.name_norm:
                options.append((hit, score, "name_fuzzy"))
        for norm, score, method in options:
            ciks = by_norm[norm]
            if len(ciks) != 1:
                tried.append(f"{norm}: {len(ciks)} CIKs, ambiguous")
                continue
            cik = int(ciks[0])
            ok, why = confirm_filer(edgar, cik, row.symbol_key, first, last)
            tried.append(f"{norm} -> {cik}: {'ok' if ok else 'rejected'} ({why})")
            if ok:
                name = name_index.loc[name_index["cik"] == cik, "name"].iloc[0]
                result.update(cik=cik, sec_name=name, match_method=method, match_score=float(score))
                break
        result["candidates"] = " | ".join(tried)
        rows.append(result)
    out = pd.DataFrame(rows, columns=["symbol", *MATCH_COLUMNS, "candidates"])
    if not out.empty:
        out["cik"] = out["cik"].astype("Int64")
    return out


#: Filers lead their 10-K/10-Q document name with the ticker, then a date or
#: the form: ``sivb-20221231.htm``, ``rht-10kq4fy19.htm``, ``esrx-12312017x10k.htm``,
#: ``andv201710-k.htm``, ``agn-10q_20191231.htm``. Two to five leading letters
#: followed by a digit or separator, in a name that mentions the form or a
#: date. Single-letter prefixes (``a12312018new10-k.htm``) are generic.
_DOC_TICKER = re.compile(r"^([a-z]{2,5})(?=[-_0-9])", re.IGNORECASE)
_DOC_REPORT = re.compile(r"10[-_]?[kq]|\d{6,8}", re.IGNORECASE)
_DOC_NOISE = frozenset({"NONE", "FORM", "ANNUAL", "QTR", "TMP", "DOC", "MAIN", "FILE", "FY",
                        "CK", "EX", "HTM", "XBRL", "FINAL", "DRAFT", "COPY", "NEW"})


def ticker_from_documents(meta: dict) -> tuple[str | None, int]:
    """The ticker a filer embeds in its 10-K/10-Q document names, if any.

    Returns ``(ticker, votes)``: the most common leading token across the
    filer's reports, upper-cased, and how many documents carried it.
    """
    votes: dict[str, int] = {}
    for _, doc in meta.get("primary_docs") or []:
        if not doc.lower().endswith(".htm") or not _DOC_REPORT.search(doc):
            continue
        hit = _DOC_TICKER.match(doc)
        if not hit:
            continue
        token = hit.group(1).upper()
        if token in _DOC_NOISE or token.isdigit():
            continue
        votes[token] = votes.get(token, 0) + 1
    if not votes:
        return None, 0
    best = max(votes, key=votes.get)
    return best, votes[best]


DISCOVERED_COLUMNS = ["cik", "sec_name", "symbol", "symbol_key", "name_norm", "sic", "n_docs",
                      "first_report", "last_report"]


def discover_delisted(
    edgar: EdgarClient, name_index: pd.DataFrame, *, known_ciks: Iterable[int],
    known_symbols: Iterable[str], symbols: Iterable[str] | None = None, min_votes: int = 2,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Filers in the frames index with no current ticker, recovered by document name.

    Returns ``(candidates, rejected)``. A candidate is a filer whose derived
    ticker is not already owned by a mapped filer; the caller confirms it
    against Alpaca bars. ``rejected`` lists reused tickers and filers with no
    derivable ticker, for the review file.
    """
    known_ciks, known_symbols = set(int(c) for c in known_ciks), {symbol_key(s) for s in known_symbols}
    wanted = {s.upper() for s in symbols} if symbols else None
    filers = name_index[~name_index["cik"].isin(known_ciks)].drop_duplicates("cik")
    rows, rejected = [], []
    for i, row in enumerate(filers.itertuples(), 1):
        meta = submissions_meta(edgar.submissions(int(row.cik)))
        if not meta:
            continue
        if meta["tickers"]:
            rejected.append({"cik": int(row.cik), "sec_name": meta["name"],
                             "symbol": meta["tickers"][0], "reason": "live filer outside the candidate set"})
            continue
        ticker, votes = ticker_from_documents(meta)
        if ticker is None or votes < min_votes:
            rejected.append({"cik": int(row.cik), "sec_name": meta["name"], "symbol": ticker,
                             "reason": "no ticker in document names"})
            continue
        if wanted is not None and ticker not in wanted:
            continue
        if symbol_key(ticker) in known_symbols:
            rejected.append({"cik": int(row.cik), "sec_name": meta["name"], "symbol": ticker,
                             "reason": "ticker owned by a mapped filer"})
            continue
        dates = meta["report_dates"]
        rows.append({"cik": int(row.cik), "sec_name": meta["name"], "symbol": ticker,
                     "symbol_key": symbol_key(ticker), "name_norm": normalise_name(meta["name"]),
                     "sic": meta["sic"], "n_docs": votes,
                     "first_report": dates[0] if dates else None,
                     "last_report": dates[-1] if dates else None})
        if i % 500 == 0:
            log.info("discover: [%d/%d] %d candidates", i, len(filers), len(rows))
    cands = pd.DataFrame(rows, columns=DISCOVERED_COLUMNS)
    if not cands.empty:
        # The same ticker derived for two filers: keep the most recent, flag the rest.
        cands = cands.sort_values(["symbol_key", "last_report"], ascending=[True, False])
        dup = cands.duplicated("symbol_key", keep="first")
        for r in cands[dup].itertuples():
            rejected.append({"cik": r.cik, "sec_name": r.sec_name, "symbol": r.symbol,
                             "reason": "ticker derived for another delisted filer too"})
        cands = cands[~dup].reset_index(drop=True)
        cands["first_report"] = pd.to_datetime(cands["first_report"])
        cands["last_report"] = pd.to_datetime(cands["last_report"])
    return cands, pd.DataFrame(rejected, columns=["cik", "sec_name", "symbol", "reason"])


def confirm_with_bars(cands: pd.DataFrame, spans: pd.DataFrame, *, before_days: int = 400,
                      after_days: int = 120) -> pd.Series:
    """Bars under the derived ticker overlap the filer's reporting window.

    ``spans`` is indexed by symbol with ``first_date, last_date`` of the bars.
    """
    if cands.empty:
        return pd.Series(dtype=bool)
    first = cands["symbol"].map(spans["first_date"]) if not spans.empty else pd.Series(pd.NaT, index=cands.index)
    last = cands["symbol"].map(spans["last_date"]) if not spans.empty else pd.Series(pd.NaT, index=cands.index)
    lo = cands["first_report"] - pd.Timedelta(days=before_days)
    hi = cands["last_report"] + pd.Timedelta(days=after_days)
    ok = first.notna() & (pd.to_datetime(last) >= lo) & (pd.to_datetime(first) <= hi)
    return ok.fillna(False).astype(bool)


def review_unmatched(
    universe: pd.DataFrame, prices_monthly: pd.DataFrame, *, min_dv: float = 2e6,
) -> pd.DataFrame:
    """Unmatched names worth a human look: liquid at some month-end."""
    if prices_monthly.empty:
        return pd.DataFrame()
    dv = prices_monthly.groupby(level="symbol")["dollar_volume_63d"].max()
    rows = universe[(universe["match_method"] == "none") & universe["symbol"].isin(dv.index)].copy()
    rows["peak_dollar_volume_63d"] = rows["symbol"].map(dv)
    rows = rows[rows["peak_dollar_volume_63d"] >= min_dv]
    cols = ["symbol", "name", "exchange", "status", "first_date", "last_date",
            "peak_dollar_volume_63d", "candidates"]
    cols = [c for c in cols if c in rows]
    return rows[cols].sort_values("peak_dollar_volume_63d", ascending=False).reset_index(drop=True)
