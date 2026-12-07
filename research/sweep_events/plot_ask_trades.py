"""Every position the ASK backtest takes, drawn: entry, exit, and the minutes between.

Two views, because 900 trades do not fit on one page:

  --mode event   all trades on one axis, aligned at the entry minute, price in
                 percent from entry and signed by direction. Each trade is a
                 faint line; the median and the quartile band are drawn over
                 them, with the exit minute marked. This is the one that shows
                 whether the edge exists.
  --mode panels  a grid of individual trades, each its own minute chart from 15
                 minutes before the signal to 15 after the exit, with the entry
                 and exit marked. Paginated — use --last, --ticker, --since.

    python research/sweep_events/plot_ask_trades.py
    python research/sweep_events/plot_ask_trades.py --mode panels --last 24
    python research/sweep_events/plot_ask_trades.py --mode panels --ticker MU --last 12

Reads data/sweep_events/ask_portfolio.parquet, writes to out/sweep_events/.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "quantdata")]

import ask_minutes as AM                   # noqa: E402

OUT = ROOT / "out" / "sweep_events"
FILLS = ROOT / "data" / "sweep_events" / "ask_portfolio.parquet"
# the repo's panel palette (plot_events.py)
SURF, INK, INK2, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#b8b7b0"
BLUE, RED, TEAL = "#2a78d6", "#e34948", "#1f8a70"
PRE, POST = 15, 15                         # minutes drawn either side

plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": MUTED, "axes.labelcolor": INK2, "text.color": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
    "axes.spines.right": False, "font.size": 9, "axes.grid": True,
    "grid.color": MUTED, "grid.alpha": 0.3, "grid.linewidth": 0.6, "figure.dpi": 130,
})


def load(hold: int | None) -> pd.DataFrame:
    f = pd.read_parquet(FILLS)
    f = f[f.taken == True]                                               # noqa: E712
    if hold is not None and "hold" in f:
        f = f[f.hold == hold]
    for c in ("ts", "entry_ts", "exit_ts"):
        f[c] = pd.to_datetime(f[c])
    return f.sort_values("entry_ts").reset_index(drop=True)


def bars_for(f: pd.DataFrame) -> dict:
    start = (f.entry_ts.min() - pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    end = (f.entry_ts.max() + pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    return AM.minute_frames(sorted(set(f.ticker)), start, end)


def event_chart(f: pd.DataFrame, bars: dict, hold: int, out: Path):
    """Every trade on one axis, aligned at entry, signed by direction."""
    paths = []
    for t in f.itertuples():
        c = bars.get(t.ticker)
        if c is None:
            continue
        entry = pd.Timestamp(t.entry_ts).tz_localize(None) if pd.Timestamp(t.entry_ts).tz else pd.Timestamp(t.entry_ts)
        day = entry.normalize()
        win = c[(c.index >= entry - pd.Timedelta(minutes=PRE))
                & (c.index <= entry + pd.Timedelta(minutes=hold + POST))
                & (c.index >= day) & (c.index < day + pd.Timedelta(days=1))]
        if entry not in win.index or len(win) < 5:
            continue
        sgn = 1 if t.direction == "BULL" else -1
        rel = ((win.index - entry) / pd.Timedelta(minutes=1)).astype(int)
        paths.append(pd.Series(sgn * (win.values / float(c.loc[entry]) - 1) * 100, index=rel))
    grid = pd.DataFrame(paths)
    fig, ax = plt.subplots(figsize=(8.6, 4.4))
    for _, row in grid.iterrows():
        ax.plot(row.index, row.values, color=MUTED, lw=0.5, alpha=0.22, zorder=1)
    med, q1, q3 = grid.median(), grid.quantile(0.25), grid.quantile(0.75)
    ax.fill_between(med.index, q1, q3, color=BLUE, alpha=0.16, lw=0, zorder=2)
    ax.plot(med.index, med.values, color=BLUE, lw=2.4, zorder=4)
    ax.axhline(0, color=INK, lw=1.0, zorder=3)
    ax.axvline(0, color=TEAL, lw=1.6, zorder=3)
    ax.axvline(hold, color=RED, lw=1.6, zorder=3)
    top = np.nanpercentile(grid.values, 97)
    ax.annotate("entry", (0, top), xytext=(5, 0), textcoords="offset points",
                color=TEAL, fontsize=9.5, fontweight="bold", va="top")
    ax.annotate(f"exit, +{hold} min", (hold, top), xytext=(6, 0), textcoords="offset points",
                color=RED, fontsize=9.5, fontweight="bold", va="top")
    ax.annotate(f"median at exit {med.get(hold, float('nan')):+.3f}%",
                (hold, med.get(hold, 0)), xytext=(10, -16), textcoords="offset points",
                color=BLUE, fontsize=9.5,
                arrowprops=dict(arrowstyle="-", color=MUTED, lw=0.9, shrinkA=3, shrinkB=4))
    ax.set_ylim(np.nanpercentile(grid.values, 1.5), np.nanpercentile(grid.values, 98.5))
    ax.set_xlim(-PRE, hold + POST)
    ax.set_xlabel("minutes from entry")
    ax.set_ylabel("move in the trade's favour, % from entry")
    ax.set_title(f"{len(grid)} positions, aligned at entry · median and interquartile band",
                 loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)
    return out, len(grid), med


def panels(f: pd.DataFrame, bars: dict, hold: int, out: Path, cols: int = 4):
    n = len(f)
    rows = int(np.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(3.5 * cols, 2.5 * rows), squeeze=False)
    for ax in axes.flat:
        ax.set_visible(False)
    for i, t in enumerate(f.itertuples()):
        ax = axes[i // cols][i % cols]
        ax.set_visible(True)
        c = bars.get(t.ticker)
        entry = pd.Timestamp(t.entry_ts)
        exit_ = pd.Timestamp(t.exit_ts)
        day = entry.normalize()
        win = c[(c.index >= entry - pd.Timedelta(minutes=PRE))
                & (c.index <= exit_ + pd.Timedelta(minutes=POST))
                & (c.index >= day) & (c.index < day + pd.Timedelta(days=1))]
        ax.plot(win.index, win.values, color=INK2, lw=1.3, zorder=3)
        held = win[(win.index >= entry) & (win.index <= exit_)]
        good = t.pnl > 0
        ax.plot(held.index, held.values, color=TEAL if good else RED, lw=2.2, zorder=4)
        ax.plot([entry], [t.entry_px], marker="^" if t.direction == "BULL" else "v",
                ms=9, color=BLUE, markeredgecolor=SURF, markeredgewidth=1.4, zorder=6)
        ax.plot([exit_], [t.exit_px], marker="s", ms=7, color=TEAL if good else RED,
                markeredgecolor=SURF, markeredgewidth=1.4, zorder=6)
        ax.set_title(f"{t.ticker} {entry:%Y-%m-%d %H:%M} · {t.right[0]} {t.dte:.0f}dte\n"
                     f"{'long' if t.direction == 'BULL' else 'short'} {t.qty} · "
                     f"{t.pnl:+,.0f} ({t.ret:+.2f}%)",
                     fontsize=8.5, loc="left", color=TEAL if good else RED)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
        ax.tick_params(labelsize=7.5)
        for lab in ax.get_xticklabels():
            lab.set_rotation(0)
    fig.suptitle(f"ASK alerts · entry ▲/▼, exit ■, {hold}-minute hold — green made money, red lost",
                 x=0.006, ha="left", color=INK, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.985))
    fig.savefig(out)
    plt.close(fig)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("event", "panels", "both"), default="both")
    ap.add_argument("--hold", type=int, default=15)
    ap.add_argument("--last", type=int, default=24, help="panels: how many of the most recent trades")
    ap.add_argument("--ticker", help="panels: restrict to one name")
    ap.add_argument("--since", help="panels: only trades on/after this date")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    f = load(a.hold)
    print(f"{len(f):,} positions at a {a.hold}-minute hold, "
          f"{f.entry_ts.min():%Y-%m-%d} .. {f.entry_ts.max():%Y-%m-%d}")
    bars = bars_for(f)

    if a.mode in ("event", "both"):
        p, n, med = event_chart(f, bars, a.hold, OUT / (a.out or f"ask_trades_event_{a.hold}m.png"))
        print(f"  event chart: {n} paths -> {p}")
        print("  median path, % from entry: " +
              ", ".join(f"{m}m {med.get(m, float('nan')):+.3f}" for m in (1, 3, 5, 10, 15, 30)
                        if m in med.index))
    if a.mode in ("panels", "both"):
        sub = f
        if a.ticker:
            sub = sub[sub.ticker == a.ticker.upper()]
        if a.since:
            sub = sub[sub.entry_ts >= pd.Timestamp(a.since)]
        sub = sub.tail(a.last)
        name = f"ask_trades_panels_{a.ticker or 'recent'}_{a.hold}m.png"
        print(f"  panels: {len(sub)} trades -> {panels(sub, bars, a.hold, OUT / name)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
