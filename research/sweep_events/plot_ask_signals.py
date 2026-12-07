"""One chart per signal: the minutes around every position the ASK backtest took.

Each PNG is a single trade — price from 30 minutes before the print to 30 after
the exit, the print marked, entry ▲ (long) or ▼ (short), exit ■, the held
segment in green or red by outcome, and minute volume underneath. Files are
named so a directory listing sorts by date:

    out/sweep_events/ask_signals/<hold>m/2026-10-07_1040_MU_long_+81.png

An index CSV beside them lists every trade with its P&L, so the folder can be
sorted by outcome, name or date without opening anything.

The minute bars are read once per symbol in parallel and the per-trade windows
cached to data/sweep_events/ask_signal_windows.parquet, so a re-plot (new
styling, a different subset) does not reload 85 names of minute history.

    python research/sweep_events/plot_ask_signals.py                 # 10-minute hold, every trade
    python research/sweep_events/plot_ask_signals.py --hold 15
    python research/sweep_events/plot_ask_signals.py --ticker MU --since 2026-09-01
"""
from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ProcessPoolExecutor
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

from backtest.data import load_bars        # noqa: E402

OUT = ROOT / "out" / "sweep_events" / "ask_signals"
FILLS = ROOT / "data" / "sweep_events" / "ask_portfolio.parquet"
WINDOWS = ROOT / "data" / "sweep_events" / "ask_signal_windows.parquet"
PRE, POST = 30, 30                       # minutes drawn before the print and after the exit
SURF, INK, INK2, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#b8b7b0"
BLUE, RED, TEAL = "#2a78d6", "#e34948", "#1f8a70"

plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": MUTED, "axes.labelcolor": INK2, "text.color": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
    "axes.spines.right": False, "font.size": 9.5, "axes.grid": True,
    "grid.color": MUTED, "grid.alpha": 0.3, "grid.linewidth": 0.6, "figure.dpi": 130,
})


def load_fills(hold: int) -> pd.DataFrame:
    f = pd.read_parquet(FILLS)
    f = f[(f.taken == True) & (f.hold == hold)].copy()                  # noqa: E712
    for c in ("ts", "entry_ts", "exit_ts", "session"):
        f[c] = pd.to_datetime(f[c])
    f["ts"] = f["ts"].dt.tz_convert("America/New_York").dt.tz_localize(None)
    f = f.sort_values("entry_ts").reset_index(drop=True)
    f["trade_id"] = f.index
    return f


def _windows_for_symbol(args):
    """Worker: read one symbol's cached minute bars, return the windows its trades need."""
    sym, trades, start, end = args
    bars = load_bars([sym], start, end, timeframe="1Min", adjustment="raw",
                     session="regular").frame
    if not len(bars):
        return []
    c = bars.droplevel("symbol").sort_index()
    c.index = c.index.tz_convert("America/New_York").tz_localize(None)
    c = c[~c.index.duplicated()]
    out = []
    for tid, ts, exit_ts in trades:
        day = ts.normalize()
        w = c[(c.index >= ts - pd.Timedelta(minutes=PRE)) & (c.index <= exit_ts + pd.Timedelta(minutes=POST))
              & (c.index >= day) & (c.index < day + pd.Timedelta(days=1))]
        if len(w):
            out.append(pd.DataFrame({"trade_id": tid, "ts": w.index, "close": w["close"].values,
                                     "volume": w["volume"].values}))
    return out


