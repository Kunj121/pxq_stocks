"""Run the regime detection on the eleven SPDR sector ETFs, daily.

The paper detects *market* regimes on the S&P 500.  This module asks the same
question of each sector on its own, at the paper's daily granularity, and puts
the eleven answers beside the market's: a regime map (date x sector), a breadth
series (the share of sectors in Bear), and the concordance of each sector's
label with SPY's.  Nothing in the pipeline changes -- ``features.build_features``
and ``pipeline.fit_regimes`` run unmodified on each sector's panel -- so a
difference between sectors is a difference in the data, not in the method.

Three decisions, stated here because each could manufacture a result on its own:

**1. Dividend-adjusted bars, not raw.**  ``fetch_data`` uses raw SPY because the
paper's features are distances on the S&P 500 *price* level and SPY never
splits.  Sectors are a cross-section, and their yields differ by two to three
points a year (XLU, XLRE and XLE against XLK), so a price-only level would drift
against each sector's running maximum and moving averages in a yield-dependent
direction.  ``adjustment="all"`` removes that.  SPY is rebuilt under the same
convention so the comparison is like for like, and the notebook reports how
often the "all" SPY labels agree with the raw replication's, so the convention
change is measured rather than assumed harmless.

**2. XLF starts on 2016-09-19.**  That day XLF distributed its real-estate
holdings as XLRE shares and printed -17.8%.  Alpaca's dividend adjustment does
not remove it -- the all/raw price ratio is 0.827 the day before and 0.832 the
day after -- so a feature frame built through it would carry a false drawdown
and a false moving-average distance for most of a year.  A hand patch would
invent a price; starting XLF at the ex-date costs nine months of one sector and
invents nothing.  :func:`check_discontinuities` scans every series so the next
one of these is found rather than assumed away.

**3. K is forced to 2.**  Letting silhouette choose per sector would give some
sectors three regimes and others two, and a cross-sector map needs one
vocabulary.  The freely chosen K and the silhouette margin of K=2 over the
runner-up are reported per sector, so a sector where two regimes is a poor
description is visible rather than hidden by the choice.

The macro context (VIX, 10-year yield, oil) stays in the feature set, as
``single_name`` keeps it.  A sector ETF carries roughly 0.5-0.9 R-squared to
SPY, so these are not the passengers they are on a single stock; the R-squared
is reported per sector so the reader can judge.

Drawdown is measured from each sector's running maximum *within the sample*, as
the paper's is.  For XLE that anchor is January 2016, not the 2014 high.

Usage::

    python -m research.regime_detection.sector         # prints, writes out/regime_detection/sectors/
    python -m research.regime_detection.sector --k 3   # the free-K view, for comparison
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd

from research.regime_detection import features as ft
from research.regime_detection import pipeline as pl
from research.regime_detection.pipeline import BEAR, BULL

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "data" / "regime_panel.parquet"
OUT = REPO / "out" / "regime_detection" / "sectors"

TRADING_DAYS = 252
MARKET = "SPY"
MARKET_NAME = "S&P 500"

#: The eleven Select Sector SPDRs, cyclical first and defensive last, so the
#: regime map reads top to bottom from the sectors that lead a drawdown to the
#: ones that shelter from it.  The order is fixed: colour and position follow
#: the entity, never its rank on the day.
SECTORS: dict[str, str] = {
    "XLK": "Technology",
    "XLC": "Communication Services",
    "XLY": "Consumer Discretionary",
    "XLF": "Financials",
    "XLI": "Industrials",
    "XLB": "Materials",
    "XLE": "Energy",
    "XLV": "Health Care",
    "XLP": "Consumer Staples",
    "XLU": "Utilities",
    "XLRE": "Real Estate",
}

ADJUSTMENT = "all"
START = "2016-01-04"

#: Corporate actions Alpaca's adjustment leaves in the series.  The series is
#: started at the ex-date rather than patched; see the module docstring.
TRUNCATE_FROM: dict[str, str] = {"XLF": "2016-09-19"}


# -- data --------------------------------------------------------------------


def load_sector_bars(
    symbols: list[str] | None = None, start: str = START, end: str | None = None
) -> dict[str, pd.DataFrame]:
    """Dividend-adjusted daily close and volume per symbol, via the Alpaca lane.

    A bar dated today is dropped unless the session has closed, so a live
    reading never describes a day that is still trading.
    """
    from backtest.data import load_bars  # local import: keeps the module importable offline

    symbols = list(symbols or [*SECTORS, MARKET])
    frame = load_bars(
        symbols, start=start, end=end, timeframe="1Day", adjustment=ADJUSTMENT
    ).frame.reset_index()
    stamp = pd.to_datetime(frame["timestamp"])
    if stamp.dt.tz is not None:
        stamp = stamp.dt.tz_convert("America/New_York").dt.tz_localize(None)
    frame["date"] = stamp.dt.normalize()

    now = pd.Timestamp.now(tz="America/New_York")
    cutoff = now.normalize().tz_localize(None)
    if now.time() < time(16, 5):
        cutoff -= pd.Timedelta(days=1)
    frame = frame[frame["date"] <= cutoff]

    out: dict[str, pd.DataFrame] = {}
    for symbol, group in frame.groupby("symbol"):
        bars = group.set_index("date")[["close", "volume"]].astype(float).sort_index()
        out[str(symbol)] = bars[~bars.index.duplicated(keep="last")]
    return out


def check_discontinuities(bars: dict[str, pd.DataFrame], threshold: float = 0.10) -> pd.DataFrame:
    """Every single-day move beyond ``threshold``, with the market's move that day.

    A move the market shared is a market day.  One it did not is a corporate
    action the adjustment missed, and belongs in ``TRUNCATE_FROM`` -- the
    ``truncated`` column says whether it already is.
    """
    market = bars[MARKET]["close"].pct_change()
    rows = []
    for symbol, frame in bars.items():
        ret = frame["close"].pct_change()
        for date, value in ret[ret.abs() > threshold].items():
            rows.append(
                {
                    "symbol": symbol,
                    "date": date,
                    "return": float(value),
                    "market_return": float(market.get(date, np.nan)),
                }
            )
    out = pd.DataFrame(rows, columns=["symbol", "date", "return", "market_return"])
    if out.empty:
        return out
    out["market_day"] = out["market_return"].abs() > threshold / 2
    out["truncated"] = [
        TRUNCATE_FROM.get(s) == d.strftime("%Y-%m-%d") for s, d in zip(out["symbol"], out["date"])
    ]
    return out.sort_values(["date", "symbol"]).reset_index(drop=True)


def build_panel(symbol: str, bars: dict[str, pd.DataFrame], index_panel: pd.DataFrame) -> pd.DataFrame:
    """One sector in the equity slot, the paper's macro context beside it."""
    equity = bars[symbol]
    if symbol in TRUNCATE_FROM:
        equity = equity.loc[TRUNCATE_FROM[symbol] :]
    panel = (
        pd.DataFrame({"close": equity["close"], "volume": equity["volume"]})
        .join(index_panel[["oil_close", "VIX", "DGS10"]], how="inner")
        .dropna()
    )
    panel.index.name = "date"
    return panel


