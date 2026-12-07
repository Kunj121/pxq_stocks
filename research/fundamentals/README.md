# Fundamental research engine

One ticker in; a weighted score, a reconstructed history, and an explanation of
the price move out.

```bash
python -m research.fundamentals NVDA            # score + attribution to stdout
python -m research.fundamentals.dashboard NVDA  # -> out/fundamentals/NVDA_tearsheet.html
```

## The four questions it answers

| Question | Where |
|---|---|
| What do the fundamentals look like over time? | `sources.financials`, `sources.sec_facts` |
| Is it expensive? | `valuation.history` — against its **own** past, not a peer set |
| What has the news said? | `sources.news` + `factors.score_news` |
| **Why did the price move — and is it just beta?** | `attribution.decompose` |

## Adding a ticker

Prices and news are programmatic. The Robinhood lane is not: those tools are
callable from Claude's tool layer, not from Python — the same constraint
`sweep_events/earnings.py` and `market_cap.py` document. So ask Claude to pull
them and save each response under `data/fundamentals/<TICKER>/`:

| File | Tool |
|---|---|
| `financials_quarterly.json` | `get_financials` period=quarterly limit=40 |
| `financials_annual.json` | `get_financials` period=annual limit=12 |
| `earnings.json` | `get_earnings_results` |
| `ratings.json` | `get_equity_analyst_ratings` |
| `snapshot.json` | `get_equity_fundamentals` |
| `sec_facts_income_balance.json` | `get_sec_filing_facts` over the last 3 10-Ks |
| `sec_facts_cashflow.json` | ditto, cash-flow and working-capital concepts |

`sources.missing("NVDA")` reports what is absent; only
`financials_quarterly` and `snapshot` are mandatory. A missing file removes its
sub-metrics from scoring rather than scoring them zero.

The SEC concept names are not uniform across filers — NVDA tags capex as
`PaymentsToAcquireProductiveAssets`, not the textbook
`PaymentsToAcquirePropertyPlantAndEquipment`. When a concept comes back empty,
call `get_sec_filing_facts_catalog` with `concept_contains` before assuming the
company does not report it.

## Tuning

Everything adjustable is in two places:

* `score.WEIGHTS` — bucket weights (growth .25, quality .25, valuation .20,
  surprise .15, news .15).
* `factors.ANCHORS` — the (raw value -> 0-100) anchor table per sub-metric.

## Four traps this handles, each of which silently corrupts a panel

1. **Segment rows outnumber consolidated ones.** One NVDA 10-K tagged 304 facts
   for ten concepts, 217 carrying a dimension axis; `Revenues` had 132 rows of
   which 9 were the consolidated total. `sec_facts` drops `axises != []`.
2. **Share counts arrive on a mixed split basis.** NVDA's pulled facts carry
   FY2022 diluted shares of 2.535B against FY2023's 25.07B — the 10-for-1 split
   was restated into later filings but never into the oldest comparative year.
   Alpaca closes are split-adjusted, so pairing them raw misprices that year by
   10x. `valuation.normalise_splits` detects and rebases it.
3. **Earnings are not public when the quarter ends.** TTM figures are stamped at
   the report date, so the reconstructed multiple never knows a number early.
4. **Beta fitted over the window it explains is circular.** `attribution`
   re-fits daily on the prior 120 sessions. An earlier build used one beta fitted
   before the window and reported NVDA's 1-year move as
   `market +28.1 + sector +45.7 + own -47.9` for a +25.9% total.

## What it will not do

The weights are judgement, **not fitted to forward returns**. The score is a
structured opinion with every point traceable to a sub-metric and an anchor; it
is not evidence that a high score predicts anything. Earning that claim means a
cross-sectional panel and an out-of-sample test — deliberately not built here.

Sub-scores are absolute, not peer-relative: a single-ticker run has no universe
to rank against. Valuation is the exception, scoring against the name's own
history.

News direction comes from topic tags. The vendor's per-ticker sentiment field is
effectively unpopulated — all 12 recent NVDA articles returned `NEUTRAL`, and
filtering for any non-neutral value returned 8 articles over five months, every
one `SLIGHTLY_BULLISH` — so it is deliberately unused.
