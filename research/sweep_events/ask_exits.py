"""Where, minute by minute, is the move after an ASK alert — and can an exit rule catch it?

`ask_portfolio.py` made 17% at a 10-minute hold and 2.5% at 15. Before building
an exit on that, the question is what the path actually looks like in event
time: if the favourable drift peaks and reverts, an exit rule is chasing a bump
that a five-minute change in the hold already erased.

For every ASK, dte < 14, single-leg alert, entry at the close of the minute after
the print, this draws the mean and median favourable path to +60 min, then prices
a grid of exits on the same bars:

    fixed hold          5, 10, 15, 20, 30, 60 min
    take / stop         bar-ordered, stop first inside a bar that touches both
    trailing stop       exit once the move gives back X% from its best
    stall               exit when the trade has made no new high for K minutes
    momentum flip       exit when the trailing 3-minute move turns against the trade
    EMA cross           exit when price closes through a 5-minute EMA against the trade
    VWAP cross          exit when price closes through the VWAP since entry against it
    perfect             the best minute close in the window — the hindsight ceiling

The technical rules are the "not time, momentum" family: ride while it moves,
leave when it stops. Each is bar-ordered with no look-ahead, has one parameter,
and is capped at 30 minutes so it is comparable with the fixed holds.

Paths are cached to data/sweep_events/ask_paths.parquet after the first run, so
adding a rule is a seconds-long rerun; `--rebuild` refetches.

An exit cannot add expectancy to a path with no drift; it can only reshape the
distribution. The drift curve says whether there is anything to reshape.

    python research/sweep_events/ask_exits.py
    python research/sweep_events/ask_exits.py --dte-max 5

Outputs: out/sweep_events/ask_exits.txt, out/sweep_events/ask_exits_drift.png
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "quantdata")]

import ask_minutes as AM                   # noqa: E402
import alert_bursts as AB                  # noqa: E402

OUT = ROOT / "out" / "sweep_events"
PATHS = ROOT / "data" / "sweep_events" / "ask_paths.parquet"
WINDOW = 60
MAX_TECH = 30                 # cap on every technical rule, minutes
STALL = (3, 5)
EMA_SPAN = 5
FIXED = (5, 10, 15, 20, 30, 60)
TAKE_STOP = ((0.25, 0.25), (0.5, 0.5), (0.5, 0.25), (1.0, 0.5), (1.0, 1.0))
TRAIL = (0.15, 0.25, 0.5)
NOTIONAL = 10_000
SURF, INK, INK2, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#b8b7b0"
BLUE, RED, TEAL = "#2a78d6", "#e34948", "#1f8a70"
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


def paths(pop: pd.DataFrame, bars: dict, lag: int):
    """Signed % path from entry at every minute to +WINDOW, one row per alert, with
    per-minute highs, lows and volume for the touch and VWAP rules."""
    closes, highs, lows, vols, meta = [], [], [], [], []
    for t in pop.itertuples():
        f = bars.get(t.ticker)
        if f is None:
            continue
        day = pd.Timestamp(t.session).normalize()
        entry = pd.Timestamp(t.ts).tz_localize(None).floor("min") + pd.Timedelta(minutes=lag)
        if entry not in f.index or entry.normalize() != day:
            continue
        win = f[(f.index >= entry) & (f.index <= entry + pd.Timedelta(minutes=WINDOW))
                & (f.index < day + pd.Timedelta(days=1))]
        if len(win) < 6:
            continue
        sgn = 1 if t.direction == "BULL" else -1
        e = float(win["close"].iloc[0])
        rel = ((win.index - entry) / pd.Timedelta(minutes=1)).astype(int)
        closes.append(pd.Series(sgn * (win["close"].values / e - 1) * 100, index=rel))
        up = win["high"] if sgn > 0 else win["low"]
        dn = win["low"] if sgn > 0 else win["high"]
        highs.append(pd.Series(sgn * (up.values / e - 1) * 100, index=rel))
        lows.append(pd.Series(sgn * (dn.values / e - 1) * 100, index=rel))
        vols.append(pd.Series(win["volume"].values.astype(float), index=rel))
        meta.append(dict(ticker=t.ticker, week=t.week, dte=float(t.dte), direction=t.direction,
                         ts=t.ts))
    cols = range(WINDOW + 1)
    C = pd.DataFrame(closes).reindex(columns=cols)
    H = pd.DataFrame(highs).reindex(columns=cols)
    L = pd.DataFrame(lows).reindex(columns=cols)
    V = pd.DataFrame(vols).reindex(columns=cols)
    return (C, H, L, V), pd.DataFrame(meta)


def save_paths(C, H, L, V, meta):
    wide = pd.concat({"c": C, "h": H, "l": L, "v": V}, axis=1)
    wide.columns = [f"{k}{m}" for k, m in wide.columns]
    pd.concat([meta.reset_index(drop=True), wide.reset_index(drop=True)], axis=1).to_parquet(PATHS, index=False)


def load_paths():
    df = pd.read_parquet(PATHS)
    meta = df[["ticker", "week", "dte", "direction", "ts"]]
    def block(k):
        b = df[[f"{k}{m}" for m in range(WINDOW + 1)]].copy()
        b.columns = range(WINDOW + 1)
        return b
    return (block("c"), block("h"), block("l"), block("v")), meta


def _walk(cv, hv, lv, vv, rule):
    """Bar-ordered walk of one path; `rule(m, state) -> exit % or None`."""
    n = len(cv)
    res, held = np.full(n, np.nan), np.full(n, np.nan)
    for i in range(n):
        r, last = np.nan, 0
        peak, peak_at, ema, pv, vol = 0.0, 0, 0.0, 0.0, 0.0
        for m in range(1, WINDOW + 1):
            if np.isnan(cv[i, m]):
                break
            peak_new = max(peak, hv[i, m])
            if peak_new > peak:
                peak, peak_at = peak_new, m
            ema = cv[i, m] if m == 1 else ema + (2 / (EMA_SPAN + 1)) * (cv[i, m] - ema)
            pv += cv[i, m] * vv[i, m]; vol += vv[i, m]
            vwap = pv / vol if vol else cv[i, m]
            state = dict(peak=peak, peak_at=peak_at, ema=ema, vwap=vwap,
                         c=cv[i, m], h=hv[i, m], l=lv[i, m], prev=cv[i, max(m - 3, 0)])
            r, last = cv[i, m], m
            hit = rule(m, state)
            if hit is not None:
                r = hit; break
        res[i], held[i] = r, last
    return res, held


def exits(C, H, L, V) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Outcome of each rule for every path, in signed %, and the minutes held."""
    out, held = {}, {}
    for m in FIXED:
        out[f"hold {m}m"] = C[m]; held[f"hold {m}m"] = pd.Series(m, index=C.index)
    out["perfect minute"] = C.iloc[:, 1:].max(axis=1)
    held["perfect minute"] = C.iloc[:, 1:].idxmax(axis=1)
    cv, hv, lv, vv = C.values, H.values, L.values, V.fillna(0).values
    cap = lambda m: m >= MAX_TECH                                            # noqa: E731

    def add(name, rule):
        out[name], held[name] = _walk(cv, hv, lv, vv, rule)

    for tp, sl in TAKE_STOP:
        add(f"take +{tp:g} / stop -{sl:g}",
            lambda m, s, tp=tp, sl=sl: -sl if s["l"] <= -sl else (tp if s["h"] >= tp else None))
    for gb in TRAIL:
        add(f"trail {gb:g}% off the best",
            lambda m, s, gb=gb: (s["peak"] - gb) if (s["peak"] > 0 and s["peak"] - s["l"] >= gb) else None)
    for k in STALL:
        add(f"stall: no new high {k}m",
            lambda m, s, k=k: s["c"] if (m - s["peak_at"] >= k or cap(m)) else None)
    add("momentum: 3m move turns down",
        lambda m, s: s["c"] if (m >= 3 and s["c"] - s["prev"] < 0) or cap(m) else None)
    add(f"EMA{EMA_SPAN} cross against",
        lambda m, s: s["c"] if (m >= EMA_SPAN and s["c"] < s["ema"]) or cap(m) else None)
    add("VWAP-from-entry cross against",
        lambda m, s: s["c"] if (m >= 3 and s["c"] < s["vwap"]) or cap(m) else None)
    add("momentum, else hold 10m",
        lambda m, s: s["c"] if (m >= 3 and s["c"] - s["prev"] < 0) or m >= 10 else None)
    return pd.DataFrame(out, index=C.index), pd.DataFrame(held, index=C.index)


