"""Real option marks for the sweep trade log, and the exit arms re-scored on them.

Every exit verdict in `research/sweep_events/stopping.md` and `SIGNAL_EXITS.md` was reached
on a Black-Scholes mark at the vol implied from the entry fill, along the underlying's
15-minute closes. Both documents flag that mark as the largest unmeasured error and the
only place a learned exit could still be hiding. `fetch_option_bars.py` pulls the traded
15-minute bars of every contract in the log from Alpaca; this module builds the real path
and asks the exit question again on it.

Three marks per bar, on the dashboard's own 15-minute grid:

    mark_bs    Black-Scholes at the frozen entry IV              (what every prior test used)
    mark_last  the contract's last traded price, carried forward (stale when it does not trade)
    mark       the real path used here: the traded close on bars where the contract traded,
               otherwise Black-Scholes at the LAST IMPLIED VOL repriced to the current spot.
               Real IV path, real spot, no frozen-vol assumption.

Because the IV path is now observed, a class of exits that was undefined on frozen-IV
paths becomes testable: IV crush relative to entry, IV against trailing realised vol, and
the theta hurdle from `deployability.py`. The flow feed adds a fourth family: the first
opposing sweep in the same name. A resting take-profit is filled on the real bar HIGH,
not at a modelled close.

Everything is scored through the same conventions as `stopping.py`: a 2% half-spread on
any exit at a close (nothing on a limit fill or at expiry), ticker-clustered CIs on the
paired difference against holding, fitted rules validated leave-one-expiry-cycle-out.

    python research/option_exit/real_marks.py            # full report, ~5 min
    python research/option_exit/real_marks.py --quick    # skip the LSMC and Gate 0

Outputs under data/option_exit/: real_state_daily.parquet (every decision bar's state),
real_marks_arms.parquet, real_marks_loo.parquet, mark_validation.parquet.
Report: out/option_exit/real_marks.txt.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE.parent / "sweep_events")]

import directional as dxn            # noqa: E402
import event_study as E              # noqa: E402
import stopping as ST                # noqa: E402
from backtest.data import load_bars  # noqa: E402

DATA = ROOT / "data"
OUT_DIR = ROOT / "out" / "option_exit"
OPT_BARS = DATA / "option_exit" / "option_bars_15min.parquet"
TZ = "America/New_York"
YEAR = 365.0
COST = 0.02                 # half-spread on an exit at a close, as in stopping.md
BUY_SIDES = ("ASK", "ABOVE_ASK")
DAILY_START = "2024-09-01"
SEED = 11

_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


# ------------------------------------------------------------- black-scholes (r = 0)
def bs_vec(S, K, tau, sig, is_call):
    """Vectorised Black-Scholes at r = 0 — the dashboard's convention (`exit_rules.bs_price`)."""
    S, tau, sig = np.asarray(S, float), np.asarray(tau, float), np.asarray(sig, float)
    intrinsic = np.maximum(S - K, 0.0) if is_call else np.maximum(K - S, 0.0)
    ok = (tau > 1e-7) & (sig > 0)
    sq = np.where(ok, sig * np.sqrt(np.maximum(tau, 1e-12)), 1.0)
    d1 = (np.log(S / K) + 0.5 * sig * sig * tau) / sq
    d2 = d1 - sq
    px = S * norm.cdf(d1) - K * norm.cdf(d2) if is_call else K * norm.cdf(-d2) - S * norm.cdf(-d1)
    return np.where(ok, px, intrinsic)


def bs_delta(S, K, tau, sig, is_call):
    sq = sig * np.sqrt(np.maximum(tau, 1e-12))
    d1 = (np.log(S / K) + 0.5 * sig * sig * np.maximum(tau, 1e-12)) / sq
    return norm.cdf(d1) if is_call else norm.cdf(d1) - 1.0


def bs_theta_day(S, K, tau, sig):
    """Theta per calendar day at r = 0 — identical for calls and puts."""
    tau = np.maximum(tau, 1e-12)
    d1 = (np.log(S / K) + 0.5 * sig * sig * tau) / (sig * np.sqrt(tau))
    return -(S * norm.pdf(d1) * sig) / (2 * np.sqrt(tau)) / YEAR


def implied_vol_vec(P, S, K, tau, is_call, lo=0.01, hi=5.0, iters=60):
    """Bisection, vectorised. NaN where the price is at or below intrinsic or tau ~ 0."""
    P, S, tau = np.asarray(P, float), np.asarray(S, float), np.asarray(tau, float)
    intrinsic = np.maximum(S - K, 0.0) if is_call else np.maximum(K - S, 0.0)
    ok = (P > intrinsic + 1e-4) & (tau > 1e-6)
    a = np.full(P.shape, lo)
    b = np.full(P.shape, hi)
    for _ in range(iters):
        m = 0.5 * (a + b)
        up = bs_vec(S, K, tau, m, is_call) > P
        b = np.where(up, m, b)
        a = np.where(up, a, m)
    iv = 0.5 * (a + b)
    iv[~ok] = np.nan
    iv[(iv >= hi - 1e-6) | (iv <= lo + 1e-6)] = np.nan
    return iv


