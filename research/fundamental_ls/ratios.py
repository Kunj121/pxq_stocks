"""Ratios on top of the point-in-time panel, at month-end or daily.

The panel stores raw accounting items with the date each became public, the
price, and the as-of share count on the price's split basis. Every ratio is
computed from those at the date it is asked for, so anything with price or
market cap in it moves every day while the accounting inputs step only on
filing dates. Nothing here can look ahead: the price is that day's close and
the accounting value is the one filed before it.

``add_ratios`` is the one place the formulas live; it works on the monthly
panel and on the daily frame that ``daily`` assembles from the same inputs.
``daily`` uses the strict rule a filing accepted on day *t* is usable at the
close of *t+1* (``lag_sessions=1``), the ``effective_date`` convention.
"""
from __future__ import annotations

import logging
from typing import Sequence

import numpy as np
import pandas as pd

from backtest.data import load_bars
from backtest.writers import read_frame

from . import DATA
from .panel import ITEMS_FLOW, ITEMS_INSTANT, as_of, frontier
from .prices import cumulative_split_factor

log = logging.getLogger(__name__)

#: Flow items a daily series carries (TTM) and instants it carries (latest).
DAILY_FLOWS = ("revenue", "gross_profit", "operating_income", "net_income", "eps_diluted",
               "cfo", "capex", "da", "dividends", "buybacks")
DAILY_INSTANTS = ("total_assets", "equity", "cash", "st_investments", "debt_current", "debt_long",
                  "preferred", "minority_interest", "shares_outstanding")


def _col(frame: pd.DataFrame, name: str) -> pd.Series:
    return frame[name] if name in frame else pd.Series(np.nan, index=frame.index)


def _safe_div(num: pd.Series, den: pd.Series) -> pd.Series:
    """Division that returns NaN, never inf, where the denominator is zero."""
    out = num / den.replace(0.0, np.nan)
    return out.replace([np.inf, -np.inf], np.nan)


def add_ratios(frame: pd.DataFrame, *, suffix: str = "_ttm") -> pd.DataFrame:
    """Add the standard ratio columns to a panel-shaped frame.

    ``suffix`` names the trailing-flow columns (``net_income_ttm`` in the
    panel; the daily builder uses the same suffix). Price-based ratios move
    with ``market_cap``; accounting ratios move only on filing dates.
    """
    f = frame.copy()
    ni, rev, gp = _col(f, f"net_income{suffix}"), _col(f, f"revenue{suffix}"), _col(f, f"gross_profit{suffix}")
    ebit, cfo, capex, da = (_col(f, f"operating_income{suffix}"), _col(f, f"cfo{suffix}"),
                            _col(f, f"capex{suffix}"), _col(f, f"da{suffix}"))
    mcap, equity, assets = _col(f, "market_cap"), _col(f, "equity"), _col(f, "total_assets")
    cash = _col(f, "cash").fillna(0.0) + _col(f, "st_investments").fillna(0.0)
    debt = _col(f, "debt_long").fillna(0.0) + _col(f, "debt_current").fillna(0.0)
    pref, nci = _col(f, "preferred").fillna(0.0), _col(f, "minority_interest").fillna(0.0)

    f["debt_total"] = debt
    f["ev"] = mcap + debt + pref + nci - cash
    # -- price-based: move with the price ----------------------------------------
    f["pe"] = _safe_div(mcap, ni)                       # negative where earnings are negative
    f["earnings_yield"] = _safe_div(ni, mcap)           # the monotone version of P/E
    f["book_to_market"] = _safe_div(equity - pref, mcap)
    f["sales_to_price"] = _safe_div(rev, mcap)
    f["cfo_to_price"] = _safe_div(cfo, mcap)
    f["fcf_yield"] = _safe_div(cfo - capex.fillna(0.0), mcap)
    f["debt_to_market"] = _safe_div(debt, mcap)         # the "daily D/M"
    f["ebit_to_ev"] = _safe_div(ebit, f["ev"])
    f["ev_to_ebitda"] = _safe_div(f["ev"], ebit + da.fillna(0.0))
    f["roi_market"] = _safe_div(ni, debt + mcap)        # the "daily ROI": earnings on market capital
    f["shareholder_yield"] = _safe_div(_col(f, f"dividends{suffix}").fillna(0.0)
                                       + _col(f, f"buybacks{suffix}").fillna(0.0), mcap)
    # -- accounting: step on filing dates ----------------------------------------
    f["roe"] = _safe_div(ni, equity)
    f["roa"] = _safe_div(ni, assets)
    f["gross_profit_to_assets"] = _safe_div(gp, assets)
    f["operating_margin"] = _safe_div(ebit, rev)
    f["accruals"] = _safe_div(ni - cfo, assets)
    f["leverage"] = _safe_div(debt, assets)
    if "total_assets_lag4q" in f:
        f["asset_growth"] = _safe_div(assets, _col(f, "total_assets_lag4q")) - 1.0
    if "shares_outstanding_lag4q" in f:
        f["net_issuance"] = _safe_div(_col(f, "shares_outstanding"), _col(f, "shares_outstanding_lag4q")) - 1.0
    return f