# -- fitting -----------------------------------------------------------------


@dataclass
class SectorRun:
    """One sector's panel, feature frame and regime fit."""

    symbol: str
    name: str
    panel: pd.DataFrame
    frame: pd.DataFrame
    fit: pl.RegimeFit

    @property
    def labels(self) -> pd.Series:
        return self.fit.labels

    @property
    def bull_sign(self) -> float:
        """+1 if PC1's positive side is the Bull cluster, else -1.

        A PCA's sign is arbitrary per fit; without this, "high PC1" would mean
        calm-and-trending in one sector and the reverse in the next.
        """
        scores = self.fit.scores["PC1"]
        return 1.0 if scores[self.labels == BULL].mean() >= scores[self.labels == BEAR].mean() else -1.0

    @property
    def pc1(self) -> pd.Series:
        """PC1 oriented so that Bull is the high side, comparable across sectors."""
        return (self.fit.scores["PC1"] * self.bull_sign).rename("PC1")


def run_sector(
    symbol: str, bars: dict[str, pd.DataFrame], index_panel: pd.DataFrame, k: int | None = 2
) -> SectorRun:
    panel = build_panel(symbol, bars, index_panel)
    frame = ft.build_features(panel)
    fit = pl.fit_regimes(frame, k=k)
    return SectorRun(symbol, SECTORS.get(symbol, MARKET_NAME), panel, frame, fit)


