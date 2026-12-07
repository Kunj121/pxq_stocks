"""The underlying after each AUTO 15-31 dte print: intraday from the print, then daily closes to 10 sessions; SPY over the same windows."""
import sys, json, re, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca(); ET = "America/New_York"
pop = pd.read_pickle("../pop1531.pkl")
pop["ts"] = pd.to_datetime(pop["ts"]).dt.tz_convert(ET)
def bars(syms, tf, start, end, adj):
    out, tok = {}, None
    while True:
        kw = dict(symbols=",".join(syms), timeframe=tf, start=start, end=end, feed="sip", adjustment=adj, limit=10000)
        if tok: kw["page_token"] = tok
        o = api.get("/v2/stocks/bars", base=T.DATA_BASE, **kw) or {}
        for k, v in (o.get("bars") or {}).items(): out.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: return out
tick = sorted(set(pop.ticker) | {"SPY"})
ok_t = [t for t in tick if re.fullmatch(r"[A-Z]{1,5}", t)]
daily_raw, daily_adj = {}, {}
for i in range(0, len(ok_t), 50):
    ch = ok_t[i:i + 50]
    daily_raw.update(bars(ch, "1Day", "2024-11-15", "2026-12-05", "raw"))
    daily_adj.update(bars(ch, "1Day", "2024-11-15", "2026-12-05", "split"))
D = {}
for t in ok_t:
    r = pd.DataFrame(daily_raw.get(t, [])); a = pd.DataFrame(daily_adj.get(t, []))
    if not len(r): continue
    r["d"] = r.t.str[:10]; a["d"] = a.t.str[:10]
    D[t] = r[["d", "c"]].merge(a[["d", "c"]].rename(columns={"c": "ca"}), on="d").set_index("d")
mins = {}
for s, g in pop.groupby("session"):
    syms = sorted(set(g.ticker) & set(ok_t) | {"SPY"})
    m = bars(syms, "1Min", f"{s}T13:00:00Z", f"{s}T21:05:00Z", "raw")
    for k, v in m.items():
        df = pd.DataFrame(v); df["t"] = pd.to_datetime(df.t).dt.tz_convert(ET); mins[(k, s)] = df.set_index("t")["c"]
def at(series, t):
    x = series[series.index <= t]
    return float(x.iloc[-1]) if len(x) else np.nan
rows = []
for r in pop.to_dict("records"):
    tk, s, t0 = r["ticker"], r["session"], r["ts"]; sign = 1 if r["contractType"] == "CALL" else -1
    row = {"id": f"{s}|{r['osi']}", "ticker": tk, "side": r["contractType"][0], "session": s}
    if tk not in D or (tk, s) not in mins:
        rows.append(row); continue
    m, sm = mins[(tk, s)], mins[("SPY", s)]
    p0, q0 = at(m, t0), at(sm, t0)              # last 1-min close at the print; vendor spot as a check
    row["spot_print"] = float(r["stockPrice"]); row["spot_bar"] = p0
    close_t = t0.replace(hour=16, minute=0, second=0)
    for lab, dt in (("m15", 15), ("m30", 30), ("m60", 60), ("m120", 120)):
        t = min(t0 + pd.Timedelta(minutes=dt), close_t - pd.Timedelta(minutes=1))
        row[f"s_{lab}"] = at(m, t) / p0 - 1; row[f"spy_{lab}"] = at(sm, t) / q0 - 1
    d, dspy = D[tk], D["SPY"]
    if s not in d.index: rows.append(row); continue
    i0 = d.index.get_loc(s); j0 = dspy.index.get_loc(s)
    raw0 = d["c"].iloc[i0]
    row["s_close"] = raw0 / p0 - 1; row["spy_close"] = dspy["c"].iloc[j0] / q0 - 1
    for n in (1, 2, 3, 5, 10):
        if i0 + n < len(d) and j0 + n < len(dspy):
            # split-safe: the print to the session's raw close, then split-adjusted closes after it
            row[f"s_d{n}"] = (raw0 / p0) * (d["ca"].iloc[i0 + n] / d["ca"].iloc[i0]) - 1
            row[f"spy_d{n}"] = (dspy["c"].iloc[j0] / q0) * (dspy["ca"].iloc[j0 + n] / dspy["ca"].iloc[j0]) - 1
    for k in [k for k in row if k.startswith("s_") and k != "s_close" or k == "s_close"]:
        pass
    rows.append(row)
df = pd.DataFrame(rows); df.to_pickle("stock.pkl")
print(len(df), "prints;", df.s_d1.notna().sum(), "with day-1;", "spot check |bar/vendor-1| median",
      (df.spot_bar / df.spot_print - 1).abs().median())
H = ["m15", "m30", "m60", "m120", "close", "d1", "d2", "d3", "d5", "d10"]
for side in ("C", "P"):
    g = df[df.side == side]; sg = 1 if side == "C" else -1
    print(f"\n{side} n={len(g)}  (signed: + = the stock went the option's way)")
    for h in H:
        x = (g[f"s_{h}"] * sg).dropna(); ex = ((g[f"s_{h}"] - g[f"spy_{h}"]) * sg).dropna()
        def t(v, ses):
            m = v.mean(); c = (v - m).groupby(ses).sum(); se = np.sqrt((c ** 2).sum()) / len(v); return m / se
        print(f"  {h:6s} n={len(x):3d} signed {x.mean()*1e4:+6.0f}bp (t {t(x, g.loc[x.index,'session']):+.1f}) median {x.median()*1e4:+5.0f}bp right-way {(x>0).mean()*100:3.0f}% | vs SPY {ex.mean()*1e4:+6.0f}bp (t {t(ex, g.loc[ex.index,'session']):+.1f})")
