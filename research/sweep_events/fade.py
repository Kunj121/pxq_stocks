"""§2.5 The fade — does the underlying revert after a badged print, conditional on extension?

Pre-registration: FADE_PREREG.md. Direction is AGAINST the stock's prior 3-session move,
not the print's; the print selects the name, the extension supplies the sign. Placebo days
get their own direction from their own prior move, so the comparison isolates the print.

    python research/sweep_events/fade.py [--floor 1000000]

Outputs: data/sweep_events/fade.parquet, out/sweep_events/fade.txt
"""
from __future__ import annotations
import argparse, glob, sys
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE)]
import directional as D                     # noqa: E402
from backtest.data import load_bars         # noqa: E402

BADGE = ROOT / "data" / "badge_flow"
OUT_DIR = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "fade.parquet"
HORIZONS = (1, 2, 5, 10)
CLIP, SIG_WIN, BETA_WIN, N_CONTROL, SEED = 5.0, 20, 120, 5, 11
_report: list[str] = []

def say(*p):
    line = " ".join(str(x) for x in p); print(line, flush=True); _report.append(line)

def per_ticker_frames(bars):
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
        cov = r.rolling(BETA_WIN).cov(rsp); var_s = rsp.rolling(BETA_WIN).var(); var_r = r.rolling(BETA_WIN).var()
        beta = cov / var_s
        f["beta"] = beta.shift(1)
        f["resid_sd"] = np.sqrt((var_r - beta**2 * var_s).clip(lower=0)).shift(1)
        # extension as of s0-1
        f["r3"] = (np.log(c) - np.log(c.shift(3))).shift(1)
        m20, s20 = c.rolling(SIG_WIN).mean(), c.rolling(SIG_WIN).std()
        f["z20"] = ((c - m20) / s20).shift(1)
        out[sym] = f
    return out

def _moves(close, spy, sig, beta, rsd, pos, dirn):
    out = {}; n = len(close)
    for h in HORIZONS:
        if pos + h >= n:
            out[f"favx_{h}"] = out[f"fav_{h}"] = np.nan; continue
        r = np.log(close[pos + h] / close[pos]); rsp = np.log(spy[pos + h] / spy[pos])
        out[f"fav_{h}"] = np.clip(dirn * r / (sig[pos] * np.sqrt(h)), -CLIP, CLIP)
        ok = not (np.isnan(beta[pos]) or np.isnan(rsd[pos])) and rsd[pos] >= 0.3 * sig[pos]
        out[f"favx_{h}"] = np.clip(dirn * (r - beta[pos] * rsp) / (rsd[pos] * np.sqrt(h)), -CLIP, CLIP) if ok else np.nan
    return out

