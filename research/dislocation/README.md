# Dislocation — why a name is down, how unusual it is, and whether it reverts

Three questions, in order. The first two the model answers well. The third it
answers **no**, and on the S&P 50 it mostly cannot answer at all — the sample is
too small to resolve an effect the size of the one being hunted. Both facts are
the result.

```
python -m research.dislocation AAPL                        # one name, now
python -m research.dislocation --screen                    # S&P 500 ex-Financials
python -m research.dislocation --screen --universe sp50_ex_fin
python -m research.dislocation.panel --universe sp500      # rebuild panel (~45s)
python -m research.dislocation.base_rates                  # rebuild grid  (~1 min)
```

## Universe

**S&P 500 members, excluding Financials**, and separately **the 50 largest of
those**. Both are scored in every table so the cost of narrowing is visible.

- Membership comes from the SSGA sector-SPDR holdings files, whose union is the
  index exactly (`gics-from-sector-spdr-holdings`). 503 tickers, 498 with bars.
- The `is_member` flag from the fundamentals long/short is **not** used. It
  additionally requires a matched CIK and a recent filing, which costs 31 index
  names including META, CMCSA, EL, STZ, LEN and SPG — filer-matching and
  share-class artefacts, not liquidity judgements. Index membership is a
  stronger liquidity screen than any price or volume floor, so no further floor
  is applied.
- **Financials are held out.** A bank's drawdown is driven by rate and credit
  exposure that the SPY/XLF pair does not span, so its "idiosyncratic" residual
  is partly an omitted factor rather than company news. Real Estate is retained
  — GICS has separated it since 2016 — but mortgage REITs behave like levered
  rate books, so `base_rates.DROP_SECTORS` is the one knob if that is unwanted.
- The top-50 ranking is by market cap **within each date**, taken *after* the
  sector drop, so it is exactly 50 non-financial names on every date rather
  than 50-minus-however-many-banks. 106 distinct names over the decade.

### The one thing to know about this universe

The SSGA files carry a single `asof` date — 2026-10-19 — so this is **today's
index applied back to 2016**. There is no point-in-time membership history
available here, and the bias has a direction: a name that fell 40% and never
recovered was dropped from the index and is therefore absent, while every name
that fell and came back is present. That **inflates** measured mean reversion.

Which makes the finding below the stronger kind: reversion is absent *despite*
a sample selected to favour it.

## What it reports

```
AAPL  258.32  ·  Information Technology  (peer XLK)  ·  as of 2026-10-20
universe  sp50_ex_fin — in the top 50 by market cap
beta_SPY 0.28 · beta_XLK -0.28 · R2 0.05 · 2714 sessions fitted

why it is down
  win     total%   market   sector      own  own share
  5d       -0.52    -0.33     0.96    -1.15        n/a
  20d      -0.07    -0.12     1.32    -1.28        n/a

how unusual (z vs the name's own recent distribution)
  z_idio5   -0.63     z_idio20  -0.80
  z_tot5    -0.15     z_tot20   -0.01

mean reversion, h=5 sessions, entry t1, excess over the same-day cross-section
  calibrated on sp50_ex_fin
  cut           bucket                   n   mean%      t    hit    net%
  z_idio20      -1.25 to -0.5       24,025  -0.049  -1.40  48.6%  -0.089
  z_tot20       -0.5 to 0.5         46,993  -0.070  -2.56  49.3%  -0.110

  -> no cut both clears the round trip and reaches |t| = 2. No entry.
```

A Financials name or a non-member gets no verdict at all, by design — the
report refuses to quote a number from a population the name is not in.

## The z-scores, and what "relative" means

Two measures, both relative to **the name's own recent distribution**, so a 6%
fall in a 60-vol name and a 2% fall in a 15-vol name compare directly:

- `z_idio*` standardises the cumulative **idiosyncratic** return — the part the
  market and the sector do not account for. This is the headline, and the only
  one that isolates something about the company.
- `z_tot*` standardises the **raw** move; the `|z20| > 1` extension cut from
  [`../sweep_events/FADE.md`](../sweep_events/FADE.md).

The denominator is the spread of the name's own `w`-session sums over the prior
252 sessions, **not** `resid_sd * sqrt(w)` — daily residuals are not independent
and the square-root rule understates the spread of the sum it is normalising.
Both use data strictly before the day being scored, so a crash cannot widen its
own denominator; [`test_dislocation.py`](test_dislocation.py) pins that.

## The answer on mean reversion

1.29M symbol-days, 494 names, 2016-01 to 2026-10. Forward return measured as
**excess over the same-day cross-section of the same universe**, winsorised at
the 1st/99th percentile per date, averaged Fama-MacBeth across dates with
Newey-West standard errors at `h-1` lags. Grid in
`data/dislocation/base_rates.parquet`, text in `out/dislocation/base_rates.txt`.

### S&P 500 ex-Financials — nothing reaches significance anywhere

`z_idio20`, h = 5, skip-one entry:

