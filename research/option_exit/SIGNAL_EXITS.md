# Exits for the sweep signal — the LSMC fitted on the signal's own paths

*2026-10-01. Code: [`lsmc_signal.py`](lsmc_signal.py). Outputs under `data/option_exit/lsmc_signal_*.parquet`.
Post-signal profile: `data/option_exit/post_signal_profile.parquet`.*

**Verdict: an exit policy fitted to this signal's realised paths does not transfer.** Across
1,108 trades and 12 expiry cycles, the LSMC beats holding by +9.0% in-sample in every fold and
loses to holding by −11.1% on the held-out cycle, winning in 4 of 12. A one-parameter
take-profit fails the same test (7 of 12 folds flip, −9.7% vs hold). The reason is in the data,
not the regression: **the signal has no post-entry drift**, and what drift exists changes sign
cycle to cycle.

## 1. What the signal does to the underlying after entry

Signed underlying return after the signal (positive = moved the signal's way), mean by cycle:

| cycle | n | 1 session | 5 sessions | 10 sessions | to expiry | realised ÷ implied vol |
|---|---|---|---|---|---|---|
| 2025-10 | 43 | −0.67% | −0.87% | +3.15% | +0.13% | 0.92 |
| 2025-11 | 69 | +0.45% | −0.08% | +2.18% | +2.09% | 1.01 |
| 2025-12 | 105 | −0.18% | −0.64% | +0.52% | +1.40% | 0.87 |
| 2026-01 | 75 | +0.24% | +0.50% | +0.12% | +0.37% | 0.88 |
| 2026-02 | 118 | −0.10% | −0.76% | +0.73% | +0.04% | 0.91 |
| 2026-03 | 91 | +0.15% | −1.11% | −1.06% | +1.02% | 0.82 |
| 2026-04 | 114 | −0.29% | +0.56% | −2.40% | −3.85% | 0.92 |
| 2026-05 | 99 | +0.70% | +2.53% | +5.49% | +9.57% | 1.05 |
| 2026-06 | 155 | −0.08% | +0.38% | +0.16% | +0.29% | 1.01 |
| 2026-07 | 105 | +0.19% | −1.10% | −1.33% | −1.22% | 0.98 |
| 2026-08 | 69 | +0.35% | +1.59% | −0.35% | +1.21% | 0.82 |
| 2026-09 | 65 | −0.26% | −1.14% | +1.45% | +1.81% | 1.03 |

- Five-session drift across all 1,108 trades: **t = 0.11**. Sign positive in 6 of 12 cycles.
- To expiry, BULL trades see the underlying +4.0% and BEAR trades see it **+2.4%** (against
  them). Both books ride the same market; the signal's direction adds nothing measurable.
- **The one stable fact:** the underlying realises a median **93%** of the entry implied vol,
  below implied on 60% of trades, in every cycle (range 0.82–1.05). The signal buys options that
  are, on median, 7 vol points too expensive for what follows.

## 2. Gate 0 rerun on 12 cycles — one free parameter

Fit the best flat take-profit on eleven cycles, score the twelfth. Fitted level bounces between
50% and 300% depending on which cycle is held out. In-sample gain became an out-of-sample loss
in **7 of 12** folds; mean held-out edge over holding **−9.7%**. The earlier verdict on four
cycles (`research/sweep_events/stopping.md`) stands on twelve.

## 3. The LSMC, leave one cycle out

Backward induction on decision bars remaining; continuation regressed on return since entry
(cubic), vol-scaled time left, drawdown from peak, and an interaction. 2% half-spread on any
early exit. Fitted on eleven cycles, scored on the twelfth:

| held out | n | in-sample vs hold | held-out LSMC | held-out hold | held-out flat +30% | LSMC − hold | LSMC − TP30 |
|---|---|---|---|---|---|---|---|
| 2025-10 | 43 | +9.6% | −17.0% | −35.3% | +4.2% | +18.4% | −21.1% |
| 2025-11 | 69 | +11.2% | +27.1% | +48.1% | +6.8% | −21.0% | +20.3% |
| 2025-12 | 105 | +10.5% | −25.1% | −18.9% | −15.6% | −6.3% | −9.5% |
| 2026-01 | 75 | +8.9% | −6.9% | +4.0% | −1.6% | −10.9% | −5.3% |
| 2026-02 | 118 | +3.2% | −9.4% | −35.1% | −11.0% | +25.7% | +1.6% |
| 2026-03 | 91 | +12.0% | −31.0% | −7.6% | −10.4% | −23.4% | −20.6% |
| 2026-04 | 114 | +9.6% | −24.5% | +27.6% | +18.0% | −52.2% | −42.5% |
| 2026-05 | 99 | +9.3% | +56.6% | +111.7% | +28.1% | −55.0% | +28.6% |
| 2026-06 | 155 | +7.1% | −10.8% | +6.7% | +5.0% | −17.4% | −15.8% |
| 2026-07 | 105 | +10.0% | +4.6% | +12.6% | −6.9% | −7.9% | +11.5% |
| 2026-08 | 69 | +9.9% | −10.8% | −14.3% | +16.9% | +3.5% | −27.7% |
| 2026-09 | 65 | +6.7% | −2.2% | −15.4% | −2.5% | +13.3% | +0.3% |
| **mean** | | **+9.0%** | | | | **−11.1%** | **−6.7%** |

The 20-point gap between the in-sample and held-out columns is the overfit. The fitted rule
itself is incoherent across steps (sells everything with two sessions left; take-profit at
+241% with twelve left), which is what a regression on a drift that keeps flipping produces.

## 4. Train / test split (8 cycles / 4), with ticker-clustered CIs

| arm | mean | win | % of oracle | vs hold | 95% CI |
|---|---|---|---|---|---|
| hold to expiry | +0.9% | 36% | 1% | — | — |
| flat +30%, unfitted | +2.7% | 65% | 3% | +1.8% | [−11.5%, +17.0%] |
| flat TP fitted on train (300%) | −2.0% | 36% | −2% | −2.9% | [−4.8%, −0.9%] |
| LSMC fitted on train | −10.0% | 26% | −12% | −10.9% | [−23.4%, +3.9%] |
| *LSMC fitted on test (upper bound)* | *+20.2%* | *51%* | *24%* | *+19.2%* | *[+4.9%, +33.4%]* |

Oracle (perfect foresight) is +85.4%. On this larger test set the unfitted +30% target no longer
clears zero either; its earlier CI of [+2.1%, +39.5%] was on 134 trades and one summer.

## 5. What this means for "optimise the exits"

1. **There is no path-dependent exit to learn here.** An exit rule earns its keep by reading
   the post-entry drift; this signal has none, and the regression learns the cycle it was shown.
2. **The exit's only job is the vol premium.** Realised ÷ implied of 0.93 is stable. A long
   option that realises less than it was priced for bleeds at a rate you can compute from
   (IV − RV), theta and DTE — that is the model-based machinery in `lsmc_live.py` with
   `sig_p = 0.93 × IV` and `move = 0`, and it says sell early, essentially on the first bounce
   that pays the spread. A flat +30% is the crude version and does about the same.
3. **The 2026-05 cycle is the whole hold-to-expiry case** (+111.7% on 99 trades, memory/AI
   names). Any arm that held through May looks good on the aggregate and nowhere else.
4. **What would change this:** a signal with a measurable post-entry drift (t above 2 at five
   sessions, same sign in most cycles), or real traded option marks in place of the frozen-IV
   Black-Scholes path — the mark error is unmeasured and is the only remaining place a learned
   exit could be hiding.

## Running it

```bash
source .venv/bin/activate
python research/option_exit/lsmc_signal.py      # ~3 min: gate 0, LOO LSMC, train/test, boundary
```