def run_all(
    bars: dict[str, pd.DataFrame],
    index_panel: pd.DataFrame,
    symbols: list[str] | None = None,
    k: int | None = 2,
) -> dict[str, SectorRun]:
    """Fit every symbol independently.  The market first, then the sectors in order."""
    symbols = list(symbols or [MARKET, *SECTORS])
    return {s: run_sector(s, bars, index_panel, k) for s in symbols}


# -- description -------------------------------------------------------------


def diagnostics(runs: dict[str, SectorRun]) -> pd.DataFrame:
    """One row per symbol: sample, fit quality, and whether the Bull/Bear naming holds.

    ``naming_valid`` is the ``single_name`` check: Section V.F names the
    higher-return cluster Bull and the paper then calls it Low-Risk, which is
    true of an index and need not be true of a sector.
    """
    market = runs[MARKET].panel["close"].pct_change()
    rows: dict[str, dict] = {}
    for symbol, run in runs.items():
        own = run.panel["close"].pct_change()
        both = pd.DataFrame({"own": own, "mkt": market}).dropna()
        beta = float(np.polyfit(both["mkt"], both["own"], 1)[0])
        r2 = float(np.corrcoef(both["mkt"], both["own"])[0, 1] ** 2)
        sil = run.fit.selection["silhouette"]
        vols = run.frame["Return"].groupby(run.labels).std() * np.sqrt(TRADING_DAYS)
        trans = pl.transition_matrix(run.labels)
        rows[symbol] = {
            "sector": run.name,
            "observations": len(run.frame),
            "start": run.frame.index.min(),
            "end": run.frame.index.max(),
            "split": run.fit.split_date,
            "beta": beta,
            "r2": r2,
            "n_components": run.fit.n_components,
            "free_k": int(sil.idxmax()),
            "silhouette_k2": float(sil.loc[2]),
            "k2_margin": float(sil.loc[2] - sil.drop(2).max()),
            "gmm_agreement": run.fit.gmm_agreement,
            "bear_share": float((run.labels == BEAR).mean()),
            "bull_vol": float(vols.get(BULL, np.nan)),
            "bear_vol": float(vols.get(BEAR, np.nan)),
            "naming_valid": bool(vols.get(BULL, np.nan) < vols.get(BEAR, np.nan)),
            "bull_persistence": float(trans.loc[BULL, BULL]),
            "bear_persistence": float(trans.loc[BEAR, BEAR]),
        }
    return pd.DataFrame.from_dict(rows, orient="index").infer_objects()


def regime_map(runs: dict[str, SectorRun]) -> pd.DataFrame:
    """Date x symbol, 1.0 on a Bear day, 0.0 on a Bull day, NaN where no label exists."""
    out = pd.DataFrame({s: (r.labels == BEAR).astype(float) for s, r in runs.items()}).sort_index()
    out.index.name = "date"
    return out


def breadth(rmap: pd.DataFrame) -> pd.Series:
    """Share of labelled sectors in Bear on each day (the market column excluded)."""
    sectors = [c for c in rmap.columns if c != MARKET]
    return rmap[sectors].mean(axis=1, skipna=True).rename("bear_breadth")


