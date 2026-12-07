"""Do the news scores mean anything? Score the wire, measure each headline's move, fit and test.

    python research/news_scores/study.py

Inputs (see pull_wire.py and the README): data/news_scores/wire.parquet,
bars5/<SYM>.parquet (5-min, extended, split+div adjusted), daily.parquet.

Outputs: data/news_scores/events.parquet (one row per headline x ticker, with
scores and measured moves), impact_table.json (the fit the live scorer reads),
and the numbers printed for REPORT.md.

Measurement
-----------
p0  = close of the last 5-min bar that finished at or before publication
p1  = the regular-session close that ends the reaction window: the same day's
      if published before 16:00 on a session day, else the next session's
abn = r_name − β·r_QQQ over [p0, p1];  z = abn / σ
β   = 60-session OLS on daily returns, σ = 20-session sd of daily abnormal
      returns, both ending the session BEFORE publication (no lookahead)
drift: abnormal return from p1's close over the next 5 sessions, / (σ·√5)

Train 2024-01-01..2025-12-31, test 2026-01-01 on. Every headline about the
same ticker with the same p1 shares one price move, so standard errors are
clustered on (ticker, p1 date).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "research" / "quantdata"))
import news_score as S  # noqa: E402

D = REPO / "data" / "news_scores"
WATCH = ["NVDA", "NBIS", "NTSK", "CBRS", "NET", "AVGO", "PANW"]
TRAIN_END = pd.Timestamp("2025-12-31 23:59", tz="America/New_York")
BETA_N, SIG_N, DRIFT_N = 60, 20, 5


# -- scoring, chronological so prev_pt is point-in-time -------------------------------
def score_wire() -> pd.DataFrame:
    wire = pd.read_parquet(D / "wire.parquet").sort_values("ts_ms")
    last_pt: dict[tuple[str, str], float] = {}
    rows = []
    for r in wire.itertuples():
        tags = [t.split(":")[0] for t in r.tickers.split(";") if t]
        mine = [t for t in tags if t in WATCH]
        topics = tuple(t for t in r.topics.split(";") if t)
        for tk in mine:
            a = S.parse_analyst(r.title)
            prev = last_pt.get((tk, a["firm"])) if a else None
            sc = S.score(r.title, topics, tk, len(tags), prev_pt=prev, table={})
            if a and a["pt"] is not None and len(mine) == 1:
                last_pt[(tk, a["firm"])] = a["pt"]
            rows.append({"id": r.id, "ts": r.ts, "ticker": tk, "title": r.title,
                         "n_tickers": len(tags), "kind": sc.kind, "sentiment": sc.sentiment,
                         "lead": tk == mine[0]})
    return pd.DataFrame(rows)


# -- prices -------------------------------------------------------------------------
def daily_frame() -> tuple[pd.DataFrame, dict]:
    d = pd.read_parquet(D / "daily.parquet")
    d = d[d["trade_count"] > 0]                       # NBIS sat suspended with flat zero-volume rows
    close = d["close"].unstack("symbol")
    close.index = close.index.tz_convert("America/New_York").normalize()
    ret = close.pct_change(fill_method=None)
    q = ret["QQQ"]
    beta, sigma = {}, {}
    for tk in WATCH:
        if tk not in ret:
            continue
        r = ret[tk]
        cov = r.rolling(BETA_N, min_periods=40).cov(q)
        var = q.rolling(BETA_N, min_periods=40).var()
        b = (cov / var).shift(1)                       # fit through the prior session
        abn = r - b * q
        beta[tk] = b
        sigma[tk] = abn.rolling(SIG_N, min_periods=15).std().shift(1)
    return close, {"beta": pd.DataFrame(beta), "sigma": pd.DataFrame(sigma)}


def p0_series(sym: str) -> pd.Series:
    """Close of each 5-min bar, indexed by the bar's END time."""
    f = pd.read_parquet(D / "bars5" / f"{sym}.parquet").xs(sym, level="symbol")["close"]
    f.index = f.index.tz_convert("America/New_York") + pd.Timedelta(minutes=5)
    return f.sort_index()


