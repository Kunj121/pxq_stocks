"""Underlying-driven sell-vs-continue for one live long option. Prototype.

Simulate the underlying, project the option's mark, delta and P&L along every path, and
let Longstaff-Schwartz decide at each session close whether the P&L you can lock in now
beats the expected P&L of continuing. The regression runs on the underlying price; the
option is a function of it.

Every assumption is stated as a move over the remaining hold — expected move to expiry
and the one-sigma move — never annualised. Nothing is fitted to history.

    python research/option_exit/lsmc_live.py
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

YEAR = 365.0
TZ = "America/New_York"
COMM = 0.65 / 100           # $/share, one side
MULT = 100
R = 0.04                    # risk-free, for pricing and implying vol only


# ------------------------------------------------------------- black-scholes
def _d1d2(S, K, tau, sig):
    tau = np.maximum(tau, 1e-9)
    sq = sig * np.sqrt(tau)
    d1 = (np.log(S / K) + (R + 0.5 * sig * sig) * tau) / sq
    return d1, d1 - sq


def price(S, K, tau, sig, right="PUT"):
    d1, d2 = _d1d2(S, K, tau, sig)
    df = np.exp(-R * np.maximum(tau, 0))
    if right == "CALL":
        return S * norm.cdf(d1) - K * df * norm.cdf(d2)
    return K * df * norm.cdf(-d2) - S * norm.cdf(-d1)


def delta(S, K, tau, sig, right="PUT"):
    d1, _ = _d1d2(S, K, tau, sig)
    return norm.cdf(d1) if right == "CALL" else norm.cdf(d1) - 1.0


def implied_vol(p, S, K, tau, right="PUT"):
    return brentq(lambda s: price(S, K, tau, s, right) - p, 0.01, 3.0)


# ------------------------------------------------------------------ contract
@dataclass
class Contract:
    S0: float
    K: float
    right: str
    mark: float
    bid: float
    ask: float
    entry: float
    expiry: pd.Timestamp
    now: pd.Timestamp
    sessions: pd.DatetimeIndex = field(init=False)
    tau: np.ndarray = field(init=False)
    iv: float = field(init=False)

    def __post_init__(self):
        self.sessions = pd.bdate_range((self.now + pd.Timedelta(days=1)).date(), self.expiry.date())
        closes = [d.tz_localize(TZ) + pd.Timedelta(hours=16) for d in self.sessions]
        self.tau = np.array([max(0.0, (self.expiry - c).total_seconds()) for c in closes]) / 86400 / YEAR
        assert self.tau[-1] == 0.0 and np.all(np.diff(self.tau) < 0)
        self.iv = implied_vol(self.mark, self.S0, self.K, self.tau_now, self.right)   # our convention, not the vendor's

    @property
    def tau_now(self):
        return (self.expiry - self.now).total_seconds() / 86400 / YEAR

    @property
    def half_spread(self):
        return (self.ask - self.bid) / 2 / self.mark

    def sell_pnl_now(self):
        return (self.bid - COMM - self.entry) * MULT


# --------------------------------------------------------------------- paths
def gen_paths(c: Contract, n: int, sig_p: float, move: float, model="gbm", hist=None, seed=0):
    """(n, T) underlying at each remaining session close.

    sig_p — annualised vol of the underlying (the one-sigma move over the hold is
            sig_p * sqrt(tau); printed, so nobody has to convert).
    move  — expected simple return of the underlying at expiry, e.g. -0.02 for
            "I expect it 2% lower". 0 = no view.
    gbm   — lognormal. boot — block bootstrap of the name's own demeaned daily
            returns (L=5), rescaled to sig_p: keeps its fat tails and clustering.
    """
    rng = np.random.default_rng(seed)
    T = len(c.sessions)
    dts = -np.diff(np.r_[c.tau_now, c.tau])                   # calendar years per step
    mu = np.log1p(move) / c.tau_now                             # E[S_T] = S0 (1 + move)
    drift = (mu - 0.5 * sig_p**2) * dts
    if model == "gbm":
        shock = sig_p * np.sqrt(dts) * rng.standard_normal((n, T))
    elif model == "boot":
        h = (hist - hist.mean()) / hist.std()
        L = 5
        starts = rng.integers(0, len(h) - L, size=(n, T // L + 1))
        idx = (starts[:, :, None] + np.arange(L)[None, None, :]).reshape(n, -1)[:, :T]
        shock = h[idx] * sig_p * np.sqrt(dts)
    else:
        raise ValueError(model)
    return c.S0 * np.exp(np.cumsum(drift + shock, axis=1))


# ---------------------------------------------------------------- projection
def project(c: Contract, S: np.ndarray, iv_path: np.ndarray | None = None) -> dict:
    """Option mark, delta, and P&L (mark-to-mid and if sold) along each path."""
    T = S.shape[1]
    iv = np.full(T, c.iv) if iv_path is None else iv_path
    mark = np.column_stack([price(S[:, k], c.K, c.tau[k], iv[k], c.right) for k in range(T)])
    dlt = np.column_stack([delta(S[:, k], c.K, c.tau[k], iv[k], c.right) for k in range(T)])
    proceeds = mark * (1 - c.half_spread) - COMM
    proceeds[:, -1] = mark[:, -1]                                # expiry settles at intrinsic, free
    return dict(mark=mark, delta=dlt, pnl=(mark - c.entry) * MULT, pnl_sell=(proceeds - c.entry) * MULT)


def fan(c: Contract, S: np.ndarray, pr: dict) -> pd.DataFrame:
    rows = []
    for k, d in enumerate(c.sessions):
        s = S[:, k] / c.S0 - 1
        p = pr["pnl"][:, k]
        rows.append(dict(session=d.date(), S_p5=np.percentile(s, 5), S_p50=np.median(s), S_p95=np.percentile(s, 95),
                         E_delta=pr["delta"][:, k].mean(), E_pnl=p.mean(), pnl_p5=np.percentile(p, 5),
                         pnl_p95=np.percentile(p, 95), p_win=(p > 0).mean()))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------- lsmc
def basis(x):
    """Polynomial in log-moneyness with a hinge at the strike (the payoff's kink)."""
    return np.column_stack([np.ones_like(x), x, x**2, x**3, np.maximum(-x, 0)])


def fit(c: Contract, S: np.ndarray, pr: dict) -> list:
    """Backward induction on training paths. Continuation regressed on the underlying."""
    n, T = S.shape
    ex = pr["pnl_sell"]
    V = ex[:, -1].copy()
    betas = [None] * T
    for k in range(T - 2, -1, -1):
        X = basis(np.log(S[:, k] / c.K))
        beta, *_ = np.linalg.lstsq(X, V, rcond=None)
        betas[k] = beta
        sell = (ex[:, k] > X @ beta) & (pr["mark"][:, k] > 0.02)
        V = np.where(sell, ex[:, k], V)
    return betas


def run(c: Contract, S: np.ndarray, pr: dict, betas: list) -> dict:
    """Walk independent paths forward under the fitted policy. No lookahead."""
    n, T = S.shape
    ex = pr["pnl_sell"]
    alive = np.ones(n, bool)
    pnl = ex[:, -1].copy()
    sold_at = np.full(n, T - 1)
    for k in range(T - 1):
        sell = alive & (ex[:, k] > basis(np.log(S[:, k] / c.K)) @ betas[k]) & (pr["mark"][:, k] > 0.02)
        pnl[sell] = ex[sell, k]
        sold_at[sell] = k
        alive &= ~sell
    return dict(pnl=pnl, sold_at=sold_at, E_pnl=pnl.mean(), p_win=(pnl > 0).mean(),
                p5=np.percentile(pnl, 5), p95=np.percentile(pnl, 95),
                p_sell_early=(sold_at < T - 1).mean(), E_pnl_hold=ex[:, -1].mean(),
                p_win_hold=(ex[:, -1] > 0).mean())


def sell_regions(c: Contract, betas: list, k: int, grid=None) -> list[tuple[float, float]]:
    """Underlying levels at session k where the policy sells: proceeds(S) > continuation(S)."""
    grid = np.linspace(0.85, 1.15, 601) * c.S0 if grid is None else grid
    m = price(grid, c.K, c.tau[k], c.iv, c.right)
    ex = ((m * (1 - c.half_spread) - COMM) - c.entry) * MULT
    sell = (ex > basis(np.log(grid / c.K)) @ betas[k]) & (m > 0.02)
    out, start = [], None
    for i, s in enumerate(sell):
        if s and start is None:
            start = grid[i]
        if not s and start is not None:
            out.append((start, grid[i - 1])); start = None
    if start is not None:
        out.append((start, grid[-1]))
    return out


def evaluate(c, sig_p, move, model="gbm", hist=None, iv_path=None, n=40_000, seed=0):
    S_tr = gen_paths(c, n, sig_p, move, model, hist, seed)
    S_te = gen_paths(c, n, sig_p, move, model, hist, seed + 1000)
    betas = fit(c, S_tr, project(c, S_tr, iv_path))
    o = run(c, S_te, project(c, S_te, iv_path), betas)
    o["edge"] = o["E_pnl"] - c.sell_pnl_now()
    o["betas"], o["S_te"] = betas, S_te
    return o


def indifference_move(c, sig_p, model="gbm", hist=None, lo=-0.06, hi=0.06):
    """Expected move at which continuing and selling now have the same expected P&L."""
    f = lambda m: evaluate(c, sig_p, m, model, hist)["edge"]
    flo, fhi = f(lo), f(hi)
    if flo * fhi > 0:
        return np.nan
    return brentq(f, lo, hi, xtol=1e-3)


# ---------------------------------------------------------------------- main
if __name__ == "__main__":
    # live inputs — Robinhood, 2026-09-30 ~14:00 ET. NVDA 2026-10-16 230 put, 1 lot @ 5.45
    c = Contract(S0=230.48, K=230.0, right="PUT", mark=5.50, bid=5.45, ask=5.55, entry=5.45,
                 expiry=pd.Timestamp("2026-10-16 16:00", tz=TZ), now=pd.Timestamp("2026-09-30 14:00", tz=TZ))
    px = pd.read_csv("data/alpaca_cache/stocks/1Day/sip_all/NVDA.csv.gz", parse_dates=["timestamp"]).set_index("timestamp")["close"]
    px = pd.concat([px, pd.Series([224.58, 225.07, 228.86, 227.21],
                   index=pd.to_datetime(["2026-09-24", "2026-09-25", "2026-09-28", "2026-09-29"], utc=True))])
    r = np.log(px).diff().dropna()
    rv = {n: float(r.tail(n).std() * np.sqrt(252)) for n in (10, 20, 60, 250)}
    hist = r.tail(250).values
    sq = np.sqrt(c.tau_now)

    print(f"NVDA {c.S0}  {c.right} {c.K:.0f}  {len(c.sessions)} sessions  entry {c.entry}  mark {c.mark}  "
          f"implied vol (from mid) {c.iv:.3f}  sell-now P&L ${c.sell_pnl_now():+.0f}")
    print("one-sigma move of NVDA over the hold, by vol assumption:")
    for name, v in [("10d realised", rv[10]), ("20d realised", rv[20]), ("implied", c.iv), ("60d realised", rv[60])]:
        print(f"   {name:13s} {v:.3f}/yr  ->  ±{v*sq:.1%}")

    # 1. projection under the base scenario: 20d realised vol, no view
    S = gen_paths(c, 40_000, rv[20], 0.0, seed=5)
    F = fan(c, S, project(c, S))
    print(f"\nprojection — sig_P = 20d realised ({rv[20]:.3f}), expected move 0. NVDA % move p5/p50/p95, option delta and P&L ($):")
    print(F.to_string(index=False, formatters={k: "{:+.1%}".format for k in ("S_p5", "S_p50", "S_p95")} |
                      {"E_delta": "{:.2f}".format, "E_pnl": "{:+.0f}".format, "pnl_p5": "{:+.0f}".format,
                       "pnl_p95": "{:+.0f}".format, "p_win": "{:.2f}".format}))

    # 2. decision grid
    print("\ndecision — expected P&L ($/contract) of selling now vs holding to expiry vs the LSMC policy")
    print(f"{'model':5s} {'vol':>6s} {'1σ':>6s} {'E[move]':>7s} | {'sell now':>8s} {'hold':>6s} {'p_win':>5s} | {'policy':>7s} {'p_win':>5s} {'p5':>6s} {'p95':>6s} {'p_early':>7s} | {'edge':>5s}  decision")
    rows = []
    for model in ("gbm", "boot"):
        for vol in (rv[10], rv[20], c.iv, rv[60]):
            for move in (-0.02, 0.0, 0.02):
                o = evaluate(c, vol, move, model, hist)
                dec = "HOLD" if o["edge"] > 0 else "SELL"
                rows.append(dict(model=model, vol=vol, move=move, sell_now=c.sell_pnl_now(), hold=o["E_pnl_hold"],
                                 policy=o["E_pnl"], p_win=o["p_win"], p_sell_early=o["p_sell_early"], edge=o["edge"]))
                print(f"{model:5s} {vol:6.3f} {vol*sq:6.1%} {move:+7.1%} | {c.sell_pnl_now():8.0f} {o['E_pnl_hold']:6.0f} {o['p_win_hold']:5.2f} | "
                      f"{o['E_pnl']:7.0f} {o['p_win']:5.2f} {o['p5']:6.0f} {o['p95']:6.0f} {o['p_sell_early']:7.2f} | {o['edge']:+5.0f}  {dec}")
    pd.DataFrame(rows).to_parquet("data/option_exit/lsmc_live_grid.parquet", index=False)

    # 3. indifference: how bearish must the expected move be for continuing to match selling now?
    print("\nindifference expected move to expiry (continue = sell now), by vol assumption:")
    for name, v in [("10d realised", rv[10]), ("20d realised", rv[20]), ("implied", c.iv), ("60d realised", rv[60])]:
        m = indifference_move(c, v)
        print(f"   {name:13s} {'no crossing in ±6%' if np.isnan(m) else f'{m:+.2%}'}")

    # 4. the policy in underlying terms, base scenario
    o = evaluate(c, rv[20], 0.0)
    print(f"\nsell regions in NVDA price — sig_P = 20d realised, expected move 0 (NVDA now {c.S0}):")
    for k, d in enumerate(c.sessions[:-1]):
        reg = sell_regions(c, o["betas"], k)
        txt = "  ".join(f"[{a:.0f}, {b:.0f}]" for a, b in reg) if reg else "hold everywhere"
        print(f"   {d.date()}  {txt}")
