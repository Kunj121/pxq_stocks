"""Cache the vendor-badge sweep population, which is what the live alerter screens.

`fetch_flow.py` caches ISO + SWEEP. The deployed watcher runs `--golden badge`,
a nearly disjoint population: ~3% of badged prints are ISO, 52% are `AUTO`
ordinary electronic fills and 43% are multi-leg `MULTI_*_COB`. Anything that
tries to reproduce what actually fired in Slack has to read this cache, not that
one.

    python research/sweep_events/fetch_badge_flow.py 2024-12-02 2026-10-06

One paginated chain per session at a $1M floor (~2 pages). Re-running skips
sessions already cached, so extending the range is cheap. Empty sessions are
cached as empties so a holiday is not re-requested.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "quantdata"))
from client import QuantData, QuantDataError  # noqa: E402

CACHE = HERE.parents[1] / "data" / "badge_flow"
#: The alerter's own floor. Prints below it cannot alert, and the recurrence
#: context the watcher pulls at $100k is not needed to reconstruct a burst.
PREMIUM_FLOOR = 1_000_000

KEEP = ["id", "ts", "ticker", "contractType", "strikePrice", "expirationDate", "dte",
        "stockPrice", "optionPrice", "bidPrice", "askPrice", "bidAskSpread",
        "size", "premium", "impliedVolatility", "greeks.delta", "greeks.gamma",
        "greeks.theta", "greeks.vega", "volume", "openInterest", "tradeSideCode",
        "sentimentType", "isGoldenSweep", "isOpeningPosition", "isETF", "isIndex",
        "moneyness.moneyType", "sector", "industry", "tradeType"]


def fetch_session(qd: QuantData, day: str) -> pd.DataFrame:
    frame = qd.pages(
        "qd_get_order_flow_consolidated",
        sessionDate=day,
        tradeConsolidationTypes=["SWEEP"],
        premiumRange={"min": PREMIUM_FLOOR},
        filterExpression={"field": "IS_GOLDEN_SWEEP", "operation": "EQUALS",
                          "values": ["true"]},
    )
    if not len(frame):
        return frame
    frame = frame[[c for c in KEEP if c in frame.columns]].copy()
    frame["session"] = day
    return frame


def main() -> None:
    start, end = sys.argv[1], sys.argv[2]
    CACHE.mkdir(parents=True, exist_ok=True)
    qd = QuantData()
    for day in (d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, end)):
        out = CACHE / f"{day}.parquet"
        if out.exists():
            continue
        try:
            frame = fetch_session(qd, day)
        except QuantDataError as exc:
            print(f"  {day}  FAILED {str(exc)[:80]}", flush=True)
            continue
        frame.to_parquet(out, index=False)
        print(f"  {day}  {len(frame):4} prints{'  (holiday/empty)' if not len(frame) else ''}", flush=True)
    files = sorted(CACHE.glob("*.parquet"))
    print(f"\ncache: {len(files)} sessions, "
          f"{sum(len(pd.read_parquet(f)) for f in files):,} prints -> {CACHE}")


if __name__ == "__main__":
    main()
