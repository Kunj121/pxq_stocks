# Does the strike-level gamma map say how far a sweep moves, or where it stops?

*Two pre-registered tests over the 1,054 simulable triggers that have a cached strike
profile, a trailing sigma and ADV, and five sessions of bars after the print, plus
exploratory cuts. Reproduce with `python research/sweep_events/gamma_liquidity.py` — no
Quant Data calls, it reads the per-strike snapshots `gamma_regime.py` cached at the trigger
minute. Full output: `out/sweep_events/gamma_liquidity.txt`. Run 2026-10-02.*

**Verdict: rejected, both claims.** GAMMA_REGIME.md tested net gamma as a *gate* on the
contract's return against its placebos. This asks the liquidity question instead — read the
strike profile as a map of where dealer hedging will damp or stop the underlying — and
scores it on the underlying's own path from 15-minute bars. The heaviest strike ahead
neither caps the move nor gets touched less than a light one. Heavy local gamma does predict
falling realised vol, strongly, but entirely because dollar gamma is open interest divided by
implied vol: the ATM entry IV over trailing realised vol carries the whole effect and gamma
adds nothing once it is held. The "will it move" question is answered by `iv_ratio`, a
number already on the trade log at entry, not by the exposure map.

---

## 1. The design

**Features**, per trigger, from the per-strike snapshot at the trigger minute. Distances are
in trailing daily sigma (20 sessions, close to close). Each strike's gross exposure
(|call| + |put|, $ of delta per 1% move) times sigma over dollar ADV is the share of a day's
volume dealers would trade on a one-sigma day at that strike — the per-strike version of
`gamma_regime.py`'s normaliser.

- *local gross* — the sum within ±2σ of spot (median 18 strikes).
- *wall* — the heaviest strike 0–4σ ahead in the trade direction: its distance, strength,
  share of the band's gross, and its net sign under the vendor and flow conventions. Found
  for every trigger; median 0.68σ away, holding a median 31% of the band's gross.
- *flip* — carried over from the regime file.

**Outcomes** from the 15-minute bars over the rest of the trigger day (h=0), the next
session (h=1) and five sessions (h=5), in units of the trailing sigma: favourable and adverse
excursion, terminal move, *still* (|terminal| < 0.5 σ_h), and the realised-vol ratio
`lrv_h = log(forward RV / trailing 20-session RV)`, both legs from 15-minute closes with the
overnight gap, so the estimator is the same on both sides.

**Pre-registered, two:** (1) PIN — the top tercile of local gross has the lower `lrv5`;
(2) WALL — among walls 0.5–4σ ahead, the strong tercile has the lower five-session
favourable excursion as a fraction of the wall distance. Both clustered by ticker, both
repeated ex-MU, ex-top-3, first trigger per ticker-session, and ex-Friday.

Baseline across the 1,054: `lrv5` mean −0.071 (vol fell after the print, as the jump test
found), five-session favourable excursion 1.43σ, 44% still.

## 2. Claim 1 — PIN: heavy local gamma damps realised vol

| local gross tercile | n | names | MU share | lrv5 mean | median |
|---|---|---|---|---|---|
| light | 353 | 84 | 10% | −0.01 | +0.02 |
| middle | 349 | 64 | 14% | −0.04 | −0.04 |
| heavy | 352 | 58 | 7% | **−0.17** | −0.15 |

| light − heavy | estimate | 95% CI |
|---|---|---|
| unclustered | +0.16 (t 6.58) | |
| clustered by ticker | | [+0.10, +0.22] |
| ex-MU, by ticker | +0.15 | [+0.09, +0.22] |
| ex-top-3, by ticker | +0.18 | [+0.11, +0.26] |
| first per ticker-session | +0.19 | [+0.14, +0.25] |
| ex-Friday | +0.18 | [+0.11, +0.25] |
| one session (lrv1) | +0.14 (t 4.6) | [+0.07, +0.23] |

Passes as stated, in every cut. Two confounds sit in the construction.

**Trailing sigma is inside the normaliser.** Sigma alone splits `lrv5` by +0.16 (t 6.7),
identical to the claim. The vol-free key (sum of gross over ADV, no sigma) splits it by +0.02
(t 0.7). That alone would be the end of it, except that holding sigma does *not* remove the
gamma term: in a ticker-clustered regression log local gross keeps −0.13 [t −4.7] with log
sigma held, and −0.10 [t −3.6] with the vol regime (σ20/σ120), ADV and trigger hour added;
within sigma terciles the split is +0.00 / +0.29 / +0.23. Holding trailing vol fixed, more
gamma per dollar of ADV still predicted a bigger fall in realised vol.

**But dollar gamma is open interest over implied vol.** ATM gamma scales as 1/(S·IV·√T), so a
heavy profile at a given open interest is a low-IV profile, and IV below trailing RV is the
option market's own forecast that vol falls. With `iv_ratio` = log(ATM entry IV / annualised
trailing sigma), corr(log local gross, iv_ratio) = −0.50.

| lrv5 on | log local gross [clustered t] | iv_ratio [clustered t] |
|---|---|---|
| iv_ratio alone, light − heavy terciles | | −0.33, CI [−0.40, −0.27] |
| gross + iv_ratio | +0.00 [−0.1] | +0.68 [+12.4] |
| + log sigma | +0.01 [+0.6] | +0.75 [+11.1] |
| + vol regime, ADV, hour | +0.01 [+0.5] | +0.71 [+10.4] |
| lrv1, full controls | −0.01 [−0.5] | +0.64 [+6.9] |

