---
name: fundamentals
description: Pull a ticker's fundamentals, filings, earnings, ratings and news into data/fundamentals/<TICKER>/, score it, and rebuild the tear sheet. Use whenever asked to run fundamentals on a ticker, add a ticker to the tear sheet, score a stock on fundamentals, or explain why a stock moved.
---

# Fundamental research engine — pulling a ticker

The engine lives in `research/fundamentals/`. Prices (Alpaca) and news (Quant
Data) are programmatic and need nothing from you. **The Robinhood lane is not**:
those tools are callable only from the tool layer, so adding a ticker means
running the pull below and saving each response into the store. This is the same
two-step `research/sweep_events/earnings.py` and `market_cap.py` document.

## Pull sequence

Everything lands in `data/fundamentals/<TICKER>/`. Steps 1-5 are independent —
issue them in one batch. Write each response as the raw tool JSON, unchanged.

| # | Tool | Arguments | File |
|---|---|---|---|
| 1 | `get_equity_fundamentals` | `symbols=[T]` | `snapshot.json` |
| 2 | `get_financials` | `period=quarterly, limit=40` | `financials_quarterly.json` |
| 3 | `get_financials` | `period=annual, limit=12` | `financials_annual.json` |
| 4 | `get_earnings_results` | `symbol=T` | `earnings.json` |
| 5 | `get_equity_analyst_ratings` | `symbols=[T]` | `ratings.json` |
| 6 | `get_sec_filing_index` | `form_type=["10-K"]`, recent 3 | — (gives filing ids) |
| 7 | `get_sec_filing_facts` | the 3 ids, income/balance concepts | `sec_facts_income_balance.json` |
| 8 | `get_sec_filing_facts` | the 3 ids, cash-flow concepts | `sec_facts_cashflow.json` |

Step 7 concepts: `Revenues`, `GrossProfit`, `OperatingIncomeLoss`,
`NetIncomeLoss`, `ResearchAndDevelopmentExpense`, `EarningsPerShareDiluted`,
`WeightedAverageNumberOfDilutedSharesOutstanding`, `Assets`, `Liabilities`,
`StockholdersEquity`.

Step 8 concepts: `NetCashProvidedByUsedInOperatingActivities`,
`PaymentsToAcquireProductiveAssets`, `PaymentsToAcquirePropertyPlantAndEquipment`,
`PaymentsForRepurchaseOfCommonStock`, `PaymentsOfDividends`, `InventoryNet`,
`CashAndCashEquivalentsAtCarryingValue`, `AccountsReceivableNetCurrent`,
`ShareBasedCompensation`.

Only `snapshot.json` and `financials_quarterly.json` are mandatory.
`sources.missing(T)` lists what is absent; a missing file removes its
sub-metrics from scoring rather than scoring them zero.

## Then build

```bash
source .venv/bin/activate
python -m research.fundamentals <T>             # score, attribution, writes the payload
python -m research.fundamentals.dashboard       # rebuilds the sheet with ALL tickers
```

Republish `out/fundamentals/tearsheet.html` to the existing artifact URL
(pass it as `url`) so the switcher gains the new ticker without a new link.

## Three traps, each hit in practice

**GAAP concept names vary by filer, and a wrong guess fails silently.** NVDA tags
capex `PaymentsToAcquireProductiveAssets`; AMD uses
`PaymentsToAcquirePropertyPlantAndEquipment`. Worse, **AMD tags no `Revenues` at
all** — it reports under a contract-with-customer concept — which silently
dropped two working-capital metrics until the engine was changed to take annual
revenue from `get_financials` instead. When a concept returns no rows, call
`get_sec_filing_facts_catalog` with `concept_contains` before concluding the
company does not report it. `sources.REVENUE_CONCEPTS` and
`sources.CAPEX_CONCEPTS` hold the known synonyms; add to them rather than
special-casing a caller.

**Segment rows outnumber consolidated ones.** One NVDA 10-K tagged 304 facts for
ten concepts, 217 of them carrying a dimension axis; `Revenues` alone had 132 rows
of which 9 were the consolidated total. `sources.sec_facts` drops `axises != []`
— never sum the raw response.

**A 3-filing x 10-concept call overflows the token limit** and is written to a
file instead. Copy that file into the store as-is: `sources.sec_facts` parses the
raw `{"data":{"facts":[...]}}` shape unchanged. Do not hand-transcribe it.

## Always verify the pull

```bash
python -c "from research.fundamentals import sources as S; print(S.validate('<T>'))"
```

Responses that arrive inline have to be written by hand, and a mistyped digit
produces a plausible number rather than an error. `validate()` reconciles SEC
`NetIncomeLoss` against the vendor annuals — the one concept both lanes carry for
every filer tested. `ok=True` means they agree; `ok=False` is a transcription
error, and the engine prints `INPUTS DISAGREE` at the top of the sheet's limits
until the store is re-pulled.
