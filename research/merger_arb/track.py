"""Track the LITE / MRVL merger-arb spread, one row per session.

In a fixed-ratio all-stock deal the target stops being a company and becomes a
claim on ``RATIO`` shares of the acquirer.  So there is only one number worth
watching:

    ratio_value = RATIO x acquirer_close        what one target share will become
    discount    = target_close / ratio_value - 1 the arb spread, negative = the trade

``discount`` is what converges to zero at close.  Everything else -- both
stocks' own moves, the sector, the tape -- nets out of the pair and is noise
here by construction.

Prices come from Alpaca **daily bars**, not quotes.  The quote endpoint on this
account is IEX-only (the SIP feed returns 403) and prints spreads four percent
wide on these names; the daily bars are consolidated and correct.  Intraday
NBBO has to come from the Robinhood MCP, which a script cannot call -- so this
tracker is end-of-day by design.  See ``MERGER_ARB.md`` §"The quote trap".

    python -m research.merger_arb.track              # append today, print the tail
    python -m research.merger_arb.track --since 2026-10-28 --rebuild
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "data" / "merger_arb" / "lite_mrvl_spread.parquet"

TARGET = "LITE"
ACQUIRER = "MRVL"

#: Acquirer shares per target share.  Fixed in the merger agreement; if this
#: ever changes the deal has been renegotiated and every row before it is on a
#: different contract.
RATIO = 4.5

#: The announcement, and the last close struck before Bloomberg broke the talks
#: on the evening of 2026-10-28.  The headline "$1,132/share, $115B EV" is
#: exactly RATIO x this close, which is the cleanest proof of what the headline
#: was priced off.
ANNOUNCED = "2026-11-02"
UNDISTURBED_CLOSE = 251.65

#: Our fills, so the tracker can report P&L against the real entry rather than
#: against a notional one.  Paper account PA3GIPVHZV99.
ENTRY = {"target_price": 751.99, "target_qty": 40, "acquirer_price": 186.91, "acquirer_qty": -180}


def load_closes(start: str, end: str | None = None) -> pd.DataFrame:
    """Consolidated daily closes for both legs, on one index."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from backtest.data import load_bars

    panel = load_bars(
        [TARGET, ACQUIRER],
        timeframe="1Day",
        start=start,
        end=end,
        adjustment="raw",
        session="regular",
    )
    frame = panel.frame if hasattr(panel, "frame") else panel
    frame = frame.reset_index()
    frame["date"] = pd.to_datetime(frame["timestamp"]).dt.tz_localize(None).dt.normalize()
    wide = frame.pivot(index="date", columns="symbol", values="close").sort_index()
    return wide.dropna(subset=[TARGET, ACQUIRER])


def spread_frame(closes: pd.DataFrame) -> pd.DataFrame:
    """The spread, and the pair's P&L against our actual fills."""
    out = pd.DataFrame(index=closes.index.copy())
    out["target"] = closes[TARGET]
    out["acquirer"] = closes[ACQUIRER]
    out["ratio_value"] = RATIO * closes[ACQUIRER]
    out["discount"] = closes[TARGET] / out["ratio_value"] - 1.0
    # Per target share, what is still to be collected if the deal closes.
    out["convergence_left"] = out["ratio_value"] - closes[TARGET]
    out["headline_value"] = RATIO * UNDISTURBED_CLOSE

    # Mark-to-market of the pair. The short leg gains when the acquirer falls.
    long_pl = ENTRY["target_qty"] * (closes[TARGET] - ENTRY["target_price"])
    short_pl = ENTRY["acquirer_qty"] * (closes[ACQUIRER] - ENTRY["acquirer_price"])
    out["pair_pl"] = long_pl + short_pl
    out.loc[out.index < pd.Timestamp(ANNOUNCED), "pair_pl"] = pd.NA

    entry_convergence = (
        RATIO * ENTRY["acquirer_price"] - ENTRY["target_price"]
    ) * ENTRY["target_qty"]
    out["convergence_at_entry"] = entry_convergence
    out["captured_share"] = out["pair_pl"] / entry_convergence
    out.index.name = "date"
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", default="2026-10-20", help="first session to load")
    parser.add_argument("--end", default=None)
    parser.add_argument("--rebuild", action="store_true", help="overwrite rather than append")
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()

    frame = spread_frame(load_closes(args.since, args.end))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not args.rebuild:
        prior = pd.read_parquet(out)
        frame = pd.concat([prior[~prior.index.isin(frame.index)], frame]).sort_index()
    frame.to_parquet(out)

    view = frame.tail(12).copy()
    print(f"  {'date':<12}{'LITE':>9}{'MRVL':>9}{'4.5xMRVL':>10}{'discount':>10}{'left/sh':>9}{'pair P&L':>10}")
    for date, row in view.iterrows():
        pl = "" if pd.isna(row["pair_pl"]) else f"{row['pair_pl']:>+10,.0f}"
        print(
            f"  {date.date()!s:<12}{row['target']:>9.2f}{row['acquirer']:>9.2f}"
            f"{row['ratio_value']:>10.2f}{row['discount']:>9.2%}{row['convergence_left']:>9.2f}{pl:>10}"
        )
    last = frame.iloc[-1]
    print(
        f"\n  discount {last['discount']:.2%} · still to collect "
        f"${last['convergence_left'] * ENTRY['target_qty']:,.0f} of "
        f"${last['convergence_at_entry']:,.0f} · captured {last['captured_share']:.1%}"
    )
    print(f"  wrote {len(frame)} rows -> {out.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
