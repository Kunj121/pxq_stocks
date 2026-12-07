"""Entry-day option bars for monthly covered calls on the eleven sector SPDRs (+ SPY).

Same cycle as research/aapl_wheel: every cycle opens on a monthly expiry close and sells
the next monthly (>= 21 DTE). Alpaca's option history starts 2024-01-18, so the first
entry is the 2024-01-19 expiry close. For each (sector, entry) this pulls the daily bars
of every call and put struck within +-25% of spot, entry day through entry + 3 days.

    python research/sector_cc/fetch.py

Output: data/sector_cc/{stock_raw,stock_adj}_1Day.parquet, option_entry_1Day.parquet
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402
from research.aapl_wheel.fetch import contracts, monthly_expiries  # noqa: E402

OUT = ROOT / "data" / "sector_cc"
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SPY"]
FIRST_ENTRY = "2024-01-19"
BAND = 0.25


def bars(c: AlpacaClient, adjustment: str, end: str) -> pd.DataFrame:
    raw = c.stock_bars(SECTORS, "1Day", "2020-01-01", end, adjustment=adjustment, feed="sip")
    rows = [{"sym": s, "t": b["t"], "open": b["o"], "high": b["h"], "low": b["l"], "close": b["c"]}
            for s, bs in raw.items() for b in bs]
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df.t).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    return df.drop(columns="t")


def main() -> int:
    c = AlpacaClient()
    today = pd.Timestamp.now().normalize()
    end = f"{today - pd.Timedelta(days=1):%Y-%m-%d}"
    raw = bars(c, "raw", end)
    raw.to_parquet(OUT / "stock_raw_1Day.parquet", index=False)
    bars(c, "all", end).to_parquet(OUT / "stock_adj_1Day.parquet", index=False)
    close = raw.pivot(index="date", columns="sym", values="close")

    exps = [e for e in monthly_expiries(c, "2024-01-01", f"{today + pd.Timedelta(days=60):%Y-%m-%d}") if e < today]
    entries = [e for e in exps if e >= pd.Timestamp(FIRST_ENTRY)]
    frames = []
    for entry in entries:
        nxt = [e for e in exps if (e - entry).days >= 21]
        if not nxt:
            continue
        exp = nxt[0]
        for sym in SECTORS:
            spot = close.loc[entry, sym]
            k = contracts(c, exp, sym)
            if k.empty:
                continue
            k = k[k.occ.str.startswith(sym) & ((k.strike - spot).abs() <= BAND * spot)]
            syms, rows = k.occ.tolist(), []
            for i in range(0, len(syms), 100):
                p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": f"{entry:%Y-%m-%d}",
                     "end": f"{entry + pd.Timedelta(days=3):%Y-%m-%d}T23:59:59Z", "limit": 10000}
                for page in c.paginate("/v1beta1/options/bars", p):
                    for s, bs in (page.get("bars") or {}).items():
                        rows += [{"occ": s, "ts": b["t"], "c": b["c"], "vw": b["vw"], "v": b["v"]} for b in bs]
            if not rows:
                continue
            b = pd.DataFrame(rows)
            b["date"] = pd.to_datetime(b.ts).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
            frames.append(b.merge(k, on="occ").assign(entry=entry, sym=sym))
        print(f"{entry:%Y-%m-%d} -> {exp:%Y-%m-%d} done", flush=True)
    pd.concat(frames, ignore_index=True).to_parquet(OUT / "option_entry_1Day.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
