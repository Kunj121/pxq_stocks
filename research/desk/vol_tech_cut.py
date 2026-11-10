"""The vol side of the technicals cut: does 4/4 confirmation sharpen the premium the seller collects?

    python research/desk/vol_tech_cut.py

`TECH_REGIME_CUT.md` killed the directional version of this filter.  This asks the other question.
`sweep_events/REGIME_CUT.md` §C holds the repo's one regime-conditional effect -- realised vol runs
about twice as far below the IV paid when Tharp's score says *sideways* (−0.127 vs −0.052 log,
clustered t −3.6).  The question here is whether the desk's four technical checks sharpen that,
and whether the direction agreement that failed on the directional side does anything on the vol
side.

    outcome      rv_vs_iv5 = log( realised daily vol over the 5 sessions after the print
                                  / (IV paid on the print / sqrt(252)) )
                 NEGATIVE = realised came in under the implied = the premium seller wins

    entry IV     `impliedVolatility` on the badge print itself -- the vol actually paid
    realised     close-to-close daily log returns, the 5 sessions strictly after the print
    controls     iv_ratio (how rich the IV was against trailing realised), the name's own sigma,
                 the IV level, and Tharp's volatility band

This is a DAILY-bar estimator of the same quantity `gamma_liquidity.py` builds from 15-minute
bars, on the badge population rather than the ISO one, so §1 below reproduces the REGIME_CUT
baseline before anything is added to it.  If the baseline does not reproduce, nothing after it
means anything.

The technicals and the Tharp labels are read from `out/desk/tech_regime_cut.parquet`, which already
computed them point-in-time off the prior close.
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
sys.path[:0] = [str(ROOT), str(HERE), str(ROOT / "research" / "quantdata"), str(ROOT / "research" / "sweep_events")]

import build as B                                          # noqa: E402
import directional as D                                    # noqa: E402
import sweep_alerts as A                                   # noqa: E402
from backtest.data import load_bars                        # noqa: E402
from research.sweep_events.gamma_liquidity import ols_cluster      # noqa: E402
from research.sweep_events.underlying_drift import cluster_stats   # noqa: E402

OUT = ROOT / "out" / "desk"
CUT = OUT / "tech_regime_cut.parquet"
YEAR = 252.0
RV_WIN = 5
SIG_WIN = 20


def row(label: str, st: dict, extra: str = "") -> str:
    if not st or not np.isfinite(st.get("mean", np.nan)):
        return f"  {label:<30}{st.get('n', 0):>6}      — too few"
    return (f"  {label:<30}{st['n']:>6}{st['clusters']:>6}{st['mean']:>+9.3f}"
            f"{st['t_cl']:>8.2f}   [{st['lo']:+.3f}, {st['hi']:+.3f}]{st['pos']:>7.0%}{extra}")


HEAD = (f"  {'cell':<30}{'n':>6}{'clus':>6}{'mean':>9}{'t cl':>8}{'95% CI (ticker-week)':>22}"
        f"{'RV>IV':>7}")


def stats(f: pd.DataFrame, col: str = "rv_vs_iv5", boot: int = 4000) -> dict:
    return cluster_stats(f[col].to_numpy(float), f["week"].to_numpy(), n_boot=boot)


def contrast(f: pd.DataFrame, a: pd.Series, b: pd.Series, label: str, boot: int = 4000) -> str:
    """A gap gets its own clustered interval rather than being read off two overlapping ones.

    Ticker-weeks are resampled once and both arms read off the same draw, so a cluster that
    carries prints on both sides keeps them together.
    """
    na, nb = int(a.sum()), int(b.sum())
    if na < 5 or nb < 5:
        return f"  {label:<36} — too few ({na} vs {nb})"
    sub = f[a | b]
    y = sub["rv_vs_iv5"].to_numpy(float)
    arm = a.reindex(sub.index).fillna(False).to_numpy()
    u, inv = np.unique(sub["week"].to_numpy(), return_inverse=True)
    sa = np.bincount(inv, weights=y * arm, minlength=len(u))
    ca = np.bincount(inv, weights=arm.astype(float), minlength=len(u))
    sb = np.bincount(inv, weights=y * ~arm, minlength=len(u))
    cb = np.bincount(inv, weights=(~arm).astype(float), minlength=len(u))
    rng = np.random.default_rng(7)
    pick = rng.integers(0, len(u), size=(boot, len(u)))
    with np.errstate(invalid="ignore", divide="ignore"):
        d = sa[pick].sum(1) / ca[pick].sum(1) - sb[pick].sum(1) / cb[pick].sum(1)
    gap = y[arm].mean() - y[~arm].mean()
    return (f"  {label:<36}{gap:>+9.3f}  [{np.nanpercentile(d, 2.5):+.3f}, {np.nanpercentile(d, 97.5):+.3f}]"
            f"   t {gap / np.nanstd(d):>+5.2f}   n {na} vs {nb}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--boot", type=int, default=4000)
    a = ap.parse_args()

    if not CUT.is_file():
        print(f"missing {CUT} — run tech_regime_cut.py first", file=sys.stderr)
        return 1
    cut = pd.read_parquet(CUT)[["id", "ticker", "session", "week", "direction", "passed", "n_checks",
                                "spy_dir3", "spy_type", "spy_agree", "own_agree"]]

    files = sorted(glob.glob(str(ROOT / "data" / "badge_flow" / "*.parquet")))
    settled = files[-1][-18:-8]
    f = pd.concat([pd.read_parquet(x) for x in files], ignore_index=True)
    s = A.screen(f, **B.SCREEN)
    s = s[(~s["isIndex"]) & (~s["isETF"])].assign(direction=lambda x: D.direction(x))
    s = s[s["tradeSideCode"].isin(B.BUY_SIDES)]
    s = s[["id", "impliedVolatility", "dte", "premium", "ts"]].rename(columns={"impliedVolatility": "entry_iv"})
    t = cut.merge(s, on="id", how="inner")
    # `impliedVolatility` arrives as a PERCENT, not a decimal -- sweep_alerts.py:612, and
    # build.py:1555 divides by 100 for the same reason.  Forgetting it puts every log ratio
    # about -4.6 (= log 1/100) below where it belongs.
    t["entry_iv"] = pd.to_numeric(t["entry_iv"], errors="coerce") / 100.0
    print(f"{len(t):,} prints joined · {t.ticker.nunique()} names · {t.session.min()}..{t.session.max()}",
          file=sys.stderr)

    # forward realised vol and trailing sigma, from daily closes
    rv, sig = {}, {}
    for i, (sym, g) in enumerate(t.groupby("ticker"), 1):
        try:
            b = load_bars([sym], B.DAILY_START, settled, timeframe="1Day").frame.xs(sym, level="symbol")
        except Exception:
            continue
        b.index = pd.DatetimeIndex(b.index).tz_convert(B.TZ).normalize().tz_localize(None)
        c = b.sort_index()["close"]
        lr = np.log(c).diff()
        fwd = lr.shift(-1).rolling(RV_WIN).std(ddof=1).shift(-(RV_WIN - 1))
        prior = lr.rolling(SIG_WIN).std(ddof=1)
        for _, p in g.iterrows():
            d = pd.Timestamp(p["session"])
            if d in fwd.index:
                rv[p["id"]], sig[p["id"]] = fwd.loc[d], prior.loc[d]
        if i % 40 == 0:
            print(f"  [{i}] {sym}", file=sys.stderr)

    t["rv5"] = t["id"].map(rv)
    t["sigma_d"] = t["id"].map(sig)
    n0 = len(t)
    t = t[t["entry_iv"].between(0.05, 5.0) & t["rv5"].notna() & (t["rv5"] > 0) & t["sigma_d"].notna()]
    print(f"dropped {n0 - len(t)} of {n0} prints: no forward vol, or entry IV outside 5%-500%",
          file=sys.stderr)
    t["rv_vs_iv5"] = np.log(t["rv5"] / (t["entry_iv"] / np.sqrt(YEAR)))
    t["iv_ratio"] = np.log(t["entry_iv"] / (t["sigma_d"] * np.sqrt(YEAR)))
    t["log_iv"] = np.log(t["entry_iv"])
    t["log_sig"] = np.log(t["sigma_d"])
    t["four"] = ((t["n_checks"] == 4) & (t["passed"] == 4)).astype(float)
    t["sideways"] = (t["spy_dir3"] == "sideways").astype(float)
    t["volatile"] = t["spy_type"].astype(str).str.endswith("volatile").astype(float)
    t["agree"] = (t["spy_agree"] == "agree").astype(float)
    t.to_parquet(OUT / "vol_tech_cut.parquet", index=False)
    print(f"\n{len(t):,} usable prints · {t.ticker.nunique()} names · {t.week.nunique()} ticker-weeks\n",
          file=sys.stderr)

    print("=" * 120)
    print("THE VOL SIDE — log(realised 5-session vol / IV paid). NEGATIVE = the premium seller won.")
    print("=" * 120)
    print(f"\n1. BASELINE — does REGIME_CUT.md §C reproduce on the badge population, daily-bar estimator?\n")
    print(HEAD)
    print(row("all prints", stats(t, boot=a.boot)))
    for st in ("bull", "sideways", "bear"):
        print(row(f"Tharp {st}", stats(t[t.spy_dir3 == st], boot=a.boot)))
    print(row("  quiet", stats(t[t.volatile == 0], boot=a.boot)))
    print(row("  volatile", stats(t[t.volatile == 1], boot=a.boot)))
    print("\n  contrasts, each with its own clustered interval:")
    print(contrast(t, t.spy_dir3 == "sideways", t.spy_dir3 == "bull", "sideways − bull", a.boot))
    print(contrast(t, t.volatile == 1, t.volatile == 0, "volatile − quiet", a.boot))

    print(f"\n2. THE ASK — does 4/4 technical confirmation sharpen it?\n")
    print(HEAD)
    print(row("4/4 technicals", stats(t[t.four == 1], boot=a.boot)))
    print(row("not 4/4", stats(t[t.four == 0], boot=a.boot)))
    for k in range(5):
        sub = t[(t.n_checks == 4) & (t.passed == k)]
        if len(sub) >= 5:
            print(row(f"  {k}/4 passed", stats(sub, boot=a.boot)))
    print("\n  contrasts:")
    print(contrast(t, t.four == 1, t.four == 0, "4/4 − not 4/4", a.boot))

    print(f"\n3. THE CONJUNCTION — 4/4 inside each market type\n")
    print(HEAD)
    for st in ("bull", "sideways", "bear"):
        for lab, m in (("4/4", t.four == 1), ("not 4/4", t.four == 0)):
            print(row(f"{st} · {lab}", stats(t[(t.spy_dir3 == st) & m], boot=a.boot)))
    print("\n  contrasts:")
    print(contrast(t, (t.spy_dir3 == "sideways") & (t.four == 1),
                   (t.spy_dir3 == "sideways") & (t.four == 0), "sideways: 4/4 − not 4/4", a.boot))
    print(contrast(t, (t.spy_dir3 == "bull") & (t.four == 1),
                   (t.spy_dir3 == "bull") & (t.four == 0), "bull: 4/4 − not 4/4", a.boot))
    print(contrast(t, (t.spy_dir3 == "sideways") & (t.four == 1),
                   (t.spy_dir3 == "bull") & (t.four == 1), "4/4: sideways − bull", a.boot))

    print(f"\n4. DIRECTION AGREEMENT on the vol side (it was null on the directional side)\n")
    print(HEAD)
    print(row("type agrees", stats(t[t.agree == 1], boot=a.boot)))
    print(row("type does not agree", stats(t[t.agree == 0], boot=a.boot)))
    print(row("4/4 AND agrees", stats(t[(t.four == 1) & (t.agree == 1)], boot=a.boot)))
    print("\n  contrasts:")
    print(contrast(t, t.agree == 1, t.agree == 0, "agrees − does not", a.boot))
    print(contrast(t, (t.four == 1) & (t.agree == 1), (t.four == 0) | (t.agree == 0),
                   "4/4+agrees − everything else", a.boot))

    print(f"\n5. IS IT COMPOSITION? OLS of rv_vs_iv5, ticker-clustered t in brackets\n")
    specs = [["four"], ["four", "sideways"], ["four", "sideways", "volatile"],
             ["four", "sideways", "volatile", "log_iv"],
             ["four", "sideways", "volatile", "log_iv", "log_sig"],
             # iv_ratio = log_iv - log_sig - log(sqrt 252) exactly, so it cannot enter
             # beside both of them -- the sandwich returns nan. It replaces log_iv instead.
             ["four", "sideways", "volatile", "iv_ratio", "log_sig"]]
    for xs in specs:
        b, se, n, G = ols_cluster(t, "rv_vs_iv5", xs, "ticker")
        parts = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.2f}]" for i, x in enumerate(xs))
        print(f"  n={n} G={G}  {parts}")
    b, se, n, G = ols_cluster(t.assign(fx=t.four * t.sideways), "rv_vs_iv5",
                              ["four", "sideways", "fx", "volatile", "log_iv", "log_sig", "iv_ratio"], "ticker")
    print(f"\n  interaction: four x sideways {b[3]:+.3f} [{b[3] / se[3]:+.2f}]  (n={n}, G={G})")

    print(f"\n6. WHAT IS BEING PAID vs WHAT ARRIVES — medians by cell\n")
    print(f"  {'cell':<30}{'n':>6}{'entry IV':>10}{'rv5 ann':>10}{'iv_ratio':>10}{'sigma_d':>10}")
    for lab, m in (("all", pd.Series(True, index=t.index)), ("4/4", t.four == 1), ("not 4/4", t.four == 0),
                   ("sideways", t.spy_dir3 == "sideways"), ("bull", t.spy_dir3 == "bull"),
                   ("sideways · 4/4", (t.spy_dir3 == "sideways") & (t.four == 1))):
        sub = t[m]
        if len(sub) < 5:
            continue
        print(f"  {lab:<30}{len(sub):>6}{sub.entry_iv.median():>10.3f}"
              f"{(sub.rv5 * np.sqrt(YEAR)).median():>10.3f}{sub.iv_ratio.median():>+10.3f}{sub.sigma_d.median():>10.4f}")
    print(f"\nwrote {OUT / 'vol_tech_cut.parquet'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
