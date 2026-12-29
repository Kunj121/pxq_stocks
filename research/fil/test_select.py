"""Offline tests for the FIL name selection."""
from __future__ import annotations

import numpy as np
import pandas as pd

from research.fil import put_book as P
from research.fil import select as S


def _panel(symbols, months, over=None):
    """A panel where every name is healthy and large unless ``over`` says otherwise:
    over = {(symbol, "YYYY-MM"): {column: value}}."""
    over = over or {}
    rows = []
    for s in symbols:
        for k, m in enumerate(months):
            r = dict(month_end=m, symbol=s, in_model=True, market_cap=50e9,
                     revenue_ttm=100 + k, cfo_ttm=20.0, capex_ttm=5.0, operating_income_ttm=15.0,
                     da_ttm=3.0, debt_current=1.0, debt_long=10.0, cash=30.0, st_investments=0.0)
            r.update(over.get((s, m.strftime("%Y-%m")), {}))
            rows.append(r)
    return pd.DataFrame(rows)


MONTHS = pd.date_range("2024-01-31", periods=18, freq="ME")
DAYS = pd.bdate_range("2024-01-02", "2025-07-31")


def _dd(values: dict[str, float]):
    return pd.DataFrame({s: v for s, v in values.items()}, index=DAYS)


def test_health_tests_and_core_leniency():
    p = _panel(["A", "B", "NEW"], MONTHS,
               {("B", "2025-06"): {"revenue_ttm": 50.0}})        # B's revenue falls
    p.loc[(p.symbol == "NEW") & (p.month_end < "2025-01-01"), ["revenue_ttm", "cfo_ttm", "operating_income_ttm"]] = np.nan
    h = S.health(p).set_index(["symbol", "month_end"])
    jun = pd.Timestamp("2025-06-30")
    assert h.loc[("A", jun), "healthy"] and h.loc[("A", jun), "healthy_core"]
    assert not h.loc[("B", jun), "healthy"] and not h.loc[("B", jun), "healthy_core"]
    # a recent listing: no year-ago revenue -> fails the strict screen, not the core check
    feb = pd.Timestamp("2025-02-28")
    assert not h.loc[("NEW", feb), "healthy"] and h.loc[("NEW", feb), "healthy_core"]


def test_debt_rule_net_cash_passes_and_leverage_fails():
    p = _panel(["CASHY", "LEVER"], MONTHS[-13:],
               {("LEVER", "2025-06"): {"debt_long": 200.0, "cash": 0.0}})
    h = S.health(p).set_index(["symbol", "month_end"])
    jun = pd.Timestamp("2025-06-30")
    assert h.loc[("CASHY", jun), "debt_ok"] is True or h.loc[("CASHY", jun), "debt_ok"] == True  # noqa: E712
    assert h.loc[("LEVER", jun), "debt_ok"] == False                                              # noqa: E712


def test_dynamic_slots_rank_by_drawdown_and_keep_incumbents():
    names = ["A", "B", "C", "D"]
    h = S.health(_panel(names, MONTHS))
    dd = _dd({"A": 0.40, "B": 0.30, "C": 0.26, "D": 0.10})
    # C overtakes B in drawdown later, but B keeps its slot while it still passes
    dd.loc["2025-03-01":, "C"] = 0.50
    sel = S.Selection(core={}, n_slots=2, core_frac=0.0)
    T, E, H = S.select(h, dd, sel)
    first = T.index[12]                       # first month with a year-ago TTM
    assert set(T.columns[T.loc[first] > 0]) == {"A", "B"}
    later = T.index[T.index >= "2025-04-01"][0]
    assert set(T.columns[T.loc[later] > 0]) == {"A", "B"}
    assert T.loc[later, "A"] == 50_000 and not E.loc[later].get("D", False)


def test_a_dynamic_name_that_fails_the_screen_is_sold_and_replaced():
    names = ["A", "B", "C"]
    h = S.health(_panel(names, MONTHS, {("A", "2025-04"): {"revenue_ttm": 1.0}}))
    dd = _dd({"A": 0.40, "B": 0.30, "C": 0.28})
    T, E, H = S.select(h, dd, S.Selection(core={}, n_slots=2, core_frac=0.0))
    d = T.index[T.index > "2025-04-30"][0]
    assert not H.loc[d, "A"] and T.loc[d, "A"] == 0 and T.loc[d, "C"] > 0


