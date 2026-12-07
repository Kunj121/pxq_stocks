# TQQQ cash-secured puts — "$15K → $100K selling options" (backtest)

Source: a social-media post pasted by the user on 2026-12-01 (16 rules; the paste cuts
off inside rule 14, so rules 15-16 are unknown and nothing here depends on them).

## 1 — The spec, as a trader would execute it

Universe: TQQQ only (rule 1). Instrument: a short put, cash-secured (rules 3, 8).

Entry, evaluated at the close of day *t*, one entry per day at most:

| # | Filter (post) | Operationalised here |
|---|---|---|
| 4a | "Green cloud" | Ichimoku (9, 26, 52): Senkou A > Senkou B for the cloud plotted under today's bar (i.e. computed 26 sessions ago, so strictly causal). Sensitivity: the *leading* cloud (computed today). |
| 4b | RSI under 50 | Wilder RSI(14) on closes, < 50 at today's close |
| 5 | Red day | close_t < close_{t−1} |
| 6 | IV above 50% | 30-DTE at-the-money put implied vol > 50%. Real layer: inverted from the traded close. Proxy layer: calibrated map from VIX (§2). |
| 7 | Skip big-tech earnings weeks | No entry in a Mon–Sun week containing an 8-K Item 2.02 (earnings release) from NVDA, MSFT, AAPL, GOOGL, AMZN, META, TSLA or AVGO (EDGAR). |
| 13 | 3 trades a month | At most 3 entries per calendar month |
| 2, 3 | 30% cash floor, 30% max per position | Collateral of the new put ≤ 30% of equity; total collateral after entry ≤ 70% of equity. Real layer: whole contracts, min 1 if it fits in the 70% (the post's own $15K/one-put example breaks the 30% cap at today's TQQQ price); proxy layer: fractional contracts. |

Contract (rules 8, 9): the weekly expiry nearest 30 calendar days out (25–35 DTE); the
*lowest* strike at or below spot whose premium ≥ 5% of the strike (so the furthest
out-of-the-money strike that still pays 5% of collateral).

Exit (rules 10, 11): a resting buy-to-close at 50% of the credit; real layer fills it
on the day's traded low, proxy layer at the close. Otherwise hold to expiry.
Assignment: **primary** = cash-settle the intrinsic at expiry (equivalent to taking the
shares and selling them at the expiry close). **Wheel variant** = take the shares, hold
them until a close at or above the strike, then sell; no new puts against that capital.

Compounding (rule 12): every position sized off current equity.

Costs: $0.65 per contract per leg; a $0.03 half-spread on the opening sale (the closing
buy is a resting limit, filled at the limit). No interest on cash (stated; many brokers
pay some, and it would add ~4%/yr on the idle 30-70%).

Headline claim to test: $15,000 → $100,000 (×6.67). The post gives no horizon; at "5%
of collateral, closed at 50%, 3 trades a month" the implied gross is ≈ 2.5% × 3 ≈ 7.5%
of deployed collateral a month, i.e. roughly 5% of equity a month if 70% is deployed,
≈ 80%/yr compounded → ×6.67 in about 2.7 years with no losses.

## 2 — Data

| Need | Source | Coverage | Gap |
|---|---|---|---|
| TQQQ daily OHLC, adjusted and raw | Alpaca `load_bars` | 2016-01-04 → 2026-12-01 | TQQQ launched 2010-02; 2010–2015 (incl. 2011) is unreplicable here |
| TQQQ put daily bars (trade-based) | Alpaca `/v1beta1/options/bars` | expiries 2024-02-02 → 2026-11-27 | pre-2024 options do not exist on Alpaca; unexpired contracts need the OPRA agreement (403) |
| TQQQ IV history | inverted from the above (real layer); VIX × calibrated ratio (proxy layer) | VIX 1990 → | the proxy ignores day-to-day TQQQ/VIX basis and the skew's time variation |
| Mega-cap earnings dates | EDGAR 8-K Item 2.02 filing dates | 2015-07 → 2026-10 | AVGO before 2018-06 from the old Broadcom Ltd CIK; TSLA delivery 8-Ks removed by keeping the last 2.02 filing per quarter |
| QQQ for the benchmark | Alpaca | 2016 → | — |

Two layers, same engine:

- **Real layer** (2024-01-18 → 2026-11-27): traded TQQQ put closes/lows, discrete strikes,
  whole contracts, $15K start. The authoritative number; 34 months.
- **Proxy layer** (2016-01-04 → 2026-12-01): Black-Scholes at IV = f(VIX), continuous
  strike solving premium/strike = 5%, fractional contracts. Calibrated to the real
  layer on the overlap and validated trade-for-trade there before being read back to 2016.

Prices for indicators are split-adjusted; option moneyness in the real layer uses raw
closes (the contracts are in raw-price terms; no TQQQ split since 2022-01-13).

