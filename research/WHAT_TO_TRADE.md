# What the research says to trade

*2026-10-20. A conclusions document, drawn only from results already established in this repo —
every number below is sourced to the file that produced it. Nothing here is a validated trade. It
says which hypotheses are worth the next hour and which are closed, so the ranking does not have
to be rediscovered.*

---

## 1. The one effect that survived

Twelve months of work killed every directional reading of the options flow and confirmed one
thing instead: **on this flow, in this period, the buyer of volatility overpaid and the seller
was paid.** It showed up four times, by four different routes, none of which was looking for it.

| finding | number | source |
|---|---|---|
| Realised vol over the hold against the implied vol paid, on the sweep contracts | median ratio **0.93**, below implied on 60% of trades, in all 12 expiry cycles (range 0.82–1.05) | [`option_exit/SIGNAL_EXITS.md`](option_exit/SIGNAL_EXITS.md) §1 |
| Entry IV over trailing realised predicts the forward realised-over-trailing ratio | clustered **t ≈ 11** | [`sweep_events/GAMMA_LIQUIDITY.md`](sweep_events/GAMMA_LIQUIDITY.md) §5 |
| A 10-session ATM straddle, sweep sessions against random sessions on the same name | **−18.6%** for the buyer (t −2.7); badged prints **−37.6%** (t −4.5) | [`sweep_events/EDGE_TESTS.md`](sweep_events/EDGE_TESTS.md) §4 |
| Realised vol after a print, against its own trailing level | falls (`lrv5` mean −0.071); the move is **smaller**, not larger | [`sweep_events/EDGE_TESTS.md`](sweep_events/EDGE_TESTS.md) §4, `GAMMA_LIQUIDITY.md` §1 |
| SPY five-session realised against VIX, 460 sessions | realised below VIX on **85%** of sessions, by **5.0 vol points** | [`sweep_events/VOL_MODEL.md`](sweep_events/VOL_MODEL.md) §4 |

The jump hypothesis was rejected because sweeps precede smaller moves and falling volatility. That
rejection is the premium seller's entry condition. The same fact, read the other way round.

**What is closed, and should not be re-opened without new data.** Sweep direction in the
underlying: null to ±0.07σ at five sessions on 3,945 prints
([`sweep_events/UNDERLYING_DRIFT.md`](sweep_events/UNDERLYING_DRIFT.md)). The option P&L of the
long strategy: not distinguishable from zero and concentrated in one name
([`sweep_events/EDGE_TESTS.md`](sweep_events/EDGE_TESTS.md)). Exits on the long book: nothing
beats holding to expiry, on real traded marks
([`option_exit/REAL_MARKS.md`](option_exit/REAL_MARKS.md)). Gamma, moving averages, alert bursts,
signal-conditional exits: all rejected, see [`sweep_events/ROADMAP.md`](sweep_events/ROADMAP.md) §1.

---

## 2. Three ways to express it, ranked

### 2.1 The index variance premium, sized by our own forecast — **best evidence, most capacity**

The premium is large and documented here on the index: 85% of sessions, 5.0 vol points. Harvesting
it blindly is an old trade with a famous left tail. What is new is that we now hold a better
estimate of the realised side than the thing being charged:

| five-session realised vol | correlation with realised | mean absolute error |
|---|---|---|
| VIX | 0.60 | 7.6 vol points |
| the base HAR + VIX model | **0.64** | **4.6 vol points** |

*Source: [`sweep_events/VOL_MODEL.md`](sweep_events/VOL_MODEL.md) §1 and §4. The model is validated
out of sample over 1,950 sessions from 2019, OOS R² 0.62 on five-session variance, Diebold-Mariano
t −3.1 against HAR + VIX. `data/sweep_events/vol_model.parquet` already holds its forecast for
every session.*

**The trade.** VIX minus the model's forecast is a conditional estimate of the premium. Sell when
the gap is wide, stand aside when it is narrow or inverted, size on the gap rather than uniformly.

**What must be true, and is not yet established.** That the gap predicts the realised premium
rather than merely the level of vol; that the premium survives the structure's costs; and that the
sizing survives the worst week in the sample. **Test before any capital:** regress the realised
premium (VIX minus subsequent realised) on the forecast gap, expanding window from 2019, then
score a defined-risk structure on the gap terciles with real option costs. The data is on disk.

**Structure, not negotiable at this account size.** Defined-risk only — iron condor, put-spread
collar, or short strangle with long wings. A naked short straddle is how an account this size
stops existing: [`sweep_events/ACCOUNT_SIZING.md`](sweep_events/ACCOUNT_SIZING.md) found that a
$10k account at a 10% per-trade cap had a **91% probability of halving** on a strategy whose tail
was *capped*. Short vol has no such cap.

### 2.2 Single-name short vol at the print — **already pre-registered, data in hand**

The sweep stops being an entry signal and becomes a timing signal for which name to sell premium
in. The evidence is the placebo straddle test above: −18.6% for the buyer on sweep sessions against
random sessions on the same name, t −2.7, and −37.6% on badged prints, t −4.5. Those are the
strongest t-statistics anywhere in the sweep work, and they were produced by a test that was
looking for the opposite result.

Fully specified as [`sweep_events/ROADMAP.md`](sweep_events/ROADMAP.md) §2.1: short the ATM
straddle at the first option bar after the print, delta-hedge at each session close, exit at 5 and
10 sessions, score the hedged P&L against five placebo days on the same name, both spreads charged,
clustered by ticker-week, split halves. Pass condition stated in advance: buy-side ≥ $500k at 5
sessions, clustered CI clear of zero in both halves after costs.

**Cost.** One Alpaca pull for the second leg of each straddle;
`data/option_exit/option_bars_15min.parquet` already covers 836 of the contracts. An afternoon.

