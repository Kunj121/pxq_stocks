"""A realised-volatility model for SPY, and whether the sweep count adds to it.

The daily sweep count showed a t of about 2 on next-day SPY volatility after VIX and trailing
realised vol (`underlying_drift` follow-ups, 2026-10-08), but no out-of-sample gain on a
half-split. That test was underpowered on purpose: 459 sessions, one split. This is the proper
version. A HAR-style model (Corsi) in logs, with VIX and range-based volatility, is fitted on
SPY's full daily history (2016-) with expanding-window refits, so its skill is measured out of
sample over seven years. The sweep counts exist only from 2024-12; inside that window each
count is added to the base model's own out-of-sample forecast with an expanding refit, and the
gain is scored on the forecasts the augmented model would actually have made. Diebold-Mariano
on the loss differential decides it.

Targets (all in logs of variance):
    y1    next session's Parkinson variance,  log(h/l)^2 / (4 ln 2)
    y5    mean Parkinson variance over the next five sessions
    y5cc  close-to-close variance of the next five sessions (the noisier cross-check)

Base features at the close of t: log daily / 5-day / 22-day Parkinson variance, log VIX^2
(daily), the VIX-over-realised gap, the 5-day VIX change, today's return and |return|,
next-day weekday dummies.

TimesFM (optional, TIMESFM.md): if data/sweep_events/timesfm_forecasts.parquet exists, the
zero-shot TimesFM 3.0 forecast of each target enters as one more regressor, and every table
is reported against both the full base and the TimesFM-augmented base.

Counts (from the flow caches): ISO >= $1M and >= $250k under the entry screen, the vendor
badge at $1M (what the alerter screens), ETF/index prints at $1M, and the bullish share of
ISO premium. Each enters as a standardised log(1 + n).

    python research/sweep_events/vol_model.py

Outputs: data/sweep_events/vol_model.parquet (daily panel with forecasts),
out/sweep_events/vol_model.txt (the report).
"""
from __future__ import annotations

import glob
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE)]

import directional as D                    # noqa: E402
from backtest.data import load_bars        # noqa: E402

OUT_DIR = ROOT / "out" / "sweep_events"
STORE = ROOT / "data" / "sweep_events" / "vol_model.parquet"
VIX_CSV = ROOT / "research" / "regime_detection" / "raw" / "vix_history.csv"
BADGE_DIR = ROOT / "data" / "badge_flow"
TFM_STORE = ROOT / "data" / "sweep_events" / "timesfm_forecasts.parquet"   # timesfm_forecast.py; TIMESFM.md
TFM_CUTOFF = "2023-12-01"         # TimesFM 3.0 pretraining data ends ~Nov 2023; sessions from here are clean of it
OOS_START = "2019-01-02"          # three years of training before the first out-of-sample forecast
BURN_IN = 120                     # sessions of the flow window before the count's coefficient is used
NW_LAG = 5
BASE = ["lrv1", "lrv5", "lrv22", "lvix2", "dvix5", "r", "absr", "dow0", "dow1", "dow2", "dow3"]   # no gap: lvix2 - lrv22 is collinear
HAR = ["lrv1", "lrv5", "lrv22"]
COUNTS = ["iso1m", "iso250k", "badge1m", "etf1m", "bull_share"]
TFM_COL = {"y1": "tfm1", "y5": "tfm5", "y5cc": "tfm5"}   # the TimesFM forecast of each target
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


# ---------------------------------------------------------------------- panel
def build_panel() -> pd.DataFrame:
    spy = load_bars(["SPY"], "2016-01-01", timeframe="1Day").frame.xs("SPY", level="symbol")[["open", "high", "low", "close"]].sort_index()
    spy.index = spy.index.tz_convert("America/New_York").tz_localize(None).normalize()
    vix = pd.read_csv(VIX_CSV, parse_dates=["DATE"]).set_index("DATE")["CLOSE"]
    d = spy.copy()
    d["r"] = np.log(d.close).diff()
    d["absr"] = d.r.abs()
    pv = (np.log(d.high / d.low) ** 2 / (4 * np.log(2))).clip(lower=1e-8)
    d["rv1"] = pv
    d["rv5"] = pv.rolling(5).mean()
    d["rv22"] = pv.rolling(22).mean()
    d["vix"] = vix.reindex(d.index).ffill()
    d["vix2"] = (d.vix / 100) ** 2 / 252
    d["lrv1"], d["lrv5"], d["lrv22"], d["lvix2"] = np.log(d.rv1), np.log(d.rv5), np.log(d.rv22), np.log(d.vix2)
    d["gap"] = d.lvix2 - d.lrv22
    d["dvix5"] = np.log(d.vix / d.vix.shift(5))
    nxt = pd.Series(d.index, index=d.index).shift(-1)
    dow = pd.to_datetime(nxt).dt.dayofweek
    for k in range(4):
        d[f"dow{k}"] = (dow == k).astype(float)
    # targets
    d["y1"] = np.log(pv.shift(-1))
    fwd5 = np.full(len(d), np.nan)
    cc5 = np.full(len(d), np.nan)
    pvv, rr = pv.values, d.r.values
    for i in range(len(d) - 5):
        fwd5[i] = pvv[i + 1:i + 6].mean()
        cc5[i] = np.var(rr[i + 1:i + 6], ddof=1)
    d["y5"] = np.log(fwd5)
    d["y5cc"] = np.log(np.clip(cc5, 1e-8, None))
    return d


