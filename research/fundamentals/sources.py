"""Source layer — every fundamental input, normalised into frames.

Three lanes, and the difference between them is not cosmetic:

**Robinhood (manual two-step).** `get_financials`, `get_sec_filing_facts`,
`get_earnings_results`, `get_equity_analyst_ratings` and
`get_equity_fundamentals` are callable from Claude's tool layer, not from
Python — the same constraint `sweep_events/earnings.py` and
`sweep_events/market_cap.py` document. So the pull is: Claude calls the tools,
each response is saved under `data/fundamentals/<TICKER>/`, and the readers here
fold those files into frames. The JSON store is the durable artefact; refreshing
it means asking Claude to re-pull. `missing()` reports what a ticker lacks.

**Quant Data (programmatic).** News reaches Python through
`research/quantdata/client.py`, so `news()` runs unattended.

**Alpaca (programmatic).** Prices, via `backtest.data` — see `attribution.py`.

Two traps in the SEC facts, both of which silently corrupt a panel:

1. **Segment rows outnumber consolidated ones.** A single NVDA 10-K tagged 304
   facts for ten concepts, 217 of them carrying a dimension axis
   (`StatementBusinessSegmentsAxis`, geography, customer concentration).
   `Revenues` alone had 132 rows of which 9 were the consolidated total. Summing
   without filtering `axises == []` inflates revenue by an order of magnitude.

2. **Filings overlap on purpose.** A 10-K carries ~3 fiscal years, so three
   consecutive 10-Ks restate the same year up to three times. Values agree, but
   the rows must be de-duplicated on (concept, period) or every ratio built by
   joining on period fans out.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORE = ROOT / "data" / "fundamentals"

#: Robinhood serves no historical share count, so a point-in-time market cap has
#: to lean on the annual diluted count from the SEC facts. This is the concept.
SHARES = "WeightedAverageNumberOfDilutedSharesOutstanding"

#: A quarter's numbers are not public on the day the quarter ends. Where a real
#: report date is known (`earnings.json` covers the trailing 8), it is used; for
#: older quarters the panel assumes this lag. NVDA has reported 24-28 days after
#: period end for years, and the constant only matters for the reconstructed
#: valuation history, never for a current-quarter number.
REPORT_LAG_DAYS = 25

#: Robinhood's sector/industry taxonomy -> the ETF that carries that sector's
#: factor. Matched on industry first (finer), then sector. Anything unmapped
#: falls back to SPY, which makes the sector term identically zero rather than
#: attributing market beta twice — see `attribution.decompose`.
INDUSTRY_ETF = {
    "Semiconductors": "SMH",
    "Electronic Production Equipment": "SMH",
    "Computer Peripherals": "XLK",
    "Internet Retail": "XLY",
    "Major Banks": "XLF",
    "Information Technology Services": "XLK",
    "Packaged Software": "IGV",
    "Electric Utilities": "XLU",
    "Industrial Machinery": "XLI",
    "Telecommunications Equipment": "XLK",
    "Data Processing Services": "XLK",
}
SECTOR_ETF = {
    "Electronic Technology": "XLK",
    "Technology Services": "XLK",
    "Finance": "XLF",
    "Health Technology": "XLV",
    "Health Services": "XLV",
    "Retail Trade": "XLY",
    "Consumer Durables": "XLY",
    "Consumer Services": "XLY",
    "Consumer Non-Durables": "XLP",
    "Energy Minerals": "XLE",
    "Utilities": "XLU",
    "Producer Manufacturing": "XLI",
    "Commercial Services": "XLI",
    "Distribution Services": "XLI",
    "Transportation": "XLI",
    "Industrial Services": "XLI",
    "Process Industries": "XLB",
    "Non-Energy Minerals": "XLB",
    "Communications": "XLC",
}

#: Files the engine expects under `data/fundamentals/<TICKER>/`. The SEC pair is
#: optional-but-load-bearing: without it the quality bucket loses cash flow and
#: the balance sheet, and `factors` marks those sub-metrics unavailable rather
#: than scoring them as zero.
REQUIRED = ("financials_quarterly", "snapshot")
OPTIONAL = ("financials_annual", "earnings", "ratings",
            "sec_facts_income_balance", "sec_facts_cashflow")


def dir_for(ticker: str) -> Path:
    return STORE / ticker.upper()


def _load(ticker: str, name: str) -> dict | None:
    path = dir_for(ticker) / f"{name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def missing(ticker: str) -> list[str]:
    """Store files a ticker has no data for. Empty means a complete pull."""
    return [n for n in REQUIRED + OPTIONAL if not (dir_for(ticker) / f"{n}.json").exists()]


def require(ticker: str) -> None:
    """Raise unless the two files nothing else can substitute for are present."""
    absent = [n for n in REQUIRED if not (dir_for(ticker) / f"{n}.json").exists()]
    if absent:
        raise FileNotFoundError(
            f"{ticker}: no {', '.join(absent)} under {dir_for(ticker)}. "
            f"Ask Claude to pull the Robinhood lane for {ticker} — see the README."
        )


# --------------------------------------------------------------------------- #
# Robinhood lane
# --------------------------------------------------------------------------- #

def financials(ticker: str, period: str = "quarterly") -> pd.DataFrame:
    """Reported revenue / gross profit / net income / net margin, oldest first.

    Vendor sends every metric as a decimal *string*; unconverted they sort
    lexically, which puts 9,999 above 68,127.
    """
    raw = _load(ticker, f"financials_{period}")
    if raw is None:
        return pd.DataFrame()
    rows = raw["data"]["results"][0]["financials"]
    frame = pd.DataFrame(rows)
    for col in ("revenue", "gross_profit", "net_income", "net_margin"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["period_end_date"] = pd.to_datetime(frame["period_end_date"])
    return frame.sort_values("period_end_date").reset_index(drop=True)


def sec_facts(ticker: str) -> pd.DataFrame:
    """Consolidated XBRL facts from every `sec_facts_*.json` in the store.

    Drops dimensioned rows and de-duplicates across overlapping filings — see
    the module docstring for why both steps are mandatory. `is_duration`
    separates flow concepts (revenue, cash flow) from instant ones (inventory,
    assets): only the latter are balance-sheet levels.
    """
    rows = []
    for path in sorted(dir_for(ticker).glob("sec_facts_*.json")):
        for fact in json.loads(path.read_text())["data"]["facts"]:
            if fact["axises"]:                       # segment / geography breakout
                continue
            rows.append({
                "concept": fact["concept"],
                "start_date": pd.to_datetime(fact.get("start_date") or pd.NaT),
                "end_date": pd.to_datetime(fact["end_date"]),
                "value": float(fact["value"]),
                "unit": fact["unit"],
            })
    if not rows:
        return pd.DataFrame(columns=["concept", "start_date", "end_date", "value",
                                     "unit", "is_duration"])
    frame = pd.DataFrame(rows)
    frame["is_duration"] = frame["start_date"].notna()
    return (frame.drop_duplicates(subset=["concept", "start_date", "end_date"])
                 .sort_values(["concept", "end_date"]).reset_index(drop=True))


def fact_series(facts: pd.DataFrame, concept: str) -> pd.Series:
    """One concept as end_date -> value, oldest first. Empty if untagged."""
    if facts.empty:
        return pd.Series(dtype=float)
    hit = facts[facts.concept == concept]
    if hit.empty:
        return pd.Series(dtype=float)
    return pd.Series(hit.value.values, index=hit.end_date.values).sort_index()


#: GAAP tagging is not uniform across filers, and assuming it is silently drops
#: metrics. NVDA tags capex `PaymentsToAcquireProductiveAssets`; AMD uses the
#: textbook PP&E concept. Worse, AMD tags **no `Revenues` at all** — its revenue
#: lives under a contract-with-customer concept — so a panel keyed on `Revenues`
#: loses every revenue-relative metric for that filer without raising anything.
#: Resolve through a synonym list, and prefer a vendor-normalised series where
#: one exists (see `factors`, which takes annual revenue from `get_financials`
#: rather than from the facts for exactly this reason).
REVENUE_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
)
CAPEX_CONCEPTS = (
    "PaymentsToAcquireProductiveAssets",
    "PaymentsToAcquirePropertyPlantAndEquipment",
)


def fact_series_any(facts: pd.DataFrame, concepts) -> pd.Series:
    """First non-empty series among `concepts`. Empty when the filer tags none."""
    for concept in concepts:
        hit = fact_series(facts, concept)
        if len(hit):
            return hit
    return pd.Series(dtype=float)


def validate(ticker: str) -> dict:
    """Cross-check the SEC facts against the vendor financials.

    Responses small enough to arrive inline are transcribed into the store by
    hand, which is the one step in the pull that can silently go wrong — a
    mistyped digit produces a plausible number, not an error.

    `NetIncomeLoss` is the check because it is the one concept both lanes carry
    for every filer tested: it reconciled exactly across ten fiscal years for
    NVDA and AMD. Revenue cannot do this job — AMD does not tag `Revenues`.
    """
    facts, annual = sec_facts(ticker), financials(ticker, "annual")
    out = {"ticker": ticker.upper(), "checked": 0, "mismatches": [], "ok": True}
    if facts.empty or annual.empty:
        out["ok"] = None
        out["reason"] = "needs both sec_facts_* and financials_annual in the store"
        return out

    sec_ni = fact_series(facts, "NetIncomeLoss")
    by_date = {pd.Timestamp(r.period_end_date).normalize(): r.net_income
               for r in annual.itertuples()}
    for when, value in sec_ni.items():
        key = pd.Timestamp(when).normalize()
        if key not in by_date:
            continue                       # filing reaches back past the vendor
        out["checked"] += 1
        # Both lanes report whole dollars; $1M is far below a real difference
        # and far above float noise.
        if abs(float(value) - float(by_date[key])) > 1e6:
            out["mismatches"].append({
                "period_end": str(key.date()), "sec": float(value),
                "vendor": float(by_date[key]),
                "delta": float(value) - float(by_date[key]),
            })
    out["ok"] = not out["mismatches"] and out["checked"] > 0
    if not out["checked"]:
        out["ok"] = None
        out["reason"] = "no overlapping fiscal year between the two lanes"
    return out


def earnings(ticker: str) -> pd.DataFrame:
    """Estimate vs actual EPS per quarter, with the surprise, oldest first.

    `eps_actual` is null for a quarter not yet reported — that row is the next
    scheduled report, and the engine uses it for earnings-date proximity rather
    than dropping it.
    """
    raw = _load(ticker, "earnings")
    if raw is None:
        return pd.DataFrame()
    rows = [{
        "fiscal_year": r["year"], "quarter": r["quarter"],
        "eps_estimate": pd.to_numeric(r["eps"].get("estimate"), errors="coerce"),
        "eps_actual": pd.to_numeric(r["eps"].get("actual"), errors="coerce"),
        "report_date": pd.to_datetime(r["report"]["date"]),
        "timing": r["report"].get("timing"),
        "verified": bool(r["report"].get("verified")),
    } for r in raw["data"]["results"]]
    frame = pd.DataFrame(rows).sort_values("report_date").reset_index(drop=True)
    # Surprise in percent. Guarded: a zero or negative estimate makes the ratio
    # meaningless (a -0.05 estimate beaten by +0.05 is not "-200%"), so those
    # carry NaN and the beat/miss flag alone.
    est = frame.eps_estimate.where(frame.eps_estimate > 0)
    frame["surprise_pct"] = (frame.eps_actual - est) / est * 100
    # Nullable boolean: an unreported quarter is neither a beat nor a miss, and a
    # plain bool column would coerce that NA to False and flatter the beat rate.
    frame["beat"] = (frame.eps_actual > frame.eps_estimate).astype("boolean")
    frame.loc[frame.eps_actual.isna(), "beat"] = pd.NA
    return frame


def ratings(ticker: str) -> dict:
    """Analyst consensus and price-target range. `{}` when uncovered."""
    raw = _load(ticker, "ratings")
    if raw is None:
        return {}
    res = raw["data"]["results"][0].get("ratings")
    if not res:
        return {}
    out = {k: v for k, v in res.items() if not k.endswith("price_target")}
    for k in ("high_price_target", "low_price_target", "mean_price_target"):
        out[k] = pd.to_numeric(res.get(k), errors="coerce")
    return out


def snapshot(ticker: str) -> dict:
    """Today's valuation / capitalisation / profile. Point-in-time, no history.

    This is the one source with no time dimension at all, which is why the
    valuation bucket reconstructs its own history rather than reading a series
    of these. `market_cap` is fund AUM for an ETF, not a company capitalisation.
    """
    raw = _load(ticker, "snapshot")
    if raw is None:
        return {}
    res = dict(raw["data"]["results"][0])
    for k in ("market_cap", "pe_ratio", "pb_ratio", "shares_outstanding", "float",
              "high_52_weeks", "low_52_weeks", "dividend_yield", "volume",
              "average_volume_30_days", "open", "high", "low"):
        if k in res:
            res[k] = pd.to_numeric(res[k], errors="coerce")
    return res


def peer_etf(snap: dict) -> str:
    """The sector ETF for this name — industry first, then sector, else SPY."""
    return (INDUSTRY_ETF.get(snap.get("industry", ""))
            or SECTOR_ETF.get(snap.get("sector", ""), "SPY"))


# --------------------------------------------------------------------------- #
# Quant Data lane — programmatic
# --------------------------------------------------------------------------- #

def news(ticker: str, days: int = 30, max_pages: int = 6) -> pd.DataFrame:
    """Headlines and topic tags over a trailing window, newest first.

    **Vendor sentiment is not used, and cannot be.** The feed carries a
    per-ticker sentiment field, but it is effectively unpopulated: all 12 of the
    most recent NVDA articles came back `NEUTRAL`, and filtering for any
    non-neutral value returned 8 articles stretching back five months, every one
    `SLIGHTLY_BULLISH`. A weight built on that field would be reading noise. The
    topic tags are dense and genuinely discriminating, so `factors` scores the
    news bucket off topics — see `factors.TOPIC_WEIGHTS`.
    """
    sys.path[:0] = [str(ROOT / "research" / "quantdata"), str(ROOT)]
    from client import QuantData                       # noqa: E402

    end = pd.Timestamp.utcnow().floor("s")
    start = end - pd.Timedelta(days=days)
    frame = QuantData().pages(
        "qd_get_news_articles", page_size=100, max_pages=max_pages,
        tickers=[ticker.upper()],
        startTime=start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        endTime=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        includes=["ID", "PUBLISHED_TIME", "TITLE", "TOPICS"],
    )
    if frame.empty:
        return pd.DataFrame(columns=["id", "ts", "title", "topics"])
    frame["ts"] = pd.to_datetime(frame.publishedTime, unit="ms", utc=True
                                 ).dt.tz_convert("America/New_York")
    frame["topics"] = frame.get("topics", pd.Series(dtype=str)).fillna("")
    return (frame[["id", "ts", "title", "topics"]]
            .sort_values("ts", ascending=False).reset_index(drop=True))
