# Is BTC a leading indicator of the S&P 500? Scored at the lags a trade could use

*2026-10-08. Code: [`btc_spy_leadlag.py`](btc_spy_leadlag.py). Report: `out/btc_spy_leadlag/leadlag.txt`.
Panels: `data/btc_spy_leadlag/daily_panel.parquet`, `data/btc_spy_leadlag/intraday_panel.parquet`.
Data: Alpaca only — SPY/QQQ daily and 15-min extended-hours bars, BTC/USD 1-hour and 15-min.*

**Verdict: no. Over 1,446 sessions, 2021-01-05 to 2026-10-07, BTC is a contemporaneous risk
proxy for the S&P and not a leading one.** Session-aligned daily returns correlate **+0.387 at
lag 0** and **+0.006 at lag +1** (p=0.81; block-bootstrap point +0.003, 95% CI **[−0.050,
+0.055]**);
Granger BTC→SPY over five lags is F=1.13, p=0.34, ΔR²=0.004, and the reverse direction is just
as flat. The one window where BTC does forecast something is the opening gap (R²=0.17, t=9.4) —
and that disappears the moment SPY's *own* premarket print is added to the regression, which
alone explains R²=0.956 and drops BTC's t to +0.96. From the open onward, the horizon a trade
can actually use, the beta is **−0.010, CI [−0.025, +0.004]**. The crash-warning story is the
same gap in disguise: BTC was down overnight ahead of 68% of SPY's worst-5% sessions against a
48% base rate, but conditioning on BTC overnight < −3%, SPY's open→close is **+20bp (t=+2.1)** —
a small bounce, not a continuation.

Section 8 records the artefact that makes BTC look like a strong leader, because the first pass
of this study hit it: Alpaca's crypto **1Day bar is a UTC day**, so tz-converting it to ET and
normalising lands it on the prior ET date while it still contains the next US session. That
alignment alone produces lag+1 corr **+0.299** and Granger p<1e-30.

---

## 1. Design

**Why alignment is the whole experiment.** BTC trades 24/7 and SPY trades 09:30–16:00 ET. Any
daily crypto series whose window overlaps the equity session will show a "lead" that is really
the same hours scored twice. Every BTC series here is therefore cut at the equity clock, from
1-hour (daily tests) or 15-minute (intraday tests) bars. Alpaca stamps a bar with its **start**,
so the 16:00 ET print is the *open* of the bar beginning at 16:00, not that bar's close.

| series | window | causal with respect to |
|---|---|---|
| `btc_cc` | BTC 16:00 ET, t−1 → 16:00 ET, t | contemporaneous with `spy_cc` |
| `btc_on` | BTC 16:00 ET, t−1 → **09:00 ET, t** | strictly before `spy_oc` (09:30 open) |
| `btc_rth` | BTC 09:00 ET → 16:00 ET, same day | contemporaneous with the session |
| `spy_cc` / `spy_oc` / `spy_co` | close→close / open→close / the gap | — |
| `spy_pre` | SPY close t−1 → **SPY's own 09:00 ET print** | the control |

`btc_on` ends at 09:00 ET and `spy_oc` starts at 09:30, so that pair is strictly causal and
tradable with no overlap. All prices come from `adjustment="all"` bars, so the daily and 15-min
series share one adjustment basis and ratios across them are consistent. Today's daily bar is
dropped while the session is open; it would otherwise contaminate the last row's `spy_oc`.

**`spy_pre` is the control that decides the question.** A predictor of the open is only
interesting if it beats the pre-open tape of the thing being predicted. Anything BTC knows
overnight is also in ES futures and in SPY's own premarket prints, and the test below asks
whether BTC adds a basis point beyond them.

**Inference.** HAC (Newey-West, 5 lags) t-statistics on every regression; 95% intervals from a
2,000-draw **weekly** block bootstrap, because daily index returns cluster within the week.

## 2. Daily: nothing at any lag

Pearson correlation of session-aligned daily log returns, k > 0 meaning BTC leads:

| lag | −3 | −2 | −1 | **0** | **+1** | +2 | +3 | +4 | +5 |
|---|---|---|---|---|---|---|---|---|---|
| corr | +0.018 | +0.017 | −0.019 | **+0.387** | **+0.006** | −0.031 | +0.005 | −0.053 | −0.007 |
| p | 0.50 | 0.53 | 0.48 | <1e-52 | 0.81 | 0.23 | 0.85 | 0.044 | 0.78 |

