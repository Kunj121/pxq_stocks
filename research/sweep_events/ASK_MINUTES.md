# Lifted the ask, short-dated: the next sixty minutes on 1-minute bars

*2026-10-09. Code: [`ask_minutes.py`](ask_minutes.py). Report: `out/sweep_events/ask_minutes.txt`.
Per-alert scores: `data/sweep_events/ask_minutes.parquet`.*

**Verdict: in the first five minutes there is nothing — +0.005% at one minute, +0.022% at five,
both well inside a 5bp round trip. Everything the signal has shows up later and only on the
short-dated end: at `dte < 5` the move is +0.056% at five minutes, +0.115% at ten and +0.175% at
thirty, all clear of zero.** That cut is worth about **+12.5bp net, +$13 a trade on $10k over 423
trades**, and it is the first positive thing found in this directory. It is also 28% MU, it halves
between the first and second half of the sample, and it is one cell of roughly sixty tested — so it
is a hypothesis with a number attached, not a result.

---

## 1. Design

**Population.** The live alerter's screen (vendor badge at $1M, |delta| 0.30–0.70, dte ≤ 60, OI ≥ 2,
no funds, no SNDK) cut to `tradeSideCode == ASK`, `dte < 14`, and single-leg only — no
`MULTI_*_COB` or `TIED_*`, because one leg of a spread is not a directional bet and its aggressor
side describes the leg rather than the position. **981 alerts, 85 names, 2024-12-02 to 2026-10-07**:
911 `AUTO`, 37 `AUCT`, 33 `ISO`; 515 BULL and 466 BEAR. 960 scored; 21 drop for want of a minute bar
on the session, nearly all from before the minute cache begins in February 2025.

**Entry is the close of the minute bar *after* the print's own minute.** The alert reaches the phone
a median 34s behind the print, so a fill inside the print's minute is not a trade anyone had.
`--lag 0` prices that impossible version.

**Direction is right × side**, as everywhere here: a bought call is long the stock, a bought put is
short it. §3 below also prices the other reading — long on every ASK print whatever was bought —
and it is negative at every horizon, which is the check that the convention is the right one.

**Bars** are 1-minute raw (`sip_raw`), 85 names, restored from the local archive where it had them
and fetched for the rest. Raw is correct because every horizon is inside one session, so no split
can touch a return. The placebo is the same name at the same minute-of-day on its other sessions.
Inference clusters by ticker-week over a 2,000-draw bootstrap.

## 2. The whole population: nothing in the first ten minutes

Signed by direction, $10k a trade, net of a 5bp round trip:

| hold | n | clusters | mean % | win | net $/trade | total $ | 95% CI |
|---|---|---|---|---|---|---|---|
| 1m | 958 | 444 | +0.005 | 51% | −5 | −4,334 | [−0.008, +0.018] |
| 3m | 955 | 442 | +0.018 | 53% | −3 | −3,072 | [−0.006, +0.043] |
| 5m | 951 | 441 | +0.022 | 52% | −3 | −2,670 | [−0.012, +0.056] |
| 10m | 948 | 439 | +0.037 | 53% | −1 | −1,265 | [−0.021, +0.096] |
| 30m | 905 | 426 | +0.094 | 50% | +4 | +3,958 | [−0.002, +0.205] |
| 60m | 861 | 409 | +0.095 | 52% | +4 | +3,836 | [−0.022, +0.217] |

Against the same-minute-of-day placebo the numbers are unchanged to the third decimal, so this is
not the shape of the trading day. The direction split is flat on both sides (calls +0.016% at 5m,
puts +0.029%), and **"always long on an ASK print" is negative at every horizon** (−0.005% at 5m,
−0.055% at 60m): the aggressor side alone is not the signal, side crossed with right is.

The 1-, 3- and 5-minute holds — the ones this was built to test — are the flattest cells in the
table. A 5bp round trip is 0.05%, and the five-minute move is 0.022%.

## 3. Where the structure is: short-dated

