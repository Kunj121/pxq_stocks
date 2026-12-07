"""The gate for an ML exit: does anything observable predict the next 10 minutes?

An exit model is a continuation-value regression - at each minute, "from here,
is the next stretch favourable?" - and it can only beat a clock if some feature
at that moment carries information about the forward path. `stopping.md` found
on the option population that fitting an exit made it worse out of sample. This
is the same gate on the ASK / dte < 14 minute-level population, built before any
model is, so the model is only built if the gate passes.

Three layers of features at the ENTRY minute, every one knowable then:

    print      premium, size, dte, |delta|, IV, vol/OI, right, side, trade type,
               minute of day, prior same-direction and opposite prints that session
    tape       stock's return over the prior 5/15/30 min, position in the day's
               range so far, prior-30-min realised vol, volume in the last 5 min
               against the prior 25, the print's spot against the prior close
    cross      the name's trailing 20-day sigma

Labels: signed forward return at +10 and +30 minutes from entry. Screen: Spearman
rank IC per feature, on each half of the sample separately; then a gradient-
boosted regressor trained on the first 60% of sessions and scored on the last 40%,
read as a trading policy (trade only when the forecast clears a threshold).

    python research/sweep_events/ask_features.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "quantdata")]

import alert_bursts as AB                  # noqa: E402
import ask_exits as AX                     # noqa: E402
import sweep_alerts as SA                  # noqa: E402

OUT = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "ask_features.parquet"
WINDOWS = ROOT / "data" / "sweep_events" / "ask_signal_windows.parquet"
FILLS = ROOT / "data" / "sweep_events" / "ask_portfolio.parquet"
LABELS = ("y10", "y30")
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


def print_features() -> pd.DataFrame:
    """Every ASK/dte<14/single-leg alert with its print-level features and the
    same-session prior flow, point in time."""
    rows = []
    for path in sorted(AB.CACHE.glob("*.parquet")):
        flow = pd.read_parquet(path)
        if not len(flow):
            continue
        flow = SA.prepare(flow)
        hits = SA.screen(flow, **AB.SCREEN)
        if not len(hits):
            continue
        hits = hits[(hits.tradeSideCode == "ASK") & (hits.dte < 14)
                    & ~hits.tradeType.fillna("").str.startswith(AB.MULTI_PREFIXES)]
        if not len(hits):
            continue
        # prior prints this session on the same name, by direction, strictly before the print
        flow = flow.sort_values("ts")
        for h in hits.itertuples():
            prior = flow[(flow.ticker == h.ticker) & (flow.ts < h.ts)]
            same = int((prior.direction == h.direction).sum())
            opp = int((prior.direction.notna() & (prior.direction != h.direction)).sum())
            rows.append(dict(
                ticker=h.ticker, ts=h.ts, session=pd.Timestamp(h.session), direction=h.direction,
                premium=float(h.premium), size=float(h.size), dte=float(h.dte),
                absdelta=float(h.absdelta), iv=float(h.impliedVolatility) if pd.notna(h.impliedVolatility) else np.nan,
                vol_oi=float(h.vol_oi) if pd.notna(h.vol_oi) else np.nan,
                is_call=int(h.contractType == "CALL"), is_iso=int(h.tradeType == "ISO"),
                is_auct=int(str(h.tradeType).startswith("AUCT")),
                prior_same=same, prior_opp=opp, spot=float(h.stockPrice),
            ))
    f = pd.DataFrame(rows)
    f["ts"] = pd.to_datetime(f.ts, utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    f["minute_of_day"] = f.ts.dt.hour * 60 + f.ts.dt.minute
    f["log_premium"] = np.log(f.premium)
    return f


def tape_features(f: pd.DataFrame) -> pd.DataFrame:
    """Pre-entry path features from the cached per-trade minute windows."""
    fills = pd.read_parquet(FILLS)
    fills = fills[(fills.taken == True) & (fills.hold == 10)].copy()        # noqa: E712
    fills["ts"] = pd.to_datetime(fills.ts).dt.tz_convert("America/New_York").dt.tz_localize(None)
    fills = fills.sort_values("entry_ts").reset_index(drop=True)
    fills["trade_id"] = fills.index
    w = pd.read_parquet(WINDOWS)
    rows = []
    for t in fills.itertuples():
        ww = w[w.trade_id == t.trade_id].sort_values("ts")
        entry = pd.Timestamp(t.entry_ts)
        pre = ww[ww.ts <= entry]
        if len(pre) < 16:
            continue
        c, v = pre.close.values, pre.volume.values
        sgn = 1 if t.direction == "BULL" else -1
        r = np.diff(np.log(c))
        rows.append(dict(
            ticker=t.ticker, ts=t.ts,
            ret_5=sgn * (c[-1] / c[-6] - 1) * 100,
            ret_15=sgn * (c[-1] / c[-16] - 1) * 100,
            ret_30=sgn * (c[-1] / c[0] - 1) * 100 if len(c) >= 31 else np.nan,
            rvol_30=float(np.std(r[-30:]) * 100 * np.sqrt(390)),
            range_pos=sgn * ((c[-1] - c.min()) / (c.max() - c.min()) - 0.5) * 2 if c.max() > c.min() else 0.0,
            vol_ratio=float(v[-5:].mean() / v[:-5].mean()) if v[:-5].mean() > 0 else np.nan,
        ))
    return pd.DataFrame(rows)


def labels() -> pd.DataFrame:
    (C, H, L, V), meta = AX.load_paths()
    out = meta[["ticker", "ts", "week"]].copy()
    out["ts"] = pd.to_datetime(out.ts).dt.tz_convert("America/New_York").dt.tz_localize(None)
    out["y10"], out["y30"] = C[10].values, C[30].values
    out["mfe30"] = H.iloc[:, 1:31].max(axis=1).values
    return out


def ic_table(df: pd.DataFrame, feats, label: str):
    mid = df.session.quantile(0.5)
    say(f"\n  Spearman IC against {label}  (first half to {mid:%Y-%m-%d}, second half after)")
    say(f"  {'feature':<16}{'n':>6}{'IC all':>9}{'IC 1st':>9}{'IC 2nd':>9}{'p all':>9}")
    rows = []
    for c in feats:
        ok = df[c].notna() & df[label].notna()
        if ok.sum() < 50:
            continue
        a = spearmanr(df.loc[ok, c], df.loc[ok, label])
        h1 = ok & (df.session <= mid); h2 = ok & (df.session > mid)
        r1 = spearmanr(df.loc[h1, c], df.loc[h1, label]).correlation if h1.sum() > 30 else np.nan
        r2 = spearmanr(df.loc[h2, c], df.loc[h2, label]).correlation if h2.sum() > 30 else np.nan
        rows.append((c, ok.sum(), a.correlation, r1, r2, a.pvalue))
    for c, n, r, r1, r2, p in sorted(rows, key=lambda x: -abs(x[2])):
        flag = " *" if p < 0.05 and np.sign(r1) == np.sign(r2) else ""
        say(f"  {c:<16}{n:>6}{r:>+9.3f}{r1:>+9.3f}{r2:>+9.3f}{p:>9.3f}{flag}")
    say("  * = p < 0.05 and the same sign in both halves")


def gbm_gate(df: pd.DataFrame, feats, label: str):
    from sklearn.ensemble import HistGradientBoostingRegressor
    d = df.dropna(subset=[label]).sort_values("session")
    cut = d.session.quantile(0.6)
    tr, te = d[d.session <= cut], d[d.session > cut]
    X_tr, X_te = tr[feats].values, te[feats].values
    m = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.03, max_iter=300,
                                      min_samples_leaf=40, l2_regularization=1.0, random_state=11)
    m.fit(X_tr, tr[label].values)
    p_tr, p_te = m.predict(X_tr), m.predict(X_te)
    ic_tr = spearmanr(p_tr, tr[label]).correlation
    ic_te = spearmanr(p_te, te[label]).correlation
    say(f"\n  Gradient boosting -> {label} · train {len(tr)} signals to {cut:%Y-%m-%d}, test {len(te)} after")
    say(f"    rank IC   train {ic_tr:+.3f}   test {ic_te:+.3f}")
    base = te[label].mean()
    say(f"    policy on the test half, mean signed return % (n):")
    say(f"      trade everything            {base:+.3f}  ({len(te)})")
    for q in (0.5, 0.7, 0.9):
        thr = np.quantile(p_te, q)
        sel = te[p_te >= thr]
        s = AB.cluster_stats(sel[label].values, sel.week.values)
        say(f"      top {100 - q * 100:.0f}% of forecasts{'':<10}{s['mean']:+.3f}  ({len(sel)})   CI [{s['lo']:+.3f}, {s['hi']:+.3f}]")
    sel = te[p_te < np.quantile(p_te, 0.3)]
    say(f"      bottom 30% of forecasts     {sel[label].mean():+.3f}  ({len(sel)})   <- should be the worst if the model knows anything")
    imp = pd.Series(m.feature_importances_ if hasattr(m, "feature_importances_") else np.nan, index=feats)
    return m


def linear_gate(df: pd.DataFrame, feats, label: str, k: int = 4):
    """A ridge on the k features with the largest |IC| **on the training half only**.

    The boosted model memorises; a small linear model is the honest test of whether
    the univariate tilts add up to anything. Selecting the features on the full
    sample inflates this by about 2x - it was tried - so the selection is train-only.
    """
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    d = df.dropna(subset=[label]).sort_values("session")
    cut = d.session.quantile(0.6)
    tr, te = d[d.session <= cut], d[d.session > cut]
    ic = pd.Series({c: spearmanr(tr[c], tr[label], nan_policy="omit").correlation for c in feats}).dropna()
    chosen = list(ic.abs().sort_values(ascending=False).index[:k])
    trk, tek = tr.dropna(subset=chosen), te.dropna(subset=chosen)
    m = make_pipeline(StandardScaler(), Ridge(alpha=50.0)).fit(trk[chosen], trk[label])
    p = m.predict(tek[chosen])
    say(f"\n  Ridge on the top-{k} train-half features -> {label}: {chosen}")
    say(f"    test rank IC {spearmanr(p, tek[label]).correlation:+.3f}")
    for lab, sel in (("trade everything", tek), ("top half of forecasts", tek[p >= np.median(p)]),
                     ("bottom half of forecasts", tek[p < np.median(p)])):
        st = AB.cluster_stats(sel[label].values, sel.week.values)
        say(f"    {lab:<28}{st['mean']:+.3f}%  CI [{st['lo']:+.3f}, {st['hi']:+.3f}]  win {st['pos']:.0%}  n={len(sel)}")


def exit_gate():
    """The exit model proper: at minute t of the trade, do in-trade features forecast
    the next 10 minutes, and does exiting on that forecast beat a clock out of sample?"""
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    (C, H, L, V), meta = AX.load_paths()
    meta = meta.reset_index(drop=True)
    sess = pd.to_datetime(meta.ts).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    cv, hv, lv, vv = C.values, H.values, L.values, V.fillna(0).values
    rows = []
    for i in range(len(C)):
        for t in range(3, 31):
            if np.isnan(cv[i, t]) or np.isnan(cv[i, t + 10]):
                continue
            vbar = vv[i, 1:t + 1].mean()
            rows.append(dict(sig=i, t=t, week=meta.week[i], session=sess[i], dte=meta.dte[i],
                             upnl=cv[i, t], mfe=hv[i, 1:t + 1].max(), mae=lv[i, 1:t + 1].min(),
                             mom3=cv[i, t] - cv[i, t - 3], mom1=cv[i, t] - cv[i, t - 1],
                             off_peak=hv[i, 1:t + 1].max() - cv[i, t],
                             vol_trend=vv[i, t - 2:t + 1].mean() / vbar if vbar > 0 else np.nan,
                             y=cv[i, t + 10] - cv[i, t]))
    P = pd.DataFrame(rows).dropna()
    feats = ["upnl", "mfe", "mae", "mom3", "mom1", "off_peak", "vol_trend", "t", "dte"]
    cut = P.session.quantile(0.6)
    tr, te = P[P.session <= cut], P[P.session > cut]
    m = make_pipeline(StandardScaler(), Ridge(alpha=200.0)).fit(tr[feats], tr.y)
    p = m.predict(te[feats])
    say(f"\n  In-trade features at minute t -> the next 10 minutes · {len(P):,} rows from {P.sig.nunique()} signals")
    say(f"    rank IC   train {spearmanr(m.predict(tr[feats]), tr.y).correlation:+.3f}   test {spearmanr(p, te.y).correlation:+.3f}")
    te = te.assign(pred=p)
    sigs = te.sig.unique()
    pol, h10, h30, held = [], [], [], []
    for s_ in sigs:
        g = te[te.sig == s_].sort_values("t")
        ex = g[g.pred < 0].t.min()
        ex = 30 if np.isnan(ex) else int(ex)
        pol.append(cv[int(s_), ex]); held.append(ex); h10.append(cv[int(s_), 10]); h30.append(cv[int(s_), 30])
    wk = meta.week.values[sigs.astype(int)]
    say("    policy on the test signals:")
    for lab, v in (("model exit (first negative forecast, cap 30m)", pol), ("hold 10m", h10), ("hold 30m", h30)):
        st = AB.cluster_stats(np.array(v, float), wk)
        say(f"      {lab:<46}{st['mean']:+.3f}%  CI [{st['lo']:+.3f}, {st['hi']:+.3f}]  win {st['pos']:.0%}  n={st['n']}")
    say(f"      model median hold {np.median(held):.0f} min")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    pf = print_features()
    tf = tape_features(pf)
    lb = labels()
    df = pf.merge(tf, on=["ticker", "ts"], how="left").merge(lb, on=["ticker", "ts"], how="inner")
    # the name's trailing sigma, from the daily frames the burst study already builds
    dly = AB.daily_frames(sorted(set(df.ticker)), "2024-10-01",
                          pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d"))
    df["sig20"] = [float(dly[t].sig20.get(pd.Timestamp(s).normalize(), np.nan)) * 100 if t in dly else np.nan
                   for t, s in zip(df.ticker, df.session)]
    df["prev_close_ret"] = [sgn * (sp / dly[t].close.shift(1).get(pd.Timestamp(s).normalize(), np.nan) - 1) * 100
                            if t in dly else np.nan
                            for t, s, sp, sgn in zip(df.ticker, df.session, df.spot, np.where(df.direction == "BULL", 1, -1))]
    df.to_parquet(STORE, index=False)
    say(f"{len(df)} signals with labels · {df.ret_5.notna().sum()} with pre-entry tape features · "
        f"{df.session.min():%Y-%m-%d} .. {df.session.max():%Y-%m-%d} -> {STORE}")

    feats = ["log_premium", "size", "dte", "absdelta", "iv", "vol_oi", "is_call", "is_iso", "is_auct",
             "prior_same", "prior_opp", "minute_of_day", "ret_5", "ret_15", "ret_30", "rvol_30",
             "range_pos", "vol_ratio", "sig20", "prev_close_ret"]
    say("\n=== 1. Univariate screen: does any entry-time feature rank the next 10 / 30 minutes? ===")
    for lab in LABELS:
        ic_table(df, feats, lab)

    say("\n=== 2. The gate: a boosted model on all features, trained on the first 60% of sessions ===")
    say("  If the test-half rank IC is ~0 and the top-decile forecasts are not better than trading everything,")
    say("  there is no continuation value to learn and an exit model would be fitting noise.")
    for lab in LABELS:
        gbm_gate(df, feats, lab)

    say("\n=== 3. The same gate with a small linear model, features chosen on the training half ===")
    for lab in LABELS:
        linear_gate(df, feats, lab)

    say("\n=== 4. The exit gate: can anything seen DURING the trade forecast the next 10 minutes? ===")
    exit_gate()
    (OUT / "ask_features.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT / 'ask_features.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
