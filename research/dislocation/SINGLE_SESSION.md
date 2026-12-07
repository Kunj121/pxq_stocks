# The single-session gap — daily and intraday

*Run 2026-10-21. Engines: [`prereg_gap.py`](prereg_gap.py), [`intraday.py`](intraday.py).
Reports: `out/dislocation/prereg_gap.txt`, `out/dislocation/intraday.txt`.
Rows: `data/dislocation/intraday.parquet`.*

## Provenance, stated first

This test exists because a live GOOG entry at 327 on 2026-10-21 worked (+1.19% to
the close) and [`README.md`](README.md)'s model said no. The model said no because
it had no single-session conditioner at all — `EXT_WINDOWS` was `(5, 20)`, so a
name that gapped on its own account in one session read as ≈0.0 on `z_idio20`.
That was a design error against the module's own stated purpose, and fixing it is
not a result.

**Everything below is post-hoc.** The cut was chosen after seeing one outcome, and
the daily full-sample statistic was known before the hypothesis was written down.
No number here is out-of-sample evidence. What the suites can do is *kill* the
hypothesis on data it has already been fitted to, and one of them nearly does.

## Part 1 — daily: buy the gap close?

Event: `z_idio1 <= -3`, S&P 50 ex-Financials, h = 1, excess over the same-day
cross-section, Newey-West SE clustered by date. 1,102 name-days over 732 dates.

| entry | mean % | t | hit | hit t |
|---|---:|---:|---:|---:|
| `t1` — buy the *next* close | +0.090 | 1.55 | 53.8% | **2.25** |
| `t0` — buy the gap close | **−0.146** | **−2.22** | 47.9% | −1.25 |

**The realistic entry loses money.** Buying the close of the gap day returns
−0.146% over the following session with t −2.22. Skip a full session and the
sign flips. So the daily shape is *continuation, then reversal* — not a
dislocation that snaps back.

That negative `t0` cannot be a bid-ask artefact, and the direction is why: `t0`
shares the gap close with the entry price, so if that close prints near the bid
the measured forward return is biased **up**. We measure it down. The
continuation is real and, if anything, understated.

Robustness on the `t1` leg:

| cut | mean % | t | hit | hit t |
|---|---:|---:|---:|---:|
| full | +0.090 | 1.55 | 53.8% | 2.25 |
| first half (2017-01 → 2022-01) | +0.044 | 0.61 | 52.6% | 1.06 |
| second half (2022-01 → 2026-10) | +0.131 | 1.47 | 54.9% | 2.09 |
| ex UNH, CRM, IBM | +0.100 | 1.71 | 54.3% | 2.43 |
| **placebo — same names, non-gap days** | −0.001 | −0.40 | 49.6% | −2.98 |

Same sign in both halves, not carried by three names, and the placebo is flat —
so it is not a property of owning mega caps. The universe-width cut is the best
evidence that something real is there, because it decays smoothly rather than
switching off:

| universe | mean % | t | hit |
|---|---:|---:|---:|
| top 50 | +0.090 | 1.55 | 53.8% |
| top 100 | +0.066 | 1.48 | 50.6% |
| top 200 | +0.036 | 0.99 | 49.3% |
| all ex-financials | −0.021 | −0.69 | 49.2% |

**Status: the hit rate is significant (t 2.25) and the mean is not (t 1.55).**
Those are separate claims and only one clears. Data needed to settle the mean at
|t| = 2 is 1,216 event-dates against 732 held — roughly **484 more event-dates,
about six years** at the observed arrival rate. The hit rate already clears its
own threshold. Neither is tradable on its own: +0.090% gross is +0.050% net of a
4bp round trip, and the entry that earns it requires sitting out the session
after the gap, during which the name on average falls another 0.146%.

## Part 2 — intraday: buy the afternoon, hold to the close

The daily test cannot address what actually happened, because every daily horizon
is close-to-close and the trade was an intraday round trip. So: 1-minute bars, 53
S&P 500 ex-Financials names from the archive, 2016-01 to 2023-12, conditioning on
the 39 that reached the top 50 by cap.

No factor model and none needed. Each name's move from the 09:30 print to time
`T` is differenced against the equal-weight cross-section of the pool **at that
same minute**, which removes the market, the sector and any common shock without
estimating an intraday beta. Everything is inside one session, so the raw
unadjusted cache is safe — splits land overnight.

The control that matters is in minutes: the signal is "this price at `T` is low"
and the naive entry is that same print, so bid-ask bounce is the first
explanation to rule out. `T+5min` enters five minutes later.

Own-account drop ≤ −2σ, hold to the close:

| decision time | entry | mean % | t | hit | hit t |
|---|---|---:|---:|---:|---:|
| 10:30 | at T | +0.023 | 0.70 | 50.6% | 0.44 |
| 11:30 | at T | +0.028 | 0.94 | 49.6% | −0.26 |
| 12:30 | at T | +0.021 | 0.90 | 50.5% | 0.33 |
| 13:30 | at T | +0.048 | 2.40 | 52.7% | 1.95 |
| **14:30** | **at T** | **+0.059** | **3.63** | **55.8%** | **4.14** |
| **14:30** | **T+5min** | **+0.048** | **3.05** | **53.6%** | **2.55** |

At −3σ and 14:30 it is larger: +0.129% (t 3.62, hit 59.6%), and **+0.117%
(t 3.40, hit 60.1%) on the five-minute skip**. The control costs almost nothing,
so this is not the spread.

Two features make this more than a lucky cell. The effect is **monotone in time
of day** — nothing at 10:30, building steadily to 14:30 — and it is *larger* late
in the session despite only 90 minutes left to the close, which is the signature
of closing-auction liquidity provision rather than of a slow drift. And 9 of the
30 cells cross |t| = 2 against 1.5 expected, all of them clustered at 13:30-14:30
across every threshold and both entry conventions.

### Where it breaks

| cut (14:30, −2σ, T+5min) | n | dates | mean % | t | hit |
|---|---:|---:|---:|---:|---:|
| full 2016-2023 | 1,838 | 937 | +0.048 | 3.05 | 53.6% |
| ex 2020 | 1,508 | 813 | +0.066 | 4.07 | 55.4% |
| 2016-2019 | 897 | 467 | +0.076 | 4.12 | 56.8% |
| 2021-2023 | 611 | 346 | +0.053 | 1.83 | 53.6% |
| **2022-2023** | 466 | 252 | +0.041 | 1.19 | 49.5% |

The point estimate is positive in every sub-period and **decays by roughly half**
from 2016-2019 to 2022-2023, while the standard error doubles as the sample
shrinks. The smallest effect the 2022-2023 slice can detect at |t| = 2 is 0.068%
and the estimate is +0.041%, so recent data is **underpowered rather than
contrary** — the same trap as the universe-narrowing in `README.md`. Whether this
is alpha decay or thin sample cannot be settled here.

One genuine sign flip: **2020 is −0.072% (t −1.43, hit 47.3%)**. In extreme
realised vol the intraday reversal inverts to continuation. That is a regime
warning with a mechanism, and it is the single most useful thing in this table
for anyone minded to trade it.

### What it would be worth

At −3σ/14:30 with the skip control: +0.117% gross, ~+0.08% net of 2-4bp on
mega-cap spreads, 60% hit, on 519 events over 329 dates in eight years — about
**65 opportunities a year** on a 39-name universe, one every four sessions. At
any sane position size that is a rounding error; it needs the full S&P 500
ex-Financials cross-section (~8x the events) before the arithmetic is worth the
infrastructure.

## What this says about the GOOG trade

The mechanism was real and the timing was not the edge. GOOG's low was 10:10 and
the entry was in the 10:10-11:41 window, where the measured effect is
insignificant (+0.023%, t 0.70 at −2σ). The afternoon entry is where the evidence
sits. **+1.19% against a measured +0.02% is a good draw, not a repeatable edge**
— and the daily test says that had the position been carried to the next close
instead, the expectation was negative.

## Status and the honest next step

- §Daily — **settled, no** as a trade. Hit rate significant, mean not, realistic
  entry adversely signed. Recorded; not to be re-opened without new data.
- §Intraday — **closed.** Pre-registered in
  [`PREREG_INTRADAY.md`](PREREG_INTRADAY.md) and tested out-of-sample on 451
  sessions of 2025-2026 minute bars: the primary cell came in at −0.007%
  (t −0.17), the time-of-day mechanism signature vanished, and the halves
  disagreed in sign. Full result and a critique of my own power calculation in
  [`OOS_RESULT.md`](OOS_RESULT.md). The statistics are inconclusive — the
  out-of-sample CI contains the in-sample estimate — but the *upper* bound is
  +0.026% net per event on ~65 events a year, so it is closed on size rather
  than on significance.

## Reproducing

```bash
.claude/skills/archived-minute-bars/restore.sh AAPL ABBV ADBE ... XOM   # 53 names
python -m research.dislocation.prereg_gap        # daily suite
python -c "from research.dislocation import intraday as I; I.build(POOL)"
```

The 53-name restore puts ~520 MB back under `data/alpaca_cache/stocks/1Min/`.
`data/dislocation/intraday.parquet` is the derived output and is all the analysis
needs, so the minute cache can be cleared again afterwards.
