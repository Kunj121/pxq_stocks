"""Make the band's start time (or the stop itself) a function instead of a fixed 60 min."""
import numpy as np, pandas as pd
from replay import D, odte, tape
FK = 0.086
ids = sorted(odte["ids"], key=lambda i: (D["trades"][i]["session"], D["trades"][i]["entry"]["t"]))
ses = np.array([D["trades"][i]["session"] for i in ids]); h1 = ses < "2026-07-01"
def run(t, z=0.3, W=60.0, zscore=None, floor_min=2.0):
    m, b, a, px = tape(t); fill = t["entry"]["px"]; u = t["sigma"] / 100; t0 = t["entry"]["t"]
    k = (m > t0) & (m <= 950); m, b = m[k], b[k]
    if not len(m): return 0.0, "eod"
    el = m - t0; hl = np.maximum(0, (950 - m) / 60); g = b / fill - 1
    hit = (b > 0) & (g >= z * u)
    stop = (el >= W) & (b > 0) & (g <= -0.2 * u * np.sqrt(hl))
    if zscore is not None:   # noise-scaled stop from the fill: down more than k x the move expected over the time held
        stop |= (el >= floor_min) & (b > 0) & (g <= -zscore * u * np.sqrt(el / 60))
    it = int(hit.argmax()) if hit.any() else 10**9; ib = int(stop.argmax()) if stop.any() else 10**9
    if it < ib: return g[it], "target"
    if ib < 10**9: return g[ib], "stop"
    good = np.where(b > 0)[0]
    return (g[good[-1]] if len(good) else 0.0), "eod"
def eq(r, mult):
    e = 1e5; k = 0
    while k < len(r):
        j = k
        while j < len(r) and ses[j] == ses[k]: j += 1
        w = min(FK * mult, 1 / (j - k)); e *= 1 + w * r[k:j].sum(); k = j
    return e
def clt(d):
    s = pd.Series(d).groupby(ses).sum(); v = np.sqrt((s ** 2).sum()) / len(d)
    return d.mean() / v if v > 0 else 0.0
T = [D["trades"][i] for i in ids]
mins_left = np.array([950 - t["entry"]["t"] for t in T]); dte = np.array([t["dte"] for t in T])
variants = {
    "fixed 60 min (live)": lambda t, i: run(t),
    "W = ½ of time left to 15:50, max 60": lambda t, i: run(t, W=min(60, mins_left[i] / 2)),
    "W = ¼ of time left to 15:50, max 60": lambda t, i: run(t, W=min(60, mins_left[i] / 4)),
    "W by dte: 0 dte 30 min, 1 dte 60": lambda t, i: run(t, W=30 if dte[i] == 0 else 60),
    "noise stop from fill, k=1.0": lambda t, i: run(t, zscore=1.0),
    "noise stop from fill, k=1.5": lambda t, i: run(t, zscore=1.5),
    "noise stop from fill, k=2.0": lambda t, i: run(t, zscore=2.0),
    "noise stop from fill, k=3.0": lambda t, i: run(t, zscore=3.0),
}
base = np.array([run(t)[0] for t in T]); rows = []
for name, fn in variants.items():
    o = [fn(t, i) for i, t in enumerate(T)]; r = np.array([v[0] for v in o]); how = [v[1] for v in o]; d = r - base
    rows.append({"rule": name, "avg %": r.mean()*100, "vs live": d.mean()*100, "t": clt(d),
                 "H1/H2": f"{r[h1].mean()*100:+.1f}/{r[~h1].mean()*100:+.1f}", "win %": (r > 0).mean()*100,
                 "targets": how.count("target"), "stops": how.count("stop"), "worst %": r.min()*100,
                 "¼K $": eq(r, .25), "2xK real $": eq(r - .02, 2)})
pd.set_option("display.width", 250)
print(f"0-1 dte calls >= $1M, 2026, 0.3σ target, n={len(T)}; entries' minutes left to 15:50: median {np.median(mins_left):.0f}, min {mins_left.min():.0f}; 0 dte {int((dte==0).sum())}, 1 dte {int((dte==1).sum())}")
print(pd.DataFrame(rows).to_string(index=False, float_format=lambda v: f"{v:,.2f}"))
# which winners does k=2 kill?
for k in (1.5, 2.0):
    lost = [(T[i]["contract"], base[i], run(T[i], zscore=k)[0]) for i in range(len(T)) if base[i] > 0 and run(T[i], zscore=k)[0] < 0]
    saved = [(T[i]["contract"], base[i], run(T[i], zscore=k)[0]) for i in range(len(T)) if run(T[i], zscore=k)[0] - base[i] > 0.02]
    print(f"\nk={k}: winners turned into losses: " + ", ".join(f"{c} {a*100:+.0f}%→{b*100:+.0f}%" for c, a, b in lost))
    print(f"k={k}: trades improved >2 pts: " + ", ".join(f"{c} {a*100:+.0f}%→{b*100:+.0f}%" for c, a, b in saved))
