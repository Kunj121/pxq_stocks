# Deep Learning for Options Trading: An End-To-End Approach — summary and critical read

> **Paper:** Wee Ling Tan, Stephen Roberts, Stefan Zohren (Oxford-Man Institute, University of
> Oxford). *Deep Learning for Options Trading: An End-To-End Approach.* arXiv:2407.21791v1,
> 31 Jul 2024. Local copy: [`deep_learning.pdf`](deep_learning.pdf). Summarised 2026-10-05.
>
> **Lineage:** the options analogue of Lim, Zohren & Roberts (2019), *Enhancing Time-Series
> Momentum Strategies Using Deep Neural Networks* — same Sharpe-ratio loss, same volatility
> targeting, same normalised-return and MACD feature set, applied to one-month ATM straddles
> on S&P 100 names instead of futures. Benchmarks come from Heston et al. (2023), *Option
> Momentum*.

---

## In one paragraph

The paper trains small neural networks to output a position in [−1, 1] for each of roughly
90 S&P 100 one-month ATM delta-neutral straddles, rebalanced daily, by maximising the Sharpe
ratio of the resulting vol-scaled returns directly. There is no return forecast, no pricing
model, and no implied vol or Greeks in the inputs. Backtested out of sample 2015–2023 on
OptionMetrics end-of-day midpoints, an LSTM and a one-layer Linear model both reach a Sharpe
near 1.3, against 0.70 for a long-only straddle book and 0.76 for the best rules-based
benchmark (20-day mean reversion). The result that matters: **every mean-reversion rule is
profitable and every momentum rule is not** — straddle returns reverse at short horizons —
and a tanh of a linear combination of 15 features captures nearly all of the gain. The result
that should stop you: costs are modelled at 0–50 bps of premium notional with midpoint fills.
At 50 bps the unregularised LSTM (Sharpe 0.39) is already below long-only (0.58), and 50 bps
is roughly the *floor* for real single-name straddle spreads.

---

## 1 — The instrument

One static delta-neutral straddle per stock per month. Formation and holding, as a timeline:

```
t = 0   third Friday (expiry of the outgoing contract)
        for each S&P 100 stock: pick the call + put with the same strike, expiring next
        month, with moneyness closest to 1.0 inside [0.95, 1.05]
        (call moneyness = S/K, put moneyness = K/S). Must pass filters 1–6 below.
        weights  w_call = −Δ_put(0),  w_put = Δ_call(0),  normalised to sum to 1 (≈ 50/50)
        price    p_t = w_call · mid_call(t) + w_put · mid_put(t)

t = 1…T every trading day until expiry
        r_{t,t+1} = (p_{t+1} − p_t) / p_t              daily straddle return, midpoints
        X_t ∈ [−1, 1]                                   signal, from a rule or a model
        position = X_t · σ_tgt / σ_t                    σ_tgt = 15% annualised
                                                        σ_t  = 20-day EWM std of daily straddle
                                                               returns (annualised, implicitly)
t = T   expiry. Roll into the newly formed straddle. Early exercise and assignment are
        ignored throughout (the authors say so explicitly).
```

The straddle is hedged **once**, at formation. The authors cite Tian & Wu (2023) that a single
initial hedge removes about 70% of the directional risk. The other 30% — and more as spot
drifts from the strike over the month — stays in the return series the models are trained on.
Initial deltas come from OptionMetrics, cross-checked with a Cox-Ross-Rubinstein binomial
tree; that is the only place a pricing model enters.

### Data filters (Section 3)

1. Standard monthly contracts only — third-Friday expiry, no special settlements from
   corporate actions.
2. Drop any option with a price observation that breaches American-style bounds.
3. Drop zero bids.
4. Drop ask ≤ bid.
5. Positive open interest on the formation day.
6. **No missing observations between formation and expiry.** This is a look-ahead filter:
   on the formation day you cannot know whether the contract will print every day for the
   next month. It is standard in the literature (Heston et al. use it) and it tilts the
   universe toward the most liquid names. Direction of bias: flatters liquidity, probably
   flatters returns slightly.

### Dataset

| | |
|---|---|
| Source | OptionMetrics Ivy DB (EOD bid, ask, IV, Greeks); CRSP for the underlying, splits |
| Universe | S&P 100 constituents |
| Sample | 2010–2023 (includes the COVID selloff) |
| Contracts | 29,984 individual option legs ≈ 15k straddles ≈ 89 names per month after filters |
| Daily obs | 603,068 (≈ 20 per leg, i.e. one month each) |
| Straddle hold-to-expiry return | mean +1.41% / month, SD 90.85% / month, **median −15.61%** |

