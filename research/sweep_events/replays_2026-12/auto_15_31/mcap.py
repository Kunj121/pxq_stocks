"""Premium / market cap at the print. Market cap at the print = a known market cap (SEC panel month-end, or the
2026-09-22 snapshot for names the panel lacks) carried to the print's date by the split-adjusted price ratio."""
import sys, re, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca()
ROOT = "/Users/kunjshah/Downloads/pxq_stocks/data"
pop = pd.read_pickle("../pop1531.pkl")
tk = sorted(t for t in pop.ticker.unique() if re.fullmatch(r"[A-Z]{1,5}", t))
adj = {}
for i in range(0, len(tk), 50):
    ch, tok = tk[i:i + 50], None
    while True:
        kw = dict(symbols=",".join(ch), timeframe="1Day", start="2024-09-01", end="2026-12-05", feed="sip", adjustment="split", limit=10000)
        if tok: kw["page_token"] = tok
        o = api.get("/v2/stocks/bars", base=T.DATA_BASE, **kw) or {}
        for k, v in (o.get("bars") or {}).items(): adj.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: break
A = {k: pd.Series({b["t"][:10]: b["c"] for b in v}).sort_index() for k, v in adj.items()}
def adj_close(t, d):
    s = A.get(t)
    if s is None: return np.nan
    x = s[s.index <= d]
    return float(x.iloc[-1]) if len(x) else np.nan
panel = pd.read_parquet(f"{ROOT}/fundamental_ls/panel_monthly.parquet", columns=["market_cap"]).reset_index()
panel = panel[panel.symbol.isin(tk) & panel.market_cap.notna() & (panel.month_end >= "2024-09-01")]
snap = pd.read_parquet(f"{ROOT}/market_cap.parquet").set_index("symbol")
rows = []
for r in pop.to_dict("records"):
    t, s = r["ticker"], r["session"]
    pr = panel[(panel.symbol == t) & (panel.month_end.dt.strftime("%Y-%m-%d") <= s)]
    if len(pr):
        b = pr.iloc[-1]; base_d, base_m, src = b.month_end.strftime("%Y-%m-%d"), float(b.market_cap), "SEC panel"
    elif t in snap.index:
        base_d, base_m, src = "2026-09-22", float(snap.loc[t, "market_cap"]), "snapshot 2026-09-22"
    else:
        rows.append({"id": f"{s}|{r['osi']}", "mcap": None, "mcap_source": None}); continue
    a0, a1 = adj_close(t, base_d), adj_close(t, s)
    m = base_m * a1 / a0 if a0 and a1 and not np.isnan(a0) and not np.isnan(a1) else None
    rows.append({"id": f"{s}|{r['osi']}", "mcap": m, "mcap_source": src, "premium": float(r["premium"]),
                 "ppm": float(r["premium"]) / m * 1e6 if m else None})
out = pd.DataFrame(rows); out.to_pickle("mcap.pkl")
print(len(out), "prints;", out.ppm.notna().sum(), "with a market cap;", out.mcap_source.value_counts(dropna=False).to_dict())
print("missing tickers:", sorted(set(pop.ticker) - set(pop[pop.apply(lambda r: f"{r['session']}|{r['osi']}", axis=1).isin(out[out.ppm.notna()].id)].ticker)))
print("premium per $1M of market cap (ppm):", out.ppm.describe(percentiles=[.1, .25, .5, .75, .9]).round(2).to_dict())
chk = pd.merge(out, pop.assign(id=pop.apply(lambda r: f"{r['session']}|{r['osi']}", axis=1))[["id", "ticker", "session"]], on="id")
print(chk[chk.ticker.isin(["NVDA", "MU", "PLTR"])].groupby("ticker").apply(lambda g: g.sort_values("session").iloc[[0, -1]][["session", "mcap"]].assign(mcap=lambda x: (x.mcap / 1e9).round(0))))