def concordance(rmap: pd.DataFrame) -> pd.DataFrame:
    """How each sector's label relates to the market's, on the days both exist.

    ``phi`` is the correlation of the two binary labels -- the agreement a
    reader should trust, because raw agreement is flattered by an 80/20 base
    rate that two unrelated series would already share.
    """
    market = rmap[MARKET]
    rows: dict[str, dict] = {}
    for symbol in (c for c in rmap.columns if c != MARKET):
        both = pd.DataFrame({"s": rmap[symbol], "m": market}).dropna()
        s, m = both["s"], both["m"]
        rows[symbol] = {
            "sector": SECTORS[symbol],
            "days": len(both),
            "agreement": float((s == m).mean()),
            "phi": float(np.corrcoef(s, m)[0, 1]),
            "bear_share": float(s.mean()),
            "p_bear_given_market_bear": float(s[m == 1].mean()),
            "p_bear_given_market_bull": float(s[m == 0].mean()),
            "own_bear_days": int(((s == 1) & (m == 0)).sum()),
            "missed_market_bear_days": int(((s == 0) & (m == 1)).sum()),
        }
    return pd.DataFrame.from_dict(rows, orient="index").infer_objects()


def lead_lag(rmap: pd.DataFrame, lags: range = range(-10, 11)) -> pd.Series:
    """Correlation of today's breadth with the market label ``lag`` sessions later.

    A peak at a positive lag says breadth moves first.  Both series are highly
    autocorrelated, so the whole curve is high and only its *shape* carries
    information; :func:`bear_onset_lead` asks the same question per episode.
    """
    both = pd.DataFrame({"b": breadth(rmap), "m": rmap[MARKET]}).dropna()
    out = {lag: float(both["b"].corr(both["m"].shift(-lag))) for lag in lags}
    return pd.Series(out, name="corr").rename_axis("lag")


def bear_onset_lead(
    rmap: pd.DataFrame, threshold: float = 0.5, window: int = 20, min_length: int = 5
) -> pd.DataFrame:
    """Per market Bear episode, how many sessions before its first day breadth crossed ``threshold``.

    Only episodes of at least ``min_length`` sessions count, and the search runs
    ``window`` sessions either side of the onset.  A positive lead says the
    sectors were already mostly in Bear before the market label turned; zero
    says they turned together; negative says the sectors followed.
    """
    b = breadth(rmap)
    market = rmap[MARKET].dropna()
    labels = market.map({1.0: BEAR, 0.0: BULL})
    runs = pl.episodes(labels)
    runs = runs[(runs["regime"] == BEAR) & (runs["trading_days"] >= min_length)]
    idx = market.index
    rows = []
    for _, ep in runs.iterrows():
        pos = idx.get_loc(ep["start"])
        lo, hi = max(0, pos - window), min(len(idx) - 1, pos + window)
        span = b.reindex(idx[lo : hi + 1])
        crossed = span[span >= threshold]
        first = crossed.index[0] if len(crossed) else pd.NaT
        lead = (pos - idx.get_loc(first)) if not pd.isna(first) else np.nan
        # A "lead" that contains an earlier market Bear day is that stint's tail,
        # not the sectors moving first.
        between = bool((market.iloc[idx.get_loc(first) : pos] == 1.0).any()) if lead > 0 else False
        rows.append(
            {
                "start": ep["start"],
                "end": ep["end"],
                "length": int(ep["trading_days"]),
                "breadth_day_before": float(b.get(idx[pos - 1], np.nan)) if pos > 0 else np.nan,
                "breadth_on_start": float(span.get(ep["start"], np.nan)),
                "first_cross": first,
                "lead_sessions": lead,
                "market_bear_between": between,
            }
        )
    return pd.DataFrame(rows)


