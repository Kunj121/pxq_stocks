# The sideways 4/4 vol gap — pre-registration

*Written 2026-11-04, before any out-of-sample print was collected. Nothing below was chosen
after seeing an out-of-sample result. Discovery is `VOL_TECH_CUT.md`; this file freezes the
claim, the test, and the decision rule.*

**Status: OPEN. Accrual begins 2026-11-05.**

## Hypothesis

On a badged golden-sweep print, when SPY's Van Tharp market type is **sideways** at the prior
close, prints whose four desk technical checks **all** pass in the trade's direction give up a
**smaller** volatility premium than prints whose checks do not all pass.

Direction is predicted: the gap is **positive**.

    gap = mean( rv_vs_iv5 | 4/4 ) − mean( rv_vs_iv5 | not 4/4 ),   both inside a sideways tape
    rv_vs_iv5 = log( realised daily vol over the 5 sessions after the print / (IV paid / √252) )

Discovery value: **+0.127 [+0.026, +0.226], clustered t +2.44**, on 222 vs 553 prints over 429
ticker-weeks, 2024-12-02 → 2026-10-30.

## Why this needs an out-of-sample test rather than another cut

Three things in the discovery run argue against it, and are the reason this is pre-registered
rather than traded:

1. **The shape is wrong for a mechanism.** Inside a sideways tape the premium by checks passed
   runs 1/4 −0.197, 2/4 −0.294, 3/4 **−0.363**, 4/4 **−0.157**. A priced effect would grade from
   1/4 to 4/4. This does not: 3/4 is the richest cell and 1/4 is nearly as poor as 4/4. The
   binary split lands where the gap happens to be widest.
2. **It is one cell of ~15 contrasts** reported across `TECH_REGIME_CUT.md` and
   `VOL_TECH_CUT.md`, where 0.75 are expected to clear at 5% by chance.
3. **It weakens to t +1.45** once the top five names come out (NVDA 98, MU 91, TSLA 71, AMD 51,
   CVNA 33 of 775 sideways prints).

It survives dropping MU (t +2.27) and holds sign in both halves, which is more than most cuts in
this repo manage. That is why it is worth the wait, and no more than the wait.

## Population — fixed

Identical to discovery, no parameter re-chosen:

| | |
|---|---|
| source | `data/badge_flow/<session>.parquet`, the vendor `isGoldenSweep` badge |
| screen | `build.SCREEN` — premium ≥ $1M, DTE 0–60, delta 0.30–0.70, OI ≥ 2, ex-SNDK |
| side | buy-side aggressor only (`ASK`, `ABOVE_ASK`) |
| exclusions | ETFs, index products |
| regime gate | SPY `direction_3 == "sideways"` from `tharp.classify` **at the prior close** |
| technicals | `build.tech_checks` on the prior close; `4/4` means `passed == 4 and n_checks == 4` |
| entry IV | `impliedVolatility` on the print, **divided by 100** (the field is a percent), kept only in 5%–500% |

**Accrual window: sessions from 2026-11-05 inclusive.** Discovery ended 2026-10-30; the sessions
2026-10-31 → 2026-11-04 are discarded as a buffer rather than claimed as out-of-sample, because
the live desk was displaying them while this was being written.

## Outcome — fixed

`rv_vs_iv5` as defined above, from split-adjusted daily closes, the five sessions **strictly
after** the print's session. A print is scored once its fifth forward session settles and is
never rescored. Prints with no complete forward window at the stopping date are excluded.

## Inference — fixed

Bootstrap clustered by **ticker-week**, 4,000 resamples. The gap carries its **own** clustered
interval, resampling ticker-weeks once and reading both arms off the same draw — never read off
two overlapping intervals.

Primary test is **one-sided** at α = 0.05, because the direction is predicted.

## Stopping rule — fixed

Stop at whichever comes first:

- **775 scored sideways prints** (the discovery sample size), or
- **2028-11-05** (24 months).

At the observed effect that is 79% power one-sided. The accrual arithmetic, stated so the horizon
is not a surprise later: 4.4 qualifying prints per sideways session, sideways is 37% of sessions,
so **~1.6 prints per calendar session (~34/month)** — 775 prints is **~1.9 years**.

