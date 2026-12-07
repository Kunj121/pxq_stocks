"""Market-model abnormal returns around each deal, and an honest null for them.

The mechanics are the standard ones: fit a market model on a window that ends
before the event, predict the event window from it, and call the residual the
abnormal return. Two choices in here are not standard and are the reason the
numbers below can be read at all.

Inference is by issuer placebo, not by cross-sectional t-stat. Bond deals are
not independent draws. They cluster in the issuance calendar -- the week after
earnings, the first week of a quarter, the days after a Fed meeting -- and in
2025-26 they cluster in a handful of names funding the same AI capex. A
cross-sectional standard error assumes away exactly that, and will manufacture
significance from a single crowded week. So the null here is built by drawing
placebo dates from the same issuers, far enough from any real deal, and
measuring how often the placebo mean beats the observed one.

Earnings are treated as a disqualifying confound rather than noise. A large
issuer very often prices a deal in the days after it reports, once the blackout
lifts: Meta's $30bn came the morning after the October 2025 print that took the
stock down 11% on capex guidance. An event study that keeps those dates is
measuring the earnings reaction and calling it a bond effect.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

#: Market-model fit window, in trading days before the event. It ends well
#: before the event so a pre-announcement drift cannot leak into the beta.
EST_START, EST_END = -260, -31
#: The fit needs enough of that window to mean anything.
MIN_EST_DAYS = 120

#: Event windows reported. ``(-1, 1)`` is the headline: a deal launches in the
#: morning and prices that afternoon, and the filing record pins the date to
#: within a day, so a three-day window is the narrowest one that is certain to
#: contain the announcement.
WINDOWS = {"pre": (-5, -2), "ann": (-1, 1), "day0": (0, 0), "post": (2, 5),
           "week": (0, 5), "month": (0, 21), "quarter": (0, 63)}

#: A placebo date this close to a real deal by the same issuer is not a placebo.
PLACEBO_EXCLUSION = 45


def _returns(close: pd.DataFrame) -> pd.DataFrame:
    return close.sort_index().pct_change()


def market_model(stock: pd.Series, market: pd.Series, loc: int) -> tuple[float, float, float] | None:
    """OLS alpha, beta and residual sigma on the estimation window before ``loc``.

    ``loc`` is the event's integer position in the shared return index, so the
    window is in trading days and needs no calendar arithmetic.
    """
    lo, hi = loc + EST_START, loc + EST_END
    if lo < 0:
        return None
    y = stock.iloc[lo:hi + 1]
    x = market.iloc[lo:hi + 1]
    ok = y.notna() & x.notna()
    if int(ok.sum()) < MIN_EST_DAYS:
        return None
    y, x = y[ok].to_numpy(), x[ok].to_numpy()
    design = np.column_stack([np.ones_like(x), x])
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ coef
    dof = max(len(y) - 2, 1)
    return float(coef[0]), float(coef[1]), float(np.sqrt(resid @ resid / dof))


def car(stock: pd.Series, market: pd.Series, loc: int, alpha: float, beta: float,
        window: tuple[int, int]) -> float | None:
    """Cumulative abnormal return over ``window``, in trading days around ``loc``.

    Abnormal returns are summed rather than compounded. Over windows this short
    the difference is immaterial, and the sum is what the residual variance
    scales with, so the two halves of the test stay consistent.
    """
    lo, hi = loc + window[0], loc + window[1]
    if lo < 0 or hi >= len(stock):
        return None
    y = stock.iloc[lo:hi + 1]
    x = market.iloc[lo:hi + 1]
    if y.isna().any() or x.isna().any():
        return None
    return float((y - (alpha + beta * x)).sum())


def run(events: pd.DataFrame, close: pd.DataFrame, market_symbol: str = "SPY", *,
        windows: dict | None = None, date_column: str = "event_date") -> pd.DataFrame:
    """Abnormal returns for every event, one row per event.

    ``events`` needs ``symbol`` and ``date_column``; every other column is
    carried through so the result can be cut by deal size, group or flag.
    """
    windows = windows or WINDOWS
    returns = _returns(close)
    if market_symbol not in returns:
        raise KeyError(f"market symbol {market_symbol} missing from the price frame")
    market = returns[market_symbol]
    index = returns.index
    rows = []
    for event in events.itertuples():
        symbol = event.symbol
        when = pd.Timestamp(getattr(event, date_column))
        record = {c: getattr(event, c) for c in events.columns if hasattr(event, c)}
        record.update({"fit": False, "alpha": np.nan, "beta": np.nan, "sigma": np.nan,
                       "event_loc_date": pd.NaT})
        if symbol not in returns.columns or pd.isna(when):
            rows.append(record)
            continue
        # The first session on or after the stated date: a deal that prices
        # after the close, or on a holiday, is first tradable the next session.
        loc = int(index.searchsorted(when, side="left"))
        if loc >= len(index):
            rows.append(record)
            continue
        stock = returns[symbol]
        fit = market_model(stock, market, loc)
        if fit is None:
            rows.append(record)
            continue
        alpha, beta, sigma = fit
        record.update({"fit": True, "alpha": alpha, "beta": beta, "sigma": sigma,
                       "event_loc_date": index[loc]})
        for name, window in windows.items():
            value = car(stock, market, loc, alpha, beta, window)
            record[f"car_{name}"] = value
            width = window[1] - window[0] + 1
            # Standardised by the fitted residual sigma, so a volatile name's
            # 2% move is not read as the same news as a quiet name's 2%.
            record[f"scar_{name}"] = (None if value is None
                                      else value / (sigma * np.sqrt(width)))
        rows.append(record)
    return pd.DataFrame(rows)


def placebo_dates(events: pd.DataFrame, close: pd.DataFrame, *, draws: int = 200,
                  seed: int = 20261029, exclusion: int = PLACEBO_EXCLUSION,
                  date_column: str = "event_date",
                  local_sessions: int | None = None) -> pd.DataFrame:
    """``draws`` placebo samples, each one date per event, from the same issuers.

    Each placebo sample has the same issuer composition and the same number of
    events as the real sample, and each placebo date is at least ``exclusion``
    trading days from every real deal by that issuer. The point is a null that
    inherits the sample's concentration: if a result only exists because the
    feed is six names in one quarter, the placebo distribution will be just as
    wide and the result will not clear it.

    ``local_sessions`` additionally confines each placebo date to within that
    many sessions of the real event it replaces, which changes what the test
    asks. Drawn from the whole history, the null answers "is a bond day unlike a
    normal day for this issuer" -- and a sample concentrated in one bad stretch
    for one industry will clear it on the strength of the stretch alone. Drawn
    locally, it answers "is the bond day unlike its own neighbours", which is
    the question when the events cluster in time. For the 2025-26 technology
    deals the two differ, and only the second is informative.
    """
    rng = np.random.default_rng(seed)
    index = close.sort_index().index
    real: dict[str, list[int]] = {}
    for event in events.itertuples():
        when = pd.Timestamp(getattr(event, date_column))
        if pd.isna(when):
            continue
        real.setdefault(event.symbol, []).append(int(index.searchsorted(when)))
    # A date is eligible if it has room for the estimation window and the
    # longest event window, and is clear of every real deal by that issuer.
    eligible: dict[str, np.ndarray] = {}
    span = max(hi for _, hi in WINDOWS.values())
    for symbol, locs in real.items():
        lo_bound, hi_bound = -EST_START, len(index) - span - 1
        candidates = np.arange(lo_bound, hi_bound)
        if candidates.size == 0:
            eligible[symbol] = candidates
            continue
        keep = np.ones(candidates.size, dtype=bool)
        for loc in locs:
            keep &= np.abs(candidates - loc) > exclusion
        eligible[symbol] = candidates[keep]
    rows = []
    for event in events.itertuples():
        pool = eligible.get(event.symbol)
        if pool is None or pool.size == 0:
            continue
        if local_sessions is not None:
            when = pd.Timestamp(getattr(event, date_column))
            if pd.isna(when):
                continue
            here = int(index.searchsorted(when))
            pool = pool[np.abs(pool - here) <= local_sessions]
            if pool.size == 0:
                continue
        picks = rng.choice(pool, size=draws, replace=True)
        for draw, loc in enumerate(picks):
            rows.append({"draw": draw, "symbol": event.symbol,
                         "event_date": index[int(loc)]})
    return pd.DataFrame(rows)


def placebo_null(events: pd.DataFrame, close: pd.DataFrame, *, draws: int = 200,
                 market_symbol: str = "SPY", seed: int = 20261029,
                 date_column: str = "event_date",
                 local_sessions: int | None = None) -> pd.DataFrame:
    """Mean CAR of each placebo sample: the null distribution of the headline number."""
    samples = placebo_dates(events, close, draws=draws, seed=seed,
                            date_column=date_column, local_sessions=local_sessions)
    if samples.empty:
        return pd.DataFrame()
    scored = run(samples, close, market_symbol, date_column="event_date")
    cols = [c for c in scored.columns if c.startswith("car_")]
    return scored.groupby("draw")[cols].mean()


def summarise(scored: pd.DataFrame, null: pd.DataFrame | None = None) -> pd.DataFrame:
    """Mean and median CAR per window, with the placebo p-value where available.

    ``p_placebo`` is two-sided: the share of placebo samples whose mean CAR is
    at least as far from zero as the observed one.
    """
    rows = []
    for column in [c for c in scored.columns if c.startswith("car_")]:
        series = scored[column].dropna()
        if series.empty:
            continue
        window = column.removeprefix("car_")
        row = {"window": window, "days": "%d..%d" % WINDOWS[window],
               "n": int(series.size), "mean_bp": 1e4 * series.mean(),
               "median_bp": 1e4 * series.median(),
               "share_positive": float((series > 0).mean()),
               "sd_bp": 1e4 * series.std()}
        # Reported for comparison only; it assumes the events are independent,
        # which they are not.
        row["t_naive"] = series.mean() / (series.std() / np.sqrt(series.size)) \
            if series.std() > 0 else np.nan
        if null is not None and column in null:
            draws = null[column].dropna()
            row["p_placebo"] = float((draws.abs() >= abs(series.mean())).mean()) \
                if draws.size else np.nan
            row["null_sd_bp"] = 1e4 * draws.std()
        rows.append(row)
    return pd.DataFrame(rows)
