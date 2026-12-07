# Exit signals on real option marks

*2026-10-05. Code: [`fetch_option_bars.py`](fetch_option_bars.py), [`real_marks.py`](real_marks.py),
[`exit_monitor.py`](exit_monitor.py). Report: `out/option_exit/real_marks.txt`. Per-decision-bar
state for every trade: `data/option_exit/real_state_daily.parquet`.*

**Verdict: on traded prices, no exit rule beats holding this signal's options to expiry, and the
reason is structural, not statistical.** Alpaca serves the 15-minute bars of expired contracts, so
the frozen-IV Black-Scholes path that every earlier exit test ran on
([`stopping.md`](../sweep_events/stopping.md), [`SIGNAL_EXITS.md`](SIGNAL_EXITS.md)) was replaced
with the real one for all 1,108 simulable trades. Twenty-one unfitted exits — resting take-profits
filled on the real bar high, time stops, IV crush, IV against realised, the theta hurdle, the first
opposing sweep, a trailing stop, a hard stop, and their combinations — were scored against holding
on the 436 buy-side trades that are the standing entry rule. **Not one has a ticker-clustered
confidence interval clear of zero on the right side.** Every take-profit, time stop and flow exit
costs 15–25 points against holding. The two that do not hurt (IV crush 20%, the theta hurdle) fire
rarely and are worth a point or two. A take-profit fitted leave-one-cycle-out lands at 300% — "never
sell" — in 11 of 12 folds, and a Longstaff-Schwartz policy with the observed IV path in its basis
gains +12% in-sample and loses −13% held out, as it did on the modelled path.

The book is a lottery and the exit sells the ticket. Half of the buy-side trades expire worthless,
23% return more than +100%, and the top 5% of trades are 142% of total P&L. Whatever is exited early
is, on average, the right tail that pays for the other half. The one structure in the data is
direction — exits hurt calls by 30–40 points and help puts by 5–17 — and that is the rising tape of
2025–26, not an exit rule.

---

## 1. The marks

**Fetch.** 836 distinct contracts behind the 1,108 trades; 363,276 bars; 100% returned data. Bars are
trade-based, so a contract that does not print in a bar has no bar. On these ATM monthlies that is
rarely a problem — the median trade prints in 100% of its sessions and the median staleness at a
session close is zero bars.

**Three marks on the dashboard's own 15-minute grid:**

| mark | what it is | used for |
|---|---|---|
| `mark_bs` | Black-Scholes at the frozen entry IV | reconciling the old results; reproduces `exit_rules.build_paths` to 0.00e+00 |
| `mark_last` | last traded price, carried forward | a stale cross-check |
| `mark` | the traded close where the contract printed; otherwise Black-Scholes at the **last implied vol**, repriced to the current spot | everything below |

Resting take-profits are filled only when a real bar traded **through** the level, booked at the
level with no spread; exits at a close pay a 2% half-spread; expiry settles at intrinsic for free,
as in `stopping.py`.

**How wrong was the frozen-IV mark?** On bars where the contract printed:

| sessions since entry | n bars | BS ÷ print − 1, median | IQR | BS above the print | IV vs entry, median |
|---|---|---|---|---|---|
| 0 | 13,504 | +1.0% | −1.5% … +3.6% | 62% | −1% |
| 1–2 | 46,594 | +0.1% | −4.8% … +4.9% | 51% | 0% |
| 3–5 | 66,433 | −1.2% | −8.5% … +4.5% | 43% | +2% |
| 6–10 | 85,363 | −2.6% | −14.1% … +3.9% | 37% | +5% |
| 11–20 | 78,241 | −4.0% | −34.2% … +1.2% | 29% | +13% |
| 20+ | 8,735 | −9.1% | −81.0% … −0.9% | 15% | +36% |

Small and centred for the first week, then biased **low** — the frozen-IV mark understates late-life
prints because IV on the surviving out-of-the-money contracts rises toward expiry (partly real skew,
partly the $0.01 tick floor on near-worthless options). Two consequences:

- At the daily grid the two paths agree on the question that matters: +30% printed at a close on 64%
  of trades on the real path and 65% on the modelled one, agreeing on 98% of trades.
