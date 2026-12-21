# quantdata — the options order-flow feed

The vendor behind the golden-sweep signal, reachable from Python.

| File | What it is |
|---|---|
| `explore_api.ipynb` | what the API serves, end to end, and what is still missing to backtest on it |
| `client.py` | JSON-RPC client — import this rather than re-deriving the transport |
| `feeds.py` | one function per pull — sweeps, bars, the Alpaca bulk lane |
| `sweep_alerts.py` | **real-time golden-sweep alerts to Slack** |
| `test_sweep_alerts.py` | tests for the screen. No network |
| `com.pxq.sweepalerts.plist` | launchd job for the watcher. Not installed |
| `dashboard.py` | **four-stream flow dashboard**, rebuilt every 2 minutes |
| `test_dashboard.py` | tests for the renderer. No network |

```python
from client import QuantData

qd = QuantData()
sweeps, meta = qd.frame(
    "qd_get_order_flow_consolidated",
    sessionDate="2026-09-21",
    tradeConsolidationTypes=["SWEEP"], tradeTypes=["ISO"],
    premiumRange={"min": 1_000_000},
)
```

## Why a client and not the MCP tools

The hosted server at `api.quantdata.us/mcp` is **stateless MCP over HTTPS** — no
handshake, no session id — so `tools/call` works from a bare POST and the feed is
scriptable, not just callable from Claude's tool layer. The REST surface recorded in
the original setup notes (`/v1/options/tool/<name>`) returns 404 as of 2026-09-22.

Credentials resolve from `QUANTDATA_API_KEY`, then from the bearer token in the
`quantdata` MCP registration in `~/.claude.json` — environment first, then the MCP
server's own config, the same order `backtest/config.py` uses for Alpaca.

## Two findings that move the strategy

**Direction is `contractType` x `tradeSideCode`, not call/put.** `sentimentType` is a
deterministic function of the two, and on the sweep screen **58% of qualifying ISO
sweeps print on the bid** — sold, not bought. §1 of
[`sweep_events/strategy.md`](../sweep_events/strategy.md) reads direction from
call/put alone, so it is inverted for the majority of signals. `build_log.py` does not
record the side, so the 38 existing rows cannot be re-signed without re-pulling.

**History runs at least 12 months**, not the four the setup note recorded, and
`qd_get_option_price_over_time` serves traded OHLC for individual contracts. Together
these retire the caveat in [`sweep_events/README.md`](../sweep_events/README.md) that
the log can only grow forward, and remove the need for the Black-Scholes price path in
`backtest_strategy.py`.

## Where it sits in the lanes

[`data-routing`](../../.claude/skills/data-routing/SKILL.md) has two lanes: historical
is Alpaca, live is Robinhood. Quant Data is a **third, read-only historical lane** for
what neither serves — sweep prints and per-contract option bars. It never prices the
underlying (Alpaca's job, and its bars are split-adjusted where the vendor's `spot` is
not) and it never touches execution.

---

## Real-time alerts

`sweep_alerts.py` watches the live tape and posts every qualifying sweep to
Slack, through [`execution/slack.py`](../../execution/slack.py).

```bash
python research/quantdata/sweep_alerts.py --dry-run --once --backfill  # see today, post nothing
python research/quantdata/sweep_alerts.py                              # watch and post
python research/quantdata/sweep_alerts.py --premium 500000             # louder
```

### The screen

| Condition | Value | Deployed |
|---|---|---|
| Consolidation | `SWEEP` | yes |
| Trade type | `ISO` | yes |
| Underlying | not an ETF, not an index | yes |
| `\|delta\|` | `--delta-min` to `--delta-max` | 0.30 – 0.70 |
| Aggressor side | known — `MID_MARKET` has none | yes |
| Premium | `>= --premium` | $1M |
| Days to expiry | `<= --dte-max` | 14 (weeklies only since 2026-12-05; 15+ dte paused until it has its own strategy) |
| Days to expiry, ISO | `<= --iso-dte-max` | 90 (ISO may run longer; 60 until 2026-12-21) |
| Open interest | `> 0`, always | built in |
| Open interest | `>= --min-oi` | 2 |
| Calls | `--call-side` | `bullish` |
| Expiry date | `--expiry-min` / `--expiry-max` | off |
| Signal date | `--signal-min` / `--signal-max` | off |
| Ticker | not in `--exclude` | `SNDK` |

**`--call-side` exists but is no longer deployed.** It was removed on
2026-09-23: the dashboard's calls chip plus its bullish sentiment chip express
the same thing, and two controls for one question is a place for them to
disagree. Removing it added about 2.8 alerts a session, all sold calls.

The flag still works — `bullish` requires a call to have been bought, at the ask
or above; `above-ask` requires it to have paid through the offer. Puts are never
constrained, because a put already carries its meaning in its side crossed with
its type. **`above-ask` is rarer than it sounds**: 77 of 1,135 call prints over
15–22 September, and *none at all* among prints that cleared the live screen.

`--expiry-min` / `--expiry-max` bound the absolute expiration date and are
independent of `--dte-max`: one pins a cycle, the other is a rolling window.
Pinning 16 October took a session's golden stream from 159 prints to 33.

`--signal-min` / `--signal-max` bound **when the print happened**, not when it
expires. Both take `YYYY-MM-DD` or `YYYY-MM-DD HH:MM`, read as Eastern. A bare
date as the upper bound means the *end* of that day: read literally it would be
midnight, so `--signal-max 2026-09-22` would exclude the whole session it names,
and a filter that silently returns nothing is worse than one that errors.

Every alert now carries the signal date, not just the clock. Scrolling back
through Slack, a bare `13:27` cannot be placed in a session — and Slack's own
message timestamp is the *delivery* time, which differs from the print time
whenever the watcher restarts or catches up.

**Expiry is the second most aggressive filter after premium.** Capping it at 60
days removed **11 of 20** alerts over the 15–22 September window, all LEAPs and
long-dated calls including an NVDA call 821 days out. The surviving population
clusters at 28–31 days.

**Zero open interest never alerts.** Since 2026-10-01 this is a gate built into
the screen rather than a flag: a contract with no open interest is a strike
nobody held at the prior close, and no flag combination posts one. `--min-oi`
remains the stricter, opt-in floor above that. Open interest is a whole
number, so "greater than 1" is `--min-oi 2`. A *missing* open interest is
unknown rather than zero and is not failed by either; the dashboard's control
treats it the same way.

