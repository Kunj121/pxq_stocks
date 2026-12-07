"""Candidate signals from the panel, with next-month returns to score them on.

The candidate list is the established factor literature, not a search over
the panel's columns: with ~130 monthly cross-sections a search would mostly
find noise. Each signal is oriented so that a higher value is expected to
earn a higher return, so a positive rank correlation means "works as the
literature says". Changes are 12-month differences of the same ratio for the
same company, and a change in a price-based ratio is split into its price
part (momentum, listed separately) and its fundamental part (growth).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .ratios import add_ratios

#: name -> (source column, orientation, family, kind)
SIGNALS: dict[str, tuple[str, int, str, str]] = {
    # value: cheapness on today's price
    "earnings_yield":      ("earnings_yield", +1, "value", "level"),
    "book_to_market":      ("book_to_market", +1, "value", "level"),
    "sales_to_price":      ("sales_to_price", +1, "value", "level"),
    "cfo_to_price":        ("cfo_to_price", +1, "value", "level"),
    "fcf_yield":           ("fcf_yield", +1, "value", "level"),
    "ebit_to_ev":          ("ebit_to_ev", +1, "value", "level"),
    "shareholder_yield":   ("shareholder_yield", +1, "value", "level"),
    "debt_to_market":      ("debt_to_market", +1, "value", "level"),
    "roi_market":          ("roi_market", +1, "value", "level"),
    # profitability and quality: what the business earns
    "roe":                 ("roe", +1, "quality", "level"),
    "roa":                 ("roa", +1, "quality", "level"),
    "gross_profit_to_assets": ("gross_profit_to_assets", +1, "quality", "level"),
    "operating_margin":    ("operating_margin", +1, "quality", "level"),
    "accruals":            ("accruals", -1, "quality", "level"),
    "leverage":            ("leverage", -1, "quality", "level"),
    # investment: growing the balance sheet is bad news on average
    "asset_growth":        ("asset_growth", -1, "investment", "level"),
    "net_issuance":        ("net_issuance", -1, "investment", "level"),
    # price-based controls
    "momentum_12_1":       ("momentum_12_1", +1, "price", "level"),
    "reversal_1m":         ("reversal_1m", -1, "price", "level"),
    "size":                ("log_market_cap", -1, "price", "level"),
    # changes over 12 months (fundamental part only; the price part is momentum)
    "earnings_growth":     ("earnings_growth", +1, "change", "change"),
    "revenue_growth":      ("revenue_growth", +1, "change", "change"),
    "d_roe":               ("d_roe", +1, "change", "change"),
    "d_gross_profit_to_assets": ("d_gross_profit_to_assets", +1, "change", "change"),
    "d_operating_margin":  ("d_operating_margin", +1, "change", "change"),
    "d_accruals":          ("d_accruals", -1, "change", "change"),
    "d_leverage":          ("d_leverage", -1, "change", "change"),
    "d_earnings_yield":    ("d_earnings_yield", +1, "change", "change"),   # raw change, both parts
}
LAG_MONTHS = 12
MIN_NAMES = 300


def _period(index: pd.DatetimeIndex) -> pd.PeriodIndex:
    return pd.DatetimeIndex(index).to_period("M")


def _lagged(frame: pd.DataFrame, columns: list[str], months: int) -> pd.DataFrame:
    """The same columns ``months`` earlier for the same symbol, aligned by calendar month."""
    key = frame[["period", "symbol"]].copy()
    key["period"] = key["period"] - months
    lag = frame[["period", "symbol", *columns]].rename(columns={c: f"{c}__lag" for c in columns})
    out = key.merge(lag, on=["period", "symbol"], how="left")
    out.index = frame.index
    return out[[f"{c}__lag" for c in columns]]


def build(panel: pd.DataFrame) -> pd.DataFrame:
    """Signals, next-month return and grouping columns for the modelling universe.

    Rows are ``(month_end, symbol)`` for members of the modelling universe
    (``in_model & primary_symbol``); the next-month return is the symbol's own
    ``price_adj`` move to the next month-end, NaN if the symbol has no close
    then (a delisting month is lost, which biases the short leg up slightly).
    """
    p = panel.reset_index()
    p["period"] = _period(p["month_end"])
    p = p.sort_values(["symbol", "month_end"]).reset_index(drop=True)

    # Next-month return and the price-based signals need every priced row,
    # not just modelling members, so build them before filtering.
    nxt = _lagged(p, ["price_adj"], -1)["price_adj__lag"]
    p["ret_fwd"] = nxt / p["price_adj"] - 1.0
    lag1 = _lagged(p, ["price_adj"], 1)["price_adj__lag"]
    lag12 = _lagged(p, ["price_adj"], 12)["price_adj__lag"]
    p["momentum_12_1"] = lag1 / lag12 - 1.0
    p["reversal_1m"] = p["price_adj"] / lag1 - 1.0

    p = add_ratios(p)
    p["log_market_cap"] = np.log(p["market_cap"].where(p["market_cap"] > 0))

    lagged_cols = ["net_income_ttm", "revenue_ttm", "roe", "gross_profit_to_assets",
                   "operating_margin", "accruals", "leverage", "earnings_yield"]
    lag = _lagged(p, lagged_cols, LAG_MONTHS)
    ni0 = lag["net_income_ttm__lag"]
    p["earnings_growth"] = (p["net_income_ttm"] - ni0) / ni0.abs().replace(0.0, np.nan)
    p["revenue_growth"] = p["revenue_ttm"] / lag["revenue_ttm__lag"].replace(0.0, np.nan) - 1.0
    for c in ("roe", "gross_profit_to_assets", "operating_margin", "accruals", "leverage", "earnings_yield"):
        p[f"d_{c}"] = p[c] - lag[f"{c}__lag"]

    keep = p["in_model"].astype(bool) & p["primary_symbol"].astype(bool)
    cols = ["month_end", "symbol", "cik", "gics_sector", "ff12", "market_cap", "price_adj", "ret_fwd",
            "gics_source", "derived_any", "filed_lag_days", "symbol_reused"]
    for name, (col, sign, _, _) in SIGNALS.items():
        p[name] = sign * p[col].replace([np.inf, -np.inf], np.nan)
    out = p.loc[keep, cols + list(SIGNALS)].set_index(["month_end", "symbol"]).sort_index()
    return out
