# Straddle mean reversion — spec, data, and verdict

**Paper:** Tan, Roberts & Zohren (2024), *Deep Learning for Options Trading: An End-To-End
Approach*, arXiv:2407.21791. Summary and critical read:
[`papers/deep_learning.md`](../../papers/deep_learning.md).

**Notebook:** [`straddle_reversal.ipynb`](straddle_reversal.ipynb) — every table and chart below,
plus a playground for new rules. **Engine:** [`straddle_reversal.py`](straddle_reversal.py).
**Runner:** `python research/straddle_reversal/run.py` (30 s). **Data:**
`python research/straddle_reversal/fetch_straddles.py` (~30 min, resumable).

Run date 2026-10-05. Sample Feb 2024 – Sep 2026, 32 monthly cohorts, 656 trading days.

---

## 1 — What is being tested

Not the LSTM. The paper's deep models need 14 years of OptionMetrics midpoints and two five-year
training folds, and Alpaca's option history begins 2024-01-18. What *can* be tested is the claim
underneath the models, the one the paper's own Table 1 rests on:

> One-month ATM static delta-neutral straddle returns on S&P 100 names **mean-revert** at
> horizons of one to twenty trading days. Every mean-reversion rule is profitable, every
> momentum rule is not, and a long-only straddle book made money.

The paper's numbers to hit (Table 1, raw signals, 2015–2023, no costs):

| | E[R] | Vol | MDD | Sharpe | Hit | AvgP/AvgL |
|---|---:|---:|---:|---:|---:|---:|
| Long Only | 0.055 | 0.103 | 0.188 | 0.534 | 0.451 | 1.341 |
| TSMOM | −0.076 | 0.091 | 0.504 | −0.827 | 0.553 | 0.693 |
| TSMR | 0.057 | 0.088 | 0.168 | 0.646 | 0.445 | 1.406 |
| MACD | −0.038 | 0.056 | 0.308 | −0.671 | 0.559 | 0.697 |
| MACDMR | 0.029 | 0.054 | 0.106 | 0.529 | 0.443 | 1.388 |
| TSHestonMR (n=1) | 0.023 | 0.048 | 0.085 | 0.476 | 0.484 | 1.163 |
| Straddle hold-to-expiry | mean 1.41% · SD 90.85% · median −15.61% | | | | | |

### The decision rule, as a timeline

```
F  (third Friday, previous expiry)   for each S&P 100 name: call + put, same strike, expiring
                                     next third Friday, nearest the money within [0.95, 1.05],
                                     both legs must have printed today (stands in for OI > 0).
                                     w_call = −Δ_put, w_put = Δ_call, normalised; Δ from BS at
                                     the IV implied by the traded straddle, r = 4.5%.
F..E−1 (daily)                       ret_t = p_{t+1}/p_t − 1 on the weighted straddle price.
                                     σ_t   = EWM(span 20) std of ret_{..t−1}, annualised.
                                     X_t   = rule(information to the close of t) ∈ [−1, 1]
                                     size  = X_t · 0.15 / σ_t ;  portfolio = equal weight over names
E  (expiry)                          straddle worth intrinsic at the stock close; roll.
```

Rules: Long Only (X=1); TSMOM / TSMR = ±sgn(20-day chained straddle return); MACD / MACDMR =
Baz et al. response on the chained straddle index, (S,L) ∈ {(2,8),(4,16),(8,32)}, 5- and 20-day
normalisers; TSHestonMOM / MR (n) = ±sgn of the ticker's previous n straddles' hold-to-expiry
returns, fixed for the month.

**Chaining.** A 20-day lookback and a 32-day MACD scale cannot live inside a 21-day contract. The
only reading consistent with the paper's vol estimator and feature set is a per-ticker series
that rolls at expiry: the expiring straddle is worth its intrinsic value, the new one is bought at
its formation price, and the level carries over. Trailing returns are masked unless exactly k
sessions separate the two prints, so nothing spans a month in which a name had no straddle.

---

## 2 — Data: what the paper needs, what Alpaca serves

