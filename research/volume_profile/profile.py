"""Volume profile from 1-minute bars — session and developing.

Every level here is built from *minute* bars, not daily ones. At one-minute
granularity a bar's high-low span is a few cents, so the usual objection to
bar-approximated profiles — volume smeared across a wide range — collapses:
the default places each minute's volume at that minute's own VWAP, which is
the real volume-weighted price of the trades that printed in it.

Two things that silently wreck a profile and are handled explicitly:

  * The Alpaca cache is an extended-hours superset. A session profile that
    includes premarket is not a session profile -- overnight prints are ~2% of
    volume at prices real size never traded, and they plant phantom nodes.
    Filtering runs through `backtest.data`'s own `session="regular"` (the cache
    holds the unfiltered superset, so this costs no refetch), with a redundant
    09:30-15:59 clip here as a guard.
  * ``adjustment="all"`` back-scales price by dividends. META has paid one
    since 2024Q1, so a 2023 session's POC prints ~1% BELOW the price that
    actually traded. Levels are meant to be compared against a chart, so the
    default is ``adjustment="raw"``.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

from backtest.data import load_bars

ET = "America/New_York"
RTH_OPEN, RTH_LAST = "09:30", "15:59"


# ---------------------------------------------------------------- bars

def load_minutes(symbol: str, start: str, end: str | None = None, *,
                 adjustment: str = "raw", feed: str | None = None,
                 rth: bool = True) -> pd.DataFrame:
    """1-minute bars in ET, regular session only by default."""
    panel = load_bars(symbol, start, end, timeframe="1Min",
                      session="regular" if rth else "extended",
                      adjustment=adjustment, feed=feed)
    d = panel.frame.xs(symbol, level="symbol").copy()
    idx = pd.DatetimeIndex(d.index)
    d.index = idx.tz_convert(ET) if idx.tz is not None else idx.tz_localize("UTC").tz_convert(ET)
    if rth:
        d = d.between_time(RTH_OPEN, RTH_LAST)
    d = d[d["volume"] > 0]
    d["session"] = d.index.normalize()
    return d


# ---------------------------------------------------------------- binning

def _snap(raw: float) -> float:
    """Snap to 1/2/5 x 10^k, floored at a cent.

    2.5 is deliberately NOT a candidate: a 2.5c grid on penny-quoted prices
    puts bin edges between tickable prices, which aliases volume into
    alternating bins and plants nodes that are pure artefact.
    """
    raw = max(0.01, raw)
    k = 10.0 ** np.floor(np.log10(raw))
    return float(min((m * k for m in (1, 2, 5, 10)), key=lambda w: abs(w - raw)))


def nice_width(price: float) -> float:
    """Fallback width from price alone (~2bp). Prefer `grid_width`."""
    return _snap(2e-4 * price)


def grid_width(d: pd.DataFrame, target_bins: int = 40,
               sessions: int = 252) -> float:
    """One FIXED width for the whole sample, calibrated to session range.

    Calibrated on the trailing `sessions` sessions and NOT on whatever the
    caller happened to load: because the width snaps to 1/2/5, a sample that
    straddles a snap boundary flips it, and the same session then reports
    different levels at --lookback 60 than at 90. On META 2026-06-01 that was
    a $0.20 grid versus $0.50 -- a 3.4% POC share, six HVNs and seven LVNs
    against a stable two-shelf read. A level that moves when an unrelated flag
    moves is not a level. Pin it with `width=` for anything reproducible.

    Two requirements pull against each other. The grid must be absolute and
    constant (anchored at zero) or a POC from one session cannot be compared
    with another's -- session-relative bins make every day incommensurable.
    But it must also be coarse enough that the POC is not an argmax over
    near-ties: at ~150 bins a session's heaviest bin holds under 5% of volume
    and the POC moves dollars on a rounding choice; at ~40 it holds 10-15% and
    is stable. So: pick from the MEDIAN session range, once, and freeze it.
    """
    rng = d.groupby("session").apply(
        lambda b: b["high"].max() - b["low"].min(), include_groups=False)
    return _snap(float(rng.tail(sessions).median()) / target_bins)


def _hist(bars: pd.DataFrame, width: float, locus: str) -> pd.Series:
    """Volume by price bin. Index is the bin's LOW edge."""
    if locus in ("vwap", "typical"):
        px = (bars["vwap"] if locus == "vwap" and "vwap" in bars
              else (bars["high"] + bars["low"] + bars["close"]) / 3.0).to_numpy(float)
        b = np.floor(px / width).astype(np.int64)
        v = bars["volume"].to_numpy(float)
    elif locus == "spread":
        # Uniform across each bar's high-low, weighted by per-bin overlap.
        lo = np.floor(bars["low"].to_numpy(float) / width).astype(np.int64)
        hi = np.floor(bars["high"].to_numpy(float) / width).astype(np.int64)
        n = hi - lo + 1
        b = np.repeat(lo, n) + (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n))
        v = np.repeat(bars["volume"].to_numpy(float) / n, n)
    else:
        raise ValueError(f"locus: {locus!r}")
    out = pd.Series(v).groupby(b).sum()
    out.index = out.index.to_numpy() * width
    return out.sort_index()


