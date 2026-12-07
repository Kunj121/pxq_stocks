import numpy as np, pandas as pd, copy
from replay import D, odte, replay
FK = 0.086
ids = sorted(odte["ids"], key=lambda i: (D["trades"][i]["session"], D["trades"][i]["entry"]["t"]))
ses = np.array([D["trades"][i]["session"] for i in ids])
def run(z, W):
    out = []
    for i in ids:
        t = copy.copy(D["trades"][i]); t["window"] = t["entry"]["t"] + W
        r = replay(t, z); out.append((r["px"] / t["entry"]["px"] - 1, r["how"], r["t"] - t["entry"]["t"]))
    return out
def eq(r, mult):
    e = 1e5; k = 0
    while k < len(r):
        j = k
        while j < len(r) and ses[j] == ses[k]: j += 1
        w = min(FK * mult, 1 / (j - k)); e *= 1 + w * r[k:j].sum(); k = j
    return e
def clt(d):
    g = pd.Series(d).groupby(ses).sum(); n = len(g)
    return d.mean() / (np.sqrt((g ** 2).sum()) / len(d)) if (g ** 2).sum() > 0 else 0
h1 = ses < "2026-07-01"
base = np.array([v[0] for v in run(0.3, 60)])
rows = []
for W in (30, 40, 45, 50, 55, 60):
    o = run(0.3, W); r = np.array([v[0] for v in o]); how = [v[1] for v in o]; d = r - base
    rows.append({"band active after": f"{W} min", "avg %": r.mean()*100, "vs 60 min": d.mean()*100, "t": clt(d),
                 "H1 / H2": f"{r[h1].mean()*100:+.1f} / {r[~h1].mean()*100:+.1f}", "win %": (r > 0).mean()*100,
                 "targets": how.count("target"), "bands": how.count("band"), "worst %": r.min()*100,
                 "¼K $": eq(r, 0.25), "2xK $": eq(r, 2), "2xK real $": eq(r - 0.02, 2)})
pd.set_option("display.width", 250)
print("0-1 dte calls >= $1M, 2026, 0.3σ target, n=34")
print(pd.DataFrame(rows).to_string(index=False, float_format=lambda v: f"{v:,.2f}"))
o50 = run(0.3, 50); o60 = run(0.3, 60)
print("\ntrades whose exit changes at 50 vs 60:")
for i, a, b in zip(ids, o50, o60):
    if abs(a[0] - b[0]) > 1e-9:
        print(f"  {i}: 60 min {b[1]} {b[0]*100:+.1f}% at {b[2]:.0f}m → 50 min {a[1]} {a[0]*100:+.1f}% at {a[2]:.0f}m")
