# Options-anchored pricing of prediction-market stock/index contracts

A spec for recording data and testing the strategy on **Kalshi** and **Polymarket US**.
International Polymarket (polymarket.com) is out of scope: it is not a venue we trade. The evidence below
comes from it only because that is where the history was. Treat it as the reason to look, not as a result
on either venue.

---

## 1. The idea

Prediction markets list contracts whose payoff is a digital option on a stock or index:

- "Will NVDA close above $140 on Dec 11?"
- "S&P 500 closes above 6,900 today?"
- "S&P 500 between 6,875 and 6,899.99 at close?"

The listed options market prices the same payoff through the strike derivative of the call price:

```
P(S_T > K) = -dC/dK = N(d2) - S * phi(d1) * sqrt(T) * dsigma/dK      (skew-corrected digital)
```

Options are deep, professionally made markets. Prediction-market books are thin and retail-driven. When the
two disagree, the options price is usually the better forecast. The strategy:

1. **Taker version:** when the executable prediction-market price is more than costs away from the
   options-implied probability, buy the cheap side and hold to settlement.
2. **Maker version (the scalable one):** quote both sides of the prediction market around the
   options-implied probability, update the quotes as the stock and the chain move, and hedge the net
   delta in the stock or ETF.

Stocks and prediction markets are combined in two ways:
- the options and stock price set the fair value;
- the stock hedges the inventory.

## 2. Evidence so far (international Polymarket, Nov 2025 → Dec 2026). Not yet replicated on Kalshi or Polymarket US.

Backtest code is in pxq_stocks `research/predmkt/optarb.py`.

**How it was measured:**
- **Sample:** 3,469 resolved markets, 50k matched market-hours, 286 dates.
- **Options price:** a quadratic implied-vol smile fitted to the same hour's NVDA/SPY option trade VWAPs.

**What it found:**

| | NVDA ladders | SPY ladders | SPX / SPY up-or-down dailies |
|---|---|---|---|
| Brier score, prediction market vs options | 0.111 vs 0.100 (options better, t 5.8) | 0.092 vs 0.071 (t 7.5) | no difference / prediction market better |
| First-touch abs gap ≥ 10c, buy the cheap side, at the signal | +18c / contract | +23c / contract | +5 to +7c (t 1.6, noise) |
| Same, entered 1 hour late, 3c half-spread + taker fee | +9.8c (t 7) | (pooled with NVDA) | – |

**Other measurements:**
- **Persistence:** the prediction market closes only about 16% of the gap per hour.
- **The real constraint, capacity:**
  - Live books on 2026-12-06 showed top-of-book size of $1–300.
  - There was about $9 within 5c of mid.
  - Lifetime volume was $400–8,000 per strike.

**Caveats:**
- The historical prediction-market series was one price, either mid or last trade; there was no book.
- Option prices were trades, not quotes.
- These two gaps are exactly why the recording below exists.

## 3. Venues and instruments to record

### Kalshi (start here: deepest books, already traded)
- **Index contracts:**
  - S&P 500 and Nasdaq-100 daily and weekly "above / below" ladders and "range" brackets.
  - Discover the current series tickers from `GET /trade-api/v2/series?category=Financials`. Series names change, so don't hard-code them; the 2025-26 families were `KXINX*` and `KXNASDAQ100*`.
- **Single-stock contracts:** if any are listed (NVDA, TSLA, AAPL), the same treatment applies.
- **Settlement source:** read each series' `settlement_sources` and rules text. The index *level* at the official close is not SPY. Record:
  - the exact source;
  - the settlement time;
  - tie rules ("above" vs "at or above");
  - bracket edges.

### Polymarket US
- **First task:** list what equity or index contracts it carries (strike ladders, up/down dailies).
- If none exist, the strategy is Kalshi-only.
- If they exist, record the same fields as Kalshi.
- The droplet's `poly_book_stream` / `poly_tape` services already speak this API. Reuse their client and auth.

### Fair-value inputs
- **SPX / NDX contracts:**
  - **Primary option source:** SPX / NDX index options, which have the same underlying and cash settlement.
  - **Hedge proxy:** SPY / QQQ, or ES / NQ futures. SPY ≠ SPX on ex-dividend days and differs by a small tracking basis. Log both if the hedge will be SPY.
