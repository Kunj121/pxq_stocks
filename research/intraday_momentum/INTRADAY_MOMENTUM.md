# Momentum at the minute scale — the 126-bar price ratio, with and without the four fixes

*2026-11-17. Question: is `P(t) / P(t − 126) − 1`, the six-month cross-sectional momentum score,
a way to measure momentum when the 126 are minutes? Answer: no, and the four fixes that make it a
better-measured intraday score do not change the answer. Companion to
[`papers/momentum_paper.md`](../../papers/momentum_paper.md) §3, which tests the same formula at
the monthly scale.*

---

## 1. Data

Two per-session "marks" tables, built by [`build_marks.py`](build_marks.py) from the 1-minute
`sip_raw` bars. At each of 14 fixed minutes (09:30, 09:35, 10:00, 10:30, 11:00, 11:36, 12:00,
13:00, 13:42, 14:00, 15:00, 15:30, 15:48, 15:59) and for each symbol and session: the last close,
the minute VWAP, a trailing 5-minute volume-weighted price, cumulative volume since 09:30,
cumulative realised variance of 1-minute log returns since 09:30, and the number of minutes that
printed. Missing minutes are stale, not skipped: the session grid is 09:30 to 15:59 and the close
is carried forward inside the session only. Everything at a mark is known at that minute.

| table | source | names | sessions | use |
|---|---|---|---|---|
| `data/intraday_marks/archive_2016_2023.parquet` | `~/pxq_archive` (the ORB universe, see [`archived-minute-bars`](../../.claude/skills/archived-minute-bars/SKILL.md)) | **99** with 2016–2023 history (the archive's other 74 names are 2026-only) | 2,012 | the sample |
| `data/intraday_marks/live_2026.parquet` | `data/alpaca_cache/stocks/1Min/sip_raw` | 108, of which ~100 share a window | 43 (2026-08-27 to 10-30) | holdout |

The 99 names are the ORB replication's universe, selected from today's liquid large caps, so the
sample has survivorship in it. For a sign test of two-hour continuation that is second order; it
would matter for a return claim.

## 2. Method

Each session, at a decision minute, every active name (at least 80% of the elapsed minutes
printed) gets a score. Names are ranked and split into terciles; the result is the equal-weight
return of the top tercile minus the bottom over the forward window, close to close at the marks.
Statistics are the mean spread in basis points with a Newey-West t (3 lags) over sessions, the
share of sessions positive, and the mean per-session Spearman rank correlation of score with
forward return (the IC). Scores and forward returns beyond ±30% and ±50% are dropped as data
faults. Terciles rather than deciles because the gated universe is about 33 names.

The ladder adds one fix at a time:

| step | what changes | why |
|---|---|---|
| V0 | the pasted formula on last prints: `close(11:36) / close(09:30) − 1`, forward 11:36 → 13:42 | the thing being asked about |
| V1 | window kept inside the session | the overnight gap is a different process; shown as a contrast at 10:30, where a 126-minute window has to span the close |
| V2 | score anchored on the trailing 5-minute volume-weighted price | the last print sits anywhere in the spread; median gap between the last print and the 5-minute VWAP at 11:36 is **5.0 bp** (75th percentile 9.9 bp), against a median score of ~65 bp |
| V3 | V2 divided by the name's own 20-session trailing standard deviation of that window's return (shifted a session) | returns are not comparable across names or times of day without it; alternative shown: divided by today's realised volatility inside the window |
| V4 | V3 ranked only among names in the top tercile of relative volume, cumulative volume at the decision minute over the name's own 20-session median at that minute | the only intraday continuation this repo has found is volume-conditioned |

Controls at every step: the gate inverted (bottom tercile of relative volume), the gate kept with
the score reassigned at random within the session (the engine check), the gate kept with the
first five minutes' direction as the score instead of the two-hour ratio (the opening-range
analogue), and the score multiplied by relative volume with no gate.

## 3. Results, 2016–2023, decide 11:36, forward 126 minutes

| step | IC (t) | tercile spread, bp (t) | share of sessions > 0 |
|---|---|---|---|
| V0 pasted formula | +0.006 (1.3) | **+2.8 (3.5)** | 0.54 |
| V2 + VWAP anchor | +0.007 (1.5) | +2.9 (3.5) | 0.55 |
| V2 with the forward return also on VWAP anchors | +0.009 (2.1) | +3.3 (4.1) | 0.56 |
| V3 + own-volatility normalisation | +0.008 (1.8) | +2.7 (3.8) | 0.55 |
| V3 alt, today's realised volatility | +0.007 (1.7) | +2.8 (3.9) | 0.54 |
| **V4 all four** | +0.010 (1.8) | **+2.7 (2.3)** | 0.52 |
| V4 alt gate, RelVol ≥ 1.5× (303 sessions qualify) | +0.016 (1.1) | +2.3 (0.7) | 0.51 |
| control: gate inverted | +0.003 (0.5) | +2.3 (2.7) | 0.51 |
| control: gate kept, score shuffled within session | +0.003 (0.7) | +0.4 (0.5) | 0.53 |
| control: gate kept, score = first five minutes' direction | +0.012 (2.4) | +3.5 (3.2) | 0.52 |
| alt: score × RelVol, no gate | +0.008 (2.0) | +2.9 (4.0) | 0.54 |

