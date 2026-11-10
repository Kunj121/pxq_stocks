# 4/4 technicals plus an agreeing Tharp market type

*Run 2026-11-04. `tech_regime_cut.py`; full report `out/desk/tech_regime_cut.txt`, cells
`out/desk/tech_regime_cut.parquet`.*

**Verdict: no. The conjunction does not select better prints, and the bearish half of the
question is not answerable from this feed.** 452 prints clear both filters over two years. Their
5-session move, signed the trade's way, is **−0.093σ [−0.270, +0.081]**, 46% positive, and
**−0.133σ [−0.299, +0.035]** against the same name's own placebo days. Confirmation runs
*monotonically the wrong way*: the placebo excess goes +0.026 → +0.011 → −0.099 → −0.112 as the
checks passed go 1/4 → 4/4. And the whole tilt is five names — drop the top five and the excess is
**+0.053 [−0.129, +0.249]**, i.e. nothing.

This is the fourth independent cut pointing the same way (`MA_GRID.md` §4, `FADE.md`,
`SCORE_BACKTEST.md`, `WINNERS.md` §2): **the confirmation arrives after the move, not before it.**

## What was tested

| | |
|---|---|
| population | buy-side golden-**badge** prints, `build.SCREEN` (≥$1M, 0–60 DTE, delta 0.3–0.7, OI ≥ 2, ex-SNDK), non-ETF, non-index |
| n | **2,947** prints · 224 names · 2024-12-02 → 2026-10-30 |
| filter A | all four of `build.tech_checks` pass in the trade's direction — close vs SMA50, EMA26/SMA100 cross, RSI in band (40–70 bull / 30–60 bear), %B not extended — on the **prior close** |
| filter B | Van Tharp market type (`tharp.classify`) on the **prior close** agrees: `bull` for a BULL print, `bear` for a BEAR print |
| outcome | market-adjusted idiosyncratic return in σ of trailing 20-day vol, signed the trade's way, 1 / 5 / 10 sessions |
| inference | ticker-week clustered bootstrap, 3,000 draws |

**Causality.** A Tharp label and the technicals both come off a session's close, so a print at
10:18 on session *s* reads *s−1*'s. Every row carries the prior close's label; prints with fewer
than 220 prior sessions are dropped.

**The control that matters.** "4/4 in the trade's direction" is close to "the name is already
trending that way", and signing the forward return the trade's way then inherits that drift. Each
cell is therefore reported against a **name-matched placebo** — the same signed forward move
averaged over every session of that name in the window. A cell only means something if it beats
its own placebo.

## The bear side is not testable, and that is structural

SPY sat in Tharp's `bear` band on **7 of 480 sessions** in the flow window (bull 295, sideways
178). So "a BEAR print with the market type agreeing" is **6 prints**. Using each *name's own*
market type instead of SPY's lifts it to 27. Either way there is nothing to measure, and it is a
property of the tape, not a result — `sweep_events/REGIME_CUT.md` hit the same wall (8 bear sessions of 460).

**Everything below is therefore a statement about the bullish half of the ask.** The headline cell
is 446 BULL / 6 BEAR.

## The cells

5-session forward move, signed the trade's way. `excess` = the cell minus its name-matched placebo.

| cell | n | names | σ 5d | raw 5d | hit | excess σ |
|---|---|---|---|---|---|---|
| all buy-side prints | 2947 | 224 | −0.068 [−0.167, +0.016] | −0.42% | 49% | −0.045 [−0.120, +0.028] |
| 4/4 technicals | 755 | 107 | −0.078 [−0.211, +0.055] | −0.07% | 47% | −0.112 [−0.246, +0.017] |
| market type agrees (SPY) | 1118 | 147 | **−0.262 [−0.535, −0.069]** | −0.93% | 46% | **−0.243 [−0.429, −0.094]** |
| **4/4 AND agrees (SPY)** | **452** | **76** | **−0.093 [−0.270, +0.081]** | **+0.36%** | **46%** | **−0.133 [−0.299, +0.035]** |
| 4/4, type sideways | 227 | 58 | −0.065 [−0.290, +0.147] | −0.30% | 48% | −0.108 [−0.337, +0.106] |
| 4/4, type against | 76 | 34 | −0.025 [−0.470, +0.384] | −1.97% | 50% | +0.000 [−0.398, +0.369] |
| not 4/4, type agrees | 666 | 122 | **−0.377 [−0.804, −0.098]** | −1.81% | 46% | **−0.318 [−0.609, −0.111]** |
| 4/4 AND agrees (own name) | 465 | 80 | −0.085 [−0.264, +0.081] | +0.24% | 46% | −0.163 [−0.338, +0.004] |

