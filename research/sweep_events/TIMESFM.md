# TimesFM as a feature in the SPY vol model

*2026-10-13. Code: [`timesfm_forecast.py`](timesfm_forecast.py) (the forecasts, cached to
`data/sweep_events/timesfm_forecasts.parquet`) and [`vol_model.py`](vol_model.py) (the tests; it
reads the cache if present). Report: `out/sweep_events/vol_model.txt`, every table now against both
the full base and the TimesFM-augmented base. Model: `google/timesfm-3.0-pytorch` (330M parameters)
through the MLX backend, zero-shot, no fine-tuning. Same 1,950 out-of-sample sessions as
[`VOL_MODEL.md`](VOL_MODEL.md) §1.*

**Verdict: a two-point R² gain on close-to-close five-session variance, and nothing else that
survives the pretraining period.** Stacked beside the full base as one more regressor, the zero-shot
forecast improves all three targets over 2019-2026 (Diebold-Mariano t −2.1 to −3.6), but TimesFM's
pretraining data runs to about November 2023, and on the 717 sessions after that only the
close-to-close gain remains (t −2.2, QLIKE t −3.5). Mechanically it is a learned HAR: in the stacked
regression it takes the 22-day realised term's weight and leaves VIX alone. Raw, it beats HAR at one
day and is clearly worse at five, because its median path mean-reverts too fast. Its 10-90 band
covers 80-82% of next-day log variance with no fitting, which the OLS cannot offer.

---

## 1. What was fed to it

The series is the daily log Parkinson variance, `lrv1` in the panel. At each session t the context
is the whole history through t (250 sessions in January 2017, 2,700 by now; the model takes up to
15,360), horizon five. Three past-only covariates: log VIX², the return and |return|, which is the
base model's information set less the weekday dummies and the five-session VIX change. A univariate
variant was run as well and was weaker everywhere in the stack; the covariate variant is the one
cached and reported.

TimesFM's forecast of each target: `tfm1` = the step-1 median for y1; `tfm5` = log of the mean of
the five exponentiated steps for y5 and y5cc, which is how y5 is defined. The quantile columns
(`q10_1`, `q50_1`, `q90_1` and the five-step means) are kept but not used by the model.

Three ways of scoring, in increasing fairness to the regression:

| | |
|---|---|
| raw | the forecast as is |
| calibrated | expanding OLS of the target on the forecast alone, first forecast 2019-01-02, trained from 2017 |
| stacked | expanding OLS of the target on the full base's features plus the forecast |

The stack trains from 2017-01-03 (502 sessions before its first forecast) where the base model had
754; the forecasts before 2017 would run on contexts under 250 sessions and were not made.

## 2. Out of sample, 2019-01-02 to 2026-10-12

Negative DM favours the TimesFM model. Univariate rows are against HAR only; covariate rows are
against the full base.

| target | model | RMSE | QLIKE | OOS R² | DM t (se) | DM t (QLIKE) | against |
|---|---|---|---|---|---|---|---|
| y1 | HAR only | 0.864 | 0.526 | 0.512 | | | |
| y1 | full base | 0.814 | 0.407 | 0.567 | | | |
| y1 | TimesFM univariate, raw | 0.856 | 0.503 | 0.522 | −2.0 | −2.9 | HAR only |
| y1 | TimesFM + covariates, raw | 0.811 | 0.427 | 0.570 | −0.5 | +2.0 | full base |
| y1 | TimesFM + covariates, calibrated | 0.813 | 0.419 | 0.568 | −0.3 | +1.3 | full base |
| y1 | **full base + TimesFM** | **0.804** | **0.396** | **0.577** | **−3.5** | **−2.4** | full base |
| y5 | HAR only | 0.690 | 0.340 | 0.554 | | | |
| y5 | full base | 0.640 | 0.244 | 0.616 | | | |
| y5 | TimesFM univariate, raw | 0.739 | 0.464 | 0.488 | +4.2 | +5.7 | HAR only |
| y5 | TimesFM univariate, calibrated | 0.682 | 0.302 | 0.564 | −1.1 | −3.8 | HAR only |
| y5 | TimesFM + covariates, raw | 0.679 | 0.369 | 0.568 | +2.5 | +5.2 | full base |
| y5 | TimesFM + covariates, calibrated | 0.642 | 0.265 | 0.614 | +0.2 | +1.9 | full base |
| y5 | **full base + TimesFM** | **0.632** | **0.237** | **0.626** | **−2.1** | **−2.2** | full base |
| y5cc | HAR only | 0.965 | 0.674 | 0.446 | | | |
| y5cc | full base | 0.927 | 0.501 | 0.489 | | | |
| y5cc | TimesFM univariate, raw | 1.094 | 1.163 | 0.288 | +7.6 | +9.7 | HAR only |
| y5cc | TimesFM + covariates, calibrated | 0.906 | 0.516 | 0.512 | −1.8 | +0.8 | full base |
| y5cc | **full base + TimesFM** | **0.907** | **0.482** | **0.510** | **−3.6** | **−2.5** | full base |

