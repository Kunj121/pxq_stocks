# Momentum Investment Strategies across Time and Trends: A Review and Preview — summary and critical read

> **Paper:** Dipendra Karki (Tribhuvan University) and Prajjwol Bikram Khadka (Pokhara
> University). *Momentum Investment Strategies across Time and Trends: A Review and Preview.*
> Nepal Journal of Multidisciplinary Research 7(1), March 2024, pp. 62–83. SSRN 4832418.
> Local copy: [`momentum_paper.pdf`](momentum_paper.pdf). Summarised 2026-11-17.
>
> **Type:** bibliometric review. No data, no strategy, no backtest, no number of its own.
> **Replication verdict:** nothing to replicate. The one quantitative claim it carries is
> borrowed (Jegadeesh & Titman 1993, "approximately one percent a month"), and section 3 below
> puts that claim against this repo's own monthly panel.

---

## In one paragraph

The paper runs the keywords *momentum effect, momentum investing, cross-sectional momentum,
time-series momentum, dual momentum, relative momentum* through the Dimensions database for
1993–2024, feeds the hits to VOSviewer, and prints four tables: a co-authorship ranking, two
citation rankings (documents and authors) and a bibliographic-coupling ranking. Around the tables
is a chronological essay (de la Vega 1688, Homma 1755, Livermore, Graham, "evidence-based
investing") and a two-page literature summary that restates Jegadeesh & Titman (1993), Moskowitz,
Ooi & Pedersen (2012) and Avramov et al. (2017). The abstract says the study "has demonstrated
the robust profitability of momentum strategies across diverse market scenarios"; nothing in
the body demonstrates anything, because there is no return series anywhere in it. The useful
residue is a clean two-line definition of time-series versus cross-sectional momentum and a
reference list that points at the primary sources.

---

## 1 — What is actually in it

| section | content | anything testable? |
|---|---|---|
| Introduction | EMH vs momentum; JT93 "approximately the monthly one percent of average excess returns"; Geczy & Samonov's 212-year backtest; behavioural explanations | the JT93 figure, second-hand |
| Chronological review | technical analysis → Graham's fundamental analysis → "evidence-based investing" that admits both | no |
| Two kinds of momentum | (i) time-series: a stock's own past return; (ii) cross-sectional: return relative to other stocks | definitions only |
| Methodology | Dimensions database, VOSviewer, 1993–2024, minimum 5 citations | no |
| Tables 1–4 | co-authorship (59 authors), citation-documents (90), citation-authors (23), bibliographic coupling (90); two tables are both numbered "Table 3" | no |
| Results & Discussion | restates JT93, MOP12 (1985–2009 futures, low correlation with stocks and bonds), Avramov et al. 2017 (13 of 15 long-short anomalies positive after FF3, 1976–2013), Lim/Wang/Yao 2018, Asness/Moskowitz/Pedersen 2013 | all second-hand |
| Conclusion | momentum is pervasive, behavioural biases drive it, more research is needed | no |

### The bibliometric tables are contaminated

The keyword search was on the word *momentum*, and Dimensions returned every field that uses
it. The top-cited "momentum investing" documents in Table 2 include **a. abada (2019a/b/c)**,
**adrian john bevan (2014)**, **martti raidal (2008)**, which are particle-physics
collaborations (momentum as in transverse momentum and dipole moments), **brahim medjahed
(2005)**, **athman bouguettaya** and **qi yu (2006)**, which are web-services computer science,
and **christian m. rogerson**, **david turnock**, **etienne nel**, **nicolae muica**, **vasile
surd**, who publish on regional development in South Africa and Romania. None of these appears
in the paper's own reference list or in the momentum-finance literature, and the text never
mentions them. Meanwhile Jegadeesh, Moskowitz, Asness, Daniel and Hirshleifer are absent from
every table. The finance names that do survive (Grinblatt & Titman 1995, Blitz, van Vliet,
Swinkels, Zaremba, Avramov, Bird, the Clare–Seaton–Thomas–Smith trend-following group) are real,
but the "influential works" ranking as printed cannot be used for anything.

Smaller problems: Rouwenhorst (1998) is cited in the text and listed as 2002 in the references;
Sullivan et al. is "1995" in the text and 1999 in the list; the only Nepal-specific citations are
the first author's own work on unrelated topics (sugarcane management, consumer ethnocentrism,
online shopping). Not a paper to cite.

