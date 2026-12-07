"""Straddle mean-reversion mechanism test — the engine.

Replicates the rules-based half of Tan, Roberts & Zohren (2024), *Deep Learning for
Options Trading*, on Alpaca's option bars: one-month ATM static delta-neutral straddles
on the S&P 100, rebalanced daily under per-straddle volatility targeting, traded by
Long Only / TSMOM / TSMR / MACD / MACDMR / Heston cross-serial rules. Then tests the
paper's mechanism directly: does the trailing k-day straddle return predict the next
day's vol-scaled return with a negative sign?

Stage 1 (`build_panel`) is one row per straddle-day and is size-independent.
Stage 2 (`chain`, `strategies`, `metrics`, `regressions`) is cheap and re-runnable.

Conventions, all causal:
    r_t      return of the live straddle from the close of t to the close of t+1
    index_t  per-ticker chained straddle price index (rolls at expiry), so
             trailing returns and the vol estimate span contracts, as a rolling
             straddle position would
    sigma_t  EWM std of r_{..t-1}, annualised; nothing at t itself leaks in
    X_t      signal from information up to the close of t, applied to r_t
    skip     signal from information up to the close of t-1, applied to r_t —
             removes the shared print that bid-ask bounce turns into spurious reversal
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "straddle_reversal"
OUT = ROOT / "out" / "straddle_reversal"

SIGMA_TGT = 0.15          # annualised, per straddle and (Table 2) per portfolio
EWM_SPAN = 20             # "20-day exponentially weighted moving standard deviation"
MIN_VOL_OBS = 10
RISK_FREE = 0.045         # flat; only enters the formation-day delta, which is insensitive to it
LOOKBACKS = (1, 5, 10, 15, 20)
LIQUID_MIN_TRADES = 20    # ex-ante liquidity: both legs printed at least this often on the formation day
MACD_PAIRS = ((2, 8), (4, 16), (8, 32))
ANN = 252


# ----------------------------------------------------------------------------- data

def load() -> dict:
    d = {k: pd.read_parquet(DATA / f"{k}.parquet") for k in
         ("calendar", "expiries", "stock_1Day", "candidates", "option_1Day")}
    d["sessions"] = pd.DatetimeIndex(pd.to_datetime(d["calendar"]["date"]))
    d["close"] = d["stock_1Day"].pivot(index="date", columns="ticker", values="c")
    return d


def choose_pairs(cands: pd.DataFrame, bars: pd.DataFrame) -> pd.DataFrame:
    """Nearest-ATM strike whose call AND put both printed on the formation day.

    This stands in for the paper's positive-open-interest filter; Alpaca reports OI
    only as of expiry."""
    on_f = bars[["occ", "date", "c"]].rename(columns={"date": "formation", "c": "c_F"})
    c = cands.merge(on_f, on=["occ", "formation"], how="left")
    c["traded_F"] = c.c_F.notna()
    g = c.groupby(["ticker", "expiry", "strike"])
    pair = g.agg(formation=("formation", "first"), spot=("spot", "first"), atm_rank=("atm_rank", "first"),
                 both_F=("traded_F", "all"), n_legs=("occ", "size")).reset_index()
    pair = pair[pair.both_F & (pair.n_legs == 2)]
    pair = pair.sort_values("atm_rank").groupby(["ticker", "expiry"]).first().reset_index()
    legs = c.pivot_table(index=["ticker", "expiry", "strike"], columns="type", values="occ", aggfunc="first").reset_index()
    pair = pair.merge(legs.rename(columns={"call": "occ_call", "put": "occ_put"}), on=["ticker", "expiry", "strike"])
    return pair[["ticker", "formation", "expiry", "strike", "spot", "atm_rank", "occ_call", "occ_put"]]


# ----------------------------------------------------------------------------- Black-Scholes for the one-time hedge

def _bs(S, K, T, r, sigma):
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    call = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    put = K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
    return call, put, norm.cdf(d1), norm.cdf(d1) - 1.0


def hedge_weights(S: float, K: float, T: float, call: float, put: float, r: float = RISK_FREE) -> tuple[float, float, float]:
    """w_call = -delta_put, w_put = delta_call, normalised to sum to one (paper, Section 4).
    IV is backed out of the traded straddle price; falls back to 50/50 if no root."""
    price = call + put
    f = lambda s: sum(_bs(S, K, T, r, s)[:2]) - price
    try:
        iv = brentq(f, 1e-3, 5.0, maxiter=200)
    except ValueError:
        return 0.5, 0.5, np.nan
    _, _, dc, dp = _bs(S, K, T, r, iv)
    wc = -dp / (-dp + dc)
    return float(wc), float(1 - wc), float(iv)


# ----------------------------------------------------------------------------- stage 1

def build_panel(pairs: pd.DataFrame, bars: pd.DataFrame, close: pd.DataFrame, sessions: pd.DatetimeIndex,
                fill: str = "parity", liquid_min_trades: int = LIQUID_MIN_TRADES) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One row per straddle-day with the straddle price and its next-day return.

    Legs are priced at the daily trade close (and, alternatively, the daily VWAP).
    On expiry the straddle is worth its intrinsic value at the stock close — deep OTM
    legs stop printing, and that is the true terminal value anyway.

    Gap days. When exactly one leg did not trade (87% of gaps, usually the deep-ITM leg)
    and fill == "parity", the missing leg is priced off the traded one by put-call parity
    at the stock close, C - P = S - K e^{-rT}. That keeps the straddle alive on exactly
    the big-move days that a drop-if-missing rule would throw away, which is why the
    paper's "no missing observations" filter is payoff-biased on trade data. Days on
    which neither leg traded stay NaN; nothing is ever forward-filled.

    `liquid` is an ex-ante flag: both legs printed >= liquid_min_trades times on the
    formation day. `complete` (no both-missing days) is ex-post and kept only for
    comparison with the paper's filter."""
    b = bars.set_index(["occ", "date"])
    rows, srows = [], []
    for p in pairs.itertuples(index=False):
        days = sessions[(sessions >= p.formation) & (sessions <= p.expiry)]
        if len(days) < 5:
            continue
        try:
            bc = b.loc[p.occ_call].reindex(days)
            bp = b.loc[p.occ_put].reindex(days)
        except KeyError:
            continue
        spot = close[p.ticker].reindex(days)
        S_E = spot.iloc[-1]
        if pd.isna(S_E):
            continue
        C = bc["c"].to_numpy(dtype=float).copy(); P = bp["c"].to_numpy(dtype=float).copy()
        Cv = bc["vw"].to_numpy(dtype=float).copy(); Pv = bp["vw"].to_numpy(dtype=float).copy()
        C[-1] = max(S_E - p.strike, 0.0); P[-1] = max(p.strike - S_E, 0.0)
        Cv[-1], Pv[-1] = C[-1], P[-1]
        filled = np.zeros(len(days), dtype=bool)
        if fill == "parity":
            S_t = spot.to_numpy(dtype=float)
            tau = np.array([(p.expiry - d).days for d in days], dtype=float) / 365.0
            fwd = S_t - p.strike * np.exp(-RISK_FREE * tau)
            for leg_a, leg_b, sign in ((C, P, 1.0), (P, C, -1.0)):          # a missing, b traded
                m = np.isnan(leg_a) & ~np.isnan(leg_b) & ~np.isnan(S_t)
                m[-1] = False
                leg_a[m] = np.maximum(leg_b[m] + sign * fwd[m], 0.0)
                filled |= m
            for leg_a, leg_b, sign in ((Cv, Pv, 1.0), (Pv, Cv, -1.0)):
                m = np.isnan(leg_a) & ~np.isnan(leg_b) & ~np.isnan(S_t)
                m[-1] = False
                leg_a[m] = np.maximum(leg_b[m] + sign * fwd[m], 0.0)
        T = max((p.expiry - p.formation).days, 1) / 365.0
        wc, wp, iv = hedge_weights(p.spot, p.strike, T, C[0], P[0])
        px = wc * C + wp * P
        pxv = wc * Cv + wp * Pv
        r = px[1:] / px[:-1] - 1.0
        rv = pxv[1:] / pxv[:-1] - 1.0
        n = len(days) - 1
        gaps = int(np.isnan(px[:-1]).sum())
        n_F = (bc["n"].iloc[0], bp["n"].iloc[0])
        liquid = bool(min(n_F) >= liquid_min_trades)
        srows.append(dict(ticker=p.ticker, formation=p.formation, expiry=p.expiry, strike=p.strike, spot=p.spot,
                          atm_rank=p.atm_rank, w_call=wc, w_put=wp, iv_F=iv, price_F=px[0],
                          ret_to_expiry=px[-1] / px[0] - 1.0, gaps=gaps, complete=gaps == 0, n_days=n,
                          n_filled=int(filled.sum()), liquid=liquid, n_call_F=n_F[0], n_put_F=n_F[1],
                          med_n_call=np.nanmedian(bc["n"].to_numpy(dtype=float)[:-1]),
                          med_n_put=np.nanmedian(bp["n"].to_numpy(dtype=float)[:-1])))
        rows.append(pd.DataFrame({
            "ticker": p.ticker, "expiry": p.expiry, "formation": p.formation, "date": days[:-1],
            "dte": [(p.expiry - d).days for d in days[:-1]], "spot": spot.to_numpy()[:-1], "strike": p.strike,
            "call": C[:-1], "put": P[:-1], "price": px[:-1], "price_next": px[1:],
            "price_vw": pxv[:-1], "price_vw_next": pxv[1:], "r": r, "r_vw": rv,
            "n_call": bc["n"].to_numpy(dtype=float)[:-1], "n_put": bp["n"].to_numpy(dtype=float)[:-1],
            "filled": filled[:-1], "complete": gaps == 0, "liquid": liquid,
        }))
    panel = pd.concat(rows, ignore_index=True).sort_values(["ticker", "date"]).reset_index(drop=True)
    return panel, pd.DataFrame(srows)


