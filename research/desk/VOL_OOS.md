# Sideways 4/4 vol gap — out-of-sample log

*Spec frozen in `VOL_PREREG.md` 2026-11-04. Discovery in `VOL_TECH_CUT.md`.*
*Ledger `out/desk/vol_oos.parquet` (append-only) · runner `vol_oos.py` · latest
`out/desk/vol_oos_report.txt`.*

| | |
|---|---|
| status | **OPEN** — accrual begins 2026-11-05 |
| claim | inside a sideways Tharp tape, 4/4 technical confirmation marks a **thinner** vol premium |
| statistic | `gap = mean(rv_vs_iv5 \| 4/4) − mean(rv_vs_iv5 \| not 4/4)`, predicted **positive** |
| discovery | **+0.127 [+0.026, +0.226], t +2.44**, 222 vs 553 prints, 429 ticker-weeks |
| stop at | 775 scored prints **or** 2028-11-05 |
| futility | abandon if the estimate is negative at ≥ 400 scored prints |

## Expected horizon, stated up front

~1.6 qualifying prints per calendar session (4.4 per sideways session; sideways is 37% of
sessions), so **775 prints is about 1.9 years** and gives 79% power one-sided at the discovery
effect. If the true effect is **half** the observed — the base case after selection — the full
sample has **34%** power. This test can confirm a large effect; it cannot rule out a small one.

## Running record

| look | date | scored | pending | gap | 95% CI | t | note |
|---|---|---|---|---|---|---|---|
| 0 | 2026-11-04 | 0 | 0 | — | — | — | ledger initialised, accrual not yet open |

Append one row per monthly look. **No interim result may stop this test for success**
(`VOL_PREREG.md`, Interim looks). Update by running:

    python research/desk/vol_oos.py            # daily; the launchd job does this
    python research/desk/vol_oos.py --report   # read-only

## Verification done before accrual opened

The runner was dry-run against 2026-09-01 → 2026-10-30 and reproduces the discovery cells
exactly: **0 prints missing**, `four` agrees on 71/71 overlapping ids, `entry_iv` and
`rv_vs_iv5` identical to the discovery parquet (max abs diff 0.0). The only prints the runner
holds that discovery lacks are the last four sessions, which had no complete forward window at
the discovery cutoff — those are logged as pending and scored when their fifth session settles.

One gate had to be aligned to get there: `load_bars` returns a **shorter** history for a
recently-listed name when asked from a later start date (SPCX 98 bars from `DAILY_START` against
309 from `THARP_START`), which silently dropped SPCX and LIFE. The runner now loads from
`THARP_START` with the discovery's `len(bars) >= 260`, so the populations match by construction.