# ---------------------------------------------------------------- levels

@dataclass
class Levels:
    poc: float
    vah: float
    val: float
    volume: float
    vwap: float
    hi: float                         # TRUE session high (see session_levels)
    lo: float                         # TRUE session low
    width: float
    bins: int
    bin_hi: float = float("nan")      # top of the highest POPULATED bin
    bin_lo: float = float("nan")      # bottom of the lowest populated bin
    poc_share: float = float("nan")   # top bin's share of session volume
    poc2: float = float("nan")        # the competing shelf, if there is one
    poc2_share: float = float("nan")
    valley: float = float("nan")      # thinnest bin between the two shelves

    @property
    def dip(self) -> float:
        """How two-humped the session is, as a ratio in [0, 1].

        The valley between the two shelves over the height of the smaller one.
        Near 0 the day traded two areas and rejected the middle; near 1 it was
        one broad plateau. CONTINUOUS on purpose -- see `bimodal`.
        """
        if not (np.isfinite(self.poc2_share) and np.isfinite(self.valley)):
            return float("nan")
        return float(self.valley / min(self.poc_share, self.poc2_share))

    def bimodal(self, *, rel: float = 0.70, sep: int = 5,
                dip: float = 0.50) -> bool:
        """Double-distribution flag at an explicit, UNVALIDATED cut.

        A method and not a property because the thresholds are free
        parameters and nothing has been tested against them yet. The first
        version of this flag fired on 34 of 69 META sessions; adding the
        valley test moved it to 28. Neither number means the day traded two
        distributions -- they mean the cut was picked by eye. Use `dip`,
        `poc_share` and `poc2_share` as continuous features; do not filter a
        backtest on this until something has been pre-registered against it.
        Hartigan's dip test is the principled replacement if the feature
        earns the work.
        """
        if not np.isfinite(self.dip):
            return False
        return (self.poc2_share >= rel * self.poc_share
                and abs(self.poc2 - self.poc) >= sep * self.width
                and self.dip <= dip)

    def __str__(self) -> str:
        s = (f"POC {self.poc:.2f} ({self.poc_share*100:.1f}%)  "
             f"VA {self.val:.2f}-{self.vah:.2f}  VWAP {self.vwap:.2f}  "
             f"H/L {self.hi:.2f}/{self.lo:.2f}")
        if self.bimodal():
            s += f"  [2nd shelf {self.poc2:.2f}, dip {self.dip:.2f}]"
        return s


