# Pyramiding: size up winners, cut losers

A sizing layer for any position, whatever strategy opened it. It adds to positions
that are working, on evidence, and cuts the ones that aren't, by rule. It includes an
independent position checker, a quantile model, that scores every open long call.

Status: **idea and plan only.** No code, no orders. Data as of 2026-12-30.

## 1. The core fact

Pyramiding does not create an edge. It **amplifies whatever edge exists** at the
horizon you scale on. It only pays if moves tend to continue at that horizon; if moves
reverse, it buys the top of each wiggle and pays the spread every time.

## 2. Evidence so far: intraday moves don't continue

5-minute bars, last 60 trading days, 8 liquid names (SPY QQQ NVDA TSLA META MU PANW AMD),
Yahoo Finance, regular hours. Returns are measured within each day, on non-overlapping windows.

| Horizon | Average autocorrelation | After a +1σ move, the next same-length move |
|---|---|---|
| 5 min | +0.006 (≈ 0) | ≈ 0, mixed by name |
| 30 min | −0.039 (slight reversal) | negative in 7 of 8 names (NVDA −14.6 bp, PANW −6.2, MU −4.9, SPY −4.8) |

**Conclusion:** adding on price alone at minute horizons is wrong-way. Continuation
appears over weeks to months (time-series momentum) and after new information
(earnings drift, options flow, news). Caveat: 60 days and 8 names; to be redone on a
larger sample in the test plan.

## 3. Where it can work

| Approach | Horizon | Why |
|---|---|---|
| **Long options as the instrument** | any | A long call sizes itself: delta rises as it wins and falls as it loses, and the loss is capped at the premium |
| **Add on new information, not price** | hours–days | Add only when evidence beyond the price change appears: same-direction sweeps, a catalyst, volume confirming |
| **Trend pyramiding** (Turtle-style) | days–weeks | Add a unit each time price moves k × ATR (average true range) in your favour; trail one stop on the whole position |
| **Strategy-level sizing** | weeks–months | More capital to strategies whose live results hold up, less to those in a drawdown, with a cap and a floor |

## 4. Rules, fixed before testing

1. **Cap:** at most 3 units, so a full position is at most 2× the starting size.
2. **One stop for the whole position.** It moves up after each add, so a reversal
   gives back recent gains, not the original stake.
3. **Adds must beat costs:** the expected extra gain exceeds the round-trip spread on that
   contract (the PANW 490C on 2026-12-03 showed a 5.9% spread).
4. **Never average down on a long option.** A loser is reduced on a stop or a range
   break, never added to.
5. **Clock rules:**
   - no add within 7 days of expiry;
   - no add into earnings (same rule as FIL);
   - no add in the first or last 5 minutes of the session.
6. **Act rarely, score often.** The checker scores every 5 seconds but recommends at
   most two adds per position, plus exits.

## 5. The position checker (independent of every entry strategy)

**What it watches:** any long call you hold, from any strategy (sweep lots, FIL LEAPS,
manual trades) and any broker. It reads positions only and never places orders.

**Every 5 seconds, per underlying:**

- **Features:** 5-second returns, volume against normal, bid/ask imbalance, distance
  from VWAP, position in the day's range, plus the option's mid, spread, implied vol and
  delta. Optional information features, tested separately: same-name sweeps, news count.
- **Model:** quantile regression (linear first, then LightGBM with a quantile loss).
  It predicts the 10th, 50th and 90th percentile of the stock's move over the next
  5, 30 and 60 minutes.
- **Map to the option** using delta and gamma, giving the option's likely range.
- **Recommendation:**

| Recommendation | Condition |
|---|---|
| Add | Median above the round-trip cost, range tight, and a §4 add is still allowed |
| Trim or exit | 10th percentile beyond the position stop |
| Hold | Otherwise |

**Output:** a Slack post only when the recommendation changes, for example
*"NVDA 140C: 10th percentile now below your stop, consider trimming"*. Every score is
logged to Parquet with what happened next, so the checker builds its own track record.

## 6. Tech stack

| Piece | Choice |
|---|---|
| Server | A **separate droplet** (4–8 GB RAM, more disk), so it can never slow `sweep-alerts` or `sweep-paper` |
| Market data | Streaming websockets: stock trades and quotes, plus option quotes for open positions only |
| Feature engine | One process, in-memory rolling windows per underlying |
| Model | Quantile regression or LightGBM quantile. Inference takes microseconds |
| Storage | Parquet / DuckDB; ClickHouse or TimescaleDB only if it gets big |
| Monitoring | Watchdog and Slack, plus a **data-staleness alarm**: no scores on stale ticks |

Training data:

- **Stock trades and quotes:** Alpaca historical data (free with our keys; pulled on the Mac).
- **Option quotes at second level:** ThetaData (priority 1 in `DATA_APIS.md`).
  Alpaca has only 1-minute option bars from 2024.
- **Our own trades:** the paper trader's `tape_*.jsonl` and each lot's biggest gain and loss during the hold.

## 7. Test plan

1. **Cheapest first, our own trades:** on the paper trader's past lots, check whether lots
   that are up after their first 15 and 30 minutes go on to beat lots that aren't, more
   often than chance. If yes, a single add rule for sweep lots is worth building.
2. **Larger sample of the §2 check:** 2 years of 5-minute bars on 50+ names. Add
   conditions one at a time (volume confirmation, then same-direction flow, then news)
   and test whether continuation appears.
3. **Calibrate the checker offline:** the 10th–90th percentile range should contain about
   80% of outcomes, and the model should beat a naive range on pinball loss (the
   standard quantile accuracy score).
4. **Replay with real spreads:** past positions under the §4 rules against
   hold-to-target sizing, charging the actual spread on every add and trim.
5. **Shadow live:** the checker posts nothing for a few weeks and only logs its
   recommendations and outcomes.
6. **Promote** only if it beats fixed sizing after costs on held-out data. Changes to
   §4 go in §8 with a date and a reason, and only before the holdout run.

## 8. Deviation log

| Date | Change | Reason |
|---|---|---|
| — | — | — |