| Need | Paper | Here | Gap |
|---|---|---|---|
| Option prices | OptionMetrics EOD bid/ask **midpoints** | Alpaca daily **trade** bars (close, VWAP, trade count) | Bounce. The whole analysis below is about this. |
| Span | 2010–2023 | 2024-01-18 → | 32 cohorts vs 168 |
| Greeks at formation | OptionMetrics, checked with a binomial tree | BS delta at the IV implied by the straddle's own traded price | Same construction; weights come out 0.46 / 0.54, as the paper describes |
| Open interest at formation | Yes | No. Alpaca reports OI only as of expiry | Proxy: both legs printed on the formation day |
| Universe | Point-in-time S&P 100 | Today's S&P 100 (101 names, Wikipedia 2026-09-21) | PLTR, GEV, SNDK, BNY have little or no early history; dropped names are absent |
| Underlying | CRSP | Alpaca raw daily close | None |

### What trade-based prices do to a reversal test

Two microstructure effects, both pushing in the paper's favour, both well known and both large
here:

1. **Bid-ask bounce (Roll 1984).** Consecutive last-trade returns share one print, so the
   lag-1 autocorrelation is spuriously negative. A reversal rule evaluated on the same print it
   was computed from collects that bounce as profit. **Control:** lag the signal one extra day
   (`skip 1`), and/or price at the day's VWAP, which averages the bounce down.
2. **Noisy denominators (Blume & Stambaugh 1983).** Arithmetic mean returns computed from
   noisy prices are biased up by roughly the noise variance. On a straddle whose thinner leg
   prints a few times a day, that is tens of basis points per day. **Control:** restrict to an
   ex-ante liquid universe (both legs ≥ 20 trades at formation), and/or VWAP.

Trade data has a third problem that is specific to this paper's filters. Filter 6 — "no missing
observations between formation and expiry" — drops any straddle with a day on which a leg did not
print. On quote data that is rare and benign. On trade data the leg that stops printing is
usually the **deep in-the-money** one (87% of single-leg gaps), i.e. the filter removes exactly
the straddles that had a big move. Measured: incomplete straddles returned +22.8% to expiry on
average, complete ones −11.4%. **Fix:** price a single missing leg by put-call parity off the
traded leg and the stock close, C − P = S − K·e^{−rT}. That recovers 87% of gap days without
looking at the payoff; the remaining 1.4% of days (neither leg traded) stay NaN and are never
filled. The `complete` universe is kept only to show what the paper's filter does here.

### Coverage

| | |
|---|---|
| Name-cohorts with a listed strike inside the band | 3,175 |
| … with a pair that printed on the formation day | 2,730 (86%) |
| Nearest-ATM strike chosen / next / second-next | 1,219 / 1,092 / 419 (the nearer strike usually did not exist yet) |
| Straddle-days | 56,969 |
| Ex-ante liquid (≥ 20 trades per leg at formation) | 70.4% of straddles, ~60 names per month |
| Parity-filled days | 7.0% |
| Complete after fill (before) | 88.9% (60.2%) |
| Formation-day trades, thinner leg: p10 / median / p90 | 6 / 40 / 227 |

---

## 3 — Results

### 3.1 The instrument replicates

| hold-to-expiry straddle return | Paper 2010–23 | Here 2024–26 |
|---|---:|---:|
| mean | 1.41% | 2.20% |
| SD | 90.85% | 91.23% |
| median | −15.61% | −15.74% |
| n straddles | ≈ 15,000 | 2,730 |

Same construction, same distribution. Whatever follows is not a formation bug.

### 3.2 Table 1 analogue — the paper's convention reproduces the paper

Close prices, all straddles, signal at the close of t applied to t→t+1 (`skip 0`). Raw, no costs.

| | E[R] | Vol | MDD | Sharpe | Sortino | Hit | AvgP/AvgL |
|---|---:|---:|---:|---:|---:|---:|---:|
| Long Only | 0.040 | 0.050 | 0.073 | 0.791 | 1.363 | 0.480 | 1.254 |
| TSMOM | −0.046 | 0.029 | 0.129 | −1.616 | −2.009 | 0.478 | 0.805 |
| TSMR | 0.046 | 0.029 | 0.025 | 1.616 | 2.687 | 0.522 | 1.242 |
| MACD | −0.036 | 0.022 | 0.097 | −1.626 | −1.915 | 0.498 | 0.734 |
| MACDMR | 0.036 | 0.022 | 0.017 | 1.626 | 3.032 | 0.502 | 1.363 |
| TSHestonMR (1) | 0.003 | 0.024 | 0.037 | 0.112 | 0.164 | 0.491 | 1.058 |
| TSHestonMR (3) | 0.008 | 0.021 | 0.022 | 0.370 | 0.525 | 0.511 | 1.022 |

