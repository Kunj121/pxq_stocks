# Sweep signals — what is settled, what is open, and how the next tests run

*2026-10-07. A working plan, not a result. Each item names the hypothesis, the statistic that
decides it, the data already on disk, and the pre-registered cell where one exists. Update the
status column as tests land; move settled items to §1.*

> **For the conclusion rather than the queue, read [`../WHAT_TO_TRADE.md`](../WHAT_TO_TRADE.md):**
> the one effect that survived across every lane (the volatility risk premium), the three ways to
> express it ranked by evidence, and what not to confuse with a signal. This file is the test
> queue that feeds it.

---

## 1. Settled

What the research established, with the document that holds the evidence. Nothing here needs
re-running unless the data changes.

| claim | verdict | where |
|---|---|---|
| A buy-side ISO sweep predicts the underlying's direction over 1–20 sessions | **No.** Market-adjusted drift vs same-name placebo +0.002σ ± 0.07σ at 5 sessions on 3,945 prints ≥ $500k; ±0.04σ at $250k. Sold side flat too. | [`UNDERLYING_DRIFT.md`](UNDERLYING_DRIFT.md) |
| The option P&L of the sweep strategy is a directional edge | **No.** Headline +8.9% does not survive clustering, concentration (MU > 100% of P&L) or the vol-adjusted placebo. Bull-only in a rising tape. | [`EDGE_TESTS.md`](EDGE_TESTS.md) |
| Sweeps precede jumps | **No.** Fewer large moves after a print, falling realised vol, badge worst. | [`EDGE_TESTS.md`](EDGE_TESTS.md) §4 |
| An exit rule beats holding to expiry | **No**, on modelled and on real marks. The P&L is a lottery; every exit sells the tail. Fitted exits do not transfer. Signal-conditional exits do not transfer. | [`../option_exit/REAL_MARKS.md`](../option_exit/REAL_MARKS.md), [`stopping.md`](stopping.md), [`../option_exit/SIGNAL_EXITS.md`](../option_exit/SIGNAL_EXITS.md) |
| IV collapses after a sweep (so sell on crush) | **No.** Median IV change over the first week ≈ 0; a 20% drop happens on 13% of trades. | `REAL_MARKS.md` §1 |
| A moving-average crossover adds to the entry | **No** positive cell. One negative cell survives a family-wise correction: aligned prints inside 10 sessions of a fresh EMA26/SMA100 cross. | [`MA_GRID.md`](MA_GRID.md) |
| Dealer gamma gates or maps the move | **No**, twice. What looked like gamma was the IV ratio. | [`GAMMA_REGIME.md`](GAMMA_REGIME.md), [`GAMMA_LIQUIDITY.md`](GAMMA_LIQUIDITY.md) |
| Realised vol after a sweep runs below the IV paid | **Yes**, every cycle. RV/IV median 0.93; entry IV over trailing RV predicts the forward RV ratio at clustered t ≈ 11. | [`GAMMA_LIQUIDITY.md`](GAMMA_LIQUIDITY.md) §5, `SIGNAL_EXITS.md` §1 |
| The strategy scales down to a small account | **No.** A $10k account at a 10% cap halves with 91% probability. | [`ACCOUNT_SIZING.md`](ACCOUNT_SIZING.md) |
| The underlying reverts after a badged print, conditional on extension (the fade) | **No**, as a trade. Pre-registered h=5 CI [−0.020, +0.221] spans zero. Sign is right and only appears at \|z20\|>1 (+0.099σ vs −0.047σ), but it is 0.71% of the underlying over 5 sessions — clears stock costs, not option spread plus theta. | [`FADE.md`](FADE.md) |

Three method facts that are now standing rules:

- **Score any directional claim in the underlying first**, in sigma units, beta-adjusted, against a
  same-name placebo, clustered by ticker-week. The option version is built only after the stock
  shows a drift with a known horizon. (`underlying_drift.py` is the template.)
- **Real option marks for any option P&L.** Alpaca serves 15-minute bars for expired contracts
  (`../option_exit/fetch_option_bars.py`). The frozen-IV path is for reconciling old numbers.
- **Split-adjust, never dividend-adjust, when a vendor spot is the reference.** A dividend-adjusted
  close against a raw print manufactured a −0.06σ same-day drift at t = −3.8.

## 2. Open — ranked

Each item: the hypothesis as a sentence, the statistic, the data in hand, and what "pass" means.
Priority reflects the prior from §1 and the cost of the test.

### 2.1 The vol side as a trade — **first**

**Hypothesis.** Selling ATM premium on a name at the moment a large sweep prints, delta-hedged,
earns more than selling it on a random day in the same name, because realised vol falls after
prints and the IV paid is already above trailing realised.

**Why first.** It is the only effect that held in every cycle, and the straddle version in
`EDGE_TESTS.md` §4 already shows sweep sessions beating random sessions by 19 points for a vol
seller (t 2.7), 38 points on badged prints (t 4.5). It was never scored as a trade, and the real
option bars now make that direct.

