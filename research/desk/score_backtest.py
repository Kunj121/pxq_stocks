"""Replay the desk's play score point-in-time, and score what followed in the stock.

    python research/desk/score_backtest.py                      # last 3 months
    python research/desk/score_backtest.py --months 6 --boot 4000

**This is in-sample by construction and cannot validate the score.** The weights in
`build.WEIGHTS` were set on 2026-10-26 by judgement, while looking at this period's prints. A
backtest over the same window asks a strictly weaker question: *does the score separate outcomes
at all here?* A null in-sample is decisive (nothing to carry forward); a positive in-sample
result is the floor a real out-of-sample test would have to clear later, not evidence.

What is replayed with no look-ahead:

    sweep     the print row itself — side, premium, routing
    edge      profile levels that existed BEFORE the print (prior session's VA, naked POCs, the
              20-session composite), in ATR units of the prior close; `build.name_profile`
    tech      trend, cross, RSI, %B at the prior close
    fund      the panel month ending strictly before the print; guidance lines dated on or before
              it; the previous report's beat/miss
    cost      the bid-ask the vendor recorded ON the print, and the IV rank series by session

What is NOT, and how it is handled:

    news      the live score counts 7-day headlines; a dated pull per print is not worth its cost,
              so the catalyst term here runs on earnings and guidance only
    skew      the live score taxes a steep 25-delta skew against the side bought; the term
              structure is a per-session call per name, so it is held neutral
    earnings  dates come from today's corrected calendar, which was a vendor placeholder at the
              time for some names (`earnings-source-is-robinhood`). The bias is small and it
              flatters the catalyst term, so it is the one place this replay is optimistic.

So this is `score_pit`, a variant of the live score with two of six terms neutralised, stated
rather than hidden. The forward side is the standard: market-adjusted idiosyncratic return in
sigma units of trailing vol, signed the trade's way, clustered by ticker-week.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(ROOT / "research" / "quantdata"), str(ROOT / "research" / "sweep_events")]

import build as B                          # noqa: E402
import directional as D                    # noqa: E402
import sweep_alerts as A                   # noqa: E402
from backtest.data import load_bars        # noqa: E402
from research.volume_profile.profile import _snap, load_minutes   # noqa: E402

HORIZONS = (1, 5, 10)
VOL_WIN, BETA_WIN = 20, 120
OUT = ROOT / "out" / "desk"
IVR_CACHE = OUT / "cache" / "iv_rank_history.json"
BUCKETS = [(0, 60), (60, 70), (70, 80), (80, 90), (90, 101)]


def iv_rank_history(tickers: list[str]) -> dict:
    """One `qd_get_iv_rank` call per name gives a per-session series — cheap and point-in-time."""
    cache = json.loads(IVR_CACHE.read_text()) if IVR_CACHE.is_file() else {}
    from client import QuantData
    qd = QuantData()
    for t in tickers:
        if t in cache:
            continue
        try:
            f, _ = qd.frame("qd_get_iv_rank", ticker=t, lookBackPeriod=252, maturity=30)
            rows = {}
            if len(f):
                for (d, ct), g in f.groupby(["sessionDate", "contractType"]):
                    r = g.iloc[-1]
                    lo, hi, iv = float(r.windowMinIv), float(r.windowMaxIv), float(r.lastIv)
                    rows.setdefault(str(d), {})[ct.lower()] = (iv - lo) / (hi - lo) if hi > lo else None
            cache[t] = rows
        except Exception as ex:
            cache[t] = {"__error__": str(ex)[:80]}
        print(f"  iv_rank {t}: {len(cache[t])} sessions", file=sys.stderr)
    IVR_CACHE.parent.mkdir(parents=True, exist_ok=True)
    IVR_CACHE.write_text(json.dumps(cache))
    return cache


def forward(d: pd.DataFrame, spy_r: pd.Series) -> pd.DataFrame:
    """Forward market-adjusted return in sigma units, and the raw move, per session."""
    r = np.log(d["close"]).diff()
    m = spy_r.reindex(r.index)
    beta = (r.rolling(BETA_WIN).cov(m) / m.rolling(BETA_WIN).var()).shift(1)
    idio = r - beta * m
    sig = idio.rolling(VOL_WIN).std().shift(1)
    out = pd.DataFrame(index=d.index)
    for h in HORIZONS:
        fwd = idio.shift(-1).rolling(h).sum().shift(-(h - 1))
        out[f"s{h}"] = fwd / (sig * np.sqrt(h))
        out[f"r{h}"] = d["close"].shift(-h) / d["close"] - 1
    # excursions over the 10 sessions after the print
    hi = d["high"].shift(-1).rolling(10).max().shift(-9)
    lo = d["low"].shift(-1).rolling(10).min().shift(-9)
    out["up10"] = hi / d["close"] - 1
    out["dn10"] = lo / d["close"] - 1
    return out


def cluster_ci(x: pd.Series, groups: pd.Series, n_boot: int, seed: int = 0):
    x = x.dropna()
    if len(x) < 5:
        return None, None, None
    g = groups.reindex(x.index)
    keys = g.unique()
    by = {k: x[g == k].values for k in keys}
    rng = np.random.default_rng(seed)
    means = np.array([np.concatenate([by[k] for k in rng.choice(keys, len(keys), replace=True)]).mean()
                      for _ in range(n_boot)])
    return float(x.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--months", type=int, default=3)
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--min-prints", type=int, default=1, help="skip names with fewer buy-side prints")
    a = ap.parse_args()

    files = sorted(glob.glob(str(ROOT / "data" / "badge_flow" / "*.parquet")))
    start = (pd.Timestamp(files[-1][-18:-8]) - pd.Timedelta(days=int(a.months * 30.5))).strftime("%Y-%m-%d")
    win = [f for f in files if f[-18:-8] >= start]
    f = pd.concat([pd.read_parquet(x) for x in win], ignore_index=True)
    s = A.screen(f, **B.SCREEN)
    s = s[(~s["isIndex"]) & (~s["isETF"])].assign(direction=lambda x: D.direction(x))
    s = s[s["tradeSideCode"].isin(B.BUY_SIDES)]                  # a play is bought, by the standing rule
    counts = s["ticker"].value_counts()
    s = s[s["ticker"].isin(counts[counts >= a.min_prints].index)]
    settled = files[-1][-18:-8]
    print(f"{len(s):,} buy-side prints · {s.ticker.nunique()} names · {win[0][-18:-8]}..{settled}", file=sys.stderr)

    ivr = iv_rank_history(sorted(s["ticker"].unique()))
    earn = pd.read_parquet(B.EARNINGS); earn["date"] = pd.to_datetime(earn["date"])
    guid = pd.read_parquet(B.GUIDANCE) if B.GUIDANCE.is_file() else pd.DataFrame(columns=["symbol", "session"])
    guid["session"] = pd.to_datetime(guid["session"])
    pan = pd.read_parquet(B.PANEL)
    months = sorted(pan.index.get_level_values("month_end").unique())

    spy = load_bars(["SPY"], "2024-09-01", settled, timeframe="1Day").frame.xs("SPY", level="symbol")
    spy_r = np.log(spy["close"]).diff()
    spy_r.index = pd.DatetimeIndex(spy_r.index).tz_convert(B.TZ).normalize().tz_localize(None)

    rows = []
    for i, (sym, g) in enumerate(s.groupby("ticker"), 1):
        try:
            bars = load_bars([sym], B.DAILY_START, settled, timeframe="1Day").frame.xs(sym, level="symbol")
        except Exception:
            continue
        bars.index = pd.DatetimeIndex(bars.index).tz_convert(B.TZ).normalize().tz_localize(None)
        if len(bars) < 60:
            continue
        d = B.enrich(bars.sort_index())
        fwd = forward(d, spy_r)
        rel = float(((d["high"] - d["low"]) / d["close"]).tail(252).median())
        width = _snap(rel * float(d["close"].iloc[-1]) / 40)
        first = g["session"].min()
        m0 = (pd.Timestamp(first) - pd.Timedelta(days=int(B.PROFILE_SESSIONS * 1.6))).strftime("%Y-%m-%d")
        try:
            mins = load_minutes(sym, m0, settled)
        except Exception:
            mins = None
        edges = {}
        if mins is not None and not mins.empty:
            for sess, gs in g.groupby("session"):
                try:
                    _, e, _, _ = B.name_profile(sym, sess, sess, width, gs, d, m=mins)
                    edges.update(e)
                except Exception:
                    pass
        print(f"  [{i}] {sym}: {len(g)} prints, {sum(1 for v in edges.values() if v)} with an edge", file=sys.stderr)

        for _, p in g.iterrows():
            sess = pd.Timestamp(p["session"])
            if sess not in d.index or sess not in fwd.index:
                continue
            prior = d[d.index < sess]
            if prior.empty:
                continue
            tech = B.technicals_block(prior)
            nb = {"tech": tech}
            # fundamentals: the panel month ending strictly before the print
            mths = [x for x in months if x < sess]
            if mths:
                last = pan.xs(mths[-1], level="month_end")
                if sym in last.index:
                    x = last.loc[sym]
                    fam = {k: x[v].rank(pct=True).mean() if False else None for k, v in B.FAMILIES.items()}
                    ranks = {k: last[v].rank(pct=True).mean(axis=1).get(sym) for k, v in B.FAMILIES.items()}
                    comp = np.nanmean([v for v in ranks.values() if v is not None]) if ranks else None
                    nb["fund"] = {"composite": float(comp) if comp is not None and np.isfinite(comp) else None}
            gsub = guid[(guid["symbol"] == sym) & (guid["session"] <= sess)].sort_values("session")
            if len(gsub):
                r = gsub.iloc[-1]
                nb["guidance"] = {"vs_consensus": None if pd.isna(r["vs_consensus"]) else int(r["vs_consensus"]),
                                  "sessions_ago": B.bdays(r["session"].strftime("%Y-%m-%d"), p["session"]),
                                  "label": r["label"]}
            nb["earnings"] = B.earnings_block(earn, sym, p["session"])
            nb["news"] = {"n": 0}                       # neutralised: see the docstring
            rank = (ivr.get(sym) or {}).get(p["session"], {})
            nb["vol"] = {"iv_rank": {"call": {"rank": rank.get("call")}, "put": {"rank": rank.get("put")}},
                         "skew30": None}                # neutralised
            spread = (_f := B._f)(p["bidAskSpread"])
            mid = _f(p["optionPrice"])
            row = {"side": p["tradeSideCode"], "direction": p["direction"], "premium": _f(p["premium"]),
                   "trade_type": p["tradeType"], "expired": False, "dte_now": int(max(p["dte"], 2)),
                   "now": {"spread_pct": (spread / mid) if spread is not None and mid else None}}
            sc = B.score_print(row, nb, edges.get(p["id"]))
            e = edges.get(p["id"])
            sgn = 1.0 if p["direction"] == "BULL" else -1.0
            fr = fwd.loc[sess]
            rows.append({
                "id": p["id"], "ticker": sym, "session": p["session"], "week": f"{sym}-{sess:%G%V}",
                "direction": p["direction"], "premium": _f(p["premium"]), "score": sc["total"],
                "edge": (e or {}).get("status"), "setup": (e or {}).get("setup"),
                "tech_frac": sc["tech_checks"]["fraction"], "fund": sc["parts"]["fund"],
                "catalyst": sc["parts"]["catalyst"], "cost": sc["parts"]["cost"], "edge_pt": sc["parts"]["edge"],
                **{f"s{h}": sgn * fr[f"s{h}"] for h in HORIZONS},
                **{f"r{h}": sgn * fr[f"r{h}"] for h in HORIZONS},
                "fav10": sgn * (fr["up10"] if sgn > 0 else fr["dn10"]),
                "adv10": sgn * (fr["dn10"] if sgn > 0 else fr["up10"]),
            })
    t = pd.DataFrame(rows)
    t.to_parquet(OUT / "score_backtest.parquet", index=False)
    print(f"\nscored {len(t):,} prints · {t.ticker.nunique()} names\n", file=sys.stderr)

    print("=" * 104)
    print("IN-SAMPLE. The weights were set on 2026-10-26 looking at this period. This cannot validate the score.")
    print("=" * 104)
    print(f"\nscore distribution: {t.score.describe()[['min','25%','50%','75%','max']].round(1).to_dict()}")
    print("counts by bucket:", {f"{lo}-{hi if hi<101 else '100'}": int(((t.score >= lo) & (t.score < hi)).sum())
                                for lo, hi in BUCKETS})
    print(f"\n{'bucket':<10}{'n':>6}{'names':>7}" + "".join(f"{f'{k}5d':>26}" for k in ("sigma", "raw ")) +
          f"{'hit 5d':>9}{'fav10':>9}{'adv10':>9}")
    for lo, hi in BUCKETS:
        sub = t[(t.score >= lo) & (t.score < hi)]
        if len(sub) < 5:
            print(f"{f'{lo}-{hi if hi<101 else 100}':<10}{len(sub):>6}{sub.ticker.nunique():>7}   too few"); continue
        ms, los, his = cluster_ci(sub["s5"], sub["week"], a.boot)
        mr, lor, hir = cluster_ci(sub["r5"], sub["week"], a.boot)
        hit = (sub["r5"] > 0).mean()
        print(f"{f'{lo}-{hi if hi<101 else 100}':<10}{len(sub):>6}{sub.ticker.nunique():>7}"
              f"{ms:>+10.3f} [{los:+.3f},{his:+.3f}]"
              f"{mr:>+10.2%} [{lor:+.2%},{hir:+.2%}]"
              f"{hit:>9.0%}{sub['fav10'].mean():>+9.2%}{sub['adv10'].mean():>+9.2%}")

    print("\nthe 90+ subset, print by print:")
    top = t[t.score >= 90].sort_values("session")
    if len(top):
        print(f"{'session':<12}{'ticker':<7}{'dir':<6}{'score':>6}{'edge':>7}{'r1':>8}{'r5':>8}{'r10':>8}{'fav10':>8}{'adv10':>8}")
        for _, r in top.iterrows():
            fmt = lambda v: "—" if pd.isna(v) else f"{v:+.1%}"
            print(f"{r.session:<12}{r.ticker:<7}{r.direction:<6}{r.score:>6.0f}{str(r.edge):>7}"
                  f"{fmt(r.r1):>8}{fmt(r.r5):>8}{fmt(r.r10):>8}{fmt(r.fav10):>8}{fmt(r.adv10):>8}")
        for h in HORIZONS:
            m, lo_, hi_ = cluster_ci(top[f"r{h}"], top["week"], a.boot)
            if m is not None:
                print(f"  mean r{h} {m:+.2%}  95% CI [{lo_:+.2%}, {hi_:+.2%}]  n={top[f'r{h}'].notna().sum()}")
    else:
        print("  none reached 90.")

    print("\nrank correlation of the score with what followed (Spearman, all prints):")
    for h in HORIZONS:
        sub = t[["score", f"r{h}", f"s{h}"]].dropna()
        print(f"  h={h:<3} n={len(sub):<5} vs raw {sub.score.corr(sub[f'r{h}'], method='spearman'):+.3f}"
              f"   vs sigma {sub.score.corr(sub[f's{h}'], method='spearman'):+.3f}")
    print("\ncomponent vs 5-session sigma move (Spearman):")
    for c in ("edge_pt", "tech_frac", "fund", "catalyst", "cost"):
        sub = t[[c, "s5"]].dropna()
        print(f"  {c:<10} n={len(sub):<5} {sub[c].corr(sub['s5'], method='spearman'):+.3f}")
    print(f"\nwrote {OUT / 'score_backtest.parquet'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