**The trap to avoid.** `EDGE_TESTS.md` §2 showed the long book's P&L was one name. Report this one
ex-MU and ex-top-3 from the first table, or the same mistake will be made in the other direction.

### 2.3 The money made by not trading — **certain, available today**

Not an idea so much as an accounting fact, and larger than every edge measured:

| | |
|---|---|
| The long sweep strategy, $10k account, $1k per trade | **−41%** in sample, **−42%** out of sample |
| Same signal, 6% cap against 10% cap | −1% against −98%, and a 91% chance of halving |
| Round-trip bid-ask on one option lot | **5–10% of premium**, larger than any measured edge |
| Costs applied to the affordable subset | moved the mean from −5.6% to **−11.3%** |

*Source: [`sweep_events/ACCOUNT_SIZING.md`](sweep_events/ACCOUNT_SIZING.md) §2, §4, §8.*

Three decisions follow, and none needs further research. Do not trade the long sweep book. Derive
the per-trade cap from equity at each session open, never as a fixed dollar figure, so it shrinks
in a drawdown. And prefer fewer, more liquid contracts on limit orders, because the spread is the
one cost that is both certain and larger than the edge.

---

## 3. Two things that are free

**A model-implied move to set beside the options-implied one.** TimesFM's 10–90 band covered
**81.4%** of actual next-day outcomes against a nominal 80%, with nothing fitted
([`timesfm/timesfm_mechanics.ipynb`](timesfm/timesfm_mechanics.ipynb) §3 and §5). So a five-session
80% move from a model that has never seen an option can be put next to the straddle's implied move
as a third opinion on whether it is rich. A screen, not a trade, and it costs one function call.

**One veto with a corrected p-value.** A buy-side print within 10 sessions of a fresh EMA26/SMA100
crossover in the sweep's own direction was the worst subset in the log: **−76.0%** against +27.7%,
stratified −105.6%, family-wise **p = 0.004** over 83 cells
([`sweep_events/MA_GRID.md`](sweep_events/MA_GRID.md) §4). Applied to a long book it is a veto; read
as the premium-selling condition it is a candidate filter, since it marks a name whose move has
already happened. 30 trades, so treat the sign as established and the magnitude as not.

---

## 4. What not to confuse with a signal

- **The daily sweep count.** A borderline volatility feature inside the vol model (DM t −1.7 to
  −1.9, pre-registered threshold |t| ≥ 2.5 before use) and nothing on its own: forecasting next-day
  absolute moves it lost to the unconditional mean out of sample. [`sweep_events/VOL_MODEL.md`](sweep_events/VOL_MODEL.md) §3.
- **Direction-conditional exits.** Exits helped puts by 5–17 points and hurt calls by 30–40 in
  2025–26. That is the tape, and `stopping.md` §3 found the opposite sign on its own training
  slice. Do not encode it.
- **TimesFM as an edge.** A learned HAR you did not have to fit. It matches HAR zero-shot at one
  day and adds nothing to HAR + VIX. The band is the usable part.
- **Zero-signal days.** 13 sessions in 22 months, every one of which still carried other prints.
  SPY was not quieter in a way trailing range did not already say, not lower, and not more
  mean-reverting.
- **Buying an oversold single name.** On S&P 500 members ex-Financials, 1.29M symbol-days since
  2016, **not one `z_idio20` bucket clears |t| = 2 in either direction**, and the deep tail does
  not bounce (+0.098%, t 0.86 at five sessions). On the broad liquid universe the same deep tail
  was +0.001% (t 0.02) and the raw-move version was **−0.264% (t −2.12)** — it keeps falling.
  Note the membership list is a 2026 snapshot, so the sample is *selected to favour* reversion and
  still does not show it. [`dislocation/README.md`](dislocation/README.md).
- **The attribution split as a signal.** Knowing a selloff was beta rather than own-name explains
  it and does not forecast it: among extended-down index names the composition buckets run +0.114,
  +0.126, +0.034, −0.090 with every t inside ±1.4. Keep the decomposition as the explanation it is.
  [`dislocation/README.md`](dislocation/README.md).
- **A 50-name universe as a noise filter.** Narrowing to the S&P 50 does not clean the test, it
  disarms it: the smallest effect detectable at |t| = 2 goes from **0.19%** (broad) to **0.23%**
  (S&P 500 ex-fin) to **0.47%** (S&P 50), against candidate effects of 0.00–0.17%. Read the S&P 50
  tables as "not measurable here", never as "measured to be zero".
  [`dislocation/README.md`](dislocation/README.md).

---

## 5. Order of work

| # | item | why now | cost |
|---|---|---|---|
| 1 | §2.2 single-name short vol at the print | pre-registered, data on disk, strongest t in the sweep work, reads existing prints the profitable way | an afternoon |
| 2 | §2.1 index premium: does the forecast gap predict the realised premium | where the capacity is; the model is already validated | a day |
| 3 | §2.1 defined-risk structure scored on the gap terciles, real option costs | the only version that can be sized at this account | a day, gated on 2 |
| 4 | §3 veto and band as filters on whichever of 1–3 survives | free, but meaningless until something survives | an hour |

**The standing protocol applies to all of it** ([`sweep_events/ROADMAP.md`](sweep_events/ROADMAP.md)
§3): one pre-registered cell per test, the hold-out untouched until the hypothesis is written, every
table reported ex-top-name and in both halves with clustered intervals, real marks and real costs,
and a stated sample size at which each hypothesis is confirmed or dropped.

**The honest summary.** What is left after a year of testing is a small, capacity-limited, carefully
sized premium harvest with a tail that has to be bought off, plus a list of things not to do that is
worth more than the harvest. That is a normal outcome for this kind of research, and it is the
opposite of the trade the project started with.
