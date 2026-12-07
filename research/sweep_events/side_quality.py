"""Is the aggressor-side label observable, and does the drift differ when it is?

The standing entry rule is "bought: filled at or above the ask" (`sweep-rule-buy-side-only`).
On the badge cache, 62% of prints labelled ASK or BID carry a price strictly INSIDE the bid/ask
the vendor recorded on the same row. Where the price IS at or through that quote the label is
perfect (100% agreement, zero off-diagonal), so the label is not wrong — but for the majority it
is the vendor's classification rather than something observable, and a consolidated sweep's
weighted-average price can land inside a quote that re-quoted around it.

This asks whether that distinction carries information: forward drift in the underlying after a
STRICT buy (price >= recorded ask) against a LOOSE buy (labelled ASK/ABOVE_ASK, priced inside),
and against sold prints, on the house standard — market-adjusted, in sigma units, clustered by
ticker-week, split halves.

    python research/sweep_events/side_quality.py            # $1M badge population, the alerter's screen
    python research/sweep_events/side_quality.py --no-screen  # every cached badge print

A null here means the label's softness is not what is hiding a directional effect.
"""
from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(ROOT / "research" / "quantdata")]

import directional as D                    # noqa: E402
import sweep_alerts as A                   # noqa: E402
from backtest.data import load_bars        # noqa: E402

HORIZONS = (1, 5, 10)
VOL_WIN = 20
BETA_WIN = 120
SCREEN = dict(premium_floor=1_000_000, dte_band=(0.0, 60.0), min_oi=2, exclude_tickers=("SNDK",))


def label_side(f: pd.DataFrame) -> pd.DataFrame:
    """`observed`: where the price sits against the quote recorded on the row. `strict`/`loose`."""
    px, bid, ask = f["optionPrice"], f["bidPrice"], f["askPrice"]
    f = f.copy()
    f["observed"] = np.where(px > ask + 1e-9, "ABOVE_ASK",
                     np.where((px - ask).abs() <= 1e-9, "ASK",
                      np.where(px < bid - 1e-9, "BELOW_BID",
                       np.where((px - bid).abs() <= 1e-9, "BID", "MID"))))
    f["lbl_buy"] = f["tradeSideCode"].isin(("ASK", "ABOVE_ASK"))
    f["obs_buy"] = f["observed"].isin(("ASK", "ABOVE_ASK"))
    f["obs_sell"] = f["observed"].isin(("BID", "BELOW_BID"))
    f["inside"] = f["observed"].eq("MID")
    f["arm"] = np.where(f["lbl_buy"] & f["obs_buy"], "strict buy",
                np.where(f["lbl_buy"] & f["inside"], "loose buy",
                 np.where(~f["lbl_buy"] & f["obs_sell"], "strict sell",
                  np.where(~f["lbl_buy"] & f["inside"], "loose sell", "other"))))
    return f


def panel(tickers, start, end) -> dict[str, pd.DataFrame]:
    """Daily bars with forward market-adjusted returns in sigma units, per name."""
    syms = sorted(set(tickers) | {"SPY"})
    frame = load_bars(syms, start, end, timeframe="1Day").frame
    out = {}
    spy = frame.xs("SPY", level="symbol")["close"]
    spy_r = np.log(spy).diff()
    for sym, g in frame.groupby(level="symbol"):
        d = g.droplevel("symbol").sort_index()
        d.index = pd.DatetimeIndex(d.index).tz_convert("America/New_York").normalize().tz_localize(None)
        r = np.log(d["close"]).diff()
        m = spy_r.copy()
        m.index = pd.DatetimeIndex(m.index).tz_convert("America/New_York").normalize().tz_localize(None)
        m = m.reindex(r.index)
        beta = r.rolling(BETA_WIN).cov(m) / m.rolling(BETA_WIN).var()
        idio = r - beta.shift(1) * m                     # beta known at the prior close
        sig = idio.rolling(VOL_WIN).std().shift(1)       # vol known at the prior close
        f_ = pd.DataFrame(index=d.index)
        for h in HORIZONS:
            f_[f"d{h}"] = idio.shift(-1).rolling(h).sum().shift(-(h - 1)) / (sig * np.sqrt(h))
        out[sym] = f_
    return out


