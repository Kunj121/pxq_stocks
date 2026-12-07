"""The composite and the long/short book, with costs.

One representative per cluster that worked in the baseline — profitability,
earnings-based value, payout, earnings growth — each sector-neutral ranked
within month, averaged, then residualised on size and momentum so the book
is not a size or momentum bet in disguise. Top decile long, bottom decile
short, dollar-neutral, rebalanced at each month-end and held a month.

What the baseline taught shapes the construction:

* **cap-capped weights** — market cap clipped at the leg's 80th percentile,
  so mega-caps do not dominate and micro-names are not equal-weighted;
* **a floor on the short leg** — no negative-earnings names and no
  bottom-size-quintile names are shorted, because that corner is a lottery
  whose equal-weight mean is high while its median loses;
* **medians reported beside means**, so a leg carried by a few names shows.

Costs: a per-side charge on traded notional and an annual borrow charge on
the short notional. Weights are set at the close of month-end *t* and earn
month *t+1*'s split-and-dividend-adjusted return.

    python -m research.fundamental_ls.strategy      # out/fundamental_ls/strategy_*.parquet
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm

from backtest.data import load_bars
from backtest.writers import read_frame, write_frame

from . import OUT, START
from .baseline import _month_rank, nw_tstat
from .factors import SIGNALS

log = logging.getLogger(__name__)

COMPONENTS = ("roa", "ebit_to_ev", "shareholder_yield", "earnings_growth")
CONTROLS = ("size", "momentum_12_1")
WEAK_GICS = ("sic2", "sic3", "table", "none")


@dataclass(frozen=True)
class Config:
    components: tuple[str, ...] = COMPONENTS
    controls: tuple[str, ...] = CONTROLS
    neutral_by: str = "gics_sector"
    min_components: int = 3
    q: int = 10
    weighting: str = "capped"            # ew | vw | capped | rank (whole cross-section, weight ∝ score − ½)
    cap_pctl: float = 0.8
    short_floor: bool = True             # no negative-earnings or bottom-size-quintile shorts
    size_floor_pctl: float = 0.2
    tilt_extreme: float = 1.0            # 2.0 doubles the extreme vigintile of each leg
    trust_halving: bool = False          # halve names with weak sector tier, stale filing, spliced history
    stale_days: int = 120
    hold_months: int = 1                 # rebalance every n months; weights held in between
    cost_bps: float = 10.0               # per side, on traded notional
    borrow_annual: float = 0.01          # on short notional
    label: str = "composite capped, short floor"

    def with_(self, **kw) -> "Config":
        return replace(self, **kw)


# -- score --------------------------------------------------------------------


def composite(frame: pd.DataFrame, cfg: Config) -> pd.Series:
    """Mean of sector-neutral component ranks, residualised on the controls, re-ranked.

    A name needs at least ``min_components`` of the components. The residual
    on size and momentum is taken month by month with an intercept.
    """
    ranks = pd.concat([_month_rank(frame, c, cfg.neutral_by) for c in cfg.components], axis=1)
    ranks.columns = list(cfg.components)
    enough = ranks.notna().sum(axis=1) >= cfg.min_components
    score = ranks.mean(axis=1).where(enough)
    if cfg.controls:
        ctrl = pd.concat([_month_rank(frame, c, cfg.neutral_by) for c in cfg.controls], axis=1)
        ctrl.columns = list(cfg.controls)
        score = _residualise(score, ctrl)
    months = frame.index.get_level_values("month_end")
    return score.groupby(months).rank(pct=True).rename("score")


def _residualise(score: pd.Series, controls: pd.DataFrame) -> pd.Series:
    months = score.index.get_level_values("month_end")
    out = pd.Series(np.nan, index=score.index)
    both = pd.concat([score.rename("y"), controls], axis=1)
    for m, g in both.groupby(months):
        g = g.dropna()
        if len(g) < 30:
            continue
        X = sm.add_constant(g[controls.columns].to_numpy())
        beta, *_ = np.linalg.lstsq(X, g["y"].to_numpy(), rcond=None)
        out.loc[g.index] = g["y"].to_numpy() - X @ beta
    return out


# -- weights ------------------------------------------------------------------


def untrusted(frame: pd.DataFrame, cfg: Config) -> pd.Series:
    weak = frame["gics_source"].isin(WEAK_GICS) if "gics_source" in frame else False
    stale = frame["filed_lag_days"] > cfg.stale_days if "filed_lag_days" in frame else False
    spliced = frame["symbol_reused"].astype(bool) if "symbol_reused" in frame else False
    return (weak | stale | spliced).fillna(False)


def leg_weights(frame: pd.DataFrame, score: pd.Series, cfg: Config) -> pd.Series:
    """Signed weights per (month_end, symbol): +long leg, −short leg, each leg summing to one."""
    months = frame.index.get_level_values("month_end")
    f = frame[["market_cap", "earnings_yield"]].copy()
    f["score"] = score
    f["mcap_rank"] = f["market_cap"].groupby(months).rank(pct=True)
    f["untrusted"] = untrusted(frame, cfg)
    f["ret_known"] = frame["ret_fwd"].notna()
    eligible = f["score"].notna() & f["market_cap"].notna()
    short_ok = eligible.copy()
    if cfg.short_floor:
        short_ok &= (f["earnings_yield"] >= 0) & (f["mcap_rank"] >= cfg.size_floor_pctl)
    weights = pd.Series(0.0, index=frame.index)
    for m, idx in f.groupby(months).groups.items():
        g = f.loc[idx]
        lp = g[eligible.loc[idx]]
        sp = g[short_ok.loc[idx]]
        if len(lp) < 10 * cfg.q or len(sp) < 10 * cfg.q:
            continue
        if cfg.weighting == "rank":
            # Every eligible name, weight proportional to its distance from the
            # median score; the short side only among names passing the floor.
            above = lp["score"] - 0.5
            long = above[above > 0]
            short = -(sp["score"] - 0.5)
            short = short[short > 0]
            weights.loc[long.index] = long / long.sum()
            weights.loc[short.index] = -short / short.sum()
            continue
        long = lp[lp["score"] >= lp["score"].quantile(1 - 1 / cfg.q)]
        short = sp[sp["score"] <= sp["score"].quantile(1 / cfg.q)]
        weights.loc[long.index] = _leg(long, cfg, top=True)
        weights.loc[short.index] = -_leg(short, cfg, top=False)
    return weights.rename("weight")


def _leg(leg: pd.DataFrame, cfg: Config, *, top: bool) -> pd.Series:
    if cfg.weighting == "ew":
        w = pd.Series(1.0, index=leg.index)
    elif cfg.weighting == "vw":
        w = leg["market_cap"].astype(float)
    else:
        cap = leg["market_cap"].quantile(cfg.cap_pctl)
        w = leg["market_cap"].clip(upper=cap).astype(float)
    if cfg.tilt_extreme != 1.0:
        # The extreme vigintile of the universe is the better half of a decile leg.
        median = leg["score"].quantile(0.5)
        extreme = leg["score"] >= median if top else leg["score"] <= median
        w = w.where(~extreme, w * cfg.tilt_extreme)
    if cfg.trust_halving:
        w = w.where(~leg["untrusted"], w * 0.5)
    return w / w.sum()


# -- the guidance sleeve ------------------------------------------------------


@dataclass(frozen=True)
class SleeveConfig:
    """A dollar-neutral book on guidance relative to consensus.

    Separate from the composite rather than a component of it: only about a
    third of the modelling universe carries a guidance line in any month, so a
    rank over the whole cross-section would be mostly missing.

    The defaults are every covered name and a quarter's lookback, because the
    two refinements the event study suggested both *cost* money in portfolio
    form: restricting the long leg to mid and small caps and the short leg to
    large and mid (``size_terciles=True``) raised volatility from 5.9% to 8.6%
    and beta from 0.04 to 0.14 for no extra return, and a one-month lookback
    tripled turnover to 3.6x a month, which 10 bp a side turns into 5.3% a year
    of costs. The small-cap drift in the event study is a mean carried by a few
    names — the same skew that broke the composite's short leg.
    """

    signal: str = "guidance_vs_consensus"
    lookback_days: int = 92
    size_terciles: bool = False
    long_sizes: tuple[str, ...] = ("mid", "small")
    short_sizes: tuple[str, ...] = ("large", "mid")
    weighting: str = "ew"                # ew | capped
    cap_pctl: float = 0.8
    min_names: int = 10
    hold_months: int = 1
    cost_bps: float = 10.0
    borrow_annual: float = 0.01
    label: str = "guidance sleeve"

    def with_(self, **kw) -> "SleeveConfig":
        return replace(self, **kw)


SIZE_LABELS = ("small", "mid", "large")


def size_bucket(frame: pd.DataFrame, q: int = 3) -> pd.Series:
    """Market-cap tercile within each month-end's cross-section."""
    months = frame.index.get_level_values("month_end")
    return frame["market_cap"].groupby(months).transform(
        lambda x: pd.qcut(x.rank(method="first"), q, labels=list(SIZE_LABELS))
        if x.notna().sum() >= q * 3 else None)