def ffill(a: np.ndarray, initial: float) -> np.ndarray:
    out = np.array(a, float)
    last = initial
    for i in range(len(out)):
        if np.isnan(out[i]):
            out[i] = last
        else:
            last = out[i]
    return out


# ------------------------------------------------------------------------- loading
def occ_symbol(ticker, expiry, right, strike) -> str:
    root = ticker.replace(".", "").replace("/", "")
    return f"{root}{pd.Timestamp(expiry):%y%m%d}{'C' if right == 'CALL' else 'P'}{int(round(strike * 1000)):08d}"


def load_option_bars() -> dict[str, pd.DataFrame]:
    ob = pd.read_parquet(OPT_BARS)
    ob["ts"] = pd.to_datetime(ob["ts"], utc=True).dt.tz_convert(TZ).dt.tz_localize(None)
    return {k: g.sort_values("ts").reset_index(drop=True) for k, g in ob.groupby("occ")}


def load_daily(tickers) -> dict[str, pd.DataFrame]:
    """Daily bars for trailing realised vol and ATR, keyed by ticker, indexed by session date."""
    f = load_bars(sorted(set(tickers)), DAILY_START, timeframe="1Day").frame
    out = {}
    for sym, g in f.groupby(level="symbol"):
        d = g.droplevel("symbol").sort_index()
        idx = d.index.tz_convert(TZ).tz_localize(None).normalize() if d.index.tz is not None else d.index.normalize()
        d = d.set_axis(idx)
        lr = np.log(d["close"]).diff()
        d["rv20"] = lr.rolling(20).std() * np.sqrt(252)
        pc = d["close"].shift(1)
        tr = pd.concat([d["high"] - d["low"], (d["high"] - pc).abs(), (d["low"] - pc).abs()], axis=1).max(axis=1)
        d["atr14"] = tr.rolling(14).mean()
        out[sym] = d[["close", "rv20", "atr14"]]
    return out


def load_flow_triggers() -> dict[str, dict]:
    """Qualifying sweeps (the entry screen: >= $1M, |delta| 0.30-0.70, directional, not a fund),
    per ticker, as sorted timestamp arrays by direction and by (direction, lifted the offer)."""
    flow = dxn.load()
    trig = dxn.triggers(flow)
    buy = trig["tradeSideCode"].isin(BUY_SIDES)
    out = {}
    for tk, g in trig.groupby("ticker"):
        ts = g["entry_ts"].values.astype("datetime64[ns]")
        d = g["direction"].values
        b = buy.loc[g.index].values
        out[tk] = {
            "BULL": np.sort(ts[d == "BULL"]), "BEAR": np.sort(ts[d == "BEAR"]),
            "BULL_buy": np.sort(ts[(d == "BULL") & b]), "BEAR_buy": np.sort(ts[(d == "BEAR") & b]),
        }
    return out


