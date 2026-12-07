"""Macro states to condition the book on, from unrevised public series.

Macro series cannot rank stocks — every name sees the same yield curve on a
date — so they enter as conditioners: was the composite, or one of its
clusters, paid in months that began with rates rising, credit spreads
widening, or volatility high? The state at month-end *t* conditions the
return earned in month *t+1*, so nothing is known late.

Sources are the ones the repo already sanctions for this purpose
(``research/regime_detection/fetch_data.py``): Cboe's VIX history and FRED's
daily series over plain HTTP, cached as CSV under ``raw/``. Only unrevised
series are used — yields, spreads and VIX are never restated, unlike payrolls
or industrial production, which would leak.
"""
from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pandas as pd

from .baseline import nw_tstat

log = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
REGIME_RAW = HERE.parent / "regime_detection" / "raw"

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd=2015-06-01"
SERIES = {"DGS10": "ten-year Treasury yield", "T10Y2Y": "ten-year minus two-year yield",
          "BAA10Y": "Baa corporate minus ten-year Treasury spread", "DFF": "federal funds rate"}


def _download(url: str, dest: Path, force: bool = False) -> Path:
    if dest.exists() and not force:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(follow_redirects=True, timeout=60.0) as client:
        response = client.get(url)
        response.raise_for_status()
    dest.write_bytes(response.content)
    return dest


def fred(series: str, *, force: bool = False) -> pd.Series:
    """One FRED daily series, indexed by date; FRED's ``.`` holidays become NaN."""
    path = _download(FRED.format(series=series), RAW / f"{series.lower()}.csv", force)
    frame = pd.read_csv(path)
    date_col = frame.columns[0]
    s = pd.to_numeric(frame[series], errors="coerce")
    s.index = pd.to_datetime(frame[date_col])
    return s.rename(series).sort_index()


def vix(*, force: bool = False) -> pd.Series:
    path = REGIME_RAW / "vix_history.csv"
    if not path.exists() or force:
        _download("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv", path, force)
    frame = pd.read_csv(path, parse_dates=["DATE"])
    s = frame.set_index("DATE")["CLOSE"].rename("VIX").sort_index()
    return s[~s.index.duplicated(keep="last")]


def states(month_ends: pd.DatetimeIndex, *, force: bool = False) -> pd.DataFrame:
    """Levels at each month-end and the three-month changes, plus state booleans."""
    idx = pd.DatetimeIndex(month_ends)
    cols = {}
    for name in SERIES:
        try:
            s = fred(name, force=force)
        except Exception as exc:  # noqa: BLE001 - a missing series is reported, not fatal
            log.warning("macro: %s unavailable (%s)", name, exc)
            continue
        cols[name] = s.reindex(s.index.union(idx)).ffill().reindex(idx)
    try:
        v = vix(force=force)
        cols["VIX"] = v.reindex(v.index.union(idx)).ffill().reindex(idx)
    except Exception as exc:  # noqa: BLE001
        log.warning("macro: VIX unavailable (%s)", exc)
    out = pd.DataFrame(cols, index=idx)
    out.index.name = "month_end"
    for name in list(out.columns):
        out[f"d3_{name}"] = out[name] - out[name].shift(3)
    if "DGS10" in out:
        out["rates_rising"] = out["d3_DGS10"] > 0
    if "BAA10Y" in out:
        out["credit_widening"] = out["d3_BAA10Y"] > 0
    if "T10Y2Y" in out:
        out["curve_inverted"] = out["T10Y2Y"] < 0
    if "VIX" in out:
        out["vix_high"] = out["VIX"] > out["VIX"].expanding(min_periods=12).median()
    return out


def conditional(returns: pd.DataFrame, macro: pd.DataFrame,
                flags: tuple[str, ...] = ("rates_rising", "credit_widening", "curve_inverted", "vix_high")
                ) -> pd.DataFrame:
    """Mean monthly return of each series by state, with the difference and its t-stat.

    ``returns`` is indexed by the month-end at which positions were set; the
    state is read at that same month-end, so it was known when the book was built.
    """
    rows = []
    aligned = macro.reindex(returns.index)
    for flag in flags:
        if flag not in aligned:
            continue
        state = aligned[flag].astype("boolean")
        for col in returns.columns:
            r = returns[col].dropna()
            st = state.reindex(r.index)
            on, off = r[st.fillna(False).astype(bool)], r[(~st).fillna(False).astype(bool)]
            if len(on) < 6 or len(off) < 6:
                continue
            diff = pd.concat([on.rename("r").to_frame().assign(s=1.0), off.rename("r").to_frame().assign(s=0.0)])
            rows.append({"state": flag, "series": col, "months_on": int(len(on)), "months_off": int(len(off)),
                         "mean_on_ann": float(on.mean() * 12), "mean_off_ann": float(off.mean() * 12),
                         "diff_ann": float((on.mean() - off.mean()) * 12),
                         "diff_t": _diff_t(on, off)})
    return pd.DataFrame(rows)


def _diff_t(on: pd.Series, off: pd.Series) -> float:
    import statsmodels.api as sm
    y = pd.concat([on, off]).sort_index()
    x = pd.Series(0.0, index=y.index)
    x.loc[on.index] = 1.0
    X = sm.add_constant(x.to_numpy())
    fit = sm.OLS(y.to_numpy(), X).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
    return float(fit.tvalues[1])