def sleeve_weights(frame: pd.DataFrame, cfg: SleeveConfig) -> pd.Series:
    """Signed weights: long names guided above consensus, short those guided below."""
    months = frame.index.get_level_values("month_end")
    sig = frame[cfg.signal].astype(float)
    fresh = sig.notna()
    if "days_since" in frame:
        fresh &= frame["days_since"] <= cfg.lookback_days
    bucket = size_bucket(frame) if cfg.size_terciles else pd.Series("all", index=frame.index)
    long_sizes = list(cfg.long_sizes) if cfg.size_terciles else ["all"]
    short_sizes = list(cfg.short_sizes) if cfg.size_terciles else ["all"]
    long_ok = fresh & (sig > 0) & bucket.isin(long_sizes)
    short_ok = fresh & (sig < 0) & bucket.isin(short_sizes)
    weights = pd.Series(0.0, index=frame.index)
    for m in pd.unique(months):
        in_month = months == m
        longs = frame.index[in_month & long_ok]
        shorts = frame.index[in_month & short_ok]
        if len(longs) < cfg.min_names or len(shorts) < cfg.min_names:
            continue
        weights.loc[longs] = _sleeve_leg(frame.loc[longs], cfg)
        weights.loc[shorts] = -_sleeve_leg(frame.loc[shorts], cfg)
    return weights.rename("weight")


