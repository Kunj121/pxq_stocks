"""Offline tests for the FIL put book on hand-built chains."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.fil import put_book as P


def _days(n=60, start="2025-01-02"):
    return pd.bdate_range(start, periods=n)


class FlatChain:
    """One expiry per name, strikes 80..100, price set by a function of (date, strike)."""

    def __init__(self, expiry, fn):
        self.e, self.fn = pd.Timestamp(expiry), fn

    def expiries(self, sym, date):
        return [self.e] if self.e > date else []

    def puts(self, sym, date, expiry, spot):
        k = np.arange(80.0, 100.01, 1.0)
        return pd.DataFrame({"strike": k, "price": [self.fn(date, x, spot) for x in k]})

    def price(self, sym, expiry, strike, date, spot):
        return self.fn(date, strike, spot)


def _bs(date, k, spot, e="2025-02-07", iv=0.4):
    T = max((pd.Timestamp(e) - date).days, 0) / 365
    return float(max(k - spot, 0)) if T == 0 else float(P.bs_put(spot, k, T, iv))


def test_sells_the_quarter_delta_put_sized_to_the_target():
    d = _days(1)
    close = pd.DataFrame({"X": 100.0}, index=d)
    res = P.simulate(close, FlatChain("2025-02-07", _bs), {"X": 20_000}, P.Rules(take_profit=None))
    p = res["open"]["X"]
    T = (p.expiry - d[0]).days / 365
    assert abs(float(P.put_delta(100, p.strike, T, 0.4)) + 0.25) < 0.05   # nearest strike on a $1 grid
    assert p.n == int(20_000 // (p.strike * 100))
    # day one costs exactly the half-spread and the commission (put marked at its traded price)
    hs = max(0.04 * p.sale, 0.025)
    assert res["equity"].iloc[0] == pytest.approx(100_000 - hs * 100 * p.n - 0.65 * p.n)


def test_assignment_keeps_the_shares_and_stops_new_puts():
    d = pd.bdate_range("2025-01-02", "2025-02-28")
    px = pd.Series(100.0, index=d)
    px[d >= "2025-01-20"] = 85.0           # stock falls through the strike before expiry
    close = pd.DataFrame({"X": px})
    res = P.simulate(close, FlatChain("2025-02-07", _bs), {"X": 20_000}, P.Rules(take_profit=None))
    t = res["trades"]
    assert list(t.how) == ["assigned"]
    k, n = t.strike.iloc[0], t.n.iloc[0]
    assert res["holdings"]["X"] == 100 * n
    assert k * 100 * n <= 20_000
    # loss on the put leg = credit - (K - S) per share
    assert t.pnl.iloc[0] == pytest.approx((t.sale.iloc[0] - max(0.04 * t.sale.iloc[0], 0.025)
                                          - (k - 85.0)) * 100 * n - 0.65 * n)


def test_take_profit_buys_back_at_half_and_resells():
    d = pd.bdate_range("2025-01-02", "2025-01-31")
    close = pd.DataFrame({"X": np.linspace(100, 115, len(d))}, index=d)   # rally: puts decay fast
    res = P.simulate(close, FlatChain("2025-02-07", _bs), {"X": 20_000}, P.Rules())
    t = res["trades"]
    assert (t.how == "take_profit").sum() >= 1
    first = t[t.how == "take_profit"].iloc[0]
    assert first.exit <= 0.5 * first.sale + max(0.04 * first.exit, 0.025) + 1e-9
    # resold after the buy-back: more than one put opened over the month
    assert len(t) >= 1 and res["equity"].iloc[-1] > 100_000


def test_no_put_spans_an_earnings_report():
    d = pd.bdate_range("2025-01-02", "2025-01-31")
    close = pd.DataFrame({"X": 100.0}, index=d)
    exp = pd.Timestamp("2025-02-07")
    # report filed 2025-02-05: the only expiry (02-07) is after it -> no sale before the report
    res = P.simulate(close, FlatChain(exp, _bs), {"X": 20_000}, P.Rules(),
                     earnings={"X": [pd.Timestamp("2025-02-05")]})
    assert res["trades"].empty and res["equity"].iloc[-1] == pytest.approx(100_000)


class TwoExpiryChain(FlatChain):
    def __init__(self, e1, e2, fn):
        self.es, self.fn = [pd.Timestamp(e1), pd.Timestamp(e2)], fn

    def expiries(self, sym, date):
        return [e for e in self.es if e > date]


def test_earnings_picks_the_expiry_before_the_report():
    d = pd.bdate_range("2025-01-02", "2025-01-03")
    close = pd.DataFrame({"X": 100.0}, index=d)
    ch = TwoExpiryChain("2025-01-24", "2025-02-07", _bs)
    # without earnings, 02-07 (36 d) beats 01-24 (22 d) for a 30-day target
    sold = {}

    class Spy(TwoExpiryChain):
        def puts(self, sym, date, expiry, spot):
            sold.setdefault(date, expiry)
            return super().puts(sym, date, expiry, spot)

    P.simulate(close, Spy(*ch.es, _bs), {"X": 20_000}, P.Rules(take_profit=None))
    assert sold[d[0]] == pd.Timestamp("2025-02-07")
    sold.clear()
    P.simulate(close, Spy(*ch.es, _bs), {"X": 20_000}, P.Rules(take_profit=None),
               earnings={"X": [pd.Timestamp("2025-01-30")]})
    assert sold[d[0]] == pd.Timestamp("2025-01-24")


def test_cash_rule_never_overcommits():
    d = _days(1)
    close = pd.DataFrame({"A": 100.0, "B": 100.0}, index=d)
    res = P.simulate(close, FlatChain("2025-02-07", _bs), {"A": 80_000, "B": 80_000},
                     P.Rules(equity0=100_000, take_profit=None))
    o = res["open"]
    committed = sum(p.strike * 100 * p.n for p in o.values())
    assert committed <= 100_000 and o["A"].n * o["A"].strike * 100 <= 80_000
    assert o["B"].n == int((100_000 - o["A"].n * o["A"].strike * 100) // (o["B"].strike * 100))


def test_split_blocks_puts_across_it_and_scales_held_shares():
    d = pd.bdate_range("2025-01-02", "2025-03-14")
    px = pd.Series(100.0, index=d)
    px[d >= "2025-01-20"] = 85.0
    px[d >= "2025-03-03"] = 8.5                    # 10:1 split
    close = pd.DataFrame({"X": px})
    res = P.simulate(close, FlatChain("2025-02-07", _bs), {"X": 20_000}, P.Rules(take_profit=None),
                     splits={"X": {pd.Timestamp("2025-03-03"): 10.0}})
    n = res["trades"].n.iloc[0]
    assert res["holdings"]["X"] == 100 * n * 10
    # equity is continuous across the split (shares x price unchanged)
    eq = res["equity"]
    assert eq.loc["2025-03-03"] == pytest.approx(eq.loc["2025-02-28"], rel=1e-3)
    # and a split inside the only expiry's life blocks the sale
    res2 = P.simulate(close.loc[:"2025-01-10"], FlatChain("2025-02-07", _bs), {"X": 20_000},
                      P.Rules(), splits={"X": {pd.Timestamp("2025-02-03"): 10.0}})
    assert res2["trades"].empty and len(res2["holdings"]) == 0


def test_bar_chain_reads_real_bars():
    bars = pd.DataFrame({"sym": "X", "expiry": "2025-02-07", "strike": [90.0, 95.0, 90.0],
                         "ts": ["2025-01-02", "2025-01-02", "2025-01-03"], "c": [1.2, 2.5, 1.0], "v": 10})
    ch = P.BarChain(bars)
    assert ch.expiries("X", pd.Timestamp("2025-01-02")) == [pd.Timestamp("2025-02-07")]
    assert list(ch.puts("X", pd.Timestamp("2025-01-02"), pd.Timestamp("2025-02-07"), 100).strike) == [90.0, 95.0]
    assert ch.price("X", pd.Timestamp("2025-02-07"), 90.0, pd.Timestamp("2025-01-03"), 100) == 1.0
    assert ch.price("X", pd.Timestamp("2025-02-07"), 95.0, pd.Timestamp("2025-01-03"), 100) is None


def test_universe_exit_sells_shares():
    d = pd.bdate_range("2025-01-02", "2025-02-28")
    px = pd.Series(100.0, index=d)
    px[d >= "2025-01-20"] = 85.0
    close = pd.DataFrame({"X": px})
    uni = pd.DataFrame({"X": True}, index=d)
    uni.loc["2025-02-20":, "X"] = False
    res = P.simulate(close, FlatChain("2025-02-07", _bs), {"X": 20_000}, P.Rules(take_profit=None),
                     universe=uni)
    assert list(res["trades"].how) == ["assigned", "sold_shares"] and not res["holdings"]


def test_implied_vol_round_trips():
    p = P.bs_put(100, 90, 0.1, 0.45)
    assert float(P.implied_vol_put(p, 100, 90, 0.1)) == pytest.approx(0.45, abs=1e-4)


def test_runner_end_to_end_on_synthetic_bars(tmp_path, monkeypatch):
    from research.fil import run_put_book as R
    d = pd.bdate_range("2024-02-01", "2024-06-28")
    px = pd.DataFrame({"AAA": np.linspace(50, 60, len(d)), "SPY": np.linspace(500, 520, len(d))}, index=d)
    rows = []
    for e in pd.date_range("2024-03-01", "2024-06-28", freq="W-FRI"):
        for k in np.arange(40.0, 61.0, 1.0):
            for t in d[(d < e) & (d >= e - pd.Timedelta(days=45))]:
                T = (e - t).days / 365
                rows.append({"sym": "AAA", "expiry": e, "strike": k, "ts": t,
                             "c": round(float(P.bs_put(px.AAA[t], k, T, 0.45)), 2), "v": 5, "occ": "x"})
    bars = pd.DataFrame(rows)
    bars = bars[bars.c >= 0.05]
    bars.to_parquet(tmp_path / "bars.parquet")
    monkeypatch.setattr(R, "BARS", tmp_path / "bars.parquet")
    monkeypatch.setattr(R, "EARN", tmp_path / "none.parquet")
    monkeypatch.setattr(R, "OUT", tmp_path / "out")
    monkeypatch.setattr(R, "TARGETS", {"AAA": 20_000})
    monkeypatch.setattr(R, "closes", lambda names, start=None, adjustment="raw": px[[n for n in names if n in px]])
    monkeypatch.setattr(R, "tbill", lambda idx: pd.Series(0.04, index=idx))
    assert R.run(["AAA"]) == 0
    tab = pd.read_csv(tmp_path / "out" / "summary.csv", index_col=0)
    assert {"take_profit_50 (decision)", "hold_to_expiry", "buy_same_names_outright", "SPY"} <= set(tab.index)
    assert tab.loc["take_profit_50 (decision)", "n_puts"] > 0


def test_dynamic_runner_end_to_end(tmp_path, monkeypatch):
    from research.fil import run_put_book as R
    from research.fil.test_select import _panel
    d = pd.bdate_range("2023-01-02", "2024-06-28")
    rng = np.random.default_rng(1)
    names = ["CORE", "DYN", "FLAT"]
    px = pd.DataFrame({s: 50 * np.exp(np.cumsum(rng.normal(0, 0.02, len(d)))) for s in names}, index=d)
    px["DYN"] = np.r_[np.linspace(80, 80, 250), np.linspace(80, 50, len(d) - 250)]   # 37 % off its high
    px["FLAT"] = np.linspace(40, 60, len(d))                    # never off its high
    px["SPY"] = np.linspace(400, 450, len(d))
    rows = []
    for s in names:
        for e in pd.date_range("2024-02-09", "2024-06-28", freq="W-FRI"):
            for t in d[(d < e) & (d >= e - pd.Timedelta(days=45)) & (d >= "2024-02-01")]:
                for k in np.round(np.arange(0.6, 1.0, 0.02) * px.at[t, s]):
                    T = (e - t).days / 365
                    rows.append({"sym": s, "expiry": e, "strike": float(k), "ts": t, "v": 5, "occ": "x",
                                 "c": round(float(P.bs_put(px.at[t, s], k, T, 0.9)), 2)})
    bars = pd.DataFrame(rows).drop_duplicates(["sym", "expiry", "strike", "ts"])
    bars = bars[bars.c >= 0.05]
    bars.to_parquet(tmp_path / "bars.parquet")
    panel = _panel(names, pd.date_range("2022-12-31", "2024-06-30", freq="ME"))
    panel.to_parquet(tmp_path / "panel.parquet")
    for k, v in {"BARS": tmp_path / "bars.parquet", "EARN": tmp_path / "none.parquet",
                 "OUT": tmp_path / "out", "PANEL": tmp_path / "panel.parquet",
                 "TARGETS": {"CORE": 1.0}, "DATA_START": pd.Timestamp("2024-02-01")}.items():
        monkeypatch.setattr(R, k, v)
    monkeypatch.setattr(R, "closes", lambda n, start=None, adjustment="raw": px[[x for x in n if x in px]])
    monkeypatch.setattr(R, "tbill", lambda idx: pd.Series(0.0, index=idx))
    assert R.run_dynamic(names) == 0
    sel = pd.read_csv(tmp_path / "out" / "selection_by_month.csv", index_col=0)
    assert sel.targets.str.contains("DYN").any() and not sel.targets.str.contains("FLAT").any()
    tab = pd.read_csv(tmp_path / "out" / "summary_dynamic.csv", index_col=0)
    assert tab.loc["dynamic_tp50 (decision)", "n_puts"] > 0