## 3 — Results (run 2026-12-01; page: see memory `tqqq-put-rules-backtest`)

**Verdict.** The rules are executable and they do not lose money on the real tape, but they
earn a fraction of what the post implies and less than the index they are written on.
$15,000 traded as written on real TQQQ put prices from 2024-01-18 to 2026-12-01 finished at
$16,119 (+7.5%, CAGR +2.5%, max drawdown -21%) on 29 trades,
86% won. TQQQ buy-and-hold did +110% and QQQ +64% over the same window.
The post's own arithmetic (5% of collateral, closed at 50%, 3 a month, 70% deployed, no
losers) is 5.3% a month and reaches $100K in 3.1 years; the realised rate is a
2.5% a year.

### Real option prices, 2024-01-18 → 2026-12-01

| Variant | Final | Return | CAGR | Max DD | Trades | Won |
|---|---|---|---|---|---|---|
| All rules, $15K, whole contracts | $16,119 | +7.5% | +2.5% | -21% | 29 | 86% |
| All rules, fractional contracts | $16,645 | +11.0% | +3.7% | -24% | 45 | 87% |
| All rules, $100K | $110,420 | +10.4% | +3.5% | -24% | 45 | 87% |
| Wheel (hold assigned shares to the strike) | $18,669 | +24.5% | +7.9% | -34% | 34 | 100% |
| No filters at all | $20,153 | +34.4% | +10.8% | -34% | 293 | 89% |
| Without the cloud | $18,223 | +21.5% | +7.0% | -15% | 52 | 92% |
| Without RSI < 50 | $17,069 | +13.8% | +4.6% | -24% | 63 | 87% |
| Without the red day | $16,073 | +7.2% | +2.4% | -27% | 47 | 85% |
| Without IV > 50% | $16,774 | +11.8% | +4.0% | -24% | 46 | 87% |
| Without the earnings skip | $17,750 | +18.3% | +6.0% | -24% | 56 | 89% |
| Without the 3-a-month cap | $17,261 | +15.1% | +5.0% | -24% | 55 | 89% |
| Leading cloud | $16,321 | +8.8% | +3.0% | -15% | 36 | 89% |
| Price above the cloud | $15,444 | +3.0% | +1.0% | -15% | 21 | 86% |
| TQQQ buy-and-hold | $31,499 | +110.0% | +29.5% | -58% | – | – |
| QQQ buy-and-hold | $24,602 | +64.0% | +18.8% | -23% | – | – |

- 29 fills: 25 bought back at half the credit (average +$161, median 7 days), 4 expired in
  the money for −$2,913 together; the worst (Feb-2025, $82 strike, TQQQ 83.7 → 62.2) cost
  $1,565, ten average winners. Option P&L in total: +$1,118.
- Sizing at $15K is the binding constraint: one contract was 33–67% of equity, so every fill
  broke the 30% single-position cap and 33 of 62 setups could not be funded at all.
  Fractional contracts (+11.0%) and a $100K account (+10.4%) say what the rules do without
  lot friction.
- The 2025-11-20 2:1 split matters: one $100 put became two $50 puts (OCC adjustment),
  which turned a modelled −$3,889 into a +$244 take-profit. Without that adjustment the
  real layer reads −24%.
- No filter clears the no-filter control (+34.4%, 293 trades). Removing the cloud, the RSI
  gate, the earnings skip or the monthly cap each improves the result; only the red-day
  rule and the IV gate are roughly neutral. With 29 trades none of these gaps is significant.

### VIX-proxy prices, 2016-01-04 → 2026-12-01

Calibration on the real chains (700 days): ATM 30-day IV = 0.155 + 2.40 × VIX (R² 0.74,
median 55%, above 50% on 73% of days); the strike sold (median 96.1% of spot) carries skew,
IV = −0.03 + 3.80 × VIX (R² 0.66, residual 12 vol points). Validation on the overlap:
proxy rules +9.4% / 47 trades / 87% won / 0.927 strike-to-spot vs real
+11.0% / 45 / 87% / 0.938. Close enough for the shape of the curve.