Double sort within `iv_ratio` terciles: +0.10 (t 2.3) / +0.01 / +0.00. On the buy-side
subset that is the standing entry rule (ASK/ABOVE_ASK, n 419) gross is +0.04 [1.5] beside
iv_ratio +0.85 [10.4]; on the badged buy-side (n 106) gross is −0.00 [−0.1].

The predictive content is real, and it is IV's. Dealer gamma adds nothing beyond the IV
forecast. The pinning signature §3 of GAMMA_REGIME saw at one-and-a-half sigma on contract
returns is this same channel.

## 3. Claim 2 — WALL: the heaviest strike ahead caps the excursion

| wall strength tercile | n | names | MU share | median distance | excursion ÷ distance, mean | median |
|---|---|---|---|---|---|---|
| weak | 209 | 51 | 23% | 1.40σ | 1.93 | 1.08 |
| middle | 208 | 55 | 4% | 1.11σ | 1.75 | 1.09 |
| strong | 209 | 55 | 1% | 1.06σ | 1.75 | 1.19 |

| weak − strong | estimate | 95% CI |
|---|---|---|
| unclustered | +0.18 (t 0.85) | |
| clustered by ticker | | [−0.39, +0.63] |
| ex-MU | +0.02 | [−0.49, +0.56] |
| ex-top-3 | −0.01 | [−0.66, +0.65] |
| first per ticker-session | +0.35 (t 1.6) | [−0.17, +0.81] |
| strength = share of band gross | **−0.28** (t −1.5) | [−0.94, +0.21] |

Nothing, and the alternative strength measure has the wrong sign. At one session the strong
tercile has the *higher* ratio (−0.25, t −2.5, CI [−0.47, −0.05]): strong walls sit nearer
(1.06σ against 1.40σ) and the ratio is mechanically larger for a near wall. Raw excursion
shows no wall-specific effect either (+0.36σ, CI [−0.07, +0.70], and that is the vol channel
of §2 again).

**Touch rates with the distance matched** — walls within 1.5σ, median 0.86–0.89σ in every
tercile:

| | weak | middle | strong |
|---|---|---|---|
| touched within one session | 42% | 40% | 43% |
| touched within five | 71% | 62% | 69% |
| closed through within five | 69% | 58% | 55% |

The move reaches the heaviest strike as often as a light one.

**Where the extreme lands.** The five-session extreme's nearest strike is a local peak of
gross 45.2% of the time, against 43.7% of band strikes being peaks (lift 1.03×). It is the
wall itself 10.9% of the time against a naive 7.3% — a baseline biased toward the wall, since
walls sit near spot and small moves end near spot. Nothing stops at the wall.

## 4. Exploratory

- **Wall sign.** Under the vendor sign, short-gamma walls get crossed more (touched 65% vs
  53%, closed through 59% vs 47%). Under the flow sign, 57% vs 57% and 50% vs 50%. The
  convention moves the answer, as in GAMMA_REGIME §2.
- **Flip.** Spot below the flip — the side where hedging should amplify — is *more* still,
  not less: 50% vs 42% (vendor), 55% vs 42% (flow), in both directions; |term5| 1.54σ against
  1.71σ. Opposite sign to the story. Not robust-tested.
- **Pin rate ("why it won't move").** still5 heavy − light on local gross is +11 points
  (t 3.0), but +3 (t 0.7) on the vol-free key, +6 (t 1.6) on sigma alone, and +0.05 [t 1.1]
  in the clustered regression. It is sigma, not gamma. Local concentration (the top strike's
  share) gives −4 points (t −1.1).
- **Direction baseline on the path.** BULL favourable excursion 1.72σ, BEAR 1.96σ; terminal
  −0.01σ against +0.13σ. The sign-free outcomes do not inherit the rising-tape problem that
  dominates the contract-return tests.

## 5. What "how will it move" actually looks like

The one number that predicts the path is on the trade log already. Sweeps print with ATM IV a
median 2% above trailing realised vol. By `iv_ratio` tercile:

| iv_ratio tercile | lrv5 | RV5 vs entry IV (log) | RV5 beat IV | raw contract return |
|---|---|---|---|---|
| low (IV below trailing RV) | **−0.25** | −0.08 | 34% | +13.6% |
| middle | −0.04 | −0.07 | 38% | +10.1% |
| high (IV above) | **+0.08** | −0.07 | 38% | +7.2% |

Realised vol over the five sessions after a print ran below the IV paid on 64% of triggers
(mean log −0.074), and about a fifth below it the day after. `iv_ratio` says whether vol will
fall relative to its recent past; it does not find triggers where realised beats implied,
because no tercile does on average. The contract-return column is the raw mean, which
EDGE_TESTS already showed does not survive clustering.

## 6. What to carry forward

- The strike-level gamma map is **not** a liquidity model for sweep entries. Neither the
  wall, the flip nor local concentration says where the underlying stops. Do not build a
  "gamma wall" into the exit or the target.
- Any "heavy gamma damps" result on this feed is the IV channel until it survives `iv_ratio`
  as a control. Report gamma with IV held, or not at all.
- `iv_ratio` at entry is the will-it-move variable (clustered t ≈ 11 on the forward over
  trailing RV ratio). It belongs on the forward-test log beside the badge as a descriptor of
  the path, not as a gate — it does not separate triggers where realised beats implied.
- `data/sweep_gamma_liquidity.parquet` keeps the per-trigger features and path outcomes
  (excursions, RV ratios, wall touch flags, `iv_ratio`) for the forward test.