**The floor currently removes nothing at the alert level.** Every surviving
alert already had open interest of 2 or more, because the two prints that would
have failed were SNDK, excluded by name. It does bite on the dashboard's wider
screen — 27 of 688 prints — and it is a real guard if the ticker exclusion is
ever lifted.

The new-strike exemption that `--min-vol-oi` used to carry went with the gate:
a zero-OI contract no longer passes a ratio floor on the grounds of being
fresh, because it cannot alert at all. The dashboard still labels such prints
`new strike`; it shows the tape, not the alert population.

**`ISO` is the definition of "golden" here, not the vendor's `isGoldenSweep`
badge.** The badge is a loose unusual-activity marker — 121 prints against 13
for ISO + SWEEP on 2026-09-21, and 70 of the badge-only prints were `AUTO`,
ordinary electronic fills. ISO is a statement about how the order routed, which
is what the premise needs.

**SNDK is excluded in the deployed watcher**, via `--exclude SNDK`, matching
`directional.triggers()`. One SNDK contract costs a median $15,544, about 1.6x
the next worst name, so the print is real but unactionable at any sane position
size. It accounted for 2 of 4 qualifying alerts on 2026-09-22.

The *code* default is still no exclusions, because suppression is a
position-sizing judgement and does not belong in the screen itself. The flag is
where that judgement lives, so it is visible in `systemctl cat sweep-alerts`
rather than buried in a constant.

### What an alert says

```
🟢 *IBRX* CALL $11 exp 2027-01-15 (115dte)
BULL · lifted the ask · Δ 0.52 · IV 109.9%
$1,189,738 premium · $1.69 ea · $169 per contract · 13:27:20 ET
spot $9.19 · size 7,000 · vol 7,011 vs OI 927
```

Four lines, each answering a different question.

**What contract.** Ticker, type, strike, expiry, days to expiry.

**How it reads.** Direction, aggressor side, delta, implied volatility. This
line carries the part call/put alone gets wrong: 58% of qualifying ISO sweeps
print on the bid, so a call is often *bearish*, and an alert naming only the
contract type would invert most of them. Implied volatility arrives already
scaled as a percent — 72.8 means 72.8%, not 0.728.

**What it cost.** Premium, price per share, and **cost per contract**
(`optionPrice * 100`). That last number decides whether a signal is actionable
at all, and it is why `--exclude SNDK` exists: SNDK prints near $13,550 a
contract against IBRX at $169. `optionPrice * 100 * size` reconciles to
`premium` within a rounding error, the gap being that a sweep fills at several
prices while `optionPrice` reports one.

**In what context.** `size` is this print; `volume` is everything that contract
traded today. Together they say whether the sweep *is* the day's activity or
merely joins it — above, one print is 7,000 of the day's 7,011 contracts. Open
interest is the denominator that makes volume readable: volume far above open
interest is the standard read for positions being **opened** rather than closed,
and 7,011 against 927 is about as clear as that gets. Spot sits next to the
strike so moneyness is visible without arithmetic.

A field the vendor leaves empty renders as `?` rather than suppressing the
alert. A missing count is not worth losing a signal over.

### Fields deliberately left out

The feed carries 48 columns per print. Beyond what the alert shows, the
candidates are `moneyness.moneyType` and `moneyness.degreeInPercent`,
`bidAskSpread`, `isOpeningPosition`, `isUnusual`,
`isVolumeGreaterThanOpenInterest`, `exchange`, `sector` / `industry` (usually
`UNKNOWN`), and the twelve non-delta greeks. They are all in the frame and one
line away from being added; the alert stops here because thirteen greeks would
bury the four numbers that decide anything. Everything shown is also written to
the ledger, so nothing is lost for later analysis.

### Choosing a premium floor

Measured across the full 2026-09-22 session, after the delta and ETF cuts:

| Floor | Alerts that session |
|---|---|
| $0 | 472 |
| $100k | 122 |
| $250k | 47 |
| $500k | 13 |
| $1M | 3 |

$1M is the default and matches `directional.TRIGGER_PREMIUM`. The floor is
applied server-side, so a higher floor is also a cheaper poll.

### Cold start

The feed serves the whole session, so a first run at noon could otherwise replay
the entire morning. On a session it has not seen before, the watcher records
what has already printed and alerts only on what comes next. `--backfill`
overrides that.

Fired alerts are appended to `data/sweep_alerts/alerts_<session>.parquet`, which
doubles as the dedup ledger — so a restart cannot re-alert, and every alert stays
auditable afterwards.

### The /MES hedge line

`--hedge-budget USD` appends the micro E-mini quantity that neutralises the
position's beta to SPY:

```
hedge: SELL 3.52 /MES  (4 contracts @ $5,000 · β 1.26 · $135,133 SPY-equiv · SPX 7,676)
  SELL 4 whole -> $18,383 left unhedged
```

    exposure = β × δ × 100 × contracts × spot        ($ of underlying)
    /MES     = −exposure / (SPX × 5)                 (contracts)

Long a call is positive delta and long a put negative, so the sign falls out of
`direction`: a bullish signal carries positive SPY exposure and is hedged by
**selling** futures. `contracts` is `floor(budget / (optionPrice × 100))` — a
sizing parameter that changes the hedge quantity, never whether an alert fires.

Three things this line is deliberately explicit about:

- **Fractional is not tradeable.** /MES fills whole, so the rounded quantity and
  the exposure that rounding leaves are shown beside the fraction. At these
  sizes the residual is often a large fraction of the hedge — $18,383 against a
  $135,133 hedge above, about 14% — rather than a rounding detail.
- **It hedges beta to SPY and nothing else.** The idiosyncratic move in the name
  is the position, and is meant to stay on.
- **Sizing assumes you buy the contract the alert names.** That holds for the
  bought-side signals. It does not for a BEAR print on a call — someone *sold*
  it, and you would buy a put, not that call. The exposure sign is still right
  (it comes from `direction`), but the contract count and delta are a proxy
  there, so treat the quantity on sold-side signals as indicative.