# ----------------------------------------------------------------------------- stage 2: chain and signals

def _macd(index: pd.Series) -> pd.Series:
    out = []
    for S, L in MACD_PAIRS:
        hl = lambda j: np.log(0.5) / np.log(1 - 1 / j)
        m = index.ewm(halflife=hl(S), min_periods=S).mean() - index.ewm(halflife=hl(L), min_periods=L).mean()
        q = m / index.rolling(5, min_periods=5).std()
        y = q / q.rolling(20, min_periods=20).std()
        out.append(y * np.exp(-y ** 2 / 4) / 0.89)
    return sum(out) / len(out)


def chain(panel: pd.DataFrame, straddles: pd.DataFrame, sessions: pd.DatetimeIndex, price_col: str = "price") -> pd.DataFrame:
    """Per-ticker chained straddle series, ex-ante vol, and every signal, all at t for ret_t.

    The index is continuous through a roll: the expiring straddle is worth its intrinsic
    value and the new one is bought at its formation price, so the level carries over.
    Trailing k-day returns are masked unless exactly k sessions separate the two prints,
    so nothing spans a month in which the ticker had no straddle."""
    nxt = f"{price_col}_next"
    parts = []
    hist = straddles.sort_values(["ticker", "expiry"])
    for tk, g in panel.groupby("ticker", sort=False):
        g = g.sort_values("date").copy()
        idx = np.full(len(g), np.nan)
        lvl = 1.0
        for _, gg in g.groupby("expiry", sort=True):
            pos = g.index.get_indexer(gg.index)
            p = gg[price_col].to_numpy(dtype=float)
            p0 = p[0]
            if np.isnan(p0):
                continue                      # cannot happen for a chosen pair; left NaN if it does
            idx[pos] = lvl * p / p0
            term = gg[nxt].to_numpy(dtype=float)[-1]
            if not np.isnan(term):
                lvl = lvl * term / p0
        g["index"] = idx
        g["ret"] = g[nxt] / g[price_col] - 1.0
        sig_d = g["ret"].shift(1).ewm(span=EWM_SPAN, min_periods=MIN_VOL_OBS).std()
        g["sigma_d"] = sig_d
        g["sigma"] = sig_d * np.sqrt(ANN)
        s_idx = pd.Series(idx, index=g.index)
        s_sess = pd.Series(sessions.get_indexer(g["date"]), index=g.index, dtype=float)
        for k in LOOKBACKS:
            ok = (s_sess - s_sess.shift(k)) == k
            ret_k = (s_idx / s_idx.shift(k) - 1.0).where(ok)
            g[f"ret_{k}"] = ret_k
            g[f"norm_{k}"] = ret_k / (sig_d * np.sqrt(k))
        g["macd"] = _macd(s_idx).where((s_sess - s_sess.shift(32)) == 32)
        # Heston cross-serial: the ticker's previous straddle(s), known at the current formation
        h = hist[hist.ticker == tk].set_index("expiry")["ret_to_expiry"]
        prev1, prev3 = {}, {}
        for e in g["expiry"].unique():
            past = h[h.index < e]
            f0 = g.loc[g.expiry == e, "formation"].iloc[0]
            prev1[e] = past.iloc[-1] if len(past) >= 1 and past.index[-1] == f0 else np.nan
            prev3[e] = past.iloc[-3:].mean() if len(past) >= 3 else np.nan
        g["heston1"] = g["expiry"].map(prev1)
        g["heston3"] = g["expiry"].map(prev3)
        parts.append(g)
    return pd.concat(parts).sort_values(["ticker", "date"])