def _sleeve_leg(leg: pd.DataFrame, cfg: SleeveConfig) -> pd.Series:
    if cfg.weighting == "capped":
        cap = leg["market_cap"].quantile(cfg.cap_pctl)
        w = leg["market_cap"].clip(upper=cap).astype(float)
    else:
        w = pd.Series(1.0, index=leg.index)
    return w / w.sum()


def combine(books: dict[str, pd.DataFrame], weights: dict[str, float] | None = None) -> pd.Series:
    """Net return of several dollar-neutral books held side by side at fixed capital shares."""
    nets = pd.DataFrame({k: v["net"] for k, v in books.items()})
    share = pd.Series(weights or {k: 1 / len(books) for k in books})
    return (nets * share.reindex(nets.columns)).sum(axis=1, min_count=1).rename("net")


# -- backtest -----------------------------------------------------------------


def backtest(frame: pd.DataFrame, weights: pd.Series, cfg: Config) -> pd.DataFrame:
    """Monthly leg returns, turnover, costs and net return."""
    months = frame.index.get_level_values("month_end")
    ret = frame["ret_fwd"].fillna(0.0)
    w = weights
    rows = []
    prev = pd.Series(dtype=float)
    held: pd.Series | None = None
    for i, m in enumerate(sorted(months.unique())):
        wm = w[months == m]
        wm = wm[wm != 0]
        if cfg.hold_months > 1 and i % cfg.hold_months and held is not None:
            # Off-month: keep the held book, on the names still priced this month.
            avail = frame.index[months == m].get_level_values("symbol")
            wm = held.reindex(avail).dropna()
            wm.index = pd.MultiIndex.from_arrays([[m] * len(wm), wm.index], names=["month_end", "symbol"])
        elif not wm.empty:
            held = wm.droplevel("month_end")
        if wm.empty:
            prev = pd.Series(dtype=float)
            continue
        r = ret.loc[wm.index]
        long, short = wm[wm > 0], -wm[wm < 0]
        long_ret = float((long * r.loc[long.index]).sum())
        short_ret = float((short * r.loc[short.index]).sum())
        cur = wm.droplevel("month_end")
        union = cur.index.union(prev.index)
        turnover = float((cur.reindex(union).fillna(0) - prev.reindex(union).fillna(0)).abs().sum())
        cost = turnover * cfg.cost_bps / 1e4
        borrow = float(short.sum()) * cfg.borrow_annual / 12
        gross = long_ret - short_ret
        rows.append({"month_end": m, "long": long_ret, "short": short_ret, "gross": gross,
                     "turnover": turnover, "cost": cost, "borrow": borrow, "net": gross - cost - borrow,
                     "n_long": int(len(long)), "n_short": int(len(short)),
                     "long_median": float(r.loc[long.index].median()),
                     "short_median": float(r.loc[short.index].median()),
                     "long_max_w": float(long.max()), "short_max_w": float(short.max())})
        prev = cur
    out = pd.DataFrame(rows).set_index("month_end")
    # the last month has no forward return yet; its row is weights only
    last = frame["ret_fwd"].groupby(months).apply(lambda s: s.notna().any())
    return out[out.index.isin(last[last].index)]


