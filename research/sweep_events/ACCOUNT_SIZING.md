# The ISO-sweep strategy at $10k, $25k and $100k

*Measured over 1,108 simulable triggers, 2024-12-02 → 2026-09-21 (0.94 years of signals).
All figures include commission ($0.65/contract/side) and half the print's own bid-ask.
Option paths are Black-Scholes marks off the real entry fill at 15-minute closes.*

---

## 1. The strategy in one page

**Signal.** An ISO sweep print on a single name with premium ≥ $1M and |delta| between 0.30 and
0.70, where the aggressor side is known. Direction is `(right × side)`, never right alone: buy call
*or sell put* = bullish; buy put *or sell call* = bearish. Two thirds of the bearish book comes from
calls sold into the bid — collapsing this to "puts = bearish" inverts the signal.

**Trade.** Buy a single ATM option in the signalled direction, nearest listed strike, next listed
monthly expiry at least 7 days out. Exclude ETFs and index products, FOMC days, and any name with
earnings between entry and expiry.

**Exit.** Nothing validated out of sample. The least-fitted default is a flat +30% take-profit
resting as a GTC order, no stop loss (a long option is already loss-capped), and a hard time stop at
21 DTE.

**Capacity.** ~1,170 signals/year qualify. How many you can actually take is entirely a function of
account size — which is what the rest of this document is about.

---

## 2. Read this before the numbers

Three caveats that bound everything below:

1. **The headline edge is not statistically distinguishable from zero.** All 1,108 trades, held to
   expiry, after costs: mean **+6.4%** per trade, 95% CI **[−1.2%, +17.5%]**, t = 1.6.
2. **It failed out of sample at the size that matters.** Splitting the log in half at 2026-03-25 and
   walking a $10k account at $1k/trade: in-sample **−41%**, out-of-sample **−42%**.
3. **This is one market regime, 236 sessions, one path.** Every equity result below is a single
   ordering of trades. The bootstrap columns exist precisely because the single path is not the
   answer.

The purpose of this document is to show *how the strategy's behaviour changes with account size*,
which is a structural question the significance problem does not erase.

---

## 3. The central problem: affordability is a stock picker

The median contract costs **$1,049**. A $10k account putting one contract on is risking ~10% of
equity; a $100k account is risking 1%. But the cap you set does not just control risk — **it selects
which signals you are allowed to see**, and the populations are different:

| Per-trade cap | Signals affordable | Share | Mean return | Median cost |
|---|---|---|---|---|
| $600 | 219 | 20% | **−2.5%** | $418 |
| $1,000 | 527 | 48% | **−11.3%** | $644 |
| $1,500 | 720 | 65% | −6.3% | $742 |
| $2,500 | 894 | 81% | −4.2% | $859 |
| $5,000 | 1,026 | 93% | **+5.1%** | $972 |
| $10,000 | 1,095 | 99% | +6.7% | $1,034 |
| no cap | 1,108 | 100% | +6.4% | $1,049 |

**Whatever edge exists lives disproportionately in the contracts a small account cannot buy.** Cheap
contracts are structurally different instruments: 178 DTE vs 112, IV 53% vs 67%, $175 underlying vs
$467, and 51% expire worthless vs 43%.

> **Sharper explanation, added after the edge tests.** The expensive tail is where the
> concentration lives: MU alone accounts for more than 100% of total P&L, and excluding the top
> three names the raw mean is −5.0%. So "the edge is in the contracts you cannot afford" is, more
> precisely, "the P&L is one name that ran, and it was an expensive one." See `EDGE_TESTS.md`.

Note the non-monotonicity between $600 (−2.5%) and $1,000 (−11.3%). That is not a discovered
optimum at $600 — it is noise at n = 219 with a ±6.1% standard error. Do not build a strategy on it.

---

## 4. Account-size walk-forward

Each row is a cash-account simulation: positions entered in time order, cash released at expiry,
capped by per-trade cost and concurrent-position limits. Bootstrap = 2,000 resamples of the taken
trade sequence.

| Account | Cap/trade | % of acct | Max open | Trades taken | End equity | Max DD | P(end < start) | P(ever halved) |
|---|---|---|---|---|---|---|---|---|
| **$10k** | $600 | 6% | 3 | 36 | $9,871 (−1%) | −29% | 53% | **6%** |
| **$10k** | $1,000 | 10% | 4 | 47 | $185 (−98%) | −92% | **98%** | **91%** |
| **$25k** | $1,500 | 6% | 5 | 60 | $23,553 (−6%) | −28% | 59% | 7% |
| **$25k** | $2,500 | 10% | 4 | 48 | $30,105 (+20%) | −31% | 34% | 14% |
| **$100k** | $5,000 | 5% | 8 | 96 | $154,097 (+54%) | −16% | 7% | 0% |
| **$100k** | $10,000 | 10% | 6 | 72 | $161,303 (+61%) | −14% | 12% | 1% |

### What this actually says

- **The 6%-vs-10% line is the whole ballgame at $10k.** Same signal, same period, same rules — a
  $600 cap ends at −1%, a $1,000 cap ends at −98% with a 91% chance of halving. At small size you
  are not tuning returns, you are choosing whether quantized position sizing can wipe you out.
