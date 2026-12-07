import sys, json, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as PT
from replay import D, odte, tape, replay
ET = "America/New_York"
api = PT.Alpaca()
earn = pd.read_parquet("/Users/kunjshah/Downloads/pxq_stocks/data/earnings_dates.parquet")
earn["date"] = pd.to_datetime(earn["date"])
cache = {}
def mins(tk, s):
    if (tk, s) not in cache:
        out = api.get("/v2/stocks/bars", base=PT.DATA_BASE, symbols=tk, timeframe="1Min", start=f"{s}T08:00:00Z",
                      end=f"{s}T21:00:00Z", feed="sip", adjustment="raw", limit=10000) or {}
        df = pd.DataFrame(out.get("bars", {}).get(tk, []))
        if len(df):
            df["t"] = pd.to_datetime(df["t"]).dt.tz_convert(ET); df["m"] = df.t.dt.hour * 60 + df.t.dt.minute
        day = api.get("/v2/stocks/bars", base=PT.DATA_BASE, symbols=tk, timeframe="1Day",
                      start=(pd.Timestamp(s) - pd.Timedelta(days=10)).strftime("%Y-%m-%d"), end=s, feed="sip", adjustment="raw") or {}
        db = [b for b in day.get("bars", {}).get(tk, []) if b["t"][:10] < s]
        cache[(tk, s)] = (df, db[-1]["c"] if db else np.nan)
    return cache[(tk, s)]
