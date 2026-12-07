# Underlying-driven exit model for a long option — plan

*2026-09-30. Written against the open position: NVDA 2026-10-16 230 put, 1 lot, filled 5.45 at
13:54 ET. Prototype: [`lsmc_live.py`](lsmc_live.py). Grid output: `data/option_exit/lsmc_live_grid.parquet`.*

> **Status, 2026-10-05.** §7(b) and §7(d) were superseded by real data: Alpaca serves the
> traded 15-minute bars of expired contracts, so the projection was checked against every
> contract in the sweep log and the exit arms were replayed on real marks —
> [`REAL_MARKS.md`](REAL_MARKS.md). Phase 4 is built as [`exit_monitor.py`](exit_monitor.py):
> it marks each open position from Alpaca, reads the flow since entry from Quant Data, runs
> this model's hold-vs-sell line, and posts exit *signals* to Slack with their backtest
> record attached. The IV-as-state question (phase 5) is answered by the observed IV path:
> there is no post-entry crush to model on median, and the optional `iv_path` argument stays flat.

## 1. What the model is

Three layers, in this order:

1. **Simulate NVDA.** Paths of the underlying price at each remaining session close. This is
   where every assumption lives, and each one is stated as a move over the hold: the expected
   move at expiry and the one-sigma move. Nothing annualised reaches the user.
2. **Project the option.** Along each path, the option's mark, delta and P&L, repriced at the
   vol implied from the live mid. This is the "projected delta and P&L" — a fan per session.
3. **Decide.** Longstaff-Schwartz on the underlying: at each session close, regress the P&L of
   continuing on NVDA's price and sell where the P&L you can lock in now (bid, less commission)
   beats it. Fitted on one path set, evaluated on an independent one, so nothing is in-sample.

The output is not a verdict. It is the expected P&L of *sell now* against *hold to expiry*
against *the policy*, the win probabilities and tails, the expected NVDA move at which the two
choices tie, and the policy's sell regions in NVDA price per session.

## 2. Today's inputs

| | |
|---|---|
| NVDA | 230.48 · put 230 · 12 sessions left |
| Option | entry 5.45 · mark 5.50 · bid/ask 5.45/5.55 · implied vol from mid **30.8%** |
| Sell now | P&L **−$1** (at entry, less half the spread and commission) |

One-sigma NVDA move over the remaining 16 days, by vol assumption:

| assumption | vol/yr | 1σ move over the hold |
|---|---|---|
| last 10 sessions realised | 20.7% | ±4.4% |
| last 20 sessions realised | 27.7% | ±5.8% |
| implied | 30.8% | ±6.5% |
| last 60 sessions realised | 39.1% | ±8.2% |

*Parametrisation rule: "expected move" is E[S_T/S_0 − 1], a number like −2%; "vol" is what sets
the swings and is shown as the 1σ move. The earlier grid's ±30% was an annualised drift, which
over 16 days is a ±1.3% expected move — that presentation was the mistake, not the model.*

## 3. Projected delta and P&L — base case (20-day realised vol, no view)

| session | NVDA p5 / p50 / p95 | E[delta] | E[P&L] | P&L p5 / p95 | p(win) |
|---|---|---|---|---|---|
| Oct 01 | −2.5% / 0 / +2.5% | −0.46 | +$1 | −$239 / +$295 | 0.46 |
| Oct 07 | −6.2% / 0 / +6.5% | −0.48 | −$14 | −$500 / +$867 | 0.39 |
| Oct 12 | −8.0% / 0 / +8.5% | −0.49 | −$27 | −$544 / +$1,244 | 0.35 |
| Oct 16 (expiry) | −9.3% / 0 / +9.8% | −0.49 | −$39 | −$545 / +$1,540 | 0.34 |

Delta stays near −0.5 in expectation because the paths are symmetric; per path it walks to −1
or 0. Holding a no-view put that is priced at 30.8% vol while the stock realises 27.7% bleeds
about $40 in expectation and wins one time in three.

## 4. Decision grid — expected P&L per contract

| vol (1σ) | E[move] | hold | policy | policy p(win) | policy p5 / p95 | edge vs sell now | decision |
|---|---|---|---|---|---|---|---|
| 20.7% (±4.4%) | 0 | −$164 | −$12 | 0.43 | −$193 / +$199 | −$11 | SELL |
| 27.7% (±5.8%) | 0 | −$29 | −$5 | 0.43 | −$236 / +$229 | −$5 | SELL (≈ tie) |
| 30.8% (±6.5%) | 0 | +$31 | +$19 | 0.25 | −$545 / +$1,339 | +$19 | HOLD (≈ tie) |
| 39.1% (±8.2%) | 0 | +$192 | +$178 | 0.36 | −$545 / +$2,157 | +$178 | HOLD |
| 27.7% | **−2%** | +$220 | +$215 | 0.43 | −$545 / +$1,979 | +$216 | HOLD |
| 27.7% | **+2%** | −$216 | −$19 | 0.42 | −$251 / +$265 | −$18 | SELL |

Bootstrap of NVDA's own returns (fat tails, clustering) lands within ~$25 of the lognormal on
every row. Monte-Carlo standard error is about $3.

**Indifference expected move** — how far down you must expect NVDA by expiry for continuing to
match selling now:

| vol assumption | indifference move |
|---|---|
| 10-day realised | −0.86% |
| 20-day realised | −0.12% |
| implied | +0.19% |
| 60-day realised | +2.32% |

So: if the next two weeks look like the last two, the trade is a coin flip that needs *any*
bearish lean to justify. If they look like the last three months (the August/September swings),
you hold even expecting NVDA up 2%.

## 5. What the policy actually does

Sell regions in NVDA price, from the regression, at 100k paths:

- **Bearish view (−2%) or 60-day vol:** hold. Cut only if NVDA rallies to ~243–250 (put down
  ~$480, salvage the last 10%), and in the final three sessions sell if NVDA is pinned at
  229–232, where the put is all time value about to decay to nothing. **No take-profit region.**
  With drift or vol on your side, the policy never sells a winning put.
- **10-day vol, no view:** sell at the first close anywhere between ~213 and ~248 — the put is
  overpriced for how NVDA is moving, so exit up or down. It holds only below ~213 (put ~$1,400
  in profit, delta ≈ −1, no vol premium left to pay).
- **20-day vol, no view:** regions are noise. The edge is ~zero everywhere, so there is nothing
  to exploit; the honest output is "tie".

A take-profit rule appears in none of these because a lognormal (or a bootstrap) has no notion
of a move that exhausts. It shows up only if the drift is modelled as *decaying* — the move you
expect happens and then stops. That is a phase-2 path model, and it is the mechanism any
"sell into the move" intuition rests on.

## 6. Build

**Inputs.** Position and quote from the Robinhood MCP (`get_option_positions`,
`get_option_quotes`, `get_equity_quotes`); imply vol from the mid at our own τ and r. NVDA
daily bars from `data/alpaca_cache/stocks/1Day/sip_all/`. Event dates from
`research/sweep_events/earnings.py` and `fomc.py`; add peer earnings (MU reports tonight).

**Underlying model** — one module, three switches:
- `move`: expected move to expiry. 0 = no view. Or solved for (indifference).
- `sig_p`: vol over the hold. Default = blend of 10/20/60-day realised shrunk toward implied;
  §7(c) decides the weights.
- generator: `gbm` · `boot` (exists) · `jump` (known-date mixture sized from the name's own
  event moves — MU tonight is a jump, not diffusion) · `decay` (drift that fades over n
  sessions; the take-profit mechanism).

**Option projection.** Black-Scholes at implied-from-mid; delta per path; IV path flat by
default (an IV-crush test moved the edge by ~$1 at this tenor). Optional: IV as a
mean-reverting state variable, which is when LSMC beats a lattice.

**Decision.** LSMC on log-moneyness with a hinge at the strike; two-pass; costs = half the
live spread plus commission on any early exit, nothing at expiry.

**Outputs per poll:** the §3 fan, the §4 grid, the indifference move, sell regions per session
in NVDA price, and a flag when the decision under the default assumption flips. Runner polls
every 15 minutes in RTH, one process per open option, Slack webhook on flip. Suggested GTC
limit from the sell region — reviewed, never auto-placed.

## 7. Validation, before any output is trusted

- **(a) Martingale sanity.** `sig_p = implied, move = 0, flat IV` → edge ≈ costs, tie. Passes
  today (+$19 on a $545 position). Make it a test.
- **(b) Projection vs reality.** The delta/P&L fan is a forecast of option prices and can be
  checked. Pull `get_option_historicals` on the two GOOG 340 calls closed this morning and on
  this NVDA put as it ages; compare projected mark at realised NVDA to the actual mark. This
  measures the IV-path error directly.
- **(c) Vol forecast.** On NVDA's daily history: which of 10/20/60-day realised or implied best
  predicts the next 12 sessions' realised vol? The default `sig_p` is whichever wins. Cheap —
  bars are cached — and it decides most of §4.
- **(d) Historical replay.** Robinhood serves expired NVDA contracts (`state='expired'`) and
  their bars. Replay the policy over past ATM monthly puts and calls, with `move = 0` and
  `sig_p` from (c), against hold-to-expiry and a flat take-profit. This is the model's own
  backtest and needs no sweep log.
- **(e) Paper-forward.** Log every decision the runner would make on live positions from today.

## 8. Phases

| # | deliverable | effort | gate |
|---|---|---|---|
| 1 | `lsmc_live.py` → `Contract.from_mcp()`, `decay` and `jump` generators, test for (a) | 1 day | — |
| 2 | (b) + (c) as scripts writing parquet under `data/option_exit/` | 1 day | 1 |
| 3 | (d) replay over expired NVDA chains | 1 day | 2 |
| 4 | Runner + Slack + droplet | 1 day | 3 says the policy beats hold and a flat target |
| 5 | IV as a state; multi-position | later | 4 |

## 9. On today's position

- Without a view, the decision is a tie at 20-day vol and a small hold at implied. The put is
  priced for ±6.5% over the hold; NVDA has delivered ±5.8% over the last twenty sessions and
  ±8.2% over the last sixty.
- MU reports after the close. NVDA's sympathy move is the one scheduled jump inside the hold
  and the flat-vol paths do not contain it. It is symmetric for a put; it widens both tails.
- No NVDA earnings before expiry. Robinhood force-closes at 15:30 ET on Oct 16.
- The policy's only structural sells for a holder with a bearish lean are: salvage above ~245,
  and pin at the strike in the last three sessions. Everything else is "hold".
