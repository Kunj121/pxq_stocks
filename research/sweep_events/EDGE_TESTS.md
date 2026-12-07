# Is the sweep edge real?

*Six tests over the 1,108 simulable triggers in the dashboard trade log, plus a badge split
and a jump test. Reproduce with `node research/sweep_events/edge_tests.js`,
`badge_placebo.js` and `jump_tests.js` (all read `out/dashboard/{trades,bars}.js`).*

**Verdict: not established.** The headline +8.9% mean return per trade survives none of the
three tests that matter — concentration, clustering, and a vol-corrected placebo. The one
variable that shows incremental signal is the vendor `isGoldenSweep` badge, and it is
suggestive rather than proven. **The jump reading is separately rejected** (§4): sweeps
precede smaller moves and falling volatility, and the badge is the worst version of it.
Nothing here justifies live capital; it justifies a forward test with one pre-registered
hypothesis.

---

## 1. The design

The naive question "does +8.9% beat zero?" is the wrong one. Zero is not the alternative —
owning ATM options on these names is. So for every real trigger we buy the **identical
contract shape** (same ticker, same moneyness, same DTE, same direction) on **40 random
dates** at least 5 sessions clear of any trigger, and compare.

Both legs are priced the same way: Black-Scholes in at the vol implied by the signal's real
fill, intrinsic out at expiry. Because `entry_iv` was implied *from* the fill, the signal
leg reproduces the real fill by construction — the script asserts this (median absolute
difference 0.00%).

**Controls are priced two ways, and the difference matters.**

- *naive* — control priced at the signal date's IV
- *vol-adjusted* — that IV scaled by (realized vol on the control's own date ÷ realized vol
  on the signal date), 20-session trailing

The naive version flatters the signal: if sweeps print when vol is elevated, pricing a
random-date entry at that elevated IV makes the control too expensive and its return too
bad. **The vol-adjusted column is the honest one** and it is materially lower every time.

---

## 2. What the tests say

### Test 1 — matched placebo

| | n | mean | median | win |
|---|---|---|---|---|
| signal dates | 1,108 | **+8.9%** | −78.8% | 37% |
| random dates | 35,468 | **−10.0%** | −99.6% | 32% |

| paired difference (signal − its own placebos) | n | diff | t |
|---|---|---|---|
| naive | 989 | +22.1% | 3.89 |
| **vol-regime adjusted** | 832 | **+14.3%** | **2.21** |

Taken alone this looks like an edge. Tests 2 and 5 are why it isn't.

### Test 2 — how many independent bets is this really?

1,108 trades are not 1,108 bets. The same name sweeps repeatedly, often in the same week on
the same expiry.

| clustering | clusters | 95% CI |
|---|---|---|
| naive iid, raw returns | 1,108 trades | [−0.4%, +18.2%] |
| by ticker | 121 | [−12.3%, +34.2%] |
| by week | 51 | [−8.0%, +28.4%] |
| by ticker × week | 576 | [−4.9%, +23.9%] |
| vol-adj paired, by ticker | 52 | [−11.7%, +50.2%] |
| vol-adj paired, by ticker × week | 381 | [−4.9%, +37.3%] |

**Every clustered interval contains zero.** The effective sample is ~50–120 independent
units, not 1,108, and iid standard errors overstate precision by roughly 2–3×.

### Test 3 — is it just market beta?

| | |
|---|---|
| unhedged option P&L (1 contract each) | $471,221 |
| SPY hedge leg (β·Δ-weighted, rebalanced at each close) | −$78,261 |
| **beta-neutral residual** | **$392,959 (83% of gross)** |

This is the one test the strategy passes cleanly. The P&L is not merely long-delta in a
rising market — it is single-name idiosyncratic. Test 5 identifies which name.

### Test 4 — slices it ought to survive

| slice | n | mean | t |
|---|---|---|---|
| BULL | 583 | +29.1% | 3.85 |
| **BEAR** | 525 | **−13.5%** | **−2.56** |

The direction mapping is `(right × aggressor side)` — buy call *or sell put* = bullish. If
that mapping carried information, both sides should work. The bear side is *significantly
negative*. A signal that only works long, in a rising tape, is a regime bet.

No dose-response either: premium quartiles run +11.0%, −1.3%, +1.1%, +24.8%; delta quartiles
+6.8%, +5.6%, +10.0%, +13.3%. Month-to-month swings from −33.7% (2026-02) to +125.0%
(2026-04).

### Test 5 — concentration

| | |
|---|---|
| total | $471,221 across 121 tickers |
| **MU alone** | **$505,211 — more than 100% of the total** |
| top 3 (MU, TSLA, LLY) | 122% of total |
| top 10 | 143% of total |
| excluding top 3, raw mean | **−5.0%** (t = −1.01) |

