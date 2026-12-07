import json, re, math, numpy as np
h = open("orig.html").read()
m = re.search(r'<script type="application/json" id="data">(.*?)</script>', h, re.S)
D = json.loads(m.group(1))
def band_at(t, tm):
    b = t["band"]
    if not b or tm < b[0][0]: return None
    # band = fill*(1 - u*sqrt(hl)); recover from formula: u = 0.2*sigma/100, hl=(950-tm)/60
    u = 0.2 * t["sigma"] / 100
    return t["entry"]["px"] * (1 - u * math.sqrt(max(0, (950 - tm) / 60)))
def replay(t, z):
    e = t["entry"]["px"]; tgt = e * (1 + z * t["sigma"] / 100)
    last = None
    for p in t["path"]:
        tm, bid = p[0], p[1]
        if tm <= t["entry"]["t"]: continue
        if tm > 950: break
        last = p
        if bid > 0 and bid >= tgt: return tm, bid, "target", tgt
        if tm >= t["window"] and bid > 0 and bid <= band_at(t, tm): return tm, bid, "band", tgt
    return (950, last[1] if last else e, "eod", tgt)
odte = next(s for s in D["strategies"] if s["key"] == "odte")
bad = 0
for i in odte["ids"]:
    t = D["trades"][i]; tm, b, how, tgt = replay(t, 0.2); r = (b / t["entry"]["px"] - 1) * 100
    if how != t["exit"]["how"] or abs(r - t["ret"]) > 0.05 or abs(tgt - t["target"]) > 0.002:
        bad += 1; print("MISMATCH", i, how, t["exit"]["how"], round(r, 2), t["ret"], round(tgt, 3), t["target"], tm, t["exit"]["t"])
print("checked", len(odte["ids"]), "mismatches", bad)
