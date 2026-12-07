"""Portfolio backtest: 100 shares on every ASK alert, out after a fixed hold.

The spec being priced, as asked: $100,000 to start, zero commission, zero
slippage, **100 shares** a signal, flat again 10-15 minutes later. Fills are the
close of the minute bar after the print's own minute, because the alert arrives a
median 34s behind the print.

Direction is right x side: a bought call is long 100 shares, a bought put is
short 100. Shorting needs a margin account; buying power is charged at 100% of
notional either way, which is stricter than Reg T and keeps the two sides
comparable.

Capital is the binding constraint, not the signal. 100 shares of MU is a $91k
median position against a $100k book - one signal is the whole portfolio, and
after 2026Q3 it does not fit at all. `--notional` prices the same signals at a
fixed dollar size instead, which separates "does the edge exist" from "does 100
shares fit".

    python research/sweep_events/ask_portfolio.py
    python research/sweep_events/ask_portfolio.py --hold 10 --dte-max 5
    python research/sweep_events/ask_portfolio.py --notional 10000

Outputs: data/sweep_events/ask_portfolio.parquet (per fill),
out/sweep_events/ask_portfolio.txt
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "quantdata")]

import ask_minutes as AM                   # noqa: E402
import alert_bursts as AB                  # noqa: E402

OUT_DIR = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "ask_portfolio.parquet"
CAPITAL = 100_000.0
SHARES = 100
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


def simulate(pop: pd.DataFrame, bars: dict, hold: int, lag: int,
             capital: float, shares: int | None, notional: float | None,
             one_per_name: bool = True) -> tuple[pd.DataFrame, list]:
    """Walk the alerts in time order against a cash book.

    A signal is taken only if the book can fund it at the moment it fires; there
    is no borrowing and no queueing, so a skipped signal is simply gone. That is
    the honest version of a fixed-size rule on a fixed book — the alternative,
    sizing down to whatever is left, is a different strategy.
    """
    cash = capital
    open_pos: list[dict] = []          # live positions, each with its exit time
    fills, curve = [], []
    events = []
    for t in pop.sort_values("ts").itertuples():
        events.append((pd.Timestamp(t.ts).tz_localize(None), "signal", t))
    i = 0
    events.sort(key=lambda e: e[0])
    for when, _, t in events:
        # close anything whose hold has elapsed before this signal is considered
        for p in [p for p in open_pos if p["exit_ts"] <= when]:
            cash += p["exit_value"]
            open_pos.remove(p)
        c = bars.get(t.ticker)
        if c is None:
            continue
        entry_bar = when.floor("min") + pd.Timedelta(minutes=lag)
        exit_bar = entry_bar + pd.Timedelta(minutes=hold)
        day = pd.Timestamp(t.session).normalize()
        if entry_bar not in c.index or entry_bar.normalize() != day:
            fills.append(dict(ts=t.ts, ticker=t.ticker, taken=False, why="no bar"))
            continue
        sess = c[(c.index >= entry_bar) & (c.index < day + pd.Timedelta(days=1))]
        # If the hold runs past 16:00 the position is closed on the session's
        # last bar rather than carried: this is a day trade by construction.
        after = sess[sess.index >= exit_bar]
        exit_px = float(after.iloc[0]) if len(after) else float(sess.iloc[-1])
        held = (after.index[0] if len(after) else sess.index[-1]) - entry_bar
        entry_px = float(c.loc[entry_bar])
        qty = shares if shares is not None else max(int(notional // entry_px), 1)
        gross = qty * entry_px
        if any(p["ticker"] == t.ticker for p in open_pos) and one_per_name:
            fills.append(dict(ts=t.ts, ticker=t.ticker, taken=False, why="already in it"))
            continue
        if gross > cash:
            fills.append(dict(ts=t.ts, ticker=t.ticker, taken=False, why="no capital",
                              needed=gross, cash=cash))
            continue
        sgn = 1 if t.direction == "BULL" else -1
        pnl = sgn * qty * (exit_px - entry_px)
        cash -= gross
        open_pos.append(dict(ticker=t.ticker, exit_ts=entry_bar + held,
                             exit_value=gross + pnl))
        fills.append(dict(ts=t.ts, session=day, ticker=t.ticker, taken=True,
                          direction=t.direction, right=t.contractType, dte=float(t.dte),
                          qty=qty, entry_ts=entry_bar, exit_ts=entry_bar + held,
                          held_min=held / pd.Timedelta(minutes=1),
                          entry_px=entry_px, exit_px=exit_px, gross=gross, pnl=pnl,
                          ret=sgn * (exit_px / entry_px - 1) * 100,
                          week=t.week))
        curve.append(dict(ts=entry_bar + held, equity=cash + sum(p["exit_value"] for p in open_pos)))
        i += 1
    for p in open_pos:
        cash += p["exit_value"]
    return pd.DataFrame(fills), pd.DataFrame(curve)


def summarise(fills: pd.DataFrame, curve: pd.DataFrame, capital: float, label: str):
    took = fills[fills.taken == True]                                    # noqa: E712
    miss = fills[fills.taken != True]                                    # noqa: E712
    if not len(took):
        say(f"\n  {label}: no fills")
        return
    pnl = took.pnl.sum()
    eq = curve.sort_values("ts").assign(cum=lambda d: d.equity)
    daily = took.groupby("session").pnl.sum()
    equity = capital + daily.cumsum()
    dd = (equity - equity.cummax()).min()
    sharpe = (daily.mean() / daily.std() * np.sqrt(252)) if daily.std() else np.nan
    s = AB.cluster_stats(took.ret.values, took.week.values)
    say(f"\n  {label}")
    say(f"    signals offered       {len(fills):>8,}")
    say(f"    taken                 {len(took):>8,}   ({len(took) / len(fills):.0%})")
    for why, n in miss.why.value_counts().items():
        say(f"      skipped, {why:<12}{n:>8,}")
    say(f"    final equity          {capital + pnl:>11,.0f}   from {capital:,.0f}")
    say(f"    total P&L             {pnl:>+11,.0f}   ({pnl / capital:+.2%} on the book)")
    say(f"    per trade             {took.pnl.mean():>+11,.2f}   median {took.pnl.median():+,.2f}")
    say(f"    mean return           {s['mean']:>+11.4f}%  95% CI [{s['lo']:+.4f}, {s['hi']:+.4f}]")
    say(f"    win rate              {(took.pnl > 0).mean():>11.1%}")
    say(f"    best / worst          {took.pnl.max():>+11,.0f} / {took.pnl.min():+,.0f}")
    say(f"    median position       {took.gross.median():>11,.0f}   "
        f"({took.gross.median() / capital:.0%} of the book)")
    say(f"    median hold           {took.held_min.median():>11.0f} min")
    say(f"    trading days          {len(daily):>11,}   max drawdown {dd:+,.0f}")
    say(f"    Sharpe (daily P&L)    {sharpe:>11.2f}")
    top = took.groupby("ticker").pnl.agg(["sum", "size"]).sort_values("sum")
    say(f"    worst names: " + ", ".join(f"{t} {r['sum']:+,.0f} ({r['size']:.0f})"
                                         for t, r in top.head(3).iterrows()))
    say(f"    best names:  " + ", ".join(f"{t} {r['sum']:+,.0f} ({r['size']:.0f})"
                                         for t, r in top.tail(3).iloc[::-1].iterrows()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hold", type=int, nargs="+", default=[10, 15], help="minutes held")
    ap.add_argument("--lag", type=int, default=1)
    ap.add_argument("--capital", type=float, default=CAPITAL)
    ap.add_argument("--shares", type=int, default=SHARES)
    ap.add_argument("--notional", type=float, default=None,
                    help="fixed dollars a trade instead of a fixed share count")
    ap.add_argument("--dte-max", type=float, default=14.0)
    ap.add_argument("--side", nargs="+", default=["ASK"])
    a = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    pop = AM.population(tuple(a.side), a.dte_max)
    say(f"{' + '.join(a.side)} · dte < {a.dte_max:g} · single leg: {len(pop):,} alerts, "
        f"{pop.ticker.nunique()} names, {pop.session.min():%Y-%m-%d} .. {pop.session.max():%Y-%m-%d}")
    names = sorted(set(pop.ticker))
    start = max(pop.session.min(), pd.Timestamp("2025-02-01")).strftime("%Y-%m-%d")
    end = pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d")
    bars = AM.minute_frames(names, start, end)

    size = f"{a.shares} shares" if a.notional is None else f"${a.notional:,.0f} a trade"
    say(f"\nbook ${a.capital:,.0f} · {size} · entry = close of the bar {a.lag} min after the print"
        f" · zero commission, zero slippage")

    out = []
    for hold in a.hold:
        fills, curve = simulate(pop, bars, hold, a.lag, a.capital,
                                a.shares if a.notional is None else None, a.notional)
        summarise(fills, curve, a.capital, f"hold {hold} min")
        fills["hold"] = hold
        out.append(fills)
        took = fills[fills.taken == True]                                # noqa: E712
        if hold == a.hold[0]:
            say(f"\n    by dte bucket, {hold} min hold:")
            took = took.copy()
            took["bucket"] = pd.cut(took.dte, [0, 1, 2, 5, 14],
                                    labels=["0dte", "1dte", "2-4", "5-13"], right=False)
            g = took.groupby("bucket", observed=True).agg(
                n=("pnl", "size"), total=("pnl", "sum"), per_trade=("pnl", "mean"),
                win=("pnl", lambda x: (x > 0).mean()), ret=("ret", "mean"))
            say("    " + g.to_string(float_format=lambda x: f"{x:,.2f}").replace("\n", "\n    "))
    pd.concat(out, ignore_index=True).to_parquet(STORE, index=False)
    say(f"\nfills -> {STORE}")
    (OUT_DIR / "ask_portfolio.txt").write_text("\n".join(_report))
    say(f"report -> {OUT_DIR / 'ask_portfolio.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
