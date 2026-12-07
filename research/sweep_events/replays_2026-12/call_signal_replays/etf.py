"""For every trade on the Call Signal Replays page: a real 2x long single-stock ETF on the same name (NVDL for NVDA,
MUU for MU ...), bought when the call filled and sold when the call exited, from the ETF's own SIP 1-minute bars.
No margin: the ETF is the leverage. Names with no 2x ETF that traded that day stay option-only.
Price at time t = the close of the last whole minute before t."""
import sys, json, re, math, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca(); ET = "America/New_York"
ETF = {"MU": ["MUU"], "NVDA": ["NVDL", "NVDU", "NVDX"], "AMD": ["AMDL", "AMUU"], "TSLA": ["TSLL", "TSLR", "TSLT"], "AMZN": ["AMZU", "AMZZ"],
       "META": ["FBL", "METU"], "INTC": ["INTW", "LINT"], "ASML": ["ASMG"], "AVGO": ["AVL", "AVGX", "AVGG"], "BE": ["BEX"], "AAPL": ["AAPU", "AAPB"],
       "MSFT": ["MSFU", "MSFL"], "APP": ["APPX"], "GOOG": ["GGLL"], "GOOGL": ["GGLL"], "SNOW": ["SNOU"], "MRVL": ["MVLL"], "TSM": ["TSMX", "TSMU"],
       "PLTR": ["PLTU", "PTIR"], "ORCL": ["ORCX"], "NBIS": ["NBIL", "NEBX"]}
COST = 0.0003                                 # round trip: half-spread + fees on a 2x ETF
h = open("call-signal-replays.html").read()
D = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', h, re.S).group(1).replace("<\\/", "</"))
need = {}
for t in D["trades"].values():
    need.setdefault(t["session"], set()).update(ETF.get(t["ticker"], []))
bars = {}
for s, syms in sorted(need.items()):
    if not syms: continue
    tok, out = None, {}
    while True:
        kw = dict(symbols=",".join(sorted(syms)), timeframe="1Min", start=f"{s}T13:00:00Z", end=f"{s}T21:05:00Z", feed="sip", adjustment="raw", limit=10000)
        if tok: kw["page_token"] = tok
        o = api.get("/v2/stocks/bars", base=T.DATA_BASE, **kw) or {}
        for k, v in (o.get("bars") or {}).items(): out.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: break
    for k, v in out.items():
        df = pd.DataFrame(v); df["t"] = pd.to_datetime(df.t).dt.tz_convert(ET)
        bars[(k, s)] = (df.t.dt.hour * 60 + df.t.dt.minute).to_numpy(float), df.c.to_numpy(float)
def px(k, s, t):
    if (k, s) not in bars: return None
    m, c = bars[(k, s)]
    i = np.searchsorted(m, math.floor(t) - 1, side="right") - 1
    # only count it if the ETF actually traded within 5 minutes before t
    return float(c[i]) if i >= 0 and t - m[i] <= 6 else None
out = {}
for tid, t in D["trades"].items():
    res = None
    for e in ETF.get(t["ticker"], []):
        a, b = px(e, t["session"], t["entry"]["t"]), px(e, t["session"], t["exit"]["t"])
        if a and b:
            res = {"etf": e, "ret": b / a - 1 - COST}; break
    out[tid] = res
json.dump(out, open("etf_hold.json", "w"))
have = {k: v for k, v in out.items() if v}
print(f"{len(have)} of {len(out)} trades have a 2x ETF price over the hold")
from collections import Counter
print(Counter(v["etf"] for v in have.values()).most_common())
v = np.array([x["ret"] for x in have.values()])
print("ETF over the hold: mean %.2f%%, median %.2f%%, win %d%%" % (v.mean() * 100, np.median(v) * 100, (v > 0).mean() * 100))
# sanity: ETF move vs 2x stock move over the same hold
st = json.load(open("stock_hold.json"))
pairs = [(have[k]["ret"] + COST, 2 * st[k]) for k in have if st.get(k) is not None]
a = np.array(pairs); print("ETF vs 2x stock: corr %.3f, mean gap %.1f bp" % (np.corrcoef(a.T)[0, 1], (a[:, 0] - a[:, 1]).mean() * 1e4))
