# A realised-vol model for SPY, and the sweep count as a feature in it

*2026-10-12. Code: [`vol_model.py`](vol_model.py). Report: `out/sweep_events/vol_model.txt`. Daily
panel with every forecast: `data/sweep_events/vol_model.parquet`. SPY daily 2016-01-04 to
2026-10-12 (2,709 sessions); flow counts 2024-12-02 to 2026-10-02 (460 sessions).*

**Verdict: the daily ISO sweep count is a real volatility feature, and not yet a usable one.**
Beside a HAR + VIX model that explains 62% of five-session realised variance out of sample over
seven years, the count carries a Newey-West t of 4.1 to 4.5 in sample inside its 22-month window
and improves the out-of-sample forecast on the 340 sessions it could have been used by 3.5% in
RMSE and 11% in QLIKE, Diebold-Mariano t −1.7 to −1.9. It adds nothing at a one-day horizon,
nothing on close-to-close variance, and the badge, ETF and bullish-share counts add nothing
anywhere. That is a lead with a borderline out-of-sample test behind it, and the forward test is
wired. The base model itself is the more useful object: its five-session forecast tracks
realised vol better than VIX does (correlation 0.64 against 0.60, mean error 4.6 vol points
against 7.6), which is the input a variance-premium trade would run on.

---

## 1. The base model

HAR in logs (Corsi), with the daily volatility proxy taken from the range rather than the close,
plus VIX and its change, today's return for the leverage effect, and next-day weekday dummies.

| | |
|---|---|
| daily variance proxy | Parkinson: log(high/low)² ÷ 4 ln 2 |
| HAR terms | log of the 1-, 5- and 22-session mean of that proxy |
| implied | log VIX² (daily), 5-session log change in VIX |
| asymmetry | today's return, today's absolute return |
| calendar | dummies for the next session's weekday |
| targets | **y1** next session's variance · **y5** mean variance over the next five sessions · **y5cc** close-to-close variance of the next five sessions |

Everything in logs. The VIX-over-realised gap was dropped: it is an exact linear combination of
two other features and produced undefined standard errors.

**Out of sample, expanding window, refit daily, first forecast 2019-01-02** (1,950 sessions; R² is
against the expanding historical mean; QLIKE is the variance-forecast loss):

| model | y1 RMSE | y1 R² | y5 RMSE | y5 QLIKE | y5 R² | y5cc R² |
|---|---|---|---|---|---|---|
| historical mean | 1.237 | 0.000 | 1.033 | 1.297 | 0.000 | 0.000 |
| HAR only | 0.864 | 0.512 | 0.690 | 0.340 | 0.554 | 0.446 |
| VIX only | 0.882 | 0.492 | 0.678 | 0.262 | 0.570 | 0.456 |
| HAR + VIX | 0.836 | 0.544 | 0.649 | 0.250 | 0.605 | 0.484 |
| **full base** | **0.814** | **0.567** | **0.640** | **0.244** | **0.616** | **0.489** |

The full base beats HAR + VIX with Diebold-Mariano t of −5.9 at one day and −3.1 at five. The
in-sample coefficients are the textbook ones: VIX dominates (0.47 to 0.59 on log variance), the
22-day realised term next (0.31 to 0.36), a one-week VIX rise raises the forecast further, and a
negative return raises it (t −3.3 to −3.5).

## 2. The counts, in sample, inside the flow window

Each count enters as a standardised log(1 + n) beside the base model's own out-of-sample forecast,
so its coefficient is the increment over everything the model already knows:

| count | y1: coef, t | y5: coef, t | y5: ΔR² | y5cc: t |
|---|---|---|---|---|
| ISO ≥ $1M (alerter screen) | +0.054, 1.6 | **+0.127, 4.1** | +0.020 | 1.4 |
| ISO ≥ $250k | **+0.091, 2.9** | **+0.177, 4.5** | +0.039 | 1.6 |
| vendor badge ≥ $1M | −0.019, −0.5 | −0.015, −0.3 | +0.000 | 0.5 |
| ETF / index prints ≥ $1M | +0.019, 0.5 | +0.022, 0.5 | +0.001 | 0.5 |
| bullish share of ISO premium | +0.005, 0.2 | −0.000, 0.0 | +0.000 | −0.8 |

