# The composite long/short, costed — and why it did not pay, 2017–2026

Built 2026-10-20 on the modelling universe (see [BASELINE.md](BASELINE.md)). Rerun with
`python -m research.fundamental_ls.strategy`; tables in `out/fundamental_ls/strategy_*.parquet`.

**Construction.** Composite = mean of the sector-neutral percentile ranks of one
representative per cluster that worked in the baseline — ROA, EBIT to EV, shareholder
yield, 12-month earnings growth (at least three of the four) — residualised each month on
size and momentum so the book is not a size or momentum bet in disguise, then re-ranked.
Top decile long, bottom decile short, dollar-neutral, set at each month-end on
fundamentals filed by then and held one month on split-and-dividend-adjusted returns.
Headline weights are **cap-capped** (market cap clipped at the leg's 80th percentile)
with a **floor on the short leg** (no negative-earnings names, no bottom-size-quintile
names). Costs: 10 bp per side on traded notional and 1% a year on short notional.
117 months of returns, from the first month with a 12-month earnings change (2017-01)
to the last month-end with a forward return (2026-09). SPY over the same months:
15.1% a year, Sharpe 1.0, drawdown −24%.

## Results

Annualised; medians are the median name's monthly return in the leg.

| variant | net | vol | Sharpe | max DD | beta | gross | costs | long | short | long median | short median | turnover |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **composite, capped, short floor** | −2.2% | 10.4% | −0.21 | −35% | −0.05 | −0.2% | 2.0% | 13.2% | 13.4% | 0.6% | 0.9% | 83% |
| same, quarterly hold | +0.8% | 10.1% | 0.08 | −25% | −0.07 | 2.5% | 1.7% | 14.0% | 11.6% | 0.6% | 0.8% | 55% |
| same, no size/momentum controls | 0.0% | 12.1% | 0.00 | −40% | −0.26 | 1.8% | 1.8% | 14.7% | 12.9% | 0.8% | 0.8% | 70% |
| same, tilt ×2 on the extreme vigintile | −2.4% | 11.2% | −0.22 | −39% | −0.10 | −0.4% | 2.0% | 12.8% | 13.2% | 0.6% | 0.9% | 86% |
| same, halve untrusted names | −2.1% | 10.4% | −0.20 | −35% | −0.07 | −0.1% | 2.0% | 13.5% | 13.6% | 0.6% | 0.9% | 84% |
| equal-weight, short floor | −2.9% | 9.2% | −0.31 | −38% | −0.06 | −1.0% | 1.9% | 12.4% | 13.4% | 0.6% | 0.9% | 75% |
| equal-weight, no floor (naive) | −2.5% | 15.7% | −0.16 | −54% | −0.26 | −0.7% | 1.8% | 12.4% | 13.1% | 0.6% | 0.3% | 70% |
| cap-weighted, short floor | −6.6% | 17.6% | −0.37 | −69% | −0.38 | −4.6% | 2.0% | 14.4% | 18.9% | 0.6% | 0.9% | 83% |
| rank-weighted whole cross-section, floor | −1.7% | 6.3% | −0.27 | −29% | −0.01 | −0.1% | 1.7% | 12.3% | 12.4% | 0.7% | 0.8% | 50% |
| rank-weighted, floor, quarterly | −0.9% | 6.1% | −0.15 | −26% | −0.04 | 0.5% | 1.5% | 12.6% | 12.1% | 0.7% | 0.8% | 43% |

Single clusters, same construction as the headline:

| signal alone | net | Sharpe | gross | long alpha vs SPY (t) |
|---|---|---|---|---|
| earnings value (EBIT/EV) | −0.9% | −0.07 | +1.0% | −2.9% (−0.8) |
| payout (shareholder yield) | −2.6% | −0.22 | −0.9% | −5.1% (−1.4) |
| profitability (ROA) | −3.0% | −0.31 | −1.3% | −3.6% (−1.5) |
| earnings growth | −3.5% | −0.41 | −1.2% | −6.3% (−2.0) |
| book to market (the dead-value control) | −4.7% | −0.58 | −2.9% | −6.2% (−1.9) |

Headline book by year, sums of monthly returns:

| | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|
| long | 18.5 | −4.0 | 7.2 | 23.8 | 17.4 | 9.8 | 8.3 | 16.0 | 13.2 | 18.7 |
| short | 22.5 | −4.5 | 18.1 | 31.9 | 13.5 | 0.0 | 11.5 | 17.7 | 11.6 | 8.1 |
| net | −6.0 | −1.5 | −12.8 | −10.2 | 2.0 | 7.6 | −5.3 | −3.5 | −0.2 | 9.0 |

## Reading

**The book did not make money, in any construction.** Gross runs from −4.6% to +2.5% a
year; net from −6.6% to +0.8% after costs of 1.5–2% a year; Sharpe between −0.6 and
+0.1. The only variant above zero net is the quarterly hold, and only because it trades
less. This is not a close call that a parameter would rescue.

**Where the baseline's edge went.** The baseline's rank correlations were real, but
their decile spreads lived in the loss-making, small-cap pocket whose median name loses
and whose mean is a lottery. The floor that keeps the book out of that pocket — because
an equal-weight short of it drew a 54% drawdown and negative beta of −0.26 in the naive
row — also removes most of the short-side alpha. With the floor, the short leg is
mediocre-but-profitable names, and its median return (0.9% a month) beats the long
leg's (0.6%). The signal says "avoid the worst"; a dollar-neutral book needs "the
mediocre will underperform the good", and in this decade they did not.

**Both legs rose 12–14% a year.** Dollar-neutral removes beta, and this was a decade in
which beta paid 15% a year with a Sharpe of 1.0. The spread is a small difference
between two large numbers, and two years — 2019 and 2020, when the loss-makers' rally
lifted exactly the names the composite scores lowest — cost 23 points on their own.
That is the regime risk the baseline's by-year table already showed.

**The long legs did not beat the index either.** Every long leg has negative alpha
against SPY, from −2% to −6% a year, with t-statistics up to −2. A sector-neutral,
cap-capped decile of good fundamentals lagged a cap-weighted index whose return was
concentrated in mega-cap growth. The one variant that lets size and momentum back in
(no controls) has the best long leg, 14.7% with alpha +0.8%.

**The validity check passed.** Book to market, the cluster the baseline said was dead,
is the worst row (net −4.7%, t −1.7). The framework can tell a bad signal from a good
one; what it cannot do is turn a 0.02 rank correlation into a tradable spread without
the pocket it refuses to short.

**Position-sizing ideas from the old project change nothing.** Doubling the extreme
vigintile and halving untrusted names move the headline by ±0.2% a year. The sizing
is not where the problem is.

## The guidance sleeve, and the two books together

Added 2026-10-26, after the guidance event study ([GUIDANCE.md](GUIDANCE.md)) found that
guidance relative to consensus is the strongest signal in the project. Because only about
a third of the modelling universe carries a guidance line in any month, it is built as a
**separate dollar-neutral book**, not a composite component: long every covered name
whose latest guidance within 92 days came in above consensus, short those below,
equal-weight, monthly, same costs (10 bp a side, 1% a year borrow).

| variant | net | vol | Sharpe | t | hit | max DD | beta | alpha (t) | turnover | names L/S | +ve years |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **guidance sleeve** (every covered name, 92d) | +3.3% | 5.9% | **0.55** | 2.04 | 64% | **−7.4%** | 0.04 | +2.7% (1.63) | 1.1× | 240 / 212 | **10/11** |
| sleeve, cap-capped weights | +3.6% | 6.3% | 0.57 | 2.13 | 60% | −10.4% | 0.09 | +2.1% (1.41) | 1.1× | 240 / 212 | 9/11 |
| sleeve, quarterly hold | +2.3% | 5.7% | 0.41 | 1.47 | 58% | −7.1% | 0.06 | +1.4% (0.84) | **0.9×** | 237 / 213 | 10/11 |
| sleeve, size rule (long mid+small, short large+mid) | +3.5% | 8.6% | 0.41 | 1.39 | 56% | −16.6% | 0.14 | +1.4% (0.56) | 1.2× | 140 / 153 | 7/11 |
| sleeve on the verb (raised vs cut) | +5.8% | 9.8% | 0.59 | 1.76 | 56% | −9.2% | −0.00 | +5.8% (1.64) | 1.4× | 146 / 48 | 8/11 |
| sleeve, 1-month lookback | −0.3% | 9.4% | −0.03 | −0.10 | 52% | −29.9% | 0.02 | −0.6% (−0.21) | **3.7×** | 97 / 85 | 6/11 |

**Both refinements the event study suggested cost money in portfolio form.**

- *The size rule.* The event study showed the 60-session drift after above-consensus
  guidance was +6.1 pp in small names against +0.4 in large. Restricting the legs that way
  raised volatility from 5.9% to 8.6% and beta from 0.04 to 0.14 for no extra alpha, and
  cut the positive years from ten to seven. That drift was a *mean* carried by a few
  names — the same skew that broke the composite's short leg. A rank correlation and a
  portfolio are not the same bet.
- *The one-month lookback.* Sharper per name, but turnover triples to 3.7× a month and
  10 bp a side becomes 5.4% a year of costs, which is the whole edge. The quarter's
  lookback is not a compromise, it is what makes the signal tradable.

The plain construction is the one to trade: 5.9% volatility, the shallowest drawdown in
the project at −7.4%, near-zero market beta, and positive in ten of eleven years — only
2020 loses, at −2.2%. Cap-capping the weights is a coin-flip variant (higher return,
lower alpha, deeper drawdown); the quarterly hold trades 20% less for 1 point less return.

**The verb sleeve looks better and is not.** Long names that raised guidance, short those
that cut, returns +5.8% a year at Sharpe 0.59 — the best headline number here. But its
volatility is 9.8%, its short leg averages only 48 names, it is positive in eight of
eleven years, and 2023 and 2024 alone contribute +21% each while 2016, 2018 and 2020 lose
4 to 7%. That is a concentrated bet whose record is two good years, against a
vs-consensus book that earns less in a straighter line. The event study said the same
thing: the verb's drift was +1.1 pp at t 2.2, the consensus comparison's +1.9 pp at t 6.8.

### Side by side with the fundamentals book

Each dollar-neutral, at equal capital, against the composite's best variant
(quarterly hold):

| book | net | vol | Sharpe | t | hit | max DD | beta | alpha | alpha t |
|---|---|---|---|---|---|---|---|---|---|
| composite only | +0.8% | 10.1% | 0.08 | 0.26 | 50% | −25.0% | −0.07 | +1.9% | 0.57 |
| sleeve only | +3.3% | 5.9% | 0.55 | 2.04 | 64% | −7.4% | 0.04 | +2.7% | 1.63 |
| 50/50 | +2.0% | 4.8% | 0.42 | 1.39 | 55% | −11.0% | −0.02 | +2.3% | 1.60 |

Growth of $1 over the 127 months: sleeve 1.39, blend 1.22, composite 1.03, SPY 4.39.

The two books' monthly returns correlate **−0.32**, so the blend halves volatility against
the composite alone and keeps most of the alpha. But the blend's return is the average of a
good book and a flat one: on this evidence the sleeve carries it, and the honest allocation
is weighted toward the sleeve rather than 50/50.

### How much of this to believe

- The primary evidence is the signal's information coefficient: +0.02 with a Newey-West
  t of 3.7 over 127 months and a 69% hit rate (GUIDANCE.md). That is a cleaner statistic
  than any backtest here because it does not depend on portfolio choices.
- The sleeve's own t of 2.0 is lower because a ±1 bucket book is noisier than a rank
  correlation, and because six constructions were tried on the same sample. The *best of
  six* carrying a t of 2.0 is weak evidence on its own; what makes it credible is that the
  signal was specified before the book was built, and that the two variants chosen on prior
  reasoning (size rule, short lookback) both failed — a sample that was being overfitted
  would have confirmed them.
- The sleeve is long 240 and short 212 names a month out of about 1,500, turning over
  1.1× a month. At that breadth the 10 bp a side assumed here is the right order for
  liquid US names but the short leg's borrow is the number to check against a real
  prime broker before sizing it.
- Everything is 2016–2026. The defence of the signal is the post-announcement-drift
  literature, not a holdout.

## Macro conditioning

State read at the month-end the book was set (so known at the time); annualised mean
net return of the headline book and the single clusters in and out of the state.

| state | months in / out | composite in | composite out | diff (t) | earnings value diff (t) | payout diff (t) |
|---|---|---|---|---|---|---|
| ten-year yield rose over the prior 3 months | 70 / 47 | +1.8% | −8.1% | +9.9% (1.6) | +14.5% (1.9) | +12.2% (1.9) |
| Baa spread widened over the prior 3 months | 44 / 73 | −2.3% | −2.1% | −0.3% (0.0) | +0.9% (0.1) | +1.2% (0.2) |
| curve inverted (10y − 2y < 0) | 25 / 92 | +0.9% | −3.0% | +3.9% (0.6) | −0.7% (−0.1) | +6.8% (1.0) |
| VIX above its expanding median | 76 / 41 | −4.5% | +2.2% | −6.7% (−1.0) | −1.2% (−0.2) | +3.9% (0.5) |

The one pattern with any size is rising rates: the composite earned +1.8% a year when
the ten-year had risen over the prior quarter and lost 8.1% when it had fallen, and
earnings value and payout show the same ten-to-fifteen-point gap. The direction fits
the story that long-duration growth names, which score worst on cheapness and payout,
suffer when discount rates rise. The t-statistics are 1.6 to 1.9: the sample holds two
rate cycles, and "rates rising" is largely 2021–2023, which is also the one value
rebound in the data. This is a hypothesis the sample suggests, not one it tests.
Credit spreads and the curve say nothing; high VIX is mildly bad for the book.

## What this means for the thesis

0. **The one thing that did work is the guidance sleeve**, above: +3.3% a year net,
   Sharpe 0.55, −7.4% worst drawdown, near-zero beta, uncorrelated with the fundamentals
   book. Not a fundamentals signal at all — it is management telling the market its
   number was wrong, and the market taking a quarter to finish believing it.
1. **An unconditional fundamentals long/short on US equities did not work in
   2017–2026**, on this universe, with costs, under any of ten constructions. A thesis
   that says "buy cheap profitable payers, short the opposite" has to explain 2019 and
   2020 and a decade of negative long-leg alpha.
2. **The edge the data do show is in avoiding the lottery pocket, not in shorting it.**
   Loss-making, small, non-paying names have a losing median and a few explosive
   months. Avoiding them is a screen for a long book, and worth something there; trying
   to short them is the 54% drawdown.
3. **The macro angle is the live question and this sample cannot answer it.** The
   composite paid when rates rose and lost when they fell, but that is one and a half
   cycles. The fundamentals panel reaches back to 2010; only Alpaca's 2016 price floor
   stops the test from covering 2011–2015, which held another value drawdown and a
   different rate regime. Extending the price history is the single change that would
   turn this from a suggestion into evidence, and it is a data-sourcing question, not a
   modelling one.
4. **Costs matter at the margin they are at.** With gross near zero, 1.5–2% a year of
   trading and borrow is the difference between the best and worst rows. Quarterly
   holding and rank-weighting halve turnover; that is the right default for any
   follow-up.

## Files

- `strategy.py` — `Config`, `composite`, `leg_weights`, `backtest`, `stats`, variants;
  `SleeveConfig`, `size_bucket`, `sleeve_weights`, `combine`, `load_frame`, `run_sleeves`.
- `macro.py` — FRED and Cboe loaders (cached under `raw/`), `states`, `conditional`.
- `out/fundamental_ls/strategy_summary.parquet`, `strategy_returns.parquet` (monthly net
  by variant plus SPY), `strategy_headline_monthly.parquet` (legs, costs, medians),
  `strategy_macro_states.parquet`, `strategy_macro_conditional.parquet`,
  `strategy_combined_returns.parquet` (composite, sleeve and the blend, monthly).