def cluster_t(x: pd.Series, groups: pd.Series, n_boot: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Mean, and a clustered bootstrap CI, resampling whole ticker-weeks."""
    x = x.dropna()
    g = groups.reindex(x.index)
    keys = g.unique()
    by = {k: x[g == k].values for k in keys}
    rng = np.random.default_rng(seed)
    means = np.empty(n_boot)
    for i in range(n_boot):
        pick = rng.choice(keys, len(keys), replace=True)
        means[i] = np.concatenate([by[k] for k in pick]).mean()
    return float(x.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-screen", action="store_true", help="every cached badge print, not the alerter's screen")
    ap.add_argument("--boot", type=int, default=2000)
    a = ap.parse_args()

    files = sorted(glob.glob(str(ROOT / "data" / "badge_flow" / "*.parquet")))
    f = pd.concat([pd.read_parquet(x) for x in files], ignore_index=True)
    if not a.no_screen:
        f = A.screen(f, **SCREEN)
    f = f[(~f["isIndex"]) & (~f["isETF"]) & f["bidPrice"].notna() & f["askPrice"].notna()]
    f = label_side(f)
    f["direction"] = D.direction(f)
    f["session"] = pd.to_datetime(f["session"])
    print(f"{len(f):,} prints · {f.ticker.nunique()} names · {f.session.min():%Y-%m-%d}..{f.session.max():%Y-%m-%d}"
          f"{'' if a.no_screen else ' (alerter screen)'}")
    print("\narms:"); print(f.arm.value_counts().to_string())

    pan = panel(f.ticker.unique(), (f.session.min() - pd.Timedelta(days=400)).strftime("%Y-%m-%d"),
                (f.session.max() + pd.Timedelta(days=30)).strftime("%Y-%m-%d"))
    rows = []
    for _, p in f.iterrows():
        d = pan.get(p.ticker)
        if d is None or p.session not in d.index:
            continue
        sgn = 1.0 if p.direction == "BULL" else -1.0
        r = {"arm": p.arm, "ticker": p.ticker, "session": p.session, "premium": p.premium,
             "week": f"{p.ticker}-{p.session:%G%V}", "half": "H1" if p.session < f.session.median() else "H2"}
        for h in HORIZONS:
            r[f"d{h}"] = sgn * d.loc[p.session, f"d{h}"]     # signed the print's own way
        rows.append(r)
    t = pd.DataFrame(rows)
    print(f"\nscored {len(t):,} prints with forward bars\n")
    print(f"{'arm':<12}{'n':>7}" + "".join(f"{f'd{h} mean':>12}{'95% CI':>22}" for h in HORIZONS))
    for arm in ("strict buy", "loose buy", "strict sell", "loose sell"):
        sub = t[t.arm == arm]
        if len(sub) < 30:
            continue
        line = f"{arm:<12}{len(sub):>7}"
        for h in HORIZONS:
            m, lo, hi = cluster_t(sub[f"d{h}"], sub["week"], a.boot)
            line += f"{m:>+12.3f}" + f"[{lo:+.3f}, {hi:+.3f}]".rjust(22)
        print(line)
    print("\nstrict minus loose, buy side (the question):")
    for h in HORIZONS:
        sb, lb = t[t.arm == "strict buy"], t[t.arm == "loose buy"]
        if len(sb) < 30 or len(lb) < 30:
            continue
        diff = sb[f"d{h}"].mean() - lb[f"d{h}"].mean()
        pooled = pd.concat([sb.assign(z=sb[f"d{h}"], g=1), lb.assign(z=lb[f"d{h}"], g=0)])
        rng = np.random.default_rng(1)
        keys = pooled.week.unique()
        by = {k: pooled[pooled.week == k] for k in keys}
        ds = []
        for _ in range(a.boot):
            pick = rng.choice(keys, len(keys), replace=True)
            c = pd.concat([by[k] for k in pick])
            if (c.g == 1).sum() and (c.g == 0).sum():
                ds.append(c[c.g == 1].z.mean() - c[c.g == 0].z.mean())
        lo, hi = np.quantile(ds, [0.025, 0.975])
        print(f"  d{h}: {diff:+.3f}σ  95% CI [{lo:+.3f}, {hi:+.3f}]  {'CLEAR OF ZERO' if lo * hi > 0 else 'spans zero'}")
    print("\nby half (strict buy only):")
    for half in ("H1", "H2"):
        sub = t[(t.arm == "strict buy") & (t.half == half)]
        if len(sub) < 30:
            continue
        line = f"  {half} n={len(sub):<6}"
        for h in HORIZONS:
            m, lo, hi = cluster_t(sub[f"d{h}"], sub["week"], a.boot)
            line += f" d{h} {m:+.3f} [{lo:+.3f},{hi:+.3f}]"
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