By year, V0: 0, +3, +5, +3, +3, +6, +3, 0 bp. V4: −2, +4, +5, +4, +3, +6, +4, −4 bp; halves +3.0
(t 2.3) and +2.4 (t 1.3). Time-series reading of V4 (forward on score, name-demeaned,
day-clustered): −0.4 bp per standard deviation of score, t −0.5.

**Reading.** The spread is statistically real and economically nothing. Two to three basis points
per two-hour round trip on a long-short book of roughly 33 names a side, rebalanced daily, against
four spread crossings a day at one to two basis points each on these names, before impact. The
fixes move the t-statistic, not the spread: the VWAP anchor adds half a basis point when the
outcome is also measured on VWAP, volatility normalisation adds nothing, and the volume gate adds
nothing, because the inverted gate pays the same (+2.3 bp, t 2.7). The shuffled control at +0.4 bp
says the engine is clean. The one control that beats the ratio is the opening-range direction:
inside the volume gate, the sign of the first five minutes earns +3.5 bp (t 3.2) at 11:36 and
+4.9 bp (t 3.4) at 10:30. What little continuation exists intraday is in the first five minutes'
direction on names in play, not in a two-hour trailing return, and it is still below cost.

## 4. Other windows, 2016–2023

| decide → forward | V0 IC (t) | V0 spread (t) | V4 spread (t) | note |
|---|---|---|---|---|
| 10:30 → 13:00, window 09:30–10:30 | −0.003 (−0.7) | +2.3 (2.3) | +3.9 (2.6) | first-five-minutes control +4.9 bp (t 3.4); shuffled +1.4 (t 1.2) |
| 10:30 → 13:00, window spanning the close (prev 15:00 → 10:30) | −0.009 (−2.0) | +1.4 (1.4) | – | the V1 contrast: spanning the gap turns the IC negative |
| 13:42 → 15:48, window 11:36–13:42 | **−0.023 (−5.6)** | −1.0 (−1.5) | +0.2 (0.2) | reversal in rank terms whatever the fixes |
| 11:36 → 15:59, window 09:30–11:36 | −0.008 (−2.0) | +2.4 (2.2) | +1.8 (1.2) | body of the distribution reverses, the extremes continue a little |

The afternoon and to-the-close rows have ICs at t −5 and −2 with spreads near zero: a broad,
tiny reversal across the whole ranking, which is bid-ask bounce and liquidity provision, not a
factor you can be long.

## 5. Holdout, Aug–Oct 2026, 43 sessions, ~100 names

V0 +14.5 bp (t 1.9), V2 +12.0 (t 1.6), V3 +1.6 (t 0.2, 33 sessions after the warm-up), V4 +8.9
(t 1.0). The controls: gate inverted −2.0 bp, shuffled score **−6.7 bp**, first-five-minutes
+8.1 bp. A placebo at −6.7 bp says sampling noise over 43 sessions is about ±7 bp, so this window
cannot see a 3 bp effect either way. The earlier 43-session reading of +21 bp quoted in the chat
was this noise plus one regime.

## 6. What this settles

1. **The arithmetic transfers, the phenomenon does not.** Six-month momentum ranks the same names
   at the monthly scale (IC 0.025 to 0.04 over 2016–2023, [`papers/momentum_paper.md`](../../papers/momentum_paper.md) §3);
   the same ratio over 126 minutes gives an IC of 0.006 and a spread of 3 bp, and over any
   window that spans the close or sits in the afternoon it reverses.
2. **Measuring it better does not help.** Within-session windows, VWAP anchors and volatility
   normalisation are correct practice for any intraday score and together add half a basis
   point. The volume gate is not where the continuation lives.
3. **The residual is the opening range, already studied.** The first five minutes' direction on
   names in play is the only intraday continuation here, at 3 to 5 bp per trade before costs.
   That is the ORB mechanism ([`research/momentum_orb/`](../momentum_orb/)), paused 2026-09-22;
   nothing here reopens it.

## 7. Assumptions and their direction

1. Fills at the mark's last print, both legs: optimistic by about half a spread per crossing.
2. No costs. A daily long-short tercile book crosses the spread four times.
3. Survivorship: the universe is today's liquid large caps. Biases gross spreads up, if anything.
4. Equal-weight tercile spreads; cap-weighted not run (the universe is already large-cap).
5. Stale names excluded at 80% printed minutes; the holdout's smaller names are closer to that bar.
6. The 20-session normalisers lose the first 10 to 20 sessions of each sample; on the holdout that is a third of it.

## Reproduce

```bash
source .venv/bin/activate
python -m research.intraday_momentum.build_marks --tar ~/pxq_archive/alpaca_1min_sip_raw_2026-09-24.tar --out data/intraday_marks/archive_2016_2023.parquet   # ~30 min
python -m research.intraday_momentum.build_marks --dir data/alpaca_cache/stocks/1Min/sip_raw --out data/intraday_marks/live_2026.parquet                   # ~1 min
python -m research.intraday_momentum.intraday_momentum | tee out/intraday_momentum/run.log
```

Per-session V0 and V4 spread series land in `out/intraday_momentum/spreads_1136*.parquet`.