def stats(net: pd.Series, benchmark: pd.Series | None = None, turnover: pd.Series | None = None) -> dict:
    s = net.dropna()
    equity = (1 + s).cumprod()
    dd = equity / equity.cummax() - 1
    out = {"months": int(len(s)), "ann_return": float(s.mean() * 12), "ann_vol": float(s.std() * np.sqrt(12)),
           "sharpe": float(s.mean() / s.std() * np.sqrt(12)) if s.std() > 0 else np.nan,
           "t_nw": nw_tstat(s), "hit_rate": float((s > 0).mean()), "max_drawdown": float(dd.min()),
           "worst_month": float(s.min()), "best_month": float(s.max())}
    if turnover is not None:
        out["avg_turnover"] = float(turnover.reindex(s.index).mean())
    if benchmark is not None:
        b = benchmark.reindex(s.index).dropna()
        s2 = s.reindex(b.index)
        X = sm.add_constant(b.to_numpy())
        fit = sm.OLS(s2.to_numpy(), X).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        out["beta"] = float(fit.params[1])
        out["alpha_ann"] = float(fit.params[0] * 12)
        out["alpha_t"] = float(fit.tvalues[0])
    return out


def benchmark_returns(month_ends: pd.DatetimeIndex, symbol: str = "SPY") -> pd.Series:
    """The benchmark's return over the same month-end to month-end windows."""
    end = (month_ends.max() + pd.Timedelta(days=45)).date().isoformat()
    close = load_bars([symbol], START, end, "1Day", adjustment="all").close[symbol]
    close.index = pd.DatetimeIndex(close.index).tz_localize(None).normalize()
    idx = pd.DatetimeIndex(sorted(set(month_ends) | {close.index[close.index > month_ends.max()].min()}))
    at = close.reindex(idx, method="ffill")
    return (at.shift(-1) / at - 1).reindex(month_ends).rename(symbol)


# -- driver -------------------------------------------------------------------


