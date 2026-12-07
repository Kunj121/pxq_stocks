# Does the close pin on expiry day, at the strike the trade exits into?

*One pre-registered test over the 344 (ticker, expiry) pairs the trade log exits into
that have a trailing sigma, plus exploratory cuts and the same test run per trade on the
strike it owns. Reproduce with `python research/sweep_events/expiry_pin.py` (371 open-interest
calls, cached under `data/expiry_oi/`). Full output: `out/sweep_events/expiry_pin.txt`. Run
2026-10-05.*

**Verdict: not established, and not where the strategy's money is.** The close moves toward
the expiring series' max-pain strike a little more on expiry day than on matched days, but
the effect is gone when measured from the prior close, gone when clustered by expiry date,
and absent in the only bins where pinning can physically operate, the strikes within half a
sigma of the open. Landing on the strike is one to two percentage points more frequent, the
same small order as the published expiration-pinning effect, and not resolvable at this
sample. More to the point, max pain sits a median 2.1σ from the expiry-day open and the owned
strike 2.4σ away: the exit value is decided by the move over the hold, not by expiry-day
hedging. The 2025-10-17 expiry is dropped for lack of a trailing sigma.

---

## 1. The design

**Target.** The expiring monthly series' max-pain strike, computed from
`qd_get_open_interest_by_strike` restricted to that expiration on the expiry session. Open
interest is published after the open, so the target is known at the open and fixed for the
day; the computation reproduces the vendor's `maxPainStrikePrice` on every pair checked. The
local max-OI strike (within ±3σ of the open) is a secondary target; it coincides with max
pain on 12% of pairs. The expiring series holds a median 1.96× the name's share ADV in
contracts × 100, so dealer hedging of it is not small relative to the day's volume.

**Outcome.** `pull = |d_open| − |d_close|` in daily-sigma units, where d is the signed log
distance from the strike. Positive means the close ended nearer the strike than the open
was. Secondary: whether the nearest strike to the close *is* the target ("at"), whether the
close is within 0.25σ ("near"), and whether the day's range traded through it.

**Null.** Each expiry day is paired with the same ticker's non-Friday sessions within ±40
sessions (median 65 per pair), each given a reference level at the *same signed starting
distance* from its own open. Under no pinning, a level at distance d is a level at distance d
whatever day it is, and the convexity of |·| makes the expected pull negative on every day.
The statistic is the paired difference, expiry minus the mean of its placebos, clustered by
ticker (118) and by expiry date (11). A same-day mirror level at the same distance on the
other side of the open is the second null; it controls for the day itself.

Expiry days are not quieter: |close/open| is 0.62σ against 0.65σ on placebo days.

## 2. The pre-registered test

| pull toward max pain | n | expiry | placebo | paired diff | t |
|---|---|---|---|---|---|
| from the open | 344 | −0.031 | −0.120 | **+0.089** | 2.18 |
| from the prior close | 344 | −0.225 | −0.223 | −0.003 | −0.05 |

| paired diff, from the open | 95% CI |
|---|---|
| clustered by ticker | [+0.017, +0.167] |
| clustered by expiry date | [−0.026, +0.206] |
| ex-MU, by ticker | [+0.021, +0.169] |
| ex-top-3, by ticker | [+0.020, +0.179] |

The open-to-close pull is there at two sigma by ticker and gone by expiry. From the prior
close there is nothing: the overnight gap moves away from max pain on expiry days by about as
much as the session then moves back, so the day as a whole does not get closer.

**Secondary, landing on the strike:**

| | expiry | placebo | diff | t | by ticker | by expiry |
|---|---|---|---|---|---|---|
| nearest strike to the close is max pain | 4.9% | 3.9% | +1.1 pts | 0.96 | [−0.7, +3.1] | [−0.3, +2.4] |
| close within 0.25σ | 8.7% | 6.6% | +2.1 pts | 1.50 | [−0.3, +4.7] | [−0.1, +4.1] |
| strike traded through during the day | 17.4% | 16.7% | +0.7 pts | 0.48 | | |

**Same-day mirror:** pull toward max pain −0.031 against −0.098 toward the mirror level
(diff +0.067, t 0.85); "at" +1.7 pts (t 1.2); "near" +2.9 pts (t 1.55). Same direction, same
size, same lack of resolution.

