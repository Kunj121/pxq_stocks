"""Minute-by-minute P&L after an alert that LIFTED THE ASK, dte < 14, single leg.

The 15-min grid in `ALERT_BURSTS.md` could not see a move that lives in the first
few minutes, and said so. This is that test, on 1-minute bars.

Population: the live alerter's screen (badge at $1M, |delta| 0.30-0.70, dte <= 60,
OI >= 2, no funds, no SNDK) further cut to

    tradeSideCode == ASK      the aggressor lifted the offer
    dte < 14                  the short-dated end, where a minute matters
    single leg                no MULTI_*_COB / TIED_* — one leg of a spread is
                              not a directional bet, and its side describes the
                              leg rather than the position

Direction is right x side, as everywhere here: a bought call is BULL and a bought
put is BEAR, so the trade is long the stock on the first and short on the second.
Both are reported, and so is the call-only version for anyone who reads "lifted
the ask" as unconditionally bullish.

Entry is the close of the minute bar AFTER the print's own minute: the alert
reaches the phone a median 34s behind the print (`ALERT_RECEIPT.md`), so filling
inside the print's minute is not a trade anyone had. `--lag 0` prices the
impossible version for comparison.

    python research/sweep_events/ask_minutes.py
    python research/sweep_events/ask_minutes.py --lag 0 --side ASK ABOVE_ASK

Outputs: data/sweep_events/ask_minutes.parquet, out/sweep_events/ask_minutes.txt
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

import alert_bursts as AB                  # noqa: E402
from backtest.data import load_bars        # noqa: E402

OUT_DIR = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "ask_minutes.parquet"
MINUTES = (1, 3, 5, 10, 30, 60)
#: Minute bars are cached raw (`sip_raw`), which is what the archive holds. Every
#: horizon here is inside one session, so a split between sessions cannot touch a
#: return and the raw cache is the right one to hit.
ADJUST = "raw"
NOTIONAL, ROUND_TRIP_BPS = 10_000, 5.0
MIN_CONTROL = 20
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


def population(sides, dte_max) -> pd.DataFrame:
    al = AB.alerts()
    hit = al[al.tradeSideCode.isin(sides) & (al.dte < dte_max) & ~al.multi_leg].copy()
    hit["week"] = hit.ticker + ":" + hit.session.dt.to_period("W").astype(str)
    return hit.reset_index(drop=True)


def minute_frames(tickers, start, end, chunk: int = 8, ohlc: bool = False) -> dict:
    """Per-ticker 1-min closes (or the full OHLC frame with `ohlc=True`), naive ET."""
    out = {}
    tickers = sorted(tickers)
    for i in range(0, len(tickers), chunk):
        batch = tickers[i:i + chunk]
        bars = load_bars(batch, start, end, timeframe="1Min",
                         adjustment=ADJUST, session="regular").frame
        for sym, g in bars.groupby(level="symbol"):
            c = g.droplevel("symbol").sort_index()
            c = c if ohlc else c["close"]
            c.index = c.index.tz_convert("America/New_York").tz_localize(None)
            out[sym] = c[~c.index.duplicated()]
        say(f"  1-min bars {min(i + chunk, len(tickers))}/{len(tickers)}")
    return out


def forward_tables(c: pd.Series) -> dict:
    """Forward % move at each horizon, with the clock-minute totals for a placebo.

    Bounded by the session: a +60m horizon on the 15:30 bar is missing, not the
    next morning. The placebo is the same minute-of-day on the name's other
    sessions, with the signal's own session taken back out of the totals.
    """
    day = c.index.normalize()
    clock = pd.Index(c.index.time, name="clock")
    same = pd.Series(day, index=c.index)
    out = {}
    for m in MINUTES:
        fwd = (c.shift(-m) / c - 1.0).where(same.shift(-m) == same)
        g = fwd.groupby(clock)
        out[m] = (fwd, g.sum(), g.count())
    return out


def score(pop: pd.DataFrame, bars: dict, lag: int) -> pd.DataFrame:
    tabs = {k: forward_tables(v) for k, v in bars.items()}
    rows = []
    for t in pop.itertuples():
        c = bars.get(t.ticker)
        if c is None:
            continue
        sgn = 1 if t.direction == "BULL" else -1
        day = pd.Timestamp(t.session).normalize()
        entry_bar = pd.Timestamp(t.ts).tz_localize(None).floor("min") + pd.Timedelta(minutes=lag)
        if entry_bar not in c.index or entry_bar.normalize() != day:
            continue
        row = dict(ticker=t.ticker, session=day, ts=t.ts, entry_bar=entry_bar, week=t.week,
                   direction=t.direction, right=t.contractType, side=t.tradeSideCode,
                   trade_type=t.tradeType, dte=float(t.dte), premium=float(t.premium),
                   entry_px=float(c.loc[entry_bar]), vendor_spot=float(t.stockPrice),
                   minute=entry_bar.hour * 60 + entry_bar.minute)
        for m in MINUTES:
            fwd, sums, counts = tabs[t.ticker][m]
            own = fwd.get(entry_bar, np.nan)
            if pd.isna(own):
                continue
            row[f"m{m}"] = sgn * float(own) * 100
            n_ctl = int(counts.get(entry_bar.time(), 0)) - 1
            if n_ctl >= MIN_CONTROL:
                ctl = (float(sums[entry_bar.time()]) - float(own)) / n_ctl
                row[f"m{m}_vs"] = row[f"m{m}"] - sgn * ctl * 100
        rows.append(row)
    return pd.DataFrame(rows)


def table(d: pd.DataFrame, label: str, vs=False, costs=True):
    say(f"\n  {label}  (n={len(d)}, {d.week.nunique()} ticker-weeks, {d.ticker.nunique()} names)")
    say(f"  {'hold':>6}{'n':>6}{'clus':>6}{'mean %':>9}{'sd':>7}{'win':>6}"
        f"{'net $/trd':>11}{'total $':>10}{'95% CI':>22}")
    for m in MINUTES:
        col = f"m{m}_vs" if vs else f"m{m}"
        if col not in d:
            continue
        v = d[col].dropna()
        if len(v) < 5:
            continue
        s = AB.cluster_stats(d[col].values, d.week.values)
        g = (v - (ROUND_TRIP_BPS / 100 if costs else 0)) / 100 * NOTIONAL
        star = " *" if (s["lo"] > 0 or s["hi"] < 0) else ""
        say(f"  {m:>5}m{s['n']:>6}{s['clusters']:>6}{s['mean']:>+9.3f}{s['sd']:>7.2f}"
            f"{s['pos']:>6.0%}{g.mean():>+11,.0f}{g.sum():>+10,.0f}   [{s['lo']:+.3f}, {s['hi']:+.3f}]{star}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lag", type=int, default=1,
                    help="minutes after the print's own bar to enter (default 1, the delivery lag)")
    ap.add_argument("--side", nargs="+", default=["ASK"], help="aggressor sides to keep")
    ap.add_argument("--dte-max", type=float, default=14.0)
    a = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    STORE.parent.mkdir(parents=True, exist_ok=True)

    pop = population(tuple(a.side), a.dte_max)
    say(f"{' + '.join(a.side)} · dte < {a.dte_max:g} · single leg: {len(pop):,} alerts, "
        f"{pop.ticker.nunique()} names, {pop.session.min():%Y-%m-%d} .. {pop.session.max():%Y-%m-%d}")
    say(f"  direction {pop.direction.value_counts().to_dict()} · "
        f"types {pop.tradeType.value_counts().to_dict()}")

    # Minute bars exist for the archived cohort from 2025-02 on; names outside it are
    # fetched. Anything with no bar on its session simply drops, and the count is
    # reported rather than hidden.
    names = sorted(set(pop.ticker))
    start = max(pop.session.min(), pd.Timestamp("2025-02-01")).strftime("%Y-%m-%d")
    end = pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d")
    say(f"\nbars: 1-min {ADJUST}, {len(names)} names, {start} .. {end}")
    bars = minute_frames(names, start, end)

    df = score(pop, bars, a.lag)
    df["lag"] = a.lag
    df.to_parquet(STORE, index=False)
    say(f"\nscored {len(df):,} of {len(pop):,} alerts "
        f"({len(pop) - len(df)} dropped: no minute bar on the session) -> {STORE}")

    say(f"\n=== 1. Entry {a.lag} minute(s) after the print · signed by direction "
        f"(bought call long, bought put short) ===")
    say(f"  Net $ is {NOTIONAL:,} a trade less a {ROUND_TRIP_BPS:.0f}bp round trip.")
    table(df, "all")
    say("\n  against the same-name, same-minute-of-day placebo:")
    table(df, "all, vs placebo", vs=True, costs=False)

    say("\n=== 2. Calls and puts apart ===")
    for right in ("CALL", "PUT"):
        table(df[df.right == right], f"bought {right}S")

    say("\n=== 3. Long the stock on every ASK print, calls and puts alike ===")
    say("  (the reading where 'lifted the ask' is bullish whatever was bought)")
    naive = df.copy()
    for m in MINUTES:
        if f"m{m}" in naive:
            naive[f"m{m}"] = np.where(naive.right == "PUT", -naive[f"m{m}"], naive[f"m{m}"])
    table(naive, "always long")

    say("\n=== 4. Cuts on the signed version ===")
    table(df[df.premium >= 2_000_000], "premium >= $2M")
    table(df[df.dte < 5], "dte < 5")
    table(df[df.minute < 11 * 60], "before 11:00 ET")
    table(df[df.minute >= 14 * 60], "after 14:00 ET")
    top = df.ticker.value_counts().head(4).index
    for tk in top:
        table(df[df.ticker == tk], tk)

    say("\n=== 5. Per-name, 5-minute hold ===")
    g = (df.groupby("ticker").agg(n=("m5", "count"), mean=("m5", "mean"),
                                  win=("m5", lambda x: (x > 0).mean()))
         .sort_values("n", ascending=False).head(15))
    say(g.to_string(float_format=lambda x: f"{x:+.3f}"))

    (OUT_DIR / "ask_minutes.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT_DIR / 'ask_minutes.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
