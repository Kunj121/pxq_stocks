# Point-in-time fundamentals panel

The data layer for a cross-sectional long/short equity strategy ranked on
fundamentals. It builds `data/fundamental_ls/panel_monthly.parquet`: one row per
`(month_end, symbol)` from 2016-01 onward, carrying the latest fundamentals that
were **public on that date**, the price, the split-consistent share count and
market cap, an industry code, and the membership screens. No strategy lives
here; section "What the strategy step consumes" says what it will read.

## The EDGAR exception

Fundamentals come straight from SEC EDGAR's XBRL APIs over scripted HTTP
(`edgar.py`), not from an MCP. This is the repo's second sanctioned exception to
"MCP is the source of truth", approved 2026-10-20, on the same footing as the
Cboe VIX and FRED DGS10 pulls in `research/regime_detection/fetch_data.py`:

- No MCP serves point-in-time financial statements. The Robinhood
  `get_sec_filing_facts` lane is callable only from Claude's tool layer, three
  filings per call, and carries **no filing date**, so a panel built on it
  would have look-ahead baked in. It stays for the per-ticker tear sheet in
  `research/fundamentals/`.
- EDGAR is the publisher's own feed. Every fact carries `filed`, `accn` and
  `form`; nothing read here reaches an order.

SEC fair-access policy requires a contact in the `User-Agent`. Set
`SEC_USER_AGENT="pxq_stocks research you@example.com"` in `.env`. The client
throttles to 8 requests a second and treats a 403 as the ten-minute block it is.
Prices, splits and the asset master stay on Alpaca REST through `backtest/`.

## Run order

```bash
source .venv/bin/activate
python -m research.fundamental_ls all --symbols NVDA,AMD,AAPL,SIVB   # smoke test, under data/fundamental_ls/subset/
python -m research.fundamental_ls all                                # full build, ~1.5 h, ~3 GB
python -m pytest research/fundamental_ls -q                          # 161 offline tests
```

| stage | does | writes |
|---|---|---|
| `universe` | Alpaca asset master, active and inactive, on NYSE/NASDAQ/AMEX; drops funds, warrants, units, preferreds; maps current tickers to CIKs through the SEC's own `company_tickers_exchange.json` | `assets_raw.parquet`, `universe.parquet` |
| `prices` | daily bars, `raw` and `all`, resumable in batches of 50; the split table from Alpaca corporate actions; the monthly price table | Alpaca cache, `splits.parquet`, `prices_monthly.parquet` |
| `match` | recovers delisted names (below), rebuilds the monthly table, writes the review files | `name_index.parquet`, `universe.parquet`, `out/.../review_*.csv` |
| `gics` | GICS sector per name: exact from the Select Sector SPDR holdings, SIC-inferred for the rest (below) | `gics_ssga.parquet`, `universe.parquet` |
| `pull` | submissions and companyfacts for every mapped CIK; `--refresh` re-pulls only filers with a newer 10-K/10-Q | `edgar/**/*.json.gz`, `pull_manifest.parquet` |
| `panel` | facts → first-filed → standardised → quarterly → TTM → as-of monthly | `facts_pit.parquet`, `facts_std.parquet`, `fundamentals_q.parquet`, `panel_monthly.parquet` |
| `validate` | the seven checks | `out/fundamental_ls/*.parquet`, `validate_summary.json` |

`--symbols` sandboxes a run under a `subset` tag so it never overwrites the full
build; the EDGAR and Alpaca caches are shared. `--force` redoes a stage's cached
work; `--no-8k` ignores earnings-release facts; `--restated` also writes the
last-filed values.

## How delisted names get in

Survivorship bias lives in discovery, not retrieval: Alpaca serves bars for a
delisted symbol once it is named, but its inactive asset list is nearly useless
for naming them. Checked 2026-10-20: TWTR, ATVI, SIVB, SPLK, PXD, DISH and SGEN
are all absent from it, and SVB Financial appears only under its CUSIP on OTC.
Two recoveries, both recorded in `match_method`:

1. **`name_exact` / `name_fuzzy`** — inactive assets that kept their ticker
   (about 2,100 on the three exchanges) are matched by normalised name against
   the frames index, which lists every XBRL filer under the name it used at the
   time, and confirmed against the filer's own 10-K/10-Q dates.
2. **`document`** — filers in the frames index with no current ticker. Most
   filers name their inline-XBRL report `<ticker>-<yyyymmdd>.htm`
   (`sivb-20221231.htm`, `twtr-20211231.htm`); the ticker is read off those
   names, rejected if another mapped filer owns it, and confirmed only when
   Alpaca serves bars under it inside the filer's reporting window. On a random
   sample of 40 unmapped filers it derived a ticker for 22; the misses were OTC
   shells with no listed bars anyway.

`review_unmatched.csv` lists liquid names still unmatched; `review_discovery.csv`
lists every rejected derivation and why. Overrides go in `universe.MANUAL_CIK`.

## GICS sectors

GICS is proprietary and none of the repo's sources serve it. What is public is
the constituent list of each Select Sector SPDR, which State Street publishes
daily (`holdings-daily-us-en-xlk.xlsx` and ten siblings). Membership in XLK
*is* Information Technology, in XLF Financials, and so on; the eleven funds
hold the S&P 500 exactly (503 names on 2026-10-19), so the large caps get an
exact sector. The S&P 1500 file leaves its sector column blank, and the
Invesco and Vanguard sector-ETF downloads are not scriptable, so everything
else is inferred from the SIC code in tiers, recorded in `gics_source`:

| tier | rule | names | leave-one-out accuracy on the 498 labelled names |
|---|---|---|---|
| `ssga` | in a Select Sector SPDR | 498 | exact |
| `sic4` | majority sector of labelled names with the same 4-digit SIC | 5,113 | 86% |
| `sic3` | same, 3-digit prefix | 382 | 65% |
| `sic2` | same, 2-digit prefix | 1,366 | 58% |
| `table` | hand-written SIC major-group map | 167 | n/a |
| `none` | no SIC | 423 | — |

Use `gics_sector` for the thesis and for reporting; for industry-neutral
ranking prefer `ff12` (SIC-based, point-in-time safe, every name) or restrict
GICS to `gics_source in {ssga, sic4}`. Known mislabels: mortgage REITs under
SIC 6798 land in Real Estate (GICS says Financials), and the mapping is
today's GICS, not the 2016 one.

## What point-in-time means here

- **First-filed values.** The same period reappears in later filings as a
  comparative, sometimes restated. `edgar.first_filed` keeps the row with the
  earliest `filed` per fact: the number the market saw first, stamped with the
  day it saw it. 8-K earnings-release facts are kept; they are the true first
  public date for revenue, net income and EPS.
- **Quarters out of year-to-date rows.** 10-Qs report cash flows YTD only and
  no filing reports a standalone Q4. `panel.quarterlise` differences them
  (Q2 = H1 − Q1, Q3 = 9M − H1, Q4 = FY − 9M), grouping by period start rather
  than the filing's `fy`/`fp` labels, which describe the filing, not the period.
  A derived quarter's `filed` is the later of its two inputs.
- **TTM needs four consecutive quarters**, never three annualised.
- **The as-of join** (`panel.as_of`) is a backward `merge_asof` on `filed`,
  after `panel.frontier` drops any amendment of an old period filed after a
  newer period was already public.
- **Shares on the price's split basis.** Cover-page share counts arrive on the
  basis of their filing date; `cumulative_split_factor` moves them to the
  month-end's basis so `market_cap = price × shares_outstanding` is right across
  a split. `cum_split_adj` takes a count to today's basis for comparisons over
  time.

## Panel columns

