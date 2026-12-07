"""Calls >= $2M, 15-31 dte: the printed contract vs matched placebo calls on the same stock on nearby no-print days.
Both legs are marked the same way: that day's option VWAP, then the VWAP 1/3/5/10 trading days later."""
import sys, json, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca(); rng = np.random.default_rng(42)
pop = pd.read_pickle("../pop1531.pkl")
sig = pop[(pop.contractType == "CALL") & (pop.premium >= 2e6)].copy()
sig["exp"] = pd.to_datetime(sig.expirationDate.astype(str).str[:10])
sig["dte_cal"] = (sig.exp - pd.to_datetime(sig.session)).dt.days
sig["mny"] = sig.strikePrice.astype(float) / sig.stockPrice.astype(float)
busy = {(t, s) for t, s in zip(pop.ticker, pop.session)}          # any screened 15-31 dte print on that name that day
def get_bars(path, syms, start, end, **kw):
    out, tok = {}, None
    while True:
        q = dict(symbols=",".join(syms), timeframe="1Day", start=start, end=end, limit=10000, **kw)
        if tok: q["page_token"] = tok
        o = api.get(path, base=T.DATA_BASE, **q) or {}
        for k, v in (o.get("bars") or {}).items(): out.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: return out
stock = get_bars("/v2/stocks/bars", sorted(sig.ticker.unique()) + ["SPY"], "2024-10-01", "2026-12-05", feed="sip", adjustment="raw")
cal = [b["t"][:10] for b in stock["SPY"]]
svw = {t: {b["t"][:10]: b["vw"] for b in v} for t, v in stock.items()}
def contract_for(t, d, dte, mny):
    spot = svw.get(t, {}).get(d)
    if not spot: return None
    D = pd.Timestamp(d); k = spot * mny
    lo, hi = (D + pd.Timedelta(days=dte - 4)).strftime("%Y-%m-%d"), (D + pd.Timedelta(days=dte + 4)).strftime("%Y-%m-%d")
    cs = []
    for status in ("inactive", "active"):
        o = api.get("/v2/options/contracts", underlying_symbols=t, type="call", status=status, expiration_date_gte=lo, expiration_date_lte=hi,
                    strike_price_gte=f"{k * 0.9:.2f}", strike_price_lte=f"{k * 1.1:.2f}", limit=1000) or {}
        cs += o.get("option_contracts", [])
    if not cs: return None
    best = min(cs, key=lambda c: (abs((pd.Timestamp(c["expiration_date"]) - D).days - dte), abs(float(c["strike_price"]) - k)))
    return best["symbol"]
legs = []
for r in sig.to_dict("records"):
    t, s = r["ticker"], r["session"]
    legs.append({"sig_id": f"{s}|{r['osi']}", "kind": "signal", "ticker": t, "day": s, "osi": r["osi"]})
    if s not in cal: continue
    i = cal.index(s)
    pool = [cal[j] for j in range(max(0, i - 30), min(len(cal) - 11, i + 31)) if j != i and (t, cal[j]) not in busy]
    for d in map(str, rng.choice(pool, size=min(5, len(pool)), replace=False)):
        c = contract_for(t, d, int(r["dte_cal"]), float(r["mny"]))
        if c: legs.append({"sig_id": f"{s}|{r['osi']}", "kind": "placebo", "ticker": t, "day": d, "osi": c})
L = pd.DataFrame(legs)
syms = sorted(L.osi.unique()); ob = {}
for i in range(0, len(syms), 50):
    ob.update(get_bars("/v1beta1/options/bars", syms[i:i + 50], "2024-10-01", "2026-12-04"))
def marks(osi, d):
    b = sorted((x for x in ob.get(osi, []) if x["t"][:10] >= d), key=lambda x: x["t"])
    if not b or b[0]["t"][:10] != d: return {}
    v0 = b[0]["vw"]
    return {f"o_d{h}": (b[h]["vw"] / v0 - 1 if len(b) > h else np.nan) for h in (1, 3, 5, 10)}
def smove(t, d, h):
    j = cal.index(d) if d in cal else None
    if j is None or j + h >= len(cal): return np.nan
    a, b = svw.get(t, {}).get(cal[j]), svw.get(t, {}).get(cal[j + h])
    return b / a - 1 if a and b else np.nan
rows = []
for r in L.to_dict("records"):
    m = marks(r["osi"], r["day"])
    if m: rows.append({**r, **m, "s_d10": smove(r["ticker"], r["day"], 10)})
R = pd.DataFrame(rows); R.to_pickle("placebo.pkl")
print(f"signals {int((R.kind=='signal').sum())} of {len(sig)} marked; placebo legs {int((R.kind=='placebo').sum())}")