MU ran from $178 to $1,250 over the log — a real trend, not a split artifact. But 21 of its
trades land in one month on one expiry: **one bet expressed 21 times.**

With the concentration removed, the placebo result collapses:

| vol-adjusted paired difference | n | diff | t |
|---|---|---|---|
| all | 832 | +14.3% | 2.21 |
| **excluding MU** | 724 | **−2.0%** | **−0.35** |
| excluding top 3 | 595 | −1.4% | −0.21 |
| ex-MU, clustered by ticker (51) | | 95% CI **[−13.1%, +15.5%]** | |

### Test 6 — permutation

Shuffling the BULL/BEAR labels 2,000 times, the observed +8.9% sits at the **94.5th
percentile** (one-sided p = 0.055). Marginal, and it is the same bull-side asymmetry showing
up again rather than independent evidence.

---

## 3. The badge split

`sweep_events` computes P&L on the **ISO** population — `fetch_flow.py` pulls with
`tradeTypes=["ISO"]` and `directional.triggers()` never references `isGoldenSweep`. The
vendor badge rides along as a column. Within the 1,108 simulable trades, 300 are badged and
808 are not, and **~73% of reported P&L comes from unbadged trades.**

Running the same placebo on each group (`badge_placebo.js`):

| | badged | unbadged | badge − unbadged |
|---|---|---|---|
| naive | +34.9% (t=2.57) | +16.8% (t=2.33) | +18.1%, CI [−12.0%, +48.2%] |
| **vol-adjusted** | **+27.9%** (t=2.00) | +6.6% (t=0.88) | +21.3%, CI [−9.7%, +52.3%] |
| **vol-adj, ex-MU** | **+20.5%** (t=1.55) | **−10.5%** (t=−1.59) | **+31.0%, t=2.10, CI [+2.0%, +60.0%]** |
| vol-adj, ex-top-3 | +16.6% (t=1.13) | −9.4% (t=−1.23) | +26.0%, CI [−6.5%, +58.5%] |

**The badge is not an MU proxy** — MU is 14% of badged trades and 13% of unbadged, and mean
sweep premium is similar ($2.41M vs $2.16M). This is the only cut in the whole investigation
that survives removing MU: ex-MU, badged holds +20.5% while unbadged goes to −10.5%.

Reasons to still withhold judgement:

- **Clustering eats it.** The badged set is 42 tickers / 132 ticker-weeks. Clustered by
  ticker: [−4.4%, +58.2%]. Ex-MU: [−10.0%, +53.1%]. Both touch zero.
- **Still bull-only.** Badged BULL +47.7% (t=2.51), badged BEAR −7.4% (t=−0.41). The badge's
  advantage over unbadged is largely that its bear side is merely flat rather than
  significantly negative (unbadged BEAR −22.2%, t=−3.05).
- **Multiple comparisons.** The ex-MU difference is one of ~8 cuts run here. One clearing
  p<0.05 is roughly what noise produces.

### The population that has never been tested

This tested **badge ∩ ISO** — badged rows *inside* the ISO log. The droplet's deployed
`--golden badge` screens the vendor badge *regardless of* `tradeType`, and the Golden tab's
1,438 badge prints carry no `tradeType` at all (the column is null in that export). **There
is no P&L anywhere in this repo for badge-without-ISO.** The deployed configuration is
untested, not merely mismatched with the research.

---

## 4. The jump hypothesis

If the thesis is "a golden sweep marks a name about to *jump*", then mean return is the
wrong statistic entirely — a jump strategy is a lottery whose mean lives in the tail, and
the concentration in §2 would be its expected signature rather than a defect. So it has to
be tested on its own terms: tail frequency, not average outcome.

`jump_sweeps.md` §6 already answered this for the trigger set as a whole (12.8% of signal
windows reach +20% within ten sessions vs 12.7% at random, n=305). `jump_tests.js` re-asks
it on ~1,100 trades, with the badge isolated, vol-standardised, and priced.

### A control-design trap worth recording

The natural control — random sessions on the same ticker, kept 5 sessions clear of any
signal — **collapses on exactly the names that matter**. NVDA has 224 sessions, 82 of them
signal sessions, and only **9** that clear a ±5 gap from every signal; MU has 10, TSLA 17.
Drawing 40 "random" windows from 9 candidates resamples the same few quiet periods, and
quiet periods are systematically unlike the rest of the tape. The first run of this test
produced controls that beat signals 36% to 17% — an artifact, not a finding.

The fix is an unconditional control: **every** session on the same ticker, same direction.
Overlap with signal windows is left in deliberately — it biases *against* finding an effect,
which is the conservative direction. Results are reported at gap 0 and gap 5; they agree.
Everything is aggregated per (ticker, direction) and bootstrapped by ticker, since
NVDA/MU/TSLA are a third of the log.