With all five in the model the ISO $250k count keeps t 3.7 on y5 and the badge turns to −1.9. The
size is meaningful: one standard deviation of the count multiplies the five-session realised vol
forecast by 1.09, and the bottom-to-top-decile span (27 to 75 prints) by 1.24. The forecast alone
has an R² of 0.47 inside the window; the count adds four points.

Two things about the shape. The effect is on the five-session horizon, not the next day, and on
the range-based target, not close-to-close. A count of intraday option sweeps forecasting intraday
range over the following week, and not overnight gaps, is coherent: the feed sees intraday order
flow. The badge count carrying nothing while the ISO count carries everything is the same split as
every earlier test.

## 3. The counts, out of sample, inside the flow window

The base model's forecast is re-calibrated on the window with an expanding fit (the historical
relationship was miscalibrated here: QLIKE 0.305 as forecast, 0.197 re-calibrated), the count is
added to that fit, and both are scored on the 340 sessions after a 120-session burn-in,
2025-05-28 to 2026-10-02. Diebold-Mariano on squared error, negative favours the count:

| target | model | RMSE | MAE | QLIKE | DM t |
|---|---|---|---|---|---|
| y5 | base, re-calibrated | 0.595 | 0.473 | 0.197 | — |
| y5 | + ISO ≥ $1M | 0.581 | 0.459 | 0.183 | **−1.91** |
| y5 | + ISO ≥ $250k | 0.574 | 0.459 | 0.175 | **−1.67** |
| y5 | + badge | 0.598 | 0.479 | 0.194 | +0.77 |
| y5 | + all five | 0.577 | 0.454 | 0.187 | −1.61 |
| y1 | + ISO ≥ $250k | 0.761 vs 0.765 | | | −0.88 |
| y5cc | + ISO ≥ $1M | 0.897 vs 0.898 | | | −0.54 |

A 3.5% RMSE and 11% QLIKE improvement on the five-session range target, at a t that a one-sided
test would just accept and a two-sided one would not; nothing at one day; nothing close-to-close.
The badge, ETF and bullish-share counts make the forecast slightly worse out of sample, which is
what a feature with no information does once it costs a parameter.

## 4. Scale, and the variance premium

Inside the flow window, annualised vol points, five-session horizon:

| | close-to-close realised | VIX | base model forecast |
|---|---|---|---|
| mean | 13.6 | 18.5 | — |
| correlation with realised | — | 0.60 | **0.64** |
| mean absolute error vs realised | — | 7.6 | **4.6** |

Realised vol came in below VIX on **85%** of sessions, by **5.0 points** on average. That is the
variance risk premium this log has pointed at from three directions (RV/IV 0.93 on the sweep
contracts, the straddle test, the IV-ratio result), measured here on the index. The base model's
forecast is the natural input to it: the spread between VIX and the model's forecast is a
conditional estimate of the premium, and that is a different test from anything in this file.

## 5. What to carry forward

- **The count is a feature, not a signal.** Use it inside this model or not at all. On its own it
  forecast next-day absolute moves worse than the unconditional mean out of sample
  (`underlying_drift` follow-up, 2026-10-08).
- **Forward test.** `vol_model.parquet` holds the base, re-calibrated and count-augmented
  five-session forecasts for every window session. Re-run `vol_model.py` after
  `underlying_drift.py --update` extends the flow cache; the DM t in §3 is the running test.
  Threshold, stated now: |t| ≥ 2.5 on both y5 and y5cc before the count is used for anything.
- **The base model is ready to use.** Its five-session forecast against VIX is the variance-premium
  signal. The test of that trade, VIX futures or SPY options sized by the forecast gap, is the next
  item and belongs in `ROADMAP.md` §2.1 beside the single-name straddle test.
- **TimesFM runs beside it.** [`TIMESFM.md`](TIMESFM.md): the zero-shot forecast enters as one more
  regressor; `vol_model.txt` reports every table against both bases, and `vol_model.parquet` carries
  `f_tfm_*`, `f_tfmrecal_*` and `f_tfmiso1m_*` next to the base columns.
- **The target matters.** Range-based realised vol omits overnight gaps and runs 24% below
  close-to-close here. Anything that is traded settles close-to-close; report both.

## Running it

```bash
source .venv/bin/activate
python research/sweep_events/underlying_drift.py --update   # extend the flow cache (Quant Data)
python research/sweep_events/timesfm_forecast.py            # extend the TimesFM cache (optional; TIMESFM.md)
python research/sweep_events/vol_model.py                   # ~5 min; refits ~2,000 daily OLS fits per target
```
