"""Does Tharp's market type tell you anything the calendar does not?

The classification in ``tharp.py`` is descriptive by construction -- it reads
the last 100 days and names them.  The only question worth asking is whether
the name carries information about the *next* days.  Three claims get tested
separately, because they are not equally likely to survive:

1. **Direction predicts return.**  Bull days are followed by better returns
   than bear days.  This is the claim Tharp's readers act on, and it is the one
   a trending-decade sample will flatter.
2. **Volatility predicts volatility.**  Volatile days are followed by volatile
   days.  Volatility clusters, so this should work; it is the sanity check that
   the measurement is not broken.
3. **The cross adds something.**  "Bull volatile" differs from "bull quiet" by
   more than the two margins already imply.

Inference
---------
Forward windows overlap and the labels are extremely persistent -- a bull
episode is months long -- so a naive t-stat on 2,000 daily observations is
counting the same month many times.  Two defences, both reported:

* Newey-West standard errors with a lag matched to the horizon, on a regression
  of the forward return on the state dummies.
* A **circular-shift placebo**: rotate the label series by a random offset and
  recompute the bull-minus-bear gap.  Rotation keeps every label's run length
  and the whole autocorrelation structure, and destroys only the alignment to
  price.  The placebo distribution is the honest null; the HAC t-stat is the
  optimistic one.

The sample is 2018-2026 (Alpaca's history, minus the warmup the ATR percentile
needs).  It contains one real bear market and two corrections.  That is not
enough to settle the direction claim, and the placebo width says so.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

TRADING_DAYS = 252

#: Horizons, in trading days, the forward tables are reported over.
HORIZONS: tuple[int, ...] = (1, 5, 20, 60)

#: Placebo draws.  2,000 rotations of a 2,100-day series is most of the
#: available rotations, so the quantiles are stable without a seed sweep.
PLACEBO_DRAWS = 2000
SEED = 20261101


def forward_return(close: pd.Series, horizon: int) -> pd.Series:
    """Return from the *next* close to the close ``horizon`` days after that.

    The one-day offset is the whole causality claim: a label computed from day
    *t*'s close can only be traded from *t+1*'s close onward.  Nothing in this
    module looks at day *t*'s own return.
    """
    entry = close.shift(-1)
    exit_ = close.shift(-1 - horizon)
    return (exit_ / entry - 1.0).rename(f"fwd_{horizon}")


def forward_vol(close: pd.Series, horizon: int) -> pd.Series:
    """Annualised realised vol of the ``horizon`` days after the next close."""
    returns = close.astype(float).pct_change()
    # A trailing rolling std is anchored at the *last* day of its window; the
    # window wanted here is t+2 .. t+1+horizon, so shift it back by horizon+1.
    future = returns.rolling(horizon).std(ddof=1).shift(-(horizon + 1))
    return (future * np.sqrt(TRADING_DAYS)).rename(f"fwdvol_{horizon}")


def hac_mean(values: pd.Series, lag: int) -> tuple[float, float]:
    """Mean of an overlapping series and its Newey-West t-stat against zero."""
    clean = values.dropna()
    if len(clean) < max(10, lag + 2):
        return (float(clean.mean()) if len(clean) else np.nan, np.nan)
    model = sm.OLS(clean.to_numpy(), np.ones((len(clean), 1)))
    fit = model.fit(cov_type="HAC", cov_kwds={"maxlags": lag})
    return float(fit.params[0]), float(fit.tvalues[0])


def hac_gap(values: pd.Series, mask: pd.Series, lag: int) -> tuple[float, float]:
    """``mean(values | mask) - mean(values | ~mask)`` with a HAC t-stat.

    A two-column OLS (constant + dummy) rather than two separate means, so the
    t-stat is on the difference and the autocorrelation is handled once.
    """
    frame = pd.concat([values.rename("y"), mask.rename("d").astype(float)], axis=1).dropna()
    if frame["d"].nunique() < 2 or len(frame) < max(20, lag + 4):
        return (np.nan, np.nan)
    design = sm.add_constant(frame[["d"]].to_numpy())
    fit = sm.OLS(frame["y"].to_numpy(), design).fit(
        cov_type="HAC", cov_kwds={"maxlags": lag}
    )
    return float(fit.params[1]), float(fit.tvalues[1])


def conditional_table(
    labels: pd.DataFrame,
    state: str,
    horizons: tuple[int, ...] = HORIZONS,
) -> pd.DataFrame:
    """Forward-return base rates per state of ``labels[state]``.

    One row per state per horizon: count, mean, annualised mean, hit rate, the
    realised vol of the forward window, and the HAC t-stat of this state
    against every other state pooled.
    """
    close = labels["close"]
    rows: list[dict] = []
    for horizon in horizons:
        fwd = forward_return(close, horizon)
        for value in labels[state].dropna().unique():
            mask = labels[state] == value
            series = fwd[mask]
            mean, t_zero = hac_mean(series, horizon)
            gap, t_gap = hac_gap(fwd, mask, horizon)
            rows.append(
                {
                    "state": str(value),
                    "horizon": horizon,
                    "days": int(mask.sum()),
                    "n_obs": int(series.notna().sum()),
                    "mean": mean,
                    "ann_mean": (1.0 + mean) ** (TRADING_DAYS / horizon) - 1.0
                    if np.isfinite(mean)
                    else np.nan,
                    "median": float(series.median()),
                    "hit": float((series > 0).mean()),
                    "fwd_vol": float(series.std(ddof=1) * np.sqrt(TRADING_DAYS / horizon)),
                    "t_vs_zero": t_zero,
                    "gap_vs_rest": gap,
                    "t_vs_rest": t_gap,
                }
            )
    return pd.DataFrame(rows).sort_values(["horizon", "state"]).reset_index(drop=True)


def vol_table(
    labels: pd.DataFrame,
    state: str = "volatility",
    horizons: tuple[int, ...] = HORIZONS,
) -> pd.DataFrame:
    """Realised forward volatility per volatility band -- claim 2."""
    close = labels["close"]
    rows: list[dict] = []
    for horizon in horizons:
        if horizon < 5:
            continue  # a one-day "realised vol" is one return
        fwd = forward_vol(close, horizon)
        for value in labels[state].dropna().unique():
            series = fwd[labels[state] == value]
            rows.append(
                {
                    "state": str(value),
                    "horizon": horizon,
                    "n_obs": int(series.notna().sum()),
                    "mean_fwd_vol": float(series.mean()),
                    "median_fwd_vol": float(series.median()),
                }
            )
    return pd.DataFrame(rows).sort_values(["horizon", "state"]).reset_index(drop=True)


def vol_forecast_r2(labels: pd.DataFrame, horizons: tuple[int, ...] = HORIZONS) -> pd.DataFrame:
    """How much forward volatility each form of the measurement explains.

    Claim 2 can pass and still be worthless: the volatility *band* is a
    four-way discretisation of a 100-day ATR%, so it cannot carry more than the
    ATR% itself, and the ATR% is a very slow estimator.  The last column is the
    benchmark that matters -- trailing realised vol over the same horizon,
    which any desk already has.  If Tharp's band does not beat it, the band is
    a label for a conversation, not a forecast.
    """
    close = labels["close"]
    returns = close.astype(float).pct_change()
    rows: list[dict] = []
    for horizon in horizons:
        if horizon < 5:
            continue
        target = forward_vol(close, horizon)
        trailing = returns.rolling(horizon).std(ddof=1) * np.sqrt(TRADING_DAYS)
        candidates = {
            "band_4": pd.get_dummies(labels["volatility"].astype(str), drop_first=True),
            "band_2": pd.get_dummies(labels["volatility_2"].astype(str), drop_first=True),
            "atr_pct": labels[["atr_pct"]],
            "atr_pct_rank": labels[["atr_pct_rank"]],
            "trailing_realised_vol": trailing.to_frame("trail"),
        }
        for name, design in candidates.items():
            frame = pd.concat([target.rename("y"), design.astype(float)], axis=1).dropna()
            if frame.empty or frame.shape[1] < 2:
                continue
            fit = sm.OLS(
                frame["y"].to_numpy(),
                sm.add_constant(frame.drop(columns="y").to_numpy()),
            ).fit()
            rows.append(
                {
                    "horizon": horizon,
                    "predictor": name,
                    "n_obs": int(len(frame)),
                    "r_squared": float(fit.rsquared),
                }
            )
    return pd.DataFrame(rows)


def placebo_gap(
    labels: pd.DataFrame,
    state: str,
    high: str,
    low: str,
    horizon: int,
    draws: int = PLACEBO_DRAWS,
    seed: int = SEED,
) -> dict[str, float]:
    """Circular-shift null for the ``high`` minus ``low`` forward-return gap.

    Rotating the label column keeps each state's share and run-length
    distribution exactly, and keeps the forward-return series untouched.  What
    it destroys is the only thing under test: that a label lands on the days it
    claims to describe.  The reported p-value is two-sided on |gap|.
    """
    fwd = forward_return(labels["close"], horizon)
    column = labels[state].astype(str).to_numpy()
    values = fwd.to_numpy()

    def gap(order: np.ndarray) -> float:
        hi = values[order == high]
        lo = values[order == low]
        hi, lo = hi[np.isfinite(hi)], lo[np.isfinite(lo)]
        if len(hi) < 20 or len(lo) < 20:
            return np.nan
        return float(hi.mean() - lo.mean())

    actual = gap(column)
    rng = np.random.default_rng(seed)
    n = len(column)
    offsets = rng.choice(np.arange(1, n), size=min(draws, n - 1), replace=False)
    null = np.array([gap(np.roll(column, int(k))) for k in offsets])
    null = null[np.isfinite(null)]
    if not np.isfinite(actual) or len(null) < 50:
        # One of the two states is too rare for the gap to mean anything -- the
        # band edges in some sensitivity runs leave almost no bear days at all.
        return {
            "horizon": horizon,
            "actual_gap": actual,
            "null_mean": np.nan,
            "null_sd": np.nan,
            "null_p05": np.nan,
            "null_p95": np.nan,
            "p_two_sided": np.nan,
            "draws": int(len(null)),
        }
    return {
        "horizon": horizon,
        "actual_gap": actual,
        "null_mean": float(null.mean()),
        "null_sd": float(null.std(ddof=1)),
        "null_p05": float(np.percentile(null, 5)),
        "null_p95": float(np.percentile(null, 95)),
        "p_two_sided": float((np.abs(null) >= abs(actual)).mean()),
        "draws": int(len(null)),
    }


def transition_matrix(labels: pd.Series) -> pd.DataFrame:
    """Day-to-day transition probabilities between states."""
    current = labels.astype(str)
    nxt = current.shift(-1)
    table = pd.crosstab(current, nxt, normalize="index")
    table.index.name = "from"
    table.columns.name = "to"
    return table


def episodes(labels: pd.Series) -> pd.DataFrame:
    """One row per contiguous run of a state."""
    series = labels.astype(str)
    block = (series != series.shift()).cumsum()
    grouped = series.groupby(block)
    return pd.DataFrame(
        {
            "state": grouped.first().to_numpy(),
            "start": grouped.apply(lambda s: s.index[0]).to_numpy(),
            "end": grouped.apply(lambda s: s.index[-1]).to_numpy(),
            "days": grouped.size().to_numpy(),
        }
    )


def episode_summary(labels: pd.Series) -> pd.DataFrame:
    """Run-length distribution per state -- how long a call stays good."""
    runs = episodes(labels)
    return (
        runs.groupby("state")["days"]
        .agg(episodes="size", median_days="median", mean_days="mean", max_days="max")
        .reset_index()
    )


def halves(labels: pd.DataFrame, state: str, high: str, low: str, horizon: int) -> pd.DataFrame:
    """The same gap in each half of the sample.  A sign flip settles it."""
    split = labels.index[len(labels) // 2]
    rows = []
    for name, part in (
        ("first", labels.loc[labels.index < split]),
        ("second", labels.loc[labels.index >= split]),
    ):
        fwd = forward_return(part["close"], horizon)
        hi = fwd[part[state].astype(str) == high]
        lo = fwd[part[state].astype(str) == low]
        gap, t_gap = hac_gap(fwd, part[state].astype(str) == high, horizon)
        rows.append(
            {
                "half": name,
                "start": part.index.min(),
                "end": part.index.max(),
                "n_high": int(hi.notna().sum()),
                "n_low": int(lo.notna().sum()),
                "mean_high": float(hi.mean()),
                "mean_low": float(lo.mean()),
                "high_minus_low": float(hi.mean() - lo.mean()),
                "gap_vs_rest": gap,
                "t_vs_rest": t_gap,
            }
        )
    return pd.DataFrame(rows)


def overlay(
    labels: pd.DataFrame,
    long_states: set[str],
    state: str = "direction_3",
    cost_bps: float = 1.0,
) -> pd.DataFrame:
    """Hold the index while in ``long_states``, flat otherwise.

    The label from day *t* sets the exposure for day *t+1*, so ``exposure`` is
    shifted once.  ``cost_bps`` is charged per side on every exposure change --
    1 bp is about right for SPY at size, and the overlay trades rarely enough
    that the number barely matters.
    """
    close = labels["close"].astype(float)
    benchmark = close.pct_change().fillna(0.0)
    signal = labels[state].astype(str).isin(long_states).astype(float)
    exposure = signal.shift(1).fillna(0.0)
    turnover = exposure.diff().abs().fillna(exposure.abs())
    strategy = exposure * benchmark - turnover * cost_bps / 10_000.0
    return pd.DataFrame(
        {
            "close": close,
            "exposure": exposure,
            "turnover": turnover,
            "benchmark_return": benchmark,
            "strategy_return": strategy,
            "benchmark_equity": (1.0 + benchmark).cumprod(),
            "strategy_equity": (1.0 + strategy).cumprod(),
        }
    )


def performance(returns: pd.Series, periods: int = TRADING_DAYS) -> dict[str, float]:
    """CAGR, vol, Sharpe, max drawdown -- on a zero cash rate, like the benchmark."""
    clean = returns.dropna()
    if clean.empty:
        return {}
    equity = (1.0 + clean).cumprod()
    years = len(clean) / periods
    cagr = equity.iloc[-1] ** (1.0 / years) - 1.0
    vol = clean.std(ddof=1) * np.sqrt(periods)
    drawdown = (equity / equity.cummax() - 1.0).min()
    downside = clean[clean < 0].std(ddof=1) * np.sqrt(periods)
    return {
        "cagr": float(cagr),
        "vol": float(vol),
        "sharpe": float(cagr / vol) if vol else np.nan,
        "sortino": float(cagr / downside) if downside else np.nan,
        "max_drawdown": float(drawdown),
        "exposure_days": int((clean != 0).sum()),
    }