VARIANTS = {
    "composite capped, short floor": Config(),
    "composite EW, no floor (naive)": Config(weighting="ew", short_floor=False),
    "composite EW, short floor": Config(weighting="ew"),
    "composite VW, short floor": Config(weighting="vw"),
    "composite capped, floor, tilt x2": Config(tilt_extreme=2.0),
    "composite capped, floor, trust halving": Config(trust_halving=True),
    "composite capped, floor, no controls": Config(controls=()),
    "composite capped, floor, quarterly hold": Config(hold_months=3),
    "composite rank-weighted, floor": Config(weighting="rank"),
    "composite rank-weighted, floor, quarterly": Config(weighting="rank", hold_months=3),
    "composite rank-weighted, no floor": Config(weighting="rank", short_floor=False),
}
CLUSTER_VARIANTS = {
    "profitability (roa)": Config(components=("roa",), min_components=1),
    "earnings value (ebit_to_ev)": Config(components=("ebit_to_ev",), min_components=1),
    "payout (shareholder_yield)": Config(components=("shareholder_yield",), min_components=1),
    "earnings growth": Config(components=("earnings_growth",), min_components=1),
    "book_to_market (control: dead value)": Config(components=("book_to_market",), min_components=1),
}


def run(frame: pd.DataFrame, variants: dict[str, Config], benchmark: pd.Series | None = None
        ) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    table, series = [], {}
    for label, cfg in variants.items():
        score = composite(frame, cfg)
        w = leg_weights(frame, score, cfg)
        bt = backtest(frame, w, cfg)
        series[label] = bt
        st = stats(bt["net"], benchmark, bt["turnover"])
        if benchmark is not None:
            long_st = stats(bt["long"], benchmark)
            short_st = stats(bt["short"], benchmark)
            st.update(long_beta=long_st["beta"], long_alpha_ann=long_st["alpha_ann"], long_alpha_t=long_st["alpha_t"],
                      short_beta=short_st["beta"], short_alpha_ann=short_st["alpha_ann"])
        st.update(label=label, gross_ann=float(bt["gross"].mean() * 12),
                  long_ann=float(bt["long"].mean() * 12), short_ann=float(bt["short"].mean() * 12),
                  long_median_m=float(bt["long_median"].mean()), short_median_m=float(bt["short_median"].mean()),
                  n_long=float(bt["n_long"].mean()), n_short=float(bt["n_short"].mean()),
                  cost_ann=float((bt["cost"] + bt["borrow"]).mean() * 12))
        table.append(st)
    return pd.DataFrame(table).set_index("label"), series


SLEEVE_VARIANTS = {
    "guidance sleeve": SleeveConfig(),
    "guidance sleeve (size rule)": SleeveConfig(size_terciles=True),
    "guidance sleeve (1-month lookback)": SleeveConfig(lookback_days=31),
    "guidance sleeve (quarterly hold)": SleeveConfig(hold_months=3),
    "guidance sleeve (cap-capped)": SleeveConfig(weighting="capped"),
    "guidance direction sleeve": SleeveConfig(signal="guidance_direction"),
}


