# Short Squeeze 10

A tracking watchlist of ten heavily shorted stocks that could make explosive moves,
plus a plan to detect a squeeze early and test whether the detector works.

Status: **watchlist and plan only.** No code, no alerts, no trades. Data as of the
2026-12-30 close (Yahoo Finance) unless noted.

## 1. The ten names

### Rules

The rules were set before looking at any outcomes.

| # | Rule | Threshold |
|---|------|-----------|
| 1 | Fuel: short interest as a share of float | ≥ 15% |
| 2 | Hard to unwind: days to cover (shares short ÷ average daily volume) | ≥ 3 |
| 3 | Size: market cap, so options and borrowing stay workable | ≥ $1B |
| 4 | Rank: mean of the rank on short % and the rank on days to cover | — |
| 5 | Trigger (tracked, not required): close above its 50-day average | — |

The starting names were SOFI, DAVE, TTD, PINS, FIG, FLNC, RGTI and QBTS. PINS fails
rule 1 (9.8%). The open slots were filled from a pool of about 40 heavily shorted names
by rank, preferring names with the trigger on.

### The list as of 2026-12-30

| # | Ticker | Price | Mkt cap | Short % of float | Days to cover | Short chg vs prior month | 1m | 3m | Off 2026 high | > 50-day avg |
|---|--------|-------|---------|------------------|---------------|--------------------------|----|----|---------------|--------------|
| 1 | FLNC | 6.04 | 1.2B | 55.7% | 4.2 | +4.5% | +14.6% | −21.4% | −81.3% | yes |
| 2 | RUN | 8.34 | 2.0B | 35.5% | 8.2 | +3.7% | +22.6% | +7.3% | −61.0% | yes |
| 3 | DAVE | 216.98 | 2.8B | 25.9% | 9.7 | +17.9% | −11.1% | −32.5% | −51.0% | no |
| 4 | QBTS | 8.81 | 3.3B | 29.5% | 4.5 | +12.8% | +8.5% | −46.8% | −71.8% | no |
| 5 | LMND | 42.53 | 3.3B | 17.8% | 8.7 | +7.6% | +2.9% | −5.8% | −56.0% | yes |
| 6 | RGTI | 10.47 | 3.6B | 22.1% | 3.3 | +9.5% | +17.5% | −33.5% | −61.3% | no |
| 7 | FIG | 13.89 | 7.4B | 17.9% | 2.9* | +21.3% | −18.6% | −33.9% | −63.1% | no |
| 8 | UPST | 17.06 | 1.7B | 31.0% | 7.5 | −4.8% | −2.2% | −25.8% | −66.4% | no |
| 9 | SOFI | 12.70 | 16.5B | 17.0% | 3.5 | −4.2% | −5.8% | −19.2% | −56.6% | no |
| 10 | TTD | 14.23 | 6.7B | 17.7% | 4.0 | −16.6% | −2.5% | +16.9% | −64.5% | no |

\* FIG is just under rule 2. It is kept as a named exception because short interest rose 21% in a month.

**Open decision:** drop TTD, whose shorts are covering and whose revenue is flat, and keep both FIG and UPST.

Left out on purpose:

- **LCID:** 62.6% short, but falling, below its 50-day average and burning $3.6B a year. That is the shorts winning, not a squeeze setup.
- **CRWV:** 31% short, but 1.7 days to cover.
- **OPEN, SERV, BYND:** too small or burning too much cash.

## 2. Path to profitability

Latest quarter (Sep 2026) against a year earlier.