## 3. Where the pull sits

Pinning is a mechanism of the last fraction of a strike. By starting distance:

| |d_open| | n | pull diff | t | "at" diff | "near" diff |
|---|---|---|---|---|---|
| under 0.5σ | 47 | +0.03 | 0.4 | +2.0 pts | +3.4 pts |
| 0.5–1σ | 52 | +0.14 | 1.8 | +3.3 pts | +8.1 pts |
| 1–2σ | 59 | +0.07 | 0.7 | −1.0 pts | −0.4 pts |
| over 2σ | 183 | +0.11 | 1.7 | +0.9 pts | +0.9 pts |

More than half the pairs start over two sigma from max pain, where a pull of a tenth of a
sigma is not a pin, it is a small drift toward where open interest was built. In the bin
where a pin would show, under half a sigma, the paired difference is 0.03σ. Heaviness of the
expiring series (OI over share ADV, terciles) does not order the effect either, overall or
within one sigma of the open.

**Local max-OI strike instead of max pain:** pull +0.043 (t 1.2); landing on it +2.2 pts
(t 1.66), by ticker [−0.0, +4.7], by expiry [+0.0, +4.5]. The one number here that reaches the
edge of significance, and it is a two-point lift on an 8.7% base.

## 4. The trades: is the close pulled toward the strike you own?

Run per trade on its own strike, same placebo construction, 1,065 trades. The owned strike
*is* the max-pain strike on 6% of trades, and sits a median 2.5σ from it and 2.4σ from the
expiry-day open.

| pull toward the owned strike | expiry | placebo | diff | t | by ticker | by expiry |
|---|---|---|---|---|---|---|
| all trades | +0.013 | −0.099 | **+0.112** | 5.08 | [+0.02, +0.21] | [−0.02, +0.25] |
| target above the open (489) | | | +0.146 | 4.25 | | [−0.21, +0.41] |
| target below the open (576) | | | +0.083 | 2.92 | | [−0.10, +0.29] |
| landing on it | 4.0% | 3.5% | +0.5 pts | 0.86 | | |

| |d_open| | n | pull diff | t |
|---|---|---|---|
| under 0.5σ | 110 | +0.01 | 0.3 |
| 0.5–1σ | 129 | +0.18 | 3.6 |
| 1–2σ | 216 | +0.06 | 1.2 |
| over 2σ | 610 | +0.13 | 4.3 |

Both sides of the open are positive, which a single market-wide move cannot produce, and the
sign holds on 8 of 11 expiries. But the per-expiry means swing with that day's tape (the
2026-03-20 expiry closed 0.7σ down and gives +0.31 toward max pain and −0.26 toward owned
strikes; 2025-12-19 closed 0.4σ up and gives the reverse), every by-expiry interval spans
zero, and the effect is absent within half a sigma and strongest where the strike is out of
reach. That is a drift toward the entry-period price on expiry day, not a pin. If it is real
its size is a tenth of a daily sigma, about 0.3% of spot against an entry premium of several
percent of spot: a few percent of the premium, on a day the option is already decided.
Trades whose owned strike is max pain expire worthless 47% of the time; so do the rest.

## 5. What to carry forward

- Expiry-day pinning is **not** a lever for the exit. The strike is too far away by expiry
  for a mechanism that works within a fraction of a strike, and where it is in reach the
  effect is nil. The move over the hold decides the exit, and that is the EDGE_TESTS problem.
- The max-pain and local max-OI landing lifts are one to two points on a four-to-nine
  percent base, the published order of magnitude. Resolving that needs thousands of
  ticker-expiry days, not a trade log; it is a market-microstructure fact, not a strategy
  input.
- The owned-strike drift is the one thing worth a second look, and only as a path descriptor:
  does the underlying revert toward the entry price on expiry day more than on other days,
  and is that the same reversion the jump test saw? It would be scored on the forward test,
  not used as a gate.
- `data/sweep_expiry_pin.parquet` keeps the per-pair targets, placebo means and mirror
  numbers; `data/expiry_oi/` keeps the 371 expiring-series grids.
