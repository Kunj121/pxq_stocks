# The next five sessions of NVDA, by quantile regression

*2026-11-20. `nvda_qr.py`; report `out/quantile_dist/nvda_qr.txt`, fan `nvda_qr.png`, OOS quantiles
`data/quantile_dist/nvda_qr.parquet`.*

Target: log return from the close of t to the close of t+5. Seven quantiles (5/10/25/50/75/90/95),
linear quantile regression, walk-forward from 2019 with a monthly refit on every row whose target
had settled, rearranged so they never cross. Thirteen features in four families: vol state (realised
5/22, Parkinson 5, the name's HMM variance and P(stress)), market (log VIX², SPY P(stress), SPY 5-day
return), location (1-month reversal, 12-1 momentum, distance to the 20/50-day MA), events (an
earnings 8-K inside the window, from EDGAR).

## Result: the location features cost money; the distribution is a scaled symmetric shape

Summed pinball loss over the seven quantiles, 1977 OOS sessions, ×1e4, lower is better. The t is
Newey-West (lag 5) on the per-row differential against the full QR; positive would favour the QR.

| model | pinball | t vs QR | 90% coverage | median 90% width |
|---|---|---|---|---|
| QR, all 13 features | 1172 | | 0.844 | 0.194 |
| QR, vol + market only | 1068 | −3.3 | 0.871 | 0.196 |
| Gaussian, HMM vol, zero mean | 1059 | −3.2 | 0.901 | 0.195 |
| Gaussian, rv22, zero mean | 1059 | −3.2 | 0.887 | 0.192 |
| historical 504-session quantiles | 1065 | −3.1 | 0.887 | 0.217 |

The full regression is **worse than every benchmark** at t ≈ −3. Dropping the location and
earnings features recovers all of it: the vol-only regression ties the two zero-mean Gaussians.
The four location features learn NVDA's in-sample drift (the fitted median runs +1 to +3% a week in
the fan chart) and the drift does not carry. This is the same null as every directional test in
the repo, now stated as a distribution: **nothing on the right-hand side moves the median or the
skew out of sample; only the scale is predictable, and the HMM vol already carries it.**

Calibration: the full QR under-covers (84% at nominal 90%, both tails) because the median is
biased up. The HMM Gaussian covers 90% exactly but its left tail is too wide (3.7% of outcomes
below the 5th percentile) and its zero median sits below the realised median (42% at the 50th),
which is NVDA's drift. The historical quantiles are the best calibrated (50.5% at the median,
89.7% at the 90th) and the widest. Earnings weeks are where every model is worst and the full
QR worst of all (1796 vs 1480 for the Gaussian).

## The fan from the 2026-11-19 close, 145.98

| quantile | QR, vol only | Gaussian, HMM vol | historical |
|---|---|---|---|
| 5% | 123 | 124 | 133 |
| 25% | 141 | 136 | 141 |
| 50% | 151 | 146 | 147 |
| 75% | 159 | 156 | 152 |
| 95% | 171 | 173 | 160 |

P(stress) 0.97, NVDA one-day HMM vol 72%, VIX 28, no earnings in the window (the Q3 report was
2026-11-17). The two conditional models agree on the shape: a 90% range of about 123 to 172, 33%
wide, versus 133 to 160 from the unconditional history. The unconditional fan is the one that
would be wrong this week; the conditional ones differ only in whether the median carries drift,
and the evidence says it should not. **Use the HMM Gaussian**: it is one parameter, it is
calibrated at 90%, and the quantile regression adds nothing to it that survives.

## What would change this

An implied-vol history on the name, so the regression can learn the IV-to-realised ratio by
quantile instead of borrowing VIX. That is the one feature family not on disk. A longer horizon
(20 sessions) would give the location features more room, and the repo's momentum and reversal
results say they would still be null.
