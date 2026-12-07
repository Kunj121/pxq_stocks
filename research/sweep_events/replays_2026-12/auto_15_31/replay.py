"""AUTO 15-31 dte, premium >= $1M: live entry mechanics, current exit rules and alternatives, plus multi-day marks."""
import sys, math, json, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import backtest_execution as bx
import paper_trader as T
from datetime import timedelta
pop = pd.read_pickle(sys.argv[1]); out = sys.argv[2]
NS = 10**9
def live_entry(r, path):
    pr = float(r["optionPrice"]); tp = bx.Path_.ns(r["ts"])
    t_last = bx.Path_.ns(pd.Timestamp(r["ts"]).replace(hour=15, minute=30, second=0, microsecond=0))
    t_now = tp + 40 * NS; t_stale = tp + 20 * 60 * NS; first = None
    while t_now <= min(t_stale, t_last):
        b, a = path.quote(t_now)
        if a <= 0 or b <= 0 or a < b: return {"skip": "no quote"}
        mid = (a + b) / 2; sp = (a - b) / mid; gap = mid / pr - 1
        if first is None: first = {"spread": sp, "gap": gap}
        if gap <= 0.03 and sp <= 0.04:
            if sp >= 0.02:
                j = bx._fill_limit(path, t_now, mid, 10 * 60 * NS, False)
                if j is None: return {**first, "skip": "mid limit unfilled"}
                return {**first, "t": int(path.t[j]), "fill": mid, "style": "mid", "spread_entry": sp}
            return {**first, "t": t_now, "fill": a, "style": "cross", "spread_entry": sp}
        i = path.next_index(t_now)
        if i >= path.n: break
        t_now = int(path.t[i])
    return {**(first or {}), "skip": "parked, never entered"}
def exit_rule(path, t_e, fill, target, band_unit, window_h, t_eod):
    i = path.next_index(t_e); t_w = t_e + int(window_h * 3600 * NS)
    while i < path.n and path.t[i] <= t_eod:
        b = path.bid[i]
        if b > 0:
            g = b / fill - 1
            if target is not None and g >= target: return g, "target", int(path.t[i])
            if band_unit is not None and path.t[i] >= t_w and g <= -band_unit * math.sqrt(max(0, (t_eod - path.t[i]) / 3.6e12)):
                return g, "band", int(path.t[i])
        i += 1
    b, _ = path.quote(t_eod)
    return (b / fill - 1 if b > 0 else -1.0), "eod", t_eod
rows = []
for _, r in pop.iterrows():
    p = bx.cache_path(r)
    if not p.is_file(): continue
    path = bx.Path_(pd.read_parquet(p), r)
    base = dict(session=r["session"], osi=r["osi"], ticker=r["ticker"], right=r["contractType"][0], dte=float(r["dte"]),
                premium=float(r["premium"]), size=float(r.get("size") or 0), print_px=float(r["optionPrice"]),
                ts=pd.Timestamp(r["ts"]).isoformat(), side=r["tradeSideCode"], ttype=r["tradeType"],
                iv=float(r["impliedVolatility"]) / (100 if float(r["impliedVolatility"]) > 3 else 1) if pd.notna(r.get("impliedVolatility")) else None,
                delta=abs(float(r["greeks.delta"])) if pd.notna(r.get("greeks.delta")) else None, spot=float(r["stockPrice"]),
                strike=float(r["strikePrice"]), expiry=str(r["expirationDate"])[:10])
    e = live_entry(r, path)
    if "skip" in e:
        rows.append({**base, "skip": e["skip"], "spread0": e.get("spread")}); continue
    fill, t_e = e["fill"], e["t"]
    sig = bx.sigma_1h(r, fill)
    t_eod = bx.Path_.ns(pd.Timestamp(r["ts"]).replace(hour=15, minute=50, second=0, microsecond=0))
    row = {**base, "spread0": e["spread"], "style": e["style"], "fill": fill, "t_entry": t_e, "sigma": sig,
           "entry_min": (pd.Timestamp(t_e, tz="UTC").tz_convert("America/New_York").hour * 60 + pd.Timestamp(t_e, tz="UTC").tz_convert("America/New_York").minute)}
    s3 = sig * math.sqrt(3) if sig else 0.03 * math.sqrt(3)
    s1 = sig if sig else 0.03
    rules = {"live": (0.2 * s3, 0.2 * s3, 3.0), "1h unit 0.2σ": (0.2 * s1, 0.2 * s1, 1.0),
             "0.3σ·√3": (0.3 * s3, 0.2 * s3, 3.0), "hold to 15:50": (None, None, 99)}
    for k, (tg, bu, w) in rules.items():
        g, how, t_x = exit_rule(path, t_e, fill, tg, bu, w, t_eod)
        row[f"r_{k}"] = g; row[f"how_{k}"] = how; row[f"min_{k}"] = (t_x - t_e) / 6e10
    for m in (15, 30, 60, 120):
        b, _ = path.quote(t_e + m * 60 * NS) if t_e + m * 60 * NS <= t_eod else path.quote(t_eod)
        row[f"bid_{m}m"] = b / fill - 1 if b > 0 else None
    # downsampled intraday bid path for the chart (minutes after entry, gain)
    k = (path.t >= t_e) & (path.t <= t_eod) & (path.bid > 0)
    tt, bb = (path.t[k] - t_e) / 6e10, path.bid[k] / fill - 1
    if len(tt) > 160:
        idx = np.unique(np.linspace(0, len(tt) - 1, 160).astype(int)); tt, bb = tt[idx], bb[idx]
    row["path"] = [[round(float(a), 1), round(float(b), 4)] for a, b in zip(tt, bb)]
    rows.append(row)
df = pd.DataFrame(rows)
df.to_pickle(out)
ok = df[df.skip.isna()] if "skip" in df else df
print(len(df), "prints;", len(ok), "entered;", df.skip.value_counts().to_dict() if "skip" in df else {})
for k in ("live", "1h unit 0.2σ", "0.3σ·√3", "hold to 15:50"):
    print(f"{k:16s} avg {ok[f'r_{k}'].mean()*100:+.2f}%  win {(ok[f'r_{k}']>0).mean()*100:.0f}%  " + str(ok[f'how_{k}'].value_counts().to_dict()))
