# Is the data the reason the tests are null?

*2026-10-26, prompted by the question directly. Five checks against independent sources, then the
one test the checks implied. Every number below is reproducible from the commands named.*

**Summary: no. The data is sound on every dimension that could manufacture a null, and the one
real defect found — the softness of the aggressor-side label — does not explain anything when
tested.** One finding is worth carrying forward regardless, because it changes what the standing
entry rule actually admits.

---

## 1. Are the prints real? — yes

Forty prints sampled across 2026-08-04..2026-10-26, each checked against Alpaca's **independent**
15-minute option bars for the same contract (a different vendor, a different feed):

| | |
|---|---|
| vendor print price inside the Alpaca bar's low–high | **39 of 39** (one contract had no Alpaca bar) |

Timestamps and prices are right. A print is a real trade at a real price in the minute it claims.

## 2. Are prints duplicated? — no

36,708 cached badge prints, 829 names, 476 sessions: **0 duplicate `id`s**, and **0** rows sharing
`(timestamp, contract, price, size)`. Counts are not inflated.

## 3. Is the underlying price reconcilable? — yes, on raw bars

Vendor `stockPrice` against the Alpaca same-session close, top 40 names, 27k prints:

| adjustment | median abs error | >2% | >20% |
|---|---|---|---|
| **raw** | **0.62%** | 17.3% | **0.000%** |
| all (split + dividend) | 0.87% | 21.5% | 2.14% |

The raw median is intraday drift between the print and the close, which is what it should be.
**No split bug survives on raw bars**, and the adjusted column's 2.1% of >20% errors is exactly
the artefact `sweep-drift-underlying-null` warned about — the encoded rule is correct.
(One outlier class remains: SLV on 2026-01-30, vendor ~90 against a 75.44 close. ETFs are excluded
from the screen, so it does not reach any test.)

## 4. Are the earnings dates real? — yes, 93.7%

The calendar's **historical** report dates (14,646 reports, 3,799 symbols, 2024-06 onward) against
**SEC 8-K Item 2.02 filing dates** from the cached EDGAR submissions — an independent, authoritative
source:

| | |
|---|---|
| matched to an 8-K Item 2.02 within ±5 days | **93.7%** |
| matched on the **exact** day | **88.6%** (12,980 of 14,646) |
| unmatched | 919, concentrated in nano-caps (ABAT, ABVC, ACET, ACOG, ACXP…) |

The gap distribution is one-sided and tight: 12,980 at 0 days, 560 at +1 (a next-morning filing of
an after-close release), a thin tail past that. **The separate, known defect is *future* dates**:
the vendor publishes placeholders before a company confirms, and they move (META sat at 28 Oct for
a month and reported on the 21st). Found and fixed the same day — `earnings.merge()` keys on fiscal
quarter so a confirmed date replaces its placeholder, and the desk marks unconfirmed dates in words.

## 5. Is the aggressor side right? — right where it is observable, soft where it is not

Alpaca does not serve option quotes on this plan, so the check is against **the vendor's own
recorded bid/ask on the same row** (41,109 prints):

| | |
|---|---|
| label vs the row's own NBBO, where the price is **at or through** the quote (15,014 prints) | **100.0% agreement, zero off-diagonal** |
| prints labelled ASK/BID whose price sits **strictly inside** the recorded spread | **61.9%** |
| recorded spreads that are negative / zero | 0.02% / 1.50% |

So the label is never *contradicted*. But the standing rule — "bought: filled at or above the ask"
(`sweep-rule-buy-side-only`) — is **observable on only 38% of the population it admits**. For the
other 62% the side is the vendor's classification, not a fact on the row. This is not prima facie
wrong: a consolidated sweep is many child fills and its weighted-average price can land inside a
quote that re-quoted around the sweep. But it is softer than the rule's name implies.

---

## The test that follows

If the label's softness were diluting a real directional effect, the **observably** aggressive
prints should drift where the rest do not. `side_quality.py` scores exactly that — forward return
in the underlying, signed the print's own way, market-adjusted with a rolling beta, in sigma units
of trailing idiosyncratic vol, clustered by ticker-week, split halves. 5,487 prints clearing the
alerter's screen, 277 names, 2024-12 to 2026-10.

| arm | n | d1 | d5 | d10 |
|---|---|---|---|---|
| **strict buy** (price ≥ recorded ask) | 981 | −0.005 [−0.117, +0.101] | −0.023 [−0.128, +0.078] | −0.033 [−0.129, +0.064] |
| loose buy (labelled ASK, priced inside) | 2,001 | −0.091 [−0.209, −0.001] | −0.089 [−0.211, +0.011] | −0.059 [−0.168, +0.027] |
| strict sell | 1,607 | −0.001 [−0.074, +0.069] | +0.003 [−0.065, +0.074] | +0.029 [−0.031, +0.091] |
| loose sell | 898 | −0.014 [−0.119, +0.095] | +0.009 [−0.105, +0.118] | −0.001 [−0.098, +0.095] |

**strict minus loose, buy side:** +0.086σ [−0.030, +0.194] at 1 session, +0.066σ [−0.055, +0.190]
at 5, +0.026σ [−0.086, +0.140] at 10 — **spans zero at every horizon**. Strict buy is null in both
halves (H1 d5 −0.064, H2 d5 +0.032, both spanning zero).

**Cleaning the side label does not rescue a directional effect.** It was the best remaining
candidate for "a real signal diluted by bad labelling", and it is not that.

---

## Why a null is not evidence of bad data here

Noise pushes every estimate toward zero. A dataset too dirty to show a t of 2 cannot show a t of
11 on another relationship in the same rows — and this one does:

| result | statistic | same data? |
|---|---|---|
| entry IV over trailing RV predicts the forward RV/IV ratio | clustered **t ≈ 11** | same prints, same IV field |
| ATM straddle, sweep sessions vs random sessions on the same name | **−18.6 pts** for the buyer, t −2.7; badged **−37.6**, t −4.5 | same prints, same sessions |
| guidance vs consensus, monthly | IC +0.022, **t 3.7**, hit 69% | same calendar lane, same prices |
| SPY realised below VIX | **85%** of 460 sessions, by 5.0 vol points | same bars |

The volatility readings off these prints are strong and stable; the directional readings off the
same prints are zero. That is a statement about the flow, not about the feed. If the data were the
problem, the vol results would be noise too.

## What this does change

1. **The entry rule's population is softer than its name.** Where "at or above the ask" must be
   literally true, filter on `observed` (the price against the row's own quote), not on
   `tradeSideCode`. `side_quality.label_side()` computes it. The strict subset is ~38% of the
   buy-labelled prints and 981 of the 5,487 that clear the screen.
2. **Report the arm.** Any future flow test states which of the four arms it ran on, because
   "buy-side" has meant the loose version everywhere in this repo so far.
3. **Future earnings dates are placeholders until confirmed** — already handled, but it is the one
   lane where the data genuinely was wrong today, and it was a month stale when found.

## Reproduce

```bash
source .venv/bin/activate
python research/sweep_events/side_quality.py              # the arms table above
python research/sweep_events/side_quality.py --no-screen  # every cached badge print
```

Checks 1–4 are ad hoc scripts; their numbers are quoted above with their samples so any of them
can be re-derived from `data/badge_flow/`, `data/earnings_dates.parquet` and
`data/fundamental_ls/edgar/submissions/`.
