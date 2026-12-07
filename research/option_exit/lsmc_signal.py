"""Longstaff-Schwartz exit policy fitted on the sweep signal's own realised paths.

This is the model for "my signal gives me entries; optimise the exits". The paths are not
simulated — they are the 1,108 real post-signal option paths in the trade log (Black-Scholes
marks at the entry IV along the real 15-minute underlying bars, settling at real intrinsic).
At every session close, working backwards from expiry, the value each trade eventually
realised is regressed on its state (return since entry, time, drawdown from peak), the fit
is the continuation value, and the policy sells where the proceeds now exceed it.

Everything is evaluated through `stopping.evaluate`, so costs (2% half-spread on any early
exit, nothing at expiry), the decision grid, and the ticker-clustered confidence intervals
are identical to the earlier arms. The honest test is leave-one-expiry-cycle-out: fit on
eleven cycles, score on the twelfth, twelve times.

    python research/option_exit/lsmc_signal.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "sweep_events"))
import stopping as ST  # noqa: E402

DATA = HERE.parents[1] / "data" / "option_exit"
COST = 0.02          # half-spread on an early exit, as in stopping.md
MIN_N = 40           # fewest trades at a step before we trust a regression there
RIDGE = 1e-4

COLS = ["ret", "tau", "tau_frac", "sig_sqrt_tau", "sess", "runmax", "spot_ret"]
I = {c: k for k, c in enumerate(COLS)}


def basis(ret, sig_sqrt_tau, drawdown):
    """Return since entry (cubic), vol-scaled time left, drawdown from the running peak.
    Log-moneyness is deliberately absent: on this ATM book it is the option return to
    three decimals (stopping.py, `state_matrix`)."""
    return np.column_stack([np.ones_like(ret), ret, ret**2, ret**3, sig_sqrt_tau, drawdown, ret * sig_sqrt_tau])


def basis_rows(Xm):
    return basis(Xm[:, I["ret"]], Xm[:, I["sig_sqrt_tau"]], Xm[:, I["runmax"]] - Xm[:, I["ret"]])


def fit_lsmc(prep, paths, idx, cost=COST):
    """Backward induction aligned on decision bars remaining (m = 1 is the last close).

    Returns one beta per m, plus the mean tau at each m, which is how the forward policy
    finds its step from a state it sees live."""
    V = {i: paths[i]["settle"] / paths[i]["entry"] - 1.0 for i in idx}
    M = max(len(prep[i][0]) for i in idx)
    betas, tau_at = {}, {}
    for m in range(1, M + 1):
        ids = [i for i in idx if len(prep[i][0]) >= m]
        if len(ids) < MIN_N:
            continue
        rows = np.array([prep[i][1][len(prep[i][0]) - m] for i in ids])
        X = basis_rows(rows)
        y = np.array([V[i] for i in ids])
        beta = np.linalg.solve(X.T @ X + RIDGE * np.eye(X.shape[1]), X.T @ y)
        C = X @ beta
        imm = (1.0 + rows[:, I["ret"]]) * (1.0 - cost) - 1.0
        sell = imm > C
        for i, s, v in zip(ids, sell, imm):
            if s:
                V[i] = v
        betas[m], tau_at[m] = beta, float(rows[:, I["tau"]].mean())
    return betas, tau_at


def lsmc_policy(betas, tau_at, cost=COST):
    """Policy factory for `stopping.evaluate`: pick the step whose mean tau is nearest."""
    ms = sorted(betas)
    taus = np.array([tau_at[m] for m in ms])

    def make():
        def step(s, k):
            m = ms[int(np.argmin(np.abs(taus - s["tau"])))]
            C = (basis(np.array([s["ret"]]), np.array([s["sig_sqrt_tau"]]),
                       np.array([s["runmax"] - s["ret"]])) @ betas[m])[0]
            return (1.0 + s["ret"]) * (1.0 - cost) - 1.0 > C
        return step
    return make


def boundary_table(betas, tau_at, prep, idx, cost=COST):
    """Where the fitted rule sells, by sessions to expiry, with drawdown at zero (at the peak)."""
    rows = []
    rets = np.linspace(-0.95, 3.0, 792)
    for m in sorted(betas):
        ids = [i for i in idx if len(prep[i][0]) >= m]
        sst = np.mean([prep[i][1][len(prep[i][0]) - m, I["sig_sqrt_tau"]] for i in ids])
        C = basis(rets, np.full_like(rets, sst), np.zeros_like(rets)) @ betas[m]
        sell = (1 + rets) * (1 - cost) - 1 > C
        tp = rets[sell & (rets > 0)].min() if (sell & (rets > 0)).any() else np.nan
        sl = rets[sell & (rets < 0)].max() if (sell & (rets < 0)).any() else np.nan
        rows.append(dict(sessions_left=m, n=len(ids), take_profit=tp, stop_loss=sl, frac_sell=sell.mean()))
    return pd.DataFrame(rows)


def loo_lsmc(prep, paths, trades, bars, idx, grid="daily", cost=COST):
    """Fit on every cycle but one, score the held-out one. The test that matters."""
    exp = trades.loc[idx, "expiry"].astype(str)
    rows = []
    for c in ST.cycles(trades, {i: None for i in idx}):
        tr = [i for i in idx if exp[i] != c]
        te = [i for i in idx if exp[i] == c]
        if len(te) < 10:
            continue
        b, t = fit_lsmc(prep, paths, tr, cost)
        pte = {i: prep[i] for i in te}
        r_pol = ST.evaluate(paths, trades, bars, te, lsmc_policy(b, t, cost), grid, cost, pte)
        r_hold = ST.evaluate(paths, trades, bars, te, ST.hold(), grid, cost, pte)
        r_tp30 = ST.evaluate(paths, trades, bars, te, ST.flat(tp=30), grid, cost, pte)
        ins = ST.evaluate(paths, trades, bars, tr, lsmc_policy(b, t, cost), grid, cost, {i: prep[i] for i in tr})
        ins_hold = ST.evaluate(paths, trades, bars, tr, ST.hold(), grid, cost, {i: prep[i] for i in tr})
        rows.append(dict(held_out=c, n_test=len(te), in_sample_vs_hold=ins.ret.mean() - ins_hold.ret.mean(),
                         oos_lsmc=r_pol.ret.mean(), oos_hold=r_hold.ret.mean(), oos_tp30=r_tp30.ret.mean(),
                         lsmc_vs_hold=r_pol.ret.mean() - r_hold.ret.mean(),
                         lsmc_vs_tp30=r_pol.ret.mean() - r_tp30.ret.mean(),
                         p_early=(r_pol.reason == "policy").mean()))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    trades, bars, paths = ST.load()
    idx = sorted(paths)
    cs = ST.cycles(trades, paths)
    split = ST.split_expiry(trades, paths)
    train, test = ST.split_index(trades, paths, split)
    print(f"{len(idx)} realised post-signal paths · {len(cs)} expiry cycles {cs[0]} .. {cs[-1]}")
    print(f"train {len(train)} (cycles <= {split.date()}) · test {len(test)} · cost {COST:.0%} on early exits")
    prep = ST.prepare(paths, trades, bars, idx, "daily")

    print("\n=== GATE 0 rerun — one free parameter (flat take-profit), leave one cycle out, no cost ===")
    g0 = ST.loo_cycle(paths, trades, bars, idx)
    print(g0.to_string(index=False, float_format=lambda x: f"{x:,.3f}"))
    flips = int(((g0.in_sample > 0) & (g0.oos < 0)).sum())
    print(f"  in-sample gain -> out-of-sample loss: {flips}/{len(g0)}   mean oos vs hold {g0.vs_hold.mean():+.3f}")
    g0.to_parquet(DATA / "lsmc_signal_gate0.parquet", index=False)

    print("\n=== LSMC — leave one expiry cycle out, daily grid, 2% cost ===")
    lo = loo_lsmc(prep, paths, trades, bars, idx)
    print(lo.to_string(index=False, float_format=lambda x: f"{x:+.3f}"))
    print(f"\n  mean held-out LSMC vs hold      {lo.lsmc_vs_hold.mean():+.3f}   positive in {(lo.lsmc_vs_hold > 0).sum()}/{len(lo)} cycles")
    print(f"  mean held-out LSMC vs flat +30% {lo.lsmc_vs_tp30.mean():+.3f}   positive in {(lo.lsmc_vs_tp30 > 0).sum()}/{len(lo)} cycles")
    print(f"  mean in-sample LSMC vs hold     {lo.in_sample_vs_hold.mean():+.3f}   (the gap to the held-out number is the overfit)")
    lo.to_parquet(DATA / "lsmc_signal_loo.parquet", index=False)

    print(f"\n=== train/test by expiry cycle · test n={len(test)} · with ticker-clustered CI on the difference vs hold ===")
    b_tr, t_tr = fit_lsmc(prep, paths, train)
    b_te, t_te = fit_lsmc(prep, paths, test)
    ptr = {i: prep[i] for i in train}; pte = {i: prep[i] for i in test}
    tp_tr, _ = ST.fit_flat_tp(paths, trades, bars, train, "daily", COST, prep=ptr)
    orc = ST.oracle(paths, trades, test, "daily").ret.mean()
    base = ST.evaluate(paths, trades, bars, test, ST.hold(), "daily", COST, pte)
    arms = [("hold to expiry", ST.hold(), False),
            ("flat +30%, unfitted", ST.flat(tp=30), False),
            (f"flat TP fitted on train ({tp_tr:.0f}%)", ST.flat(tp=tp_tr), False),
            ("LSMC fitted on train", lsmc_policy(b_tr, t_tr), False),
            ("LSMC fitted on TEST", lsmc_policy(b_te, t_te), True)]
    rows = []
    for name, pol, ub in arms:
        r = ST.evaluate(paths, trades, bars, test, pol, "daily", COST, pte)
        d, lo_, hi_ = ST.paired_cluster_ci(r, base)
        rows.append(dict(arm=name, mean=r.ret.mean(), win=(r.ret > 0).mean(), pct_oracle=r.ret.mean() / orc,
                         p_early=(r.reason == "policy").mean(), vs_hold=d, lo=lo_, hi=hi_, upper_bound_only=ub))
    arms_df = pd.DataFrame(rows)
    arms_df.to_parquet(DATA / "lsmc_signal_arms.parquet", index=False)
    print(f"  oracle (perfect foresight) {orc:+.1%}")
    print(f"  {'arm':<34}{'mean':>8}{'win':>6}{'%orc':>6}{'early':>7}{'vs hold':>9}{'95% CI':>20}")
    for r in arms_df.itertuples():
        tag = "  <- upper bound, not a result" if r.upper_bound_only else ""
        print(f"  {r.arm:<34}{r.mean:>+8.1%}{r.win:>6.0%}{r.pct_oracle:>6.0%}{r.p_early:>7.0%}{r.vs_hold:>+9.1%}   [{r.lo:+.1%}, {r.hi:+.1%}]{tag}")

    print("\n=== what the train-fitted rule looks like — sell thresholds in option return, at the running peak ===")
    bt = boundary_table(b_tr, t_tr, prep, train)
    show = bt[bt.sessions_left.isin([1, 2, 3, 5, 8, 12, 16, 20, 25])]
    print(show.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))
    bt.to_parquet(DATA / "lsmc_signal_boundary.parquet", index=False)
