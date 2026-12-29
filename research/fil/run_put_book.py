"""FIL put book on real Alpaca option bars (2024-02 on). Runs where the Alpaca and SEC
credentials are (the Mac), not in a cloud session and not on the droplet.

    python -m research.fil.run_put_book fetch      # option bars, resumable  -> data/fil/put_bars.parquet
    python -m research.fil.run_put_book earnings   # EDGAR 8-K 2.02 dates    -> data/fil/earnings.parquet
    python -m research.fil.run_put_book run        # backtest + comparisons  -> research/fil/results/

Dynamic selection (core = the book below, plus screened names; research/fil/select.py):

    python -m research.fundamental_ls all          # the EDGAR panel, once (~1.5 h)
    python -m research.fil.run_put_book screen     # names that pass the screen since 2024 -> data/fil/candidates.json
    python -m research.fil.run_put_book fetch --from-screen
    python -m research.fil.run_put_book earnings --from-screen
    python -m research.fil.run_put_book run --dynamic

Names default to the user's list; ``--names NVDA,UBER`` overrides. Rules: put_book.Rules,
which follow research/desk/DATA_PURCHASE_PREREG.md §3.2. This is the user's-list book, which
the plan reports for reference only (a list chosen today has hindsight in it).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from research.fil import put_book as P  # noqa: E402

DATA = ROOT / "data" / "fil"
BARS = DATA / "put_bars.parquet"
EARN = DATA / "earnings.parquet"
CANDS = DATA / "candidates.json"
PANEL = ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet"
OUT = HERE / "results"
#: The book set on 2026-12-28 (contracts x strike at the time): TSLA 1 x 350P, NOW 4 x 72P,
#: NVDA 1 x 125P, UBER 1 x 57P, NTSK 2 x 35P, QNT 1 x 55P; GOOGL out. $ targets = that cash.
TARGETS = {"TSLA": 35_000, "NOW": 28_800, "NVDA": 12_500, "UBER": 5_700, "NTSK": 7_000, "QNT": 5_500}
NAMES = list(TARGETS)
DATA_START = pd.Timestamp("2024-02-01")     # Alpaca serves expired option bars from 2024-01-18
LOOKBACK = 45
CHUNK = 100


# ----------------------------------------------------------------------------- prices
def closes(names, start="2023-12-01", adjustment="raw") -> pd.DataFrame:
    from backtest.data import load_bars
    panel = load_bars(names, start=start, timeframe="1Day", adjustment=adjustment, session="regular")
    c = panel.close.copy()
    c.index = c.index.normalize().tz_localize(None)
    return c


def split_table(raw: pd.DataFrame, adj: pd.DataFrame) -> dict[str, dict[pd.Timestamp, float]]:
    """Split dates and ratios from the jump in raw / split-adjusted close."""
    out: dict[str, dict[pd.Timestamp, float]] = {}
    for s in raw.columns:
        ratio = (raw[s] / adj[s]).dropna()
        step = ratio.shift(1) / ratio
        for d, x in step[step > 1.4].items():
            out.setdefault(s, {})[d] = float(round(x * 4) / 4)
    return out


# ----------------------------------------------------------------------------- fetch
def fridays(first, last, trading_days) -> list[pd.Timestamp]:
    tds = set(trading_days)
    out = []
    for f in pd.date_range(first, last, freq="W-FRI"):
        if f in tds or f > max(tds):
            out.append(f)
        elif (f - pd.Timedelta(days=1)) in tds:
            out.append(f - pd.Timedelta(days=1))
    return out


def strike_grid(lo: float, hi: float) -> np.ndarray:
    """Every strike a listed put could have in [lo, hi]: the exchange increment for the
    price level and half of it (weeklies and some names list finer)."""
    mid = 0.5 * (lo + hi)
    inc = 0.5 if mid < 25 else 1.0 if mid < 100 else 2.5 if mid < 250 else 5.0 if mid < 1000 else 10.0
    step = inc / 2
    return np.round(np.arange(np.floor(lo / step) * step, hi + step / 2, step), 2)


def occ(sym, expiry, strike) -> str:
    return f"{sym}{pd.Timestamp(expiry):%y%m%d}P{int(round(strike * 1000)):08d}"


def fetch(names) -> int:
    from backtest.client import AlpacaClient
    raw = closes(names)
    today = raw.index.max()
    done = set()
    frames = []
    if BARS.exists():
        prev = pd.read_parquet(BARS)
        frames.append(prev)
        done = set(zip(prev.sym, pd.to_datetime(prev.expiry)))
    client = AlpacaClient()
    t0 = time.time()
    for sym in names:
        if sym not in raw.columns:
            print(f"{sym}: no price history, skipped", flush=True)
            continue
        px = raw[sym].dropna()
        for e in fridays(max(DATA_START, px.index.min() + pd.Timedelta(days=LOOKBACK)), today, raw.index):
            if e >= today or (sym, e) in done:
                continue                       # unexpired contracts need the OPRA agreement
            w = px.loc[e - pd.Timedelta(days=LOOKBACK):e]
            if w.empty:
                continue
            syms = [occ(sym, e, k) for k in strike_grid(0.55 * w.min(), 1.02 * w.max())]
            rows = []
            for j in range(0, len(syms), CHUNK):
                params = {"symbols": ",".join(syms[j:j + CHUNK]), "timeframe": "1Day",
                          "start": (e - pd.Timedelta(days=LOOKBACK)).strftime("%Y-%m-%d"),
                          "end": e.strftime("%Y-%m-%dT23:59:59Z"), "limit": 10000}
                for page in client.paginate("/v1beta1/options/bars", params):
                    for o, bars in (page.get("bars") or {}).items():
                        rows += [{"occ": o, "ts": b["t"], "c": b["c"], "v": b["v"]} for b in bars]
            df = pd.DataFrame(rows, columns=["occ", "ts", "c", "v"])
            df["sym"], df["expiry"] = sym, e
            df["strike"] = df.occ.str[-8:].astype(int) / 1000.0 if len(df) else []
            df["ts"] = (pd.to_datetime(df.ts, utc=True).dt.tz_convert("America/New_York")
                        .dt.normalize().dt.tz_localize(None)) if len(df) else df.ts
            frames.append(df)
            print(f"{sym} {e:%Y-%m-%d}: {df.occ.nunique()} contracts, {len(df)} bars "
                  f"({time.time() - t0:.0f}s)", flush=True)
            DATA.mkdir(parents=True, exist_ok=True)
            pd.concat(frames, ignore_index=True).to_parquet(BARS, index=False)
    return 0


def earnings(names) -> int:
    from research.fundamental_ls.edgar import EdgarClient
    from research.tqqq_csp.earnings_weeks import filings
    rows = []
    with EdgarClient() as c:
        cik = c.company_tickers_exchange().set_index("ticker").cik
        for s in names:
            if s not in cik.index:
                print(f"{s}: no CIK, skipped")
                continue
            f = filings(c, int(cik[s]))
            e = f[f.form.isin(["8-K", "8-K/A"]) & f["items"].fillna("").str.contains("2.02")]
            rows += [{"sym": s, "filed": pd.Timestamp(x)} for x in e.filingDate]
    df = pd.DataFrame(rows)
    # one release per calendar quarter: the last 2.02 filing (TSLA also files deliveries)
    df["q"] = df.filed.dt.to_period("Q")
    df = df.sort_values("filed").groupby(["sym", "q"], as_index=False).last().drop(columns="q")
    DATA.mkdir(parents=True, exist_ok=True)
    df.to_parquet(EARN, index=False)
    print(df.groupby("sym").filed.agg(["count", "min", "max"]))
    return 0


# ----------------------------------------------------------------------------- run
def tbill(index) -> pd.Series:
    try:
        r = pd.read_csv("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3")
        r.columns = ["date", "v"]
        r["v"] = pd.to_numeric(r.v, errors="coerce") / 100
        return r.set_index(pd.to_datetime(r.date)).v.ffill().reindex(index, method="ffill")
    except Exception as exc:  # noqa: BLE001
        print(f"T-bill rate unavailable ({exc}); cash earns 0", file=sys.stderr)
        return pd.Series(0.0, index=index)


def run(names) -> int:
    bars = pd.read_parquet(BARS)
    names = [n for n in names if n in set(bars.sym)]
    earn = pd.read_parquet(EARN) if EARN.exists() else pd.DataFrame(columns=["sym", "filed"])
    if not EARN.exists():
        print("WARNING: no earnings file; puts may span reports", file=sys.stderr)
    first = bars.ts.min() if hasattr(bars.ts, "min") else DATA_START
    raw = closes(names + ["SPY"])
    adj_split = closes(names, adjustment="split")
    total = closes(names + ["SPY"], adjustment="all")
    start, end = pd.Timestamp(first), pd.Timestamp(bars.expiry.max())
    close = raw.loc[start:end, names]
    chain = P.BarChain(bars)
    targets = {s: TARGETS.get(s, 100_000 / len(names)) for s in names}
    ev = {s: list(g.filed) for s, g in earn.groupby("sym")}
    sp = split_table(raw[names], adj_split)
    rate = tbill(close.index)
    OUT.mkdir(exist_ok=True)

    variants = {"take_profit_50 (decision)": P.Rules(),
                "hold_to_expiry": P.Rules(take_profit=None),
                "tp50_spread_2pct": P.Rules(half_spread=0.02),
                "tp50_spread_8pct": P.Rules(half_spread=0.08)}
    rows, curves = [], {}
    for name, rules in variants.items():
        res = P.simulate(close, chain, targets, rules, earnings=ev, splits=sp, rate=rate)
        m = P.metrics(res["equity"], res["trades"])
        m["variant"], m["held_at_end"] = name, json.dumps({k: round(v) for k, v in res["holdings"].items()})
        rows.append(m)
        curves[name] = res["equity"]
        res["trades"].to_csv(OUT / f"trades_{name.split(' ')[0]}.csv", index=False)
    # comparisons: the same names bought outright on day one, weighted like the targets; SPY
    t = total.loc[start:end]
    first_px = t[names].apply(lambda s: s.dropna().iloc[0] if s.notna().any() else np.nan)
    live = [s for s in names if np.isfinite(first_px[s])]
    w = {s: targets[s] / sum(targets[x] for x in live) for s in live}
    bh = sum(100_000 * w[s] * t[s].ffill().fillna(first_px[s]) / first_px[s] for s in live)
    spy = 100_000 * t.SPY / t.SPY.dropna().iloc[0]
    for name, eq in {"buy_same_names_outright": bh, "SPY": spy}.items():
        m = P.metrics(eq.loc[close.index].ffill())
        m["variant"] = name
        rows.append(m)
        curves[name] = eq
    tab = pd.DataFrame(rows).set_index("variant")
    tab.to_csv(OUT / "summary.csv")
    pd.DataFrame(curves).to_parquet(OUT / "equity.parquet")
    never = [s for s in names if targets[s] < bars[bars.sym == s].strike.median() * 100 * 0.85]
    tgt = ", ".join(f"{s} ${targets[s]:,.0f}" for s in names)
    print(f"targets: {tgt}")
    with pd.option_context("display.width", 200, "display.max_columns", 30):
        print(tab)
    if never:
        print(f"\nnames whose one contract is often over their target, so they were sold only when "
              f"the price was low enough (or never): {', '.join(never)}")
    return 0


def _screen_inputs(sel):
    from research.fil import select as S
    panel = pd.read_parquet(PANEL)
    panel["month_end"] = pd.to_datetime(panel.month_end)
    panel = panel[panel.month_end >= DATA_START - pd.DateOffset(months=14)]
    h = S.health(panel)
    big = sorted(set(h.loc[(h.market_cap >= sel.min_mcap) & h.healthy, "symbol"]) | set(sel.core))
    adj = closes(big, start=str((DATA_START - pd.DateOffset(months=14)).date()), adjustment="all")
    return h, S.drawdown_52w(adj), big


def screen(names) -> int:
    from research.fil import select as S
    sel = S.Selection(core=dict(TARGETS))
    h, dd, _ = _screen_inputs(sel)
    T, _, _ = S.select(h, dd.loc[DATA_START:], S.Selection(core={}, n_slots=10_000, core_frac=0.0))
    cands = sorted(T.columns[(T > 0).any()])
    DATA.mkdir(parents=True, exist_ok=True)
    CANDS.write_text(json.dumps(cands, indent=1))
    print(f"{len(cands)} names passed the full screen in some month since {DATA_START.date()}: "
          f"{', '.join(cands)}\n-> {CANDS}")
    return 0


def run_dynamic(names) -> int:
    from research.fil import select as S
    bars = pd.read_parquet(BARS)
    earn = pd.read_parquet(EARN) if EARN.exists() else pd.DataFrame(columns=["sym", "filed"])
    sel = S.Selection(core=dict(TARGETS))
    h, dd, _ = _screen_inputs(sel)
    have = sorted(set(bars.sym))
    raw = closes(have + ["SPY"])
    start, end = pd.Timestamp(bars.ts.min()), pd.Timestamp(bars.expiry.max())
    close = raw.loc[start:end, have]
    chain = P.BarChain(bars)
    dd = dd.loc[start - pd.Timedelta(days=40):end, [c for c in dd.columns if c in have]]
    T, E, H = S.select(h[h.symbol.isin(have)], dd, sel,
                       option_ok=S.iv_rv_check(chain, raw[have], min_iv_rv=sel.min_iv_rv))
    T, E, H = (x.reindex(columns=have).fillna(v) for x, v in ((T, 0.0), (E, False), (H, True)))
    ev = {s: list(g.filed) for s, g in earn.groupby("sym")}
    sp = split_table(raw[have], closes(have, adjustment="split"))
    rate = tbill(close.index)
    OUT.mkdir(exist_ok=True)
    rows = []
    for name, rules in {"dynamic_tp50 (decision)": P.Rules(), "dynamic_hold": P.Rules(take_profit=None)}.items():
        res = P.simulate(close, chain, T, rules, earnings=ev, splits=sp, universe=H, eligible=E, rate=rate)
        m = P.metrics(res["equity"], res["trades"])
        m["variant"] = name
        rows.append(m)
        res["trades"].to_csv(OUT / f"trades_{name.split(' ')[0]}.csv", index=False)
    spy = closes(["SPY"], adjustment="all").SPY.loc[close.index]
    m = P.metrics(100_000 * spy / spy.iloc[0]); m["variant"] = "SPY"; rows.append(m)
    tab = pd.DataFrame(rows).set_index("variant")
    tab.to_csv(OUT / "summary_dynamic.csv")
    picks = T.apply(lambda r: ", ".join(f"{s} {v / 1e3:.0f}k" for s, v in r.items() if v > 0), axis=1)
    picks.to_csv(OUT / "selection_by_month.csv", header=["targets"])
    with pd.option_context("display.width", 200, "display.max_columns", 30, "display.max_colwidth", 120):
        print(tab)
        print("\nselection by month:")
        print(picks.to_string())
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["screen", "fetch", "earnings", "run"])
    ap.add_argument("--names", default=",".join(NAMES))
    ap.add_argument("--from-screen", action="store_true", help="core names + data/fil/candidates.json")
    ap.add_argument("--dynamic", action="store_true", help="run: core + screened names, month by month")
    a = ap.parse_args()
    names = [s.strip().upper() for s in a.names.split(",") if s.strip()]
    if a.from_screen:
        names = sorted(set(names) | set(json.loads(CANDS.read_text())))
    if a.cmd == "run" and a.dynamic:
        return run_dynamic(names)
    return {"screen": screen, "fetch": fetch, "earnings": earnings, "run": run}[a.cmd](names)


if __name__ == "__main__":
    raise SystemExit(main())
