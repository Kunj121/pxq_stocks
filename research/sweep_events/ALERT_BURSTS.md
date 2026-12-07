# Do consecutive alerts on one name mean more than one alert? Scored in the underlying

*2026-10-07. Code: [`alert_bursts.py`](alert_bursts.py), flow cache [`fetch_badge_flow.py`](fetch_badge_flow.py).
Report: `out/sweep_events/alert_bursts.txt`. Per-burst scores: `data/sweep_events/alert_bursts.parquet`.*

**Verdict: a burst of alerts on one name carries no more information about the underlying than a
single alert does, at any window from the same timestamp to half an hour, and at any horizon from
15 minutes to five sessions.** The first hour, where any follow-on would have to live, is the
flattest part of it: +0.03% at 15 minutes, +0.07% at 30, +0.04% at 60 on the five-minute-window
population, every interval straddling zero and none of them covering a 5bp round trip. On 205 five-minute bursts across 50 names, the move from the signal
to that session's close is **+0.07%, 95% CI [−0.34%, +0.53%]** against a same-name, same-clock-time
placebo; at +1 session it is −0.84% [−2.58%, +0.39%] and at +5 sessions −1.39% [−4.92%, +1.20%].
Single alerts on the same names are +0.03% / +0.15% / +0.29%, all equally indistinguishable from
zero. What a burst *does* reliably mark is a move that has already happened: a burst fires
**+2.56% above the prior close on average, where a single alert fires −1.81% below it.** The
feed repeats itself when a name is already running.

The one cell worth naming is the wrong sign: bursts of three or more are **−2.9% at +1 session**
[−7.23%, +0.06%] and −6.0% at +5 sessions [−14.64%, +0.60%] against placebo, driven by the bullish
side (−1.5% and −3.0%). Neither clears zero, both touch it, and with 52 bursts in 41 clusters the
interval is far too wide to trade. If anything is there it is mild exhaustion, not continuation.

---

## 1. What prompted it, and what actually happened on the day

On 2026-10-07 the watcher posted MU three times, each a **pair** of alerts on the same timestamp —
one order printing two adjacent strikes, all bought calls, all `AUTO`, $26.4M of premium — and MU
closed +4.1% on the session (+6.9% from the open, after gapping down 2.7%). From 5-minute bars:

| alert (ET) | strike / exp | premium | entry | prior close → entry | +15m | +30m | +60m | **to close** | best to close |
|---|---|---|---|---|---|---|---|---|---|
| 10:39:10 | 1055 & 1070 Oct-16 | $8.4M | 1063.29 | +1.7% | −0.11% | +0.54% | +0.83% | **+2.31%** | +2.44% |
| 12:11:46 | 1065 & 1070 Oct-12 | $5.2M | 1080.83 | +3.4% | −0.38% | −0.03% | +0.56% | **+0.65%** | +0.78% |
| 12:43:12 | 1075 & 1080 Oct-30 | $12.8M | 1080.49 | +3.3% | +0.44% | +0.59% | +0.48% | **+0.68%** | +0.81% |

Three things that generalise, and are visible again in every table below:

- **The pair is one order, not two buyers.** Both legs share a timestamp to the millisecond. Two
  alerts arriving together is the same information twice.
- **Most of the move preceded the signal.** By 10:39 MU was +4.5% off the open; the later two pairs
  bought the last 0.7% each.
- **Earliest and smallest beat latest and largest.** The $12.8M print at 12:43 captured 0.68%; the
  $8.4M print two hours earlier captured 2.31%.

## 2. Design

**Population.** The screen the deployed unit actually runs, which no earlier study in this
directory had cached: the vendor `isGoldenSweep` badge (not ISO), premium ≥ $1M, |delta| 0.30–0.70,
dte ≤ 60, open interest ≥ 2, no funds, no SNDK. `data/badge_flow/` holds 483 sessions,
2024-12-02 to 2026-10-07, 39,923 badge prints; the screen leaves **5,318 alerts over 454 sessions
and 275 names, 11.7 a session**. Replaying it over 2026-10-07 reproduces the droplet's 17-row
ledger row for row, which is the check that this is the live signal and not a lookalike.

