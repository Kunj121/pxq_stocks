# Does dealer gamma at the print change the sweep's edge?

*One pre-registered test over the 832 matched placebo pairs of `edge_tests.js`, plus
exploratory splits. Reproduce with `python research/sweep_events/gamma_regime.py` (one
Quant Data call per trigger, cached under `data/gamma_snapshots/`, ~13 min cold) then
`node research/sweep_events/gamma_placebo.js`. Full output: `out/sweep_events/gamma_placebo.txt`.
Run 2026-10-01.*

**Verdict: rejected.** The claim was that sweeps printed while dealers are short gamma run
further, because hedging amplifies the move. The bottom tercile of flow-signed net gamma
beats its placebos by *less* than the top tercile, not more, and once the paired difference
is clustered by ticker the interval spans zero. The exploratory finding that survived the
first pass — option-heavy names fade, option-light names run — is MU. Nothing here changes
the EDGE_TESTS verdict, and the gamma regime should not be added as a gate.

---

## 1. The design

**Regime.** For each simulable trigger, `qd_get_exposure_by_strike` snapshotted at the
trigger minute (`snapshotTime`, never the session close: the close snapshot inflates the
expiring row because each cell's greek is its last trade's). Net gamma in dollars of delta
per 1% move, two ways:

- *vendor sign* — calls positive, puts negative. "Dealers long calls, short puts" is the
  feed's fixed assumption, not an observation.
- *flow sign* — either leg flipped when the trailing 20 sessions of opening prints in
  `data/sweep_flow/` show customers net buying it (ask-side size over bid-side). The cache
  holds prints >= $100k, so this is institutional flow, not retail. It disagrees with the
  vendor on **69%** of triggers (calls flipped on 44%, puts on 44%).

Normalised by trailing daily sigma / dollar ADV from `bars_15min_raw.parquet`, both windows
ending the session before the trigger: the share of a typical day's volume dealers would
have to trade on a typical day's move. 1,107 of 1,108 triggers returned a profile; 1,054
have the normaliser; 832 are in the paired set (the same pairs, same seed, as `edge_tests`).

**Outcome.** The vol-adjusted paired difference — the trade's return minus the mean of 40
random-date entries of the identical contract shape, priced at the signal IV scaled to the
control date's realised vol. Same as EDGE_TESTS §1.

**Pre-registered claim, one:** bottom tercile of flow-signed normalised net gamma beats top.

## 2. The pre-registered test

| flow-signed net gamma tercile | n | names | MU share | raw | vs placebo | t |
|---|---|---|---|---|---|---|
| bottom (dealers short) | 277 | 34 | 8% | −0.7% | **−12.0%** | −1.13 |
| middle | 277 | 45 | 14% | +6.8% | +19.4% | 1.82 |
| top (dealers long) | 278 | 33 | 18% | +18.2% | **+27.3%** | 2.13 |

| bottom − top | estimate | 95% CI |
|---|---|---|
| unclustered | −39.3% (t −2.36) | [−71.9%, −6.7%] |
| clustered by ticker | | [−88.1%, +12.8%] |
| clustered by ticker × week | | [−86.5%, +5.4%] |
| by ticker, ex-MU | | [−65.9%, +0.8%] |

Wrong sign, and not robust. Two things say the sign convention is what moved, not gamma:

- With the **vendor sign** the same split gives bottom − top = **+25.5%** (t 1.74). Flip the
  convention, flip the answer.
- Split on the **flow sign alone**, ignoring gamma magnitude: customers net sold both legs
  over 20 days → +24.7% (t 1.72); net bought both → −1.8%. The tercile result is mostly this
  trailing-positioning variable wearing a gamma label.

The direction baseline dominates everything: over the paired set BULL beats its placebos by
+40.0% (t 3.68) and BEAR loses −19.6% (t −2.89), a +59.6% gap (t 4.65). The sample is one
rising tape, and any split that tilts BULL or tilts MU "works".

## 3. Exploratory: magnitude, not sign

Within a fixed flow sign, *bigger* gamma was worse in both groups (sold-both: big |gamma|
−22.5% vs small +72.3%, t −3.37 on the gap). So the sign-free version:

| gross gamma × σ / $ADV | n | MU share | vs placebo | t |
|---|---|---|---|---|
| light tercile | 277 | **25%** | +43.2% | 3.16 |
| heavy tercile | 278 | 2% | −20.5% | −2.09 |

| light − heavy | estimate | 95% CI |
|---|---|---|
| unclustered | +63.7% (t 3.78) | [+30.7%, +96.7%] |
| clustered by ticker | | [−2.0%, +122.5%] |
| **ex-MU** | **+24.9% (t 1.59)** | [−5.8%, +55.7%] |
| ex-MU, clustered by ticker | | [−13.3%, +72.1%] |
| gross / $ADV without σ, ex-MU | +9.6% (t 0.58) | [−22.6%, +41.8%] |

MU is a quarter of the light tercile and none of the heavy one; remove it and the effect is
noise. The light tercile is also where BULL sweeps ran (+111.6%, t 5.07) and BEAR sweeps
lost (−37.5%, t −3.38): light-gamma names trended with the tape in both directions, which
is a tape fact, not a gamma fact.

One residual worth a forward look only: heavy-gamma names' sweeps trail their placebos by
−17.8% (t −1.82) *ex-MU*, in both directions. That is the pinning signature — option-heavy
names do not run — but it is one-and-a-half sigma on an exploratory cut.

## 4. What to carry forward

- The gamma regime is **not** a gate for the sweep strategy. Do not add it.
- The vendor's sign is a default that disagrees with observed opening flow on seven
  triggers in ten. Any gamma number taken from the feed should carry the flow sign or be
  reported as gross.
- `data/sweep_gamma_regime.parquet` keeps the per-trigger profile summary (both signs,
  local and directional slices, flip level, normalisers) for the pin and realised-vol
  tests, which do not depend on this result.