- **Single stocks:** that stock's listed options, matching the expiry where one exists.
- **Data source:** a **real-time OPRA** feed for quotes.
  - Alpaca's free option feed is "indicative": delayed and modified.
  - It is acceptable only for the smile shape when re-priced at a live underlying print.
  - If indicative quotes are used, record their timestamps so the lag can be measured.

## 4. What to record

The rule: **record raw data, derive later.** Every field gets a venue timestamp *and* a local receive
timestamp, in UTC.

### 4.1 Market catalogue (on discovery, then whenever it changes)
| field | why |
|---|---|
| venue, series, event ticker, market ticker / id | join key |
| title, rules text, settlement source, settlement time | defines the payoff exactly |
| contract type: above / below / range / up-down | the payoff function |
| strike(s): K, or [K_lo, K_hi]; up-down reference rule | the digital to price |
| resolution date / expiry | which option expiry matches |
| open time, close time, last trading time | when it can be traded |
| tick size, min order size, max position, fee schedule (taker, maker, rebates, rounding) | the cost model |
| **final result and settlement value** (after close) | the outcome, without re-scraping later |

### 4.2 Prediction-market order books (the core)
- **Full depth, event-driven.** Use the WebSocket book channel: Kalshi `orderbook_delta`, which needs an authenticated connection; Polymarket US is analogous.
  - Store the snapshot, then every delta, with sequence numbers.
  - Rebuild books offline at any timestamp.
- **If only polling is possible:** at least every 60 s, all levels, both sides. 5-minute snapshots, the first draft, are too coarse for the maker simulation.
- **Kalshi detail:** Kalshi books are Yes bids and No bids. Store both as given; derive Yes ask = 1 − best No bid offline.

### 4.3 Prediction-market trade tape
- Every print: price, size, side (taker direction), venue timestamp, trade id.
- Kalshi: `GET /trade-api/v2/markets/trades?ticker=` or the `trade` WebSocket channel.
- **Why it's required:** this is what tells the maker simulation whether a resting quote at price X would have filled, and who was on the other side. Without it, market making cannot be tested.

### 4.4 Options chain (for each matched expiry)
- Every 60 s at least; event-driven if the feed allows.
- **Strikes:** all within about ±5% (index) or ±12% (single stock) of spot.
- **Per contract:** bid, ask, bid size, ask size, last trade, quote timestamp.
- **Store raw quotes, not just a fitted smile,** so the fair value can be re-derived with a better model later.

### 4.5 Underlying and hedge instrument
- Index level (SPX / NDX) and the hedge (SPY / QQQ or ES / NQ): last trade, bid / ask, timestamp. Every 1–5 s, or tick data.
- **Official close and settlement prints** for each resolution date.
- Dividend and ex-dates for any ETF hedge.

### 4.6 Our own derived values (optional to store live; always reproducible offline)
- Options-implied P(Yes) per market.
- Executable edges:
  - **buy Yes:** P_opt − ask − fee(ask)
  - **buy No:** bid − P_opt − fee(1 − bid)
- Spread, depth within 1c / 3c / 5c of mid.

### 4.7 Storage and footprint
- Parquet, one file per venue per stream per day: `books_kalshi_YYYYMMDD`, `trades_…`, `chain_SPX_…`, `catalog_…`.
- **Expected size:**
  - Books plus deltas for about 50–150 markets is tens of MB per day.
  - Chains at 60 s are a few MB per day.
- If it shares the droplet with the trading bots, run it as its own systemd unit with the same caps the pxq services use:
  - `MemoryHigh` / `MemoryMax` (about 250 / 350 MB)
  - `Nice=15`, `CPUWeight=10`
  - `IOSchedulingClass=idle`
  - `Restart=always`
- It only reads; it never places orders.

## 5. Tests to run once 2–4 weeks are recorded (fix these before looking)

