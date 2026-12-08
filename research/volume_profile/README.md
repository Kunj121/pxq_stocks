# Volume profile — META

A session volume profile engine built from 1-minute bars, plus the levels CLI.
**Nothing here is an edge yet.** This is the measurement layer: it exists so a
discretionary profile read becomes reproducible, and so a hypothesis can be
pre-registered against numbers that are not themselves artefacts. Every
"finding" below is about the *construction*, not about returns.

```bash
source .venv/bin/activate
python research/volume_profile/levels.py META                 # last settled session
python research/volume_profile/levels.py META --asof 2026-09-08 --chart
python research/volume_profile/levels.py META --width 0.5 --save
pytest research/volume_profile/test_profile.py -q              # 14 checks
```

| File | What |
|---|---|
| `profile.py` | the engine — `load_minutes`, `grid_width`, `session_levels`, `developing`, `nodes`, `session_table` |
| `levels.py` | the CLI: levels, nodes, prior-session reference, initial balance, developing POC, naked POCs, ASCII profile |
| `test_profile.py` | invariants plus one independent cross-check |
| `data/volume_profile/META_sessions.parquet` | one row of levels per session (`--save`) |

## Data

META 1-minute bars, **raw** (unadjusted), **2016-01-04 → 2026-10-23**, 2718
sessions, verified contiguous (max gap 4 calendar days = long weekends; the
3.6% shortfall against business days is holidays). Assembled from two sources
and merged in place by `BarCache`:

- `~/pxq_archive` restore for 2016-01-04 → 2023-12-29 (see the
  `archived-minute-bars` skill — restore, never refetch).
- A raw Alpaca fetch for 2024-01-01 onward, which also fills the 2024 hole the
  archive has for every other symbol.

The cache sidecar was hand-corrected to `start: 2016-01-04` after verifying
contiguity; the fetch had narrowed it to 2024 and would have sent every
pre-2024 request back to Alpaca for data already on disk.

Two data traps, both now handled in code:

- **Extended hours.** The cache is an extended-hours superset. Overnight
  prints are a rounding error of volume at prices real size never traded, and
  they plant phantom nodes. Filtering goes through `backtest.data`'s own
  `session="regular"` (the cache holds the superset, so this costs no
  refetch).
- **Dividend adjustment.** `adjustment="all"` back-scales price. On the
  2023-09→12 overlap, adjusted levels sit a uniform **88 bp (~$3.00, six bins)
  below** the prices that actually traded. Volume is untouched. Levels are
  meant to be compared against a chart, so the default is `raw`. Within a
  single session the scaling is uniform, so research on *relative* distances
  is unaffected — but a printed level must be raw.

## Construction, and why

**Minute bars, not daily.** `research/technicals/technicals.py:189` bins 378
*daily* bars by `(H+L+C)/3`. That is fine as the "is price inside the
distribution of trade" check the technicals skill uses it for, and useless as
a level engine: daily typical price discards where in the session volume
traded. At 1-minute granularity a bar's high-low is a few cents, so the usual
objection to bar-approximated profiles mostly evaporates.

