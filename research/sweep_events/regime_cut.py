"""Do golden sweeps behave differently in different Tharp market types?

A regime cut on the sweep population, run on the tables already scored rather
than rescoring anything: ``underlying_drift.parquet`` for direction,
``dashboard_trades.parquet`` for option P&L, ``sweep_gamma_liquidity.parquet``
for the vol side.  Three questions, in the order ``ROADMAP.md`` §3.5 insists on
(underlying first, option last):

1. Does the print's directional drift depend on the market type?
2. Does the option P&L?
3. Does the one surviving effect -- realised vol running under the IV paid --
   get richer or poorer by market type?

Causality
---------
A Tharp label is computed from a session's *close*, so a sweep printing intraday
on session *s* cannot see session *s*'s label.  Every print is joined to the
label from the **prior** session's close.  ``regime_asof`` on the output frame
records which session's close the label came from, so the join is auditable.

Power, stated before the tables
-------------------------------
The flow window (2024-12 to 2026-10, 460 sessions) contains **8 bear sessions**
by Tharp's bands and 3 of the 6 market types hold under 15% of the sessions.
Conditioning on "bear" is therefore not possible in this feed at any premium
floor -- that is a finding about the cross, not a result to interpret.  The live
golden-badge population (``badge``) is 695 prints in total, 269 of them
buy-side, so the badge panels are reported with their cluster counts and read as
power statements, not as effects.

Multiplicity is reported, not hidden: every panel prints its cell count and the
number of 95% intervals that would be expected to exclude zero by chance alone.

    python research/sweep_events/regime_cut.py
    python research/sweep_events/regime_cut.py --floor 500000

Outputs: ``out/sweep_events/regime_cut.txt``, ``data/sweep_events/regime_cut.parquet``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from research.sweep_events.gamma_liquidity import ols_cluster
from research.sweep_events.underlying_drift import cluster_stats

REPO = Path(__file__).resolve().parents[2]
DRIFT = REPO / "data" / "sweep_events" / "underlying_drift.parquet"
TRADES = REPO / "data" / "dashboard_trades.parquet"
GAMMA = REPO / "data" / "sweep_gamma_liquidity.parquet"
REGIME_PANEL = REPO / "data" / "regime_panel.parquet"
LABELS = REPO / "out" / "tharp_regime" / "labels.parquet"
OUT_TXT = REPO / "out" / "sweep_events" / "regime_cut.txt"
OUT_PARQUET = REPO / "data" / "sweep_events" / "regime_cut.parquet"

#: The regime columns cut on, coarsest first.
CUTS: tuple[str, ...] = ("direction_3", "volatility_2", "market_type_6")

#: The pre-registered horizon from ``ROADMAP.md``: 5 sessions, beta-adjusted,
#: against the same-name placebo.  The others are exploratory and labelled so.
PRIMARY = "favx_5_vs"
HORIZON_COLS: tuple[str, ...] = ("favx_1_vs", "favx_5_vs", "favx_10_vs", "favx_20_vs")

#: A cell with fewer clusters than this is printed but never read as an effect.
MIN_CLUSTERS = 15

LINES: list[str] = []


def say(*parts: object) -> None:
    text = " ".join(str(p) for p in parts)
    print(text)
    LINES.append(text)


def regime_labels() -> pd.DataFrame:
    """Tharp labels, re-indexed so a row carries the label knowable that morning.

    Shifting the label frame forward one session is the whole causality step:
    the row stamped session *s* then holds the classification computed from
    *s-1*'s close, which is what a print on *s* could have acted on.
    """
    labels = pd.read_parquet(LABELS)
    shifted = labels[list(CUTS)].astype(str).shift(1)
    shifted["regime_asof"] = labels.index.to_series().shift(1).to_numpy()
    return shifted.dropna(subset=["regime_asof"])


def attach(frame: pd.DataFrame, session_col: str = "session") -> pd.DataFrame:
    """Left-join the prior-close regime label onto an event table."""
    labels = regime_labels()
    sessions = pd.to_datetime(frame[session_col]).dt.normalize()
    joined = frame.join(labels.reindex(sessions).set_index(frame.index))
    return joined


def panel(
    frame: pd.DataFrame,
    column: str,
    cut: str,
    cluster: str,
    title: str,
    scale: str = "sigma",
) -> pd.DataFrame:
    """One cut of one statistic, with ticker-week clustered intervals."""
    say(f"\n  {title}  [{column}, cut by {cut}]")
    say(
        f"  {'state':<20}{'n':>6}{'clus':>6}{'mean':>9}{'sd':>7}"
        f"{'t clus':>8}{'95% CI (clustered)':>24}{'>0':>6}"
    )
    rows: list[dict] = []
    for state in sorted(frame[cut].dropna().unique()):
        sub = frame[frame[cut] == state]
        stats = cluster_stats(sub[column].to_numpy(dtype=float), sub[cluster].to_numpy())
        if stats["clusters"] == 0:
            say(f"  {state:<20}{len(sub):>6}{'--':>6}   too few observations to score")
            continue
        thin = stats["clusters"] < MIN_CLUSTERS
        mark = " *" if (stats["lo"] > 0 or stats["hi"] < 0) else ""
        if thin:
            mark += " (thin)"
        say(
            f"  {state:<20}{stats['n']:>6}{stats['clusters']:>6}{stats['mean']:>+9.3f}"
            f"{stats['sd']:>7.2f}{stats['t_cl']:>+8.2f}   "
            f"[{stats['lo']:+.3f}, {stats['hi']:+.3f}]{mark}{stats['pos']:>6.0%}"
        )
        rows.append(
            {
                "panel": title,
                "statistic": column,
                "cut": cut,
                "state": state,
                "scale": scale,
                "clear_of_zero": bool(stats["lo"] > 0 or stats["hi"] < 0),
                "thin": thin,
                **{k: stats[k] for k in ("n", "clusters", "mean", "sd", "t_cl", "lo", "hi", "pos")},
            }
        )
    return pd.DataFrame(rows)


def contrast(frame: pd.DataFrame, column: str, cut: str, high: str, low: str, cluster: str) -> dict:
    """``high`` minus ``low`` as a difference, clustered, so the gap gets its own CI.

    Two overlapping per-state intervals are not a test of the difference; this
    bootstraps the gap directly over the same ticker-week clusters.
    """
    sub = frame[frame[cut].isin({high, low})].dropna(subset=[column])
    if sub.empty:
        return {}
    sign = np.where(sub[cut] == high, 1.0, -1.0)
    # Centre each side on its own mean count so the bootstrap resamples clusters,
    # not the imbalance between the two states.
    hi = sub.loc[sub[cut] == high, column].to_numpy(dtype=float)
    lo = sub.loc[sub[cut] == low, column].to_numpy(dtype=float)
    if len(hi) < 10 or len(lo) < 10:
        return {}
    clusters = sub[cluster].to_numpy()
    unique, inverse = np.unique(clusters, return_inverse=True)
    rng = np.random.default_rng(20261101)
    draws = rng.integers(0, len(unique), size=(2000, len(unique)))
    values = sub[column].to_numpy(dtype=float)
    is_high = (sub[cut] == high).to_numpy()
    gaps = np.empty(len(draws))
    index_by_cluster = [np.flatnonzero(inverse == k) for k in range(len(unique))]
    for i, pick in enumerate(draws):
        idx = np.concatenate([index_by_cluster[k] for k in pick])
        h, l = values[idx][is_high[idx]], values[idx][~is_high[idx]]
        gaps[i] = h.mean() - l.mean() if len(h) and len(l) else np.nan
    gaps = gaps[np.isfinite(gaps)]
    gap = hi.mean() - lo.mean()
    return {
        "contrast": f"{high} - {low}",
        "statistic": column,
        "gap": gap,
        "lo": float(np.percentile(gaps, 2.5)),
        "hi": float(np.percentile(gaps, 97.5)),
        "t_cl": float(gap / gaps.std()) if gaps.std() else np.nan,
        "n_high": len(hi),
        "n_low": len(lo),
        "sign_unused": float(sign.sum() == 0),
    }


def coverage(frame: pd.DataFrame) -> None:
    """Sessions and prints per market type -- the power statement, printed first."""
    labels = pd.read_parquet(LABELS)
    first = pd.to_datetime(frame["session"]).min()
    last = pd.to_datetime(frame["session"]).max()
    window = labels.loc[first:last]
    say(f"\n  flow window {first.date()} -> {last.date()}: {len(window)} sessions, {len(frame):,} prints")
    for cut in CUTS:
        say(f"\n  {'sessions / prints by ' + cut:<34}{'sessions':>9}{'share':>8}{'prints':>9}{'names':>7}")
        counts = window[cut].astype(str).value_counts()
        for state in sorted(counts.index):
            sub = frame[frame[cut] == state]
            say(
                f"  {state:<34}{counts[state]:>9}{counts[state] / len(window):>8.1%}"
                f"{len(sub):>9,}{sub['ticker'].nunique():>7}"
            )


def halves(frame: pd.DataFrame, column: str, cut: str, cluster: str) -> pd.DataFrame:
    """The same cut in each half of the flow window."""
    sessions = pd.to_datetime(frame["session"])
    split = sessions.quantile(0.5)
    rows: list[dict] = []
    for name, part in (("first", frame[sessions < split]), ("second", frame[sessions >= split])):
        for state in sorted(part[cut].dropna().unique()):
            sub = part[part[cut] == state]
            stats = cluster_stats(sub[column].to_numpy(dtype=float), sub[cluster].to_numpy())
            if stats["clusters"] < 5:
                continue
            rows.append(
                {
                    "half": name,
                    "cut": cut,
                    "state": state,
                    "n": stats["n"],
                    "clusters": stats["clusters"],
                    "mean": stats["mean"],
                    "lo": stats["lo"],
                    "hi": stats["hi"],
                }
            )
    table = pd.DataFrame(rows)
    if table.empty:
        return table
    say(f"\n  halves  [{column}, cut by {cut}]")
    say(f"  {'state':<20}{'first n':>9}{'first mean':>12}{'second n':>10}{'second mean':>13}{'sign':>7}")
    for state in sorted(table["state"].unique()):
        part = table[table["state"] == state].set_index("half")
        if len(part) < 2:
            continue
        a, b = part.loc["first", "mean"], part.loc["second", "mean"]
        agree = "same" if np.sign(a) == np.sign(b) else "FLIP"
        say(
            f"  {state:<20}{int(part.loc['first', 'n']):>9}{a:>+12.3f}"
            f"{int(part.loc['second', 'n']):>10}{b:>+13.3f}{agree:>7}"
        )
    return table


def controls(gamma: pd.DataFrame) -> pd.DataFrame:
    """Is the sideways tilt in the vol premium just what gets swept in a flat tape?

    The worry is composition: if sideways sessions attract prints on cheaper or
    calmer names, the gap is a selection effect.  Adding the entry IV level, the
    name's own sigma, how rich that IV was against trailing realised
    (``iv_ratio``) and the hour answers it -- if the dummy is unmoved, the same
    options are being paid for and only the realised side differs.
    """
    frame = gamma.copy()
    frame["sideways"] = (frame["direction_3"] == "sideways").astype(float)
    frame["volatile"] = (frame["volatility_2"] == "volatile").astype(float)
    frame["log_iv"] = np.log(frame["entry_iv"])
    frame["log_sig"] = np.log(frame["sigma_d"])
    specs = (
        ["sideways"],
        ["sideways", "volatile"],
        ["sideways", "volatile", "log_iv"],
        ["sideways", "volatile", "log_iv", "log_sig"],
        ["sideways", "volatile", "log_iv", "log_sig", "iv_ratio"],
        ["sideways", "volatile", "log_iv", "log_sig", "iv_ratio", "rv_prior", "hour"],
    )
    say("\n  the sideways dummy on rv_vs_iv5, clustered by ticker")
    say(f"  {'controls':<52}{'n':>6}{'G':>5}{'beta':>9}{'t':>7}")
    rows: list[dict] = []
    for name, subset in (("all", frame), ("golden", frame[frame["isGoldenSweep"].astype(bool)])):
        for spec in specs:
            beta, se, n, clusters = ols_cluster(subset, "rv_vs_iv5", spec, "ticker")
            if not np.isfinite(se[1]) or se[1] == 0:
                continue
            label = f"{name}: " + (", ".join(spec[1:]) or "none")
            say(f"  {label:<52}{n:>6}{clusters:>5}{beta[1]:>+9.3f}{beta[1] / se[1]:>+7.2f}")
            rows.append(
                {
                    "panel": "C. controls",
                    "statistic": "rv_vs_iv5",
                    "cut": name,
                    "state": label,
                    "n": n,
                    "clusters": clusters,
                    "mean": beta[1],
                    "t_cl": beta[1] / se[1],
                    "thin": clusters < MIN_CLUSTERS,
                    "clear_of_zero": abs(beta[1] / se[1]) > 1.96,
                }
            )
    say("\n  median inputs by regime (is the same option being paid for?)")
    medians = frame.groupby("direction_3")[["entry_iv", "sigma_d", "rv_prior", "iv_ratio", "rv5"]].median()
    for state, row in medians.iterrows():
        say(
            f"  {state:<12}entry_iv {row['entry_iv']:.3f}  sigma_d {row['sigma_d']:.4f}  "
            f"rv_prior {row['rv_prior']:.4f}  iv_ratio {row['iv_ratio']:+.4f}  rv5 {row['rv5']:.4f}"
        )
    return pd.DataFrame(rows)


def index_baseline() -> pd.DataFrame:
    """The same vol-premium cut at the index level, so the finding has a baseline.

    If SPY's own ``log(RV5 / VIX)`` already tilts toward sideways, the
    single-name result is a market-level regime effect showing through the feed
    and not a fact about sweeps.  Runs on the whole 2018-2026 label history and
    again restricted to the vol table's own window, because those can disagree.
    """
    labels = pd.read_parquet(LABELS)
    panel_ = pd.read_parquet(REGIME_PANEL)
    frame = labels.join(panel_["VIX"]).dropna(subset=["VIX"])
    log_close = np.log(frame["close"])
    # Realised vol over the five sessions after the next close, annualised, so
    # the window matches the single-name statistic exactly.
    realised = (log_close.diff().rolling(5).std(ddof=1) * np.sqrt(252)).shift(-6)
    frame["vrp5"] = np.log(realised / (frame["VIX"] / 100.0))
    frame["regime"] = frame["direction_3"].astype(str).shift(1)
    frame["week"] = frame.index.to_period("W").astype(str)
    frame = frame.dropna(subset=["vrp5", "regime"])

    rows: list[dict] = []
    for label, part in (
        ("SPY 2018-2026", frame),
        ("SPY, vol-table window", frame.loc["2025-10-01":"2026-09-11"]),
    ):
        say(f"\n  {label}: log(realised 5-session vol / VIX) by prior-close regime")
        say(f"  {'state':<12}{'n':>6}{'clus':>6}{'mean':>9}{'t clus':>8}{'95% CI':>22}{'>0':>6}")
        for state in ("bear", "sideways", "bull"):
            sub = part[part["regime"] == state]
            stats = cluster_stats(sub["vrp5"].to_numpy(dtype=float), sub["week"].to_numpy())
            if stats["clusters"] < 5:
                continue
            say(
                f"  {state:<12}{stats['n']:>6}{stats['clusters']:>6}{stats['mean']:>+9.3f}"
                f"{stats['t_cl']:>+8.2f}   [{stats['lo']:+.3f}, {stats['hi']:+.3f}]{stats['pos']:>6.0%}"
            )
            rows.append(
                {
                    "panel": f"D. {label}",
                    "statistic": "vrp5",
                    "cut": "direction_3",
                    "state": state,
                    "thin": stats["clusters"] < MIN_CLUSTERS,
                    "clear_of_zero": bool(stats["lo"] > 0 or stats["hi"] < 0),
                    **{k: stats[k] for k in ("n", "clusters", "mean", "sd", "t_cl", "lo", "hi", "pos")},
                }
            )
    return pd.DataFrame(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--floor", type=float, default=250_000.0, help="premium floor, dollars")
    args = parser.parse_args()

    collected: list[pd.DataFrame] = []
    contrasts: list[dict] = []

    # ---------------------------------------------------------------- panel A
    drift = attach(pd.read_parquet(DRIFT))
    buy = drift[drift["buy_side"] & (drift["premium"] >= args.floor)].copy()
    say("=" * 96)
    say(f"A. THE UNDERLYING  --  buy-side prints >= ${args.floor:,.0f}, beta-adjusted vs same-name placebo")
    say("=" * 96)
    coverage(buy)

    for cut in CUTS:
        collected.append(panel(buy, PRIMARY, cut, "week", "A. ISO buy-side, 5 sessions"))
    for column in HORIZON_COLS:
        if column == PRIMARY:
            continue
        collected.append(
            panel(buy, column, "direction_3", "week", f"A. ISO buy-side, {column} (exploratory)")
        )
    for high, low in (("bull", "sideways"), ("volatile", "quiet")):
        cut = "direction_3" if high == "bull" else "volatility_2"
        result = contrast(buy, PRIMARY, cut, high, low, "week")
        if result:
            result["panel"] = "A. ISO buy-side"
            contrasts.append(result)
    halves(buy, PRIMARY, "direction_3", "week")

    golden = drift[drift["badge"] & drift["buy_side"] & (drift["premium"] >= args.floor)].copy()
    say("\n" + "-" * 96)
    say(f"   the live golden-badge population: {len(golden)} buy-side prints, {golden['week'].nunique()} ticker-weeks")
    say("-" * 96)
    for cut in ("direction_3", "volatility_2"):
        collected.append(panel(golden, PRIMARY, cut, "week", "A. golden badge, 5 sessions"))

    # ---------------------------------------------------------------- panel B
    trades = attach(pd.read_parquet(TRADES))
    trades = trades.dropna(subset=["ret"])
    trades["week"] = trades["ticker"] + ":" + pd.to_datetime(trades["session"]).dt.to_period("W").astype(str)
    say("\n" + "=" * 96)
    say("B. THE OPTION P&L  --  dashboard_trades, return per trade (a lottery; read the medians)")
    say("=" * 96)
    for cut in ("direction_3", "volatility_2"):
        collected.append(panel(trades, "ret", cut, "week", "B. option return, all", scale="return"))
    top = trades.groupby("ticker")["ret"].sum().idxmax()
    say(f"\n  ex-{top} (the name that carried the headline P&L):")
    for cut in ("direction_3", "volatility_2"):
        collected.append(
            panel(
                trades[trades["ticker"] != top],
                "ret",
                cut,
                "week",
                f"B. option return, ex-{top}",
                scale="return",
            )
        )
    for frame_name, frame_ in (
        ("B. option return", trades),
        (f"B. option ex-{top}", trades[trades["ticker"] != top]),
    ):
        result = contrast(frame_, "ret", "direction_3", "sideways", "bull", "week")
        if result:
            result["panel"] = frame_name
            contrasts.append(result)

    gold_trades = trades[trades["isGoldenSweep"].astype(bool)]
    say(f"\n  golden-badge trades only ({len(gold_trades)} of {len(trades)}):")
    collected.append(
        panel(gold_trades, "ret", "direction_3", "week", "B. option return, golden", scale="return")
    )

    # ---------------------------------------------------------------- panel C
    gamma = attach(pd.read_parquet(GAMMA))
    gamma = gamma.dropna(subset=["rv5", "entry_iv"])
    gamma["rv_vs_iv5"] = np.log(gamma["rv5"] / (gamma["entry_iv"] / np.sqrt(252)))
    gamma["week"] = gamma["ticker"] + ":" + pd.to_datetime(gamma["session"]).dt.to_period("W").astype(str)
    say("\n" + "=" * 96)
    say("C. THE VOL SIDE  --  log(realised vol over 5 sessions / entry IV).")
    say("   Negative = realised ran under the implied paid = the vol seller's edge.")
    say("=" * 96)
    say(f"   window {pd.to_datetime(gamma['session']).min().date()} -> {pd.to_datetime(gamma['session']).max().date()}, {len(gamma)} triggers")
    for cut in CUTS:
        collected.append(
            panel(gamma, "rv_vs_iv5", cut, "week", "C. RV/IV, all triggers", scale="log ratio")
        )
    gold_gamma = gamma[gamma["isGoldenSweep"].astype(bool)]
    say(f"\n  golden badge only ({len(gold_gamma)} of {len(gamma)}):")
    for cut in ("direction_3", "volatility_2"):
        collected.append(
            panel(gold_gamma, "rv_vs_iv5", cut, "week", "C. RV/IV, golden", scale="log ratio")
        )
    # The one contrast that would be actionable: is the premium richer to sell
    # on a sweep when Tharp says sideways than when he says bull?
    for frame_name, frame_ in (("C. RV/IV", gamma), ("C. RV/IV golden", gold_gamma)):
        for cut, high, low in (
            ("volatility_2", "volatile", "quiet"),
            ("direction_3", "sideways", "bull"),
        ):
            result = contrast(frame_, "rv_vs_iv5", cut, high, low, "week")
            if result:
                result["panel"] = frame_name
                contrasts.append(result)
    collected.append(
        panel(gamma, "iv_ratio", "volatility_2", "week", "C. entry IV / trailing RV", scale="log ratio")
    )
    halves(gamma, "rv_vs_iv5", "volatility_2", "week")
    collected.append(controls(gamma))

    say("\n" + "=" * 96)
    say("D. THE INDEX BASELINE  --  is the regime tilt in panel C a market-level fact?")
    say("=" * 96)
    collected.append(index_baseline())

    # --------------------------------------------------------- multiplicity
    table = pd.concat([t for t in collected if not t.empty], ignore_index=True)
    readable = table[~table["thin"]]
    say("\n" + "=" * 96)
    say("MULTIPLICITY")
    say("=" * 96)
    say(f"  cells scored               {len(table)}")
    say(f"  cells with >= {MIN_CLUSTERS} clusters   {len(readable)}")
    say(f"  intervals clear of zero    {int(readable['clear_of_zero'].sum())}")
    say(f"  expected by chance (5%)    {0.05 * len(readable):.1f}")
    if contrasts:
        say("\n  state-vs-state contrasts (the gap gets its own clustered interval):")
        say(f"  {'panel':<20}{'contrast':<24}{'statistic':<14}{'gap':>9}{'95% CI':>22}{'t':>7}")
        for row in contrasts:
            say(
                f"  {row['panel']:<20}{row['contrast']:<24}{row['statistic']:<14}"
                f"{row['gap']:>+9.3f}   [{row['lo']:+.3f}, {row['hi']:+.3f}]{row['t_cl']:>+7.2f}"
            )

    OUT_TXT.parent.mkdir(parents=True, exist_ok=True)
    OUT_TXT.write_text("\n".join(LINES) + "\n")
    table.to_parquet(OUT_PARQUET)
    print(f"\nwrote {OUT_TXT.relative_to(REPO)} and {OUT_PARQUET.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