# ------------------------------------------------------------------- the real path
def build_real_paths(trades: pd.DataFrame, bars: dict, obars: dict) -> dict[int, dict]:
    out = {}
    for t in trades.itertuples():
        b = bars.get(t.ticker)
        if b is None or pd.isna(t.entry_price) or pd.isna(t.entry_iv) or pd.isna(t.strike):
            continue
        ts = b["ts"].values
        i0 = int(np.searchsorted(ts, np.datetime64(t.confirm_ts)))
        end = pd.Timestamp(t.expiry) + pd.Timedelta(hours=16)
        j1 = int(np.searchsorted(ts, np.datetime64(end)))
        if j1 - i0 < 2:
            continue
        g_ts = ts[i0:j1]
        S = b["close"].values[i0:j1].astype(float)
        mins = (end - pd.to_datetime(g_ts)).total_seconds() / 60.0 - 15.0
        tau = np.maximum(0.0, mins) / (60 * 24 * YEAR)
        is_call = t.right == "CALL"
        K = float(t.strike)
        mark_bs = bs_vec(S, K, tau, float(t.entry_iv), is_call)
        gaps = np.diff(g_ts).astype("timedelta64[m]").astype(int) > 120
        sess = np.concatenate([[0], np.cumsum(gaps)])

        ob = obars.get(occ_symbol(t.ticker, t.expiry, t.right, t.strike))
        n = len(g_ts)
        close_k = np.full(n, np.nan)
        high_k = np.full(n, np.nan)
        vol_k = np.zeros(n)
        if ob is not None:
            ots = ob["ts"].values.astype("datetime64[ns]")
            pos = np.searchsorted(g_ts, ots)
            inside = pos < n
            exact = np.zeros(len(ots), bool)
            exact[inside] = g_ts[pos[inside]] == ots[inside]
            close_k[pos[exact]] = ob["c"].values[exact]
            high_k[pos[exact]] = ob["h"].values[exact]
            vol_k[pos[exact]] = ob["v"].values[exact]
        traded = ~np.isnan(close_k)
        iv = np.full(n, np.nan)
        if traded.any():
            iv[traded] = implied_vol_vec(close_k[traded], S[traded], K, tau[traded], is_call)
        iv_ff = ffill(iv, float(t.entry_iv))
        mark_last = ffill(close_k, float(t.entry_price))
        repriced = bs_vec(S, K, tau, iv_ff, is_call)
        use_trade = traded & ~np.isnan(iv)
        mark = np.where(use_trade, close_k, repriced)
        intrinsic = np.maximum(S - K, 0.0) if is_call else np.maximum(K - S, 0.0)
        mark = np.maximum(mark, intrinsic)
        stale = np.zeros(n, int)
        c = 10_000
        for k in range(n):
            c = 0 if traded[k] else c + 1
            stale[k] = c
        settle = (max(0.0, t.exit_spot - K) if is_call else max(0.0, K - t.exit_spot)) \
            if not pd.isna(t.exit_spot) else float(mark[-1])
        out[t.Index] = {
            "mark": mark, "mark_bs": mark_bs, "mark_last": mark_last, "iv": iv_ff, "iv_raw": iv,
            "traded": traded, "high": high_k, "vol": vol_k, "stale": stale,
            "sess": sess, "settle": settle, "entry": float(t.entry_price), "spot": S,
            "spot0": float(t.confirm_spot), "dir": 1 if t.direction == "BULL" else -1,
            "tau": tau, "ts": g_ts, "K": K, "is_call": is_call,
        }
    return out


# -------------------------------------------------------------------- the state
STATE_COLS = ["ret", "ret_last", "ret_bs", "tau", "tau_frac", "dte", "sess", "sig_sqrt_tau",
              "runmax", "dd", "spot_ret", "fav", "iv", "iv_rel", "rv20", "iv_rv", "hurdle_atr",
              "sess_high_ret", "opp_cum", "opp_buy_cum", "same_cum", "stale", "traded_sess", "delta"]
CI = {c: k for k, c in enumerate(STATE_COLS)}


def prepare_real(paths: dict, trades: pd.DataFrame, daily: dict, flow: dict, idx) -> dict:
    """Decision bars (session closes) and the state at each, per trade."""
    out = {}
    for i in idx:
        p, t = paths[i], trades.loc[i]
        d = ST.decision_idx(p, "daily")
        entry, mark, sess, tau = p["entry"], p["mark"], p["sess"], p["tau"]
        ret = mark[d] / entry - 1.0
        runmax = np.maximum.accumulate(mark)[d] / entry - 1.0
        dates = pd.to_datetime(p["ts"][d]).normalize()
        dly = daily.get(t.ticker)
        if dly is not None:
            rv20 = np.array([dly["rv20"].asof(x) for x in dates], float)
            atr = np.array([dly["atr14"].asof(x) for x in dates], float)
        else:
            rv20 = np.full(len(d), np.nan)
            atr = np.full(len(d), np.nan)
        iv = p["iv"][d]
        S = p["spot"][d]
        theta = bs_theta_day(S, p["K"], tau[d], iv)
        delta = bs_delta(S, p["K"], tau[d], iv, p["is_call"])
        with np.errstate(divide="ignore", invalid="ignore"):
            hurdle = np.abs(theta) / np.maximum(np.abs(delta), 1e-6) / atr
            iv_rv = iv / rv20
        sess_high = np.array([np.nanmax(p["high"][sess == sess[k]]) if np.any(p["traded"][sess == sess[k]]) else np.nan
                              for k in d])
        traded_sess = np.array([p["traded"][sess == sess[k]].any() for k in d], float)
        fl = flow.get(t.ticker, {})
        opp = "BEAR" if t.direction == "BULL" else "BULL"
        bar_close = p["ts"][d] + np.timedelta64(15, "m")
        own = np.datetime64(t.entry_ts)

        def cum(arr):
            return np.searchsorted(arr, bar_close, side="right").astype(float) if len(arr) else np.zeros(len(d))

        same_arr = fl.get(t.direction, np.array([], "datetime64[ns]"))
        same_arr = same_arr[(same_arr != own) & (same_arr > np.datetime64(t.confirm_ts))]
        opp_arr = fl.get(opp, np.array([], "datetime64[ns]"))
        opp_arr = opp_arr[opp_arr > np.datetime64(t.confirm_ts)]
        opp_buy_arr = fl.get(opp + "_buy", np.array([], "datetime64[ns]"))
        opp_buy_arr = opp_buy_arr[opp_buy_arr > np.datetime64(t.confirm_ts)]
        Xm = np.column_stack([
            ret, p["mark_last"][d] / entry - 1.0, p["mark_bs"][d] / entry - 1.0,
            tau[d], tau[d] / max(tau[0], 1e-12), tau[d] * YEAR, sess[d].astype(float),
            float(t.entry_iv) * np.sqrt(tau[d]), runmax, runmax - ret,
            S / p["spot0"] - 1.0, p["dir"] * (S / p["spot0"] - 1.0),
            iv, iv / float(t.entry_iv) - 1.0, rv20, iv_rv, hurdle,
            sess_high / entry - 1.0, cum(opp_arr), cum(opp_buy_arr), cum(same_arr),
            p["stale"][d].astype(float), traded_sess, delta,
        ])
        out[i] = (d, Xm, STATE_COLS)
    return out


