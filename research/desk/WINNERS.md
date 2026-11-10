# What separates the signals that worked from the ones that did not?

*2026-10-28. `winners.py` over the whole badge cache — 2,861 buy-side signals with a settled
five-session outcome, 226 names, 2024-12-02 to 2026-10-27. Seventy cells scored.*

**Headline: statistically, nothing. Four of seventy cells cleared zero; chance alone predicts
3.5.** Underneath that null there are three things worth knowing, none of which is a filter.

---

## 0. The scan found what noise produces

| | |
|---|---|
| cells scored | 70 |
| clear of zero (clustered 95%) | **4** |
| expected by chance at 5% | **3.5** |
| clear *and* same sign in both halves | 3 |

Of those three, two — `dte = mid` and `iv = mid` — are **middle terciles with both tails flat**.
A non-monotone cell with no mechanism is the signature of noise, not a finding. Only the third
has a story, and it is in §2.

The baseline the cells are measured against: all 2,861 signals average **−0.067σ**
[−0.169, +0.018] market-adjusted, **49% positive**, raw −0.38%. The population is a coin flip
with a slight negative tilt.

## 1. It is a lottery, and a concentrated one

Five-session move, signed the trade's way:

| p5 | p25 | median | p75 | p95 |
|---|---|---|---|---|
| −17.9% | −5.7% | **−0.2%** | +5.2% | +17.6% |

Top decile **+20.8%**, bottom decile **−23.2%**, and **53% of all the positive P&L comes from the
top 10% of signals**. That decile is concentrated: MU 59, AMD 20, NBIS 17, TSLA 16, LITE 12 — the
same concentration `EDGE_TESTS.md` §2 found when one name carried more than 100% of the book's
P&L. The median signal does nothing; a handful of large moves in a few volatile names carry
everything. That is the real distinction between a winner and a loser here, and it is not a
property you can read at the print.

## 2. The one cell with a mechanism: buying strength after a run

Market-adjusted sigma, direction against the name's 20-session momentum at the prior close:

| | momentum low | mid | high |
|---|---|---|---|
| **BULL** | +0.025 (n=296) | −0.184 (n=504) | **−0.295 (n=676)** |
| **BEAR** | −0.009 (n=658) | +0.221 (n=449) | −0.003 (n=278) |

`direction = BULL` is the one split-half-stable cell in the whole scan (−0.193 [−0.407, −0.038],
H1 −0.25 / H2 −0.14), and this table says why: bullish prints **cluster on names that have already
run** (676 of 1,476 bulls sit in the top momentum tercile against 278 of 1,385 bears), and that is
the worst cell in the table. Within bulls, Spearman(momentum in the trade's direction, outcome)
= **−0.077**.

Same direction as `MA_GRID.md` §4 (a print inside 10 sessions of a fresh aligned cross: −76%),
`FADE.md`, and the −0.115 on technical confirmation in `SCORE_BACKTEST.md`. Four independent
cuts, one story: **the signal fires after the move, not before it.**

But the bear side does **not** mirror it (+0.052 within bears), so this is "a call bought into a
run underperforms", not a general momentum law. Treat it as a veto candidate, not a thesis.

## 3. The option was priced about right — a correction

The tempting number is "only **30%** of signals produced a move bigger than the one the option
priced". That is **not** a finding. Under a correctly priced option the expected share is
**31.7%**, and the expected median ratio is **0.674**, because the median of |Z| is 0.674, not 1.

Measured properly:

| | observed | fair-option benchmark |
|---|---|---|
| median \|5-session move\| / implied move | **0.639** [0.597, 0.692] | 0.674 |
| mean | 0.782 | 0.798 |
| share exceeding the implied move | 29.6% | 31.7% |

So implied vol ran about **5% rich on the median, 2% on the mean — and the clustered interval on
the median reaches 0.692, which contains fair value.** Over a five-session hold on this
population the options were not detectably mispriced. By IV tercile the richness is 8% / −5% /
11% — no pattern, so there is no "buy the cheap-IV ones" dodge either.

Two consequences:

- A ~5% vol richness is **smaller than the 5–10% round-trip spread** (`ACCOUNT_SIZING.md`). The
  spread, not the signal and not the vol, is the dominant cost of trading these.
- This does not contradict the repo's short-vol thesis, which was measured differently — RV/IV
  0.93 held **to expiry** on the swept contracts (`SIGNAL_EXITS.md` §1) and the straddle placebo
  ran over 10 sessions (`EDGE_TESTS.md` §4). It does say the premium is thin at the five-session
  horizon on the badge buy-side population, which is the population the desk shows.

## 4. The answer, in one paragraph

Nothing at the print separates winners from losers. The outcome distribution is a lottery whose
positive half is carried by a few big moves in a few volatile names; the only condition that
consistently makes it worse is buying a call into a name that has already run; and the option
itself is priced close to fair over this horizon, so there is no systematic cheapness to harvest
on either side. What is left to manage is cost and size, which is where `ACCOUNT_SIZING.md`
already pointed.

## Reproduce

```bash
source .venv/bin/activate
python research/desk/winners.py                # the 70-cell scan over the whole cache
python research/desk/winners.py --months 6     # a shorter window
```

Output: `out/desk/winners.parquet` — one row per signal with every feature and the forward move.