The last row is the whole character of the asset: a long ATM straddle loses most months and
is carried by a fat right tail.

---

## 2 — The strategy framework (Eq. 1)

Every strategy in the paper, rule or model, is the same portfolio with a different signal:

$$
r^{\text{STRAT}}_{t,t+1} \;=\; \frac{1}{N_t}\sum_{i=1}^{N_t}
\underbrace{X^{(i)}_t\,\frac{\sigma_{\text{tgt}}}{\sigma^{(i)}_t}\, r^{(i)}_{t,t+1}}_{R_i(t)}
$$

- Equal weight across the \(N_t\) live straddles.
- Per-straddle vol targeting at 15% annualised. Justified by a Levene test rejecting equal
  variances across names at 1%.
- A second, portfolio-level rescale to 15% is applied in Table 2 for comparability.

Because \(\sigma_t\) for a straddle runs in the hundreds of percent annualised, the per-name
position is a small fraction of notional, and with mixed-sign signals the raw model portfolios
realise only ~2% vol (Table 1). Table 2 therefore runs them at roughly 8× the raw signal.
Sharpe is unaffected by that leverage; drawdown in dollar terms is not.

---

## 3 — Rules-based benchmarks (Section 4)

| Strategy | Signal \(X_t\) | Holding |
|---|---|---|
| Long Only | +1 for every straddle | daily rebalance of size only |
| TSMOM / TSMR | ± sgn of the straddle's own 20-day return | daily |
| MACD / MACDMR | Baz et al. (2015) vol-normalised MACD, averaged over (S, L) ∈ {(2,8), (4,16), (8,32)}, response \(\phi(y) = y\,e^{-y^2/4}/0.89\); MR flips the sign | daily |
| TSHestonMOM / TSHestonMR | ± sgn of the **average monthly return of the stock's previous straddles** over n ∈ {1, 3, 6, 12} months; set at formation | held to expiry |
| CSHestonMOM / CSHestonMR | same score, ranked cross-sectionally; +1 top decile, −1 bottom decile, 0 otherwise | held to expiry |

MACD details: \(m(i,t,j)\) is an EWMA of the straddle mid with half-life
\(\log 0.5 / \log(1 - 1/j)\); MACD = \(m(S) - m(L)\); normalised first by the 5-day std of
price, then by the 20-day std of that series. Both windows are shortened from the 63/252 in
Baz et al. because the instrument lives one month.

The Heston signals are **cross-serial**: last month's straddle on AAPL predicts this month's
*different* straddle on AAPL. TSMOM and TSMR are serial on the same contract. The paper
reports only the best lookback per Heston strategy, chosen ex post — a small tilt in the
benchmarks' favour.

---

## 4 — The end-to-end models (Section 5)

### 4.1 Features, \(d = 15\)

| Group | Features | Count |
|---|---|---|
| I. Normalised returns | \(r_{t-k,t} / (\sigma_t\sqrt{k})\), k ∈ {1, 5, 10, 15, 20} | 5 |
| II. MACD | \(Y_t(S_k, L_k)\) from Eq. 3, the three (S, L) pairs above | 3 |
| III. Option momentum | Heston average straddle returns, n ∈ {1, 3, 6, 12} months | 4 |
| IV. Core contract state | log-moneyness of the call, log-moneyness of the put, DTE in years | 3 |

Deliberately **excluded**: implied vol, any Greek, underlying stock returns or
characteristics. The stated reason is to avoid assuming a pricing model. In practice it means
the models see only the straddle's own price path plus where it sits in its lifecycle.
Group IV is what lets a model learn to size down in the last week, when daily returns of
±50% are routine.

### 4.2 Architectures

| Model | Form | Lookback |
|---|---|---|
| Linear | \(X_t = \tanh(W^\top u + b)\); **L1 penalty, this model only** | τ = 5 days of features concatenated (75 inputs) |
| MLP | one tanh hidden layer, then tanh output | τ = 5 |
| CNN | 1-D causal conv → tanh → conv → average pool → MLP | not stated |
| LSTM | single layer, trajectories of τ = 20 days during backprop | τ = 20 |