def breadth_false_alarms(rmap: pd.DataFrame, threshold: float = 0.5, window: int = 20) -> dict[str, float]:
    """Days breadth was at or above ``threshold`` with no market Bear day within ``window`` sessions."""
    both = pd.DataFrame({"b": breadth(rmap), "m": rmap[MARKET]}).dropna()
    flagged = both["b"] >= threshold
    future_bear = both["m"][::-1].rolling(window + 1, min_periods=1).max()[::-1]
    confirmed = flagged & (future_bear == 1.0)
    n_flag = int(flagged.sum())
    return {
        "flag_days": n_flag,
        "share_of_days_flagged": float(flagged.mean()),
        "confirmed_within_window": int(confirmed.sum()),
        "false_alarm_rate": float(1.0 - confirmed.sum() / n_flag) if n_flag else np.nan,
    }


def pc1_loadings(runs: dict[str, SectorRun]) -> pd.DataFrame:
    """PC1 loadings, feature x symbol, oriented so that Bull is the positive side.

    Answers the ``single_name`` worry directly: if the macro features (VIX,
    10-year change, oil) load near zero on a sector's PC1, they are passengers.
    """
    return pd.DataFrame({s: r.fit.loadings["PC1"] * r.bull_sign for s, r in runs.items()})


def regime_character(runs: dict[str, SectorRun]) -> pd.DataFrame:
    """Table 4 per sector: share, mean daily return, volatility and drawdown by regime."""
    rows = []
    for symbol, run in runs.items():
        stats = pl.regime_stats(run.frame, run.labels)
        for regime in stats.index:
            rows.append(
                {
                    "symbol": symbol,
                    "regime": regime,
                    "share": stats.loc[regime, "share"],
                    "mean_daily_return": stats.loc[regime, "mean_daily_return"],
                    "annualised_volatility": stats.loc[regime, "annualised_volatility"],
                    "mean_drawdown": stats.loc[regime, "mean_drawdown"],
                    "mean_vix": stats.loc[regime, "mean_vix"],
                }
            )
    return pd.DataFrame(rows).set_index(["symbol", "regime"])


def _episode_bootstrap(
    forward: pd.Series,
    labels: pd.Series,
    resamples: int,
    rng: np.random.Generator,
) -> tuple[float, float]:
    """95% CI on mean(after Bear) - mean(after Bull), resampling *episodes*.

    Forward windows overlap, so day-level resampling overstates the precision
    by roughly the horizon length.  Resampling contiguous runs of the same label
    keeps that dependence inside each draw.
    """
    both = pd.DataFrame({"f": forward, "l": labels}).dropna()
    run_id = (both["l"] != both["l"].shift()).cumsum()
    per_run = both.groupby([run_id, both["l"]])["f"].agg(["sum", "size"]).reset_index(level=1)
    draws = np.empty(resamples)
    pools = {
        regime: per_run.loc[per_run["l"] == regime, ["sum", "size"]].to_numpy()
        for regime in (BULL, BEAR)
    }
    for i in range(resamples):
        means = {}
        for regime, pool in pools.items():
            pick = pool[rng.integers(0, len(pool), len(pool))]
            means[regime] = pick[:, 0].sum() / pick[:, 1].sum()
        draws[i] = means[BEAR] - means[BULL]
    return float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))


def forward_by_sector(
    runs: dict[str, SectorRun],
    horizon: int = 20,
    resamples: int = 2000,
    random_state: int = pl.RANDOM_STATE,
) -> pd.DataFrame:
    """Table 12's mechanism, one row per sector: forward return after Bear vs after Bull.

    The CI is an episode bootstrap (see :func:`_episode_bootstrap`), which is
    the right unit when forward windows overlap.
    """
    rng = np.random.default_rng(random_state)
    rows: dict[str, dict] = {}
    for symbol, run in runs.items():
        close = run.frame["close"]
        forward = (close.shift(-horizon) / close - 1.0).rename("forward")
        fwd = pl.forward_returns(run.frame, run.labels, horizons=(horizon,))
        bull, bear = fwd.loc[(BULL, horizon)], fwd.loc[(BEAR, horizon)]
        lo, hi = _episode_bootstrap(forward, run.labels, resamples, rng)
        rows[symbol] = {
            "sector": run.name,
            "after_bull": float(bull["mean_forward_return"]),
            "after_bear": float(bear["mean_forward_return"]),
            "bear_minus_bull": float(bear["mean_forward_return"] - bull["mean_forward_return"]),
            "ci_low": lo,
            "ci_high": hi,
            "pct_positive_after_bull": float(bull["pct_positive"]),
            "pct_positive_after_bear": float(bear["pct_positive"]),
            "bear_days": int(bear["observations"]),
        }
    return pd.DataFrame.from_dict(rows, orient="index").infer_objects()


