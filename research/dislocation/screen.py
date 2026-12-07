"""Rank the universe by how far a name has fallen on its own account.

The per-name report answers a question you already had. The screen finds the
question: on the last session in the panel, which liquid names are sitting in
the stretched-and-idiosyncratic corner that the base rates say is the only one
worth looking at.

Ranking is on `z_idio20` rather than on the raw drawdown deliberately. A list
sorted by raw 20-day return in a down month is just a list of high-beta names,
re-derived every time the market falls; it carries no information the index does
not already carry. Sorting on the idiosyncratic z asks which names fell *past*
what their market and sector implied, which is the only version of the question
the attribution can speak to.

The screen reads `data/dislocation/panel.parquet` and is therefore as current as
the last build. `--refresh` tops up the bar cache for the whole universe first,
which is a few thousand incremental requests; without it the report prints its
as-of date and leaves the staleness visible rather than implied.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import base_rates as B, panel as P

#: Columns worth seeing on a screen row.
SHOW = ["symbol", "sector", "close", "cum_r20", "cum_idio20", "z_idio20",
        "z_tot20", "idio_share20", "beta_market", "r2", "check"]

#: A 20-session move past this is flagged `verify` rather than trusted.
#: Alpaca's `adjustment="all"` handles splits and dividends but **not spin-offs**:
#: a parent that distributes a subsidiary shows the distribution as a price
#: collapse, and the first build of this screen put CTVA at the top of the
#: oversold list on a -84% "drop" that was a corporate action. A name past this
#: threshold is often an unadjusted event rather than a move, so the screen marks
#: it instead of quietly ranking it first. On the up side the same threshold
#: catches biotech readouts and takeovers, which are real moves and not errors —
#: hence `verify`, not a claim about the cause.
CORPORATE_ACTION_PCT = 50.0


def latest(panel: pd.DataFrame | None = None,
           top_n: int | None = None) -> pd.DataFrame:
    """The most recent session's rows, narrowed to a calibration universe.

    Screening a wider set than the base rates were measured on would rank names
    the verdict cannot speak to, which is how a screen quietly becomes a
    recommendation with no evidence behind it.
    """
    panel = panel if panel is not None else B.load()
    asof = panel.date.max()
    return B.restrict(panel[panel.date == asof], top_n=top_n).copy()


def rank(frame: pd.DataFrame, side: str = "down", top: int = 25,
         min_z_tot: float = 1.0) -> pd.DataFrame:
    """Most dislocated names on one side, after requiring genuine extension.

    `min_z_tot` is the `|z20| > 1` gate from `../sweep_events/FADE.md`: a large
    idiosyncratic z in a name whose total move is unremarkable is usually a name
    whose sector ran without it, which is a relative-value observation and not
    the oversold setup being screened for.
    """
    sign = 1.0 if side == "down" else -1.0
    out = frame[(sign * frame.z_tot20 <= -min_z_tot)].copy()
    out["check"] = np.where(out.cum_r20.abs() >= CORPORATE_ACTION_PCT,
                            "verify", "")
    out = out.sort_values("z_idio20", ascending=(side == "down"))
    return out.head(top)[[c for c in SHOW if c in out]]


def fmt(frame: pd.DataFrame, asof: str, side: str) -> str:
    head = (f"\ndislocation screen · {side} · as of {asof}\n"
            f"{'sym':<7}{'sector':<24}{'close':>9}{'20d%':>8}{'own%':>8}"
            f"{'z_own':>7}{'z_tot':>7}{'own sh':>8}{'beta':>6}{'R2':>6}  flag")
    lines = [head]
    for _, r in frame.iterrows():
        lines.append(f"{r.symbol:<7}{str(r.sector)[:23]:<24}{r.close:>9.2f}"
                     f"{r.cum_r20:>8.1f}{r.cum_idio20:>8.1f}{r.z_idio20:>7.2f}"
                     f"{r.z_tot20:>7.2f}{r.idio_share20:>8.2f}"
                     f"{r.beta_market:>6.2f}{r.r2:>6.2f}  {r.check}")
    return "\n".join(lines)


def main(side: str = "down", top: int = 25, refresh: bool = False,
         universe: str = "sp500_ex_fin") -> int:
    if refresh:
        P.refresh(sorted(P.sp500_members()))
        P.build(universe="sp500")
    panel = B.load()
    top_n = B.UNIVERSES.get(universe)
    frame = latest(panel, top_n=top_n)
    asof = str(panel.date.max().date())
    print(fmt(rank(frame, side=side, top=top), asof, f"{side} · {universe}"))
    print(f"\n{len(frame):,} names screened · ranked on z_idio20 "
          f"· |z_tot20| >= 1.0 required")
    return 0