- **Multi-leg and auction prints are never sized.** `MULTI_*_COB` is one leg of
  a spread, so its delta is not the position's — it could be anything, near zero
  included — and `AUCT` is an auction fill rather than a swept order. Both print
  `hedge: not sized — MULTI_AUTO_COB (multi-leg, delta is not the position's)`.
  This matters most in `badge` mode, where they are about 30% of alerts: over
  18-23 September the live screen produced 29 `AUTO`, 13 `MULTI_AUTO_COB`, 2
  `ISO` and 1 `AUCT`. The MULTI family is matched by prefix, so a new vendor
  value in it is excluded by default rather than silently sized.

Beta comes from `data/spy_betas.parquet`, not computed per alert: it needs 120
sessions of daily history per name, which has no business sitting in the path of
a signal that is actionable for minutes.

```bash
python research/sweep_events/spy_betas.py              # refresh all ~650 names
python research/sweep_events/spy_betas.py NVDA MU      # refresh some
```

OLS of daily log returns on SPY's over 120 split-adjusted sessions — the same
estimator `hedged_backtest.betas()` uses, so a hedge sized live and one sized in
a replay agree. **The table goes stale**: every row carries `asof_date`, and an
alert appends `· beta 47d old` past `BETA_STALE_DAYS`. Refresh it on a schedule.

The column is `asof_date` rather than `asof` because `DataFrame.asof` is a real
pandas method — the short name silently returns the method instead of the
column, the same collision `market_cap.py` hit.

Where beta or the index level is missing the alert says so (`no beta for X`,
`SPX level unavailable`) and prints no quantity. A wrong hedge is a second
position; a missing one is just a missing one.

SPX is approximated as the SPY hourly close × 10, pulled once per poll that
produces alerts rather than once per alert. Tracking error is a few points on
~6,800, well inside the rounding of a fractional contract.

### Running it continuously

**It runs on the droplet, not on the laptop.** A closed laptop means no poller,
and Quant Data has no webhook or subscription to cover the gap — all 31 tools
are pull-only, so something has to be awake and asking.

Deployed at `root@192.241.254.230:/opt/sweep-alerts`, as `sweep-alerts.service`:

```bash
ssh root@192.241.254.230 systemctl start sweep-alerts     # arm
ssh root@192.241.254.230 systemctl enable sweep-alerts    # and on boot
ssh root@192.241.254.230 systemctl stop sweep-alerts      # pause
ssh root@192.241.254.230 journalctl -u sweep-alerts -f    # watch
```

Only the files the watcher imports are deployed, in the same layout so no import
path changes: `client.py`, `feeds.py`, `sweep_alerts.py`, `directional.py`,
`execution/slack.py` and — when the hedge line is on — `spy_betas.py` plus
`data/spy_betas.parquet`. The box cannot build that table itself (no Alpaca
credentials), so the parquet ships with the code and is re-uploaded whenever it
is refreshed. The venv is built `--system-site-packages` because the box
already carries pandas, numpy and pyarrow, so the whole install is 17 MB.

Two things that box needs which the laptop does not:

- **`QUANTDATA_API_KEY` set explicitly.** `client.resolve_key()` falls back to
  the bearer token in `~/.claude.json`, and there is no Claude Code there.
- **Its own `/opt/sweep-alerts/.env`, not `/root/pxq_sports/.env`.** That shared
  file already defines a `SLACK_BOT_TOKEN` belonging to another app; inheriting
  it would make these alerts post as that bot. The unit's `EnvironmentFile`
  points at the isolated one deliberately.

The unit caps memory at 384 MB (the watcher peaks near 113 MB). That box runs
live Kalshi bots with about 1 GB free, so a leak here should kill this service
rather than pressure those.

### Paper-trading the channel on Alpaca

