# The signals by sector, by name, and by Fama-French characteristic

*2026-10-28/29. `factor_cuts.py` over the 2,861 buy-side signals in `winners.parquet` —
226 names, 2024-12 to 2026-10. Outcome: the five-session move, market-adjusted with a rolling
beta and scaled by the name's own trailing idiosyncratic vol, signed the trade's way. Clustered
by ticker-week, split in halves.*

**52 cells scored, 2 cleared zero, chance predicts about 3.** Neither sector nor any
Fama-French characteristic separates these signals. The one structural fact worth carrying is
not a factor at all: the feed is extraordinarily concentrated in a handful of names.

---

## 1. The concentration that governs every table below

| | |
|---|---|
| signals | 2,861 |
| names | 226 |
| distinct ticker-weeks | 1,368 — **2.1 signals per week per name** |
| top 10 names | **53% of all signals** |
| top 25 names | 75% |
| names with exactly one signal | 98 |
| the single largest | **MU, 375 signals** (13% of the sample alone) |

Top ten: MU 375, NVDA 258, TSLA 218, AMD 200, META 83, BE 79, AVGO 76, AAPL 75, MSFT 73, CVNA 68.

This is the reason no cut below can be read strongly. A "bucket" of 739 signals is often a
handful of names repeated: the large-cap size bucket is **739 signals from 8 names, 35% of them
NVDA**. Clustering by ticker-week is the right correction and it is applied throughout, but the
effective sample is nearer 226 independent names than 2,861 signals, and for some cells it is
single digits.

## 2. By sector — nothing, and it is mostly one sector

| sector | signals | names | share | sigma | raw | hit |
|---|---|---|---|---|---|---|
| Technology | 1,819 | 92 | **64%** | −0.031 [−0.111, +0.045] | −0.17% | 50% |
| Consumer Cyclical | 413 | 24 | 14% | −0.167 [−0.353, +0.020] | −0.48% | 47% |
| Communication Services | 247 | 13 | 9% | +0.028 [−0.177, +0.230] | +0.84% | 51% |
| Industrials | 164 | 25 | 6% | −0.494 [−1.528, +0.327] | −6.06% | 46% |
| Financial Services | 70 | 19 | 2% | +0.058 [−0.181, +0.311] | +0.25% | 46% |
| Healthcare | 37 | 11 | 1% | −0.071 [−0.595, +0.376] | −0.15% | 51% |

Not one sector clears zero. Industrials looks dreadful at −6.06% raw, but its interval spans
−1.53 to +0.33 — 164 signals over 25 names says nothing. The real content of this table is the
first row: **two thirds of everything the feed flags is Technology**, and that cell is flat.

## 3. By name — the repeated names do slightly worse

| name | n | sigma | raw | hit | H1 / H2 |
|---|---|---|---|---|---|
| MU | 375 | −0.222 [−0.470, **+0.002**] | −1.69% | 47% | −0.62 / −0.07 |
| NVDA | 258 | +0.153 [−0.021, +0.311] | +0.97% | 59% | +0.09 / +0.25 |
| TSLA | 218 | −0.103 [−0.376, +0.167] | +0.40% | 49% | +0.04 / −0.31 |
| AMD | 200 | +0.019 [−0.133, +0.190] | −0.05% | 50% | −0.12 / +0.08 |
| AVGO | 76 | +0.260 [−0.006, +0.588] | +1.03% | 62% | +0.52 / +0.01 |
| TSM | 68 | −0.210 [−0.390, +0.023] | −0.56% | 35% | −0.14 / −0.35 |
| ASML | 32 | **−0.780 [−1.184, −0.024]** | −2.09% | 28% | −0.78 / −0.78 |

MU and NVDA — the two biggest contributors — sit on opposite sides and *both just fail to clear
zero*, in opposite directions. ASML is the only name that clears, on 32 signals, as one of 52
cells; treat it as noise until it is 100 signals.

The grouping that is more interesting than any single name:

| | signals | names | sigma | raw | hit |
|---|---|---|---|---|---|
| names the feed repeats (20+ signals) | 2,198 | 28 | **−0.101** [−0.226, +0.001] | −0.72% | 48% |
| names it does not (< 20) | 663 | 198 | **+0.044** [−0.073, +0.156] | +0.75% | 52% |

Neither clears zero, and the difference is not tested here — but the sign is the same story the
rest of this research keeps telling: **the names the feed shouts about most are the ones where
the signal is worth least.** A hypothesis for a pre-registered test, nothing more.

## 4. Fama-French — nothing, on any leg

A sign trap worth recording: `fundamental_ls/factors.py` stores three characteristics
**pre-negated** so that high always means the factor's long leg — `size` is −log(market cap)
(verified: correlation −1.00 with log market cap, NVDA at the very bottom), `asset_growth` is
negated, and `reversal_1m` is negated. Reading the column names naively inverts all three. The
first version of this table did exactly that and had size and investment backwards.

Long leg minus short, in sigma, with the clustered interval:

| factor | long leg | long − short | verdict |
|---|---|---|---|
| **SMB** size | small | −0.157 [−0.481, +0.080] | spans zero |
| **HML** book/market | value | −0.112 [−0.371, +0.236] | spans zero |
| **RMW** gross profit/assets | robust | +0.065 [−0.088, +0.215] | spans zero |
| **CMA** asset growth | conservative | −0.055 [−0.392, +0.206] | spans zero |
| **UMD** momentum 12-1 | winner | +0.017 [−0.251, +0.341] | spans zero |
| **STR** reversal 1m | last month's loser | +0.072 [−0.207, +0.395] | spans zero |
| earnings yield | cheap | +0.070 [−0.208, +0.411] | spans zero |
| **MKT** beta | high beta | +0.045 [−0.176, +0.320] | spans zero |

Every leg spans zero. One individual bucket clears — high book-to-market (value names) at
−0.145 [−0.289, −0.015], stable across halves — but its own long-short leg does not, so it is one
bucket of fifty-two, not a factor.

Two readings that point the same way as §3 without reaching significance: signals on **last
month's winners** did worse (−0.134) than on last month's losers (−0.062), and signals on
**small caps** did worse (−0.113) than on mega-caps (+0.044). Chasing, again.

All eight characteristics at once, OLS on the within-month ranks, cluster-robust by ticker-week
(n = 2,159):

| | coefficient | t |
|---|---|---|
| book_to_market | −0.622 | −1.89 |
| earnings_yield | −0.322 | −0.87 |
| size | +0.292 | +0.62 |
| asset_growth | +0.180 | +1.06 |
| momentum_12_1 | −0.170 | −1.11 |
| gross_profit_to_assets | +0.113 | +0.67 |
| reversal_1m | −0.064 | −0.58 |
| **R²** | **0.0078** | |

No coefficient reaches |t| = 2 and the whole set explains **0.8%** of the variance. Note the
outcome is already beta-neutral and vol-normalised, so this is the factor content *after* market
exposure — which is the right question, and the answer is none.

**Coverage caveat:** 77% of signals matched a panel row. The 645 that did not are foreign filers
(ASML, TSM, MELI) and names outside the model universe
(`model-universe-excludes-financials-re-utilities`), so the factor tables are a US-filer subset.

## 5. What to take

- The flow is a **Technology, mega-cap, few-name** feed: 64% tech, top 10 names = 53% of signals.
  Any "sector" or "factor" cut of it is mostly a cut of MU, NVDA, TSLA and AMD.
- No sector and no Fama-French leg separates the outcomes. 2 of 52 cells clear; 3 are expected.
- The only repeated signal across this and `WINNERS.md` is directional chasing — repeated names,
  last month's winners, high 20-day momentum all tilt negative — and none of it clears alone.

## Reproduce

```bash
source .venv/bin/activate
python research/desk/winners.py             # rebuilds out/desk/winners.parquet
python research/desk/factor_cuts.py         # the tables above
python research/desk/factor_cuts.py --quintiles
```
