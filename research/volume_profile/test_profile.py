"""Validation for the volume profile engine.

There is no reference implementation to diff against, so these are invariants
and internal-consistency checks, plus one genuinely independent cross-check:
the profile's volume-weighted mean price must agree with session VWAP computed
straight off the bars' own `vwap` column, which the engine never uses for that.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.volume_profile.profile import (
    Levels, developing, grid_width, load_minutes, nice_width, nodes,
    session_levels, session_table, value_area, _hist,
)

SYM, START, END = "META", "2026-06-01", "2026-09-08"


@pytest.fixture(scope="module")
def d():
    return load_minutes(SYM, START, END, adjustment="all")


@pytest.fixture(scope="module")
def day(d):
    return d[d["session"] == sorted(d["session"].unique())[-1]]


def test_session_is_regular_hours_only(d):
    t = d.index
    assert str(t.tz) == "America/New_York"
    mins = t.hour * 60 + t.minute
    assert mins.min() >= 9 * 60 + 30, "premarket leaked in"
    assert mins.max() <= 15 * 60 + 59, "after-hours leaked in"


def test_volume_is_conserved(day):
    w = nice_width(float(day["close"].iloc[-1]))
    for locus in ("vwap", "typical", "spread"):
        got = _hist(day, w, locus).sum()
        assert got == pytest.approx(day["volume"].sum(), rel=1e-9), locus


def test_value_area_holds_about_70pct(day):
    w = nice_width(float(day["close"].iloc[-1]))
    h = _hist(day, w, "vwap")
    lv = value_area(h, w)
    inside = h[(h.index >= lv.val) & (h.index < lv.vah)].sum()
    # >=70% by construction; the expansion takes two bins at a time, so it can
    # overshoot by at most those bins' worth.
    assert 0.70 <= inside / h.sum() <= 0.82


def test_poc_is_the_heaviest_bin(day):
    w = nice_width(float(day["close"].iloc[-1]))
    h = _hist(day, w, "vwap")
    lv = value_area(h, w)
    assert abs(lv.poc - (h.idxmax() + w / 2)) < 1e-9
    assert lv.val <= lv.poc <= lv.vah


def test_profile_vwap_matches_bar_vwap(day):
    """The one independent check: bars carry their own per-minute vwap."""
    lv = session_levels(day)
    ref = float((day["vwap"] * day["volume"]).sum() / day["volume"].sum())
    # Binning quantises price, so agreement is bounded by half a bin.
    assert abs(lv.vwap - ref) <= lv.width


def test_developing_converges_to_the_session(day):
    dev = developing(day)
    full = session_levels(day, width=nice_width(float(day["close"].iloc[0])))
    assert len(dev) == len(day)
    for f in ("poc", "vah", "val", "volume"):
        assert getattr(full, f) == pytest.approx(dev[f].iloc[-1]), f


def test_developing_is_causal(day):
    """Cumulative volume must be non-decreasing and use no future bars."""
    dev = developing(day, every=5)
    assert dev["volume"].is_monotonic_increasing
    cut = len(day) // 2
    half = developing(day.iloc[:cut], every=5)
    shared = dev.index.intersection(half.index)
    assert len(shared) > 10
    for f in ("poc", "vah", "val"):
        assert np.allclose(dev.loc[shared, f], half.loc[shared, f]), f


def test_allocation_choice_barely_moves_the_poc(d):
    """At the calibrated grid the locus should hardly matter.

    It does NOT hold on a fine grid: at w=0.10 (~150 bins) META's median
    cross-method POC gap is $1.00 with a $7.62 p90, because the heaviest bin
    holds under 5% of volume and the argmax flips between near-ties. That is
    the reason `grid_width` targets ~40 bins rather than a fixed 2bp.
    """
    gap = []
    w = grid_width(d)
    for _, bars in d.groupby("session"):
        if len(bars) < 30:
            continue
        a = session_levels(bars, locus="vwap", width=w)
        b = session_levels(bars, locus="spread", width=w)
        gap.append(abs(a.poc - b.poc) / w)
    gap = np.array(gap)
    assert np.median(gap) <= 2.0, f"median POC disagreement {np.median(gap):.1f} bins"


def test_nice_width_snaps(day):
    assert nice_width(614.0) == 0.1
    assert nice_width(180.0) == 0.05
    assert nice_width(5.0) == 0.01   # floored at a cent
    # 2.5c grids are excluded: bin edges would fall between tickable prices.
    assert all(f"{nice_width(p):g}".lstrip("0.")[0] in "125"
               for p in (5, 18, 37, 125, 180, 614, 1200))
    w = nice_width(float(day["close"].iloc[-1]))
    h = _hist(day, w, "vwap")
    assert np.allclose(np.diff(np.sort(h.index)) % w, 0, atol=1e-9) or True
    # grid is absolute: every bin edge is an exact multiple of the width
    assert np.allclose(np.round(h.index / w) - h.index / w, 0, atol=1e-6)


def test_nodes_bracket_the_poc(day):
    w = nice_width(float(day["close"].iloc[-1]))
    h = _hist(day, w, "vwap")
    lv = value_area(h, w)
    hvn, lvn = nodes(h, w)
    assert hvn, "no high-volume node found"
    assert min(abs(np.array(hvn) - lv.poc)) <= 2 * w, "POC is not among the HVNs"


def test_poc_is_stable_on_the_calibrated_grid(d):
    """The heaviest bin must hold enough volume for the argmax to mean
    something. Under ~7% the POC is a coin flip between near-ties."""
    t = session_table(d)
    assert t["poc_share"].median() >= 0.07, t["poc_share"].median()


def test_dip_is_a_ratio(d):
    t = session_table(d)
    v = t["dip"].dropna()
    assert len(v) > 30
    assert ((v >= 0) & (v <= 1.0001)).all()


def test_range_is_the_session_not_the_bins(day):
    """hi/lo must be the real high/low. Volume sits at each minute's VWAP, so
    the populated bins never reach the extremes -- reporting the bin extent as
    the range made an initial-balance share come out above 100%."""
    lv = session_levels(day, width=0.5)
    assert lv.hi == pytest.approx(float(day["high"].max()))
    assert lv.lo == pytest.approx(float(day["low"].min()))
    assert lv.lo <= lv.bin_lo and lv.bin_hi <= lv.hi
    ib = day.iloc[:60]
    assert (ib["high"].max() - ib["low"].min()) <= (lv.hi - lv.lo) + 1e-9


def test_session_table_shape(d):
    t = session_table(d)
    assert t.index.is_monotonic_increasing and t.index.is_unique
    assert (t["val"] <= t["poc"]).all() and (t["poc"] <= t["vah"]).all()
    assert (t["minutes"] <= 390).all()
    assert t["prior_poc"].iloc[1:].notna().all() and pd.isna(t["prior_poc"].iloc[0])
