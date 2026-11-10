"""Van Tharp's market-type classification, built causally from daily bars.

Sourcing
--------
Van K. Tharp published no academic paper on this.  The method appears in
*Definitive Guide to Position Sizing Strategies* and, month after month, in the
free *Van Tharp Report* market-type update.  Two measurements, crossed:

**Direction** -- the Market SQN(R) score, his System Quality Number applied to
the index's own daily percent changes rather than to a system's trade returns:

    Market SQN = sqrt(min(N, 100)) * mean(r) / stdev(r)

over the trailing ``N`` daily percent changes.  With his ``N = 100`` the
``sqrt`` term is exactly 10, so the score is ten times the window's daily
Sharpe.  It is *not* annualised and is not meant to be; the bands below are
calibrated to that raw number.

**Volatility** -- the average true range as a percent of price, then placed in
the historical distribution of itself.  Quiet / Normal / Volatile / Very
Volatile, cut at the 15th, 70th and 85th percentiles.

Crossing them gives his market type: "bull volatile", "sideways quiet", and so
on.  Tharp's own tables report five direction bands; the familiar "six market
types" collapse those to three (bull / sideways / bear) and the volatility
bands to two.  Both labels are returned.

What is assumed, and where it could be wrong
--------------------------------------------
The band edges are the published numbers (0.70 and 1.47 on the SQN score; the
15 / 70 / 85 volatility percentiles), taken symmetric about zero on the bear
side -- Tharp's write-ups state the bull edges plainly and the bear edges by
mirror.  Everything is a keyword argument so the sensitivity is testable rather
than baked in; ``evaluate.py`` varies them.

The reference series is a *price* index: no dividends.  ``raw`` SPY is the
analogue (SPY has not split since 2005, so raw and split-adjusted agree over
the Alpaca window), which is also why ``fetch.py`` asks for ``adjustment="raw"``.

Causality
---------
Every window is trailing and closed on the current bar, so the label on day *t*
is knowable at *t*'s close.  Nothing is shifted here; the one-bar lag belongs
to whatever consumes the label, and ``evaluate.py`` applies it where the
forward-looking claim is made.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Short-horizon direction for a swing strategy.
SQN_WINDOW = 10
SQN_CAP = 100  # Does not bind with a 10-observation window.

# Faster volatility measurement.
ATR_WINDOW = 14


#: Custom symmetric Market SQN bands.
#: Initial thresholds; validate with the selected SQN window.
SQN_EDGES: tuple[float, ...] = (-1.47, -0.70, 0.70, 1.47)
SQN_BANDS: tuple[str, ...] = (
    "strong bear", "bear", "sideways", "bull", "strong bull"
)


#: The ATR% window.  Tharp quotes volatility "over the last 100 days", matching
#: the SQN window; a 21-day (one-month) ATR% is the obvious faster variant and
#: is run as a sensitivity rather than as the default.

#: Percentile cuts on the ATR% distribution, and the names between them.
VOL_PERCENTILES: tuple[float, ...] = (15.0, 70.0, 85.0)
VOL_BANDS: tuple[str, ...] = ("quiet", "normal", "volatile", "very volatile")

#: Trailing window the ATR% percentile is taken against.  Tharp eyeballs a long
#: history; a 3-year trailing window keeps the ranking causal and stops a single
#: calm decade from declaring every later day volatile.  ``None`` = expanding.
VOL_LOOKBACK: int | None = 756

#: Rows before this much history have no trustworthy percentile rank.
VOL_MIN_HISTORY = 500

#: The three-way direction and two-way volatility collapse -- the "six market types".
DIRECTION_COLLAPSE = {
    "strong bull": "bull",
    "bull": "bull",
    "sideways": "sideways",
    "bear": "bear",
    "strong bear": "bear",
}
VOLATILITY_COLLAPSE = {
    "quiet": "quiet",
    "normal": "quiet",
    "volatile": "volatile",
    "very volatile": "volatile",
}


@dataclass(frozen=True)
class TharpConfig:
    """Every band edge and window, so a sensitivity run is a kwarg change."""

    sqn_window: int = SQN_WINDOW
    sqn_cap: int = SQN_CAP
    sqn_edges: tuple[float, ...] = SQN_EDGES
    atr_window: int = ATR_WINDOW
    vol_percentiles: tuple[float, ...] = VOL_PERCENTILES
    vol_lookback: int | None = VOL_LOOKBACK
    vol_min_history: int = VOL_MIN_HISTORY
    label: str = "tharp"  # a name for the run, carried into reports
    extra: dict = field(default_factory=dict)


def market_sqn(close: pd.Series, window: int = SQN_WINDOW, cap: int = SQN_CAP) -> pd.Series:
    """Tharp's Market SQN score on the trailing ``window`` daily percent changes.

    ``sqrt(min(window, cap))`` times the window's mean daily return over its
    standard deviation.  The sample standard deviation (``ddof=1``) is used --
    Tharp's SQN is defined on a trade sample, and at ``window=100`` the choice
    moves the score by half a percent.
    """
    returns = close.astype(float).pct_change()
    mean = returns.rolling(window).mean()
    sigma = returns.rolling(window).std(ddof=1)
    score = np.sqrt(min(window, cap)) * mean / sigma.replace(0.0, np.nan)
    return score.rename("market_sqn")


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Wilder's true range: the day's range, widened by any overnight gap."""
    prior = close.shift(1)
    spans = pd.concat(
        [(high - low), (high - prior).abs(), (low - prior).abs()],
        axis=1,
    )
    return spans.max(axis=1).rename("true_range")