SIGNALS = {
    "Long Only": lambda g: pd.Series(1.0, index=g.index),
    "TSMOM": lambda g: np.sign(g["ret_20"]),
    "TSMR": lambda g: -np.sign(g["ret_20"]),
    "MACD": lambda g: g["macd"],
    "MACDMR": lambda g: -g["macd"],
    "TSHestonMOM(1)": lambda g: np.sign(g["heston1"]),
    "TSHestonMR(1)": lambda g: -np.sign(g["heston1"]),
    "TSHestonMOM(3)": lambda g: np.sign(g["heston3"]),
    "TSHestonMR(3)": lambda g: -np.sign(g["heston3"]),
}


def positions(ch: pd.DataFrame, skip: int = 0) -> pd.DataFrame:
    """X_t * sigma_tgt / sigma_t for every rule. skip=1 lags the signal one more day."""
    out = ch[["ticker", "date", "expiry", "ret", "sigma", "complete", "liquid"]].copy()
    scale = SIGMA_TGT / ch["sigma"]
    for name, fn in SIGNALS.items():
        x = fn(ch)
        if skip and name != "Long Only":
            x = x.groupby(ch["ticker"]).shift(skip)
        out[name] = x * scale
    return out


UNIVERSES = ("all", "liquid", "complete")