def test_core_names_keep_their_weights_and_dynamic_gets_the_rest():
    names = ["CORE1", "CORE2", "X"]
    h = S.health(_panel(names, MONTHS))
    dd = _dd({"CORE1": 0.0, "CORE2": 0.05, "X": 0.35})        # core names need no drawdown
    sel = S.Selection(core={"CORE1": 3, "CORE2": 1}, n_slots=2, core_frac=0.6)
    T, E, H = S.select(h, dd, sel)
    d = T.index[-1]
    assert T.loc[d, "CORE1"] == 45_000 and T.loc[d, "CORE2"] == 15_000 and T.loc[d, "X"] == 20_000
    assert E.loc[d, "CORE1"] and E.loc[d, "X"]


def test_targets_start_the_trading_day_after_the_month_end():
    h = S.health(_panel(["A"], MONTHS))
    T, _, _ = S.select(h, _dd({"A": 0.4}), S.Selection(core={}, n_slots=1, core_frac=0.0))
    assert all(d not in set(MONTHS) for d in T.index)
    assert T.index[0] == pd.Timestamp("2024-02-01")


def test_option_check_can_veto_a_candidate():
    h = S.health(_panel(["A", "B"], MONTHS))
    dd = _dd({"A": 0.40, "B": 0.30})
    T, _, _ = S.select(h, dd, S.Selection(core={}, n_slots=1, core_frac=0.0),
                       option_ok=lambda s, d, tgt: s != "A")
    assert (T["B"] > 0).any() and ("A" not in T or (T["A"] == 0).all())


def test_iv_rv_check_on_a_proxy_chain():
    d = pd.bdate_range("2024-01-02", periods=60)
    rng = np.random.default_rng(0)
    close = pd.DataFrame({"X": 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(d))))}, index=d)
    rich = P.ProxyChain(pd.DataFrame({"X": 0.60}, index=d))     # IV 60 % vs ~32 % realised
    thin = P.ProxyChain(pd.DataFrame({"X": 0.15}, index=d))
    day = d[-1]
    assert S.iv_rv_check(rich, close)("X", day, 50_000)
    assert not S.iv_rv_check(thin, close)("X", day, 50_000)
    assert not S.iv_rv_check(rich, close)("X", day, 1_000)      # one contract does not fit


def test_selection_drives_the_put_book():
    d = pd.bdate_range("2025-01-02", "2025-04-30")
    close = pd.DataFrame({"A": 50.0, "B": 50.0}, index=d)
    T = pd.DataFrame({"A": [20_000.0, 0.0], "B": [0.0, 20_000.0]},
                     index=[pd.Timestamp("2025-01-02"), pd.Timestamp("2025-03-03")])
    E = T > 0
    ch = P.ProxyChain(pd.DataFrame({"A": 0.4, "B": 0.4}, index=d))
    res = P.simulate(close, ch, T, P.Rules(take_profit=None), eligible=E)
    t = res["trades"]
    assert set(t[t.opened < "2025-03-03"].sym) == {"A"}
    assert set(t[t.opened >= "2025-03-03"].sym) <= {"B"} and "B" in set(t.sym) | set(res["open"])


def test_a_new_listing_in_core_gets_its_target_but_not_a_dynamic_slot():
    p = _panel(["NEW", "OLD"], MONTHS)
    p.loc[p.symbol == "NEW", ["revenue_ttm", "cfo_ttm", "operating_income_ttm"]] = np.nan
    h = S.health(p)
    dd = _dd({"NEW": 0.5, "OLD": 0.3})
    T, E, _ = S.select(h, dd, S.Selection(core={"NEW": 1}, n_slots=1, core_frac=0.5))
    d = T.index[-1]
    assert T.loc[d, "NEW"] == 50_000 and E.loc[d, "NEW"]
    T2, _, _ = S.select(h, dd, S.Selection(core={}, n_slots=1, core_frac=0.0))
    assert "NEW" not in T2 or (T2["NEW"] == 0).all()
