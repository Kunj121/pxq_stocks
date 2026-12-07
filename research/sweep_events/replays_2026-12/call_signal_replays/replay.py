import json, re, math, numpy as np, pandas as pd
ROOT = "/Users/kunjshah/Downloads/pxq_stocks/data/quantdata_trades"
h = open("orig.html").read()
D = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', h, re.S).group(1))
odte = next(s for s in D["strategies"] if s["key"] == "odte")
TAPE = {}
def tape(t):
    i = t["id"]
    if i not in TAPE:
        osi = i.split("|")[1]
        d = pd.read_parquet(f"{ROOT}/{t['session']}/{osi}.parquet")
        ts = d["ts"].dt.tz_convert("America/New_York")
        m = (ts.dt.hour * 60 + ts.dt.minute + ts.dt.second / 60 + ts.dt.microsecond / 6e7).to_numpy(float)
        TAPE[i] = (m, d["bidPrice"].to_numpy(float), d["askPrice"].to_numpy(float), d["optionPrice"].to_numpy(float))
    return TAPE[i]
def replay(t, z, zb=0.2):
    m, b, a, px = tape(t); fill = t["entry"]["px"]; u = t["sigma"] / 100
    k = (m > t["entry"]["t"]) & (m <= 950); m, b = m[k], b[k]
    tgt = fill * (1 + z * u)
    if not len(m): return dict(t=950.0, px=fill, how="eod", target=tgt)
    hl = np.maximum(0, (950 - m) / 60)
    hit = (b > 0) & (b >= tgt)
    stop = (m >= t["window"]) & (b > 0) & (b / fill - 1 <= -zb * u * np.sqrt(hl))
    it = int(hit.argmax()) if hit.any() else 10**9; ib = int(stop.argmax()) if stop.any() else 10**9
    if it < ib: return dict(t=float(m[it]), px=float(b[it]), how="target", target=tgt)
    if ib < 10**9: return dict(t=float(m[ib]), px=float(b[ib]), how="band", target=tgt)
    good = np.where(b > 0)[0]
    return dict(t=950.0, px=float(b[good[-1]]) if len(good) else fill, how="eod", target=tgt)
if __name__ == "__main__":
    bad = 0
    for i in odte["ids"]:
        t = D["trades"][i]; r = replay(t, 0.2); ret = (r["px"] / t["entry"]["px"] - 1) * 100
        if r["how"] != t["exit"]["how"] or abs(ret - t["ret"]) > 0.05:
            bad += 1; print("MISMATCH", i, r["how"], t["exit"]["how"], round(ret, 2), t["ret"], round(r["t"], 3), t["exit"]["t"])
    print("checked", len(odte["ids"]), "mismatches", bad)
