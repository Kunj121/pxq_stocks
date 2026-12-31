# Data APIs: what we have, what's free, what to buy

What each strategy on `STRATEGIES.md` needs, where to get it, and in what order to buy.
Prices checked 2026-12-31 where a source is linked. Everything else is marked
**check**: confirm it on the vendor's own pricing page before paying.

## 1. Bottom line

| Priority | Buy | For | Cost | When |
|---|---|---|---|---|
| **1** | **ThetaData Options** (one month; tier chosen by the history depth we need) | FIL backtest before 2024, Study A sweep rebuild (`DATA_PURCHASE_PREREG.md`) | $40–160/month retail | Once the Mac run on Alpaca 2024+ data is done and the plan's vendor checklist (§6.1) is passed |
| 2 | **Borrow-fee history** (Ortex, or S3 Partners via a broker) | SP pressure layer | **check**; no price found | Only if the free iborrowdesk data proves too thin |
| 3 | **Massive (ex-Polygon)** | Backup for options and stocks if ThetaData fails the checklist | Free to $199/month | Only as a fallback |
| — | **Don't buy fundamentals** | FIL, long-only | — | The EDGAR point-in-time panel already covers it for free |
| — | **Don't buy a news feed yet** | Rotation news layer | — | Alpaca news and GDELT are free. Buy only if hypothesis H2 shows news adds value |

**Licence note:** ThetaData's retail plans are for **personal use only**, with no
redistribution or business use. Commercial options data is listed at $1,600/month,
billed annually. Our use is personal research, so retail fits. If this ever becomes a
business, the licence has to change.

## 2. What we already have

| Source | What | Used by | Limits |
|---|---|---|---|
| **Quant Data** (`api.quantdata.us`) | Live sweep prints, quote paths | Live sweeps; SP ignition; rotation flow | Keys only on the droplet. **Unknown: how far back the history of prints ≥ $100k goes.** That decides the rotation and SP backtest length |
| **Alpaca** (`data.alpaca.markets`, SIP) | Stock bars; option bars for expired contracts from 2024-01-18; news (Benzinga feed) | All backtests 2024+; FIL; rotation news | Option bars only from 2024. No historical bid/ask quotes. Keys on the Mac and droplet only |
| **Robinhood MCP** | Live quotes, chains, expired option contracts with daily prices (back to at least 2019), earnings calendar, SEC filings | Spot checks, FIL pilot | Only through Claude tool calls, not code. One estimated price a day, no bid/ask or volume, glitchy opens and lows |
| **SEC EDGAR** | Filings, 8-K items, XBRL fundamentals | FIL screen, earnings dates, long-only | Needs a User-Agent header. Point-in-time panel at `data/fundamental_ls/` |
| **Yahoo Finance** (`yfinance`) | Adjusted prices, short interest snapshot, quarterly financials | Quick research | Unofficial, rate-limited, fields often missing. Not for production |
| **Cboe VIX CSV** | VIX history | Regime work | Committed in the repo |

## 3. Free sources to add before buying anything

| Source | What | For | Notes |
|---|---|---|---|
| **FINRA short interest** | Twice-monthly short interest, full history | SP fuel layer and backtest | Free download, published with a lag of about 2 weeks |
| **iborrowdesk.com** | Borrow fee and shares available (Interactive Brokers data) | SP pressure layer | Free, with partial history. Live tracking should start now |
| **SEC / Nasdaq Reg SHO threshold lists** | Names with persistent failures to deliver | SP pressure layer | Free, daily |
| **GDELT** | Global news events, themes and tone, every 15 minutes, from 2015 | Rotation news layer | Free. Large; query by theme keywords |
| **Agency releases** (NSA, CISA, FDA, DoD, Federal Register) | Dated policy actions | Rotation policy-event flag | Free; scrape by date |
| **FRED** | Rates, yields, macro | Cash rate, regime | Free, but **blocked from this container**; pull on the Mac |
| **Fed / FOMC calendar** | Decision and minutes dates | Event calendar | Free |

## 4. Needs by strategy

