# Does the play score predict anything?

*2026-10-28. Asked directly: back-test the stocks scoring 90+ over the past three months.
`score_backtest.py` replays the score point-in-time over 628 buy-side prints, 105 names,
2026-07-28 to 2026-10-27, and scores the forward move in the underlying.*

**Answer: no — and the test is in-sample, which makes the no decisive.** The weights were set on
2026-10-26 by judgement while looking at this period. A positive result here would have been the
floor an out-of-sample test must clear, not evidence. A null here means there is nothing to carry
forward at all.

---

## 1. The 90+ subset is seven prints, four of them MU

| session | ticker | dir | score | edge | r1 | r5 | r10 | best 10 | worst 10 |
|---|---|---|---|---|---|---|---|---|---|
| 2026-08-11 | NVDA | BULL | 91 | at | +3.0% | +1.0% | −2.0% | +4.8% | −4.7% |
| 2026-09-03 | ORCL | BULL | 91 | at | +3.1% | −2.4% | −4.2% | +10.8% | −9.8% |
| 2026-09-29 | MU | BULL | 90 | at | +0.0% | −1.8% | −10.5% | +4.0% | −12.8% |
| 2026-10-07 | MU | BULL | 90 | at | −4.8% | −16.0% | −16.0% | 0.0% | −21.1% |
| 2026-10-07 | MU | BULL | 90 | at | −4.8% | −16.0% | −16.0% | 0.0% | −21.1% |
| 2026-10-09 | MU | BULL | 90 | at | −3.9% | −14.6% | −14.7% | −2.6% | −17.5% |
| 2026-10-26 | MRNA | BULL | 90 | at | +4.6% | — | — | — | — |

Mean r5 **−8.29%** [−14.14%, +0.16%]; mean r10 **−10.57%** [−14.43%, −3.11%]; 1 of 7 positive at
five sessions. **Do not read those intervals as a result.** Seven prints across *five* distinct
ticker-weeks, four of them one name inside MU's October slide. Excluding MU: three prints, mean r5
**−0.71%**, r10 −3.11%. The honest statement is that 90+ is too rare to measure — it fires about
once a fortnight, and when it fired this quarter it clustered in a single name that then fell.

## 2. The score does not separate outcomes anywhere on its range

| score | n | names | 5-session σ | 5-session raw | hit | best 10 | worst 10 |
|---|---|---|---|---|---|---|---|
| 0–60 | 411 | 88 | +0.045 [−0.062, +0.152] | **+1.39%** [+0.21%, +2.65%] | 51% | +10.0% | −8.2% |
| 60–70 | 107 | 38 | +0.028 [−0.141, +0.202] | +0.15% | 46% | +7.2% | −7.9% |
| 70–80 | 72 | 29 | −0.195 [−0.529, +0.152] | +0.01% | 54% | +7.5% | −7.4% |
| 80–90 | 31 | 17 | +0.223 [−0.073, +0.524] | +4.28% [+1.45%, +7.10%] | 65% | +10.7% | −5.2% |
| 90+ | 7 | 4 | −1.014 | −8.29% | 14% | +2.9% | −14.5% |

No monotonicity. The **lowest** bucket beats three of the four above it. The 80–90 cell looks
good and is 31 prints over 17 names with no correction for the five cells tested; it is the kind
of cell that appears in any five-way split of a noisy sample.

Rank correlation of the score with what followed, all 628 prints:

| horizon | vs raw return | vs sigma |
|---|---|---|
| 1 session | +0.026 | +0.004 |
| 5 sessions | **−0.027** | −0.059 |
| 10 sessions | **−0.047** | −0.082 |

And it does not hold its sign across halves: Spearman **+0.008** in the first half, **−0.047** in
the second. In *both* halves the top quartile underperformed the bottom quartile (+2.21% vs
+3.89%; −0.64% vs +0.69%).

## 3. The edge — the centre of the idea — does nothing here

| nearest edge at the print | n | 5-session raw | hit |
|---|---|---|---|
| **at** (≤ 0.10 ATR) | 248 | +1.17% | 51% |
| **near** (≤ 0.20 ATR) | 97 | +0.93% | 53% |
| **none in reach** | 245 | **+1.47%** | 53% |
| no profile available | 38 | −2.16% | 34% |

Prints with no profile edge in reach did *better* than prints sitting on one. The edge component's
rank correlation with the forward sigma move is **+0.003**.

By setup, against the whole sample's +1.06% / 51%:

| setup | n | 5-session raw | hit |
|---|---|---|---|
| balance | 99 | +1.78% | 53% |
| resistance | 73 | +1.29% | 55% |
| support | 67 | +1.25% | **60%** |
| breakout | 60 | +0.78% | 47% |
| breakdown | 46 | −0.61% | 39% |

Nothing separates. Support has the best hit rate on 67 prints; breakdown the worst on 46. Neither
survives being one of five cells.

Component rank correlations with the 5-session sigma move: edge **+0.003**, catalyst −0.042,
fundamentals −0.064, cost −0.068, technicals **−0.115**. Every one is zero or slightly *negative*
— the technical confirmation checks lean mildly contrarian, which is the same direction as
`MA_GRID.md` §4 and `FADE.md`.

## 4. What this does and does not say

- It says the score, as weighted, does not rank outcomes over this window — in-sample, where it
  had every advantage.
- It is measured on the **stock**. The trade is a long option, which adds theta and the IV change
  on top. A null in the stock is therefore a ceiling: the option version is strictly worse.
- Three months is short, and the window carries a market-wide drift (+1.06% mean at five
  sessions across all 628 prints, 51% hit — that is the drift, not a signal).
- Two of six components are neutralised in the replay (news in the catalyst term, skew in the
  cost term; see the module docstring). Both carry 10 points of 100 and both are cost/context
  terms, not the directional ones; restoring them would not turn a −0.03 correlation positive.

## 5. What follows

1. **Stop presenting the score as a ranking.** The desk now labels it as tested and not
   predictive, on the plays panel, rather than "untested".
2. The page remains useful as what it always was underneath: one place where the print, the
   levels, the catalyst calendar and the cost of the option are side by side, so a discretionary
   read is made against the same facts each time. That is a checklist, and the page should say
   checklist.
3. If the setup is to be rescued, it needs a different conditioning variable, not a reweighting —
   reweighting six components that each correlate ≈ 0 cannot produce one that does.

## Reproduce

```bash
source .venv/bin/activate
python research/desk/score_backtest.py --months 3        # the tables above
python research/desk/score_backtest.py --months 6        # a longer window
```

Output: `out/desk/score_backtest.parquet` — one row per print with its point-in-time score,
components, edge, setup and forward returns.
