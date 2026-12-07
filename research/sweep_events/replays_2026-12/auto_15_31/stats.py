import numpy as np, pandas as pd, json
ok = pd.read_pickle("full.pkl")
ok["year"] = ok.session.str[:4].replace({"2024": "2025"})   # Dec-2024 folded into the first year
ok["expired"] = ok.expiry <= "2026-12-04"
def clt(x, g):
    x = pd.Series(x).reset_index(drop=True); g = pd.Series(g).reset_index(drop=True)
    m = x.mean(); s = (x - m).groupby(g).sum(); se = np.sqrt((s ** 2).sum()) / len(x)
    return m / se if se > 0 else 0
H = ["r_live", "r_1h unit 0.2σ", "r_0.3σ·√3", "r_hold to 15:50", "d1_vw", "d2_vw", "d3_vw", "d5_vw", "d10_vw", "exp_c"]
for side in ("C", "P"):
    d = ok[ok.right == side]
    print(f"\n=== {side} n={len(d)} ===")
    for c in H:
        x = d[[c, "session", "year"]].dropna()
        if c == "exp_c": x = d[d.expired][[c, "session", "year"]].dropna()
        by = {y: f"{g[c].mean()*100:+.1f}" for y, g in x.groupby("year")}
        print(f"{c:17s} n={len(x):3d} mean {x[c].mean()*100:+6.1f}% t {clt(x[c], x.session):+.2f} median {x[c].median()*100:+6.1f}% win {(x[c]>0).mean()*100:3.0f}% by year {by}")
# top contributors to call d10
d = ok[(ok.right == "C")].dropna(subset=["d10_vw"]).sort_values("d10_vw", ascending=False)
print("\ntop 5 call d10:", [(r.ticker, r.session, round(r.d10_vw * 100)) for r in d.head(5).itertuples()])
print("call d10 mean without top 5:", d.iloc[5:].d10_vw.mean() * 100)
print("tickers:", ok.ticker.value_counts().head(8).to_dict())
