"""Technical analysis for one ticker: indicators, levels, relative strength.

    python research/technicals/technicals.py APP --live 285.95

Historical bars come from Alpaca via `python -m backtest fetch`, per the
`data-routing` skill. The live price does **not**: Robinhood is the live lane and
its tools are callable only from the tool layer, so the caller passes `--live`.
Without it the report still builds and every "live vs" line reads off the last
completed close instead — stated as such, never silently substituted.

**The in-progress bar is always dropped.** A partial day has a real close field
holding a fake close, which would poison every moving average and oscillator in
the report. `--asof` reports an earlier session instead, for backtesting a read.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

#: Wilder's smoothing is `alpha = 1/n`, not the `2/(n+1)` of a standard EMA.
#: RSI, ATR and ADX all use it; using span= there inflates RSI by ~2 points and
#: silently disagrees with every chart package.
def _wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def fetch(symbol: str, years: int, no_fetch: bool,
          tf: str = "1Day") -> pd.DataFrame:
    """Bars for one symbol, newest bar possibly in progress."""
    out = ROOT / "data" / f"{symbol}_{tf}.parquet"
    if not no_fetch:
        start = (pd.Timestamp.now(tz="America/New_York")
                 - pd.DateOffset(years=years)).strftime("%Y-%m-%d")
        r = subprocess.run(
            [sys.executable, "-m", "backtest", "fetch", "--symbols", symbol,
             "--start", start, "--timeframe", tf, "--session", "regular"],
            cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout[-2000:] + r.stderr[-2000:], file=sys.stderr)
            raise SystemExit(f"fetch failed for {symbol}")
    if not out.exists():
        raise SystemExit(f"no bars at {out} (drop --no-fetch?)")
    d = pd.read_parquet(out).reset_index()
    d = d[d["symbol"] == symbol].set_index("timestamp").sort_index()
    return d[~d.index.duplicated(keep="last")]


def bars_per_day(d: pd.DataFrame) -> float:
    """Median bars per session. Drives annualisation and every lookback window.

    Measured, not assumed: half days, holidays and feed gaps all break a
    hardcoded constant, and an 1Hour pull is 7 bars/session only on a full day.
    """
    n = d.groupby(d.index.date).size()
    return float(n.median()) if len(n) else 1.0


def indicators(d: pd.DataFrame) -> pd.DataFrame:
    c, h, l, v = d["close"], d["high"], d["low"], d["volume"]
    for n in (20, 50, 100, 200):
        d[f"sma{n}"] = c.rolling(n).mean()
    d["ema21"] = c.ewm(span=21, adjust=False).mean()

    delta = c.diff()
    rs = (_wilder(delta.clip(lower=0), 14)
          / _wilder(-delta.clip(upper=0), 14))
    d["rsi14"] = 100 - 100 / (1 + rs)

    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    d["macd"] = macd
    d["macd_sig"] = macd.ewm(span=9, adjust=False).mean()
    d["macd_hist"] = d["macd"] - d["macd_sig"]

    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()],
                   axis=1).max(axis=1)
    d["atr14"] = _wilder(tr, 14)

    mb, sd = c.rolling(20).mean(), c.rolling(20).std()
    d["bb_up"], d["bb_lo"], d["bb_mid"] = mb + 2 * sd, mb - 2 * sd, mb
    d["bb_pctb"] = (c - d["bb_lo"]) / (d["bb_up"] - d["bb_lo"])
    d["bb_width"] = (d["bb_up"] - d["bb_lo"]) / mb

    upm, dnm = h.diff(), -l.diff()
    plus = pd.Series(np.where((upm > dnm) & (upm > 0), upm, 0.0), index=d.index)
    minus = pd.Series(np.where((dnm > upm) & (dnm > 0), dnm, 0.0), index=d.index)
    atr = _wilder(tr, 14)
    d["pdi"] = 100 * _wilder(plus, 14) / atr
    d["mdi"] = 100 * _wilder(minus, 14) / atr
    d["adx"] = _wilder(100 * (d["pdi"] - d["mdi"]).abs() / (d["pdi"] + d["mdi"]), 14)

    d["obv"] = (np.sign(c.diff()).fillna(0) * v).cumsum()
    d["vol20"] = v.rolling(20).mean()
    return d


def report(sym: str, d: pd.DataFrame, live: float | None, bench: str,
           b: pd.Series | None, dropped: pd.Timestamp | None,
           tf: str = "1Day", bpd: float = 1.0) -> None:
    c, last = d["close"], d.iloc[-1]
    # Everything below is expressed in SESSIONS and converted to bars here, so
    # the same windows mean the same span of market time on any timeframe.
    S = lambda days: max(2, int(round(days * bpd)))          # noqa: E731
    ann = np.sqrt(252 * bpd)                                  # vol annualiser
    LONG = min(len(d), S(504))        # the "2 year" percentile window
    SHELF = min(len(d), S(378))       # the volume-at-price window
    span = lambda n: f"{n/bpd/252:.1f}y" if n/bpd >= 252 else f"{n/bpd:.0f}d"  # noqa: E731
    px = live if live is not None else last.close
    tag = "live" if live is not None else f"close {d.index[-1]:%Y-%m-%d}"
    prev = last.close

    print(f"=== {sym} — technical read [{tf}] ===")
    print(f"bars: {len(d)} completed @ {bpd:g}/session, "
          f"{d.index[0]:%Y-%m-%d %H:%M} -> {d.index[-1]:%Y-%m-%d %H:%M}"
          + (f"   (dropped in-progress {dropped:%Y-%m-%d %H:%M})" if dropped is not None else ""))
    if live is None:
        print("NO --live PRICE GIVEN: every 'vs' line below reads off the last close.")
    print(f"\nprice ({tag}) {px:.2f}   prior close {prev:.2f}   {px/prev-1:+.2%}")

    print("\n--- trend ---")
    for k, n in (("sma20", 20), ("ema21", 21), ("sma50", 50),
                 ("sma100", 100), ("sma200", 200)):
        eq = "" if bpd == 1 else f"  [{n/bpd:.0f} sessions]"
        print(f"  {k.upper():>6} {last[k]:9.2f}   {tag} vs {px/last[k]-1:+7.1%}{eq}")
    stack = [last[f"sma{n}"] for n in (20, 50, 100, 200)]
    order = ("bearish (20<50<100<200)" if stack == sorted(stack)
             else "bullish (20>50>100>200)" if stack == sorted(stack, reverse=True)
             else "mixed / crossing")
    print(f"  MA stack: {order}")
    gap = px / last.sma200 - 1
    pct = (((c / d["sma200"]) - 1).tail(LONG) > gap).mean()
    print(f"  gap to SMA200 {gap:+.1%} — {pct:.0%} of the last {span(LONG)} "
          f"traded further above")

    print("\n--- momentum ---")
    print(f"  RSI14 {last.rsi14:5.1f}")
    print(f"  ADX {last.adx:5.1f}  (+DI {last.pdi:.1f} / -DI {last.mdi:.1f})"
          f"  -> {'trending' if last.adx >= 25 else 'weak/rangebound trend strength'}")
    print(f"  MACD {last.macd:+.2f} vs signal {last.macd_sig:+.2f}, hist {last.macd_hist:+.2f}"
          f"  ({'above' if last.macd > last.macd_sig else 'below'} signal,"
          f" hist {'rising' if last.macd_hist > d['macd_hist'].iloc[-2] else 'falling'})")

    print("\n--- volatility ---")
    print(f"  ATR14 {last.atr14:.2f} = {last.atr14/last.close:.2%} of price"
          f"   -> 1d 1sigma {px-last.atr14:.0f} / {px+last.atr14:.0f}")
    print(f"  BB lo {last.bb_lo:.2f} / mid {last.bb_mid:.2f} / up {last.bb_up:.2f}"
          f"   %B {last.bb_pctb:+.2f}")
    bw = (d["bb_width"].tail(LONG) < last.bb_width).mean()
    print(f"  BB width {last.bb_width:.3f} = {bw:.0%} percentile of {span(LONG)}"
          f"   {'<-- SQUEEZE' if bw <= 0.15 else ''}")
    r = np.log(c).diff()
    print(f"  realised vol: 20d {r.tail(S(20)).std()*ann:.1%}  "
          f"60d {r.tail(S(60)).std()*ann:.1%}  252d {r.tail(S(252)).std()*ann:.1%}")
    wk = r.tail(S(20)).std() * np.sqrt(5 * bpd)
    print(f"  1-week 1sigma from 20d vol: {wk:.1%} = ${px*wk:.0f}")
    print(f"  volume {last.volume:,.0f} vs 20-bar avg {last.vol20:,.0f} = "
          f"{last.volume/last.vol20:.2f}x")

    print("\n--- structure ---")
    for days, lab in ((252, "52w"), (126, "6m"), (63, "3m"), (21, "1m"),
                      (5, "5d"), (1, "1d")):
        n = S(days)
        if len(d) < n or (bpd == 1 and days < 21):
            continue
        w = d.tail(n)
        print(f"  {lab:>4}: high {w.high.max():8.2f} ({w.high.idxmax():%m-%d %H:%M})"
              f"   low {w.low.min():8.2f} ({w.low.idxmin():%m-%d %H:%M})"
              f"   ret {c.iloc[-1]/c.iloc[-n]-1:+7.1%}")
    ath = d.high.max()
    print(f"  period high {ath:.2f} ({d.high.idxmax():%Y-%m-%d}) — {tag} is {px/ath-1:.1%} off it")
    n_down = 0
    for x in c.diff().iloc[::-1]:
        if x < 0: n_down += 1
        else: break
    n_up = 0
    for x in c.diff().iloc[::-1]:
        if x > 0: n_up += 1
        else: break
    print(f"  streak: {n_down} lower closes / {n_up} higher closes")
    print(f"  closes below SMA20: "
          f"{int((c.tail(S(60)) < d['sma20'].tail(S(60))).sum())} of last {S(60)} bars")

    # Volume-at-price: where trade actually happened, not where lines are drawn.
    w = d.tail(SHELF)
    bins = np.linspace(w.low.min(), w.high.max(), 41)
    typ = (w.high + w.low + w.close) / 3
    vap = (pd.Series(w.volume.values, index=pd.cut(typ, bins))
           .groupby(level=0, observed=True).sum().sort_values(ascending=False))
    print(f"\n--- heaviest volume shelves, last {span(SHELF)} ---")
    above = below = 0
    for iv, vol in vap.head(8).items():
        here = iv.left <= px <= iv.right
        print(f"  ${iv.left:7.0f}-{iv.right:7.0f}  {vol/1e6:6.1f}M"
              f"  {'<-- price here' if here else ''}")
    for iv, vol in vap.head(8).items():
        if iv.right < px: below += vol
        elif iv.left > px: above += vol
    print(f"  of the top-8 shelf volume: {above/1e6:.0f}M sits ABOVE price, "
          f"{below/1e6:.0f}M BELOW")

    k = 10
    z = d.tail(LONG)
    ph = z.high[z.high == z.high.rolling(2*k+1, center=True).max()]
    pl = z.low[z.low == z.low.rolling(2*k+1, center=True).min()]
    rows = [(ts, kind, p) for s, kind in ((ph, "high"), (pl, "low"))
            for ts, p in s.items() if abs(p/px - 1) < 0.25]
    print(f"\n--- swing pivots within 25% of price ({span(LONG)}, 10-bar window) ---")
    for ts, kind, p in sorted(rows, key=lambda r: r[2]):
        print(f"  {ts:%Y-%m-%d}  {kind:>4} {p:8.2f}  ({p/px-1:+6.1%})")

    if b is not None:
        j = pd.concat([c.rename("x"), b.rename("b")], axis=1).dropna()
        print(f"\n--- relative strength vs {bench} ---")
        for days, lab in ((21, "1m"), (63, "3m"), (126, "6m"), (252, "12m")):
            n = S(days)
            if len(j) < n:
                continue
            ra = j.x.iloc[-1]/j.x.iloc[-n] - 1
            rb = j.b.iloc[-1]/j.b.iloc[-n] - 1
            print(f"  {lab:>3}: {sym} {ra:+7.1%}   {bench} {rb:+7.1%}   spread {ra-rb:+7.1%}")
        rsl = j.x / j.b
        print(f"  RS line vs its 50d avg: {rsl.iloc[-1]/rsl.rolling(50).mean().iloc[-1]-1:+.1%}")
        print(f"  RS line percentile of last {span(min(len(rsl), S(252)))}: "
              f"{(rsl.tail(S(252)) <= rsl.iloc[-1]).mean():.0%}")
        lr = np.log(j).diff().dropna()
        n60 = S(60)
        print(f"  beta {np.cov(lr.x, lr.b)[0,1]/np.var(lr.b):.2f} full / "
              f"{np.cov(lr.x.tail(n60), lr.b.tail(n60))[0,1]/np.var(lr.b.tail(n60)):.2f} 60d"
              f"   corr60 {lr.x.tail(n60).corr(lr.b.tail(n60)):.2f}")

    print(f"\n--- last 12 bars ({tf}) ---")
    t = d.tail(12)[["open", "high", "low", "close", "volume", "rsi14"]].copy()
    t["chg%"] = c.pct_change().tail(12) * 100
    t["vol_x"] = (d["volume"] / d["vol20"]).tail(12)
    t.index = t.index.strftime("%m-%d" if bpd == 1 else "%m-%d %H:%M")
    print(t.to_string(formatters={
        "open": "{:.2f}".format, "high": "{:.2f}".format, "low": "{:.2f}".format,
        "close": "{:.2f}".format, "volume": "{:,.0f}".format,
        "rsi14": "{:.1f}".format, "chg%": "{:+.1f}".format, "vol_x": "{:.2f}x".format}))

    # Oscillator base rate, split by trend regime. Unconditional oversold stats
    # on a name that spent the sample in an uptrend are survivorship, not edge.
    rsi = d["rsi14"]
    oversold = (rsi < 35) & (rsi.shift() >= 35)
    overbought = (rsi > 70) & (rsi.shift() <= 70)
    sig, lab = ((oversold, "RSI<35 cross") if last.rsi14 < 50
                else (overbought, "RSI>70 cross"))
    below = c < d["sma200"]
    now_below = bool(below.iloc[-1])
    print(f"\n--- {lab} base rate, split by trend regime ---")
    for name, mask in (("below SMA200", sig & below), ("above SMA200", sig & ~below)):
        marker = "  <-- today's regime" if (name.startswith("below") == now_below) else ""
        for hz in (5, 10, 21):
            f = ((c.shift(-hz)/c - 1)[mask]).dropna()
            if len(f):
                print(f"  {name:<12} {hz:>2}d: n={len(f):<3} median {f.median():+6.1%}"
                      f"  mean {f.mean():+6.1%}  win {(f>0).mean():3.0%}"
                      f"  worst {f.min():+6.1%}{marker if hz == 5 else ''}")
    print("  NOTE: these n are small. Report them as anecdote, never as an edge.")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("symbol")
    p.add_argument("--live", type=float,
                   help="live price from Robinhood get_equity_quotes (the live lane)")
    p.add_argument("--bench", default="QQQ", help="relative-strength benchmark (default QQQ)")
    p.add_argument("--years", type=int, default=3, help="history to pull (default 3)")
    p.add_argument("--asof", help="report this session instead of the latest, YYYY-MM-DD")
    p.add_argument("--timeframe", "--tf", default="1Day", dest="timeframe",
                   help="bar size: 1Day (default), 1Hour, 30Min, 15Min, 1Week...")
    p.add_argument("--no-fetch", action="store_true", help="use the cached parquet as-is")
    a = p.parse_args()
    sym = a.symbol.upper()

    raw = fetch(sym, a.years, a.no_fetch, a.timeframe)
    if a.asof:
        raw = raw[raw.index.strftime("%Y-%m-%d") <= a.asof]
        dropped = None
    else:
        # The newest bar is in progress whenever the session is not yet settled.
        dropped = raw.index[-1]
        raw = raw.iloc[:-1]
    if len(raw) < 220:
        print(f"WARNING: only {len(raw)} bars — SMA200 and the 2y percentiles are "
              f"unreliable or NaN.", file=sys.stderr)

    bpd = bars_per_day(raw)
    d = indicators(raw.copy())

    b = None
    if a.bench and a.bench.upper() != sym:
        bd = fetch(a.bench.upper(), a.years, a.no_fetch, a.timeframe)
        b = bd["close"]
        b = b[b.index <= d.index[-1]]

    report(sym, d, a.live, a.bench.upper(), b, dropped, a.timeframe, bpd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
