"""Split arithmetic, the monthly table and symbol-reuse detection, offline."""
from __future__ import annotations

import numpy as np
import pandas as pd

from backtest.config import Settings
from research.fundamental_ls import prices as P


def _splits():
    frame = pd.DataFrame({"symbol": ["NVDA", "NVDA", "XYZ"],
                          "ex_date": pd.to_datetime(["2021-07-20", "2024-06-10", "2020-03-02"]),
                          "old_rate": [1, 1, 10], "new_rate": [4, 10, 1], "kind": ["f", "f", "r"]})
    return frame.assign(ratio=lambda d: d["new_rate"] / d["old_rate"])


def test_cumulative_split_factor_walks_the_split_table():
    dates = ["2021-07-19", "2021-07-20", "2024-06-09", "2024-06-10", "2026-01-01", "2020-03-02", "2020-01-01"]
    symbols = ["NVDA"] * 5 + ["XYZ", "AAPL"]
    out = P.cumulative_split_factor(_splits(), symbols, dates)
    assert list(out) == [1.0, 4.0, 4.0, 40.0, 40.0, 0.1, 1.0]


def test_cumulative_split_factor_empty_table_is_ones():
    assert list(P.cumulative_split_factor(pd.DataFrame(), ["A", "B"], ["2020-01-01"] * 2)) == [1.0, 1.0]


def _daily(n=70, start="2024-01-02"):
    idx = pd.bdate_range(start, periods=n)
    close = pd.DataFrame({"A": np.linspace(10, 20, n), "B": np.linspace(100, 50, n)}, index=idx)
    close.loc[idx[50:], "B"] = np.nan                     # B delists
    volume = pd.DataFrame(1000.0, index=idx, columns=["A", "B"])
    return close, volume


def test_monthly_price_table_rows_only_where_a_close_exists():
    close, volume = _daily()
    ends = pd.DatetimeIndex([d for d in close.index if d == close.index[close.index.month == d.month][-1]])
    table = P.monthly_price_table(close, volume, close * 0.9, ends)
    syms = table.index.get_level_values("symbol")
    assert "B" not in syms[table.index.get_level_values("month_end") > close.index[49]]
    first = table.loc[(ends[0], "A")]
    assert np.isnan(first["dollar_volume_63d"])            # fewer than 40 sessions
    last = table.loc[(ends[-1], "A")]
    assert last["dollar_volume_63d"] > 0 and last["price_adj"] == 0.9 * last["price"]
    assert last["first_date"] == close.index[0]
    assert table.loc[(ends[-1], "A"), "last_date"] == close.index[-1]


def test_detect_reused_symbols_flags_an_internal_gap():
    idx = pd.bdate_range("2020-01-01", periods=200)
    close = pd.DataFrame({"GAP": 1.0, "OK": 1.0, "TAIL": 1.0}, index=idx)
    close.loc[idx[50:150], "GAP"] = np.nan                 # 100 missing sessions inside the span
    close.loc[idx[150:], "TAIL"] = np.nan                  # delisted: no internal gap
    assets = pd.DataFrame({"symbol": ["OK"], "symbol_reused": [True]})
    out = P.detect_reused_symbols(close, assets).set_index("symbol")
    assert out.loc["GAP", "symbol_reused"] and out.loc["GAP", "gap_sessions"] == 100
    assert out.loc["OK", "symbol_reused"]                  # from the asset master
    assert not out.loc["TAIL", "symbol_reused"]


class FakeClient:
    def calendar(self, start, end):
        days = pd.bdate_range(start, end)
        return [{"date": d.date().isoformat(), "open": "09:30", "close": "16:00"} for d in days]

    def close(self):
        pass


def test_month_ends_is_the_last_session_of_each_month():
    settings = Settings(api_key="k", secret_key="s")
    ends = P.month_ends("2024-01-01", "2024-03-31", client=FakeClient(), settings=settings)
    assert list(ends.strftime("%Y-%m-%d")) == ["2024-01-31", "2024-02-29", "2024-03-29"]


def test_fetch_splits_parses_both_kinds():
    class Client:
        def paginate(self, path, params):
            yield {"corporate_actions": {
                "forward_splits": [{"symbol": "NVDA", "ex_date": "2024-06-10", "old_rate": 1, "new_rate": 10}],
                "reverse_splits": [{"symbol": "XYZ", "ex_date": "2020-03-02", "old_rate": 10, "new_rate": 1}],
            }}

        def close(self):
            pass

    out = P.fetch_splits(Client(), start="2020-01-01", end="2024-12-31",
                         settings=Settings(api_key="k", secret_key="s")).set_index("symbol")
    assert out.loc["NVDA", "ratio"] == 10 and out.loc["XYZ", "ratio"] == 0.1


def test_rejected_batch_is_retried_symbol_by_symbol(monkeypatch):
    from backtest.client import AlpacaError
    calls = []

    def fake_load_bars(symbols, start, end, timeframe, *, adjustment, settings):
        calls.append(list(symbols))
        if "BAD" in symbols:
            raise AlpacaError(400, "invalid symbol", "u")
        idx = pd.MultiIndex.from_product([pd.bdate_range("2024-01-02", periods=3), list(symbols)],
                                         names=["timestamp", "symbol"])
        panel = type("P", (), {})()
        panel.frame = pd.DataFrame({"close": 1.0}, index=idx)
        return panel

    monkeypatch.setattr(P, "load_bars", fake_load_bars)
    counts, errors = P._load_counts(["AAA", "BAD", "CCC"], "2024-01-01", "2024-02-01", "raw",
                                    Settings(api_key="k", secret_key="s"))
    assert counts == {"AAA": 3, "CCC": 3} and "BAD" in errors
    assert calls[0] == ["AAA", "BAD", "CCC"] and len(calls) == 4