- Intraday they do not. A resting +30% limit traded through on **75%** of trades on the real bars
  (+50%: 65%, +100%: 46%) against 62% on the modelled path. Real option prices are noisier within
  the day than a repricing off the underlying's 15-minute close, so the modelled path *understated*
  limit fills and *overstated* the damage a take-profit does (§2b).

**There is no IV crush after a sweep.** Median IV against entry at the session close, buy-side:

| close | median | p25 | p75 |
|---|---|---|---|
| entry day | −0.8% | −3.9% | +2.0% |
| 2 sessions | +0.5% | −5.4% | +7.2% |
| 5 sessions | +2.6% | −5.4% | +16.2% |
| 10 sessions | +10.8% | −4.4% | +40.3% |

IV fell 20% or more at any close (with 5+ days left) on **13%** of trades, ranging 6%–46% by cycle.
The thesis in `SIGNAL_EXITS.md` §5.2 — "the exit's only job is the vol premium" — has nothing to
act on: realised runs below implied, but implied does not come in while you hold.

## 2. The arms — buy-side, n = 436

Hold-to-expiry on this population is +19.9% mean, 37% win, 13.4 sessions. Oracle (perfect foresight
at a close) +117%. "vs hold" is the paired difference with a ticker-clustered 95% CI; "cyc+" counts
the expiry cycles in which the arm beat holding.

| arm | mean | win | exits | vs hold | 95% CI | ex-MU | cyc+ | calls | puts |
|---|---|---|---|---|---|---|---|---|---|
| hold to expiry | +19.9% | 37% | 0% | — | | | | | |
| TP +30% at a close | +1.4% | 62% | 62% | −18.5% | [−49%, +8%] | −2% | 7/12 | −34% | +17% |
| **TP +30% resting limit** | −3.8% | 73% | 73% | **−23.7%** | [−58%, +6%] | −6% | 5/12 | −39% | +10% |
| TP +50% resting limit | −4.7% | 62% | 62% | −24.6% | [−56%, +2%] | −8% | 4/12 | −40% | +10% |
| TP +100% resting limit | +0.9% | 50% | 47% | −19.0% | [−49%, +7%] | −3% | 5/12 | −29% | +4% |
| time stop 21 DTE | −0.1% | 42% | 100% | −19.9% | [−54%, +10%] | −3% | 6/12 | −33% | +10% |
| time stop 10 DTE | +2.2% | 36% | 100% | −17.7% | [−38%, +2%] | −9% | 4/12 | −25% | −2% |
| IV crush 10% | +11.0% | 36% | 44% | −8.9% | [−22%, +3%] | −3% | 5/12 | −10% | −7% |
| **IV crush 20%** | +21.8% | 38% | 15% | **+1.9%** | [−2%, +5%] | +3% | 8/12 | +2% | +3% |
| IV/RV20 ≥ 1.25 | −5.9% | 38% | 99% | −25.8% | [−56%, +0.2%] | −10% | 3/12 | −36% | −3% |
| IV/RV20 ≥ 1.50 | +4.2% | 39% | 98% | −15.7% | [−32%, +0.0%] | −7% | 4/12 | −23% | −1% |
| **theta hurdle > 0.25 ATR** | +20.7% | 36% | 55% | **+0.8%** | [−1%, +3%] | +1% | 9/12 | −1% | +4% |
| opposing $1M sweep, any side | +0.9% | 36% | 58% | −19.0% | [−53%, +8%] | +0% | 4/12 | −33% | +12% |
| opposing $1M sweep, lifted offer | +4.4% | 39% | 31% | −15.5% | [−46%, +5%] | +2% | 6/12 | −27% | +10% |
| trail: armed +30%, give back 30% | −3.6% | 43% | 69% | −23.5% | [−57%, +4%] | −6% | 3/12 | −36% | +5% |
| stop −50% | +16.1% | 26% | 71% | −3.7% | [−14%, +6%] | −3% | 7/12 | −8% | +5% |
| TP30 limit + 21 DTE | −1.4% | 52% | 100% | −21.3% | [−56%, +10%] | −3% | 6/12 | −35% | +11% |
| TP30 limit + IV crush 20% | −3.2% | 72% | 76% | −23.1% | [−58%, +7%] | −5% | 5/12 | −38% | +11% |
| TP30 limit + opposing sweep | −3.8% | 63% | 88% | −23.7% | [−59%, +7%] | −5% | 5/12 | −38% | +8% |
| TP50 + 21 DTE + IV crush 20% | −1.1% | 45% | 100% | −21.0% | [−55%, +9%] | −4% | 6/12 | −35% | +9% |

