"""Air-pocket traversal backtest: buy on entry into a low-volume node, sell
when the node is consumed.

The claim being tested is the one volume-profile traders make: price moves
quickly through a low-volume node (an "air pocket") because nobody built
inventory there, so once price enters one it tends to travel to the far side.

Rules (all levels frozen at the prior close, so nothing is read from the
session being traded):

  profile   composite of the trailing `lookback` sessions of 1-minute bars,
            volume placed at each minute's VWAP, bins of `bin_bp` bp of the
            prior close snapped to 1/2/5 (same snapping as profile.py).
  pocket    a maximal run of bins each <= `thin` x the composite POC, with a
            real shelf (>= `shelf` x POC) within `sep` bins on BOTH sides,
            and at least `min_width_bp` wide. Edges: lo = bottom of the run,
            hi = top of the run.
  entry     long: a `bar`-minute bar closes inside (lo, hi) after the
            previous bar closed at or below lo -- price entered from below.
            short (side=short/both): mirror image, entered from above.
            Filled at the NEXT bar's open; skipped if that open is already
            through the far edge.
  exit      target: price touches the far edge -> filled at the edge (or the
            open, if the bar gaps through it). That is "pocket consumed".
            stop: a bar closes back beyond the entry edge by `stop_frac` of
            the pocket's width -> filled at the next bar's open. With
            `stop_atr`, that distance is capped at stop_atr x ATR(atr_n) as
            of the signal bar. `max_width_bp` drops over-wide "pockets"
            (old gaps rather than nodes).
            time: flat at the close of the `max_hold`-th session.
  earnings  no trading around earnings. Report sessions come from SEC 8-K
            Item 2.02 filing dates (META always reports after the close).
            No new entries on the report session or the reaction session after
            it, and any open position is closed at the report session's close,
            so nothing is ever held through a print.
  hedge     `hedge=spy`: every trade is paired with an opposite SPY position of
            beta x notional, beta from the trailing `beta_lookback` daily
            returns ending the session BEFORE entry (causal). SPY fills are
            the SPY minute price at the same timestamps as the stock's fills,
            `hedge_cost_bp` per side. `net` is the hedged return; the
            unhedged leg is kept as `net_unhedged`.
  costs     `cost_bp` per side.

The placebo matters more than the headline. With a target one pocket-width
away and a stop a quarter-width away, the hit rate is mostly geometry. So
every real pocket is paired with a fake one of the same width placed at a
random spot in the same composite, away from every real pocket, and traded
with identical rules. Air pockets are only special if the real trades beat
their placebos.

    python -m research.volume_profile.airpocket_bt META --start 2016-01-04
    python -m research.volume_profile.airpocket_bt META --side both --max-hold 1
    python -m research.volume_profile.airpocket_bt META --hedge none   # unhedged

Data: the repo's Alpaca minute cache via profile.load_minutes (historical
lane only). Outputs go to out/airpocket/<SYMBOL>/.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, asdict, field
from pathlib import Path

import numpy as np
import pandas as pd

from research.volume_profile.profile import _snap


# ---------------------------------------------------------------- params

@dataclass
class Params:
    lookback: int = 20          # sessions in the composite profile
    bin_bp: float = 25.0        # bin width as bp of the prior close
    thin: float = 0.25          # pocket bin <= thin x POC
    shelf: float = 0.40         # flank must reach shelf x POC
    sep: int = 6                # bins to look for a flank shelf
    min_width_bp: float = 75.0  # ignore pockets narrower than this
    max_width_bp: float = 0.0   # ignore pockets wider than this (0 = no cap)
    bar: int = 5                # signal bar, minutes
    stop_frac: float = 0.25     # stop: close beyond entry edge by this x width
    stop_atr: float = 0.0       # cap that distance at this x ATR (0 = no cap)
    atr_n: int = 14             # ATR length, in signal bars, known at the signal bar
    max_hold: int = 5           # sessions, counting the entry session as 1
    side: str = "long"          # long | short | both
    cost_bp: float = 2.0        # per side
    placebo_seed: int = 7
    hedge: str = "spy"          # spy | none
    beta_lookback: int = 60     # sessions of daily returns for the hedge ratio
    hedge_cost_bp: float = 1.0  # per side, SPY leg
    earnings: bool = True       # enforce the earnings blackout
    locus: str = "vwap"         # vwap (falls back to typical) | spread (uniform over H-L;
                                # use for bars coarser than a minute)


# META 8-K Item 2.02 (results of operations) filing dates, from SEC EDGAR
# submissions for CIK 1326801 (recent + archive files), fetched 2026-12-08.
# All after-close releases. 2027-01-27 is Robinhood's tentative next date.
EARNINGS = {
    "META": [
        "2015-11-04", "2016-01-27", "2016-04-27", "2016-07-27", "2016-11-02",
        "2017-02-01", "2017-05-03", "2017-07-26", "2017-11-01", "2018-01-31",
        "2018-04-25", "2018-07-25", "2018-10-30", "2019-01-30", "2019-04-24",
        "2019-07-24", "2019-10-30", "2020-01-29", "2020-04-29", "2020-07-30",
        "2020-10-29", "2021-01-27", "2021-04-28", "2021-07-28", "2021-10-25",
        "2022-02-02", "2022-04-27", "2022-07-27", "2022-10-26", "2023-02-01",
        "2023-04-26", "2023-07-26", "2023-10-25", "2024-02-01", "2024-04-24",
        "2024-07-31", "2024-10-30", "2025-01-29", "2025-04-30", "2025-07-30",
        "2025-10-29", "2026-01-28", "2026-04-29", "2026-07-29", "2026-10-21",
        "2027-01-27",
    ],
}


def earnings_calendar(symbol: str, sessions: list) -> tuple[set, set]:
    """(report_sessions, blocked_sessions) as session timestamps.

    After-close reporters: the report session must end flat and both it and
    the next session (the reaction) take no new entries. A filing date that
    is not a session (rare) maps to the next session."""
    dates = EARNINGS.get(symbol.upper())
    if dates is None:
        raise SystemExit(f"no earnings calendar for {symbol}: add it to EARNINGS "
                         "or pass --no-earnings")
    idx = pd.DatetimeIndex(sessions)
    report, blocked = set(), set()
    for d in pd.to_datetime(dates):
        d = d.tz_localize(idx.tz) if idx.tz is not None else d
        k = idx.searchsorted(d)
        # outside the sample, or no session within a long weekend of it
        if k >= len(idx) or idx[k] - d > pd.Timedelta(days=4):
            continue
        report.add(idx[k])
        blocked.add(idx[k])
        if k + 1 < len(idx):
            blocked.add(idx[k + 1])
    return report, blocked


# ---------------------------------------------------------------- pockets

def composite(bars: pd.DataFrame, width: float, locus: str = "vwap") -> pd.Series:
    """Dense volume histogram (zeros included), indexed by bin low edge."""
    if locus == "spread":
        lo = np.floor(bars["low"].to_numpy(float) / width).astype(np.int64)
        hi = np.floor(bars["high"].to_numpy(float) / width).astype(np.int64)
        n = hi - lo + 1
        k = np.repeat(lo, n) + (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n))
        v = np.repeat(bars["volume"].to_numpy(float) / n, n)
        k0 = k.min()
        out = np.bincount(k - k0, weights=v)
        return pd.Series(out, index=(np.arange(len(out)) + k0) * width)
    px = (bars["vwap"] if "vwap" in bars else
          (bars["high"] + bars["low"] + bars["close"]) / 3.0).to_numpy(float)
    k = np.floor(px / width).astype(np.int64)
    k0 = k.min()
    v = np.bincount(k - k0, weights=bars["volume"].to_numpy(float))
    return pd.Series(v, index=(np.arange(len(v)) + k0) * width)


def find_pockets(hist: pd.Series, width: float, p: Params) -> list[tuple[float, float]]:
    """(lo, hi) price edges of every air pocket in a dense histogram."""
    v = hist.to_numpy(float)
    if v.size < 3 or v.max() <= 0:
        return []
    peak = v.max()
    thin = v <= p.thin * peak
    out = []
    i = 0
    while i < v.size:
        if not thin[i]:
            i += 1
            continue
        j = i
        while j + 1 < v.size and thin[j + 1]:
            j += 1
        left = v[max(0, i - p.sep):i]
        right = v[j + 1:j + 1 + p.sep]
        lo = float(hist.index[i])
        hi = float(hist.index[j]) + width
        bp = (hi - lo) / lo * 1e4
        wide = bp >= p.min_width_bp and (p.max_width_bp <= 0 or bp <= p.max_width_bp)
        if left.size and right.size and left.max() >= p.shelf * peak \
                and right.max() >= p.shelf * peak and wide:
            out.append((lo, hi))
        i = j + 1
    return out


def placebos(hist: pd.Series, width: float, real: list[tuple[float, float]],
             rng: np.random.Generator) -> list[tuple[float, float]]:
    """One fake pocket per real one: same width, random location inside the
    composite's populated range, overlapping no real pocket."""
    v = hist.to_numpy(float)
    pop = np.flatnonzero(v > 0)
    if pop.size == 0:
        return []
    lo_all = float(hist.index[pop[0]])
    hi_all = float(hist.index[pop[-1]]) + width
    out = []
    for lo, hi in real:
        w = hi - lo
        for _ in range(50):
            a = rng.uniform(lo_all, hi_all - w) if hi_all - w > lo_all else lo_all
            a = np.floor(a / width) * width
            b = a + w
            if all(b <= rl or a >= rh for rl, rh in real):
                out.append((float(a), float(b)))
                break
    return out


