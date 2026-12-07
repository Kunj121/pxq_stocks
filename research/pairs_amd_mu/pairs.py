"""AMD/MU pairs trading: returns, correlation, dispersion, and a z-score spread.

Everything here is derived from daily split/dividend-adjusted closes served by
``backtest.data.load_bars`` — no other price source. Two rules hold throughout:

* **Log returns.** The pair is a ratio trade, so the natural additive quantity is
  ``log(P_t / P_{t-1})``. Correlation and volatility are computed on those.
* **Causality.** Every signal is formed from data up to and including the close of
  day *t*, and earns the return of day *t+1*. The single ``.shift(1)`` in
  :func:`backtest_pairs` is the only thing standing between this and a lie.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

import numpy as np
import pandas as pd

from backtest.data import TRADING_DAYS_PER_YEAR, load_bars

#: The pair. Order matters: the spread is long ``LEG_A`` against ``LEG_B``.
LEG_A, LEG_B = "AMD", "MU"
UNIVERSE = (LEG_A, LEG_B)

#: Alpaca's equity history starts here.
DEFAULT_START = "2016-01-04"


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #
def load_prices(
    start: str = DEFAULT_START,
    end: str | None = None,
    symbols: Iterable[str] = UNIVERSE,
) -> pd.DataFrame:
    """Adjusted daily closes, one column per symbol, unsettled session dropped.

    ``load_bars`` returns the current partially-formed session when the market is
    open. A half-day bar would distort today's return and every rolling window it
    touches, so it is cut here rather than in each caller.
    """
    panel = load_bars(list(symbols), start, end, timeframe="1Day")
    close = panel.field("close").dropna(how="any").sort_index()
    today = pd.Timestamp.now(tz=close.index.tz).normalize()
    close = close[close.index.normalize() < today]
    return close


def log_returns(prices: pd.DataFrame) -> pd.DataFrame:
    """Daily log returns, first row dropped."""
    return np.log(prices / prices.shift(1)).dropna(how="any")


# --------------------------------------------------------------------------- #
# the two statistics the study is about: correlation and dispersion
# --------------------------------------------------------------------------- #
def rolling_corr(returns: pd.DataFrame, window: int) -> pd.Series:
    """Rolling Pearson correlation between the two legs' returns."""
    a, b = returns[LEG_A], returns[LEG_B]
    return a.rolling(window).corr(b).dropna()


def rolling_vol(returns: pd.DataFrame, window: int) -> pd.DataFrame:
    """Rolling annualised standard deviation of each leg's returns."""
    return returns.rolling(window).std(ddof=1).dropna() * np.sqrt(TRADING_DAYS_PER_YEAR)


def annual_table(returns: pd.DataFrame) -> pd.DataFrame:
    """Per-calendar-year correlation and annualised vol of each leg.

    The headline full-sample numbers average over regimes that look nothing like
    each other; this is the table that shows it.
    """
    rows = []
    for year, r in returns.groupby(returns.index.year):
        rows.append(
            {
                "year": int(year),
                "sessions": len(r),
                "corr": float(r[LEG_A].corr(r[LEG_B])),
                f"vol_{LEG_A}": float(r[LEG_A].std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR)),
                f"vol_{LEG_B}": float(r[LEG_B].std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR)),
                "vol_ratio": float(r[LEG_A].std(ddof=1) / r[LEG_B].std(ddof=1)),
                "spread_vol": float(
                    (r[LEG_A] - r[LEG_B]).std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR)
                ),
            }
        )
    return pd.DataFrame(rows).set_index("year")


def diversification_ratio(returns: pd.DataFrame) -> pd.Series:
    """How much of each leg's vol the *spread* actually cancels.

    For a 1:1 long/short, ``var(a-b) = var(a) + var(b) - 2*rho*sd(a)*sd(b)``.
    With equal vols and rho = 1 the spread vol is zero; at rho = 0.5 it is the
    same size as a single leg. This is the whole economics of the trade in one
    number, so it is worth naming.
    """
    sd = returns.std(ddof=1)
    rho = returns[LEG_A].corr(returns[LEG_B])
    spread_sd = float(np.sqrt(sd[LEG_A] ** 2 + sd[LEG_B] ** 2 - 2 * rho * sd[LEG_A] * sd[LEG_B]))
    return pd.Series(
        {
            f"vol_{LEG_A}": float(sd[LEG_A] * np.sqrt(TRADING_DAYS_PER_YEAR)),
            f"vol_{LEG_B}": float(sd[LEG_B] * np.sqrt(TRADING_DAYS_PER_YEAR)),
            "corr": float(rho),
            "spread_vol": spread_sd * np.sqrt(TRADING_DAYS_PER_YEAR),
            "vol_reduction": 1 - spread_sd / float(sd.mean()),
        }
    )


def beta_ols(returns: pd.DataFrame) -> tuple[float, float]:
    """OLS slope and R² of ``LEG_A`` returns on ``LEG_B`` returns."""
    a, b = returns[LEG_A].to_numpy(), returns[LEG_B].to_numpy()
    beta = float(np.cov(a, b, ddof=1)[0, 1] / np.var(b, ddof=1))
    rho = float(np.corrcoef(a, b)[0, 1])
    return beta, rho**2