Three readings. Raw and univariate, TimesFM is a slightly better HAR at one day and a worse one at
five: the five step forecasts shrink in dispersion from 0.87 to 0.75 log points, so the five-session
mean reverts toward the unconditional level faster than realised variance does. Calibration fixes
that and brings it level with HAR (0.564 against 0.554). Given VIX as a covariate it ties the full
base raw at one day and is beaten at five; the regression already uses VIX better than the model
does. Stacked, it adds one to two R² points on every target at |t| above 2.

In sample over the full history (`vol_model.txt` §1), the stacked coefficient on y5 is +0.48
(t 4.3) and it moves the 22-day realised term from +0.11 to +0.01 while log VIX² goes from 0.73 to
0.41; on y5cc the term is +0.81 (t 5.5) and lrv22 goes to zero. That is what a learned, nonlinear
memory of the realised series would do: it replaces the three fixed HAR windows, it does not add a
fourth source.

## 3. After the pretraining data ends

TimesFM 3.0 was pretrained on GiftEvalPretrain, Wikipedia pageviews to November 2023 and Google
Trends to the end of 2022. None of that is SPY's Parkinson variance, but anything before late 2023
is a period the model has seen the shape of, and a backtest cannot rule out that the COVID spike or
the 2022 bear market are easier to forecast for a model trained through them. Sessions from
2023-12-01 are clean of it. The stacked model against the full base on those 717 sessions:

| target | base R² | base + TimesFM R² | DM t (se) | DM t (QLIKE) |
|---|---|---|---|---|
| y1 | 0.426 | 0.431 | −0.8 | −1.2 |
| y5 | 0.410 | 0.410 | +0.1 | −1.5 |
| y5cc | 0.232 | 0.254 | −2.2 | −3.5 |

The one-day and range-based gains are gone, at point estimates near zero rather than merely
underpowered. The close-to-close gain holds. That is the target anything traded settles on, and the
one the sweep count never reached, so it is the result worth keeping; it is also one row of three,
on 712 sessions, and this line in `vol_model.txt` §2 is its forward test.

## 4. The count beside the TimesFM base

`vol_model.py` §3 and §4 now run every count test twice, against the full base and against the
TimesFM-augmented base, so the question in [`VOL_MODEL.md`](VOL_MODEL.md) ("does the ISO count add
to everything the model knows") is asked of the stronger model too. The count is orthogonal to
TimesFM: nothing it carries is in the foundation model's forecast.

| target | count | in-sample t, vs base | vs base + TimesFM | OOS DM t, vs base | vs base + TimesFM |
|---|---|---|---|---|---|
| y5 | ISO ≥ $1M | 4.07 | 4.25 | −1.91 | **−2.12** |
| y5 | ISO ≥ $250k | 4.46 | 4.38 | −1.67 | −1.94 |
| y5 | all five | | | −1.61 | −2.05 |
| y1 | ISO ≥ $250k | 2.91 | 2.88 | −0.88 | −1.33 |
| y5cc | ISO ≥ $1M | 1.44 | 1.59 | −0.54 | −0.73 |

Every t moves slightly toward the count once TimesFM has taken the HAR structure out of the
residual, and the badge, ETF and bullish-share counts stay at zero. The pattern from
`VOL_MODEL.md` is unchanged: five-session range only, nothing at one day, nothing close-to-close.
The $1M count now sits at the two-sided 5% line out of sample against the stronger base; the
threshold stated there (|t| ≥ 2.5 on y5 and y5cc) is still the bar, and y5cc is still nowhere near it.

## 5. What to carry forward

- **Use it on y5cc only, and as a regressor.** Raw TimesFM at five sessions is worse than HAR. The
  `f_tfm_y5cc` column in `vol_model.parquet` is the forecast to use beside `f_base_y5cc`.
- **The quantiles are the new object.** 80-82% coverage of a nominal 80% band at one day, zero-shot.
  The variance-premium trade in `ROADMAP.md` §2.1 needs a probability that realised comes in below
  implied, and this is a calibrated one without a residual model.
- **Forward test.** `timesfm_forecast.py` extends the cache by one session a day and re-does the
  last one; `vol_model.py` then reports the stacked DM, the post-cutoff DM and the count tests against
  both bases. The threshold for promoting it from a y5cc result to a feature of the model proper:
  the post-cutoff y5cc DM t at or below −2.5 on both losses as sessions accumulate, and the y5 row not
  moving against it.
- **Mechanics, on a single name.** [`research/timesfm/timesfm_mechanics.ipynb`](../timesfm/timesfm_mechanics.ipynb)
  runs the same tests on AAPL with synthetic probes first: price is a random walk plus the window's
  trend, raw vol ties HAR at one day and adds nothing to HAR + VIX stacked, the bands are calibrated.
- **Not a tool for the other models.** The sweep count is a 460-session covariate; the regime and
  exit models are classifiers on short panels. This is a univariate point forecaster.

## Running it

```bash
source .venv/bin/activate                                   # timesfm[mlx] is in requirements.txt; Apple silicon only
python research/sweep_events/timesfm_forecast.py            # extend the cache (~2 min; --full rebuilds, ~1 h)
python research/sweep_events/vol_model.py                   # ~5 min; the TimesFM rows appear when the cache exists
```