| Need | Large sweeps | FIL | SP | Rotation | Long-only | Source |
|---|---|---|---|---|---|---|
| Live sweep prints | ✅ | | ✅ | ✅ | | Quant Data (have) |
| **Sweep history ≥ $100k** | backtest | | backtest | **core** | | Quant Data (depth unknown) → ThetaData rebuild (Study A) |
| Stock bars | ✅ | ✅ | ✅ | ✅ | ✅ | Alpaca (have) |
| **Option prices before 2024** | | **core** | | | | **ThetaData** (buy) |
| Option bid/ask at the close | | **core** (fills) | | | | **ThetaData** (buy) |
| Fundamentals, point in time | | ✅ | ✅ | | ✅ | EDGAR (have) |
| Earnings / event dates | ✅ | ✅ | ✅ | ✅ | | EDGAR 8-K (have), Robinhood (have) |
| Short interest history | | | **core** | | | FINRA (free) |
| Borrow fee | | | **core** | | | iborrowdesk (free) → Ortex/S3 (maybe buy) |
| News, tagged by ticker | | | catalyst | **core** | | Alpaca news (have), GDELT (free) |
| Rates / macro | | cash rate | | regime | | FRED (free) |

## 5. Vendor notes

### ThetaData: priority 1

- **What:** full-market options trades, bid/ask quotes and end-of-day data, built from
  the official market-wide (OPRA) feed. History goes back to roughly 2012–2016,
  depending on the data type and tier.
- **Price:** retail options plans at $40, $80 and $160 a month (Options Pro), plus a free tier.
  - Source: FlashAlpha, an affiliate comparison site, says it checked the official page on 2026-09-17.
  - The Black Friday code BF2026 expired on Dec 1.
- **Why:** it's the cheapest way to get the closing bid/ask before 2024. FIL's fills depend
  on that, and Study A needs it to rebuild sweeps.
- **Before buying, check:**
  1. the tier that includes the history depth and quote data we need;
  2. the download limits for a one-month bulk pull;
  3. the plan's validation gate: rebuild Nov–Dec 2026 sweeps and match Quant Data on
     at least 90% of prints, with at most 25% extra.

### Massive (formerly Polygon): fallback

- **What:** stocks and options trades, quotes and bars.
- **Price:** a free Basic plan up to $199 a month. Quotes are often only in higher tiers. **Check** the current tiers.
- **Why fallback:** costs more than ThetaData for the same options history.

### Ortex / S3 Partners: maybe, for SP

- **What:** daily short-interest estimates, borrow fee and utilisation history.
- **Price:** **check**; I found no current pricing.
- **Buy only if:** the SP backtest needs pressure-layer history that iborrowdesk can't supply.

### OptionMetrics, Cboe DataShop: not now

- Institutional-grade options history. OptionMetrics costs thousands a year; Cboe sells datasets one at a time.
- Overkill until a strategy has passed a ThetaData backtest.

## 6. Order of operations

1. **Free, now:** start logging iborrowdesk borrow fees for the Short Squeeze 10 and
   pull FINRA short-interest history. In the alerter, add the shadow flow-by-theme log,
   deployed after hours.
2. **Check:** how far back Quant Data serves prints of $100k and up.
3. **Mac:** run the FIL backtest on Alpaca 2024+ data, and pull Alpaca news for the
   theme constituents.
4. **Decide on ThetaData:** if FIL on 2024+ data looks promising, or the Quant Data
   history is short, buy one month and run the §5 checklist on day 1. Cancel if it fails.
5. **Re-evaluate Ortex/S3** after the SP backtest on free data.

## Sources

- [ThetaData vs Massive options data: pricing, Greeks, history (FlashAlpha)](https://flashalpha.com/articles/thetadata-vs-massive-options-data)
- [Options data pricing compared (FlashAlpha)](https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics)
- [ThetaData pricing](https://thetadata.net/pricing)
- [ThetaData commercial pricing](https://thetadata.net/commercial-use)
- [ThetaData subscriptions (docs)](https://docs.thetadata.us/Articles/Getting-Started/Subscriptions.html)
- [OPRA fee guide for options market data (ThetaData)](https://thetadata.net/articles/2026-05-29-opra-fee-guide-for-options-market-data)

FlashAlpha is a competing vendor and its comparisons may be biased. Confirm prices on
the vendors' own pages.
