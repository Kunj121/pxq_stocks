# Golden sweeps by Tharp market type

*Run 2026-11-01. `regime_cut.py`; full report `out/sweep_events/regime_cut.txt`,
cells `data/sweep_events/regime_cut.parquet`.*

**Verdict.** The direction claim is null in every market type, as it is in every
other cut this directory has tried. The option P&L tilt toward *sideways* is MU.
The one effect that does move with the regime is the one that already survived
everywhere else: **realised vol runs further below the IV paid when Tharp's
score says sideways** — −0.127 log vs −0.052 in bull, gap −0.088 at clustered
t −3.6, stable through every control. It is an 11-month window and the badge-only
subset is t −1.7, so it is a pre-registered lead, not a result.

And one structural fact that limits everything here: **the feed cannot be
regime-gated on "bear."** The flow window holds 8 bear sessions out of 460.

## Setup

No rescoring — this is a join onto the tables already built:

| panel | table | n | statistic |
|---|---|---|---|
| A. underlying | `underlying_drift.parquet` | 11,113 buy-side prints ≥ $250k | `favx_5_vs` — beta-adjusted favourable move at 5 sessions, in σ, minus same-name placebo |
| B. option P&L | `dashboard_trades.parquet` | 1,108 trades | `ret` |
| C. vol side | `sweep_gamma_liquidity.parquet` | 1,055 triggers | `log(RV over 5 sessions / entry IV)` — negative = the vol seller wins |

**Causality.** A Tharp label comes off a session's *close*, so a print at 10:18
on session *s* cannot see *s*'s label. Every print carries the label from the
**prior** close; `regime_asof` records which session's close it came from.

**Inference.** Ticker-week clustered bootstrap (the repo's `cluster_stats`),
and every state-vs-state gap gets its own clustered interval rather than being
read off two overlapping ones.

## The coverage problem, stated before the tables

| market type | sessions | share | prints |
|---|---|---|---|
| bull quiet | 233 | 50.7% | 5,961 |
| sideways volatile | 106 | 23.0% | 2,052 |
| sideways quiet | 67 | 14.6% | 1,357 |
| bull volatile | 46 | 10.0% | 1,462 |
| bear volatile | 5 | 1.1% | 120 |
| bear quiet | 3 | 0.7% | 161 |

2024-12-02 → 2026-10-02 was a bull-and-sideways tape by Tharp's bands. The bear
column is 8 sessions, which is **8 calendar events** no matter that 281 prints
land in them — and the live golden-badge population puts 17 prints there, the
option log 18 trades across 6 ticker-weeks, the vol table 18 triggers across 6.
Nothing about sweeps in a bear market is answerable from this feed. That is a
property of the cross, not a result.

## A. Direction: null in every regime

Buy-side ISO prints ≥ $250k, 5 sessions, beta-adjusted vs same-name placebo:

| state | n | clusters | mean σ | 95% CI |
|---|---|---|---|---|
| bull | 7,323 | 2,593 | −0.024 | [−0.086, +0.032] |
| sideways | 3,312 | 1,388 | −0.006 | [−0.059, +0.048] |
| bear | 275 | 109 | +0.195 | [−0.088, +0.484] |

Every interval spans zero, and so do the direct contrasts: bull − sideways
−0.018 [−0.096, +0.059], volatile − quiet −0.031 [−0.117, +0.054]. The bull cell
flips sign across halves (+0.057 → −0.085).

Across the six market types one interval clears zero — **bull volatile −0.137σ
[−0.286, −0.009]** — out of six cells where 0.3 are expected by chance. It is
negative, i.e. prints in a volatile uptrend do *worse* than the same name on a
placebo day, which is the `MA_GRID.md` pattern again (the only surviving cell
there was also negative and also "print into an extended name"). Worth one line
in the fade file; not worth a trade.

The bear cells are positive at every horizon (+0.18σ at 1 session, +0.195σ at 5,
+0.10σ at 10, +0.14σ at 20; 59–62% positive) and the second half's bear mean is
+1.068σ on 33 prints. Every one of those intervals spans zero. Eight sessions
cannot do better than that, and the 2018-2026 Tharp work says the bear band is
exactly where a sample this short is least trustworthy.

## B. Option P&L: the sideways tilt is MU

| cut | all trades | ex-MU |
|---|---|---|
| bull | +0.008 [−0.113, +0.132] | −0.041 [−0.163, +0.083] |
| sideways | +0.303 [−0.013, +0.710] | +0.073 [−0.149, +0.310] |
| sideways − bull | +0.295 [−0.049, +0.732] | **+0.114 [−0.147, +0.378]** |

Golden-badge trades in a sideways tape look best of all (+0.481 [+0.040, +0.996]
on 100 trades / 66 clusters) and that is the same 100 trades, concentrated the
same way. `EDGE_TESTS.md` already established MU carries this log's P&L; the
regime cut does not escape it.

## C. The vol side: the one regime-conditional effect

`log(RV₅ / entry IV)`, negative = realised ran under implied:

| state | n | clusters | mean | 95% CI | RV beat IV |
|---|---|---|---|---|---|
| bull | 708 | 378 | −0.052 | [−0.077, −0.026] | 41% |
| sideways | 329 | 165 | **−0.127** | [−0.169, −0.082] | **25%** |
| quiet | 445 | 240 | −0.058 | [−0.092, −0.024] | 41% |
| volatile | 610 | 294 | −0.086 | [−0.119, −0.054] | 33% |

The premium is there in every readable cell — that is `GAMMA_LIQUIDITY.md` §5
restated — but it is **more than twice as large in sideways**, and realised vol
beat the IV paid on only a quarter of those triggers. The contrasts:

| contrast | gap | 95% CI | t |
|---|---|---|---|
| sideways − bull, all triggers | −0.075 | [−0.125, −0.026] | −3.03 |
| sideways − bull, golden badge only | −0.048 | [−0.116, +0.020] | −1.34 |
| volatile − quiet, all | −0.028 | [−0.075, +0.017] | −1.18 |

So the *volatility* half of Tharp's cross buys nothing; the *direction* half
does. Three checks on it:

**It is not composition.** Clustered by ticker, the sideways dummy holds through
every control — entry IV level, the name's own σ, `iv_ratio` (how rich the IV
was against trailing realised), prior RV, hour of day:

| controls | sideways coefficient | t |
|---|---|---|
| none | −0.077 | −3.08 |
| + volatile | −0.089 | −3.69 |
| + log IV | −0.089 | −3.61 |
| + log σ | −0.088 | −3.63 |
| + iv_ratio | −0.088 | −3.63 |
| + prior RV, hour | −0.088 | −3.64 |

Median entry IV is 0.47 in sideways against 0.50 in bull and median σ is
identical, so the same options are being paid for. What differs is the *realised*
side: median RV₅ 0.0269 in sideways against 0.0311 in bull. Also note `iv_ratio`
itself does not differ by regime — what is paid is not richer, what arrives is
quieter.

**It is not inherited from the index.** SPY's own `log(RV₅/VIX)` by the same
prior-close label, 2018-2026: bull −0.497, sideways −0.373, bear −0.152 — the
tilt runs the *other* way at the index level, and inside the 2025-10 → 2026-09
vol window SPY's two cells are indistinguishable (−0.477 vs −0.488). So the
single-name sweep result is not a market-level regime effect showing through.
That cuts both ways: it makes the finding its own, and it removes the long-sample
support it would otherwise borrow.

**Both halves agree in sign** (quiet −0.063 → −0.048, volatile −0.132 → −0.060).

## Multiplicity

69 cells; 64 with ≥ 15 ticker-week clusters; 22 intervals clear of zero
against 3.2 expected by chance. The raw count flatters the run, because the
control regressions and the index baseline are confirmations of an effect
already established (`GAMMA_LIQUIDITY.md` §5) rather than fresh draws. Counted
by panel:

| panel | readable cells | clear of zero | expected |
|---|---|---|---|
| A. direction | 24 | 1 (negative) | 1.2 |
| B. option P&L | 10 | 1 (MU) | 0.5 |
| C. vol side | 25 | 15 | 1.3 |
| D. index baseline | 5 | 5 | 0.3 |

Panels A and B are at chance. Panel C is not, and its cells are not independent
— they are one effect sliced several ways, which is why the decision rests on
the single pre-registered contrast below rather than on the count.

## What this changes

1. **No regime gate on the sweep entry.** The directional claim is null in bull,
   sideways and (as far as 8 sessions can say) bear. Nothing here rescues
   `UNDERLYING_DRIFT.md`.
2. **The short-vol expression in `WHAT_TO_TRADE.md` gets a conditioner worth
   pre-registering**: sell the ATM straddle on a print only when SPY's Market SQN
   is in the sideways band. The effect size is a doubling of the premium
   captured, it survives every control, and it is orthogonal to `iv_ratio`, which
   is the conditioner already in that file.
3. **Do not gate on Tharp's volatility band.** It separates nothing here, which
   matches the Tharp work itself (the 70/85 percentile cut separates nothing, and
   a plain trailing realised vol dominates the band as a forecast).

## Pre-registration for the forward test

Following `ROADMAP.md` §3, before any more data is looked at:

- **Hypothesis.** Among buy-side prints ≥ $250k, the delta-hedged short ATM
  straddle (ROADMAP §2.1) earns more when the prior session's SPY Market SQN is
  in the sideways band (−0.70 to 0.70) than when it is in the bull band.
- **Statistic.** `log(RV₅ / entry IV)` first, then the hedged P&L in premium
  units once §2.1 exists. Clustered by ticker-week; the gap gets its own interval.
- **Subset.** Buy-side ≥ $250k, 5 sessions, sideways vs bull. One cell.
- **Pass.** Gap clear of zero after costs in both halves and on the badge-only
  subset, which is what the live alerter screens.
- **n needed.** The badge subset is the binding constraint: 287 triggers / 84
  ticker clusters gives t −1.74 at the current effect size, so roughly 500–600
  badge triggers resolve it. At the current rate that is mid-2027, or now if the
  vol table is extended back over the full flow window — which is the cheaper
  move and the next step.
- **Kill condition.** The badge-only gap crosses zero, or the full-population
  gap falls below −0.03 as the window extends.

The honest summary: the regime cut found nothing new about direction, found MU
again in the P&L, and found a real-looking conditioner on the only effect that
was already live — measured on eleven months, in one direction band, against a
market-level baseline that tilts the other way over eight years.
