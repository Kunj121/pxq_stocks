"""Pull the real 15-minute bars of every option contract in the sweep trade log.

Every exit result in this repo so far was scored on a Black-Scholes mark at the vol
implied from the entry fill, along the underlying's 15-minute closes. Alpaca serves
trade-aggregated bars for expired contracts, so the modelled path can be replaced by
the traded one. This fetches them once and caches them.

    python research/option_exit/fetch_option_bars.py            # all simulable trades
    python research/option_exit/fetch_option_bars.py --refresh  # ignore the cache

Output: data/option_exit/option_bars_15min.parquet, long format, one row per
(occ, ts) with o/h/l/c/v/n/vw. Bars are trade-based, so an illiquid contract has
gaps; nothing is forward-filled here — that is a modelling choice made downstream.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402

DATA = ROOT / "data"
OUT = DATA / "option_exit" / "option_bars_15min.parquet"
TRADES = DATA / "dashboard_trades.parquet"
CHUNK = 100


def occ_symbol(ticker: str, expiry, right: str, strike: float) -> str:
    """OCC root drops the class separator: BRK.B -> BRKB. Alpaca rejects the dotted form."""
    root = ticker.replace(".", "").replace("/", "")
    return f"{root}{pd.Timestamp(expiry):%y%m%d}{'C' if right == 'CALL' else 'P'}{int(round(strike * 1000)):08d}"


def contracts(trades: pd.DataFrame) -> pd.DataFrame:
    t = trades[trades.simulable & trades.entry_price.notna() & trades.strike.notna()].copy()
    t["occ"] = [occ_symbol(r.ticker, r.expiry, r.right, r.strike) for r in t.itertuples()]
    g = t.groupby("occ").agg(start=("confirm_ts", "min"), expiry=("expiry", "first"), n_trades=("ticker", "size"))
    g["start"] = pd.to_datetime(g["start"]).dt.normalize()
    g["end"] = pd.to_datetime(g["expiry"]) + pd.Timedelta(days=1)
    return g.reset_index()


def fetch(client: AlpacaClient, syms: list[str], start, end) -> list[dict]:
    rows = []
    params = {"symbols": ",".join(syms), "timeframe": "15Min",
              "start": pd.Timestamp(start).strftime("%Y-%m-%d"),
              "end": pd.Timestamp(end).strftime("%Y-%m-%dT23:59:59Z"), "limit": 10000}
    for page in client.paginate("/v1beta1/options/bars", params):
        for occ, bars in (page.get("bars") or {}).items():
            for b in bars:
                rows.append({"occ": occ, "ts": b["t"], "o": b["o"], "h": b["h"], "l": b["l"],
                             "c": b["c"], "v": b["v"], "n": b.get("n"), "vw": b.get("vw")})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    trades = pd.read_parquet(TRADES)
    cs = contracts(trades)
    have = set()
    if OUT.exists() and not a.refresh:
        have = set(pd.read_parquet(OUT, columns=["occ"]).occ.unique())
    todo = cs[~cs.occ.isin(have)]
    print(f"{len(cs)} contracts for {cs.n_trades.sum()} simulable trades · {len(have)} cached · {len(todo)} to fetch")
    client = AlpacaClient()
    frames = [pd.read_parquet(OUT)] if have else []
    t0 = time.time()
    for expiry, grp in todo.groupby("expiry"):
        syms = grp.occ.tolist()
        for i in range(0, len(syms), CHUNK):
            chunk = syms[i:i + CHUNK]
            start = grp.set_index("occ").loc[chunk, "start"].min()
            rows = fetch(client, chunk, start, grp.end.iloc[0])
            got = {r["occ"] for r in rows}
            print(f"  {pd.Timestamp(expiry):%Y-%m-%d}  {len(chunk):>3} contracts  {len(rows):>7} bars  "
                  f"{len(got):>3} with data  {time.time() - t0:6.1f}s", flush=True)
            if rows:
                frames.append(pd.DataFrame(rows))
    if not frames:
        print("nothing fetched"); return 1
    out = pd.concat(frames, ignore_index=True)
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    out = out.drop_duplicates(["occ", "ts"]).sort_values(["occ", "ts"]).reset_index(drop=True)
    out.to_parquet(OUT, index=False)
    missing = sorted(set(cs.occ) - set(out.occ))
    print(f"\nwrote {len(out):,} bars for {out.occ.nunique()} contracts -> {OUT}")
    print(f"{len(missing)} contracts returned no bars" + (f": {missing[:20]}" if missing else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
