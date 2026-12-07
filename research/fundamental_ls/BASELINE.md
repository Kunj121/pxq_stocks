# Factor baseline — which fundamentals predicted next-month returns, 2016–2026

Built 2026-10-20 on the modelling universe of `data/fundamental_ls/panel_monthly.parquet`:
members (price ≥ $5, market cap ≥ $300M, 63-day median dollar volume ≥ $2M, a 10-K/10-Q
within 15 months) with a known GICS sector other than Financials, Real Estate and
Utilities, one symbol per filer. 194,659 name-months, 128 month-ends, about 1,500
names a month. Rerun with `python -m research.fundamental_ls.baseline`; tables land in
`out/fundamental_ls/baseline_*.parquet`.

**Method.** The candidate list is the factor literature, not a search over the panel:
with 128 cross-sections a search would mostly find noise. Every signal is oriented so
higher should mean higher return. For each: the monthly Spearman rank correlation with
next-month return (the IC), raw and sector-neutral (both the signal rank and the return
rank demeaned within GICS sector, so a pure sector bet scores zero); the mean IC with a
Newey-West t-statistic (3 lags) and the share of positive months; the top-minus-bottom
decile spread on sector-neutral ranks, three ways (equal-weight means, market-cap
weighted, and the median name in each decile); the mean sector-neutral IC on the two
halves of the sample; and the mean IC by year. Rank-based throughout, so ratio
outliers cannot drive anything. Next-month return is the symbol's own
split-and-dividend-adjusted move to the next month-end; a delisting month is lost.

## Headline table

Sorted by the sector-neutral IC t-statistic. Spreads are per month, in percent.

| signal | family | IC neutral | t | hit | median spread (t) | VW spread (t) | EW spread (t) | IC 2016–21 | IC 2022–26 |
|---|---|---|---|---|---|---|---|---|---|
| roa | quality | 0.028 | 2.75 | 0.59 | 0.9 (2.5) | 0.5 (1.1) | 0.0 (0.0) | 0.018 | 0.041 |
| shareholder_yield | value | 0.027 | 2.55 | 0.57 | 0.5 (1.7) | −0.1 (−0.3) | 0.1 (0.2) | 0.024 | 0.032 |
| roe | quality | 0.022 | 2.52 | 0.61 | 0.4 (1.7) | 0.5 (1.8) | −0.2 (−0.5) | 0.013 | 0.032 |
| operating_margin | quality | 0.026 | 2.49 | 0.62 | 1.0 (2.3) | 0.7 (1.4) | −0.1 (−0.2) | 0.019 | 0.034 |
| net_issuance (−) | investment | 0.025 | 2.43 | 0.55 | 0.8 (2.3) | −0.5 (−1.0) | 0.1 (0.3) | 0.019 | 0.033 |
| roi_market | value | 0.022 | 2.16 | 0.49 | 0.6 (1.5) | −0.4 (−0.8) | −0.2 (−0.3) | 0.008 | 0.040 |
| earnings_yield | value | 0.021 | 2.09 | 0.49 | 0.4 (1.3) | −0.4 (−0.7) | −0.3 (−0.6) | 0.008 | 0.037 |
| fcf_yield | value | 0.022 | 1.93 | 0.54 | 0.5 (1.6) | 0.0 (0.0) | −0.3 (−0.7) | 0.012 | 0.034 |
| ebit_to_ev | value | 0.021 | 1.90 | 0.50 | 0.5 (1.4) | −0.4 (−0.7) | −0.2 (−0.5) | 0.007 | 0.038 |
| cfo_to_price | value | 0.020 | 1.67 | 0.53 | 0.7 (1.9) | −0.1 (−0.1) | 0.0 (0.0) | 0.011 | 0.032 |
| earnings_growth (12m) | change | 0.010 | 1.55 | 0.56 | 0.5 (2.2) | 1.2 (2.9) | 0.4 (1.7) | −0.003 | 0.023 |
| gross_profit_to_assets | quality | 0.012 | 1.53 | 0.54 | 0.7 (2.5) | 0.7 (1.8) | 0.3 (1.0) | 0.014 | 0.011 |
| debt_to_market | value | 0.012 | 1.23 | 0.53 | 0.4 (1.5) | −0.2 (−0.6) | 0.2 (0.6) | 0.013 | 0.011 |
| d_accruals (−) | change | 0.004 | 1.14 | 0.52 | 0.1 (0.3) | −0.3 (−0.5) | 0.0 (0.0) | 0.010 | −0.002 |
| d_gross_profit_to_assets | change | 0.006 | 1.09 | 0.56 | 0.2 (0.9) | 1.1 (1.7) | 0.5 (2.1) | −0.008 | 0.020 |
| momentum_12_1 | price | 0.010 | 0.94 | 0.59 | 0.2 (0.3) | 1.1 (1.4) | 0.5 (1.3) | −0.003 | 0.024 |
| revenue_growth (12m) | change | 0.006 | 0.67 | 0.55 | 0.0 (0.0) | 0.7 (1.2) | 0.3 (1.0) | 0.007 | 0.004 |
| sales_to_price | value | 0.008 | 0.61 | 0.48 | 0.4 (0.9) | −0.2 (−0.5) | 0.2 (0.4) | 0.005 | 0.012 |
| reversal_1m (−) | price | 0.004 | 0.53 | 0.47 | 0.2 (0.8) | −0.5 (−0.8) | 0.2 (0.6) | 0.018 | −0.013 |
| asset_growth (−) | investment | 0.004 | 0.53 | 0.50 | 0.5 (1.5) | 0.1 (0.1) | 0.7 (2.1) | 0.003 | 0.006 |
| d_leverage (−) | change | 0.001 | 0.33 | 0.56 | 0.0 (−0.2) | 0.4 (0.8) | −0.2 (−1.3) | −0.007 | 0.010 |
| d_roe | change | 0.001 | 0.11 | 0.54 | 0.1 (0.8) | 1.0 (3.2) | 0.0 (−0.2) | −0.009 | 0.011 |
| d_operating_margin | change | 0.000 | 0.08 | 0.53 | −0.1 (−0.3) | 0.3 (0.6) | 0.3 (1.0) | −0.011 | 0.013 |
| book_to_market | value | −0.004 | −0.40 | 0.50 | 0.2 (0.7) | 0.1 (0.2) | 0.2 (0.8) | −0.002 | −0.006 |
| d_earnings_yield | change | −0.002 | −0.43 | 0.48 | 0.0 (−0.2) | 0.5 (1.6) | 0.3 (1.2) | −0.013 | 0.009 |
| accruals (−) | quality | −0.006 | −1.08 | 0.49 | −0.2 (−0.8) | 0.3 (0.6) | 0.0 (0.0) | −0.001 | −0.012 |
| leverage (−) | quality | −0.014 | −1.86 | 0.46 | −0.3 (−1.8) | 0.2 (0.5) | −0.1 (−0.6) | −0.014 | −0.014 |
| size (small = high) | price | −0.030 | −2.73 | 0.44 | −0.8 (−2.3) | −0.4 (−0.9) | −0.2 (−0.5) | −0.027 | −0.035 |