def state_frame(prep: dict, trades: pd.DataFrame, paths: dict) -> pd.DataFrame:
    rows = []
    for i, (d, Xm, cols) in prep.items():
        t = trades.loc[i]
        f = pd.DataFrame(Xm, columns=cols)
        f.insert(0, "k", np.arange(len(d)))
        f.insert(0, "date", pd.to_datetime(paths[i]["ts"][d]).normalize())
        f.insert(0, "cycle", str(t.expiry))
        f.insert(0, "direction", t.direction)
        f.insert(0, "side", t.side)
        f.insert(0, "ticker", t.ticker)
        f.insert(0, "idx", i)
        rows.append(f)
    return pd.concat(rows, ignore_index=True)


# ------------------------------------------------------------------- policies
# A stepper returns False (hold), True (sell at this close, pay the half-spread), or a
# float (a resting limit filled intraday at that gross return, no spread paid).
def hold():
    def make():
        return lambda s, k: False
    return make


def tp_close(tp):
    def make():
        return lambda s, k: s["ret"] >= tp / 100
    return make


def tp_limit(tp):
    """GTC sell limit at entry x (1 + tp). Fills only if a real bar traded THROUGH it."""
    def make():
        return lambda s, k: (tp / 100) if (not np.isnan(s["sess_high_ret"]) and s["sess_high_ret"] > tp / 100 + 1e-9) else False
    return make


def time_dte(dte):
    def make():
        return lambda s, k: s["dte"] <= dte
    return make


def iv_crush(frac):
    def make():
        return lambda s, k: s["iv_rel"] <= -frac
    return make


def iv_rich(ratio):
    def make():
        return lambda s, k: (not np.isnan(s["iv_rv"])) and s["iv_rv"] >= ratio
    return make


def hurdle(max_atr):
    def make():
        return lambda s, k: (not np.isnan(s["hurdle_atr"])) and s["hurdle_atr"] > max_atr
    return make


def flow_rev(buy_only=False):
    key = "opp_buy_cum" if buy_only else "opp_cum"

    def make():
        return lambda s, k: s[key] >= 1
    return make


def trail(arm_at, give_back):
    """Once up `arm_at`, sell if the drawdown from the running peak exceeds `give_back`."""
    def make():
        return lambda s, k: s["runmax"] >= arm_at / 100 and s["dd"] >= give_back / 100
    return make


def stop(sl):
    def make():
        return lambda s, k: s["ret"] <= -sl / 100
    return make


def any_of(*factories):
    """First non-False answer wins, in the order given — put limit fills first."""
    def make():
        steps = [f() for f in factories]

        def step(s, k):
            for st in steps:
                r = norm_answer(st(s, k))
                if r is not False:
                    return r
            return False
        return step
    return make


def norm_answer(r):
    """A stepper's answer, normalised. `np.bool_(True) is True` is False in Python, so a
    comparison on a numpy float would otherwise be booked as a limit fill at +100%."""
    if r is None:
        return False
    if isinstance(r, (bool, np.bool_)):
        return bool(r)
    return float(r)


# ------------------------------------------------------------------- evaluate
class Row:
    """A state row addressed by column name without building a dict per bar.
    `evaluate` is called hundreds of times across a grid search; the dict was the cost."""
    __slots__ = ("x",)

    def __init__(self, x):
        self.x = x

    def __getitem__(self, c):
        return self.x[CI[c]]


def evaluate(paths, trades, idx, prep, make_policy, cost=COST) -> pd.DataFrame:
    rows = []
    tk = trades["ticker"]; dn = trades["direction"]; ex = trades["expiry"].astype(str)
    for i in idx:
        p = paths[i]
        d, Xm, cols = prep[i]
        step = make_policy()
        out = None
        for k in range(len(d)):
            s = Row(Xm[k])
            r = norm_answer(step(s, k))
            if r is False:
                continue
            if r is True:
                net = (1.0 + float(s["ret"])) * (1.0 - cost) - 1.0
                reason = "close"
            else:
                net = float(r)
                reason = "limit"
            out = {"ret": net, "reason": reason, "k": k, "sessions": int(p["sess"][d[k]])}
            break
        if out is None:
            out = {"ret": p["settle"] / p["entry"] - 1.0, "reason": "expiry", "k": len(d), "sessions": int(p["sess"][-1])}
        rows.append({"idx": i, "ticker": tk[i], "direction": dn[i], "cycle": ex[i],
                     "entry": p["entry"], **out})
    return pd.DataFrame(rows)


