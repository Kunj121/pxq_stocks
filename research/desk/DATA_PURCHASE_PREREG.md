# Pre-registration: what a one-month historical options data purchase must answer

**Written:** 2026-12-29, before any data has been bought, pulled or looked at.
**Status:** plan only. The commit that adds this file is the timestamp. Any later change to a
population, a rule or a decision threshold below goes in §8 as a *deviation*, with the date and
the reason, before the result it affects has been seen.

## 1. Why, and what it decides

We have two strategies that cannot be tested honestly on the data we already have:

- **The sweep alerter / paper trader.** It has about two months of live history (Nov 2 to
  Dec 24 2026, 132 ask-side alerts, 74 paper lots). Every rule change made on that sample is at
  risk of fitting noise. The question is whether the live screen has an edge at all, across
  years and regimes.
- **FIL (sell puts, use the premium to buy LEAPS, on fundamentally sound stocks that are down).**
  Alpaca's option data starts in 2024. Before that, `research/tqqq_csp/engine.py` prices
  options with Black-Scholes at a VIX-mapped vol: no skew, no real spreads, no event premium.
  A 2016–2026 FIL test on that layer mostly tests the model.

One month of a retail historical options subscription (Massive or ThetaData, §6) can fix both.
The purchase is justified only if the results below can change a decision:

| id | decision | changed by |
|---|---|---|
| D-A1 | Keep running the sweep strategy as is, or stop and rework the screen | Study A holdout result |
| D-A2 | Which exit rule the paper trader uses | Study A, by running `research/quantdata/EXIT_DRIFT_PREREG.md` as written (it was blocked on data) |
| D-B1 | Run FIL with real money (after paper), or drop it | Study B holdout result |
| D-B2 | Whether the free Black-Scholes layer is good enough to keep using after we cancel | Study B proxy error |

If neither study can be run to the end (for example §6's pre-buy checks fail), the money is not
spent.

## 2. Study A: the live sweep screen over 2019–2026

### 2.1 Population (frozen)

The live screen as deployed at alerter commit 39da7ec (`LIVE` in
`research/quantdata/test_sweep_alerts.py`; to be checked against the droplet unit file's
flags before any pull, and any difference logged in §8):

- premium ≥ $1M per print
- trade side ASK or ABOVE_ASK
- trade types AUTO, ISO, AUCT, M2S_AUTO, AUCT_ISO (no multi-leg, no complex orders)
- days to expiry 0–14; ISO prints up to 60
- open interest ≥ 2
- no funds or ETFs; SNDK excluded
- printed 09:30–15:30 ET; first qualifying print per contract per session

Prints whose underlying reports earnings between the print and the next session's open are
reported separately and not in the main result.

### 2.2 Rebuilding sweeps from raw trades (step A0, a gate)

Quant Data labels a print a sweep and gives its side. The vendor gives raw OPRA trades with
condition codes and the NBBO. We rebuild the same labels:

- **sweep:** prints in one contract within 50 ms, on two or more exchanges, same direction, or
  any trade carrying the ISO condition;
- **side:** price ≥ ask → ASK; > ask → ABOVE_ASK, from the NBBO in force at the trade;
- **premium:** sum of price × size × 100 over the grouped prints.

**Validation on our own live window, before any historical result is read.** Rebuild Nov 2 –
Dec 24 2026 and compare with the Quant Data prints that passed the live screen in that window.

- Pass: ≥ 90 % of Quant Data's screen-passing prints are matched (same contract, within 2 s,
  premium within 10 %), and rebuilt-only prints are ≤ 25 % of the rebuilt total.
- Fail: tune the grouping window and the side rule **on Nov 2 – Nov 30 only**, re-check on
  Dec 1 – Dec 24. If it still fails, Study A stops; we report the match rate and
  nothing else, and D-A1/D-A2 are not decided from this data.

### 2.3 Outcomes

Two measures, the first needing no option pricing at all:

1. **Underlying move in the sweep's direction** (calls bought = up, puts bought = down) at
   +15 min, +60 min and the session close, in units of the stock's 1-hour σ (SIP 1-minute bars
   from Alpaca or the `archived-minute-bars` cache).
2. **Option return under the trader's rules as they stand** (sweep-paper commit 4e7b758):
   entry at the ask 30 s after the print (the live gap from print to fill is 10–40 s), exits by
   the target / band / 15:50 rules on the bid. One lot per print, equal dollar stake.

### 2.4 Split

- Development: 2019-01-01 to 2022-12-31. Used for A0's tuning (if needed) and for building the
  code. Results may be looked at freely.
- **Holdout: 2023-01-01 to 2026-10-31.** Run once, after the code is frozen and committed.
- The live window (Nov–Dec 2026) is excluded from both: it is where the screen was tuned.