def daily_pockets(d: pd.DataFrame, p: Params) -> pd.DataFrame:
    """For each session, the pockets known at the PRIOR close.

    Row per (session, pocket, kind) with kind in {real, placebo}."""
    rng = np.random.default_rng(p.placebo_seed)
    sessions = sorted(d["session"].unique())
    by = {s: g for s, g in d.groupby("session")}
    rows = []
    for t in range(p.lookback, len(sessions)):
        day = sessions[t]
        hist_bars = pd.concat([by[s] for s in sessions[t - p.lookback:t]])
        prior_close = float(by[sessions[t - 1]]["close"].iloc[-1])
        width = _snap(prior_close * p.bin_bp / 1e4)
        h = composite(hist_bars, width, p.locus)
        real = find_pockets(h, width, p)
        fake = placebos(h, width, real, rng)
        poc = float(h.index[int(h.to_numpy().argmax())]) + width / 2
        for kind, lst in (("real", real), ("placebo", fake)):
            for lo, hi in lst:
                rows.append({"session": day, "kind": kind, "lo": lo, "hi": hi,
                             "width": width, "poc": poc,
                             "prior_close": prior_close})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- simulation

def resample(d: pd.DataFrame, minutes: int) -> pd.DataFrame:
    step = d.index.to_series().diff().dropna().min() if len(d) > 1 else pd.Timedelta(minutes=1)
    if minutes == 1 or pd.Timedelta(minutes=minutes) <= step:
        return d[["open", "high", "low", "close", "session"]]
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    out = []
    for s, g in d.groupby("session"):
        r = g[["open", "high", "low", "close"]].resample(
            f"{minutes}min", origin="start").agg(agg).dropna()
        r["session"] = s
        out.append(r)
    return pd.concat(out)