**Test.** Short the ATM straddle at the first option bar after the print, hedge delta with the
stock at each session close, exit at 5 and at 10 sessions. Score (a) the delta-hedged P&L in
premium units and (b) realised minus implied over the hold, both against five placebo days on the
same name. Charge both legs' half-spreads at entry and exit and the stock's spread on each hedge.
Buy-side and badged subsets; floors $250k / $500k / $1M; split halves; ticker-week clusters.

**Pass.** Paired difference vs placebo with a clustered CI clear of zero in both halves, after
costs, on the pre-stated subset: buy-side ≥ $500k, 5 sessions. Everything else is exploratory.

**Data.** `data/option_exit/option_bars_15min.parquet` covers the 836 traded contracts; the
straddle needs the other leg, so extend `fetch_option_bars.py` to pull the paired strike. One
Alpaca call per 100 contracts.

### 2.2 A generic event-scoring harness — **second**

**What.** Generalise `underlying_drift.py` to take any event list (ticker, timestamp, direction,
optional label) and emit the same tables: sigma units, beta-adjusted, same-name placebo,
ticker-week clusters, split halves, cumulative forward view, MDE line. Everything below plugs in.

**Why.** Each remaining item is then an hour, not a week, and every result is on the same footing.

### 2.3 Intraday horizons

**Hypothesis.** The print moves the stock on a minutes scale through dealer hedging, then reverts.
Every horizon tested so far is a session close.

**Test.** Favourable move at 15, 30, 60, 120 minutes and to the close, from the 15-minute bar
containing the print, on `data/bars_15min_raw.parquet` (130 names; extend via the archived cache
for the rest). Sigma from the trailing 20 sessions of 15-minute returns. Same placebo design.

**Pass.** A drift at ≤ 60 minutes with a clustered CI clear of zero in both halves, in the same
direction at $250k and $500k. Tradeable only in stock; the cost bar is a few basis points.

### 2.4 Confirmed opening via open-interest change

**Hypothesis.** Only prints that show up as new open interest the next morning are opened
positions; the rest are closes and carry no view. The vendor's `isOpeningPosition` is inferred.

**Test.** For each print, next-session OI change on the swept contract from
`qd_get_open_interest_change`; label confirmed-open where ΔOI ≥ print size. Rescore the drift
(§2.2 harness) on confirmed opens only, and the straddle test (§2.1) by the same split.

**Pass.** The confirmed-open subset shows what the full set does not, with the unconfirmed subset
flat. One comparison.

### 2.5 The fade — **settled 2026-10-20, no; see [`FADE.md`](FADE.md)**

**Hypothesis.** Aligned prints inside 10 sessions of a fresh EMA26/SMA100 cross in the sweep's
direction precede a move *against* the print (the one cell that cleared the grid correction in
`MA_GRID.md`, re-read as contrarian).

**Test.** That cell only, in the underlying, 5 and 10 sessions, against placebo. No grid.

**Pass.** Negative drift with a clustered CI clear of zero, both halves. If it passes, the signal is
"extended name just swept", not the flow.

### 2.6 Recurrence and net positioning

**Hypothesis.** A second or third same-direction print in a name within five sessions, or a
20-session signed premium strongly one-sided net of the sold side, carries more than a single print.

**Test.** Score by prior-5-session count (0 / 1 / 2+) and by signed-premium tercile. The flow-sign
variable in `GAMMA_REGIME.md` §2 (customers net sold both legs → +24.7%, t 1.7) is the lead.

**Pass.** A monotone relationship across the buckets, top bucket clear of zero, both halves.

### 2.7 The pre-earnings population

**Hypothesis.** If informed flow exists in this feed it concentrates before scheduled events. The
strategy excludes prints with earnings inside the hold; those prints have never been scored.

**Test.** Prints with a report date within 10 sessions: drift into the report (close before) and
through it (close after), in sigma units, against placebo days in the same pre-earnings window of
other quarters for the same name. Earnings dates from `data/earnings_dates.parquet`.

**Pass.** Drift into the event clear of zero, both halves, at $250k and $500k.

### 2.7b The daily sweep count as a volatility feature — **run 2026-10-12, lead**

**Hypothesis.** The number of qualifying ISO sweeps in a session predicts SPY's realised vol over
the following sessions beyond VIX and trailing realised vol.

**Result.** [`VOL_MODEL.md`](VOL_MODEL.md). Beside a HAR + VIX model with OOS R² of 0.62 on
five-session variance, the ISO count carries a Newey-West t of 4.1 to 4.5 in sample inside the
flow window and improves the out-of-sample forecast on 340 sessions by 3.5% RMSE and 11% QLIKE,
Diebold-Mariano t −1.7 to −1.9. Nothing at one day, nothing on close-to-close variance, nothing
from the badge, ETF or bullish-share counts. A lead, not a result: the forward test is the DM t
on `vol_model.parquet` as sessions accumulate; the threshold is |t| ≥ 2.5 on both the Parkinson
and the close-to-close target.