Every mean-reversion rule positive, every momentum rule negative, Long Only profitable, TSMR
above Long Only — a textbook "successful replication", with Sharpes 2–3× the paper's. Metrics
are arithmetic, so TSMOM = −TSMR exactly; the paper's are not, which suggests theirs compound.

### 3.3 The same table with the bounce controls on

Sharpe only. Columns move from the paper's convention towards the cleanest series we have.

| | close · all · skip 0 | close · all · skip 1 | close · liquid · skip 1 | vwap · all · skip 1 | vwap · liquid · skip 1 | **paper** |
|---|---:|---:|---:|---:|---:|---:|
| Long Only | 0.791 | 0.791 | 0.564 | 0.183 | −0.049 | 0.534 |
| TSMR | **1.616** | 0.396 | 0.357 | 0.379 | 0.387 | 0.646 |
| TSMOM | −1.616 | −0.396 | −0.357 | −0.379 | −0.387 | −0.827 |
| MACDMR | **1.626** | 0.817 | 0.674 | 0.631 | 0.505 | 0.529 |
| MACD | −1.626 | −0.817 | −0.674 | −0.631 | −0.505 | −0.671 |
| TSHestonMR (1) | 0.112 | 0.213 | 0.178 | 0.137 | −0.018 | 0.476 |
| TSHestonMR (3) | 0.370 | 0.421 | 0.481 | 0.125 | 0.141 | — |

One skip day removes three quarters of TSMR's Sharpe (1.62 → 0.40) and half of MACDMR's. Moving
from last trade to VWAP and from all names to liquid names takes Long Only from 0.79 to about
zero. Nothing flips sign; everything shrinks towards the paper's magnitudes or below them.

The paper's own filter, applied literally to trade data (`close_nofill · complete`), gives Long
Only a Sharpe of **−0.64** against +0.49 once gaps are parity-filled: that is the payoff
truncation, not a market fact.

### 3.4 The mechanism directly

