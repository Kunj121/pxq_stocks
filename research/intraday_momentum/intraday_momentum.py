"""Does a trailing price-ratio rank forward returns at the minute scale once the four fixes are applied?

Ladder, one change at a time, decided at a fixed minute each session:
  V0  the pasted formula: close(t)/close(t-126 min) - 1, forward = next 126 minutes, close to close
  V1  window kept inside the session (at 11:36 this is V0; at 10:30 it is the contrast with a window spanning the close)
  V2  score anchored on a trailing 5-minute volume-weighted price instead of the last print
  V3  V2 divided by the name's own volatility of that window (20-session trailing std of the window return, shifted)
  V4  V3 ranked only among names "in play": cumulative volume at the decision minute over the name's own
      20-session median at that minute (RelVol), top tercile of the day
Controls: the gate inverted (bottom tercile of RelVol), the gate with a within-day shuffled score, the gate with the
first-five-minutes direction instead of the price ratio, and the whole ladder on a 2026 holdout.

    python -m research.intraday_momentum.intraday_momentum
"""
from __future__ import annotations

import sys
import numpy as np, pandas as pd, statsmodels.api as sm

ARCHIVE = "data/intraday_marks/archive_2016_2023.parquet"
LIVE = "data/intraday_marks/live_2026.parquet"
OUT = "out/intraday_momentum"
NW_LAGS, LOOKBACK, MIN_NAMES, MIN_GATED = 3, 20, 40, 25
RNG = np.random.default_rng(0)


def wide(k: pd.DataFrame) -> dict:
    """{field: {mark: DataFrame(date x symbol)}}"""
    return {f: {m: g.pivot(index="date", columns="symbol", values=f) for m, g in k.groupby("mark")}
            for f in ("close", "vwap5", "cum_vol", "rv", "printed_cum")}


def nw_t(s: pd.Series) -> float:
    s = s.dropna()
    if len(s) < 8:
        return np.nan
    return float(sm.OLS(s.values, np.ones(len(s))).fit(cov_type="HAC", cov_kwds={"maxlags": NW_LAGS}).tvalues[0])


def xs(score: pd.DataFrame, fwd: pd.DataFrame, mask: pd.DataFrame | None = None, cap: float = 0.3, q: int = 3,
       min_names: int = MIN_NAMES) -> tuple[dict, pd.Series]:
    """Per-session rank IC and top-minus-bottom q-tile spread of next-window return, equal weight."""
    ics, sps = {}, {}
    for t in score.index.intersection(fwd.index):
        s, r = score.loc[t], fwd.loc[t]
        ok = s.notna() & r.notna() & (s.abs() < cap) & (r.abs() < 0.5)
        if mask is not None:
            ok &= mask.loc[t].reindex(s.index).fillna(False).astype(bool)
        if ok.sum() < min_names:
            continue
        s, r = s[ok], r[ok]
        ics[t] = s.rank().corr(r.rank())
        b = pd.qcut(s.rank(method="first"), q, labels=False)
        sps[t] = r[b == q - 1].mean() - r[b == 0].mean()
    ic, sp = pd.Series(ics, dtype=float), pd.Series(sps, dtype=float)
    d = dict(n=len(sp), ic=ic.mean(), t_ic=nw_t(ic), bp=1e4 * sp.mean(), t=nw_t(sp), hit=(sp > 0).mean() if len(sp) else np.nan)
    return d, sp


def row(label: str, d: dict) -> str:
    return f"  {label:70s} n={d['n']:4d}  IC {d['ic']:+.3f} ({d['t_ic']:+.1f})  spread {d['bp']:+5.1f} bp (t {d['t']:+.2f}) hit {d['hit']:.2f}"