def add_timesfm(d: pd.DataFrame) -> pd.DataFrame:
    """TimesFM 3.0 zero-shot forecasts of log Parkinson variance (timesfm_forecast.py) as features; NaN if no cache."""
    d["tfm1"] = np.nan; d["tfm5"] = np.nan
    if TFM_STORE.exists():
        t = pd.read_parquet(TFM_STORE).reindex(d.index)
        d["tfm1"] = t.f1
        d["tfm5"] = np.log(np.exp(t[["f1", "f2", "f3", "f4", "f5"]]).mean(axis=1))   # log of the mean forward variance, as y5 is defined
    return d


def add_counts(d: pd.DataFrame) -> pd.DataFrame:
    flow = D.load()
    tr = D.triggers(flow, premium=250_000)
    def per_session(frame):
        c = frame.groupby("session").size(); c.index = pd.to_datetime(c.index); return c
    d["iso250k"] = per_session(tr).reindex(d.index)
    d["iso1m"] = per_session(tr[tr.premium >= 1e6]).reindex(d.index)
    bull = tr[tr.direction == "BULL"].groupby("session").premium.sum(); bear = tr[tr.direction == "BEAR"].groupby("session").premium.sum()
    share = (bull / (bull.add(bear, fill_value=0))); share.index = pd.to_datetime(share.index)
    d["bull_share"] = share.reindex(d.index)
    etf = flow[(flow.premium >= 1e6) & flow.absdelta.between(0.3, 0.7) & flow.direction.notna() & D.is_fund(flow)]
    d["etf1m"] = per_session(etf).reindex(d.index)
    files = sorted(glob.glob(str(BADGE_DIR / "*.parquet")))
    if files:
        bf = pd.concat([pd.read_parquet(f).assign(session=Path(f).stem) for f in files], ignore_index=True)
        bf["absdelta"] = bf["greeks.delta"].abs(); bf["direction"] = D.direction(bf)
        bf = bf[(bf.premium >= 1e6) & bf.absdelta.between(0.3, 0.7) & bf.direction.notna() & ~D.is_fund(bf)]
        d["badge1m"] = per_session(bf).reindex(d.index)
    else:
        d["badge1m"] = np.nan
    lo, hi = pd.Timestamp(flow.session.min()), pd.Timestamp(flow.session.max())
    inwin = (d.index >= lo) & (d.index <= hi)
    for c in ("iso250k", "iso1m", "etf1m", "badge1m"):
        d.loc[inwin, c] = d.loc[inwin, c].fillna(0.0)
        d[c + "_z"] = np.nan
        x = np.log1p(d.loc[inwin, c]); d.loc[inwin, c + "_z"] = (x - x.mean()) / x.std()
    s = d.loc[inwin, "bull_share"].fillna(0.5); d.loc[inwin, "bull_share_z"] = (s - s.mean()) / s.std()
    d["in_window"] = inwin
    return d


# ------------------------------------------------------------------ estimation
def nw_ols(y, X, lag=NW_LAG):
    X = np.column_stack([np.ones(len(y)), X])
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    e = y - X @ b
    XtX_inv = np.linalg.inv(X.T @ X)
    S = (X * e[:, None]).T @ (X * e[:, None])
    for L in range(1, lag + 1):
        w = 1 - L / (lag + 1)
        G = (X[L:] * e[L:, None]).T @ (X[:-L] * e[:-L, None])
        S += w * (G + G.T)
    se = np.sqrt(np.diag(XtX_inv @ S @ XtX_inv))
    return b, b / se, 1 - e.var() / y.var()


