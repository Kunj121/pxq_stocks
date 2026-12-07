import numpy as np, pandas as pd
from replay import D, odte, replay, tape
FK = 0.086
rows = []
for i in odte["ids"]:
    t = D["trades"][i]; e = t["entry"]["px"]
    for z in (0.2, 0.3):
        r = replay(t, z); held = r["t"] - t["entry"]["t"]
        # bid at the 60-minute mark (last print at or before entry+60), for the "if we had sold at 60 min" view
        m, b, a, px = tape(t); k = (m > t["entry"]["t"]) & (m <= t["entry"]["t"] + 60) & (b > 0)
        b60 = b[k][-1] if k.any() else e
        rows.append(dict(id=i, ticker=t["ticker"], z=z, how=r["how"], held=held, ret=r["px"] / e - 1,
                         at60=b60 / e - 1, cost=t["entry"]["px"]))
df = pd.DataFrame(rows)
df["phase"] = np.where(df.held <= 60, "sold within 60 min", "held past 60 min")
pd.set_option("display.width", 200)
for z in (0.3, 0.2):
    d = df[df.z == z]
    print(f"\n=== {z}σ target, n={len(d)} ===")
    g = d.groupby("phase").agg(n=("ret", "size"), avg=("ret", "mean"), win=("ret", lambda s: (s > 0).mean()),
        total=("ret", "sum"), best=("ret", "max"), worst=("ret", "min"),
        targets=("how", lambda s: (s == "target").sum()), bands=("how", lambda s: (s == "band").sum()),
        eods=("how", lambda s: (s == "eod").sum()), med_hold=("held", "median"))
    g["$ at ¼K"] = g.total * FK * 0.25 * 1e5; g["$ at 2xK"] = g.total * FK * 2 * 1e5
    for c in ("avg", "win", "total", "best", "worst"): g[c] = (g[c] * 100).round(1)
    print(g.round(1).to_string())
    late = d[d.held > 60]
    print(f"  held past 60: their bid at the 60-min mark averaged {late.at60.mean()*100:+.1f}%, final {late.ret.mean()*100:+.1f}% "
          f"→ holding on added {(late.ret - late.at60).mean()*100:+.1f} pts a lot ({(late.ret > late.at60).sum()}/{len(late)} improved)")
    print("  past-60 trades:", ", ".join(f"{r.ticker} {r.how} {r.held:.0f}m {r.at60*100:+.0f}%→{r.ret*100:+.0f}%" for r in late.itertuples()))