1. **Calibration:** Brier score of prediction-market mid vs options-implied probability against outcomes. Do the options win on this venue too?
2. **Taker edge at real prices:** first time a market's executable edge exceeds X (e.g. 3c, 5c, 10c), take it at the *recorded* ask or bid, including depth.
   - Report P&L per contract, t-stat clustered by resolution date, and both halves of the sample.
   - Report the dollars available at that price, which is the capacity.
3. **Persistence:** how long a gap lasts before the book moves (the half-life). This sets how fast the system must react.
4. **Maker simulation:**
   - Rest a quote at P_opt ± h. It fills when a recorded trade prints through the price.
   - Measure P&L by hold-to-settlement and by marking to the later P_opt.
   - Measure **adverse selection**: how P_opt moves after each fill.
   - Then the same with a delta hedge in the stock, ETF or future, at recorded hedge prices.
5. **Where it lives:** by time to expiry (same-day vs weekly), by moneyness, by time of day, by venue.

**Go / no-go:** a costed taker or maker edge with t > 3 on dates the backtest never saw, and enough
recorded depth to deploy a meaningful book. Then paper-trade before any capital.

## 6. Known risks

- **Settlement mismatch:** prediction-market index level vs the option's settlement (SPX PM-settled vs AM-settled series, SPY vs SPX). Match these exactly or price the basis.
- **Pin risk:** near the strike at the close, the digital's delta explodes. The hedge cannot follow, so limit size near expiry.
- **Stale option data:** the fair value is only as good as the feed. Indicative or delayed quotes inflate fake edges in fast markets.
- **Venue rules:**
  - position limits;
  - fee changes (Kalshi and Polymarket have both changed fees on these series);
  - market maker programs and rebates, which can make the maker version profitable on their own.
- **Capacity:** the international books were tiny. If Kalshi's index books aren't materially deeper, this is a small strategy however good the signal.

## 7. The Kalshi recorder (`kalshi_recorder.py`), built 2026-12-10

Read-only. It records §4's streams for Kalshi's S&P 500 and Nasdaq-100 contracts.

```bash
python -m research.predmkt.kalshi_recorder series   # what it would record right now
python -m research.predmkt.kalshi_recorder once     # one pass of every stream
python -m research.predmkt.kalshi_recorder run      # the recorder: 09:00-16:30 ET weekdays, results at 17:15
pytest research/predmkt/test_kalshi_recorder.py -q  # 5 offline checks
```

**What Kalshi actually lists** (probed 2026-12-10):
- Daily close ladders and brackets: `KXINX` and `KXNASDAQ100`, about 30 markets per event.
- Hourly above/below contracts: `KXINXU` and `KXNASDAQ100U`, 10:00-16:00, up to 60-150 strikes each.
- Weekly `KXINXW` and up/down `KXINXZ` / `KXNASDAQ100Z` are recorded when listed.
- **No single-stock price ladders exist.** The company series are KPI and revenue markets.
- Volume on 12-09: the S&P daily event traded about 188k contracts; the S&P 16:00 hourly event about 443k.

**Streams and cadence:**
| stream | cadence | what it holds |
|---|---|---|
| `tops` | every 30 s | top of book for every open market, from a paged list call |
| `depth` | every 60 s | full book for up to 300 focus markets: two-sided, mid 2-98c, closing within one session, tightest first |
| `trades` | every 60 s | every print in the focus events, deduplicated by trade id |
| `catalog` | hourly | every market's terms, plus the series' settlement sources and fee type |
| `results` | daily, 17:15 ET | settled markets, including `expiration_value`, the official index close that rebuilds the SPX/SPY basis |
| `chain`, `underlying` | 60 s / 30 s | SPY/QQQ options within ±5% of spot for the matching expiries; needs Alpaca paper keys and skips without them |

**One live pass at 04:52 ET on 12-10:**
- 374 Kalshi calls, about 47 s at 8 requests a second.
- 3,340 open markets, about 470 KB in all.
- At the 30 s / 60 s cadences this works out to roughly 50 MB a day.

**Not installed anywhere.** Running it on the droplet means a new systemd unit of its own with the caps in §4.7. That is a by-hand step, and it must not share a unit with the trader or the alerter.
