"""Premium / market cap at the print. Market cap at the print = Robinhood market cap on 2026-12-04 carried back by the
split-adjusted close ratio (price path only: share-count changes since the print are ignored). Cross-checked against
the SEC panel month-end figure carried the same way; names whose share count changed a lot show up as disagreements."""
import sys, re, json, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca()
pop = pd.read_pickle("../pop1531.pkl")
rh = json.load(open("rh_mcap_2026-12-04.json"))
tk = sorted(t for t in pop.ticker.unique() if t in rh and re.fullmatch(r"[A-Z]{1,5}", t))
adj = {}
for i in range(0, len(tk), 50):
    ch, tok = tk[i:i + 50], None
    while True:
        kw = dict(symbols=",".join(ch), timeframe="1Day", start="2024-11-15", end="2026-12-05", feed="sip", adjustment="split", limit=10000)
        if tok: kw["page_token"] = tok
        o = api.get("/v2/stocks/bars", base=T.DATA_BASE, **kw) or {}
        for k, v in (o.get("bars") or {}).items(): adj.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: break
A = {k: pd.Series({b["t"][:10]: b["c"] for b in v}).sort_index() for k, v in adj.items()}
def close_on(t, d):
    s = A.get(t)
    if s is None: return np.nan
    x = s[s.index <= d]
    return float(x.iloc[-1]) if len(x) else np.nan
old = pd.read_pickle("mcap.pkl").set_index("id")
rows = []
for r in pop.to_dict("records"):
    t, s = r["ticker"], r["session"]; i = f"{s}|{r['osi']}"
    if t not in rh or t not in A:
        rows.append({"id": i, "mcap": None, "ppm": None}); continue
    m = rh[t] * close_on(t, s) / close_on(t, "2026-12-04")
    p = old.loc[i, "mcap"] if i in old.index else None
    rows.append({"id": i, "mcap": m, "ppm": float(r["premium"]) / m * 1e6, "panel_vs_rh": (p / m) if p else None})
df = pd.DataFrame(rows); df.to_pickle("mcap2.pkl")
print(df.ppm.notna().sum(), "of", len(df), "prints have a market cap")
print("ppm:", df.ppm.describe(percentiles=[.1, .25, .5, .75, .9]).round(2).to_dict())
x = df.merge(pop.assign(id=pop.session + "|" + pop.osi)[["id", "ticker", "session"]], on="id")
bad = x[(x.panel_vs_rh > 1.5) | (x.panel_vs_rh < 1 / 1.5)].groupby("ticker").panel_vs_rh.median().round(2)
print("panel disagrees by >1.5x (panel / ours), by ticker:", bad.to_dict())
print(x.sort_values("ppm", ascending=False).head(6)[["ticker", "session", "ppm", "mcap"]].assign(mcap=lambda d: (d.mcap / 1e9).round(2)))