def value_area(hist: pd.Series, width: float, frac: float = 0.70) -> Levels:
    """POC and the contiguous `frac` value area.

    The standard expansion: stand on the POC, repeatedly compare the two bins
    above against the two below, take the heavier pair, stop at `frac` of
    total volume. Not a percentile of the price axis — a percentile of VOLUME.
    """
    v = hist.to_numpy(float)
    edges = hist.index.to_numpy(float)
    total = v.sum()
    i = int(v.argmax())
    lo = hi = i
    acc = v[i]
    target = frac * total
    while acc < target and (lo > 0 or hi < len(v) - 1):
        up = v[hi + 1:hi + 3].sum() if hi < len(v) - 1 else -1.0
        dn = v[max(lo - 2, 0):lo].sum() if lo > 0 else -1.0
        if up >= dn:
            acc += up
            hi = min(hi + 2, len(v) - 1)
        else:
            acc += dn
            lo = max(lo - 2, 0)
    # The competing shelf: heaviest LOCAL PEAK at least 5 widths from the POC.
    # A plain argmax over the far region picks the shoulder of the POC's own
    # hump, which is not a second shelf.
    pad = np.r_[-1.0, v, -1.0]
    peak = (pad[1:-1] >= pad[:-2]) & (pad[1:-1] >= pad[2:])
    far = (np.abs(edges - edges[i]) >= 5 * width) & peak
    j = int(np.where(far, v, -1.0).argmax()) if far.any() else -1
    valley = (v[min(i, j) + 1:max(i, j)].min() / total
              if j >= 0 and abs(j - i) > 1 else float("nan"))
    return Levels(
        poc=float(edges[i] + width / 2), vah=float(edges[hi] + width),
        val=float(edges[lo]), volume=float(total),
        vwap=float((edges + width / 2) @ v / total),
        # Bin extent only. `session_levels`/`developing` overwrite hi/lo with
        # the true high and low: volume is placed at each minute's VWAP, which
        # never reaches the session extremes, so the populated bins understate
        # the range -- enough that an initial-balance share came out at 103%.
        hi=float(edges[-1] + width), lo=float(edges[0]),
        bin_hi=float(edges[-1] + width), bin_lo=float(edges[0]),
        width=width, bins=len(v),
        poc_share=float(v[i] / total),
        poc2=float(edges[j] + width / 2) if j >= 0 else float("nan"),
        poc2_share=float(v[j] / total) if j >= 0 else float("nan"),
        valley=float(valley),
    )


def dense(hist: pd.Series, width: float) -> pd.Series:
    """Histogram on a gapless integer bin grid, zeros included.

    Empty bins must be present: a bin with no volume IS the low-volume node,
    and dropping it both hides the air pocket and makes neighbours look
    adjacent when a gap sits between them.
    """
    k = np.round(hist.index.to_numpy(float) / width).astype(np.int64)
    s = pd.Series(hist.to_numpy(float), index=k).groupby(level=0).sum()
    s = s.reindex(np.arange(s.index.min(), s.index.max() + 1), fill_value=0.0)
    s.index = s.index.to_numpy() * width
    return s


def nodes(hist: pd.Series, width: float, *, sep: int = 4,
          prominence: float = 0.35, thin: float = 0.30,
          n: int = 6) -> tuple[list[float], list[float]]:
    """High- and low-volume nodes.

    Deliberately NOT local extrema of a smoothed histogram. Smoothing a spiky
    minute profile manufactures nodes: with a +/-1 mean, a single thin bin
    between two heavy ones comes out a local MAXIMUM, because its neighbours'
    smoothed values get dragged down further than its own. That put 613.75
    (162k) in META's HVN list for 2026-09-08 next to a 2,045k POC.

    Instead, greedy and explicit:
      HVN - the heaviest bins, each at least `prominence` of the POC, no two
            within `sep` bins of each other.
      LVN - a trough BETWEEN TWO SHELVES: both flanks within `sep` bins must
            themselves reach `thin` of the POC, and the trough must be at most
            half the lighter flank. Requiring real volume on both sides is
            what stops the whole thin upper tail of a trend day being reported
            as a string of air pockets -- a bin is only an air pocket if the
            market built something on each side of it and refused the middle.
    """
    s = dense(hist, width)
    v = s.to_numpy(float)
    x = s.index.to_numpy(float) + width / 2
    peak = v.max()
    if peak <= 0:
        return [], []

    hvn: list[int] = []
    for i in np.argsort(v)[::-1]:
        if v[i] < prominence * peak:
            break
        if all(abs(int(i) - j) >= sep for j in hvn):
            hvn.append(int(i))
        if len(hvn) >= n:
            break

    lvn: list[int] = []
    for i in range(1, len(v) - 1):
        if v[i] > thin * peak:
            continue
        l, r = v[max(0, i - sep):i], v[i + 1:i + sep + 1]
        if not (l.size and r.size):
            continue
        if min(l.max(), r.max()) >= thin * peak and v[i] <= 0.5 * min(l.max(), r.max()):
            lvn.append(i)
    # one per trough: keep only the thinnest bin of each run
    lvn = [i for i in lvn
           if v[i] == min(v[j] for j in lvn if abs(j - i) < sep)]

    return [float(x[i]) for i in sorted(hvn)], [float(x[i]) for i in sorted(set(lvn))]


