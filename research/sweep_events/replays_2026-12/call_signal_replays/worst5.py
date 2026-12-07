import sys, json, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import paper_trader as PT
from replay import D, odte, tape, replay
ET = "America/New_York"
api = PT.Alpaca()
earn = pd.read_parquet("/Users/kunjshah/Downloads/pxq_stocks/data/earnings_dates.parquet")
earn["date"] = pd.to_datetime(earn["date"])
cache = {}
def mins(tk, s):
    if (tk, s) not in cache:
        out = api.get("/v2/stocks/bars", base=PT.DATA_BASE, symbols=tk, timeframe="1Min", start=f"{s}T08:00:00Z",
                      end=f"{s}T21:00:00Z", feed="sip", adjustment="raw", limit=10000) or {}
        df = pd.DataFrame(out.get("bars", {}).get(tk, []))
        if len(df):
            df["t"] = pd.to_datetime(df["t"]).dt.tz_convert(ET); df["m"] = df.t.dt.hour * 60 + df.t.dt.minute
        day = api.get("/v2/stocks/bars", base=PT.DATA_BASE, symbols=tk, timeframe="1Day",
                      start=(pd.Timestamp(s) - pd.Timedelta(days=10)).strftime("%Y-%m-%d"), end=s, feed="sip", adjustment="raw") or {}
        db = [b for b in day.get("bars", {}).get(tk, []) if b["t"][:10] < s]
        cache[(tk, s)] = (df, db[-1]["c"] if db else np.nan)
    return cache[(tk, s)]
rows = []
seen = {}
ids = sorted(odte["ids"], key=lambda i: (D["trades"][i]["session"], D["trades"][i]["signal"]["t"]))
for i in ids:
    t = D["trades"][i]; tk, s = t["ticker"], t["session"]; ts = t["signal"]["t"]
    r = replay(t, 0.3); ret = r["px"] / t["entry"]["px"] - 1
    strike = float(t["contract"].split()[1][:-1])
    m, b, a, px = tape(t)
    pre = px[(m <= ts - 30)]; opt30 = t["signal"]["px"] / pre[-1] - 1 if len(pre) else np.nan
    pre10 = px[(m <= ts - 10)]; opt10 = t["signal"]["px"] / pre10[-1] - 1 if len(pre10) else np.nan
    mb, pc = mins(tk, s)
    def spot_at(mm):
        x = mb[mb.m <= mm]; return x.c.iloc[-1] if len(x) else np.nan
    rth = mb[(mb.m >= 570) & (mb.m <= ts)]
    sp = spot_at(int(ts)); hod = rth.h.max() if len(rth) else np.nan; lod = rth.l.min() if len(rth) else np.nan
    e0 = t["entry"]["t"]
    st30 = spot_at(int(e0 + 30)) / spot_at(int(e0)) - 1
    st60 = spot_at(int(min(e0 + 60, 949))) / spot_at(int(e0)) - 1
    ne = earn[(earn.symbol == tk) & ((earn.date - pd.Timestamp(s)).dt.days.abs() <= 3)]
    key = (tk, s); seen[key] = seen.get(key, 0) + 1
    rows.append(dict(trade=t["contract"], session=s, ret=ret * 100, how=r["how"], dte=t["dte"], tod=f"{int(ts//60)}:{int(ts%60):02d}", todm=ts,
        prem_m=t["premium"] / 1e6, size=t["size"], side=t["side"], iv=t["iv"] * 100, sig1h=t["sigma"],
        spread=(t["signal"]["ask"] - t["signal"]["bid"]) / ((t["signal"]["ask"] + t["signal"]["bid"]) / 2) * 100,
        otm=(strike / t["spot"] - 1) * 100, opt_run30=opt30 * 100, opt_run10=opt10 * 100,
        day=(t["spot"] / pc - 1) * 100, vs_hod=(sp / hod - 1) * 100, range_pos=(sp - lod) / (hod - lod) * 100 if hod > lod else np.nan,
        stk_30m_pre=(sp / spot_at(int(ts) - 30) - 1) * 100,
        stk_30m_after=st30 * 100, stk_60m_after=st60 * 100, spy_hold_bp=t["spy"],
        gap=(t["entry"]["px"] / t["signal"]["px"] - 1) * 100, waited=t["entry"]["waited_s"],
        earnings=",".join(f"{d:%m-%d} {tm}" for d, tm in zip(ne.date, ne.timing)) or "", nth_today=seen[key]))
df = pd.DataFrame(rows).sort_values("ret")
df.to_parquet("odte_features.parquet")
pd.set_option("display.width", 300); pd.set_option("display.max_columns", 40)
cols = ["trade", "session", "ret", "how", "dte", "tod", "prem_m", "side", "iv", "sig1h", "spread", "otm", "opt_run30", "day", "vs_hod", "range_pos", "stk_30m_pre", "stk_30m_after", "spy_hold_bp", "gap", "earnings", "nth_today"]
print(df[cols].head(8).to_string(index=False, float_format=lambda v: f"{v:.1f}"))
w = df.head(5); rest = df.iloc[5:]; win = df[df.ret > 0]
num = ["dte", "todm", "prem_m", "size", "iv", "sig1h", "spread", "otm", "opt_run30", "opt_run10", "day", "vs_hod", "range_pos", "stk_30m_pre", "stk_30m_after", "stk_60m_after", "spy_hold_bp", "gap", "nth_today"]
cmp = pd.DataFrame({"worst 5 (median)": w[num].median(), "other 29": rest[num].median(), "24 winners": win[num].median(),
                    "rank of worst-5 median among all 34 (pct)": [ (df[c] <= w[c].median()).mean() * 100 for c in num]})
print("\n", cmp.round(2).to_string())
print("\nearnings within 3 days:", (df.earnings != "").sum(), "trades;", "worst5:", (w.earnings != "").sum())
print("ABOVE_ASK share: worst5", (w.side == "ABOVE_ASK").mean(), "all", (df.side == "ABOVE_ASK").mean())
print("MU share: worst5", w.trade.str.startswith("MU").mean(), "all", df.trade.str.startswith("MU").mean())
