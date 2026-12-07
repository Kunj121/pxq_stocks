# LITE / MRVL — a fixed-ratio merger arb, opened 2026-11-02

**Status: nothing is captured.** The position is on in the **paper** account
(`PA3GIPVHZV99`) as of 2026-11-02, and $358 of a $3,564 convergence is
mark-to-market — 10%, in one session, on a trade that pays in full only when
the deal closes nine to fifteen months from now. This document records the
mechanism, the entry, and what capture would actually require. It is not a
result.

What we did do: read the structure correctly on announcement day, and enter
near the wide of the spread rather than at the open print. That is a timing
observation on one trade, not an edge.

```bash
python -m research.merger_arb.track          # append today's session, print the tail
```

## The deal, and why it makes LITE a derivative

Marvell is acquiring Lumentum for **4.5 MRVL shares per LITE share**, all stock,
no cash, no collar. Announced pre-market 2026-11-02 (LITE halted 06:57 ET,
resumed 07:25), headline **$1,132/share, $115B implied EV**.

The headline number is the first thing to pin down, because it dates the deal:
$1,132 ÷ 4.5 = **$251.56**, and MRVL's close on **2026-10-28 was $251.65** — the
last close before Bloomberg broke the talks that evening. The press release was
priced off an undisturbed mark that no longer exists.

Once the ratio is fixed, LITE stops being a company with a valuation and becomes
a *claim on 4.5 MRVL shares*. That collapses the whole problem to one number:

```
ratio_value = 4.5 x MRVL
discount    = LITE / ratio_value - 1     <- the arb spread; converges to 0 at close
```

Everything else about either stock — the sector, the AI-capex tape, LITE's own
earnings — nets out of a 1:4.5 pair by construction.

## Why both stocks were falling, which is what created the entry

This was the question that started the work, and the answer is that it was never
two selloffs:

- **LITE fell because MRVL fell.** Through the fixed ratio, LITE's value moves
  one-for-one in percentage terms with MRVL. On 2026-11-02 MRVL opened −6.7% and
  LITE printed −10.9%: about 6.7 points of that was pure pass-through and the
  remaining ~4 was the spread widening.
- **MRVL fell on dilution.** 90.58M LITE shares × 4.5 = **407.6M new MRVL
  shares** against 876.9M outstanding: a **+46.5% share count**, handing LITE
  holders ~**31.7%** of the combined company. Paying that in stock at $183 when
  the stock was $329.88 in June is the most expensive way to pay. Add the CEO's
  own framing on CNBC — *"a double down on supporting NVIDIA"* — which is the
  concentration bear case said out loud, and Melius cutting targets across
  NVDA/AMD/MRVL the same morning.
- **LITE's own results were irrelevant.** It reported FQ1-2027 the same hour:
  adj EPS $4.57 vs $4.19, revenue $1.263B vs $1.249B, Q2 guided to $5.90–6.20 vs
  $5.03 and $1.575–1.625B vs $1.477B. A clean beat-and-raise that moved nothing,
  because a fixed ratio severs the target's fundamentals from its price. If
  anything it is a mild negative for LITE holders: a better business for the
  same 4.5 shares.

## The spread's path, and the entry window

From `data/merger_arb/lite_mrvl_spread.parquet`:

| date | LITE | MRVL | 4.5×MRVL | discount | left/sh |
|---|---|---|---|---|---|
| 2026-10-28 | 913.95 | 251.65 | 1132.42 | *(−19.3%)* | — |
| 2026-10-29 | 919.53 | 218.34 | 982.53 | **−6.41%** | 63.00 |
| 2026-10-30 | 840.70 | 196.40 | 883.80 | **−4.88%** | 43.10 |
| 2026-11-02 | 759.99 | 186.70 | 840.15 | **−9.54%** | 80.16 |

The rows before 2026-10-29 are not spreads — there was no ratio yet, so
4.5 × MRVL was a claim on nothing. Read them only for the Oct-28 line, which
reproduces the $1,132 headline exactly.

The real sequence: LITE repriced to within **6.4%** of the ratio the morning
after the leak, tightened to **4.9%** by Friday's close, then **widened back to
~10.6%** on the formal announcement. That widening is the entry. Plausible
causes, none verified: the announcement made the antitrust review concrete
(Counterpoint framed the deal on 2026-10-30 as "a major challenge to Broadcom"
in optical/DSP), index and benchmark holders sold rather than hold acquirer
paper, and MRVL bounced off its morning low while LITE did not follow.

## The entry

Legged, LITE first — the thinner leg ($1.24 touch, 3.7M shares that day) before
the deeper one ($0.11 touch, 13M shares), so a fill failure could never leave a
naked short. Seven seconds apart.

| | | fill | notional |
|---|---|---|---|
| long LITE | 40 | **751.99** | $30,079.60 |
| short MRVL | −180 | **186.91** | −$33,643.80 |
| | 4.5:1 exact | | **$63,723 gross** |

Both filled within a cent of the consolidated touch (real asks were 751.74 and
186.90). Ratio is exact: 40 × 4.5 = 180, so there is no residual directional
exposure to clean up.

**What is locked.** Per LITE share, short 4.5 × 186.91 = $841.10 against a
$751.99 long: **$89.11/share × 40 = $3,564 if the deal closes**, or 11.85% on
the long leg. MRVL's price is irrelevant to that number from here. At close the
40 LITE become exactly 180 MRVL, which covers the short, and the spread is the
P&L. Carry is borrow (both names `easy_to_borrow`) plus MRVL's $0.06 quarterly
dividend paid as the short — $10.80 a quarter.

