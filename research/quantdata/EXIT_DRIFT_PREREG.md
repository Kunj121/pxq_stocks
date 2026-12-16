# Pre-registration: what does the stock do after a sweep, and what exit follows from it?

**Written:** 2026-12-16, before any data in this plan has been fitted or looked at.
**Status:** plan only. The git commit that adds this file is the timestamp. Any later change
to a decision rule below is logged in §11 as a *deviation*, with the date and the reason.

## 1. Why

The exits in use (target 0.2σ, a band after the window, 15:50 close) and every stop tried so far
were picked by comparing a few levels on 45–54 live lots. With that n the best-looking level is
mostly noise in those particular lots ("ur suggestions are so overfit"). This plan replaces the
grid with one model, fitted on one period and judged once on another.

Decisions it drives:

1. Is any stop or profit target justified at all, and where (D1)?
2. Is there a time after which the trade has no edge (a time exit) (D2)?
3. How should a lot be sized (D3)?

## 2. Model

The underlying follows geometric Brownian motion after the print:

    S_t = S_0 · exp((μ_t − σ²/2) t + σ W_t)

with the drift μ_t allowed to depend on time since the print and on the path so far. The
option is priced by Black-Scholes at the print's implied vol, held fixed (§9 covers the
vega gap). Under the real-world measure an option's expected return is

    E[dV/V] = [ r + Ω (μ_t − r) ] dt,      Ω = Δ S / V   (elasticity)

Theta is inside this already (it pays for gamma); intraday r ≈ 0, so the option's drift is
Ω·μ_t. For any exit rule with stopping time τ (target, stop, band, clock), optional stopping
gives

    E[P&L] = E[ ∫_0^τ Ω_t μ_t V_t dt ] − round-trip spread

The noise term has mean zero under every rule. Consequences, which this plan tests rather
than assumes:

| drift structure | optimal exit |
|---|---|
| μ constant > 0 | hold to the horizon; targets and stops both cost money |
| μ constant ≤ 0 | no trade |
| μ = a(t), path-free | one exit time T*, the same for every lot, where a(t) reaches 0 |
| μ = a(t) + b·z_t, b > 0 (momentum) | a stop: exit below a boundary z*(t) |
| μ = a(t) + b·z_t, b < 0 (reversal) | a profit target: exit above a boundary z*(t) |

The spread is paid once per round trip whatever the exit, so it changes *whether* to trade,
not *which* exit is best.

## 3. Data

**Population.** The badge-flow screen used in `EXECUTION_BACKTEST.md` (premium ≥ $1M, OI ≥ 2,
ASK/ABOVE_ASK, the unit's trade types, AUTO route, printed 09:30–15:30 ET, first print per
contract per session, no index underlyings), restricted to the contracts the trader takes
today: **calls 0–14 dte, puts 0–7 dte**. Prints whose underlying reports earnings between the
print and the next session's open are dropped (the earnings jump is a different process).

**Prices.** SIP 1-minute bars of the underlying (the `archived-minute-bars` cache or
Alpaca), from the print to 15:50 ET. A bar is used only once it has closed: the state at
minute t uses the close of the bar ending at t, never one still forming.

**Scale.** σ₁ₕ = IV · √(60 / (252·390)), the stock's expected one-hour move from the print's
own implied vol: the same unit the trader uses, known at the print, so no look-ahead.

**Split.**

| set | dates | use |
|---|---|---|
| fit | 2026-01-02 → 2026-07-31 | estimate every parameter |
| test | 2026-08-01 → 2026-11-20 | run **once**, after the fit is frozen and committed |
| live | from the deploy of the model's shadow | final check, §8 |

Nothing after 2026-11-20 is in fit or test: that is the live book this plan is meant to judge.

## 4. Variables

For a print with direction d (+1 call, −1 put), at minutes t = 0, 15, 30, … since the print,
up to the last full window before 15:50:

- **state:** z_t = d · ln(S_t / S_0) / σ₁ₕ, the move since the print, signed with the trade,
  in σ₁ₕ units
- **time:** τ_t = t / 60, hours since the print
- **outcome:** y_t = d · ln(S_{t+15} / S_t) / σ₁ₕ, the next 15 minutes, same units

Windows do not overlap, so each print gives a short sequence of independent-by-design steps.

## 5. Primary specification (fixed)

    y_t = α + β·τ_t + b·z_t + ε_t

OLS, standard errors clustered by **session** (prints on one day share the market). Three
parameters; no interactions, no splines, no thresholds in the primary fit.

## 6. Hypotheses and decision rules (fixed)

Three primary tests. A threshold of |t| ≥ 2.5 (≈ Bonferroni over three at 5 %) is used for
every one.