### 4.3 Loss

Negative annualised Sharpe of the **pooled** position returns \(R_i(t)\) over all
straddle-day pairs \(\Omega\):

$$
\mathcal{L}(\theta) = -\,\frac{\sqrt{252}\;\overline{R}}{\sqrt{\overline{R^2} - \overline{R}^{\,2}}},
\qquad \overline{\,\cdot\,} = \frac{1}{|\Omega|}\sum_\Omega
$$

Note this is the Sharpe of the stack of individual positions, not of the equal-weighted
portfolio that is evaluated. The loss ignores cross-sectional correlation entirely. It works
because straddle returns on different names are only weakly correlated outside vol shocks —
which is also exactly when the mismatch bites (see Figure 1 around March 2020).

There are no labels. The network never sees "the right position"; it sees only whether its
output, multiplied by next-day return, improved a Sharpe.

### 4.4 Training and backtest protocol

- **Expanding window, 5-year blocks.** Train on 2010–2014, test 2015–2019; retrain on
  2010–2019, test 2020–2023. That is the entire out-of-sample record: **9 years, two model
  fits per architecture.** Weights and hyperparameters are frozen within each block.
- Within each in-sample window, the first 90% trains and the last 10% validates.
- Adam, minibatch SGD, early stopping on validation loss with patience 25.
- 100 iterations of random search over the grid below, per model per block.
- Multiple seeds, "aggregated" — the paper does not say whether that is an ensemble of
  signals or an average of metrics.
- Hardware: AMD EPYC 7713 + several NVIDIA L40s. The models are tiny; the compute is for the
  search.

| Hyperparameter | Grid |
|---|---|
| Minibatch | 32, 64, 128, 256 |
| Dropout | 0.1 … 0.5 |
| Hidden size | 5, 10, 20, 40, 80, 160 |
| Learning rate | 1e−5 … 1 (powers of 10) |
| Max gradient norm | 1e−4 … 10 (powers of 10) |

---

## 5 — Results, transcribed

All metrics annualised, out of sample, 2015–2023, no transaction costs unless stated.
Asterisks mark the paper's column-best.

### Table 1 — raw signal outputs

| | E[R] | Vol | Downside dev | MDD | Sharpe | Sortino | Calmar | Hit rate | Avg P / Avg L |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Long Only | 0.055 | 0.103 | 0.058 | 0.188 | 0.534 | 0.940 | 0.291 | 0.451 | 1.341 |
| TSMOM | −0.076 | 0.091 | 0.077 | 0.504 | −0.827 | −0.982 | −0.150 | 0.553 | 0.693 |
| TSMR | 0.057* | 0.088 | 0.049 | 0.168 | 0.646 | 1.160 | 0.340 | 0.445 | 1.406* |
| MACD | −0.038 | 0.056 | 0.047 | 0.308 | −0.671 | −0.800 | −0.123 | 0.559 | 0.697 |
| MACDMR | 0.029 | 0.054 | 0.030 | 0.106 | 0.529 | 0.945 | 0.271 | 0.443 | 1.388 |
| TSHestonMOM | 0.002 | 0.053 | 0.035 | 0.150 | 0.043 | 0.065 | 0.015 | 0.495 | 1.027 |
| TSHestonMR | 0.023 | 0.048 | 0.031 | 0.085 | 0.476 | 0.741 | 0.266 | 0.484 | 1.163 |
| CSHestonMOM | −0.000 | 0.015 | 0.010 | 0.031 | −0.005 | −0.007 | −0.002 | 0.507 | 0.973 |
| CSHestonMR | 0.009 | 0.015* | 0.010* | 0.028* | 0.565 | 0.862 | 0.301 | 0.500 | 1.109 |
| **Linear** | 0.021 | 0.018 | 0.014 | 0.036 | 1.258 | 1.672 | 0.754 | 0.561 | 1.073 |
| **MLP** | 0.016 | 0.017 | 0.013 | 0.034 | 0.954 | 1.262 | 0.504 | 0.580* | 0.939 |
| **CNN** | 0.009 | 0.016 | 0.012 | 0.035 | 0.534 | 0.717 | 0.240 | 0.507 | 1.199 |
| **LSTM** | 0.026 | 0.019 | 0.014 | 0.031 | 1.399* | 1.917* | 0.850* | 0.557 | 1.231 |

### Table 2 — rescaled to 15% portfolio vol (unprofitable benchmarks dropped)

