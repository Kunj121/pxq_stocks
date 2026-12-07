# AUTO entry mechanics: gate on the ask, or work the order at the mid?

**Date:** 2026-11-23. **Code:** `backtest_execution.py` (fetch, run, reconcile).
**Data:** `data/badge_flow/` for the prints, `data/quantdata_trades/<session>/<osi>.parquet`
for the quote path (Quant Data unconsolidated flow: every trade on the contract with the bid
and ask at that moment, from one minute before the print to 15:56 ET). Results in
`out/sweep_events/execution_backtest_2026.parquet`.

## The question

Live, the AUTO sleeve lost 3.35 % a lot over 20 lots (t −2.45). On the eight lots with full
quote records the bid itself rose 0.7 % over the hold while we lost 5.2 %: we buy the ask and
sell the bid on 2–10 % wide contracts. Two fixes were on the table: (2) gate the entry on
ask/print instead of mid/print, (3) rest a limit at the mid for 10 minutes instead of crossing.

## Population

Badge flow screened as the droplet unit screens it (premium ≥ $1M, 0–60 dte, OI ≥ 2, no SNDK,
ASK/ABOVE_ASK, the unit's trade types), AUTO route only, printed 09:30–15:30 ET, first print
per contract per session, index underlyings dropped. 2026-01-02 → 2026-11-20: **1,516 prints**.

## What the quote path can and cannot see

Between trades the quote is carried forward; before the first trade the print's own quote is
used. Reconciled against the 12 live lots whose ask at arrival was logged:

| | live ask vs print | replay's carried ask vs print |
|---|---|---|
| mean | +3.6 % | +1.0 % |

The re-quote after a sweep happens without a trade, so **the replay enters ~2 points too
cheap**, and the bid at the next trade after a target is crossed overshoots the target, so
target exits are fatter than live (+6.1 % vs +3.2 %). Per-lot exits differ from live by ±5 %.
Consequences: the replay's as-run return (−1.7 %) is an upper bound on the live sleeve
(−3.4 %); **option 2 is unobservable historically** (the ask it gates on is the re-quote);
option 3's fill rate and half-spread saving are measurable because a limit fills on a trade
printing at or below it, which the data records.

## Results, 2026, $10k a lot

| variant | entered | mean/lot | t (session) | win | $ |
|---|---|---|---|---|---|
| as run (mid gate, cross the ask) | 1,478 / 1,516 | −1.72 % | −5.6 | 56 % | −254k |
| mid limit, 10 min, else skip (option 3) | 1,006 (66 %) | −1.42 % | −3.6 | 60 % | −143k |
| mid + ¼ spread limit | 1,100 (73 %) | −1.94 % | −5.4 | 57 % | −213k |
| as run, skip spread > 4 % | 1,030 (68 %) | −0.92 % | −2.7 | 58 % | −95k |
| mid limit + skip spread > 4 % | 733 (48 %) | −1.19 % | −2.7 | 59 % | −87k |

Option 3 mechanics: fills 66 % on the trade-through standard, **52 % on the quote-touch
standard that Alpaca paper uses** (its docs: a buy limit fills only when the best ask reaches
it; no price improvement, no queue). Median 79 s from print to fill, 90th percentile 6 min.
Paired saving on filled prints **+1.35 % a lot (t 7.4)**, by spread at arrival:

| spread | prints | as-run mean | mid fill rate | saving when filled |
|---|---|---|---|---|
| < 2 % | 602 | −0.2 % | 70 % | +0.4 % |
| 2–4 % | 412 | −2.1 % | 71 % | +1.4 % |
| 4–6 % | 197 | −2.0 % | 62 % | +1.9 % |
| > 6 % | 266 | −4.7 % | 57 % | +3.6 % |

The 34 % it cannot fill are the prints that ran away: +0.5 % as-run in the replay (61 %
positive) at the replay's too-cheap entry. Live, the seven lots whose ask had re-quoted more
than 3 % over the print averaged −5.6 %, so in practice the unfilled set is the chased set,
not a set of missed winners. Fill rate 60–78 % and saving 0.6–2.1 % in every month of 2026.

Option 2 on the 20 live lots with the ask logged: parking anything over +3 % removes 7 lots
averaging −5.6 % and moves the sleeve from −3.1 % to −1.7 % a lot. It passes CAT (−11.7 %,
filled under the print, 9 % spread) and PLTR (−12.9 %, 6 % spread).

## Verdict

**Option 3.** It is the only one with a measurable mechanism, it takes half the spread on
every fill, and a limit resting at the arrival mid does not fill while the ask is re-quoting
up, so it carries most of option 2's chase filter implicitly. Expect ~52 % fills on paper and
~66 % live. Order it with a spread gate rather than the ask gate if a second rule is wanted:
the spread gate alone recovers more dollars (−95k vs −143k) and the two are not additive.

**Neither makes the sleeve positive.** With the mid limit the replay still loses 1.4 % a lot
(t −3.6) on an entry 2 points better than live. The loss sits in the exit mix: over the year
55 % of lots exit on the target at +6.1 %, 37 % exit on the post-window band at **−12.8 %**,
8 % at the close at −3.6 %. That asymmetry is the rule set, not the fill.

## Not modelled

Kelly and gap sizing (equal $ a lot), the big-print ISO override, the 20-lot cap, exits
worked at the mid (`--midexit` exists, not scored here), 36 prints parked past 20 min.