**H1, edge.** Mean signed drift over the first hour, A = α + β·0.5 (the fitted y at τ = 0.5 h),
is > 0. One-sided, t ≥ 2.5.
- *Fails:* the sweep has no measurable directional drift at this horizon. D1–D3 are moot. The
  AUTO sleeve's case rests on nothing but its live record, and that is reported plainly.

**H2, path dependence (D1).** b ≠ 0, two-sided, |t_b| ≥ 2.5.
- *|t_b| < 2.5:* **no price-based stop or target is justified.** The shadow stops are retired as
  candidates. Exits become time-only (H3).
- *b > 0:* a stop. The boundary z*(τ) comes from §7, not from a level search.
- *b < 0:* a profit target, boundary from §7.

**H3, decay (D2).** β < 0 (one-sided, t ≤ −2.5). If so, T* = −α/β (the point where the
fitted drift reaches zero), capped at 15:50. If β is not significant, there is no time exit
inside the day beyond 15:50.

Effects with |b| < 0.02 (a 1σ₁ₕ move changing the next 15 minutes' drift by under
0.02σ₁ₕ), or a T* shift under 15 minutes, are treated as zero even if significant: too
small to act on after spreads.

## 7. From estimates to rules (fixed method)

**Exit (D1, D2).** In σ₁ₕ units the state follows dz = m(z, τ) dτ + dW, with
m(z, τ) = 4·(α + βτ + bz) per hour (four 15-minute windows an hour). The value of holding is
solved by backward induction from the 15:50 boundary on a (z, τ) grid:

    V(z, τ) = max( 0,  E[ V(z + dz, τ + dτ) ] + m(z, τ) dτ )

Exit where V = 0. The stop or target boundary z*(τ) and the time exit both come from this
one recursion. Parameters are the fit's point estimates; the boundaries are reported with the
range they span over the 95 % interval of b.

**Size (D3).** Kelly under GBM: f* = μ / σ² of equity in stock-equivalent exposure, with
μ = σ₁ₕ·m̄ and m̄ the fitted mean drift over the optimal hold. That makes
f* = m̄ / σ₁ₕ, so **dollar exposure is inversely proportional to the lot's σ**, and
contracts = κ · f* · equity / (Δ · S · 100) with κ the Kelly fraction the user chooses
(today ¼). This replaces the $4,000 cost cap, which was picked by hand.

## 8. Evaluation (run once on the test set, then live)

**Primary metric.** Mean signed drift captured per print, in σ₁ₕ units: d · ln(S_exit / S_0)
/ σ₁ₕ, under (i) the rule from §7 and (ii) the rules in use today, mapped to the stock path
by holding the option's σ₁ₕ-based target and band fixed in stock terms. Paired by print,
clustered by session.

**Success:** the §7 rule beats today's rules with paired t ≥ 2 in the test period. **Anything
less: keep today's rules.** No second attempt on the test set.

**Secondary (reported, never decisive).** The same comparison in option dollars: Black-Scholes
at the print's IV, entry at the measured ask and exit at the bid, from the median spread by
spread bucket in `EXECUTION_BACKTEST.md`.

**Live.** The trader logs the §7 rule's decision on every AUTO lot as a shadow, beside the
real exit. Judged after **60 closed lots** with the same metric. Promotion to live trading
needs the test-period pass and a live result with the same sign.

## 9. Robustness (reported, do not change any decision)

- σ from RV20 instead of IV
- 5- and 30-minute windows instead of 15
- calls and puts separately; 0–2 / 3–7 / 8–14 dte; MU against everything else
- σ scaled by the intraday U-shaped volatility curve (open and close are busier)
- first half against second half of the test period
- IV drift after the print, from option snapshots where available: the size of the vega
  term this model leaves out

## 10. Known limits

- **IV held fixed.** If a sweep moves implied vol, option P&L has a vega term the stock path
  cannot see. §9 measures its size; if it is comparable to Ω·μ, a second model is needed.
- **Jumps.** Earnings sessions are removed; other jumps stay in the residual.
- **Same-day dependence.** Clustering by session; prints on the same ticker and day are
  already thinned to the first per contract.
- **Option-to-stock mapping.** The live exits read the option bid, this plan reads the stock.
  Elasticity Ω links them, and §8's secondary metric checks the mapping in dollars.

## 11. Deviations

None yet. Any change after this commit is added here with its date and reason.

## 12. Inputs not yet in hand

- `data/badge_flow/` for the print list (where the November execution backtest ran)
- SIP 1-minute bars for those underlyings, 2026-01 → 2026-11 (`~/pxq_archive` or an Alpaca
  key)
- earnings dates for the same names and period (Robinhood earnings history, or the weekly
  calendar's source)
