"""The factor baseline: does each candidate signal predict next-month returns?

For every signal: the monthly Spearman rank correlation with next-month
return (the information coefficient, IC), raw and sector-neutral; its mean,
Newey-West t-statistic, hit rate and information ratio; the equal-weight
top-minus-bottom decile spread on sector-neutral ranks; the same statistics
on the two halves of the sample; and the mean IC by year. Everything is
rank-based so outliers in the ratios cannot drive it.

Sector-neutral means both the signal rank and the return rank are demeaned
within GICS sector each month, so a signal that only picks sectors scores
zero.

    python -m research.fundamental_ls.baseline        # writes out/fundamental_ls/baseline_*.parquet
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm

from backtest.writers import read_frame, write_frame

from . import DATA, OUT
from .factors import MIN_NAMES, SIGNALS, build

log = logging.getLogger(__name__)

NW_LAGS = 3
SPLIT = pd.Timestamp("2022-01-01")


# -- building blocks ----------------------------------------------------------


def _month_rank(frame: pd.DataFrame, column: str, by: str | None = None) -> pd.Series:
    """Percentile rank within month, optionally demeaned within ``by`` groups."""
    keys = [frame.index.get_level_values("month_end")]
    rank = frame[column].groupby(keys).rank(pct=True)
    if by is not None:
        rank = rank - rank.groupby([keys[0], frame[by]]).transform("mean")
    return rank


def monthly_ic(frame: pd.DataFrame, signal: str, *, neutral_by: str | None = None,
               ret: str = "ret_fwd", min_names: int = MIN_NAMES) -> pd.Series:
    """Spearman IC per month: correlation of signal rank with next-month return rank."""
    f = frame[[signal, ret] + ([neutral_by] if neutral_by else [])].dropna()
    if f.empty:
        return pd.Series(dtype=float)
    s = _month_rank(f, signal, neutral_by)
    r = _month_rank(f, ret, neutral_by)
    months = f.index.get_level_values("month_end")
    both = pd.DataFrame({"s": s, "r": r, "m": months})
    counts = both.groupby("m").size()
    ic = both.groupby("m").apply(lambda g: g["s"].corr(g["r"]), include_groups=False)
    return ic[counts >= min_names].rename(signal)


def _buckets(frame: pd.DataFrame, signal: str, *, neutral_by: str | None, ret: str, q: int) -> pd.DataFrame:
    cols = [signal, ret, "market_cap"] + ([neutral_by] if neutral_by else [])
    f = frame[[c for c in dict.fromkeys(cols)]].dropna(subset=[signal, ret])
    if f.empty:
        return pd.DataFrame(columns=["s", "r", "w", "m", "bucket"])
    s = _month_rank(f, signal, neutral_by)
    both = pd.DataFrame({"s": s, "r": f[ret].values, "w": f["market_cap"].fillna(0.0).values,
                         "m": f.index.get_level_values("month_end")})
    both["bucket"] = both.groupby("m")["s"].transform(
        lambda x: pd.qcut(x.rank(method="first"), q, labels=False))
    return both


def decile_profile(frame: pd.DataFrame, signal: str, *, neutral_by: str | None = "gics_sector",
                   ret: str = "ret_fwd", q: int = 10, min_names: int = MIN_NAMES) -> pd.DataFrame:
    """Per decile: equal-weight mean, value-weight mean and median next-month return."""
    both = _buckets(frame, signal, neutral_by=neutral_by, ret=ret, q=q)
    if both.empty:
        return pd.DataFrame()
    counts = both.groupby("m").size()
    both = both[both["m"].isin(counts[counts >= min_names].index)]
    g = both.groupby(["m", "bucket"])
    ew = g["r"].mean().groupby("bucket").mean()
    med = g["r"].median().groupby("bucket").mean()
    vw = g.apply(lambda d: np.average(d["r"], weights=d["w"]) if d["w"].sum() > 0 else d["r"].mean(),
                 include_groups=False).groupby("bucket").mean()
    return pd.DataFrame({"ew": ew, "vw": vw, "median": med})


def decile_spread(frame: pd.DataFrame, signal: str, *, neutral_by: str | None = "gics_sector",
                  ret: str = "ret_fwd", q: int = 10, min_names: int = MIN_NAMES,
                  weighting: str = "ew") -> pd.Series:
    """Top-minus-bottom decile next-month return per month.

    ``weighting``: ``ew`` (equal-weight means), ``vw`` (market-cap weighted
    within decile) or ``median`` (median name in each decile). The three
    disagree when a decile's mean is carried by a few extreme months, which
    is exactly the case worth seeing.
    """
    both = _buckets(frame, signal, neutral_by=neutral_by, ret=ret, q=q)
    if both.empty:
        return pd.Series(dtype=float)
    counts = both.groupby("m").size()
    agg = {"ew": lambda d: d["r"].mean(), "median": lambda d: d["r"].median(),
           "vw": lambda d: np.average(d["r"], weights=d["w"]) if d["w"].sum() > 0 else d["r"].mean()}[weighting]
    top = both[both["bucket"] == q - 1].groupby("m").apply(agg, include_groups=False)
    bot = both[both["bucket"] == 0].groupby("m").apply(agg, include_groups=False)
    spread = (top - bot)[counts >= min_names]
    return spread.rename(signal)


def nw_tstat(series: pd.Series, lags: int = NW_LAGS) -> float:
    s = series.dropna()
    if len(s) < 6:
        return np.nan
    model = sm.OLS(s.values, np.ones(len(s))).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return float(model.tvalues[0])


def summarise_series(series: pd.Series) -> dict:
    s = series.dropna()
    if s.empty:
        return {"n_months": 0, "mean": np.nan, "t_nw": np.nan, "hit_rate": np.nan, "ir": np.nan}
    return {"n_months": int(len(s)), "mean": float(s.mean()), "t_nw": nw_tstat(s),
            "hit_rate": float((s > 0).mean()), "ir": float(s.mean() / s.std()) if s.std() > 0 else np.nan}


# -- tables -------------------------------------------------------------------


def ic_table(frame: pd.DataFrame, signals: dict = SIGNALS, *, neutral_by: str = "gics_sector") -> pd.DataFrame:
    rows = []
    for name, (_, _, family, kind) in signals.items():
        raw = monthly_ic(frame, name)
        neu = monthly_ic(frame, name, neutral_by=neutral_by)
        coverage = frame[name].notna().groupby(level="month_end").sum()
        row = {"signal": name, "family": family, "kind": kind,
               "names_per_month": float(coverage.mean())}
        for label, s in (("ic_raw", raw), ("ic_neutral", neu)):
            summ = summarise_series(s)
            row[f"{label}_mean"] = summ["mean"]
            row[f"{label}_t"] = summ["t_nw"]
            row[f"{label}_hit"] = summ["hit_rate"]
        for weighting in ("ew", "vw", "median"):
            summ = summarise_series(decile_spread(frame, name, neutral_by=neutral_by, weighting=weighting))
            row[f"spread_{weighting}_m"] = summ["mean"]
            row[f"spread_{weighting}_t"] = summ["t_nw"]
        early = neu[neu.index < SPLIT]
        late = neu[neu.index >= SPLIT]
        row["ic_neutral_2016_21"] = float(early.mean()) if len(early) else np.nan
        row["ic_neutral_2022_26"] = float(late.mean()) if len(late) else np.nan
        row["n_months"] = int(len(neu))
        rows.append(row)
    return pd.DataFrame(rows).set_index("signal")


def by_year(frame: pd.DataFrame, signals: dict = SIGNALS, *, neutral_by: str = "gics_sector") -> pd.DataFrame:
    cols = {}
    for name in signals:
        ic = monthly_ic(frame, name, neutral_by=neutral_by)
        cols[name] = ic.groupby(ic.index.year).mean()
    return pd.DataFrame(cols)


def correlation(frame: pd.DataFrame, signals: dict = SIGNALS) -> pd.DataFrame:
    """Average monthly rank correlation between signals: what is the same bet twice."""
    names = list(signals)
    ranks = frame[names].groupby(level="month_end").rank(pct=True)
    months = ranks.index.get_level_values("month_end")
    mats = [g.corr() for _, g in ranks.groupby(months) if len(g) >= MIN_NAMES]
    return sum(mats) / len(mats) if mats else pd.DataFrame()


# -- driver -------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    panel = read_frame(DATA / "panel_monthly.parquet")
    frame = build(panel)
    log.info("baseline: %d name-months in the modelling universe, %d months",
             len(frame), frame.index.get_level_values("month_end").nunique())
    table = ic_table(frame)
    years = by_year(frame)
    corr = correlation(frame)
    out = Path(OUT)
    write_frame(frame, out / "baseline_signals.parquet")
    write_frame(table, out / "baseline_ic.parquet")
    write_frame(years, out / "baseline_by_year.parquet")
    write_frame(corr, out / "baseline_correlation.parquet")
    pd.set_option("display.width", 220)
    profiles = {name: decile_profile(frame, name) for name in SIGNALS}
    prof = pd.concat(profiles, names=["signal", "decile"])
    write_frame(prof, out / "baseline_deciles.parquet")
    show = table[["family", "names_per_month", "ic_raw_mean", "ic_raw_t", "ic_neutral_mean", "ic_neutral_t",
                  "ic_neutral_hit", "spread_ew_m", "spread_ew_t", "spread_vw_m", "spread_vw_t",
                  "spread_median_m", "spread_median_t", "ic_neutral_2016_21", "ic_neutral_2022_26"]].copy()
    print(show.sort_values("ic_neutral_t", ascending=False).round(3).to_string())
    print("\nmean sector-neutral IC by year:")
    print(years.round(3).T.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