# --------------------------------------------------------------------------- #
# the spread
# --------------------------------------------------------------------------- #
def rolling_beta(prices: pd.DataFrame, window: int) -> pd.Series:
    """Rolling OLS hedge ratio of ``log LEG_A`` on ``log LEG_B``.

    Re-estimated every day from the trailing ``window`` sessions only, so the
    hedge ratio in force on day *t* never sees day *t+1*. A static full-sample
    beta would be the most common way to accidentally cheat in a pairs study.
    """
    la, lb = np.log(prices[LEG_A]), np.log(prices[LEG_B])
    cov = la.rolling(window).cov(lb)
    var = lb.rolling(window).var()
    return (cov / var).rename("beta")


def build_spread(prices: pd.DataFrame, beta_window: int = 252, z_window: int = 60) -> pd.DataFrame:
    """Log-price spread, its rolling z-score, and the hedge ratio behind it.

    ``spread_t = log A_t - beta_t * log B_t - mu_t``, where ``beta_t`` comes from
    :func:`rolling_beta` and ``mu_t`` is the trailing mean of the raw spread. The
    z-score divides by the trailing standard deviation of the same window.
    """
    beta = rolling_beta(prices, beta_window)
    raw = np.log(prices[LEG_A]) - beta * np.log(prices[LEG_B])
    mu = raw.rolling(z_window).mean()
    sd = raw.rolling(z_window).std(ddof=1)
    out = pd.DataFrame(
        {"beta": beta, "spread": raw, "mean": mu, "sd": sd, "z": (raw - mu) / sd}
    )
    return out.dropna(how="any")


def half_life(spread: pd.Series) -> float:
    """Mean-reversion half-life in sessions, from an AR(1) / Ornstein-Uhlenbeck fit.

    Regress ``Δspread`` on lagged ``spread``; a slope of ``-lambda`` implies a
    half-life of ``ln 2 / lambda``. A negative or enormous value means the series
    is not mean-reverting on this sample, and is reported as ``inf``.
    """
    s = spread.dropna()
    lag = s.shift(1).dropna()
    delta = (s - s.shift(1)).dropna()
    lag, delta = lag.align(delta, join="inner")
    slope = float(np.cov(delta, lag, ddof=1)[0, 1] / np.var(lag, ddof=1))
    if slope >= 0:
        return float("inf")
    return float(np.log(2) / -slope)


def adf_pvalue(series: pd.Series) -> float:
    """Augmented Dickey-Fuller p-value for a unit root (low = stationary)."""
    from statsmodels.tsa.stattools import adfuller

    return float(adfuller(series.dropna(), autolag="AIC")[1])


def engle_granger_pvalue(prices: pd.DataFrame) -> float:
    """Engle-Granger cointegration p-value on the two log-price series."""
    from statsmodels.tsa.stattools import coint

    return float(coint(np.log(prices[LEG_A]), np.log(prices[LEG_B]))[1])


# --------------------------------------------------------------------------- #
# backtest
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PairConfig:
    """Parameters of the z-score reversion rule."""

    beta_window: int = 252
    z_window: int = 60
    entry: float = 2.0
    exit: float = 0.5
    stop: float | None = 4.0
    cost_bps: float = 5.0
    dollar_neutral: bool = True

    @property
    def label(self) -> str:
        return f"z{self.z_window} in±{self.entry:g} out±{self.exit:g}"


def zscore_positions(z: pd.Series, cfg: PairConfig) -> pd.Series:
    """Target spread position from the z-score: +1 long spread, -1 short, 0 flat.

    Short the spread when ``z >= entry`` (A rich against B), long it when
    ``z <= -entry``, close inside ``±exit``, and abandon the trade beyond
    ``±stop`` — a z-score that keeps widening is evidence the relationship broke,
    not a better entry.
    """
    pos = np.zeros(len(z))
    state = 0.0
    values = z.to_numpy()
    for i, zi in enumerate(values):
        if state == 0.0:
            if zi >= cfg.entry:
                state = -1.0
            elif zi <= -cfg.entry:
                state = 1.0
        else:
            if cfg.stop is not None and abs(zi) >= cfg.stop:
                state = 0.0
            elif abs(zi) <= cfg.exit:
                state = 0.0
        pos[i] = state
    return pd.Series(pos, index=z.index, name="position")