def oracle(paths, trades, idx, prep) -> float:
    best = []
    for i in idx:
        p = paths[i]
        d = prep[i][0]
        best.append(max(float((p["mark"][d] / p["entry"] - 1.0).max()), p["settle"] / p["entry"] - 1.0))
    return float(np.mean(best))


def arm_table(paths, trades, idx, prep, arms, label) -> pd.DataFrame:
    base = evaluate(paths, trades, idx, prep, hold())
    orc = oracle(paths, trades, idx, prep)
    rows = []
    for name, pol in arms:
        r = evaluate(paths, trades, idx, prep, pol)
        dlt, lo, hi = ST.paired_cluster_ci(r, base)
        j = r.set_index("idx").ret - base.set_index("idx").ret
        cyc = r.set_index("idx").cycle
        by_cycle = j.groupby(cyc).mean()
        ex_mu = (j[r.set_index("idx").ticker != "MU"]).mean()
        rows.append(dict(population=label, arm=name, n=len(r), mean=r.ret.mean(), median=r.ret.median(),
                         win=(r.ret > 0).mean(), vs_hold=dlt, lo=lo, hi=hi, ex_mu_vs_hold=ex_mu,
                         cycles_pos=int((by_cycle > 0).sum()), cycles=len(by_cycle),
                         p_exit=(r.reason != "expiry").mean(), p_limit=(r.reason == "limit").mean(),
                         hold_sess=r.sessions.mean(), pct_oracle=r.ret.mean() / orc if orc else np.nan,
                         bull_vs_hold=j[r.set_index("idx").direction == "BULL"].mean(),
                         bear_vs_hold=j[r.set_index("idx").direction == "BEAR"].mean()))
    return pd.DataFrame(rows)


def print_arms(df: pd.DataFrame, orc: float):
    say(f"  oracle (perfect foresight at a close) {orc:+.1%}")
    say(f"  {'arm':<34}{'mean':>8}{'win':>6}{'exit%':>7}{'sess':>6}{'vs hold':>9}{'95% CI (ticker)':>22}"
        f"{'ex-MU':>8}{'cyc+':>7}{'BULL':>8}{'BEAR':>8}")
    for r in df.itertuples():
        star = " *" if r.lo > 0 else ("  " if r.hi > 0 else " x")
        say(f"  {r.arm:<34}{r.mean:>+8.1%}{r.win:>6.0%}{r.p_exit:>7.0%}{r.hold_sess:>6.1f}{r.vs_hold:>+9.1%}"
            f"   [{r.lo:+.1%}, {r.hi:+.1%}]{star}{r.ex_mu_vs_hold:>+8.1%}{r.cycles_pos:>4d}/{r.cycles:<2d}"
            f"{r.bull_vs_hold:>+8.1%}{r.bear_vs_hold:>+8.1%}")


# ------------------------------------------------------------------------ LSMC
LSMC_BASIS = ["ret", "sig_sqrt_tau", "dd", "iv_rel", "iv_rv", "fav"]


def basis(X):
    ret, sst, dd, ivr, ivrv, fav = (X[:, CI[c]] for c in LSMC_BASIS)
    ivrv = np.nan_to_num(ivrv, nan=1.0)
    return np.column_stack([np.ones_like(ret), ret, ret**2, ret**3, sst, dd, ret * sst, ivr, ivr * ret, ivrv, fav])


def fit_lsmc(prep, paths, idx, cost=COST, min_n=40, ridge=1e-4):
    V = {i: paths[i]["settle"] / paths[i]["entry"] - 1.0 for i in idx}
    M = max(len(prep[i][0]) for i in idx)
    betas, tau_at = {}, {}
    for m in range(1, M + 1):
        ids = [i for i in idx if len(prep[i][0]) >= m]
        if len(ids) < min_n:
            continue
        rows = np.array([prep[i][1][len(prep[i][0]) - m] for i in ids])
        X = basis(rows)
        y = np.array([V[i] for i in ids])
        beta = np.linalg.solve(X.T @ X + ridge * np.eye(X.shape[1]), X.T @ y)
        imm = (1.0 + rows[:, CI["ret"]]) * (1.0 - cost) - 1.0
        sell = imm > X @ beta
        for i, s_, v in zip(ids, sell, imm):
            if s_:
                V[i] = v
        betas[m], tau_at[m] = beta, float(rows[:, CI["tau"]].mean())
    return betas, tau_at