RATIO_COLUMNS = ["debt_total", "ev", "pe", "earnings_yield", "book_to_market", "sales_to_price",
                 "cfo_to_price", "fcf_yield", "debt_to_market", "ebit_to_ev", "ev_to_ebitda",
                 "roi_market", "shareholder_yield", "roe", "roa", "gross_profit_to_assets",
                 "operating_margin", "accruals", "leverage", "asset_growth", "net_issuance"]


# -- daily series -------------------------------------------------------------


def assemble_daily(prices: pd.DataFrame, fundamentals_q: pd.DataFrame, universe: pd.DataFrame,
                   splits: pd.DataFrame, *, lag_sessions: int = 1, today=None) -> pd.DataFrame:
    """Join daily closes to the latest-filed fundamentals, symbol by symbol.

    ``prices``: columns ``date, symbol, price`` (raw closes). ``fundamentals_q``
    is the long file the panel stage writes. A value filed on day *t* becomes
    usable ``lag_sessions`` business days later.
    """
    uni = universe.dropna(subset=["cik"]).drop_duplicates("symbol").set_index("symbol")
    rows = prices.rename(columns={"date": "month_end"}).copy()        # as_of joins on "month_end"
    rows["month_end"] = pd.to_datetime(rows["month_end"])
    rows["cik"] = rows["symbol"].map(uni["cik"])
    rows = rows.dropna(subset=["cik"])
    rows["cik"] = rows["cik"].astype("int64")
    lag = pd.offsets.BDay(lag_sessions) if lag_sessions else pd.Timedelta(0)

    ttm = fundamentals_q[fundamentals_q["kind"] == "ttm"]
    for item in DAILY_FLOWS:
        r = frontier(ttm[ttm["item"] == item])
        r = r.assign(avail=r["filed"] + lag)
        names = {"value": f"{item}_ttm"}
        if item == "net_income":
            names.update(period_end="period_end_latest", filed="filed_latest")
        rows = as_of(rows, r, names, avail="avail")
    inst = fundamentals_q[fundamentals_q["kind"] == "instant"]
    for item in DAILY_INSTANTS:
        r = frontier(inst[inst["item"] == item])
        r = r.assign(avail=r["filed"] + lag)
        names = {"value": item}
        if item == "shares_outstanding":
            names["period_end"] = "shares_basis_date"
        rows = as_of(rows, r, names, avail="avail")

    sym = rows["symbol"].to_numpy()
    f_now = cumulative_split_factor(splits, sym, rows["month_end"])
    f_basis = cumulative_split_factor(splits, sym, rows["shares_basis_date"].fillna(rows["month_end"]))
    rows["shares_reported"] = rows["shares_outstanding"]
    rows["shares_outstanding"] = rows["shares_reported"] * f_now / f_basis
    rows["market_cap"] = rows["price"] * rows["shares_outstanding"]
    rows["filed_lag_days"] = (rows["month_end"] - rows["filed_latest"]).dt.days
    out = rows.rename(columns={"month_end": "date"}).set_index(["date", "symbol"]).sort_index()
    return add_ratios(out)


def daily(symbols: Sequence[str], start: str, end: str, *, lag_sessions: int = 1,
          data_dir=None) -> pd.DataFrame:
    """Daily point-in-time ratios for ``symbols`` from the full build on disk."""
    data_dir = data_dir or DATA
    universe = read_frame(data_dir / "universe.parquet")
    fundamentals_q = read_frame(data_dir / "fundamentals_q.parquet")
    splits = read_frame(DATA / "splits.parquet") if (DATA / "splits.parquet").is_file() else pd.DataFrame()
    symbols = [s.upper() for s in symbols]
    ciks = universe.set_index("symbol")["cik"].reindex(symbols)
    fundamentals_q = fundamentals_q[fundamentals_q["cik"].isin(ciks.dropna().astype(int))]
    close = load_bars(symbols, start, end, "1Day", adjustment="raw").close
    close.index = pd.DatetimeIndex(close.index).tz_localize(None).normalize()
    prices = close.stack(future_stack=True).rename("price").reset_index()
    prices.columns = ["date", "symbol", "price"]
    prices = prices.dropna(subset=["price"])
    return assemble_daily(prices, fundamentals_q, universe, splits, lag_sessions=lag_sessions)