def score(trig, frames, seed=SEED):
    rows = []; rng = np.random.default_rng(seed)
    for tk, g in trig.groupby("ticker"):
        f = frames.get(tk)
        if f is None or len(f) < BETA_WIN + 2: continue
        dates = f.index.values
        close, spy = f["close"].values, f["spy"].values
        sig, beta, rsd = f["sig20"].values, f["beta"].values, f["resid_sd"].values
        r3v, z20v = f["r3"].values, f["z20"].values
        valid = np.flatnonzero(~np.isnan(sig) & (sig > 0) & ~np.isnan(r3v) & (r3v != 0) & ~np.isnan(z20v))
        valid = valid[valid + max(HORIZONS) < len(dates)]
        for t in g.itertuples():
            _ts = pd.Timestamp(t.entry_ts)
            if _ts.tz is not None:
                _ts = _ts.tz_convert("America/New_York").tz_localize(None)
            s0 = np.datetime64(_ts.normalize())
            pos = int(np.searchsorted(dates, s0))
            if pos >= len(dates) or dates[pos] != s0 or np.isnan(sig[pos]) or sig[pos] <= 0: continue
            if np.isnan(r3v[pos]) or r3v[pos] == 0 or np.isnan(z20v[pos]): continue
            dirn = -1.0 * np.sign(r3v[pos])              # fade the prior move
            row = dict(ticker=tk, session=pd.Timestamp(s0), premium=float(t.premium),
                       print_dir=t.direction, right=t.contractType,
                       r3=float(r3v[pos]), z20=float(z20v[pos]), dirn=float(dirn),
                       week=f"{tk}:{pd.Timestamp(s0).to_period('W')}")
            row.update(_moves(close, spy, sig, beta, rsd, pos, dirn))
            # placebo: same ticker, own direction from its own prior move, matched on extension bucket
            stretched = abs(z20v[pos]) > 1
            pool = valid[(np.abs(z20v[valid]) > 1) == stretched]
            if len(pool) >= N_CONTROL:
                ctl = [_moves(close, spy, sig, beta, rsd, int(p), -1.0 * np.sign(r3v[int(p)]))
                       for p in rng.choice(pool, N_CONTROL, replace=False)]
                for h in HORIZONS:
                    for k in ("fav", "favx"):
                        c = np.nanmean([m[f"{k}_{h}"] for m in ctl])
                        row[f"{k}_{h}_ctl"] = c; row[f"{k}_{h}_vs"] = row[f"{k}_{h}"] - c
            rows.append(row)
    return pd.DataFrame(rows)

def cluster_stats(x, cl, n_boot=2000, seed=SEED):
    ok = ~np.isnan(x); x, cl = x[ok], cl[ok]
    if len(x) < 5: return dict(n=len(x), clusters=0, mean=np.nan, lo=np.nan, hi=np.nan, t_cl=np.nan, pos=np.nan)
    u, inv = np.unique(cl, return_inverse=True)
    sums = np.bincount(inv, weights=x); cnts = np.bincount(inv)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(u), size=(n_boot, len(u)))
    means = sums[pick].sum(1) / cnts[pick].sum(1)
    return dict(n=len(x), clusters=len(u), mean=x.mean(), lo=np.percentile(means, 2.5),
                hi=np.percentile(means, 97.5), t_cl=x.mean() / means.std(), pos=(x > 0).mean())

