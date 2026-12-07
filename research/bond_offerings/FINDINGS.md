# Bond offerings and the issuer's stock: findings

**840 investment-grade bond offerings, 121 large-cap issuers, January 2016 to
October 2026, $2.92tn raised.** Event dates from the pricing term sheet's stated
trade date; abnormal returns from a market model against SPY fitted on sessions
−260 to −31; significance against an issuer placebo.

## The answer

**Announcing a jumbo bond offering does nothing to the stock.** The abnormal
return on the announcement day, across all 840 deals, is **−1.0bp** (p=0.87).
Over the three-day window containing the announcement it is **+0.5bp** (p=0.97).
Half the deals are followed by a positive abnormal return and half by a negative
one, which is what no effect looks like.

| Sample | n | 3-day CAR | p |
| --- | --- | --- | --- |
| All deals | 752 | +0.5bp | 0.97 |
| Technology | 211 | −20.7bp | 0.35 |
| Non-tech control | 541 | +8.7bp | 0.42 |
| Earnings-clear | 523 | −3.2bp | 0.79 |
| Earnings-clear, ≥$5bn | 99 | −43.9bp | 0.11 |
| Earnings-clear, ≥2% of market cap | 251 | +1.3bp | 0.96 |
| Earnings-clear, since 2024 | 138 | +4.6bp | 0.83 |

Across 84 cells (12 cuts × 7 windows), **two** came in under p=0.05 where about
four are expected by chance — and the two point in opposite directions
(general-purpose deals −30bp, refinancings +48.6bp), which is the signature of
noise rather than a mechanism.

This is not a surprising result. A $25bn bond from a company with a $4tn market
capitalisation and an AA rating is a treasury operation, priced at a spread the
market already knew, disclosed in a document the equity market does not read.

## The trap, and why it is a trap

One cut does clear its null, and it is the cut the question invites: the seven
mega-cap technology issuers, deals of $10bn or more.

| | n | 3-day CAR | p |
| --- | --- | --- | --- |
| Mega-cap tech ≥$10bn | 21 | **−277bp** | **0.000** |
| …earnings-clear | 12 | **−218bp** | **0.015** |
| …since 2025 | 13 | **−462bp** | **0.000** |
| Non-tech control ≥$10bn, earnings-clear | 18 | +5.5bp | 0.93 |

It survives the obvious objection. A placebo confined to within six months of
each real deal — asking "is the bond day unlike its own neighbours" rather than
"unlike a normal day" — gives essentially the same p-values (0.000, 0.020,
0.000). So this is not merely "2025-26 was a bad stretch for these names."

It does not survive two others.

**The announcement day is null.** Decomposed day by day, for the earnings-clear
mega-cap sample:

| day | t−2 | **t−1** | **t+0** | t+1 |
| --- | --- | --- | --- | --- |
| mean | +49bp | **−95bp** | **−30bp** | −93bp |
| p | 0.26 | **0.049** | **0.50** | 0.060 |

The three-day window is significant because **t−1** is, and t−1 is the session
*before* the deal is public. For all twelve of these deals the term sheet, the
first filing and the stated trade date fall on the same day, so there is no
filing-lag explanation: the move begins before there is anything to react to. An
announcement cannot move a stock the day before it is made. The announcement day
itself — the one day the news is new — shows nothing.

**The sign flips across halves.** Splitting those twelve deals chronologically:

| | n | t−1 | share negative |
| --- | --- | --- | --- |
| first half | 4 | **+72bp** | 0.25 |
| second half | 8 | **−179bp** | **1.00** |

A real effect holds in both halves. This one reverses. The second half is eight
deals from four issuers, all inside the 2025-26 AI-capex wave; the same names'
deals from 2016 to 2022 go the other way. And across all 840 deals t−1 is
−3.6bp (p=0.56), so there is no general tendency for issuers to launch after
weak sessions that could explain it either.

So: the 2025-26 mega-cap tech deals *were* followed by weak stock performance.
That is true as description. It is not attributable to the bond offerings — the
weakness starts before the deals are public, the announcement day is flat, and
the effect inverts out of sample.

## What earnings do to this question

**30% of all deals price within five sessions of an earnings release**, which is
not a coincidence: an issuer is in blackout until it reports and comes to market
once the blackout lifts. Keeping those deals measures the earnings reaction and
calls it a bond effect, and the magnitudes are large enough to swamp everything
else. Meta's two largest deals:

| deal | size | sessions after earnings | day-0 abnormal return |
| --- | --- | --- | --- |
| 2025-10-30 | $30bn | 1 | **−988bp** |
| 2026-04-30 | $25bn | 1 | **−997bp** |

Those are the two worst day-0 returns among mega-cap tech deals, and both are
the market repricing capital-expenditure guidance from the previous afternoon.
Read as bond-announcement effects they would be the headline finding of this
study. They are an artefact of the issuance calendar.

## Two incidental findings

**No deal in the sample earmarks capital expenditure.** Of 840 offerings, the
use-of-proceeds breakdown is 511 general corporate purposes, 279 refinancing, 45
acquisition, 2 buyback, 3 unreadable — and **zero** that commit the proceeds to
capex. 126 deals *mention* capital expenditure, always inside the boilerplate
"general corporate purposes, which may include…". Meta's $30bn, Alphabet's
$25bn, Amazon's $37bn and Nvidia's $25bn are all, in their own prospectuses,
general-corporate-purpose deals. The AI borrowing wave is not labelled as such
in the filings, so a strategy conditioning on stated capex funding has nothing
to condition on.

**Acquisition-funded deals drift down, weakly.** The 33 earnings-clear
acquisition-funded deals show −385bp over the following quarter (p=0.086) and
only 32% positive. Directionally this matches the long-documented
acquirer-underperformance literature, and it is the one economically coherent
pattern here — but it does not clear its null, and the deal is funding an
acquisition whose own merits are doing the work.

## Known limits

- **Rule 144A deals are invisible.** A privately placed offering files no
  prospectus. AbbVie's $30bn Allergan financing of November 2019 is absent for
  this reason, and the 115 exchange offers excluded from the sample are mostly
  the later registration step of such deals. Mega-cap tech issues off public
  shelves, so that part of the sample is near-complete; the control group has
  gaps.
- **2016 floor.** Alpaca's equity history starts 2016-01-04, so the sample
  cannot reach the 2008-09 or 2013-15 issuance waves.
- **Event timing is day-resolution.** The trade date is pinned from the term
  sheet for 658 of 840 deals; the remaining 182 fall back to the first filing
  date. Deals launch mid-morning and price in the afternoon, so a one-day window
  is not reliable and the three-day window is the narrowest honest one.
- **Market cap for Meta and Comcast is approximated.** Neither reports a plain
  shares-outstanding fact, so market cap comes from price times diluted
  weighted-average shares (flagged in `mcap_basis`). It affects the relative-size
  cuts only, not the headline.
- **The mega-cap cut was chosen after seeing the broad result.** It is reported
  because it is the question that was asked, not because it was pre-registered,
  and the diagnostics above are the reason it is not believed.

## Reproducing

```
PYTHONPATH=. .venv/bin/python -m pytest research/bond_offerings/   # 75 tests
```

`out/bond_offerings/deals.parquet` holds the 840-deal sample with sizes, proceeds
labels, earnings distances and scaling; `scored.parquet` holds the per-deal
abnormal returns. Every EDGAR response and filing body is cached under
`data/bond_offerings/`, so re-parsing costs no network requests. See `README.md`
for the method and for why the size parser is built the way it is.
