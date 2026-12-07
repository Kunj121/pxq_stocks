"""TQQQ 30-DTE cash-secured-put engine: indicators, option maths, two data layers.

The real layer prices every contract off Alpaca's traded daily bars (2024-01-18 on);
the proxy layer prices Black-Scholes at an implied vol mapped from VIX, so the same
rules can be read back to 2016. Spec: tqqq_csp.md.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from backtest.data import load_bars  # noqa: E402

DATA = ROOT / "data" / "tqqq_csp"
#: TQQQ forward splits inside the option-bar window. OCC turns one $100 put into two $50
#: puts on a 2:1; the position's per-share prices halve and the symbol changes.
SPLITS = {pd.Timestamp("2025-11-20"): 2.0}
OPT_BARS = DATA / "option_bars_1Day.parquet"
EARN = DATA / "megacap_earnings.parquet"
VIX_CSV = ROOT / "research" / "regime_detection" / "raw" / "vix_history.csv"
YEAR = 365.0


# ----------------------------------------------------------------------------- option maths
def bs_put(S, K, T, iv, r=0.0):
    S, K, T, iv = (np.asarray(x, dtype=float) for x in (S, K, T, iv))
    T = np.maximum(T, 1e-9)
    d1 = (np.log(S / K) + (r + 0.5 * iv**2) * T) / (iv * np.sqrt(T))
    d2 = d1 - iv * np.sqrt(T)
    return K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)


def implied_vol_put(price, S, K, T, lo=0.01, hi=5.0, n=60):
    """Vectorised bisection; NaN where the price is below intrinsic or above the strike."""
    price, S, K, T = (np.asarray(x, dtype=float) for x in (price, S, K, T))
    intrinsic = np.maximum(K - S, 0)
    ok = (price > intrinsic + 1e-6) & (price < K) & (T > 0)
    a = np.full_like(price, lo)
    b = np.full_like(price, hi)
    for _ in range(n):
        m = 0.5 * (a + b)
        pm = bs_put(S, K, T, m)
        up = pm < price
        a = np.where(up, m, a)
        b = np.where(up, b, m)
    out = 0.5 * (a + b)
    return np.where(ok, out, np.nan)


def strike_for_yield(S, T, iv, target=0.05):
    """The lowest strike at or below spot whose Black-Scholes put pays `target` of the strike."""
    if bs_put(S, S, T, iv) / S < target:
        return np.nan
    lo, hi = 0.2 * S, S
    for _ in range(60):
        m = 0.5 * (lo + hi)
        if bs_put(S, m, T, iv) / m < target:
            lo = m
        else:
            hi = m
    return hi


# ----------------------------------------------------------------------------- indicators
def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn)


def ichimoku(high: pd.Series, low: pd.Series, t=9, k=26, s=52) -> pd.DataFrame:
    mid = lambda n: (high.rolling(n).max() + low.rolling(n).min()) / 2
    tenkan, kijun = mid(t), mid(k)
    span_a_lead = (tenkan + kijun) / 2          # computed today, plotted 26 ahead
    span_b_lead = mid(s)
    out = pd.DataFrame({"tenkan": tenkan, "kijun": kijun,
                        "span_a": span_a_lead.shift(k), "span_b": span_b_lead.shift(k)})
    out["green"] = out.span_a > out.span_b                 # the cloud under today's bar
    out["green_lead"] = span_a_lead > span_b_lead          # the cloud 26 bars ahead
    out["above_cloud"] = (low > out[["span_a", "span_b"]].max(axis=1))
    return out


# ----------------------------------------------------------------------------- inputs
def load_inputs(start="2016-01-04") -> pd.DataFrame:
    adj = load_bars(["TQQQ", "QQQ"], start=start, timeframe="1Day", adjustment="all", session="regular")
    raw = load_bars(["TQQQ"], start=start, timeframe="1Day", adjustment="raw", session="regular")
    idx = adj.close.index.normalize().tz_localize(None)
    df = pd.DataFrame({"o": adj.open["TQQQ"].values, "h": adj.high["TQQQ"].values,
                       "l": adj.low["TQQQ"].values, "c": adj.close["TQQQ"].values,
                       "qqq": adj.close["QQQ"].values}, index=idx)
    r = raw.close["TQQQ"]
    r.index = r.index.normalize().tz_localize(None)
    df["raw"] = r.reindex(idx)
    vix = pd.read_csv(VIX_CSV)
    vix["DATE"] = pd.to_datetime(vix.DATE)
    df["vix"] = vix.set_index("DATE").CLOSE.reindex(idx).ffill() / 100.0
    df["rsi"] = rsi(df.c)
    df = df.join(ichimoku(df.h, df.l))
    df["red"] = df.c < df.c.shift(1)
    e = pd.read_parquet(EARN)
    weeks = set(e.filed.dt.to_period("W-SUN"))
    df["earn_week"] = pd.Series(idx.to_period("W-SUN"), index=idx).isin(weeks)
    df["month"] = idx.to_period("M")
    return df


# ----------------------------------------------------------------------------- real chain
class RealChain:
    """Daily bars of TQQQ puts, keyed by (date, expiry) and by contract."""

    def __init__(self, path: Path = OPT_BARS):
        o = pd.read_parquet(path)
        o["ts"] = pd.to_datetime(o.ts)
        o["expiry"] = pd.to_datetime(o.expiry)
        self.bars = o.set_index(["occ", "ts"]).sort_index()
        self.by_day = {d: g for d, g in o.groupby("ts")}
        self.expiries = np.array(sorted(o.expiry.unique()), dtype="datetime64[ns]")
        self._empty = o.iloc[0:0]
        self.first, self.last_expiry = o.ts.min(), o.expiry.max()

    def expiry_for(self, date: pd.Timestamp, lo=25, hi=35, target=30):
        dte = (self.expiries - np.datetime64(date)) / np.timedelta64(1, "D")
        ok = (dte >= lo) & (dte <= hi)
        if not ok.any():
            return None
        i = np.argmin(np.abs(dte - target) + np.where(ok, 0, 1e9))
        return pd.Timestamp(self.expiries[i])

    def chain(self, date, expiry) -> pd.DataFrame:
        g = self.by_day.get(date)
        if g is None:
            return self._empty
        return g[g.expiry == expiry].sort_values("strike")

    def bar(self, occ: str, date: pd.Timestamp):
        try:
            return self.bars.loc[(occ, date)]
        except KeyError:
            return None


def occ_symbol(expiry, strike):
    return f"TQQQ{pd.Timestamp(expiry):%y%m%d}P{int(round(strike * 1000)):08d}"


# ----------------------------------------------------------------------------- simulation
@dataclass
class Params:
    equity0: float = 15_000.0
    target_yield: float = 0.05        # premium / strike
    take_profit: float = 0.50         # buy back at this fraction of the sale price
    iv_min: float = 0.50
    rsi_max: float = 50.0
    max_pos_frac: float = 0.30        # one position's collateral / equity
    max_deployed_frac: float = 0.70   # 1 - cash floor
    max_per_month: int = 3
    half_spread: float = 0.03         # $/share on the opening sale
    commission: float = 0.65          # $/contract/leg
    dte_lo: int = 25
    dte_hi: int = 35
    use_cloud: bool = True
    cloud_col: str = "green"          # or green_lead / above_cloud
    use_rsi: bool = True
    use_red: bool = True
    use_iv: bool = True
    use_earnings: bool = True
    wheel: bool = False
    exit_on: str = "low"              # real layer: 'low' (resting limit) or 'close'
    fractional: bool = False
    min_one_contract: bool = True     # real layer: allow 1 contract above the 30% cap if it fits in 70%
    iv_map: tuple = (-0.030, 3.80)    # proxy: IV of the strike sold = a + b * vix (calibrate.py, iv_sel)
    iv_filter_map: tuple = (0.155, 2.40)  # proxy: at-the-money IV for rule 6 (calibrate.py, iv_atm)
    mark_iv_map: tuple | None = None  # proxy: map for marking (defaults to iv_map)


@dataclass
class Position:
    occ: str
    expiry: pd.Timestamp
    strike: float
    n: float
    sale: float          # gross sale price per share
    credit: float        # net of half-spread
    entry: pd.Timestamp
    iv_entry: float
    last_iv: float
    spot_entry: float


def simulate(df: pd.DataFrame, p: Params, mode: str, start, end, chain: RealChain | None = None) -> dict:
    d = df.loc[start:end]
    cash = p.equity0
    positions: list[Position] = []
    shares: list[tuple[float, float, float]] = []   # (n_shares, strike, cost)
    trades, eq_rows = [], []
    month_count: dict[pd.Period, int] = {}
    flags = {"cap_breach": 0, "no_strike": 0, "no_expiry": 0, "setups": 0, "blocked_capital": 0, "blocked_month": 0}
    spot_col = "raw" if mode == "real" else "c"

    for date, row in d.iterrows():
        S = row[spot_col]
        if np.isnan(S):
            continue
        vix = row.vix
        iv_mark = (p.mark_iv_map or p.iv_map)[0] + (p.mark_iv_map or p.iv_map)[1] * vix

        # 0. corporate actions (real layer: contracts are in raw-price terms)
        if mode == "real" and date in SPLITS:
            f = SPLITS[date]
            for pos in positions:
                pos.strike /= f; pos.n *= f; pos.sale /= f; pos.credit /= f
                pos.spot_entry /= f; pos.occ = occ_symbol(pos.expiry, pos.strike)
            shares = [(n_sh * f, k / f, cost / f) for n_sh, k, cost in shares]

        # 1. mark and manage open positions
        still = []
        for pos in positions:
            T = (pos.expiry - date).days / YEAR
            bar = chain.bar(pos.occ, date) if mode == "real" else None
            if date >= pos.expiry:
                intrinsic = max(pos.strike - S, 0.0)
                if p.wheel and intrinsic > 0:
                    cash -= pos.strike * 100 * pos.n
                    shares.append((100 * pos.n, pos.strike, pos.strike - pos.credit))
                    pnl = pos.credit * 100 * pos.n - p.commission * pos.n
                    how = "assigned"
                else:
                    cash -= intrinsic * 100 * pos.n
                    pnl = (pos.credit - intrinsic) * 100 * pos.n - p.commission * pos.n
                    how = "expired_itm" if intrinsic > 0 else "expired_otm"
                trades.append(_trade(pos, date, intrinsic, pnl, how, S))
                continue
            if mode == "real":
                if bar is not None:
                    mark, low = float(bar.c), float(bar.l)
                    iv = implied_vol_put(mark, S, pos.strike, T)
                    if not np.isnan(iv):
                        pos.last_iv = float(iv)
                else:
                    mark = float(bs_put(S, pos.strike, T, pos.last_iv))
                    low = np.inf
                trigger = low if p.exit_on == "low" else mark
            else:
                mark = float(bs_put(S, pos.strike, T, iv_mark))
                trigger = mark
            tp = p.take_profit * pos.sale
            if trigger <= tp:
                cash -= tp * 100 * pos.n + p.commission * pos.n
                pnl = (pos.credit - tp) * 100 * pos.n - 2 * p.commission * pos.n
                trades.append(_trade(pos, date, tp, pnl, "take_profit", S))
                continue
            pos.mark = mark
            still.append(pos)
        positions = still

        # 2. wheel: sell assigned shares once price is back at the strike
        keep = []
        for n_sh, k, cost in shares:
            if S >= k:
                cash += S * n_sh
                trades.append({"occ": "shares", "entry": date, "exit": date, "strike": k, "n": n_sh / 100,
                               "sale": np.nan, "credit": np.nan, "exit_price": S, "pnl": (S - k) * n_sh,
                               "how": "shares_sold", "spot_entry": np.nan, "spot_exit": S, "iv_entry": np.nan})
            else:
                keep.append((n_sh, k, cost))
        shares = keep

        # 3. equity
        liab = sum(pos.mark * 100 * pos.n for pos in positions)
        stock = sum(n_sh * S for n_sh, _, _ in shares)
        equity = cash - liab + stock
        deployed = sum(pos.strike * 100 * pos.n for pos in positions)

        # 4. entry
        ok = True
        if p.use_cloud and not bool(row[p.cloud_col]):
            ok = False
        if p.use_rsi and not (row.rsi < p.rsi_max):
            ok = False
        if p.use_red and not bool(row.red):
            ok = False
        if p.use_earnings and bool(row.earn_week):
            ok = False
        if ok and mode == "real" and (date < chain.first or chain.expiry_for(date, p.dte_lo, p.dte_hi) is None):
            ok = False
            flags["no_expiry"] += 1
        iv_atm = np.nan
        K = sale = np.nan
        occ = None
        expiry = None
        if ok:
            if mode == "real":
                expiry = chain.expiry_for(date, p.dte_lo, p.dte_hi)
                T = (expiry - date).days / YEAR
                ch = chain.chain(date, expiry)
                ch = ch[(ch.c > 0.02)]
                if len(ch):
                    atm = ch.iloc[(ch.strike - S).abs().argsort().iloc[:1]]
                    iv_atm = float(implied_vol_put(atm.c.values, S, atm.strike.values, T)[0])
                    cand = ch[(ch.strike <= S) & (ch.c / ch.strike >= p.target_yield)]
                    if len(cand):
                        r0 = cand.iloc[0]
                        K, sale, occ = float(r0.strike), float(r0.c), r0.occ
            else:
                expiry = _proxy_expiry(date, d.index)
                T = (expiry - date).days / YEAR
                iv_atm = p.iv_filter_map[0] + p.iv_filter_map[1] * vix
                iv_price = p.iv_map[0] + p.iv_map[1] * vix
                K = strike_for_yield(S, T, iv_price, p.target_yield)
                if not np.isnan(K):
                    sale = float(bs_put(S, K, T, iv_price))
                    occ = occ_symbol(expiry, K)
            if p.use_iv and not (iv_atm > p.iv_min):
                ok = False
            elif np.isnan(K):
                ok = False
                flags["no_strike"] += 1
        if ok:
            flags["setups"] += 1
            m = row.month
            if month_count.get(m, 0) >= p.max_per_month:
                ok = False
                flags["blocked_month"] += 1
        if ok:
            coll = K * 100
            room = min(p.max_deployed_frac * equity - deployed, cash - deployed)
            n = (p.max_pos_frac * equity) / coll
            if not p.fractional:
                n = float(np.floor(n))
                if n < 1 and p.min_one_contract and coll <= room:
                    n = 1.0
                    flags["cap_breach"] += 1
            n = min(n, room / coll if room > 0 else 0.0) if p.fractional else (n if coll * n <= room else float(np.floor(room / coll)))
            if n > 0:
                iv_sel = float(implied_vol_put(sale, S, K, (expiry - date).days / YEAR)) if mode == "real" else iv_price
                credit = sale - p.half_spread
                cash += credit * 100 * n - p.commission * n
                pos = Position(occ, expiry, K, n, sale, credit, date, iv_sel, iv_sel if not np.isnan(iv_sel) else iv_atm, S)
                pos.mark = sale
                positions.append(pos)
                month_count[m] = month_count.get(m, 0) + 1
                deployed += coll * n
                liab = sum(pp.mark * 100 * pp.n for pp in positions)
                equity = cash - liab + stock
            else:
                flags["blocked_capital"] += 1
        eq_rows.append({"date": date, "equity": equity, "cash": cash, "deployed": deployed, "n_pos": len(positions),
                        "shares": sum(s[0] for s in shares), "iv_atm": iv_atm, "spot": S})

    eq = pd.DataFrame(eq_rows).set_index("date")
    tr = pd.DataFrame(trades)
    return {"equity": eq, "trades": tr, "flags": flags}


def _trade(pos: Position, date, exit_price, pnl, how, S):
    return {"occ": pos.occ, "entry": pos.entry, "exit": date, "expiry": pos.expiry, "strike": pos.strike, "n": pos.n,
            "sale": pos.sale, "credit": pos.credit, "exit_price": exit_price, "pnl": pnl, "how": how,
            "spot_entry": pos.spot_entry, "spot_exit": S, "iv_entry": pos.iv_entry,
            "moneyness": pos.strike / pos.spot_entry, "days": (date - pos.entry).days}


def _proxy_expiry(date: pd.Timestamp, index: pd.DatetimeIndex) -> pd.Timestamp:
    """The Friday nearest 30 calendar days out; a Friday holiday rolls to the Thursday."""
    target = date + pd.Timedelta(days=30)
    fri = target + pd.Timedelta(days=(4 - target.weekday()) % 7)
    if (fri - date).days > 35:
        fri -= pd.Timedelta(days=7)
    if fri <= index.max() and fri not in index:
        fri -= pd.Timedelta(days=1)
    return fri


# ----------------------------------------------------------------------------- metrics
def metrics(eq: pd.Series, trades: pd.DataFrame | None = None) -> dict:
    eq = eq.dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    r = eq.pct_change().dropna()
    dd = eq / eq.cummax() - 1
    out = {"start": eq.index[0].date().isoformat(), "end": eq.index[-1].date().isoformat(), "years": round(yrs, 2),
           "final": float(eq.iloc[-1]), "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1),
           "cagr": float((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1) if yrs > 0 else np.nan,
           "vol": float(r.std() * np.sqrt(252)), "sharpe": float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else np.nan,
           "max_dd": float(dd.min()), "max_dd_date": dd.idxmin().date().isoformat()}
    if trades is not None and len(trades):
        t = trades[trades.occ != "shares"]
        out.update({"n_trades": int(len(t)), "win_rate": float((t.pnl > 0).mean()),
                    "take_profit_rate": float((t.how == "take_profit").mean()),
                    "assigned_rate": float(t.how.isin(["expired_itm", "assigned"]).mean()),
                    "avg_days": float(t.days.mean()), "median_days_tp": float(t.loc[t.how == "take_profit", "days"].median()) if (t.how == "take_profit").any() else np.nan,
                    "avg_moneyness": float(t.moneyness.mean()), "avg_yield": float((t.sale / t.strike).mean()),
                    "sum_win": float(t.loc[t.pnl > 0, "pnl"].sum()), "sum_loss": float(t.loc[t.pnl <= 0, "pnl"].sum()),
                    "worst_trade": float(t.pnl.min()), "trades_per_month": float(len(t) / max(yrs * 12, 1e-9))})
    return out