| sample | sideways prints | elapsed | power at +0.127 | power at +0.063 |
|---|---|---|---|---|
| ×0.5 | 387 | ~1.0 yr | 53% | — |
| ×1.0 | 775 | ~1.9 yr | **79%** | 34% |
| ×1.5 | 1162 | ~2.9 yr | 91% | — |

**If the true effect is half the observed** — the base case after selection — even the full
sample has 34% power, and 79% would need ~7.7 years. This test can confirm a large effect. It
cannot rule out a small one, and a null at the stopping date must not be read as "the effect is
zero".

## Interim looks — fixed

The ledger updates daily and may be read at any time. **No interim result may stop the test for
success**, and no parameter above may be changed on the basis of one. The only early stop is
**futility**: if at ≥ 400 scored prints the point estimate is **negative**, the claim is
abandoned and the file closed as a fail.

## Pass condition — fixed in advance

All four, at the stopping date:

1. gap **positive** at h = 5, with the one-sided clustered 95% bound clear of zero;
2. the point estimate the **same sign in both halves** of the out-of-sample window;
3. it holds with the **top-3 tickers by print count dropped** (`EDGE_TESTS.md` §2 trap);
4. the **bull-tape control stays null** — the same gap computed on `direction_3 == "bull"` prints
   must not also clear zero in the same direction. If it does, whatever is being measured is not
   regime-conditional and the claim fails regardless of 1–3.

Any one failing = **fail**. Recorded here either way.

## Amendment, 2026-11-04 — made before accrual opened

Asked what preprocessing had been applied, I audited the pipeline and found two choices I had
made silently. Both are recorded here **before a single out-of-sample print exists** (accrual
opens 2026-11-05), which is the only point at which a pre-registration may still be changed.

**The discovery effect does not survive either check.**

| sideways gap under | gap | 95% CI | t |
|---|---|---|---|
| as run — the primary analysis | **+0.127** | [+0.026, +0.226] | +2.44 |
| ex earnings inside the 5-session window | +0.132 | [+0.028, +0.242] | +2.37 |
| winsorised at the 1st/99th percentile | +0.095 | [+0.001, +0.186] | +2.05 |
| trimmed to \|rv_vs_iv5\| ≤ 1.5 | **+0.068** | [−0.019, +0.149] | +1.59 |
| one print per ticker-week | **+0.105** | [−0.002, +0.213] | +1.94 |

So part of the gap is carried by tail observations, and part by repeated prints inside the same
ticker-week — ticker-week clustering widens the interval for those but does not remove their
pull on the point estimate. Earnings are *not* the explanation: they fall in the window for 8% of
both arms and dropping them changes nothing.

**The primary analysis stays as run** — no trimming, every qualifying print — because changing it
now would be choosing the estimator after seeing which version is strongest. Instead, both are
added as **pre-specified diagnostics**, reported at every look:

- the gap with `|rv_vs_iv5| ≤ 1.5`, and
- the gap on one print per ticker-week (earliest print kept).

These are **not** pass conditions, since requiring them would demand the out-of-sample run be
stronger than the discovery. They are the honesty check: a pass on the primary while both of
these sit on zero is a **weak pass**, and must be reported as one rather than as a result.

*(The directional side was re-checked the same way and is unmoved: the headline cell is −0.133
[−0.307, +0.041] as run, −0.134 clipped at ±5σ, −0.090 one-per-cluster. It was null and stays
null, so nothing there changes.)*

## Diagnostic — recorded, not a gate

The by-checks-passed gradient inside the sideways tape is logged at every look. It is the main
reason for doubt, so it is reported, but it is **not** a pass condition: making it one after
seeing it inverted in discovery would be choosing the test to fit the data.

## What a pass would license

That 4/4 technical confirmation marks prints where the vol premium is thinner, in a sideways
tape. It licenses **removing** those prints from a premium-selling screen. It does **not**
license a new entry signal, and it does not license buying anything.

The economics still have to clear separately: 0.127 log on a 0.60 IV is ~8% of the vol paid
against a 5–10% round trip (`ACCOUNT_SIZING.md`), so even a pass leaves the structure question
open. A pass is permission to design the trade, not to put it on.

## Ledger

`out/desk/vol_oos.parquet`, append-only, written by `vol_oos.py` (daily, after the close).
Each row records the print, its point-in-time regime and technical state, and — once the fifth
forward session settles — its outcome. `VOL_OOS.md` is the running report.
