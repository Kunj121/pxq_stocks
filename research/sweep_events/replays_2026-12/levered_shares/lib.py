import sys, math, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import backtest_execution as bx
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