| Variant | Final | Return | CAGR | Max DD | Trades | Won |
|---|---|---|---|---|---|---|
| All rules (fractional) | $13,345 | -11.0% | -1.1% | -37% | 130 | 87% |
| Wheel | $29,995 | +100.0% | +6.6% | -44% | 130 | 100% |
| No filters at all | $13,260 | -11.1% | -1.1% | -50% | 1106 | 87% |
| Without the cloud | $13,627 | -9.2% | -0.9% | -39% | 179 | 89% |
| Without RSI < 50 | $11,585 | -22.8% | -2.3% | -44% | 205 | 85% |
| Without the red day | $14,555 | -3.0% | -0.3% | -35% | 143 | 90% |
| Without IV > 50% | $12,543 | -16.4% | -1.6% | -41% | 137 | 86% |
| Without the earnings skip | $15,399 | +2.7% | +0.2% | -33% | 165 | 90% |
| Without the 3-a-month cap | $14,617 | -2.6% | -0.2% | -33% | 165 | 89% |
| Leading cloud | $12,746 | -15.0% | -1.5% | -35% | 92 | 89% |
| Price above the cloud | $15,899 | +6.0% | +0.5% | -16% | 55 | 93% |
| Hold to expiry, no 50% buy-back | $16,776 | +11.8% | +1.0% | -33% | 122 | 75% |
| 3% of strike instead of 5% | $12,674 | -15.5% | -1.5% | -34% | 134 | 81% |
| IV > 70% | $12,484 | -16.8% | -1.7% | -32% | 44 | 86% |
| Half size | $14,322 | -4.5% | -0.4% | -19% | 130 | 87% |
| TQQQ buy-and-hold | $372,313 | +2382.1% | +34.2% | -82% | – | – |
| QQQ buy-and-hold | $98,992 | +559.9% | +18.9% | -35% | – | – |

| Year | Rules | Wheel | No filters | TQQQ | QQQ | Rule trades |
|---|---|---|---|---|---|---|
| 2016 | +1.0% | +1.0% | -17.9% | +18.6% | +9.4% | 11 |
| 2017 | +1.1% | +1.1% | +11.3% | +118.0% | +32.6% | 3 |
| 2018 | -3.2% | -20.7% | -20.2% | -19.8% | -0.1% | 12 |
| 2019 | +4.4% | +44.2% | +23.5% | +133.8% | +39.0% | 8 |
| 2020 | -20.8% | +8.6% | -5.5% | +110.0% | +48.6% | 12 |
| 2021 | +8.6% | +8.6% | +36.9% | +83.0% | +27.4% | 14 |
| 2022 | -13.2% | -32.6% | -47.4% | -79.1% | -32.5% | 13 |
| 2023 | +5.7% | +51.1% | +34.4% | +198.1% | +54.9% | 10 |
| 2024 | +6.2% | +25.3% | +6.9% | +58.3% | +25.6% | 12 |
| 2025 | +1.5% | +17.6% | +9.2% | +34.4% | +20.8% | 15 |
| 2026 | +1.5% | -3.2% | -7.4% | +0.4% | +9.1% | 20 |

### The $15K → $100K claim

Stationary block bootstrap (6-month blocks, 20,000 paths, 20-year horizon) of the
strategy's own monthly returns:

| Series | Monthly mean | P(reach $100K ≤ 20 yrs) | Median years if reached | P(halve before target) |
|---|---|---|---|---|
| Rules, real tape (35 months) | +0.32% | 0% | – | 0% |
| Rules, proxy 2016–2026 | -0.06% | 0% | – | 25% |
| Wheel, proxy 2016–2026 | +0.69% | 25% | 16 | 26% |
| Post's arithmetic | +5.25% | by construction | 3.1 | – |

The wheel's extra return is long-TQQQ exposure after assignment (2019, 2023 recoveries), not
option income; it also carries TQQQ's drawdowns (−44% in 2022).

### Why the mechanism fails

A 5%-of-strike credit on a 30-day put is a strike about 4% below spot on a fund with a
~55% implied vol: one-sigma over the month is ~16%. The 50% buy-back caps every winner at
2.5% of collateral and leaves the full tail; four assignments in 29 real trades (14%)
cost 2.6 average winners each. Holding to expiry (proxy, +11.8% over 11 years) is better
than closing at 50% (−11.0%) but still far below the index. Selling the put is a long
position in TQQQ with the upside sold off for a fixed fee; over a decade in which TQQQ
rose 24× the fee was the smaller number.

## 4 — Assumptions, each with its bias

1. Entry at the day's last traded price less a $0.03 half-spread (optimistic if the print is stale, pessimistic on tight strikes).
2. Buy-back fills on the traded low (slightly optimistic: the low may be one print).
3. Cash earns nothing (pessimistic by ~1.5–2.5%/yr for every strategy row equally).
4. Assignment settled at the expiry close; the wheel variant is the alternative reading.
5. One contract allowed above the 30% cap when it fits in 70% (optimistic vs the literal rule, which cannot trade at all at these prices).
6. Mega-cap earnings weeks from EDGAR 8-K Item 2.02 dates, Robinhood after 2025-10; TSLA delivery 8-Ks removed.
7. Proxy layer: Black-Scholes at a VIX-mapped IV with a constant skew; 2010–2015 missing.
8. Rules 15–16 of the post are not in the paste.

## 5 — To trade it live

Nothing here should be traded as written: it underperforms its own underlying on every
layer. If someone insists, it needs an account where one TQQQ contract is ≤ 30% of
equity (≥ $18K at today's $53 spot, ≥ $35K at the 2025 highs), live IV from a chain
snapshot (Robinhood MCP for the quote, never this backtest), the earnings calendar, and a
written assignment policy. No order leaves this repo without the execution protocol.