| cut | n | 3m | 5m | 10m | 30m |
|---|---|---|---|---|---|
| **dte < 5** | 443 | +0.034 | **+0.056** * | **+0.115** * | **+0.175** * |
| dte 5–13 | 517 | +0.004 | −0.008 | −0.031 | +0.022 |

(* = 95% CI clear of zero.) The split is clean, monotone in the horizon, and it is the only cut in
the study where the sign is stable across every horizon. By bucket:

| dte | n | 1m | 3m | 5m | 10m | 30m | 60m |
|---|---|---|---|---|---|---|---|
| 0 | 11 | +0.094 | +0.074 | +0.085 | −0.219 | −0.467 | −0.063 |
| 1 | 61 | −0.032 | +0.046 | +0.152 | +0.416 | +0.722 | +0.497 |
| 2–4 | 371 | +0.005 | +0.031 | +0.040 | +0.076 | +0.104 | +0.080 |
| 5–13 | 517 | +0.007 | +0.004 | −0.008 | −0.031 | +0.022 | +0.058 |

0DTE is eleven alerts and should be ignored. The weight is in 2–4 dte, with 1DTE the loudest and
thinnest.

**Other cuts that cleared zero:** before 11:00 ET at 30m (+0.244%, n=347), and MU at 5m, 30m and
60m. Premium ≥ $2M does *not* help (+0.001% at 5m), and after 14:00 ET is negative at every horizon
to 30m.

## 4. Why it is not a result yet

| dte < 5, broken down | n | 5m | 10m | 30m |
|---|---|---|---|---|
| all | 443 | **+0.056** [+0.012, +0.105] | **+0.115** [+0.036, +0.218] | **+0.175** [+0.028, +0.370] |
| ex-MU | 317 | +0.039 [−0.008, +0.086] | **+0.080** [+0.014, +0.149] | +0.061 [−0.054, +0.183] |
| MU only | 126 | +0.100 [−0.010, +0.219] | **+0.204** [+0.001, +0.486] | **+0.461** [+0.054, +1.015] |
| first half | 223 | **+0.098** [+0.022, +0.180] | **+0.187** [+0.053, +0.354] | +0.254 [−0.013, +0.614] |
| second half | 220 | +0.014 [−0.031, +0.061] | +0.043 [−0.031, +0.107] | +0.094 [−0.025, +0.214] |

Three problems, each on its own survivable and together decisive:

1. **One name is a quarter of it.** MU is 28% of the `dte < 5` sample and carries the 30-minute
   number almost entirely (+0.46% on MU, +0.06% on everything else).
2. **It decays within the sample.** The five-minute move is +0.098% in the first half and +0.014% in
   the second — the same shape `UNDERLYING_DRIFT.md` §5 documented as what a null looks like while
   it is being measured.
3. **Sixty cells were tested.** Six horizons across ten cuts; a handful of 95% intervals clearing
   zero is the expected yield from noise.

The economics are thin even taking the number at face value: at 30 minutes the median trade is
+0.030% against a mean of +0.175% and a standard deviation of 1.24%, so a few large winners carry
it, and 5bp of cost eats a third of the mean.

## 5. What would settle it

- **Forward test.** `dte < 5`, ASK, single leg, 30-minute hold is a specific enough rule to paper
  trade from the live feed. It produces roughly 20 signals a month, so a quarter gives ~60 and
  halves the interval.
- **Ex-MU, pre-registered.** If the effect is real and not a MU artefact it should appear on the
  other 49 names at ~+0.06%/30m; that needs about four times the current sample to resolve.
- **The option.** None of this prices the contract that was actually bought, which at `dte < 5` is
  nearly all gamma. A 0.1% underlying move is a different number in a 3-day option than in the
  stock, and that is the version worth pricing next.

## Running it

```bash
source .venv/bin/activate
.claude/skills/archived-minute-bars/restore.sh MU NVDA AMD TSLA     # minute bars, if not restored
python research/sweep_events/ask_minutes.py                          # ~4 min on cached bars
python research/sweep_events/ask_minutes.py --lag 0                  # the unfillable version
python research/sweep_events/ask_minutes.py --side ASK ABOVE_ASK --dte-max 5
```
