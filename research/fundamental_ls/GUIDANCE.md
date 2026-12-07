# Guidance changes and what the price did next

Pilot on the 50 largest S&P 500 names built 2026-10-21; the full modelling universe
2026-10-25 (section "Wide sample"). Rerun with `python -m research.fundamental_ls.guidance
--universe model --no-pull` (`--top 50`, `--symbols A,B`; drop `--no-pull` to refresh the
cache). Tables in `out/fundamental_ls/guidance_*_{top50,model}_{spy,sector}.parquet`;
headlines cached under `data/fundamental_ls/news/<SYMBOL>.parquet`.

## Source and method

Guidance is text in the earnings release, not an XBRL number, so the panel cannot carry
it. Benzinga writes it as structured one-liners and Alpaca serves Benzinga's archive from
2016 on the same REST credentials as the bars (historical lane; nothing reaches an order):

> WEX Raises FY2018 EPS Guidance from $7.30-7.70 to $7.75-8.15 vs $7.68 Est
> Apple Sees Q1 Sales $84B-$87B vs $85.3B Est.
> Home Depot Reiterates FY24 Outlook: GAAP EPS $15.26 vs $15.32 Est

**Restricted pull.** Each filer's earnings 8-Ks (Item 2.02) in the cached SEC submissions,
including the older-filings archives the main file names, give the release dates; only the
three days around each are fetched. 50 names × 43 releases on average = 2,190 windows,
54,444 headlines, about four minutes. Exxon furnishes results under a different item and
GE Vernova is new, so those two have 1 and 9 windows.

**Parser.** Verb → direction (raise, lower, reaffirm, withdraw, or a new "sees" level),
metric (EPS, revenue, other), period, and where stated the new range, the prior range and
the consensus. 2,873 guidance lines, 43% with a consensus, 10% with a prior range,
collapsed to 1,842 company-days: 1,214 new levels, 348 raises, 173 reaffirmations,
91 cuts, 10 mixed, 6 withdrawals, spread evenly across 2016–2026.

**Event study.** A headline reaches the first session that can trade on it (pre-market:
that day; after the open: the next). Abnormal return = the name's return minus SPY's, on
the reaction day and summed over the following 5, 20 and 60 sessions. **The baseline
matters:** these are today's 50 largest names, which became large by outperforming — their
unconditional 60-session abnormal return is +2.9%, so every event category drifts up. All
drift numbers below are in excess of that baseline, from 27,150 reference windows on the
same names.

## Results

Reaction day and drift in excess of the names' own drift, percentage points. The t-stat
is for the excess; events cluster in earnings seasons, so treat t as generous.

| group | n | reaction day | t | next 20 sessions | t | next 60 sessions | t |
|---|---|---|---|---|---|---|---|
| guidance **raised** | 347 | +0.94 | 3.0 | −0.25 | −0.6 | −0.99 | −1.4 |
| guidance **cut** | 91 | −1.78 | −4.0 | −0.74 | −0.6 | −3.24 | −2.0 |
| reaffirmed | 173 | −0.37 | −1.1 | −1.55 | −3.1 | −0.49 | −0.5 |
| new level, no verb | 1,214 | +0.24 | 1.3 | +0.14 | 0.6 | +0.44 | 1.0 |
| withdrawn | 6 | +0.19 | 0.2 | −1.25 | −0.3 | −6.18 | −1.8 |
| new guidance **above consensus** | 598 | +1.47 | 5.1 | +0.46 | 1.3 | +1.68 | 2.6 |
| new guidance **below consensus** | 356 | −1.75 | −4.6 | −0.46 | −1.1 | −1.15 | −1.5 |
| in line | 61 | +0.14 | 0.2 | −0.15 | −0.2 | −0.65 | −0.4 |
| no consensus stated | 826 | +0.13 | 0.7 | −0.49 | −1.6 | −1.00 | −2.1 |

Spreads over 60 sessions: above minus below consensus **+2.8 pp (t 2.9)**; raised minus
cut +2.3 pp (t 1.3).

## Reading

1. **The reaction day is where a raise is paid.** A raise is worth about +1 point against
   the market on the day, a cut about −1.8, and guidance set above or below consensus
   ±1.5 to 1.75 — all at t of 3 to 5. None of that is capturable at a monthly rebalance.
2. **A raise does not drift; a cut does.** After a raise the name does nothing special for
   the next three months (−1 pp, within noise). After a cut it keeps underperforming by
   about 3 points over 60 sessions (t −2.0, 91 events). The asymmetry is the familiar
   one: bad news is under-reacted to.
3. **"Above consensus" drifts where "raised" does not.** The verb says what management
   did to its own number; the consensus comparison says whether the market's number was
   beaten. The latter carries a +1.7 pp drift over 60 sessions (t 2.6) and a 2.8 pp spread
   against below-consensus guidance (t 2.9). For a monthly strategy this is the usable
   piece: guidance relative to consensus, not the verb.
