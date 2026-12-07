import json, numpy as np, pandas as pd
from scipy.stats import spearmanr
m = pd.read_pickle("mcap2.pkl")[["id", "mcap", "ppm"]]
tr = pd.DataFrame(json.load(open("auto_1531_trades.json"))["rows"])
st = pd.DataFrame(json.load(open("auto_1531_stock.json"))["rows"])
d = tr.merge(m, on="id").merge(st[["id"] + [c for c in st.columns if c.startswith(("stock_", "spy_"))]], on="id", how="left")
d = d[d.ppm.notna()].copy()
sg = np.where(d.side == "C", 1, -1)
for h in ("d1", "d5", "d10"):
    d[f"sx_{h}"] = sg * (d[f"stock_{h}"] - d[f"spy_{h}"])
def clt(x, g):
    x = pd.Series(np.asarray(x, float)); g = pd.Series(np.asarray(g)); ok = x.notna(); x, g = x[ok], g[ok]
    if len(x) < 5: return np.nan
    mu = x.mean(); c = (x - mu).groupby(g.values).sum(); se = np.sqrt((c ** 2).sum()) / len(x); return mu / se if se else np.nan
d["q"] = pd.qcut(d.ppm, 5, labels=["Q1 smallest", "Q2", "Q3", "Q4", "Q5 largest"])
edges = d.ppm.quantile([0, .2, .4, .6, .8, 1]).round(2).tolist()
print("quintile edges (premium per $1M of market cap):", edges)
outs = [("r_live", "option, current exit", True), ("d1", "option 1 day", True), ("d5", "option 5 days", True), ("d10", "option 10 days", True),
        ("sx_d1", "stock vs SPY 1 day", False), ("sx_d5", "stock vs SPY 5 days", False), ("sx_d10", "stock vs SPY 10 days", False)]
for side in ("C", "P"):
    g = d[d.side == side]
    print(f"\n===== {'Calls' if side == 'C' else 'Puts'}: {len(g)} prints, {g.entered.sum()} entered =====")
    rows = []
    for col, lab, ent in outs:
        x = g[g.entered] if ent else g
        x = x[x[col].notna()]
        rho = spearmanr(x.ppm, x[col]).correlation
        by = x.groupby("q", observed=True)[col].mean() * 100
        q1, q5 = x[x.q == "Q1 smallest"], x[x.q == "Q5 largest"]
        diff = q5[col].mean() - q1[col].mean()
        # t of the Q5-Q1 gap: a regression of the outcome on a Q5 dummy over Q1+Q5, clustered by session
        z = pd.concat([q1.assign(top=0), q5.assign(top=1)])
        resid = z[col] - z.groupby("top")[col].transform("mean")
        se2 = sum((resid[z.top == k].groupby(z[z.top == k].session).sum() ** 2).sum() / (z.top == k).sum() ** 2 for k in (0, 1))
        rows.append({"outcome": lab, "n": len(x), "spearman": round(rho, 3), **{k: round(v, 2) for k, v in by.items()},
                     "Q5-Q1": round(diff * 100, 2), "t": round(diff / np.sqrt(se2), 2) if se2 > 0 else np.nan})
    print(pd.DataFrame(rows).to_string(index=False))
    # does it add anything over plain premium size?
    x = g[g.entered]
    print("  Spearman of current-exit result with plain premium:", round(spearmanr(x.premium, x.r_live).correlation, 3),
          "| with market cap:", round(spearmanr(x.mcap, x.r_live).correlation, 3))
d[["id", "mcap", "ppm"]].to_pickle("ratio_ids.pkl")
