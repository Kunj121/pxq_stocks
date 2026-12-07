"""Moskowitz-Grinblatt on this repo's stock panel: how much of 12-1 stock momentum is the
sector's own momentum?

Universe: full membership of data/fundamental_ls/panel_monthly.parquet (price >= $5, cap
>= $300M, liquid), the same one papers/momentum_paper.md used. Per month-end:
  mom        own 12-1 (price_adj one month ago over twelve months ago)
  sector_mom equal-weight mean of mom over the stock's GICS sector that month
  resid_mom  mom - sector_mom   (industry-adjusted)
Sorts are decile long-short, one-month hold, Newey-West t (3 lags):
  raw              rank on mom, no neutrality (carries the sector bet)
  industry only    rank on sector_mom (the pure sector bet, M&G's industry momentum)
  sector-neutral   rank on mom demeaned within sector (GICS; FF12 as a check)
  industry-neutral the same within SIC 2- and 3-digit groups (finer: semis vs software)
plus a monthly Fama-MacBeth regression of next-month return on the cross-sectional
z-scores of sector_mom and resid_mom together.

    python research/sector_mom/industry_split.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.fundamental_ls.baseline import decile_spread, nw_tstat  # noqa: E402

PANEL = ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet"
OUT = ROOT / "out" / "sector_mom"


def build() -> pd.DataFrame:
    p = pd.read_parquet(PANEL, columns=["price_adj", "market_cap", "gics_sector", "ff12", "sic", "is_member"])
    p["sic2"] = pd.to_numeric(p.sic, errors="coerce").floordiv(100).astype("Int64").astype(str)
    p["sic3"] = pd.to_numeric(p.sic, errors="coerce").floordiv(10).astype("Int64").astype(str)
    px = p.price_adj.unstack("symbol")
    mom = (px.shift(1) / px.shift(12) - 1).stack().rename("mom")
    fwd = (px.shift(-1) / px - 1).stack().rename("ret_fwd")
    f = p.join(mom).join(fwd)
    f = f[f.is_member.fillna(False).astype(bool)].dropna(subset=["mom", "gics_sector"])
    m = f.index.get_level_values("month_end")
    f["sector_mom"] = f.groupby([m, f.gics_sector]).mom.transform("mean")
    f["resid_mom"] = f.mom - f.sector_mom
    for lvl in ("sic2", "sic3"):
        n = f.groupby([m, f[lvl]]).mom.transform("size")
        f[f"{lvl}_mom"] = f.groupby([m, f[lvl]]).mom.transform("mean").where(n >= 5)
    return f


def fama_macbeth(f: pd.DataFrame) -> pd.DataFrame:
    rows = {}
    for d, g in f.dropna(subset=["ret_fwd"]).groupby(level="month_end"):
        z = lambda s: (s - s.mean()) / s.std()  # noqa: E731
        X = np.column_stack([np.ones(len(g)), z(g.sector_mom), z(g.resid_mom)])
        rows[d] = np.linalg.lstsq(X, g.ret_fwd.values, rcond=None)[0][1:]
    return pd.DataFrame(rows, index=["sector_mom", "resid_mom"]).T


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    f = build()
    months = f.index.get_level_values("month_end")
    print(f"{months.nunique()} formation months {months.min():%Y-%m} -> {months.max():%Y-%m}, ~{int(f.groupby(level='month_end').size().mean())} names/month")
    runs = {
        "raw 12-1 (sector bet in)": ("mom", None),
        "industry momentum only": ("sector_mom", None),
        "SIC2 industry momentum only": ("sic2_mom", None),
        "SIC3 industry momentum only": ("sic3_mom", None),
        "sector-neutral (GICS)": ("mom", "gics_sector"),
        "sector-neutral (FF12)": ("mom", "ff12"),
        "industry-neutral (SIC 2-digit)": ("mom", "sic2"),
        "industry-neutral (SIC 3-digit)": ("mom", "sic3"),
    }
    rows, series = {}, {}
    for name, (sig, by) in runs.items():
        r = {}
        for w in ("ew", "vw"):
            s = decile_spread(f, sig, neutral_by=by, weighting=w)
            series[(name, w)] = s
            r[f"{w} %/mo"] = 100 * s.mean()
            r[f"{w} NW t"] = nw_tstat(s)
        s = series[(name, "ew")]
        r["worst mo %"] = 100 * s.min()
        r["worst month"] = f"{s.idxmin():%Y-%m}"
        r["ex-worst t"] = nw_tstat(s.drop(s.idxmin()))
        h = s.index[len(s) // 2]
        r["1st half"], r["2nd half"] = 100 * s[s.index < h].mean(), 100 * s[s.index >= h].mean()
        rows[name] = r
    print(pd.DataFrame(rows).T.round(2).to_string())
    c = pd.DataFrame({k[0]: v for k, v in series.items() if k[1] == "ew"}).corr()
    print("\ncorrelation of monthly EW spreads:\n", c.round(2).to_string())
    fm = fama_macbeth(f)
    print("\nFama-MacBeth, next-month return on z(sector_mom) and z(resid_mom) jointly (% per 1 sd):")
    for col in fm:
        print(f"  {col:10s} {100 * fm[col].mean():+.3f}%  (NW t {nw_tstat(fm[col]):+.2f})")
    jul = pd.Timestamp("2026-06-30")
    if any(abs((s.index - jul).days).min() < 5 for s in series.values()):
        print("\nJuly 2026 (June-30 formation), EW spread by construction:")
        for (name, w), s in series.items():
            if w == "ew":
                k = s.index[np.argmin(abs((s.index - jul).days))]
                print(f"  {name:26s} {100 * s[k]:+.1f}%")
    pd.DataFrame({f"{k[0]} | {k[1]}": v for k, v in series.items()}).to_parquet(OUT / "industry_split_spreads.parquet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
