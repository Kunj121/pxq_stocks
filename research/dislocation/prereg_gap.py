"""Robustness suite for the single-session gap hypothesis.

The hypothesis, fixed before this file was written:

    In S&P 500 ex-Financials names inside the top 50 by market cap, a session in
    which the *idiosyncratic* return falls below -3 sigma of its own recent
    distribution is followed by a positive next-session return in excess of the
    same-day cross-section.

**This is not an out-of-sample test and must not be reported as one.** The
full-sample statistic was computed before the hypothesis was written down
(+0.090%, t 1.55, 54.6% hit on 1,102 name-days over 732 dates), and the cut
itself was added after watching one live trade work. Every number here is
confirmatory robustness on a sample already seen. The only genuine out-of-sample
evidence is data that does not exist yet, which is what `forward_plan` sizes.

What the suite can still do is kill the hypothesis. A real effect should survive
a time split, should not live in three names, should not depend on sharing the
formation close with the entry price, and should degrade smoothly as the
universe widens rather than switching off. Each of those is a way for the
hypothesis to fail on data it has already been fitted to, and failing any of
them is informative even though passing them all is not.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import base_rates as B

#: The event. Fixed; not a tuning knob.
Z_FIELD = "z_idio1"
Z_MAX = -3.0
HORIZON = 1

#: `t1` skips a session, so the formation close is not the entry price. It is
#: the primary because it cannot be bid-ask bounce. `t0` buys the gap close
#: itself and is reported beside it as the more realistic — and more
#: contaminated — version.
PRIMARY_ENTRY = "t1"


def events(panel: pd.DataFrame, top_n: int | None = B.TOP_N) -> pd.DataFrame:
    """Event rows with the scored outcome attached, for one universe width."""
    uni = B.restrict(panel, top_n=top_n).reset_index(drop=True)
    out = {}
    for entry in ("t0", "t1"):
        out[entry] = B.prepare(uni, HORIZON, entry, "xs")
    frame = uni[["date", "symbol", Z_FIELD]].copy()
    for entry, y in out.items():
        frame[entry] = y.to_numpy()
    return frame[frame[Z_FIELD] <= Z_MAX].dropna(subset=[PRIMARY_ENTRY])


def score(frame: pd.DataFrame, entry: str = PRIMARY_ENTRY) -> dict:
    """Fama-MacBeth mean with Newey-West SE, plus a date-clustered hit rate.

    The hit rate needs the same clustering as the mean. Treating 1,102 name-days
    as 1,102 independent coin flips puts a binomial standard error of 1.5pp on a
    54.6% rate, which would read as decisive; the dates are the unit of
    independence and there are 732 of them carrying several names each on the
    same shock.
    """
    daily = frame.groupby("date")[entry].mean()
    mu, se, ndays = B.newey_west_mean(daily, lag=max(HORIZON - 1, 0))
    hit_daily = frame.assign(w=frame[entry] > 0).groupby("date").w.mean()
    h_mu, h_se, _ = B.newey_west_mean(hit_daily, lag=max(HORIZON - 1, 0))
    return {"n": len(frame), "days": ndays, "mean_pct": mu, "se_pct": se,
            "t": mu / se if se and np.isfinite(se) else np.nan,
            "hit": h_mu, "hit_se": h_se,
            "hit_t": (h_mu - 0.5) / h_se if h_se and np.isfinite(h_se) else np.nan}


def suite(panel: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Every pre-specified robustness cut."""
    ev = events(panel)
    rows = {}

    rows["primary"] = pd.DataFrame([
        {"cut": f"entry {e}", **score(ev, e)} for e in ("t1", "t0")])

    # (1) Time split. A real effect carries the same sign in both halves.
    mid = ev.date.quantile(0.5)
    rows["halves"] = pd.DataFrame([
        {"cut": f"{lab} ({part.date.min():%Y-%m} to {part.date.max():%Y-%m})",
         **score(part)}
        for lab, part in (("first half", ev[ev.date <= mid]),
                          ("second half", ev[ev.date > mid]))])

    # (2) Concentration. Drop the three names contributing most event-days.
    top3 = ev.symbol.value_counts().head(3).index.tolist()
    rows["ex_top3"] = pd.DataFrame([
        {"cut": "all names", **score(ev)},
        {"cut": f"ex {', '.join(top3)}", **score(ev[~ev.symbol.isin(top3)])}])

    # (3) Universe width. The claim is that this is mega-cap specific, so it
    # should fade as the cut widens rather than vanish or invert at once.
    widths = []
    for label, top_n in (("top 50", 50), ("top 100", 100), ("top 200", 200),
                         ("all ex-fin", None)):
        widths.append({"cut": label, **score(events(panel, top_n=top_n))})
    rows["width"] = pd.DataFrame(widths)

    # (4) Placebo. The same names on dates they did *not* gap: if the "effect"
    # is just a property of owning these names, it shows up here too.
    uni = B.restrict(panel, top_n=B.TOP_N).reset_index(drop=True)
    y = B.prepare(uni, HORIZON, PRIMARY_ENTRY, "xs")
    pool = uni[["date", "symbol", Z_FIELD]].assign(**{PRIMARY_ENTRY: y.to_numpy()})
    placebo = pool[pool.symbol.isin(ev.symbol.unique())
                   & (pool[Z_FIELD] > Z_MAX)].dropna(subset=[PRIMARY_ENTRY])
    rows["placebo"] = pd.DataFrame([
        {"cut": "gap days", **score(ev)},
        {"cut": "same names, non-gap days", **score(placebo)}])
    return rows


