"""Assemble the deal sample, then run the study over it.

The sample rules are all exclusions, and each one removes filings that are not
the event being studied rather than deals that are inconvenient:

* no size parsed -- a preliminary supplement with blanks where the amounts go,
  and no later filing in the cluster that filled them in;
* below ``MIN_NOTIONAL`` -- a retail structured note, not corporate funding;
* an exchange offer, which raises nothing;
* an equity offering or merger prospectus, which has no notes tranches and so
  parses to nothing anyway;
* too early in the price history to fit a market model.

Earnings proximity is recorded but not excluded here, because whether to drop
those deals is the central judgement of the study and belongs in the analysis,
not buried in a loader.
"""
from __future__ import annotations

import logging

import pandas as pd

from . import DATA, OUT, START
from . import classify, deals as D, eventstudy as ES
from .universe import PRICING_FORMS, filing_index, resolve_ciks

log = logging.getLogger(__name__)

#: Below this a 424B filing is a retail note programme, not a funding event.
#: The smallest genuine benchmark deal from an issuer of this size is $300m.
MIN_NOTIONAL = 3e8

#: Filings before this are read only to make the first clusters whole; the
#: price history cannot support an event study on them.
FILINGS_FROM = "2015-06-01"


def build_filings(symbols_by_group: dict[str, list[str]], edgar) -> pd.DataFrame:
    """The pricing-form filing index for every issuer, with its group label."""
    frames, rows = [], []
    for group, symbols in symbols_by_group.items():
        table = resolve_ciks(symbols, edgar)
        table["group"] = group
        rows.append(table)
    ciks = pd.concat(rows, ignore_index=True).drop_duplicates("symbol")
    for row in ciks.itertuples():
        frames.append(filing_index(row.cik, row.symbol, forms=PRICING_FORMS,
                                   cache_dir=DATA / "edgar" / "submissions"))
    index = pd.concat(frames, ignore_index=True)
    return index.merge(ciks[["symbol", "group"]], on="symbol", how="left")


def sample(raw: pd.DataFrame, *, min_notional: float = MIN_NOTIONAL,
           start: str = START) -> pd.DataFrame:
    """Apply the exclusions and report what each one removed."""
    steps = [("parsed from EDGAR", raw)]
    out = raw[raw["usd_notional"].notna()]
    steps.append(("size parsed", out))
    out = out[out["usd_notional"] >= min_notional]
    steps.append((f"at least ${min_notional / 1e6:.0f}m", out))
    out = out[~out["is_exchange_offer"]]
    steps.append(("not an exchange offer", out))
    out = out[~out["is_structured"]]
    steps.append(("not a structured note", out))
    out = out[pd.to_datetime(out["event_date"]) >= pd.Timestamp(start)]
    steps.append((f"priced since {start}", out))
    for (name, before), (_, after) in zip(steps, steps[1:]):
        log.info("%-28s %5d -> %5d", name, len(before), len(after))
    return out.reset_index(drop=True)


def earnings_map(ciks: pd.DataFrame) -> dict[str, pd.DatetimeIndex]:
    """Earnings release dates per symbol, from cached 8-K Item 2.02 filings."""
    from research.fundamental_ls.guidance import earnings_dates
    out = {}
    for row in ciks.itertuples():
        dates = earnings_dates(int(row.cik), cache_dir=DATA / "edgar" / "submissions")
        if len(dates):
            out[row.symbol] = dates
    return out


def study(events: pd.DataFrame, close: pd.DataFrame, *, draws: int = 500,
          market_symbol: str = "SPY") -> dict[str, pd.DataFrame]:
    """Scored events, the placebo null, and the summary table."""
    scored = ES.run(events, close, market_symbol)
    fitted = scored[scored["fit"]]
    null = ES.placebo_null(fitted, close, draws=draws, market_symbol=market_symbol)
    return {"scored": scored, "null": null,
            "summary": ES.summarise(fitted, null)}


def write(tables: dict[str, pd.DataFrame], prefix: str = "") -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, frame in tables.items():
        if frame is None or frame.empty:
            continue
        path = OUT / f"{prefix}{name}.parquet"
        frame.to_parquet(path, index=name == "null")
        log.info("wrote %s (%d rows)", path, len(frame))


#: Columns taken from the fundamentals panel. All of them are stamped with the
#: date they became public, so a deal is matched to what was known before it.
PANEL_ITEMS = ["market_cap", "cash", "debt_long", "debt_current", "capex_ttm",
               "revenue_ttm", "operating_income_ttm", "cfo_ttm", "buybacks_ttm",
               "price", "shares_diluted_wavg_q"]