All of the comovement sits at lag 0. The lag+1 estimate is +0.006, and the weekly block bootstrap
puts it at +0.003 with a CI of [−0.050, +0.055] — a null measured to ±0.05 in correlation
units, not an absence of data.
The lag+4 cell at p=0.044 is one of eleven lags tested and is not stable by year.

Granger causality, five daily lags:

| direction | F | p | ΔR² |
|---|---|---|---|
| BTC → SPY | 1.13 | 0.34 | +0.004 |
| SPY → BTC | 0.72 | 0.61 | +0.003 |
| BTC → QQQ | 1.19 | 0.31 | +0.004 |

Neither side leads. QQQ is included because the "crypto is a liquidity/risk-appetite signal"
version of the claim should show up strongest in high-duration tech; it does not.

## 3. The overnight window, and the control that kills it

BTC's overnight move *does* forecast the gap — until SPY's own premarket is in the regression:

| model | R² | β(btc_on) | t | β(spy_pre) | t |
|---|---|---|---|---|---|
| gap ~ BTC overnight | 0.168 | **+0.0873** | **+9.38** | — | — |
| gap ~ SPY premarket | **0.956** | — | — | +0.9914 | +91.4 |
| gap ~ both | 0.956 | **+0.0013** | **+0.96** | +0.9889 | +91.2 |

The marginal contribution of BTC, given a pre-open SPY print, is 13 ten-thousandths of a beta
at t=0.96 and R² unchanged in the fourth decimal. corr(`btc_on`, `spy_pre`) = +0.414: BTC and
SPY's premarket are reading the same overnight news, and SPY's version is 99% of the gap.

The same thing happens on close→close, which is just the gap plus the session:

| model | R² | β(btc_on) | t |
|---|---|---|---|
| SPY close→close ~ BTC overnight | 0.047 | +0.0770 | +6.59 |
| SPY close→close ~ BTC overnight + SPY premarket | 0.294 | **−0.0033** | **−0.45** |

## 4. The tradable window: open → close

This is the only horizon a signal observed at 09:00 ET can be traded into, and it is empty:

| model | R² | β(btc_on) | t |
|---|---|---|---|
| SPY open→close ~ BTC overnight | 0.0012 | −0.0102 | −1.31 |
| SPY open→close ~ BTC overnight + SPY premarket | 0.0030 | −0.0046 | −0.63 |

Block-bootstrap CI on the univariate beta: **[−0.025, +0.004]**. A 1% BTC overnight move maps to
−1.0bp of SPY session return, and the interval runs from −2.5bp to +0.4bp: the magnitude is
around a basis point and the sign is not even pinned down.

By year, and by the realised-vol tercile of the prior month:

| cut | n | β | corr | p |
|---|---|---|---|---|
| 2021 | 251 | −0.010 | −0.067 | 0.29 |
| 2022 | 251 | +0.011 | +0.029 | 0.65 |
| 2023 | 250 | −0.015 | −0.046 | 0.47 |
| 2024 | 252 | −0.014 | −0.064 | 0.31 |
| 2025 | 250 | −0.070 | **−0.136** | **0.031** |
| 2026 (to 10-07) | 192 | +0.007 | +0.022 | 0.76 |
| low vol | 475 | — | −0.020 | 0.67 |
| mid vol | 475 | — | −0.082 | 0.08 |
| high vol | 475 | — | −0.011 | 0.82 |

The betas flip sign across years and the only cell clearing 0.05 is 2025, in the *contrarian*
direction — one year out of six, which is what a null looks like when sliced six ways. There is
no vol regime in which the relationship appears; high vol, where a risk-appetite lead should be
strongest, is the flattest of the three.

## 5. Tails: the crash-warning story is the gap

| statistic | value |
|---|---|
| SPY's worst 5% of sessions (n=73, ≤ −1.61%) | BTC overnight negative on **68%** of them (base rate 48%) |
| mean BTC overnight on those days | **−165bp** vs +12bp overall |
| decomposition of those sessions | gap −86bp, open→close −155bp |
| after BTC overnight < −2% | n=222, SPY open→close **+8.8bp** (t=+1.42), P(worst 5%) 12.6% |
| after BTC overnight < −3% | n=117, SPY open→close **+19.9bp** (t=+2.13), P(worst 5%) 12.8% |