| group | columns |
|---|---|
| ids | `cik, sec_name, exchange, status, sic, ff12, gics_sector, gics_source, is_financial, has_usgaap, match_method, primary_symbol, symbol_reused` |
| prices | `price` (raw), `price_adj` (split+dividend), `dollar_volume_63d`, `n_days_63d` |
| shares / cap | `shares_reported, shares_basis_date, shares_outstanding, cum_split_adj, market_cap, shares_outstanding_lag4q` |
| flows | `<item>_q` and `<item>_ttm` for every item in `panel.ITEMS_FLOW`: revenue, cogs, gross_profit, sga, rnd, operating_income, pretax_income, interest_expense, income_tax, net_income, eps_diluted, shares_diluted_wavg, da, sbc, cfo, capex, dividends, buybacks, equity_issued, cfi, cff |
| instants | every item in `panel.ITEMS_INSTANT`: total_assets, current_assets, cash, st_investments, receivables, inventory, ppe_net, goodwill, intangibles, total_liabilities, liabilities_and_equity, current_liabilities, debt_current, debt_long, taxes_payable, equity, equity_incl_nci, preferred, minority_interest, retained_earnings; plus `total_assets_lag4q, equity_lag4q` |
| availability | `period_end_latest, filed_latest, filed_lag_days, period_lag_days, derived_any, n_items, last_report_filed` |
| membership | `has_price, has_cik, has_recent_filing` (10-K/10-Q within 456 days), `size_ok` (≥ $300M), `price_ok` (≥ $5), `liquid_ok` (63-day median dollar volume ≥ $2M), `is_member`; `in_model` = member and GICS sector known and not Financials, Real Estate or Utilities (decided 2026-10-20: their statements do not read like an operating company's) |

Concept resolution is per period: the first-filed value wins whatever concept
carried it, then the concept covering the most periods for that filer, then
whitelist priority (`panel.ITEMS_FLOW`). A filer that moved from
`SalesRevenueNet` to the ASC 606 concept keeps a continuous series, and a
restated comparative under another concept never displaces the original. `sga` and `debt_current` are summed from components only where the
total is absent; `gross_profit` and `total_liabilities` are derived where
missing, tagged `concept="derived"`.

## Validation

| # | check | pass |
|---|---|---|
| a | no panel value visible before its `filed`; no quarter filed before its period end | zero violations |
| b | FY net income and revenue vs the Robinhood annuals in `data/fundamentals/NVDA,AMD` | zero mismatches past $1M |
| c | Σ Q1..Q4 = FY per filer, item, year | within max($1M, 0.5%) |
| d | coverage by year: priced, with CIK, members, members with core items | printed, `coverage.parquet` |
| e | month-over-month share jumps past 1.5× explained by the split table | unexplained → `share_jumps.parquet` |
| f | our `total_assets` filers vs the frames API at CY2019Q4 and CY2023Q4 | `frames_check.parquet` |
| g | duplicate quarters, duplicate panel rows, more than one primary symbol per filer-month | zero |

## Limits

- Delisted coverage depends on filers leading their document names with the
  ticker (First Data and Tableau used generic names). The review files show
  what was missed.
- A filer that changed ticker gets the ticker with more document votes
  (Tesoro's TSO beat Andeavor's ANDV), so the later ticker's months have
  prices but no fundamentals. Emitting one candidate per ticker a filer used
  is the next step; `MANUAL_CIK` covers single cases now.
- Flow items can carry filer-side scale errors too (Palatin's 2019 quarters);
  only share counts are cleaned. The identity report lists the filer-years.
- A reused ticker splices two companies' bars; `symbol_reused` flags a gap of
  more than 60 sessions or a symbol that is both active and inactive.
- 8-K facts can be preliminary and make items within one quarter public on
  different days; `--no-8k` rebuilds from 10-Q/10-K rows only.
- Banks and insurers have sparse revenue, cost and current-asset items;
  `is_financial` (FF12 = 11) marks them. IFRS filers are out: `has_usgaap=False`.
- Alpaca's history starts 2016-01-04, so the first three month-ends have no
  63-day dollar volume and `liquid_ok` is false there.

## Build of 2026-10-20

Full run: universe 1 min, prices 16 min per adjustment, match 7 min, pull 35 min
(cached afterwards), panel 8 min, validate 2 min. Disk: 1.4 GB under
`data/fundamental_ls/` (EDGAR cache included) plus 1.5 GB in the Alpaca cache.

**Universe** — 7,949 symbols, 7,615 with a CIK, 7,582 with us-gaap facts.

| how the CIK was found | symbols |
|---|---|
| current ticker, SEC map | 5,253 |
| document name, delisted filer | 1,961 |
| name match, inactive asset that kept its ticker | 401 |
| unmatched | 334 |

TWTR, ATVI, SIVB, SPLK, PXD, SGEN, DISH, RHT, ESRX and MON are all in via
document names; XEC, MXIM, AGN and CELG via name. 122 unmatched names were
liquid at some point (`review_unmatched.csv`): IFRS filers (RDS, SHPG, MYL),
funds (AABA), filers whose documents carry no ticker (FDC, DATA), and ticker
changes where the earlier ticker won the vote (TSO → ANDV, see Limits).

**Panel** — 625,182 rows × 102 columns, 2016-01 to 2026-10. Members per month
run from about 1,500 in 2016 to 2,300 in 2021 and 2,185 at the latest
month-end, 1,701 of them non-financial, all twelve industries present. Median
age of the latest filing at a month-end is 51 days. Core coverage among
members: revenue 88% (banks tag none), net income 97%, cash from operations
97%, equity 98%, total assets, shares and market cap 100%.

**Validation**

| check | result |
|---|---|
| (a) look-ahead | 0 violations |
| (b) vendor reconcile, NVDA and AMD | 14 fiscal years each, 0 mismatches |
| (c) quarter identity | 19,036 of 765,744 filer-years off (2.5%) — see below |
| (d) coverage by year | `out/fundamental_ls/coverage.parquet` |
| (e) share jumps | 5,903 jumps past 1.5×, 4,075 not matching a split; 596 among members |
| (f) frames spot check | our filer set equals EDGAR's at CY2019Q4 (4,255) and CY2023Q4 (4,604) |
| (g) duplicates | 0 |

The identity residual is not a parser fault: the three largest cases were a
filer whose first-filed quarters include a business later moved to
discontinued operations (Shenandoah 2020), a fiscal-year-end change that the
check's year labelling straddles (FRP Holdings 2015), and a filer that tagged
quarterly revenue in the wrong scale (Palatin 2019). The unexplained share
jumps cluster at 2× and 3× — mergers, offerings and share classes entering or
leaving the cover-page count — which the split table cannot explain and the
panel should not hide.

**Traps found on the way, now handled**

- Alpaca's inactive list carries contra, CVR, escrow and tender placeholders
  under CUSIP-style symbols; the bars API rejects a whole batch over one of
  them. They are filtered out, and a rejected batch is retried one symbol at a
  time so nothing is recorded as empty by mistake.
- Some filers tag the cover-page share count at the wrong scale (YUM at
  3.67e14 shares for a quarter, EEFT a billion times its count). An isolated
  count off by 100× from both neighbours is rescaled by the power of 1,000
  that fits within 1.5×, or dropped: 1,120 rescaled, 1,475 dropped.
- 185 facts carried a filing date before their period end — mis-dated
  filings — and are dropped at parse time.
- A restated comparative re-tagged under a higher-priority concept a year
  later (AMD FY2016 revenue, 4.272B first filed, 4.319B restated) was beating
  the original; the first-filed value now wins for a period whatever concept
  carried it, and quarters are never differenced across two concepts.

## Ratios and the factor baseline

`ratios.py` holds the ratio formulas once (`add_ratios`), for the monthly panel and for
daily series built with the next-session filing rule (`ratios.daily`). `factors.py`
turns the panel into oriented candidate signals with next-month returns on the
modelling universe (`in_model & primary_symbol`), and `baseline.py` scores them:

```bash
python -m research.fundamental_ls.baseline      # ~25 s; out/fundamental_ls/baseline_*.parquet
```

Results and their reading are in [BASELINE.md](BASELINE.md). Short version:
profitability, earnings-based value and payout carried rank ICs of 0.02–0.03
(t 2.5–2.75), book-to-market, accruals and asset growth did nothing, large beat small,
and the bottom decile is a lottery pocket whose equal-weight mean hides a losing
median — so the book should be cap-capped with a floor on the short leg.

## The composite long/short

`strategy.py` builds the composite (ROA, EBIT/EV, shareholder yield, earnings growth;
sector-neutral ranks, residualised on size and momentum), the dollar-neutral decile
book with cap-capped weights and a short-leg floor, costs, ten constructions and the
single clusters; `macro.py` splits the returns by rate, spread, curve and VIX state
from FRED and Cboe (the sanctioned sources, cached under `raw/`).

```bash
python -m research.fundamental_ls.strategy      # ~30 s; out/fundamental_ls/strategy_*.parquet
```

[STRATEGY.md](STRATEGY.md) has the tables, including the **guidance sleeve** — the one
book here that made money: long names guided above consensus, short those guided below,
equal-weight, monthly, +3.3% a year net at Sharpe 0.55 with a −7.4% worst drawdown and
near-zero beta, uncorrelated (−0.32) with the fundamentals book. The two size and lookback
refinements the event study suggested both cost money in portfolio form.

On the fundamentals composite itself: no construction made money
(gross −4.6% to +2.5% a year, net −6.6% to +0.8% after 1.5–2% of costs), both legs rose
12–14% a year, the long legs have negative alpha against SPY, and the baseline's edge
lived in the lottery pocket the short floor refuses to short. The composite paid when
rates had been rising and lost when they had been falling (t ≈ 1.6–1.9 on two rate
cycles), which is the hypothesis to test on a longer price history.

## Guidance changes (pilot)

`guidance.py` pulls Benzinga headlines (via Alpaca's news archive, 2016+) in the three
days around each filer's earnings 8-K, parses the structured guidance lines (raise, cut,
reaffirm, new level; metric; period; new range, prior range, consensus), and runs an event
study on the daily bars against SPY with the names' own unconditional drift as the baseline.

```bash
python -m research.fundamental_ls.guidance --top 50     # ~4 min; out/fundamental_ls/guidance_*.parquet
```

[GUIDANCE.md](GUIDANCE.md) has the pilot on the 50 largest names and the full modelling
universe (3,038 names, 40,015 guidance days). The clean read is the spread between
opposite groups: guidance above minus below consensus is +6 pp on the reaction day and
drifts a further +1.9 pp over 60 sessions (t 6.8), positive every year, largest in small
names. As a monthly signal on the modelling universe, the sign of the latest guidance
versus consensus within 92 days has IC +0.02 (t 3.7, hit rate 69%) and a +0.47% a month
long-short spread (t 3.5) — the strongest signal in this project. Built as a sleeve and backtested
(STRATEGY.md): +3.3% a year net at Sharpe 0.55. Restricting it by size or shortening the
lookback, the two refinements the event study suggested, both cost money.

## What the strategy step consumes

From `panel_monthly.parquet`: B/M `(equity − preferred) / market_cap`, E/P
`net_income_ttm / market_cap`, CFO/P, S/P, EV/EBITDA with
EV = `market_cap + debt_current + debt_long + preferred + minority_interest − cash`
and EBITDA = `operating_income_ttm + da_ttm`; gross profits / assets, ROE, ROA,
operating margin, accruals `(net_income_ttm − cfo_ttm) / total_assets`; asset
growth from `total_assets_lag4q`; net issuance from
`shares_outstanding × cum_split_adj` against its lag; capex / assets; leverage;
payout. Then filter `in_model & primary_symbol`, rank within
`ff12`, cut deciles per `month_end`, and build dollar-neutral weights with the
`research/ibs_country_etf/ibs.py::minmax_weights` template, holding each month
on `price_adj` returns.