---

## 2 — Is there a mechanism or a headline to target?

No. Per the [backtesting-a-paper](../.claude/skills/backtesting-a-paper/SKILL.md) method, a
replication needs a decision rule, filters, sizing, costs and a table of numbers to hit. The
paper has none of the five. The nearest thing is the JT93 sentence in the introduction, which
is a claim about 1965–1989 NYSE/AMEX stocks held in overlapping six-month portfolios. We cannot
reproduce that sample (Alpaca history starts 2016-01-04, and the universe cannot be enumerated
before today), but the standard modern construction of the same effect, **12-1 momentum, one-
month hold, decile long-short**, runs directly on the fundamentals panel already on disk.

---

## 3 — The JT93 claim on this repo's panel, 2017–2026

Data: `data/fundamental_ls/panel_monthly.parquet` (one row per month-end and symbol from
2016-01, split-and-dividend-adjusted price, market cap, GICS sector, membership screens).
Signal: `price_adj` one month ago over `price_adj` twelve months ago, minus one (the skip-month
is built in). Return: the symbol's own move to the next month-end; a delisting month is lost,
which flatters the short leg a little. Deciles are formed each month on the signal rank; the
spread is decile 10 minus decile 1. Statistics use the baseline machinery in
`research/fundamental_ls/baseline.py` (Newey-West t with 3 lags). 117 formation months,
2017-01 to 2026-09; the last forward return runs to 2026-10-19, a partial month.

Three universes, so the reading does not hang on one:

| universe (names/month) | sector-neutral | IC (t) | D10−D1 equal-weight (t) | cap-weighted (t) | median name (t) | worst month |
|---|---|---|---|---|---|---|
| **full membership**: price ≥ $5, cap ≥ $300M, liquid (2,023) | no | 0.008 (0.74) | **+0.66% (1.40)** | +1.13% (1.60) | +0.33% (0.62) | −23.0% |
| modelling universe: ex Financials, Real Estate, Utilities (1,496) | no | 0.012 (1.07) | +0.64% (1.23) | +1.35% (1.67) | +0.25% (0.41) | −24.2% |
| modelling universe, the [BASELINE.md](../research/fundamental_ls/BASELINE.md) row | GICS | 0.010 (0.94) | +0.55% (1.27) | +1.10% (1.41) | +0.16% (0.34) | −24.7% |

Spreads are per month. The worst month in every row is the July 2026 return on the June-30
formation (section 4).

**Decile profile, full membership, mean next-month return in percent:**

| decile | 1 (losers) | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 (winners) |
|---|---|---|---|---|---|---|---|---|---|---|
| equal-weight | 0.72 | 0.70 | 0.85 | 0.92 | 0.90 | 1.03 | 0.94 | 1.05 | 1.10 | 1.38 |
| cap-weighted | 0.97 | 0.93 | 1.28 | 1.43 | 1.06 | 1.27 | 1.23 | 1.00 | 1.11 | 2.10 |

**Equal-weight spread by year (full membership, % per month):**

| 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 to Oct |
|---|---|---|---|---|---|---|---|---|---|
| +0.89 | −0.37 | +1.65 | +0.53 | +0.35 | +1.97 | +0.45 | +0.88 | +0.76 | −0.87 |

First half (2017–21) +0.61, second half (2022–26) +0.72. Compounded, the equal-weight spread
made +73% over 117 months with a −29% maximum drawdown, all of it since June 2026.
Dropping the single worst month lifts the mean to +0.86% with t 2.04.