Read the two halves together. BTC is genuinely down ahead of bad days — but conditioning on a
big BTC overnight drop, SPY's *post-open* return is **positive**, and the elevated probability
of a worst-5% session is earned in the gap, before 09:30, where `spy_pre` has already priced it.
The warning is real and unactionable: by the time you can trade it, it has happened. The
quintiles of |BTC overnight| confirm there is no vol-of-SPY signal either — mean |open→close| is
66, 56, 56, 59, 63bp from Q1 to Q5, with no monotonicity.

## 6. Intraday, 15-min bars inside the session

2024-01-02 to 2026-10-08, 17,352 RTH bars, overnight seams dropped:

| lag | −60m | −45m | −30m | −15m | **0** | +15m | +30m | +45m | +60m |
|---|---|---|---|---|---|---|---|---|---|
| corr | −0.014 | +0.026 | +0.002 | −0.020 | **+0.483** | +0.010 | +0.010 | +0.018 | −0.003 |

Granger over four 15-minute lags is "significant" in **both** directions — BTC→SPY F=7.16,
p=9e-6; SPY→BTC F=5.56, p=2e-4 — with ΔR² of 0.0016 and 0.0013. On 17k observations almost
anything clears p=0.05; a symmetric pair of 0.15% R² increments around a same-bar correlation of
0.48 is microstructure noise in a shared factor, not a lead. If BTC led SPY intraday, the
asymmetry would be the point, and there is none.

## 7. The artefact, recorded so it is not rediscovered

The first run of this study showed a strong lead. It was the bar definition. Alpaca's crypto
**1Day bar is a UTC day** (00:00–24:00 UTC = 20:00 ET the previous evening to 20:00 ET), so
`index.tz_convert("America/New_York").normalize()` labels it with the **prior** ET date while it
still contains the whole of the next US session:

| series | lag 0 | lag +1 | Granger BTC→SPY |
|---|---|---|---|
| mis-aligned 1Day bar, normalised to ET | +0.042 (p=0.11) | **+0.299 (p=4e-31)** | **F=29.5, p<1e-28, ΔR²=+0.093** |
| cut at 16:00 ET from 1-hour bars | **+0.387** | +0.006 (p=0.81) | F=1.13, p=0.34 |

A 9-point R² "improvement" and a lag+1 correlation of 0.30, entirely manufactured by reading
tomorrow's session out of today's bar label. **For any crypto-vs-equity lead-lag, cut the crypto
series at 16:00 ET from intraday bars; never put a daily crypto bar against a daily equity bar.**

## 8. What this settles, and what it does not

- **Settled.** BTC's past daily return carries no information about SPY's next daily return, to
  a precision of ±0.05 in correlation and ±0.015 in beta on the open→close horizon. The +0.39
  same-day correlation is a shared risk factor, read simultaneously, not transmitted.
- **Settled.** The overnight "lead" is subsumed by SPY's own premarket print (β +0.0013,
  t=0.96, ΔR² ≈ 0). Any claim of the form "crypto moved overnight, so equities will gap" is a
  claim about information that the equity tape already carries, more precisely, at the same time.
- **Settled.** The tail version is a gap effect. After a BTC overnight drop the post-open drift
  is positive, so there is no short to put on at 09:30.
- **Not tested here.** Horizons longer than one session (a weekly or monthly liquidity-cycle
  lead is a different question and needs a different statistic); single names with crypto
  exposure, where the lead-lag is mechanical and probably real; BTC's lead over *volatility*
  products rather than spot; and 2020 and earlier, outside Alpaca's crypto history.
- **Re-running it extends it.** `python research/btc_spy_leadlag/btc_spy_leadlag.py` refetches
  to the last settled session and rewrites every table. If a lead ever appears, §2 and §4 are
  where it shows up first.

## Running it

```bash
source .venv/bin/activate
python research/btc_spy_leadlag/btc_spy_leadlag.py                         # ~3 min warm, ~6 min cold (bar fetch)
python research/btc_spy_leadlag/btc_spy_leadlag.py --start 2022-01-01      # shorter daily panel
python research/btc_spy_leadlag/btc_spy_leadlag.py --intraday-start 2025-01-01
```