def attach_scale(deals: pd.DataFrame, panel_path=None,
                 date_column: str = "event_date") -> pd.DataFrame:
    """Scale each deal by the issuer as it stood the month before it priced.

    A $5bn deal is a different event for a $200bn company than for a $2tn one,
    and a first bond from a net-cash issuer is a different event from the tenth
    from a levered one. The scaling columns are what let those be told apart:

    ``notional_to_mcap``
        Deal size over market capitalisation -- how much of the firm is being
        financed.
    ``notional_to_debt``
        Deal size over debt already outstanding -- whether this is an increment
        or a step change.
    ``net_cash_to_mcap``
        Cash less debt, over market cap, before the deal. Negative means the
        issuer was already levered.

    The panel is monthly and point-in-time, and the month taken is the last one
    ending strictly before the deal, so nothing filed after the deal can reach
    these columns.
    """
    import pandas as pd

    from research.fundamental_ls import DATA as FDATA
    path = panel_path or FDATA / "panel_monthly.parquet"
    panel = pd.read_parquet(path)
    keep = [c for c in PANEL_ITEMS if c in panel.columns]
    panel = panel[keep].reset_index()
    out = deals.copy()
    # merge_asof refuses to join datetime64[us] to datetime64[ns], and the two
    # sources disagree: parquet round-trips the panel at nanoseconds and the
    # deal dates at microseconds. Pin both.
    out["_when"] = pd.to_datetime(out[date_column]).astype("datetime64[ns]")
    panel["month_end"] = pd.to_datetime(panel["month_end"]).astype("datetime64[ns]")
    out = out.sort_values("_when")
    panel = panel.sort_values("month_end")
    merged = pd.merge_asof(
        out, panel, left_on="_when", right_on="month_end", by="symbol",
        direction="backward", allow_exact_matches=False)
    # The panel's market cap is empty for some multi-class filers -- Meta and
    # Comcast among them, because neither reports a plain shares-outstanding
    # fact under the concept it reads. Diluted weighted-average shares are
    # reported, and price times that count recovers the scale: Meta at $612 and
    # 2.564bn diluted shares is $1.57tn, which is the right order.
    #
    # That column cannot be used as it stands. It is a derived quarterly figure,
    # negative in 29,511 of the panel's rows where its inputs disagree -- Meta
    # reads -4,000,000 shares for the first three months of 2026 before
    # returning to 2.564bn. Left alone it turns a $25bn deal into -1092% of
    # market cap. So only positive counts are used, matched as of the latest
    # month that has one, which keeps the fallback point-in-time: it reaches
    # back for a share count, never forward.
    merged["market_cap"] = merged["market_cap"].where(merged["market_cap"] > 0)
    if {"price", "shares_diluted_wavg_q"} <= set(panel.columns):
        shares = (panel.loc[panel["shares_diluted_wavg_q"] > 0,
                            ["month_end", "symbol", "shares_diluted_wavg_q"]]
                       .rename(columns={"shares_diluted_wavg_q": "shares_positive"})
                       .sort_values("month_end"))
        merged = pd.merge_asof(
            merged.sort_values("_when"), shares, left_on="_when",
            right_on="month_end", by="symbol", direction="backward",
            allow_exact_matches=False, suffixes=("", "_shares"))
        fallback = merged["price"] * merged["shares_positive"]
    else:
        fallback = pd.Series(float("nan"), index=merged.index, dtype="float64")
    merged["mcap_basis"] = "panel"
    missing = merged["market_cap"].isna()
    merged.loc[missing, "mcap_basis"] = fallback[missing].notna().map(
        {True: "diluted_shares", False: "missing"})
    merged["market_cap"] = merged["market_cap"].fillna(fallback)
    merged["market_cap"] = merged["market_cap"].where(merged["market_cap"] > 0)
    merged["notional_to_mcap"] = merged["usd_notional"] / merged["market_cap"]
    total_debt = merged.get("debt_long", 0).fillna(0) + merged.get("debt_current", 0).fillna(0)
    merged["total_debt"] = total_debt.replace(0, pd.NA)
    merged["notional_to_debt"] = merged["usd_notional"] / merged["total_debt"]
    merged["net_cash_to_mcap"] = (merged["cash"] - total_debt) / merged["market_cap"]
    if "capex_ttm" in merged:
        merged["notional_to_capex"] = merged["usd_notional"] / merged["capex_ttm"].abs()
    return merged.drop(columns="_when")
