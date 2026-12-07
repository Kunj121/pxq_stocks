"""Score every logged sweep against the deployability checks.

    python research/sweep_events/run_deployability.py

Writes out/sweep_events/deployability.parquet.

**Only two of the three checks are backfillable.** `sweeps.parquet` carries
`vendor_iv` and `vendor_delta` but no theta and no bid/ask, so:

  vol_edge      scored — needs IV + daily bars, both available
  theta_hurdle  scored — theta reconstructed from Black-Scholes at `vendor_iv`,
                r = 0 and no dividends, matching `gates._bs`
  spread_tax    NOT scored — the log never recorded a quote. The `degenerate_quote`
                column is the nearest proxy and is not the same thing.

So this answers "would these checks have discriminated?" for the two that can be
reconstructed, and nothing about the one that in practice bites hardest on a
single lot. Do not read a pass rate here as a pass rate live.
"""
from __future__ import annotations

import sys
from math import exp, log, pi, sqrt
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

from backtest.data import load_bars                      # noqa: E402
from deployability import MIN_RV_OVER_IV, MAX_HURDLE_ATR, atr, realised_vol  # noqa: E402

OUT = ROOT / "out" / "sweep_events"
DAILY_START = "2024-09-01"


def bs_theta_per_day(S, K, T, sig, right) -> float:
    """Black-Scholes theta per CALENDAR day at r = 0, no dividends.

    At r = 0 the drift terms vanish and theta is the same expression for calls
    and puts: -S phi(d1) sigma / (2 sqrt(T)). Kept here rather than in gates.py
    because gates.py never needed it and that module is referenced by the
    validated gate work.
    """
    if T <= 0 or sig <= 0:
        return 0.0
    d1 = (log(S / K) + 0.5 * sig * sig * T) / (sig * sqrt(T))
    phi = exp(-0.5 * d1 * d1) / sqrt(2 * pi)
    return -(S * phi * sig) / (2 * sqrt(T)) / 365


def main() -> int:
    sweeps = pd.read_parquet(HERE / "sweeps.parquet")
    syms = sorted(sweeps.symbol.unique())
    daily = load_bars(syms, DAILY_START, timeframe="1Day").frame

    rows = []
    for _, s in sweeps.iterrows():
        d = daily.xs(s.symbol, level="symbol").sort_index()
        t = pd.Timestamp(s.swept_at)
        idx = d.index
        idx = idx.tz_localize(None) if getattr(idx, "tz", None) is not None else idx
        d = d[idx.normalize() < t.normalize()]          # strictly prior sessions
        if len(d) < 60:
            continue

        dte = float(s.dte)
        if dte <= 0 or not np.isfinite(s.vendor_iv) or not np.isfinite(s.vendor_delta):
            continue
        iv, dl = float(s.vendor_iv) / 100, float(s.vendor_delta)
        T = dte / 365
        theta = bs_theta_per_day(s.spot, s.strike, T, iv, s.right)

        win = int(min(max(10, round(dte * 252 / 365)), 60))
        rv = realised_vol(d, win)
        a = atr(d)
        req_day = abs(theta) / abs(dl) if dl else np.nan
        sigma_h = s.spot * iv * sqrt(T)
        rows.append({
            "label": s.label, "symbol": s.symbol, "right": s.right,
            "swept_at": t, "dte": round(dte, 2), "taken": bool(s.taken),
            "tradeable": bool(s.tradeable),
            "iv": round(iv * 100, 2), "rv_window": win, "rv": round(rv * 100, 2),
            "rv_over_iv": round(rv / iv, 3) if iv else np.nan,
            "req_pts_per_day": round(req_day, 2),
            "hurdle_atr": round(req_day / a, 3) if a else np.nan,
            "hurdle_sigma": round(req_day * dte / sigma_h, 3) if sigma_h else np.nan,
            "theta_bs": round(theta, 4), "atr14": round(a, 2),
        })

    r = pd.DataFrame(rows)
    r["vol_edge"] = r.rv_over_iv >= MIN_RV_OVER_IV
    r["theta_hurdle"] = r.hurdle_atr <= MAX_HURDLE_ATR
    r["n_passed_2"] = r[["vol_edge", "theta_hurdle"]].sum(axis=1)

    print(f"scored {len(r)} of {len(sweeps)} logged sweeps "
          f"(dropped: short history, missing greeks, or dte<=0)\n")
    print("=== pass rates (2 of 3 checks; spread_tax not backfillable) ===")
    for k in ("vol_edge", "theta_hurdle"):
        print(f"  {k:<14} {r[k].mean():6.1%}  ({int(r[k].sum())}/{len(r)})")
    print(f"  both           {(r.n_passed_2 == 2).mean():6.1%}  "
          f"({int((r.n_passed_2 == 2).sum())}/{len(r)})")

    print("\n=== does it discriminate, or pass/block everything? ===")
    print(r.n_passed_2.value_counts().sort_index().rename("sweeps").to_frame().to_string())

    print("\n=== by right ===")
    print(r.groupby("right")[["vol_edge", "theta_hurdle"]].mean().to_string(
        float_format="{:.1%}".format))

    print("\n=== the hurdle is a DTE story ===")
    r["dte_band"] = pd.cut(r.dte, [0, 7, 21, 45, 1000],
                           labels=["0-7", "7-21", "21-45", "45+"])
    print(r.groupby("dte_band", observed=True).agg(
        n=("label", "size"), theta_pass=("theta_hurdle", "mean"),
        med_hurdle_atr=("hurdle_atr", "median"),
        med_req_pts_day=("req_pts_per_day", "median")).to_string(
        float_format="{:.2f}".format))

    print("\n=== sweeps you actually took ===")
    tk = r[r.taken]
    if len(tk):
        print(tk[["label", "dte", "iv", "rv", "rv_over_iv", "hurdle_sigma",
                  "vol_edge", "theta_hurdle"]].to_string(index=False))
    else:
        print("  none flagged taken=True in the log")

    OUT.mkdir(parents=True, exist_ok=True)
    r.to_parquet(OUT / "deployability.parquet")
    print(f"\nwrote {OUT / 'deployability.parquet'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
