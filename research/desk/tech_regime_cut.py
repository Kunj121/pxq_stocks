"""Does a 4/4 technical confirmation plus an agreeing Tharp market type select better prints?

    python research/desk/tech_regime_cut.py                  # whole badge-flow history
    python research/desk/tech_regime_cut.py --months 6

The desk's play score carries a `tech` component -- four yes/no checks in the trade's direction
(`build.tech_checks`): close vs SMA50, the EMA26/SMA100 cross, RSI inside its band, and %B not
extended.  It also carries a Van Tharp market type as a *descriptor* (`build.tharp_block`).  The
question asked here is the conjunction: take only the prints where all four technical checks pass
AND the market type agrees with the trade's direction, and see what followed.

Replayed point-in-time:

    technicals    computed on bars strictly before the print's session (the prior close)
    market type   the Tharp label on the prior close -- trailing 100-day Market SQN and a 100-day
                  ATR% ranked against 756 prior days, both closed on that bar
    forward       market-adjusted idiosyncratic return in sigma units of trailing vol, signed the
                  trade's way, clustered by ticker-week

Two market types are run.  SPY's is primary -- Tharp classifies *the market*, and the desk uses
SPY's label as the overlay's baseline.  The name's own label is reported beside it.

THE CONTROL THAT MATTERS.  "4/4 in the trade's direction" is close to "the name is already
trending that way", and signing the forward return the trade's way then inherits that drift.  So
every cell is also reported against a **name-matched placebo**: the same signed forward move
averaged over *every* session of the same name in the window.  A cell only means something if it
beats its own placebo.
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

import build as B                                  # noqa: E402
import directional as D                            # noqa: E402
import sweep_alerts as A                           # noqa: E402
from backtest.data import load_bars                # noqa: E402
from research.tharp_regime.tharp import classify as tharp_classify   # noqa: E402
from score_backtest import HORIZONS, cluster_ci, forward             # noqa: E402

OUT = ROOT / "out" / "desk"


def tharp_labels(sym: str, settled: str) -> pd.DataFrame | None:
    """Tharp market-type labels on the name's own long daily history."""
    try:
        b = load_bars([sym], B.THARP_START, settled, timeframe="1Day").frame.xs(sym, level="symbol")
    except Exception:
        return None
    b.index = pd.DatetimeIndex(b.index).tz_convert(B.TZ).normalize().tz_localize(None)
    b = b.sort_index()
    try:
        lab = tharp_classify(b[["high", "low", "close"]])
    except Exception:
        return None
    return lab if len(lab) else None


def label_before(lab: pd.DataFrame | None, sess: pd.Timestamp) -> dict | None:
    """The label a print on `sess` could have read: the prior close's row."""
    if lab is None:
        return None
    prior = lab[lab.index < sess]
    if prior.empty:
        return None
    r = prior.iloc[-1]
    d3, v = str(r["direction_3"]), str(r["volatility_2"])
    if d3 == "nan" or not np.isfinite(r["market_sqn"]):
        return None
    return {"dir3": d3, "dir5": str(r["direction"]), "vol2": v,
            "type6": str(r["market_type_6"]), "sqn": float(r["market_sqn"])}


def agreement(direction: str, lab: dict | None) -> str:
    """`agree` / `sideways` / `against` / `none` -- does the market type back the trade?"""
    if lab is None:
        return "none"
    want = "bull" if direction == "BULL" else "bear"
    other = "bear" if direction == "BULL" else "bull"
    return "agree" if lab["dir3"] == want else ("against" if lab["dir3"] == other else "sideways")


def cell(t: pd.DataFrame, mask: pd.Series, name: str, boot: int, h: int = 5) -> dict | None:
    sub = t[mask]
    if len(sub) < 5:
        return {"name": name, "n": len(sub), "thin": True}
    ms, los, his = cluster_ci(sub[f"s{h}"], sub["week"], boot)
    mr, lor, hir = cluster_ci(sub[f"r{h}"], sub["week"], boot)
    pl = sub[f"placebo_s{h}"].dropna()
    dl, dlo, dhi = cluster_ci(sub[f"s{h}"] - sub[f"placebo_s{h}"], sub["week"], boot)
    return {"name": name, "n": len(sub), "names": sub.ticker.nunique(), "thin": False,
            "s": ms, "s_lo": los, "s_hi": his, "r": mr, "r_lo": lor, "r_hi": hir,
            "hit": float((sub[f"r{h}"] > 0).mean()), "fav": float(sub["fav10"].mean()),
            "adv": float(sub["adv10"].mean()), "placebo": float(pl.mean()) if len(pl) else None,
            "delta": dl, "d_lo": dlo, "d_hi": dhi}


