# Sector rotation: momentum, options flow and news

Goal: rotate into a sector or theme early, the way cyber could have been caught in late
November 2026, and out of it before it turns.

Status: **plan and baseline only.** No live code. Data from Yahoo Finance to the
2026-12-30 close unless noted. Every rule below is fixed before it is tested.

## 1. Baseline: monthly sector momentum

The textbook rule, untuned. It is the bar every other version has to beat.

- **Universe:** the 9 original SPDR sectors (XLB XLE XLF XLI XLK XLP XLU XLV XLY), data from Dec 1998.
- **Signal:** 12-month return skipping the latest month (12-1), known at each month end.
- **Hold:** the top 3, equal weight, rebalanced monthly.
- **Cash filter:** a pick with a negative signal is held in T-bills instead (BIL from 2007; 0% before).
- **Costs:** 0.10% per unit traded.
- **Period:** monthly returns, Feb 2000 to Dec 2026.

| | Annual return | Volatility | Sharpe (2% cash) | Worst drop | 2008 | 2022 | 2026 |
|---|---|---|---|---|---|---|---|
| Top 3 + cash filter | 8.4% | 14.1% | 0.50 | −27.4% | −25.0% | +7.0% | +28.2% |
| Top 3, always invested | 9.1% | 15.1% | 0.52 | −41.4% | −30.0% | +9.1% | +28.2% |
| SPY | 8.3% | 15.1% | 0.47 | −50.8% | −36.8% | −18.2% | +8.2% |
| Equal-weight 9 sectors | 9.3% | 14.6% | 0.55 | −49.1% | −35.5% | −5.2% | +14.5% |

| Annual return by decade | Strategy | SPY |
|---|---|---|
| 2000–09 | 2.9% | −1.0% |
| 2010–19 | 9.6% | 13.4% |
| 2020–26 | 15.0% | 14.0% |

Reading:

- **No return edge.** It ties SPY and trails simply holding all 9 sectors equally.
- **The value is protection.** The worst drop is about half SPY's, and it made money in 2022.
- **It lags one-sector bull markets,** as in the 2010s.
- **It is late by construction.** Cyber (CIBR) enters the top 3 only at the 2026-12-31
  month end, after its move.

Holding at 2026-12-30 (12-1 signal): **XLE +41.9%, XLV +19.9%, XLP +19.7%**, a defensive mix.

## 2. Price shocks don't work as a fast trigger

Rule tested: an ETF has a day with a return over SPY above 3 standard deviations
(60-day window) **and** closes at a 3-month high. Enter at the next close, measure
20 trading days. Universe of 34 theme and sector ETFs, 2015 to Nov 2026, at most one
event per ETF every 30 days.

| | Events | Avg 20-day return over SPY | Beat SPY |
|---|---|---|---|
| All | 213 | +0.27% (t = 0.64) | 52% |
| 2015–19 | 75 | +0.02% | 47% |
| 2020–22 | 48 | +1.96% | 69% |
| 2023–26 | 90 | −0.42% | 47% |
| Random entry days, same ETFs | 4,000 | +0.15% | 49% |

It fired on CIBR on 2026-12-03, the NSA post-quantum day (+8.3%). Entering at the
2026-12-04 close made +11.6% against SPY's +0.5% to Dec 30. Across all events it is a
coin flip, so a hit like that is luck, not an edge. **Rejected as a stand-alone signal.**

## 3. Main idea: rotation led by options flow

Sweeps came before the cyber move:

| Date | Alert (#pxq-options-signals) | Spot | Next |
|---|---|---|---|
| 2026-11-20 | PANW $330 call, Jan 15, $1.29M bought at the ask, volume 110× open interest | $348.92 | PANW reached $469 by Dec 3 (+34%) |
| 2026-12-03 11:25 ET | PANW $490 call, Jan 15, $1.23M bought at the ask, volume 168× open interest | $469.32 | Cyber +20% in December |

The paper trader skipped the Nov 20 sweep: at 56 days to expiry it was past the
14-day cap. One example picked after the fact proves nothing, but it is the pattern to test.

**Signal (fixed before testing):**

1. Map every stock in the Quant Data feed to a theme (GICS sector plus the theme
   baskets below). The mapping is set once and versioned.
2. Count each print ≥ $100k (`CONTEXT_PREMIUM`) that is single-leg and on the ask side:
   calls as +premium, puts as −premium.
3. Weight each print by size against the stock: premium ÷ the stock's median daily dollar
   volume, in basis points, the same measure as `prem_bp` and `SHORT_SQUEEZE.md` §4.
4. A theme's **flow score** is its 10-day sum of weighted net premium, as a z-score
   against the theme's own trailing year.
5. **Entry:** flow score ≥ 2 and the theme ETF above its 50-day average. **Exit:** score
   below 0, or the ETF closes below its 50-day average.
6. **Hold** up to 3 themes, equal weight, in the theme ETF.

**Theme baskets** (ETF, then flow constituents):

- Cyber: CIBR / HACK. CRWD, PANW, FTNT, ZS, NET, OKTA, S, CHKP.
- Semis: SMH. NVDA, AMD, AVGO, MU, TSM, ASML, QCOM, INTC.
- Biotech: XBI / IBB. MRNA, VRTX, REGN, AMGN, GILD, BIIB, ALNY, CRSP.
- Software: IGV. NOW, CRM, ADBE, ORCL, INTU, WDAY, SNOW, DDOG.
- Defense: ITA. LMT, RTX, NOC, GD, LHX, KTOS.
- Energy: XLE / XOP. XOM, CVX, COP, OXY, SLB, EOG.
- Quantum: no ETF, so an equal-weight basket. IONQ, RGTI, QBTS, QUBT.
- Clean energy and storage: ICLN / TAN. FLNC, ENPH, RUN, FSLR, PLUG.
- Plus the 11 GICS sectors.

## 4. News and current-events layer

Question: **does news confirm flow, or does flow arrive before the news?** Cyber had
both: PANW flow on Nov 20, then the NSA guidance on Dec 3.

**Data (free or already available):**

| Source | What it gives | Notes |
|---|---|---|
| Alpaca News API (Benzinga feed) | Headlines tagged with tickers, timestamped | Needs the Alpaca keys, so it runs on the Mac. Check how far back the history goes |
| GDELT | Global news events, themes and tone, every 15 minutes | Free, from 2015. Good for macro and geopolitics |
| SEC EDGAR 8-Ks | Company material events, timestamped | Free. Already used for earnings dates |
| Agency releases (NSA, CISA, FDA, DoD, Federal Register) | Policy events that move whole themes | Free. Scraped by date |
| Fed / FOMC calendar | Rate decisions, minutes | Free |
| Robinhood MCP (earnings calendar, SEC filings) | Event dates | Usable only through Claude sessions |

**Measures per theme per day:**

- **News volume:** headline count against its own 60-day average (a z-score).
- **News tone:** average sentiment (GDELT tone, or a simple word-list score), pre-set.
- **Policy-event flag:** a dated agency or regulatory action naming the theme, such as
  NSA post-quantum guidance (cyber), an FDA decision (biotech), defense budget news (defense).

**Hypotheses to test, written before testing:**

- **H1. Flow alone:** the §3 flow score beats the §1 baseline.
- **H2. Flow + news confirmation:** entries where the news-volume z ≥ 1 within ±3 days do better than flow alone.
- **H3. News alone:** a news-volume spike with positive tone beats random entry. Expectation: no. News is usually priced within a day, as §2 suggests.
- **H4. Lead-lag:** in a lead-lag regression of daily theme flow against news, flow leads news.
  If true, flow is the early signal and news is the confirmation.

## 5. Test plan

1. **Data window:** as far back as Quant Data serves prints of $100k and up. Check that first; it sets the test length.
2. **Split:** the first two-thirds of the window for development, the last third held out and run once.
3. **Measures:** annual return, Sharpe, worst drop, return over SPY and over §1's baseline, turnover, and hit rate per entry.
4. **Decision:** a version goes to paper only if it beats the §1 baseline on the holdout
   with t ≥ 2 on its excess return. Otherwise it is logged as failed, with the numbers.
5. **Overfitting guard:** the theme map, thresholds (z ≥ 2, 10-day window, 50-day
   average) and baskets are fixed here. Any change goes in §7 with a date and a reason,
   and only before the holdout run.

## 6. First steps

1. **Shadow log in the alerter:** a daily table of weighted net flow by theme, written to
   a parquet file on the droplet. No Slack post, no trade. Deploy outside market hours
   (before 09:30 or after about 16:05 ET). It uses the existing feed, so there are no
   extra API calls.
2. **News pull on the Mac:** Alpaca news for the theme constituents, plus GDELT theme
   counts, over the same window.
3. **Backtest:** run H1–H4 once both series exist.
4. **Monthly report:** the §1 baseline holdings next to the flow scores, from now on,
   so the live record starts building before the backtest is done.

## 7. Deviation log

| Date | Change | Reason |
|---|---|---|
| — | — | — |