- **Results improve with account size, but not because the signal gets better.** They improve
  because (a) a bigger account can buy the expensive contracts where the positive mean lives
  (§3), and (b) 96 trades is a less lottery-like sample than 36.
- **The $100k results are the same negative-to-flat edge with the ruin risk removed.** +54% on one
  path, from a per-trade mean whose confidence interval still contains zero. Treat it as "this size
  can survive the strategy," not "this size makes money."

---

## 5. Position sizing by account size

| | **$10k** | **$25k** | **$100k** |
|---|---|---|---|
| Per-trade cap | **6% ($600)** | **6% ($1,500)** | **5% ($5,000)** |
| Max concurrent | 3 | 5 | 8 |
| Max % deployed | 18% | 30% | 40% |
| Max new entries/day | 2 | 3 | 4 |
| Signals reachable | 20% | 65% | 93% |
| Expected trades/yr | ~38 | ~64 | ~102 |
| Contracts per trade | 1 | 1 | 1–2 |

Derive the cap from equity at each session open, not as a fixed dollar figure, so it shrinks
automatically in a drawdown — which the bootstrap says is the modal path.

**Do not raise the cap to reach the better population.** $10k at a $2,500 cap would unlock 81% of
signals, but that is 25% of the account in one contract. The fix for quantization is not leverage,
it is either a bigger account or a cheaper structure (vertical debit spreads cap the outlay and
halve the premium — a different instrument that needs its own backtest before it is traded).

---

## 6. The SPY hedge

### Why the book needs one

One ATM option on a $175–$470 stock controls far more underlying than its premium suggests. Measured
beta-adjusted exposure of the *open book* (β × Δ × 100 × contracts × spot, summed over open
positions, β = 120-session OLS on SPY):

| Config | Sessions with a position | Mean gross \|exposure\| | Mean **net** exposure | Self-netting | Peak net |
|---|---|---|---|---|---|
| $10k / $600 / 3 | 149 | $13,764 | **$11,998** | 13% | $56,507 |
| $25k / $1,500 / 5 | 231 | $59,899 | **$40,057** | 33% | $160,814 |
| $25k / $2,500 / 4 | 233 | $62,365 | $46,947 | 25% | $186,542 |
| $100k / $5,000 / 8 | 236 | $156,184 | **$93,050** | 40% | $346,431 |
| $100k / $10,000 / 6 | 236 | $114,852 | $65,181 | 43% | $307,068 |

Two things to take from this:

1. **The $10k book carries ~1.2× its own equity in market exposure on an average day, and 5.6× at
   peak.** That is the real risk at small size — not the premium at risk, the beta.
2. **The book partially hedges itself.** Long calls and long puts net against each other, cancelling
   13% of gross exposure at $10k and ~40% at $100k. The bigger, more diversified book self-hedges
   roughly three times as well. Hedge the *net*, never the sum of the legs.

### Can each account actually hedge it?

At SPY ≈ $774: one share = $774 of exposure, one **/MES** = $38,676 (SPX × 5).

| | Mean net exposure | SPY shares needed | /MES needed | Verdict |
|---|---|---|---|---|
| **$10k** | $11,998 | 15.5 (mean), 73 (peak) | **0.31** (mean), 1.5 (peak) | **Not hedgeable.** One /MES is 3.9× the whole account and the mean rounding residual is **$7,931** — nearly the account itself. Shorting $12k of SPY needs margin a $10k cash account does not have. |
| **$25k** | $40,057 | 51.8 (mean), 211 (peak) | **1.04** (mean), 4.2 (peak) | **Marginal.** One /MES roughly fits the average day, but the residual after rounding averages $9,287 — 23% of the exposure being hedged. SPY shares on margin are the granular option. |
| **$100k** | $93,050 | 120.3 (mean), 455 (peak) | **2.41** (mean), 9.1 (peak) | **Feasible.** 2–3 /MES tracks the book with ~9% rounding residual, or ~120 SPY shares for fine control (~$93k notional, ~$46k at Reg T 50%). |

### What the hedge did to P&L — and why not to trust it

| Config | Options P&L | Hedge P&L | Net | Book direction |
|---|---|---|---|---|
| $10k / $600 / 3 | −$129 | **+$1,063** | +$934 | net short 87 of 149 days |
| $25k / $1,500 / 5 | −$1,447 | **+$5,491** | +$4,044 | net short 126 of 231 |
| $100k / $5,000 / 8 | +$54,097 | **−$3,589** | +$50,507 | net long 142 of 236 |

The hedge "made money" in exactly the configurations whose books happened to be net short while SPY
rose, and lost money where the book was net long. **That is a directional bet on one market path,
not evidence the hedge is profitable.** Over 236 sessions in a single regime, hedge P&L is noise.

The defensible reason to hedge is **variance reduction** — removing the 1.2×-equity beta so the P&L
reflects the sweep signal rather than the market. Judge it on drawdown and on the dispersion of
outcomes, never on the hedge leg's own P&L.

### Hedge rules, by size