| bucket | n | days | mean % | t | net of 4bp |
|---|---:|---:|---:|---:|---:|
| **< −3** | 6,727 | 1,837 | +0.098 | 0.86 | +0.058 |
| −3 to −2 | 27,233 | 2,434 | −0.006 | −0.10 | −0.046 |
| −2 to −1.25 | 77,220 | 2,443 | +0.040 | 1.29 | −0.000 |
| −1.25 to −0.5 | 192,040 | 2,443 | −0.015 | −0.85 | −0.055 |
| −0.5 to 0.5 | 380,159 | 2,443 | −0.003 | −0.32 | −0.043 |
| 2 to 3 | 25,753 | 2,432 | −0.037 | −0.68 | −0.077 |
| > 3 | 4,584 | 1,624 | −0.224 | −1.81 | −0.264 |

Not one bucket clears |t| = 2, in either direction. Same on `z_tot20`, and the
deep bucket there is −0.028% (t −0.16) rather than the −0.264% (t −2.12) the
broad universe showed. The composition cut — beta-drop versus own-name drop —
runs +0.114, +0.126, +0.034, −0.090 with t between −1.28 and 1.32: **knowing
whether a selloff was beta or company-specific explains the move and does not
forecast it.**

### S&P 50 ex-Financials — the deep buckets run out of data

| `z_idio20`, h = 5 | n | days | mean % | t |
|---|---:|---:|---:|---:|
| **< −3** | **783** | **596** | **−0.088** | **−0.37** |
| −3 to −2 | 3,565 | 1,727 | +0.085 | 0.85 |
| −2 to −1.25 | 10,225 | 2,387 | +0.114 | 1.68 |
| −1.25 to −0.5 | 24,025 | 2,443 | −0.049 | −1.40 |
| > 3 | 599 | 444 | −0.427 | −1.37 |

The deep bucket is 783 name-days over 596 dates across a decade — roughly one
observation every four days, and it is *negative*. Nothing on the down side
reaches |t| = 2 on `z_idio20` or `z_tot20`.

#### The one pattern that is not obviously noise

Nine of the 144 S&P 50 cells cross |t| = 2, against 7.2 expected at 5% — the
overall rate is chance. But the hits are not scattered at random. Five of the
nine sit in the **same `−2 to −1.25` bucket**, always positive, across three
different z measures and three horizons:

| cut | h | mean % | t |
|---|---:|---:|---:|
| `z_idio20` | 1 | +0.040 | 2.03 |
| `z_idio5` | 1 | +0.043 | 2.06 |
| `z_tot20` | 1 | +0.061 | 2.62 |
| `z_idio5` | 5 | +0.170 | 2.81 |
| `z_idio5` | 21 | +0.338 | 2.17 |

Stated fairly: a *moderate* idiosyncratic drop in a mega cap — one to two sigma,
not three — is followed by a small positive excess that shows up consistently
wherever it is measured. It is the only thing in this universe that does.

Three reasons it is still not a trade, in descending order of how much they
matter:

1. **It is non-monotone, which is backwards for the mechanism.** The deeper
   buckets do *less*, not more: `z_idio5 < −3` is +0.096 (t 0.58) and `−3 to −2`
   is +0.134 (t 1.31) against the moderate bucket's +0.170 (t 2.81). A
   dislocation story predicts the opposite ordering. Whatever this is, it is not
   "the drop overshot and snaps back".
2. **The five hits are one test, not five.** `z_idio5`, `z_idio20` and `z_tot20`
   all measure the same drawdown and are strongly correlated, so their agreement
   is close to automatic and adds little independent evidence.
3. **The size is not worth the slot.** +0.170% over five sessions nets +0.130%
   after the round trip, at a 51.4% hit rate. That is a real but very thin edge
   that needs wide diversification to express — and this universe has 50 names,
   of which ~10 are in the bucket on a given day.

It is the one cell worth a pre-registered re-test on a point-in-time constituent
list, and nothing more than that today.

### The single-session cut — see `SINGLE_SESSION.md`

`z_idio1` was missing from the first build and that was a design error: a name
that gaps 3% on its own account in one session reads as ≈0.0 on `z_idio20`,
because a 20-day window averages one day away. The cut is now in the panel, and
it was added after watching one live trade work — so everything derived from it
is post-hoc and is reported separately, with its provenance, in
[`SINGLE_SESSION.md`](SINGLE_SESSION.md).

The short version: **daily is settled no** (the realistic gap-close entry returns
−0.146%, t −2.22; only a skip-a-session entry is positive, and its mean is
insignificant). **Intraday was the one open question and is now closed** — the 2016-2023
in-sample result (+0.117% into the close, t 3.40, 60% hit) failed to replicate on
451 pre-registered out-of-sample sessions of 2025-2026 minute bars
([`OOS_RESULT.md`](OOS_RESULT.md)), where the primary cell is −0.007% (t −0.17)
and the time-of-day mechanism signature is absent.

