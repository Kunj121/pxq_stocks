"""Does a drop of this size, of this composition, actually bounce?

The panel carries an extension z-score and a forward return for every liquid
name since 2016. This module turns that into base rates, and it is deliberately
hostile to the answer it would be pleasant to find.

**The forward return is measured against the cross-section, not against zero.**
Equities drift up, and selloffs cluster: condition on "down a lot" and the
sample is concentrated in exactly the weeks the index was falling and then
recovering. A raw conditional mean of +1% over five sessions says almost nothing
about the *name*, because every name that week did something similar. So the
headline statistic is `fwd_h` minus the same-day cross-sectional mean across the
whole panel — the market and the day effect are differenced out, and what
survives is the part of the bounce the name owns. The raw number is reported
beside it, because the raw number is what an unhedged long actually collects.

**Standard errors are clustered by date and corrected for overlap.** Thousands
of names on one date share one shock, so naive `n` is a fiction: 4 million rows
are more like 2,700 observations. Every bucket is reduced to a series of daily
cross-sectional means and averaged Fama-MacBeth style, then a Newey-West
correction with a Bartlett kernel of `h-1` lags handles the overlap that a
`h`-session horizon sampled daily necessarily has. A t-statistic computed on
row counts instead would be inflated by a factor of roughly 40.

**Every table reports both entry points.** `entry="t0"` buys the formation
close; `entry="t1"` skips a session. If an effect is large at `t0` and gone at
`t1`, it was bid-ask bounce and there is nothing to trade. That trap is not
hypothetical — it is what `../straddle_reversal/straddle_reversal.md` found.

What this module cannot do is condition on earnings. `data/earnings_dates.parquet`
only spans 2025-10 to 2026-12 (`earnings-source-is-robinhood`), so a decade-long
"was the drop an earnings reprice?" split is unavailable, and SEC filing dates
land days after the release rather than on it. The live report flags earnings
proximity as a warning; it is not a calibrated conditioner, and `README.md`
records that as the largest open hole in the model.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "data" / "dislocation" / "panel.parquet"

#: Round-trip cost of the stock leg, in percent. Liquid large caps on a
#: marketable limit: a basis point or two of spread each way plus slippage.
#: `../sweep_events/ACCOUNT_SIZING.md` §8 is the option-side comparison, which is
#: 5-10% *of premium* and is why this model only ever recommends shares.
STOCK_COST_PCT = 0.04

#: Cross-sectional winsorisation of the forward return, per date. The panel's
#: forward 5-session return reaches +788% on a single name-day; on a date with
#: 1,785 names that one row moves the cross-sectional mean by 0.44 percentage
#: points, which is several times the entire effect being measured. Clipping at
#: the 1st and 99th percentiles *of that date* keeps the bucket's central
#: tendency and removes the leverage one blowup has over it. Clipping is applied
#: before de-meaning so the benchmark and the name are treated identically.
WINSOR = 0.01

#: Buckets for the idiosyncratic extension z. The negative tail is cut finer
#: than the positive: that is the side the model is asked about.
Z_BINS = [-np.inf, -3.0, -2.0, -1.25, -0.5, 0.5, 1.25, 2.0, 3.0, np.inf]
Z_LABELS = ["< -3", "-3 to -2", "-2 to -1.25", "-1.25 to -0.5", "-0.5 to 0.5",
            "0.5 to 1.25", "1.25 to 2", "2 to 3", "> 3"]


#: The only columns the calibration reads. The panel is 4.7M rows x 42 columns;
#: loading the attribution detail the live report needs would triple the memory
#: a grid build holds for no gain.
CALIB_COLUMNS = (["date", "symbol", "sector", "z_idio1", "z_idio5", "z_idio20",
                  "z_tot1", "z_tot5", "z_tot20", "idio_share20"]
                 + [f"fwd{h}" for h in (1, 5, 10, 21)]
                 + [f"fwd1_{h}" for h in (1, 5, 10, 21)]
                 + ["market_cap"])


#: Sectors held out of the model universe. Financials are excluded by decision:
#: a bank's drawdown is driven by rate and credit exposure that the SPY/XLF pair
#: does not span, so its "idiosyncratic" residual is partly an omitted factor
#: rather than company news. Real Estate is *retained* — GICS has separated it
#: from Financials since 2016 and it is a property-operating sector — but
#: mortgage REITs sit in it and behave like levered rate books, so
#: `DROP_SECTORS` is the one knob to turn if that is not wanted.
DROP_SECTORS = ("Financials",)

#: Size of the mega-cap universe. Ranked by market cap within each date among
#: the names already retained, so it is exactly `TOP_N` non-financial names on
#: every date rather than 50-minus-however-many-banks.
TOP_N = 50


def load(path: Path | None = None,
         columns: list[str] | None = None) -> pd.DataFrame:
    return pd.read_parquet(path or PANEL, columns=columns)


def restrict(panel: pd.DataFrame, top_n: int | None = None,
             drop_sectors: tuple[str, ...] = DROP_SECTORS) -> pd.DataFrame:
    """Narrow the panel to the universe the base rates are measured on.

    Ranking for `top_n` is by market cap *within each date*, so the cut tracks
    the index up the decade instead of applying 2026 caps to 2016. A name whose
    cap is unknown cannot enter the ranking; on this universe that is only
    Financials and Real Estate names, none of which reach a mega-cap cut.
    """
    out = panel[~panel.sector.isin(drop_sectors)]
    if top_n is None:
        return out
    rank = out.groupby("date").market_cap.rank(ascending=False, method="first")
    return out[rank <= top_n]


# -- statistics -------------------------------------------------------------- #

def newey_west_mean(daily: pd.Series, lag: int) -> tuple[float, float, int]:
    """Fama-MacBeth mean of a series of daily cross-sectional means.

    Returns (mean, Newey-West standard error, number of dates). The Bartlett
    kernel weights are `1 - l/(lag+1)`, which keeps the variance estimate
    positive semi-definite where a truncated sum need not be.
    """
    x = daily.dropna().to_numpy(dtype=float)
    t = len(x)
    if t < 30:
        return float("nan"), float("nan"), t
    mu = float(x.mean())
    e = x - mu
    var = float(e @ e) / t
    for l in range(1, max(lag, 0) + 1):
        if l >= t:
            break
        var += 2.0 * (1.0 - l / (lag + 1)) * float(e[l:] @ e[:-l]) / t
    return mu, float(np.sqrt(max(var, 0.0) / t)), t


def winsorise(panel: pd.DataFrame, col: str, q: float = WINSOR) -> pd.Series:
    """Clip `col` to its own date's [q, 1-q] cross-sectional quantiles.

    The quantiles are computed once per date and reindexed back, rather than
    through `transform(lambda ...)`: the panel has 4.7M rows over 2,654 dates
    and the per-group Python call is the difference between a second and a
    minute, multiplied by every table in the grid.
    """
    bounds = panel.groupby("date")[col].quantile([q, 1.0 - q]).unstack()
    lo = panel.date.map(bounds[q])
    hi = panel.date.map(bounds[1.0 - q])
    return panel[col].clip(lower=lo, upper=hi)


def _excess(panel: pd.DataFrame, col: str) -> pd.Series:
    """Forward return less the same-day cross-sectional mean of the whole panel.

    The de-meaning pool is every row the panel holds on that date, not the rows
    in the bucket being scored — otherwise each bucket would be measured against
    itself and every mean would be zero by construction.
    """
    clipped = winsorise(panel, col)
    return clipped - clipped.groupby(panel.date).transform("mean")


def prepare(panel: pd.DataFrame, h: int, entry: str, benchmark: str) -> pd.Series:
    """The scored forward return: winsorised, and de-meaned if `benchmark="xs"`.

    Split out from `table` so the grid can compute each of the sixteen
    (horizon, entry, benchmark) series once and reuse it across every cut.
    """
    col = f"fwd{h}" if entry == "t0" else f"fwd1_{h}"
    if col not in panel:
        raise KeyError(f"{col} not in panel")
    return _excess(panel, col) if benchmark == "xs" else winsorise(panel, col)


def table(panel: pd.DataFrame, group: pd.Series, h: int = 5,
          entry: str = "t1", benchmark: str = "xs",
          y: pd.Series | None = None) -> pd.DataFrame:
    """Base rates by bucket for one horizon and entry point.

    `benchmark="xs"` measures against the same-day cross-section (the evidence
    of a name-specific effect); `"raw"` is the unhedged return an actual long
    collects, market path and all.
    """
    y = prepare(panel, h, entry, benchmark) if y is None else y
    frame = pd.DataFrame({"date": panel.date, "bucket": group.to_numpy(), "y": y})
    frame = frame.dropna(subset=["y", "bucket"])

    rows = []
    for name, part in frame.groupby("bucket", observed=True):
        daily = part.groupby("date").y.mean()
        mu, se, ndays = newey_west_mean(daily, lag=h - 1)
        pos = float((part.y > 0).mean())
        rows.append({"bucket": name, "n": len(part), "days": ndays,
                     "mean_pct": mu, "se_pct": se,
                     "t": mu / se if se and np.isfinite(se) else np.nan,
                     "hit_rate": pos,
                     "net_pct": mu - STOCK_COST_PCT})
    out = pd.DataFrame(rows)
    order = {lab: i for i, lab in enumerate(Z_LABELS)}
    if out.bucket.isin(order).all():
        out = out.sort_values("bucket", key=lambda s: s.map(order))
    return out.reset_index(drop=True)


# -- the cuts the model is built on ------------------------------------------ #

def z_buckets(panel: pd.DataFrame, field: str = "z_idio20") -> pd.Series:
    return pd.cut(panel[field], bins=Z_BINS, labels=Z_LABELS)


def composition_buckets(panel: pd.DataFrame, z_max: float = -1.25,
                        field: str = "z_tot20") -> pd.Series:
    """Among names that are *down*, split by how much of the drop is own-name.

    This is the question the attribution exists to answer. `idio_share20` near 0
    means the name fell with its market and sector — it did what its risk
    profile implied, and nothing specific happened. Near 1 means the sector held
    and the name did not. Those are different trades, and if they have the same
    forward return then the attribution is decoration.
    """
    down = panel[field] <= z_max
    share = panel.idio_share20.where(down)
    return pd.cut(share, bins=[-np.inf, 0.25, 0.6, 1.0, np.inf],
                  labels=["beta (<25% own)", "mixed (25-60%)",
                          "mostly own (60-100%)", "overshoot (>100%)"])


def fmt(out: pd.DataFrame, title: str) -> str:
    lines = [f"\n{title}",
             f"{'bucket':<22}{'n':>9}{'days':>6}{'mean%':>8}{'se':>7}"
             f"{'t':>7}{'hit':>7}{'net%':>8}"]
    for _, r in out.iterrows():
        lines.append(f"{str(r.bucket):<22}{r.n:>9,}{r.days:>6}{r.mean_pct:>8.3f}"
                     f"{r.se_pct:>7.3f}{r.t:>7.2f}{r.hit_rate:>7.1%}"
                     f"{r.net_pct:>8.3f}")
    return "\n".join(lines)


# -- the calibration artefact ------------------------------------------------ #

def size_buckets(panel: pd.DataFrame, z_max: float = -2.0) -> pd.Series:
    """Among names with a deep idiosyncratic drop, split by same-day cap quintile.

    The panel's floor is a $5 price and $5M of daily dollar volume, which reaches
    a long way down the cap scale. Reversion is a liquidity-provision story, so
    if it lives anywhere it should live in the small end — and the user trades
    the large end. Splitting is the only way to find out which sample a headline
    number came from. Quintiles are formed within each date, so the cut is not
    contaminated by the market's own growth over a decade.
    """
    cap = panel.market_cap
    q = cap.groupby(panel.date).transform(
        lambda s: pd.qcut(s.rank(method="first"), 5, labels=False,
                          duplicates="drop"))
    labels = ["Q1 small", "Q2", "Q3", "Q4", "Q5 large"]
    out = q.map(dict(enumerate(labels)))
    return out.where(panel.z_idio20 <= z_max)


#: The universes every cut is scored on, so the power cost of narrowing the
#: sample is visible in the same table rather than argued about.
UNIVERSES = {"sp500_ex_fin": None, "sp50_ex_fin": TOP_N}

#: Cuts the live report quotes from, each mapping the panel to a bucket label.
CUTS = {
    "z_idio20": lambda p: z_buckets(p, "z_idio20"),
    "z_idio5": lambda p: z_buckets(p, "z_idio5"),
    "z_idio1": lambda p: z_buckets(p, "z_idio1"),
    "z_tot1": lambda p: z_buckets(p, "z_tot1"),
    "z_tot20": lambda p: z_buckets(p, "z_tot20"),
    "composition": composition_buckets,
    "size_given_drop": size_buckets,
}

OUT_DATA = ROOT / "data" / "dislocation"
OUT_REPORT = ROOT / "out" / "dislocation"


def run(panel: pd.DataFrame | None = None, write: bool = True) -> pd.DataFrame:
    """Score every cut at every horizon and entry point, and persist the grid.

    The live report never hard-codes a threshold: it looks its own bucket up in
    this table and quotes the measured mean and t. A number that cannot be found
    here cannot be claimed there.
    """
    full = panel if panel is not None else load()
    rows = []
    for uni, top_n in UNIVERSES.items():
        panel = restrict(full, top_n=top_n).reset_index(drop=True)
        groups = {cut: builder(panel) for cut, builder in CUTS.items()}
        for h in (1, 5, 10, 21):
            for entry in ("t0", "t1"):
                for benchmark in ("xs", "raw"):
                    y = prepare(panel, h, entry, benchmark)
                    for cut, group in groups.items():
                        part = table(panel, group, h=h, entry=entry,
                                     benchmark=benchmark, y=y)
                        rows.append(part.assign(cut=cut, h=h, entry=entry,
                                                benchmark=benchmark,
                                                universe=uni))
    grid = pd.concat(rows, ignore_index=True)
    if write:
        OUT_DATA.mkdir(parents=True, exist_ok=True)
        grid.to_parquet(OUT_DATA / "base_rates.parquet", index=False)
    return grid


def main() -> int:
    panel = load(columns=CALIB_COLUMNS)
    grid = run(panel)
    span = f"{panel.date.min():%Y-%m-%d} to {panel.date.max():%Y-%m-%d}"
    sizes = " · ".join(
        f"{u}: {restrict(panel, top_n=n).symbol.nunique()} names"
        for u, n in UNIVERSES.items())
    head = (f"dislocation base rates\n{'=' * 60}\n"
            f"{len(panel):,} symbol-days · "
            f"{panel.symbol.nunique():,} symbols · {span}\n{sizes}\n"
            f"mean% is excess over the same-day cross-section unless marked "
            f"raw; t is Newey-West, clustered by date\nstock round trip assumed "
            f"{STOCK_COST_PCT:.2f}%")
    chunks = [head]
    for uni in UNIVERSES:
        for h in (5, 21):
            for cut in ("z_idio20", "z_tot20", "composition"):
                part = grid[(grid.cut == cut) & (grid.h == h)
                            & (grid.entry == "t1") & (grid.benchmark == "xs")
                            & (grid.universe == uni)]
                if part.empty:
                    continue
                chunks.append(fmt(
                    part.drop(columns=["cut", "h", "entry", "benchmark",
                                       "universe"]),
                    f"{uni} · {cut} · h={h} · entry=t1 · vs cross-section"))
    report = "\n".join(chunks)
    OUT_REPORT.mkdir(parents=True, exist_ok=True)
    (OUT_REPORT / "base_rates.txt").write_text(report + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