Four readings:

- **Every rule that exits often loses to holding by 15–25 points**, calls and combinations alike. The
  resting +30% target wins 73% of the time and still returns −3.8%: the 27% it never reaches average
  near −100%, and the +30% it banks is a fraction of what the winners went on to do.
- **The two arms with a positive mean difference barely act.** IV crush 20% exits 15% of trades for
  +1.9% [−1.6%, +5.3%]; the theta hurdle exits 55% of trades, almost all in the final days when the
  option is already decided, for +0.8% [−1.3%, +2.6%]. Nine of twelve cycles is the most consistent
  sign in the table, on an effect of under one point.
- **Direction is the whole story.** Calls lose 25–40 points under every exit; puts gain 4–17. In a
  tape where calls ran (MU, NVDA, PANW, AVGO) and puts bled, cutting a put early saves its decay and
  cutting a call forfeits its run. The same asymmetry was the EDGE_TESTS verdict on the entry; here
  it is the only thing an exit could learn, and it is a regime, not a rule.
- **Nothing in flow helps.** An opposing $1M sweep after entry fires on 58% of trades and exiting on
  it costs 19 points; restricting it to prints that lifted the offer halves the firing rate and still
  costs 16. The feed's opposing prints are not a reversal signal on this horizon.

The all-ISO population (n = 1,108, hold +8.9%) says the same thing with tighter intervals: the
IV/RV 1.25 exit (−14.7%, [−33%, −0.6%]) and the −50% stop (−7.0%, [−13%, −1.7%]) have CIs entirely
below zero; the theta hurdle is +1.5% [−0.5%, +3.2%] in 7/12 cycles; the 10-DTE stop −12.2%
[−28%, +0.2%].

### 2b. Did the mark change the answer?

Same unfitted arms, same 436 trades, on the frozen-IV path:

| arm | frozen-IV vs hold | real vs hold |
|---|---|---|
| TP +30% at a close | −19.6% | −18.5% |
| TP +30% resting limit | **−36.5%** [−69%, −8.5%] | −23.7% [−58%, +6%] |
| TP +100% resting limit | −30.2% [−59%, −6%] | −19.0% [−49%, +7%] |
| time stop 21 DTE | −19.1% | −19.9% |
| opposing $1M sweep | −19.7% | −19.0% |
| stop −50% | −4.5% | −3.7% |

Close-based exits are indifferent to the mark. Resting limits looked 13 points worse on the modelled
path because it fills them less often (62% against 73%). **The modelled path was conservative on
every take-profit and the sign of every verdict survives.** This closes the open caveat in
`stopping.md` §8 and `SIGNAL_EXITS.md` §5.4.

## 3. Gate 0 on real marks — one free parameter

Fit the best resting take-profit (10%–300%) on eleven cycles, score the twelfth:

| | fitted level | beat hold, held out | mean vs hold |
|---|---|---|---|
| all ISO (n 1,108) | 300% in 8/12 folds; 40%, 100%, 120%, 120% otherwise | 5/12 | **−12.4%** |
| buy-side (n 436) | 300% in 11/12 folds; **10%** when May 2026 is held out | 6/12 | **−16.1%** |

300% is the top of the search range: on real marks, "take profit" fits to "never". The one fold that
fits 10% is the one trained without May 2026 (MU ×10 at +600%, PANW +1,105%), and it then scores
+4% against a hold of +170% on that cycle (−166 points). The parameter is as unstable as it was on
the modelled path, for the same reason.

## 4. LSMC with the IV path in the basis

Return since entry (cubic), vol-scaled time left, drawdown from peak, **IV relative to entry, IV
over 20-day realised**, favourable move, and interactions. Backward induction on decision bars
remaining, 2% cost at a close, leave one cycle out:

| population | in-sample vs hold | held-out vs hold | positive cycles | vs resting TP30 |
|---|---|---|---|---|
| all ISO | +9.7% | **−8.8%** | 4/12 | −0.9% |
| buy-side | +12.2% | **−12.6%** | 4/12 | — |

Giving the regression the real IV path changes nothing: the 20-point in-sample/held-out gap of
`SIGNAL_EXITS.md` §3 is reproduced (+9.7% / −8.8%). The IV terms have nothing to carry, because
§1 showed IV does not move systematically after entry. The held-out policy exits 50–100% of trades
per cycle and does worst in exactly the cycles where holding paid (Apr −23%, May −62%).

## 5. Why the result is structural

| | buy-side, 436 trades |
|---|---|
| expire worthless (< −95%) | 51% |
| return more than +100% | 23% |
| top 5% of trades, share of total P&L | 142% |
| hold-to-expiry by cycle, calls | −39, +13, −32, +36, −93, −29, **+249, +198**, +16, −55, −33, +43 |
| hold-to-expiry by cycle, puts | +56, +70, +50, −51, +23, −20, −100, −56, −81, +98, −18, −65 |
| DTE at entry, median (IQR) | 17 days (10–25) |

The contracts are short-dated ATM options bought after a sweep that, per `EDGE_TESTS.md` §4,
precedes *smaller* moves and falling realised vol. Most of them go to zero; the P&L is two cycles of
one direction. Any rule that converts the distribution's body into cash forfeits its tail, and the
tail is where the mean lives. An exit rule would need a signal about *which* trades are in the tail.
Post-entry drift has none (`SIGNAL_EXITS.md` §1), IV has none (§1 here), and the opposing flow has
none (§2).

## 6. What to carry forward

1. **The exit for this signal is expiry** (or Robinhood's 15:30 force-close on expiry day). Size for
   it: a position that cannot be carried to a 100% loss is too big — `ACCOUNT_SIZING.md`.
2. **Exit signals are posted as information, with their record attached.** `exit_monitor.py` marks
   each open position every 15 minutes from Alpaca (quote, greeks, IV on the indicative feed), reads
   the sweeps since entry from Quant Data, and posts to Slack when a level is traded through, IV
   moves 20% off entry, an opposing $1M sweep prints, a time threshold passes, the theta hurdle is
   crossed, or the LSMC verdict flips. Each post quotes this table's row for that signal, so the
   alert that says "+30% bid" also says "−24 points against holding, −39 on calls, +10 on puts".
3. **The LSMC-live line is a model, not a backtest.** It answers "what must the next two weeks look
   like for holding to beat selling" with inputs stated as moves over the hold; it is on every
   status post. It is not evidence that selling is right — §4 is the evidence on that.
4. **Direction-conditional exits are the regime.** "Hold calls, cut puts" would have paid in 2025–26
   and would have been exactly wrong in a falling tape (`stopping.md` §3 saw the opposite sign on
   its training slice). Do not encode it.
5. **Forward test.** Every monitor poll appends the position state to
   `data/option_exit/exit_monitor_log.parquet`. Once there are 25+ closed positions, score the
   signals the same way as §2 on real fills instead of real bars.
6. **Use the real bars for everything downstream.** `data/option_exit/option_bars_15min.parquet` is
   the mark for any option P&L question in this repo from now on; the frozen-IV path is for
   reconciling old numbers only.

## Running it

```bash
source .venv/bin/activate
python research/option_exit/fetch_option_bars.py           # ~1 min, cached
python research/option_exit/real_marks.py --quick           # §1 + §2, ~3 min
python research/option_exit/real_marks.py                   # + Gate 0 and the LSMC, ~15 min
python -m pytest research/option_exit/test_real_marks.py -q  # booking rules

python research/option_exit/exit_monitor.py --status            # mark every open position
python research/option_exit/exit_monitor.py --once --dry-run    # what would post
python research/option_exit/exit_monitor.py                     # poll and post; see deploy_exit_monitor.sh
```

Positions are declared in `data/option_exit/positions.json` (the Robinhood MCP is tool-layer only,
so a standalone poller cannot read them). Entry IV and spot are back-filled from the underlying bar
at `entry_ts` on the first run.