def show(rows: list[dict], h: int = 5) -> None:
    print(f"\n{'cell':<34}{'n':>5}{'names':>6}{f'sigma {h}d':>25}{f'raw {h}d':>23}"
          f"{'hit':>6}{'placebo':>9}{'excess sigma':>24}")
    for c in rows:
        if c is None:
            continue
        if c["thin"]:
            print(f"{c['name']:<34}{c['n']:>5}      — too few to read"); continue
        print(f"{c['name']:<34}{c['n']:>5}{c['names']:>6}"
              f"{c['s']:>+10.3f} [{c['s_lo']:+.3f},{c['s_hi']:+.3f}]"
              f"{c['r']:>+9.2%} [{c['r_lo']:+.2%},{c['r_hi']:+.2%}]"
              f"{c['hit']:>6.0%}{(c['placebo'] if c['placebo'] is not None else float('nan')):>+9.3f}"
              f"{c['delta']:>+10.3f} [{c['d_lo']:+.3f},{c['d_hi']:+.3f}]")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--months", type=int, default=0, help="0 = the whole badge-flow history")
    ap.add_argument("--boot", type=int, default=3000)
    ap.add_argument("--horizon", type=int, default=5, choices=HORIZONS)
    a = ap.parse_args()

    files = sorted(glob.glob(str(ROOT / "data" / "badge_flow" / "*.parquet")))
    settled = files[-1][-18:-8]
    if a.months:
        start = (pd.Timestamp(settled) - pd.Timedelta(days=int(a.months * 30.5))).strftime("%Y-%m-%d")
        files = [f for f in files if f[-18:-8] >= start]
    f = pd.concat([pd.read_parquet(x) for x in files], ignore_index=True)
    s = A.screen(f, **B.SCREEN)
    s = s[(~s["isIndex"]) & (~s["isETF"])].assign(direction=lambda x: D.direction(x))
    s = s[s["tradeSideCode"].isin(B.BUY_SIDES)]
    print(f"{len(s):,} buy-side badge prints · {s.ticker.nunique()} names · "
          f"{files[0][-18:-8]}..{settled}", file=sys.stderr)

    spy = load_bars(["SPY"], "2024-01-01", settled, timeframe="1Day").frame.xs("SPY", level="symbol")
    spy_r = np.log(spy["close"]).diff()
    spy_r.index = pd.DatetimeIndex(spy_r.index).tz_convert(B.TZ).normalize().tz_localize(None)
    spy_lab = tharp_labels("SPY", settled)
    print(f"SPY market type on {settled}: {label_before(spy_lab, pd.Timestamp(settled) + pd.Timedelta(days=1))}",
          file=sys.stderr)

    rows = []
    for i, (sym, g) in enumerate(s.groupby("ticker"), 1):
        try:
            bars = load_bars([sym], B.THARP_START, settled, timeframe="1Day").frame.xs(sym, level="symbol")
        except Exception:
            continue
        bars.index = pd.DatetimeIndex(bars.index).tz_convert(B.TZ).normalize().tz_localize(None)
        bars = bars.sort_index()
        if len(bars) < 260:
            continue
        d = B.enrich(bars)
        fwd = forward(d, spy_r)
        own = tharp_labels(sym, settled)
        # name-matched placebo: the signed forward move over every session of this name in the window
        lo_s, hi_s = pd.Timestamp(g["session"].min()), pd.Timestamp(g["session"].max())
        win = fwd[(fwd.index >= lo_s) & (fwd.index <= hi_s)]
        pl = {sgn: {h: float(np.nanmean(sgn * win[f"s{h}"])) for h in HORIZONS} for sgn in (1.0, -1.0)}

        for _, p in g.iterrows():
            sess = pd.Timestamp(p["session"])
            if sess not in d.index or sess not in fwd.index:
                continue
            prior = d[d.index < sess]
            if prior.empty or len(prior) < 220:
                continue
            tc = B.tech_checks(B.technicals_block(prior), p["direction"])
            sgn = 1.0 if p["direction"] == "BULL" else -1.0
            fr = fwd.loc[sess]
            sl, ol = label_before(spy_lab, sess), label_before(own, sess)
            rows.append({
                "id": p["id"], "ticker": sym, "session": p["session"], "week": f"{sym}-{sess:%G%V}",
                "direction": p["direction"], "premium": B._f(p["premium"]),
                "passed": tc["passed"], "n_checks": tc["n"],
                "spy_type": (sl or {}).get("type6"), "spy_dir3": (sl or {}).get("dir3"),
                "spy_sqn": (sl or {}).get("sqn"), "spy_agree": agreement(p["direction"], sl),
                "own_type": (ol or {}).get("type6"), "own_dir3": (ol or {}).get("dir3"),
                "own_agree": agreement(p["direction"], ol),
                **{f"s{h}": sgn * fr[f"s{h}"] for h in HORIZONS},
                **{f"r{h}": sgn * fr[f"r{h}"] for h in HORIZONS},
                **{f"placebo_s{h}": pl[sgn][h] for h in HORIZONS},
                "fav10": sgn * (fr["up10"] if sgn > 0 else fr["dn10"]),
                "adv10": sgn * (fr["dn10"] if sgn > 0 else fr["up10"]),
            })
        if i % 25 == 0:
            print(f"  [{i}] {sym} … {len(rows):,} prints scored", file=sys.stderr)

    t = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_parquet(OUT / "tech_regime_cut.parquet", index=False)
    h = a.horizon
    full = t[(t["n_checks"] == 4)]
    print(f"\nscored {len(t):,} prints · {t.ticker.nunique()} names · "
          f"{t.session.min()}..{t.session.max()} · {len(full):,} have all four checks available\n", file=sys.stderr)

    four = (t["n_checks"] == 4) & (t["passed"] == 4)
    print("=" * 140)
    print(f"THE ASK — 4/4 technicals and the Tharp market type agreeing, {h}-session forward move "
          f"signed the trade's way, clustered by ticker-week")
    print("=" * 140)
    show([cell(t, pd.Series(True, index=t.index), "all buy-side prints", a.boot, h),
          cell(t, four, "4/4 technicals", a.boot, h),
          cell(t, t["spy_agree"] == "agree", "market type agrees (SPY)", a.boot, h),
          cell(t, four & (t["spy_agree"] == "agree"), ">>> 4/4 AND agrees (SPY)", a.boot, h),
          cell(t, four & (t["spy_agree"] == "sideways"), "    4/4, type sideways", a.boot, h),
          cell(t, four & (t["spy_agree"] == "against"), "    4/4, type against", a.boot, h),
          cell(t, (~four) & (t["spy_agree"] == "agree"), "    not 4/4, type agrees", a.boot, h),
          cell(t, four & (t["own_agree"] == "agree"), ">>> 4/4 AND agrees (own name)", a.boot, h)], h)

    print("\nthe headline cell split by side, and by half of the window:")
    sel = four & (t["spy_agree"] == "agree")
    ss = sorted(t["session"].unique()); mid = ss[len(ss) // 2]
    show([cell(t, sel & (t["direction"] == "BULL"), "4/4 + agree · bulls", a.boot, h),
          cell(t, sel & (t["direction"] == "BEAR"), "4/4 + agree · bears", a.boot, h),
          cell(t, sel & (t["session"] <= mid), f"4/4 + agree · ≤{mid}", a.boot, h),
          cell(t, sel & (t["session"] > mid), f"4/4 + agree · >{mid}", a.boot, h)], h)

    print(f"\nchecks passed, monotonicity ({h}-session sigma, and excess over the name-matched placebo):")
    print(f"{'passed':<10}{'n':>6}{'names':>7}{'sigma':>25}{'excess':>25}{'hit':>6}")
    for k in range(5):
        c = cell(t, (t["n_checks"] == 4) & (t["passed"] == k), f"{k}/4", a.boot, h)
        if c["thin"]:
            print(f"{f'{k}/4':<10}{c['n']:>6}      — too few"); continue
        print(f"{f'{k}/4':<10}{c['n']:>6}{c['names']:>7}{c['s']:>+10.3f} [{c['s_lo']:+.3f},{c['s_hi']:+.3f}]"
              f"{c['delta']:>+10.3f} [{c['d_lo']:+.3f},{c['d_hi']:+.3f}]{c['hit']:>6.0%}")

    print("\nby market type, all prints (SPY's label on the prior close):")
    print(f"{'type':<22}{'n':>6}{'names':>7}{'sigma':>25}{'hit':>6}   n 4/4")
    for ty, gg in t.groupby("spy_type"):
        c = cell(t, t["spy_type"] == ty, str(ty), a.boot, h)
        n44 = int((four & (t["spy_type"] == ty)).sum())
        if c["thin"]:
            print(f"{str(ty):<22}{c['n']:>6}      — too few{'':>24}{n44:>8}"); continue
        print(f"{str(ty):<22}{c['n']:>6}{c['names']:>7}{c['s']:>+10.3f} [{c['s_lo']:+.3f},{c['s_hi']:+.3f}]"
              f"{c['hit']:>6.0%}{n44:>8}")

    print("\nhorizon sweep on the headline cell:")
    for hh in HORIZONS:
        c = cell(t, sel, f"h={hh}", a.boot, hh)
        if not c["thin"]:
            print(f"  h={hh:<3} n={c['n']:<5} sigma {c['s']:+.3f} [{c['s_lo']:+.3f},{c['s_hi']:+.3f}]"
                  f"   raw {c['r']:+.2%}   excess {c['delta']:+.3f} [{c['d_lo']:+.3f},{c['d_hi']:+.3f}]"
                  f"   hit {c['hit']:.0%}")
    print(f"\nwrote {OUT / 'tech_regime_cut.parquet'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
