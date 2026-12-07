"""Score every qualifying sweep by the UNDERLYING's move, in units of its own expected move.

The sweep's claim is directional, so the test statistic is the stock's signed move after
the print, not the return of an option bought on it. The option is a convex, decaying,
vol-sensitive transform of that move (R^2 ~ 0.6 on the real marks, `REAL_MARKS.md`) and it
forces the horizon on you; here the horizon is chosen, the units are the name's own
trailing sigma, and the tape is removed with a rolling beta to SPY.

For each print that passes the entry screen (|delta| 0.30-0.70, directional, not a fund,
premium >= --floor) and each horizon h in sessions:

    r_h        log(close[s0 + h] / close[s0])            adjusted daily closes, s0 = print's session
    fav_h      direction x r_h / (sigma20 x sqrt(h))     sigma20 = trailing 20-session daily sd, as of s0 - 1
    favx_h     direction x (r_h - beta x r_spy_h) / (resid_sd x sqrt(h))   beta, resid_sd: 120 sessions to s0 - 1
    h = 0      log(close[s0] / print spot) / sigma20     the print-to-close move, same-day

Direction is right x aggressor side, as everywhere in this repo: a bought call or a sold
put is BULL. Buy-side (ASK / ABOVE_ASK) is the standing entry rule; the sold side is
scored too as a check. Inference clusters by ticker-week.

    python research/sweep_events/underlying_drift.py            # score the cached flow
    python research/sweep_events/underlying_drift.py --update   # extend the flow cache to the last session first
    python research/sweep_events/underlying_drift.py --floor 500000

Outputs: data/sweep_events/underlying_drift.parquet (one row per print, every horizon),
out/sweep_events/underlying_drift.txt (the report).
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

import directional as D                    # noqa: E402
from backtest.data import load_bars        # noqa: E402

OUT_DIR = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "underlying_drift.parquet"
HORIZONS = (1, 5, 10, 20)
FLOORS = (250_000, 500_000, 1_000_000)
BARS_START = "2024-01-01"
N_CONTROL = 5                 # random same-ticker sessions per print, for the paired placebo
CLIP = 5.0                    # sigma units; a near-zero trailing sd otherwise manufactures outliers
SIG_WIN, BETA_WIN = 20, 120
SEED = 11
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


# ------------------------------------------------------------------- flow cache
def update_flow() -> None:
    """Extend data/sweep_flow/ from its last session to the last settled business day."""
    import fetch_flow as FF
    from client import QuantData
    have = sorted(p.stem for p in FF.CACHE.glob("*.parquet"))
    start = (pd.Timestamp(have[-1]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") if have else "2024-12-02"
    end = (pd.Timestamp.now(tz="America/New_York").normalize() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    days = FF.sessions(start, end)
    if not days:
        say(f"flow cache already ends at {have[-1]}"); return
    qd = QuantData()
    say(f"extending flow cache {start} .. {end} ({len(days)} sessions)")
    for day in days:
        try:
            frame = FF.fetch_session(qd, day)
        except Exception as exc:
            say(f"  {day} FAILED {str(exc)[:80]}"); continue
        frame.to_parquet(FF.CACHE / f"{day}.parquet", index=False)
        say(f"  {day}  {len(frame):4} prints")


# -------------------------------------------------------------------- scoring
def per_ticker_frames(bars) -> dict[str, pd.DataFrame]:
    out = {}
    spy = bars.xs("SPY", level="symbol")["close"].sort_index()
    spy.index = spy.index.tz_convert("America/New_York").tz_localize(None).normalize()
    rs = np.log(spy).diff()
    for sym, g in bars.groupby(level="symbol"):
        c = g.droplevel("symbol")["close"].sort_index()
        c.index = c.index.tz_convert("America/New_York").tz_localize(None).normalize()
        r = np.log(c).diff()
        rsp = rs.reindex(c.index)
        f = pd.DataFrame({"close": c, "r": r, "r_spy": rsp, "spy": spy.reindex(c.index)})
        f["sig20"] = r.rolling(SIG_WIN).std().shift(1)
        cov = r.rolling(BETA_WIN).cov(rsp)
        var_s = rsp.rolling(BETA_WIN).var()
        var_r = r.rolling(BETA_WIN).var()
        beta = cov / var_s
        # residual variance of the same 120-session regression, closed form, so beta and the
        # residual sd become available together rather than 120 sessions apart
        f["beta"] = beta.shift(1)
        f["resid_sd"] = np.sqrt((var_r - beta**2 * var_s).clip(lower=0)).shift(1)
        out[sym] = f
    return out


def _moves(close, spy, sig, beta, rsd, pos, dirn):
    """fav_h and favx_h at every horizon from one start position, clipped to +-CLIP sigma."""
    out = {}
    n = len(close)
    for h in HORIZONS:
        if pos + h >= n:
            out[f"fav_{h}"] = out[f"favx_{h}"] = out[f"r_{h}"] = np.nan
            continue
        r = np.log(close[pos + h] / close[pos])
        rsp = np.log(spy[pos + h] / spy[pos])
        out[f"r_{h}"] = r
        out[f"fav_{h}"] = np.clip(dirn * r / (sig[pos] * np.sqrt(h)), -CLIP, CLIP)
        ok = not (np.isnan(beta[pos]) or np.isnan(rsd[pos])) and rsd[pos] >= 0.3 * sig[pos]
        out[f"favx_{h}"] = np.clip(dirn * (r - beta[pos] * rsp) / (rsd[pos] * np.sqrt(h)), -CLIP, CLIP) if ok else np.nan
    return out


def score(trig: pd.DataFrame, frames: dict, seed: int = SEED) -> pd.DataFrame:
    rows = []
    rng = np.random.default_rng(seed)
    for tk, g in trig.groupby("ticker"):
        f = frames.get(tk)
        if f is None or len(f) < BETA_WIN + 2:
            continue
        dates = f.index.values
        close, spy = f["close"].values, f["spy"].values
        sig, beta, rsd = f["sig20"].values, f["beta"].values, f["resid_sd"].values
        # control positions: any session on this ticker with a sigma and 20 sessions of future.
        # Overlap with signal windows is left in on purpose; it biases toward the null.
        valid = np.flatnonzero(~np.isnan(sig) & (sig > 0))
        valid = valid[valid + max(HORIZONS) < len(dates)]
        for t in g.itertuples():
            s0 = np.datetime64(pd.Timestamp(t.entry_ts).normalize())
            pos = int(np.searchsorted(dates, s0))
            if pos >= len(dates) or dates[pos] != s0 or np.isnan(sig[pos]) or sig[pos] <= 0:
                continue
            dirn = 1 if t.direction == "BULL" else -1
            row = dict(ticker=tk, session=pd.Timestamp(s0), entry_ts=t.entry_ts, direction=t.direction,
                       side=t.tradeSideCode, buy_side=t.tradeSideCode in D.BUY_SIDES, premium=float(t.premium),
                       badge=bool(t.isGoldenSweep) if pd.notna(t.isGoldenSweep) else False,
                       right=t.contractType, iv=float(t.impliedVolatility) if pd.notna(t.impliedVolatility) else np.nan,
                       swept_dte=float(t.dte), sig20=float(sig[pos]), beta=float(beta[pos]) if not np.isnan(beta[pos]) else np.nan,
                       week=f"{tk}:{pd.Timestamp(s0).to_period('W')}")
            d0 = np.log(close[pos] / float(t.stockPrice)) if t.stockPrice and t.stockPrice > 0 else np.nan
            row["fav_0"] = np.clip(dirn * d0 / sig[pos], -CLIP, CLIP) if abs(d0) < 0.15 else np.nan   # guard: a split between s0 and now
            row.update(_moves(close, spy, sig, beta, rsd, pos, dirn))
            if len(valid) >= N_CONTROL:
                ctl = [_moves(close, spy, sig, beta, rsd, int(p), dirn) for p in rng.choice(valid, N_CONTROL, replace=False)]
                for h in HORIZONS:
                    for k in ("fav", "favx"):
                        c = np.nanmean([m[f"{k}_{h}"] for m in ctl])
                        row[f"{k}_{h}_ctl"] = c
                        row[f"{k}_{h}_vs"] = row[f"{k}_{h}"] - c
            rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ inference
def cluster_stats(x: np.ndarray, cl: np.ndarray, n_boot: int = 2000, seed: int = SEED) -> dict:
    ok = ~np.isnan(x)
    x, cl = x[ok], cl[ok]
    if len(x) < 5:
        return dict(n=len(x), clusters=0, mean=np.nan, sd=np.nan, t_iid=np.nan, lo=np.nan, hi=np.nan, t_cl=np.nan, pos=np.nan)
    u, inv = np.unique(cl, return_inverse=True)
    sums = np.bincount(inv, weights=x); cnts = np.bincount(inv)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(u), size=(n_boot, len(u)))
    means = (sums[pick].sum(1) / cnts[pick].sum(1))
    return dict(n=len(x), clusters=len(u), mean=x.mean(), sd=x.std(), t_iid=x.mean() / (x.std() / np.sqrt(len(x))),
                lo=np.percentile(means, 2.5), hi=np.percentile(means, 97.5), t_cl=x.mean() / means.std(), pos=(x > 0).mean())


def table(df: pd.DataFrame, label: str, cols=("fav",), horizons=(0,) + HORIZONS):
    say(f"\n  {label}  (n={len(df)}, {df.week.nunique()} ticker-weeks, {df.ticker.nunique()} names)")
    say(f"  {'measure':<22}{'h':>4}{'n':>6}{'clus':>6}{'mean σ':>9}{'sd':>6}{'t iid':>7}{'t clus':>8}{'95% CI (ticker-week)':>24}{'>0':>6}")
    for col in cols:
        for h in horizons:
            c = f"{col[:-3]}_{h}_vs" if col.endswith("_vs") else f"{col}_{h}"
            if c not in df:
                continue
            s = cluster_stats(df[c].values, df.week.values)
            if s["clusters"] == 0:
                continue
            star = " *" if (s["lo"] > 0 or s["hi"] < 0) else ""
            name = {"fav": "raw", "favx": "market-adjusted", "fav_vs": "raw − placebo", "favx_vs": "mkt-adj − placebo"}
            lab = name.get(col, col) if not col.endswith("_vs") else name.get(col, col)
            say(f"  {lab:<22}{h:>4}{s['n']:>6}{s['clusters']:>6}{s['mean']:>+9.3f}{s['sd']:>6.2f}"
                f"{s['t_iid']:>+7.2f}{s['t_cl']:>+8.2f}   [{s['lo']:+.3f}, {s['hi']:+.3f}]{star}{s['pos']:>6.0%}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true", help="extend the flow cache to the last session first")
    ap.add_argument("--floor", type=float, default=FLOORS[0], help="minimum premium to score (default 250k; splits reported at 250k/500k/1M)")
    a = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True); STORE.parent.mkdir(parents=True, exist_ok=True)
    if a.update:
        update_flow()

    flow = D.load()
    trig = D.triggers(flow, premium=int(a.floor))
    say(f"flow cache {flow.session.min()} .. {flow.session.max()} · {len(flow):,} ISO prints · "
        f"{len(trig):,} pass the screen at >= ${a.floor:,.0f} · {trig.ticker.nunique()} names")
    syms = sorted(set(trig.ticker) | {"SPY"})
    # split-adjusted only: the print's spot is raw, and a dividend-adjusted close would sit
    # systematically below it and manufacture a same-day drift
    bars = load_bars(syms, BARS_START, timeframe="1Day", adjustment="split").frame
    frames = per_ticker_frames(bars)
    df = score(trig, frames)
    df.to_parquet(STORE, index=False)
    say(f"scored {len(df):,} prints ({len(trig) - len(df)} dropped: no bar on the session or too little history) -> {STORE}")

    buy = df[df.buy_side]
    say("\n=== 1. Buy-side (the standing entry rule): favourable move in sigmas of the hold, by premium floor ===")
    for fl in FLOORS:
        table(buy[buy.premium >= fl], f"premium >= ${fl:,.0f}", cols=("fav", "favx", "favx_vs"))

    say("\n=== 1b. Against the placebo: the same move on 5 random sessions of the same name, same direction label ===")
    say("  (if a number survives here, it is about the PRINT and not about the names the feed selects)")
    for fl in FLOORS:
        table(buy[buy.premium >= fl], f"premium >= ${fl:,.0f}", cols=("fav_vs", "favx_vs"), horizons=HORIZONS)

    say("\n=== 2. Direction split, buy-side >= $500k · the tape test: raw, market-adjusted, and paired against placebo ===")
    for d in ("BULL", "BEAR"):
        table(buy[(buy.premium >= 500_000) & (buy.direction == d)], d, cols=("fav", "favx", "favx_vs"))

    say("\n=== 3. The sold side (BID / BELOW_BID), >= $500k · direction = right x side, so a sold call is BEAR ===")
    table(df[~df.buy_side & (df.premium >= 500_000)], "sold side", cols=("fav", "favx", "favx_vs"))

    say("\n=== 4. Vendor golden badge, buy-side >= $500k ===")
    for b in (True, False):
        table(buy[(buy.premium >= 500_000) & (buy.badge == b)], "badged" if b else "unbadged", cols=("favx", "favx_vs"), horizons=(1, 5, 20))

    say("\n=== 5. Stability by month, buy-side >= $500k, market-adjusted at 5 sessions ===")
    s5 = buy[buy.premium >= 500_000].copy(); s5["month"] = s5.session.dt.to_period("M").astype(str)
    g = s5.groupby("month").agg(n=("favx_5", "count"), mean=("favx_5", "mean"), bull_share=("direction", lambda x: (x == "BULL").mean()),
                                raw=("fav_5", "mean"), vs_placebo=("favx_5_vs", "mean"))
    g["sign"] = np.where(g["mean"] > 0, "+", "-")
    say(g.to_string(float_format=lambda x: f"{x:+.3f}"))
    say(f"  months positive: {(g['mean'] > 0).sum()}/{len(g)}")

    say("\n=== 6. The forward-test view: cumulative 5-session drift vs placebo (market-adjusted), buy-side >= $500k, by quarter ===")
    s5 = s5.sort_values("session"); qs = s5.session.dt.to_period("Q").astype(str)
    say(f"  {'through':<10}{'n':>6}{'clusters':>9}{'mean σ':>9}{'t clus':>8}{'95% CI':>22}{'MDE (2 se)':>12}")
    for q in sorted(qs.unique()):
        sub = s5[qs <= q]
        s = cluster_stats(sub.favx_5_vs.values, sub.week.values, n_boot=1000)
        if s["clusters"] < 5:
            continue
        say(f"  {q:<10}{s['n']:>6}{s['clusters']:>9}{s['mean']:>+9.3f}{s['t_cl']:>+8.2f}   [{s['lo']:+.3f}, {s['hi']:+.3f}]{(s['hi'] - s['lo']) / 2:>12.3f}")

    say("\n=== 7. What this sample can and cannot see ===")
    for fl in (1_000_000, 500_000, 250_000):
        sub = buy[buy.premium >= fl]
        s = cluster_stats(sub.favx_5_vs.values, sub.week.values, n_boot=1000)
        half = (s["hi"] - s["lo"]) / 2
        need = (2 * s["sd"] / 0.10) ** 2 * (half / (2 * s["sd"] / np.sqrt(s["n"]))) ** 2
        say(f"  >= ${fl:>9,.0f}: {s['n']:>5} prints / {s['clusters']:>4} clusters · 5-session drift vs placebo {s['mean']:+.3f}σ ± {half:.3f}σ"
            f" · to resolve 0.10σ at this clustering: ~{need:,.0f} prints")
    (OUT_DIR / "underlying_drift.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT_DIR / 'underlying_drift.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
