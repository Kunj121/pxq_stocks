# Bond offerings and the issuer's stock

What happens to a large-cap stock when the company announces a jumbo bond
offering? The question is live because of the 2025-26 borrowing wave: Meta,
Alphabet, Amazon, Microsoft and Oracle have each raised tens of billions in the
investment-grade market to fund AI capital expenditure, and the market is openly
arguing about whether levering up to build data centres is good or bad for the
equity.

This directory answers it with an event study on every such deal since 2016.

## Where the events come from

A debt shelf takedown leaves a dated paper trail, which is what makes this
measurable rather than anecdotal:

| Filing | When | What it carries |
| --- | --- | --- |
| `424B5` | the morning the deal launches | preliminary supplement, amounts blank |
| `FWP` | that afternoon, at pricing | **pricing term sheet**: every tranche, and a stated `Trade Date` |
| `424B2` | one to two business days later | final supplement, with the registration fee table |

So the filings arrive in a burst. `deals.cluster` groups filings from one
issuer within four days into a single deal, and the event date is the `Trade
Date` the term sheet states — the afternoon the deal priced, which for an
investment-grade issue is the same day it launched and therefore the day the
equity market first saw it. Where no term sheet states one, the first filing of
the cluster is the fallback.

The universe is 50 large-cap technology issuers and 82 comparably large non-tech
investment-grade issuers, the latter there so that any measured reaction can be
read against what *any* big issuer's stock does. Banks and insurers are in
neither: debt issuance is their raw material, and a bond deal tells you nothing
about a lender's investment plans.

## Reading the size off the filing

Deal size is the fragile part, and the parser cross-checks three independent
reads of the same document rather than trusting one:

1. the `Total` row of the registration fee table — the issuer computed a fee
   from it;
2. the sum of tranches in the **inline** cover layout
   (`$4,000,000,000 4.200% Senior Notes due 2030`);
3. the sum of tranches in the **labelled** layout, where a `Size:` block lists
   amounts against nicknames (`2028 Notes: $2,500,000,000`) and no amount ever
   sits next to the words "Notes due".

`reconcile` takes agreement between any two as the answer; failing that the fee
table; failing that the smaller read, because a cover typo adds a digit far more
often than it drops one. A median is deliberately not used — with two estimates
it returns a midpoint neither read supports.

This is not over-engineering. Microsoft's January 2017 supplement states
`$2,5000,000,000` for a $2.5bn tranche, a stray zero that a naive tranche sum
turns into a $42bn deal; the same document's `Total` says $17bn. Tranches are
also restated several times per document and across the three filings, so
matches are deduplicated on (currency, coupon, maturity) by majority vote —
which is what demotes the typo, since the correct figure appears in the fee
table and the headline and the misprint appears once. Two bonds from one issuer
with the same coupon and the same maturity are the same bond, so the dedupe
cannot merge genuinely distinct tranches.

Non-dollar tranches are kept in their own currency and never folded into the
dollar size.

## What is excluded, and why

| Exclusion | Reason |
| --- | --- |
| no size parsed | a preliminary supplement with blanks, and no later filing that filled them in |
| under $300m | a retail structured-note programme, not corporate funding |
| exchange offers | swap private notes for registered ones; no cash raised, nothing announced |
| equity offerings, merger prospectuses | no notes tranches, so they parse to nothing |
| before 2016 | the price history cannot support a market model |

Two labels then decide what each surviving deal *means*:

- **Use of proceeds**, read from the prospectus's own section. The category
  matching *earliest* wins, because a prospectus states the operative purpose
  and then qualifies it: "general corporate purposes, which may include capital
  expenditures and the repayment of indebtedness" is a general-purpose deal,
  while "to repay our 3.500% notes due 2026 and for general corporate purposes"
  is a refinancing. A fixed priority order mislabels one or the other; reading
  order separates them. Boilerplate capex is recorded as a *mention* but not as
  an earmark — almost every supplement contains it, and treating it as one
  would label the whole sample `capex` and leave nothing to compare against.

- **Earnings proximity**, from cached 8-K Item 2.02 filing dates, counted in
  trading sessions. This is the confound that decides the study. A large issuer
  is in blackout until it reports and then comes to market days later, so a bond
  deal and an earnings print are not independent events — Meta's $30bn priced
  the morning after the October 2025 print that moved the stock 11% on capex
  guidance. Deals within five sessions of a release are flagged, and the
  headline results are run on the deals that are clear of one. An event study
  that keeps them is measuring the earnings reaction and calling it a bond
  effect.

Each deal is also scaled by the issuer as it stood the month *before* pricing
(`pipeline.attach_scale`), using the point-in-time fundamentals panel: size over
market cap, size over debt already outstanding, net cash over market cap. A $5bn
deal is a different event for a $200bn company than a $2tn one, and a first bond
from a net-cash issuer is different from the tenth from a levered one.

## Inference

Abnormal returns are market-model residuals, with alpha and beta fitted on
sessions −260 to −31 so that no pre-announcement drift leaks into the beta.

Significance is judged against an **issuer placebo**, not a cross-sectional
t-statistic. Bond deals are not independent draws: they cluster in the issuance
calendar — the week after earnings, the start of a quarter — and in 2025-26 they
cluster in a handful of names funding the same capital expenditure. A
cross-sectional standard error assumes exactly that away and will manufacture
significance out of one crowded week. The null instead draws placebo dates from
the same issuers, at least 45 sessions clear of any real deal, in samples with
the same issuer composition and size as the real one; `p_placebo` is the share
of those samples whose mean abnormal return is at least as far from zero as the
observed one. A naive t-statistic is reported alongside for comparison only.

## Layout

| File | Contents |
| --- | --- |
| `universe.py` | issuer lists, CIK resolution, the EDGAR filing index |
| `deals.py` | clustering, the cached document fetcher, the size parsers |
| `classify.py` | use of proceeds, earnings proximity |
| `eventstudy.py` | market model, CAR, the placebo null |
| `pipeline.py` | sample filters, scaling, the study driver |
| `FINDINGS.md` | results |

Run order: resolve CIKs and cache submissions, build the filing index, cluster
and parse, then study. Every EDGAR response and every document body is cached
under `data/bond_offerings/`, so re-parsing costs no requests.