`paper_trader.py` follows every alert that lands in `#pxq-options-signals` on
the Alpaca **paper** account. It does not re-screen the feed: it tails the
alerter's own ledger (`data/sweep_alerts/alerts_<session>.parquet`), which has a
row if and only if an alert posted, and buys **the contract the sweep printed
on** — same ticker, strike, expiry and right — as soon as the row appears
(5-second poll; the alerter polls Quant Data every 15 s, both cut on
2026-11-17 from 15/60 after the print-to-order lag measured at a median ~40 s,
which was where the fast movers' +2–4 % first-minute drift was being paid).

Entry gates, in order; the first failing rule is the logged skip reason:

| rule | value |
|---|---|
| side | `ASK` / `ABOVE_ASK` only — the standing buy-side rule, re-applied here |
| routing | no `MULTI_*_COB` |
| freshness | ≤ 20 min old when first seen, so a restart never buys the backlog |
| time | AUTO not after 15:30 ET (it must close today); ISO not after 15:55 |
| capacity | 20 open lots, 10 entries a session, one lot per contract |
| size | **Kelly × gap scale**: `round(scale · 2 · f* · equity / cost)`, at least one contract |

`f* = p − (1 − p) / b`, with `p` = 0.36 and `b` = 2.34 measured on the buy-side
rows of `data/dashboard_trades.parquet` held to expiry (n = 299, mean +18 %,
median −96 %): f* = 0.088, so full Kelly on $93k is ~$8,100 a signal. The stake at a tight gap is **twice** that, ~$16,000, by the user's choice on 2026-11-17 ("i want to increase size"); above 1× is betting more than the measured edge supports, and `--kelly-frac` is the dial. Contracts round to the nearest whole, not down: flooring was throwing away up to a full contract on dear names. The
badge-only subset (n = 63) says 0.20, but 63 trades is not an estimate. Flags
`--kelly-p`, `--kelly-b`, `--kelly-frac`.

**The price gap.** Every ledger row carries the price the sweep itself paid
(`optionPrice`). When a row is first seen the trader fetches the live quote and
measures `gap = mid / print − 1`. At or below the print, and up to 1 % above
it, the stake is the full stake; from there it shrinks linearly to nothing at
3 % above (never below one contract); beyond 3 % above the signal is
**parked** and re-checked every poll until the mid comes back inside the band,
or the print is 20 minutes old and it is dropped. One-sided since
2026-11-17: a mid below the print is the same trade cheaper. (The first
version was symmetric and would have parked NVDA at −3.9 % on 2026-11-17,
which paid +3.7 % two minutes later.) Each lot records the gap when first
seen, the gap at entry, how long it waited, the scale, and the fill against
the print; a parked or dropped signal posts to the channel as "⏳ paper". The
thresholds (`--gap-full`, `--gap-wait`) come from one session of six prints,
where the only entry over 3 % (MU, +5.8 %) was also the worst; they are
flags, not findings. `paper_trader.py gaps` tabulates every measured gap
beside its outcome, bucketed by |fill gap| once lots close, so the scaling
can be checked against results — scp the droplet's `state.json` into
`data/paper_trades/` first.

Two rule sets, keyed on the print's routing type. Anything containing `ISO`
(`ISO`, `AUCT_ISO`) is a swing; `AUTO`, `M2S_AUTO`, `AUCT` are day trades.
The gain every rule tests is the **live bid against the account's blended
entry** — what a sale would fetch now. Alpaca marks an option position at its
last trade, and on 2026-11-16 AMZN 250C traded 17 times all day: the mark sat
still while the quote passed through two exit levels. The bid cannot do that,
and adds still blend in through the account's average cost.

**ISO** — join immediately at Kelly size. At +20 % sell half; at +40 % sell
half of what is left; hold the rest to expiry (sold 15:30 ET on expiry day).
Once trimmed, if the gain falls back under +10 %, sell the rest. There is no
stop before the first trim. At 15:45 each session, if the position is down
40 % or worse, buy the original size again — once a session, at most three
times (the cap is mine; the rule as stated has none).

**AUTO** — sell the whole lot at the target. After a one-hour window from the
entry fill, sell once the lot is down more than the band

```
band = z × σ_1h × √(hours left until 15:50)
```

— the same z as the target, widened by the clock. σ grows with the square root
of time, so a wait that can run five hours gets a band about 2.2× the
one-hour unit at 10:45 (22 % on a 49 %-σ contract, 3.3 % on a 7 % one) and it
funnels to nothing at the close. Inside the band it waits — for the target,
for 15:50, or for a break below. No second constant: the user did not want a
fitted 0.4 beside the 0.2 ("i dont wanna over fit", 2026-11-18), so the width
comes from the clock. Without a σ the unit is a flat 3 %, scaled the same way.
Anything still open at 15:50 ET is sold whatever the gain. No stop inside the
window. (Earlier the same day: any red after the hour sold, then a flat
0.2σ band.) Every lot records its best and worst bid-based gain and when, so
the brackets can be read off the record later rather than fitted.

**The target is a function of the contract, not a number.** Since 2026-11-18,
`target = z × σ_1h` with z = 0.2 (`--z`; 0.25 for the first session, cut 2026-11-18), where σ_1h is the option's own
expected one-hour move as a fraction of its price:

```
σ_1h = spot × IV × √(60 / (252 × 390)) × |delta| ÷ entry price
```

Trading minutes, not calendar: an intraday horizon accrues vol in trading
hours. IV, delta and spot come from the Alpaca snapshot at the fill; failing
that the ledger's print values; failing both the flat 3 % (`AUTO_TARGET`) with
`target_basis = "fixed"`. Fixed once at the fill and stored on the lot. Why: the
flat 3 % was 0.06σ on a 135 %-IV put and 0.41σ on a 45 %-IV call, a different
request of every contract; at z = 0.25 every lot of 2026-11-17 was asked for a
0.3–0.9 % move in its stock (0.2 asks for a fifth less). `replay_target.py` reruns the rule on past
sessions (trade bars, so approximate — see its docstring); on the first 15
lots fixed 3 % and z = 0.15–0.25 were a few hundred dollars apart, inside the
noise. Every lot now also records `max_gain`, the best bid-based gain seen
during the hold, so from here the replay is exact. (Earlier versions, all set
aside by the user: a hard sell at the window whatever the gain, a +5 %/+10 %
half ladder over two hours, and an intraday momentum test still in the file as
`momentum_agrees`.)

**Big and long-dated.** An AUTO print is held under the ISO rules instead
when its premium is at least 25 bp of the underlying's 20-session average
daily dollar volume (Alpaca daily bars, shares × VWAP) **and** it has more
than 14 days to expiry (`--big-bp`, `--big-dte`). The user's call on
2026-11-17 ("if its this large w long dte then we hold"), after the sizing
look showed the two prints near 70 bp were the two 10 % losers on flat
underlyings: TTWO (71 bp, 3 dte) would still be a day trade; BIDU (69 bp,
59 dte) would have been held. Nothing else in the first two days was over
7 bp. The ratio is stored on every lot as `prem_bp` and shown by `gaps`,
whether or not it triggers; a qualifying print posts a "📏 paper" line.

**The close summary.** On the first poll after the market closes the trader
posts one table to the channel ("📊 paper · <session> close"): every lot that
opened or closed that day with its route, size, P&L and return and how it
exited; anything still open marked at the bid against its blended entry; the
day's realised, open and total; and the running realised total since the book
started. Posted once a session; `paper_trader.py summary --session
YYYY-MM-DD [--post]` reprints (or re-posts) one from a local `state.json`.

**Exposure and the SPY hedge.** At 15:52 each session the trader values the
open ISO book's market exposure (AUTO lots are flat by then) — β × Δ × 100 × contracts × spot per lot,
summed — with β from `data/spy_betas.parquet` (flagged past 45 days), Δ the
live signed greek from the option snapshot and spot the underlying's last
trade. Net, gross and anything unhedgeable (no beta) are logged and posted
every session; AUTO lots are flat by then and are not in it. With `--hedge`
(on in the unit) the net is neutralised with SPY shares: target = −net / SPY,
rebalanced once a session with market orders when the change is at least 5
shares, carried only while |net| exceeds `--hedge-floor` ($10k), flattened
when the ISO book is empty. A sign flip closes first and opens the other side
in a second order, since Alpaca will not cross zero in one. Orders carry
`pxqhedge-<session>-<n>` ids and `report` prints the hedge leg on its own
line. It is there to take the market out of the P&L; judge it on the
dispersion of outcomes, never on its own P&L (`ACCOUNT_SIZING.md` §6).

Entries and adds are day limits at the indicative ask +2 %, cancelled after
10 min unfilled. Exits are day limits at the bid −2 %, replaced by a market
order after 3 min unfilled. The paper fill engine prices off the real book;
the indicative feed (this account has not signed the OPRA agreement) only
shapes the limit.

Paper only, by construction: the host is hardcoded to
`paper-api.alpaca.markets` and a key without the `PK` prefix is refused.

```bash
bash research/quantdata/deploy_paper.sh            # ship + enable sweep-paper.service
ssh pxq-droplet journalctl -u sweep-paper -f      # watch
python research/quantdata/paper_trader.py report  # the book, from the account's own orders
python research/quantdata/paper_trader.py run --once --dry-run   # decide, place nothing
```

`plot_underlying.py <session>` draws the underlying's 1-minute closes around
every lot of a session — the print time and spot, the entry and exit fills,
the hold shaded — one panel per lot, to `out/paper_trades/underlying_<session>.png`.
It reads the droplet's `events.jsonl` (scp it into `data/paper_trades/`) and the
session's ledger; `--open` shows it in Preview.

The unit (`sweep-paper.service`) reads the alerter's `.env` for Slack and its
own `/opt/sweep-alerts/.env.alpaca-paper` for the paper keys, which the deploy
script writes once from the repo's `.env`. Every fill posts to the same
channel prefixed `📄 paper`, with the rule that fired it. State is
`data/paper_trades/state.json` (dedup + lots, atomic) and `events.jsonl`
(audit); `report` needs neither because every order carries a
`pxqsig-<signal>-<leg>` client id (`in`, `add1`…, `x1`, `x2`…).

#### Running it on the laptop instead

`com.pxq.sweepalerts.plist` is a launchd job for the same watcher. It only fires
while the Mac is awake, so treat it as a development convenience, not coverage.

```bash
cp research/quantdata/com.pxq.sweepalerts.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.pxq.sweepalerts.plist     # arm
launchctl unload ~/Library/LaunchAgents/com.pxq.sweepalerts.plist   # pause
```

Slack delivery on the droplet goes through the **bot token**: `/opt/sweep-alerts/.env`
holds `SLACK_BOT_TOKEN` and `SLACK_CHANNEL`, and the token carries `chat:write`
(checked 2026-12-01; an earlier note that it lacked the scope is out of date).
That matters for the buttons below: `chat.postMessage` returns a `ts`, so the
trader can edit a message later, which a webhook cannot. Full setup for either
transport is in [`execution/README.md`](../../execution/README.md).

Since 2026-12-15 the alerter also records each alert's message (`slack_channel`,
`slack_ts`) in the ledger, and the paper trader replies under it: skips, waits,
fills, sells and button answers sit in the alert's thread, while the close
summary and book-wide warnings stay in the channel. With only a webhook there is
no ts, and the trader's lines post top-level as before.

