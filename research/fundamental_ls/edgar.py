"""SEC EDGAR XBRL: a throttled, cached HTTP client and the parsers that flatten
its payloads.

This is the repo's one scripted-HTTP lane for fundamentals, sanctioned
2026-10-20 on the same footing as the Cboe VIX and FRED DGS10 pulls in
``research/regime_detection/fetch_data.py``: no MCP serves point-in-time
financial statements, EDGAR is the publisher's own feed, and nothing read here
reaches an order. The Robinhood ``get_sec_filing_facts`` lane stays for the
per-ticker tear sheet; it carries no filing date and cannot build a panel.

Three endpoints, all free, all needing a ``User-Agent`` that names a contact:

``companyfacts/CIK##########.json``
    Every numeric XBRL fact a filer has reported, with ``filed`` (the public
    date), ``accn``, ``form`` and the period. No dimensioned (segment) rows.
``submissions/CIK##########.json``
    SIC code, current tickers and exchanges, fiscal year end, former names, and
    the recent filing index.
``frames/us-gaap/<Concept>/<unit>/<period>.json``
    One concept across every filer for one period — the only cheap way to list
    filers by the name they used at the time, which is how delisted names are
    recovered.

Fair access is 10 requests a second. The client throttles to ``DEFAULT_RPS``
and treats a 403 as the SEC's ten-minute block rather than hammering through
it. Responses are cached gzipped under ``data/fundamental_ls/edgar/`` so a
re-run with a wider concept list never touches the network.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import random
import time
from pathlib import Path
from typing import Any, Iterable

import httpx
import pandas as pd
from dotenv import dotenv_values

from . import DATA, ROOT

log = logging.getLogger(__name__)

SEC_RPS_LIMIT = 10.0
DEFAULT_RPS = 8.0
#: A 403 from data.sec.gov is the fair-access block, which lasts ten minutes.
BLOCK_SLEEP_SECONDS = 600
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

URL_COMPANYFACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
URL_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
URL_FRAMES = "https://data.sec.gov/api/xbrl/frames/{taxonomy}/{concept}/{unit}/{period}.json"
URL_TICKERS_EXCHANGE = "https://www.sec.gov/files/company_tickers_exchange.json"

UNITS = frozenset({"USD", "shares", "USD/shares"})
TAXONOMIES = ("us-gaap", "dei")
FACT_COLUMNS = ["cik", "taxonomy", "concept", "unit", "start", "end", "val",
                "accn", "fy", "fp", "form", "filed"]
#: One fact is one (filer, concept, unit, period). Everything else about the row
#: — which filing carried it, when — is what point-in-time is about.
FACT_KEY = ["cik", "taxonomy", "concept", "unit", "start", "end"]
REPORT_FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-QT")
SHARES_DEI = "EntityCommonStockSharesOutstanding"
#: Cached in place of a payload when EDGAR has no companyfacts for a CIK, so a
#: filer that never used XBRL costs one request, not one per run.
NOT_FOUND = {"_not_found": True}


class EdgarError(RuntimeError):
    """A non-retryable EDGAR failure."""


class EdgarNotFound(EdgarError):
    """EDGAR has no document at this URL (a CIK with no XBRL facts, usually)."""


def user_agent() -> str:
    """The contact string SEC fair-access policy requires, from the environment.

    Read from ``SEC_USER_AGENT`` in the process environment or the repo ``.env``.
    Never hardcoded: it names a person.
    """
    value = os.environ.get("SEC_USER_AGENT")
    if not value:
        env = ROOT / ".env"
        value = dotenv_values(env).get("SEC_USER_AGENT") if env.is_file() else None
    if not value:
        raise EdgarError(
            "SEC_USER_AGENT is not set. SEC fair-access policy requires a contact "
            "in the User-Agent, e.g. SEC_USER_AGENT=\"pxq_stocks research you@example.com\" "
            "in .env."
        )
    return str(value).strip().strip('"').strip("'")


def concept_key(taxonomy: str, concept: str) -> str:
    """How the whitelist names a concept: bare for us-gaap, prefixed otherwise."""
    return concept if taxonomy == "us-gaap" else f"{taxonomy}:{concept}"


class EdgarClient:
    """Throttled, retrying, caching GET client for data.sec.gov."""

    def __init__(
        self,
        user_agent_string: str | None = None,
        *,
        rps: float = DEFAULT_RPS,
        cache_dir: Path | None = None,
        timeout: float = 60.0,
        max_retries: int = 5,
    ) -> None:
        self.user_agent = user_agent_string or user_agent()
        self.min_interval = 1.0 / min(float(rps), SEC_RPS_LIMIT)
        self.cache_dir = Path(cache_dir) if cache_dir else DATA / "edgar"
        self.max_retries = max_retries
        self._http = httpx.Client(
            headers={
                "User-Agent": self.user_agent,
                "Accept-Encoding": "gzip, deflate",
                "Accept": "application/json",
            },
            timeout=timeout,
            follow_redirects=True,
        )
        self._last_request = 0.0
        #: Network requests made by this client, for progress reporting.
        self.requests = 0
        self.cache_hits = 0

    def __enter__(self) -> "EdgarClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    # -- transport ------------------------------------------------------------

    def _throttle(self) -> None:
        wait = self._last_request + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    @staticmethod
    def _sleep_backoff(attempt: int, retry_after: float | None = None) -> None:
        delay = retry_after if retry_after is not None else min(2**attempt, 30)
        time.sleep(delay * (0.75 + 0.5 * random.random()))

    def _get(self, url: str) -> bytes:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                response = self._http.get(url)
            except httpx.TransportError as exc:
                last_error = exc
                self._sleep_backoff(attempt)
                continue
            self.requests += 1
            status = response.status_code
            if status == 200:
                return response.content
            if status == 404:
                raise EdgarNotFound(f"EDGAR 404 for {url}")
            if status == 403:
                log.warning("EDGAR 403 (fair-access block) for %s; sleeping %ds",
                            url, BLOCK_SLEEP_SECONDS)
                time.sleep(BLOCK_SLEEP_SECONDS)
                continue
            if status in RETRY_STATUSES and attempt < self.max_retries:
                retry_after = response.headers.get("retry-after")
                self._sleep_backoff(attempt, float(retry_after) if retry_after else None)
                continue
            raise EdgarError(f"EDGAR {status} for {url}: {response.text[:300]}")
        raise EdgarError(f"EDGAR exhausted retries for {url} ({last_error})")

    # -- cache ----------------------------------------------------------------

    def cache_path(self, kind: str, key: str) -> Path:
        return self.cache_dir / kind / f"{key}.json.gz"

    def cached(self, kind: str, key: str) -> bool:
        return self.cache_path(kind, key).is_file()

    def _cached_json(self, kind: str, key: str, url: str, *, force: bool = False) -> dict:
        path = self.cache_path(kind, key)
        if path.is_file() and not force:
            self.cache_hits += 1
            return json.loads(gzip.decompress(path.read_bytes()))
        try:
            raw = self._get(url)
        except EdgarNotFound:
            raw = json.dumps(NOT_FOUND).encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(raw))
        os.replace(tmp, path)
        return json.loads(raw)

    # -- endpoints ------------------------------------------------------------

    def company_tickers_exchange(self, *, force: bool = False) -> pd.DataFrame:
        """Current ticker -> CIK map: columns ``cik, name, ticker, exchange``."""
        payload = self._cached_json("files", "company_tickers_exchange",
                                    URL_TICKERS_EXCHANGE, force=force)
        frame = pd.DataFrame(payload["data"], columns=payload["fields"])
        frame["cik"] = frame["cik"].astype("int64")
        return frame

    def submissions(self, cik: int, *, force: bool = False) -> dict:
        return self._cached_json("submissions", f"CIK{int(cik):010d}",
                                 URL_SUBMISSIONS.format(cik=int(cik)), force=force)

    def companyfacts(self, cik: int, *, force: bool = False) -> dict:
        return self._cached_json("companyfacts", f"CIK{int(cik):010d}",
                                 URL_COMPANYFACTS.format(cik=int(cik)), force=force)

    def frame(
        self, concept: str, period: str, *, unit: str = "USD",
        taxonomy: str = "us-gaap", force: bool = False,
    ) -> pd.DataFrame:
        """One concept across all filers for one period (``CY2022Q4I`` style)."""
        key = f"{taxonomy}_{concept}_{unit.replace('/', '-')}_{period}"
        payload = self._cached_json(
            "frames", key,
            URL_FRAMES.format(taxonomy=taxonomy, concept=concept, unit=unit, period=period),
            force=force,
        )
        rows = payload.get("data") or []
        frame = pd.DataFrame(rows, columns=["accn", "cik", "entityName", "loc", "end", "val"])
        frame["cik"] = frame["cik"].astype("int64")
        frame["period"] = period
        return frame[["cik", "entityName", "end", "val", "accn", "period"]]


# -- parsers (pure; no network) -----------------------------------------------


def facts_to_frame(
    payload: dict, concepts: Iterable[str] | None = None, *, since: str | None = None,
    cik: int | None = None,
) -> pd.DataFrame:
    """Flatten a companyfacts payload into one row per reported fact.

    ``concepts`` is a whitelist of :func:`concept_key` strings; ``None`` keeps
    everything. ``since`` drops facts whose period ends before it. Units other
    than USD, shares and USD/shares are dropped. ``cik`` is the fallback for
    the rare payload that omits its own (seen on a dei-only filer).
    """
    empty = _empty_facts()
    if not payload or payload.get("_not_found") or "facts" not in payload:
        return empty
    wanted = set(concepts) if concepts is not None else None
    if payload.get("cik") is None and cik is None:
        return empty
    cik = int(payload.get("cik", cik))
    rows: list[tuple] = []
    for taxonomy in TAXONOMIES:
        for concept, body in payload["facts"].get(taxonomy, {}).items():
            if wanted is not None and concept_key(taxonomy, concept) not in wanted:
                continue
            for unit, facts in body.get("units", {}).items():
                if unit not in UNITS:
                    continue
                for fact in facts:
                    rows.append((
                        cik, taxonomy, concept, unit, fact.get("start"), fact["end"],
                        fact["val"], fact["accn"], fact.get("fy"), fact.get("fp"),
                        fact.get("form"), fact["filed"],
                    ))
    if not rows:
        return empty
    frame = pd.DataFrame(rows, columns=FACT_COLUMNS)
    for col in ("start", "end", "filed"):
        frame[col] = pd.to_datetime(frame[col], errors="coerce")
    frame["val"] = pd.to_numeric(frame["val"], errors="coerce")
    frame["fy"] = pd.to_numeric(frame["fy"], errors="coerce").astype("Int64")
    frame = frame.dropna(subset=["val", "end", "filed"])
    # A fact cannot be public before its period ends; a row that says so is a
    # mis-dated filing (a wrong year in the period), and keeping it would plant
    # a value in the panel months before any filing existed.
    frame = frame[frame["filed"] >= frame["end"]]
    if since is not None:
        frame = frame[frame["end"] >= pd.Timestamp(since)]
    return frame.reset_index(drop=True)


def _empty_facts() -> pd.DataFrame:
    frame = pd.DataFrame({c: pd.Series(dtype="object") for c in FACT_COLUMNS})
    frame["cik"] = frame["cik"].astype("int64")
    for col in ("start", "end", "filed"):
        frame[col] = pd.to_datetime(frame[col])
    frame["val"] = frame["val"].astype("float64")
    return frame


def _collapse_share_classes(facts: pd.DataFrame) -> pd.DataFrame:
    """Sum the cover-page share count across classes within one filing.

    Multi-class filers (GOOGL, BRK) report ``dei:EntityCommonStockSharesOutstanding``
    once per class with no dimension to tell them apart, so the rows look like
    duplicates of the same period. The total is what market cap needs.
    """
    mask = (facts["taxonomy"] == "dei") & (facts["concept"] == SHARES_DEI)
    if not mask.any():
        return facts
    classes = facts[mask]
    keys = ["cik", "taxonomy", "concept", "unit", "accn", "end"]
    summed = (classes.groupby(keys, dropna=False, sort=False)
                     .agg(val=("val", "sum"), start=("start", "first"), fy=("fy", "first"),
                          fp=("fp", "first"), form=("form", "first"), filed=("filed", "min"))
                     .reset_index())
    return pd.concat([facts[~mask], summed[FACT_COLUMNS]], ignore_index=True)


def first_filed(facts: pd.DataFrame) -> pd.DataFrame:
    """Keep the first public value of every fact — the point-in-time truth.

    The same period reappears as a comparative in later filings, sometimes
    restated. Sorting by ``filed`` and keeping the first row per
    :data:`FACT_KEY` gives the number the market saw first, stamped with the
    date it saw it. Restated values are available via :func:`last_filed`.
    """
    if facts.empty:
        return facts
    frame = _collapse_share_classes(facts)
    frame = frame.sort_values(["filed", "accn"], kind="stable")
    return frame.drop_duplicates(FACT_KEY, keep="first").reset_index(drop=True)


def last_filed(facts: pd.DataFrame) -> pd.DataFrame:
    """The restated twin of :func:`first_filed`: the latest value per fact."""
    if facts.empty:
        return facts
    frame = _collapse_share_classes(facts)
    frame = frame.sort_values(["filed", "accn"], kind="stable")
    return frame.drop_duplicates(FACT_KEY, keep="last").reset_index(drop=True)


def filings_from_facts(facts: pd.DataFrame) -> pd.DataFrame:
    """Distinct ``(cik, accn, form, filed)`` — every filing that carried a fact.

    Unlike ``submissions.filings.recent`` this is not capped at 1,000 rows, so
    it is the right source for "has this filer reported in the last N months".
    """
    cols = ["cik", "accn", "form", "filed"]
    if facts.empty:
        return pd.DataFrame(columns=cols)
    return facts[cols].drop_duplicates().sort_values(["cik", "filed"]).reset_index(drop=True)


def submissions_meta(payload: dict) -> dict[str, Any]:
    """The handful of submissions fields the universe needs."""
    if not payload or payload.get("_not_found"):
        return {}
    recent = (payload.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    dates = recent.get("filingDate") or []
    docs = recent.get("primaryDocument") or [""] * len(forms)
    report_dates = [d for f, d in zip(forms, dates) if f in REPORT_FORMS]
    primary_docs = [(f, d) for f, d in zip(forms, docs) if f in ("10-K", "10-Q") and d]
    sic = str(payload.get("sic") or "").strip()
    return {
        "cik": int(payload["cik"]),
        "name": payload.get("name") or "",
        "sic": int(sic) if sic.isdigit() else None,
        "sic_desc": payload.get("sicDescription") or "",
        "tickers": list(payload.get("tickers") or []),
        "exchanges": list(payload.get("exchanges") or []),
        "fye": payload.get("fiscalYearEnd") or "",
        "category": payload.get("category") or "",
        "former_names": [
            (n.get("name") or "", n.get("from"), n.get("to"))
            for n in payload.get("formerNames") or []
        ],
        "latest_report_filed": max(report_dates) if report_dates else None,
        "report_dates": sorted(report_dates),
        "primary_docs": primary_docs,
    }
