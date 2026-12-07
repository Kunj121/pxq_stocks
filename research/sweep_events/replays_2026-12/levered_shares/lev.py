"""AUTO 0-2 dte prints >= $1M, calls and puts: the option as the trader runs it vs the stock (long for calls, short for
puts) on the same signal, entered 40 s after the print, with the option's exit rule translated into stock moves:
0.2 x the stock's expected one-hour move (IV x sqrt(1h)) is the same trigger as 0.2 x the option's."""
import sys, math, numpy as np, pandas as pd
from lib import bx, live_entry, exit_rule, NS
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as T
api = T.Alpaca(); ET = "America/New_York"
pop = pd.read_pickle("pop02.pkl"); pop = pop[pop.cached]
COST = 0.0002                                    # shares: 2 bp round trip (half-spread + fees), taken off every stock trade
mins = {}
for s, g in pop.groupby("session"):
    syms, tok, out = sorted(set(g.ticker)), None, {}
    while True:
        kw = dict(symbols=",".join(syms), timeframe="1Min", start=f"{s}T13:00:00Z", end=f"{s}T21:05:00Z", feed="sip", adjustment="raw", limit=10000)
        if tok: kw["page_token"] = tok
        o = api.get("/v2/stocks/bars", base=T.DATA_BASE, **kw) or {}
        for k, v in (o.get("bars") or {}).items(): out.setdefault(k, []).extend(v)
        tok = o.get("next_page_token")
        if not tok: break
    for k, v in out.items():
        df = pd.DataFrame(v); df["t"] = pd.to_datetime(df.t).dt.tz_convert(ET); df["m"] = df.t.dt.hour * 60 + df.t.dt.minute
        mins[(k, s)] = df[["m", "o", "c"]].reset_index(drop=True)
def stock_exit(b, i0, entry, sign, unit, zt, band_on, t_eod=950):
    """Walk 1-min closes from bar i0: target zt x unit, band (0.2 x unit x sqrt(hours left)) after 60 min, out at 15:50."""
    for i in range(i0, len(b)):
        m, c = b.m[i], b.c[i]
        if m >= t_eod: return sign * (c / entry - 1), "eod", m
        g = sign * (c / entry - 1)
        if zt is not None and g >= zt * unit: return g, "target", m
        if band_on and m - b.m[i0] >= 60 and g <= -0.2 * unit * math.sqrt(max(0, (t_eod - m) / 60)): return g, "band", m
    return sign * (b.c.iloc[-1] / entry - 1), "eod", b.m.iloc[-1]
rows = []
for r in pop.to_dict("records"):
    t, s = r["ticker"], r["session"]; sign = 1 if r["contractType"] == "CALL" else -1
    path = bx.Path_(pd.read_parquet(bx.cache_path(r)), r)
    e = live_entry(r, path)
    row = {"session": s, "ticker": t, "side": r["contractType"][0], "dte": r["dte"], "premium": r["premium"]}
    iv = float(r["impliedVolatility"]); iv = iv / 100 if iv > 3 else iv
    # option leg, as the trader runs it now: 0-1 dte calls 0.3 sigma, everything else here 0.2; band 0.2 after 1 h
    if "skip" not in e:
        sig = bx.sigma_1h(r, e["fill"]) or 0.03
        zt = 0.3 if (sign == 1 and r["dte"] < 2) else 0.2
        t_eod = bx.Path_.ns(pd.Timestamp(r["ts"]).replace(hour=15, minute=50, second=0, microsecond=0))
        g, how, _ = exit_rule(path, e["t"], e["fill"], zt * sig, 0.2 * sig, 1.0, t_eod)
        row.update(opt=g, opt_how=how)
    b = mins.get((t, s))
    ts = pd.Timestamp(r["ts"]).tz_convert(ET); m_entry = ts.hour * 60 + ts.minute + (ts.second + 40) / 60
    if b is not None and len(b):
        i0 = int(np.searchsorted(b.m.values, math.ceil(m_entry)))
        if i0 < len(b) and b.m[i0] < 950:
            entry = float(b.o[i0]); unit = iv * math.sqrt(60 / (252 * 390))
            row["unit"] = unit
            for k, zt, band in (("mirror", 0.2, True), ("t03", 0.3, True), ("t05", 0.5, True), ("t1", 1.0, True), ("close", None, False)):
                g, how, m = stock_exit(b, i0, entry, sign, unit, zt, band)
                row[f"stk_{k}"] = g - COST; row[f"stk_{k}_how"] = how; row[f"stk_{k}_min"] = m - b.m[i0]
    rows.append(row)
df = pd.DataFrame(rows); df.to_pickle("lev.pkl")
def clt(x, g):
    x = pd.Series(np.asarray(x, float)); g = pd.Series(np.asarray(g)); ok = x.notna(); x, g = x[ok], g[ok]
    mu = x.mean(); c = (x - mu).groupby(g.values).sum(); se = np.sqrt((c ** 2).sum()) / len(x); return mu / se if se else np.nan
for side in ("C", "P", "all"):
    d = df if side == "all" else df[df.side == side]
    print(f"\n=== {'Calls' if side=='C' else 'Puts' if side=='P' else 'Both'}: {len(d)} prints; option entered {d.opt.notna().sum()}, stock {d.stk_mirror.notna().sum()} ===")
    print(f"  option, as run        avg {d.opt.mean()*100:+6.2f}%  t {clt(d.opt, d.session):+.2f}  win {(d.opt>0).mean()*100:3.0f}%")
    for k, lab in (("mirror", "stock, same trigger 0.2σ"), ("t03", "stock, 0.3σ target"), ("t05", "stock, 0.5σ target"), ("t1", "stock, 1σ target"), ("close", "stock, hold to 15:50")):
        x = d[f"stk_{k}"]
        print(f"  {lab:22s} avg {x.mean()*1e4:+6.1f} bp t {clt(x, d.session):+.2f}  win {(x>0).mean()*100:3.0f}%  median hold {d[f'stk_{k}_min'].median():.0f} min")
    print(f"  stock's 1h sigma: median {d.unit.median()*1e4:.0f} bp -> 0.2σ target = {0.2*d.unit.median()*1e4:.0f} bp")