@dataclass
class Trade:
    kind: str
    side: str
    session: pd.Timestamp
    lo: float
    hi: float
    entry_time: pd.Timestamp
    entry: float
    exit_time: pd.Timestamp = None
    exit: float = float("nan")
    reason: str = ""
    sessions_held: int = 0
    mfe_frac: float = 0.0       # best excursion, as a fraction of pocket width
    stop_dist: float = float("nan")  # $ beyond the entry edge that a close must reach
    extra: dict = field(default_factory=dict)


def simulate(bars: pd.DataFrame, pockets: pd.DataFrame, p: Params,
             kind: str, report: set = frozenset(),
             blocked: set = frozenset()) -> list[Trade]:
    """One position at a time per `kind`. Pocket set refreshes each session;
    an open trade keeps the pocket it was entered on."""
    pk = pockets[pockets["kind"] == kind]
    pk_by = {s: g[["lo", "hi"]].to_numpy(float) for s, g in pk.groupby("session")}
    sides = ("long", "short") if p.side == "both" else (p.side,)
    c = p.cost_bp / 1e4

    o = bars["open"].to_numpy(float)
    h = bars["high"].to_numpy(float)
    l = bars["low"].to_numpy(float)
    cl = bars["close"].to_numpy(float)
    ts = bars.index
    sess = bars["session"].to_numpy()
    new_sess = np.r_[True, sess[1:] != sess[:-1]]
    last_of_sess = np.r_[sess[1:] != sess[:-1], True]
    pc = np.r_[np.nan, cl[:-1]]
    tr = np.nanmax(np.c_[h - l, np.abs(h - pc), np.abs(l - pc)], axis=1)
    atr = pd.Series(tr).rolling(p.atr_n, min_periods=p.atr_n).mean().to_numpy()

    def stop_dist(lo: float, hi: float, i: int) -> float:
        dist = p.stop_frac * (hi - lo)
        if p.stop_atr > 0 and np.isfinite(atr[i]):
            dist = min(dist, p.stop_atr * atr[i])
        return dist

    trades: list[Trade] = []
    pos: Trade | None = None
    pending: tuple | None = None        # (side, lo, hi) to fill at this bar's open
    held = 0

    for i in range(len(bars)):
        if new_sess[i] and pos is not None:
            held += 1
        # ---- fill a pending entry at this bar's open
        if pending is not None and pos is None:
            sd, lo, hi, sdist = pending
            pending = None
            through = o[i] >= hi if sd == "long" else o[i] <= lo
            inside = lo < o[i] < hi
            if inside and not through:
                pos = Trade(kind, sd, sess[i], lo, hi, ts[i], o[i], stop_dist=sdist)
                held = 1
        # ---- manage an open position on this bar
        if pos is not None:
            w = pos.hi - pos.lo
            if pos.side == "long":
                pos.mfe_frac = max(pos.mfe_frac, (h[i] - pos.entry) / w)
                if h[i] >= pos.hi:
                    px = max(o[i], pos.hi) if i != 0 else pos.hi
                    _close(pos, ts[i], px, "target", held, trades, c)
                    pos = None
                elif cl[i] <= pos.lo - pos.stop_dist and i + 1 < len(bars):
                    _close(pos, ts[i + 1], o[i + 1], "stop", held, trades, c)
                    pos = None
            else:
                pos.mfe_frac = max(pos.mfe_frac, (pos.entry - l[i]) / w)
                if l[i] <= pos.lo:
                    px = min(o[i], pos.lo)
                    _close(pos, ts[i], px, "target", held, trades, c)
                    pos = None
                elif cl[i] >= pos.hi + pos.stop_dist and i + 1 < len(bars):
                    _close(pos, ts[i + 1], o[i + 1], "stop", held, trades, c)
                    pos = None
            if pos is not None and last_of_sess[i] and sess[i] in report:
                _close(pos, ts[i], cl[i], "earnings", held, trades, c)
                pos = None
            if pos is not None and last_of_sess[i] and held >= p.max_hold:
                _close(pos, ts[i], cl[i], "time", held, trades, c)
                pos = None
        # ---- look for a fresh entry signal (flat only)
        if pos is None and pending is None and i > 0 and not last_of_sess[i] \
                and sess[i] not in blocked:
            pz = pk_by.get(sess[i])
            if pz is None:
                continue
            prev = cl[i - 1]
            for lo, hi in pz:
                if "long" in sides and prev <= lo < cl[i] < hi:
                    pending = ("long", lo, hi, stop_dist(lo, hi, i))
                    break
                if "short" in sides and prev >= hi > cl[i] > lo:
                    pending = ("short", lo, hi, stop_dist(lo, hi, i))
                    break
    if pos is not None:
        _close(pos, ts[-1], cl[-1], "end", held, trades, c)
    return trades


