import json, re, copy, numpy as np
from replay import D, odte, replay
FK = 0.086
ids = sorted(odte["ids"], key=lambda i: (D["trades"][i]["session"], D["trades"][i]["entry"]["t"]))
new_ids, rets, old = [], [], []
for i in ids:
    t = D["trades"][i]; r = replay(t, 0.3)
    n = copy.deepcopy(t); nid = i + "|0.3"; n["id"] = nid
    n["exit"] = {"t": round(r["t"], 3), "px": r["px"], "how": r["how"]}
    n["target"] = round(r["target"], 3); n["target_old"] = t["target"]
    n["ret"] = round((r["px"] / t["entry"]["px"] - 1) * 100, 3); n["ret_old"] = t["ret"]
    D["trades"][nid] = n; new_ids.append(nid); rets.append(n["ret"] / 100); old.append(t["ret"] / 100)
rets, old = np.array(rets), np.array(old)
ses = [D["trades"][i]["session"] for i in new_ids]
def curve(r, mult):
    e = 1e5; out = [["2026-01-01", 1e5]]; k = 0
    while k < len(r):
        j = k
        while j < len(r) and ses[j] == ses[k]: j += 1
        w = min(FK * mult, 1 / (j - k)); start = e
        for q in range(k, j):
            e += start * w * r[q]; out.append([ses[q], round(e)])
        k = j
    return out
eq = {"q": curve(rets, 0.25), "k2": curve(rets, 2), "k2r": curve(rets - 0.02, 2),
      "qo": curve(old, 0.25), "k2o": curve(old, 2)}
for k, v in eq.items(): print(k, v[-1][1])
print("mean", rets.mean() * 100, "old", old.mean() * 100, "win", (rets > 0).mean() * 100,
      "targets", sum(D["trades"][i]["exit"]["how"] == "target" for i in new_ids))
D["strategies"].append({"key": "odte3", "name": "Calls ≥ $1M · 0–1 days · 0.3σ exit (live)", "ids": new_ids,
    "eq": eq, "n": len(new_ids), "mean": round(rets.mean() * 100, 2), "win": round((rets > 0).mean() * 100),
    "hold": odte["hold"], "z": 0.3,
    "series": [["q", "¼ Kelly (live)", "--eq-1", ""], ["k2", "2x Kelly", "--eq-2", ""], ["k2r", "2x Kelly, entries 2 pts worse", "--eq-3", "5 4"]],
    "cards": [["¼ Kelly (live)", "q", "2.2% a trade"], ["2x Kelly", "k2", "17% a trade"], ["2x Kelly, real fills", "k2r", "entries 2 pts worse"],
              ["¼ Kelly at 0.2σ", "qo", "the old exit, same trades"]],
    "vs": round((rets - old).mean() * 100, 2)})
for s in D["strategies"][:2]:
    s["z"] = 0.2
    s["series"] = [["q", "¼ Kelly", "--eq-1", ""], ["k", "full Kelly", "--eq-2", ""], ["kr", "full Kelly, entries 2 pts worse", "--eq-3", "5 4"]]
    s["cards"] = [["¼ Kelly", "q", "from $100k"], ["Full Kelly", "k", "8.6% a trade"], ["Full Kelly, real fills", "kr", "entries 2 pts worse"]]
odte["name"] = "Calls ≥ $1M · 0–1 days · 0.2σ exit (old)"
json.dump(D, open("data3.json", "w"), separators=(",", ":"))