### 2.5 Decision rules

- **D-A1.** Mean option return per lot on the holdout, after the spread, with a t-statistic
  clustered by session:
  - mean > 0 and t ≥ 2 → keep the strategy as is;
  - mean ≤ 0 and the 95 % interval's upper end < +1 % a lot → stop trading it and rework the
    screen (development data only);
  - anything else → no decision; keep paper trading, no rule changes justified by this study.
- **D-A2.** Run `EXIT_DRIFT_PREREG.md` sections 3 onward on this population, with that file's
  own fit and judge periods replaced by this plan's development and holdout periods. That file
  decides the exit; this plan does not add rules to it.
- **By year and by VIX tercile:** reported, not acted on. A regime filter would need its own
  pre-registration.

**Explicitly not allowed:** tuning any gate (premium, dte, side, OI) on the holdout; adding
gates after seeing holdout results; dropping years.

### 2.6 Is there enough data

Live, the screen fires about 3 times a day. If history is similar, the holdout has roughly
2,800 prints. With a per-lot sd of about 15 % and day clustering inflating the standard error
by up to 2×, the standard error of the mean is about 0.3–0.6 %. That is enough to tell a 1 % a
lot edge from zero. If history is far thinner (under 500 holdout prints), D-A1 is reported as
underpowered and not decided.

## 3. Study B: FIL on real option prices, 2016–2026

### 3.1 Universe and screen (frozen)

From the point-in-time EDGAR panel (`research/fundamental_ls/`, `panel_monthly.parquet`), at
each month end, using only data filed by that date:

- `in_model` true and market cap ≥ $10 B (delisted names stay in, so no survivor bias);
- price ≥ 25 % below its 52-week high;
- trailing-twelve-month revenue growth > 0;
- free cash flow (TTM) > 0, **or** operating margin higher than a year earlier;
- net debt / EBITDA < 3 (net cash counts as passing).

Of the names that pass, take the 6 with the largest drawdown from the 52-week high. Names stay
until they fail the screen at a month end and have no open option.

The user's own list (TEM, NTSK, QNT, NOW, RH, NFLX, UBER, NVDA, TSLA) is run as a second,
separate book with the same option rules, and reported next to the screen's book. It is
not part of the decision: a list chosen today has hindsight in it.

### 3.2 Option rules (frozen, revised 2026-12-29, see §8)

Two books with separate jobs. Puts are sold only on names we want to own; LEAPS are
bought selectively and paid for only from put premium.

**Put book ("paid to buy").**
- Each name in the universe (§3.1) gets a target position: $100 k ÷ the number of names.
- Each month, per name not yet at target, sell puts closest to 0.25 delta and 30 days to
  expiry, enough contracts that assignment fills the rest of the target
  (contracts = remaining target ÷ (strike × 100), rounded down). Fill at the bid.
- Cash rule: strike × 100 summed over all open puts never exceeds cash. If every put were
  assigned at once, the book would just own its target portfolio.
- **Take profit at 50 %.** A put whose end-of-day ask is at or below half the premium it was
  sold for is bought back at that ask. The name is then eligible again the next trading day,
  on the same strike, expiry and earnings rules (so a put can be re-sold within the month).
  Comparison: the same book holding every put to expiry, reported next to it; the decision
  (D-B1) is taken on the 50 % rule, not on whichever looks better.
- At expiry an in-the-money put is **assigned**: the shares are bought at the strike and kept.
  No puts are sold on a name once its holding reaches target. No calls are written on held
  shares.
- A name that fails the screen at a month end gets no new puts. Shares already held are sold at
  that month end (the reason to own them has gone).

**LEAPS book (house money).**
- Every premium dollar the put book collects goes into a LEAPS pool. LEAPS are bought only from
  the pool; no other capital goes in.
- Names: the 3 universe names with the largest drawdown from the 52-week high at the month the
  pool can afford a contract, at most one third of the pool in any one name.
- Buy the call closest to 0.70 delta with 12–15 months left, at the ask. Sell at the bid with 90
  days left and roll on the same rule. Sale proceeds go back into the pool.

**Earnings (put book).** No short put is held through an earnings report.
- Each month, sell the expiry closest to 30 days that ends **before** the name's next report
  (the last trading day before it, for a report after the close; two days before, for a report
  before the open).
- If that expiry is under 7 days away, skip the name that month and sell again after the report.
- An open put whose report date moves inside its life is bought back at the ask on the last
  trading day before the report.
- Report dates: EDGAR 8-K Item 2.02 filing dates, as in `research/tqqq_csp/earnings_weeks.py`,
  extended to every name in the universe.

The LEAPS book holds through earnings (long-dated, and paid for with premium).

