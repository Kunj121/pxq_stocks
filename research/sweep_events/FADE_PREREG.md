# §2.5 The fade — pre-registration

*Written 2026-10-20, before the test was run. Nothing below was chosen after seeing a result.*

## Hypothesis

Conditional on a badged golden-sweep print, the underlying **reverts** over 1–10 sessions
as a function of how extended it was going in, by more than the same name reverts on a
random session with the same extension.

This is the discretionary book's implicit claim. 76% of the operator's October entries
faded the prior 3-session move (calls after a mean −3.1% three-day move), sourced from
badged prints. The test asks whether that is a signal or a habit.

## Why this is not already settled

`UNDERLYING_DRIFT.md` scored drift **in the print's own direction** and found null
(+0.002σ ± 0.07σ at 5 sessions). That rules out momentum and, being symmetric, rules out
fading *the print*. It does not test reversion of **the stock's prior move**, where the
print is a selector of which name to look at and the extension supplies the direction.
`MA_GRID.md` tested trend alignment, not extension. §2.5 as queued covers only the one
surviving MA cell; this is the general version.

## Population

Badged prints (`isGoldenSweep`), buy-side aggressor (ASK / ABOVE_ASK), directional
(|delta| 0.30–0.70), not a fund, premium ≥ $1M, from `data/badge_flow/`
(2024-12-02 .. 2026-10-07). One row per print.

## Signal

Direction is **against the prior move**, not the print:

    dirn = -sign(r3)        r3 = log(close[s0-1] / close[s0-4])

Extension measured as of s0−1: `r3`, and `z20 = (close - mean20) / sd20`.
Primary cut: **|z20| > 1** (stretched). Secondary: all prints, and |z20| ≤ 1.

## Outcome

Per the standing protocol, scored in the underlying first, in sigma units, market-adjusted:

    favx_h = dirn x (r_h - beta x r_spy_h) / (resid_sd x sqrt(h))

for h in 1, 2, 5, 10 sessions. beta and resid_sd from 120 sessions to s0−1; sigma from 20.
Clipped at ±5σ. Split-adjusted closes.

## Placebo

Five random sessions per print in the **same ticker**, each with its **own** `dirn`
recomputed from that session's own prior 3-day move and its own extension filter.
(A placebo that inherits the signal day's direction tests nothing.) The reported
statistic is `favx_h − placebo`.

## Inference

Bootstrap clustered by **ticker-week**, 2,000 resamples, 95% CI. Sample split into halves
by date.

## Pass condition — fixed in advance

**Positive `favx_h − placebo`** (reversion pays, after market adjustment, beyond the same
name's own base rate) at h = 5 **and**:

1. clustered 95% CI clear of zero in the **full sample**, and
2. the point estimate the **same sign in both halves**, and
3. the effect **not driven by one name** — holds with the top-3 tickers by print count
   dropped (`EDGE_TESTS.md` §2 trap: the long book's P&L was one name).

Any of the three failing = **fail**. A result that passes only on the all-prints cut but
not on |z20| > 1 is a fail, since the stated mechanism is extension.

## What a pass would and would not license

A pass licenses *one* thing: that extension-conditional reversion after a badged print is
real in the underlying. It does **not** license buying options to express it. Per
`straddle_reversal.md` §4 the reversion magnitude is 2–3 bp/day against a 5–10% round-trip
spread, and per `WHAT_TO_TRADE.md` the badged population is where premium is dearest
(straddle buyer −37.6%, t −4.5). The expression, on a pass, is the short defined-risk
spread scored under §2.1, not a long call.