| | E[R] | Vol | Downside dev | MDD | Sharpe | Sortino | Calmar | Hit rate | Avg P / Avg L |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Long Only | 0.112 | 0.160 | 0.088 | 0.292 | 0.697 | 1.275 | 0.383 | 0.451 | 1.384 |
| TSMR | 0.123 | 0.161 | 0.087* | 0.254 | 0.762 | 1.414 | 0.484 | 0.445 | 1.441* |
| MACDMR | 0.106 | 0.162 | 0.088 | 0.264 | 0.655 | 1.207 | 0.402 | 0.443 | 1.424 |
| TSHestonMR | 0.098 | 0.157* | 0.100 | 0.191* | 0.626 | 0.984 | 0.514 | 0.484 | 1.193 |
| CSHestonMR | 0.091 | 0.159 | 0.104 | 0.318 | 0.573 | 0.878 | 0.286 | 0.500 | 1.112 |
| **Linear** | 0.245 | 0.190 | 0.146 | 0.276 | 1.290 | 1.690 | 0.917 | 0.561 | 1.094 |
| **MLP** | 0.167 | 0.186 | 0.141 | 0.344 | 0.895 | 1.199 | 0.523 | 0.580* | 0.929 |
| **CNN** | 0.119 | 0.217 | 0.163 | 0.435 | 0.551 | 0.736 | 0.284 | 0.507 | 1.216 |
| **LSTM** | 0.266* | 0.200 | 0.144 | 0.274 | 1.329* | 1.862* | 0.974* | 0.557 | 1.212 |

Note the Vol column: the benchmarks land on target (15.7–16.2%) but the models realise
18.6–21.7%. The ex-ante scaler undershoots for the learned signals by 25–45%, so the model
drawdowns are being quoted at ~20% realised vol, not 15%.

### Table 3 — Sharpe vs transaction cost c (bps of premium notional traded), rescaled

| c (bps) | 0 | 1 | 2 | 3 | 5 | 10 | 20 | 50 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Long Only | 0.697 | 0.695 | 0.692 | 0.690 | 0.685 | 0.673 | 0.650 | 0.578 |
| TSMR | 0.762 | 0.757 | 0.752 | 0.747 | 0.737 | 0.713 | 0.663 | 0.514 |
| MACDMR | 0.655 | 0.646 | 0.638 | 0.629 | 0.612 | 0.568 | 0.481 | 0.219 |
| TSHestonMR | 0.626 | 0.621 | 0.615 | 0.610 | 0.600 | 0.574 | 0.522 | 0.367 |
| CSHestonMR | 0.573 | 0.570 | 0.567 | 0.563 | 0.557 | 0.541 | 0.508 | 0.410 |
| **LSTM** | 1.329* | 1.310* | 1.291* | 1.272* | 1.235* | 1.140 | 0.952 | 0.388 |
| **LSTM + turnover reg.** | 1.282 | 1.270 | 1.259 | 1.247 | 1.223 | 1.164* | 1.045* | 0.689* |

Cost model (Eq. 13): each day, each name is charged
\(c \cdot \sigma_{\text{tgt}} \cdot \big|X_t/\sigma_t - X_{t-1}/\sigma_{t-1}\big|\), i.e. c
basis points of the change in vol-scaled notional. Even Long Only turns over daily because
\(\sigma_t\) moves. The regularised LSTM is trained with Eq. 13 inside the loss; the paper
does not state which c it was trained at.

### What the tables say

- **Long straddles made money 2015–2023** (Sharpe 0.53 raw, 0.70 scaled). The authors note
  this contradicts Hu et al. (2023), who find short-vol traders profit. One decade, one
  COVID spike — Figure 1 shows Long Only's gains concentrated in Q1 2020.
- **Mean reversion wins, momentum loses, across all four signal families.** TSMOM is the
  worst thing in the paper (−7.6%/yr, 50% MDD). The Heston strategies are weak in both
  directions here, and their best lookbacks are the shortest (n = 1 month), consistent with
  Heston et al.'s own finding of short-horizon reversal.
- **Hit rate flips.** Long Only and the MR rules win 44–45% of days with a 1.4 profit/loss
  ratio: lose small often, win big rarely. The models win 56–58% of days with a ~1.1 ratio.
  The learned signal is shorting straddles after they have risen — it has taken on short-vol
  character.