**Both books.** Cash earns the 3-month T-bill rate (FRED). Prices are end-of-day bid and ask from
the vendor; a missing quote skips that trade that month and is counted.

### 3.3 Comparisons

1. SPY buy and hold.
2. The same names, bought outright at each name's entry month, equal weight (does selling
   puts beat just buying?).
3. The put book alone, premium left in cash (does the LEAPS book add anything?).
4. **The same FIL rules priced on the Black-Scholes VIX layer** (for D-B2).

The LEAPS book is also reported on its own: total return on premium put in.

Reported: CAGR, max drawdown, Sharpe, worst 12 months, and 2020 and 2022 separately.

### 3.4 Split and decision rules

- Development: 2016-01 to 2020-12. Holdout: 2021-01 to 2026-10, run once.
- **D-B1.** FIL goes to paper trading and then small real money only if, on the holdout and
  after costs, its CAGR beats SPY's **and** its max drawdown is no worse than 1.25× SPY's.
  Otherwise FIL is dropped in this form.
- **D-B2.** If the Black-Scholes layer's holdout CAGR is within ±2 points a year of the real
  layer's, and its max drawdown within ±5 points, the free layer is kept for future FIL
  variations and the subscription is not renewed for this purpose. Otherwise later FIL changes
  need real prices.

## 4. What is not tested here

- Fundamentals beyond EDGAR: guidance and analyst estimate revisions. If Study B's book
  is dominated by names that passed the screen and then cut guidance, that is noted as the case
  for an estimates feed. No estimates data is bought on this plan.
- Live fill quality: the paper trader's real fills are already measured.

## 5. Order of work

1. Pre-buy checks (§6), before paying.
2. Buy one month. Pull a single day and measure size and time per day; extrapolate before
   the full pull.
3. Study A step A0 (validation). Stop A here if it fails.
4. Full pulls for A and B (§6.2), in parallel with writing the code on development data.
5. Freeze code, commit, run the holdouts once each.
6. Cancel. Write up results against §1's decisions in this folder.

## 6. Data

### 6.1 Pre-buy checks (Massive vs ThetaData)

Pick the vendor that passes all of these at the lower price; if neither passes, do not buy.

- [ ] option trades with condition codes (the ISO flag) and exchange, back to 2019
- [ ] NBBO quotes at trade time (or quote flat files) back to 2019
- [ ] end-of-day option bid/ask back to 2016
- [ ] expired and delisted contracts included
- [ ] bulk download (flat files or a high-rate API) within an individual plan
- [ ] individual licence allows personal research use and keeping the downloaded files after
      cancelling

### 6.2 What to pull

- **A:** full-market trade files, one day at a time: download, keep only prints that could
  reach $1M premium after grouping (any single print ≥ $100 k premium, plus 50 ms neighbours),
  write parquet, delete the raw file. Then NBBO quotes only for the contracts and days that
  survive, from print − 1 min to the close.
- **B:** end-of-day option chains (bid, ask, open interest) for the names that ever enter
  either FIL book, 2016–2026.

### 6.3 Where it lives

The Mac or an external / cloud drive. **Never the droplet** (about 2 GB free). The full-market
trade files are the large part: size per day is measured in step 2 before committing to the pull.

## 7. Cost limit

One month of the chosen vendor's top individual options tier. If the pulls cannot finish in
that month at the measured rate, the pull is cut to fewer years (A: 2021 onward; B: 2018 onward)
and the cut is logged in §8 before any result is seen. No second month without a new plan.

## 8. Deviations

- **2026-12-29, before any data was bought or seen.** §3.2 rewritten after the user's
  design decisions: puts are sold only on names we want to own and assignment is kept (it was:
  settled at intrinsic, no assignment); LEAPS are not paired with every put but bought
  selectively from a premium pool (it was: one LEAPS per name, funded by that name's premium).
  Comparison 2 now buys the same names outright; comparison 3 is the put book alone.
- **2026-12-29, before any data was bought or seen.** Earnings rule added to §3.2 (user's
  decision): no short put is held through a report; expiries are chosen to end before it.
- **2026-12-29, before any data was bought or seen.** 50 % take-profit on short puts added to
  §3.2 (user's decision), with hold-to-expiry reported as a comparison only.
- **2026-12-29, before any data was bought or seen.** Names are chosen dynamically each month
  (user's decision; `research/fil/select.py`): a core list of the user's names, kept while they
  pass the health part of the §3.1 screen (missing history does not count against them), plus
  `n_slots` dynamic names from the full §3.1 screen ranked by drawdown, which keep their slot
  while they pass. Added for dynamic names only: an option check (a ~0.25-delta 30-day put with
  implied vol >= 20-day realised vol, one contract fits the slot). Budget split between core and
  dynamic is a parameter, to be fixed before the holdout run and logged here.