def tactical_by_sector(runs: dict[str, SectorRun], cost_bps: float = 10.0) -> pd.DataFrame:
    """Section V.J per sector: sit out the sector's own Bear days, lagged a day, 10 bp a switch."""
    rows: dict[str, dict] = {}
    for symbol, run in runs.items():
        result = pl.tactical_strategy(run.frame, run.labels, cost_bps=cost_bps)
        strat = pl.performance(result["strategy_return"])
        hold = pl.performance(result["benchmark_return"])
        rows[symbol] = {
            "sector": run.name,
            "strategy_cagr": strat["cagr"],
            "hold_cagr": hold["cagr"],
            "strategy_sharpe": strat["sharpe"],
            "hold_sharpe": hold["sharpe"],
            "strategy_mdd": strat["max_drawdown"],
            "hold_mdd": hold["max_drawdown"],
            "avg_exposure": float(result["exposure"].mean()),
            "position_changes": int(result["turnover"].sum()),
        }
    return pd.DataFrame.from_dict(rows, orient="index").infer_objects()


def current_state(runs: dict[str, SectorRun]) -> pd.DataFrame:
    """Where every sector sits on the last labelled day, and for how long."""
    rows: dict[str, dict] = {}
    for symbol, run in runs.items():
        episodes = pl.episodes(run.labels)
        last = episodes.iloc[-1]
        row = run.frame.iloc[-1]
        pc1 = run.pc1
        rows[symbol] = {
            "sector": run.name,
            "as_of": run.frame.index[-1],
            "regime": run.labels.iloc[-1],
            "run_sessions": int(last["trading_days"]),
            "since": last["start"],
            "previous_run_sessions": int(episodes.iloc[-2]["trading_days"]) if len(episodes) > 1 else np.nan,
            "drawdown": float(row["Drawdown"]),
            "distance_ma200": float(row["Distance_MA200"]),
            "momentum_20d": float(row["Momentum_20D"]),
            "vol_20d": float(row["Volatility_20D"]),
            "pc1": float(pc1.iloc[-1]),
            "pc1_percentile": float((pc1 <= pc1.iloc[-1]).mean()),
        }
    return pd.DataFrame.from_dict(rows, orient="index").infer_objects()


# -- rates -------------------------------------------------------------------

#: Trailing change in the 10-year yield, in percentage points, bucketed.  The
#: window is 60 sessions -- one quarter -- because a sector's drawdown and
#: moving-average features need about that long to register a rate move.
RATE_WINDOW = 60
RATE_EDGES = (-np.inf, -0.5, -0.25, 0.25, 0.5, np.inf)
RATE_LABELS = ("< -50 bp", "-50 to -25", "-25 to +25", "+25 to +50", "> +50 bp")


def rate_change(dgs10: pd.Series, index: pd.Index, window: int = RATE_WINDOW) -> pd.Series:
    """Trailing ``window``-session change in the 10-year, on the regime map's calendar."""
    level = dgs10.astype(float).reindex(index).ffill()
    return level.diff(window).rename(f"dgs10_change_{window}d")


