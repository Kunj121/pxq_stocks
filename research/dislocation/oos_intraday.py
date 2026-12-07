"""Out-of-sample test of the intraday reversal, 2025-2026.

Runs exactly the specification in `PREREG_INTRADAY.md`, which was written and
committed to disk before any 2024-2026 minute bar was pulled. Nothing in this
file chooses a parameter; every threshold, time, entry convention and decision
rule is read off that document. The in-sample work it tests is `SINGLE_SESSION.md`
§Part 2, which is post-hoc and covers 2016-2023.

The verdict is computed mechanically from the primary cell so there is no room to
narrate a null into a pass. `INCONCLUSIVE` is a real outcome here and the
pre-registration says in advance that it is not a pass: the 2025-2026 window is
~460 sessions against 2,000 in-sample, so it can confirm a persisting effect and
cannot refute a halved one.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from . import base_rates as B, intraday as I

log = logging.getLogger(__name__)

#: Fixed by `PREREG_INTRADAY.md`.
SIGNAL_AT = "14:30"
Z_PRIMARY = -2.0
Z_SECONDARY = -3.0
ENTRY_PRIMARY = "fwd_t5_own"      # the 14:35 print
ENTRY_SECONDARY = "fwd_t0_own"    # the 14:30 print
SCORE_FROM = "2025-01-02"
PANEL = "intraday_oos.parquet"


def universe() -> list[str]:
    """The 50 current S&P 500 ex-Financials names in the top 50 by market cap."""
    d = B.load(columns=["date", "symbol", "sector", "market_cap"])
    last = d[d.date == d.date.max()]
    top = B.restrict(last, top_n=B.TOP_N).sort_values("market_cap", ascending=False)
    return top.symbol.tolist()


def build(pool: list[str] | None = None) -> pd.DataFrame:
    return I.build(pool or universe(), out_name=PANEL)


def load() -> pd.DataFrame:
    panel = pd.read_parquet(I.OUT / PANEL)
    return panel[panel.date >= pd.Timestamp(SCORE_FROM)]


def score(frame: pd.DataFrame, outcome: str = ENTRY_PRIMARY) -> dict:
    """Date-clustered mean and hit rate. Newey-West lag 0 — one obs per name-day."""
    frame = frame.dropna(subset=[outcome])
    if frame.empty:
        return {"n": 0, "days": 0, "mean_pct": np.nan, "se_pct": np.nan,
                "t": np.nan, "hit": np.nan, "hit_t": np.nan}
    daily = frame.groupby("date")[outcome].mean()
    mu, se, ndays = B.newey_west_mean(daily, lag=0)
    hd = frame.assign(w=frame[outcome] > 0).groupby("date").w.mean()
    h, hse, _ = B.newey_west_mean(hd, lag=0)
    return {"n": len(frame), "days": ndays, "mean_pct": mu, "se_pct": se,
            "t": mu / se if se and np.isfinite(se) else np.nan,
            "hit": h, "hit_t": (h - 0.5) / hse if hse and np.isfinite(hse) else np.nan}


def events(panel: pd.DataFrame, z_max: float = Z_PRIMARY,
           at: str = SIGNAL_AT) -> pd.DataFrame:
    return panel[(panel["at"] == at) & (panel.z <= z_max)]


def verdict(primary: dict) -> tuple[str, str]:
    """The pre-registered decision rule, applied without discretion."""
    if not np.isfinite(primary["mean_pct"]):
        return "NO DATA", "the primary cell is empty"
    if primary["mean_pct"] <= 0:
        return "REFUTED", ("the point estimate is the wrong sign out of sample; "
                           "the pre-registration retires the hypothesis on this")
    if primary["t"] >= 2.0 and primary["hit"] > 0.5:
        return "CONFIRMED", "mean > 0, t >= 2, hit rate > 50%"
    return "INCONCLUSIVE — underpowered", (
        "consistent in sign, unresolved in size; not a pass. The window is "
        "~460 sessions against 2,000 in-sample, so this cannot refute a "
        "halved effect")


def main() -> int:
    panel = load()
    ev = events(panel)
    primary = score(ev)

    rows = [{"cut": f"PRIMARY  z<={Z_PRIMARY}, {SIGNAL_AT}, 14:35 entry", **primary},
            {"cut": f"  same, 14:30 entry", **score(ev, ENTRY_SECONDARY)},
            {"cut": f"  z<={Z_SECONDARY}, 14:35 entry",
             **score(events(panel, Z_SECONDARY), ENTRY_PRIMARY)}]

    # Pre-committed robustness.
    mid = ev.date.quantile(0.5) if len(ev) else None
    if mid is not None:
        rows += [{"cut": "  first half", **score(ev[ev.date <= mid])},
                 {"cut": "  second half", **score(ev[ev.date > mid])}]
    top3 = ev.symbol.value_counts().head(3).index.tolist()
    rows.append({"cut": f"  ex {', '.join(top3)}",
                 **score(ev[~ev.symbol.isin(top3)])})
    rows.append({"cut": "  placebo: same names, z > -0.5",
                 **score(panel[(panel["at"] == SIGNAL_AT)
                               & panel.symbol.isin(ev.symbol.unique())
                               & (panel.z > -0.5)])})

    grid = [{"cut": f"  time-of-day {at}", **score(events(panel, Z_PRIMARY, at))}
            for at in I.DECISION_MODS]

    def show(rs: list[dict]) -> str:
        out = [f"{'cut':<42}{'n':>7}{'days':>6}{'mean%':>8}{'se':>7}"
               f"{'t':>7}{'hit':>8}{'hit t':>7}"]
        for r in rs:
            out.append(f"{r['cut']:<42}{r['n']:>7,}{r['days']:>6}"
                       f"{r['mean_pct']:>8.3f}{r['se_pct']:>7.3f}{r['t']:>7.2f}"
                       f"{r['hit']:>8.1%}{r['hit_t']:>7.2f}")
        return "\n".join(out)

    tag, why = verdict(primary)
    report = "\n".join([
        f"intraday reversal — out-of-sample {SCORE_FROM} onward",
        "=" * 84,
        f"spec: PREREG_INTRADAY.md (written before the data was pulled)",
        f"window: {panel.date.min():%Y-%m-%d} to {panel.date.max():%Y-%m-%d} "
        f"· {panel.date.nunique()} sessions · {panel.symbol.nunique()} names",
        "",
        show(rows),
        "",
        "time-of-day grid (descriptive; the mechanism predicts it strengthens "
        "through the session)",
        show(grid),
        "",
        f"VERDICT: {tag}",
        f"  {why}",
        f"  net of {B.STOCK_COST_PCT:.2f}% round trip: "
        f"{primary['mean_pct'] - B.STOCK_COST_PCT:+.3f}%",
    ])
    out = B.OUT_REPORT / "oos_intraday.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(main())
