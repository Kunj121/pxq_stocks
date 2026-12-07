"""Markov-switching (2-state, zero-mean variance HMM) regimes per sector, walk-forward,
read against the monthly vol premium in out/sector_cc/cycles.parquet.

At every monthly entry close each sector's HMM is refit on its own daily log returns up to
that close (warm-started from the previous month), so every label is causal. Fixed before
looking:

  H1  vrp_hmm = log(entry ATM IV / HMM mixture vol over the hold) ranks sectors by premium.
  H2  "post-stress calm": filtered P(stress) < 0.5 at entry but > 0.5 on some session of the
      previous 21 -- the tape has calmed, the options may not have -- is where selling pays.

State at entry, own x SPY: calm, post-stress calm, own stress (sector stress / SPY calm),
shared stress.

    python research/sector_cc/hmm_regime.py                          # 2 states, returns from 2020
    python research/sector_cc/hmm_regime.py --states 3 --start 2022-01-01

With 3 states (calm / normal / stress, ordered by variance) "stress" is the top state only.
hmm_core's random init is 2-state, so N-state fits start from init_n here and run
hmm_core.baum_welch, which is N-agnostic.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.regime_detection import hmm_core as H  # noqa: E402
from research.sector_cc.analyze import fama_macbeth  # noqa: E402

DATA = ROOT / "data" / "sector_cc"
OUT = ROOT / "out" / "sector_cc"
LOOKBACK = 21
NAMES = {2: ["calm", "stress"], 3: ["calm", "normal", "stress"]}


def init_n(r: np.ndarray, n: int, rng: np.random.Generator):
    var0 = np.sort(r.var() * np.exp(rng.uniform(-1.8, 1.8, size=n)))
    stay = rng.uniform(0.85, 0.995, size=n)
    A0 = np.full((n, n), 0.0)
    for i in range(n):
        A0[i] = (1 - stay[i]) / (n - 1)
        A0[i, i] = stay[i]
    return rng.dirichlet(np.ones(n)), A0, var0


def fit_n(r, n, restarts, rng, warm=None, max_iter=300):
    inits = ([warm] if warm is not None else []) + [init_n(r, n, rng) for _ in range(restarts)]
    best = None
    for pi0, A0, var0 in inits:
        out = H.baum_welch(r, pi0, A0, var0, max_iter=max_iter)
        if np.all(np.isfinite(out[2])) and out[2].min() > 0 and (best is None or out[3] > best[3]):
            best = out
    pi, A, var, ll = best
    o = np.argsort(var)
    return pi[o], A[np.ix_(o, o)], var[o], ll


def bic(ll: float, n: int, T: int) -> float:
    k = n + n * (n - 1) + (n - 1)
    return -2 * ll + k * math.log(T)


def fit_states(ret: pd.DataFrame, entries: list[pd.Timestamp], cycles: pd.DataFrame, n: int = 2) -> pd.DataFrame:
    rng = np.random.default_rng(H.SEED)
    rows = []
    for sym in ret.columns:
        r_all = ret[sym].dropna()
        warm = None
        for entry in entries:
            r = r_all[r_all.index <= entry].to_numpy()
            pi, A, var, ll = fit_n(r, n, restarts=3 if warm else 8, rng=rng, warm=warm)
            warm = (pi, A, var)
            alpha, _, _ = H.forward(H.emission(r, var), pi, A)
            p = alpha[:, -1]
            c = cycles[(cycles.sym == sym) & (cycles.entry == entry)]
            row = {"sym": sym, "entry": entry, "p_stress": p[-1], "own": NAMES[n][int(alpha[-1].argmax())],
                   "bic": bic(ll, n, len(r)), "bic_1": bic(-0.5 * len(r) * (math.log(2 * math.pi * r.var()) + 1), 1, len(r)),
                   "mid_vol": math.sqrt(var[1] * H.YEAR) if n > 2 else np.nan,
                   "recent_stress": bool((p[-LOOKBACK - 1:-1] > 0.5).any()),
                   "calm_vol": math.sqrt(var[0] * H.YEAR), "stress_vol": math.sqrt(var[-1] * H.YEAR),
                   "stay_stress": A[-1, -1]}
            if len(c):
                h = int(((ret.index > entry) & (ret.index <= c.expiry.iloc[0])).sum())
                _, v = H.horizon_variance(alpha[-1], A, var, max(h, 1))
                row["hmm_vol"] = math.sqrt(v * H.YEAR)
            rows.append(row)
        print(f"{sym} fitted {len(entries)} months", flush=True)
    return pd.DataFrame(rows)


def label(df: pd.DataFrame) -> pd.DataFrame:
    spy = df[df.sym == "SPY"].set_index("entry").p_stress.rename("spy_p")
    df = df.join(spy, on="entry")
    own = df.own == "stress"
    df["state"] = np.select(
        [own & (df.spy_p > 0.5), own, df.recent_stress],
        ["shared stress", "own stress", "post-stress " + df.own], df.own)
    return df


def report(df: pd.DataFrame) -> None:
    sec = df[df.sym != "SPY"].copy()
    sec["vrp_hmm"] = np.log(sec.iv / sec.hmm_vol)
    print(f"{len(sec)} sector-cycles, {sec.entry.nunique()} months")
    print("\nState at entry (all sectors pooled; option P&L % of spot, rv_iv = log realised/implied)")
    g = sec.groupby("state")
    t = g[["straddle", "call_1sd", "stock"]].mean().mul(100)
    t["rv_iv"] = g.rv_iv.mean()
    t["iv"] = g.iv.mean()
    t["hmm_vol"] = g.hmm_vol.mean()
    t["n"] = g.straddle.count()
    t["months"] = g.entry.nunique()
    t["straddle_win"] = g.straddle.apply(lambda x: (x > 0).mean())
    print(t.round(3).to_string())
    a, b = sec[sec.state.str.startswith("post-stress")], sec[sec.state.isin(["calm", "normal"])]
    for col in ("rv_iv", "straddle"):
        # month-clustered: average within month first, then compare
        ma, mb = a.groupby("entry")[col].mean(), b.groupby("entry")[col].mean()
        both = pd.concat([ma, mb], axis=1, keys=["a", "b"]).dropna()
        d = both.a - both.b
        print(f"  H2 post-stress - not-stress, {col}: {d.mean():+.4f} (paired by month, t {d.mean() / d.std(ddof=1) * math.sqrt(len(d)):+.2f}, {len(d)} months)")

    print("\nH1 cross-sectional rank IC by month (Fama-MacBeth)")
    for f in ("vrp_hmm", "p_stress", "vrp_fc"):
        if f not in sec:
            continue
        s = "  ".join(f"{o} IC {fama_macbeth(sec, f, o)[0]:+.3f} t {fama_macbeth(sec, f, o)[1]:+.2f}"
                      for o in ("rv_iv", "straddle", "call_1sd"))
        print(f"  {f:9s} {s}")
    h = sorted(sec.entry.unique()); mid = h[len(h) // 2]
    for lab, d in (("first half", sec[sec.entry < mid]), ("second half", sec[sec.entry >= mid])):
        print(f"  {lab}: vrp_hmm vs straddle IC {fama_macbeth(d, 'vrp_hmm', 'straddle')[0]:+.3f} "
              f"(t {fama_macbeth(d, 'vrp_hmm', 'straddle')[1]:+.2f}), vs rv_iv {fama_macbeth(d, 'vrp_hmm', 'rv_iv')[0]:+.3f}")

    print("\nRotation, short ATM straddle (delta-neutral), equal weight, summed % of spot over the months")
    rows = {}
    for name, sel in {
        "top3 vrp_hmm": sec.sort_values("vrp_hmm", ascending=False).groupby("entry").head(3),
        "bottom3 vrp_hmm": sec.sort_values("vrp_hmm").groupby("entry").head(3),
        "calm state only": sec[sec.own == "calm"],
        "not in stress": sec[sec.own != "stress"],
        "post-stress only": sec[sec.state.str.startswith("post-stress")],
        "skip shared stress": sec[sec.state != "shared stress"],
        "all 11": sec,
    }.items():
        m = sel.groupby("entry").straddle.mean()
        rows[name] = {"months traded": len(m), "sum %": 100 * m.sum(), "mean %/mo": 100 * m.mean(),
                      "t": m.mean() / m.std(ddof=1) * math.sqrt(len(m)), "worst mo %": 100 * m.min()}
    print(pd.DataFrame(rows).T.round(2).to_string())
    print("\nCurrent state, last fitted entry", sec.entry.max().date())
    now = df[df.entry == df.entry.max()].sort_values("p_stress", ascending=False)
    print(now[["sym", "p_stress", "recent_stress", "state", "calm_vol", "mid_vol", "stress_vol"]].round(3).to_string(index=False))
    print("\nFull-sample fit, per sector (last refit)")
    last = df[df.entry == df.entry.max()].assign(bic_gain_vs_1=lambda d: d.bic_1 - d.bic)
    print(last[["sym", "calm_vol", "mid_vol", "stress_vol", "stay_stress", "bic", "bic_gain_vs_1"]].round(3).to_string(index=False))
    print("own state share across month-ends:", pd.crosstab(df.sym, df.own, normalize="index").round(2).to_dict("index"))


def main() -> int:
    n = int(sys.argv[sys.argv.index("--states") + 1]) if "--states" in sys.argv else 2
    start = sys.argv[sys.argv.index("--start") + 1] if "--start" in sys.argv else None
    tag = "" if n == 2 and not start else f"_{n}s" + (f"_{start[:4]}" if start else "")
    cycles = pd.read_parquet(OUT / "cycles.parquet")
    states_path = OUT / f"hmm_states{tag}.parquet"
    if "--refit" in sys.argv or not states_path.exists():
        adj = pd.read_parquet(DATA / "stock_adj_1Day.parquet").pivot(index="date", columns="sym", values="close")
        ret = np.log(adj).diff().iloc[1:]
        if start:
            ret = ret[ret.index >= start]
        entries = sorted(cycles.entry.unique())
        # also label the most recent close so the current state is visible
        fit_states(ret, entries + [ret.index.max()], cycles, n).to_parquet(states_path, index=False)
    st = label(pd.read_parquet(states_path))
    df = st.merge(cycles, on=["sym", "entry"], how="left")
    df.to_parquet(OUT / f"cycles_hmm{tag}.parquet", index=False)
    report(df[df.iv.notna() | (df.entry == df.entry.max())])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
