"""Does an intraday own-account drop revert into the close?

Every horizon in the daily model is close-to-close, so none of it can speak to
the trade that motivated this file: buying a mega cap partway through a session
in which it has fallen hard on its own account, and holding to the close. This
module tests that directly on 1-minute bars.

**No factor model is used, and none is needed.** The daily work already measures
everything as excess over the same-day cross-section, and intraday that
benchmark does more work than a regression would: differencing each name against
the equal-weight cross-section of its peer group removes the market move, the
sector move and any common factor shock *at that minute*, without estimating a
single intraday beta. The archive has no sector-ETF minute bars anyway
(`archived-minute-bars` — SPY and QQQ only), so a two-factor intraday
attribution was not available; this design does not want one.

**Everything is measured inside one session.** The signal is the move from the
09:30 print to time `T`, never from the prior close. That keeps the whole
calculation on one price basis, so the raw (unadjusted) cache is safe to use: a
split or dividend lands overnight and no window here spans overnight.

**The skip control is in minutes, not days, and it is the whole ballgame.** The
signal is "this name's price at `T` is low" and the naive entry is that same
print, so bid-ask bounce is not a side worry — it is the single most likely
explanation for anything found. `fwd_t0` enters at `T`; `fwd_t5` enters five
minutes later. An effect that lives only in `fwd_t0` is the spread, and nothing
else.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from . import base_rates as B

ROOT = Path(__file__).resolve().parents[2]
MINUTE = ROOT / "data" / "alpaca_cache" / "stocks" / "1Min" / "sip_raw"
OUT = ROOT / "data" / "dislocation"

log = logging.getLogger(__name__)

#: Regular session, as minutes from midnight ET. 570 = 09:30, 959 = 15:59.
OPEN_MOD, CLOSE_MOD = 570, 959

#: Decision times, ET. The question is asked partway through a session, so the
#: grid spans late morning to mid-afternoon; 10:30 is the closest to the 10:10
#: low that prompted the test.
DECISION_MODS = {"10:30": 630, "11:30": 690, "12:30": 750,
                 "13:30": 810, "14:30": 870}

#: Minutes skipped for the bounce control.
SKIP_MINUTES = 5

#: Sessions in the trailing scale estimate for the intraday z.
SCALE_WINDOW = 252


def session_grid(symbol: str) -> pd.DataFrame:
    """`date x minute-of-day` closes for one symbol's regular sessions.

    Missing minutes are forward-filled along the session, which is the right
    direction: a minute with no print means the last trade still stands. The
    grid is built once per symbol and sliced for every decision time.
    """
    path = MINUTE / f"{symbol}.csv.gz"
    if not path.exists():
        return pd.DataFrame()
    frame = pd.read_csv(path, usecols=["timestamp", "close"])
    ts = pd.to_datetime(frame.timestamp, utc=True).dt.tz_convert("America/New_York")
    mod = ts.dt.hour * 60 + ts.dt.minute
    keep = (mod >= OPEN_MOD) & (mod <= CLOSE_MOD)
    if not keep.any():
        return pd.DataFrame()
    wide = pd.DataFrame({
        "date": ts[keep].dt.tz_localize(None).dt.normalize().to_numpy(),
        "mod": mod[keep].to_numpy(),
        "close": frame.close[keep].to_numpy(),
    }).pivot_table(index="date", columns="mod", values="close", aggfunc="last")
    return wide.reindex(columns=range(OPEN_MOD, CLOSE_MOD + 1)).ffill(axis=1)


def build(pool: list[str], write: bool = True,
          out_name: str = "intraday.parquet") -> pd.DataFrame:
    """Long panel of intraday moves and to-the-close outcomes, per decision time."""
    rows = []
    for i, sym in enumerate(pool, 1):
        grid = session_grid(sym)
        if grid.empty:
            continue
        open_px = grid[OPEN_MOD]
        close_px = grid[CLOSE_MOD]
        for label, mod in DECISION_MODS.items():
            if mod not in grid or (mod + SKIP_MINUTES) not in grid:
                continue
            at = grid[mod]
            skip = grid[mod + SKIP_MINUTES]
            rows.append(pd.DataFrame({
                "date": grid.index, "symbol": sym, "at": label,
                "x": np.log(at / open_px),
                "fwd_t0": np.log(close_px / at),
                "fwd_t5": np.log(close_px / skip),
            }))
        if i % 10 == 0:
            log.info("  %d/%d", i, len(pool))

    panel = pd.concat(rows, ignore_index=True)
    panel = panel.replace([np.inf, -np.inf], np.nan).dropna()

    # Own-account move: differenced against the equal-weight cross-section of
    # the pool at the same minute of the same session. This is what removes the
    # market and the sector without an intraday beta.
    key = ["date", "at"]
    for col in ("x", "fwd_t0", "fwd_t5"):
        panel[f"{col}_own"] = panel[col] - panel.groupby(key)[col].transform("mean")

    # Scale the signal by the name's own trailing spread at the same decision
    # time, using sessions strictly before this one.
    panel = panel.sort_values(["symbol", "at", "date"])
    g = panel.groupby(["symbol", "at"], sort=False).x_own
    sd = g.transform(lambda s: s.shift(1).rolling(
        SCALE_WINDOW, min_periods=SCALE_WINDOW // 2).std())
    panel["z"] = panel.x_own / sd

    panel[["x", "fwd_t0", "fwd_t5", "x_own", "fwd_t0_own", "fwd_t5_own"]] *= 100
    if write:
        OUT.mkdir(parents=True, exist_ok=True)
        panel.to_parquet(OUT / out_name, index=False)
    return panel


def score(panel: pd.DataFrame, names: set[str], z_max: float,
          at: str, outcome: str) -> dict:
    """Date-clustered mean and hit rate for one decision time and threshold."""
    # `at` is a column name, not the DataFrame.at indexer — bracket access only.
    sub = panel[panel["at"] == at]
    sub = sub[sub.symbol.isin(names) & (sub.z <= z_max)].dropna(subset=[outcome])
    if len(sub) < 50:
        return {"n": len(sub), "days": 0, "mean_pct": np.nan, "se_pct": np.nan,
                "t": np.nan, "hit": np.nan, "hit_t": np.nan}
    daily = sub.groupby("date")[outcome].mean()
    mu, se, ndays = B.newey_west_mean(daily, lag=0)
    hd = sub.assign(w=sub[outcome] > 0).groupby("date").w.mean()
    h, hse, _ = B.newey_west_mean(hd, lag=0)
    return {"n": len(sub), "days": ndays, "mean_pct": mu, "se_pct": se,
            "t": mu / se if se else np.nan, "hit": h,
            "hit_t": (h - 0.5) / hse if hse else np.nan}


def report(panel: pd.DataFrame, names: set[str]) -> str:
    chunks = []
    for z_max in (-1.5, -2.0, -3.0):
        head = (f"\nintraday own-account drop <= {z_max} sigma -> hold to close"
                f"\n{'at':>6}{'outcome':>9}{'n':>8}{'days':>6}{'mean%':>8}"
                f"{'se':>7}{'t':>7}{'hit':>8}{'hit t':>7}")
        lines = [head]
        for at in DECISION_MODS:
            for outcome in ("fwd_t0_own", "fwd_t5_own"):
                r = score(panel, names, z_max, at, outcome)
                tag = "at T" if outcome.endswith("t0_own") else "T+5min"
                lines.append(
                    f"{at:>6}{tag:>9}{r['n']:>8,}{r['days']:>6}"
                    f"{r['mean_pct']:>8.3f}{r['se_pct']:>7.3f}{r['t']:>7.2f}"
                    f"{r['hit']:>8.1%}{r['hit_t']:>7.2f}")
        chunks.append("\n".join(lines))
    return "\n".join(chunks)
