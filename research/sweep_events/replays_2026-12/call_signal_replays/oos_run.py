import sys, numpy as np, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
from replay import D, odte
import worst5_lib as W
from scipy.stats import spearmanr
big = next(s for s in D["strategies"] if s["key"] == "big7")
d = pd.read_parquet("odte_features.parquet")
ins = set(odte["ids"])
rows = []
for i in big["ids"]:
    if i in ins: continue
    t = D["trades"][i]; ts = t["signal"]["t"]
    mb, pc = W.mins(t["ticker"], t["session"])
    def spot_at(mm):
        x = mb[mb.m <= mm]; return x.c.iloc[-1] if len(x) else np.nan
    rth = mb[(mb.m >= 570) & (mb.m <= ts)]
    sp = spot_at(int(ts))
    rows.append(dict(id=i, ret=t["ret"], pre=(sp / spot_at(int(ts) - 30) - 1) * 100,
                     rpos=(sp - rth.l.min()) / (rth.h.max() - rth.l.min()) * 100 if len(rth) and rth.h.max() > rth.l.min() else np.nan,
                     session=t["session"]))
o = pd.DataFrame(rows).dropna(subset=["pre"])
def show(df, label, col="pre", ret="ret"):
    print(f"\n{label}: n={len(df)}, Spearman(stock move 30m before print, result) = {spearmanr(df[col], df[ret]).correlation:+.2f}")
    for th in (0.25, 0.5, 1.0):
        a, b = df[df[col] > th], df[df[col] <= th]
        print(f"  up > {th:4}% : n={len(a):3d} avg {a[ret].mean():+6.1f}% win {(a[ret]>0).mean()*100:3.0f}%  | rest n={len(b):3d} avg {b[ret].mean():+6.1f}% win {(b[ret]>0).mean()*100:3.0f}%")
show(d.rename(columns={"stk_30m_pre": "pre"}), "0-1 dte calls, 0.3σ (in-sample, where the cut was found)")
show(o, "other calls >= $1.5M <7 dte, 0.2σ exit (not used to find the cut)")
h1 = d.session < "2026-07-01"
for lab, m in (("H1", h1), ("H2", ~h1)):
    a, b = d[m & (d.stk_30m_pre > 0.5)], d[m & (d.stk_30m_pre <= 0.5)]
    print(f"  0-1 dte {lab}: up>0.5% n={len(a)} avg {a.ret.mean():+.1f}% | rest n={len(b)} avg {b.ret.mean():+.1f}%")
o.to_parquet("big7_oos.parquet")