The headline cell's interval spans zero on every measure. The raw mean is **+0.36% [−0.88%,
+1.78%]** while the **median is −0.72%** — a right tail, not a centre, with mean favourable
excursion +9.95% against adverse −9.64% over ten sessions.

Two cells do clear zero, both **negative**, and they are the same cell twice: "type agrees"
(1,118 prints) and its non-4/4 subset (666). Across ~25 cells reported here, 1.25 are expected to
clear at 5% by chance, and these two overlap by construction — so this is one borderline negative
effect, which is the extension story again, not two findings.

## Monotonicity, the clearest result in the table

| checks passed | n | names | σ 5d | excess σ | hit |
|---|---|---|---|---|---|
| 1/4 | 687 | 105 | −0.034 [−0.227, +0.164] | **+0.026** [−0.142, +0.194] | 48% |
| 2/4 | 749 | 128 | −0.083 [−0.482, +0.191] | **+0.011** [−0.257, +0.226] | 51% |
| 3/4 | 756 | 120 | −0.074 [−0.180, +0.033] | **−0.099** [−0.203, +0.006] | 49% |
| 4/4 | 755 | 107 | −0.078 [−0.211, +0.055] | **−0.112** [−0.246, +0.017] | 47% |

Every individual interval spans zero, so no single row is a finding. The *ordering* is the point:
more technical agreement, worse relative outcome, with no reversal. That is what three other
files in this repo already found by other routes.

## Robustness, and why this is a null rather than a negative edge

| headline cell | n | σ 5d | excess σ |
|---|---|---|---|
| all | 452 | −0.093 [−0.270, +0.081] | −0.133 [−0.299, +0.035] |
| ex-MU | 373 | −0.110 [−0.294, +0.091] | −0.090 [−0.267, +0.103] |
| **ex top-5 names** | 229 | **−0.008 [−0.207, +0.202]** | **+0.053 [−0.129, +0.249]** |

The cell is **49% five names** (MU 79, NVDA 47, AMD 38, TSLA 37, TSM 22). Remove them and the
effect is exactly zero. So the honest reading is *null*, not "fade it" — the negative tilt is a
handful of mega-cap tech names inside their own drawdowns, the same concentration
`EDGE_TESTS.md` and `WINNERS.md` already pinned.

Halves: −0.153 [−0.607, +0.269] before 2025-12-08, −0.074 [−0.256, +0.110] after. Horizons:
−0.032σ at 1 session, −0.093σ at 5, −0.079σ at 10; the placebo excess worsens with horizon
(−0.038 → −0.133 → −0.152 [−0.298, +0.005]).

## By market type, for the record

| type | sessions (SPY) | prints | σ 5d | hit | n 4/4 |
|---|---|---|---|---|---|
| bull quiet | 248 | 1318 | −0.171 [−0.411, −0.007] | 47% | 317 |
| bull volatile | 47 | 797 | +0.014 [−0.092, +0.130] | 53% | 205 |
| sideways quiet | 98 | 420 | −0.028 [−0.220, +0.165] | 46% | 125 |
| sideways volatile | 80 | 373 | +0.043 [−0.157, +0.238] | 48% | 102 |
| bear volatile | 4 | 21 | +0.403 [−0.012, +0.819] | 62% | 4 |
| bear quiet | 3 | 18 | +0.165 [−0.548, +0.617] | 56% | 2 |

The bear cells are positive at the edge of significance on **7 calendar sessions**. `tharp_regime/THARP.md`
says the bear band is exactly where a short sample is least trustworthy, and `REGIME_CUT.md`
found the same positive-but-unreadable bear cells. Not a lead.

## What this means for money

The filter has to clear a long ATM option's costs, not zero. The selected prints deliver a signed
5-session move of −0.09σ with a −0.72% median, while `WINNERS.md` §3 shows the options on this
population were priced about right (median |move|/implied 0.639 against a fair-value benchmark of
0.674) and `ACCOUNT_SIZING.md` puts the round trip at 5–10% of premium. A null directional move
minus premium decay minus the spread is a loss. **There is no version of this filter worth
trading**, and the one thing it does reliably is cut the sample by 85% (2,947 → 452).

Untested and still open: the conjunction against the **vol** side rather than the direction side.
`REGIME_CUT.md` §C found the one regime-conditional effect in this repo there — realised vol runs
twice as far below implied in a sideways tape (−0.127 vs −0.052, clustered t −3.6). Whether 4/4
technicals sharpen *that* is a different question from the one asked here, and it points at
selling premium, not buying direction.
