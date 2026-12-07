import sys, os, json, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca()
df = pd.read_pickle("intraday.pkl"); ok = df[df.skip.isna()].copy() if "skip" in df else df.copy()
bars = {}
ok["s"] = pd.to_datetime(ok.session)
for _, g in ok.groupby(ok.s.dt.to_period("M")):
    syms = sorted(s for s in g.osi.unique() if __import__("re").fullmatch(r"[A-Z]{1,5}\d{6,7}[CP]\d{8}", s)); start = g.s.min().strftime("%Y-%m-%d")
    end = min(pd.to_datetime(g.expiry).max() + pd.Timedelta(days=1), pd.Timestamp("2026-12-05")).strftime("%Y-%m-%d")
    for i in range(0, len(syms), 50):
        chunk = syms[i:i + 50]; tok = None
        while True:
            kw = dict(symbols=",".join(chunk), timeframe="1Day", start=start, end=end, limit=10000)
            if tok: kw["page_token"] = tok
            try:
                out = api.get("/v1beta1/options/bars", base=T.DATA_BASE, **kw) or {}
            except T.TraderError as exc:
                print("  skip", start, end, len(chunk), str(exc)[:80]); break
            for k, v in (out.get("bars") or {}).items(): bars.setdefault(k, []).extend(v)
            tok = out.get("next_page_token")
            if not tok: break
print("contracts with bars:", len(bars), "of", ok.osi.nunique())
H = (1, 2, 3, 5, 10)
for i, r in ok.iterrows():
    b = sorted(bars.get(r.osi, []), key=lambda x: x["t"])
    b = [x for x in b if x["t"][:10] <= r.expiry]
    after = [x for x in b if x["t"][:10] > r.session]
    same = [x for x in b if x["t"][:10] == r.session]
    ok.loc[i, "d0_close"] = same[0]["c"] / r.fill - 1 if same else np.nan
    for h in H:
        ok.loc[i, f"d{h}_vw"] = after[h - 1]["vw"] / r.fill - 1 if len(after) >= h else np.nan
        ok.loc[i, f"d{h}_c"] = after[h - 1]["c"] / r.fill - 1 if len(after) >= h else np.nan
    ok.loc[i, "exp_c"] = b[-1]["c"] / r.fill - 1 if b else np.nan
    ok.loc[i, "n_after"] = len(after)
ok.to_pickle("full.pkl")
for c in ["d0_close"] + [f"d{h}_vw" for h in H] + ["exp_c"]:
    for side in ("C", "P"):
        x = ok[ok.right == side][c].dropna()
        print(f"{c:9s} {side}: n={len(x):3d} mean {x.mean()*100:+6.1f}% median {x.median()*100:+6.1f}% win {(x>0).mean()*100:3.0f}%")