def ladder(W: dict, dt: str, start: str, end: str, label: str, show_years: bool = False, save: str | None = None) -> dict:
    C, P, V, RV, N = W["close"], W["vwap5"], W["cum_vol"], W["rv"], W["printed_cum"]
    elapsed = {"09:30": 1, "10:00": 31, "10:30": 61, "11:00": 91, "11:36": 127, "13:42": 253}[dt]
    active = N[dt] >= 0.8 * elapsed                                     # the name actually traded this morning
    fwd = C[end] / C[dt] - 1                                            # close to close, the tradable outcome
    fwd_p = P[end] / P[dt] - 1
    res = {}
    print(f"\n== {label}: decide {dt}, window {start}->{dt}, forward {dt}->{end} ==")
    v0 = C[dt] / C[start] - 1
    res["V0"], sp0 = xs(v0, fwd, active); print(row("V0  pasted formula on last prints, tercile spread", res["V0"]))
    d5, _ = xs(v0, fwd, active, q=5); print(row("     (same, quintile spread, for comparison with the earlier run)", d5))
    if dt == "10:30":
        prev = C["15:00"].shift(1)
        d, _ = xs(C[dt] / prev - 1, fwd, active); print(row("V1  CONTRAST: window spanning yesterday's close (prev 15:00 -> 10:30)", d))
    v2 = P[dt] / P[start] - 1
    res["V2"], _ = xs(v2, fwd, active); print(row("V2  + anchored on trailing 5-min VWAP", res["V2"]))
    d, _ = xs(v2, fwd_p, active); print(row("     (V2 with the forward return also on VWAP anchors)", d))
    sd = v2.rolling(LOOKBACK, min_periods=10).std().shift(1)
    v3 = v2 / sd
    res["V3"], _ = xs(v3, fwd, active, cap=50); print(row("V3  + / own 20-session std of the window return", res["V3"]))
    rvw = np.sqrt((RV[dt] - RV[start]).clip(lower=0))
    v3b = v2 / rvw.replace(0, np.nan)
    d, _ = xs(v3b, fwd, active, cap=50); print(row("V3b (alt) / today's realised vol inside the window", d))
    relvol = V[dt] / V[dt].rolling(LOOKBACK, min_periods=10).median().shift(1)
    rank_rv = relvol.where(active).rank(axis=1, pct=True)
    hi, lo = rank_rv >= 2 / 3, rank_rv <= 1 / 3
    res["V4"], sp4 = xs(v3, fwd, active & hi, cap=50, min_names=MIN_GATED); print(row("V4  + only names in the top tercile of RelVol  <-- all four", res["V4"]))
    d, _ = xs(v3, fwd, active & (relvol >= 1.5), cap=50, min_names=MIN_GATED); print(row("V4b (alt gate) RelVol >= 1.5x own 20-session median", d))
    d, _ = xs(v3, fwd, active & lo, cap=50, min_names=MIN_GATED); print(row("     control: gate inverted, bottom tercile of RelVol", d))
    def _shuffle_row(r: pd.Series) -> pd.Series:
        v = r.dropna(); r = r.copy(); r[v.index] = RNG.permutation(v.to_numpy(copy=True)); return r
    shuf = v3.apply(_shuffle_row, axis=1)                                 # same names, same day, scores reassigned at random
    d, _ = xs(shuf, fwd, active & hi, cap=50, min_names=MIN_GATED); print(row("     control: gate kept, score shuffled across the panel", d))
    orb = C["09:35"] / C["09:30"] - 1
    d, _ = xs(orb, fwd, active & hi, min_names=MIN_GATED); print(row("     control: gate kept, score = first five minutes' direction", d))
    d, _ = xs(v3.mul(relvol), fwd, active, cap=1e9); print(row("     alt: score x RelVol, no gate", d))
    if show_years:
        print("     V0 by year (bp):", {int(y): f"{1e4*g.mean():+.0f}" for y, g in sp0.groupby(sp0.index.year)})
        print("     V4 by year (bp):", {int(y): f"{1e4*g.mean():+.0f} (t {nw_t(g):+.1f}, n {len(g)})" for y, g in sp4.groupby(sp4.index.year)})
        h = sp4.index < "2020-01-01"
        print(f"     V4 halves: {1e4*sp4[h].mean():+.1f} bp (t {nw_t(sp4[h]):+.2f}) | {1e4*sp4[~h].mean():+.1f} bp (t {nw_t(sp4[~h]):+.2f})")
    # time-series reading of V4: pooled slope of forward on score within the gated set
    s, r = v3.where(active & hi).stack(), fwd.where(active & hi).stack()
    j = pd.concat([s.rename("s"), r.rename("r")], axis=1).dropna(); j = j[(j["r"].abs() < 0.5)]
    j["s"] -= j.groupby(level=1)["s"].transform("mean"); j["r"] -= j.groupby(level=1)["r"].transform("mean")
    if len(j) > 100:
        m = sm.OLS(j["r"].values, sm.add_constant(j["s"].values)).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(j.index.get_level_values(0))[0]})
        print(f"     V4 time-series: forward on score, name-demeaned, day-clustered: {1e4*m.params[1]:+.1f} bp per 1 sd of score (t {m.tvalues[1]:+.2f}), n={len(j):,}")
    if save:
        pd.DataFrame({"V0": sp0, "V4": sp4}).to_parquet(f"{OUT}/{save}.parquet")
    return res


def main() -> int:
    A = pd.read_parquet(ARCHIVE); A = A[A["date"] <= "2023-12-31"]
    W = wide(A)
    print(f"archive: {A['symbol'].nunique()} names, {A['date'].nunique()} sessions {A['date'].min().date()}..{A['date'].max().date()}")
    ladder(W, "11:36", "09:30", "13:42", "MAIN 2016-2023", show_years=True, save="spreads_1136")
    ladder(W, "10:30", "09:30", "13:00", "first hour 2016-2023")
    ladder(W, "13:42", "11:36", "15:48", "afternoon 2016-2023")
    ladder(W, "11:36", "09:30", "15:59", "to the close 2016-2023")
    L = pd.read_parquet(LIVE)
    starts = L.groupby("symbol")["date"].min(); L = L[L["date"] >= starts.quantile(0.9)]
    print(f"\nholdout: {L['symbol'].nunique()} names, {L['date'].nunique()} sessions {L['date'].min().date()}..{L['date'].max().date()}")
    ladder(wide(L), "11:36", "09:30", "13:42", "HOLDOUT Aug-Oct 2026", save="spreads_1136_holdout")
    return 0


if __name__ == "__main__":
    sys.exit(main())