Since 2026-12-16 a lot sells at most what its own fills bought, whatever the
account holds (the MU 662.5C bug booked +4,010 for a +205 trade), and reads only
its own orders when it reconciles. Three loss rules are **logged on every AUTO
lot, never traded**: a stop at 2x the lot's target confirmed over two polls (🔸
in the thread), a time exit halfway through the window (⏱), and a $4,000 cost
cap (on the bought line); the close summary nets each against the real P&L. The
first start after that deploy posts every lot's lowest/highest bid and a replay
of seven stops (`paper_trader.py extremes` prints the same from a state.json).

---

## Watchlist news scores

`news_watch.py` reads the Benzinga wire through Quant Data's `qd_get_news_articles`
for NVDA NBIS NTSK CBRS NET AVGO PANW, scores every headline with
`news_score.py`, and appends it to `data/news_watch/scores/YYYY-MM.parquet`.
It posts nothing: Slack was switched off on 2026-12-05 as too noisy (`--post`
brings the old per-ticker messages back). The wire, not Alpaca's news, because
Alpaca's feed is a half-hourly batch from another provider now; the NTSK Q3
print reached Alpaca two hours after the wire.

```bash
python research/quantdata/news_watch.py scores            # per-ticker pressure + net sentiment
python research/quantdata/news_watch.py consensus         # per-firm analyst table vs Robinhood
python research/quantdata/news_watch.py run --once        # one scoring pass
bash research/quantdata/deploy_news.sh                    # droplet, news-watch.service
```

Each row carries `kind`, `sentiment` (−1..+1, rules: earnings and guidance
surprises, rating and target changes, else a frozen headline lexicon), `impact`
(expected |abnormal move| to the next close in daily σ, by kind plus the
prior-24 h headline count), and the headline. `scores` rolls them up per ticker:
*pressure* is Σ impact with a 24 h half-life, *net sentiment* the impact-weighted
mean, both excluding move reports and roundups.

**What the evidence says** (research/news_scores/REPORT.md): impact ranks moves
out of sample (2026 top-decile 1.16σ vs bottom-half 0.63σ, Spearman +0.11);
sentiment does not predict direction, same window or next five sessions, for any
kind. Read net sentiment as a description, never as a signal.

The analyst table (`consensus`) is unchanged: latest action per firm from the
wire, beside a hand-taken Robinhood snapshot, since the wire sees ~17 of 21 firms
on NTSK and 11 of 26 on NBIS. Read the rows, not the wire's mean.

Runs on the droplet as `news-watch.service`, alerter venv and `.env`
(`QUANTDATA_API_KEY` only), 60 s polls 04:00–20:00 ET weekdays, 300 s otherwise,
capped at 192 MB (pyarrow ~107 MB). The impact table ships from
`data/news_scores/impact_table.json`; refit with `research/news_scores/study.py`
and redeploy.

## The flow dashboard

`dashboard.py` renders four streams of option flow into one self-contained HTML
page. The alerter tells you when something crosses a line; this shows you what
the tape is doing either way.

```bash
python research/quantdata/dashboard.py                    # today, to out/
python research/quantdata/dashboard.py --session 2026-09-22
python research/quantdata/dashboard.py --fragment --out frag.html
```

### The four streams

| Stream | Screen | Floor | Typical session |
|---|---|---|---|
| Golden sweeps · ISO | `ISO` + `SWEEP` | $100k | ~320 prints |
| ISO sweeps over $500k | `ISO` + `SWEEP`, no delta band, no fund cut | $500k | ~36 prints |
| Unusual · ISO | `ISO` + `SWEEP` + `isUnusual` | $100k | ~110 prints |
| Opening · ISO | `ISO` + `SWEEP` + `isOpeningPosition` | $100k | ~240 prints |

### What counts as a golden sweep

`--golden` picks the definition. They are nearly disjoint, so this is a real
choice rather than a knob:

| Mode | Means | Alerts/session through the full screen |
|---|---|---|
| `iso` | `ISO` + `SWEEP` — the routing fact | ~1 |
| `badge` | the vendor's `isGoldenSweep` | ~13 |
| `both` | badge **and** ISO | far fewer than either |

**Deployed: `badge`**, at the user's explicit choice on 2026-09-23 after the
tradeoff was laid out.

