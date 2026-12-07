"""Walk-forward test of the entry filter: can a small, pre-registered linear model
pick the better half of ASK alerts, quarter after quarter, with nothing chosen in
hindsight?

`ask_features.py` found, on one 60/40 time split, that momentum into the entry and
not-an-auction-fill rank the next 30 minutes (test IC ~0.10). One split is one
draw. This refits every quarter on everything before it:

    for each quarter q from 2025Q3:
        train  = all signals in sessions before q
        pick   = the k features with the largest |rank IC| on train     (k = 4)
        model  = ridge(alpha=50) on standardised picks
        rule   = take the signal if its forecast >= the median TRAIN forecast
        score  = every signal in q, pooled across quarters

Nothing about q is used to choose features, fit, or set the threshold. The report
is the pooled out-of-sample IC, the selected-vs-unselected mean with ticker-week
cluster CIs, the same by quarter, and the features each quarter chose (if they
churn, the model is chasing noise even if the pooled number is positive).

Adds four features the first pass lacked, all point in time:
    spy_15        SPY's move over the 15 minutes before entry, signed the trade's way
    iv_rank_pit   the print's IV against the same name's earlier alerts (>= 5 priors)
    mins_since    minutes since the name's previous badge alert that session
    first_today   no earlier badge alert on the name that session

    python research/sweep_events/ask_walkforward.py
    python research/sweep_events/ask_walkforward.py --k 6 --label y10

Outputs: out/sweep_events/ask_walkforward.txt. `--save-model` also writes the all-data
fit to data/sweep_events/ask_entry_model.json; it is off by default because the result
below does not license one.

Result, 2026-10-12: it does not survive. Pooled out of sample on y30 the IC is -0.02 and
the taken half does WORSE than the passed half (-0.04%, CI [-0.17, +0.09]); the chosen
features churn every quarter (is_iso, is_call, log_premium, iv_rank_pit, absdelta...),
which is what fitting noise looks like. On y10 the IC is +0.07 and taken-minus-passed
+0.06% with a CI straddling zero. The dte < 5 effect is unchanged by the filter in
either direction. The single 60/40 split in ask_features.py was one favourable draw.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "quantdata")]

import alert_bursts as AB                  # noqa: E402
from backtest.data import load_bars        # noqa: E402

OUT = ROOT / "out" / "sweep_events"
FEATURES = ROOT / "data" / "sweep_events" / "ask_features.parquet"
MODEL = ROOT / "data" / "sweep_events" / "ask_entry_model.json"
BASE = ["log_premium", "size", "dte", "absdelta", "iv", "vol_oi", "is_call", "is_iso", "is_auct",
        "prior_same", "prior_opp", "minute_of_day", "ret_5", "ret_15", "ret_30", "rvol_30",
        "range_pos", "vol_ratio", "sig20", "prev_close_ret"]
NEW = ["spy_15", "iv_rank_pit", "mins_since", "first_today"]
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values("ts").reset_index(drop=True)
    sgn = np.where(df.direction == "BULL", 1, -1)
    # SPY, 1-min, the 15 minutes before entry (entry = print minute + 1)
    spy = load_bars(["SPY"], "2025-01-28", pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d"),
                    timeframe="1Min", adjustment="raw", session="regular").frame
    s = spy.droplevel("symbol")["close"].sort_index()
    s.index = s.index.tz_convert("America/New_York").tz_localize(None)
    s = s[~s.index.duplicated()]
    entry = df.ts.dt.floor("min") + pd.Timedelta(minutes=1)
    now = s.reindex(entry).values
    before = s.reindex(entry - pd.Timedelta(minutes=15)).values
    df["spy_15"] = sgn * (now / before - 1) * 100
    # point-in-time IV rank within the name's own earlier alerts
    ranks = []
    for i, r in df.iterrows():
        prior = df.iv[(df.ticker == r.ticker) & (df.ts < r.ts)].dropna()
        ranks.append((prior < r.iv).mean() if len(prior) >= 5 and pd.notna(r.iv) else np.nan)
    df["iv_rank_pit"] = ranks
    # earlier badge alerts on the name that session: the alerter's own prior counts
    df["first_today"] = ((df.prior_same + df.prior_opp) == 0).astype(int)
    last = df.groupby(["ticker", "session"]).ts.shift(1)
    df["mins_since"] = ((df.ts - last) / pd.Timedelta(minutes=1)).fillna(390.0).clip(upper=390.0)
    return df


def walk(df: pd.DataFrame, label: str, k: int, alpha: float = 50.0):
    feats = [c for c in BASE + NEW if c in df]
    d = df.dropna(subset=[label]).copy()
    d["q"] = d.session.dt.to_period("Q")
    quarters = [q for q in sorted(d.q.unique()) if q >= pd.Period("2025Q3")]
    frames, chosen_log = [], []
    for q in quarters:
        tr = d[d.q < q]
        te = d[d.q == q]
        if len(tr) < 120 or not len(te):
            continue
        ic = pd.Series({c: spearmanr(tr[c], tr[label], nan_policy="omit").correlation
                        for c in feats if tr[c].notna().sum() > 60}).dropna()
        picks = list(ic.abs().sort_values(ascending=False).index[:k])
        trk = tr.dropna(subset=picks)
        tek = te.copy()
        tek[picks] = tek[picks].fillna(trk[picks].median())          # a missing feature scores as typical, not as absent
        m = make_pipeline(StandardScaler(), Ridge(alpha=alpha)).fit(trk[picks], trk[label])
        thr = float(np.median(m.predict(trk[picks])))
        tek["pred"] = m.predict(tek[picks])
        tek["taken"] = tek.pred >= thr
        frames.append(tek)
        chosen_log.append((str(q), len(trk), len(tek), picks, {p: round(float(ic[p]), 3) for p in picks}))
    return pd.concat(frames), chosen_log


def report(oos: pd.DataFrame, chosen_log, label: str, k: int):
    say(f"\n=== walk-forward · label {label} · top-{k} features chosen on each training window ===")
    say(f"  {'quarter':<8}{'train':>6}{'test':>6}  features chosen (train IC)")
    for q, ntr, nte, picks, ics in chosen_log:
        say(f"  {q:<8}{ntr:>6}{nte:>6}  " + ", ".join(f"{p} {ics[p]:+.2f}" for p in picks))
    say(f"\n  pooled out of sample · {len(oos)} signals · rank IC {spearmanr(oos.pred, oos[label]).correlation:+.3f}")
    say(f"  {'':<26}{'n':>5}{'mean %':>9}{'win':>6}{'95% CI':>22}")
    for lab, sel in (("all signals", oos), ("taken (forecast >= thr)", oos[oos.taken]),
                     ("passed", oos[~oos.taken])):
        s = AB.cluster_stats(sel[label].values, sel.week.values)
        say(f"  {lab:<26}{len(sel):>5}{s['mean']:>+9.3f}{s['pos']:>6.0%}   [{s['lo']:+.3f}, {s['hi']:+.3f}]")
    diff = oos.assign(d=np.where(oos.taken, oos[label], np.nan))
    a, b = oos[oos.taken], oos[~oos.taken]
    # difference of means, cluster bootstrap on the pooled sample
    rng = np.random.default_rng(11)
    u, inv = np.unique(oos.week.values, return_inverse=True)
    y, t = oos[label].values, oos.taken.values
    diffs = []
    for _ in range(2000):
        pick = rng.integers(0, len(u), len(u))
        mask = np.isin(inv, pick)
        w = np.bincount(inv[mask], minlength=len(u))[inv[mask]]        # cluster multiplicity
        yy, tt = y[mask], t[mask]
        diffs.append(yy[tt].mean() - yy[~tt].mean() if tt.any() and (~tt).any() else np.nan)
    lo, hi = np.nanpercentile(diffs, [2.5, 97.5])
    say(f"  taken minus passed        {a[label].mean() - b[label].mean():>+9.3f}        [{lo:+.3f}, {hi:+.3f}]"
        f"{'  *' if lo > 0 else ''}")
    say(f"\n  by quarter (taken vs passed, mean %):")
    say(f"  {'quarter':<8}{'n':>5}{'IC':>7}{'taken':>9}{'passed':>9}{'taken win':>11}")
    for q, g in oos.groupby("q"):
        ic = spearmanr(g.pred, g[label]).correlation if len(g) > 10 else np.nan
        tk, ps = g[g.taken], g[~g.taken]
        say(f"  {str(q):<8}{len(g):>5}{ic:>+7.2f}{tk[label].mean():>+9.3f}{ps[label].mean():>+9.3f}{(tk[label] > 0).mean():>11.0%}")
    say(f"\n  stacked with dte < 5, 30-minute hold:")
    for lab, sel in (("dte<5, all", oos[oos.dte < 5]), ("dte<5, taken", oos[(oos.dte < 5) & oos.taken]),
                     ("dte<5, passed", oos[(oos.dte < 5) & ~oos.taken]),
                     ("dte>=5, taken", oos[(oos.dte >= 5) & oos.taken])):
        if len(sel) < 10:
            continue
        s = AB.cluster_stats(sel["y30"].values, sel.week.values)
        say(f"  {lab:<26}{len(sel):>5}{s['mean']:>+9.3f}{s['pos']:>6.0%}   [{s['lo']:+.3f}, {s['hi']:+.3f}]")


def final_fit(df: pd.DataFrame, label: str, k: int, alpha: float = 50.0):
    feats = [c for c in BASE + NEW if c in df]
    d = df.dropna(subset=[label])
    ic = pd.Series({c: spearmanr(d[c], d[label], nan_policy="omit").correlation
                    for c in feats if d[c].notna().sum() > 60}).dropna()
    picks = list(ic.abs().sort_values(ascending=False).index[:k])
    dk = d.dropna(subset=picks)
    m = make_pipeline(StandardScaler(), Ridge(alpha=alpha)).fit(dk[picks], dk[label])
    sc, rg = m[0], m[1]
    spec = dict(label=label, features=picks, mean=sc.mean_.tolist(), scale=sc.scale_.tolist(),
                coef=rg.coef_.tolist(), intercept=float(rg.intercept_),
                threshold=float(np.median(m.predict(dk[picks]))), n=int(len(dk)),
                fitted_through=str(dk.session.max().date()),
                medians={p: float(dk[p].median()) for p in picks})
    MODEL.write_text(json.dumps(spec, indent=1))
    say(f"\n  final fit on all {len(dk)} signals -> {MODEL}")
    say("  " + ", ".join(f"{p} {c:+.3f}" for p, c in zip(picks, rg.coef_)) + f" · threshold {spec['threshold']:+.4f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="y30")
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--save-model", action="store_true",
                    help="write the all-data fit for a live scorer; off by default because the walk-forward does not license one")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    df = pd.read_parquet(FEATURES)
    df["session"] = pd.to_datetime(df.session)
    df = add_features(df)
    say(f"{len(df)} signals · {df.session.min():%Y-%m-%d} .. {df.session.max():%Y-%m-%d} · "
        f"new features present: " + ", ".join(f"{c} {df[c].notna().sum()}" for c in NEW))
    for label in (a.label, "y10") if a.label != "y10" else ("y10",):
        oos, log = walk(df, label, a.k)
        report(oos, log, label, a.k)
    if a.save_model:
        final_fit(df, a.label, a.k)
    (OUT / "ask_walkforward.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT / 'ask_walkforward.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