def _close(t: Trade, when, px: float, why: str, held: int,
           out: list[Trade], cost: float) -> None:
    t.exit_time, t.exit, t.reason, t.sessions_held = when, float(px), why, held
    gross = (t.exit / t.entry - 1.0) * (1 if t.side == "long" else -1)
    t.extra = {"gross": gross, "net": gross - 2 * cost}
    out.append(t)


# ---------------------------------------------------------------- hedge

def apply_hedge(df: pd.DataFrame, d: pd.DataFrame, spy: pd.DataFrame | None,
                p: Params) -> pd.DataFrame:
    """Add beta, the SPY leg and the hedged `net`. Keeps `net_unhedged`."""
    if df.empty:
        return df
    df = df.copy()
    df["net_unhedged"] = df["net"]
    if p.hedge == "none" or spy is None:
        df["beta"] = 0.0
        df["spy_ret"] = 0.0
        return df
    # daily closes -> trailing beta, known at the prior session's close
    px = pd.concat({"s": d.groupby("session")["close"].last(),
                    "m": spy.groupby("session")["close"].last()}, axis=1).dropna()
    r = px.pct_change()
    cov = r["s"].rolling(p.beta_lookback).cov(r["m"])
    beta = (cov / r["m"].rolling(p.beta_lookback).var()).shift(1)

    m = spy["close"]
    bar = pd.Timedelta(minutes=p.bar)
    one = pd.Timedelta(minutes=1)

    def at(t):                      # last SPY minute close at or before t
        v = m.asof(t)
        return float(v) if pd.notna(v) else np.nan

    b, sr = [], []
    for row in df.itertuples():
        bt = beta.get(row.session, np.nan)
        e = at(row.entry_time - one)                    # ~ open of entry minute
        # stops fill at a bar's open; targets/time/earnings at a bar's end
        x = at(row.exit_time - one) if row.reason == "stop" else at(row.exit_time + bar - one)
        b.append(bt)
        sr.append(x / e - 1.0 if e and np.isfinite(e) else np.nan)
    df["beta"] = b
    df["spy_ret"] = sr
    sign = np.where(df["side"] == "long", 1.0, -1.0)
    hcost = 2 * p.hedge_cost_bp / 1e4 * df["beta"].abs()
    df["net"] = df["net_unhedged"] - sign * df["beta"] * df["spy_ret"] - hcost
    df = df.dropna(subset=["net"])
    return df


