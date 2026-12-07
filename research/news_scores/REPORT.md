# News sentiment and impact scores — what they are and whether they work

Built 2026-12-05 for the watchlist NVDA NBIS NTSK CBRS NET AVGO PANW. The live
scorer is `research/quantdata/news_score.py`, run by `news_watch.py` on the
droplet; this folder is the evidence. Reproduce:

```bash
python research/news_scores/pull_wire.py          # 20,846 articles, 2024-01 .. 2026-12-05
# bars: backtest.load_bars(sym, "2024-01-01", "2026-12-04",
#       timeframe="5Min", session="extended") for the 7 names + QQQ -> data/news_scores/bars5/, plus 1Day -> daily.parquet
python research/news_scores/study.py              # scores, measures, fits impact_table.json
```

## Verdict

- **Impact works, modestly, out of sample.** It ranks which headlines are followed by
  big moves. On 2026 (never seen in the fit), the first headline of each ticker-window
  scored in the top decile was followed by a mean |abnormal move| of 1.16σ, against
  0.63σ for the bottom half. Spearman +0.11 (p 0.001, n 817). Earnings and guidance
  carry almost all of it.
- **Sentiment does not predict direction.** Not for earnings beats, not for guidance
  surprises, not for analyst target changes, not for the free-text lexicon, neither in
  the same window nor over the next five sessions. Slopes that look alive in 2024-25
  vanish or flip in 2026. The score describes the tape; it is not a signal.

## Method

Each (headline, watchlist ticker) is scored, chronologically, with only what was known
at publication (an analyst's prior target comes from earlier headlines).

**Kinds.** earnings · guidance · rating (up/downgrade, initiation) · target (PT moves) ·
move (stories reporting a move already made: WIIM, "Why Is X Stock Falling", "Shares
Slide") · corporate · legal · other · roundup (>4 tickers, ignored).

**Sentiment, −1..+1.** Rules, not a model. Structured kinds are scored from their
numbers (EPS beat/miss sign and sales surprise; guidance midpoint vs consensus; rating
changes; PT change vs the firm's prior target). The rest by a fixed headline lexicon,
(pos − neg)/(pos + neg + 1) with simple negation. Lexicon and weights were frozen
before any return was looked at.

**Measured move.** From the last 5-min bar finished before publication (pre/post-market
included) to the next regular close, minus β·QQQ, in units of the name's trailing
20-session σ of abnormal returns. β (60 sessions) and σ end the session before. Drift:
the next 5 sessions after that close. Standard errors cluster on (ticker, window),
because every headline in one window shares one move. Train 2024-25, test 2026.

## Numbers

Quiet sessions (no headline) average |z| 0.66.

| kind | n train | mean \|z\| train | n test | mean \|z\| test |
|---|---|---|---|---|
| earnings | 31 | 4.27 | 25 | 2.58 |
| guidance | 36 | 4.67 | 42 | 2.41 |
| target | 835 | 0.92 | 477 | 0.75 |
| rating | 93 | 0.85 | 65 | 0.70 |
| corporate | 224 | 0.82 | 335 | 0.67 |
| move | 904 | 0.66 | 882 | 0.53 |
| other | 4791 | 0.62 | 3258 | 0.65 |
| legal | 379 | 0.58 | 417 | 0.62 |

Impact = kind intercept + 0.054·ln(1 + headlines in the prior 24 h), joint fit on
train (t +1.9 on the count term; it adds out of sample, t +2.6 in a joint test). |sentiment|
never earned a magnitude term (every t < 2), so it is not in the impact.

| first headline per window | n | Spearman impact vs \|z\| | kind alone | top-decile \|z\| | bottom-half \|z\| |
|---|---|---|---|---|---|
| train | 1354 | +0.181 | +0.103 | 1.77 | 0.56 |
| test 2026 | 817 | +0.113 | +0.058 | 1.16 | 0.63 |

The absolute level is overstated for earnings and guidance in 2026 (4.2–4.6σ fitted,
2.4–2.6σ realised): 2024-25 held the outsized AI-earnings reactions. Use the ranking,
not the number, as a size forecast.

Direction, slope of z on sentiment (clustered t), same window:

| kind | train | test |
|---|---|---|
| earnings | +0.86 (t 0.4) | +0.07 (t 0.1) |
| guidance | +2.75 (t 1.5) | +0.12 (t 0.2) |
| rating | +0.46 (t 1.1) | −0.26 (t −1.4) |
| target | +0.12 (t 0.4) | −0.01 (t 0.0) |
| corporate | +0.42 (t 1.1) | +0.02 (t 0.1) |
| legal | −0.10 (t −0.7) | +0.31 (t 1.7) |
| other | +0.03 (t 0.6) | −0.05 (t −0.4) |

Window-level net sentiment vs the next 5 sessions: train −0.36 (t −2.2), test +0.21
(t +1.6). The sign flips; null.

## Caveats

- Earnings and guidance are 25–42 events per split across seven names. The direction
  null there is weak evidence of absence, not proof; a beat-and-raise headline does not
  carry the whisper number, the call, or the margin line that the stock trades on.
- The wire sees what Benzinga headlines. Bodies are not served, so the lexicon reads
  titles only.
- NBIS starts 2024-10 (relisting), NTSK 2025-09, CBRS 2026-05 (IPOs); most history is
  NVDA/AVGO/PANW/NET.
- An LLM scorer (reading the headline as an analyst would) is the obvious upgrade for
  the free-text kinds. It needs its own API key, and it would face the same test.