4. **Magnitudes are mega-cap magnitudes.** These are the most-covered names in the
   market; the literature's post-announcement drift is larger in small names with less
   coverage, and the parser's coverage of them is untested. A 2.8 pp quarterly spread on
   mega-caps is modest but it is the first drift signal in this project with a t near 3.

## Caveats

- 50 names chosen by today's size: survivorship is corrected by the baseline row but the
  sample is still "winners".
- Abnormal return is against SPY only, not the sector; a sector-relative version is a
  one-line change once the study is run on the modelling universe.
- Events overlap in time (earnings seasons), so the t-stats assume more independence than
  there is. The 60-session windows of a company's successive quarters also overlap.
- 57% of guidance lines state no consensus, and 90% no prior range; the verb is the only
  direction for those. Benzinga's wording has changed over the decade; the parser's
  tests cover the forms seen, not every form.
- Benzinga timestamps are the headline's, which can lag the release by minutes; a release
  minutes before the close would be assigned to the next session when the market already
  traded it. Rare at this size.

## Wide sample: every name ever in the modelling universe

3,038 names, 516,069 headlines around 91,000 earnings releases (the pull took 39 hours:
Alpaca throttles the news endpoint well below the pilot's pace), 51,152 guidance lines on
40,015 company-days: 25,327 new levels, 6,807 raises, 5,105 reaffirmations, 2,424 cuts,
212 withdrawals. 63% of lines state a consensus, 17% a prior range.

**A caution that changes how to read the table.** In a 3,000-name equal-weight universe
the mean return is skew-inflated: the unconditional 60-session abnormal return of these
names against SPY has a mean of +3.4 pp and a median of −0.4 pp, because a few small names
return +100% in a quarter. So "excess over the baseline" on means misleads (every event
group looks like it underperforms by 3 to 4 points), and the sector-relative version,
which subtracts an equal-weight sector mean, makes the typical name look like it drifts
down after any announcement. The clean statistics are the **spreads between opposite
groups**, where the skew cancels, reported on means and medians both.

Abnormal return against SPY, percentage points:

| spread | reaction day | next 5 | next 20 | next 60 |
|---|---|---|---|---|
| above minus below consensus (12,669 vs 11,974), mean | +6.1 (t 44) | +0.35 (t 3.8) | +0.79 (t 4.9) | +1.91 (t 6.8) |
| same, median | +4.4 | +0.18 | +0.70 | +1.06 |
| raised minus cut (6,801 vs 2,423), mean | +9.0 (t 33) | +0.17 (t 0.9) | +0.72 (t 2.3) | +1.12 (t 2.2) |
| same, median | +5.7 | −0.05 | +0.21 | +0.76 |

The above-minus-below 60-session spread is positive in every year of the sample, from
+1.0 in 2018 and 2020 to +3.5 in 2026.

By size tercile at the prior month-end, 60-session abnormal return against SPY after
guidance above consensus: large +0.4 (t 2.0, n 7,574), mid +1.0 (t 2.7, n 4,204),
**small +6.1 (t 3.7, n 652)**; below consensus: large −1.1 (t −5.7), mid −1.2 (t −3.1),
small −0.2 (t −0.1). The drift lives in small names after good news, the reaction is
largest there too (+6.7 on the day), and the pilot's mega-cap numbers were the floor.

**As a monthly signal**, scored exactly like the baseline signals — the sign of the latest
guidance versus consensus within the past 92 days, on the modelling universe, about
490 names a month (a third of it):

| signal | names/month | IC raw | t | IC sector-neutral | t | hit rate | +1 minus −1 next-month return |
|---|---|---|---|---|---|---|---|
| guidance vs consensus | 490 | +0.022 | 3.7 | +0.020 | 3.6 | 69% | +0.47% a month (t 3.5) |
| guidance direction (raised vs cut) | 271 | +0.026 | 2.6 | +0.025 | 2.4 | 65% | +0.33% (t 0.9) |

The spread is positive in every year, weakest in 2020 (+0.03%) and strongest in 2024
(+0.88%). This is the first signal in this project with a t-statistic above 3.5 and a
hit rate near 70%, and it is a different kind of information from the ratios: not what
the business earns or costs, but whether management just told the market its number was
too low.

**Caveats specific to the wide sample.** Benzinga's coverage thins with size, so the
small-cap tercile is the names it chose to cover; 46 of 3,038 names had no headline at
all. The verb-only lines (37%) carry no consensus and are weaker. Events overlap in
earnings seasons, and successive quarters' 60-session windows overlap, so the event-study
t-statistics are generous; the monthly-signal t-statistics are Newey-West on 127 months
and are the ones to trust.

## Using it in the trading model

Three ways, in the order to try them.

**1. A separate sleeve beside the fundamentals book, not folded into the composite.**
Only a third of names carry a guidance line in any month, so ranking the whole universe on
it is meaningless. **Built and backtested 2026-10-26** — the tables are in
[STRATEGY.md](STRATEGY.md) § "The guidance sleeve". Long every covered name whose latest
guidance within 92 days came in above consensus, short those below, equal-weight, monthly:

| | |
|---|---|
| net return, after 10 bp a side and 1% borrow | +3.3% a year |
| volatility / Sharpe / t | 5.9% / 0.55 / 2.04 |
| worst drawdown | −7.4% (the shallowest in the project) |
| market beta / alpha | 0.04 / +2.7% a year (t 1.6) |
| positive years | 10 of 11 (only 2020 loses, −2.2%) |
| correlation with the fundamentals composite | −0.32 |
| book | long 240, short 212 names, 1.1× turnover a month |

**2. The two refinements this study suggested both cost money in portfolio form.** This is
the part worth remembering. Restricting the legs by size, which the +6.1 pp small-cap drift
below seemed to argue for, raised volatility to 8.6% and beta to 0.14 for no extra alpha
and cut the positive years to seven of eleven: that drift is a *mean* carried by a few
names, the same skew the composite's short leg ran into. And a one-month lookback, which is
sharper per name, triples turnover to 3.7× a month and 5.4% a year of costs, which is the
whole edge. An event study measures a signal; it does not measure a portfolio.

**3. The verb sleeve is the trap.** Long raisers, short cutters returns +5.8% a year at
Sharpe 0.59, the best headline number — on 9.8% volatility, a 48-name short leg, eight
positive years of eleven, and +21% in each of 2023 and 2024 against losses in 2016, 2018
and 2020. Guidance versus consensus earns less in a straighter line, which is what the
event study predicted (drift t 6.8 against 2.2).

**4. A tilt inside the composite is still untested.** Adding it as a fifth component so
covered names move a few ranks is cheap to try with `strategy.Config(components=...)`, but
it blurs attribution, and the sleeve result above makes the separate book the better home.

**Live plumbing.** The historical lane pulled the same Alpaca news feed the live one
serves, and `parse_headline` does not care whether a headline is from 2018 or this
morning. A daily job polls `/v1beta1/news` for new guidance lines, classifies them
against the consensus in the headline, maps each to the next session (`reaction_session`)
and updates the signal; the droplet that runs the sweep alerts is the natural home, with
a Slack post per event. Execution stays in the Robinhood lane per the repo's routing
rule. The point-in-time discipline is unchanged: a headline is usable the session after
its timestamp.

**Before putting money on it.**

- ~~Re-run the costed book with the sleeve as a variant~~ — done, above.
- ~~Confirm the one-month versus three-month lookback~~ — done: one month loses to costs.
- Watch 2020, the only year the monthly spread went to zero (+0.03%) and the only losing
  year for the sleeve.
- Six constructions were tried on this sample; the best carries t 2.0. The signal's own
  t 3.7 information coefficient is the stronger evidence, and the fact that the two
  refinements chosen on prior reasoning both *failed* is what argues against overfitting.
- Treat the small-cap long side as the piece most exposed to Benzinga's coverage choices
  and to borrow and liquidity in practice; the Sharpe above is equal-weight and gross.
- The signal was measured on 2016–2026, the same sample as everything else here. Its
  defence is the post-announcement-drift literature, not a holdout.

## What this enables

- `guidance_vs_consensus` is now a scored signal (above); the next step is adding it to
  the composite, where its 490-name coverage means it tilts a third of the book rather
  than ranking all of it, and testing it with a 1-month lookback and interactions with
  size.
- The press-release date as the panel's availability date: Benzinga's "Reports Q1 EPS …
  vs … Est" headlines sit in the same cache, which gives option 2 from the point-in-time
  discussion without parsing 8-K items.
- The cache now covers the modelling universe; a refresh is incremental (new release
  windows only).

## Files

- `guidance.py` — `earnings_dates`, `fetch_submission_archives`, `pull`, `parse_headline`,
  `parse`, `daily_events`, `daily_returns`, `abnormal_returns` (SPY or sector-relative),
  `event_study`, `unconditional`, `attach_size`, `summarise`, `monthly_signal`.
- `out/fundamental_ls/guidance_events_<tag>.parquet` (every parsed line),
  `guidance_days_<tag>.parquet` (one row per company-day with the label),
  `guidance_study_<tag>_{spy,sector}.parquet` (per-event abnormal returns, size tercile,
  plus the unconditional reference rows), `guidance_summary_<tag>_*.parquet`,
  `guidance_signal_<tag>.parquet` (the monthly signal on the modelling universe).