**Reading.** The point estimate is where the review says it should be: 0.66% equal-weight and
1.13% cap-weighted against JT93's "approximately one percent", with the right sign, a roughly
monotone decile shape and the same sign in both halves. But over 117 months it does not
separate from zero (t 1.4 to 1.6), the median name in the top decile beats the median loser by a
third of a percent, and the whole result is one bad month away from a t of 2. Long-only, the
winner decile beat the equal-weight universe by 0.38% a month (1.38 vs 1.00) before costs, with
a −17% month inside it. This is the same verdict BASELINE.md reached on 2026-10-20 ("weak and
unstable at the monthly horizon"); it holds when Financials, Real Estate and Utilities are put
back and when sector neutrality is dropped. Momentum stays a control in the fundamentals book,
not a signal.

---

## 4 — The July 2026 momentum crash, the one thing here worth remembering

Formation 2026-06-30, returns to 2026-07-31. The market was flat: SPY 0.0% for July after
+10.5% in April and +5.3% in May, sitting at its 2026 high at the end of May. The equal-weight
universe returned −1.3%.

| leg | names | mean 12-1 momentum at formation | July return, equal-weight | cap-weighted | share of names up |
|---|---|---|---|---|---|
| decile 10, winners | 217 | +411% | **−17.2%** (median −16.5%) | −26.3% | 17% |
| decile 1, losers | 216 | −43% | **+5.8%** (median +4.8%) | +9.3% | 64% |

The winners were the AI-hardware complex after a year-long run: MU (−29%), AMD (−18%), INTC
(−35%), AMAT (−30%), LRCX (−32%), SNDK (−47%), MRVL (−37%), WDC (−15%), GLW (−46%), DELL (−6%).
The losers were the names that had been sold to fund it: NFLX, ABT, CRM (+18%), NOW (+12%),
ADBE (+22%), ACN (+35%), INTU (+22%), MELI (+11%), BSX, AJG. Spread −23% equal-weight, −36%
cap-weighted in one month. The losers kept rallying in August (decile 1 +9.4%, decile 10
+2.2%), and the October partial month was another −9.2%.

Two things about it matter for anyone thinking of trading momentum off this panel:

1. **It was not the textbook crash.** Daniel & Moskowitz (2016) crashes come after a bear
   market, when the loser leg is high-beta and rebounds with the index; the fixes in that
   literature (Barroso & Santa-Clara 2015 vol-scaling, bear-market gates) key off the market
   state. Here the index was at its high and flat, and the crash was a rotation inside a flat
   tape. A market-state gate would not have caught it; a concentration or own-volatility gate
   on the winner leg (mean 12-1 return of +411% is not a normal top decile) might have.
2. **Neither review in this folder mentions it.** This paper does not cite Daniel & Moskowitz
   at all. The sibling [`momentum_mean_rev.pdf`](momentum_mean_rev.pdf) (Sim, Singapore
   Management University, February 2026) is also a review, of momentum crashes among other
   things, with no data of its own; it predates July 2026.

---

## 5 — What would be worth doing instead

- **From this paper: nothing.** It carries no spec. Do not cite it; cite its sources.
- **If momentum is the agenda**, the primary sources with specs are: JT93 (6/6 overlapping
  portfolios; unreplicable at its breadth and dates on Alpaca, replicable in form on the panel
  from 2017), MOP12 time-series momentum (futures, which Alpaca does not serve; ETF proxies
  from 2016 are a weaker test), and the crash papers above, for which the panel now holds a
  clean specimen. A vol-scaled or concentration-gated 12-1 book on this panel is a half-day
  test with the data already on disk; the prior from section 3 is that the unscaled version
  is a coin flip with a fat left tail.
- **The useful cross-check already happened:** the fundamentals lane residualises its
  composite on `momentum_12_1` so the book is not a momentum bet in disguise
  ([`strategy.py`](../research/fundamental_ls/strategy.py), `CONTROLS`). July 2026 is the
  month that decision was for.

## How to reproduce section 3

```python
# from the repo root, .venv active
import pandas as pd
from research.fundamental_ls import DATA
from research.fundamental_ls.factors import _lagged, _period
from research.fundamental_ls.baseline import decile_spread, monthly_ic, summarise_series

p = pd.read_parquet(DATA / "panel_monthly.parquet").reset_index()
p["period"] = _period(p["month_end"]); p = p.sort_values(["symbol", "month_end"]).reset_index(drop=True)
p["ret_fwd"] = _lagged(p, ["price_adj"], -1)["price_adj__lag"] / p["price_adj"] - 1
p["momentum_12_1"] = _lagged(p, ["price_adj"], 1)["price_adj__lag"] / _lagged(p, ["price_adj"], 12)["price_adj__lag"] - 1
f = p[p["is_member"] & p["primary_symbol"]].set_index(["month_end", "symbol"]).sort_index()
for w in ("ew", "vw", "median"):
    print(w, summarise_series(decile_spread(f, "momentum_12_1", neutral_by=None, weighting=w)))
```

The sector-neutral modelling-universe row is `python -m research.fundamental_ls.baseline`,
which writes `out/fundamental_ls/baseline_ic.parquet` and `baseline_deciles.parquet`.