def load_frame() -> pd.DataFrame:
    """The baseline signal frame, with the guidance signal joined on where it exists."""
    frame = read_frame(OUT / "baseline_signals.parquet")
    path = OUT / "guidance_signal_model.parquet"
    if path.is_file():
        sig = read_frame(path)[["guidance_vs_consensus", "guidance_direction", "days_since"]]
        frame = frame.join(sig, how="left")
        for col in ("guidance_vs_consensus", "guidance_direction", "days_since"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame


def run_sleeves(frame: pd.DataFrame, variants: dict[str, SleeveConfig], benchmark: pd.Series | None = None
                ) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    table, series = [], {}
    for label, cfg in variants.items():
        if cfg.signal not in frame:
            continue
        bt = backtest(frame, sleeve_weights(frame, cfg), cfg)
        if bt.empty:
            continue
        series[label] = bt
        st = stats(bt["net"], benchmark, bt["turnover"])
        st.update(label=label, gross_ann=float(bt["gross"].mean() * 12),
                  long_ann=float(bt["long"].mean() * 12), short_ann=float(bt["short"].mean() * 12),
                  long_median_m=float(bt["long_median"].mean()), short_median_m=float(bt["short_median"].mean()),
                  n_long=float(bt["n_long"].mean()), n_short=float(bt["n_short"].mean()),
                  cost_ann=float((bt["cost"] + bt["borrow"]).mean() * 12))
        table.append(st)
    return pd.DataFrame(table).set_index("label"), series


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "backtest.client", "backtest.data"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    frame = load_frame()
    month_ends = pd.DatetimeIndex(sorted(frame.index.get_level_values("month_end").unique()))
    spy = benchmark_returns(month_ends)
    table, series = run(frame, {**VARIANTS, **CLUSTER_VARIANTS}, spy)
    sleeve_table, sleeve_series = run_sleeves(frame, SLEEVE_VARIANTS, spy)
    series.update(sleeve_series)
    table = pd.concat([table, sleeve_table])
    out = Path(OUT)
    write_frame(table, out / "strategy_summary.parquet")
    curves = pd.DataFrame({k: v["net"] for k, v in series.items()})
    curves["SPY"] = spy.reindex(curves.index)
    write_frame(curves, out / "strategy_returns.parquet")
    for label, bt in series.items():
        if label == "composite capped, short floor":
            write_frame(bt, out / "strategy_headline_monthly.parquet")
    pd.set_option("display.width", 240)
    cols = ["ann_return", "ann_vol", "sharpe", "t_nw", "hit_rate", "max_drawdown", "beta", "alpha_ann", "alpha_t",
            "gross_ann", "cost_ann", "long_ann", "long_alpha_ann", "long_alpha_t", "short_ann", "short_alpha_ann",
            "long_median_m", "short_median_m", "avg_turnover", "n_long", "n_short"]
    print(table[cols].round(3).to_string())
    spy_stats = stats(spy.dropna())
    print(f"\nSPY same months: ann_return {spy_stats['ann_return']:.3f} ann_vol {spy_stats['ann_vol']:.3f} "
          f"sharpe {spy_stats['sharpe']:.2f} max_dd {spy_stats['max_drawdown']:.3f}")
    head = series["composite capped, short floor"]
    yr = head.groupby(head.index.year)[["long", "short", "gross", "net"]].sum()
    print("\nheadline by year (sum of monthly returns):")
    print(yr.round(3).to_string())

    # -- the two books side by side -------------------------------------------
    sleeve_key = "guidance sleeve"
    if sleeve_key in series:
        comp = series["composite capped, floor, quarterly hold"]
        combos = {"composite only": combine({"c": comp}),
                  "sleeve only": combine({"s": series[sleeve_key]}),
                  "50/50 composite + sleeve": combine({"c": comp, "s": series[sleeve_key]})}
        comb = pd.DataFrame(combos)
        comb["SPY"] = spy.reindex(comb.index)
        write_frame(comb, out / "strategy_combined_returns.parquet")
        rows = []
        for label in combos:
            st = stats(comb[label].dropna(), spy)
            st["label"] = label
            rows.append(st)
        print("\ncomposite and guidance sleeve, each dollar-neutral, at equal capital:")
        print(pd.DataFrame(rows).set_index("label")[
            ["ann_return", "ann_vol", "sharpe", "t_nw", "hit_rate", "max_drawdown", "beta", "alpha_ann", "alpha_t"]
        ].round(3).to_string())
        both = comb[["composite only", "sleeve only"]].dropna()
        print(f"correlation of the two books' monthly net returns: {both.corr().iloc[0, 1]:.2f}")
        sl = series[sleeve_key]
        yr_s = sl.groupby(sl.index.year)[["long", "short", "gross", "net"]].sum()
        print("\nguidance sleeve by year (sum of monthly returns):")
        print(yr_s.round(3).to_string())

    from . import macro as M
    macro = M.states(month_ends)
    write_frame(macro, out / "strategy_macro_states.parquet")
    picks = ["composite capped, short floor", "profitability (roa)", "earnings value (ebit_to_ev)",
             "payout (shareholder_yield)", "earnings growth"]
    cond = M.conditional(curves[picks], macro)
    write_frame(cond, out / "strategy_macro_conditional.parquet", index=False)
    print("\nby macro state at the month-end the book was set (annualised mean net return):")
    print(cond.round(3).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