### Results (gap 0; gap 5 agrees)

**Fixed thresholds — no effect, replicating jump_sweeps.md §6 on 3× the sample:**

| reaches | signal | all sessions | diff | clustered CI |
|---|---|---|---|---|
| +10% favourable | 33.8% | 33.2% | +0.5% | [−5.2%, +6.9%] |
| +20% favourable | 15.3% | 15.1% | +0.3% | [−4.1%, +5.5%] |
| +20%, badged only | 13.7% | 14.9% | −1.1% | [−7.3%, +5.9%] |

**Vol-standardised — significantly negative.** Measured in units of each name's own
expected 10-session move, signal windows produce *fewer* large moves:

| reaches | signal | all sessions | diff | t |
|---|---|---|---|---|
| ≥1σ favourable | 16.7% | 22.7% | −6.0% | −2.63 |
| ≥2σ favourable | 3.4% | 7.4% | −4.0% | −3.22 |
| ≥2σ in *either* direction | 7.9% | 14.6% | −6.7% | −3.49 |
| ≥2σ either direction, badged | 6.0% | 15.2% | −9.1% | −3.52 |

The two tables are consistent: sweeps fire when trailing vol is already elevated, so the same
percentage move is fewer sigmas. Absolute magnitude agrees — mean |move| is **+14.9% after a
signal vs +17.1% on a typical session** (t = −3.44), and **+13.4% vs +16.9% for badged**
(t = −4.55).

**Priced — the tradeable version, and the clearest answer:**

| | signal | all sessions | diff | t |
|---|---|---|---|---|
| realised − trailing vol | −23.4% | −10.0% | −13.4% | −3.01 |
| realised − trailing vol, badged | −19.1% | −1.8% | −17.3% | −2.84 |
| ATM straddle, 10 sessions | −4.6% | +14.0% | −18.6% | −2.73 |
| ATM straddle, **badged** | **−21.5%** | +16.1% | **−37.6%** | **−4.51** |

Straddles are priced at each window's own trailing vol, signal and control alike, so no
vendor IV enters the control leg.

### What this says

**The jump hypothesis is rejected, and the badge is the worst version of it.** Sweeps do not
precede larger moves; they precede *smaller* ones and *falling* volatility. They look like
prints near the end of a volatility episode, not before one.

One honest counterweight: realised vol over the window came in at **+0.2% versus the IV
actually paid** (badged +2.4%) — so the options were not systematically overpriced. You are
not being fleeced on vol; there simply is no jump to collect. That also explains how the
directional backtest shows +8.9% while this shows nothing: that return was one name's
*trend* (§2), which is a drift story, not a jump story.

This does not touch the drift reading in `jump_sweeps.md` §7, which is a different claim
measured over days and remains a lean with a CI straddling zero.

---

## 5. What would change the answer

1. **Report equal-weighted by ticker-week cluster, never by trade.** Trade counts flatter
   this dataset ~10×. Make the clustered CI the headline number.
2. **Report with and without the top name as standard.** Any result that depends on one
   ticker is a story about that ticker.
3. **Breadth, not depth.** The binding constraint is ~50 independent names. More prints on
   MU buy nothing.
4. **Pre-register one hypothesis for the forward test:** the badged, vol-adjusted,
   cluster-corrected paired difference, excluding the top name. Stating it in advance is what
   separates a test from another slice.
5. **Run the watcher on `--golden both`, tagging each print,** so the forward log can
   separate ISO-only / badge-only / both. Pinning it to ISO would discard the one variable
   that showed incremental signal.

---

## Appendix — method notes and limitations

- **Controls avoid look-ahead** by construction: random dates need only bars, and settlement
  must fall inside the loaded range. Dates within 5 sessions of any real trigger on that
  ticker are excluded so a "random" window is not a disguised signal window.
- **Control-draw noise is real.** At 20 controls per trigger the vol-adjusted paired
  difference moved several points between seeds; at 40 it is stable to ~1 point. Anything
  quoted here to better than a point is over-precision.
- **The vol adjustment is a proxy.** Scaling implied vol by the ratio of trailing realized
  vols assumes the IV/RV relationship is stable for that name. The proper control is the
  ticker's actual IV on the control date, which needs vendor surface history not held here.
  This is the single biggest methodological weakness, and it cuts *against* the signal —
  the uncorrected number is the flattering one.
- **Marks are the dashboard's marks**: Black-Scholes at frozen entry IV, 15-minute closes,
  settlement at real intrinsic. No slippage, no commission in these tests — costs would
  lower every figure (see `ACCOUNT_SIZING.md`, where they move the affordable subset from
  −5.6% to −11.3%).
- **Held to expiry throughout**, so none of this depends on an exit rule. No exit rule in
  this research survived out-of-sample validation (`stopping.md`).
