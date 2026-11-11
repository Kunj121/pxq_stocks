# A two-state, variance-only HMM on daily returns

*2026-11-10 / 11. Code: `hmm_core.py` (the model), `hmm_spy.py <TICKER>` (fit, walk-forward,
scoring), `hmm_compare.py` (regime agreement with SPY), `hmm_earnings.py` (stress sessions
against SEC 8-K earnings dates). Reports in `out/regime_detection/hmm_*.txt`.*

## The model

Two hidden states, Gaussian emissions on daily log returns with the **means pinned at zero**, so
the states can differ only in variance. Baum-Welch, best of twelve restarts, states ordered by
variance. The zero mean is deliberate: every directional cut on this desk has come back null,
and a free mean hands EM a negative-drift "stress" state that invites a trade the data does not
support. With zero means the HMM is forced to be a volatility descriptor with a sticky prior.

Three things are reported per ticker: the full-sample fit (in-sample), a walk-forward filtered
P(stress) refit every 21 sessions from 2018 (causal), and whether that filtered state carries
anything out of sample — next-session Parkinson vol by bucket, the mixture variance as a
one-day log-variance forecast against 22-day realised and RiskMetrics EWMA (Diebold-Mariano,
level-calibrated on the first OOS year), and the next-day mean return by state.

## Results

| | calm vol | stress vol | stress share | stress run | kappa vs SPY | DM vs rv22 | DM vs EWMA |
|---|---|---|---|---|---|---|---|
| SPY | 9.9% | 28.6% | 29% | 24 d | | +2.8 | +3.8 |
| QQQ | 13.8% | 33.8% | 33% | 34 d | 0.82 | +3.8 | +5.2 |
| XLK | 15.0% | 37.3% | 34% | 30 d | 0.74 | +4.5 | +5.8 |
| XLE | 20.6% | 54.9% | 16% | 25 d | 0.46 | +3.4 | +4.4 |
| XLU | 14.6% | 50.9% | 6% | 10 d | 0.24 | +2.1 | +3.1 |
| SOXL | 65% | 147% | 37% | 29 d | 0.60 | +0.7 | +2.2 |
| NVDA | 33% | 75% | 29% | 17 d | 0.59 | **−3.8** | **−1.9** |
| AMD | 41% | 103% | 21% | 5 d | 0.21 | **−3.7** | **−2.2** |

DM is the Newey-West t on the squared-error differential; negative favours the HMM.

**The two states are real everywhere** (BIC gain 500–1100 over one Gaussian) and the
walk-forward filtered state orders next-day realised vol monotonically on every ticker. **Direction
is null everywhere**: stress minus calm next-day return is within ±26 bp with |t| < 1 on all eight.
The decoy cells (a calm bucket with t ≈ 2.5 on NVDA and AMD) are the names' own drift.

**On index products the HMM loses to EWMA as a forecaster.** A two-point variance mixture cannot
track a continuous vol level; EWMA can. The filtered label also flips 20–30 times a year, a third
of its episodes last two sessions or fewer, and the 0.98 stay probability only slows the flip back.

**On single names it wins.** A name's vol arrives as a spike (earnings, a downgrade, DeepSeek) and
snaps back within a week; EWMA at 0.94 is still carrying half of an 8% day three weeks later. The
gain is on sessions *away* from earnings (t −2.0 / −2.1), not on the earnings weeks, where the two
tie. Earnings explain the stress label only partly: near-earnings sessions are 2–3x likelier to be
stress, but 84–88% of stress sessions are not within two sessions of an earnings 8-K.

**Sector regimes nest inside SPY's.** XLE and XLU do not have their own stress; their episodes sit
inside SPY's and they ignore most of SPY's (XLE never called Q4 2018 beyond a week; XLU is a crash
detector with a ten-session run). The rule-based claim that defensives and energy "run their own
clock" reads differently here: a higher bar, not an independent clock. The exception is
semiconductors: 8 of SOXL's 23 episodes (256 sessions) are its own, all since 2024 — Feb–May
2024, Oct–Dec 2025, Feb–Sep 2026 — and XLK shows the same decoupling from March 2026, weaker.

## What it is used for

The premium desk (`research/desk/build.py::hmm_block`) fits the model per feed name after each
close on the name's own history from 2018, warm-started from the previous fit kept in the name's
cache file, and filters to the last close. The forecast is the mixture variance over the next five
sessions, annualised, and it is the **realised leg beside the implied** on the IV tile
(`IV / model`), in the 1σ-over-five-sessions row, and in the risk-gauge card with P(stress), the
state vols and the run. It is not used on SPY, and it feeds nothing in the score.

Why that and nothing more: the one surviving effect in this repo is the volatility risk premium,
and every short-vol decision is a bet that realised over the hold comes in under implied. On the
names the desk actually carries, this is the best measured realised leg available. It is not a
signal, and the page says so.
