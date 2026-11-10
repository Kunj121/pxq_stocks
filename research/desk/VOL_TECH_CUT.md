# The vol side: does 4/4 technical confirmation sharpen the premium?

*Run 2026-11-04. `vol_tech_cut.py`; full report `out/desk/vol_tech_cut.txt`, cells
`out/desk/vol_tech_cut.parquet`. The directional version of this filter is `TECH_REGIME_CUT.md`.*

**Verdict: it does the opposite, and that is the one thing here worth keeping.** The premium is on
this population — realised vol came in **0.21 log below the IV paid** (t −12.8, RV beat IV on only
36% of prints). Inside a *sideways* tape it is richer still, −0.284. But **4/4 technical
confirmation destroys it**: sideways prints with all four checks passing run −0.157 against
−0.284 for the rest, a gap of **+0.127 [+0.026, +0.226], clustered t +2.44**, and the interaction
survives every control (`four × sideways` **+0.135, t +2.50**). In a bull tape the same gap is
nothing (−0.015, t −0.46).

So the filter asked about is **wrong in sign on the vol side too**: it selects away from the
premium. The names where the seller gets paid are the ones that look technically *messy*.

| | |
|---|---|
| population | buy-side golden-badge prints, `build.SCREEN`, non-ETF, non-index |
| n | **2,923** prints · 224 names · 1,395 ticker-weeks · 2024-12-02 → 2026-10-30 |
| outcome | `rv_vs_iv5 = log( realised daily vol over the 5 sessions after the print / (IV paid / √252) )`; **negative = the premium seller won** |
| entry IV | `impliedVolatility` on the print — the vol actually paid. **It arrives as a percent** (`sweep_alerts.py:612`); prints outside 5%–500% are dropped (24 of 2,947) |
| technicals, market type | read point-in-time off the prior close from `out/desk/tech_regime_cut.parquet` |
| inference | ticker-week clustered bootstrap, 4,000 draws; every gap gets its own interval |

## 1. The baseline reproduces, on a different estimator

`sweep_events/REGIME_CUT.md` §C built this from 15-minute bars on the ISO population. This is
daily closes on the badge population. It lands in the same place:

| cell | n | clusters | mean | 95% CI | RV beat IV |
|---|---|---|---|---|---|
| all prints | 2923 | 1395 | **−0.210** | [−0.243, −0.179] | 36% |
| Tharp bull | 2109 | 982 | −0.200 | [−0.234, −0.165] | 36% |
| Tharp sideways | 775 | 429 | **−0.248** | [−0.314, −0.185] | 34% |
| Tharp bear | 39 | 29 | −0.049 | [−0.242, +0.125] | 51% |
| quiet | 1736 | 898 | −0.197 | [−0.241, −0.156] | 39% |
| volatile | 1187 | 511 | −0.230 | [−0.276, −0.185] | 31% |

sideways − bull: **−0.048 [−0.119, +0.022], t −1.34**. `REGIME_CUT.md` §C's golden-badge-only
figure was **−0.048 [−0.116, +0.020], t −1.34** — the same number to three decimals, from a
different vol estimator on a two-year window instead of eleven months. The *whole-feed* figure
there was t −3.6; on badge flow alone it spans zero in both studies. The premium itself is not in
doubt (t −12.8 overall); the regime *tilt* is a lead, not a result, exactly as that file said.

## 2. 4/4 confirmation, on its own: nothing

| checks passed | n | clusters | mean | 95% CI |
|---|---|---|---|---|
| 1/4 | 682 | 353 | −0.178 | [−0.242, −0.118] |
| 2/4 | 741 | 471 | −0.210 | [−0.269, −0.154] |
| 3/4 | 752 | 422 | −0.256 | [−0.328, −0.189] |
| 4/4 | 748 | 460 | −0.194 | [−0.238, −0.149] |

4/4 − not 4/4: **+0.022 [−0.030, +0.077], t +0.80.** No monotonicity, no effect. Unlike the
directional side, there is not even an ordering here.

## 3. The conjunction — and the one effect that clears

| cell | n | clusters | mean | 95% CI |
|---|---|---|---|---|
| bull · 4/4 | 520 | 302 | −0.211 | [−0.263, −0.157] |
| bull · not 4/4 | 1589 | 797 | −0.196 | [−0.237, −0.154] |
| **sideways · 4/4** | **222** | **161** | **−0.157** | [−0.234, −0.083] |
| **sideways · not 4/4** | **553** | **313** | **−0.284** | [−0.364, −0.209] |
| bear · either | 39 | 29 | — | 6 prints at 4/4 |