**Volume placed at each minute's own VWAP.** The bars carry `vwap` and
`trade_count` per minute, so there is no need to approximate the price locus
at all. `locus="spread"` (uniform across the bar's high-low) and
`locus="typical"` are kept for sensitivity work.

**A fixed absolute grid**, anchored at zero, snapped to 1/2/5 × 10^k.
Session-relative bins would make every day's levels incommensurable — a prior
POC could not be compared with today's. 2.5 is excluded as a candidate: a
2.5c grid on penny-quoted prices puts bin edges between tickable prices and
aliases volume into alternating bins.

**Bin width calibrated to ~40 bins of the median session range**, over a
trailing 252 sessions and *not* over whatever the caller loaded — see the
instability finding below. For META this is **$0.50** (median range $15.86).
Pin `--width` for anything that must be reproducible.

## What the construction work actually established

**1. A fine-binned POC is noise.** This is the main result and it is a
negative one. On META, bin width governs whether the POC means anything:

| grid | bins/session | heaviest bin's share of volume | median \|POC gap\| between locus methods | p90 |
|---|---|---|---|---|
| $0.05 | ~127 | 3.7% | $1.85 | $11.46 |
| $0.10 | ~80 | 4.8% | $1.00 | $7.62 |
| $0.25 | ~44 | 9.3% | $0.25 | $5.35 |
| $0.50 | ~25 | 15.3% | $0.00 | $4.60 |
| $1.00 | ~13 | 24.4% | $0.00 | $2.40 |

At a 10c grid the heaviest bin holds under 5% of session volume, so the POC is
an argmax over near-ties and flips dollars on a rounding choice. Two
consequences: a POC quoted off a chart depends on that package's bin width,
and `poc_share` must be reported alongside the level. The CLI warns below 7%.
The median across META sessions at the calibrated grid is 11.0%.

**2. The width must not depend on the lookback.** Because the width snaps to
1/2/5, a sample straddling a snap boundary flips it. On META 2026-06-01,
`--lookback 60` gave a $0.20 grid (3.4% POC share, six HVNs, seven LVNs) where
252 sessions gave $0.50 and a stable two-shelf read. Same session, same data,
different levels from an unrelated flag. Hence the fixed 252-session
calibration.

**3. Smoothing a minute profile manufactures nodes.** The first node detector
took local extrema of a ±1-smoothed histogram. With that smoothing a single
*thin* bin between two heavy ones comes out a local **maximum**, because its
neighbours' smoothed values get dragged down further than its own — which put
613.75 (162k) in META's HVN list for 2026-09-08 beside a 2,045k POC. Replaced
with explicit greedy rules: HVNs are the heaviest bins ≥35% of the POC, no two
within 4 bins; an LVN must be a trough between two *real* shelves (both flanks
≥30% of the POC, trough ≤ half the lighter flank). Requiring volume on both
sides is what stops the thin tail of a trend day being reported as a string of
air pockets.

**4. Empty bins must be drawn.** A bin with no volume *is* the air pocket.
`groupby` drops them, which both hides the gap and makes non-adjacent bins
look adjacent. `dense()` reindexes onto a gapless integer grid.

**5. The profile's bin extent is not the session's range.** Volume sits at
each minute's VWAP, which never reaches the session high or low, so the
populated bins understate the range — enough that an initial-balance share
printed as 103% of the day. `Levels.hi/lo` are now the true high/low;
`bin_hi/bin_lo` are the profile extent.

**6. The developing value area is degenerate for ~30 minutes.** Too few bins
are populated for a 70% volume band to mean anything. `developing()` is
strictly causal (minute *t* uses bars ≤ *t*, test-enforced against a truncated
rerun), but its first half hour should not be read as a level.

**7. The double-distribution flag is unvalidated — do not filter on it.**
`Levels.bimodal()` is a method, not a property, because its thresholds are
free parameters picked by eye. The first version fired on 34 of 69 META
sessions; adding the valley test moved it to 28; on 278 sessions it flags 113.
Neither number means the day traded two distributions. Use `dip`, `poc_share`
and `poc2_share` as continuous features instead. Hartigan's dip test is the
principled replacement if the feature earns the work.

## Validation

No reference implementation exists, so `test_profile.py` leans on invariants —
volume conservation across all three loci, value area within 70–82% of volume,
POC = argmax, `VAL ≤ POC ≤ VAH`, the grid being an exact multiple of the
width, developing converging exactly to the full-session profile, and
developing matching a truncated rerun bar for bar (causality).

The one genuinely independent check is `test_profile_vwap_matches_bar_vwap`:
the profile's volume-weighted mean price must agree, to within half a bin,
with session VWAP computed from the bars' own `vwap` column — which the
engine never uses for that purpose.

## Next — and the framing that matters

Stated directionally ("buy the value-area low"), volume profile has the same
shape as the hypotheses this repo has already killed: sweep drift, oversold
reversion, alert bursts, BTC/SPY lead-lag, the fundamentals L/S. Expect the
same result.

But that is not what the concept claims. It claims something about **path**:
price traverses low-volume nodes quickly and chops inside high-volume ones.
That is a conditional-volatility hypothesis, not a directional one, and it is
both more likely to be real and aimed at the one effect that has survived here
— the vol risk premium (`research/WHAT_TO_TRADE.md`). The test to pre-register
is whether distance to the nearest HVN/LVN predicts realised vol over the
remainder of the session, conditioned on time of day, against a same-name
placebo. Direction is a secondary question and should stay secondary.

Pre-register before testing, in the style of
`research/dislocation/PREREG_INTRADAY.md`. One symbol is one symbol: with 2718
META sessions the effective n is far smaller than it looks once overlapping
and autocorrelated intraday windows are accounted for.

## Air-pocket traversal backtest (`airpocket_bt.py`)

The first directional test built on this engine: **buy when price enters a
low-volume node from below, sell when it reaches the node's far edge.**

```bash
python -m research.volume_profile.airpocket_bt META --start 2016-01-04
python -m research.volume_profile.airpocket_bt META --side both --max-hold 1
python -m research.volume_profile.airpocket_bt META --hedge none --no-earnings
pytest research/volume_profile/test_airpocket.py -q        # 9 offline checks
```

- **Pockets** come from a trailing 20-session composite, frozen at the prior
  close. A pocket is a run of bins ≤25% of the POC, with a ≥40% shelf on both
  sides and a width of at least 75bp.
- **Entry:** a 5-minute close inside the pocket after a close at or below its
  low edge. Fills at the next bar's open.
- **Exits:**
  - target: a touch of the far edge, which means the pocket was consumed;
  - stop: a close more than a quarter of the pocket's width back below the
    entry edge;
  - time: 5 sessions.
- **Earnings:** no entries on the report session or the reaction session, and
  any open trade is closed at the report session's close. Dates are SEC 8-K
  Item 2.02 filings.
- **SPY hedge:** a beta × notional short, using a trailing 60-day beta. `net`
  is hedged.
- **Placebo:** every real pocket is paired with a same-width fake pocket at a
  random spot in the same composite, traded with identical rules. The target
  is one width away and the stop a quarter-width away, so the hit rate alone
  is mostly geometry. **Real − placebo is the number that matters.**
- **Outputs:** `out/airpocket/<SYM>/{trades_real,trades_placebo,pockets}.parquet`.