- **$10k — do not hedge with futures.** Control beta with position count instead, and let the
  natural bull/bear mix net. Optionally require the third concurrent position to oppose the
  existing net direction. A forced /MES hedge here is a second, larger position, not a risk control.
- **$25k — hedge only above a floor.** Carry /MES only when net exposure exceeds ~$40k (≈1 contract
  with an acceptable residual), rebalance at the close, and never hold a hedge larger than the
  exposure it offsets.
- **$100k — hedge continuously.** Rebalance at each session close to the net beta-adjusted exposure,
  /MES for speed or SPY shares for precision. Positions with no beta history (<60 sessions) go
  unhedged and are counted explicitly.

Beta staleness is a real operational risk: `data/spy_betas.parquet` is a cached 120-session OLS, and
a name hedged on a three-month-old beta is hedged on the wrong number. Warn past 45 days.

---

## 7. What each account size should actually do

### $10k — do not trade this live yet
The only configuration that survives its own bootstrap ($600/3) reaches 20% of signals, takes ~38
trades a year, and ended −1% over the measured year. It cannot hedge its 1.2×-equity beta. The
correct move is **shadow mode**: run the full rule set, log the proposal and the live bid/ask, place
nothing. It costs nothing and measures the one thing the backtest cannot — real fill quality.

### $25k — shadow, then a narrow live pilot
$1,500/5 reaches 65% of signals and ~64 trades a year, with P(ever halved) = 7%. Hedging becomes
possible but lumpy. If a shadow run clears the bar in §8, a pilot at 1 contract and 1 concurrent
position is defensible.

### $100k — the size the strategy was implicitly designed for
93% of signals reachable, ~102 trades a year, max drawdown −16%, P(ruin) ≈ 0, and a hedge that
actually tracks. This is where the strategy's real question — *is the +6.4% per-trade mean
real?* — can be answered, because the account can take a representative sample instead of a
price-filtered one.

---

## 8. Promotion bar (same for every size)

Decide before the data arrives:

1. ≥ 25 shadow proposals passing every gate including the size's cost cap.
2. Shadow mean return > 0 with bootstrap 5th percentile > −10%, **after** modelled slippage and
   commission. Costs moved the affordable subset from −5.6% to −11.3% — gross-positive is not a pass.
3. Realized-vs-modelled fill gap ≤ 10% of premium at the median.
4. Untradeable-contract rate (no bid, spread too wide, no strike within ±3%) ≤ 30%.
5. Zero unreconciled positions over 20 sessions.

If the bar is not met, the conclusion is that the strategy does not clear costs at that size. Given
−41% in-sample / −42% out-of-sample at $10k, that is the likely outcome, and finding it cheaply is
the point.

---

## 9. Summary

| | $10k | $25k | $100k |
|---|---|---|---|
| Signals reachable | 20% | 65% | 93% |
| Trades/year | ~38 | ~64 | ~102 |
| Per-trade cap | 6% | 6% | 5% |
| Measured year | −1% | −6% | +54% |
| Max drawdown | −29% | −28% | −16% |
| P(ever halved) | 6% | 7% | 0% |
| Hedgeable? | No | Marginal | Yes |
| Recommendation | Shadow only | Shadow → narrow pilot | Shadow → pilot |

**The strategy does not scale down.** It is not that a small account earns less — it is that a small
account is forced into a different, cheaper, worse-performing subset of the signal, cannot hedge the
beta it carries, and is one 10%-position sizing error away from a 91% chance of halving. The signal's
measured edge, such as it is, is only reachable with enough capital to buy the contracts the sweep
actually points at.

*Caveat that governs all of the above: mean +6.4%/trade, 95% CI [−1.2%, +17.5%], and it failed out of
sample. These are structural findings about capital, not evidence the edge is real.*

---

## Appendix — reproducing these numbers

Every figure above comes from the dashboard trade log, not from a separate dataset:

```bash
python research/sweep_events/build_dashboard_trades.py   # 56-column trade log
python research/sweep_events/dashboard_data.py           # out/dashboard/{trades,bars}.js
node research/sweep_events/account_sizing.js             # the tables in §3-§6
```

`account_sizing.js` re-implements the Exit Lab's simulation (Black-Scholes marks off the real entry
fill, 15-minute closes, settlement at intrinsic) so the account walk-forward and the hedge exposure
are computed on the same paths the dashboard shows. It reads `out/dashboard/trades.js` and
`bars.js` and prints the affordability table, the per-account walk, the bootstrap, and the
beta-adjusted exposure.

Assumptions baked into the figures, all changeable at the top of the script:

- costs: $0.65/contract/side commission, half the print's own bid-ask each side
- entry: the real vendor fill at the confirmation timestamp; **no slippage model** — this is the
  optimistic end, which is why §8 makes realized-vs-modelled fill gap a promotion criterion
- exits: held to expiry (the §1 take-profit is *not* applied in the account tables, so the sizing
  and hedge results do not depend on an unvalidated exit rule)
- hedge: β from `data/spy_betas.parquet` (120-session OLS on SPY, ≥60 minimum), one net SPY leg
  rebalanced at each session close, SPX approximated as SPY × 10 for /MES sizing