def measure(ev: pd.DataFrame) -> pd.DataFrame:
    close, fit = daily_frame()
    sessions = close.index
    bars = {s: p0_series(s) for s in WATCH + ["QQQ"] if (D / "bars5" / f"{s}.parquet").exists()}
    out = []
    for tk, g in ev.groupby("ticker"):
        if tk not in bars or tk not in close:
            continue
        b, bq = bars[tk], bars["QQQ"]
        ts = pd.DatetimeIndex(g["ts"]).tz_convert("America/New_York")
        # p0: last finished bar at or before publication, within 4 days
        i = b.index.searchsorted(ts, side="right") - 1
        iq = bq.index.searchsorted(ts, side="right") - 1
        # p1: the session close ending the window
        day = ts.normalize()
        after_close = (ts.hour * 60 + ts.minute) >= 16 * 60
        j = sessions.searchsorted(day, side="left")
        j = np.where((j < len(sessions)) & (sessions[np.minimum(j, len(sessions) - 1)] == day) & ~after_close,
                     j, sessions.searchsorted(day, side="right"))
        for k, (row, ii, iiq, jj) in enumerate(zip(g.itertuples(), i, iq, j)):
            rec = {"id": row.id, "ticker": tk}
            if ii < 0 or iiq < 0 or jj >= len(sessions):
                out.append(rec); continue
            t0 = b.index[ii]
            if (ts[k] - t0) > pd.Timedelta(days=4):
                out.append(rec); continue
            end = sessions[jj]
            c1, q1 = close.at[end, tk], close.at[end, "QQQ"]
            beta = fit["beta"].at[end, tk] if end in fit["beta"].index else np.nan
            sig = fit["sigma"].at[end, tk] if end in fit["sigma"].index else np.nan
            r = c1 / b.iloc[ii] - 1
            rq = q1 / bq.iloc[iiq] - 1
            abn = r - beta * rq
            rec.update(p1_date=end, r=r, abn=abn, sigma=sig, z=abn / sig)
            if jj + DRIFT_N < len(sessions):
                e2 = sessions[jj + DRIFT_N]
                rd = close.at[e2, tk] / c1 - 1
                rqd = close.at[e2, "QQQ"] / q1 - 1
                rec["zdrift"] = (rd - beta * rqd) / (sig * np.sqrt(DRIFT_N))
            out.append(rec)
    return ev.merge(pd.DataFrame(out), on=["id", "ticker"], how="left")


def prior_counts(ev: pd.DataFrame, hours: int = 24) -> pd.Series:
    """Non-move, non-roundup headlines for the same ticker in the `hours` before each row."""
    ts_all = pd.to_datetime(ev["ts"])
    src = ev[~ev["kind"].isin(["roundup", "move"])]
    out = pd.Series(0, index=ev.index)
    for tk, g in ev.groupby("ticker"):
        t = np.sort(ts_all[src.index[src.ticker == tk]].values)
        ts = ts_all[g.index].values
        hi = np.searchsorted(t, ts, side="left")
        lo = np.searchsorted(t, ts - np.timedelta64(hours, "h"), side="left")
        out[g.index] = hi - lo
    return out


# -- clustered regression ---------------------------------------------------------------
def ols_cl(y, X, groups):
    """OLS with cluster-robust (CR1) standard errors. Returns coef, se, t, n, n_clusters."""
    y, X = np.asarray(y, float), np.asarray(X, float)
    XtX_inv = np.linalg.pinv(X.T @ X)
    beta = XtX_inv @ X.T @ y
    e = y - X @ beta
    meat = np.zeros((X.shape[1], X.shape[1]))
    codes, uniq = pd.factorize(pd.Series(groups))
    G = len(uniq)
    for gi in range(G):
        m = codes == gi
        s = X[m].T @ e[m]
        meat += np.outer(s, s)
    n, k = X.shape
    adj = G / max(G - 1, 1) * (n - 1) / max(n - k, 1)
    V = adj * XtX_inv @ meat @ XtX_inv
    se = np.sqrt(np.diag(V))
    return beta, se, beta / se, n, G


