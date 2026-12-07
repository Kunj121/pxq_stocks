"""Daily bars for every TQQQ put that a 30-DTE cash-secured-put rule could have sold.

Alpaca serves trade-aggregated bars for expired contracts from 2024-01-18. The rule
sells a put ~30 calendar days out, so for every weekly expiry (Friday, or the
Thursday before a Friday holiday) from 2024-02 to 2027-01 this pulls the daily bars of
every $0.50 strike inside [0.55 x min, 1.15 x max] of TQQQ's close over the 45 days
before that expiry. Symbols that were never listed simply return nothing.

    python research/tqqq_csp/fetch_option_bars.py            # resumable
    python research/tqqq_csp/fetch_option_bars.py --refresh

Output: data/tqqq_csp/option_bars_1Day.parquet, long format, one row per (occ, date).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402
from backtest.data import load_bars  # noqa: E402

OUT = ROOT / "data" / "tqqq_csp" / "option_bars_1Day.parquet"
DATA_START = pd.Timestamp("2024-01-18")
CHUNK = 100
LOOKBACK_DAYS = 45


def occ(expiry: pd.Timestamp, strike: float) -> str:
    return f"TQQQ{expiry:%y%m%d}P{int(round(strike * 1000)):08d}"


def expiries(trading_days: pd.DatetimeIndex, first: str, last: str) -> list[pd.Timestamp]:
    """Every Friday in [first, last]; a Friday holiday rolls back to the Thursday."""
    out = []
    tds = set(trading_days.normalize().tz_localize(None))
    today = trading_days.max().normalize().tz_localize(None)
    for fri in pd.date_range(first, last, freq="W-FRI"):
        if fri <= today and fri not in tds:
            thu = fri - pd.Timedelta(days=1)
            out.append(thu if thu in tds else fri)
        else:
            out.append(fri)
    return out


def fetch(client: AlpacaClient, syms: list[str], start, end) -> list[dict]:
    rows = []
    params = {"symbols": ",".join(syms), "timeframe": "1Day",
              "start": pd.Timestamp(start).strftime("%Y-%m-%d"),
              "end": pd.Timestamp(end).strftime("%Y-%m-%dT23:59:59Z"), "limit": 10000}
    for page in client.paginate("/v1beta1/options/bars", params):
        for sym, bars in (page.get("bars") or {}).items():
            for b in bars:
                rows.append({"occ": sym, "ts": b["t"], "o": b["o"], "h": b["h"], "l": b["l"],
                             "c": b["c"], "v": b["v"], "n": b.get("n"), "vw": b.get("vw")})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    panel = load_bars(["TQQQ"], start="2023-12-01", timeframe="1Day", adjustment="raw", session="regular")
    close = panel.close["TQQQ"]
    close.index = close.index.normalize().tz_localize(None)
    # Unexpired contracts need the OPRA agreement (403); expired ones are served free.
    today = panel.close.index.max().normalize().tz_localize(None)
    exps = [e for e in expiries(panel.close.index, "2024-02-02", "2027-01-29") if e < today]
    done: set[pd.Timestamp] = set()
    frames: list[pd.DataFrame] = []
    if OUT.exists() and not a.refresh:
        prev = pd.read_parquet(OUT)
        frames.append(prev)
        done = set(pd.to_datetime(prev.expiry.unique()))
    client = AlpacaClient()
    t0 = time.time()
    for i, e in enumerate(exps):
        if e in done:
            continue
        w0 = max(e - pd.Timedelta(days=LOOKBACK_DAYS), DATA_START)
        px = close.loc[w0:min(e, close.index.max())]
        if px.empty:
            continue
        lo, hi = np.floor(0.55 * px.min() * 2) / 2, np.ceil(1.15 * px.max() * 2) / 2
        strikes = np.arange(lo, hi + 0.25, 0.5)
        syms = [occ(e, k) for k in strikes]
        rows: list[dict] = []
        for j in range(0, len(syms), CHUNK):
            rows += fetch(client, syms[j:j + CHUNK], w0, e + pd.Timedelta(days=1))
        df = pd.DataFrame(rows)
        if not df.empty:
            df["expiry"] = e
            df["strike"] = df.occ.str[-8:].astype(int) / 1000.0
            df["ts"] = pd.to_datetime(df.ts, utc=True).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
            frames.append(df)
        print(f"[{i + 1}/{len(exps)}] {e:%Y-%m-%d} strikes {lo:.1f}-{hi:.1f} -> {len(df)} bars, {len(df.occ.unique()) if not df.empty else 0} contracts  ({time.time() - t0:.0f}s)", flush=True)
        if frames:
            pd.concat(frames, ignore_index=True).to_parquet(OUT, index=False)
    if frames:
        out = pd.concat(frames, ignore_index=True).drop_duplicates(["occ", "ts"])
        out.to_parquet(OUT, index=False)
        print(f"saved {len(out)} bars, {out.occ.nunique()} contracts, {out.expiry.nunique()} expiries -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
