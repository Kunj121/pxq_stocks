"""Reconstructed valuation history — because no source serves one.

`get_equity_fundamentals` returns today's P/E and P/B and nothing else: there is
no historical multiple anywhere in the stack. "Is this expensive?" is therefore
not a lookup, it is a construction:

    market cap(t) = split-adjusted close(t) x diluted shares(t)
    P/E(t)        = market cap(t) / trailing-twelve-month net income known at t
    P/S(t)        = market cap(t) / trailing-twelve-month revenue known at t

and the current multiple is read as a percentile of its own history rather than
against an absolute threshold, which no single number can carry across sectors.

Three corrections separate this from a plausible-looking curve:

**Earnings are dated by when they were public, not when the quarter ended.** A
quarter ending 26 July is not known to the market until it is reported a month
later. Stamping TTM earnings at period end would let the series "know" a number
weeks early, and every multiple around a report date would be wrong in the
direction that flatters the reconstruction. Real report dates are used where
`earnings.json` has them (the trailing 8 quarters); older ones assume
`sources.REPORT_LAG_DAYS`.

**Share counts arrive on a mixed split basis and must be normalised.** This is
not hypothetical: NVDA's pulled facts carry FY2022 diluted shares of 2.535B
against FY2023's 25.07B. The 10-for-1 split of June 2024 was restated into
later filings but the oldest comparative year was never touched, because no
filing in the pulled set spans it post-split. Alpaca closes are fully
split-adjusted, so pairing them with an as-reported count misprices that year by
a factor of ten. `normalise_splits` walks the series newest-first and rescales
across any discontinuity too large to be organic — real share counts drift a few
percent a year, so a jump past `SPLIT_THRESHOLD` is a corporate action.

**P/B is deliberately not given a history.** Book value is only available
annually from the SEC facts, and for a company earning a material fraction of its
equity every quarter that goes stale fast: NVDA's last reported annual equity of
$157.3B implies a P/B of 35.7 against the vendor's current 24.0, the whole gap
being two unreported quarters of retained earnings. A percentile off that series
would be measuring the staleness, not the valuation. The current vendor P/B is
reported as a point fact instead.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import sources as S
from .attribution import load_closes

#: A year-on-year change in share count beyond this factor is a split or reverse
#: split, not issuance or buyback. Organic drift is single-digit percent.
SPLIT_THRESHOLD = 1.5

#: Sessions of price history to reconstruct multiples over (~5 years).
HISTORY_SESSIONS = 1260

#: Common split ratios a detected discontinuity is snapped to, so a 9.89x
#: measured jump is read as the 10-for-1 it was rather than carried as 9.89.
NICE_RATIOS = (2, 3, 4, 5, 6, 7, 8, 10, 15, 20)


def normalise_splits(series: pd.Series) -> tuple[pd.Series, list[dict]]:
    """Rescale a share-count series onto its most recent split basis.

    Returns the corrected series and one record per correction applied, so the
    adjustment is auditable rather than silent.
    """
    if len(series) < 2:
        return series, []
    values = series.to_numpy(dtype=float).copy()
    corrections: list[dict] = []
    factor = 1.0
    for i in range(len(values) - 1, 0, -1):
        older, newer = series.iloc[i - 1], series.iloc[i]
        if not (older > 0 and newer > 0):
            continue
        ratio = newer / older
        if ratio > SPLIT_THRESHOLD or ratio < 1 / SPLIT_THRESHOLD:
            forward = ratio if ratio > 1 else 1 / ratio
            snapped = min(NICE_RATIOS, key=lambda r: abs(r - forward))
            step = snapped if ratio > 1 else 1 / snapped
            factor *= step
            corrections.append({
                "before": str(pd.Timestamp(series.index[i - 1]).date()),
                "measured_ratio": float(ratio),
                "applied": float(step),
                "note": f"{snapped}-for-1 {'split' if ratio > 1 else 'reverse split'}",
            })
        values[i - 1] = series.iloc[i - 1] * factor
    return pd.Series(values, index=series.index), corrections


def known_as_of(financials: pd.DataFrame, earnings: pd.DataFrame) -> pd.DataFrame:
    """Attach the date each quarter's numbers became public.

    Joined on the fiscal (year, quarter) labels, which the two Robinhood
    endpoints share. Quarters with no matching report row fall back to
    `sources.REPORT_LAG_DAYS` past period end.
    """
    frame = financials.copy()
    frame["known_date"] = frame.period_end_date + pd.Timedelta(days=S.REPORT_LAG_DAYS)
    frame["known_source"] = "assumed lag"
    if not earnings.empty and "fiscal_quarter" in frame:
        lookup = {(int(r.fiscal_year), int(r.quarter)): r.report_date
                  for r in earnings.itertuples() if pd.notna(r.report_date)}
        for i, row in frame.iterrows():
            if pd.isna(row.get("fiscal_quarter")):
                continue
            hit = lookup.get((int(row.fiscal_year), int(row.fiscal_quarter)))
            if hit is not None:
                frame.at[i, "known_date"] = hit
                frame.at[i, "known_source"] = "reported"
    return frame


def _ttm_at(frame: pd.DataFrame, column: str, dates: pd.DatetimeIndex) -> pd.Series:
    """Trailing-four-quarter sum of `column`, as known on each date in `dates`.

    A date with fewer than four quarters public gets NaN rather than a partial
    sum — three quarters annualised as if they were four understates the
    denominator and makes the multiple look high.
    """
    known = frame.dropna(subset=["known_date"]).sort_values("known_date")
    kd = known.known_date.to_numpy("datetime64[ns]")
    vals = known[column].to_numpy(dtype=float)
    naive = dates.tz_localize(None).to_numpy("datetime64[ns]") if dates.tz else \
        dates.to_numpy("datetime64[ns]")
    out = np.full(len(naive), np.nan)
    idx = np.searchsorted(kd, naive, side="right")       # quarters public by date
    for i, n in enumerate(idx):
        if n >= 4:
            out[i] = vals[n - 4:n].sum()
    return pd.Series(out, index=dates)


def history(ticker: str, snap: dict | None = None) -> dict:
    """Reconstruct the P/E and P/S history and locate today inside it."""
    ticker = ticker.upper()
    snap = snap if snap is not None else S.snapshot(ticker)
    quarterly = S.financials(ticker, "quarterly")
    if quarterly.empty:
        return {"available": False, "reason": "no quarterly financials in the store"}

    stamped = known_as_of(quarterly, S.earnings(ticker))
    closes = load_closes([ticker], HISTORY_SESSIONS)
    if ticker not in closes:
        return {"available": False, "reason": f"Alpaca served no bars for {ticker}"}
    price = closes[ticker].dropna()

    # Share count: annual from the SEC facts, split-normalised, held flat between
    # reports and back-filled before the first. Falls back to today's count when
    # the SEC lane is absent, which makes the *level* of old multiples wrong in
    # proportion to buybacks since — flagged, not hidden.
    facts = S.sec_facts(ticker)
    raw_shares = S.fact_series(facts, S.SHARES)
    corrections: list[dict] = []
    # Some filers tag the diluted count in thousands (TEM: 174,264 against a
    # vendor count of 182M). Shares are the one fact with an independent check —
    # today's vendor count — so rescale when the two disagree by ~1000x, and say
    # so in the basis string. A mixed-basis count silently divides every
    # reconstructed multiple by 1000.
    shares_scale = 1.0
    vendor_count = float(snap.get("shares_outstanding") or np.nan)
    if not raw_shares.empty and np.isfinite(vendor_count) and vendor_count > 0:
        ratio = vendor_count / float(raw_shares.iloc[-1])
        if 200 < ratio < 5000:
            shares_scale = 1000.0
            raw_shares = raw_shares * shares_scale
    if raw_shares.empty:
        shares = pd.Series(snap.get("shares_outstanding", np.nan), index=price.index)
        shares_basis = "current count held constant (no SEC share history)"
    else:
        adjusted, corrections = normalise_splits(raw_shares)
        idx = pd.DatetimeIndex([pd.Timestamp(d) for d in adjusted.index])
        annual = pd.Series(adjusted.to_numpy(), index=idx).sort_index()
        annual.index = annual.index.tz_localize(price.index.tz)
        shares = annual.reindex(price.index.union(annual.index)).ffill().bfill()
        shares = shares.reindex(price.index)
        shares_basis = "annual diluted count, split-normalised, held flat between filings"
        if shares_scale != 1.0:
            shares_basis += " (filer tags shares in thousands; rescaled x1000 against the vendor count)"

    mcap = price * shares
    ttm_ni = _ttm_at(stamped, "net_income", price.index)
    ttm_rev = _ttm_at(stamped, "revenue", price.index)

    pe = (mcap / ttm_ni).where(ttm_ni > 0)
    ps = (mcap / ttm_rev).where(ttm_rev > 0)

    series = pd.DataFrame({"close": price, "shares": shares, "market_cap": mcap,
                           "ttm_net_income": ttm_ni, "ttm_revenue": ttm_rev,
                           "pe": pe, "ps": ps})

    def locate(s: pd.Series) -> dict:
        clean = s.dropna()
        if len(clean) < 60:
            return {"available": False}
        now = float(clean.iloc[-1])
        return {"available": True, "current": now,
                "percentile": float((clean < now).mean() * 100),
                "median": float(clean.median()),
                "p10": float(clean.quantile(0.10)), "p90": float(clean.quantile(0.90)),
                "min": float(clean.min()), "max": float(clean.max()),
                "observations": int(len(clean)),
                "start": str(clean.index[0].date()), "end": str(clean.index[-1].date())}

    return {
        "available": True,
        "series": series,
        "pe": locate(pe), "ps": locate(ps),
        "shares_basis": shares_basis,
        "split_corrections": corrections,
        "vendor_pe": snap.get("pe_ratio"),
        "vendor_pb": snap.get("pb_ratio"),
        "pb_note": ("book value is annual-only in the SEC facts, so P/B is reported "
                    "as today's vendor figure without a history — see the module docstring"),
    }