### 2.7c TimesFM as a feature in the vol model — **run 2026-10-13, result on one target**

**Hypothesis.** A pretrained time-series foundation model forecasting the log variance series
carries information the HAR + VIX regression does not.

**Result.** [`TIMESFM.md`](TIMESFM.md). Zero-shot TimesFM 3.0 with VIX and the return as
covariates, stacked as one more regressor beside the full base: DM t −3.5 / −2.1 / −3.6 on the
one-day, five-session and close-to-close targets over 2019-2026, but only the close-to-close gain
survives on the 717 sessions after the model's pretraining data ends (t −2.2, QLIKE t −3.5, R²
0.23 to 0.25). It is a learned HAR, not new information: it displaces the 22-day realised term.
The ISO count is orthogonal to it: beside the TimesFM-augmented base its five-session DM t goes
from −1.9 to −2.1 ($1M) and −1.7 to −1.9 ($250k), still nothing at one day or close-to-close.
Both run forward in `vol_model.txt` §2-4. `vol_model.py` reads the cache if present and skips the
model if not; `timesfm_forecast.py` extends the cache (Apple silicon only).

### 2.7d The Tharp market type as a conditioner — **run 2026-11-01, lead on the vol side**

**Hypothesis.** The sweep's edge depends on the market type the print lands in.

**Result.** [`REGIME_CUT.md`](REGIME_CUT.md). Direction is null in every regime
(bull −0.024σ, sideways −0.006σ, bear +0.195σ, all spanning zero; 1 clear cell in 24,
negative, "print into an extended name" again). The option-P&L tilt toward sideways is MU.
What does move: realised vol runs twice as far under the IV paid when SPY's Market SQN is in
the sideways band — −0.127 vs −0.052 log, gap −0.088 at clustered t −3.6, unchanged by entry
IV, name sigma, `iv_ratio`, prior RV or hour, and not inherited from the index (SPY's own
`log(RV5/VIX)` tilts the other way over 2018-2026 and is flat inside the vol window).
Badge-only is the same sign at t −1.7. Pre-registration and kill condition are in §"Pre-registration"
of that file; the cheap next step is extending the vol table back over the full flow window.

**Structural note for every item above.** The flow window holds **8 bear sessions out of 460**,
so no item here can be gated on a bear market with this feed.

### 2.8 Index and ETF flow as a market signal

**Hypothesis.** The excluded SPY/QQQ/sector-ETF sweeps, aggregated into a daily net signed premium,
predict the next session's index return.

**Test.** Daily series, 2024-12 to date; next-day SPY return on the signed-premium tercile; also
on the buy-side-only version. Clustered by week.

**Pass.** Top minus bottom tercile clear of zero, both halves. Different signal, same harness.

## 3. Protocol — the rules every test above follows

1. **Write the hypothesis, statistic, subset and threshold before running.** One pre-registered
   cell per test; everything else is labelled exploratory in the write-up.
2. **Hold out the last six months.** Explore on 2024-12 to 2026-03; confirm on 2026-04 to date;
   then forward. The hold-out is not looked at until the hypothesis is written.
3. **Report every table with its comparison count**, ex-top-name, both halves, and ticker-week
   clustered CIs. Any grid gets the family-wise permutation from `ma_grid.py`.
4. **Measure at $250k; decide capacity later.** Three times the clusters. Premium is a covariate.
5. **Underlying first.** No option version until the stock shows the drift and its horizon.
6. **Real marks and real costs.** Traded option bars, both spreads, the stock's spread on hedges.
7. **A stopping rule per hypothesis.** The current interval gives the sample needed to resolve
   0.10σ (the scorer prints it); the forward test runs to that n or to a dated review, then the
   item is confirmed or dropped.
8. **Paper in stock, not options**, to measure fills and slippage on the live feed.

## 4. Forward test, as it stands

`python research/sweep_events/underlying_drift.py --update` extends the flow cache and rescores;
§5 of `UNDERLYING_DRIFT.md` is the running view. The exit monitor
(`../option_exit/exit_monitor.py`) logs every poll's position state to
`data/option_exit/exit_monitor_log.parquet`. Both accumulate without intervention; review monthly.

| hypothesis | statistic | n now | n needed for 0.10σ | status |
|---|---|---|---|---|
| buy-side ≥ $500k, 5-session drift | market-adjusted vs placebo | 3,928 | ~1,800 | **resolved: null** |
| buy-side ≥ $1M, 5-session drift | same | 1,408 | ~1,700 | null at ±0.11σ; resolves itself |
| 2.1 straddle, buy-side ≥ $500k, 5 sessions | hedged P&L vs placebo | — | — | not started |
| 2.3 intraday ≤ 60 min | sigma move vs placebo | — | — | not started |