def portfolio(pos: pd.DataFrame, names: list[str], universe: str = "all", cost_bps: float = 0.0) -> pd.DataFrame:
    """Equal-weight daily portfolio return per rule (Eq. 1), with Eq. 13 turnover costs.
    universe: "all" straddles, "liquid" (ex-ante formation-day trade count), or "complete" (ex-post, biased)."""
    p = pos if universe == "all" else pos[pos[universe]]
    r = p["ret"]
    frames = {}
    for n in names:
        w = p[n]
        R = w * r
        if cost_bps:
            prev = w.groupby(p["ticker"]).shift(1).fillna(0.0)
            R = R - cost_bps / 1e4 * (w - prev).abs()
        frames[n] = R
    R = pd.DataFrame(frames)
    R["date"] = p["date"].values
    port = R.groupby("date").mean(numeric_only=True)
    port["N"] = R.groupby("date")[names[0]].count()
    return port.dropna(how="all")


# ----------------------------------------------------------------------------- metrics

def metrics(x: pd.Series) -> dict:
    x = x.dropna()
    if len(x) < 20:
        return {}
    mu, sd = x.mean() * ANN, x.std() * np.sqrt(ANN)
    dd = np.sqrt((np.minimum(x, 0) ** 2).mean()) * np.sqrt(ANN)
    eq = (1 + x).cumprod()
    mdd = (1 - eq / eq.cummax()).max()
    pos_, neg_ = x[x > 0], x[x < 0]
    return {"E[R]": mu, "Vol": sd, "DownsideDev": dd, "MDD": mdd, "Sharpe": mu / sd if sd else np.nan,
            "Sortino": mu / dd if dd else np.nan, "Calmar": mu / mdd if mdd else np.nan,
            "HitRate": (x > 0).mean(), "AvgP/AvgL": pos_.mean() / -neg_.mean() if len(neg_) else np.nan,
            "Days": len(x)}