The badge population is entirely `SWEEP` consolidation but only **3% ISO**: 52%
is `AUTO` (ordinary electronic fills) and 43% `MULTI_AUTO_COB` (multi-leg).

**The badge admits multi-leg prints, and that weakens direction.** A
`MULTI_*_COB` is one leg of a spread, so its aggressor side describes that leg
rather than the position. `direction` is still assigned to it and should be
trusted less there. Only 27 of 437 badge prints had no direction at all, so
this is not something the direction test screens out for you.

`--golden` changes **only the `golden` stream**. `iso500` stays ISO whatever it
says — following the mode made it an exact duplicate of `golden`, because the
badge already implies about $1M of premium and its $500k floor then does
nothing. It exists to be the ISO cut you can compare against.

### The badge streams are ISO, and what that implies

A vendor badge alone says nothing about how an order routed. On 2026-09-22 only
**2.9%** of `isUnusual` prints and **2.6%** of `isOpeningPosition` prints were
ISO sweeps; the rest were multi-leg `MULTI_*_COB` and `AUTO` electronic fills.

Restricting them to ISO therefore makes those two tabs **subsets of `golden`**,
not separate populations. All 110 ISO-sweep `isUnusual` prints and all 238
`isOpeningPosition` ones that session were already in the golden stream — which
is inevitable, since `golden` is ISO + SWEEP with nothing else on top. The
badges are *attributes of a print*, not kinds of flow.

They are kept as tabs because that is how they get read, and the same views are
reachable from the `Unusual only` / `Opening only` filters on any tab. Both
badges also travel as a column. Their floors now match `golden`: ISO is the
binding constraint, so the old $250k and $500k floors left almost nothing
behind it.

`feeds.flagged()` defaults to ISO + SWEEP; pass `trade_types=None` for the raw
badge population.

Each stream is
pulled with its own server-side filter, which is not an optimisation but a
correctness requirement: **the unfiltered feed pages out at 20,000 rows**, so
counting a badge by downloading everything and filtering locally silently
truncates. `feeds.flagged()` is the pull.

### ETFs and indices are excluded

Every stream drops funds by default, matching `sweep_alerts.py`. A QQQ, SPY or
BITX sweep is portfolio hedging or index expression, not a view on a company.
What that removes, on the 2026-09-22 session:

| Stream | With funds | Without | Removed |
|---|---|---|---|
| Golden sweeps · ISO | 322 | 209 | 113 (35%) |
| ISO over $500k | 36 | 25 | 11 (31%) |
| Unusual | 175 | 132 | 43 (25%) |
| Opening positions | 1,711 | 804 | **907 (53%)** |

Opening positions is over half funds, so reading that panel un-excluded is
mostly reading index hedging.

The dashboard also applies **expiry under 60 days** and **open interest at
least 2**, matching the alerter. A dashboard showing a wider population than the
thing alerting on it makes every "why didn't that alert?" question
unanswerable. ### Saving a view

**Save view** writes the whole control state — every input, every chip, the
active tab and the sort — to `localStorage`, and the page restores it on load.
**Reset** clears both the controls and the saved copy, so a reset that appeared
to work cannot be undone by the next reload.

It is per-browser and per-origin, not per-account: a convenience, not shared
state. Every access is wrapped, because `localStorage` comes back empty in a
private window and throws outright in some contexts, and the page has to render
correctly with nothing stored.

Two details that would otherwise bite:

- **A stale date range is dropped.** A range saved on an older session cannot
  overlap today's data, and restoring it faithfully would show an empty page
  that looks broken. If it cannot overlap, the current span is used and the page
  says so.
- **A control removed since the view was saved is skipped**, so views saved
  before `calls must be` was dropped still load.

### The page filters itself

**Every filter runs in the browser.** The server pulls each stream once and
ships the rows; the controls narrow that set client-side, so changing a
threshold is instant and needs no redeploy. That was the point of the rewrite:
tuning a filter should not mean an SSH session.

Controls: premium, delta band, days to expiry, open interest, volume over open
interest, call side, direction, ticker, signal date range, and an ETF toggle.
Column headings sort. Tabs carry a live count per stream under the current
filters, so you can see what each one would give you before switching to it.

Two consequences worth knowing:

- **The browser can only narrow what it was given.** Each panel states its own
  pull floor, and lowering a control past it shows no extra rows because those
  were never fetched. Lower the stream's `premium_min` and rebuild for that.
- **Funds are shipped, flagged, not dropped.** The page offers an ETF toggle,
  and a toggle over rows that were never sent would be a lie. They are hidden
  by default and the count of what is hidden is shown.

The controls open on the **deployed alerter's own settings**, so the first view
is the population Slack is actually sending; anything changed is a deviation
from that rather than an unrelated starting point.

`--start` and `--end` render a date range as one page. A week is about 14,500
rows and 2.1 MB, all of it filterable without another fetch.

```bash
python research/quantdata/dashboard.py --start 2026-09-15 --end 2026-09-22
```

### Spot and strike vs spot

Each print carries the underlying's price at the moment it hit, as the feed's
own `stockPrice` field. The page shows it as **Spot** beside the contract and
derives **Strike vs spot** from it: a signed distance where positive is out of
the money for either right, so a call struck above spot and a put struck below
it both read, say, `9.1% OTM`, and one descending sort puts the furthest-out
strikes first whatever was traded. Within half a percent reads `ATM`.

It is **not a live quote**. The page has no price feed of its own; it shows what
the prints recorded, which is why the leaders table labels its Spot column as
of each ticker's latest print in view and dates it on hover. A live spot per
ticker would cost one `qd_get_stock_price_over_time` call per ticker per
rebuild, several hundred every two minutes against a 240-a-minute limit, so it
was left out deliberately.

Both travel as extra columns on the **end** of each row. A page already open
keeps polling the sidecar with the column map it booted with, so an insertion
anywhere else would shift every index behind it and have that page read one
field as another until reloaded.

### What the polling costs

Measured 2026-09-23. The server side is not the expensive part:

| Operation | Requests | Time |
|---|---|---|
| One dashboard rebuild, four streams | 5 | 0.5s |
| One alerter poll | 1 | 0.4s |
| One context pull, five sessions | 17 | 1.2s |

That is roughly 1,500 requests a day against a 345,600/day allowance, so there
is nothing to win by fetching less from the vendor.