# ---------------------------------------------------------------- reporting

def to_frame(trades: list[Trade]) -> pd.DataFrame:
    rows = []
    for t in trades:
        r = asdict(t)
        r.update(r.pop("extra"))
        r["width_bp"] = (t.hi - t.lo) / t.lo * 1e4
        rows.append(r)
    return pd.DataFrame(rows)


def summarize(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"n": 0}
    net = df["net"]
    yrs = max((df["exit_time"].max() - df["entry_time"].min()).days / 365.25, 1e-9)
    eq = (1 + net).cumprod()
    dd = (eq / eq.cummax() - 1).min()
    t = net.mean() / (net.std(ddof=1) / np.sqrt(len(net))) if len(net) > 1 else np.nan
    return {
        "n": int(len(df)),
        "trades_per_yr": len(df) / yrs,
        "hit_target": float((df["reason"] == "target").mean()),
        "stopped": float((df["reason"] == "stop").mean()),
        "timed_out": float((df["reason"] == "time").mean()),
        "earnings_exit": float((df["reason"] == "earnings").mean()),
        "mean_unhedged_bp": float(df["net_unhedged"].mean() * 1e4)
        if "net_unhedged" in df else float("nan"),
        "avg_beta": float(df["beta"].mean()) if "beta" in df else float("nan"),
        "win_rate": float((net > 0).mean()),
        "mean_bp": float(net.mean() * 1e4),
        "median_bp": float(net.median() * 1e4),
        "t_stat": float(t),
        "total_ret": float(eq.iloc[-1] - 1),
        "max_dd": float(dd),
        "avg_sessions": float(df["sessions_held"].mean()),
        "avg_width_bp": float(df["width_bp"].mean()),
    }


def diff_test(real: pd.DataFrame, fake: pd.DataFrame, n_boot: int = 5000,
              seed: int = 0) -> dict:
    """Bootstrap the real-minus-placebo mean net return."""
    if real.empty or fake.empty:
        return {}
    rng = np.random.default_rng(seed)
    a, b = real["net"].to_numpy(), fake["net"].to_numpy()
    obs = a.mean() - b.mean()
    boots = (rng.choice(a, (n_boot, a.size)).mean(1)
             - rng.choice(b, (n_boot, b.size)).mean(1))
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return {"real_minus_placebo_bp": obs * 1e4, "ci95_bp": (lo * 1e4, hi * 1e4),
            "p_le_0": float((boots <= 0).mean())}


