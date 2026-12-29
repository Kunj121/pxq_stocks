"""Which names the FIL put book sells on, month by month.

Two lists, rebuilt at every month end from data public by then:

* **Core** ("the ones I like"): the user's own names. Each keeps its target while it passes the
  *health* check (the fundamentals screen without the drawdown test: you like the business at any
  price; the price is handled by the strike). A core name that fails health gets no new puts
  and its shares are sold.
* **Dynamic** ("stocks to sell options on"): names from the whole universe that pass the full
  screen (health plus at least 25 % off the 52-week high) and the option-market check, ranked by
  drawdown. ``n_slots`` of them hold a target. A name keeps its slot while it still passes the
  screen, so the list does not churn on small rank changes; empty slots are filled from the top
  of the ranking. A dynamic name that fails the screen loses its slot and its shares are sold.

Budget: ``core_frac`` of capital across core names (each its own weight), the rest split
equally across dynamic slots.

Screen (research/desk/DATA_PURCHASE_PREREG.md §3.1): ``in_model``, market cap ≥ $10 B, TTM
revenue up on a year earlier, TTM free cash flow > 0 or TTM operating margin up on a year
earlier, net debt / EBITDA < 3 (net cash passes). Option-market check (dynamic only): a put
near 0.25 delta and 30 days exists, priced ≥ $0.10, whose implied vol is at least the stock's
20-day realised vol, and one contract fits a slot's target.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Selection:
    core: dict[str, float] = field(default_factory=dict)   # name -> weight inside the core budget
    capital: float = 100_000.0
    core_frac: float = 0.60
    n_slots: int = 4
    min_mcap: float = 10e9
    min_drawdown: float = 0.25
    max_nd_ebitda: float = 3.0
    min_iv_rv: float = 1.0


def health(panel: pd.DataFrame) -> pd.DataFrame:
    """Per (month_end, symbol): the fundamentals tests. ``panel`` is ``panel_monthly.parquet``.

    ``healthy``: every test passes, missing data fails (used for dynamic names).
    ``healthy_core``: no test that can be computed fails; a test without enough history (a
    recent listing has no year-ago TTM) is not held against a core name the user chose.
    ``in_model`` applies to dynamic names only."""
    p = panel.sort_values(["symbol", "month_end"]).copy()
    g = p.groupby("symbol", sort=False)
    lag = lambda c: g[c].shift(12)                                  # noqa: E731 — 12 month-ends back
    rev, rev_ly = p["revenue_ttm"], lag("revenue_ttm")
    fcf = p["cfo_ttm"] - p["capex_ttm"].abs()
    margin = p["operating_income_ttm"] / rev
    margin_ly = lag("operating_income_ttm") / rev_ly
    debt = p[["debt_current", "debt_long"]].fillna(0).sum(axis=1)
    net_debt = debt - p[["cash", "st_investments"]].fillna(0).sum(axis=1)
    ebitda = p["operating_income_ttm"] + p["da_ttm"].fillna(0)

    def tri(ok, known):
        return pd.Series(np.where(known, ok, np.nan), index=p.index, dtype=object)

    growth = tri(rev > rev_ly, rev.notna() & rev_ly.notna())
    profit = tri((fcf > 0) | (margin > margin_ly),
                 fcf.notna() | (margin.notna() & margin_ly.notna()))
    dbt = tri((net_debt <= 0) | ((ebitda > 0) & (net_debt / ebitda < 3.0)),
              p[["debt_current", "debt_long", "cash"]].notna().any(axis=1))
    tests = pd.DataFrame({"growth_ok": growth, "profit_ok": profit, "debt_ok": dbt})
    out = pd.DataFrame({"month_end": p.month_end, "symbol": p.symbol,
                        "in_model": p["in_model"].fillna(False).astype(bool),
                        "market_cap": p["market_cap"]}, index=p.index).join(tests)
    out["healthy"] = out.in_model & tests.apply(lambda c: c == True).all(axis=1)   # noqa: E712
    out["healthy_core"] = ~tests.apply(lambda c: c == False).any(axis=1)          # noqa: E712
    return out


def drawdown_52w(close_adj: pd.DataFrame) -> pd.DataFrame:
    """Daily fraction below the trailing 252-session high (adjusted closes)."""
    return 1 - close_adj / close_adj.rolling(252, min_periods=126).max()


def select(h: pd.DataFrame, dd: pd.DataFrame, sel: Selection,
           option_ok=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Month-end decisions -> (targets, eligible, hold) for put_book.simulate, each indexed by
    the first trading day after the month end (nothing acts on a month-end figure before it was
    public). ``hold`` False = sell the shares that month.

    ``option_ok(symbol, date, slot_target) -> bool`` is the option-market check for dynamic
    names; None skips it."""
    h = h.copy()
    h["month_end"] = pd.to_datetime(h.month_end)
    days = dd.index
    core_w = {s: w / sum(sel.core.values()) for s, w in sel.core.items()} if sel.core else {}
    core_budget = sel.capital * sel.core_frac if core_w else 0.0
    slot_target = (sel.capital - core_budget) / sel.n_slots if sel.n_slots else 0.0
    slots: list[str] = []
    rows_t, rows_e, rows_h = [], [], []
    for m, g in h.groupby("month_end"):
        i = days.searchsorted(m, side="right")
        if i >= len(days) or i == 0:
            continue
        d, ddm = days[i], dd.iloc[i - 1]           # drawdown as of the month end
        g = g.set_index("symbol")

        def full(s):
            if s not in g.index:
                return False
            r, x = g.loc[s], ddm.get(s, np.nan)
            return bool(r.healthy and r.market_cap >= sel.min_mcap and np.isfinite(x)
                        and x >= sel.min_drawdown)

        t, e, keep = {}, {}, {}
        for s, w in core_w.items():
            ok = s in g.index and bool(g.loc[s].healthy_core)
            t[s], e[s], keep[s] = (core_budget * w if ok else 0.0), ok, ok
        prev = list(slots)
        slots = [s for s in slots if full(s)]
        for s in prev:
            if s not in slots:
                t[s], e[s], keep[s] = 0.0, False, False      # failed the screen: sell
        cands = sorted((s for s in g.index if s not in core_w and s not in slots and full(s)),
                       key=lambda s: -ddm.get(s, 0))
        for s in cands:
            if len(slots) >= sel.n_slots:
                break
            if option_ok is None or option_ok(s, d, slot_target):
                slots.append(s)
        for s in slots:
            t[s], e[s], keep[s] = slot_target, True, True
        rows_t.append(pd.Series(t, name=d, dtype=float))
        rows_e.append(pd.Series(e, name=d, dtype=object))
        rows_h.append(pd.Series(keep, name=d, dtype=object))
    T = pd.DataFrame(rows_t).fillna(0.0)
    E = pd.DataFrame(rows_e).reindex(columns=T.columns).fillna(False).astype(bool)
    H = pd.DataFrame(rows_h).reindex(columns=T.columns).fillna(True).astype(bool)
    return T, E, H


