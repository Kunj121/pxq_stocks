---
name: technicals
description: Run a technical analysis on one ticker — trend, momentum, volatility, volume-at-price levels, relative strength and a regime-split oscillator base rate. Use whenever asked to run technicals or technical analysis on a ticker, read a chart, find support and resistance, or judge whether a name is oversold, overbought, breaking out or breaking down.
---

# Technical analysis — one ticker

The engine is [`research/technicals/technicals.py`](../../../research/technicals/technicals.py).
It computes everything from Alpaca daily bars. **The live price is the one thing
it cannot fetch**: Robinhood is the live lane and its tools are callable only
from the tool layer, so you pull the quote and pass it in. Same two-step shape as
the [`fundamentals`](../fundamentals/SKILL.md) skill.

## Sequence

**1. Live quote first**, through the Robinhood MCP — never from a cached number
or memory. Batch the benchmark into the same call to see whether today's move is
the name or the tape:

```
get_equity_quotes(symbols=["<TICKER>", "SPY", "QQQ"])
```

Take `last_trade_price`, check `venue_last_trade_time` is actually recent, and
compute the day's change off `adjusted_previous_close`.

**2. Run the engine**, passing that price:

```bash
source .venv/bin/activate
python research/technicals/technicals.py <TICKER> --live <PRICE>
```

It fetches bars via `python -m backtest fetch` (the Alpaca lane, per
[`data-routing`](../data-routing/SKILL.md)), caches to
`data/<TICKER>_1Day.parquet`, and prints the whole report. Flags worth knowing:

| Flag | Use |
|---|---|
| `--bench SPY` | relative strength against something other than QQQ |
| `--years 5` | longer history; 3 is the default and enough for SMA200 + 2y percentiles |
| `--asof YYYY-MM-DD` | report an earlier session, for checking a read after the fact |
| `--no-fetch` | reuse the cached parquet, e.g. re-running with a fresher `--live` |

**3. Cross-check one indicator** against an independent implementation before
you report anything. Different adjustment bases and a mis-specified smoothing
constant both produce plausible-looking garbage:

```
get_equity_technical_indicators(symbol, type="rsi", interval="day",
                                start_time=..., period=14, output="last:3")
```

RSI should agree to ~0.01. If it does not, stop and find out why rather than
reporting either number.

**4. Add the weekly frame** when the daily read is ambiguous — `interval="week"`
on `adx` or `rsi` says whether a daily signal sits with or against the higher
timeframe.

**5. Check the earnings date.** `get_earnings_results(symbol)` — the next
unreported quarter is `eps.actual: null`. A technical setup inside a week of
earnings is a different trade, and `verified: false` means the date is tentative.

## Reading the output

Lead with price and whether the move is idiosyncratic or market beta — the RS
block and `corr60` settle that. Then trend (MA stack and the SMA200 gap
percentile), momentum (RSI with ADX, because direction and trend *strength* are
different questions), volatility, then levels.

Four things in the report carry more weight than the rest:

- **Volume-at-price shelves**, not drawn lines. The "ABOVE / BELOW price" split
  is the single most useful line in the report: it says whether price is inside
  the distribution of real trade or has fallen out of it into an air pocket.
- **BB width percentile.** A sub-15% reading flags a squeeze; pair it with `%B`
  to see which way it is resolving. `%B` outside 0–1 means price closed beyond
  the band.
- **ADX against the DI pair.** A low ADX with a clear DI spread is an orderly
  grind, not a cascade — it changes the trade even though direction is obvious.
- **Realised vol term structure.** 20d well under 60d while price falls means
  compression into the decline, which argues the move is unfinished.

## Report the base rate honestly

The script splits the oscillator base rate by whether price was above or below
the SMA200, and marks today's regime. **Always quote the matching regime.** The
unconditional number is usually survivorship from whatever trend dominated the
sample: on APP (2026-10-01) the unconditional RSI<35 read was a median +16.6% at
10 days, which collapsed to +0.7% at 5 days with a 50% win rate once restricted
to the below-SMA200 regime that actually applied.

Both samples are single-digit n. Give them as anecdote with the n attached,
never as an edge, and never size off them.

## Traps

- **The in-progress bar.** A partial session carries a real `close` field holding
  a fake close. The script drops the newest bar whenever `--asof` is absent and
  prints which one it dropped — check that line. Hand-rolled analysis that keeps
  it corrupts every MA and oscillator in the report.
- **Wilder smoothing is `alpha = 1/n`**, not an EMA's `2/(n+1)`. RSI, ATR and ADX
  all use it. Using `span=n` inflates RSI by roughly two points and disagrees
  with every chart package — this is what step 3 catches.
- **Alpaca prices a different venue.** Fine for structure, never for an order.
  Every number that reaches a trade comes from a live Robinhood call.
- **`--live` is optional but not free.** Omitted, the report reads off the last
  close and says so in a banner. Do not quietly present that as current.
- **A name under ~220 completed bars** gets a warning: SMA200 and the 2y
  percentiles are NaN or meaningless. Say so rather than printing them.

## Then

State a view, with the level that would falsify it. A read that cannot be wrong
is not a read. Offer the chart — price with the MA stack, the volume shelves and
the RS line — rather than building it unasked.