def build_windows(f: pd.DataFrame) -> pd.DataFrame:
    start = (f.ts.min() - pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    end = (f.ts.max() + pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    jobs = [(sym, [(t.trade_id, t.ts, t.exit_ts) for t in g.itertuples()], start, end)
            for sym, g in f.groupby("ticker")]
    frames = []
    workers = max(2, min(8, (os.cpu_count() or 4) - 1))
    print(f"reading {len(jobs)} symbols with {workers} workers", flush=True)
    with ProcessPoolExecutor(workers) as ex:
        for i, res in enumerate(ex.map(_windows_for_symbol, jobs), 1):
            frames.extend(res)
            if i % 10 == 0 or i == len(jobs):
                print(f"  {i}/{len(jobs)} symbols", flush=True)
    w = pd.concat(frames, ignore_index=True)
    w.to_parquet(WINDOWS, index=False)
    return w


def one(t, w: pd.DataFrame, out_dir: Path) -> Path:
    good = t.pnl > 0
    colour = TEAL if good else RED
    fig, (ax, av) = plt.subplots(2, 1, figsize=(8.2, 4.6), sharex=True,
                                 gridspec_kw={"height_ratios": [4, 1], "hspace": 0.05})
    ax.plot(w.ts, w.close, color=INK2, lw=1.3, zorder=3)
    held = w[(w.ts >= t.entry_ts) & (w.ts <= t.exit_ts)]
    ax.plot(held.ts, held.close, color=colour, lw=2.6, zorder=4)
    ax.axhline(t.entry_px, color=MUTED, lw=1, ls=(0, (4, 3)), zorder=2)
    ax.axvline(t.ts, color=BLUE, lw=1, ls=(0, (2, 2)), zorder=2)
    ax.annotate("print", (t.ts, w.close.max()), xytext=(3, -2), textcoords="offset points",
                color=BLUE, fontsize=8, va="top")
    ax.plot([t.entry_ts], [t.entry_px], marker="^" if t.direction == "BULL" else "v", ms=11,
            color=BLUE, markeredgecolor=SURF, markeredgewidth=1.5, zorder=6)
    ax.plot([t.exit_ts], [t.exit_px], marker="s", ms=9, color=colour,
            markeredgecolor=SURF, markeredgewidth=1.5, zorder=6)
    ax.annotate(f"in {t.entry_px:,.2f}", (t.entry_ts, t.entry_px), xytext=(-6, -14 if t.direction == "BULL" else 10),
                textcoords="offset points", color=BLUE, fontsize=8.5, ha="right")
    ax.annotate(f"out {t.exit_px:,.2f}  {t.ret:+.2f}%", (t.exit_ts, t.exit_px), xytext=(8, 0),
                textcoords="offset points", color=colour, fontsize=8.5, va="center", fontweight="bold")
    side = "long" if t.direction == "BULL" else "short"
    ax.set_title(f"{t.ticker}  {t.ts:%a %d %b %Y %H:%M:%S} ET  ·  bought {t.right} {t.dte:.0f}dte at the ask"
                 f"  ·  {side} {t.qty:.0f} sh  ·  {t.held_min:.0f} min  ·  P&L {t.pnl:+,.0f}",
                 loc="left", color=colour, fontsize=9.5)
    ax.set_ylabel("price, $ (1-min close)")
    av.bar(w.ts, w.volume, width=pd.Timedelta(minutes=1) * 0.8, color=MUTED, zorder=2)
    av.bar(held.ts, held.volume, width=pd.Timedelta(minutes=1) * 0.8, color=colour, alpha=0.8, zorder=3)
    av.set_ylabel("vol", fontsize=8)
    av.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1e3:.0f}k"))
    av.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    av.xaxis.set_major_locator(mdates.MinuteLocator(byminute=range(0, 60, 10)))
    av.grid(axis="y", visible=False)
    fig.align_ylabels()
    fig.subplots_adjust(left=0.09, right=0.97, top=0.9, bottom=0.1)
    name = f"{t.ts:%Y-%m-%d_%H%M}_{t.ticker}_{side}_{t.pnl:+.0f}.png"
    fig.savefig(out_dir / name)
    plt.close(fig)
    return out_dir / name


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hold", type=int, default=10)
    ap.add_argument("--ticker")
    ap.add_argument("--since")
    ap.add_argument("--rebuild", action="store_true", help="re-read the minute bars instead of the window cache")
    a = ap.parse_args()
    f = load_fills(a.hold)
    print(f"{len(f)} positions at a {a.hold}-minute hold")
    if WINDOWS.is_file() and not a.rebuild:
        w = pd.read_parquet(WINDOWS)
        have = set(w.trade_id)
        if not set(f.trade_id) <= have:
            w = build_windows(f)
    else:
        w = build_windows(f)
    sub = f
    if a.ticker:
        sub = sub[sub.ticker == a.ticker.upper()]
    if a.since:
        sub = sub[sub.ts >= pd.Timestamp(a.since)]
    out_dir = OUT / f"{a.hold}m"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, t in enumerate(sub.itertuples(), 1):
        ww = w[w.trade_id == t.trade_id].sort_values("ts")
        if len(ww) < 5:
            continue
        p = one(t, ww, out_dir)
        rows.append(dict(file=p.name, ts=t.ts, ticker=t.ticker, side="long" if t.direction == "BULL" else "short",
                         right=t.right, dte=round(t.dte, 1), qty=t.qty, entry=t.entry_px, exit=t.exit_px,
                         held_min=t.held_min, ret_pct=round(t.ret, 3), pnl=round(t.pnl, 2)))
        if i % 100 == 0:
            print(f"  {i}/{len(sub)} drawn", flush=True)
    idx = pd.DataFrame(rows)
    idx.to_csv(out_dir / "index.csv", index=False)
    print(f"{len(idx)} charts -> {out_dir}  ·  index -> {out_dir / 'index.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