def backtest_pairs(
    prices: pd.DataFrame, cfg: PairConfig = PairConfig()
) -> tuple[pd.Series, pd.DataFrame]:
    """Run the rule. Returns ``(daily_returns, per-day frame)``.

    Gross exposure is held at 1.0 — 0.5 long and 0.5 short when
    ``dollar_neutral``, otherwise 1/(1+beta) against beta/(1+beta) so the *risk*
    rather than the dollars is matched. Costs are charged on the traded notional
    of both legs whenever the position changes.
    """
    spread = build_spread(prices, cfg.beta_window, cfg.z_window)
    rets = log_returns(prices).reindex(spread.index).dropna(how="any")
    spread = spread.reindex(rets.index)

    pos = zscore_positions(spread["z"], cfg)
    if cfg.dollar_neutral:
        w_a = pd.Series(0.5, index=pos.index)
    else:
        b = spread["beta"].clip(lower=0.1, upper=10.0)
        w_a = 1.0 / (1.0 + b)
    w_b = 1.0 - w_a

    held = pos.shift(1).fillna(0.0)                     # traded at yesterday's close
    leg_a = held * w_a.shift(1).fillna(0.0) * rets[LEG_A]
    leg_b = -held * w_b.shift(1).fillna(0.0) * rets[LEG_B]
    gross = leg_a + leg_b

    turnover = (held * w_a.shift(1).fillna(0.0)).diff().abs().fillna(0.0) + (
        held * w_b.shift(1).fillna(0.0)
    ).diff().abs().fillna(0.0)
    costs = turnover * cfg.cost_bps / 1e4
    net = (gross - costs).rename("net")

    frame = pd.DataFrame(
        {
            "z": spread["z"],
            "beta": spread["beta"],
            "position": pos,
            "held": held,
            "gross": gross,
            "costs": costs,
            "net": net,
        }
    )
    return net, frame


def trade_log(frame: pd.DataFrame) -> pd.DataFrame:
    """Collapse the per-day frame into one row per round trip."""
    held = frame["held"]
    blocks, start = [], None
    for i, (ts, h) in enumerate(held.items()):
        prev = held.iloc[i - 1] if i else 0.0
        if h != 0.0 and prev == 0.0:
            start = ts
        if start is not None and (h == 0.0 or i == len(held) - 1):
            seg = frame.loc[start:ts]
            blocks.append(
                {
                    "entry": start,
                    "exit": ts,
                    "days": len(seg),
                    "side": "long spread" if seg["held"].iloc[0] > 0 else "short spread",
                    "z_entry": float(seg["z"].iloc[0]),
                    "z_exit": float(seg["z"].iloc[-1]),
                    "pnl": float(seg["net"].sum()),
                }
            )
            start = None
    return pd.DataFrame(blocks)


def sweep(prices: pd.DataFrame, cfg: PairConfig, grid: dict[str, list]) -> pd.DataFrame:
    """Re-run the rule over a parameter grid. One row per combination."""
    from itertools import product

    import backtest.metrics as M

    keys = list(grid)
    rows = []
    for combo in product(*(grid[k] for k in keys)):
        c = replace(cfg, **dict(zip(keys, combo)))
        net, frame = backtest_pairs(prices, c)
        trades = trade_log(frame)
        rows.append(
            {
                **dict(zip(keys, combo)),
                "sharpe": M.sharpe(net),
                "cagr": M.cagr(net),
                "vol": M.volatility(net),
                "mdd": M.max_drawdown(net),
                "trades": len(trades),
                "exposure": float((frame["held"] != 0).mean()),
            }
        )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# does the divergence revert? (the mechanism test)
# --------------------------------------------------------------------------- #
def divergence(returns: pd.DataFrame) -> pd.Series:
    """Daily return difference ``LEG_A - LEG_B`` — the P&L of a 1:1 pair position."""
    return (returns[LEG_A] - returns[LEG_B]).rename("divergence")


def divergence_autocorr(returns: pd.DataFrame, horizons: Iterable[int]) -> pd.DataFrame:
    """Correlation between the past ``h``-day divergence and the next ``h`` days.

    This is the claim a pairs trade rests on, stated as plainly as it can be: a
    reverting spread means a *negative* number here. Zero means the divergence is
    a random walk and there is nothing to trade; positive means it trends, and the
    reversion rule has the sign backwards.
    """
    d = divergence(returns)
    rows = []
    for h in horizons:
        past = d.rolling(h).sum()
        fwd = past.shift(-h)
        pair = pd.concat([past, fwd], axis=1).dropna()
        rows.append(
            {
                "horizon_days": int(h),
                "autocorr": float(pair.iloc[:, 0].corr(pair.iloc[:, 1])),
                "observations": len(pair),
            }
        )
    return pd.DataFrame(rows).set_index("horizon_days")


def vol_regime_corr(returns: pd.DataFrame, window: int = 21) -> pd.Series:
    """Correlation split by the pair's own trailing volatility quartile.

    Conditioning on volatility (rather than on the sign of returns, which would
    truncate the sample and bias the estimate downwards) is the honest way to ask
    whether these two names move together more tightly when semis are moving.
    """
    vol = returns.mean(axis=1).rolling(window).std()
    hi, lo = vol > vol.quantile(0.75), vol < vol.quantile(0.25)
    return pd.Series(
        {
            "corr_high_vol": float(returns[hi][LEG_A].corr(returns[hi][LEG_B])),
            "corr_low_vol": float(returns[lo][LEG_A].corr(returns[lo][LEG_B])),
            "corr_all": float(returns[LEG_A].corr(returns[LEG_B])),
            "same_sign_share": float(
                ((returns[LEG_A] > 0) == (returns[LEG_B] > 0)).mean()
            ),
            "abs_return_corr": float(returns[LEG_A].abs().corr(returns[LEG_B].abs())),
        }
    )
