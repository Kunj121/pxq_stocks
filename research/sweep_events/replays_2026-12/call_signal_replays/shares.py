"""For every trade on the Call Signal Replays page: the stock's move over the option's own hold (bought when the call
filled, sold when the call exited), from SIP 1-minute bars. Price at a time t = the close of the last whole minute
before t, so nothing after t is used."""
import sys, json, re, math, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca(); ET = "America/New_York"
h = open("call-signal-replays.html").read()
D = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', h, re.S).group(1).replace("<\\/", "</"))
need = {}
for t in D["trades"].values(): need.setdefault(t["session"], set()).add(t["ticker"])
bars = {}
for s, tk in sorted(need.items()):
    tok, out = None, {}
    while True:
        kw = dict(symbols=",".join(sorted(tk)), timeframe="1Min", start=f"{s}T13:00:00Z", end=f"{s}T21:05:00Z", feed="sip", adjustment="raw", limit=10000)
        if tok: kw["page_token"] = tok
        o = api.get("/v2/stocks/bars", base=T.DATA_BASE, **kw) or {}
        for k, v in (o.get("bars") or {}).items(): out.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: break
    for k, v in out.items():
        df = pd.DataFrame(v); df["t"] = pd.to_datetime(df.t).dt.tz_convert(ET)
        bars[(k, s)] = (df.t.dt.hour * 60 + df.t.dt.minute).to_numpy(float), df.c.to_numpy(float)
def px(k, s, t):
    m, c = bars[(k, s)]
    i = np.searchsorted(m, math.floor(t) - 1, side="right") - 1      # bar that ended at or before floor(t)
    return float(c[i]) if i >= 0 else np.nan
out, miss = {}, 0
for tid, t in D["trades"].items():
    if (t["ticker"], t["session"]) not in bars: miss += 1; continue
    a, b = px(t["ticker"], t["session"], t["entry"]["t"]), px(t["ticker"], t["session"], t["exit"]["t"])
    out[tid] = b / a - 1 if a and b else None
json.dump(out, open("stock_hold.json", "w"))
v = np.array([x for x in out.values() if x is not None])
print(len(out), "trades with a stock move;", miss, "without bars; mean", round(v.mean() * 1e4, 1), "bp; median", round(np.median(v) * 1e4, 1), "bp")