# ---------------------------------------------------------------- profiles

def session_levels(bars: pd.DataFrame, *, locus: str = "vwap",
                   width: float | None = None, frac: float = 0.70) -> Levels:
    w = width or nice_width(float(bars["close"].iloc[-1]))  # prefer passing grid_width
    lv = value_area(_hist(bars, w, locus), w, frac)
    lv.hi, lv.lo = float(bars["high"].max()), float(bars["low"].min())
    return lv


def developing(bars: pd.DataFrame, *, locus: str = "vwap",
               width: float | None = None, frac: float = 0.70,
               every: int = 1) -> pd.DataFrame:
    """Developing POC/VAH/VAL, minute by minute.

    Causal by construction: minute t uses bars <= t only. This is the series a
    live session read is actually made against, and the only version that can
    be fed to a backtest without leaking.
    """
    w = width or nice_width(float(bars["close"].iloc[0]))
    hist: dict[int, float] = {}
    rows, idx = [], []
    if locus == "vwap" and "vwap" in bars:
        px = bars["vwap"].to_numpy(float)
    else:
        px = ((bars["high"] + bars["low"] + bars["close"]) / 3.0).to_numpy(float)
    vol = bars["volume"].to_numpy(float)
    for t in range(len(bars)):
        b = int(np.floor(px[t] / w))
        hist[b] = hist.get(b, 0.0) + vol[t]
        if t % every and t != len(bars) - 1:
            continue
        s = pd.Series(hist).sort_index()
        s.index = s.index.to_numpy() * w
        lv = value_area(s, w, frac)
        lv.hi = float(bars["high"].iloc[:t + 1].max())
        lv.lo = float(bars["low"].iloc[:t + 1].min())
        rows.append(asdict(lv))
        idx.append(bars.index[t])
    return pd.DataFrame(rows, index=pd.DatetimeIndex(idx))


def session_table(d: pd.DataFrame, *, locus: str = "vwap", frac: float = 0.70,
                  width: float | None = None, target_bins: int = 40) -> pd.DataFrame:
    """One row of levels per session, plus the prior session's as reference."""
    w = width or grid_width(d, target_bins)
    out = []
    for day, bars in d.groupby("session"):
        if len(bars) < 30:
            continue
        lv = session_levels(bars, locus=locus, frac=frac, width=w)
        r = asdict(lv)
        r |= {"dip": lv.dip, "bimodal": lv.bimodal()}
        r |= {"session": day, "open": float(bars["open"].iloc[0]),
              "close": float(bars["close"].iloc[-1]),
              "minutes": len(bars), "trades": float(bars["trade_count"].sum())}
        out.append(r)
    t = pd.DataFrame(out).set_index("session").sort_index()
    for c in ("poc", "vah", "val", "vwap", "hi", "lo", "close"):
        t[f"prior_{c}"] = t[c].shift(1)
    return t