def main() -> int:
    ev = score_wire()
    print(f"scored {len(ev)} headline-ticker rows; kinds:\n{ev.kind.value_counts().to_string()}")
    ev = measure(ev)
    ev["cluster"] = ev["ticker"] + "|" + ev["p1_date"].astype(str)
    ev["train"] = pd.DatetimeIndex(ev["ts"]).tz_convert("America/New_York") <= TRAIN_END
    ok = ev["z"].notna() & np.isfinite(ev["z"]) & (ev["kind"] != "roundup")
    # A |z| above 15 is a data fault (a stale p0 across a halt), not a reaction.
    ok &= ev["z"].abs() < 15
    ev.to_parquet(D / "events.parquet", index=False)
    ev["prior24"] = prior_counts(ev)
    ev.to_parquet(D / "events.parquet", index=False)
    m = ev[ok].copy()
    m["absz"] = m["z"].abs()
    m["abss"] = m["sentiment"].abs()
    print(f"\nmeasured {len(m)} rows ({m.train.sum()} train / {(~m.train).sum()} test), "
          f"{m.cluster.nunique()} ticker-windows")

    # Baseline: |z| on sessions with no headline at all for that name
    close, fit = daily_frame()
    ret = close.pct_change(fill_method=None)
    base = []
    newsdays = set(zip(m.ticker, pd.to_datetime(m.p1_date)))
    for tk in WATCH:
        if tk not in ret:
            continue
        abn = (ret[tk] - fit["beta"][tk] * ret["QQQ"]) / fit["sigma"][tk]
        abn = abn[(abn.index >= "2024-01-01")].dropna()
        quiet = [abs(v) for d, v in abn.items() if (tk, d) not in newsdays]
        base += quiet
    base_absz = float(np.mean(base))
    print(f"\nno-headline session |z|, close-to-close: {base_absz:.2f}  (n={len(base)})")

    # -- impact: fit a + b·|s| per kind on train ---------------------------------------
    table = {"fit": "2024-01-01..2025-12-31", "units": "daily sigma of abnormal return",
             "baseline_quiet_session": round(base_absz, 3), "kinds": {}}
    tr, te = m[m.train], m[~m.train]
    table["pooled"] = round(float(tr.absz.mean()), 3)
    print("\nIMPACT — mean |z| by kind (train | test), and the fit a + b·|sentiment| on train")
    print(f"{'kind':10s} {'n tr':>6s} {'|z| tr':>7s} {'n te':>6s} {'|z| te':>7s}   {'a':>6s} {'b':>6s} {'t(b)':>6s}")
    for kind in [k for k in S.KINDS if k != "roundup"]:
        a_tr, a_te = tr[tr.kind == kind], te[te.kind == kind]
        if len(a_tr) < 20:
            continue
        X = np.column_stack([np.ones(len(a_tr)), a_tr.abss])
        structured = kind in ("earnings", "guidance", "rating", "target")
        if structured:
            coef, se, t, *_ = ols_cl(a_tr.absz, X, a_tr.cluster)
            a, b, tb = coef[0], coef[1], t[1]
            if tb < 2:                                    # magnitude not earned: flat per kind
                a, b = float(a_tr.absz.mean()), 0.0
        else:
            a, b, tb = float(a_tr.absz.mean()), 0.0, float("nan")
        table["kinds"][kind] = {"a": round(float(a), 3), "b": round(float(b), 3), "n": int(len(a_tr))}
        print(f"{kind:10s} {len(a_tr):6d} {a_tr.absz.mean():7.2f} {len(a_te):6d} "
              f"{a_te.absz.mean() if len(a_te) else float('nan'):7.2f}   {a:6.2f} {b:6.2f} {tb:6.1f}")
    # Joint fit on train: |z| ~ kind dummies + ln(1+prior24). Replaces the per-kind
    # means with the jointly fitted intercepts so the two terms do not double count.
    kinds = list(table["kinds"])
    sub = tr[tr.kind.isin(kinds)]
    X = np.column_stack([(sub.kind == k).astype(float) for k in kinds] + [np.log1p(sub.prior24)])
    coef, se, t, n, G = ols_cl(sub.absz, X, sub.cluster)
    for k, a in zip(kinds, coef[:-1]):
        table["kinds"][k]["a"] = round(float(a), 3)
    table["c_prior24"] = round(float(coef[-1]), 3)
    print(f"joint fit: c·ln(1+prior24) c={coef[-1]:+.3f} (t {t[-1]:+.1f}); kind intercepts "
          + ", ".join(f"{k} {a:.2f}" for k, a in zip(kinds, coef[:-1])))
    (D / "impact_table.json").write_text(json.dumps(table, indent=1))

    # Test the table out of sample, one row per ticker-window (the window's max predicted impact)
    m["impact"] = [S.expected_impact(k, s, table, c) for k, s, c in zip(m.kind, m.sentiment, m.prior24)]
    m["impact_kind"] = [S.expected_impact(k, s, dict(table, c_prior24=0.0)) for k, s in zip(m.kind, m.sentiment)]
    # The live test: the FIRST non-move headline of each window, scored with what
    # was known at its publication, against the move from then to the close.
    first = m[m.kind != "move"].sort_values("ts").groupby("cluster").head(1)
    print("\nimpact vs realised |z|, first headline of each ticker-window (what a live scorer sees)")
    for name, part in (("train", first[first.train]), ("test", first[~first.train])):
        rho, p = stats.spearmanr(part.impact, part.absz)
        rho_k, _ = stats.spearmanr(part.impact_kind, part.absz)
        q = part.impact.rank(pct=True)
        top, bot = part[q >= 0.9].absz.mean(), part[q <= 0.5].absz.mean()
        print(f"  {name}: n={len(part)} · Spearman {rho:+.3f} (p={p:.1g}) · kind alone {rho_k:+.3f} · "
              f"top-decile impact |z| {top:.2f} vs bottom half {bot:.2f}")

    # -- sentiment: direction ------------------------------------------------------------
    print("\nSENTIMENT — slope of z on sentiment (same window, publish -> close), clustered t")
    print(f"{'kind':10s} {'split':6s} {'n':>6s} {'G':>6s} {'slope':>7s} {'t':>6s}")
    for kind in ["earnings", "guidance", "rating", "target", "corporate", "legal", "other", "move"]:
        for split, part in (("train", tr), ("test", te)):
            p = m[(m.kind == kind) & (m.train == (split == "train"))]
            p = p[p.sentiment != 0]
            if len(p) < 20 or p.cluster.nunique() < 10:
                continue
            coef, se, t, n, G = ols_cl(p.z, np.column_stack([np.ones(len(p)), p.sentiment]), p.cluster)
            print(f"{kind:10s} {split:6s} {n:6d} {G:6d} {coef[1]:+7.2f} {t[1]:+6.1f}")

    # -- the rollup: does the day's net sentiment predict the next 5 sessions? --------------
    print("\nDRIFT — window-level net sentiment (impact-weighted, excl. move) vs next-5-session z")
    nm = m[(m.kind != "move") & (m.sentiment != 0)].copy()
    nm["w"] = nm["impact"].clip(lower=0.05)
    g = nm.groupby("cluster").apply(
        lambda x: pd.Series({"net": np.average(x.sentiment, weights=x.w),
                             "zdrift": x.zdrift.iloc[0], "z": x.z.iloc[0],
                             "train": x.train.iloc[0], "ticker": x.ticker.iloc[0],
                             "date": x.p1_date.iloc[0]}), include_groups=False).dropna()
    g["net"] = g["net"].astype(float); g["zdrift"] = g["zdrift"].astype(float); g["z"] = g["z"].astype(float)
    for split, part in (("train", g[g.train.astype(bool)]), ("test", g[~g.train.astype(bool)])):
        coef, se, t, n, G = ols_cl(part.zdrift, np.column_stack([np.ones(len(part)), part.net]), part.date)
        rho, _ = stats.spearmanr(part.net, part.zdrift)
        c0, _, t0, *_ = ols_cl(part.z, np.column_stack([np.ones(len(part)), part.net]), part.date)
        print(f"  {split}: n={n} windows, {G} dates · same-window slope {c0[1]:+.2f} (t {t0[1]:+.1f}) · "
              f"next-5 slope {coef[1]:+.2f} (t {t[1]:+.1f}), Spearman {rho:+.3f}")
    g.to_parquet(D / "windows.parquet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
