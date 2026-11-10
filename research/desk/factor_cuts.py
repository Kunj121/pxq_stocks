"""The signals cut by sector, by name, and by the Fama-French characteristics.

    python research/desk/factor_cuts.py
    python research/desk/factor_cuts.py --quintiles --boot 4000

Reads `out/desk/winners.parquet` (built by `winners.py`): one row per buy-side signal with its
forward five-session move, market-adjusted and in sigma units of the name's own trailing
idiosyncratic vol, signed the trade's way.

**The outcome is already beta-neutral and vol-normalised**, which matters for reading the factor
sorts: the market leg is largely removed by construction, so a size or value cut that still shows
something is showing it *after* beta, not through it. Equally, a factor that "works" on raw
returns and vanishes in sigma was never more than exposure.

Factor characteristics come from `out/fundamental_ls/baseline_signals.parquet` — the point-in-time
panel, joined on the month ending **strictly before** each signal, so nothing is known early.
They are ranked **within that month across the whole panel** (~1,500 names), which is what makes
them factor sorts rather than sample-relative bins. Panel coverage is US filers in the model
universe, so foreign issuers (ASML, TSM, MELI) and some others carry no row; the coverage figure
is printed rather than hidden.

Everything is clustered by ticker-week, and every table is split in halves — with a few hundred
signals per cell and a dozen cells per cut, an uncorrected "significant" bucket here means very
little on its own.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE)]

OUT = ROOT / "out" / "desk"
PANEL = ROOT / "out" / "fundamental_ls" / "baseline_signals.parquet"

#: characteristic -> (label, the Fama-French leg it stands in for, what HIGH means)
#:
#: `fundamental_ls/factors.py` already multiplies three of these by -1 so that a HIGH value is
#: always the factor's LONG leg: `size` is stored as NEGATIVE log market cap (verified: correlation
#: -1.00 with log market cap, NVDA at the bottom), `asset_growth` is negated (high = conservative)
#: and `reversal_1m` is negated (high = last month's loser). Reading those three the naive way
#: inverts them, so the "high means" column below is the authority, not the column name.
FACTORS = {
    "size":                   ("size", "SMB", "high = SMALL (stored as -log mcap)"),
    "book_to_market":         ("book to market", "HML", "high = value"),
    "gross_profit_to_assets": ("gross profit / assets", "RMW", "high = robust"),
    "asset_growth":           ("asset growth (negated)", "CMA", "high = CONSERVATIVE"),
    "momentum_12_1":          ("momentum 12-1", "UMD", "high = winner"),
    "reversal_1m":            ("reversal 1m (negated)", "STR", "high = last month's LOSER"),
    "earnings_yield":         ("earnings yield", "value", "high = cheap"),
    "beta":                   ("beta vs SPY", "MKT", "high = high beta"),
}


def cluster_ci(x: pd.Series, groups: pd.Series, n_boot: int, seed: int = 0):
    x = x.dropna()
    if len(x) < 25:
        return None, None, None, len(x)
    g = groups.reindex(x.index)
    keys = g.unique()
    by = {k: x[g == k].to_numpy() for k in keys}
    rng = np.random.default_rng(seed)
    means = np.array([np.concatenate([by[k] for k in rng.choice(keys, len(keys), replace=True)]).mean()
                      for _ in range(n_boot)])
    return float(x.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975)), len(x)


def table(t: pd.DataFrame, key: pd.Series, boot: int, title: str, min_n: int = 25, top: int | None = None):
    print(f"\n--- {title}")
    print(f"    {'bucket':<26}{'n':>6}{'names':>7}{'sigma (market-adj)':>26}{'raw':>9}{'hit':>6}{'H1':>7}{'H2':>7}")
    groups = key.value_counts()
    if top:
        groups = groups.head(top)
    rows = []
    for gname in groups.index:
        m = key[key == gname].index
        sub = t.loc[m]
        if len(sub) < min_n:
            continue
        ms, lo, hi, n = cluster_ci(sub["y_sigma"], sub["week"], boot)
        if ms is None:
            continue
        h1 = sub[sub.half == "H1"]["y_sigma"].mean()
        h2 = sub[sub.half == "H2"]["y_sigma"].mean()
        clear = lo * hi > 0
        print(f"    {str(gname):<26}{n:>6}{sub.ticker.nunique():>7}"
              f"{ms:>+10.3f} [{lo:+.3f},{hi:+.3f}]{sub.y_raw.mean():>+9.2%}{(sub.y_raw > 0).mean():>6.0%}"
              f"{h1:>+7.2f}{h2:>+7.2f}" + ("  <--" if clear else ""))
        rows.append((gname, n, ms, lo, hi, clear, h1 * h2 > 0))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--quintiles", action="store_true", help="five buckets per factor instead of three")
    ap.add_argument("--top-names", type=int, default=20)
    a = ap.parse_args()
    nb = 5 if a.quintiles else 3
    labels = (["Q1 low", "Q2", "Q3", "Q4", "Q5 high"] if nb == 5 else ["low", "mid", "high"])

    t = pd.read_parquet(OUT / "winners.parquet")
    print(f"{len(t):,} buy-side signals · {t.ticker.nunique()} names · {t.session.min()}..{t.session.max()}")
    base, lo, hi, n = cluster_ci(t["y_sigma"], t["week"], a.boot)
    print(f"baseline: sigma {base:+.3f} [{lo:+.3f},{hi:+.3f}] · raw {t.y_raw.mean():+.2%} · {(t.y_raw>0).mean():.0%} positive")
    print("(the outcome is market-adjusted and vol-normalised; raw is shown only to expose beta)")

    all_cells = []
    # ---------------------------------------------------------------- sector
    all_cells += table(t, t["sector"], a.boot, "by sector")

    # ---------------------------------------------------------------- names
    cnt = t["ticker"].value_counts()
    print(f"\n--- signals per name: {len(cnt)} names · median {cnt.median():.0f} · "
          f"mean {cnt.mean():.1f} · max {cnt.max()} ({cnt.index[0]}) · "
          f"top 10 names carry {cnt.head(10).sum() / len(t):.0%} of all signals")
    all_cells += table(t, t["ticker"], a.boot, f"by name (top {a.top_names} by count)", top=a.top_names)
    heavy = cnt[cnt >= 20].index
    tag = pd.Series(np.where(t.ticker.isin(heavy), "20+ signals", "fewer than 20"), index=t.index)
    table(t, tag, a.boot, "names the feed repeats vs names it does not")

    # ---------------------------------------------------------------- Fama-French
    if not PANEL.is_file():
        print("\nno panel at " + str(PANEL)); return 0
    pan = pd.read_parquet(PANEL)
    months = np.array(sorted(pan.index.get_level_values("month_end").unique()))
    sess = pd.to_datetime(t["session"]).to_numpy()
    idx = np.searchsorted(months, sess) - 1                 # the month ending strictly before the signal
    t = t.assign(_m=[months[i] if i >= 0 else pd.NaT for i in idx])

    # rank each characteristic within its month, across the whole panel
    ranks = {}
    for c in FACTORS:
        if c == "beta" or c not in pan.columns:
            continue
        r = pan[c].groupby(level="month_end").rank(pct=True)
        ranks[c] = r
    joined = {}
    for c, r in ranks.items():
        key = pd.MultiIndex.from_arrays([t["_m"], t["ticker"]])
        joined[c] = pd.Series(r.reindex(key).to_numpy(), index=t.index)
    fr = pd.DataFrame(joined)
    cov = fr.notna().mean()
    print(f"\n--- Fama-French characteristics, ranked within the panel month before each signal")
    print(f"    panel coverage: {fr.notna().any(axis=1).mean():.0%} of signals matched a panel row "
          f"({(~fr.notna().any(axis=1)).sum()} unmatched — foreign filers and names outside the model universe)")
    for c, (lab, leg, note) in FACTORS.items():
        if c == "beta":
            v = t["beta"]
        elif c in fr:
            v = fr[c]
        else:
            continue
        if v.notna().sum() < 200:
            continue
        q = pd.qcut(v.rank(method="first"), nb, labels=labels)
        key = pd.Series(q.astype(object), index=t.index).where(v.notna())
        cells = table(t, key, a.boot, f"{lab}  [{leg}] — {note}  ·  coverage {v.notna().mean():.0%}")
        all_cells += cells
        # the long-short leg, since that is what a factor actually is
        topg, botg = labels[-1], labels[0]
        xa, xb = t.loc[key[key == topg].index, "y_sigma"].dropna(), t.loc[key[key == botg].index, "y_sigma"].dropna()
        if len(xa) > 25 and len(xb) > 25:
            rng = np.random.default_rng(1)
            pooled = pd.concat([xa.rename("y").to_frame().assign(g=1, w=t.loc[xa.index, "week"]),
                                xb.rename("y").to_frame().assign(g=0, w=t.loc[xb.index, "week"])])
            keys = pooled.w.unique()
            by = {k: pooled[pooled.w == k] for k in keys}
            ds = []
            for _ in range(a.boot):
                c_ = pd.concat([by[k] for k in rng.choice(keys, len(keys), replace=True)])
                if (c_.g == 1).sum() and (c_.g == 0).sum():
                    ds.append(c_[c_.g == 1].y.mean() - c_[c_.g == 0].y.mean())
            d_lo, d_hi = np.quantile(ds, [0.025, 0.975])
            print(f"    {'LONG leg minus short':<26}{'':>6}{'':>7}{xa.mean() - xb.mean():>+10.3f} "
                  f"[{d_lo:+.3f},{d_hi:+.3f}]" + ("   <-- clear of zero" if d_lo * d_hi > 0 else "   spans zero"))

    # ---------------------------------------------------------------- joint
    X = fr.dropna()
    if len(X) > 300:
        y = t.loc[X.index, "y_sigma"]
        ok = y.notna()
        X2, y2 = X[ok], y[ok]
        A_ = np.column_stack([np.ones(len(X2)), X2.to_numpy()])
        b, *_ = np.linalg.lstsq(A_, y2.to_numpy(), rcond=None)
        resid = y2.to_numpy() - A_ @ b
        # cluster-robust standard errors by ticker-week
        wk = t.loc[X2.index, "week"].to_numpy()
        XtX_inv = np.linalg.pinv(A_.T @ A_)
        meat = np.zeros((A_.shape[1], A_.shape[1]))
        for k in np.unique(wk):
            m = wk == k
            u = (A_[m] * resid[m, None]).sum(axis=0)
            meat += np.outer(u, u)
        se = np.sqrt(np.diag(XtX_inv @ meat @ XtX_inv))
        print(f"\n--- all characteristics at once (OLS on the within-month ranks, cluster-robust by ticker-week, n={len(X2):,})")
        names = ["intercept"] + list(X2.columns)
        for nm, coef, s in zip(names, b, se):
            tstat = coef / s if s else np.nan
            print(f"    {nm:<26}{coef:>+10.3f}  t {tstat:>+6.2f}{'   <-- |t|>2' if abs(tstat) > 2 else ''}")
        ss_res = (resid ** 2).sum(); ss_tot = ((y2 - y2.mean()) ** 2).sum()
        print(f"    R² {1 - ss_res/ss_tot:.4f}")

    clear = [c for c in all_cells if c[5]]
    print(f"\ncells scored: {len(all_cells)} · clear of zero: {len(clear)} "
          f"(about {0.05*len(all_cells):.0f} expected by chance) · of those, same sign in both halves: "
          f"{sum(1 for c in clear if c[6])}")
    for c in clear:
        if c[6]:
            print(f"   {c[0]}: n={c[1]} sigma {c[2]:+.3f} [{c[3]:+.3f},{c[4]:+.3f}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