(−) marks signals oriented negative: a positive IC for `accruals (−)` means low accruals
earned more. Raw (non-neutral) ICs are within 0.005 of the neutral ones for every
signal; the sector is not what these signals are picking.

## The equal-weight spreads are zero while the ICs are not: the lottery tail

Next-month return by decile for ROA (0 = lowest ROA, 9 = highest), percent per month:

| | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| equal-weight mean | 1.22 | 1.07 | 0.97 | 1.00 | 0.97 | 1.04 | 1.00 | 1.13 | 1.10 | 1.20 |
| cap-weighted mean | 1.17 | 0.98 | 1.47 | 1.14 | 1.34 | 1.16 | 1.15 | 1.19 | 1.08 | 1.68 |
| median name | −0.04 | −0.01 | 0.30 | 0.69 | 0.70 | 0.78 | 0.74 | 0.88 | 0.78 | 0.89 |

The median name climbs cleanly from a loss in the worst decile to +0.9% a month in the
best. The equal-weight mean is U-shaped: the worst decile's average is the highest in
the table. The same shape appears for earnings yield (worst decile: mean 1.31%, median
0.28%) and for size (smallest decile: mean 1.24%, median 0.16%). The bottom of the
ranking — small, loss-making, non-paying names — is a lottery pocket: most of them
lose, a few return +100% in a month, and the mean is carried by the few. A rank
correlation sees the many; an equal-weight decile mean sees the few.

This is the single most important practical finding. An equal-weight long-short that
shorts the bottom decile would be short the lottery, and its mean return would be
eaten by squeezes even though the typical short works. The remedies are known and
compatible: cap-weight or cap-capped weights inside each leg, rank-weighted
portfolios instead of decile extremes, a floor on the short leg (no negative-earnings
or bottom-size-quintile names shorted), and the "halve untrustworthy outliers" sizing
from the earlier project, which the panel's trust flags can drive explicitly.

## Regime

Mean sector-neutral IC by year for the signals that matter:

| | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| roa | −0.03 | 0.02 | 0.01 | 0.02 | −0.03 | 0.11 | 0.05 | 0.06 | 0.04 | 0.01 | 0.05 |
| operating_margin | −0.02 | 0.03 | 0.01 | 0.03 | −0.05 | 0.10 | 0.04 | 0.05 | 0.05 | 0.00 | 0.04 |
| earnings_yield | −0.01 | −0.01 | 0.00 | 0.01 | −0.04 | 0.10 | 0.05 | 0.04 | 0.02 | 0.02 | 0.06 |
| ebit_to_ev | −0.01 | −0.01 | −0.01 | 0.01 | −0.05 | 0.12 | 0.06 | 0.05 | 0.02 | 0.01 | 0.06 |
| shareholder_yield | 0.01 | −0.01 | 0.02 | 0.02 | −0.04 | 0.13 | 0.07 | 0.04 | 0.00 | −0.01 | 0.07 |
| net_issuance (−) | −0.01 | 0.00 | 0.02 | 0.01 | −0.05 | 0.14 | 0.05 | 0.04 | 0.01 | 0.00 | 0.08 |
| book_to_market | 0.03 | −0.05 | −0.02 | −0.03 | 0.00 | 0.06 | 0.03 | −0.03 | −0.05 | 0.00 | 0.02 |
| momentum_12_1 | – | 0.03 | −0.01 | 0.01 | −0.01 | −0.04 | 0.03 | 0.04 | 0.05 | 0.01 | −0.02 |
| size (small = high) | 0.04 | −0.04 | −0.02 | −0.05 | 0.02 | −0.09 | −0.02 | −0.06 | −0.05 | −0.02 | −0.03 |

2016 to 2020 is flat to negative for everything except payout, 2020 is the year every
fundamental signal lost (the loss-makers' rally), and 2021 is the single best year by
a wide margin — the post-vaccine reversal that paid cheap, profitable, cash-returning
names. The second half of the sample carries most of the evidence: ICs of 0.03 to 0.04
in 2022–2026 against 0.01 to 0.02 before. Any thesis has to say what it expects of the
2016–2020 kind of market, because this sample contains four such years and one 2021.

## What is the same bet

Average monthly rank correlation between signals above 0.5:

- **Earnings-based value and profitability are one cluster.** `roi_market` is
  `earnings_yield` (0.98); both sit with `ebit_to_ev` (0.86), `roa` (0.77–0.83),
  `roe` (0.66–0.69) and `operating_margin` (0.61–0.63). Earnings over market capital
  and earnings over book capital rank names much the same way.
- **Cash-flow yields** form a second: `cfo_to_price` with `fcf_yield` (0.81).
- **Payout** a third: `shareholder_yield` with `net_issuance` (0.61).
- **Asset-based value** a fourth: `book_to_market` with `sales_to_price` (0.53) and
  `debt_to_market` (0.56). This is the cluster that did not work.
- `momentum_12_1`, `size`, `accruals`, `asset_growth` and the 12-month changes are
  largely independent of all of the above.

So the 28 rows are closer to six independent bets, which matters for how many
"significant" results to expect by chance: fewer than the 28 would suggest.

## Findings

1. **Profitability predicted returns.** ROA, ROE and operating margin have ICs of
   0.022 to 0.028 with t-statistics of 2.5 to 2.75, positive in about 60% of months,
   and clean median decile ladders. This is the Novy-Marx result and it held
   out-of-sample here.
2. **Earnings-based value predicted returns; book-based value did not.** Earnings
   yield, EBIT to EV, free-cash-flow yield and earnings on market capital all carry
   ICs near 0.02 (t 1.9 to 2.2), nearly all of it from 2021 onward. Book to market is
   zero across the whole sample and sales to price is barely positive. The decade's
   value premium lived in earnings and cash, not in book equity.
3. **Payout predicted returns, and it is the steadiest signal.** Shareholder yield
   (t 2.55) and low net issuance (t 2.43) are the only signals with a positive IC in
   both halves of 2016–2021, and they stayed positive after.
4. **Changes add little beyond levels, with one exception.** Twelve-month earnings
   growth is marginal in rank terms (t 1.5) but has the strongest cap-weighted spread
   in the table (1.2% a month, t 2.9): among large names, improving earnings paid. The
   other ratio changes are indistinguishable from zero.
5. **Accruals, asset growth and leverage did nothing**, and low leverage was if anything
   penalised (t −1.9). Momentum was weak and unstable at the monthly horizon.
6. **Large beat small for the typical name.** Size has the most significant IC in the
   table (t −2.7) with the sign against the small-cap premium; the median smallest
   decile earned 0.16% a month against 1.0% for the largest. Equal-weighting a
   long-short book fights this all sample long.

## Caveats

- 128 months is one regime. ICs of 0.02 to 0.03 with t-statistics of 2.5 clear a
  conventional bar but not the stricter one proposed for factor discovery (t > 3).
  The defence is that none of these were discovered here.
- Costs are not in these numbers; monthly rebalancing of decile extremes turns over
  a lot, and the lottery pocket is where borrow is expensive.
- The delisting month is lost, which biases the short leg up slightly; the lottery
  finding makes that bias smaller than the squeeze risk it sits next to.
- Sector neutrality is on today's GICS, with about a fifth of names inferred from SIC
  codes at lower confidence; the raw ICs agree, so this is not where the result lives.

## What goes into the composite

Carry forward one representative per cluster that worked: profitability (`roa` or
`operating_margin`), earnings-based value (`ebit_to_ev` or `earnings_yield`), payout
(`shareholder_yield`), and `earnings_growth` as the one change signal. Hold size and
momentum as controls rather than signals. Build the book with cap-capped weights and a
floor on the short leg, and report median as well as mean leg returns.
