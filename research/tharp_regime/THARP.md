# Van Tharp's market type, implemented and tested

**Verdict.** The classification reproduces cleanly and is a good *descriptor*:
persistent, face-valid, and its volatility band genuinely forecasts volatility.
As a *return* signal the direction band is backwards on SPY 2018–2026 — bull days
are followed by +0.6% over 20 sessions, bear days by +4.2% — and traded as a
long/flat filter it costs 7.3 points of CAGR against buy-and-hold. The sign is
stable across every band-edge and window variant tried and across both sample
halves, but the circular-shift placebo puts it at p = 0.07, not p < 0.05,
because the 91 bear days are six calendar events, not 91 observations.

## Sourcing: there is no paper

Van K. Tharp published no academic paper on market types. The method is in
*Definitive Guide to Position Sizing Strategies* and in the monthly market-type
update of the *Van Tharp Report*. `papers/` holds nothing by him, so this is a
reconstruction from his published spec rather than a replication of a document
in the repo. What was assumed:

| input | assumed | confidence |
|---|---|---|
| direction measure | Market SQN® = `sqrt(min(N,100)) · mean(r) / sd(r)` on daily % changes | high — this is his stated formula |
| direction window | `N = 100` trading days | high |
| bull band edges | 0.70 and 1.47 on the score | high — the numbers he quotes |
| bear band edges | −0.70 and −1.47, by mirror | **medium** — he states the bull side plainly; the bear side is inferred |
| volatility measure | ATR as a percent of close, placed in its own historical percentile | high |
| ATR window | 100 days, matching the SQN window | **medium** — he says "the last 100 days"; a 21-day ATR% is the obvious alternative and is run as a sensitivity |
| volatility cuts | 15th / 70th / 85th percentile | high |
| percentile history | trailing 3 years | **low** — a choice, not his. Expanding history is run as a sensitivity and gives identical labels |

Every one of these is a keyword argument on `TharpConfig`, and
`sensitivity.parquet` moves them. The conclusion does not turn on any of them.

## What the algorithm is

`tharp.py` crosses the two measurements into Tharp's market type:

- **direction** — five bands: strong bear / bear / sideways / bull / strong bull
- **volatility** — four bands: quiet / normal / volatile / very volatile
- plus the collapses to three and two that give the familiar "six market types"

Everything is trailing and closed on the current bar, so the label for day *t*
is knowable at *t*'s close. Nothing in `tharp.py` is shifted; the one-bar lag
lives in `evaluate.py` and in the overlay, where the forward-looking claim is
actually made.

```
python -m research.tharp_regime.fetch        # data/tharp_bars.parquet (SPY, raw daily OHLC)
python -m research.tharp_regime.run_tharp    # out/tharp_regime/*.parquet + summary.json
```

Sample: **2018-05-18 → 2026-10-30, 2,125 days.** Alpaca's history starts
2016-01-04 and the ATR% percentile needs 500 days of its own past before a rank
means anything, which eats the first two years. One real bear market, four
corrections. That is the binding constraint on everything below.

## The labels behave

Face validity, unprompted: 2018-12-24 is *strong bear very volatile*,
2020-03-20 *bear very volatile*, 2022-06-16 *bear very volatile*, 2026-10-30
*sideways normal*.

Persistence is high — the whole point of a regime label. Day-to-day self-transition
probabilities: bull quiet 96.4%, sideways volatile 93.0%, bull volatile 91.4%,
bear volatile 76.1%.

But the direction label is not symmetric in practice:

| direction | share of days | episodes | median run |
|---|---|---|---|
| bull | 53.4% | 43 | 5 days |
| sideways | 42.3% | 65 | 4 days |
| bear | 4.3% | 21 | **1 day** |

The bear band is barely reachable. 91 bear days, and the median bear "episode"
is a single day — it flickers in and out rather than naming a regime. Those 91
days sit in six calendar pockets: Q4-2018/Q1-2019 (18), Q1/Q2-2020 (10),
2022 (55), Q2-2025 (6), Q1-2026 (2). The second half of the sample contains
**14 bear days in total**. Any statistic conditioned on "bear" is a statement
about 2018, 2020 and 2022.

## Claim 1: direction predicts return — backwards, and weakly

Forward returns, entered at the next close (`direction3_base_rates.parquet`):

| 20-day forward | days | mean | annualised | hit | t vs rest |
|---|---|---|---|---|---|
| bull | 1,135 | **+0.62%** | +8.1% | 67.6% | −1.55 |
| sideways | 899 | +1.40% | +19.1% | 65.7% | +0.80 |
| bear | 91 | **+4.22%** | +68.3% | 73.6% | +1.46 |

The ordering is inverted at every horizon from 5 days out, and the five-band
version sharpens it: *strong bull* returns −0.37% over 20 days against an
unconditional +1.10% (gap −1.80%, t = −2.12). This is not mysterious. The
Market SQN score is a 100-day trailing Sharpe ratio — it is mechanically high
after a long quiet run and low after a flush, and on this sample the month after
a flush is the good month. It is the same effect already logged in
`research/dislocation` (extension-conditional reversion) and in the sweep work
("calls into a run −0.30σ").

Honest inference. Forward windows overlap and the labels run for months, so the
HAC t-stats above are the optimistic number. The circular-shift placebo — rotate
the label column, which preserves every run length and destroys only the
alignment to price — is the honest one (`placebo.parquet`):