def forward_plan(primary: dict) -> pd.DataFrame:
    """How much new data settles this, at the observed effect size.

    Two targets, because the mean and the hit rate are separate claims. The
    Newey-West SE scales as 1/sqrt(dates), so the dates needed to reach |t| = 2
    is the current date count times `(t_target / t_now)^2`. Event dates arrive
    at the rate the sample shows, which is what converts dates into calendar
    time.
    """
    rows = []
    for label, est, se, null in (("mean excess %", primary["mean_pct"],
                                  primary["se_pct"], 0.0),
                                 ("hit rate", primary["hit"],
                                  primary["hit_se"], 0.5)):
        t_now = abs(est - null) / se
        need = primary["days"] * (2.0 / t_now) ** 2
        extra = max(need - primary["days"], 0.0)
        rows.append({"claim": label, "estimate": est, "t_now": t_now,
                     "dates_now": primary["days"], "dates_for_t2": round(need),
                     "extra_dates": round(extra)})
    return pd.DataFrame(rows)


def main() -> int:
    panel = B.load(columns=B.CALIB_COLUMNS)
    rows = suite(panel)

    def show(name: str, frame: pd.DataFrame) -> str:
        head = (f"\n{name}\n{'cut':<40}{'n':>8}{'days':>6}{'mean%':>8}"
                f"{'se':>7}{'t':>7}{'hit':>8}{'hit t':>7}")
        lines = [head]
        for _, r in frame.iterrows():
            lines.append(f"{r.cut:<40}{r.n:>8,}{r.days:>6}{r.mean_pct:>8.3f}"
                         f"{r.se_pct:>7.3f}{r.t:>7.2f}{r.hit:>8.1%}"
                         f"{r.hit_t:>7.2f}")
        return "\n".join(lines)

    chunks = [f"single-session gap — robustness suite\n{'=' * 74}",
              f"event: {Z_FIELD} <= {Z_MAX} · horizon h={HORIZON} · "
              f"universe sp50_ex_fin\noutcome: excess over the same-day "
              f"cross-section, Newey-West SE clustered by date\n"
              f"CONFIRMATORY ONLY — the full-sample statistic was known before "
              f"the hypothesis was fixed"]
    for name, frame in rows.items():
        chunks.append(show(name, frame))

    primary = rows["primary"].iloc[0].to_dict()
    plan = forward_plan(primary)
    chunks.append("\nforward test — data needed to reach |t| = 2\n" + plan.to_string(index=False))

    report = "\n".join(chunks)
    out = B.OUT_REPORT / "prereg_gap.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
