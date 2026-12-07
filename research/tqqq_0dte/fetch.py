"""Minute bars for TQQQ and its 0DTE options on every expiry day (Mon/Wed/Fri).

TQQQ lists Monday, Wednesday and Friday expiries. On each expiry day this pulls the
1-minute trade bars of every 0DTE call and put struck within +-10% of the 13:00 ET
spot, plus TQQQ's own 1-minute bars. Alpaca serves expired contracts only (an
unexpired one 403s), so the window ends at the last expiry before today.

    python research/tqqq_0dte/fetch.py --start 2026-09-01

Output: data/tqqq_0dte/{stock_1Min,option_1Min}.parquet
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402

OUT = ROOT / "data" / "tqqq_0dte"
ET = "America/New_York"
BAND = 0.10


def contracts(c: AlpacaClient, start: str, end: str) -> pd.DataFrame:
    url = f"{c.settings.trading_base_url}/v2/options/contracts"
    rows = []
    for status in ("inactive", "active"):
        tok = None
        while True:
            p = {"underlying_symbols": "TQQQ", "expiration_date_gte": start,
                 "expiration_date_lte": end, "status": status, "limit": 10000}
            if tok:
                p["page_token"] = tok
            d = c._request(url, p)
            rows += [{"occ": k["symbol"], "expiry": k["expiration_date"], "type": k["type"],
                      "strike": float(k["strike_price"])} for k in d.get("option_contracts") or []]
            tok = d.get("next_page_token")
            if not tok:
                break
    df = pd.DataFrame(rows).drop_duplicates("occ")
    df["expiry"] = pd.to_datetime(df["expiry"])
    return df


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-09-01")
    a = ap.parse_args()
    c = AlpacaClient()
    today = pd.Timestamp.now(tz=ET).normalize().tz_localize(None)
    end = (today - pd.Timedelta(days=1)).strftime("%Y-%m-%d")

    raw = c.stock_bars(["TQQQ"], "1Min", a.start, end + "T23:59:59Z", adjustment="raw", feed="sip")["TQQQ"]
    st = pd.DataFrame(raw).rename(columns={"t": "ts"})
    st["ts"] = pd.to_datetime(st["ts"], utc=True).dt.tz_convert(ET)
    st = st[(st.ts.dt.time >= pd.Timestamp("09:30").time()) & (st.ts.dt.time < pd.Timestamp("16:00").time())]
    st.to_parquet(OUT / "stock_1Min.parquet", index=False)
    print(f"stock bars {len(st):,}")

    k = contracts(c, a.start, end)
    k = k[k.expiry < today]
    k.to_parquet(OUT / "contracts.parquet", index=False)
    frames = []
    for exp, grp in k.groupby("expiry"):
        day = st[st.ts.dt.normalize().dt.tz_localize(None) == exp]
        if day.empty:
            continue
        ref = day[day.ts.dt.time <= pd.Timestamp("13:00").time()]
        spot = (ref if len(ref) else day).iloc[-1]["c"]
        syms = grp[(grp.strike - spot).abs() <= BAND * spot].occ.tolist()
        for i in range(0, len(syms), 100):
            p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Min",
                 "start": f"{exp:%Y-%m-%d}T13:00:00Z", "end": f"{exp:%Y-%m-%d}T21:30:00Z", "limit": 10000}
            for page in c.paginate("/v1beta1/options/bars", p):
                for sym, bars in (page.get("bars") or {}).items():
                    frames.append(pd.DataFrame(bars).assign(occ=sym))
        print(f"{exp:%Y-%m-%d} spot13 {spot:.2f} contracts {len(syms)}")
    ob = pd.concat(frames, ignore_index=True).rename(columns={"t": "ts"})
    ob["ts"] = pd.to_datetime(ob["ts"], utc=True).dt.tz_convert(ET)
    ob = ob.merge(k, on="occ", how="left")
    ob.to_parquet(OUT / "option_1Min.parquet", index=False)
    print(f"option bars {len(ob):,} across {ob.occ.nunique()} contracts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