| horizon | actual bull−bear gap | null sd | p (two-sided) |
|---|---|---|---|
| 1 day | +0.08% | 0.13% | 0.45 |
| 5 days | −0.80% | 0.58% | 0.13 |
| 20 days | **−3.60%** | 2.05% | **0.069** |
| 60 days | −6.18% | 4.55% | 0.15 |

So: the right sign, the wrong sign for Tharp, and not significant. The gap is
negative in all seven sensitivity configurations (placebo p between 0.03 and
0.08) and negative in both sample halves at 5, 20 and 60 days — stable in sign,
underpowered in size. Six events cannot settle this, and the second half's
fourteen bear days least of all.

## Claim 2: volatility predicts volatility — yes, and it is dominated

Realised annualised vol over the next 20 sessions, by band
(`forward_vol.parquet`):

| band | days | mean forward 20d vol |
|---|---|---|
| quiet | 236 | 12.8% |
| normal | 1,120 | 14.7% |
| volatile | 356 | 18.7% |
| very volatile | 413 | 18.7% |

Monotone, which is the measurement working. Two caveats. The 70/85 cut buys
nothing — *volatile* and *very volatile* are indistinguishable, so the two-band
collapse is the honest version. And the band loses badly to the benchmark any
desk already has (`vol_forecast_r2.parquet`, R² on forward realised vol):

| horizon | Tharp 4-band | ATR% (continuous) | trailing realised vol |
|---|---|---|---|
| 5 days | 0.068 | 0.094 | **0.377** |
| 20 days | 0.046 | 0.056 | **0.218** |
| 60 days | 0.025 | 0.007 | 0.017 |

A 100-day ATR% is simply too slow, and discretising it into four bands throws
away more. The band is a vocabulary for describing the tape, not a volatility
forecast. If a volatility input is wanted, the existing HAR+VIX model
(`research/sweep_events/VOL_MODEL.md`, OOS R² 0.62) is two orders of usefulness
away from this.

Note the volatility band *does* carry return information — *very volatile* is
+2.60% over 20 days against +0.77% for *normal* — but that is claim 1 again
under another name: the vol spike and the SQN collapse are the same days.

## Claim 3: does the cross add anything — no

Across the six market types at 20 days (`type6_base_rates.parquet`), nothing
survives that the two margins did not already say. *bull quiet* +0.58% and
*bull volatile* +0.90% are indistinguishable (t = −1.48 and −0.29 against the
rest); *sideways volatile* +1.65% beats *sideways quiet* +0.99% but only at
t = 0.87. *bear quiet* has three days in it. The cross is descriptive detail,
not an interaction.

## Traded, it loses

Long while in a state, flat otherwise, 1 bp per side, label lagged one day
(`overlay_performance.parquet`):

| | CAGR | vol | Sharpe | max DD | avg exposure | round trips |
|---|---|---|---|---|---|---|
| buy and hold | **12.9%** | 18.8% | **0.69** | −34.2% | 1.00 | — |
| bull only | 5.6% | 9.4% | 0.59 | **−16.0%** | 0.53 | 43 |
| not bear | 7.4% | 16.6% | 0.45 | −42.1% | 0.96 | 22 |
| bear only | 5.1% | 8.8% | 0.57 | −12.0% | 0.04 | 21 |

Two things to read here. *Bull only* halves the drawdown and that is the one
defensible use of the label — it is a risk-reduction tool, and it reduces return
slightly faster than it reduces risk (Sharpe 0.59 vs 0.69). *Not bear* is worse
than buy-and-hold on **every** axis including drawdown (−42% vs −34%): stepping
aside only in the bear band means holding the full position through the sideways
band, which is where the crash days live, and then paying to re-enter. And
*bear only* — long exclusively on the 4% of days Tharp calls a bear market —
earns a 0.57 Sharpe, which is the inversion stated as a strategy.

## What to do with this

1. **Use it as a descriptor, not a signal.** The labels are persistent and
   readable, and "we are in sideways normal" is a true and useful sentence. The
   direction band's forward return is the opposite of what it is sold as.
2. **Do not use it as a volatility input.** Trailing realised vol dominates it
   at every horizon that matters, and the repo's HAR+VIX model dominates both.
3. **The reversion is the only live thread,** and it is not new — it is the
   extension-conditional reversion already measured in `research/dislocation`,
   reached from a different direction. Tharp's *strong bull* band is a clean,
   parameter-free definition of "extended" (−1.80% over 20 days, t −2.12), which
   makes it worth testing as a *gate* on the reversion sleeve rather than as a
   regime filter. That is the next test, and it needs the same cluster-aware
   power accounting: six events, not 2,125 days.
4. **The sample is the binding constraint.** Everything about the bear band is
   2018 / 2020 / 2022. Resolving the direction claim needs pre-2016 history,
   which Alpaca does not serve.

## Files

```
research/tharp_regime/
  tharp.py       classifier: Market SQN, ATR% percentile, the crossed market type
  fetch.py       SPY raw daily OHLC -> data/tharp_bars.parquet
  evaluate.py    base rates, HAC t-stats, circular-shift placebo, overlays
  run_tharp.py   writes every table above to out/tharp_regime/
  test_tharp.py  causality, band edges, and the placebo's own null
```