- **Linear ≈ LSTM.** 1.29 vs 1.33 Sharpe. The MLP is worse than the Linear model, which the
  authors attribute to the L1 penalty that only the Linear model received — an admitted
  confound in the architecture comparison. The CNN is no better than Long Only.
- **COVID.** Figure 1: the models drew down briefly in March 2020 and recovered after the
  rebound. Mean reversion shorts a straddle after its first up-leg; the second leg hurts, the
  vol collapse afterwards pays.

---

## 6 — The mechanism claim

Strip the architecture away and the paper's falsifiable content is:

> **One-month ATM straddle returns on large-cap US names mean-revert at horizons of one to
> twenty trading days.** Long after a fall, short after a rise, sized inversely to recent
> straddle vol, beats holding.

Evidence inside the paper: four independent MR constructions positive, four MOM
constructions ≤ 0 (Table 1); the Linear model — a fixed nonlinearity on 15 trend and
contract-state features — delivers 97% of the LSTM's Sharpe.

Economically this is implied-vol mean reversion and variance-risk-premium timing, relabelled
as "trend." A straddle that fell 20% in a week is cheaper in vol terms; one that rose 40% is
richer. The model also has moneyness and DTE, so it can learn that a straddle whose strike is
now far from spot is a directional bet, not a vol bet. None of this requires an LSTM. It
requires clean EOD mids on a few thousand straddles and a daily vol estimate.

This is the thing to test first if any of it is tested. It needs a fraction of the data and
compute, and if it fails the Sharpe 1.3 is irrelevant.

---

## 7 — Critical read

Numbered, each with the direction it pushes the paper's numbers.

1. **Costs are an order of magnitude too low.** Midpoint fills, and c ≤ 50 bps of premium
   notional. A $7 ATM AAPL call with a $0.05–0.10 quote is 35–70 bps *half*-spread; less
   liquid S&P 100 names run 100–200 bps. At the paper's own c = 50, unregularised LSTM
   Sharpe is 0.39, below Long Only, and the regularised version (0.69) is at par with it.
   At realistic costs the daily-rebalanced strategies are very likely negative and the
   hold-to-expiry book is barely touched. *This alone decides deployability.* (My cost
   figures, not the paper's.)
2. **Two out-of-sample folds.** Nine OOS years from two fits, with 100-draw random search
   on a 10% validation slice each time. A Sharpe of 1.33 over 9 years is a t-statistic of
   about 4 if you ignore the selection, which you cannot. No standard errors, bootstrap
   intervals, or seed dispersion are reported anywhere.
3. **Look-ahead in filter 6** (no missing prints through expiry). Favours the liquid tail of
   the universe; unknowable at formation. Mild, and shared with the benchmarks.
4. **Loss/evaluation mismatch.** The loss is the Sharpe of pooled per-straddle positions;
   the reported metric is the equal-weighted portfolio Sharpe. The gap is the cross-sectional
   correlation, which is small except in vol shocks — exactly the drawdown episodes.
5. **Realised vol overshoot** (Table 2): 19–22% against a 15% target. The 20-day EWM of
   straddle returns lags any vol spike, and a short straddle position into a spike is where
   the lag costs most. Dollar drawdowns are ~30% worse than the vol target implies.
6. **Short straddles, American options, no assignment.** The models short single-name
   straddles freely. Early assignment on a deep-ITM short put after a crash, or a short call
   before an ex-dividend date, is ignored by construction. Also ignored: margin. A 15%-vol
   short-straddle book in a retail account is a Reg T problem before it is a signal problem.
7. **"Model-free" is overstated.** Initial deltas for the hedge weights come from a pricing
   model. Excluding IV from the features does not remove the pricing model from the
   instrument; it only removes information from the learner. (Including IV rank or term slope
   would be the obvious next experiment and the paper does not run it.)
8. **Benchmark lookbacks chosen ex post** for the four Heston strategies. Slightly flatters
   the benchmarks, which makes the outperformance a touch conservative — the one bias in the
   paper's disfavour.
9. **L1 only on the Linear model.** The architecture ranking (Linear > MLP, CNN worst) is
   partly a regularisation ranking. The authors concede this.
10. **Unspecified training cost for the regularised LSTM.** Table 3's last row cannot be
    reproduced without knowing c at training time.
11. **"Over a decade" is the data span, not the test.** OOS is 2015–2023.

What survives all of this: the sign of the MR effect is consistent across four signal
constructions and matches Heston et al.'s independent finding, and the gain from combining
multi-horizon returns with contract state and continuous sizing (0.76 → 1.29 for a linear
model) is large enough that it is unlikely to be pure selection. The headline Sharpe is not
a tradeable number; the mechanism probably is a real feature of straddle returns.

---

## 8 — Relevance to this repo

> **Mechanism test run 2026-10-05** on 32 monthly cohorts of Alpaca option bars:
> [`research/straddle_reversal/straddle_reversal.md`](../research/straddle_reversal/straddle_reversal.md).
> The instrument replicates to the second decimal; the reversal sign replicates at 10–15 days with t ≈ −2;
> the paper's rule-based Sharpes do not survive bid-ask-bounce controls, and the naive replication beats the paper
> for exactly the microstructure reasons one would predict.

**The contract convention is ours.** Nearest-ATM pair, next standard monthly expiry (third
Friday), moneyness 0.95–1.05 — the paper's straddle is the call and put legs of the ATM
monthly we already select for sweeps. The formation code is largely written.

**The data is not.** The paper needs 14 years of EOD option mids with deltas on ~100 names.
Alpaca's option bar history starts on 2024-01-18 (checked 2026-10-05: a January 2023 AAPL
monthly returns no bars, the 19 Jan 2024 contract has bars for its last two sessions only,
the March 2024 contract has a full daily history). Neither Alpaca nor Massive serves
historical Greeks — Alpaca's live option snapshots carry Greeks and IV, its historical
bars do not. The bars are trade-based, so the paper's midpoint series does not exist
here at all; illiquid names will have gaps. So:

| Piece | Feasible here? |
|---|---|
| Replicate the 2010–2023 LSTM backtest | No. No data before 2024, and two 5-year training folds need the full span. |
| Mechanism test: TSMR vs TSMOM vs Long Only on S&P 100 near-month ATM straddles, Feb 2024 – present | Yes. ~32 monthly cohorts × ~90 names ≈ 2,900 straddles. Enough for the sign, not for a Sharpe to two decimals. |
| The Linear model as a sanity version | Marginal. ~2.5 years is one in-sample window with no honest OOS. |
| Initial delta for the hedge weights | Compute from a binomial tree with a rate and dividend yield, or use the straddle at equal weights and accept the ~50/50 the paper gets anyway. |
| Costs | At the touch, not midpoint. We already know from the sweep work that buy-side fills are at the ask. Run Table 3 at c = 100, 200, 500 bps and expect the daily-rebalance variants to go negative. |

**What the paper's finding means for the existing sweep strategy.** The sweep book is long
premium, entered after an aggressive print, held days to weeks. The paper says a straddle
that has just risen tends to give it back over the next one to twenty days. A sweep that
arrives after a large IV expansion is entering against the paper's mechanism; one that
arrives into a quiet, decayed straddle is entering with it. Whether the sweep's own
information dominates that is a question the Exit Lab data could answer — tag each entry
with the straddle's trailing 5- and 20-day normalised return and split the realised P&L.
That is cheaper than any replication and more relevant to what is actually traded.

---

## 9 — References worth pulling

- Heston, Jones, Khorram, Li & Mo (2023). *Option Momentum.* Journal of Finance 78(6).
  The benchmark source; documents short-horizon reversal and longer-horizon momentum in
  delta-hedged option returns.
- Lim, Zohren & Roberts (2019). *Enhancing Time-Series Momentum Strategies Using Deep
  Neural Networks.* JFDS 1(4). The Sharpe-loss framework this paper reuses.
- Baz, Granger, Harvey, Le Roux & Rattray (2015). *Dissecting Investment Strategies in the
  Cross Section and Time Series.* SSRN 2695101. The MACD construction.
- Tian & Wu (2023). *Limits of Arbitrage and Primary Risk-Taking in Derivative Securities.*
  RAPS 13(3). Source of the "one initial hedge removes ~70% of directional risk" claim.
- Bali, Beckmeyer, Moerke & Weigert (2023). *Option Return Predictability with Machine
  Learning and Big Data.* RFS 36(9). The supervised-forecast alternative the paper argues
  against.
- Hu, Kirilova, Park & Ryu (2023). *Who Profits from Trading Options?* Management Science
  70(7). The short-vol-wins result that Table 1's Long Only contradicts.