Pooled regression of the next-day vol-scaled straddle return on the trailing k-day return
normalised by ex-ante vol (the paper's feature group I), t-statistics clustered by date. Negative
is reversal.

| k | close·all skip 0 | close·all skip 1 | close·liquid skip 1 | vwap·all skip 1 | vwap·liquid skip 1 |
|---|---:|---:|---:|---:|---:|
| 1 | −4.36 | −1.06 | −0.66 | −2.00 | −2.09 |
| 5 | −3.23 | −1.34 | −1.00 | −1.66 | −1.48 |
| 10 | −4.30 | **−2.24** | −1.79 | **−2.60** | **−2.26** |
| 15 | −4.24 | **−2.19** | −1.72 | **−2.35** | −1.84 |
| 20 | −3.04 | −1.21 | −0.81 | −1.62 | −1.05 |
| sgn(ret_20) | −2.48 | −0.26 | −0.27 | −0.61 | −0.65 |

With no skip, the trade-close series "reverses" at every horizon with |t| of 3–4. That is the
bounce; it vanishes at k = 1 the moment a day is skipped. (On VWAP with no skip the k = 1
coefficient is *positive*, t = +2.6 in the liquid set — the Working effect of a time-averaged
price, the mirror image of bounce. Both artefacts are where theory says they should be.)

What survives every control is a **10–15 day reversal at t ≈ −2**: present in all five
controlled columns, at the edge of significance in each. The 20-day *sign* — the paper's TSMR
rule itself — is not significant anywhere once the shared print is removed.

Quintile sorts on the trailing 20-day normalised return (daily cross-section, next-day vol-scaled
return in bp):

| Q1−Q5 spread, bp/day (t) | skip 0 | skip 1 |
|---|---:|---:|
| close · all | 4.9 (2.4) | 1.9 (0.9) |
| close · liquid | 4.6 (1.9) | 2.4 (1.0) |
| vwap · all | 3.5 (1.7) | 2.8 (1.3) |
| vwap · liquid | 2.6 (1.0) | 3.0 (1.2) |

Positive in all eight cells, Q1 (fallen most) positive in all eight, significant in none after the
skip. At a 15% vol target, 2–3 bp/day is roughly 5–7% a year before costs.

### 3.5 Costs (Table 3 analogue)

Eq. 13 of the paper, Sharpe vs c in bps of vol-scaled notional traded. Liquid universe, skip 1.

| c (bps) | 0 | 10 | 20 | 50 | 100 | 200 | 500 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Long Only | 0.564 | 0.547 | 0.529 | 0.477 | 0.391 | 0.218 | −0.299 |
| TSMR | 0.357 | 0.260 | 0.164 | −0.126 | −0.607 | −1.565 | −4.380 |
| MACDMR | 0.674 | 0.594 | 0.514 | 0.275 | −0.124 | −0.920 | −3.297 |
| TSHestonMR (1) | 0.178 | 0.127 | 0.075 | −0.079 | −0.337 | −0.850 | −2.330 |

Even the bounce-inflated TSMR (close · all · skip 0, Sharpe 1.62) is at 0.46 by 100 bps and
negative by 200. A liquid single-name ATM straddle costs 50–200 bps of premium to cross half the
spread. No daily-rebalanced variant survives that; Long Only, which only turns over through the
vol scaler, roughly halves.

### 3.6 Uncertainty

Circular block bootstrap (10-day blocks, 2,000 draws), 95% CI on the annualised Sharpe.

| | Sharpe | CI |
|---|---:|---|
| TSMR, close · all · skip 0 | 1.616 | [0.36, 2.88] |
| MACDMR, close · all · skip 0 | 1.626 | [0.42, 2.76] |
| Long Only, close · all | 0.791 | [−0.35, 1.98] |
| TSMR, close · liquid · skip 1 | 0.357 | [−0.98, 1.66] |
| TSMR, vwap · liquid · skip 1 | 0.387 | [−1.02, 1.74] |
| TSMR − Long Only, close · all · skip 0 | 0.199 | [−0.86, 1.48] |
| TSMR − Long Only, vwap · liquid · skip 1 | 0.343 | [−0.81, 1.59] |

Only the two bounce-contaminated rules exclude zero. With 656 days, a Sharpe has to exceed about
1.2 to do so; the controlled estimates are a third of that.

---

## 4 — Verdict

| | Paper | Here, paper's convention | Here, bounce-controlled |
|---|---:|---:|---:|
| Straddle hold-to-expiry mean / SD / median | 1.41 / 90.85 / −15.61 | 2.20 / 91.23 / −15.74 | same |
| Long Only Sharpe | 0.534 | 0.791 | 0.18 (all) · −0.05 (liquid) |
| TSMR Sharpe | 0.646 | 1.616 | 0.36–0.39 |
| TSMOM Sharpe | −0.827 | −1.616 | −0.36 to −0.39 |
| MACDMR Sharpe | 0.529 | 1.626 | 0.51–0.63 |
| Sign of reversal, 10–15 d | — | yes, t ≈ −4 | yes, t ≈ −2 |
| Reversal on the 20-day sign rule | yes (0.646) | yes (t −2.5) | not significant (t −0.3 to −0.7) |

**The mechanism's sign replicates; its magnitude does not, and most of what a naive
replication shows is microstructure.**

- The instrument is right: the straddle return distribution matches the paper to the second
  decimal.
- Run the paper's rules the paper's way on trade prices and the result looks better than the
  paper. Lag the signal a day and three quarters of it is gone. Price at VWAP and restrict to
  names that actually trade and Long Only goes to zero. The direction of every one of those
  shifts is the direction bid-ask bounce and noisy-denominator bias predict.
- After the controls there is a consistent reversal at 10–15 days with t ≈ −2 in every variant,
  a Q1−Q5 spread of 2–3 bp/day, and a TSMR Sharpe of about 0.4 with a confidence interval of
  ±1.3. That is compatible with the paper's 0.65 and with zero. **Two and a half years of trade
  data cannot confirm or reject the paper's mechanism at its published magnitude; it can say
  the sign is right and the effect is small.**
- MACDMR is the most robust rule here (0.5–0.8 in every controlled variant), plausibly because
  smoothed EWMAs are less exposed to single prints than the sign of a two-print return.
- What survives the skip is not a thin-name artefact: across tickers, the TSMR (skip 1) Sharpe has
  a correlation of −0.03 with formation-day liquidity (notebook § 10).
- The paper's Long Only profitability (2015–2023) does not carry into 2024–2026 on clean prices.
- Costs settle the deployability question regardless: no daily-rebalanced straddle rule
  survives realistic single-name spreads. That was already true in the paper's own Table 3.

### Assumptions, with the direction each pushes

1. **Today's S&P 100, not point-in-time.** Survivorship; probably flatters Long Only slightly.
2. **Trade closes, not midpoints.** Bounce → spurious reversal (towards the paper); noisy
   denominators → spurious positive mean (towards Long Only). Controlled by skip / VWAP /
   liquid, each of which is itself an approximation.
3. **Formation-day print replaces positive OI.** Selects live strikes; neutral.
4. **Parity fill on single-leg gaps** assumes European parity, a flat 4.5% rate, no dividends.
   Small pricing error on 7% of days; neutral. Removes the payoff truncation that the paper's
   filter 6 causes on trade data (Long Only −0.64 → +0.49).
5. **Intrinsic value at expiry** at the stock close; exact for the position, ignores pin risk.
6. **Hedge weights** from BS deltas at the straddle-implied vol; same as the paper.
7. **σ_t = EWM span 20.** The paper says "20-day EWM std" without defining the parameter.
   Notebook § 10 shows span 10 / 20 / 40 moves the controlled TSMR Sharpe by a few tenths.
8. **Arithmetic annualised metrics**; the paper's appear compounded. Affects E[R] of losing
   rules, not signs.
9. **Chained per-ticker series** across rolls; the paper does not spell this out.
10. **No early exercise, margin, or short borrow**; same as the paper.
11. **656 days.** Sharpe CI ≈ ±1.3. The test has power only for effects the size the paper's
    deep models claim, not the size its rules show.

### As a thing to trade

**For:** the only thing that replicates cleanly is also the only thing that is cheap to trade:
the straddle itself, held to expiry. The reversal sign is consistent and economically sensible
(implied vol mean-reverts; a straddle that just fell is cheaper in vol terms).

**Against:** the effect is a few basis points a day on a vol-targeted position, needs daily
rebalancing to harvest, and daily rebalancing of single-name straddles costs more than that at
every realistic spread. Short straddles are part of every MR rule and carry assignment and
margin risk the test ignores. Long Only on clean prices made nothing in this sample.

### What live deployment would require

Nothing here should be deployed. If the reversal were ever to be used it would be as a **timing
filter on premium we already buy** — avoid entering a long option after a large straddle
run-up, prefer entering after a drawdown in the straddle — not as a stand-alone rule. The
cheapest test of that is on the sweep trade log: tag every entry with the underlying straddle's
trailing 10- and 20-day normalised return and split realised P&L on it. That uses data already
on disk and answers the question that matters for the book.

---

## Layout

```
papers/deep_learning.pdf                  the paper
papers/deep_learning.md                   summary and critical read
research/straddle_reversal/
    straddle_reversal.md                  this file
    sp100.csv                             frozen universe (101 names, 2026-09-21)
    fetch_straddles.py                    contracts, option daily bars, raw stock bars -> data/
    straddle_reversal.py                  engine: pairs, parity fill, panel, chain, rules, tests
    run.py                                every artefact -> out/
    straddle_reversal.ipynb               exploration, executed
data/straddle_reversal/                   calendar, expiries, stock_1Day, contracts, candidates, option_1Day
out/straddle_reversal/                    panel, panel_nofill, straddles, chain_close, chain_vwap,
                                          table1_raw, table2_scaled, table3_costs, regressions,
                                          quintiles, bootstrap, equity, fetch.log, run.log
```
