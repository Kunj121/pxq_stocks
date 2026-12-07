# Pre-registration — intraday own-account reversal, 2025-2026 out-of-sample

**Written 2026-10-21, before any 2024-2026 minute bar was pulled.** Nothing in
this file may be revised after the data lands. If the test comes out badly the
record stands; that is the point of writing it first.

The hypothesis is the only open item in [`SINGLE_SESSION.md`](SINGLE_SESSION.md).
Its in-sample evidence is 2016-2023 and is post-hoc: the cut was chosen after a
live GOOG trade worked. This is its first genuine out-of-sample test.

## Hypothesis

In large-cap US equities, a name that is down sharply **on its own account** by
mid-afternoon tends to recover part of that gap into the close. Stated to be
falsifiable:

> Conditional on a name's cross-sectionally de-meaned intraday return at
> 14:30 ET being at or below −2σ of its own trailing distribution, its
> cross-sectionally de-meaned return from 14:35 ET to the closing print has
> positive expectation.

Economic reading: liquidity provision into the closing auction. It predicts the
effect is concentrated late in the session (the in-sample data agrees — nothing
at 10:30, t 0.70) and that it inverts in extreme realised vol (2020 inverted,
−0.072%, 47.3% hit).

## Specification — every parameter fixed here

| element | value |
|---|---|
| Universe pool (de-meaning) | all fetched names: the 50 current S&P 500 ex-Financials names in the top 50 by market cap |
| Conditioned set | the same 50 |
| Signal time | 14:30 ET |
| Signal | `x = log(P(14:30) / P(09:30 print))`, then `x_own = x −` cross-sectional mean of `x` at 14:30 that date |
| Scale | sd of that name's own prior `x_own` at 14:30, 252 sessions, min 126, **strictly prior sessions only** |
| Event (primary) | `z = x_own / scale ≤ −2.0` |
| Event (secondary) | `z ≤ −3.0` |
| Entry (primary) | the **14:35 ET** print — five minutes after the signal |
| Entry (secondary) | the 14:30 print |
| Outcome | `log(P(close) / P(entry))`, cross-sectionally de-meaned at the same minute |
| Scoring | collapse to daily cross-sectional means, Fama-MacBeth average, Newey-West SE at lag 0 (non-overlapping) |
| Hit rate | date-clustered, same estimator, tested against 0.5 |
| Scoring window | 2025-01-02 → the last complete session |
| Burn-in | bars from 2024-06-01 so the trailing scale is populated before the first scored day; **no day before 2025-01-02 is scored** |
| Costs | 4bp round trip, as in `base_rates.STOCK_COST_PCT` |

`z ≤ −2` is the primary rather than `−3` **on power, decided now**: at the
in-sample event rate the −2 cut yields ~540 events over ~460 sessions against
~150 for −3. The −3 cut is where the in-sample effect was largest, so this
deliberately makes the primary test the less flattering of the two.

The five-minute skip is the primary entry because the signal and the 14:30 print
are the same number; an effect that needs that print is the spread.

**No vol-regime exclusion is applied to the primary.** 2020 inverted in-sample,
which makes a vol filter tempting and makes it an escape hatch. The high-vol
subsample is reported as a secondary only.

## Power, computed before the data

Using the in-sample standard errors, scaled by date count:

| cut | expected events | expected se | smallest detectable at \|t\|=2 | in-sample ex-2020 estimate | expected t if unchanged |
|---|---:|---:|---:|---:|---:|
| **z ≤ −2 (primary)** | ~540 | ~0.025 | **0.049** | +0.066 | **~2.7** |
| z ≤ −3 (secondary) | ~150 | ~0.054 | 0.108 | +0.117 | ~2.2 |

So the primary is adequately powered **only if the effect persists at its full
pre-2020 size**. If it has genuinely halved — which the 2022-2023 slice hints at
(+0.041) — the expected t is ~1.7 and this test cannot confirm it. That
asymmetry is recorded now so a null cannot later be read as a refutation.

## Decision rule

Judged on the **primary** cell only (`z ≤ −2`, 14:35 entry, all days):

- **CONFIRMED** — mean > 0 and t ≥ 2.0 and date-clustered hit rate > 50%.
- **REFUTED** — mean ≤ 0. The point estimate having the wrong sign out of
  sample, after eight years in-sample, retires the hypothesis.
- **INCONCLUSIVE — underpowered** — mean > 0 but t < 2.0. Not a pass. The
  honest statement is then "consistent in sign, unresolved in size", and the
  hypothesis stays open with a stated sample target rather than being claimed.

Secondary cells (`z ≤ −3`, the 14:30 entry, time-of-day grid, vol subsample) are
**descriptive only** and cannot move the verdict. They exist to characterise a
result, not to rescue one.

## Pre-committed robustness, reported whatever the verdict

1. Both halves of the window, same sign.
2. Drop the three names contributing the most events.
3. Placebo: the same names on days with `z > −0.5`.
4. The 14:30-vs-14:35 gap. If the effect lives only at 14:30 it is the spread.
5. Time-of-day grid at 10:30/11:30/12:30/13:30/14:30 — the mechanism predicts
   the effect strengthens through the session.

## What this cannot settle

The 2025-2026 window is ~460 sessions against 2,000 in-sample, so a null result
is far more likely to be low power than evidence of absence. Confirmation is
informative; a null is weak. Recorded here so that asymmetry is not rediscovered
as a convenient excuse afterwards.
