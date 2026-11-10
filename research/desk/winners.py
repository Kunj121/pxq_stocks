"""What separates the signals that worked from the ones that did not?

    python research/desk/winners.py                  # the whole badge cache, buy-side
    python research/desk/winners.py --months 6 --boot 4000

**This is a fishing expedition and is labelled as one.** Roughly forty cells are scored below.
At the 5% level two of them are expected to clear by chance alone, so a cell that merely "looks
significant" means nothing here: the only candidates worth anything are the ones that hold their
sign and rough size in BOTH halves of the sample, and even those are hypotheses for a
pre-registered test, not results.

The outcome is deliberately the market-adjusted one. A bullish signal in a rising tape "wins"
without carrying any information, so the headline column is the idiosyncratic move in sigma units
(beta from a rolling 120-session regression on SPY, scaled by trailing 20-session idiosyncratic
vol), signed the trade's way. The raw move is shown beside it precisely so the gap between them
is visible — where raw is positive and sigma is flat, the answer is "the market went up".

Everything is point-in-time: the print row carries its own premium, IV, greeks, open interest and
routing, and every bar-derived feature reads the session BEFORE the print.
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

import build as B                          # noqa: E402
import directional as D                    # noqa: E402
import sweep_alerts as A                   # noqa: E402
from backtest.data import load_bars        # noqa: E402

HORIZON = 5
VOL_WIN, BETA_WIN = 20, 120
OUT = ROOT / "out" / "desk"


def panel(tickers: list[str], start: str, end: str) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    spyf = load_bars(["SPY"], start, end, timeframe="1Day").frame.xs("SPY", level="symbol")
    spy_r = np.log(spyf["close"]).diff()
    spy_r.index = pd.DatetimeIndex(spy_r.index).tz_convert(B.TZ).normalize().tz_localize(None)
    spy5 = spyf["close"].pct_change(5)
    spy5.index = spy_r.index
    for i in range(0, len(tickers), 40):
        chunk = tickers[i:i + 40]
        try:
            frame = load_bars(chunk, start, end, timeframe="1Day").frame
        except Exception:
            continue
        for sym, g in frame.groupby(level="symbol"):
            d = g.droplevel("symbol").sort_index()
            d.index = pd.DatetimeIndex(d.index).tz_convert(B.TZ).normalize().tz_localize(None)
            if len(d) < BETA_WIN + 30:
                continue
            d = B.enrich(d)
            r = np.log(d["close"]).diff()
            m = spy_r.reindex(d.index)
            beta = (r.rolling(BETA_WIN).cov(m) / m.rolling(BETA_WIN).var()).shift(1)
            idio = r - beta * m
            sig = idio.rolling(VOL_WIN).std().shift(1)
            fwd = idio.shift(-1).rolling(HORIZON).sum().shift(-(HORIZON - 1))
            d["y_sigma"] = fwd / (sig * np.sqrt(HORIZON))
            d["y_raw"] = d["close"].shift(-HORIZON) / d["close"] - 1
            d["mom5"] = d["close"].pct_change(5)
            d["mom20"] = d["close"].pct_change(20)
            d["beta"] = beta
            out[sym] = d
        print(f"  bars {min(i+40, len(tickers))}/{len(tickers)}", file=sys.stderr)
    return out, spy5


def cluster_ci(x: pd.Series, groups: pd.Series, n_boot: int, seed: int = 0):
    x = x.dropna()
    if len(x) < 20:
        return None, None, None, len(x)
    g = groups.reindex(x.index)
    keys = g.unique()
    by = {k: x[g == k].to_numpy() for k in keys}
    rng = np.random.default_rng(seed)
    means = np.array([np.concatenate([by[k] for k in rng.choice(keys, len(keys), replace=True)]).mean()
                      for _ in range(n_boot)])
    return float(x.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975)), len(x)


def cuts(t: pd.DataFrame) -> dict[str, pd.Series]:
    """Every feature, binned. Continuous ones into terciles so a cell is never a handful of prints."""
    def ter(c, lo="low", mid="mid", hi="high"):
        q = t[c].rank(pct=True)
        return pd.Series(np.where(q <= 1/3, f"{c} {lo}", np.where(q <= 2/3, f"{c} {mid}", f"{c} {hi}")),
                         index=t.index).where(t[c].notna())
    out = {
        "direction": t["direction"],
        "routing": t["trade_type"].where(t["trade_type"].isin(["ISO", "AUTO", "AUCT"]), "MULTI"),
        "side": t["side"],
        "opening": np.where(t["opening"], "opening", "not opening"),
        "moneyness": t["money"].str.replace("_", " ").str.lower(),
        "observed": t["observed"],
    }
    for c in ("premium", "dte", "iv", "iv_rv", "oi", "vol_oi", "delta_abs", "strike_dist",
              "rsi14", "adx", "bb_pctb", "gap200", "mom5", "mom20", "rv20", "beta", "vix", "spy5", "hour"):
        if c in t:
            out[c] = ter(c)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--months", type=int, default=0, help="0 = the whole cache")
    ap.add_argument("--boot", type=int, default=2000)
    a = ap.parse_args()

    files = sorted(glob.glob(str(ROOT / "data" / "badge_flow" / "*.parquet")))
    if a.months:
        start = (pd.Timestamp(files[-1][-18:-8]) - pd.Timedelta(days=int(a.months * 30.5))).strftime("%Y-%m-%d")
        files = [f for f in files if f[-18:-8] >= start]
    settled = files[-1][-18:-8]
    f = pd.concat([pd.read_parquet(x) for x in files], ignore_index=True)
    s = A.screen(f, **B.SCREEN)
    s = s[(~s["isIndex"]) & (~s["isETF"]) & s["tradeSideCode"].isin(B.BUY_SIDES)].assign(direction=lambda x: D.direction(x))
    print(f"{len(s):,} buy-side prints · {s.ticker.nunique()} names · {files[0][-18:-8]}..{settled}", file=sys.stderr)

    pan, spy5 = panel(sorted(s["ticker"].unique()), "2024-06-01", settled)
    vm = pd.read_parquet(B.VOL_MODEL)
    vm.index = pd.DatetimeIndex(vm.index).tz_localize(None) if vm.index.tz is None else pd.DatetimeIndex(vm.index).tz_convert(B.TZ).normalize().tz_localize(None)

    rows = []
    for _, p in s.iterrows():
        d = pan.get(p["ticker"])
        sess = pd.Timestamp(p["session"])
        if d is None or sess not in d.index:
            continue
        prior = d[d.index < sess]
        if prior.empty:
            continue
        pr, cur = prior.iloc[-1], d.loc[sess]
        iv = B._f(p["impliedVolatility"])
        iv = iv / 100 if iv else None
        rv20 = B._f(pr["rv20"])
        px, bid, ask = B._f(p["optionPrice"]), B._f(p["bidPrice"]), B._f(p["askPrice"])
        obs = "n/a"
        if None not in (px, bid, ask):
            obs = "at/through the quote" if (px >= ask - 1e-9 or px <= bid + 1e-9) else "inside the spread"
        sgn = 1.0 if p["direction"] == "BULL" else -1.0
        rows.append({
            "id": p["id"], "ticker": p["ticker"], "session": p["session"], "week": f"{p['ticker']}-{sess:%G%V}",
            "sector": str(p["sector"]).replace("_", " ").title(), "industry": str(p["industry"]).replace("_", " ").title(),
            "half": None, "direction": p["direction"], "side": p["tradeSideCode"].lower().replace("_", " "),
            "trade_type": p["tradeType"], "money": p["moneyness.moneyType"], "opening": bool(p["isOpeningPosition"]),
            "observed": obs, "premium": B._f(p["premium"]), "dte": B._f(p["dte"]), "iv": iv,
            "iv_rv": (iv / rv20) if iv and rv20 else None, "oi": B._f(p["openInterest"]),
            "vol_oi": (B._f(p["volume"]) / B._f(p["openInterest"])) if B._f(p["openInterest"]) else None,
            "delta_abs": abs(B._f(p["greeks.delta"]) or np.nan), "hour": p["ts"].hour + p["ts"].minute / 60,
            "strike_dist": sgn * (float(p["strikePrice"]) / float(p["stockPrice"]) - 1),
            "rsi14": B._f(pr["rsi14"]), "adx": B._f(pr["adx"]), "bb_pctb": B._f(pr["bb_pctb"]),
            "gap200": (float(pr["close"]) / float(pr["sma200"]) - 1) if B._f(pr["sma200"]) else None,
            "mom5": sgn * B._f(pr["mom5"]) if B._f(pr["mom5"]) is not None else None,
            "mom20": sgn * B._f(pr["mom20"]) if B._f(pr["mom20"]) is not None else None,
            "rv20": rv20, "beta": B._f(pr["beta"]),
            "vix": B._f(vm["vix"].get(sess)) if sess in vm.index else None,
            "spy5": B._f(spy5.get(sess)),
            "y_sigma": (sgn * B._f(cur["y_sigma"])) if B._f(cur["y_sigma"]) is not None else None,
            "y_raw": (sgn * B._f(cur["y_raw"])) if B._f(cur["y_raw"]) is not None else None,
        })
    t = pd.DataFrame(rows)
    before = len(t)
    t = t.dropna(subset=["y_sigma", "y_raw"])          # the newest prints have no five-session outcome yet
    print(f"dropped {before - len(t)} prints with no settled five-session outcome", file=sys.stderr)
    t["sess"] = pd.to_datetime(t["session"])
    t["half"] = np.where(t["sess"] < t["sess"].quantile(0.5), "H1", "H2")
    t.to_parquet(OUT / "winners.parquet", index=False)
    print(f"scored {len(t):,} prints with forward bars · {t.ticker.nunique()} names\n", file=sys.stderr)

    print("=" * 108)
    print("EXPLORATORY. ~40 cells below; about two clear 5% by chance. Only a split-half-stable sign counts.")
    print("=" * 108)
    base_s, lo_s, hi_s, n = cluster_ci(t["y_sigma"], t["week"], a.boot)
    base_r, lor, hir, _ = cluster_ci(t["y_raw"], t["week"], a.boot)
    print(f"\nbaseline, all {n:,} signals: sigma {base_s:+.3f} [{lo_s:+.3f},{hi_s:+.3f}]  ·  "
          f"raw {base_r:+.2%} [{lor:+.2%},{hir:+.2%}]  ·  {(t.y_raw > 0).mean():.0%} positive")
    print("(a positive raw with a flat sigma is the market, not the signal)\n")

    results = []
    for feat, lab in cuts(t).items():
        sub = pd.Series(lab, index=t.index).dropna()
        groups = sorted(sub.unique())
        if len(groups) < 2:
            continue
        print(f"--- {feat}")
        cells = []
        for gname in groups:
            m = sub[sub == gname].index
            ms, los, his, nn = cluster_ci(t.loc[m, "y_sigma"], t.loc[m, "week"], a.boot)
            if ms is None:
                print(f"    {str(gname):<26} n={len(m):<5} too few"); continue
            mr, _, _, _ = cluster_ci(t.loc[m, "y_raw"], t.loc[m, "week"], 200)
            clear = (los * his) > 0
            h1 = t.loc[m][t.loc[m, "half"] == "H1"]["y_sigma"].mean()
            h2 = t.loc[m][t.loc[m, "half"] == "H2"]["y_sigma"].mean()
            stable = np.isfinite(h1) and np.isfinite(h2) and (h1 * h2 > 0)
            flag = ("  <-- clear of zero" if clear else "") + ("  [both halves agree]" if clear and stable else "")
            print(f"    {str(gname):<26} n={nn:<5} sigma {ms:+.3f} [{los:+.3f},{his:+.3f}]  raw {mr:+.2%}"
                  f"   H1 {h1:+.2f} / H2 {h2:+.2f}{flag}")
            cells.append((feat, gname, nn, ms, los, his, clear, stable, h1, h2))
        results += cells
    print(f"\ncells scored: {len(results)}")
    clear = [c for c in results if c[6]]
    both = [c for c in clear if c[7]]
    print(f"clear of zero: {len(clear)}  (about {0.05*len(results):.0f} expected by chance)")
    print(f"clear AND same sign in both halves: {len(both)}")
    for c in both:
        print(f"   {c[0]} = {c[1]}: n={c[2]} sigma {c[3]:+.3f} [{c[4]:+.3f},{c[5]:+.3f}] · H1 {c[8]:+.2f} / H2 {c[9]:+.2f}")
    print(f"\nwrote {OUT / 'winners.parquet'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
