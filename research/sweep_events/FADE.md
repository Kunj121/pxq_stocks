# §2.5 The fade — result

*Run 2026-10-20. Pre-registration: [`FADE_PREREG.md`](FADE_PREREG.md), written before the test.
Engine: [`fade.py`](fade.py). Report: `out/sweep_events/fade.txt`. Rows:
`data/sweep_events/fade.parquet`.*

## Verdict: **FAIL** on the pre-registered condition

The bar was: positive `favx − placebo` at h = 5, with (1) a clustered 95% CI clear of zero in the
full sample, (2) the same sign in both halves, (3) surviving the drop of the top-3 names.

| criterion | result | |
|---|---|---|
| (1) full sample, h = 5 | +0.099σ, CI **[−0.020, +0.221]** | **fails** — CI spans zero |
| (2) both halves same sign | +0.120 / +0.077 | passes |
| (3) ex-top-3 (MU, AMD, TSLA) | +0.154σ, CI [+0.055, +0.280] | passes |

Two of three. The pre-registered statistic is the one that failed, so the result is a fail.

## It fails upward, and the conditioning variable works

Every one of the eight stretched-cut rows is positive, and the extension filter separates cleanly:

| cut (h = 5, vs placebo) | n | mean | 95% CI |
|---|---:|---:|---|
| **stretched, \|z20\| > 1** | 4,066 | **+0.099σ** | [−0.020, +0.221] |
| all prints | 6,656 | +0.042σ | [−0.040, +0.130] |
| not stretched, \|z20\| ≤ 1 | 2,590 | **−0.047σ** | [−0.124, +0.031] |

Reversion appears only where the hypothesis said it would — in names that were actually extended
(median |z20| 1.68, median prior 3-session move 6.2%). In names that were not, it is absent or
mildly negative. That is the mechanism behaving as specified, at a magnitude the sample cannot
separate from zero.

Two further notes, both post-hoc and neither pre-registered:

- h = 10 vs placebo is +0.109σ with CI [+0.010, +0.231]. Four horizons were scored; one clearing
  at the last one is what multiplicity produces. Not a finding.
- The top-3 names *dilute* the effect rather than carrying it — the reverse of the `EDGE_TESTS.md`
  §2 trap. Worth knowing, not worth trading.

**Design note.** Formation uses closes through s0−1; entry is the s0 close. The one-session gap
means no price is shared between signal and entry, so the skip-1 control that removed three
quarters of the apparent reversal in [`../straddle_reversal/straddle_reversal.md`](../straddle_reversal/straddle_reversal.md)
is built in here. This is not bid-ask bounce.

## Why it does not become a trade

Translate +0.099σ at h = 5 into money. Median daily sigma on these names is 3.22%, so a
5-session sigma is 7.2%:

| | |
|---|---|
| Effect on the underlying, 5 sessions | **+0.71%** |
| Stock round-trip cost | ~2–5 bp |
| Same move through a 0.30–0.50 delta option (10–12× leverage) | +7% to +8.5% **gross, before theta** |
| Option round-trip spread (`ACCOUNT_SIZING.md` §8) | **5–10% of premium** |

In the underlying the effect clears its costs by a wide margin and is simply too small to matter
at this account size. In options it is a coin flip against the spread *before* five sessions of
theta, which on a short-dated contract is the larger of the two costs. That is the arithmetic
behind the discretionary book: the instinct selects a real effect, and the vehicle consumes it.

The effect is also one tenth the size of the premium the seller is paid on this same population
(straddle buyer −37.6% on badged prints, t −4.5, `EDGE_TESTS.md` §4). The fade and the vol
premium point the same way; only one of them is big enough to pay for its own execution.

## Status

§2.5 moves to **settled — no**, as a tradable directional signal. The extension conditioning is
retained as a **screen** for §2.1: a badged print in a name at |z20| > 1 is where the short
defined-risk spread has both effects behind it. That use needs no significance of its own, since
it only orders a queue.