| contrast | gap | 95% CI | t |
|---|---|---|---|
| **sideways: 4/4 − not 4/4** | **+0.127** | [+0.026, +0.226] | **+2.44** |
| bull: 4/4 − not 4/4 | −0.015 | [−0.077, +0.048] | −0.46 |
| 4/4: sideways − bull | +0.054 | [−0.040, +0.146] | +1.12 |

**It is not composition.** OLS of `rv_vs_iv5`, ticker-clustered t:

| spec | `four` | `sideways` | `four × sideways` |
|---|---|---|---|
| interaction alone | −0.017 [−0.56] | −0.091 [−2.28] | **+0.143 [+2.55]** |
| + volatile, iv_ratio, log σ | −0.019 [−0.64] | −0.073 [−1.91] | **+0.135 [+2.50]** |

`four` on its own is zero in every spec (+0.020 to +0.026, t ≤ 1.04). The effect is entirely the
interaction. (`iv_ratio` is `log_iv − log_sig − log√252` exactly, so it replaces `log_iv` rather
than joining it; the earlier run's nan t-statistics were that collinearity.)

**Robustness of the one surviving gap:**

| | gap | 95% CI | t | n |
|---|---|---|---|---|
| all sideways | +0.127 | [+0.026, +0.226] | +2.44 | 222 vs 553 |
| ex-MU | +0.131 | [+0.019, +0.247] | +2.27 | 202 vs 482 |
| ex top-5 names | +0.106 | [−0.032, +0.253] | +1.45 | 123 vs 308 |
| first half (≤2025-07-10) | +0.075 | [−0.086, +0.227] | +0.93 | 76 vs 135 |
| second half | +0.149 | [+0.024, +0.279] | +2.29 | 146 vs 418 |

It survives dropping MU — which is more than most things in this repo manage — and holds its
**sign in both halves**. It weakens to t +1.45 without the top five names (NVDA 98, MU 91, TSLA
71, AMD 51, CVNA 33 of the 775 sideways prints), and it is one cell out of ~15 contrasts reported
here, where 0.75 are expected to clear at 5% by chance. **Lead, not a result.**

## 4. Direction agreement does nothing here either

| cell | n | mean | 95% CI |
|---|---|---|---|
| type agrees | 1117 | −0.190 | [−0.234, −0.147] |
| type does not agree | 1806 | −0.223 | [−0.263, −0.186] |
| 4/4 AND agrees | 451 | −0.205 | [−0.264, −0.145] |

agrees − does not: +0.032 [−0.019, +0.085], t +1.23. "4/4 + agrees" against everything else:
+0.006 [−0.057, +0.072], t +0.18. The direction half of the original ask is null on the vol side
as it was on the directional side.

## 5. The mechanism, from the medians

| cell | n | entry IV | realised (ann.) | iv_ratio |
|---|---|---|---|---|
| all | 2923 | 0.644 | 0.521 | +0.070 |
| sideways | 775 | 0.603 | 0.478 | +0.082 |
| sideways · 4/4 | 222 | **0.566** | 0.476 | **+0.023** |
| bull | 2109 | 0.654 | 0.538 | +0.064 |

In a sideways tape a 4/4 name is **not** quieter — realised is 0.476 against 0.478 for the rest —
but the IV paid on it is **lower** (0.566 vs 0.603) and `iv_ratio` collapses from +0.082 to
+0.023. The market already knows the clean-looking name in a flat tape is the one that will move,
and prices it there. The seller's edge is in the messy names *because* their IV carries the
premium.

## What to do with it

Nothing yet, and nothing resembling the original filter. If anything is tradeable here it is the
**inverse**: when selling premium in a sideways tape, prefer prints whose technicals are *not*
aligned. That is a pre-registrable claim with a stated effect size (+0.127 log, t +2.44, halving
to t +1.45 ex-concentration) and it needs an out-of-sample window before it is anything else.

The costs still have to be cleared. `ACCOUNT_SIZING.md` puts the round trip at 5–10% of premium,
and a 0.13 log edge on a 0.60 IV is roughly 8% of the vol paid — the same order as the spread. A
short-premium structure wide enough to earn it is the open design question, not a bigger table.