def expanding_forecast(df: pd.DataFrame, y: str, cols: list[str], start: str, refit_every: int = 1) -> pd.Series:
    """Out-of-sample forecasts: at each t >= start, fit on every complete row strictly before t."""
    rows = df.dropna(subset=[y] + cols)
    X_all = np.column_stack([np.ones(len(rows))] + [rows[c].values for c in cols])
    y_all = rows[y].values
    idx = rows.index
    pred = pd.Series(np.nan, index=df.index)
    first = int(np.searchsorted(idx.values, np.datetime64(pd.Timestamp(start))))
    b = None
    for i in range(first, len(rows)):
        if b is None or (i - first) % refit_every == 0:
            b = np.linalg.lstsq(X_all[:i], y_all[:i], rcond=None)[0]
        pred.iloc[df.index.get_loc(idx[i])] = X_all[i] @ b
    # rows missing the target at the very end still get a forecast from the last fit
    tail = df[(df.index > idx[-1])].dropna(subset=cols)
    if len(tail) and b is not None:
        Xt = np.column_stack([np.ones(len(tail))] + [tail[c].values for c in cols])
        pred.loc[tail.index] = Xt @ b
    return pred


def expanding_mean(df: pd.DataFrame, y: str, start: str) -> pd.Series:
    s = df[y]
    m = s.expanding().mean().shift(1)
    m[m.index < pd.Timestamp(start)] = np.nan
    return m


def losses(y: pd.Series, pred: pd.Series) -> pd.DataFrame:
    j = pd.concat([y, pred], axis=1, keys=["y", "p"]).dropna()
    e = j.y - j.p
    ratio = np.exp(j.y - j.p)                      # realised variance / forecast variance
    return pd.DataFrame({"se": e ** 2, "ae": e.abs(), "qlike": ratio - np.log(ratio) - 1}, index=j.index)


def summarise(y: pd.Series, pred: pd.Series, bench: pd.Series, label: str) -> dict:
    L = losses(y, pred); B = losses(y, bench)
    j = L.join(B, rsuffix="_b", how="inner")
    r2 = 1 - j.se.sum() / j.se_b.sum()
    return dict(model=label, n=len(j), rmse=np.sqrt(j.se.mean()), mae=j.ae.mean(), qlike=j.qlike.mean(), r2_oos=r2)


def dm_test(y: pd.Series, pred_a: pd.Series, pred_b: pd.Series, loss: str = "se", lag: int = NW_LAG) -> tuple[float, float, int]:
    """Diebold-Mariano: mean of (loss_a - loss_b) with a Newey-West t. Negative favours a."""
    La, Lb = losses(y, pred_a), losses(y, pred_b)
    j = La[[loss]].join(Lb[[loss]], rsuffix="_b", how="inner")
    dlt = (j[loss] - j[loss + "_b"]).values
    m = dlt.mean(); e = dlt - m
    S = (e @ e)
    for L in range(1, lag + 1):
        S += 2 * (1 - L / (lag + 1)) * (e[L:] @ e[:-L])
    se = np.sqrt(S) / len(dlt)
    return m, m / se, len(dlt)