By routing type the alerts are 3,581 `AUTO`, 1,115 `MULTI_AUTO_COB`, 333 `ISO`, 196 `AUCT`, 77
`TIED_MULTI_AUTO_COB`. `AUTO` dominating is the badge's nature, not an anomaly — see
`UNDERLYING_DRIFT.md`, whose null is about the ISO population and so says nothing directly here.

**A burst** is k ≥ 2 alerts on one ticker, one session, in the **same direction**, each within
`--window` seconds of the one before (chained, so three alerts five minutes apart are one burst at
window 300). The signal time is the **second** alert's print time — the first moment a double is
knowable. Multi-leg `MULTI_*`/`TIED_*` prints are excluded from the headline: a COB spread posts
both legs at once, so a "pair" of them is one spread going on, and the aggressor side on a leg does
not describe the position. They dominate the same-timestamp case:

| window | alert groups | 2+ | 3+ | single-leg 2+ | names |
|---|---|---|---|---|---|
| 0s (same timestamp) | 5,259 | 58 | 1 | **14** | 7 |
| 60s | 5,015 | 233 | 43 | 134 | 40 |
| 300s | 4,838 | 347 | 72 | 210 | 50 |
| 1800s | 4,414 | 606 | 166 | 407 | 64 |

So the literal thing observed on the day — two single-leg same-direction alerts on one timestamp —
has **14 instances in 22 months, three of them 2026-10-07 and MU**. That alone decides how much
weight the observation can carry; the windowed versions below are what makes the question
answerable at all.

**Statistic.** Signed by the burst's direction, in percent:

| | |
|---|---|
| signal → close | close of the 15-min bar the signal landed in, to the session's last 15-min close |
| +1, +5 sessions | split-adjusted daily closes from the signal session's close |
| prior close → signal | the print's own spot against the prior close: how much was already in |
| placebo | the same move on the name's other sessions — same clock-time bar intraday, 5 random sessions daily |

Split-adjusted, not dividend-adjusted, for the same reason as `UNDERLYING_DRIFT.md` §2. Inference
clusters by ticker-week over a 2,000-draw bootstrap. The intraday placebo is the sharp control
here: a burst fires mid-session on a high-beta name, and "NVDA from 11:00 to the close" has its own
distribution that has nothing to do with the alert.

## 3. One alert against a burst

Favourable % move, single-leg prints, each row paired against the same-name placebo:

| population | n | clusters | signal → close | +1 session | +5 sessions |
|---|---|---|---|---|---|
| single alert (names that also burst) | 3,046 | 1,272 | +0.03 [−0.05, +0.10] | +0.15 [−0.05, +0.33] | +0.29 [−0.14, +0.73] |
| burst 2+, window 0s | 14 | 13 | −0.54 [−2.35, +1.00] | +0.67 [−2.05, +3.80] | +0.30 [−6.15, +6.55] |
| burst 2+, window 60s | 130 | 95 | +0.19 [−0.40, +0.87] | −1.24 [−3.73, +0.58] | −2.17 [−7.41, +1.85] |
| burst 2+, window 300s | 205 | 154 | +0.07 [−0.34, +0.53] | −0.84 [−2.58, +0.39] | −1.39 [−4.92, +1.20] |
| burst 2+, window 1800s | 397 | 271 | −0.06 [−0.29, +0.17] | +0.00 [−0.68, +0.58] | +0.12 [−1.14, +1.37] |

Every interval contains zero. The burst columns are not merely insignificant, they are *noisier
versions of the single-alert column* — which is what you would expect if a burst were the same
signal counted twice. Restricting the single-alert row to the 68 names that ever burst changes
nothing (the all-names version is +0.03 / +0.11 / +0.26), so this is not a composition effect.

**The first hour, 15-min bars, window 300s** (the horizon where a "jump after the signal" would
show up if it existed):

