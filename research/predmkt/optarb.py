"""Polymarket stock-price markets vs the option-implied probability of the same payoff.  NVDA and SPX/SPY.

Markets (Polymarket, resolved, from data/predmkt/polymarket_events.parquet):
  NVDA_ABOVE   "NVIDIA (NVDA) closes above ___ on <date>" / "NVIDIA (NVDA) finish week of ... above ___"  -> NVDA close > K
  SPX_UPDOWN   "S&P 500 (SPX) Up or Down on <date>"        -> SPX close > prior SPX close (priced off SPY: SPY close > prior SPY close)
  SPY_UPDOWN   "SPY (SPY) Up or Down on <date>"            -> SPY close > prior close
  SPY_ABOVE    "S&P 500 (SPY) closes above ___ on <date>"   -> SPY close > K
Only dates with a listed option expiry on the resolution date are kept (NVDA lists Mon/Wed/Fri-type expiries; SPY daily).
SPX/SPY up-down markets are dropped on SPY ex-dividend days, where SPY falls by the dividend and SPX does not.

Hourly: Polymarket Yes price (clob prices-history fidelity=60, the stamp at the top of the hour) vs the option chain's
1Hour bars for the hour just ended, 10:00-16:00 ET, on the days the market is open.  The option-implied probability:
implied vols of the OTM calls and puts from each bar's VWAP and the underlying's VWAP of the same bar, a volume-weighted
quadratic smile in log-moneyness, then the skew-corrected digital  P(S_T > K) = N(d2) - S phi(d1) sqrt(T) dsigma/dK.

Fixed before looking:
  A1  the gap  PM - P_opt  : size and how often it clears costs
  A2  who is right: Brier score of PM vs P_opt against the outcome, same market-hours
  A3  the trade: first hour a market's gap exceeds X (5c, 10c), buy the side the options say is cheap on Polymarket
      (pay PM + 1c), hold to resolution unhedged.  P&L per contract, t clustered by resolution date.

    python research/predmkt/optarb.py --fetch     # pulls (resumable), then report
    python research/predmkt/optarb.py             # report from cache
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.predmkt.history import hourly  # noqa: E402

DATA = ROOT / "data" / "predmkt" / "optarb"
OUT = ROOT / "out" / "predmkt"
ET = "America/New_York"
COST = 0.01
GAPS = (0.05, 0.10)
KINDS = {
    "NVDA_ABOVE": (r"^nvidia \(nvda\) closes above|^will nvidia \(nvda\) finish week of", "NVDA"),
    "SPX_UPDOWN": (r"^s&p 500 \(spx\) up or down on", "SPY"),
    "SPY_UPDOWN": (r"^spy \(spy\) up or down on", "SPY"),
    "SPY_ABOVE": (r"^s&p 500 \(spy\) closes above", "SPY"),
}
STRIKE_BAND = {"NVDA": 0.12, "SPY": 0.04}


def markets() -> pd.DataFrame:
    pm = pd.read_parquet(ROOT / "data" / "predmkt" / "polymarket_events.parquet")
    rows = []
    for e in pm.itertuples():
        t = e.title.lower()
        kind = next((k for k, (pat, _) in KINDS.items() if re.search(pat, t)), None)
        if not kind:
            continue
        for m in json.loads(e.markets):
            op = m.get("outcomePrices")
            op = json.loads(op) if isinstance(op, str) else op
            toks = m.get("tokens")
            toks = json.loads(toks) if isinstance(toks, str) else toks
            if not op or sorted(op) != ["0", "1"] or not toks:
                continue
            q = m.get("q") or ""
            k = re.search(r"\$([\d,]+(?:\.\d+)?)", q)
            if kind.endswith("ABOVE") and not k:
                continue
            outs = m.get("outcomes")
            outs = json.loads(outs) if isinstance(outs, str) else outs
            first = (outs or ["Yes"])[0].lower()
            # p and y are for the first token; "Up" / "Yes" both mean close above the line
            if first not in ("yes", "up"):
                continue
            end = pd.Timestamp(m.get("closedTime") or e.end)
            end = end.tz_localize("UTC") if end.tzinfo is None else end.tz_convert("UTC")
            rows.append({"kind": kind, "und": KINDS[kind][1], "id": m.get("conditionId"), "token": toks[0], "q": q,
                         "K": float(k.group(1).replace(",", "")) if k else np.nan, "y": int(op[0] == "1"),
                         "volume": float(m.get("volume") or 0), "start": pd.Timestamp(e.start or e.created, tz=None),
                         "end_raw": end})
    df = pd.DataFrame(rows).drop_duplicates("id")
    df["start"] = pd.to_datetime(df.start, utc=True, format="mixed")
    # the resolution session comes from the question ("on March 25", "week of November 10" -> that week's last session);
    # closedTime is when it was resolved, often the next day
    df["date"] = [qdate(q, e) for q, e in zip(df.q, df.end_raw)]
    df = df[df.date.notna()]
    df["end_raw"] = [pd.Timestamp(d).tz_localize(ET) + pd.Timedelta(hours=16) for d in df.date]
    return df.reset_index(drop=True)


def qdate(q: str, end: pd.Timestamp):
    m = re.search(r"(week of|on) ([A-Z][a-z]+) (\d{1,2})", q)
    if not m:
        return pd.NaT
    e = end.tz_convert(ET).tz_localize(None)
    d = pd.Timestamp(f"{m.group(2)} {m.group(3)} {e.year}")
    if d > e + pd.Timedelta(days=7):
        d = d.replace(year=e.year - 1)
    if m.group(1) == "week of":
        d = d + pd.Timedelta(days=(4 - d.dayofweek) % 7)  # Friday; a holiday Friday has no listed expiry and drops out
    return d.normalize()


def opt_file(und: str, d: pd.Timestamp) -> Path:
    return DATA / "options" / f"{und}_{d:%Y%m%d}.parquet"


def fetch(mk: pd.DataFrame) -> None:
    from backtest.client import AlpacaClient
    from research.aapl_wheel.fetch import contracts
    (DATA / "pm").mkdir(parents=True, exist_ok=True)
    (DATA / "options").mkdir(parents=True, exist_ok=True)
    c = AlpacaClient()
    today = pd.Timestamp.now(ET).tz_localize(None).normalize()
    lo = mk.date.min() - pd.Timedelta(days=10)
    und = {}
    for u in ("NVDA", "SPY"):
        f = DATA / f"{u}_1Hour.parquet"
        bars = c.stock_bars([u], "1Hour", f"{lo:%Y-%m-%d}", f"{today - pd.Timedelta(days=1):%Y-%m-%d}", adjustment="raw", feed="sip")[u]
        b = pd.DataFrame(bars)
        b["t"] = pd.to_datetime(b.t, utc=True)
        b.to_parquet(f, index=False)
        d = c.stock_bars([u], "1Day", f"{lo:%Y-%m-%d}", f"{today - pd.Timedelta(days=1):%Y-%m-%d}", adjustment="raw", feed="sip")[u]
        d = pd.DataFrame(d)
        d["date"] = pd.to_datetime(d.t).dt.tz_convert(ET).dt.tz_localize(None).dt.normalize()
        d.to_parquet(DATA / f"{u}_1Day.parquet", index=False)
        und[u] = d.set_index("date").c
    r = c._request("https://data.alpaca.markets/v1/corporate-actions",
                   {"symbols": "SPY", "types": "cash_dividend", "start": f"{lo:%Y-%m-%d}", "end": f"{today:%Y-%m-%d}"})
    pd.DataFrame(r["corporate_actions"].get("cash_dividends", [])).to_parquet(DATA / "spy_dividends.parquet")

    for (u, d), g in mk.groupby(["und", "date"]):
        f = opt_file(u, d)
        if f.exists() or d >= today:
            continue
        k = contracts(c, d, u)
        if k.empty:
            pd.DataFrame().to_parquet(f)
            continue
        ref = und[u][und[u].index < d].iloc[-1]
        k = k[k.occ.str.startswith(u) & ((k.strike / ref - 1).abs() <= STRIKE_BAND[u])]
        first = max(g.start.min().tz_convert(ET).tz_localize(None).normalize(), d - pd.Timedelta(days=7))
        rows, syms = [], k.occ.tolist()
        for i in range(0, len(syms), 100):
            p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Hour", "start": f"{first:%Y-%m-%d}",
                 "end": f"{d:%Y-%m-%d}T23:59:59Z", "limit": 10000}
            for page in c.paginate("/v1beta1/options/bars", p):
                for sym, bars in (page.get("bars") or {}).items():
                    rows += [{"occ": sym, "t": b["t"], "c": b["c"], "vw": b["vw"], "v": b["v"]} for b in bars]
        b = pd.DataFrame(rows)
        if len(b):
            b = b.merge(k, on="occ")
            b["t"] = pd.to_datetime(b.t, utc=True)
        b.to_parquet(f, index=False)
        print(f"options {u} {d:%Y-%m-%d}: {len(syms)} contracts, {len(b)} bars", flush=True)

    from concurrent.futures import ThreadPoolExecutor

    def one(r):
        f = DATA / "pm" / f"{r.id}.parquet"
        if f.exists():
            return
        start = max(r.start, (r.date - pd.Timedelta(days=7)).tz_localize(ET).tz_convert("UTC"))
        hourly(r.token, start, r.end_raw + pd.Timedelta(hours=1)).to_parquet(f, index=False)

    todo = mk[mk.date < today]
    with ThreadPoolExecutor(8) as ex:
        for i, _ in enumerate(ex.map(one, todo.itertuples())):
            if i % 500 == 0:
                print(f"polymarket hourly {i}/{len(todo)}", flush=True)


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs(S, K, T, v, call):
    d1 = (math.log(S / K) + v * v * T / 2) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    return S * ncdf(d1) - K * ncdf(d2) if call else K * ncdf(-d2) - S * ncdf(-d1)


def iv(price, S, K, T, call):
    intrinsic = max(0.0, S - K) if call else max(0.0, K - S)
    if price <= intrinsic + 1e-4 or T <= 0:
        return np.nan
    lo, hi = 1e-3, 5.0
    if bs(S, K, T, hi, call) < price:
        return np.nan
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs(S, K, T, mid, call) < price else (lo, mid)
    return (lo + hi) / 2


def digital(S, K, T, smile) -> float:
    """P(S_T > K) under the fitted smile sigma(k) = a + b k + c k^2, k = ln(K/S)."""
    a, b, c2 = smile
    k = math.log(K / S)
    v = max(a + b * k + c2 * k * k, 0.02)
    dv = (b + 2 * c2 * k) / K
    d1 = (math.log(S / K) + v * v * T / 2) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    phi = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    return min(max(ncdf(d2) - S * phi * math.sqrt(T) * dv, 0.0), 1.0)


def fit_smile(bars: pd.DataFrame, S: float, T: float):
    otm = bars[((bars.type == "call") & (bars.strike >= S)) | ((bars.type == "put") & (bars.strike < S))]
    otm = otm[otm.vw > 0.02]
    if len(otm) < 5:
        return None
    ivs = np.array([iv(r.vw, S, r.strike, T, r.type == "call") for r in otm.itertuples()])
    ok = np.isfinite(ivs)
    if ok.sum() < 5:
        return None
    k = np.log(otm.strike.values[ok] / S)
    if k.min() > -0.002 or k.max() < 0.002:
        return None  # need strikes on both sides of the money
    w = np.sqrt(otm.v.values[ok])
    X = np.column_stack([np.ones_like(k), k, k * k])
    coef = np.linalg.lstsq(X * w[:, None], ivs[ok] * w, rcond=None)[0]
    return coef


def panel(mk: pd.DataFrame) -> pd.DataFrame:
    rows = []
    divs = pd.read_parquet(DATA / "spy_dividends.parquet")
    exdiv = set(pd.to_datetime(divs.ex_date)) if len(divs) else set()
    for u in ("NVDA", "SPY"):
        ub = pd.read_parquet(DATA / f"{u}_1Hour.parquet").set_index("t")
        daily = pd.read_parquet(DATA / f"{u}_1Day.parquet").set_index("date").c
        for d, g in mk[mk.und == u].groupby("date"):
            f = opt_file(u, d)
            if not f.exists():
                continue
            ob = pd.read_parquet(f)
            if ob.empty:
                continue
            prev = daily[daily.index < d]
            if prev.empty or d not in daily.index:
                continue
            prev_close = prev.iloc[-1]
            close_t = pd.Timestamp(d).tz_localize(ET) + pd.Timedelta(hours=16)
            pms = {}
            for r in g.itertuples():
                pf = DATA / "pm" / f"{r.id}.parquet"
                if pf.exists():
                    h = pd.read_parquet(pf)
                    if len(h):
                        pms[r.id] = h.set_index("t").p
            if not pms:
                continue
            for t, ch in ob.groupby("t"):
                t_end = t + pd.Timedelta(hours=1)
                lt = t_end.tz_convert(ET)
                if not (10 <= lt.hour <= 16) or t not in ub.index:
                    continue
                S = ub.loc[t, "vw"]
                T = (close_t - t_end).total_seconds() / (365 * 86400)
                if T <= 0.5 / (365 * 24):
                    continue
                sm = fit_smile(ch, S, T)
                if sm is None:
                    continue
                for r in g.itertuples():
                    if r.id not in pms:
                        continue
                    if r.kind.endswith("UPDOWN"):
                        if d in exdiv or lt.normalize().tz_localize(None) != d:
                            continue  # line = prior close, known only on the day; ex-div days break SPX = SPY
                        K = prev_close
                    else:
                        K = r.K
                    p = pms[r.id]
                    p = p[(p.index > t_end - pd.Timedelta(minutes=30)) & (p.index <= t_end + pd.Timedelta(minutes=30))]
                    if p.empty:
                        continue
                    rows.append({"kind": r.kind, "id": r.id, "date": d, "t": t_end, "S": S, "K": K, "T_h": T * 365 * 24,
                                 "pm": float(p.iloc[0]), "opt": digital(S, K, T, sm), "y": r.y, "volume": r.volume})
    return pd.DataFrame(rows)


def tstat(x) -> float:
    x = pd.Series(x).dropna()
    return x.mean() / x.std() * math.sqrt(len(x)) if len(x) > 2 else np.nan


def report(p: pd.DataFrame) -> None:
    p["gap"] = p.pm - p.opt
    print(f"{len(p):,} market-hours, {p.id.nunique():,} markets, {p.date.nunique()} dates; by kind {p.groupby('kind').id.nunique().to_dict()}")
    for kind, g in [("ALL", p)] + list(p.groupby("kind")):
        live = g[(g.pm > 0.02) & (g.pm < 0.98)]
        print(f"\n== {kind}: {g.id.nunique()} markets, {len(g):,} hours")
        print(f"   A1 gap PM - options: mean {100 * live.gap.mean():+.2f}c  median |gap| {100 * live.gap.abs().median():.1f}c  "
              f"|gap|>5c {(live.gap.abs() > 0.05).mean():.0%}  >10c {(live.gap.abs() > 0.10).mean():.0%}  corr {live.pm.corr(live.opt):.3f}")
        b_pm, b_opt = ((live.pm - live.y) ** 2).mean(), ((live.opt - live.y) ** 2).mean()
        diff = ((live.pm - live.y) ** 2 - (live.opt - live.y) ** 2).groupby(live.date).mean()
        print(f"   A2 Brier  PM {b_pm:.4f}  options {b_opt:.4f}  (PM - opt by date, t {tstat(diff):+.2f}; + = options closer)")
        for X in GAPS:
            fst = live[live.gap.abs() >= X].sort_values("t").groupby("id").first()
            if fst.empty:
                continue
            buy_yes = fst.gap < 0
            pnl = np.where(buy_yes, fst.y - fst.pm, fst.pm - fst.y) - COST
            pnl = pd.Series(pnl, index=fst.index)
            byd = pnl.groupby(fst.date).mean()
            mid = fst.date.quantile(0.5)
            print(f"   A3 |gap|>={100 * X:.0f}c: {len(fst)} trades on {fst.date.nunique()} dates, buy-Yes {buy_yes.mean():.0%}, "
                  f"P&L {100 * pnl.mean():+.2f}c/contract (t by date {tstat(byd):+.2f}), win {(pnl > 0).mean():.0%}, "
                  f"halves {100 * pnl[fst.date < mid].mean():+.1f}/{100 * pnl[fst.date >= mid].mean():+.1f}c, "
                  f"options-said edge {100 * (fst.gap.abs().mean() - COST):.1f}c")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    mk = markets()
    print(f"{len(mk):,} resolved markets: {mk.kind.value_counts().to_dict()}; {mk.date.min():%Y-%m-%d} -> {mk.date.max():%Y-%m-%d}")
    if "--fetch" in sys.argv:
        fetch(mk)
    p = panel(mk)
    p.to_parquet(OUT / "optarb_panel.parquet", index=False)
    report(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
