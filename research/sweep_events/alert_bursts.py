"""Do consecutive alerts on the same name mean more than a single one?

The observation this answers: on 2026-10-07 the live watcher posted MU calls in
three *pairs* - 10:39, 12:11, 12:43, each pair two strikes of one order, all
bought, all AUTO - and MU closed +6.9% on the session. The question is whether
the pair carries information the single print does not, measured in the
underlying and in percent.

Population is the one the deployed watcher screens: the vendor `isGoldenSweep`
badge at a $1M floor, |delta| 0.30-0.70, dte <= 60, open interest >= 2, no
funds, no SNDK (`data/badge_flow/`, cached by `fetch_badge_flow.py`). This is
NOT the ISO population of `fetch_flow.py`; see `UNDERLYING_DRIFT.md` for the
per-print ISO result, which is a null.

A *burst* is k >= 2 alerts on one ticker, one session, in the SAME direction,
each within `--window` seconds of the one before. The signal time is the second
alert's print time - the first moment you could know it was a double. Window 0
is the case actually observed: one order printing several strikes on the same
timestamp.

Statistics, all signed by the burst's direction and all in percent:

    intraday    entry = close of the 15-min bar the signal landed in, exit = the
                session's last 15-min close
    d1, d5      split-adjusted daily closes from the signal session's close
    placebo     the same move on other sessions of the same name - same clock
                time for the intraday leg, random sessions for the daily legs

Inference clusters by ticker-week; CIs are a 2,000-draw cluster bootstrap.

    python research/sweep_events/alert_bursts.py
    python research/sweep_events/alert_bursts.py --window 300

Outputs: data/sweep_events/alert_bursts.parquet, out/sweep_events/alert_bursts.txt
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

import sweep_alerts as SA                  # noqa: E402
from backtest.data import load_bars        # noqa: E402

CACHE = ROOT / "data" / "badge_flow"
OUT_DIR = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "alert_bursts.parquet"

#: The deployed unit's flags, so what this scores is what fired.
SCREEN = dict(premium_floor=1_000_000, dte_band=(0.0, 60.0), min_oi=2,
              exclude_tickers=("SNDK",))
#: Multi-leg prints are one leg of a spread, so a "pair" of them is a spread
#: being put on, not conviction. Kept out of the headline, reported separately.
MULTI_PREFIXES = ("MULTI", "TIED")
HORIZONS = (1, 5)
#: Intraday horizons in 15-min bars: the next bar, half an hour, an hour. Any
#: follow-on from a burst that is going to be tradeable lives here rather than
#: at the close, and the close hides it by averaging an hour of drift into five.
BARS = {1: "+15m", 2: "+30m", 4: "+60m"}
N_CONTROL = 5
SEED = 11
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


# --------------------------------------------------------------------- alerts
def alerts() -> pd.DataFrame:
    """Every print the live screen would have alerted on, over the whole cache."""
    frames = []
    for path in sorted(CACHE.glob("*.parquet")):
        flow = pd.read_parquet(path)
        if not len(flow):
            continue
        hits = SA.screen(SA.prepare(flow), **SCREEN)
        if len(hits):
            frames.append(hits)
    out = pd.concat(frames, ignore_index=True)
    out["ts"] = pd.to_datetime(out["ts"], utc=True).dt.tz_convert("America/New_York")
    out["session"] = pd.to_datetime(out["session"]).dt.normalize()
    out["multi_leg"] = out["tradeType"].fillna("").str.startswith(MULTI_PREFIXES)
    return out.sort_values("ts").reset_index(drop=True)


def bursts(al: pd.DataFrame, window: float) -> pd.DataFrame:
    """Chain same-ticker, same-direction, same-session alerts <= `window` seconds apart.

    Chained rather than windowed from the first print: three alerts five minutes
    apart are one burst at window 300, which is how they read on the phone.
    """
    rows = []
    for (session, ticker, dirn), g in al.groupby(["session", "ticker", "direction"], sort=False):
        g = g.sort_values("ts")
        gap = g["ts"].diff().dt.total_seconds().fillna(np.inf)
        gid = (gap > window).cumsum()
        for _, b in g.groupby(gid):
            rows.append(dict(
                session=pd.Timestamp(session), ticker=ticker, direction=dirn, n=len(b),
                first_ts=b["ts"].iloc[0],
                # The second print is when a double becomes knowable. A single
                # keeps its own print time, so both are scored from the moment
                # the alert existed.
                signal_ts=b["ts"].iloc[min(1, len(b) - 1)],
                premium=float(b["premium"].sum()),
                spot=float(b["stockPrice"].iloc[min(1, len(b) - 1)]),
                multi_leg=bool(b["multi_leg"].any()),
                trade_types=",".join(sorted(set(b["tradeType"].fillna("?")))),
                strikes=",".join(f"{s:g}" for s in sorted(set(b["strikePrice"]))),
                expiries=",".join(sorted(set(b["expirationDate"].astype(str)))),
                right=",".join(sorted(set(b["contractType"]))),
            ))
    out = pd.DataFrame(rows)
    out["week"] = out["ticker"] + ":" + out["session"].dt.to_period("W").astype(str)
    return out.sort_values("signal_ts").reset_index(drop=True)


# -------------------------------------------------------------------- scoring
def intraday_frames(tickers, start, end, chunk: int = 20) -> dict:
    """15-min regular-session OHLC per ticker, indexed by naive ET.

    The full bar, not just the close: the exit grid in `day_trade` needs highs
    and lows to know whether a stop or a target was touched.

    Fetched in chunks so the on-disk cache fills as it goes: one request for
    hundreds of names across two years is a single long page chain that writes
    nothing until it finishes, and a restart then starts over.
    """
    tickers = sorted(tickers)
    out = {}
    for i in range(0, len(tickers), chunk):
        batch = tickers[i:i + chunk]
        bars = load_bars(batch, start, end, timeframe="15Min",
                         adjustment="split", session="regular").frame
        for sym, g in bars.groupby(level="symbol"):
            f = g.droplevel("symbol").sort_index()
            f.index = f.index.tz_convert("America/New_York").tz_localize(None)
            out[sym] = f
        print(f"  15-min bars {min(i + chunk, len(tickers))}/{len(tickers)}", flush=True)
    return out


def intraday_tables(c: pd.Series) -> dict:
    """Forward moves from each bar, with the clock-time totals the placebo reads.

    One entry per horizon in `BARS` plus `"close"`. Every move is bounded by the
    session: a +60m horizon on the 15:30 bar is not the next morning, it is
    missing. The placebo for an intraday signal is the same bar-of-day on the
    name's other sessions, so each horizon carries the sum and count over
    sessions and a burst subtracts its own observation out of them.
    """
    day = c.index.normalize()
    clock = pd.Index(c.index.time, name="clock")
    out = {}
    last = c.groupby(day).transform("last")
    moves = {"close": last / c - 1.0}
    for k in BARS:
        fwd = c.shift(-k) / c - 1.0
        # shift(-k) crosses into the next session at the end of the day
        moves[k] = fwd.where(pd.Series(day, index=c.index).shift(-k) == day)
    for key, m in moves.items():
        g = m.groupby(clock)
        out[key] = (m, g.sum(), g.count())
    return out


def daily_frames(tickers, start, end) -> dict:
    """Split-adjusted daily closes plus the trailing 20-session sigma, per ticker.

    Split-adjusted, not dividend-adjusted: the print's spot is raw, and a
    dividend-adjusted close sits below it and manufactures a same-day move
    (`UNDERLYING_DRIFT.md` §2).
    """
    bars = load_bars(sorted(tickers), start, end, timeframe="1Day", adjustment="split").frame
    out = {}
    for sym, g in bars.groupby(level="symbol"):
        c = g.droplevel("symbol")["close"].sort_index()
        c.index = c.index.tz_convert("America/New_York").tz_localize(None).normalize()
        f = pd.DataFrame({"close": c})
        f["sig20"] = np.log(c).diff().rolling(20).std().shift(1)
        out[sym] = f
    return out


def score(bs: pd.DataFrame, intra: dict, daily: dict, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    tod = {k: intraday_tables(v["close"]) for k, v in intra.items()}
    rows = []
    for t in bs.itertuples():
        sgn = 1 if t.direction == "BULL" else -1
        row = {c: getattr(t, c) for c in
               ("session", "ticker", "direction", "n", "premium", "spot", "burst_name",
                "multi_leg", "trade_types", "strikes", "right", "week", "signal_ts", "first_ts")}
        c = intra.get(t.ticker)
        day = pd.Timestamp(t.session).normalize()
        if c is not None:
            naive = pd.Timestamp(t.signal_ts).tz_localize(None)
            bar = naive.floor("15min")
            tb = tod[t.ticker]
            if bar in c.index:
                row["entry_px"] = float(c["close"].loc[bar])
                for key, name in (("close", "pct_intraday"), *((k, f"pct_b{k}") for k in BARS)):
                    m, sums, counts = tb[key]
                    own = m.get(bar, np.nan)
                    if pd.isna(own):
                        continue
                    row[name] = sgn * float(own) * 100
                    n_ctl = int(counts.get(bar.time(), 0)) - 1
                    if n_ctl >= 20:
                        mean_ctl = (float(sums[bar.time()]) - float(own)) / n_ctl
                        row[f"{name}_ctl"] = sgn * mean_ctl * 100
                        row[f"{name}_vs"] = row[name] - row[f"{name}_ctl"]
        f = daily.get(t.ticker)
        if f is not None and day in f.index:
            pos = int(f.index.get_loc(day))
            cl, sig = f["close"].values, f["sig20"].values
            row["sig20"] = float(sig[pos]) if not np.isnan(sig[pos]) else np.nan
            # the prior close -> signal spot leg: how much of the day was already
            # in the price when the alert landed. A signal that fires into a move
            # it did not cause is a chase, not a call.
            row["pct_before"] = sgn * (t.spot / cl[pos - 1] - 1) * 100 if pos else np.nan
            valid = np.flatnonzero(~np.isnan(sig))
            valid = valid[(valid + max(HORIZONS) < len(cl)) & (valid != pos)]
            ctl = rng.choice(valid, min(N_CONTROL, len(valid)), replace=False) if len(valid) else []
            for h in HORIZONS:
                if pos + h < len(cl):
                    row[f"pct_d{h}"] = sgn * (cl[pos + h] / cl[pos] - 1) * 100
                    if len(ctl):
                        m = float(np.mean([sgn * (cl[p + h] / cl[p] - 1) * 100 for p in ctl]))
                        row[f"pct_d{h}_ctl"] = m
                        row[f"pct_d{h}_vs"] = row[f"pct_d{h}"] - m
        rows.append(row)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------- day trade
#: Take-profit / stop pairs in percent, plus the two unconditional holds. The
#: question an exit grid answers is not "which rule wins" — on 205 signals none
#: can — but whether the excursions are asymmetric enough for *any* rule to
#: have something to work with.
EXIT_RULES = ((None, None), (0.5, 0.5), (1.0, 1.0), (1.0, 0.5), (0.5, 1.0), (2.0, 1.0))


def session_path(t, intra: dict):
    """Bars from the signal bar to the session close, and the entry price."""
    c = intra.get(t.ticker)
    if c is None:
        return None, None
    day = pd.Timestamp(t.session).normalize()
    bar = pd.Timestamp(t.signal_ts).tz_localize(None).floor("15min")
    sess = c[(c.index >= bar) & (c.index < day + pd.Timedelta(days=1))]
    if len(sess) < 2:
        return None, None
    return sess, float(sess["close"].iloc[0])


def walk_exit(t, bars_frame, entry, tp, sl) -> float:
    """Bar-ordered exit, signed by direction.

    Within a bar that touches both levels the **stop** fills first. 15-min bars
    cannot order two touches inside one bar, and assuming the good fill would
    manufacture an edge out of the ambiguity.
    """
    sgn = 1 if t.direction == "BULL" else -1
    for _, row in bars_frame.iloc[1:].iterrows():
        up = sgn * ((row["high"] if sgn > 0 else row["low"]) / entry - 1) * 100
        dn = sgn * ((row["low"] if sgn > 0 else row["high"]) / entry - 1) * 100
        if sl is not None and dn <= -sl:
            return -sl
        if tp is not None and up >= tp:
            return tp
    return sgn * (float(bars_frame["close"].iloc[-1]) / entry - 1) * 100


def day_trade(bs: pd.DataFrame, intra: dict) -> pd.DataFrame:
    """Excursions and exit-rule outcomes for every burst, one row per burst."""
    rows = []
    for t in bs.itertuples():
        frame, entry = session_path(t, intra)
        if frame is None:
            continue
        sgn = 1 if t.direction == "BULL" else -1
        fwd = frame.iloc[1:]
        hi, lo = (fwd["high"].max(), fwd["low"].min()) if sgn > 0 else (fwd["low"].min(), fwd["high"].max())
        path = sgn * (fwd["close"] / entry - 1) * 100
        row = dict(ticker=t.ticker, week=t.week, signal_ts=t.signal_ts,
                   hour=pd.Timestamp(t.signal_ts).hour, bars_left=len(fwd),
                   mfe=sgn * (hi / entry - 1) * 100, mae=sgn * (lo / entry - 1) * 100,
                   # the ceiling on any rule that exits on a 15-min close, with
                   # perfect hindsight about which close to take
                   perfect=float(path.max()))
        for tp, sl in EXIT_RULES:
            row[_rule_name(tp, sl)] = walk_exit(t, frame, entry, tp, sl)
        rows.append(row)
    return pd.DataFrame(rows)


def _rule_name(tp, sl) -> str:
    if tp is None and sl is None:
        return "hold to close"
    return f"take +{tp:g} / stop -{sl:g}" if tp and sl else f"take +{tp:g}" if tp else f"stop -{sl:g}"


# ------------------------------------------------------------------ inference
def cluster_stats(x: np.ndarray, cl: np.ndarray, n_boot: int = 2000, seed: int = SEED) -> dict:
    ok = ~pd.isna(x)
    x, cl = np.asarray(x, float)[ok], np.asarray(cl)[ok]
    if len(x) < 5:
        return dict(n=len(x), clusters=0, mean=np.nan, sd=np.nan, lo=np.nan, hi=np.nan, t=np.nan, pos=np.nan)
    u, inv = np.unique(cl, return_inverse=True)
    sums, cnts = np.bincount(inv, weights=x), np.bincount(inv)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(u), size=(n_boot, len(u)))
    means = sums[pick].sum(1) / cnts[pick].sum(1)
    return dict(n=len(x), clusters=len(u), mean=x.mean(), sd=x.std(),
                lo=np.percentile(means, 2.5), hi=np.percentile(means, 97.5),
                t=x.mean() / means.std() if means.std() else np.nan, pos=(x > 0).mean())


COLS = tuple(x for k in BARS for x in (f"pct_b{k}", f"pct_b{k}_vs")) + \
       ("pct_intraday", "pct_intraday_vs", "pct_d1", "pct_d1_vs", "pct_d5", "pct_d5_vs")
LABEL = {**{f"pct_b{k}": f"signal -> {v}" for k, v in BARS.items()},
         **{f"pct_b{k}_vs": f"  {v}, vs placebo" for k, v in BARS.items()},
         "pct_intraday": "signal -> close", "pct_intraday_vs": "  to close, vs placebo",
         "pct_d1": "close -> +1 session", "pct_d1_vs": "  +1 session, vs placebo",
         "pct_d5": "close -> +5 sessions", "pct_d5_vs": "  +5 sessions, vs placebo",
         "pct_before": "prior close -> signal"}


#: One trade, equal size, charged a round trip. 5bp is generous for a liquid
#: single name at size but not free, and it is the number that decides whether a
#: +0.07% mean is a strategy or a rebate to the market maker.
NOTIONAL, ROUND_TRIP_BPS = 10_000, 5.0


def pnl(df: pd.DataFrame, label: str, cols) -> None:
    """What the leg would have paid at equal size, after costs."""
    say(f"\n  {label}  (n={len(df)})")
    say(f"  {'leg':<22}{'n':>5}{'mean %':>9}{'win':>6}{'total $':>11}{'$/trade':>9}"
        f"{'max DD $':>11}{'t':>7}")
    for col in cols:
        if col not in df:
            continue
        v = df[col].dropna()
        if len(v) < 5:
            continue
        g = (v - ROUND_TRIP_BPS / 100.0) / 100 * NOTIONAL
        cum = g.cumsum()
        say(f"  {LABEL.get(col, col):<22}{len(v):>5}{v.mean():>+9.3f}{(v > 0).mean():>6.0%}"
            f"{g.sum():>+11,.0f}{g.mean():>+9,.0f}{(cum - cum.cummax()).min():>11,.0f}"
            f"{g.mean() / g.std() * np.sqrt(len(g)):>+7.2f}")


def table(df: pd.DataFrame, label: str, cols=COLS):
    say(f"\n  {label}  (n={len(df)}, {df.week.nunique()} ticker-weeks, {df.ticker.nunique()} names)")
    say(f"  {'move, % favourable':<24}{'n':>5}{'clus':>6}{'mean %':>9}{'sd':>7}{'t':>7}{'95% CI':>22}{'>0':>6}")
    for col in cols:
        if col not in df:
            continue
        s = cluster_stats(df[col].values, df.week.values)
        if s["clusters"] == 0:
            continue
        star = " *" if (s["lo"] > 0 or s["hi"] < 0) else ""
        say(f"  {LABEL.get(col, col):<24}{s['n']:>5}{s['clusters']:>6}{s['mean']:>+9.3f}{s['sd']:>7.2f}"
            f"{s['t']:>+7.2f}   [{s['lo']:+.3f}, {s['hi']:+.3f}]{star}{s['pos']:>6.0%}")


WINDOWS = (0.0, 60.0, 300.0, 1800.0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", type=float, nargs="+", default=list(WINDOWS),
                    help="seconds between alerts to count as consecutive (0 = the same timestamp)")
    ap.add_argument("--primary", type=float, default=300.0,
                    help="the window the detail sections use (default 300s)")
    a = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    STORE.parent.mkdir(parents=True, exist_ok=True)

    al = alerts()
    say(f"badge-screen alerts: {len(al):,} over {al.session.nunique()} sessions "
        f"{al.session.min():%Y-%m-%d} .. {al.session.max():%Y-%m-%d} · {al.ticker.nunique()} names "
        f"· {len(al) / al.session.nunique():.1f} a session")
    say("  trade types: " + ", ".join(f"{k} {v}" for k, v in al.tradeType.value_counts().head(6).items()))

    grouped = {w: bursts(al, w) for w in a.windows}
    say(f"\n  {'window':>8}{'groups':>9}{'2+':>6}{'3+':>6}{'single-leg 2+':>15}{'names':>7}")
    for w, bs in grouped.items():
        d = bs[(bs.n >= 2) & ~bs.multi_leg]
        say(f"  {w:>7.0f}s{len(bs):>9}{(bs.n >= 2).sum():>6}{(bs.n >= 3).sum():>6}{len(d):>15}{d.ticker.nunique():>7}")
    say("  Multi-leg prints dominate the same-timestamp case: a COB spread posts both legs at once,"
        "\n  which is a spread going on rather than two bets in the same direction.")

    # Intraday bars only for names that ever burst, and the single-alert
    # comparison is restricted to those same names. That is the sharper
    # comparison anyway: NVDA against NVDA, rather than the burst names against
    # whatever the rest of the feed happens to select.
    burst_names = sorted({t for bs in grouped.values() for t in bs.loc[bs.n >= 2, "ticker"]})
    tickers = sorted(set(al.ticker))
    start = (al.session.min() - pd.Timedelta(days=400)).strftime("%Y-%m-%d")
    end = pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d")
    say(f"\nbars: daily for {len(tickers)} names, 15-min for the {len(burst_names)} that ever burst · {start} .. {end}")
    intra = intraday_frames(burst_names, (al.session.min() - pd.Timedelta(days=5)).strftime("%Y-%m-%d"), end)
    dly = daily_frames(tickers, start, end)
    for bs in grouped.values():
        bs["burst_name"] = bs["ticker"].isin(burst_names)

    scored = {}
    for w, bs in grouped.items():
        df = score(bs, intra, dly)
        df["window"] = w
        scored[w] = df
    allf = pd.concat(scored.values(), ignore_index=True)
    allf.to_parquet(STORE, index=False)
    say(f"scored {len(allf):,} groups across {len(scored)} windows -> {STORE}")

    say("\n=== 1. One alert vs a burst, every window · single-leg prints only ===")
    say("  Favourable % move, signed by the burst's direction. 'less placebo' is the same move on")
    say("  other sessions of the same name - same clock time intraday, random sessions daily.")
    base = scored[a.primary]
    table(base[(base.n == 1) & ~base.multi_leg & base.burst_name], "single alert, names that also burst")
    table(base[(base.n == 1) & ~base.multi_leg], "single alert, every name on the screen")
    for w in a.windows:
        df = scored[w]
        d = df[(df.n >= 2) & ~df.multi_leg]
        if len(d) >= 5:
            table(d, f"burst 2+, window {w:.0f}s")

    df = scored[a.primary]
    single = df[(df.n == 1) & ~df.multi_leg & df.burst_name]
    double = df[(df.n >= 2) & ~df.multi_leg]
    say(f"\n=== 2. Window {a.primary:.0f}s, bursts by size and direction ===")
    if (df.n >= 3).any():
        table(df[(df.n >= 3) & ~df.multi_leg], "burst of 3+")
    for d in ("BULL", "BEAR"):
        table(double[double.direction == d], f"burst 2+, {d}",
              cols=("pct_intraday", "pct_intraday_vs", "pct_d1_vs", "pct_d5_vs"))

    say("\n=== 3. Multi-leg bursts (one leg of a spread; a 'pair' here is the spread) ===")
    table(df[(df.n >= 2) & df.multi_leg], "multi-leg, 2+",
          cols=("pct_intraday", "pct_intraday_vs", "pct_d1_vs"))

    say("\n=== 4. How much of the day was already in the price when the alert fired ===")
    for lab, sub in (("single", single), ("burst 2+", double)):
        s = cluster_stats(sub.pct_before.values, sub.week.values)
        s2 = cluster_stats(sub.pct_intraday.values, sub.week.values)
        say(f"  {lab:<10} prior close -> signal spot {s['mean']:+.2f}% (median "
            f"{np.nanmedian(sub.pct_before):+.2f}%) · then signal -> close {s2['mean']:+.3f}%")
    say("  A burst that fires into a move it did not cause is a chase, not a signal.")

    say("\n=== 5. MU, every burst of 2+ ===")
    for w in sorted({0.0, a.primary}):
        mw = scored[w]
        mu = mw[(mw.ticker == "MU") & (mw.n >= 2) & ~mw.multi_leg].sort_values("signal_ts")
        say(f"\n  window {w:.0f}s · {len(mu)} single-leg bursts "
            f"({int(((mw.ticker == 'MU') & (mw.n >= 2) & mw.multi_leg).sum())} more were multi-leg legs, excluded)")
        if not len(mu):
            continue
        say(f"  {'signal (ET)':<21}{'dir':<5}{'n':>3}{'premium':>12}{'spot':>9}"
            f"{'prev->sig':>11}{'+15m':>8}{'+60m':>8}{'sig->close':>12}{'+1d':>9}{'+5d':>9}  strikes")
        for t in mu.itertuples():
            say(f"  {pd.Timestamp(t.signal_ts).strftime('%Y-%m-%d %H:%M:%S'):<21}{t.direction:<5}{t.n:>3}"
                f"{t.premium:>12,.0f}{t.spot:>9,.2f}{_f(t.pct_before):>11}"
                f"{_f(getattr(t, 'pct_b1', np.nan)):>8}{_f(getattr(t, 'pct_b4', np.nan)):>8}"
                f"{_f(t.pct_intraday):>12}"
                f"{_f(getattr(t, 'pct_d1', np.nan)):>9}{_f(getattr(t, 'pct_d5', np.nan)):>9}  {t.strikes}")
        for col in ("pct_b1", "pct_b4", "pct_intraday", "pct_d1", "pct_d5"):
            v = mu[col].dropna() if col in mu else pd.Series(dtype=float)
            if len(v):
                say(f"  {LABEL[col]:<24} mean {v.mean():+.2f}%  median {v.median():+.2f}%  "
                    f"positive {int((v > 0).sum())}/{len(v)}")
        mus = mw[(mw.ticker == "MU") & (mw.n == 1) & ~mw.multi_leg]
        if len(mus):
            say(f"  MU single alerts for comparison: n={len(mus)} · +15m {mus.pct_b1.mean():+.2f}%"
                f" · +60m {mus.pct_b4.mean():+.2f}% · to close {mus.pct_intraday.mean():+.2f}%"
                f" · +1d {mus.pct_d1.mean():+.2f}% · +5d {mus.pct_d5.mean():+.2f}%")

    say("\n=== 5b. P&L if every signal were traded in the underlying, equal size, "
        f"${NOTIONAL:,.0f} a trade, {ROUND_TRIP_BPS:.0f}bp round trip ===")
    say("  Long the direction at the signal bar's close, out at the horizon. No compounding, no")
    say("  overlap limit, no stop: the gross question of whether the signal pays for its costs.")
    legs = tuple(f"pct_b{k}" for k in BARS) + ("pct_intraday", "pct_d1", "pct_d5")
    for w in a.windows:
        d = scored[w]
        d = d[(d.n >= 2) & ~d.multi_leg]
        if len(d) >= 5:
            pnl(d, f"burst 2+, window {w:.0f}s", legs)
    pnl(single, "single alert, same names", legs)

    say("\n=== 5c. As a day trade: excursions within the session, and every exit rule they allow ===")
    say("  Entry at the signal bar's close, out by the bell. A stop fills before a take-profit when")
    say("  one bar touches both, because 15-min bars cannot order them and the other assumption")
    say("  manufactures an edge.")
    dt = day_trade(double, intra)
    say(f"\n  excursions, % signed by direction (n={len(dt)}, median {dt.bars_left.median():.0f} bars to the close)")
    say("  " + dt[["mfe", "mae", "perfect"]].describe(percentiles=[.25, .5, .75]).round(2).to_string().replace("\n", "\n  "))
    say(f"\n  {'rule':<26}{'n':>5}{'mean %':>9}{'win':>6}{'total $':>10}{'$/trade':>9}{'95% CI':>22}")
    for tp, sl in EXIT_RULES:
        name = _rule_name(tp, sl)
        v = dt[name].dropna()
        g = (v - ROUND_TRIP_BPS / 100) / 100 * NOTIONAL
        st = cluster_stats(v.values, dt.week.values)
        star = " *" if (st["lo"] > 0 or st["hi"] < 0) else ""
        say(f"  {name:<26}{len(v):>5}{v.mean():>+9.3f}{(v > 0).mean():>6.0%}{g.sum():>+10,.0f}"
            f"{g.mean():>+9,.0f}   [{st['lo']:+.3f}, {st['hi']:+.3f}]{star}")
    v = dt["perfect"]
    g = (v - ROUND_TRIP_BPS / 100) / 100 * NOTIONAL
    say(f"  {'PERFECT 15-min exit':<26}{len(v):>5}{v.mean():>+9.3f}{(v > 0).mean():>6.0%}{g.sum():>+10,.0f}"
        f"{g.mean():>+9,.0f}   <- hindsight ceiling, not a rule")
    say("\n  hold-to-close by hour of the signal")
    say("  " + dt.groupby("hour").agg(n=("hold to close", "size"), mean=("hold to close", "mean"),
                                      win=("hold to close", lambda x: (x > 0).mean()),
                                      bars=("bars_left", "median")).round(3).to_string().replace("\n", "\n  "))

    say(f"\n=== 6. Per-name burst counts at window {a.primary:.0f}s, top 15 ===")
    top = (double.groupby("ticker")
           .agg(bursts=("n", "size"), to_close=("pct_intraday", "mean"),
                d1=("pct_d1", "mean"), d5=("pct_d5", "mean"))
           .sort_values("bursts", ascending=False).head(15))
    say(top.to_string(float_format=lambda x: f"{x:+.2f}"))

    say("\n=== 7. What this sample can see ===")
    for w in a.windows:
        d = scored[w]
        d = d[(d.n >= 2) & ~d.multi_leg]
        if len(d) < 5:
            continue
        s = cluster_stats(d.pct_intraday_vs.values, d.week.values, n_boot=1000)
        half = (s["hi"] - s["lo"]) / 2 if s["clusters"] else float("nan")
        say(f"  window {w:>5.0f}s: {s['n']:>4} bursts / {s['clusters']:>4} clusters · "
            f"signal->close vs placebo {s['mean']:+.3f}% ± {half:.3f}%")

    (OUT_DIR / "alert_bursts.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT_DIR / 'alert_bursts.txt'}")
    return 0


def _f(x):
    return "—" if x is None or pd.isna(x) else f"{x:+.2f}%"


if __name__ == "__main__":
    raise SystemExit(main())