def table(E: pd.DataFrame, Hd: pd.DataFrame, meta: pd.DataFrame, label: str):
    say(f"\n  {label}  (n={len(E)}, {meta.week.nunique()} ticker-weeks)")
    say(f"  {'rule':<32}{'n':>5}{'mean %':>9}{'median':>9}{'win':>6}{'$/trd':>8}{'held':>6}{'95% CI':>22}")
    for col in E.columns:
        v = E[col]
        ok = v.notna().values
        if ok.sum() < 5:
            continue
        s = AB.cluster_stats(v.values, meta.week.values)
        star = " *" if (s["lo"] > 0 or s["hi"] < 0) else ""
        hint = "   <- hindsight ceiling" if col.startswith("perfect") else ""
        say(f"  {col:<32}{s['n']:>5}{s['mean']:>+9.3f}{v.median():>+9.3f}{s['pos']:>6.0%}"
            f"{s['mean'] / 100 * NOTIONAL:>+8,.0f}{Hd[col].median():>5.0f}m   [{s['lo']:+.3f}, {s['hi']:+.3f}]{star}{hint}")


def drift_chart(C: pd.DataFrame, meta: pd.DataFrame, out: Path):
    plt.rcParams.update({
        "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
        "axes.edgecolor": MUTED, "axes.labelcolor": INK2, "text.color": INK,
        "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
        "axes.spines.right": False, "font.size": 10, "axes.grid": True,
        "grid.color": MUTED, "grid.alpha": 0.3, "grid.linewidth": 0.6, "figure.dpi": 130})
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 3.8), gridspec_kw={"width_ratios": [1.3, 1]})
    ax = axes[0]
    x = C.columns.values
    mean, med = C.mean(), C.median()
    # cluster-bootstrap band on the mean at each minute
    lo, hi = [], []
    for m in x:
        s = AB.cluster_stats(C[m].values, meta.week.values, n_boot=600)
        lo.append(s["lo"]); hi.append(s["hi"])
    ax.fill_between(x, lo, hi, color=BLUE, alpha=0.15, lw=0)
    ax.plot(x, mean.values, color=BLUE, lw=2.4, zorder=4)
    ax.plot(x, med.values, color=INK2, lw=1.4, ls=(0, (4, 3)), zorder=4)
    ax.axhline(0, color=INK, lw=1)
    ax.axhspan(-0.05, 0.05, color=MUTED, alpha=0.35, lw=0, zorder=0)
    for m, c in ((10, TEAL), (15, RED)):
        ax.axvline(m, color=c, lw=1.4, zorder=3)
        ax.annotate(f"{m}m  {mean[m]:+.3f}%", (m, mean[m]), xytext=(6, 10 if m == 10 else -14),
                    textcoords="offset points", color=c, fontsize=9, fontweight="bold")
    ax.annotate("mean, 95% band", (x[-1], mean.values[-1]), xytext=(5, 0),
                textcoords="offset points", color=BLUE, fontsize=9, va="center")
    ax.annotate("median", (x[-1], med.values[-1]), xytext=(5, 0),
                textcoords="offset points", color=INK2, fontsize=9, va="center")
    ax.set_xlim(0, WINDOW + 9)
    ax.set_xlabel("minutes after entry")
    ax.set_ylabel("move in the trade's favour, %")
    ax.set_title(f"The drift curve: {len(C)} ASK alerts, dte < 14", loc="left", color=INK)
    ax = axes[1]
    for lab, sub, colour in (("dte < 5", meta.dte < 5, TEAL), ("dte 5-13", meta.dte >= 5, RED)):
        mm = C[sub.values].mean()
        ax.plot(x, mm.values, color=colour, lw=2.2)
        ax.annotate(f"{lab} (n={int(sub.sum())})", (x[-1], mm.values[-1]), xytext=(5, 0),
                    textcoords="offset points", color=colour, fontsize=9, va="center")
    ax.axhline(0, color=INK, lw=1)
    ax.axhspan(-0.05, 0.05, color=MUTED, alpha=0.35, lw=0, zorder=0)
    ax.set_xlim(0, WINDOW + 14)
    ax.set_xlabel("minutes after entry")
    ax.set_title("by days to expiry (mean)", loc="left", color=INK2, fontsize=10)
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lag", type=int, default=1)
    ap.add_argument("--dte-max", type=float, default=14.0)
    ap.add_argument("--side", nargs="+", default=["ASK"])
    ap.add_argument("--rebuild", action="store_true", help="refetch bars instead of reading the path cache")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    pop = AM.population(tuple(a.side), a.dte_max)
    if PATHS.is_file() and not a.rebuild:
        (C, H, L, V), meta = load_paths()
        say(f"paths from cache {PATHS} ({len(C)} rows)")
    else:
        names = sorted(set(pop.ticker))
        start = max(pop.session.min(), pd.Timestamp("2025-02-01")).strftime("%Y-%m-%d")
        end = pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d")
        bars = AM.minute_frames(names, start, end, ohlc=True)
        (C, H, L, V), meta = paths(pop, bars, a.lag)
        save_paths(C, H, L, V, meta)
    keep = (meta.dte < a.dte_max).values & meta.ticker.isin(set(pop.ticker)).values
    C, H, L, V, meta = C[keep], H[keep], L[keep], V[keep], meta[keep].reset_index(drop=True)
    C.index = H.index = L.index = V.index = meta.index
    say(f"{' + '.join(a.side)} · dte < {a.dte_max:g} · single leg · {len(C)} paths to +{WINDOW} min")

    say("\n=== 1. The drift curve: mean favourable move at each minute after entry ===")
    say("  " + "  ".join(f"{m}m {C[m].mean():+.3f}" for m in (1, 2, 3, 5, 7, 10, 12, 15, 20, 30, 45, 60)))
    peak = C.mean().iloc[1:].idxmax()
    say(f"  peak of the mean curve: minute {peak} at {C.mean()[peak]:+.3f}% · "
        f"median path at the peak {C.median()[peak]:+.3f}%")
    say(f"  MFE to 15 min {H.iloc[:, 1:16].max(axis=1).mean():+.3f}% · MAE {L.iloc[:, 1:16].min(axis=1).mean():+.3f}%"
        f" · to 60 min {H.iloc[:, 1:].max(axis=1).mean():+.3f}% / {L.iloc[:, 1:].min(axis=1).mean():+.3f}%")
    drift_chart(C, meta, OUT / "ask_exits_drift.png")

    E, Hd = exits(C, H, L, V)
    say("\n=== 2. Exit rules on the same bars, signed %, $ per $10k, median minutes held ===")
    say("  Technical rules are capped at 30 min. A rule that beats 'hold 10m' only by holding")
    say("  longer is the drift curve, not the rule.")
    table(E, Hd, meta, "all")
    for lab, m in (("dte < 5", meta.dte < 5), ("dte 5-13", meta.dte >= 5)):
        table(E[m.values], Hd[m.values], meta[m.values], lab)
    (OUT / "ask_exits.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT / 'ask_exits.txt'} · chart -> {OUT / 'ask_exits_drift.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
