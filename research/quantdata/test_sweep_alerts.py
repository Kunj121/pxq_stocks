"""Tests for the golden-sweep alerter. No network, no Slack.

    python -m pytest research/quantdata/test_sweep_alerts.py -q

The screen is the product here, so most of these are about which prints get
through it. The direction cases matter most: a CALL is not automatically
bullish, and getting that backwards inverts the majority of real signals.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sweep_alerts as A  # noqa: E402


def print_row(**over):
    """One sweep print, qualifying by default. Override a field to break it."""
    row = {
        "id": "p1",
        "ts": pd.Timestamp("2026-09-22 13:27:20", tz="America/New_York"),
        "ticker": "NVDA",
        "contractType": "CALL",
        "tradeSideCode": "ASK",
        "strikePrice": 180.0,
        "expirationDate": "2026-10-16",
        "dte": 24,
        "greeks.delta": 0.52,
        "impliedVolatility": 72.813,
        "premium": 1_500_000.0,
        "optionPrice": 5.0,
        "stockPrice": 178.0,
        "size": 100,
        "volume": 250,
        "openInterest": 900,
        "isOpeningPosition": True,
        "sector": "Technology",
        "isETF": False,
        "isIndex": False,
        "isGoldenSweep": False,
        "isUnusual": False,
        "tradeType": "ISO",
        "tradeConsolidationType": "SWEEP",
        "session": "2026-09-22",
    }
    row.update(over)
    return row


def flow(*rows):
    return pd.DataFrame(list(rows) or [print_row()])


# -- the screen ------------------------------------------------------------

def test_a_qualifying_print_passes():
    assert len(A.screen(flow())) == 1


@pytest.mark.parametrize("delta", [0.29, 0.71, 0.05, 0.95])
def test_delta_outside_the_band_is_rejected(delta):
    assert len(A.screen(flow(print_row(**{"greeks.delta": delta})))) == 0


@pytest.mark.parametrize("delta", [0.30, 0.50, 0.70])
def test_delta_band_is_inclusive_at_both_ends(delta):
    assert len(A.screen(flow(print_row(**{"greeks.delta": delta})))) == 1


def test_negative_delta_is_compared_by_magnitude():
    """Puts carry a negative delta; the band is on |delta|."""
    row = print_row(contractType="PUT", **{"greeks.delta": -0.52})
    assert len(A.screen(flow(row))) == 1


def test_etf_is_excluded():
    assert len(A.screen(flow(print_row(ticker="QQQ", isETF=True)))) == 0


def test_index_is_excluded():
    assert len(A.screen(flow(print_row(ticker="NDX", isIndex=True)))) == 0


def test_funds_can_be_kept_deliberately():
    got = A.screen(flow(print_row(ticker="QQQ", isETF=True)), exclude_funds=False)
    assert len(got) == 1


def test_premium_below_the_floor_is_rejected():
    assert len(A.screen(flow(print_row(premium=999_999.0)))) == 0


def test_premium_floor_is_inclusive():
    assert len(A.screen(flow(print_row(premium=1_000_000.0)))) == 1


def test_mid_market_has_no_aggressor_and_is_dropped():
    """No side means no direction. Dropped, never guessed."""
    assert len(A.screen(flow(print_row(tradeSideCode="MID_MARKET")))) == 0


def test_named_tickers_can_be_suppressed():
    got = A.screen(flow(print_row(ticker="SNDK")), exclude_tickers=("SNDK",))
    assert len(got) == 0


def test_sndk_is_not_suppressed_by_default():
    """directional.triggers() drops SNDK on cost. An alert is not a position."""
    assert len(A.screen(flow(print_row(ticker="SNDK")))) == 1


def test_empty_input_survives():
    assert len(A.screen(pd.DataFrame())) == 0


# -- direction: contractType x tradeSideCode -------------------------------

@pytest.mark.parametrize("right,side,expected", [
    ("CALL", "ASK",       "BULL"),   # bought calls
    ("CALL", "ABOVE_ASK", "BULL"),
    ("CALL", "BID",       "BEAR"),   # sold calls — a CALL that is not bullish
    ("CALL", "BELOW_BID", "BEAR"),
    ("PUT",  "ASK",       "BEAR"),   # bought puts
    ("PUT",  "BID",       "BULL"),   # sold puts
])
def test_direction_reads_the_aggressor_side_not_just_call_put(right, side, expected):
    row = print_row(contractType=right, tradeSideCode=side,
                    **{"greeks.delta": 0.52 if right == "CALL" else -0.52})
    assert A.screen(flow(row)).iloc[0]["direction"] == expected


# -- message ----------------------------------------------------------------

def test_alert_names_ticker_strike_expiry_and_type():
    row = A.screen(flow()).iloc[0]
    text = A.format_alert(row)
    for expected in ("NVDA", "CALL", "$180", "2026-10-16", "BULL", "0.52"):
        assert expected in text, f"{expected!r} missing from {text!r}"


def test_alert_shows_a_sold_call_as_bearish():
    row = A.screen(flow(print_row(tradeSideCode="BID"))).iloc[0]
    text = A.format_alert(row)
    assert "BEAR" in text and "hit the bid" in text


def test_strike_drops_trailing_zeros_but_keeps_real_cents():
    whole = A.format_alert(A.screen(flow(print_row(strikePrice=180.0))).iloc[0])
    cents = A.format_alert(A.screen(flow(print_row(strikePrice=11.5))).iloc[0])
    assert "$180 " in whole
    assert "$11.5 " in cents


def test_iso_dte_max_lets_iso_run_further_out():
    rows = flow(print_row(tradeType="AUTO", dte=10), print_row(tradeType="AUTO", dte=30),
                print_row(tradeType="ISO", dte=30), print_row(tradeType="ISO", dte=70))
    kept = A.screen(rows, dte_band=(0, 14), iso_dte_max=60)
    assert sorted(zip(kept["tradeType"], kept["dte"])) == [("AUTO", 10), ("ISO", 30)]
    assert len(A.screen(rows, dte_band=(0, 14))) == 1


def test_monitor_tag_on_iso_only(monkeypatch):
    monkeypatch.delenv(A.MONITOR_ID_ENV, raising=False)
    plain = A.format_alert(A.screen(flow(print_row(tradeType="AUTO", dte=10))).iloc[0])
    assert "monitor closely" not in plain
    far = A.format_alert(A.screen(flow(print_row(tradeType="AUTO", dte=30))).iloc[0])
    assert "monitor closely" not in far and "U0CPV3VUT0S" not in far
    iso = A.format_alert(A.screen(flow(print_row(tradeType="ISO", dte=10))).iloc[0])
    assert "@Hemil Patel <@U0CPV3VUT0S> monitor closely (ISO)" in iso and "overnight hold OK only if hedged" in iso
    monkeypatch.setenv(A.MONITOR_ID_ENV, "U123")
    iso_far = A.format_alert(A.screen(flow(print_row(tradeType="ISO", dte=30))).iloc[0])
    assert "<@U123> <@U0CPV3VUT0S> monitor closely (30dte · ISO)" in iso_far


# -- ledger and dedup -------------------------------------------------------

def test_ledger_round_trips(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-09-22", A.screen(flow()))
    assert set(A.load_ledger("2026-09-22")["id"]) == {"p1"}


def test_ledger_is_empty_for_an_unseen_session(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    assert len(A.load_ledger("1999-01-01")) == 0


def test_poll_suppresses_ids_already_seen(monkeypatch):
    monkeypatch.setattr(A.F, "sweeps",
                        lambda *a, **k: flow(print_row(id="p1"), print_row(id="p2")))

    assert set(A.poll("2026-09-22", set(), 1_000_000)["id"]) == {"p1", "p2"}
    assert set(A.poll("2026-09-22", {"p1"}, 1_000_000)["id"]) == {"p2"}
    assert len(A.poll("2026-09-22", {"p1", "p2"}, 1_000_000)) == 0


def test_poll_on_an_empty_feed_returns_nothing(monkeypatch):
    monkeypatch.setattr(A.F, "sweeps", lambda *a, **k: pd.DataFrame())
    assert len(A.poll("2026-09-22", set(), 1_000_000)) == 0


# -- market hours -----------------------------------------------------------

@pytest.mark.parametrize("when,expected", [
    ("2026-09-22 09:29", False),   # Tuesday, pre-open
    ("2026-09-22 09:30", True),
    ("2026-09-22 12:00", True),
    ("2026-09-22 16:00", True),
    ("2026-09-22 16:01", False),
    ("2026-09-18 12:00", True),    # Friday
    ("2026-09-19 12:00", False),   # Saturday
    ("2026-09-20 12:00", False),   # Sunday
    ("2026-09-21 12:00", True),    # Monday
    ("2026-12-25 12:00", False),   # Christmas, a Friday
    ("2026-12-24 12:00", True),    # half day: still open in the morning
    ("2027-01-01 10:00", False),   # New Year's Day
    ("2027-03-26 10:00", False),   # Good Friday
    ("2027-06-18 10:00", False),   # Juneteenth (Sat) observed Friday
    ("2027-07-05 10:00", False),   # July 4th (Sun) observed Monday
    ("2027-12-24 10:00", False),   # Christmas (Sat) observed Friday
    ("2027-12-27 10:00", True),
])
def test_market_hours(when, expected):
    now = pd.Timestamp(when, tz="America/New_York")
    assert A.market_is_open(now) is expected


def test_holidays_are_all_weekdays_and_cover_this_year_and_next():
    days = [pd.Timestamp(d) for d in A.NYSE_HOLIDAYS]
    assert all(d.weekday() < 5 for d in days)
    assert {d.year for d in days} >= {2026, 2027}
    assert len(A.NYSE_HOLIDAYS) == 20


# -- spot, size, volume, open interest --------------------------------------

def test_alert_carries_spot_size_volume_and_open_interest():
    row = A.screen(flow(print_row(stockPrice=178.42, size=100,
                                  volume=250, openInterest=900))).iloc[0]
    text = A.format_alert(row)
    assert "spot $178.42" in text
    assert "size 100" in text
    assert "vol 250 vs OI 900" in text


def test_large_counts_get_thousands_separators():
    row = A.screen(flow(print_row(size=2509, volume=3101,
                                  openInterest=19906))).iloc[0]
    text = A.format_alert(row)
    assert "size 2,509" in text and "vol 3,101 vs OI 19,906" in text


def test_spot_keeps_two_decimals():
    """A price is not a count: 87.2 must not render as 87."""
    row = A.screen(flow(print_row(stockPrice=87.2))).iloc[0]
    assert "spot $87.20" in A.format_alert(row)


def test_a_missing_field_degrades_to_a_dash_not_a_crash():
    """The vendor populated these on every print observed, but an alert must
    still send if one goes null — a missing count is not worth losing a signal."""
    import numpy as np
    row = A.screen(flow(print_row(volume=np.nan, openInterest=np.nan))).iloc[0]
    text = A.format_alert(row)
    assert "vol ? vs OI ?" in text
    assert "NVDA" in text and "CALL" in text


def test_alert_is_four_lines():
    text = A.format_alert(A.screen(flow(print_row(tradeType="AUTO"))).iloc[0])
    assert len(text.split("\n")) == 4


def test_volume_is_recorded_in_the_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-09-22", A.screen(flow()))
    saved = A.load_ledger("2026-09-22")
    assert "volume" in saved.columns and int(saved.iloc[0]["volume"]) == 250


def test_size_is_the_trade_size_not_the_pandas_attribute():
    """`Series.size` is the element count. Reading it as the trade size gives a
    plausible wrong number, so the same row must format identically whether it
    arrives as a Series or as an itertuples namedtuple."""
    hits = A.screen(flow(print_row(size=2509)))
    as_series = A.format_alert(hits.iloc[0])
    as_tuple = A.format_alert(next(hits.itertuples()))
    assert as_series == as_tuple
    assert "size 2,509" in as_series


# -- implied volatility and cost per contract -------------------------------

def test_iv_renders_as_a_percent_not_a_decimal():
    """The vendor already scales it: 72.813 means 72.8%, not 7281%."""
    row = A.screen(flow(print_row(impliedVolatility=72.813))).iloc[0]
    assert "IV 72.8%" in A.format_alert(row)


def test_cost_per_contract_is_option_price_times_one_hundred():
    row = A.screen(flow(print_row(optionPrice=1.69))).iloc[0]
    text = A.format_alert(row)
    assert "$1.69 ea" in text
    assert "$169 per contract" in text


def test_cost_per_contract_makes_an_expensive_name_obvious():
    """The number that justifies --exclude SNDK, shown in the alert itself."""
    row = A.screen(flow(print_row(ticker="SNDK", optionPrice=135.50,
                                  premium=1_029_830.0))).iloc[0]
    assert "$13,550 per contract" in A.format_alert(row)


def test_missing_option_price_degrades_to_a_dash():
    import numpy as np
    row = A.screen(flow(print_row(optionPrice=np.nan))).iloc[0]
    text = A.format_alert(row)
    assert "$? ea" in text and "$? per contract" in text


def test_iv_is_recorded_in_the_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-09-22", A.screen(flow()))
    saved = A.load_ledger("2026-09-22")
    assert "impliedVolatility" in saved.columns
    assert round(float(saved.iloc[0]["impliedVolatility"]), 3) == 72.813


# -- volume / open interest -------------------------------------------------

@pytest.mark.parametrize("volume,oi,expected", [
    (100, 1000, "routine"),      # 0.1
    (400, 1000, "routine"),      # 0.4, just under
    (500, 1000, "notable"),      # 0.5, band edge
    (1500, 1000, "notable"),     # 1.5
    (2000, 1000, "fresh"),       # 2.0, band edge
    (4900, 1000, "fresh"),
    (5000, 1000, "investigate"), # 5.0, band edge
    (50000, 1000, "investigate"),
])
def test_vol_oi_bands(volume, oi, expected):
    row = A.screen(flow(print_row(volume=volume, openInterest=oi))).iloc[0]
    assert A.vol_oi_band(row["vol_oi"], row["openInterest"]) == expected


def test_zero_open_interest_is_a_new_strike_not_an_infinite_ratio():
    # Through prepare(), not screen(): a zero-OI print never passes the screen
    # now, but the ratio arithmetic and the words still serve the dashboard.
    row = A.prepare(flow(print_row(volume=119, openInterest=0))).iloc[0]
    assert pd.isna(row["vol_oi"]), "division by zero must not produce inf"
    assert A.vol_oi_band(row["vol_oi"], row["openInterest"]) == "new strike"
    assert "new strike" in A.format_alert(row)


def test_alert_shows_the_ratio_and_its_band():
    row = A.screen(flow(print_row(volume=7011, openInterest=927))).iloc[0]
    text = A.format_alert(row)
    assert "vol 7,011 vs OI 927" in text
    assert "7.6x" in text and "investigate" in text


def test_min_vol_oi_filters():
    low = flow(print_row(id="lo", volume=100, openInterest=1000))    # 0.1
    high = flow(print_row(id="hi", volume=5000, openInterest=1000))  # 5.0
    both = pd.concat([low, high], ignore_index=True)
    assert set(A.screen(both, min_vol_oi=2.0)["id"]) == {"hi"}
    assert set(A.screen(both)["id"]) == {"lo", "hi"}


def test_a_new_strike_never_alerts():
    """Zero open interest is a gate in its own right, not a floor you opt into:
    no flag combination lets it through, the ratio exemption included."""
    row = flow(print_row(volume=119, openInterest=0))
    assert len(A.screen(row)) == 0
    assert len(A.screen(row, min_vol_oi=5.0)) == 0
    assert len(A.screen(row, min_oi=0)) == 0


# -- days to expiry ---------------------------------------------------------

@pytest.mark.parametrize("dte,band,passes", [
    (24, (0, float("inf")), True),
    (24, (7, 60), True),
    (3, (7, 60), False),
    (115, (7, 60), False),
    (7, (7, 60), True),      # inclusive low
    (60, (7, 60), True),     # inclusive high
])
def test_dte_band(dte, band, passes):
    got = A.screen(flow(print_row(dte=dte)), dte_band=band)
    assert (len(got) == 1) is passes


def test_dte_and_delta_apply_together():
    """Their point: 45dte at 0.15 delta is a different signal from 45dte at 0.60."""
    thin = flow(print_row(id="thin", dte=45, **{"greeks.delta": 0.12}))
    fat = flow(print_row(id="fat", dte=45, **{"greeks.delta": 0.60}))
    both = pd.concat([thin, fat], ignore_index=True)
    got = A.screen(both, dte_band=(30, 60), delta_band=(0.35, 0.70))
    assert set(got["id"]) == {"fat"}


def test_delta_band_is_configurable():
    row = flow(print_row(**{"greeks.delta": 0.32}))
    assert len(A.screen(row, delta_band=(0.30, 0.70))) == 1
    assert len(A.screen(row, delta_band=(0.35, 0.70))) == 0


# -- repeated flow ----------------------------------------------------------

def history(*rows):
    return A.prepare(pd.DataFrame(list(rows)))


def test_recurrence_counts_only_earlier_prints():
    """Point-in-time: a print after the trigger cannot inform it."""
    trigger = A.screen(flow(print_row(id="t", tradeType="AUTO",
                                      ts=pd.Timestamp("2026-09-22 13:00", tz="America/New_York"))))
    past = print_row(id="a", ts=pd.Timestamp("2026-09-22 10:00", tz="America/New_York"))
    future = print_row(id="b", ts=pd.Timestamp("2026-09-22 15:00", tz="America/New_York"))
    got = A.recurrence(trigger, history(past, future))
    assert int(got.iloc[0]["prior_n"]) == 1


def test_recurrence_separates_agreeing_from_opposing_flow():
    trigger = A.screen(flow(print_row(id="t", ts=pd.Timestamp("2026-09-22 13:00", tz="America/New_York"))))
    agree = print_row(id="a", ts=pd.Timestamp("2026-09-22 10:00", tz="America/New_York"))
    oppose = print_row(id="o", tradeSideCode="BID",
                       ts=pd.Timestamp("2026-09-22 11:00", tz="America/New_York"))
    got = A.recurrence(trigger, history(agree, oppose)).iloc[0]
    assert int(got["same_dir_n"]) == 1
    assert int(got["opp_dir_n"]) == 1
    assert got["aligned"] == pytest.approx(0.0), "equal both ways is no conviction"


def test_conviction_is_positive_when_prior_flow_agrees():
    trigger = A.screen(flow(print_row(id="t", ts=pd.Timestamp("2026-09-22 13:00", tz="America/New_York"))))
    agree = [print_row(id=f"a{i}", ts=pd.Timestamp(f"2026-09-22 1{i}:00", tz="America/New_York"))
             for i in range(3)]
    got = A.recurrence(trigger, history(*agree)).iloc[0]
    assert got["aligned"] == pytest.approx(1.0)


def test_strike_neighbourhood_and_same_expiry_are_counted():
    trigger = A.screen(flow(print_row(id="t", strikePrice=180.0,
                                      ts=pd.Timestamp("2026-09-22 13:00", tz="America/New_York"))))
    near = print_row(id="n", strikePrice=185.0,   # inside 10%
                     ts=pd.Timestamp("2026-09-22 10:00", tz="America/New_York"))
    far = print_row(id="f", strikePrice=300.0, expirationDate="2027-01-15",
                    ts=pd.Timestamp("2026-09-22 11:00", tz="America/New_York"))
    got = A.recurrence(trigger, history(near, far)).iloc[0]
    assert int(got["near_strike_n"]) == 1
    assert int(got["same_expiry_n"]) == 1


def test_recurrence_without_history_yields_nulls_not_a_crash():
    trigger = A.screen(flow())
    got = A.recurrence(trigger, pd.DataFrame())
    assert len(got) == 1 and pd.isna(got.iloc[0]["prior_n"])


def test_alert_omits_the_recurrence_line_when_there_is_no_history():
    row = A.recurrence(A.screen(flow(print_row(tradeType="AUTO"))), pd.DataFrame()).iloc[0]
    text = A.format_alert(row)
    assert "prior" not in text
    assert len(text.split("\n")) == 4


def test_alert_adds_a_fifth_line_when_history_exists():
    trigger = A.screen(flow(print_row(id="t", tradeType="AUTO", ts=pd.Timestamp("2026-09-22 13:00", tz="America/New_York"))))
    past = print_row(id="a", ts=pd.Timestamp("2026-09-22 10:00", tz="America/New_York"))
    row = A.recurrence(trigger, history(past)).iloc[0]
    text = A.format_alert(row)
    assert len(text.split("\n")) == 5
    assert "1 prior" in text and "1 same way" in text


# -- open interest floor ----------------------------------------------------

@pytest.mark.parametrize("oi,passes", [
    (0, False), (1, False), (2, True), (900, True),
])
def test_min_oi_of_two_means_greater_than_one(oi, passes):
    """Open interest is an integer, so "greater than 1" is exactly >= 2."""
    got = A.screen(flow(print_row(openInterest=oi)), min_oi=2)
    assert (len(got) == 1) is passes


def test_min_oi_is_off_by_default_but_zero_still_fails():
    """The floor is opt-in; the zero gate is not. OI of 1 passes with no
    flags, OI of 0 never does."""
    assert len(A.screen(flow(print_row(openInterest=1)))) == 1
    assert len(A.screen(flow(print_row(openInterest=0)))) == 0


def test_unknown_open_interest_is_not_treated_as_zero():
    import numpy as np
    row = flow(print_row(openInterest=np.nan))
    assert len(A.screen(row)) == 1, "null is unknown, not zero: the gate lets it by"
    assert len(A.screen(row, min_oi=2)) == 1, "null is unknown, not a failure"


def test_dte_under_sixty_excludes_leaps():
    near = flow(print_row(id="near", dte=24))
    leap = flow(print_row(id="leap", dte=115))
    both = pd.concat([near, leap], ignore_index=True)
    assert set(A.screen(both, dte_band=(0, 60))["id"]) == {"near"}


# -- call side --------------------------------------------------------------

def sided(right, side, **over):
    delta = 0.52 if right == "CALL" else -0.52
    return flow(print_row(contractType=right, tradeSideCode=side,
                          **{"greeks.delta": delta}, **over))


@pytest.mark.parametrize("side,passes", [
    ("ABOVE_ASK", True), ("ASK", True),
    ("BID", False), ("BELOW_BID", False), ("MID_MARKET", False),
])
def test_call_side_bullish_requires_a_bought_call(side, passes):
    assert (len(A.screen(sided("CALL", side), call_side="bullish")) == 1) is passes


@pytest.mark.parametrize("side,passes", [
    ("ABOVE_ASK", True), ("ASK", False), ("BID", False),
])
def test_call_side_above_ask_is_stricter_still(side, passes):
    assert (len(A.screen(sided("CALL", side), call_side="above-ask")) == 1) is passes


@pytest.mark.parametrize("mode", ["any", "bullish", "above-ask"])
@pytest.mark.parametrize("side", ["ABOVE_ASK", "ASK", "BID", "BELOW_BID"])
def test_puts_are_never_constrained_by_call_side(mode, side):
    """The asymmetry is the request, not an oversight."""
    assert len(A.screen(sided("PUT", side), call_side=mode)) == 1


def test_call_side_any_is_the_default_and_changes_nothing():
    for side in ("ABOVE_ASK", "ASK", "BID", "BELOW_BID"):
        assert len(A.screen(sided("CALL", side))) == 1


def test_an_unknown_call_side_is_rejected_loudly():
    with pytest.raises(ValueError, match="call_side"):
        A.screen(flow(), call_side="whatever")


def test_above_ask_is_visually_distinct_in_the_alert():
    """The thing being asked about should not read as one phrase among many."""
    row = A.screen(sided("CALL", "ABOVE_ASK")).iloc[0]
    assert "THROUGH the offer" in A.format_alert(row)
    plain = A.format_alert(A.screen(sided("CALL", "ASK")).iloc[0])
    assert "THROUGH" not in plain


# -- absolute expiry bounds -------------------------------------------------

@pytest.mark.parametrize("lo,hi,passes", [
    (None, None, True),
    ("2026-10-01", None, True),
    (None, "2026-11-01", True),
    ("2026-10-01", "2026-11-01", True),
    ("2026-11-01", None, False),      # expiry 2026-10-16 is before the floor
    (None, "2026-10-01", False),
])
def test_absolute_expiry_bounds(lo, hi, passes):
    row = flow(print_row(expirationDate="2026-10-16"))
    got = A.screen(row, expiry_min=lo, expiry_max=hi)
    assert (len(got) == 1) is passes


def test_absolute_expiry_is_independent_of_dte():
    """One pins a cycle, the other is a rolling window; both can apply."""
    row = flow(print_row(expirationDate="2026-10-16", dte=24))
    assert len(A.screen(row, dte_band=(0, 60), expiry_max="2026-10-31")) == 1
    assert len(A.screen(row, dte_band=(0, 10), expiry_max="2026-10-31")) == 0


# -- signal date (when the print happened) ----------------------------------

def at(when):
    return flow(print_row(ts=pd.Timestamp(when, tz="America/New_York")))


@pytest.mark.parametrize("lo,hi,passes", [
    (None, None, True),
    ("2026-09-22", None, True),
    (None, "2026-09-22", True),
    ("2026-09-22", "2026-09-22", True),    # one date means that whole session
    ("2026-09-23", None, False),
    (None, "2026-09-21", False),
])
def test_signal_date_bounds(lo, hi, passes):
    got = A.screen(at("2026-09-22 13:27"), signal_min=lo, signal_max=hi)
    assert (len(got) == 1) is passes


def test_a_bare_upper_date_means_end_of_day_not_midnight():
    """Read literally, --signal-max 2026-09-22 would exclude the whole session
    it names. A filter that silently returns nothing is a bad filter."""
    late = at("2026-09-22 15:59")
    assert len(A.screen(late, signal_max="2026-09-22")) == 1


def test_signal_bounds_accept_a_time_of_day():
    morning = at("2026-09-22 09:45")
    afternoon = at("2026-09-22 15:45")
    both = pd.concat([morning, afternoon], ignore_index=True)
    got = A.screen(both, signal_min="2026-09-22 12:00")
    assert len(got) == 1
    assert got.iloc[0]["ts"].hour == 15


def test_signal_date_is_independent_of_expiry_date():
    """One is when it printed, the other is when it expires."""
    row = flow(print_row(ts=pd.Timestamp("2026-09-22 13:00", tz="America/New_York"),
                         expirationDate="2026-10-16"))
    assert len(A.screen(row, signal_max="2026-09-22", expiry_min="2026-10-01")) == 1
    assert len(A.screen(row, signal_max="2026-09-21", expiry_min="2026-10-01")) == 0


def test_alert_names_the_date_not_only_the_clock():
    """Scrolling back through Slack, a bare time cannot be placed in a session."""
    text = A.format_alert(A.screen(at("2026-09-22 13:27:20")).iloc[0])
    assert "Tue 22 Sep 13:27:20 ET" in text


# -- what counts as a golden sweep ------------------------------------------

def test_golden_modes_map_to_distinct_pulls():
    assert A.GOLDEN_MODES["iso"] == {"trade_types": ("ISO",), "golden": None}
    assert A.GOLDEN_MODES["badge"] == {"trade_types": None, "golden": True}
    assert A.GOLDEN_MODES["both"] == {"trade_types": ("ISO",), "golden": True}


@pytest.mark.parametrize("mode,expect_iso,expect_badge", [
    ("iso", True, False),
    ("badge", False, True),
    ("both", True, True),
])
def test_poll_asks_the_feed_for_the_right_population(monkeypatch, mode,
                                                     expect_iso, expect_badge):
    seen = {}

    def _sweeps(session, **kw):
        seen.update(kw)
        return flow()

    monkeypatch.setattr(A.F, "sweeps", _sweeps)
    A.poll("2026-09-22", set(), 1_000_000, golden=mode)
    assert (seen.get("trade_types") == ("ISO",)) is expect_iso
    assert (seen.get("golden") is True) is expect_badge


def test_an_unknown_golden_mode_is_rejected(monkeypatch):
    monkeypatch.setattr(A.F, "sweeps", lambda *a, **k: flow())
    with pytest.raises(KeyError):
        A.poll("2026-09-22", set(), 1_000_000, golden="whatever")


def test_context_follows_the_same_definition(monkeypatch):
    """Recurrence judged against a different population than the trigger would
    compare apples to oranges."""
    seen = {}

    def _sweeps(session=None, **kw):
        seen.update(kw)
        return pd.DataFrame()

    monkeypatch.setattr(A.F, "sweeps", _sweeps)
    A.context("2026-09-22", lookback=3, golden="badge")
    assert seen.get("golden") is True and seen.get("trade_types") is None


# -- contract type, side, and why there is no sentiment filter --------------

@pytest.mark.parametrize("keep,right,passes", [
    ((), "CALL", True), ((), "PUT", True),
    (("CALL",), "CALL", True), (("CALL",), "PUT", False),
    (("PUT",), "PUT", True), (("PUT",), "CALL", False),
    (("CALL", "PUT"), "PUT", True),
])
def test_contract_type_filter(keep, right, passes):
    delta = 0.52 if right == "CALL" else -0.52
    row = flow(print_row(contractType=right, **{"greeks.delta": delta}))
    assert (len(A.screen(row, contract_types=keep)) == 1) is passes


@pytest.mark.parametrize("keep,side,passes", [
    ((), "ASK", True),
    (("ABOVE_ASK",), "ABOVE_ASK", True),
    (("ABOVE_ASK",), "ASK", False),
    (("ASK", "ABOVE_ASK"), "ASK", True),
    (("BID", "BELOW_BID"), "BELOW_BID", True),
    (("BID", "BELOW_BID"), "ASK", False),
])
def test_side_filter(keep, side, passes):
    assert (len(A.screen(flow(print_row(tradeSideCode=side)), sides=keep)) == 1) is passes


def test_side_and_contract_compose():
    """Bought calls only, the long way round from --call-side."""
    rows = pd.concat([
        flow(print_row(id="ca", contractType="CALL", tradeSideCode="ABOVE_ASK")),
        flow(print_row(id="cb", contractType="CALL", tradeSideCode="BID")),
        flow(print_row(id="pa", contractType="PUT", tradeSideCode="ABOVE_ASK",
                       **{"greeks.delta": -0.52})),
    ], ignore_index=True)
    got = A.screen(rows, contract_types=("CALL",), sides=("ABOVE_ASK",))
    assert set(got["id"]) == {"ca"}


def test_direction_is_the_sentiment_filter():
    """The vendor's sentimentType is the same function of contract type and
    aggressor side, agreeing with `direction` on 100% of prints — so filtering
    direction is filtering sentiment, and a second control would be a lie."""
    bull = A.screen(flow(print_row(tradeSideCode="ASK")))
    bear = A.screen(flow(print_row(tradeSideCode="BID")))
    assert bull.iloc[0]["direction"] == "BULL"
    assert bear.iloc[0]["direction"] == "BEAR"
    # NEUTRAL is exactly the no-aggressor case, which carries no direction.
    assert len(A.screen(flow(print_row(tradeSideCode="MID_MARKET")))) == 0


# -- trade type -------------------------------------------------------------

def typed(t, **over):
    return flow(print_row(tradeType=t, **over))


@pytest.mark.parametrize("keep,actual,passes", [
    ((), "ISO", True), ((), "AUTO", True),
    (("ISO",), "ISO", True),
    (("ISO",), "AUTO", False),
    (("ISO",), "MULTI_AUTO_COB", False),
    (("ISO", "AUTO"), "AUTO", True),
    (("MULTI_AUTO_COB",), "MULTI_AUTO_COB", True),
])
def test_trade_type_filter(keep, actual, passes):
    assert (len(A.screen(typed(actual), trade_types=keep)) == 1) is passes


def test_trade_type_composes_with_golden_mode_rather_than_replacing_it():
    """The badge is a pull, the type is a screen. Requiring both is legitimate
    and very restrictive: only ~3% of badge prints route as ISO."""
    rows = pd.concat([
        typed("ISO", id="a"),
        typed("AUTO", id="b"),
        typed("MULTI_AUTO_COB", id="c"),
    ], ignore_index=True)
    assert len(A.screen(rows)) == 3
    assert set(A.screen(rows, trade_types=("ISO",))["id"]) == {"a"}


def test_trade_type_is_off_by_default():
    assert len(A.screen(typed("MULTI_AUTO_COB"))) == 1


def test_alert_names_the_routing_type():
    text = A.format_alert(A.screen(typed("MULTI_AUTO_COB")).iloc[0])
    assert "MULTI_AUTO_COB · BULL" in text


def test_iso_is_bold_and_nothing_else_is():
    """ISO is the one value that says the order genuinely swept multiple
    exchanges. Bolding everything would emphasise nothing."""
    iso = A.format_alert(A.screen(typed("ISO")).iloc[0])
    auto = A.format_alert(A.screen(typed("AUTO")).iloc[0])
    assert "*ISO* · BULL" in iso
    assert "*AUTO*" not in auto and "AUTO · BULL" in auto


def test_a_missing_routing_type_degrades_to_a_dash():
    import numpy as np
    text = A.format_alert(A.screen(typed(np.nan)).iloc[0])
    assert "? · BULL" in text


def test_routing_type_is_recorded_in_the_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-09-22", A.screen(typed("ISO")))
    assert A.load_ledger("2026-09-22").iloc[0]["tradeType"] == "ISO"


# --- the /MES hedge line ------------------------------------------------------
#
# The arithmetic is exposure = beta x delta x 100 x contracts x spot, hedged with
# -exposure / (SPX x 5). What these pin down is the SIGN and the failure modes:
# a hedge pointing the wrong way is a second position, not a missing one.

@pytest.fixture
def betas(monkeypatch):
    """A stubbed beta table, so no test touches data/spy_betas.parquet."""
    def stub(ticker, beta=2.0, stale=0):
        import spy_betas as B
        monkeypatch.setattr(B, "lookup", lambda t: (beta, stale) if t == ticker
                            else (None, -1))
    return stub


def test_a_bullish_signal_is_hedged_by_selling(betas):
    betas("NVDA")
    text = A.format_alert(A.screen(flow(print_row())).iloc[0], spx=6800.0,
                          hedge_budget=5000.0)
    assert "hedge: SELL" in text


def test_a_bearish_signal_is_hedged_by_buying(betas):
    """Long a put is negative delta, so the book is already short the market and
    the hedge adds length. Getting this backwards doubles the position."""
    betas("NVDA")
    row = A.screen(flow(print_row(contractType="PUT", tradeSideCode="ASK"))).iloc[0]
    assert row["direction"] == "BEAR"
    assert "hedge: BUY" in A.format_alert(row, spx=6800.0, hedge_budget=5000.0)


def test_the_hedge_is_off_unless_a_budget_is_given(betas):
    betas("NVDA")
    assert "hedge:" not in A.format_alert(A.screen(flow(print_row())).iloc[0])


def test_an_unknown_ticker_says_so_rather_than_guessing(betas):
    betas("SOMETHINGELSE")
    text = A.format_alert(A.screen(flow(print_row())).iloc[0], spx=6800.0,
                          hedge_budget=5000.0)
    assert "no beta for NVDA" in text and "hedge: SELL" not in text


def test_a_missing_index_level_says_so_rather_than_guessing(betas):
    betas("NVDA")
    text = A.format_alert(A.screen(flow(print_row())).iloc[0], spx=None,
                          hedge_budget=5000.0)
    assert "SPX level unavailable" in text


def test_stale_beta_is_called_out(betas):
    betas("NVDA", stale=A.BETA_STALE_DAYS + 1)
    text = A.format_alert(A.screen(flow(print_row())).iloc[0], spx=6800.0,
                          hedge_budget=5000.0)
    assert f"beta {A.BETA_STALE_DAYS + 1}d old" in text


def test_fresh_beta_is_not_called_out(betas):
    betas("NVDA", stale=A.BETA_STALE_DAYS - 1)
    assert "d old" not in A.format_alert(A.screen(flow(print_row())).iloc[0],
                                         spx=6800.0, hedge_budget=5000.0)


def test_a_contract_over_budget_reports_the_cost_instead_of_a_hedge(betas):
    betas("NVDA")
    row = A.screen(flow(print_row(optionPrice=200.0))).iloc[0]     # $20,000 a contract
    text = A.format_alert(row, spx=6800.0, hedge_budget=5000.0)
    assert "over the $5,000 budget" in text


def test_the_residual_is_what_rounding_actually_leaves(betas):
    """The whole-contract line is the tradeable one, so its residual has to be
    the real leftover exposure, not the fractional remainder restated."""
    betas("NVDA")
    row = A.screen(flow(print_row())).iloc[0]
    text = A.format_alert(row, spx=6800.0, hedge_budget=5000.0)
    exposure = float(text.split("SPY-equiv")[0].split("$")[-1].replace(",", ""))
    frac = float(text.split("hedge: SELL ")[1].split(" ")[0])
    whole = round(-frac)                       # SELL is a negative position
    expected = abs(exposure + whole * 6800.0 * A.MES_MULT)
    assert f"${expected:,.0f} left unhedged" in text
    # and the fractional hedge really is exact, which is what makes the
    # residual attributable to rounding alone
    # The displayed hedge is rounded to 2dp, so it can only reconcile to within
    # half a display tick of notional: 0.005 x SPX x $5 is about $170.
    assert abs(exposure - frac * 6800.0 * A.MES_MULT) < 0.005 * 6800.0 * A.MES_MULT


@pytest.mark.parametrize("kind,sized", [
    ("ISO", True), ("AUTO", True),
    ("MULTI_AUTO_COB", False), ("MULTI_COB", False), ("MULTI_ISO_COB", False),
    ("AUCT", False),
])
def test_only_single_leg_swept_prints_get_a_hedge_quantity(betas, kind, sized):
    """A spread leg's delta is not the position's delta, and an auction fill is
    not a swept order. Both would produce a confident number about a position
    that was never established."""
    betas("NVDA")
    text = A.format_alert(A.screen(typed(kind)).iloc[0], spx=6800.0,
                          hedge_budget=5000.0)
    assert ("/MES" in text and "not sized" not in text) is sized
    if not sized:
        assert f"not sized — {kind}" in text


# -- Slack threading: each alert's message ts goes in the ledger ----------------
# The paper trader replies under the alert it is acting on, so the alerter has to
# keep the `ts` Slack returned for every alert. These pin that down end to end.

class TokenPoster:
    """Answers like Slack.post on the bot-token path."""

    def __init__(self, channel="C0C43B7KDEH", fail_on=(), reply=None):
        self._token, self.channel, self.webhook = "xoxb-test", channel, None
        self.calls, self.fail_on, self.reply, self.n = [], set(fail_on), reply, 0

    def post(self, text, channel=None, thread_ts=None, blocks=None):
        self.n += 1
        self.calls.append({"text": text, "channel": channel, "thread_ts": thread_ts})
        if self.n in self.fail_on:
            raise RuntimeError("slack is down")
        if self.reply is not None:
            return self.reply
        return {"ok": True, "channel": "C0C43B7KDEH", "ts": f"1765800000.00{self.n:04d}"}


class WebhookPoster:
    """Answers like Slack.post on the webhook path: no ts, no channel."""

    def __init__(self):
        self._token, self.channel, self.webhook, self.calls = None, None, "https://hooks", []

    def post(self, text, channel=None, thread_ts=None, blocks=None):
        if channel or thread_ts:
            raise AssertionError("a webhook-only poster must not be given a channel")
        self.calls.append(text)
        return {"ok": True, "via": "webhook"}


def test_post_alert_names_the_channel_on_the_token_path_and_returns_the_ts():
    p = TokenPoster()
    assert A.post_alert(p, "hi") == ("C0C43B7KDEH", "1765800000.000001")
    assert p.calls[0]["channel"] == "C0C43B7KDEH" and p.calls[0]["thread_ts"] is None


def test_post_alert_webhook_only_posts_and_has_no_thread():
    p = WebhookPoster()
    assert A.post_alert(p, "hi") == (None, None)
    assert p.calls == ["hi"]


def test_post_alert_token_without_a_channel_leaves_routing_to_slack():
    p = TokenPoster(channel=None)
    A.post_alert(p, "hi")
    assert p.calls[0]["channel"] is None


@pytest.mark.parametrize("reply", [None, "ok", {"ok": True}, {"ok": True, "ts": 1765800000.1},
                                   {"ok": True, "ts": ""}, {"ok": True, "ts": "  "},
                                   {"ok": True, "channel": "C1"}])
def test_post_alert_ignores_replies_without_a_usable_ts(reply):
    p = TokenPoster(reply=reply if reply is not None else 0)
    assert A.post_alert(p, "hi") == (None, None)


def test_post_alert_keeps_a_ts_even_without_a_channel():
    p = TokenPoster(reply={"ok": True, "ts": "1765800000.000100"})
    assert A.post_alert(p, "hi") == (None, "1765800000.000100")


def test_post_alert_raises_what_the_poster_raises():
    with pytest.raises(RuntimeError):
        A.post_alert(TokenPoster(fail_on={1}), "hi")


def _real_slack(monkeypatch, token, webhook, channel="C0C43B7KDEH"):
    """The real execution.slack.Slack, with its two transports recorded."""
    from execution.slack import Slack
    for var in ("SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL", "SLACK_CHANNEL"):
        monkeypatch.delenv(var, raising=False)
    s = Slack(token=token, webhook=webhook, channel=channel)
    sent = []

    def api(method, payload, form=False):
        sent.append(("api", method, payload))
        return {"ok": True, "channel": "C0C43B7KDEH", "ts": "1765800000.123456"}

    def hook(text, blocks=None):
        sent.append(("webhook", text))
        return {"ok": True, "via": "webhook"}

    monkeypatch.setattr(s, "_api", api)
    monkeypatch.setattr(s, "_post_webhook", hook)
    return s, sent


def test_post_alert_with_the_real_slack_class_token_only(monkeypatch):
    s, sent = _real_slack(monkeypatch, "xoxb-t", None)
    assert A.post_alert(s, "hi") == ("C0C43B7KDEH", "1765800000.123456")
    assert sent[0][:2] == ("api", "chat.postMessage")
    assert "thread_ts" not in sent[0][2]


def test_post_alert_with_the_real_slack_class_token_and_webhook_uses_the_token(monkeypatch):
    # A webhook post would return no ts, and nothing could thread under the alert.
    s, sent = _real_slack(monkeypatch, "xoxb-t", "https://hooks.slack.com/x")
    assert A.post_alert(s, "hi") == ("C0C43B7KDEH", "1765800000.123456")
    assert [k for k, *_ in sent] == ["api"]


def test_post_alert_with_the_real_slack_class_webhook_only(monkeypatch):
    s, sent = _real_slack(monkeypatch, None, "https://hooks.slack.com/x", channel=None)
    assert A.post_alert(s, "hi") == (None, None)
    assert sent == [("webhook", "hi")]


def _fresh(n=3, index=None):
    rows = [print_row(id=f"p{i}", strikePrice=180.0 + i) for i in range(n)]
    out = A.screen(flow(*rows))
    if index is not None:
        out.index = index
    return out


def test_post_alerts_fills_the_slack_columns_row_by_row():
    p = TokenPoster()
    out = A.post_alerts(p, _fresh(3))
    assert out["slack_ts"].tolist() == ["1765800000.000001", "1765800000.000002",
                                        "1765800000.000003"]
    assert out["slack_channel"].tolist() == ["C0C43B7KDEH"] * 3
    assert out["id"].tolist() == ["p0", "p1", "p2"]
    assert len(p.calls) == 3


def test_post_alerts_one_failure_does_not_stop_the_rest(capsys):
    out = A.post_alerts(TokenPoster(fail_on={2}), _fresh(3))
    assert out["slack_ts"].tolist() == ["1765800000.000001", None, "1765800000.000003"]
    assert out["slack_channel"].tolist() == ["C0C43B7KDEH", None, "C0C43B7KDEH"]
    assert "slack: not sent" in capsys.readouterr().err


def test_post_alerts_without_a_poster_still_prints_and_records_nothing(capsys):
    out = A.post_alerts(None, _fresh(2))
    assert out["slack_ts"].tolist() == [None, None]
    assert out["slack_channel"].tolist() == [None, None]
    assert capsys.readouterr().out.count("NVDA") >= 2


def test_post_alerts_keeps_rows_aligned_on_an_unusual_index():
    out = A.post_alerts(TokenPoster(), _fresh(3, index=[7, 2, 40]))
    assert out.loc[7, "id"] == "p0" and out.loc[7, "slack_ts"] == "1765800000.000001"
    assert out.loc[40, "id"] == "p2" and out.loc[40, "slack_ts"] == "1765800000.000003"


def test_post_alerts_does_not_mutate_its_input():
    fresh = _fresh(2)
    A.post_alerts(TokenPoster(), fresh)
    assert "slack_ts" not in fresh.columns


def test_post_alerts_on_an_empty_frame():
    out = A.post_alerts(TokenPoster(), _fresh(1).iloc[0:0])
    assert len(out) == 0 and "slack_ts" in out.columns


def test_ledger_keeps_the_slack_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-12-15", A.post_alerts(TokenPoster(), _fresh(2)))
    led = A.load_ledger("2026-12-15")
    assert led["slack_ts"].tolist() == ["1765800000.000001", "1765800000.000002"]
    assert led["slack_channel"].tolist() == ["C0C43B7KDEH"] * 2


def test_ledger_mixes_old_rows_without_slack_columns_and_new_rows(tmp_path, monkeypatch):
    # A ledger written before this change (or a cold-start backlog) has no ts columns;
    # the rows appended after it do. Both must survive, and the ts must stay a string.
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    old = _fresh(1)
    A.append_ledger("2026-12-15", old)
    new = A.post_alerts(TokenPoster(), A.screen(flow(print_row(id="q1"))))
    A.append_ledger("2026-12-15", new)
    A.append_ledger("2026-12-15", A.post_alerts(None, A.screen(flow(print_row(id="q2")))))
    led = A.load_ledger("2026-12-15")
    assert led["id"].tolist() == ["p0", "q1", "q2"]
    ts = dict(zip(led["id"], led["slack_ts"]))
    assert pd.isna(ts["p0"]) and pd.isna(ts["q2"])
    assert ts["q1"] == "1765800000.000001" and isinstance(ts["q1"], str)


def test_ledger_all_none_slack_columns_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-12-15", A.post_alerts(None, _fresh(1)))
    A.append_ledger("2026-12-15", A.post_alerts(TokenPoster(), A.screen(flow(print_row(id="q1")))))
    led = A.load_ledger("2026-12-15")
    assert led["slack_ts"].tolist()[1] == "1765800000.000001"


def test_slack_ts_precision_survives_parquet(tmp_path, monkeypatch):
    # 16 significant digits: a float would round the last ones away.
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    fresh = _fresh(1)
    out = A.post_alerts(TokenPoster(reply={"ok": True, "channel": "C1", "ts": "1765812345.987654"}), fresh)
    A.append_ledger("2026-12-15", out)
    assert A.load_ledger("2026-12-15")["slack_ts"].iloc[0] == "1765812345.987654"


def _run_once(monkeypatch, tmp_path, poster, fresh):
    import execution.slack as S
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    monkeypatch.setattr(S, "Slack", lambda *a, **k: poster)
    monkeypatch.setattr(A, "market_is_open", lambda now=None: True)
    calls = []

    def poll(session, seen, *a, **k):
        calls.append(set(seen))
        return fresh[~fresh["id"].astype(str).isin(seen)]

    monkeypatch.setattr(A, "poll", poll)
    rc = A.run(once=True, backfill=True, lookback=0)
    return rc, calls


def test_run_writes_each_alerts_ts_into_the_ledger(tmp_path, monkeypatch):
    poster = TokenPoster()
    rc, _ = _run_once(monkeypatch, tmp_path, poster, _fresh(2))
    assert rc == 0
    led = A.load_ledger(A.session_today())
    assert led["id"].tolist() == ["p0", "p1"]
    assert led["slack_ts"].tolist() == ["1765800000.000001", "1765800000.000002"]
    assert [c["channel"] for c in poster.calls] == ["C0C43B7KDEH"] * 2


def test_run_survives_slack_failures_and_still_writes_the_ledger(tmp_path, monkeypatch):
    rc, _ = _run_once(monkeypatch, tmp_path, TokenPoster(fail_on={1, 2}), _fresh(2))
    assert rc == 0
    led = A.load_ledger(A.session_today())
    assert led["id"].tolist() == ["p0", "p1"]
    assert led["slack_ts"].isna().all()


def test_run_does_not_repost_what_the_ledger_already_has(tmp_path, monkeypatch):
    poster = TokenPoster()
    _run_once(monkeypatch, tmp_path, poster, _fresh(2))
    rc, calls = _run_once(monkeypatch, tmp_path, poster, _fresh(2))
    assert rc == 0 and calls[-1] == {"p0", "p1"}
    assert len(poster.calls) == 2
    assert len(A.load_ledger(A.session_today())) == 2


def test_run_webhook_only_still_alerts(tmp_path, monkeypatch):
    poster = WebhookPoster()
    rc, _ = _run_once(monkeypatch, tmp_path, poster, _fresh(1))
    assert rc == 0 and len(poster.calls) == 1
    assert A.load_ledger(A.session_today())["slack_ts"].isna().all()


def test_trader_reads_the_ts_the_alerter_wrote(tmp_path, monkeypatch):
    """The two processes meet only in this file: what the alerter writes must be
    what the trader threads under."""
    P = pytest.importorskip("paper_trader")
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-12-15", A.screen(flow(print_row(id="old"))))     # pre-change row
    A.append_ledger("2026-12-15", A.post_alerts(TokenPoster(), A.screen(flow(print_row(id="new")))))
    rows = {r["id"]: r for r in P.read_ledger("2026-12-15", tmp_path)}
    assert P.thread_of(rows["new"]) == {"channel": "C0C43B7KDEH", "ts": "1765800000.000001"}
    assert P.thread_of(rows["old"]) is None


# --- feed alarm (2026-12-21): a failing or empty feed must say so in the channel ---

def _t(hhmm, day="2026-12-21"):
    return pd.Timestamp(f"{day} {hhmm}", tz="America/New_York")


def test_feed_alarm_waits_for_five_minutes_of_failures():
    p = TokenPoster()
    h = A.FeedHealth(p)
    h.error(_t("09:31"), A.QuantDataError("HTTP 401: unauthorized"))
    h.error(_t("09:35"), A.QuantDataError("HTTP 401: unauthorized"))
    assert p.calls == []
    h.error(_t("09:36"), A.QuantDataError("HTTP 401: unauthorized"))
    assert len(p.calls) == 1
    text = p.calls[0]["text"]
    assert text.startswith("⚠️ alerter · no successful poll since Mon 09:31 ET (5 min, 3 errors)")
    assert "alerts are NOT going out" in text and "QuantDataError: HTTP 401" in text


def test_feed_alarm_repeats_hourly_not_every_poll():
    p = TokenPoster()
    h = A.FeedHealth(p)
    for m in range(0, 130):
        h.error(_t("09:30") + pd.Timedelta(minutes=m), TimeoutError("timed out"))
    # 09:35, 10:35, 11:35
    assert len(p.calls) == 3
    assert "(125 min, 126 errors)" in p.calls[-1]["text"]


def test_feed_recovery_line_only_after_an_alarm():
    p = TokenPoster()
    h = A.FeedHealth(p)
    h.error(_t("09:31"), OSError("x"))
    h.ok(_t("09:32"), 10)               # a blip: no alarm went out, so no ✅ either
    assert p.calls == []
    for m in range(31, 40):
        h.error(_t(f"10:{m}"), OSError("x"))
    h.ok(_t("10:40"), 10)
    assert [c["text"].split()[0] for c in p.calls] == ["⚠️", "✅"]
    assert p.calls[1]["text"] == ("✅ alerter · feed back at 10:40 ET after 9 min (9 errors) · "
                                  "alerts are going out again")
    # and the count starts again from zero
    h.error(_t("10:41"), OSError("x"))
    h.error(_t("10:45"), OSError("x"))
    assert len(p.calls) == 2


def test_empty_feed_alarm_once_a_session_then_a_recovery_line():
    p = TokenPoster()
    h = A.FeedHealth(p)
    h.ok(_t("09:30"), 0)
    h.ok(_t("10:29"), 0)
    assert p.calls == []
    h.ok(_t("10:30"), 0)
    h.ok(_t("11:30"), 0)
    assert len(p.calls) == 1
    assert p.calls[0]["text"].startswith("⚠️ alerter · the feed answers but has returned no prints "
                                         "at all since 09:30 ET (60 min)")
    h.ok(_t("11:31"), 5)
    assert p.calls[1]["text"] == "✅ alerter · prints are coming in again (11:31 ET)"
    h.ok(_t("11:32"), 5)
    assert len(p.calls) == 2


def test_empty_feed_clock_runs_from_the_last_print():
    p = TokenPoster()
    h = A.FeedHealth(p)
    h.ok(_t("09:30"), 0)
    h.ok(_t("10:00"), 3)
    h.ok(_t("10:59"), 0)
    assert p.calls == []
    h.ok(_t("11:00"), 0)
    assert "since 10:00 ET (60 min)" in p.calls[0]["text"]


def test_empty_feed_resets_at_a_new_session():
    p = TokenPoster()
    h = A.FeedHealth(p)
    h.ok(_t("09:30"), 0)
    h.ok(_t("15:59"), 0)
    assert len(p.calls) == 1
    h.ok(_t("09:30", "2026-12-22"), 0)
    h.ok(_t("10:00", "2026-12-22"), 0)
    assert len(p.calls) == 1             # yesterday's empty clock does not carry over
    h.ok(_t("10:30", "2026-12-22"), 0)
    assert len(p.calls) == 2


def test_unknown_flow_is_not_an_empty_feed():
    p = TokenPoster()
    h = A.FeedHealth(p)
    h.ok(_t("09:30"), None)
    h.ok(_t("12:00"), None)
    assert p.calls == []


def test_feed_alarm_never_raises_when_slack_is_down():
    p = TokenPoster(fail_on={1, 2})
    h = A.FeedHealth(p)
    h.error(_t("09:30"), OSError("x"))
    h.error(_t("09:40"), OSError("x"))   # the post raises inside; the loop must not see it
    h.ok(_t("09:41"), 1)
    assert len(p.calls) == 2 and len(h.said) == 2


def test_feed_alarm_without_a_poster_still_logs():
    h = A.FeedHealth(None)
    h.error(_t("09:30"), OSError("x"))
    h.error(_t("09:40"), OSError("x"))
    assert len(h.said) == 1


class _Stop(Exception):
    pass


def _run_loop(monkeypatch, tmp_path, poster, polls, start="09:31", cold=True):
    """Drive run() through len(polls) passes a minute apart. Each entry of `polls` is an
    exception to raise or a frame to return."""
    import execution.slack as S
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    monkeypatch.setattr(S, "Slack", lambda *a, **k: poster)
    monkeypatch.setattr(A, "market_is_open", lambda now=None: True)
    clock = {"t": _t(start)}
    monkeypatch.setattr(A, "now_et", lambda: clock["t"])
    monkeypatch.setattr(A, "session_today", lambda: clock["t"].strftime("%Y-%m-%d"))
    seq = list(polls)
    seen_args = []

    def poll(session, seen, *a, stats=None, **k):
        seen_args.append(set(seen))
        if not seq:
            raise _Stop
        item = seq.pop(0)
        if isinstance(item, BaseException):
            raise item
        if stats is not None:
            stats["flow"] = len(item)
        return item[~item["id"].astype(str).isin(seen)]

    def sleep(_):
        clock["t"] += pd.Timedelta(minutes=1)
        if not seq:
            raise _Stop

    monkeypatch.setattr(A, "poll", poll)
    monkeypatch.setattr(A.time, "sleep", sleep)
    if not cold:
        A.append_ledger(clock["t"].strftime("%Y-%m-%d"), _fresh(1).assign(id="already"))
    with pytest.raises(_Stop):
        A.run(once=False, backfill=False, lookback=0, interval=60)
    return seen_args


def test_loop_survives_any_poll_error_and_alarms(tmp_path, monkeypatch):
    p = TokenPoster()
    errs = [ValueError("bad json")] + [TimeoutError("timed out")] * 6
    _run_loop(monkeypatch, tmp_path, p, errs + [_fresh(2)], cold=False)
    texts = [c["text"] for c in p.calls]
    assert texts[0].startswith("⚠️ alerter · no successful poll since Mon 09:31 ET")
    assert "TimeoutError: timed out" in texts[0]
    assert texts[-1].startswith("✅ alerter · feed back at 09:38 ET after 7 min (7 errors)")
    # the two prints were still alerted after recovery
    assert sum("⚠️" not in t and "✅" not in t for t in texts) == 2


def test_failed_cold_start_is_not_fatal_and_the_backlog_is_not_posted(tmp_path, monkeypatch):
    p = TokenPoster()
    backlog = _fresh(3)
    newer = pd.concat([backlog, _fresh(4).iloc[[3]]])
    seen_args = _run_loop(monkeypatch, tmp_path, p,
                          [A.QuantDataError("HTTP 503"), A.QuantDataError("HTTP 503"),
                           backlog, newer])
    # cold start + 1 failure, then the late cold start marks p0-p2 seen without posting,
    # then only p3 is alerted
    assert len(p.calls) == 1 and "⚠️" not in p.calls[0]["text"]
    led = A.load_ledger("2026-12-21")
    assert sorted(led["id"]) == ["p0", "p1", "p2", "p3"]
    assert seen_args[2] == set()                       # the late cold start asks for everything
    assert seen_args[3] == {"p0", "p1", "p2"}


def test_late_cold_start_failure_keeps_retrying_and_alarms(tmp_path, monkeypatch):
    p = TokenPoster()
    _run_loop(monkeypatch, tmp_path, p, [A.QuantDataError("HTTP 401")] * 8)
    assert len(p.calls) == 1 and p.calls[0]["text"].startswith("⚠️ alerter")


def test_poll_reports_the_raw_flow_count_even_when_nothing_passes(monkeypatch):
    monkeypatch.setattr(A.F, "sweeps",
                        lambda *a, **k: flow(print_row(id="p1"), print_row(id="p2"),
                                             print_row(id="p3", premium=1.0)))
    stats = {}
    A.poll("2026-09-22", {"p1", "p2"}, 1_000_000, stats=stats)
    assert stats["flow"] == 3 and len(stats["frame"]) == 3
    assert stats["screen"]["premium_floor"] == 1_000_000
    monkeypatch.setattr(A.F, "sweeps", lambda *a, **k: pd.DataFrame())
    A.poll("2026-09-22", set(), 1_000_000, stats=stats)
    assert stats["flow"] == 0


# --- close summary on a zero-alert day (2026-12-21) ---

LIVE = dict(premium_floor=1_000_000, dte_band=(0.0, 14.0), iso_dte_max=60.0, min_oi=2,
            exclude_tickers=("SNDK",), sides=("ASK", "ABOVE_ASK"),
            trade_types=("AUTO", "ISO", "AUCT", "M2S_AUTO", "AUCT_ISO"))


def _quiet_day():
    """Dec 17 in miniature: big MSFT ISO calls just past the ISO cap, COB spreads,
    a fund, a bid-side print, and small stuff under the floor."""
    return A.prepare(flow(
        print_row(id="m1", ticker="MSFT", strikePrice=480.0, expirationDate="2027-02-19",
                  dte=64, premium=14_000_000.0),
        print_row(id="m2", ticker="MSFT", strikePrice=480.0, expirationDate="2027-02-19",
                  dte=64, premium=12_000_000.0),
        print_row(id="c1", ticker="AAPL", tradeType="MULTI_AUTO_COB", dte=5, premium=30_000_000.0),
        print_row(id="f1", ticker="SPY", isETF=True, dte=3, premium=20_000_000.0),
        print_row(id="b1", ticker="TSLA", tradeSideCode="BID", contractType="PUT", dte=4,
                  strikePrice=300.0, expirationDate="2026-09-25", premium=2_000_000.0),
        print_row(id="a1", ticker="AMD", tradeType="AUTO", dte=30, premium=3_000_000.0),
        print_row(id="s1", ticker="NVDA", premium=400_000.0, dte=3),
    ))


def test_gates_and_screen_agree():
    f = _quiet_day()
    g = pd.DataFrame(A.gates(f, **LIVE), index=f.index)
    assert list(f[g.all(axis=1)]["id"]) == list(A.screen(f, **LIVE)["id"]) == []


def test_day_summary_counts_and_names_the_closest_misses():
    text = A.day_summary("2026-12-17", _quiet_day(), LIVE, 0, as_of=_t("15:59", "2026-12-17"))
    head, label, *closest, shadow = text.split("\n")
    assert label == "closest misses:"
    assert shadow.startswith("at lower floors (count only, not alerted): ")
    assert head.startswith("📭 alerter · 2026-12-17 close · 0 alerts · 6 sweeps ≥ $1M on the tape "
                           "(feed as of 15:59 ET), 0 passed the screen · blocked by: ")
    assert "days to expiry 3" in head          # MSFT x2 and AMD
    assert "trade type 1" in head and "fund/ETF 1" in head and "side 1" in head
    assert "premium" not in head                # under-floor prints are not counted at all
    # structural misses (COB, fund) are not near misses; MSFT's two prints are summed
    assert closest[0] == ("• MSFT 480C 2027-02-19 · $26.0M in 2 prints · "
                          "missed on 64 dte (cap 60)")
    assert "AMD" in closest[1] and "30 dte (cap 14)" in closest[1]
    assert "TSLA" in closest[2] and "side BID" in closest[2]
    assert len(closest) == 3 and not any("AAPL" in c or "SPY" in c for c in closest)


def test_day_summary_top_limits_the_list():
    text = A.day_summary("2026-12-17", _quiet_day(), LIVE, 0, top=1)
    assert text.count("\n") == 3 and "• MSFT" in text


def test_day_summary_two_gate_misses_are_not_near():
    f = A.prepare(flow(print_row(id="x", dte=64, tradeSideCode="BID", premium=5e6)))
    text = A.day_summary("2026-12-17", f, LIVE, 0)
    assert "closest" not in text and "days to expiry 1" in text and "side 1" in text


def test_day_summary_says_when_nothing_was_over_the_floor_or_no_poll_worked():
    small = A.prepare(flow(print_row(id="s", premium=2e5)))
    head, shadow = A.day_summary("2026-12-17", small, LIVE, 0).split("\n")
    assert head.endswith("the feed carried 1 sweeps, none ≥ $1M")
    assert shadow == "at lower floors (count only, not alerted): $500k → 0 of 0 · $250k → 0 of 0"
    empty = A.prepare(flow(print_row(id="s", premium=2e5))).iloc[:0]
    assert "\n" not in A.day_summary("2026-12-17", empty, LIVE, 0)
    assert "no successful poll today" in A.day_summary("2026-12-17", None, LIVE, 0)


def test_shadow_floors_rerun_the_live_screen_lower_and_only_count():
    f = A.prepare(flow(
        print_row(id="p6", dte=5, premium=600_000.0),             # passes at $500k and $250k
        print_row(id="p3", dte=5, premium=300_000.0),             # passes at $250k only
        print_row(id="b3", dte=5, premium=300_000.0, tradeSideCode="BID"),  # side still blocks
        print_row(id="s1", dte=5, premium=150_000.0),             # under every floor
    ))
    assert A.shadow_counts(f, LIVE) == ("at lower floors (count only, not alerted): "
                                        "$500k → 1 of 1 · $250k → 2 of 3")
    # the live floor in screen_kw is ignored, not stacked on top of the shadow floor
    assert A.shadow_counts(f, dict(LIVE, premium_floor=5e6)) == A.shadow_counts(f, LIVE)
    # same gates as the screen: at a $250k floor the screen picks exactly those prints
    assert sorted(A.screen(f, **dict(LIVE, premium_floor=250_000))["id"]) == ["p3", "p6"]
    # and the close line carries it, while the live floor still says none ≥ $1M
    text = A.day_summary("2026-12-17", f, LIVE, 0)
    assert "none ≥ $1M" in text and text.endswith("$500k → 1 of 1 · $250k → 2 of 3")


def test_day_summary_flags_prints_that_passed_but_were_not_alerted():
    f = A.prepare(flow(print_row(id="ok", dte=5)))
    assert "1 passed the screen (dropped by the flow-history filter)" in A.day_summary(
        "2026-12-17", f, LIVE, 0)


def _close_loop(monkeypatch, tmp_path, poster, frames, times):
    """run() at the given ET times; `frames` maps a time to what the feed returns (an
    exception, or a prepared frame), market open 09:30-16:00."""
    import execution.slack as S
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    monkeypatch.setattr(S, "Slack", lambda *a, **k: poster)
    clock = {"i": 0}
    stamps = [_t(t) if " " not in t else pd.Timestamp(t, tz="America/New_York") for t in times]
    monkeypatch.setattr(A, "now_et", lambda: stamps[clock["i"]])
    monkeypatch.setattr(A, "session_today", lambda: stamps[0].strftime("%Y-%m-%d"))
    monkeypatch.setattr(A, "market_is_open",
                        lambda now=None: "09:30" <= now.strftime("%H:%M") < "16:00")
    f = {"frame": None}

    def sweeps(*a, **k):
        item = frames[times[clock["i"]]]
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(A.F, "sweeps", sweeps)

    def sleep(_):
        clock["i"] += 1
        if clock["i"] >= len(stamps):
            raise _Stop

    monkeypatch.setattr(A.time, "sleep", sleep)
    with pytest.raises(_Stop):
        A.run(once=False, backfill=True, lookback=0, interval=60, **{
            k: v for k, v in LIVE.items() if k not in ("dte_band", "exclude_tickers")},
            dte_band=LIVE["dte_band"], exclude_tickers=LIVE["exclude_tickers"])


def _raw_quiet_day():
    return flow(*[print_row(**{k: v for k, v in r.items() if k in print_row()})
                  for r in _quiet_day().to_dict("records")])


def test_quiet_day_posts_one_summary_after_the_close(tmp_path, monkeypatch):
    p = TokenPoster()
    day = _raw_quiet_day()
    _close_loop(monkeypatch, tmp_path, p, {"15:58": day, "15:59": day},
                ["15:58", "15:59", "16:00", "16:01", "16:02"])
    assert len(p.calls) == 1
    assert p.calls[0]["text"].startswith("📭 alerter · 2026-12-21 close · 0 alerts · 6 sweeps")
    assert "(feed as of 15:59 ET)" in p.calls[0]["text"] and "MSFT 480C" in p.calls[0]["text"]


def test_a_day_with_alerts_gets_no_summary(tmp_path, monkeypatch):
    p = TokenPoster()
    day = flow(print_row(id="go", dte=5, ts=pd.Timestamp("2026-12-21 15:00", tz="America/New_York")))
    _close_loop(monkeypatch, tmp_path, p, {"15:59": day}, ["15:59", "16:00", "16:01"])
    assert len(p.calls) == 1 and "📭" not in p.calls[0]["text"]


def test_no_summary_without_a_poll_this_session(tmp_path, monkeypatch):
    p = TokenPoster()
    _close_loop(monkeypatch, tmp_path, p, {}, ["16:05", "16:06", "08:00"])
    assert p.calls == []


def test_restart_after_alerts_does_not_call_the_day_quiet(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-12-21", A.post_alerts(TokenPoster(), A.screen(flow(print_row(id="x")))))
    p = TokenPoster()
    _close_loop(monkeypatch, tmp_path, p, {"15:59": _raw_quiet_day()}, ["15:59", "16:00"])
    assert p.calls == []


def test_summary_failure_still_posts_a_line_and_the_loop_goes_on(tmp_path, monkeypatch):
    p = TokenPoster()
    def broken(*a, **k):
        raise KeyError("premium")
    monkeypatch.setattr(A, "day_summary", broken)
    _close_loop(monkeypatch, tmp_path, p, {"15:59": _raw_quiet_day()}, ["15:59", "16:00", "16:01"])
    assert len(p.calls) == 1 and "summary failed" in p.calls[0]["text"]


def test_close_summary_slack_failure_never_raises(tmp_path, monkeypatch):
    p = TokenPoster(fail_on={1})
    _close_loop(monkeypatch, tmp_path, p, {"15:59": _raw_quiet_day()}, ["15:59", "16:00", "16:01"])
    assert len(p.calls) == 1


def test_summary_resets_for_the_next_session(tmp_path, monkeypatch):
    p = TokenPoster()
    day = _raw_quiet_day()
    _close_loop(monkeypatch, tmp_path, p,
                {"15:59": day, "2026-12-22 15:59": day},
                ["15:59", "16:00", "2026-12-22 09:00", "2026-12-22 15:59", "2026-12-22 16:00"])
    assert [c["text"][:30] for c in p.calls] == ["📭 alerter · 2026-12-21 close ·",
                                                 "📭 alerter · 2026-12-22 close ·"]


def test_a_cold_start_backlog_alone_still_counts_as_a_quiet_day(tmp_path, monkeypatch):
    # backlog rows are in the ledger without a Slack ts: they were never posted
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    A.append_ledger("2026-12-21", A.screen(flow(print_row(id="early"))))
    p = TokenPoster()
    _close_loop(monkeypatch, tmp_path, p, {"15:59": _raw_quiet_day()}, ["15:59", "16:00"])
    assert len(p.calls) == 1 and p.calls[0]["text"].startswith("📭")


def test_a_holiday_is_never_polled_and_posts_nothing(tmp_path, monkeypatch):
    """2026-12-25 replayed with the real market_is_open: no poll, so no empty-feed
    warning and no close summary."""
    import execution.slack as S
    p = TokenPoster()
    monkeypatch.setattr(A, "ALERT_DIR", tmp_path)
    monkeypatch.setattr(S, "Slack", lambda *a, **k: p)
    stamps = [pd.Timestamp(f"2026-12-25 {t}", tz="America/New_York")
              for t in ("09:31", "10:45", "12:00", "15:59", "16:01")]
    clock = {"i": 0}
    monkeypatch.setattr(A, "now_et", lambda: stamps[clock["i"]])
    monkeypatch.setattr(A, "session_today", lambda: "2026-12-25")
    polled = []
    monkeypatch.setattr(A.F, "sweeps", lambda *a, **k: polled.append(1) or flow())

    def sleep(_):
        clock["i"] += 1
        if clock["i"] >= len(stamps):
            raise _Stop

    monkeypatch.setattr(A.time, "sleep", sleep)
    with pytest.raises(_Stop):
        A.run(once=False, backfill=True, lookback=0, interval=60, **{
            k: v for k, v in LIVE.items() if k not in ("dte_band", "exclude_tickers")},
            dte_band=LIVE["dte_band"], exclude_tickers=LIVE["exclude_tickers"])
    assert polled == [] and p.calls == []