def iv_rv_check(chain, close_raw: pd.DataFrame, delta=-0.25, dte=30, min_iv_rv=1.0, min_price=0.10):
    """An ``option_ok`` for ``select`` built on a put_book chain: a ~0.25-delta, ~30-day put
    exists, priced ≥ ``min_price``, with implied vol ≥ ``min_iv_rv`` x the 20-day realised
    vol, and one contract (strike x 100) fits the slot target."""
    from research.fil import put_book as P
    rv = np.log(close_raw).diff().rolling(20).std() * np.sqrt(252)

    def ok(sym, d, slot_target) -> bool:
        if sym not in close_raw.columns or d not in close_raw.index:
            return False
        spot = float(close_raw.at[d, sym])
        exps = [e for e in chain.expiries(sym, d) if 7 <= (e - d).days <= 45]
        if not exps or not np.isfinite(spot):
            return False
        e = min(exps, key=lambda x: abs((x - d).days - dte))
        ch = chain.puts(sym, d, e, spot)
        ch = ch[(ch.price >= min_price) & (ch.strike <= spot)]
        if ch.empty:
            return False
        T = (e - d).days / 365.0
        iv = P.implied_vol_put(ch.price.values, spot, ch.strike.values, T)
        dl = np.where(np.isfinite(iv), P.put_delta(spot, ch.strike.values, T, np.where(np.isfinite(iv), iv, 1.0)), np.nan)
        if not np.isfinite(dl).any():
            return False
        j = int(np.nanargmin(np.abs(dl - delta)))
        r = float(rv.at[d, sym]) if np.isfinite(rv.at[d, sym]) else np.nan
        return bool(np.isfinite(r) and iv[j] >= min_iv_rv * r and ch.strike.values[j] * 100 <= slot_target)

    return ok