def rate_conditional(
    rmap: pd.DataFrame, dgs10: pd.Series, window: int = RATE_WINDOW
) -> pd.DataFrame:
    """P(sector in Bear | trailing change in the 10-year), one column per symbol.

    The question §3's map raises: when the defensives are in Bear and the market
    is not, is it rates?  Conditioning on the trailing move answers it without
    a regression and without touching the clustering.
    """
    change = rate_change(dgs10, rmap.index, window)
    bucket = pd.cut(change, RATE_EDGES, labels=RATE_LABELS)
    out = rmap.groupby(bucket, observed=True).mean()
    out["days"] = rmap.groupby(bucket, observed=True).size()
    out.index.name = f"10y change over {window} sessions"
    return out


def own_bear_rate_change(
    rmap: pd.DataFrame, dgs10: pd.Series, window: int = RATE_WINDOW
) -> pd.DataFrame:
    """The trailing rate move on a sector's *own* Bear days versus the market's other Bull days.

    An own-Bear day is one where the sector reads Bear while the market reads
    Bull.  If those days carry a systematically different rate move from the
    remaining market-Bull days, the sector's private regime has a rate story.
    """
    change = rate_change(dgs10, rmap.index, window)
    bull = rmap[MARKET] == 0.0
    rows: dict[str, dict] = {}
    for symbol in (c for c in rmap.columns if c != MARKET):
        own = (rmap[symbol] == 1.0) & bull
        rest = bull & ~own & rmap[symbol].notna()
        rows[symbol] = {
            "sector": SECTORS[symbol],
            "own_bear_days": int(own.sum()),
            "rate_change_on_own_bear": float(change[own].mean()),
            "rate_change_other_market_bull": float(change[rest].mean()),
            "difference": float(change[own].mean() - change[rest].mean()),
        }
    return pd.DataFrame.from_dict(rows, orient="index").infer_objects()


# -- cli ---------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily regime detection on the eleven sector SPDRs.")
    parser.add_argument("--k", type=int, default=2, help="clusters per sector; 0 lets silhouette choose")
    parser.add_argument("--start", default=START)
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--no-write", action="store_true", help="print only")
    args = parser.parse_args()

    from backtest.writers import write_frame

    bars = load_sector_bars(start=args.start)
    index_panel = pd.read_parquet(PANEL)
    k = args.k or None

    gaps = check_discontinuities(bars)
    odd = gaps[~gaps["market_day"]]
    if len(odd):
        print("non-market discontinuities:")
        print(odd.to_string(index=False))
        print()

    runs = run_all(bars, index_panel, k=k)
    rmap = regime_map(runs)

    pd.set_option("display.width", 200, "display.max_columns", 40)
    diag = diagnostics(runs)
    print(diag.drop(columns=["start", "end", "split"]).round(3).to_string())
    print()
    state = current_state(runs)
    shown = state.drop(columns=["as_of"])
    numeric = shown.select_dtypes("number").columns
    shown[numeric] = shown[numeric].round(3)
    print(shown.to_string())
    print(f"\nas of {state['as_of'].max():%Y-%m-%d}   "
          f"breadth (share of sectors in Bear): {breadth(rmap).iloc[-1]:.0%}")

    if args.no_write:
        return
    out = Path(args.out)
    tables = {
        "regime_map": rmap,
        "breadth": breadth(rmap).to_frame(),
        "diagnostics": diag,
        "concordance": concordance(rmap),
        "lead_lag": lead_lag(rmap).to_frame(),
        "bear_onset_lead": bear_onset_lead(rmap),
        "rate_conditional": rate_conditional(rmap, index_panel["DGS10"]),
        "own_bear_rate_change": own_bear_rate_change(rmap, index_panel["DGS10"]),
        "pc1_loadings": pc1_loadings(runs),
        "regime_character": regime_character(runs),
        "forward_returns": forward_by_sector(runs),
        "tactical": tactical_by_sector(runs),
        "current_state": state,
    }
    for name, table in tables.items():
        write_frame(table, out / f"{name}.parquet")
        print(f"{len(table):>6,} rows -> {(out / name).relative_to(REPO)}.parquet")


if __name__ == "__main__":
    main()