def table(port: pd.DataFrame, names: list[str], rescale: bool = False) -> pd.DataFrame:
    rows = {}
    for n in names:
        x = port[n]
        if rescale:
            x = x * SIGMA_TGT / (x.std() * np.sqrt(ANN))
        rows[n] = metrics(x)
    return pd.DataFrame(rows).T


def block_bootstrap_sharpe(x: pd.Series, n_boot: int = 2000, block: int = 10, seed: int = 0) -> tuple[float, float]:
    """Circular block bootstrap 95% CI for an annualised Sharpe."""
    x = x.dropna().to_numpy(); T = len(x); rng = np.random.default_rng(seed)
    nb = int(np.ceil(T / block))
    out = np.empty(n_boot)
    for i in range(n_boot):
        starts = rng.integers(0, T, nb)
        idx = (starts[:, None] + np.arange(block)[None, :]).ravel()[:T] % T
        s = x[idx]
        out[i] = s.mean() / s.std() * np.sqrt(ANN)
    return float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))


# ----------------------------------------------------------------------------- mechanism tests

def ols_cluster(y: np.ndarray, x: np.ndarray, groups: np.ndarray) -> dict:
    """OLS of y on [1, x] with cluster-robust (by group) standard errors."""
    X = np.column_stack([np.ones(len(x)), x])
    XtX_inv = np.linalg.inv(X.T @ X)
    beta = XtX_inv @ X.T @ y
    e = y - X @ beta
    u = pd.DataFrame(X * e[:, None]).groupby(groups).sum().to_numpy()
    G = u.shape[0]
    V = XtX_inv @ (u.T @ u) @ XtX_inv * G / (G - 1)
    se = np.sqrt(np.diag(V))
    return {"beta": beta[1], "se": se[1], "t": beta[1] / se[1], "n": len(y), "clusters": G,
            "r2": 1 - e.var() / y.var()}


def regressions(ch: pd.DataFrame) -> pd.DataFrame:
    """Next-day vol-scaled straddle return on each trailing normalised return, with and without a skip day."""
    y_all = (SIGMA_TGT / ch["sigma"]) * ch["ret"]
    rows = []
    for skip in (0, 1):
        for k in LOOKBACKS:
            x = ch[f"norm_{k}"]
            if skip:
                x = x.groupby(ch["ticker"]).shift(1)
            m = pd.DataFrame({"y": y_all, "x": x, "g": ch["date"]}).dropna()
            m = m[(m.x.abs() < 10)]                       # drop a handful of degenerate normalisations
            res = ols_cluster(m.y.to_numpy(), m.x.to_numpy(), m.g.to_numpy())
            rows.append({"skip": skip, "x": f"norm_{k}", **res})
        x = np.sign(ch["ret_20"])
        if skip:
            x = x.groupby(ch["ticker"]).shift(1)
        m = pd.DataFrame({"y": y_all, "x": x, "g": ch["date"]}).dropna()
        res = ols_cluster(m.y.to_numpy(), m.x.to_numpy(), m.g.to_numpy())
        rows.append({"skip": skip, "x": "sgn(ret_20)", **res})
    return pd.DataFrame(rows)


def quintiles(ch: pd.DataFrame, key: str = "norm_20", skip: int = 0) -> pd.DataFrame:
    """Cross-sectional quintiles of the trailing signal each day; mean next-day vol-scaled return per bin."""
    y = (SIGMA_TGT / ch["sigma"]) * ch["ret"]
    x = ch[key].groupby(ch["ticker"]).shift(skip) if skip else ch[key]
    m = pd.DataFrame({"y": y, "x": x, "date": ch["date"]}).dropna()
    m = m.groupby("date").filter(lambda d: len(d) >= 10)
    m["q"] = m.groupby("date")["x"].transform(lambda s: pd.qcut(s.rank(method="first"), 5, labels=False) + 1)
    daily = m.groupby(["date", "q"])["y"].mean().unstack()
    daily["Q1-Q5"] = daily[1] - daily[5]
    out = pd.DataFrame({"mean_daily_bp": daily.mean() * 1e4,
                        "t": daily.mean() / daily.std() * np.sqrt(daily.count()),
                        "days": daily.count()})
    out.index = [f"Q{c}" if isinstance(c, (int, np.integer)) else c for c in out.index]
    return out
