"""AUTO 8-14 dte (dte > 7, <= 14), premium >= $1M: the live entry, then exit variants on the same entries."""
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
pop = bx.population(None, None)
pop["dte"] = pd.to_numeric(pop["dte"], errors="coerce")
pop = pop[(pop.dte > 7) & (pop.dte <= 14)]
R3 = math.sqrt(3)
V = {  # name: (target z, target unit hours, band z, band unit hours, band starts after h); unit h scales sigma by sqrt(h)
    "current: 0.2σ·√3, band after 3h": (0.2, 3, 0.2, 3, 3),
    "0.3σ·√3, band after 3h": (0.3, 3, 0.2, 3, 3),
    "0.2σ·√3, band after 1h": (0.2, 3, 0.2, 3, 1),
    "0.3σ·√3, band after 1h": (0.3, 3, 0.2, 3, 1),
    "0.3σ (1h unit), band after 3h": (0.3, 1, 0.2, 3, 3),
    "0.2σ·√3, no band": (0.2, 3, None, 3, 99),
    "0.3σ·√3, no band": (0.3, 3, None, 3, 99),
    "short-dated rule: 0.2σ, band after 1h": (0.2, 1, 0.2, 1, 1),
}
rows = []
for _, r in pop.iterrows():
    p = bx.cache_path(r)
    if not p.is_file(): continue
    path = bx.Path_(pd.read_parquet(p), r)
    e = live_entry(r, path)
    if "skip" in e: continue
    sig = bx.sigma_1h(r, e["fill"]) or 0.03
    t_eod = bx.Path_.ns(pd.Timestamp(r["ts"]).replace(hour=15, minute=50, second=0, microsecond=0))
    row = {"session": r["session"], "ticker": r["ticker"], "side": r["contractType"][0], "dte": r["dte"], "premium": r["premium"]}
    for k, (zt, ut, zb, ub, w) in V.items():
        g, how, _ = exit_rule(path, e["t"], e["fill"], zt * sig * math.sqrt(ut), None if zb is None else zb * sig * math.sqrt(ub), w, t_eod)
        row[k] = g; row["how:" + k] = how
    rows.append(row)
df = pd.DataFrame(rows); df.to_pickle("dte814.pkl")
def clt(x, g):
    x = pd.Series(np.asarray(x, float)); g = pd.Series(np.asarray(g)); mu = x.mean()
    c = (x - mu).groupby(g.values).sum(); se = np.sqrt((c ** 2).sum()) / len(x); return mu / se if se else np.nan
base = "current: 0.2σ·√3, band after 3h"
for side in ("C", "P", "all"):
    d = df if side == "all" else df[df.side == side]
    yr = np.where(d.session < "2026", "2025", "2026")
    print(f"\n=== {'Calls' if side == 'C' else 'Puts' if side == 'P' else 'Calls + puts'}: {len(d)} entered ({(yr=='2025').sum()} in Dec24-2025, {(yr=='2026').sum()} in 2026) ===")
    out = []
    for k in V:
        diff = d[k] - d[base]
        hw = d["how:" + k].value_counts()
        out.append({"exit": k, "avg %": d[k].mean() * 100, "t": clt(d[k], d.session), "vs current": diff.mean() * 100,
                    "t vs current": clt(diff, d.session) if diff.abs().sum() > 0 else 0, "win %": (d[k] > 0).mean() * 100,
                    "2025": d[k][yr == "2025"].mean() * 100, "2026": d[k][yr == "2026"].mean() * 100,
                    "target/band/15:50": f"{hw.get('target',0)}/{hw.get('band',0)}/{hw.get('eod',0)}"})
    print(pd.DataFrame(out).to_string(index=False, float_format=lambda v: f"{v:+.2f}"))