Entering at a 10.59% discount rather than Friday's 4.88% is worth
**$1,840** of the $3,564 on this size. That is the entire value added by waiting
one session, and it was luck of timing, not analysis.

## Honest accounting

| | |
|---|---|
| convergence if the deal closes | **$3,564** |
| marked so far (2026-11-02) | **+$358** |
| share of convergence realised | **10.0%** |
| still to collect | $3,206 |
| **actually captured (cash, settled)** | **$0** |
| account | paper |

The $358 is the discount moving from 10.59% to 9.54% in one session. It is a
mark on an open position in a simulated account, it can reverse tomorrow, and it
is not income. The remaining 90% is contingent on a single binary event.

## The risk, which is the whole trade

**The hedge is only a hedge while the deal lives.** On a break the two legs lose
*together*: LITE reprices toward standalone (it was $184.20 a year ago, before a
6x run) and MRVL rallies on dilution relief. There is no scenario where the
short leg protects the long one.

At LITE −35% / MRVL +12%:

| | |
|---|---|
| long leg | −$10,528 |
| short leg | −$4,037 |
| **total** | **−$14,565 (−15.5% of equity)** |

Payoff ≈ **1:4.1**, so the breakeven close probability is **80.3%**. The market
quoting a 9–11% spread on a megacap all-stock deal is not a market that believes
80%. On the stated odds this is thin-to-negative expected value, it was sized
knowing that, and it bears no relationship to the one effect this repo's research
actually established (the volatility risk premium — see
[`../WHAT_TO_TRADE.md`](../WHAT_TO_TRADE.md)). It is a deal-risk bet held for
study.

## Why not options

Priced, rejected. Full chain evidence in the session; the three findings:

1. **No dislocation left.** LITE and MRVL now carry the same implied vol — Jan-2027
   69.1%/66.5% vs 69.9%/65.2%; Jan-2028 65.8%/65.3% vs 64.5%/63.3% at the
   ratio-matched strike (750 ÷ 4.5 ≈ 165). The option market has already priced
   LITE *as* 4.5 MRVL. There is nothing to harvest.
2. **The spread eats the edge.** A LITE synthetic long (buy call, sell put,
   crossing the real quotes) costs an effective **$772.03** on the Jan-2027 line
   and **$813.14** on Jan-2028 against a $751.99 stock price — a 2.7% and 8.1%
   penalty, before the MRVL leg's spread. The edge is 11.85%.
3. **The size does not exist.** LITE Jan-2028 750s quote **2 up / 3 up** with 8
   contracts of volume and prints eleven days stale. One contract is 100 shares;
   the position is 40. It is 0.4 contracts.

Two structural traps worth recording for the next deal:

- **OCC adjustment.** Every LITE contract's `deliverables` currently reads *100
  LITE shares*; at close that is restated to **450 MRVL shares**. LITE options do
  not settle at the deal, they *become* MRVL options — so the event that
  monetizes the stock pair leaves an option structure still to be unwound at
  someone else's bid.
- **Insurance costs more than the edge.** A LITE Jan-2027 750 put at the 87.38
  ask is **11.6% of notional for 74 days** (~57% annualised) to cap the break
  risk. The whole trade pays 11.85% over 9–15 months. Capping the tail with
  options is strictly worse than halving the position, which caps it for free.

## The quote trap

**This Alpaca account has no real-time SIP entitlement** — `get_stock_latest_quote`
returns single-venue (IEX) quotes and the SIP feed returns
`403: subscription does not permit querying recent SIP data`. During the entry it
showed:

| | IEX (what the quote tool returned) | real NBBO |
|---|---|---|
| LITE | 749.00 / **780.03** | 750.50 / **751.74** |
| MRVL | **182.55** / 193.50 | **185.69** / 185.80 |

A marketable limit against the real touch sat unfilled and looked broken. Acting
on the IEX ask would have paid $780.03 for LITE and shorted MRVL at $182.55 —
capturing **$1,658 instead of $3,564**, handing half the edge to a phantom
spread. The *fill engine* prices realistically; only the *quote endpoint* lies.

**Standing rule: price limits off the Robinhood MCP (consolidated), place through
Alpaca.** Daily bars from Alpaca are consolidated and fine, which is why
`track.py` is end-of-day by design rather than polling quotes.

## What capture requires, and when to stop

1. **The deal closes.** Then the mechanics are automatic: 40 LITE → 180 MRVL,
   the short covers, $3,564 realised. Nothing to manage.
2. **Or the spread converges enough to exit early.** Closing the pair at a 3%
   discount captures roughly $2,560 of the $3,564 without carrying the break risk
   to the end. Worth taking: most of the money for a fraction of the exposure.

**Monitor** — `track.py` appends per session. Three things only:

| watch | why |
|---|---|
| `discount` | the trade. Converging = working; widening = the market re-pricing break odds |
| the ratio stays 4.5 | a change means renegotiation, and every prior row is a different contract |
| HSR / second-request news | the break probability is the only real variable |

**Kill conditions, stated now:**

- the discount widens beyond **15%** — the market is pricing a break the position
  is not sized for;
- a second request or a formal challenge lands — re-size rather than re-hope;
- the ratio is renegotiated — the trade is void, close both legs.

## Files

```
research/merger_arb/
  track.py          per-session spread and pair P&L -> data/merger_arb/lite_mrvl_spread.parquet
  MERGER_ARB.md     this file
```
