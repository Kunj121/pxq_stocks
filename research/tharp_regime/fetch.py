"""Daily OHLC for the reference index, via the repo's Alpaca lane.

``adjustment="raw"``: Tharp measures a *price* index.  Both of his inputs are
sensitive to the level -- the ATR as a percent of the close, and a percent
change -- so a dividend-adjusted series restates them.  SPY has not split since
2005, so over the Alpaca window raw and split-adjusted are the same bars.

Usage::

    python -m research.tharp_regime.fetch            # writes data/tharp_bars.parquet
    python -m research.tharp_regime.fetch --symbol QQQ
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
BARS = REPO / "data" / "tharp_bars.parquet"

#: Alpaca equity history begins here.
START = "2016-01-04"

#: SPY as the S&P 500 price level -- the series Tharp's own updates classify.
SYMBOL = "SPY"


def load_ohlc(symbol: str = SYMBOL, start: str = START, end: str | None = None) -> pd.DataFrame:
    """Date-indexed ``open/high/low/close/volume`` for one symbol, raw."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from backtest.data import load_bars

    panel = load_bars(
        [symbol],
        timeframe="1Day",
        start=start,
        end=end,
        adjustment="raw",
        session="regular",
    )
    frame = panel.frame if hasattr(panel, "frame") else panel
    frame = frame.reset_index()
    frame = frame[frame["symbol"] == symbol]
    frame["date"] = pd.to_datetime(frame["timestamp"]).dt.tz_localize(None).dt.normalize()
    cols = ["open", "high", "low", "close", "volume"]
    return frame.set_index("date")[cols].sort_index()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--start", default=START)
    parser.add_argument("--end", default=None)
    parser.add_argument("--out", default=str(BARS))
    args = parser.parse_args()

    bars = load_ohlc(args.symbol, args.start, args.end)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    bars.to_parquet(out)
    print(f"wrote {len(bars):,} rows -> {out}")
    print(f"{bars.index.min().date()} -> {bars.index.max().date()}")


if __name__ == "__main__":
    main()