def table(df, label, cols=("favx", "favx_vs")):
    if not len(df): say(f"\n  {label}: empty"); return
    say(f"\n  {label}  (n={len(df)}, {df.week.nunique()} ticker-weeks, {df.ticker.nunique()} names)")
    say(f"  {'measure':<22}{'h':>4}{'n':>6}{'clus':>6}{'mean σ':>9}{'t clus':>8}{'95% CI (ticker-week)':>24}{'>0':>6}")
    nm = {"favx": "mkt-adj reversion", "favx_vs": "vs placebo", "fav": "raw reversion", "fav_vs": "raw vs placebo"}
    for col in cols:
        for h in HORIZONS:
            c = f"{col[:-3]}_{h}_vs" if col.endswith("_vs") else f"{col}_{h}"
            if c not in df: continue
            s = cluster_stats(df[c].values, df.week.values)
            if s["clusters"] == 0: continue
            star = " *" if (s["lo"] > 0 or s["hi"] < 0) else ""
            say(f"  {nm.get(col,col):<22}{h:>4}{s['n']:>6}{s['clusters']:>6}{s['mean']:>+9.3f}"
                f"{s['t_cl']:>+8.2f}   [{s['lo']:+.3f}, {s['hi']:+.3f}]{star}{s['pos']:>6.0%}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--floor", type=float, default=1_000_000)
    a = ap.parse_args()
    files = sorted(glob.glob(f"{BADGE}/*.parquet"))
    flow = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    flow["ts"] = pd.to_datetime(flow["ts"]); flow = flow.sort_values("ts").reset_index(drop=True)
    flow["absdelta"] = flow["greeks.delta"].abs(); flow["direction"] = D.direction(flow)
    say(f"badge flow: {len(flow)} prints, {flow.ts.min().date()} .. {flow.ts.max().date()}")
    trig = flow[flow.get("isGoldenSweep", False).fillna(False).astype(bool)
                & flow.tradeSideCode.isin(D.BUY_SIDES)
                & flow.direction.notna()
                & flow.absdelta.between(D.DELTA_MIN, D.DELTA_MAX)
                & ~flow.isETF.fillna(False).astype(bool) & ~flow.isIndex.fillna(False).astype(bool)
                & (flow.premium >= a.floor)
                & ~flow.ticker.isin(D.EXCLUDE_TICKERS)].copy()
    trig["entry_ts"] = trig["ts"]
    say(f"triggers after screen (badge, buy-side, |d| .30-.70, non-fund, >=${a.floor:,.0f}): {len(trig)}"
        f" on {trig.ticker.nunique()} names")
    syms = sorted(set(trig.ticker) | {"SPY"})
    bars = load_bars(syms, "2024-01-01", "2026-10-20", timeframe="1Day", adjustment="split")
    frames = per_ticker_frames(bars.frame)
    df = score(trig, frames)
    say(f"scored {len(df)} prints with bars + extension")
    STORE.parent.mkdir(parents=True, exist_ok=True); df.to_parquet(STORE, index=False)

    say("\n" + "=" * 100); say("PRIMARY CUT — stretched, |z20| > 1"); say("=" * 100)
    st = df[df.z20.abs() > 1]
    table(st, "all stretched prints")
    say("\n" + "=" * 100); say("SECONDARY"); say("=" * 100)
    table(df, "all prints (no extension filter)")
    table(df[df.z20.abs() <= 1], "not stretched (|z20| <= 1)")

    say("\n" + "=" * 100); say("PASS CONDITIONS, h = 5, primary cut"); say("=" * 100)
    c = "favx_5_vs"
    s = cluster_stats(st[c].values, st.week.values)
    say(f"  (1) full sample  mean {s['mean']:+.3f}σ  CI [{s['lo']:+.3f}, {s['hi']:+.3f}]  "
        f"-> {'CI clear of zero' if (s['lo']>0 or s['hi']<0) else 'CI SPANS ZERO'}")
    mid = st.session.median()
    h1, h2 = st[st.session <= mid], st[st.session > mid]
    s1, s2 = cluster_stats(h1[c].values, h1.week.values), cluster_stats(h2[c].values, h2.week.values)
    say(f"  (2) half 1 (<= {mid.date()})  n={s1['n']:4}  mean {s1['mean']:+.3f}  CI [{s1['lo']:+.3f}, {s1['hi']:+.3f}]")
    say(f"      half 2 (>  {mid.date()})  n={s2['n']:4}  mean {s2['mean']:+.3f}  CI [{s2['lo']:+.3f}, {s2['hi']:+.3f}]")
    same = np.sign(s1['mean']) == np.sign(s2['mean'])
    say(f"      -> signs {'AGREE' if same else 'DISAGREE'}")
    top3 = st.ticker.value_counts().head(3).index.tolist()
    ex = st[~st.ticker.isin(top3)]
    s3 = cluster_stats(ex[c].values, ex.week.values)
    say(f"  (3) ex-top-3 ({', '.join(top3)})  n={s3['n']:4}  mean {s3['mean']:+.3f}  "
        f"CI [{s3['lo']:+.3f}, {s3['hi']:+.3f}]  -> {'clear' if (s3['lo']>0 or s3['hi']<0) else 'SPANS ZERO'}")
    ok = (s['lo'] > 0) and same and (s3['lo'] > 0)
    say(f"\n  VERDICT: {'PASS' if ok else 'FAIL'}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "fade.txt").write_text("\n".join(_report) + "\n")
    say(f"\nwrote {STORE} and {OUT_DIR/'fade.txt'}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