def run(d: pd.DataFrame, p: Params, spy: pd.DataFrame | None = None,
        symbol: str = "META") -> dict:
    pockets = daily_pockets(d, p)
    bars = resample(d, p.bar)
    report, blocked = (earnings_calendar(symbol, sorted(d["session"].unique()))
                       if p.earnings else (set(), set()))
    real = apply_hedge(to_frame(simulate(bars, pockets, p, "real", report, blocked)),
                       d, spy, p)
    fake = apply_hedge(to_frame(simulate(bars, pockets, p, "placebo", report, blocked)),
                       d, spy, p)
    return {"pockets": pockets, "real": real, "placebo": fake,
            "summary": {"real": summarize(real), "placebo": summarize(fake)},
            "diff": diff_test(real, fake)}


def _fmt(s: dict) -> str:
    if s.get("n", 0) == 0:
        return "no trades"
    return (f"n={s['n']} ({s['trades_per_yr']:.1f}/yr)  target {s['hit_target']:.0%}"
            f"  stop {s['stopped']:.0%}  time {s['timed_out']:.0%}"
            f"  earn {s['earnings_exit']:.0%}  win {s['win_rate']:.0%}"
            f"  mean {s['mean_bp']:+.1f}bp  median {s['median_bp']:+.1f}bp"
            f"  t={s['t_stat']:.2f}  total {s['total_ret']:+.1%}  maxDD {s['max_dd']:.1%}"
            f"  hold {s['avg_sessions']:.1f}d  width {s['avg_width_bp']:.0f}bp"
            f"\n          unhedged mean {s['mean_unhedged_bp']:+.1f}bp  avg beta {s['avg_beta']:.2f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("symbol")
    ap.add_argument("--start", default="2016-01-04")
    ap.add_argument("--end", default=None)
    for k, v in asdict(Params()).items():
        if isinstance(v, bool):
            ap.add_argument(f"--{k.replace('_', '-')}", action=argparse.BooleanOptionalAction,
                            default=v)
        else:
            ap.add_argument(f"--{k.replace('_', '-')}", type=type(v), default=v)
    ap.add_argument("--out", default="out/airpocket")
    a = ap.parse_args()
    p = Params(**{k: getattr(a, k) for k in asdict(Params())})

    from research.volume_profile.profile import load_minutes
    d = load_minutes(a.symbol, a.start, a.end, adjustment="raw")
    spy = load_minutes("SPY", a.start, a.end, adjustment="raw") if p.hedge == "spy" else None
    res = run(d, p, spy, a.symbol)

    print(f"{a.symbol} {d['session'].min():%Y-%m-%d} -> {d['session'].max():%Y-%m-%d}"
          f"  ({d['session'].nunique()} sessions)  {p}")
    print("real    ", _fmt(res["summary"]["real"]))
    print("placebo ", _fmt(res["summary"]["placebo"]))
    if res["diff"]:
        df = res["diff"]
        print(f"real - placebo: {df['real_minus_placebo_bp']:+.1f}bp/trade  "
              f"95% CI [{df['ci95_bp'][0]:+.1f}, {df['ci95_bp'][1]:+.1f}]  "
              f"P(<=0)={df['p_le_0']:.3f}")
    r = res["real"]
    if not r.empty:
        by_year = r.groupby(r["entry_time"].dt.year)["net"].agg(
            n="size", mean_bp=lambda x: x.mean() * 1e4, win=lambda x: (x > 0).mean())
        print("\nreal trades by year\n" + by_year.round(2).to_string())

    out = Path(a.out) / a.symbol
    out.mkdir(parents=True, exist_ok=True)
    res["real"].to_parquet(out / "trades_real.parquet")
    res["placebo"].to_parquet(out / "trades_placebo.parquet")
    res["pockets"].to_parquet(out / "pockets.parquet")
    print(f"\nwrote {out}/trades_real.parquet, trades_placebo.parquet, pockets.parquet")


if __name__ == "__main__":
    main()