### Narrowing the universe cost power, not noise

This is the part worth arguing with. The minimum effect each sample can detect
at |t| = 2 is `2 x se`, on the `z_idio20 < −3` bucket at h = 5:

| universe | names/day | days in bucket | se | smallest detectable effect |
|---|---:|---:|---:|---:|
| broad liquid (prior build) | ~1,785 | 2,418 | 0.095 | **0.19%** |
| S&P 500 ex-Financials | 412 | 1,837 | 0.114 | **0.23%** |
| S&P 50 ex-Financials | 50 | 596 | 0.236 | **0.47%** |

The candidate effect sizes in play are 0.00–0.17%. **No universe here can
resolve them, and the S&P 50 is roughly 2.5x further from being able to than the
broad one.** Narrowing to 50 names did not remove noise from an effect — it
removed the ability to measure one. That is worth knowing before concluding
"nothing there" from the S&P 50 table alone: on that sample, nothing *could*
have been there.

The same narrowing also attenuated the one effect the broad universe found
significant — the stretched-**up** short, `z_idio20 > 3` at h = 5:

| universe | mean % | t |
|---|---:|---:|
| broad liquid | −0.334 | **−3.39** |
| broad, largest cap quintile | −0.311 | −2.31 |
| S&P 500 ex-Financials | −0.224 | −1.81 |
| S&P 50 ex-Financials | −0.427 | −1.37 |

The point estimate stays negative throughout while the t decays with the
sample, so the honest reading is that the effect is real-ish and *not*
concentrated in mega caps, rather than that it was spurious. Note the broad
figures include Financials, so the broad-to-S&P-500 step changes two things at
once; reproduce with `python -m research.dislocation.panel --universe broad`
before leaning on them.

### Not bid-ask bounce

The `t0` (buy the formation close) and `t1` (skip a session) columns agree to
within a hundredth of a percent everywhere, so what little there is survives the
skip-1 control that destroyed three quarters of the reversal in
[`../straddle_reversal/`](../straddle_reversal/). The measurement is clean;
there is just very little to measure.

### Consistent with the rest of the repo

[`FADE.md`](../sweep_events/FADE.md) found extension-conditional reversion of
+0.099σ at h = 5 — real in sign, CI spanning zero, ≈ +0.71% on the underlying.
This is a different population and lands in the same place. `fade-settled-no`
already recorded that verdict; this extends it to the index cross-section and
adds that **the deep tail is not merely weak but, where measurable, adversely
signed**.

## Method

Rolling two-factor OLS, window 120 sessions, every window ending the session
*before* the day it attributes:

```
r_stock = alpha + b_market * r_SPY + b_sector * r_ETF + resid
```

reported as `market_part = (b_market + b_sector*gamma) * r_SPY` and
`sector_part = b_sector * (r_ETF - gamma*r_SPY)` — the same arithmetic regrouped
so the market term is the *total* market effect and the sector term is strictly
the sector's excess over it. A consequence worth using: the reported
`beta_market` is then exactly the plain univariate SPY beta, so it serves as a
hedge ratio directly, pinned by a test to 1e-10. Alpha is not counted as
explained; the own-name term is the residual including it. Logs throughout, so
daily terms sum to the window term.

Sector peers are the SPDRs mapped from the SSGA `gics_sector`, which is where
those definitions came from, so the mapping adds no assumption. Bars come from
the on-disk Alpaca cache at `adjustment="all"`, so a build is offline.

## Limits

- **Membership is a 2026 snapshot**, not point-in-time. See above — it biases
  toward reversion, which is why the negative result survives it, but any
  *positive* result on this universe would need a point-in-time constituent
  list before being believed.
- **The S&P 50 is underpowered** for the effect sizes in question, by about
  2.5x versus the broad universe. Its tables are honest about what is there and
  silent about what they cannot see; read them as "not measurable here", not as
  "measured to be zero".
- **Earnings is not a conditioner.** `data/earnings_dates.parquet` spans
  2025-10 to 2026-12 only (`earnings-source-is-robinhood`), so the decade-long
  "was the drop an earnings reprice?" split cannot be run, and SEC filing dates
  land days after the release. The live report flags earnings proximity as a
  *warning* carrying no calibrated number. **This is the largest open hole** —
  a drop on new information and a drop on flow are different objects and the
  panel pools them.
- **Spin-offs are not adjusted.** `adjustment="all"` covers splits and
  dividends, not distributions of a subsidiary. The screen flags any 20-session
  move past 50% as `verify`; no index name currently trips it.
- **Multiplicity is now substantial** — five cuts x four horizons x two
  universes. Any further search needs its own pre-registration
  ([`../sweep_events/ROADMAP.md`](../sweep_events/ROADMAP.md) §3) to mean
  anything.
- **Regime conditioning is untested.** Whether reversion appears only in
  high-VIX weeks is the obvious next cut; `data/regime_panel.parquet` has what
  it needs. On a 50-name universe it will not have the power.
