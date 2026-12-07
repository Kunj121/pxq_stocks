"""Daily bars for AAPL monthly options on each wheel entry day, 2025 ->.

The wheel always rolls on monthly expiry, so the entry days do not depend on the path:
2025-01-02, then every monthly expiry. On each entry day this pulls the daily bar of
every call and put of the next monthly expiry (>= 21 DTE) struck within +-35% of spot.
Only expired contracts are served, so the last cycle is the last expiry before today.

    python research/aapl_wheel/fetch.py

Output: data/aapl_wheel/{stock_1Day,option_entry_1Day,dividends}.parquet
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402

OUT = ROOT / "data" / "aapl_wheel"
START = "2025-01-02"


def monthly_expiries(c: AlpacaClient, start: str, end: str) -> list[pd.Timestamp]:
    """Third Friday of each month; a Friday holiday rolls back to the Thursday."""
    tds = {pd.Timestamp(d["date"]) for d in c.calendar(start, end)}
    out = []
    for m in pd.date_range(start, end, freq="MS"):
        fri = pd.date_range(m, m + pd.offsets.MonthEnd(0), freq="W-FRI")[2]
        out.append(fri if fri in tds else fri - pd.Timedelta(days=1))
    return out


def contracts(c: AlpacaClient, expiry: pd.Timestamp, underlying: str = "AAPL") -> pd.DataFrame:
    url = f"{c.settings.trading_base_url}/v2/options/contracts"
    rows, tok = [], None
    while True:
        p = {"underlying_symbols": underlying, "expiration_date": f"{expiry:%Y-%m-%d}",
             "status": "inactive", "limit": 10000}
        if tok:
            p["page_token"] = tok
        d = c._request(url, p)
        rows += [{"occ": k["symbol"], "type": k["type"], "strike": float(k["strike_price"])}
                 for k in d.get("option_contracts") or []]
        tok = d.get("next_page_token")
        if not tok:
            return pd.DataFrame(rows).assign(expiry=expiry)


def main() -> int:
    c = AlpacaClient()
    today = pd.Timestamp.now().normalize()
    raw = c.stock_bars(["AAPL"], "1Day", "2024-12-01", f"{today - pd.Timedelta(days=1):%Y-%m-%d}",
                       adjustment="raw", feed="sip")["AAPL"]
    st = pd.DataFrame(raw)
    st["date"] = pd.to_datetime(st["t"]).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    st = st.set_index("date")[["o", "h", "l", "c", "v", "vw"]]
    st.to_parquet(OUT / "stock_1Day.parquet")

    r = c._request("https://data.alpaca.markets/v1/corporate-actions",
                   {"symbols": "AAPL", "types": "cash_dividend", "start": START, "end": f"{today:%Y-%m-%d}"})
    pd.DataFrame(r["corporate_actions"]["cash_dividends"]).to_parquet(OUT / "dividends.parquet")

    exps = [e for e in monthly_expiries(c, START, f"{today + pd.Timedelta(days=60):%Y-%m-%d}") if e < today]
    entries = [pd.Timestamp(START)] + exps
    frames = []
    for entry in entries:
        nxt = [e for e in exps if (e - entry).days >= 21]
        if not nxt or entry not in st.index:
            continue
        exp = nxt[0]
        spot = st.loc[entry, "c"]
        k = contracts(c, exp)
        k = k[k.occ.str.startswith("AAPL") & ((k.strike - spot).abs() <= 0.35 * spot)]
        syms = k.occ.tolist()
        rows = []
        for i in range(0, len(syms), 100):
            p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day",
                 "start": f"{entry:%Y-%m-%d}", "end": f"{entry + pd.Timedelta(days=3):%Y-%m-%d}T23:59:59Z",
                 "limit": 10000}
            for page in c.paginate("/v1beta1/options/bars", p):
                for sym, bars in (page.get("bars") or {}).items():
                    rows += [{"occ": sym, "ts": b["t"], "c": b["c"], "vw": b["vw"], "v": b["v"]} for b in bars]
        b = pd.DataFrame(rows)
        b["date"] = pd.to_datetime(b.ts).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
        frames.append(b.merge(k, on="occ").assign(entry=entry))
        print(f"{entry:%Y-%m-%d} -> {exp:%Y-%m-%d} spot {spot:.2f} contracts {len(syms)} bars {len(b)}")
    pd.concat(frames, ignore_index=True).to_parquet(OUT / "option_entry_1Day.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
