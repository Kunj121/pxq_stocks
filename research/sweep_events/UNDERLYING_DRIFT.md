# Does the underlying move after a sweep? Scored in the stock, not the option

*2026-10-05. Code: [`underlying_drift.py`](underlying_drift.py). Report: `out/sweep_events/underlying_drift.txt`.
Per-print scores: `data/sweep_events/underlying_drift.parquet`. Flow cache extended to 2026-10-02.*

**Verdict: after a buy-side ISO sweep the underlying has no measurable drift in the sweep's
direction at one, five, ten or twenty sessions, once the name's own behaviour is removed.** On
3,945 buy-side prints above $500k across 355 names and 1,730 ticker-weeks, the five-session
market-adjusted move against a same-name placebo is **+0.002σ, 95% CI [−0.063σ, +0.069σ]**. At
$250k it is −0.013σ ± 0.042σ on 10,984 prints. The one number that cleared zero, a one-day drift of
+0.06σ, is +0.13σ in the first half of the sample and −0.005σ in the second. This is the question
`EDGE_TESTS.md` could not resolve in option space because the option multiplies a 2% move into
anything between −100% and +500%; in the stock, with the horizon chosen and the units fixed, it
resolves to a null at the 0.07σ level.

---

## 1. Design

**Population.** Every ISO sweep in `data/sweep_flow/` passing the entry screen: |delta| 0.30–0.70,
a known aggressor side, not an ETF or index, premium at or above $250k (splits reported at $250k,
$500k and $1M). Direction is right × side, as everywhere in this repo. Buy-side (lifted the offer)
is the standing entry rule; the sold side is scored as a check. 22,571 prints scored, 2024-12-02 to
2026-10-02.

**Statistic.** For a print on session s0 and a horizon h in sessions, with split-adjusted daily
closes (not dividend-adjusted, because the print's spot is raw and a dividend-adjusted close sits
systematically below it and manufactures a same-day drift):

| | |
|---|---|
| raw | direction × log(close[s0+h] / close[s0]) ÷ (σ20 × √h), σ20 the trailing 20-session daily sd as of s0−1 |
| market-adjusted | the same on the residual of a 120-session rolling beta to SPY, scaled by the residual sd |
| vs placebo | the market-adjusted statistic minus its mean on five random sessions of the same name with the same direction label |
| h = 0 | print spot to the session close, in units of σ20 |

The placebo is the control that matters: a bull-market universe of high-beta names has its own
drift and its own beta error, and both show up in a raw or even a market-adjusted mean. Pairing
each print against its own name on unrelated days asks whether the *print* carried information.
Overlap with signal windows is left in, which biases toward the null. Inference clusters by
ticker-week; every CI below is a 2,000-draw cluster bootstrap. Values are clipped at ±5σ.

## 2. Buy-side, by premium floor

Favourable move in sigmas of the hold, market-adjusted and paired against the placebo:

| floor | prints | clusters | h=1 | h=5 | h=10 | h=20 |
|---|---|---|---|---|---|---|
| ≥ $250k | 10,984 | 3,986 | +0.036 [−0.002, +0.072] | −0.013 [−0.054, +0.029] | −0.017 [−0.055, +0.022] | +0.002 [−0.035, +0.037] |
| ≥ $500k | 3,945 | 1,730 | **+0.063 [+0.002, +0.126]** | +0.002 [−0.063, +0.069] | −0.013 [−0.075, +0.051] | −0.012 [−0.073, +0.045] |
| ≥ $1M | 1,410 | 663 | +0.039 [−0.069, +0.137] | −0.036 [−0.144, +0.066] | −0.045 [−0.150, +0.055] | −0.041 [−0.155, +0.051] |

Raw, without the placebo, the five-to-twenty-session numbers are *negative* at $250k and $500k
(−0.05σ to −0.07σ, CIs clear of zero at 10 and 20 sessions). That is the universe, not the print:
the market-adjusted paired version is zero. A bigger premium does not help; the $1M floor is the
same null with a wider interval.

**The print-to-close move (h = 0)** is +0.04σ for bought calls and −0.09σ for bought puts, neither
clear of zero. Before the dividend fix it read −0.06σ at t = −3.8 across the board; that number
was an artefact and is recorded here so it is not rediscovered.

## 3. The one-day number, and why it does not count

The h=1 market-adjusted drift against placebo at $500k is +0.063σ, CI [+0.001, +0.127]. It is the
only cell in the main tables that clears zero, and the cuts that should confirm it do not:

| cut | n | h=1 vs placebo | 95% CI |
|---|---|---|---|
| first half of the sample (to 2025-10-13) | 1,974 | **+0.131σ** | [+0.061, +0.221] |
| second half | 1,971 | **−0.005σ** | [−0.108, +0.094] |
| bought calls | 2,645 | +0.041σ | [−0.080, +0.155] |
| bought puts | 1,300 | +0.109σ | [−0.059, +0.256] |
| unbadged | 3,680 | +0.079σ | [+0.030, +0.137] |
| vendor golden badge | 265 | −0.158σ | [−0.615, +0.187] |
| premium ≥ $1M | 1,410 | +0.039σ | [−0.069, +0.143] |
| raw, not market-adjusted | 3,996 | +0.020σ | [−0.041, +0.080] |

In return terms the favourable one-session raw move averages **+2 basis points** with a standard
deviation of 517, on names whose median daily sigma is 338 bp. A one-day effect that existed for
ten months and vanished for the next twelve, and that disappears without the beta adjustment, is a
first-half fluctuation. The forward view in §5 shows it decaying as the sample grew.

## 4. Direction, the sold side, the badge

| subset (≥ $500k) | n | h=1 | h=5 | h=10 | h=20 |
|---|---|---|---|---|---|
| bought calls (BULL) | 2,645 | +0.041 | +0.020 | +0.029 | −0.008 |
| bought puts (BEAR) | 1,300 | +0.109 | −0.036 | −0.099 | −0.022 |
| sold side, direction = right × side | 4,393 | −0.017 | +0.007 | +0.015 | +0.029 |
| badged, buy-side | 265 | −0.158 | −0.217 | — | −0.116 |
| unbadged, buy-side | 3,680 | +0.079 | +0.018 | — | −0.005 |

All market-adjusted against placebo; no CI other than the two one-day cells above clears zero. The
sold side is as flat as the bought side, which is the right answer if neither carries information
and the wrong answer if the right-alone reading were correct. The badge is negative at every
horizon on 265 prints, consistent with `EDGE_TESTS.md` §4, where badged prints preceded the
smallest moves and the biggest realised-vol declines.

## 5. Stability and the forward view

By month, the five-session paired drift is positive in 13 of 23 months, with no run longer than
four. Cumulatively, as the sample accumulates:

| through | prints | clusters | 5-session drift vs placebo | 95% CI | half-width |
|---|---|---|---|---|---|
| 2024 Q4 | 197 | 56 | +0.245σ | [−0.111, +0.664] | 0.39σ |
| 2025 Q2 | 1,458 | 438 | +0.083σ | [−0.023, +0.243] | 0.13σ |
| 2025 Q4 | 2,434 | 902 | +0.044σ | [−0.034, +0.146] | 0.09σ |
| 2026 Q1 | 2,914 | 1,201 | +0.050σ | [−0.016, +0.134] | 0.08σ |
| 2026 Q3 | 3,928 | 1,721 | **+0.002σ** | [−0.065, +0.072] | 0.07σ |

This is what a null looks like as it is measured: an early +0.25σ on 56 clusters, a slow decay,
and zero once the interval is tight enough to say so. The same table run on the option returns
would still have a half-width of 35 points.

## 6. What this settles, and what it does not

- **Settled.** The direction of a large, delta-banded, buy-side ISO sweep carries no information
  about the underlying's idiosyncratic move over the next one to four weeks, to a precision of
  ±0.07σ at $500k and ±0.04σ at $250k. The option P&L in `EDGE_TESTS.md` and `REAL_MARKS.md` is
  therefore the tape plus convexity, as those documents suspected, and the entry is not a
  directional signal.
- **Settled.** The sold side is not an inverted signal either. Reading direction off the aggressor
  side was correct; it simply labels a coin.
- **Not tested here.** Intraday horizons shorter than the close (the print-to-close move is the
  nearest proxy and is flat), prints below $250k, and non-ISO routing. Nor the volatility side:
  the one robust fact in this log remains that realised vol runs below the implied vol paid
  (`GAMMA_LIQUIDITY.md` §5), which is a vol statement and not a directional one.
- **The forward test is wired.** `python research/sweep_events/underlying_drift.py --update`
  extends the flow cache to the last session and rescores. §5 extends itself. If a drift appears,
  it will appear there first, with its horizon and size, and the instrument can be chosen to match.

## Running it

```bash
source .venv/bin/activate
python research/sweep_events/underlying_drift.py            # ~4 min on the cache, longer when daily bars need fetching
python research/sweep_events/underlying_drift.py --update   # extend the flow cache first (Quant Data, ~1 call per session)
```