def lsmc_policy(betas, tau_at, cost=COST):
    ms = sorted(betas)
    taus = np.array([tau_at[m] for m in ms])

    def make():
        def step(s, k):
            m = ms[int(np.argmin(np.abs(taus - s["tau"])))]
            row = np.array([[s[c] for c in STATE_COLS]])
            C = (basis(row) @ betas[m])[0]
            return (1.0 + s["ret"]) * (1.0 - cost) - 1.0 > C
        return step
    return make


def loo_lsmc(paths, trades, idx, prep) -> pd.DataFrame:
    exp = trades.loc[idx, "expiry"].astype(str)
    rows = []
    for c in sorted(exp.unique()):
        tr = [i for i in idx if exp[i] != c]
        te = [i for i in idx if exp[i] == c]
        if len(te) < 10:
            continue
        b, t_ = fit_lsmc(prep, paths, tr)
        pol = lsmc_policy(b, t_)
        r_pol = evaluate(paths, trades, te, prep, pol)
        r_hold = evaluate(paths, trades, te, prep, hold())
        r_tp = evaluate(paths, trades, te, prep, tp_limit(30))
        ins = evaluate(paths, trades, tr, prep, pol).ret.mean() - evaluate(paths, trades, tr, prep, hold()).ret.mean()
        rows.append(dict(held_out=c, n=len(te), in_sample_vs_hold=ins, oos_lsmc=r_pol.ret.mean(),
                         oos_hold=r_hold.ret.mean(), oos_tp30=r_tp.ret.mean(),
                         lsmc_vs_hold=r_pol.ret.mean() - r_hold.ret.mean(),
                         lsmc_vs_tp30=r_pol.ret.mean() - r_tp.ret.mean(), p_exit=(r_pol.reason != "expiry").mean()))
    return pd.DataFrame(rows)


def gate0(paths, trades, idx, prep, candidates=tuple(range(10, 310, 10))) -> pd.DataFrame:
    """One free parameter — the best resting take-profit — fitted on all cycles but one."""
    exp = trades.loc[idx, "expiry"].astype(str)
    rows = []
    for c in sorted(exp.unique()):
        tr = [i for i in idx if exp[i] != c]
        te = [i for i in idx if exp[i] == c]
        if len(te) < 10:
            continue
        best, best_m = None, -np.inf
        for tp in candidates:
            m = evaluate(paths, trades, tr, prep, tp_limit(tp)).ret.mean()
            if m > best_m:
                best, best_m = tp, m
        oos = evaluate(paths, trades, te, prep, tp_limit(best)).ret.mean()
        h = evaluate(paths, trades, te, prep, hold()).ret.mean()
        rows.append(dict(held_out=c, n=len(te), fitted_tp=best, in_sample=best_m, oos=oos, oos_hold=h, vs_hold=oos - h))
    return pd.DataFrame(rows)


# -------------------------------------------------------------- mark validation
def validate_marks(paths, trades, idx) -> pd.DataFrame:
    """Where the contract actually traded, how far was the frozen-IV mark from the print?"""
    rows = []
    for i in idx:
        p = paths[i]
        tr = p["traded"] & ~np.isnan(p["iv_raw"])
        if tr.sum() < 2:
            continue
        ks = np.flatnonzero(tr)
        ks = ks[ks > 0]
        for k in ks:
            rows.append(dict(idx=i, sess=int(p["sess"][k]), dte=p["tau"][k] * YEAR,
                             err=p["mark_bs"][k] / p["mark"][k] - 1.0,
                             iv_rel=p["iv_raw"][k] / float(trades.loc[i, "entry_iv"]) - 1.0,
                             moneyness=p["dir"] * (p["spot"][k] / p["spot0"] - 1.0),
                             cycle=str(trades.loc[i, "expiry"])))
    return pd.DataFrame(rows)


def bucket(s):
    return pd.cut(s, [-1, 0, 2, 5, 10, 20, 1000], labels=["0", "1-2", "3-5", "6-10", "11-20", "20+"])