**The waste was client-side.** The page polled with a cache-buster and
`no-store`, which forced a full payload download every minute even though the
file changes only every two, and kept doing it all night when it cannot change
at all. The static server answers `If-Modified-Since` with a 304 and zero
bytes, so the poll now revalidates instead: unchanged means no transfer.
A matching `generated` stamp also skips the redraw, so 200 table rows are not
re-rendered to show the same numbers.

Outside 09:30-16:00 Eastern the page polls every ten minutes rather than every
minute. Never zero, so it still picks up the closing rebuild and recovers by
itself the next morning.

The rebuild timer covers 13:00-20:59 UTC, which spans the session in both EDT
and EST. **Hour granularity is deliberate**: systemd cannot express a minute
range that spans hours, and `13:25..20:05` is not valid `OnCalendar` syntax —
it refuses to load the unit rather than warning.

### Rate limits

The server allows **240 requests a minute with a burst of 20 a second**, and
signals a breach as HTTP 200 with a 429 quoted in the body — so it has to be
recognised by text, not status. `client.call()` retries up to five times,
honouring the server's own `retryAfterSeconds` and backing off harder without
it. A validation failure or any non-429 error is never retried, because asking
again cannot fix a bad argument.

Give up and the error says it is pacing rather than a malformed request; the
two want different fixes.

The embedded JSON escapes `<` as `\u003c`. A `</script>` inside vendor data
would otherwise end the script element early whatever the JSON says, because
the HTML parser never sees the string as a string.

The filter runs locally rather than through the server's `IS_ETF` expression
for two reasons: `is_fund()` catches indices as well as ETFs, where `IS_ETF`
alone leaves NDX and RUT behind, and the API takes one `filterExpression` at a
time, already spent on the badge for two of the streams.

Each panel reports how many it hid, because a dashboard that quietly drops a
third of the tape invites you to read the remainder as the whole. Pass
`--include-funds` to keep them.

Floors differ per stream because the badges do. `opening` is the broadest thing
the feed carries, nearly 5,000 prints a session above $100k, so it needs a
higher floor to stay a dashboard rather than a firehose.

### "Golden sweep" means two different things

The streams above use **ISO**, the routing fact. The vendor's own
`isGoldenSweep` badge is counted separately in every panel, because the two
populations barely overlap. On 2026-09-22 the badge flagged **155 prints of
which only 3 were ISO** — 80 were multi-leg `MULTI_AUTO_COB` and 70 were `AUTO`,
ordinary electronic fills.

The badge also already implies about $1M of premium: its smallest print that
session was $1,000,273, which is why its count does not move when you lower the
floor. That is the badge's own threshold, not the filter being ignored.

### Where it runs

Rebuilt every two minutes on the droplet and served on **localhost only**, since
that box has no firewall and the page carries your screen.

```bash
ssh -N -L 8085:127.0.0.1:8085 root@192.241.254.230   # tunnel, leave running
# then open http://127.0.0.1:8085/flow.html
```

| Unit | Role |
|---|---|
| `flow-dashboard.timer` | fires every 2 min, weekdays 13:00-21:59 UTC |
| `flow-dashboard.service` | oneshot rebuild, about 1.5s |
| `flow-web.service` | static server bound to `127.0.0.1:8085` |

The timer window is stated in UTC on purpose: 13:00-21:59 covers 09:00-17:00
Eastern in both EDT and EST, so there is no DST arithmetic to get wrong.

`--fragment` omits the document wrapper, for publishing a snapshot as an
Artifact that can be read from a phone. The droplet copy is the live one.

### AUTO entry since 2026-11-23: quarter Kelly, spread gate, rest at the mid

AUTO lots are sized at a quarter of full Kelly (`--auto-kelly`, about $3,800 a signal on
$178k; ISO keeps `--kelly-frac`): live the sleeve lost 3.35 % a lot and the year's replay
1.7 %, so it runs small until its exit pays. An AUTO
print is parked when the spread is over 4 % of the mid (`--spread-max`; re-checked every poll and entered once it narrows, dropped after 20 min — since 2026-11-30, a first-sight skip before that); on a
spread of 2 % or more the entry rests at the mid for the 10-minute entry timeout and is dropped
unfilled (`--mid-min`); under 2 % it crosses at the ask plus 2 % as before. ISO lots are
unchanged. Rationale and numbers: `EXECUTION_BACKTEST.md`.


### Spread park and the execution log (2026-11-30)

The first-sight spread skip fired on re-quote noise, not on structurally wide names: ANT 99P
12-04 was 6.6 % wide 8 s after its $3.0M print and 2.7 % fifteen minutes later; MSFT 495P on
11-25 was skipped at 10.1 % and closed +28 %. A wide spread now parks the print the way a wide
gap does (`_wait_on`): re-checked every poll, entered when it is inside 4 %, dropped at 20 min
with the reason in the skip ("spread never came under 4% of mid in 20 min (last 6.6%)").

Every fill is measured against the touch ("analyze the best ask we can buy and the best bid we
can sell it"). The order keeps bid/ask/mid at submit; at the fill the quote is fetched again and
the lot's `exec` list (and an `exec` event) records `vs_touch` (buy: fill / ask-at-submit − 1;
sell: fill / bid-at-submit − 1), `vs_mid`, `vs_touch_fill` and `secs` from Alpaca's `filled_at`.
The channel line carries it: "vs ask 3.84 at submit: +1.6%, filled in 36 s". A quote tape
(`data/paper_trades/tape_<session>.jsonl`) takes bid/ask on every poll that quotes a lot, and
the lot keeps `best_ask` (lowest ask from first sight to the entry fill) and `best_bid`
(highest bid in the hold). `paper_trader.py exec --state state.json` tables every fill, the
cost vs the touch in dollars, median seconds to fill by side and style, and the hindsight
"left on the table" against the best touch. Paper fills are synthetic (Alpaca fills a
marketable order at its quote): this measures placement against the quote, not impact, and it
overstates what a resting order would get live. AMZN 257.5C that morning: $60 over the ask on
the buy, $20 under the bid on the sell, $80 of a $300 gain, almost none of it the 0.5 % spread.

### The tape on each lot (2026-12-01)