def atr_percent(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    window: int = ATR_WINDOW,
) -> pd.Series:
    """Average true range over ``window`` days, as a percent of the close.

    A simple mean, not Wilder's exponential smoothing: Tharp's description is an
    average of the last N days' true range, and at N=100 the two differ by less
    than the width of any band here.
    """
    atr = true_range(high, low, close).rolling(window).mean()
    return (100.0 * atr / close.astype(float)).rename("atr_pct")


def trailing_percentile(series: pd.Series, lookback: int | None, min_history: int) -> pd.Series:
    """Where each value sits in its *own past*, as a 0-100 percentile.

    Causal by construction: day *t* is ranked against days up to and including
    *t* only.  ``lookback=None`` ranks against the whole past (expanding).  Rows
    with fewer than ``min_history`` prior observations return NaN -- a rank out
    of thirty days is not a percentile.
    """
    values = series.astype(float)

    def rank(window: np.ndarray) -> float:
        current = window[-1]
        if not np.isfinite(current):
            return np.nan
        past = window[np.isfinite(window)]
        if len(past) < min_history:
            return np.nan
        return 100.0 * (past <= current).mean()

    if lookback is None:
        ranks = [rank(values.to_numpy()[: i + 1]) for i in range(len(values))]
        return pd.Series(ranks, index=values.index, name="atr_pct_rank")
    return (
        values.rolling(lookback, min_periods=min_history)
        .apply(rank, raw=True)
        .rename("atr_pct_rank")
    )


def _band(values: pd.Series, edges: tuple[float, ...], names: tuple[str, ...]) -> pd.Series:
    """Cut ``values`` at ``edges`` into ordered categorical ``names``.

    Bins are ``[lower, upper)``, so a value sitting exactly on an edge reads
    into the band *above* it -- Tharp's "0.70 and above is a bull market".
    """
    if len(names) != len(edges) + 1:
        raise ValueError(f"{len(edges)} edges need {len(edges) + 1} names, got {len(names)}")
    cut = pd.cut(values, bins=[-np.inf, *edges, np.inf], labels=list(names), right=False)
    return pd.Series(
        pd.Categorical(cut, categories=list(names), ordered=True),
        index=values.index,
    )


def classify(bars: pd.DataFrame, config: TharpConfig | None = None) -> pd.DataFrame:
    """Market type per day, plus the two measurements it is cut from.

    Parameters
    ----------
    bars:
        Date-indexed daily bars with ``high``, ``low``, ``close``.
    config:
        Band edges and windows; the default is Tharp's published set.

    Returns
    -------
    DataFrame
        ``market_sqn``, ``atr_pct``, ``atr_pct_rank``, the five-band
        ``direction`` and four-band ``volatility``, their three/two-band
        collapses, and ``market_type`` -- the crossed label Tharp reports.
        Warmup rows (no SQN window, or no trustworthy ATR% rank) are dropped.
    """
    cfg = config or TharpConfig()
    high, low, close = bars["high"], bars["low"], bars["close"]

    sqn = market_sqn(close, cfg.sqn_window, cfg.sqn_cap)
    pct = atr_percent(high, low, close, cfg.atr_window)
    rank = trailing_percentile(pct, cfg.vol_lookback, cfg.vol_min_history)

    direction = _band(sqn, cfg.sqn_edges, SQN_BANDS).rename("direction")
    volatility = _band(rank, cfg.vol_percentiles, VOL_BANDS).rename("volatility")

    out = pd.DataFrame(
        {
            "close": close.astype(float),
            "market_sqn": sqn,
            "atr_pct": pct,
            "atr_pct_rank": rank,
            "direction": direction,
            "volatility": volatility,
        }
    )
    out = out.dropna(subset=["market_sqn", "atr_pct_rank"])
    out["direction_3"] = (
        out["direction"].map(DIRECTION_COLLAPSE).astype("category")
        .cat.set_categories(["bear", "sideways", "bull"], ordered=True)
    )
    out["volatility_2"] = (
        out["volatility"].map(VOLATILITY_COLLAPSE).astype("category")
        .cat.set_categories(["quiet", "volatile"], ordered=True)
    )
    out["market_type"] = (
        out["direction"].astype(str) + " " + out["volatility"].astype(str)
    )
    out["market_type_6"] = (
        out["direction_3"].astype(str) + " " + out["volatility_2"].astype(str)
    )
    out.index.name = "date"
    return out