# ------------------------------------------------------------------------ main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="skip Gate 0 and the LSMC")
    a = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (DATA / "option_exit").mkdir(parents=True, exist_ok=True)

    trades = pd.read_parquet(ST.TRADES)
    trades = trades[trades.simulable]
    bars = E.load_bars()
    obars = load_option_bars()
    say(f"{len(trades)} simulable trades · {len(obars)} contracts with traded bars")
    paths = build_real_paths(trades, bars, obars)
    idx_all = sorted(paths)
    idx_buy = [i for i in idx_all if trades.loc[i, "side"] in BUY_SIDES]
    say(f"{len(idx_all)} real paths built · {len(idx_buy)} on the buy side (ASK / ABOVE_ASK — the standing entry rule)")

    # the BS mark must reproduce the dashboard's path exactly, or nothing downstream reconciles
    ref = ST.load(bars)[2]
    worst = max(np.abs(paths[i]["mark_bs"] - ref[i]["mark"]).max() for i in idx_all if i in ref)
    say(f"frozen-IV mark reproduces exit_rules.build_paths: max |diff| {worst:.2e}")

    daily = load_daily(trades.loc[idx_all, "ticker"])
    flow = load_flow_triggers()
    prep = prepare_real(paths, trades, daily, flow, idx_all)
    sf = state_frame(prep, trades, paths)
    sf.to_parquet(DATA / "option_exit" / "real_state_daily.parquet", index=False)

    # ---------------------------------------------------------------- §1 marks
    say("\n=== 1. How wrong was the frozen-IV mark? (bars where the contract actually traded) ===")
    mv = validate_marks(paths, trades, idx_all)
    mv.to_parquet(DATA / "option_exit" / "mark_validation.parquet", index=False)
    mv["bucket"] = bucket(mv.sess)
    g = mv.groupby("bucket", observed=True).agg(n=("err", "size"), med_err=("err", "median"),
                                                p25=("err", lambda x: x.quantile(.25)), p75=("err", lambda x: x.quantile(.75)),
                                                bs_above=("err", lambda x: (x > 0).mean()), med_iv_rel=("iv_rel", "median"))
    say("  sessions since entry · frozen-IV mark / traded print − 1 · share where BS mark is ABOVE the print · IV vs entry")
    say(g.to_string(float_format=lambda x: f"{x:+.3f}"))
    liq = sf.groupby("idx").traded_sess.mean()
    say(f"\n  liquidity: median share of sessions with at least one print {liq.median():.0%} · "
        f"{(liq < 0.5).mean():.0%} of trades trade on fewer than half their sessions · "
        f"median staleness at a close {sf.stale.median():.0f} bars")
    say("\n  IV path after entry, median iv / entry_iv − 1 at the session close, by sessions since entry:")
    sf["bucket"] = bucket(sf.sess)
    say(sf.groupby("bucket", observed=True).iv_rel.describe(percentiles=[.25, .5, .75])[["count", "25%", "50%", "75%"]]
        .to_string(float_format=lambda x: f"{x:+.3f}"))
    say("\n  by cycle, median IV change at 5 sessions and share of trades whose IV fell 20%+ at any close:")
    s5 = sf[sf.sess == 5].groupby("cycle").iv_rel.median()
    crush = sf.groupby(["cycle", "idx"]).iv_rel.min().groupby("cycle").apply(lambda x: (x <= -0.2).mean())
    say(pd.DataFrame({"iv_rel_5": s5, "crushed_20": crush}).to_string(float_format=lambda x: f"{x:+.3f}"))
    both = sf.groupby("idx").agg(real=("ret", "max"), bs=("ret_bs", "max"))
    say(f"\n  did +30% ever print at a close?  real path {(both.real >= .3).mean():.0%} · frozen-IV path {(both.bs >= .3).mean():.0%}"
        f" · agree on {((both.real >= .3) == (both.bs >= .3)).mean():.0%} of trades")
    hi = sf.groupby("idx").sess_high_ret.max()
    say(f"  a resting +30% limit traded THROUGH on the real bars on {(hi > .3).mean():.0%} of trades (+50%: {(hi > .5).mean():.0%}, +100%: {(hi > 1).mean():.0%})")

    # ---------------------------------------------------------------- §2 arms
    arms = [
        ("hold to expiry", hold()),
        ("TP +30% at a close (old convention)", tp_close(30)),
        ("TP +30% resting limit", tp_limit(30)),
        ("TP +50% resting limit", tp_limit(50)),
        ("TP +100% resting limit", tp_limit(100)),
        ("time stop 21 DTE", time_dte(21)),
        ("time stop 10 DTE", time_dte(10)),
        ("IV crush 10% below entry", iv_crush(0.10)),
        ("IV crush 20% below entry", iv_crush(0.20)),
        ("IV rich: IV/RV20 >= 1.25", iv_rich(1.25)),
        ("IV rich: IV/RV20 >= 1.50", iv_rich(1.50)),
        ("theta hurdle > 0.25 ATR", hurdle(0.25)),
        ("opposing $1M sweep, any side", flow_rev(False)),
        ("opposing $1M sweep, lifted offer", flow_rev(True)),
        ("trail: armed +30%, give back 30%", trail(30, 30)),
        ("stop −50%", stop(50)),
        ("TP30 limit + 21 DTE", any_of(tp_limit(30), time_dte(21))),
        ("TP30 limit + IV crush 20%", any_of(tp_limit(30), iv_crush(0.20))),
        ("TP30 limit + opposing sweep", any_of(tp_limit(30), flow_rev(False))),
        ("TP30 limit + 21 DTE + opp sweep", any_of(tp_limit(30), time_dte(21), flow_rev(False))),
        ("TP50 limit + 21 DTE + IV crush 20%", any_of(tp_limit(50), time_dte(21), iv_crush(0.20))),
    ]
    tables = []
    for label, idx in (("all ISO", idx_all), ("buy-side", idx_buy)):
        say(f"\n=== 2. Exit arms on REAL marks · {label} · n={len(idx)} · 2% half-spread at a close, none on a limit fill ===")
        say("  (* = clustered CI clear of zero vs hold; x = CI entirely below zero; cyc+ = cycles where the arm beat holding)")
        t = arm_table(paths, trades, idx, prep, arms, label)
        print_arms(t, oracle(paths, trades, idx, prep))
        tables.append(t)
    arms_df = pd.concat(tables, ignore_index=True)
    arms_df.to_parquet(DATA / "option_exit" / "real_marks_arms.parquet", index=False)

    say("\n=== 2b. The same unfitted arms on the FROZEN-IV path, buy-side — how much did the mark change the answer? ===")
    prep_bs = {}
    for i in idx_buy:
        d, Xm, cols = prep[i]
        X2 = Xm.copy()
        X2[:, CI["ret"]] = Xm[:, CI["ret_bs"]]
        X2[:, CI["runmax"]] = np.maximum.accumulate(X2[:, CI["ret"]])
        X2[:, CI["dd"]] = X2[:, CI["runmax"]] - X2[:, CI["ret"]]
        X2[:, CI["sess_high_ret"]] = X2[:, CI["ret"]]          # no real highs on a modelled path
        prep_bs[i] = (d, X2, cols)
    paths_bs = {i: {**paths[i], "mark": paths[i]["mark_bs"]} for i in idx_buy}
    t_bs = arm_table(paths_bs, trades, idx_buy, prep_bs,
                     [a_ for a_ in arms if "IV" not in a_[0] and "hurdle" not in a_[0]], "buy-side frozen IV")
    print_arms(t_bs, oracle(paths_bs, trades, idx_buy, prep_bs))

    if a.quick:
        (OUT_DIR / "real_marks.txt").write_text("\n".join(_report))
        return 0

    # ---------------------------------------------------------------- §3 fitted
    for label, idx in (("all ISO", idx_all), ("buy-side", idx_buy)):
        say(f"\n=== 3. GATE 0 on real marks · {label} · best resting take-profit fitted leave-one-cycle-out ===")
        g0 = gate0(paths, trades, idx, prep)
        say(g0.to_string(index=False, float_format=lambda x: f"{x:+.3f}"))
        flips = int(((g0.in_sample > g0.oos_hold) & (g0.vs_hold < 0)).sum())
        say(f"  fitted level range {g0.fitted_tp.min():.0f}%–{g0.fitted_tp.max():.0f}% · "
            f"beat hold in {(g0.vs_hold > 0).sum()}/{len(g0)} held-out cycles · mean vs hold {g0.vs_hold.mean():+.3f}")
        g0.to_parquet(DATA / "option_exit" / f"real_marks_gate0_{label.replace(' ', '_').replace('-', '_')}.parquet", index=False)

    say(f"\n=== 4. LSMC on real marks with the IV path in the basis · all ISO · leave one cycle out ===")
    say(f"  basis: {LSMC_BASIS} (+ powers and interactions) · 2% cost at a close")
    lo = loo_lsmc(paths, trades, idx_all, prep)
    say(lo.to_string(index=False, float_format=lambda x: f"{x:+.3f}"))
    say(f"  mean held-out LSMC vs hold {lo.lsmc_vs_hold.mean():+.3f} · positive in {(lo.lsmc_vs_hold > 0).sum()}/{len(lo)} cycles"
        f" · mean in-sample vs hold {lo.in_sample_vs_hold.mean():+.3f} (the gap is the overfit)")
    say(f"  mean held-out LSMC vs resting TP30 {lo.lsmc_vs_tp30.mean():+.3f} · positive in {(lo.lsmc_vs_tp30 > 0).sum()}/{len(lo)}")
    lo.to_parquet(DATA / "option_exit" / "real_marks_loo.parquet", index=False)

    say(f"\n=== 4b. LSMC · buy-side only · leave one cycle out ===")
    lob = loo_lsmc(paths, trades, idx_buy, prep)
    say(lob.to_string(index=False, float_format=lambda x: f"{x:+.3f}"))
    say(f"  mean held-out LSMC vs hold {lob.lsmc_vs_hold.mean():+.3f} · positive in {(lob.lsmc_vs_hold > 0).sum()}/{len(lob)} cycles")
    lob.to_parquet(DATA / "option_exit" / "real_marks_loo_buy.parquet", index=False)

    (OUT_DIR / "real_marks.txt").write_text("\n".join(_report))
    say(f"\nreport -> {OUT_DIR / 'real_marks.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
