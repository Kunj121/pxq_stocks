"""Do HMM regimes or the fed funds cycle help pick the sector with momentum?

Monthly panel of the sector SPDRs (dividend-adjusted closes), month-end signals, next
month's return measured against the equal-weight sector average. Hypotheses fixed before
looking:

  H1  12-1 (also 6m, 3m) momentum predicts next-month relative return.
  H2  the momentum spread (top 3 - bottom 3) is larger when SPY's HMM state is calm than
      when SPY is in, or just out of, stress (momentum crashes on rebounds).
  H3  a sector in its own stress state underperforms next month.
  H4  the momentum spread differs by fed funds regime (63-session DFF change).

Rotation: top 3 by 12-1, equal weight, monthly, COST per unit of one-way turnover.

    python research/sector_mom/momentum.py
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "sector_mom"
OUT = ROOT / "out" / "sector_mom"
COST = 0.0005
TOP = 3


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return x.mean() / x.std(ddof=1) * math.sqrt(len(x)) if len(x) > 2 else np.nan


def welch(a: pd.Series, b: pd.Series) -> tuple[float, float]:
    a, b = a.dropna(), b.dropna()
    d = a.mean() - b.mean()
    return d, d / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))


def fm_ic(p: pd.DataFrame, feat: str, out: str = "fwd_rel") -> tuple[float, float, int]:
    ic = p.groupby("date").apply(lambda g: g[feat].corr(g[out], method="spearman") if g[feat].notna().sum() >= 6 else np.nan).dropna()
    return ic.mean(), tstat(ic), len(ic)


def perf(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    yrs = len(r) / 12
    return {"CAGR %": 100 * (eq.iloc[-1] ** (1 / yrs) - 1), "vol %": 100 * r.std() * math.sqrt(12),
            "Sharpe": r.mean() / r.std() * math.sqrt(12), "MDD %": 100 * (eq / eq.cummax() - 1).min(),
            "months": len(r)}


def panel() -> pd.DataFrame:
    close = pd.read_parquet(DATA / "close_adj_1Day.parquet")
    m = close.groupby(close.index.to_period("M")).last()
    m.index = close.groupby(close.index.to_period("M")).apply(lambda g: g.index.max()).values
    m = m.iloc[:-1] if m.index[-1].month == pd.Timestamp.now().month else m  # drop the partial month
    secs = [s for s in m.columns if s != "SPY"]
    vol = np.log(close).diff().rolling(252).std().reindex(m.index) * math.sqrt(252)
    f = {
        "mom_12_1": m.shift(1) / m.shift(12) - 1, "mom_6": m / m.shift(6) - 1, "mom_3": m / m.shift(3) - 1,
        "mom_1": m / m.shift(1) - 1,
    }
    f["mom_12_1_va"] = f["mom_12_1"] / vol
    fwd = m.shift(-1) / m - 1
    rows = []
    for d in m.index:
        for s in secs:
            rows.append({"date": d, "sym": s, "fwd": fwd.loc[d, s], "spy_fwd": fwd.loc[d, "SPY"],
                         **{k: v.loc[d, s] for k, v in f.items()}})
    p = pd.DataFrame(rows)
    p["fwd_rel"] = p.fwd - p.groupby("date").fwd.transform("mean")
    st = pd.read_parquet(DATA / "hmm_states.parquet")
    p = p.merge(st.rename(columns={"state": "own"}), on=["sym", "date"], how="left")
    spy = st[st.sym == "SPY"].set_index("date")
    p["spy_state"] = p.date.map(spy.state)
    p["spy_regime"] = np.where(p.spy_state == "stress", "stress",
                               np.where(p.date.map(spy.recent_stress) == True, "post-stress", p.spy_state))  # noqa: E712
    dff = pd.read_csv(DATA / "dff.csv", parse_dates=["observation_date"]).set_index("observation_date").DFF.asfreq("D").ffill()
    chg = p.date.map(lambda d: dff[d] - dff[d - pd.Timedelta(days=91)])
    p["rate_regime"] = np.select([chg < -0.10, chg > 0.10], ["cutting", "hiking"], "hold")
    return p.dropna(subset=["fwd"])


def spread(p: pd.DataFrame, feat: str) -> pd.Series:
    def one(g):
        g = g.dropna(subset=[feat])
        if len(g) < 2 * TOP:
            return np.nan
        g = g.sort_values(feat)
        return g.fwd.tail(TOP).mean() - g.fwd.head(TOP).mean()
    return p.groupby("date").apply(one).dropna()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    p = panel()
    p.to_parquet(OUT / "panel.parquet", index=False)
    s = p.dropna(subset=["mom_12_1"])
    print(f"{s.date.nunique()} months {s.date.min():%Y-%m} -> {s.date.max():%Y-%m}, {s.sym.nunique()} sectors")

    print("\nH1  momentum vs next-month relative return (Fama-MacBeth rank IC; spread = top3 - bottom3, %/mo)")
    for feat in ("mom_12_1", "mom_12_1_va", "mom_6", "mom_3", "mom_1", "p_stress"):
        ic, t, n = fm_ic(s, feat)
        sp = spread(s, feat)
        print(f"  {feat:12s} IC {ic:+.3f} (t {t:+.2f}, {n} mo)   spread {100 * sp.mean():+.2f}%/mo (t {tstat(sp):+.2f})")
    h = sorted(s.date.unique()); mid = h[len(h) // 2]
    for lab, d in (("first half", s[s.date < mid]), ("second half", s[s.date >= mid])):
        sp = spread(d, "mom_12_1")
        print(f"  12-1 {lab} ({d.date.min():%Y-%m}..{d.date.max():%Y-%m}): spread {100 * sp.mean():+.2f}%/mo (t {tstat(sp):+.2f})")

    sp = spread(s, "mom_12_1").rename("spread").to_frame()
    sp = sp.join(s.groupby("date")[["spy_regime", "rate_regime"]].first())
    print("\nH2  12-1 spread by SPY's HMM regime at signal (%/mo)")
    print(sp.groupby("spy_regime").spread.agg(mean=lambda x: 100 * x.mean(), t=tstat, months="size").round(2).to_string())
    d, t = welch(sp[sp.spy_regime == "calm"].spread, sp[sp.spy_regime.isin(["stress", "post-stress"])].spread)
    print(f"  calm - (stress or post-stress): {100 * d:+.2f}%/mo (Welch t {t:+.2f})")

    print("\nH3  next-month relative return by the sector's own state (%/mo), and own stress while SPY is not")
    g = s.groupby("own").fwd_rel
    print(g.agg(mean=lambda x: 100 * x.mean(), n="size").round(2).to_string())
    own_only = s[(s.own == "stress") & (s.spy_state != "stress")]
    rest = s[~s.index.isin(own_only.index)]
    d, t = welch(own_only.groupby("date").fwd_rel.mean(), rest.groupby("date").fwd_rel.mean())
    print(f"  own stress (SPY not) n {len(own_only)} in {own_only.date.nunique()} months: {100 * own_only.fwd_rel.mean():+.2f}%/mo; vs rest month-level {100 * d:+.2f} (t {t:+.2f})")

    print("\nH4  12-1 spread by fed funds regime (%/mo)")
    print(sp.groupby("rate_regime").spread.agg(mean=lambda x: 100 * x.mean(), t=tstat, months="size").round(2).to_string())
    print("  exploratory: mean relative return by sector x rate regime (%/mo; 11 x 3 cells, ~1-2 clear by chance)")
    tab = s.pivot_table(index="sym", columns="rate_regime", values="fwd_rel", aggfunc="mean").mul(100)
    tt = s.groupby(["sym", "rate_regime"]).fwd_rel.apply(tstat).unstack()
    print(tab.round(2).astype(str).add(" (t ").add(tt.round(1).astype(str)).add(")").to_string())

    print("\nRotation: top 3 sectors by 12-1, equal weight, monthly, 5 bp per one-way turnover")
    w_prev, rets, gated, spy_r, ew = None, {}, {}, {}, {}
    for d, g in s.groupby("date"):
        g = g.dropna(subset=["mom_12_1"]).sort_values("mom_12_1", ascending=False)
        w = pd.Series(1 / TOP, index=g.sym.head(TOP))
        turn = 0.5 * (w.reindex(g.sym, fill_value=0) - (w_prev.reindex(g.sym, fill_value=0) if w_prev is not None else 0)).abs().sum()
        r = (g.set_index("sym").fwd.reindex(w.index) * w).sum() - COST * 2 * turn
        rets[d] = r
        all_ew = g.fwd.mean()
        gated[d] = r if g.spy_regime.iloc[0] in ("calm", "normal") else all_ew
        ew[d], spy_r[d] = all_ew, g.spy_fwd.iloc[0]
        w_prev = w
    res = pd.DataFrame({"top3 12-1": rets, "top3, EW when SPY stress/post-stress": gated,
                        "equal-weight 11": ew, "SPY": spy_r})
    print(pd.DataFrame({k: perf(v) for k, v in res.items()}).T.round(2).to_string())
    x = res["top3 12-1"] - res["equal-weight 11"]
    print(f"  top3 - EW: {100 * x.mean():+.2f}%/mo (t {tstat(x):+.2f}); gated - EW {100 * (res.iloc[:, 1] - res.iloc[:, 2]).mean():+.2f}%/mo (t {tstat(res.iloc[:, 1] - res.iloc[:, 2]):+.2f})")
    res.to_parquet(OUT / "rotation.parquet")
    last = p[p.date == p.date.max()] if False else pd.read_parquet(OUT / "panel.parquet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
