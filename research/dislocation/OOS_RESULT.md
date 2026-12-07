# Result — intraday reversal, 2025-2026 out-of-sample

*Run 2026-10-21 against [`PREREG_INTRADAY.md`](PREREG_INTRADAY.md), which was written
and committed to disk before any 2024-2026 minute bar was pulled. That file is left
untouched. Engine: [`oos_intraday.py`](oos_intraday.py). Report:
`out/dislocation/oos_intraday.txt`.*

Data: 50 S&P 500 ex-Financials names in the top 50 by market cap, 1-minute bars,
2024-06 burn-in, **451 scored sessions** from 2025-01-02 to 2026-10-20. All 50
symbols fetched clean, no failures.

## Verdict: REFUTED by the pre-registered rule

| cell | n | dates | mean % | se | t | hit | hit t |
|---|---:|---:|---:|---:|---:|---:|---:|
| **PRIMARY** `z ≤ −2`, 14:30 signal, 14:35 entry | 780 | 301 | **−0.007** | 0.041 | **−0.17** | 50.5% | 0.21 |
| same, 14:30 entry | 780 | 301 | −0.011 | 0.042 | −0.27 | 49.4% | −0.27 |
| `z ≤ −3`, 14:35 entry | 190 | 118 | −0.011 | 0.085 | −0.13 | 50.2% | 0.05 |

The rule said: *REFUTED — mean ≤ 0.* The mean is −0.007, so the rule fires. The
hypothesis is retired and the pre-registration is honoured.

But the rule deserves criticism and it is mine to make, because I wrote it:
**−0.007 is zero, not negative.** A bright line at exactly zero turns "no effect
detected" into "refuted" on the sign of a number three standard errors inside
noise. The defensible statement is *failure to replicate*, not *reversal*.

## I got the power calculation wrong

| | predicted in the prereg | realised |
|---|---:|---:|
| events | ~540 | 780 |
| **event-dates** | **~460** | **301** |
| se | ~0.025 | **0.041** |
| smallest detectable at \|t\| = 2 | 0.049 | **0.082** |

Two errors compounded. I sized the test on event *count* and then applied a
date-clustered estimator, but the standard error scales with **dates**, and
events cluster at 2.59 per event-date — selloffs hit many mega caps on the same
afternoon, which is the entire reason the estimator clusters in the first place.
Per-date variance was also higher in 2025-2026 than in-sample (0.028 expected
from scaling alone, 0.041 realised).

The consequence is serious: **the realised MDE of 0.082 exceeds the in-sample
effect of +0.066, so this test could not have confirmed the hypothesis at
\|t\| = 2 even had it persisted exactly.** The pre-registration was supposed to
rule that out in advance and it failed to.

Which means the statistics are genuinely inconclusive, and say so:

- out-of-sample 95% CI is **[−0.087, +0.073]**, which **contains** the in-sample
  +0.066.
- in-sample vs out-of-sample differ by 0.073, **1.66 se, p = 0.10** — not a
  significant decay.

## What does count against the hypothesis

The primary cell is weak evidence. The **mechanism signature** is not, and it was
pre-committed as robustness test #5 precisely because it is a prediction the
point estimate cannot fake. The economic story was liquidity provision into the
closing auction, which requires the effect to strengthen through the session. It
did, in-sample. It does not, out-of-sample:

| signal time | in-sample t | out-of-sample t |
|---|---:|---:|
| 10:30 | 0.70 | 1.00 |
| 11:30 | 0.94 | −0.33 |
| 12:30 | 0.90 | 0.01 |
| 13:30 | **2.40** | −1.31 |
| 14:30 | **3.63** | −0.17 |

The monotone build is simply gone, and the two strongest in-sample cells are the
two weakest out of sample. Pre-committed test #1 also fails: the halves carry
opposite signs (−0.070, hit 43.9% / +0.061, hit 57.6%). The placebo is flat as
expected (−0.009, t −1.75), so the universe itself had a mild negative own-name
drift into the close over this window, against which the event cells are ~+0.002.

That pattern — point estimate at zero, mechanism signature absent, halves
disagreeing — is a failure to replicate on three independent counts, and it does
not depend on the power problem.

## The trading conclusion is robust even though the statistics are not

The two readings bracket the same decision. If the true effect is zero there is
nothing. If it persisted at the in-sample +0.066 — which this test cannot
exclude — then net of a 4bp round trip it is **+0.026% per event on roughly 65
events a year in a 50-name universe**. That is immaterial at any position size
this account would use, which is what `SINGLE_SESSION.md` already said before the
data arrived.

**Status: closed.** Not because the evidence is decisive — it is not — but
because the upper bound of the effect is too small to be worth another test. The
honest epitaph is "unresolved and not worth resolving", not "disproved".

## What I would do differently

1. **Size a clustered test on clusters.** The se scales with the number of
   independent dates, never with row count. This is the second time in this
   module that confusing the two has mattered; `README.md`'s universe-narrowing
   section is the first.
2. **Pre-register a decision rule with a dead band.** "Refuted if mean ≤ 0" is
   wrong when the MDE is an order of magnitude larger than the effect. The rule
   should have been "refuted if the CI excludes the in-sample estimate",
   which this data would have returned as inconclusive.
3. **Check realisable power against the pre-registered power before scoring.**
   The event-date count was knowable the moment the panel was built and before
   any outcome was looked at. I did not look.
