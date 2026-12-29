"""FIL put book: sell cash-secured puts only on names we want to own, keep assignments.

Rules (research/desk/DATA_PURCHASE_PREREG.md §3.2, put book):

* every name has a target position; puts are sized so assignment fills what is left of it
* strike closest to 0.25 delta, expiry closest to 30 days that ends before the next earnings
  report (at least ``earn_buffer`` trading days before the report's filing date); none under
  ``min_dte`` days -> skip until after the report
* buy back at 50 % of the sale price (``take_profit``; None holds to expiry); the name can be
  sold again the next trading day
* an in-the-money put at expiry is assigned and the shares are kept; no calls are written
* strike x 100 over all open puts never exceeds cash
* no put's life spans a stock split (the contract is adjusted and renamed; skipped instead)
* cash earns ``rate`` (annual, a series by date or a float)

The engine is data-agnostic: a *chain* answers which expiries exist and what a put traded at.
``BarChain`` reads real daily option bars (Alpaca, 2024 on); ``ProxyChain`` prices
Black-Scholes at an implied vol supplied per name and date, for years with no option data.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import norm

YEAR = 365.0


# ----------------------------------------------------------------------------- option maths
def bs_put(S, K, T, iv, r=0.0):
    S, K, T, iv = (np.asarray(x, dtype=float) for x in (S, K, T, iv))
    T = np.maximum(T, 1e-9)
    d1 = (np.log(S / K) + (r + 0.5 * iv**2) * T) / (iv * np.sqrt(T))
    d2 = d1 - iv * np.sqrt(T)
    return K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)


def put_delta(S, K, T, iv, r=0.0):
    S, K, T, iv = (np.asarray(x, dtype=float) for x in (S, K, T, iv))
    T = np.maximum(T, 1e-9)
    d1 = (np.log(S / K) + (r + 0.5 * iv**2) * T) / (iv * np.sqrt(T))
    return norm.cdf(d1) - 1.0


def implied_vol_put(price, S, K, T, lo=0.01, hi=5.0, n=60):
    """Vectorised bisection; NaN where the price is at/below intrinsic or above the strike."""
    price, S, K, T = (np.asarray(x, dtype=float) for x in (price, S, K, T))
    ok = (price > np.maximum(K - S, 0) + 1e-6) & (price < K) & (T > 0)
    a, b = np.full(price.shape, lo), np.full(price.shape, hi)
    for _ in range(n):
        m = 0.5 * (a + b)
        up = bs_put(S, K, T, m) < price
        a, b = np.where(up, m, a), np.where(up, b, m)
    return np.where(ok, 0.5 * (a + b), np.nan)


# ----------------------------------------------------------------------------- chains
class BarChain:
    """Real daily put bars. ``bars``: columns sym, expiry, strike, ts, c (close), v (volume);
    one row per contract per day it traded."""

    def __init__(self, bars: pd.DataFrame):
        b = bars.copy()
        b["ts"] = pd.to_datetime(b.ts).dt.normalize()
        b["expiry"] = pd.to_datetime(b.expiry).dt.normalize()
        self.px = b.set_index(["sym", "expiry", "strike", "ts"])["c"].sort_index()
        self.day = {k: g[["strike", "c"]].sort_values("strike")
                    for k, g in b.groupby(["sym", "ts", "expiry"])}
        self.exps = {s: np.array(sorted(g.expiry.unique()), dtype="datetime64[ns]")
                     for s, g in b.groupby("sym")}

    def expiries(self, sym: str, date: pd.Timestamp) -> list[pd.Timestamp]:
        e = self.exps.get(sym)
        if e is None:
            return []
        return [pd.Timestamp(x) for x in e[e > np.datetime64(date)]]

    def puts(self, sym, date, expiry, spot) -> pd.DataFrame:
        g = self.day.get((sym, date, expiry))
        return g.rename(columns={"c": "price"}) if g is not None else pd.DataFrame(columns=["strike", "price"])

    def price(self, sym, expiry, strike, date, spot) -> float | None:
        try:
            return float(self.px.loc[(sym, expiry, strike, date)])
        except KeyError:
            return None


class ProxyChain:
    """Black-Scholes puts at ``iv.loc[date, sym]`` on a strike grid, Friday expiries."""

    def __init__(self, iv: pd.DataFrame, step_frac: float = 0.01, horizon: int = 60):
        self.iv, self.step, self.horizon = iv, step_frac, horizon

    def expiries(self, sym, date) -> list[pd.Timestamp]:
        return list(pd.date_range(date + pd.Timedelta(days=1), date + pd.Timedelta(days=self.horizon),
                                  freq="W-FRI"))

    def _iv(self, sym, date):
        try:
            v = float(self.iv.loc[date, sym])
        except KeyError:
            return None
        return v if np.isfinite(v) and v > 0 else None

    def puts(self, sym, date, expiry, spot) -> pd.DataFrame:
        v = self._iv(sym, date)
        if v is None:
            return pd.DataFrame(columns=["strike", "price"])
        k = spot * np.arange(0.60, 1.0001, self.step)
        T = (expiry - date).days / YEAR
        return pd.DataFrame({"strike": k, "price": bs_put(spot, k, T, v)})

    def price(self, sym, expiry, strike, date, spot) -> float | None:
        v = self._iv(sym, date)
        if v is None:
            return None
        T = max((expiry - date).days, 0) / YEAR
        return float(max(strike - spot, 0.0)) if T <= 0 else float(bs_put(spot, strike, T, v))


# ----------------------------------------------------------------------------- the book
@dataclass
class Rules:
    equity0: float = 100_000.0
    delta: float = -0.25
    dte_target: int = 30
    dte_max: int = 45
    min_dte: int = 7
    take_profit: float | None = 0.50      # buy back at this fraction of the sale price
    earn_buffer: int = 2                  # trading days between expiry and the report's filing
    half_spread: float = 0.04             # fraction of the option price paid on each side
    min_half_spread: float = 0.025        # $/share
    commission: float = 0.65              # $/contract/leg
    min_price: float = 0.10               # do not sell puts priced under this


@dataclass
class Put:
    sym: str
    expiry: pd.Timestamp
    strike: float
    n: int
    sale: float           # traded price at the sale
    credit: float         # per share, after the half-spread
    opened: pd.Timestamp
    last: float = field(default=np.nan)


def _hs(r: Rules, price: float) -> float:
    return max(r.half_spread * price, r.min_half_spread)


def simulate(close: pd.DataFrame, chain, targets: dict[str, float] | pd.DataFrame,
             rules: Rules = Rules(),
             earnings: dict[str, list[pd.Timestamp]] | None = None,
             splits: dict[str, dict[pd.Timestamp, float]] | None = None,
             universe: pd.DataFrame | None = None, rate: float | pd.Series = 0.0,
             eligible: pd.DataFrame | None = None) -> dict:
    """Run the put book over ``close`` (unadjusted daily closes, one column per name).

    ``targets``: $ target position per name, or a frame (date x name) of targets that change
    over time (read as of each day; NaN or 0 = no target). ``universe``: optional boolean frame
    (date x name, read as of each day), False = no new puts and held shares are sold.
    ``eligible``: optional boolean frame, False = no new puts but held shares are kept. ``earnings`` / ``splits``:
    filing dates of earnings releases, and split dates -> ratio (new shares per old).
    Returns ``equity`` (Series), ``trades`` (DataFrame), ``holdings`` (final shares)."""
    r = rules
    days = close.index
    earnings = {s: sorted(pd.to_datetime(v)) for s, v in (earnings or {}).items()}
    splits = {s: {pd.Timestamp(k): float(x) for k, x in v.items()} for s, v in (splits or {}).items()}
    cash = r.equity0
    shares = {s: 0.0 for s in close.columns}
    basis = {s: 0.0 for s in close.columns}          # $ paid for the shares held
    open_: dict[str, Put] = {}
    trades: list[dict] = []
    eq = []

    def cutoff(sym, d):
        """The last allowed expiry: ``earn_buffer`` trading days before the next report and
        before the next split. None = no limit."""
        lim = None
        for e in earnings.get(sym, []):
            if e > d:
                lim = e - pd.offsets.BDay(r.earn_buffer)   # business days; holidays ignored
                break
        for s_day in sorted(splits.get(sym, {})):
            if s_day > d:
                lim = min(lim, s_day - pd.Timedelta(days=1)) if lim is not None else s_day - pd.Timedelta(days=1)
                break
        return lim

    def asof(frame, d):
        if frame is None:
            return None
        i = frame.index.searchsorted(d, side="right") - 1
        return frame.iloc[i] if i >= 0 else None

    for d in days:
        S = close.loc[d]
        tgt_row = asof(targets, d) if isinstance(targets, pd.DataFrame) else None
        uni_row, elig_row = asof(universe, d), asof(eligible, d)

        def target(sym):
            if tgt_row is None:
                return targets.get(sym, 0.0) if isinstance(targets, dict) else 0.0
            v = tgt_row.get(sym, np.nan)
            return float(v) if np.isfinite(v) else 0.0

        rt = float(rate.asof(d)) if isinstance(rate, pd.Series) else float(rate)
        if eq:
            cash *= 1 + rt / 252
        # splits on held shares
        for sym, sp in splits.items():
            if d in sp and shares.get(sym, 0):
                shares[sym] *= sp[d]
        # 1. expiries and assignment
        for sym, p in list(open_.items()):
            if p.expiry <= d:
                s_exp = float(S[sym])
                if s_exp < p.strike:
                    cash -= p.strike * 100 * p.n
                    shares[sym] += 100 * p.n
                    basis[sym] += p.strike * 100 * p.n
                    how = "assigned"
                else:
                    how = "expired"
                pnl = (p.credit - max(p.strike - s_exp, 0.0)) * 100 * p.n - r.commission * p.n
                trades.append(dict(sym=sym, opened=p.opened, closed=d, expiry=p.expiry, strike=p.strike,
                                   n=p.n, sale=p.sale, exit=max(p.strike - s_exp, 0.0), how=how, pnl=pnl,
                                   spot_close=s_exp))
                del open_[sym]
        # 2. take profit
        if r.take_profit is not None:
            for sym, p in list(open_.items()):
                px = chain.price(sym, p.expiry, p.strike, d, float(S[sym]))
                if px is not None and px <= r.take_profit * p.sale and d > p.opened:
                    cost = px + _hs(r, px)
                    cash -= cost * 100 * p.n + r.commission * p.n
                    pnl = (p.credit - cost) * 100 * p.n - 2 * r.commission * p.n
                    trades.append(dict(sym=sym, opened=p.opened, closed=d, expiry=p.expiry, strike=p.strike,
                                       n=p.n, sale=p.sale, exit=cost, how="take_profit", pnl=pnl,
                                       spot_close=float(S[sym])))
                    del open_[sym]
        # 3. names leaving the universe: sell the shares (open puts run off)
        if uni_row is not None:
            for sym in close.columns:
                if not bool(uni_row.get(sym, True)) and shares[sym]:
                    cash += shares[sym] * float(S[sym])
                    trades.append(dict(sym=sym, opened=pd.NaT, closed=d, expiry=pd.NaT, strike=np.nan,
                                       n=shares[sym], sale=np.nan, exit=float(S[sym]), how="sold_shares",
                                       pnl=shares[sym] * float(S[sym]) - basis[sym], spot_close=float(S[sym])))
                    shares[sym], basis[sym] = 0.0, 0.0
        # 4. new sales
        committed = sum(p.strike * 100 * p.n for p in open_.values())
        for sym in close.columns:
            spot = S[sym]
            if sym in open_ or not np.isfinite(spot):
                continue
            if uni_row is not None and not bool(uni_row.get(sym, True)):
                continue
            if elig_row is not None and not bool(elig_row.get(sym, False)):
                continue
            room = target(sym) - basis[sym]
            if room <= 0:
                continue
            lim = cutoff(sym, d)
            exps = [e for e in chain.expiries(sym, d)
                    if r.min_dte <= (e - d).days <= r.dte_max and (lim is None or e <= lim)]
            if not exps:
                continue
            e = min(exps, key=lambda x: abs((x - d).days - r.dte_target))
            ch = chain.puts(sym, d, e, float(spot))
            ch = ch[(ch.price >= r.min_price) & (ch.strike <= spot)]
            if ch.empty:
                continue
            T = (e - d).days / YEAR
            iv = implied_vol_put(ch.price.values, float(spot), ch.strike.values, T)
            dl = put_delta(float(spot), ch.strike.values, T, np.where(np.isfinite(iv), iv, 1.0))
            dl = np.where(np.isfinite(iv), dl, np.nan)
            if not np.isfinite(dl).any():
                continue
            i = int(np.nanargmin(np.abs(dl - r.delta)))
            k, px = float(ch.strike.values[i]), float(ch.price.values[i])
            n = int(room // (k * 100))
            n = min(n, int((cash - committed) // (k * 100)))
            if n < 1:
                continue
            credit = px - _hs(r, px)
            cash += credit * 100 * n - r.commission * n
            committed += k * 100 * n
            open_[sym] = Put(sym, e, k, n, px, credit, d, last=px)
        # 5. mark
        liab = 0.0
        for sym, p in open_.items():
            px = chain.price(sym, p.expiry, p.strike, d, float(S[sym]))
            if px is not None:
                p.last = px
            liab += (p.last if np.isfinite(p.last) else p.sale) * 100 * p.n
        held = sum(shares[s] * float(S[s]) for s in close.columns if shares[s])
        eq.append(cash + held - liab)
    return {"equity": pd.Series(eq, index=days, name="equity"),
            "trades": pd.DataFrame(trades),
            "holdings": {s: v for s, v in shares.items() if v},
            "open": dict(open_)}


def metrics(eq: pd.Series, trades: pd.DataFrame | None = None) -> dict:
    eq = eq.dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    rets = eq.pct_change().dropna()
    dd = eq / eq.cummax() - 1
    out = {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "years": round(yrs, 2),
           "final": round(float(eq.iloc[-1]), 0),
           "cagr": float((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1) if yrs > 0 else np.nan,
           "sharpe": float(rets.mean() / rets.std() * np.sqrt(252)) if rets.std() > 0 else np.nan,
           "max_dd": float(dd.min()), "max_dd_date": str(dd.idxmin().date())}
    if trades is not None and len(trades):
        t = trades[trades.how != "sold_shares"]
        out.update(n_puts=int(len(t)), take_profit=int((t.how == "take_profit").sum()),
                   expired=int((t.how == "expired").sum()), assigned=int((t.how == "assigned").sum()),
                   put_pnl=round(float(t.pnl.sum()), 0), worst_put=round(float(t.pnl.min()), 0))
    return out