| horizon | n | clusters | mean % | vs placebo | 95% CI | >0 |
|---|---|---|---|---|---|---|
| +15m | 205 | 154 | +0.025 | +0.026 | [−0.11, +0.17] | 50% |
| +30m | 197 | 149 | +0.070 | +0.071 | [−0.17, +0.37] | 49% |
| +60m | 183 | 140 | +0.036 | +0.035 | [−0.28, +0.34] | 49% |
| to close | 210 | 156 | +0.075 | +0.070 | [−0.36, +0.54] | 47% |

Single alerts over the same bars are +0.010 / +0.027 / +0.020, i.e. the same nothing with ten times
the sample. The 60-minute standard deviation of 2.1% against a mean of 0.04% is the whole problem in
two numbers: the move is 50x the edge.

The only cell that looks alive is the 14 same-timestamp bursts at +15m, **+0.31%, 79% positive**,
CI [−0.04, +0.69]. It is 13 clusters, it is half MU and 2026-10-07, and it is gone by +60m
(+0.10%, 50% positive). It is the observation that prompted this, measured, and it does not survive
being counted.

**By burst size and direction, window 300s:**

| cut | n | clusters | signal → close | +1 session | +5 sessions |
|---|---|---|---|---|---|
| burst 3+ | 50 | 40 | +0.46 [−0.51, +1.81] | **−2.93** [−7.23, +0.06] | **−5.96** [−14.64, +0.60] |
| burst 2+, BULL | 122 | 98 | +0.06 [−0.58, +0.87] | −1.46 [−4.31, +0.44] | −3.05 [−8.45, +1.39] |
| burst 2+, BEAR | 83 | 76 | +0.09 [−0.38, +0.57] | +0.04 [−1.01, +1.10] | +1.00 [−1.23, +3.19] |
| multi-leg 2+ | 129 | 100 | +0.43 [−0.24, +1.34] | +0.17 [−0.81, +1.28] | — |

The negative multi-day cells sit on the bullish side and get larger with burst size, which is the
shape "the feed piles onto a name that has already run" would produce. It is also the shape 40
clusters of noise produce. Nothing here is tradeable; it is recorded so that if it strengthens as
the sample grows, it is already on the page with its sign.

## 3b. Would hitting the signals have paid?

Long the burst's direction in the underlying at the signal bar's close, out at the horizon, $10k a
trade, equal size, 5bp round trip, no compounding and no overlap cap — the gross question of
whether the signal covers its costs:

| leg | n | mean % | win | total $ | $/trade | max DD |
|---|---|---|---|---|---|---|
| **window 300s** | | | | | | |
| signal → +15m | 205 | +0.025 | 49% | **−512** | −2 | −1,472 |
| signal → +30m | 197 | +0.070 | 49% | **+392** | +2 | −1,690 |
| signal → +60m | 183 | +0.036 | 49% | **−250** | −1 | −2,195 |
| signal → close | 210 | +0.075 | 48% | **+531** | +3 | −4,847 |
| close → +1 session | 207 | −0.745 | 52% | **−16,460** | −80 | −21,512 |
| close → +5 sessions | 207 | −0.944 | 46% | **−20,573** | −99 | −42,014 |
| **window 60s** | | | | | | |
| signal → +30m | 125 | +0.218 | 54% | +2,104 | +17 | −813 |
| signal → +60m | 115 | +0.241 | 53% | +2,193 | +19 | −1,505 |
| close → +1 session | 131 | −1.078 | 50% | −14,781 | −113 | −18,277 |
| **single alerts, same names** | | | | | | |
| signal → +60m | 2,786 | +0.020 | 51% | −8,375 | −3 | −12,871 |
| close → +5 sessions | 3,081 | +0.418 | 51% | +113,279 | +37 | −63,885 |

**No — and the totals are worth less than they look.** Four CAR bursts on **2026-04-21** share one
next-day and one next-week outcome between them, and they own every total in the table:

| leg | total, all | total, ex CAR 2026-04-21 | median trade |
|---|---|---|---|
| signal → +60m | −250 | −1,837 | −13 |
| signal → close | +531 | −3,157 | −9 |
| close → +1 session | −16,460 | −1,312 | +14 |
| close → +5 sessions | −20,573 | +9,250 | −79 |

Removing four trades out of 207 flips the +5-session leg by $29,823 and three-quarters of the
+1-session loss. The median trade — the statistic that does not care — is between −$13 and +$14 at
every horizon against a $5 round trip. So the honest reading is not "it loses five figures", it is
**there is no edge here in either direction, and the sample is too thin for any total to mean
anything.** The one positive line in the table is the *single*-alert +5-session leg
(+$37 a trade, t = +1.9), which is the opposite of the hypothesis — and on 3,081 overlapping trades
in a bull market, it is a beta story rather than a signal (it is +0.29% against the same-name
placebo, CI [−0.14, +0.73]).

The 60-second window shows +$17 to +$19 a trade intraday on 115–125 trades, t ≈ 1.0. That is the
most favourable cell in the study and it is still inside noise; it is also the cell with the fewest
observations after the same-timestamp one, which is how this kind of number usually arises.

## 3c. As a day trade

The burst fires mid-session and the position is flat by the bell, which is the only framing in
which this signal could work — the overnight legs are a different trade and lose anyway. Entry at
the signal bar's close, 15-min bars, window 300s, n = 205, median 20 bars to the close:

| | mean | median | 75th |
|---|---|---|---|
| max favourable excursion | **+1.79%** | +1.02% | +2.06% |
| max adverse excursion | **−1.84%** | −1.11% | −0.43% |
| at the close | +0.08% | −0.05% | +0.89% |

**MFE and MAE are symmetric to within 5bp.** A take-profit pays when the good excursion is
systematically bigger than the bad one; here they are the same size, so there is nothing for an
exit rule to harvest. Every rule confirms it. A stop fills before a target when one bar touches
both, because 15-min bars cannot order two touches inside a bar and the other assumption
manufactures an edge out of the ambiguity:

| rule | n | mean % | win | total $ | $/trade | 95% CI |
|---|---|---|---|---|---|---|
| hold to close | 205 | +0.079 | 49% | +600 | **+3** | [−0.34, +0.55] |
| take +0.5 / stop −0.5 | 205 | −0.072 | 42% | −2,502 | −12 | **[−0.14, −0.00]** |
| take +1 / stop −1 | 205 | −0.059 | 47% | −2,236 | −11 | [−0.18, +0.07] |
| take +1 / stop −0.5 | 205 | −0.024 | 33% | −1,509 | −7 | [−0.11, +0.07] |
| take +0.5 / stop −1 | 205 | −0.086 | 59% | −2,793 | −14 | [−0.19, +0.01] |
| take +2 / stop −1 | 205 | −0.044 | 40% | −1,932 | −9 | [−0.20, +0.12] |
| *perfect 15-min exit* | 205 | *+1.301* | *79%* | *+25,646* | *+125* | hindsight ceiling |

Hold-to-close is the best of six and makes $3 a trade; every stop/target pair is worse, and the
tightest one is significantly negative. The 59% win rate on take-0.5/stop-1.0 is the usual shape —
wins often, loses more when it loses. **The perfect-exit row is the prize:** $125 a trade if you
knew which 15-min close to take. No causal rule here captures 3% of it.

By hour of the signal, holding to the close:

| hour | 9 | 10 | 11 | 12 | 13 | 14 | 15 |
|---|---|---|---|---|---|---|---|
| n | 51 | 53 | 26 | 19 | 19 | 15 | 22 |
| mean % | +0.00 | −0.15 | **−0.56** | **+0.96** | +0.67 | +0.17 | +0.23 |
| win | 51% | 47% | 38% | 53% | 42% | 67% | 55% |

Late morning is the worst cell and midday the best, on 19–26 signals each. Not evidence — but
"bursts after noon" is the one hypothesis this data points at, and it needs its own sample.