Every lot records the underlying's move on the day at the print: `tape` = print spot / prior
close − 1 (the vendor's `stockPrice`, the latest trade when the print carries none; the last
SIP daily close before the session as the base) and `tape_signed`, flipped for a put, so a
positive number is "with the tape" (a call into an up day, a put into a down day). It is logged
at first sight as a `tape` event, said on the bought line ("tape: NVDA +2.3% on the day, with
the call") and tabled by `paper_trader.py tape --state state.json`, which puts the closed AUTO
lots in three buckets (with by over 1 %, flat, against) beside the 2026 replay's numbers and
leaves hand-exited lots out of them (a hand exit is not the rule's exit). Lots from
before this date are backfilled once at start-up from the same daily bars, the spot taken from
the session's alert ledger when the lot never kept one.

It is a log, not a gate. On the 1,004-trade replay (`execution_backtest_2026.parquet`, midlimit
variant) the against-the-tape lots (>1 %) ran −2.2 % a lot at a 55 % hit rate and 40 % band
exits, the with-the-tape lots −0.2 % at 68 % and 30 %: a +2.4 % gap whose sign held in both
halves, at a clustered t of 1.6 and a best cell of break-even under the current exits. Momentum
(20d, 5d, MACD, 2h, 30m) and Bollinger bands (daily, 20×15-min) were null once an in-progress
15-minute bar's look-ahead was removed (it had faked a t of 4). The live log is where the cut
gets its n; the first 15 lots with a spot read 4 with / 1 flat / 13 against, the 11-24 calls
into −11 % days all won on the bounce and the 11-30 puts into +6..8 % days lost two of three,
which is a list of trades, not a rate.

### Replaying the AUTO entry on the channel's history

`backtest_execution.py` replays every AUTO-route print in `data/badge_flow/` against the
contract's trade-and-quote path from Quant Data (cached under `data/quantdata_trades/`), with
the live gate, lag, timeout and exit rules, to score entry variants: crossing the ask as run,
gating on the ask, resting a limit at the mid, a spread gate. `fetch --since`, `run --since`,
`reconcile --state state.json`. Findings and the quote-path caveats are in
`EXECUTION_BACKTEST.md` (2026-11-23).

### Exit and P&L buttons in the channel (2026-12-01)

"i want to create exit position button on slack, when we hit exit it tells us
our current pnl" — so that someone invited to the channel can monitor the
positions. Every bought line the trader posts now carries two buttons:

| button | what happens |
|---|---|
| **Exit position** | Slack asks to confirm. The whole lot is then sold the way the rules sell (limit at the bid less `EXIT_SLIP`, market after `EXIT_FALLBACK` unfilled) and the channel gets the P&L *at the press* — contracts held, blended entry, the bid, open P&L — then the usual sold line with the realised P&L when it fills. The buttons come off the message. |
| **P&L** | The same mark without selling, plus the book: open lots, their open P&L at the bid, the day's realised. |

A press on a lot whose entry is still resting cancels the entry and sells
whatever filled at the next poll; on a parked print it drops the print; on a
lot already selling or closed it says so; outside market hours nothing is sent
and the mark is posted instead. A button exit records who pressed
(`exit button (@name)` is the sell's reason; `tape` shows it as "button"); an
exit made any other way is booked from the account's fills, see the next section.

**How a press reaches the droplet.** Buttons need somewhere to deliver the
click, and the box has no public URL, so the trader opens a Socket Mode
websocket to Slack ([`execution/slack_actions.py`](../../execution/slack_actions.py)).
One-time setup in the app's settings: enable Socket Mode, generate an app-level
token with `connections:write`, put it in `/opt/sweep-alerts/.env` as
`SLACK_APP_TOKEN`, turn on Interactivity & Shortcuts, restart `sweep-paper`.
`python execution/slack_actions.py --test` posts a Ping button and answers the
first press, which proves the wiring before it is trusted with a position.
Without the token the lines post as plain text with no buttons, so a button
never sits in the channel with nothing listening. The websocket thread only
acknowledges and queues; the main loop executes a press at its next poll (5 s).

**Who may press.** `SLACK_EXIT_USERS` (comma-separated Slack user ids or
handles) limits Exit; unset, anyone in the channel can, and every press is
logged with the presser's handle (`click` and `click_refused` events). P&L is
open to everyone. Lots open before the buttons existed get a board line with
buttons once, at the first start after the deploy; `paper_trader.py book`
tables the open lots and `book --post` re-posts the board by hand.

### Hand exits are booked from the account's fills (2026-12-02)

Until this date a lot sold outside the trader — in the Alpaca UI, or by any
order without our `pxqsig-` client id — was invisible to the book: `_rules`
saw no position, did nothing while the contract lived, and at `session >
expiry` closed the lot from the bot's own fills alone, i.e. at −100 % of cost
("gone"). MU 620C 11-25, hand-sold on 11-24 for a real +$10, sat in the 11-27
summary and the running total as −4,320; NVDA 150C (whose first trim had filled
in the 11-23 crash loop and never reached the state), ASTS 22P and MU 727.5C
12-02 were "open" with nothing held and heading for the same write-off.

Now the account is the record. `Alpaca.fills(symbol, after)` reads every filled
order on the contract since the print was first seen, and `Trader._reconcile`
books what the state never saw:

| on the account | booked as |
|---|---|
| a sell without our client id | leg `hand`, reason "sold by hand", event `hand_exit`; closes what the signal bought, oldest first and **no more than that** |
| a fill of ours the state lost (the process died between the fill and the save) | its own leg from the client id (`x1`, `add1`…), event `fill_recovered` |
| a buy without our client id | not the lot's: counted in a `hand_buy` event and left alone; the rules keep managing what the account holds, as before |

It runs from three places: in `_rules` when the position is gone or holds
fewer contracts than the lot's fills say (at most once a minute per lot, so a
contract that really expired does not ask on every poll until its write-off);
on an Exit press on a lot with no position ("already sold by hand · lot P&L …");
and once at start-up (`reconcile_book`) over every open lot with no position
and every closed lot with no sell fill, which is how the four lots above
repaired themselves — a write-off that turns out to have been a hand sale posts
a `rebooked` line with the old and new P&L, and the realised P&L moves to the
right session's `vol_log` row when that session's summary has already gone out.
The channel line reads like a rule's sold line with "sold by hand at 14:50 ·
booked from the account's fills" in place of the reason. `report` applies the
same convention to the account's orders (status `hand`), and `tape` keeps hand
exits out of its buckets, since they are not the rule's exit. A lot with no
position and no fill that explains it still closes at expiry as "gone", which
now means expired.