| Tier | Ticker | Revenue a quarter, a year ago → now | Growth | Profit trend | Free cash flow, last 4 quarters | Cash |
|------|--------|-------------------------------------|--------|--------------|---------------------------------|------|
| Profitable and growing | DAVE | 151M → 198M | +31% | Operating margin 24–39%, falling as it spends on growth | +317M | 313M |
| | SOFI | 962M → 1,385M | +44% | Net income 139M → 241M | n/m† | 2.8B |
| Crossing over | FIG | 274M → 391M | +43% | Operating margin −64% → −30% in three quarters | +219M | 1.7B |
| | UPST | 277M → 371M | +34% | Net income positive in 3 of 4 quarters (latest +37M) | n/m† | 463M |
| | LMND | 195M → 336M | +73% | Net loss flat near −40M; −19% → −13% of revenue | ≈ 0 | 608M |
| Profitable but shrinking | TTD | 739M → 736M | 0% | Operating margin 22% → 13% | +847M | 1.65B |
| Profit on paper, cash going out | RUN | 725M → 1,100M | +52% | Operating margin 0.5% → 14% | −1.42B† | 699M |
| Losing money, burn improving | FLNC | 1,042M → 744M | −29% | Operating margin −8% to −13% | −132M (−236M → −24M a quarter) | 339M |
| No path yet | QBTS | ≈ 3M | flat | Operating loss ≈ −53M a quarter | −143M | 503M (≈ 11 quarters of runway) |
| | RGTI | 2M → 1M | lumpy | Operating loss −21M → −33M | −111M | 383M (≈ 9–11 quarters of runway) |

† For lenders (SOFI, UPST), loans they make count as operating cash flow. For RUN,
solar systems are funded with debt and tax equity. Use net income for these three.

How profitability bears on a squeeze:

| Fit | Names | Why |
|-----|-------|-----|
| Best | FIG, UPST, DAVE, LMND | Heavily shorted while results improve; each beat forces covering |
| Theme-driven | SOFI, RUN | The short case rests on credit or financing cost |
| Turnaround | FLNC | Needs revenue to stop falling |
| Momentum only | QBTS, RGTI | No profit path; moves come from hype and new share sales |
| Weakening | TTD | Shorts are covering and revenue is flat |

The next test is Q4 earnings, late February to early March 2027.

## 3. Detecting a squeeze early

Base rate first: on average, heavily shorted stocks **underperform**, because short
sellers are usually right (Asquith, Pathak & Ritter, 2005). Short interest alone is
not a buy signal. A squeeze needs three things to line up.

### Layer 1: fuel. Is there enough to squeeze?

| Signal | Threshold | Free source |
|--------|-----------|-------------|
| Short interest as % of float | ≥ 20% | FINRA / Yahoo, every two weeks, about 2 weeks old |
| Days to cover | ≥ 5 | same |
| Float | small, or locked up by insiders and index funds | company filings |

### Layer 2: pressure. Are shorts already squeezed?

This layer is the best early warning, because it moves before the price.

| Signal | Meaning | Free source |
|--------|---------|-------------|
| Borrow fee rising (for example 5% → 30%+ a year) | Lendable shares are running out | iborrowdesk.com (Interactive Brokers data) |
| Shares available to borrow near zero | No new shorts; existing loans can be recalled | same |
| Short interest still rising while price stops falling | Late shorts adding fuel | FINRA |
| On the Reg SHO threshold list | Persistent failures to deliver | SEC / Nasdaq daily list |

### Layer 3: ignition. Has it started?

| Signal | Why |
|--------|-----|
| Large ask-side call sweeps | Dealers who sold the calls buy stock to hedge, pushing the price up (the GME 2021 pattern) |
| Call volume far above open interest, near-dated, out of the money | New bullish positions, not old ones rolling |
| Close above the 50-day average on 2×+ normal volume | Buyers have overpowered the shorts |
| A catalyst that contradicts the short thesis | Earnings beat, a big contract, guidance raised |

The alerter already detects layer 3's strongest signal: large ask-side call sweeps
from Quant Data.

## 4. A sweep floor that scales with company size

The live screen's flat $1M floor is far stricter on small caps.

Median daily dollar volume, 2026-11-15 to 2026-12-30:

| Stock | Daily $ volume | $1M as bp of a day's trading | $250k |
|-------|----------------|------------------------------|-------|
| NVDA | 36.5B | 0.3 | 0.1 |
| MU | 24.7B | 0.4 | 0.1 |
| TSLA | 11.1B | 0.9 | 0.2 |
| META | 8.8B | 1.1 | 0.3 |
| SOFI | 682M | 15 | 4 |
| TTD | 205M | 49 | 12 |
| RGTI | 186M | 54 | 13 |
| FIG | 178M | 56 | 14 |
| QBTS | 160M | 62 | 16 |
| DAVE | 60M | 168 | 42 |
| UPST | 60M | 166 | 42 |
| RUN | 57M | 174 | 44 |
| LMND | 49M | 206 | 51 |
| FLNC | 41M | 242 | 61 |

A $1M sweep on FLNC weighs about 800× more, relative to the stock, than a $1M sweep on NVDA.

Proposal:

1. **The live screen does not change.** The $1M floor, the ISO cap of 60 and every
   other gate stay as they are, because they were tuned on the names they alert on.
2. **A separate squeeze watch for the ten names only.**
   - Floor: premium ≥ N bp of the stock's median daily dollar volume, never below $100k.
   - Filters: ask side, single-leg, calls, volume > open interest, 0–30 days to expiry.
   - The feed already pulls every print down to `CONTEXT_PREMIUM` ($100k), so this
     adds no API calls and negligible memory on the droplet.
   - The paper trader already uses the same measure (`prem_bp`, premium vs daily dollar volume).
3. **Shadow mode first.** The watch logs hits only: no Slack card, no paper trade.
   For each hit it records the stock's return 1, 5 and 10 trading days later,
   bucketed by bp.
4. **N is set from the log, not by eye.** After 4–6 weeks, pick the bucket where
   follow-through starts, and write it into the test plan before anything posts.
   Starting band to watch: 25–50 bp.

Known limit: small-cap prints also fail other gates. On 2026-12-28 and 2026-12-30,
OI and zero-OI failures were 21–57 prints a day. The shadow log will show which gate binds.

## 5. Test plan, before any of this posts or trades

1. **Universe:** every US stock with short interest ≥ 20% in FINRA data since 2019,
   not just the famous squeezes, so the test isn't biased toward winners.
2. **Event:** +50% within 10 trading days.
3. **Measure:** for fuel alone, fuel + pressure, and fuel + pressure + ignition,
   how often a signal comes before an event, against the base rate.
4. **Decision:** keep a layer only if it beats the base rate on held-out years.
   Expect fuel alone to barely beat it.
5. **Data gaps:**
   - Short-interest history is free from FINRA.
   - Borrow-fee history is partial on iborrowdesk; full history needs a paid source (Ortex, S3).
   - Sweep history goes back as far as Quant Data serves.
   - The pressure layer may only be testable from today forward. That is a reason
     to start logging now.

## 6. Tracking portfolio

- Equal weight across the ten, starting at the 2026-12-30 close.
- Benchmark: IWM (small caps).
- Rebalance on the 1st and 15th, when FINRA short-interest data updates.
- Report: return vs IWM, and which names fired a layer-2 or layer-3 signal.

## 7. Open items

- [ ] Decide on TTD (drop?) and FIG (keep as an exception?)
- [ ] Pull today's borrow fee and shares available for the ten (iborrowdesk)
- [ ] Build `research/squeeze/screen.py` (rules in section 1, with tests) and the twice-monthly refresh
- [ ] Build the shadow squeeze watch in the alerter and deploy it outside market hours (before 09:30 or after about 16:05 ET)
- [ ] Define the "Momentum signal" and the FNGU/FNGD inputs, which aren't in the repo yet
- [ ] Run the section 5 backtest before any alert or trade

## Sources

- Short interest, prices, financials: Yahoo Finance via `yfinance`, pulled 2026-12-30.
- Asquith, Pathak & Ritter (2005), "Short interest, institutional ownership, and stock returns", *Journal of Financial Economics* 78(2).