**The floor of this analysis is the 15-min bar.** A trade that opens and closes inside one bar is
invisible here, and the alert itself reaches the phone a median 34s after the print
(`ALERT_RECEIPT.md`). If the move lives in the first five minutes, this study cannot see it and a
5-min or 1-min version is a different fetch.

## 4. The finding that is robust: a burst marks a move already made

| | prior close → signal spot | then signal → close |
|---|---|---|
| single alert | **−1.81%** (median −0.24%) | +0.02% |
| burst 2+ | **+2.56%** (median +1.03%) | +0.08% |

A 4.4-point swing in what has already happened, against a 0.06-point difference in what happens
next. The repetition in the feed is a function of realised movement, not a forecast of it — the
watcher posts more when a name is active, and a name is active after it has moved. This is the same
fact `GAMMA_LIQUIDITY.md` §5 reaches from the volatility side: these prints follow the move and pay
up for vol that then underperforms what was paid.

## 5. MU specifically

35 single-leg bursts at window 300s (27 further groups were multi-leg legs, excluded), the most of
any name, against 389 MU single alerts:

| | +15m | +60m | signal → close | +1 session | +5 sessions |
|---|---|---|---|---|---|
| MU bursts 2+ (n=35) | +0.13% (16/34) | +0.31% (17/31) | −0.12% (17/35) | −0.23% (14/32) | −0.43% (17/32) |
| MU single alerts (n=389) | +0.03% | +0.10% | −0.05% | +0.19% | −0.09% |
| MU bursts, same timestamp (n=4) | +0.41% (3/4) | +0.66% (3/4) | +0.65% (3/4) | +0.08% | −12.04% |

MU is the name where this signal fires most often and it is flat there too. The same-timestamp row
is three of today's pairs plus one from 2026-09-21 and one bearish pair from April: four
observations, two with five sessions of history, one of which is −25%. **2026-10-07 was a good
draw, not the signature of a repeatable setup.** Per-name, at window 300s, the five most frequent
names are MU −0.13%, NVDA −0.03%, TSLA −0.06%, TSM −0.62%, AVGO −0.88% to the close.

## 6. What this settles, and what it does not

- **Settled.** Alert repetition on one name, at any window to 30 minutes, adds nothing to the
  single alert in the underlying, to a precision of ±0.44% to the close and ±1.2% at one session on
  the 300s population. The pairs that prompted the question are one order printing two strikes.
- **Settled.** Trading them in the stock pays nothing: median trade −$13 to +$14 against a $5 round
  trip, and every aggregate total is dominated by four CAR trades on 2026-04-21.
- **Settled.** A burst is a strong marker of a move that already happened (+2.56% vs −1.81%), which
  makes it useful as a *description* of the tape and useless as an entry.
- **Underpowered, sign noted.** Bursts of 3+ are negative at +1 and +5 sessions on the bullish
  side, 40 clusters, CIs touching zero. Worth re-reading as the sample grows, not acting on.
- **Settled.** As a day trade specifically: the excursions are symmetric (+1.79% / −1.84%), so no
  stop-and-target rule can work, and none of six does. Hold-to-close is the best at $3 a trade.
- **Not tested.** Horizons shorter than 15 minutes — the 15-min bar is the finest grid here, and a
  move that lives entirely inside it would not be visible; whether the *option* on a burst pays despite the underlying being flat, which
  `EDGE_TESTS.md` and `REAL_MARKS.md` suggest is mostly convexity and vol; and bursts spanning
  sessions rather than within one.
- **New infrastructure.** `data/badge_flow/` is the first cache of the population the live alerter
  actually screens. Extend it with `python research/sweep_events/fetch_badge_flow.py <start> <end>`;
  anything asking "what would my Slack channel have told me" should read it rather than
  `data/sweep_flow/`, which is ISO and nearly disjoint.

## Running it

```bash
source .venv/bin/activate
python research/sweep_events/fetch_badge_flow.py 2026-10-07 2026-10-10   # extend the cache
python research/sweep_events/alert_bursts.py                             # ~3 min on cached bars
python research/sweep_events/alert_bursts.py --windows 0 300 --primary 300
```