# ------------------------------------------------------------------------ main
def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True); STORE.parent.mkdir(parents=True, exist_ok=True)
    d = add_counts(add_timesfm(build_panel()))
    win = d[d.in_window]
    have_tfm = bool(d.tfm5.notna().any())
    bases = [("base", "full base")] + ([("tfm", "full base + TimesFM")] if have_tfm else [])
    say(f"SPY {d.index.min().date()} .. {d.index.max().date()} · {len(d)} sessions · flow window {win.index.min().date()} .. {win.index.max().date()} ({len(win)} sessions)")

    # ------------------------------------------------ 1. base model, in sample
    say("\n=== 1. The base model, full history, Newey-West t (5 lags) ===")
    names = ["const"] + BASE
    for y in ("y1", "y5", "y5cc"):
        rows = d.dropna(subset=[y] + BASE)
        b, t, r2 = nw_ols(rows[y].values, np.column_stack([rows[c].values for c in BASE]))
        say(f"  target {y:<5} n {len(rows)} · R² {r2:.3f} · " + " · ".join(f"{n} {bb:+.2f} (t {tt:+.1f})" for n, bb, tt in zip(names[1:], b[1:], t[1:]) if not n.startswith("dow")))
        if have_tfm:
            cols = BASE + [TFM_COL[y]]
            rows = d.dropna(subset=[y] + cols)
            b, t, r2 = nw_ols(rows[y].values, np.column_stack([rows[c].values for c in cols]))
            k22, kv = BASE.index("lrv22") + 1, BASE.index("lvix2") + 1
            say(f"    + TimesFM  n {len(rows)} · R² {r2:.3f} · tfm {b[-1]:+.2f} (t {t[-1]:+.1f}) · lrv22 {b[k22]:+.2f} (t {t[k22]:+.1f}) · lvix2 {b[kv]:+.2f} (t {t[kv]:+.1f})")

    # ------------------------------------------------ 2. base model, out of sample 2019-
    say(f"\n=== 2. Out of sample from {OOS_START}, expanding window, refit daily · R² is against the expanding historical mean ===")
    preds = {}
    for y in ("y1", "y5", "y5cc"):
        bench = expanding_mean(d, y, OOS_START)
        p_har = expanding_forecast(d, y, HAR, OOS_START)
        p_vix = expanding_forecast(d, y, ["lvix2"], OOS_START)
        p_harvix = expanding_forecast(d, y, HAR + ["lvix2"], OOS_START)
        p_base = expanding_forecast(d, y, BASE, OOS_START)
        preds[y] = dict(bench=bench, har=p_har, vix=p_vix, harvix=p_harvix, base=p_base)
        say(f"\n  target {y}")
        say(f"  {'model':<22}{'n':>6}{'RMSE':>8}{'MAE':>8}{'QLIKE':>8}{'OOS R²':>8}")
        for lab, p in (("historical mean", bench), ("HAR (rv1,5,22)", p_har), ("VIX only", p_vix), ("HAR + VIX", p_harvix), ("full base", p_base)):
            s = summarise(d[y], p, bench, lab)
            say(f"  {s['model']:<22}{s['n']:>6}{s['rmse']:>8.3f}{s['mae']:>8.3f}{s['qlike']:>8.3f}{s['r2_oos']:>8.3f}")
        m, t, n = dm_test(d[y], p_base, p_harvix)
        say(f"  DM full base vs HAR+VIX: Δ squared error {m:+.4f} (t {t:+.2f}) · negative favours the full base")
        d[f"f_base_{y}"] = p_base
        d[f"f_harvix_{y}"] = p_harvix
        if have_tfm:
            p_tfm = expanding_forecast(d, y, BASE + [TFM_COL[y]], OOS_START)
            s = summarise(d[y], p_tfm, bench, "full base + TimesFM")
            say(f"  {s['model']:<22}{s['n']:>6}{s['rmse']:>8.3f}{s['mae']:>8.3f}{s['qlike']:>8.3f}{s['r2_oos']:>8.3f}")
            m, t, n = dm_test(d[y], p_tfm, p_base); _, tq, _ = dm_test(d[y], p_tfm, p_base, loss="qlike")
            late = d.index >= pd.Timestamp(TFM_CUTOFF)
            m2, t2, n2 = dm_test(d[y][late], p_tfm[late], p_base[late]); _, tq2, _ = dm_test(d[y][late], p_tfm[late], p_base[late], loss="qlike")
            say(f"  DM + TimesFM vs full base: Δ squared error {m:+.4f} (t {t:+.2f}) · QLIKE t {tq:+.2f} · "
                f"from {TFM_CUTOFF} (after TimesFM's pretraining data, {n2} sessions): t {t2:+.2f}, QLIKE t {tq2:+.2f}")
            d[f"f_tfm_{y}"] = p_tfm

    win = d[d.in_window]            # re-slice: the forecasts were attached after the first slice
    # ------------------------------------------------ 3. counts inside the flow window, in sample
    say(f"\n=== 3. Inside the flow window: the count beside the base model's own OUT-OF-SAMPLE forecast, Newey-West t ===")
    say("  (y = a + b·forecast + c·count; the forecast already carries VIX, HAR and the range, so c is the increment)")
    for y, (key, label) in [(y, kl) for y in ("y1", "y5", "y5cc") for kl in bases]:
        f = f"f_{key}_{y}"
        say(f"\n  target {y} · against {label}")
        rows = win.dropna(subset=[y, f])
        b0, t0, r20 = nw_ols(rows[y].values, rows[[f]].values)
        say(f"  {'forecast alone':<16} n {len(rows)} · b {b0[1]:+.2f} (t {t0[1]:+.1f}) · R² {r20:.3f}")
        for c in COUNTS:
            cz = c + "_z"
            rr = win.dropna(subset=[y, f, cz])
            b, t, r2 = nw_ols(rr[y].values, rr[[f, cz]].values)
            say(f"  {'+ ' + c:<16} n {len(rr)} · count {b[2]:+.3f} log-var per sd (t {t[2]:+.2f}) · ΔR² {r2 - r20:+.3f}")
        rr = win.dropna(subset=[y, f] + [c + "_z" for c in COUNTS])
        b, t, r2 = nw_ols(rr[y].values, rr[[f] + [c + "_z" for c in COUNTS]].values)
        say(f"  {'+ all counts':<16} n {len(rr)} · ΔR² {r2 - r20:+.3f} · " + " · ".join(f"{c} t {tt:+.1f}" for c, tt in zip(COUNTS, t[2:])))

    # ------------------------------------------------ 4. counts, out of sample within the window
    say(f"\n=== 4. Out of sample inside the window: expanding refit after a {BURN_IN}-session burn-in, forecast = base forecast re-calibrated (+ count) ===")
    say("  Diebold-Mariano on squared error, negative favours the model with the count")
    for y, (key, label) in [(y, kl) for y in ("y1", "y5", "y5cc") for kl in bases]:
        f = f"f_{key}_{y}"
        w = win.dropna(subset=[f]).copy()
        start = w.index[BURN_IN]
        p_recal = expanding_forecast(w, y, [f], str(start.date()))
        say(f"\n  target {y} · against {label} · scored on {int(p_recal.notna().sum())} sessions from {start.date()}")
        s0 = summarise(w[y], p_recal, w[f], "base, re-calibrated")
        s_raw = summarise(w[y], w[f], w[f], "base, as forecast")
        say(f"  {'base, as forecast':<24} RMSE {s_raw['rmse']:.3f}  MAE {s_raw['mae']:.3f}  QLIKE {s_raw['qlike']:.3f}")
        say(f"  {'base, re-calibrated':<24} RMSE {s0['rmse']:.3f}  MAE {s0['mae']:.3f}  QLIKE {s0['qlike']:.3f}")
        for c in COUNTS:
            cz = c + "_z"
            p_aug = expanding_forecast(w, y, [f, cz], str(start.date()))
            s = summarise(w[y], p_aug, w[f], c)
            m, t, n = dm_test(w[y], p_aug, p_recal)
            say(f"  {'+ ' + c:<24} RMSE {s['rmse']:.3f}  MAE {s['mae']:.3f}  QLIKE {s['qlike']:.3f} · DM Δse {m:+.4f} (t {t:+.2f})")
        p_all = expanding_forecast(w, y, [f] + [c + "_z" for c in COUNTS], str(start.date()))
        s = summarise(w[y], p_all, w[f], "all"); m, t, n = dm_test(w[y], p_all, p_recal)
        say(f"  {'+ all counts':<24} RMSE {s['rmse']:.3f}  MAE {s['mae']:.3f}  QLIKE {s['qlike']:.3f} · DM Δse {m:+.4f} (t {t:+.2f})")
        tag = "" if key == "base" else "tfm"
        d.loc[w.index, f"f_{tag}recal_{y}"] = p_recal
        d.loc[w.index, f"f_{tag}iso1m_{y}"] = expanding_forecast(w, y, [f, "iso1m_z"], str(start.date()))

    # ------------------------------------------------ 5. what the base model is worth, in vol points
    say("\n=== 5. Scale: the base model's next-5-session forecast against what happened, flow window, annualised vol points ===")
    w = d[d.in_window].dropna(subset=["y5", "f_base_y5"])
    fc = np.sqrt(np.exp(w.f_base_y5) * 252) * 100; rl = np.sqrt(np.exp(w.y5) * 252) * 100; vx = w.vix
    say(f"  mean forecast {fc.mean():.1f} · mean realised {rl.mean():.1f} · mean VIX {vx.mean():.1f} · "
        f"corr(forecast, realised) {np.corrcoef(fc, rl)[0,1]:.2f} · corr(VIX, realised) {np.corrcoef(vx, rl)[0,1]:.2f}")
    say(f"  mean |forecast − realised| {np.abs(fc - rl).mean():.1f} vol points · mean |VIX − realised| {np.abs(vx - rl).mean():.1f}")
    say(f"  realised below VIX on {(rl < vx).mean():.0%} of sessions (the variance risk premium) · mean VIX − realised {(vx - rl).mean():+.1f} points")

    d.to_parquet(STORE)
    (OUT_DIR / "vol_model.txt").write_text("\n".join(_report))
    say(f"\npanel -> {STORE}\nreport -> {OUT_DIR / 'vol_model.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
