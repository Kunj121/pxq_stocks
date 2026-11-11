"""A two-state, zero-mean Gaussian hidden Markov model on daily log returns.

The model and nothing else: scaled forward / backward passes, Baum-Welch with the state means
pinned at zero, best-of-restarts fitting, Viterbi, and the h-step mixture-variance forecast.
`hmm_spy.py` is the research harness around it; the premium desk imports this module alone so
the live loop carries no research dependencies.

States are always ordered by variance: index 0 is the calm state, index -1 the high-variance
one.  Means are pinned at zero on purpose — every directional cut on this desk has come back
null, and a free mean hands Baum-Welch a negative-drift "stress" state that invites a trade
the data does not support (HMM.md).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

N_STATES = 2
RESTARTS = 12
MAX_ITER = 500
TOL = 1e-7
SEED = 7
YEAR = 252


def emission(r: np.ndarray, var: np.ndarray) -> np.ndarray:
    """b_j(r_t) for a zero-mean Gaussian in each state.  Shape (T, N)."""
    return np.exp(-0.5 * r[:, None] ** 2 / var[None, :]) / np.sqrt(2 * np.pi * var[None, :])


def forward(b: np.ndarray, pi: np.ndarray, A: np.ndarray):
    """Scaled forward pass.  alpha[t] is P(q_t | o_1..o_t); the log-likelihood comes from the scalers."""
    T, N = b.shape
    alpha = np.empty((T, N))
    c = np.empty(T)
    a = pi * b[0]
    c[0] = a.sum()
    alpha[0] = a / c[0]
    for t in range(1, T):
        a = (alpha[t - 1] @ A) * b[t]
        c[t] = a.sum()
        alpha[t] = a / c[t]
    return alpha, c, float(np.log(c).sum())


def backward(b: np.ndarray, A: np.ndarray, c: np.ndarray) -> np.ndarray:
    T, N = b.shape
    beta = np.empty((T, N))
    beta[-1] = 1.0
    for t in range(T - 2, -1, -1):
        beta[t] = (A @ (b[t + 1] * beta[t + 1])) / c[t + 1]
    return beta


def baum_welch(r: np.ndarray, pi, A, var, max_iter: int = MAX_ITER, tol: float = TOL):
    """EM for (pi, A, var) with the state means pinned at zero."""
    pi, A, var = np.asarray(pi, float).copy(), np.asarray(A, float).copy(), np.asarray(var, float).copy()
    ll_prev = -np.inf
    ll = ll_prev
    for _ in range(max_iter):
        b = emission(r, var)
        alpha, c, ll = forward(b, pi, A)
        beta = backward(b, A, c)
        gamma = alpha * beta
        gamma /= gamma.sum(1, keepdims=True)
        # xi_t(i,j) ∝ alpha_t(i) A_ij b_{t+1}(j) beta_{t+1}(j); the 1/c_{t+1} scaler normalises it
        xi = alpha[:-1, :, None] * A[None] * (b[1:] * beta[1:])[:, None, :] / c[1:, None, None]
        pi = gamma[0]
        A = xi.sum(0) / gamma[:-1].sum(0)[:, None]
        var = (gamma * r[:, None] ** 2).sum(0) / gamma.sum(0)
        if ll - ll_prev < tol:
            break
        ll_prev = ll
    return pi, A, var, ll


def random_init(r: np.ndarray, rng: np.random.Generator):
    s2 = r.var()
    spread = rng.uniform(1.5, 6.0)
    var0 = np.array([s2 / spread, s2 * spread])
    stay = rng.uniform(0.85, 0.995, size=N_STATES)
    A0 = np.zeros((N_STATES, N_STATES))
    for i in range(N_STATES):
        A0[i] = (1 - stay[i]) / (N_STATES - 1)
        A0[i, i] = stay[i]
    return rng.dirichlet(np.ones(N_STATES)), A0, var0


def fit(r: np.ndarray, restarts: int = RESTARTS, rng: np.random.Generator | None = None, warm=None,
        max_iter: int = MAX_ITER):
    """Best-of-restarts Baum-Welch.  `warm` is a (pi, A, var) triple tried first.  States ordered by variance."""
    rng = rng or np.random.default_rng(SEED)
    inits = [warm] if warm is not None else []
    inits += [random_init(r, rng) for _ in range(restarts)]
    best = None
    for pi0, A0, var0 in inits:
        pi, A, var, ll = baum_welch(r, pi0, A0, var0, max_iter=max_iter)
        if best is None or ll > best[3]:
            best = (pi, A, var, ll)
    pi, A, var, ll = best
    order = np.argsort(var)
    return pi[order], A[np.ix_(order, order)], var[order], ll


def viterbi(b: np.ndarray, pi: np.ndarray, A: np.ndarray) -> np.ndarray:
    T, N = b.shape
    lb, lA = np.log(b + 1e-300), np.log(A)
    v = np.empty((T, N))
    bp = np.zeros((T, N), dtype=int)
    v[0] = np.log(pi) + lb[0]
    for t in range(1, T):
        cand = v[t - 1][:, None] + lA               # (from, to)
        bp[t] = cand.argmax(0)
        v[t] = cand.max(0) + lb[t]
    path = np.empty(T, dtype=int)
    path[-1] = v[-1].argmax()
    for t in range(T - 2, -1, -1):
        path[t] = bp[t + 1, path[t + 1]]
    return path


def episodes(flag: pd.Series) -> pd.DataFrame:
    """Contiguous runs where flag is True: start, end, sessions."""
    f = flag.astype(bool)
    edges = f.ne(f.shift(fill_value=False))
    run_id = edges.cumsum()
    rows = []
    for _, g in f[f].groupby(run_id[f]):
        rows.append(dict(start=g.index[0].date(), end=g.index[-1].date(), sessions=len(g)))
    return pd.DataFrame(rows)


def horizon_variance(alpha_last: np.ndarray, A: np.ndarray, var: np.ndarray, horizon: int) -> tuple[float, float]:
    """(next-session variance, mean per-session variance over the next `horizon` sessions), daily units.

    The state mix k sessions ahead is alpha_T A^k; the variance is that mix against the state variances.
    """
    dist = np.asarray(alpha_last, float)
    per_day = []
    for _ in range(horizon):
        dist = dist @ A
        per_day.append(float(dist @ var))
    return per_day[0], float(np.mean(per_day))
