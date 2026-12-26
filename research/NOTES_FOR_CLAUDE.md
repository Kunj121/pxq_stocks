# Notes for Claude

Copied from Claude Code's local memory on 2026-12-06 so a session without the Mac (claude.ai/code) has the history:
what was tested, what was decided, and why. Private details are removed: the droplet's address, Slack user ids,
brokerage account details and personal holdings. The droplet is `pxq-droplet` (an SSH alias); its address and every
key live outside the repo. Treat these as notes from earlier sessions: check a file, flag or path still exists
before relying on it.

## Index

- 2026-12-07: `sweep-watchdog.timer` on the droplet (research/quantdata/sweep_watchdog.sh) posts disk < 2 GB (warn; 1.5 GB critical) and alerter/trader down or crash-looping to #pxq-options-signals, hourly, silent while healthy. The older `disk_watchdog.timer` posts to the sports bot's webhook.
- 2026-12-26: the alerter skips NYSE holidays (`NYSE_HOLIDAYS` in research/quantdata/sweep_alerts.py, 2026-2027; extend before 2028, it warns at start when the list runs out). Christmas 2026 had polled a closed market and posted a false empty-feed warning and a "0 sweeps" close summary.

- [Alpaca MCP setup](alpaca-mcp-setup.md) — venv path, env file, paper-trading mode for the `alpaca` MCP server
- [Option expiration default](option-expiration-default.md) — third-Friday monthly, next weekly only above $3k premium
- [Flow feed is Quant Data](flow-feed-is-quantdata.md) — external sweep source; ISO = real sweep, COB/SPRD/TIED = multi-leg
- [Quant Data MCP setup](quantdata-mcp-setup.md) — hosted HTTP MCP at api.quantdata.us/mcp, local scope, ~32 qd_* flow tools
- [Sweep direction is the aggressor side](quantdata-direction-is-side.md) — call/put alone is inverted on 58% of sweeps
- [Explore before asking scope](explore-before-asking-scope.md) — map the data first, then recommend
- [Massive MCP setup](massive-mcp-setup.md) — OAuth, 5/min, earnings endpoints NOT entitled
- [Earnings source is Robinhood](earnings-source-is-robinhood.md) — 31-day window pulls, ingested to parquet
- [Momentum ORB paused](momentum-orb-paused.md) — paused 2026-09-22; plists kept, nothing loaded
- [Sweep alerts](quantdata-sweep-alerts.md) — live ISO screen, delta 0.3-0.7, $1M default floor, 0-14 dte since 2026-12-05 (ISO 0-60)
- [Sweep alerts run on the droplet](sweep-alerts-droplet.md) — /opt/sweep-alerts, own .env, 384M cap
- [Slack: bot token has chat:write](slack-webhook-over-token.md) — the droplet posts via the token (verified 2026-12-01); the old webhook-only rule is retired
- [Exit Lab configs parked](exit-lab-configs-parked.md) — PUT_CONFIG / call_params saved 2026-09-23, unvalidated; mirror test pending
- [Sweep Exit Lab dashboard](sweep-exit-lab-dashboard.md) — artifact URL, data regen, reading saved configs
- ["Golden sweep" is ambiguous](golden-sweep-is-ambiguous.md) — ISO vs the vendor badge; only 3 of 155 overlap
- [Flow dashboard](flow-dashboard-droplet.md) — four streams, droplet, localhost-only on :8085
- [Index/macro CSVs sanctioned](index-and-macro-csv-sanctioned.md) — Cboe VIX + FRED DGS10; Alpaca and Massive serve neither
- [Regime detection replication](regime-detection-replication.md) — replicated 2026-09-27; the drawdown benefit is one event
- [Buy-side sweeps only](sweep-rule-buy-side-only.md) — ISO + golden, filled at/above ask; direction reads off the right
- [User has LSMC background](user-lsmc-background.md) — skip the primer; argue about P-measure inputs, not the regression
- [State option inputs as horizon moves](state-option-inputs-as-horizon-moves.md) — expected move and 1σ move over the hold, never annualised
- [Fundamentals engine](fundamentals-engine.md) — per-ticker score, return attribution, multi-ticker tear sheet
- [SEC facts vary by filer](sec-facts-vary-by-filer.md) — concept names differ, segment rows dominate, mixed split basis
- [Attribution needs rolling betas](attribution-needs-rolling-betas.md) — re-fit daily; bound "explained" above 1
- [Quant Data gamma exposure](quantdata-gamma-exposure.md) — OI x greek, sign is a default (wrong 69% vs flow), 0DTE blows up at close; regime gate rejected 2026-10-01, strike-level liquidity map rejected 2026-10-02 (it is the IV ratio); expiry-day pin null 2026-10-05, strike is ~2σ away by expiry
- [Alert receipt times](alert-receipt-times.md) — ledger ts is print time; journal has the post time but rotates in ~3 days; +34s median
- [Alpaca option bars for expired contracts](alpaca-option-bars-expired.md) — real 15-min marks back to 2024-01-18 only; live snapshots carry greeks + IV
- [Exit signals on real marks](exit-signals-real-marks.md) — no exit beats expiry on real option bars; monitor posts signals with their record
- [Sector regime detection](sector-regime-detection.md) — daily per-sector SPDR run; cyclicals are the market regime, defensives/XLE run their own, breadth confirms not leads
- [Jupyter python3 kernel is Anaconda](jupyter-python3-kernel-is-anaconda.md) — execute repo notebooks via a scratchpad kernelspec on .venv, not the default kernel
- [Sweep drift in the underlying is null](sweep-drift-underlying-null.md) — ±0.07σ at 5 sessions vs same-name placebo; split-adjust bars when the reference is a vendor spot
- [Badge flow is the live population](badge-flow-is-the-live-population.md) — the alerter runs `--golden badge`; data/sweep_flow (ISO) cannot reproduce a fired alert
- [Alert bursts are null](alert-bursts-are-null.md) — consecutive alerts add nothing; a burst marks a move already made
- [BTC does not lead SPY](btc-does-not-lead-spy.md) — null at every lag; the gap effect is just SPY's own premarket, and the UTC daily bar fakes a lead
- [ASK minute exit-model gate](ask-minute-exit-model-gate.md) — neither the exit nor an entry filter can be learned; a 60/40 split that passed was one draw, the quarterly walk-forward fails
- [SPY vol model + sweep count](spy-vol-model-sweep-count.md) — HAR+VIX OOS R² 0.62; ISO count borderline feature (DM t −1.9), threshold 2.5 before use
- [TimesFM beside the vol model](timesfm-vol-model.md) — ported 2026-10-13 as a feature; only the y5cc gain survives the Nov-2023 pretraining cutoff (DM −2.2); the count is orthogonal to it; MLX, Apple silicon only
- [SEC EDGAR sanctioned](sec-edgar-sanctioned.md) — direct companyfacts/submissions HTTP approved 2026-10-20 for research/fundamental_ls; Robinhood lane has no filed dates
- [Delisted tickers via document names](delisted-tickers-via-document-names.md) — Alpaca inactive list omits most delisted tickers; read them off SEC primaryDocument names, confirm with bars
- [Trade thesis is short vol](trade-thesis-is-short-vol.md) — the one surviving effect is the vol risk premium; WHAT_TO_TRADE.md is the sourced write-up and ranked queue
- [The fade settled, no](fade-settled-no.md) — extension-conditional reversion is real in sign, 0.71% over 5 sessions; clears stock costs, not option spread plus theta
- [GICS from sector SPDR holdings](gics-from-sector-spdr-holdings.md) — SSGA XLK..XLC xlsx = exact S&P 500 sectors; rest SIC-inferred (86% at 4-digit); no source serves GICS
- [Model universe excludes Financials, Real Estate, Utilities](model-universe-excludes-financials-re-utilities.md) — decided 2026-10-20; use the panel `in_model` flag, never `is_member` alone
- [Fundamentals baseline findings](fundamentals-baseline-findings.md) — profitability, earnings-value, payout work (IC 0.02-0.03); B/M, accruals, asset growth null; large beats small; bottom decile is a lottery pocket
- [Fundamentals L/S did not pay](fundamentals-ls-did-not-pay.md) — costed composite 2017-26: net -2%/yr in every construction; edge is in the un-shortable lottery pocket; rates-rising conditioning untested (two cycles)
- [Oversold reversion is null](oversold-reversion-is-null.md) — S&P 500/50 ex-fin: nothing clears |t|=2; intraday version failed OOS replication; cluster-aware power sizing
- [Guidance events from Benzinga](guidance-events-benzinga.md) — Alpaca news archive around earnings 8-Ks, full model universe cached; guidance-vs-consensus is the strongest signal (IC +0.02, t 3.7); sleeve backtests +3.3%/yr Sharpe 0.55, uncorrelated with the fundamentals book; size/lookback refinements cost money
- [Volume profile engine](volume-profile-engine.md) — bin width decides if the POC is a level; the bimodal cut is unvalidated
- [META raw minute cache](meta-raw-minute-cache.md) — contiguous 2016-2026, no 2024 hole; raw vs adjusted is 88 bp
- [Volume profile dashboard](volume-profile-dashboard.md) — artifact URL, six fixed datasets, export script not committed
- [Premium Desk](premium-desk.md) — the user's play on one page: sweep at a profile edge + tech/fund/catalyst, scored and planned; artifact URL; the short-vol frame was rejected by the user on 2026-10-26
- [load_bars is not for live loops](load-bars-not-for-live-loops.md) — it re-gzips the whole minute cache per call; settled once + today's tail in one stock_bars request (2 s warm cycles)
- [Desk live test, then droplet](desk-live-test-then-droplet.md) — test the live desk on 2026-10-27; if good, serve.py on the droplet behind the tunnel; link stays 5-min live only with a Claude session
- [Data audit: the data is not the problem](data-audit-2026-10-26.md) — prints/dupes/spot/earnings all check out; side label soft on 62% but cleaning it is still null; noise cannot make a t of 11
- [The play score does not predict](play-score-does-not-predict.md) — 628 prints replayed PIT: Spearman −0.03, flips across halves, edge does nothing; 90+ is 7 prints in 4 names; in-sample so the null is decisive
- [Nothing separates winners from losers](winners-vs-losers-nothing-separates.md) — 70 cells, 4 clear vs 3.5 by chance; lottery concentrated in MU/AMD; calls into a run −0.30σ; options near fair at 5 sessions (use the 0.674 benchmark)
- [Panel factor signs are pre-flipped](panel-factor-signs-are-preflipped.md) — size is -log mcap, asset_growth and reversal_1m negated; high always = the long leg
- [Sector and factor cuts are null](sector-and-factor-cuts-null.md) — 52 cells, 2 clear vs 3 by chance; feed is 64% tech and 53% from ten names; every FF leg spans zero, joint R² 0.008
- [Premium desk on the droplet](premium-desk-on-droplet.md) — premium-desk.service, 127.0.0.1:8086, own venv, memory-capped so it dies before a trading bot; vol model + calendar still Mac-shipped; shares the paper trader's Alpaca key since 2026-12-05
- [Bond offering announcements are null](bond-offerings-null.md) — 840 IG deals; day-0 −1bp; the mega-cap tech cut lives on t−1, not t0, and flips across halves; zero deals earmark capex
- [Tharp market type is inverted](tharp-market-type-inverted.md) — reproduces as a descriptor; direction predicts returns backwards, placebo p 0.07
- [Sweeps by Tharp market type](sweep-regime-cut.md) — direction null in every regime; 8 bear sessions in the whole feed; vol premium 2x richer in the sideways band (t −3.6)
- [Alpaca quote endpoint is IEX-only](alpaca-quote-endpoint-is-iex-only.md) — no real-time SIP; quotes lie by ~4% on wide names, fills are fine; price off Robinhood
- [LITE/MRVL merger arb](lite-mrvl-merger-arb-open.md) — paper pair at 4.5:1, closed 2026-11-13 at −$624; the $3,564 convergence case and kill conditions are on record
- [4/4 technicals + agreeing market type is null](tech-confirmation-plus-regime-null.md) — null directionally; on the vol side it DESTROYS the sideways premium (gap +0.127, t +2.44), so the inverse is the lead
- [Vol gap pre-registration is OPEN](vol-gap-prereg-open.md) — frozen 2026-11-04, accrual from 11-05, ~2yr horizon, no stopping for success
- [SPY + sector HMM, variance only](spy-hmm-variance-only.md) — states real, EWMA beats it as a forecast everywhere, 22 flips/yr; XLE/XLU stress nests inside SPY's, XLK/QQQ nest too; SOXL has run its own vol clock since 2024; on NVDA/AMD it beats EWMA; wired into the desk as the IV tile's realised leg (hmm_block, hmm_core.py)
- [Droplet disk full, trader loses state](droplet-disk-full-trader-loses-state.md) — 2026-11-23 ENOSPC crash loop; sports-bot jsonl fills /root/pxq_sports/data; stale restarts orphan bought contracts
- [Hedge starves options buying power](hedge-starves-options-buying-power.md) — options BP = equity − maintenance − long option value; the 308-SPY hedge on one ISO lot left $13k, three prints skipped 2026-11-20
- [Execution backtest: mid limit over ask gate](execution-backtest-mid-limit.md) — 1,516 prints 2026; mid limit fills 66%/52% paper, +1.35%/lot; ask gate unobservable in history; band exits −12.8% are the real loss
- [Paper trader for the signals channel](paper-trader-sweep-signals.md) — tails the alerter ledger, buys the printed contract on Alpaca paper at half-Kelly; user's ISO trim/add and AUTO momentum rules; deploy needs the ssh key in the agent (user loads it in Terminal); hand exits booked from the account's fills since 2026-12-02 (deploy pending); wide spread parks (not skips) since 2026-11-30; every fill logged vs the touch + quote tape, `exec` subcommand; 0-1 dte AUTO calls trade 0.3σ at ¼K since 2026-12-06, 0.2σ + 2xK shadowed (`shadow` subcommand)
- [Cross-sectional momentum on the panel](cross-sectional-momentum-on-panel.md) — 12-1 spread +0.66%/mo, t 1.4; July 2026 crash −23% in a flat market; both momentum PDFs are reviews, nothing to replicate
- [Intraday price-ratio momentum is null](intraday-price-ratio-momentum-null.md) — P/P(−126 min) +2.7 bp per 2 h with or without the four fixes (within-session, VWAP anchor, own-vol, RelVol gate); reversal elsewhere; 99 names 2016-2023; marks tables in data/intraday_marks/
- [NVDA quantile regression](nvda-quantile-regression.md) — location features hurt OOS (t −3); vol-only QR ties the HMM-vol Gaussian; use the Gaussian, missing feature is an IV history
- [ISO exits are manual for now](iso-exits-manual-for-now.md) — the user hand-exits ISO lots while the exit strategy is open; a hand exit on an AUTO lot is the one to flag
- [Sweep returns vs vol](sweep-returns-vs-vol.md) — VIX level null everywhere; trailing 20-day SPY realised vol is the one cut that clears (session rho +0.21, holds split-half); paper P&L vs VIX is beta, the book is long calls
- [AUTO entry cuts: tape, momentum, Bollinger](auto-entry-cuts-tape-momentum-bollinger.md) — 1,004-trade replay: tape-at-print suggestive (t 1.6), momentum/Bollinger null daily+intraday; the in-progress 15-min bar leaks the outcome (fake t 4); tape logged on every lot since 2026-12-01 (`tape` subcommand), a log not a gate; time of day null (early vs late −1.42% both)
- [Market context 2026 Q4](market-context-2026q4.md) — Huang resigned/reinstated, ANT/CBRS/SPCX IPOs, SpaceX–Tesla talks, CRWD-ZS; Iran war + Hormuz (Mar–Jun), Maduro captured, Warsh Fed chair, Sep hike, Dem midterm sweep; post-cutoff facts
- [SPCX/TSLA merger scenarios](spcx-tsla-merger-scenarios.md) — SPCX is the currency; 10 pts premium ≈ −4.5% SPCX; four-branch model mean +0.5%, 90% band −9/+8%; own vol dominates (1σ 37%); artifact URL
- [TQQQ put-rules backtest](tqqq-put-rules-backtest.md) — the "$15K→$100K" post on real option bars: +7.5% in 2.9 yrs vs TQQQ +110%; no filter beats no-filter; split-adjust OCC contracts; TQQQ IV ≈ 0.155+2.4×VIX; artifact URL
- [Slack exit button](slack-exit-button.md) — Exit/P&L buttons on every bought line over Socket Mode; live on the droplet since 2026-12-02 (buttons: on, board posted); SLACK_EXIT_USERS gates who may exit, unset = anyone
- [Alpaca news is fiscal.ai, batched](alpaca-news-is-fiscal-ai-batched.md) — 30-min batches, no bodies, 2h behind on the NTSK print; Quant Data news is the real-time Benzinga wire
- [Cyber revenue S-curve](cyber-revenue-s-curve.md) — industry 12%/yr straight line; platforms’ 2019-25 S broke in 2025 (20-24% six quarters); second tier is on the back half; NET organic re-accel, PANW is CyberArk
- [News watch on the droplet](news-watch-droplet.md) — PAUSED 2026-12-05; scores the Benzinga wire for the 7-name watchlist to parquet, no Slack (too noisy); sentiment is rules not a model; impact ranks moves OOS, sentiment direction null
- [AUTO target vs band backtest](auto-target-vs-band-backtest.md) — 2026-12-03: every target/band cell loses on 1,316 replayed trades; band null, band-from-entry worse, target the only help; the loss is the entry; premium/contracts/IV/DTE scan null out of sample
- [Print impact decomposition](print-impact-decomposition.md) — option +3% around a print is ~75% the stock moving after it; 9 bp of it lands before the alert; ~5 bp left at 10m, gone by close — not tradeable; test 2 (pre-print tape) unrun
- [TQQQ 0DTE afternoon short vol](tqqq-0dte-afternoon-short-vol.md) — 12:00 CT sale to close, ex event days: strangle t 1.7 over 32 days; morning filter fails walk-forward
- [AAPL wheel at 2σ](aapl-wheel-2sd.md) — 2025→2026-11: 2σ calls never fill, B&H + $308; 1σ lags B&H by $7k
- [Sector CC vol-regime rotation](sector-cc-vol-regime-rotation.md) — rotate CCs to "IV rich" sectors: overlay t 2.3 but stock lags 30 pts; walk-forward HMM (2 and 3 states) and fed funds/FOMC all null for the premium
- [Hot sectors by year](hot-sectors-by-year.md) — 2021→2026 YTD sector/sub-sector/crypto/top-10 table; large caps ≥$10bn + turnover floor (panel share counts wrong on CCRN/CPK/VRNA); SNDK 8:1 split 2026-11-20
- [Sector momentum + regimes null](sector-momentum-regimes-null.md) — SPDR 12-1 IC +0.005; HMM/fed funds gates and guidance-news breadth all null; stock crash is SIC-industry not GICS
- [News/politics + prediction-market thesis](news-politics-predmkt-thesis.md) — user thesis 2026-12-05; sector and ticker versions null; Mideast-war odds score oil/airline moves same day; the next-day fade dies with a causal threshold; Fed odds vs growth/debt spreads null
- [Call Signal Replays dashboard](call-signal-replays-dashboard.md) — artifact URL; per-trade signal/fill/exit charts; 0.3σ live tab since 2026-12-06; rebuild from the page JSON + full tapes (embedded path is downsampled)
- [0-1 dte worst trades: run-up before print](odte-worst-trades-runup.md) — 4/5 worst came after a >0.5% 30-min stock run-up; in-sample big, OOS same sign but tiny; log not gate
- [SPY iron condor backtest](spy-iron-condor-backtest.md) — ARCHIVED 2026-12-06 (user: edge must come from prediction markets); 2024-26 real bars; premium-rich gate null/negative monthly, weekly 1σ/1.5σ t 0.8; only weekly 1σ/2σ clears t 2.5 post hoc
- [Prediction-market calibration edge](predmkt-calibration-edge.md) — 65-95c favourites overpriced: buy No +5.8c/contract tradeable, t 1.8, 11/12 quarters positive; 10-35c Yes unstable
- [AUTO 15-31 dte is null](auto-15-31-dte-null.md) — calls flat (−0.2%/lot), puts lose (t −3); multi-day call mean is 5 lottery wins; stock itself goes nowhere after calls, up after puts; premium/market-cap null; calls ≥$2M 10-day "edge" = placebo (t 0.2); dashboard URL
- [Polymarket vs options arb](polymarket-vs-options-arb.md) — NVDA/SPY close-above ladders lag the option-implied digital; |gap|≥10c +10-18c/contract after real spreads + fee, t 7-12, survives 1h delay; capacity $10-300/strike
- [Predmkt logger on the droplet](predmkt-logger-droplet.md) — STOPPED 2026-12-07 (no Polymarket international; user rebuilding for Kalshi/Polymarket US elsewhere); 5-min read-only Polymarket book vs option digital log, capped 250/350 MB
- [Venues: Kalshi + Polymarket US only](venue-kalshi-and-polymarket-us-only.md) — never build/run against international Polymarket

## Notes

### aapl-wheel-2sd

Backtested 2026-12-05. Code `research/aapl_wheel/` (fetch.py, backtest.py), data `data/aapl_wheel/`,
out `out/aapl_wheel/wheel_{1,1.5,2}sd.parquet`. Not committed. Sigma = entry-day ATM implied vol
(BS on daily VWAP), stated as a move over the hold; monthly expiries, held to expiry, $0.03/share
haircut, dividends on held shares, idle cash earns 0.

**Results** (AAPL 243.85 → 342.56; B&H + dividends +$10,081):
- 2σ (calls 11–27% OTM, $0.04–0.28 credit): never called away, so no put ever sold; +$10,389,
  i.e. B&H + $308 of premium (~0.6%/yr).
- 1.5σ: called away once, +$9,920 ≈ B&H.
- 1σ: called away twice, one put assignment, +$2,798 — sat in cash/puts through the rally.

**How to apply:** at 2σ a covered call is a lottery ticket sold for pennies; the strategy is just
B&H. Note that the Alpaca contract listing includes adjusted `1AAPL…` symbols that the bars
endpoint rejects. See [[tqqq-put-rules-backtest]], [[state-option-inputs-as-horizon-moves]].

### alert-bursts-are-null

Tested 2026-10-07 (`research/sweep_events/ALERT_BURSTS.md`). A burst of 2+ same-direction
single-leg alerts on one ticker is indistinguishable from a single alert in the underlying at
every window (same timestamp, 60s, 300s, 1800s) and horizon (signal→close, +1, +5 sessions).
At 300s: +0.07% to the close, CI [−0.34%, +0.53%], n=205. MU — the most frequent name, 35
bursts — is flat too.

What is robust: a burst fires **+2.56% above the prior close** where a single alert fires
**−1.81% below** it. The feed repeats itself on names that have already moved. Bursts of 3+
are negative at +1/+5 sessions on the bullish side (−2.9%, −6.0%), CIs touching zero on 40
clusters — noted, underpowered, not tradeable.

**Why:** the prompting observation (MU pairs on 2026-10-07, then +6.9%) was three pairs of
one order printing two strikes on the same millisecond, firing after most of the move.

**How to apply:** do not treat alert repetition as confirmation, and when a pair arrives read
it as one order. Only 14 same-timestamp single-leg bursts exist in 22 months, so any future
version of this question needs the windowed definition.
See [[badge-flow-is-the-live-population]], [[sweep-drift-underlying-null]].

### alert-receipt-times

To answer "when did I get the signal" for a sweep alert, there are two sources
on the droplet (`root@<droplet>`, see [[sweep-alerts-droplet]]):

- **Ledger** `/opt/sweep-alerts/data/sweep_alerts/alerts_<session>.parquet`:
  one row per posted alert, `ts` = the vendor **print** time (ET), not the
  Slack post time. Columns are `LEDGER_COLUMNS` in `sweep_alerts.py`; there is
  no `tradeType` and no post timestamp. The laptop copy under
  `data/sweep_alerts/` only has 2026-09-22 — scp the rest when needed.
- **journalctl -u sweep-alerts.service**: the alert header line
  (`*TICKER* CALL $strike exp ...`) carries the actual post time (box is UTC).
  Retention is short — on 2026-10-01 it only reached back to 2026-09-29.

Measured post latency on 34 alerts (2026-09-29..10-01): median 34 s, p90 58 s,
max 62 s after the print. For sessions the journal has lost, received ≈ `ts` +
34 s and should be labelled as an estimate.


**Why:** the user asked to map closed Robinhood option positions to the alert
time, and the journal had already rotated past most of the week.

**How to apply:** if post times matter going forward, add a `posted` column to
the ledger in `append_ledger` rather than relying on journald.

### alpaca-mcp-setup

Alpaca's official MCP server (`alpaca-mcp-server` v2, FastMCP-based) is installed for this
project in a dedicated venv at `~/.claude/mcp-servers/alpaca-venv` (Python 3.13 — the system
default is 3.14). It is registered in `~/.claude.json` under local scope for
`/Users/kunjshah/Downloads/pxq_stocks` as server name `alpaca`, launched as:

`~/.claude/mcp-servers/alpaca-venv/bin/alpaca-mcp-server --env-file ~/.claude/mcp-servers/alpaca.env`

Credentials live only in `~/.claude/mcp-servers/alpaca.env` (chmod 600, outside the repo):
`ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `ALPACA_PAPER_TRADE=true`. Set as of 2026-09-09 to
**paper trading**, matching the repo's `ALLOW_LIVE_ORDERS=false` guardrail in `.env`.
Optional `ALPACA_TOOLSETS` can restrict which toolsets the server exposes.

`uv`/`uvx` is NOT installed on this machine, which is why the venv approach was used instead
of the README's `uvx alpaca-mcp-server`. Robinhood MCP is also connected on this project
(hosted HTTP, self-authenticating) — see [[robinhood-mcp]].


**2026-11-13:** the key in `alpaca.env` had gone dead (401 on both hosts) while the repo `.env`
still held a working paper key (`ALPACA_API_KEY_ID`). `alpaca.env` now carries that working key;
the old file is `alpaca.env.bak-2026-11-13`. If the MCP tools 401 again, test both files with curl
against paper-api before assuming anything else. See [[paper-trader-sweep-signals]].

### alpaca-news-is-fiscal-ai-batched

As of 2026-12-03 every item from Alpaca's news endpoint (`get_news` / `/v1beta1/news`) has `source: fiscal.ai`, an empty `content` field, and a timestamp at :01 or :31 past the hour. The NTSK Q3 FY27 release (2026-12-02, 4:05 pm ET) appeared on Alpaca at 6:01 pm ET; the same headline hit Quant Data's news feed at 4:06 pm ET.

Quant Data's `qd_get_news_articles` is the Benzinga wire (ids match benzinga.com article ids), with real-time timestamps, per-ticker sentiment, topic tags, and WIIM one-liners. Headlines and metadata only, no bodies, on both the MCP and REST surfaces.

**Why:** The repo's guidance-events work ([[guidance-events-benzinga]]) was built on the Alpaca archive when it was Benzinga-backed. The live feed is a different, slower provider now; the historical archive may still be Benzinga but that has not been re-checked.

**How to apply:** For anything live (position alerts, "why is it moving"), read Quant Data, not Alpaca. For bodies, use the Benzinga API directly or the primary wire (GlobeNewswire/BusinessWire RSS, SEC EDGAR 8-K, see [[sec-edgar-sanctioned]]). Before extending the guidance-events archive forward in time, check the `source` field of the new rows.

### alpaca-option-bars-expired

Confirmed 2026-10-05: `GET data.alpaca.markets/v1beta1/options/bars` returns 15-minute
OHLCV bars for expired contracts across their whole life (836 of 836 contracts in the sweep
trade log came back, 363k bars, 100 symbols per call, ~50 s for the lot). OCC root drops the
dot: `BRK.B` -> `BRKB`. Historical option *quotes* 404 on this plan; bars are trade-based, so
illiquid contracts have gaps. **History starts 2024-01-18**: checked 2026-10-05 with daily
bars on AAPL monthlies — a Jan 2023 contract returns nothing, the 19 Jan 2024 contract has
bars for 18–19 Jan only, the Mar 2024 contract is complete from 19 Jan. Any option backtest
here has at most ~33 monthly expiry cohorts; a paper spanning 2010–2023 cannot be
replicated on Alpaca data (see papers/deep_learning.md section 8). Live `/v1beta1/options/snapshots?feed=indicative` returns
latestQuote, latestTrade, greeks and impliedVolatility. Stock latest trade on `feed=iex`.

**Why:** every exit result before this (stopping.md, SIGNAL_EXITS.md, the Exit Lab) was scored
on Black-Scholes at frozen entry IV and flagged that mark as the largest unmeasured error.

**How to apply:** `research/option_exit/fetch_option_bars.py` caches the bars to
`data/option_exit/option_bars_15min.parquet`; `real_marks.py` builds the real path. Use the
real marks for any option P&L question from now on; the modelled path is only for reconciling
old numbers. See [[exit-signals-real-marks]], [[sweep-exit-lab-dashboard]].

**Trade-based, so bounce.** Any autocorrelation or reversal test on these bars needs a skip day and/or
VWAP prices and an ex-ante liquidity cut; last-trade closes show spurious reversal (t ≈ −4) and a
spurious positive mean on thin names. A deep-ITM leg often stops printing; fill it by put-call parity,
never drop the straddle (that truncates payoffs). Worked example: research/straddle_reversal/.

### alpaca-quote-endpoint-is-iex-only

Discovered 2026-11-02 while legging a pair. `get_stock_latest_quote` on the
Alpaca account returns **IEX-only** single-venue quotes, and `feed="sip"` returns
`403: subscription does not permit querying recent SIP data`.

On wide names the distortion is large enough to destroy a trade. Live example:

| | IEX (what the tool returned) | real NBBO (Robinhood) |
|---|---|---|
| LITE | 749.00 / **780.03** | 750.50 / **751.74** |
| MRVL | **182.55** / 193.50 | **185.69** / 185.80 |

Two consequences:
- A marketable limit against the real touch sits at `new` and looks broken. It is not —
  it fills, just not against the quote the tool showed.
- The **fill engine prices realistically** (both legs filled within a cent of the real
  touch). Only the *quote endpoint* lies. Do not "fix" an unfilled order by chasing the
  IEX ask; that paid-away spread is pure fiction.

**Daily bars from Alpaca are consolidated and correct** — only recent real-time quotes
are gated. So end-of-day scripts are fine; intraday scripts cannot get NBBO at all,
because the Robinhood MCP is not callable from a script.

**Why:** cost a near-miss of half the edge on the LITE/MRVL arb entry.

**How to apply:** price limits off the Robinhood MCP (consolidated), place through
Alpaca. Build trackers off daily bars, not quotes. Extends [[data-routing]]'s
Robinhood-for-live-quotes rule with the specific failure mode.

### ask-minute-exit-model-gate

Tested 2026-10-12 (`research/sweep_events/ask_features.py`, report in
`out/sweep_events/ask_features.txt`). On 957 ASK / dte<14 / single-leg alerts with
20 entry-time features (print, pre-entry tape, name sigma), a HistGradientBoosting
regressor time-split 60/40 shows train rank IC +0.57 and test IC −0.10 (y10) /
−0.01 (y30); the bottom-30% forecasts outperform the top-30% on the test half.
The exit gate proper — in-trade features at minute t (unrealised P&L, MFE/MAE so far,
3-min momentum, off-peak, volume trend) → next 10 min — has test IC −0.01, and exiting on
the first negative forecast (+0.03%) loses to hold-10m (+0.05%) and hold-30m (+0.09%) out
of sample. Univariately, only small ICs (|0.07–0.10|) are stable across halves: pre-entry
momentum (`ret_5`, `ret_15`, `range_pos`) positive, `absdelta` and `minute_of_day`
negative, `is_auct` negative. A ridge on the top-4 features chosen on the training half only gives y30 test IC ~0.10,
top-half forecasts +0.15–0.18% [CI clear of 0] vs bottom half ~0 — an ENTRY filter
(momentum into entry, not an auction fill), not an exit, and about half what full-sample
feature selection showed. Same conclusion as `stopping.md` reached on the option
population: the exit cannot be learned here because there is no continuation value
to learn.

Walk-forward by quarter (`ask_walkforward.py`, 2026-10-12) then removed the entry tilt
too: pooled OOS y30 IC −0.017, taken half −0.04% vs passed (wrong sign), features chosen
churn every quarter; y10 IC +0.07 with taken-minus-passed +0.06% [−0.03, +0.13]. The
dte<5 effect (+0.21% at 30m) is untouched by the filter either way.

**Why:** the forward path after an ASK alert is 50/50 on direction with symmetric
excursions (`ask_hit_rate.py`, `ask_exits.py`); an exit model is a continuation-value
regression and needs conditional drift to fit.

**How to apply:** before any ML exit work on alert flow, rerun the gate (univariate IC
screen on both halves + time-split model read as a policy). Build a model only if a
QUARTERLY WALK-FORWARD (not one split) shows a positive pooled IC, a taken-minus-passed
CI clear of zero, and the same features chosen window after window. One split passed
here and the walk-forward failed. Prefer a 3–6 feature linear model over boosting at
n < 1,000. See
[[alert-bursts-are-null]], [[badge-flow-is-the-live-population]].

### attribution-needs-rolling-betas

`research/fundamentals/attribution.py` splits a move into market beta, sector
excess and own-name residual. Two things were wrong in the first build and are
worth not repeating:

1. **One beta fitted before the window breaks on long windows.** Applied to a
   whole year it is ~18 months stale by the end, and the sector and own terms
   blow up in opposite directions to reconcile to the total — NVDA's 1y read
   `market +28.1 + sector +45.7 + own -47.9` for a +25.9% total. Re-fit daily on
   the prior 120 sessions. Never fit beta over the days being attributed; that is
   circular and defines the residual away.

2. **"Explained share" needs an upper bound.** A share of 2.3 is not "pure
   beta" — it means the factors over-predicted and the name *lagged* its risk
   profile. NVDA returned +25.9% over a year while SMH returned +89.3%, so beta
   implied ~+60% and NVDA underperformed its sector by 63pp. Reading that as "no
   stock story needed" inverts the most important line on the page. Band it with
   `OVERSHOOT = 1.25`.

Also orthogonalise the sector factor to the market (SMH/SPY correlate ~0.8) or
the two contributions stop being separately readable.

**Why:** the user's framing is that a move which is just beta is fine and needs
no explanation — so the attribution has to be trustworthy enough to carry that
verdict.

**How to apply:** see [[fundamentals-engine]]. Sector proxy comes from
`sources.peer_etf`; an unmapped name falls back to SPY, making the sector term
identically zero rather than double-counting the market.

### auto-15-31-dte-null

Replay with live entry mechanics (40 s lag, 3% gap / 4% spread parking, mid limit on 2-4% spreads) and the
live >7 dte exit (0.2σ·√3 target, band after 3 h, 15:50). Calls n=238: current exit −0.2%/lot (t −0.3), 0.3σ·√3
−0.3, 1h 0.2σ −1.0 (t −2.0), hold to 15:50 −1.4. Multi-day (Alpaca daily option VWAP vs fill, no exit spread):
calls +0.1/+1.9/+6.8% at 1/3/10 days but medians −5/−13/−45%, 10-day without the 5 best (AMD×3, DELL, ORCL)
−3.0%, 2025 +25 vs 2026 −1.8. Puts n=176 lose everywhere: current exit −2.6% (t −3.1), 10 days −25% (t −2.75).
Verdict given: no case to widen the AUTO screen past 14 dte. Consistent with [[exit-signals-real-marks]] and
[[sweep-drift-underlying-null]].

Dashboard: https://claude.ai/artifact/RGhramsxFgFcA3xXBHvyuj ("Data" artifact type, one fixed JSON file
dataset `trades` with replay.py/daily.py in its meta, page in the store as files/index.html, side toggle via
dash/params side=C|P). Scripts + data in session c032b9d8 scratchpad d1531/ (pop1531.pkl, intraday.pkl, full.pkl).
Alpaca option bars: OPRA 403 if `end` reaches the current day; dotted tickers (BRK.B) are refused.

**Stock after the print (added 2026-12-06, dataset `stock`, stock.py):** signed (call up / put down = +), from the
last SIP 1-min close at the print. Calls n=277: nothing at any horizon (15m +7bp t 1.2 … 10d +111bp t 1.0, minus
SPY +29bp). Puts n=241: the stock goes UP — 1d −74bp (t −2.1), 10d −271bp (t −2.1), minus SPY −151bp (t −1.4):
mostly the 2025-26 bull market. Page check passed.

**Premium / market cap (added 2026-12-06, dataset `mcap`, mcap2.py):** market cap at the print = Robinhood mcap on
2026-12-04 carried back by split-adjusted closes (the SEC panel's shares are wrong for TSM (ADR, 5x), BMNR, AFRM, QS —
don't use it for market cap). Median $3.94 premium per $1M of cap. Calls: nothing (Spearman −0.04; top fifth worst
under current exit, −3.1%). Puts: top fifth +33% at 10 days vs −32% bottom (t 2.1) but 3 trades (FLR +555%) carry
it — −8.9% without them — and 2026 is +2.3%; high ratio = small volatile names with fat right tails. Not a filter.

**Calls >= $2M, 15-31 dte, placebo test (2026-12-06, placebo.py):** 10-day hold looked like +36% (t 2.1) but matched
placebo calls (same stock, +/-30 sessions, no-print days, same dte and moneyness, daily VWAP both legs; 100 signals,
278 placebos) made +25.5% vs signal +29.1%: paired +4.6 pts, t 0.2; 2025 +47 vs 2026 −24; signal beats its own
placebo 42% of the time; stock move identical (−0.1 pt). The "edge" is owning NVDA/AMD/TSLA calls in that rally,
not the flow. Verdict: don't trade it, as AUTO or as a swing.

### auto-entry-cuts-tape-momentum-bollinger

Run 2026-11-30 ("how can we change the entry points", then "momentum vs bollinger bands").
Population: `out/sweep_events/execution_backtest_2026.parquet`, midlimit variant, 1,004 entered
AUTO trades over 200 sessions, outcome = `ret` under the live target/band/15:50 rules. Scripts in
the session scratchpad (`tape_cut.py`, `mom_bb_cut.py`); features joined from `data/badge_flow`
(print spot = vendor stockPrice) + Alpaca daily/15-min SIP bars (historical is permitted; the last
15 min is not; 15-min bars for 160 tickers need ~0.4 s throttling and page_token pagination or
the rate limit silently drops most tickers).

**Tape at the print** (spot / prior close − 1, signed by direction; "against" = put into an up day):
against >1% n=470 −2.2%/lot, win 55%, band 40%; with >1% n=295 −0.2%, win 68%, band 30%; gap
+2.4%, sign holds in both halves, **clustered t 1.6 → does not clear**. From the OPEN (intraday
only) nothing. Puts worse than calls in every cell (−2.2 vs −0.9). Best cell is break-even: no
entry cut makes the sleeve pay under these exits. Live lots (19 with a spot) say nothing (11-24
calls into −11% days all won, 11-30 puts into +6..9% days lost).

**Momentum vs Bollinger, all null once look-ahead is removed:** 20-day momentum ρ +0.01; 5-day
ρ +0.08 (with >5% +0.1%, against −2.7%, flips in H2, clustered t 0.6); MACD null/inverted; daily
%B breakout-outside +0.1% vs fade-outside −1.35%, clustered t 0.4, "middle of the bands" the worst
cell (−3.2%); intraday 2h / 30m momentum and 20×15-min %B all |ρ| ≤ 0.03, clustered t ≤ 1.2.
**Trap:** sampling the 15-min bar containing the print (its close is up to 15 min AFTER the
print) produced 30-min momentum with/against +8.5%/lot, clustered t 3.6-3.9, ρ +0.18, both halves
agreeing — entirely the leaked post-print move. Use only bars completed before the print plus the
print's spot. A result that strong on this feed is a leak until proven otherwise.

Fade entries (betting back toward the band's middle) have no support anywhere; the momentum side
is weakly better but never clears. `momentum_agrees` in paper_trader.py stays uncalled.

**Shipped 2026-12-01 ("log the tape on each lot and ship it"):** every lot keeps `prev_close`,
`tape_spot`, `tape`, `tape_signed`; a `tape` event at first sight; the bought line says
"tape: NVDA +2.3% on the day, with the call"; `paper_trader.py tape --state state.json` buckets
the closed AUTO lots (with >1% / flat / against) beside the replay's numbers and drops hand-exit
zombies; older lots backfilled at start-up (spot from the session's alert ledger when the lot
never kept one). A log, not a gate — revisit at ~50 AUTO lots with a tape.
See [[winners-vs-losers-nothing-separates]], [[ask-minute-exit-model-gate]],
[[intraday-price-ratio-momentum-null]], [[paper-trader-sweep-signals]].

**Time of day (2026-12-01, "first 3 hours vs the other 5"):** replay first-3h n=702 −1.42%/lot vs
after-12:30 n=304 −1.42%, gap 0.00, clustered t 0.00, halves flip (+0.9 / −0.8). Same mean, different
shape, and the shape is the band's geometry: band = 0.2σ×√(hours to 15:50), so early lots win more
often (63% vs 51%) but a band exit costs −15% vs −10%; late lots exit more at EOD (14%, −4%). Only
positive hour is 14:30-15:30 (+0.5%, n=95): the band barely applies (14% band, 40% EOD) — a band
finding, not a time finding. Live book 21 vs 11 lots: −0.7% vs −1.5%, nothing. Script `tod_cut.py`.

### auto-target-vs-band-backtest

Asked 2026-12-03 ("backtest the target vs band payoff on past lots") after a 3-loss day then a 6-win day.
Population: backtest_execution.py `midlimit` entries on badge flow, exits walked on the Quant Data
quote path at the bid; 2026-01-02..12-02 n=1,029 (reproduces the old −1.40%/lot), 2025 n=287
(quote paths fetched 2026-12-03 into data/quantdata_trades). Scripts: session scratchpad `tvb/tvb.py`,
`tvb/run.py` (not committed).

**Live rule (0.2σ target, 0.2σ·√hours band after 1h/3h):** 2026 −1.47%/lot t −3.3, 2025 −1.04% t −1.5,
pooled −1.37% t −3.6. Win 59-61% vs 65-67% needed; avg win +6..7.5%, avg loss −12..−14%.

- Target vs hold-to-15:50: +2.4 pts in 2026 (t 3.4), only +0.7 in 2025 (t 0.3); pooled +1.9, t 3.1.
- Band: null both years (band exits vs holding +0.4 / −1.6 pts). Band exits sell ~8 pts past the band
  because it only arms after the window, but arming it at entry is worse in both years (pooled −0.69, t −2.4).
- Grid (target 0.1-1.0 x band 0.1-0.8/none x window 0/1/live/3h): every cell negative; bigger targets
  worse; target 0.1 best but +0.2..0.3 pts, t ≤ 1.0. Nothing to ship.
- Puts worse than calls again (2026 −2.45% vs −0.75%).

**How to apply:** the loss is the entry (hold-to-close −3.3%/lot pooled), not the exit shape; don't
re-tune z or the band without new data. See [[auto-entry-cuts-tape-momentum-bollinger]],
[[execution-backtest-mid-limit]], [[paper-trader-sweep-signals]].

**Feature scan, same day ("premium, contracts, IV, DTE — there has to be a pattern"):** 17 print
features (log premium, log contracts, option price, IV, dte, |delta|, OTM%, spread, vol/OI, OI, volume,
theta/price, gamma, sigma_1h, spot, minute) x 2 outcomes (live-rule ret, hold-to-15:50 ret), 2026
quintile edges, session-clustered t, edges reapplied to 2025. 7 of 34 cleared |t|≥2 in 2026 (1.5 by
chance) but only 1 kept its sign in 2025 (minute of day on the hold outcome — mechanical, less decay
left). Contracts (live, Q5−Q1 +4.05%, t 3.3) is contradicted by 2025 (−0.87 ± 1.85). Ridge on all
features: in-sample ρ +0.18 → 2025 ρ +0.02. Puts −1.5 pts vs calls pooled, t −1.9 (the most stable
thing, still not clear). Script `tvb/scan.py`, data `tvb/features.parquet` in that scratchpad.

**DTE cutoffs, 2026-12-05** (asked after the alerter went to 0-14 dte, ISO 0-60). Same 1,273 AUTO
trades, live rule, floor(dte) = calendar days. Cumulative < N: <2 +2.5% (t 0.9, n 63, avg loss −34%,
one 2025 trade), <3 −0.9, <4 −0.6, <7 −0.4 (t −0.5, n 396), <11 −1.0, <15 −1.1 (t −2.0), all −1.3
(t −3.4), ≥15 −1.5 (t −3.8). No cut beats its complement at |t|>1.5 (best <7 +1.3 pts, t 1.4).
The 14-day cap is ~+0.2 pts/lot over 0-60, inside noise. Script `dte_cut.py` in session
c032b9d8 scratchpad, reads tvb/features.parquet.

**DTE x premium, same day.** Premium floors ($1/1.5/2/3/5M) are non-monotone and null on their own
($2M+ vs below +1.1 pts t 1.4; $3M+ no better). The split that matters is right: calls ≥$1.5M <7 dte
+2.55%/lot t 2.2 n 105, positive both 2026 halves (+3.7/+2.0) but 2025 n=5 and 39% MU — drop
MU/AMD/NVDA → +1.5 t 0.8 (a 2026 MU-calls effect, see [[winners-vs-losers-nothing-separates]]).
Puts ≥$1.5M <15 dte −3.4% t −2.8, negative in 2025 (−8.4), 2026 H1 (−1.7), H2 (−3.7): the most
stable cell, i.e. "drop big AUTO puts" is the defensible change. ~100 cells tested. Scripts
`dte_prem.py`, `dte_prem_check.py` in session c032b9d8 scratchpad.

**2025 cannot test short dte (user, 2026-12-05):** single-stock 0-1 dte flow did not exist in 2025
(zero 0dte, one 1dte AUTO trade all year); it starts ~May 2026 (MU, AMD, TSLA). Validate short-dte
cells within 2026 by quarter, not against 2025. By quarter: calls ≥$1.5M <7 dte positive 4/4
(+6.5/+2.8/+1.2/+5.6, t 2.1, n 100), ex-MU still +2.7 t 1.9 n 60 (it dies only when AMD and NVDA go
too). Big puts lose Q2-Q3 (−3.0/−6.8) but are positive in Q4 (+5.7, n 19) — the put loss is a
summer-2026 effect plus 2025 (−8.4 at <15 dte, which 2025 can test). Script `dte_2026.py`.

**SPY link, same day** (SPY 1-min SIP 2025-01..2026-12-03 fetched by month; `spy_link.py`, output
`auto_spy.parquet` in session c032b9d8 scratchpad; pandas 3 datetimes are µs — `.dt.as_unit("ns")`
before comparing with replay ns stamps). Per trade, SPY over the same minutes signed to the trade:
beta ~15% per 1% SPY (40-60 under 7 dte), R² 0.12 live / 0.18 held — SPY explains a minority.
Alpha after SPY: all AUTO −1.08 (t −3.0), puts −1.77 (t −3.4), calls ≥$1.5M <7 dte **+2.69 (t 2.6)**
with SPY flat-to-against over those windows — that cell is not market beta (held to 15:50 it is −2.3,
so the edge is the target exit). Session P&L vs SPY day: book +0.01 (calls +0.2 and puts −0.2 net out).
Cointegration of cumulative P&L with log SPY: none anywhere (EG p 0.6-0.98); level corr −0.76 is a
spurious two-trend correlation. User set AUTO calls back to 0.25 Kelly the same day (deployed).

**Exit alternatives, 2026-12-05** (user: "we need to fix this for auto" re band + 15:50). Target 0.2σ kept;
22 replacements paired vs live (`exit_alts.py`). Live AUTO <15 dte n 710: nothing clears |t| 2 up;
tight fixed stops hurt (−0.2σ from fill −0.91, t −2.0); best is a **60-min time stop** (sell at the bid
at 60 min if no target) +0.37 t 1.5 (2025 +1.0, 26H1 +0.8, 26H2 −0.1), and it is ≥0 in both call cells
(+0.22, +0.33). The two call cells want opposite things: big <7 dte calls gain from NO stop (+1.17
t 2.1, but H1 −0.4/H2 +1.9) while 0-1 dte calls lose −3.5 (t −2.4) without the band. Short time stops
(15-30 min) wreck both call cells. Overnight untestable (quote paths end at the close).

### badge-flow-is-the-live-population

The deployed sweep-alerts unit runs `--golden badge --dte-max 60 --min-oi 2 --exclude SNDK`
at the $1M default floor, so what lands in Slack is the vendor `isGoldenSweep` population —
67% `AUTO`, 22% `MULTI_*_COB`, only 6% `ISO`. `data/sweep_flow/` (from `fetch_flow.py`) is
ISO-only and nearly disjoint from it, so it cannot reproduce a fired alert.
`data/badge_flow/` (`fetch_badge_flow.py`, cached 2024-12-02 onward) is the population that
fired: screening it reproduces the droplet ledger row for row.

**Why:** every pre-2026-10 sweep study scored the ISO population, so their nulls do not
transfer to the alerts the user actually reads.

**How to apply:** any question phrased as "what did my alerts tell me" reads
`data/badge_flow/` and `sweep_alerts.screen(premium_floor=1e6, dte_band=(0,60), min_oi=2,
exclude_tickers=("SNDK",))`. Droplet ledgers at `/opt/sweep-alerts/data/sweep_alerts/`
only go back ~12 sessions, so history has to be reconstructed this way.
See [[quantdata-mcp-setup]], [[sweep-alerts-droplet]], [[golden-sweep-is-ambiguous]],
[[alert-bursts-are-null]].

### bond-offerings-null

Event study on 840 SEC-registered IG bond offerings, 121 large-cap issuers,
2016-01 to 2026-10, $2.92tn (research/bond_offerings, built 2026-10-29). The
announcement is a non-event: day-0 abnormal return −1.0bp (p=0.87), 3-day
+0.5bp (p=0.97). Two of ~91 cells clear p=0.05 where ~5 are expected, and they
point opposite ways.

The trap worth remembering: mega-cap tech deals ≥$10bn show −277bp over t−1..t+1
(p=0.000), and it survives a six-month-local placebo, so it is not just "2025-26
was bad for tech". It dies two other ways — **t+0 is null (−30bp, p=0.50) while
t−1 carries it (−95bp, p=0.049)**, i.e. the move starts before the deal is
public; and the t−1 sign flips across halves (+72bp on 4 deals, −179bp on 8).
All 840 deals give t−1 = −3.6bp (p=0.56), so there is no general
launch-after-a-down-day artefact.

**Why:** this is the same shape as [[play-score-does-not-predict]] and
[[sector-and-factor-cuts-null]] — a small concentrated cut that reverses out of
sample. Decomposing the window day by day is what exposed it; the 3-day CAR
alone looked real.

**How to apply:** do not build anything on bond-issuance announcements. If the
question comes back, the answer is already measured. 30% of deals price within 5
sessions of earnings (blackout then issue), so any such study must exclude them —
Meta's $30bn and $25bn both priced one session after a print and carry −988bp
and −997bp on day 0, which is the earnings reaction, not the bond.
Also: **zero of 840 deals earmark capex** in the prospectus (511 general
corporate purposes, 279 refinancing, 45 acquisition), so a capex-funding filter
has nothing to condition on. Related: [[sec-edgar-sanctioned]],
[[model-universe-excludes-financials-re-utilities]].

### btc-does-not-lead-spy

Tested BTC/USD → SPY lead-lag on Alpaca bars, 2021-01 to 2026-10 (1,446 sessions).
Result: **null**. BTC is a same-time risk proxy, not a lead. Written up in
`research/btc_spy_leadlag/README.md`, code `btc_spy_leadlag.py` (re-running it extends the
sample), report `out/btc_spy_leadlag/leadlag.txt`, panels `data/btc_spy_leadlag/`.

- Session-aligned daily returns (BTC cut 16:00 ET → 16:00 ET so there is no window
  overlap): corr = **+0.39 at lag 0**, and **+0.006 at lag +1** (p=0.81), flat at every
  other lag ±3. Granger BTC→SPY, 5 lags: F=1.13, p=0.34, ΔR²=0.004. Same for QQQ.
- BTC overnight (prior 16:00 ET → 09:00 ET) does predict the SPY gap on its own
  (R²=0.17, t=9.4) — but adding SPY's **own premarket print at 09:00** kills it:
  gap ~ spy_pre alone is R²=0.956, and btc_on's t collapses to +0.96. Nothing is added
  beyond what SPY's own pre-open tape already shows.
- From the open onward there is no signal: SPY open→close ~ btc_on gives t=-1.3 full
  sample, and the by-year betas flip sign (2025 is the only year past |corr|=0.1).
- Tail version is a gap illusion: BTC was down overnight on 68% of SPY's worst-5% days
  (base 48%), but on those days the damage is the gap; conditioning on btc_on < -3%,
  SPY open→close is **+22bp (t=2.3, n=111)** — if anything a small bounce.
- Intraday 15-min RTH (2024-2026): Granger is "significant" in **both** directions
  (p≈1e-5 and 2e-4) with ΔR² ≈ 0.0015 — symmetric microstructure noise, not a lead.

**Why:** the first pass looked like a strong lead (lag+1 corr 0.30, Granger p<1e-6) purely
because the Alpaca BTC **1Day bar is a UTC day**, so a bar tz-converted to ET and
normalised lands on the *prior* ET date and still contains the next US session.
**How to apply:** for any crypto-vs-equity lead-lag, cut the crypto series at 16:00 ET
from hourly/15-min bars; never use the daily crypto bar against a daily equity bar. And
control any overnight-predictor claim with the equity's own premarket print — see
[[sweep-drift-underlying-null]] and [[alert-bursts-are-null]].

### call-signal-replays-dashboard

https://claude.ai/artifact/Afn7tXdbJH3EnBEvcx2r8h — "Call Signal Replays". v1 2026-12-05; v3 2026-12-06.
Tabs: calls ≥$1.5M <7 dte (100, 0.2σ), calls ≥$1M 0-1 dte at 0.2σ (old, 34), and the same 34 at
**0.3σ (live since 2026-12-06, default tab)** with ¼K / 2xK / 2xK-real-fills curves (session-grouped,
$105,449 / $148,340 / $132,212) and the old 0.2σ target drawn faintly on each chart. See [[paper-trader-sweep-signals]].

**Rebuilding:** the Dec-3 tvb pickles and the v1 builder were lost when /private/tmp was wiped. The page's
embedded JSON is the source now: each trade has entry px/t, sigma (σ1h %), window, target. The embedded
`path` is DOWNSAMPLED — replaying exits on it mismatches 23/34. Replay on the full tape instead
(data/quantdata_trades/<session>/<osi>.parquet, ET minutes, `t > entry.t` and `t <= 950`, bid trigger,
band −0.2σ×√hours to 15:50 after `window`, eod = last positive bid): that matches all 34 exactly.

**v4 (2026-12-06): option + real 2x ETF.** Each trade also buys the name's 2x long single-stock ETF (MUU, NVDL, AMDL,
TSLL, INTW, AMZU, FBL, GGLL ... 19 found on Alpaca; none for ZS, SKHY, SPCX) at the option's fill minute and sells at
its exit minute, cash only, priced off the ETF's own SIP 1-min bars (etf.py, etf_hold.json; tracks 2x stock, corr
0.994). Results: calls ≥$1.5M <7 dte $105.5k options → $99.4k with the rest of the account in the ETF; 0-1 dte 0.2σ
flat; 0-1 dte 0.3σ $105.5k → $116.4k (ETF +0.34%/trade, t 1.2, n 32; targets +1.15%, band exits −2.2%). Not a go.
Margin-levered shares (lev/ in session scratchpad) lose too: 0-2 dte 4x $90k.

### cross-sectional-momentum-on-panel

Tested 2026-11-17, written up in `papers/momentum_paper.md` §3-4. 12-1 momentum, one-month
hold, decile long-short on `data/fundamental_ls/panel_monthly.parquet` (full membership,
~2,020 names/month, 117 formation months): equal-weight spread +0.66%/mo (NW t 1.40),
cap-weighted +1.13% (t 1.60), median name +0.33% (t 0.62). Right sign and shape, same sign
in both halves, does not clear t=2. Drop the worst month and it is +0.86% at t 2.04.

July 2026 (formation 2026-06-30): winners decile −17.2% EW / −26.3% VW (MU, AMD, INTC, AMAT,
LRCX, SNDK, MRVL after a mean +411% 12-1 run), losers +5.8% (CRM, NOW, ADBE, ACN, INTU),
spread −23% EW / −36% VW, SPY flat (0.0%) and at its high end-May. Not a Daniel-Moskowitz
bear-rebound crash, so market-state gates would not have caught it.

`papers/momentum_paper.pdf` (Karki & Khadka 2024, bibliometric; citation tables leak
physics/geography "momentum" papers) and `papers/momentum_mean_rev.pdf` (Sim, SMU, Feb 2026)
are both reviews. Neither has a spec.

**Why:** the user drops papers on the `research/paper-replications` branch expecting a
replication; these two cannot be replicated, and the one borrowed claim is already answered.

**How to apply:** if momentum comes up again, do not re-run the plain 12-1 sort; the open
question is a concentration/own-vol gate on the winner leg (the panel holds the July 2026
specimen). Momentum stays a control in the fundamentals book, see [[fundamentals-baseline-findings]]
and [[fundamentals-ls-did-not-pay]].

### cyber-revenue-s-curve

Asked 2026-12-03 "are cyber security stocks in an S curve", the day the NSA post-quantum call sent
the group +15% intraday. Answered from EDGAR companyfacts TTM revenue (15 filers, total-revenue
concepts only; `SalesRevenueGoodsNet` must be excluded or pre-2018 PANW/FTNT revenue is product-only
and fakes an 80-220% jump at the ASC 606 switch) plus Gartner end-user spend.

- Industry (Gartner): $86B 2017 -> $247B 2026, 12.4% CAGR, growth 7-15% every year, no inflection.
- 12 listed names: $15B (2019) -> $49B (Sep 2026), 17.7%/yr; share of Gartner spend 15% -> 20%.
  YoY 16% -> 25% (2022) -> 14% for five quarters (2024-25) -> 20% (26Q3). Logistic K ~2x current
  (sd 0.26x), inflection 2027; curvature t -3.8 but last-8q trend +3.3 pts/yr (t 5.9).
- Big-4 ex PANW (CRWD, FTNT, NET, ZS): 44% (22Q1) -> 20% (25Q3-Q4) -> 24% (26Q3). Logistic K 1.42x,
  r 0.42, inflection 2024.9 implies 12% growth now vs 24% observed: the fitted S broke in 2025.
- Second tier (OKTA, QLYS, VRNS, TENB): 40% -> 12% and flat six quarters, K 1.2x. That one is an S.
- PANW's 30% TTM YoY is CyberArk; NET's 36% is organic and the only true re-acceleration in the sleeve.

**Why:** a logistic fitted to a series still growing 20%+ always puts K just above the current level;
check the fit's implied current growth against the observed one before believing a "top of the S".

**How to apply:** script and TTM parquet in the 2026-12-03 scratchpad (`scurve_rev.py`,
`cyber_ttm_revenue.parquet`); rebuild from `research.fundamental_ls.edgar` + `panel.quarterlise`
with the concept priority Revenues > RevenueFromContractWithCustomer* > SalesRevenueNet. YoY must be
date-aligned, never `shift(4)`, because TTM series have holes. See [[market-context-2026q4]],
[[long-term-stock-sleeve]], [[sec-facts-vary-by-filer]].

### data-audit-2026-10-26

Run 2026-10-26 when Kunj said "im starting to think the data that we are using is not proper
that is why all our tests are bad". Write-up: `research/sweep_events/DATA_AUDIT.md`.

**Verdict: no.** Independent checks: 39/39 sampled prints fall inside Alpaca's 15-min option bars
(prices and timestamps real); 0 duplicate ids and 0 duplicate (ts, contract, price, size) in
36,708 prints; vendor `stockPrice` vs Alpaca **raw** close median 0.62% error with **no** >20%
errors (adjusted has 2.1% — confirms [[sweep-drift-underlying-null]]'s raw rule); earnings dates
match SEC 8-K Item 2.02 filings **93.7% within ±5 days, 88.6% exactly** over 14,646 reports.

**The one real defect: the aggressor-side label is soft.** Where the print price is at or through
the quote the vendor recorded on the same row, the label agrees **100%, zero off-diagonal** — but
**61.9% of prints labelled ASK/BID are priced strictly inside that spread**, so
[[sweep-rule-buy-side-only]]'s "filled at or above the ask" is *observable* on only 38% of the
population it admits (a consolidated sweep's weighted-average price can land inside a re-quoted
NBBO). `research/sweep_events/side_quality.py` tests whether that dilution hides a drift:
**strict buy (981 prints) is −0.005σ / −0.023σ / −0.033σ at 1/5/10 sessions, every CI spanning
zero, both halves; strict minus loose spans zero at every horizon.** Cleaning the label rescues
nothing.

**The argument to reuse:** noise cannot manufacture a t of 11. The same prints give IV/RV t≈11,
the straddle placebo t −2.7/−4.5, guidance IC t 3.7, SPY realised below VIX 85% — strong, stable
volatility readings and zero directional ones. That is a fact about the flow, not the feed.

**How to apply:** when a flow test needs "bought" to be literally true, filter on
`side_quality.label_side()`'s `observed` column, not `tradeSideCode`, and always say which arm
(strict/loose buy/sell) a result came from — every pre-2026-10-26 result in this repo used the
loose version. See [[trade-thesis-is-short-vol]], [[earnings-source-is-robinhood]].

### delisted-tickers-via-document-names

Checked 2026-10-20: Alpaca serves daily bars for delisted symbols by ticker (TWTR to
2022-10-27, ATVI to 2023-10-13, SIVB to 2023-03-09), but `GET /v2/assets?status=inactive`
does not name them — TWTR, ATVI, SIVB, SPLK, PXD, DISH and SGEN are all absent, and SVB
Financial appears only as its CUSIP `78500B403` on OTC, which the bars API rejects. Only
~2,100 inactive assets keep a ticker on NYSE/NASDAQ/AMEX.

What does work: most filers name their inline-XBRL report `<ticker>-<yyyymmdd>.htm`
(`sivb-20221231.htm`, `twtr-20211231.htm`, `dish-20241231x10k.htm`), and the submissions
JSON lists `primaryDocument` per filing. `research/fundamental_ls/universe.py::
ticker_from_documents` reads it off; 9 of 10 known delisted large caps derive (Anadarko's
2018 10-K did not), 22 of 40 random unmapped filers (misses are OTC shells). The frames
API (`Assets/USD/CY<y>Q4I`) enumerates every XBRL filer by the name it used at the time,
including delisted ones, so it is the seed list.

**Why:** survivorship bias in a long/short fundamentals backtest lives in discovery, not
retrieval; the short leg especially needs the names that died.

**How to apply:** `match` stage of `research/fundamental_ls` — derive, reject tickers a
mapped filer owns, confirm by bars inside the filer's reporting window, record
`match_method="document"`. A derived ticker that is wrong (a filer whose document is
literally named `none-…`, or a reused ticker) fails the bars check or lands in
`review_discovery.csv`. See [[sec-edgar-sanctioned]].

### desk-live-test-then-droplet

Agreed 2026-10-26 after the close ("lets test it tomorrow then, if its good we will do it on
droplet"). The test is the **2026-10-27 session**: the localhost loop (`serve.py`, 15 s cadence,
2 s builds, running detached via nohup from the 26th) and the five-minute artifact republish
(session cron job `2db456f4` in the 26th's Claude session, 08:02–15:57 CDT weekdays, publishes
`out/desk/artifact_snapshot.html` when the build is < 10 min old and it is 09:25–16:10 ET).

**What "good" looks like:** today's prints appear on the localhost page within ~30 s of the
tape; the stamps strip stays green (tape/quotes/spots < 10 min); the developing profiles show
up from ~09:45 (SIP embargo) and lag ~15 min; the claude.ai link's banner time advances every
~5 min; no `build failed` lines in the serve log; plays with `today` tags get a plan.

**If good, the droplet build is:** `serve.py` as a systemd service bound to 127.0.0.1:8086
behind the SSH tunnel (the box has no firewall — never 0.0.0.0, see [[flow-dashboard-droplet]]),
Alpaca + Quant Data creds already in `/opt/sweep-alerts/.env` ([[sweep-alerts-droplet]]); a
nightly timer after the close for `fetch_badge_flow.py <today>`, the Cboe VIX pull (`curl -L`),
`timesfm_forecast.py` (needs MLX — Apple silicon only, so on the droplet skip it and let
`vol_model.py` run without the TimesFM column, or ship the forecasts parquet from the Mac) and
`vol_model.py`, in that order and never beside the loop. What the droplet cannot do: the
earnings calendar (Robinhood MCP via Claude) and the artifact republish (needs a Claude
session) — the link stays five-minute live only while a Claude session runs the job.

**Why:** the user read the claude.ai link as "not updating" twice; the localhost page was live
all along. The droplet makes the page always-on; it does not make the link seconds-level.

**How to apply:** tomorrow, read the serve log and `desk.json` stamps before claiming anything;
if the cron job died with the session, re-create it (CronCreate, same prompt) first thing.
See [[premium-desk]], [[load-bars-not-for-live-loops]].

### droplet-disk-full-trader-loses-state

2026-11-23: `/dev/vda1` 24G at 100%, 0 free. 14G is `/root/pxq_sports/data` (kalshi_nfl_lines
1.6G/day, polymarket_us_tape 1G, kalshi_books ~400M/day gz, nfl_props ~210M/day), plus two 2G
swapfiles and 425M of journal. None of it is the stocks work.

What it did to `sweep-paper.service`: `State.save()` and `State.event()` raise OSError, nothing
catches it, systemd restarts after 30 s (counter passed 200), the new process loads the LAST
state.json that saved. Between 09:30 and 10:16 ET no pass completed, so ASML 1420P and ENTG 165C
were skipped "stale". MPWR 1320C was bought at 10:17:45 (pxqsig-f221eba9-in, 1 @ 112.90) but the
fill never persisted; a later instance saw the lot "waiting", dropped it, and the contract sat on
the account unmanaged. The NVDA 150C trim at 09:30 (stage 1) was lost the same way, leaving a
zombie "open qty 68" lot with no position; `_rules` returned silently on a missing position until 2026-12-02, when the hand-exit fix recovered that lost x1 fill (34 @ 19.49) from the account; see [[paper-trader-sweep-signals]].

Journald also lost the lines between Fri 21:00 UTC and Mon 16:14 UTC.

**Why:** the trader assumes disk writes succeed and trusts state.json over the account.

**How to apply:** when the bot's events stop or skips say "stale" for prints it should have seen,
check `df -h` on the droplet first. Any orphan: compare Alpaca positions with
`pxqsig-<id>-in` client ids against lots with status open. Fix candidates (not built): catch
OSError in save/event and keep running; reconcile open positions against lots on start. The
user runs any droplet cleanup and the deploy. See [[sweep-alerts-droplet]],
[[paper-trader-sweep-signals]], [[hedge-starves-options-buying-power]].

### earnings-source-is-robinhood

The sweep log's earnings veto is fed by **Robinhood MCP `get_earnings_calendar`**, not
Massive (whose earnings endpoints are not entitled — see [[massive-mcp-setup]]) and not
Quant Data (which serves no earnings dates at all).

It returns `{date, timing: "am"|"pm", verified}` — `timing` is already the encoding
`build_log.py` uses, and it serves **history** via a negative `days` window.

**Why it is a two-step pull:** the tool is callable from Claude's tool layer but not from
Python, and it answers **market-wide** (~6,000 records per 31-day window, which overflows
the tool-output limit and lands in the session tool-results directory). So: Claude calls
it once per 31-day window across the span, then
`python research/sweep_events/earnings.py <tool-results dir>` folds the dumps into
`data/earnings_dates.parquet`. The parquet is durable; the dumps are session scratch.

**How to apply:** this crosses the [[data-routing]] lane rule (historical → Alpaca) and
Kunj approved it on 2026-09-22 — a calendar is not bars, and Alpaca serves no equivalent.
`earnings.require()` raises on an uncovered symbol, replacing the hand-typed dict's silent
pass. Validation at swap: 170 of 173 hand-typed entries matched exactly; the 3 that
differed were all unconfirmed future dates, and the veto changed on zero of 118 sweeps.

**Staleness, found 2026-10-26:** the store had not been re-pulled since 2026-09-22 and carried the vendor's pre-season placeholders — META showed 28 Oct (unverified) when it had reported on the 21st; AAPL showed 29 Oct against a confirmed 2 Nov; DIS 12 Nov against 17 Nov. Only 6% of future rows were verified. Re-pull before each earnings season: `get_earnings_calendar(start_date=today, days=31, filter=high_market_cap)` plus `days=-31` for the just-reported quarters, save the dumps, then **`earnings.merge(dump_dir)`** — not `ingest()`, which rebuilds the whole store from one directory and throws the rest away. `merge()` keys on (symbol, fiscal_year, quarter) so a moved date replaces the placeholder. The desk ([[premium-desk]]) shows unconfirmed dates in words and weighs them 0.7 as a catalyst.

### execution-backtest-mid-limit

Built 2026-11-23 after the user said "auto is losing because we are entering at terrible prices
compared to the signal" and asked to backtest the ask gate vs working the order at the mid.
`research/quantdata/backtest_execution.py`, note `EXECUTION_BACKTEST.md`, quote paths cached in
`data/quantdata_trades/` (Quant Data unconsolidated flow by OSI: every trade with bid/ask, sub-second
per call, history to at least mid-2025; Alpaca has NO historical option quotes on this account, 404).

Findings: the live loss is the spread round trip, not the move (bid-to-bid +0.7 % on 8 lots, P&L
−5.2 %). Mid limit fills 66 % (trade-through) / 52 % (quote-touch = Alpaca paper's rule), median 79 s,
saves +1.35 %/filled lot (t 7.4), 0.4 % on tight to 3.6 % on >6 % spreads. Ask gate is unobservable
historically (the re-quote leaves no trade); on 20 live lots it parks 7 at −5.6 % mean. Spread gate
(>4 %) alone recovers more $ than the mid limit; not additive. Replay as-run −1.7 %/lot (t −5.6) and
it enters ~2 points too cheap, so live is worse. Exit mix: 55 % target +6.1 %, 37 % band −12.8 %.

**Why:** the trade-carried quote path cannot see the post-sweep re-quote, so any execution
backtest here must be reconciled against live asks before its absolute level is believed.

**How to apply:** recommend option 3 (+ spread gate) for the entry; do not claim it fixes the
sleeve; the user has previously rejected longer holds, so an exit change must be framed as the
band, not the hold. See [[paper-trader-sweep-signals]], [[exit-signals-real-marks]],
[[alpaca-option-bars-expired]].

### exit-lab-configs-parked

On 2026-09-23 the user parked two Sweep Exit Lab exports in `data/exit_lab/`
(PUT_CONFIG: 21 put trades, +$19.3k under TP+100/SL−56; call_params: 3 trades)
rather than discard them — "maybe there is some economic factor behind them".
Notes and the pending mirror test are in `research/sweep_events/exit_lab_configs.md`.

**Why:** both configs were selected in-sample on 16 weeks; the put edge may be the
July 2026 selloff / semis-AI concentration rather than the exit rule.

**How to apply:** when the user returns to exit rules, start from the mirror test
(PUT_CONFIG with swept CALL + BULLISH, 27 trades) and the month/sector split
before treating either config as a strategy. Dashboard: [[sweep-exit-lab-dashboard]].

### exit-signals-real-marks

On 2026-10-05 the exit question was re-asked on traded option bars for all 1,108 simulable
sweep trades (`research/option_exit/REAL_MARKS.md`). Twenty-one unfitted exits on the 436
buy-side trades: every take-profit, time stop, flow exit and stop loses 15–25 points to
holding (hold +19.9%); only IV-crush-20% (+1.9%, fires 15%) and the theta hurdle (+0.8%) do
not hurt, and neither clears zero. Gate 0 fits "never sell" (300%) in 11/12 folds; the LSMC
with the real IV path gains +12% in-sample and loses −13% held out. Exits hurt calls by
30–40 points and help puts by 5–17: the rising tape, not a rule. Median IV change after a
sweep is ~0 for the first week; IV fell 20%+ on only 13% of trades.

**Why:** the P&L is a lottery — 51% expire worthless, 23% make >+100%, top 5% of trades are
142% of P&L — so any early exit sells the tail that pays. There is no post-entry drift, no
IV move and no flow reversal to tell the tail apart.

**How to apply:** the exit for this signal is expiry; size so a 100% loss is survivable.
`research/option_exit/exit_monitor.py` marks positions from Alpaca + Quant Data and posts
exit *signals* to Slack with the §2 record attached (positions declared in
`data/option_exit/positions.json`; the Robinhood MCP is tool-layer only). Each poll is
logged to `exit_monitor_log.parquet` for the forward test. Do not encode "hold calls, cut
puts". `deploy_exit_monitor.sh` ships it to the droplet beside the alerter — not yet run.
See [[alpaca-option-bars-expired]], [[exit-lab-configs-parked]], [[user-lsmc-background]].

### explore-before-asking-scope

When a new data source or tool lands, explore it and report what it actually serves
before asking scoping questions about how to use it. On 2026-09-22 I probed the Quant
Data MCP enough to confirm it worked, then put up a multiple-choice question on backfill
depth and what to do with the existing hand-built log; it was rejected in favour of
"make a notebook exploring the api and how its set up, the data we have access to."

**Why:** The scoping questions were not answerable yet — the right backfill depth depends
on what the feed actually contains, which exploration reveals and a menu cannot. Asking
first spends the user's attention on a decision they have no basis to make.

**How to apply:** Map the surface area, execute against real data, and bring findings and
a recommendation. Ask only where two readings would lead to genuinely different work and
the data cannot settle it. Kunj also reliably asks the system-level question next — what
does this complete, and what is still missing — so answer it unprompted.

### fade-settled-no

Run 2026-10-20, pre-registered in `research/sweep_events/FADE_PREREG.md` before the test,
result in `research/sweep_events/FADE.md`, engine `fade.py`, rows `data/sweep_events/fade.parquet`.
6,894 badged buy-side triggers ≥$1M over 2024-12-02 .. 2026-10-07; 4,107 at |z20|>1.

**FAIL** on the pre-registered bar: `favx − placebo` at h=5 is +0.099σ, clustered CI
[−0.020, +0.221]. Halves agree in sign (+0.120 / +0.077) and ex-top-3 clears (+0.154,
CI [+0.055, +0.280]) — two of three, and the one that failed was the pre-registered statistic.

The conditioning variable works: stretched +0.099σ, all prints +0.042σ, not-stretched −0.047σ.
Reversion shows up only where the hypothesis said it would. Not bounce — formation ends at s0−1,
entry at the s0 close, so skip-1 is built in.

**Why:** the direction the operator trades discretionarily (fade the prior 3-session move, 76% of
October entries, calls after a mean −3.1% move) selects a real effect. It is +0.71% of the
underlying over 5 sessions at a 3.22% median daily sigma. Through a 0.3–0.5 delta option that is
+7–8.5% gross against a 5–10% round-trip spread *before* theta. The instinct is sound; the vehicle
eats it. It is also ~1/10 the size of the premium paid to the seller on the same population.

**How to apply:** do not trade the fade directionally, and do not re-open it without new data.
Keep |z20|>1 at a badged print as a **screen** that orders the §2.1 short-premium queue — that use
needs no significance of its own. See [[trade-thesis-is-short-vol]], [[badge-flow-is-the-live-population]],
[[golden-sweep-is-ambiguous]].

### flow-dashboard-droplet

`research/quantdata/dashboard.py` renders four streams of option flow to one
self-contained HTML page. Built 2026-09-23 at the user's request.

Streams: ISO golden sweeps ($100k), ISO sweeps over $500k, the vendor's
`isUnusual` badge ($250k), and its `isOpeningPosition` badge ($500k).

On the droplet it is rebuilt every 2 minutes by `flow-dashboard.timer` and
served by `flow-web.service` on **127.0.0.1:8085 only**. That box has no
firewall (`ufw` inactive) and already exposes port 8000 publicly, so anything
new there must bind to localhost. Reach it with
`ssh -N -L 8085:127.0.0.1:8085 root@<droplet>`.

**The counting trap:** the unfiltered feed pages out at exactly 20,000 rows, so
downloading everything and filtering locally silently truncates. Every stream is
filtered server-side via `feeds.flagged()`, which is a correctness requirement
rather than an optimisation.

**Deploying a dashboard change (done 2026-10-01 for the spot column):** scp
`dashboard.py` and `test_dashboard.py` to
`/opt/sweep-alerts/research/quantdata/`, then `systemctl start
flow-dashboard.service` for an immediate rebuild; the timer picks it up anyway
within 2 minutes. Ship only those two files: the droplet's `sweep_alerts.py` is
its own deployed version, and the dashboard needs nothing from it beyond
`prepare` and `_fields`. New row columns go on the end of `COLUMNS`, because an
open page keeps polling the sidecar with the column map it booted with.

**Why:** the alerter says when something crosses a line; the user wanted to see
the tape either way.

**How to apply:** see [[golden-sweep-is-ambiguous]] before reporting any golden
sweep count, and [[sweep-alerts-droplet]] for the box's conventions.

### flow-feed-is-quantdata

The "program" that produces the golden sweeps driving the entry signal is **Quant Data** (quantdata.us) — a third-party options order-flow dashboard. Nothing in the pxq_stocks repo reads, stores, or reproduces its output (as of 2026-09-22), and the Robinhood MCP scanner cannot substitute (it exposes only day-level `optionsTotalDayVolume / optionsTotalVolumeAvg`, never individual prints).

**Why:** Established 2026-09-17 while designing the sweep-confirmation gates. I searched the repo for a sweep source and found none — every "sweep" in the codebase is a *parameter* sweep. Knowing the vendor saves re-deriving this and tells you what fields are actually available.

**How to apply:** Trade-type reference is saved at `papers/quantdata_trade_types.md`. Key filter: a golden sweep in the strict sense is an `ISO` (intermarket sweep); `AUTO` is an ordinary electronic fill. Any type containing `COB`, `SPRD`, or `TIED` is multi-leg, so its direction is ambiguous and it should be excluded from the flow gate. Historical sweep prints are not available from Alpaca or Robinhood, but they ARE queryable from Quant Data directly since its MCP server was connected on 2026-09-22 (see [[quantdata-mcp-setup]]), so a sweep-based overlay is no longer forward-test-only — see [[option-expiration-default]] for the related expiration rule.

### fundamentals-baseline-findings

`research/fundamental_ls/BASELINE.md`, built 2026-10-20 on 194,659 name-months (128
month-ends, ~1,500 names a month, ex Financials/Real Estate/Utilities).

- **Works:** ROA, ROE, operating margin (sector-neutral IC 0.022–0.028, t 2.5–2.75);
  earnings yield / EBIT-to-EV / FCF yield (IC ~0.02, t 1.9–2.2, almost all from 2021 on);
  shareholder yield and low net issuance (t 2.4–2.55, the only signals positive in both
  halves). 12m earnings growth: weak in ranks but the best cap-weighted spread (1.2%/mo).
- **Null:** book-to-market (IC −0.004), sales-to-price, accruals, asset growth, the 12m
  changes of ratios; low leverage slightly penalised. Momentum weak and unstable monthly.
- **Size:** t −2.7 against the small-cap premium; median smallest decile 0.16%/mo vs
  1.0% for the largest.
- **Lottery tail:** equal-weight decile spreads are ~0 while median spreads are
  +0.5–1.0%/mo (t 2.3–2.5) — the worst decile's EW mean is the highest in the table
  because a few names return +100% in a month. Shorting it equal-weighted is short the
  lottery.
- **Regime:** 2016–2020 flat to negative, 2020 everything lost, 2021 the best year by far;
  ICs 0.03–0.04 in 2022–26 vs 0.01–0.02 before.
- Clusters: earnings-value ≈ profitability (roi_market = earnings_yield at 0.98; ROA/ROE/
  margin 0.6–0.8); cash-flow yields; payout; asset-based value (the dead one). ~6
  independent bets, not 28.

**Why:** Kunj asked which metrics best predict performance before building a thesis.

**How to apply:** composite from one representative per working cluster (roa or
operating_margin, ebit_to_ev or earnings_yield, shareholder_yield, earnings_growth);
size and momentum as controls; cap-capped weights, a floor on the short leg (no
negative-earnings / bottom-size-quintile shorts), report medians beside means. See
[[model-universe-excludes-financials-re-utilities]].

### fundamentals-engine

Built 2026-09-30. `research/fundamentals/` scores one ticker across growth,
quality, valuation, surprise and news, and splits its price move into market
beta, sector excess and own-name residual. Tear sheet (NVDA + AMD, with a ticker
switcher): https://claude.ai/artifact/S3eRFxnNpY8ponQYzhzWnu

Adding a ticker is the `/fundamentals` skill — the Robinhood lane is MCP-only, so
the agent pulls and the store is the durable artefact. Prices (Alpaca) and news
(Quant Data) are programmatic.

**Why:** the user asked for a fundamental engine that pulls history, weights it,
and explains price movement — explicitly accepting that a move which is just
market beta is fine and needs no story.

**How to apply:** weights live in `score.WEIGHTS`, anchors in `factors.ANCHORS`
— nothing else encodes a preference. Always run `sources.validate(T)` after a
pull; it reconciles SEC `NetIncomeLoss` against the vendor annuals and is the
only guard against hand-transcription error. See
[[sec-facts-vary-by-filer]] and [[attribution-needs-rolling-betas]].

The cross-sectional, point-in-time panel the README said was "deliberately not built here" now lives in `research/fundamental_ls/` (built 2026-10-20, SEC EDGAR lane); its `validate.reconcile_vendor` checks against this engine's vendor annuals for NVDA/AMD. See [[sec-edgar-sanctioned]].

TEM added 2026-11-23 (`research/fundamentals/TEM_RESEARCH.md` is the note). TEM tags
diluted shares in thousands, which divided every reconstructed multiple by 1000;
`valuation.py` now rescales the SEC count against the vendor `shares_outstanding`
when they disagree ~1000x. Its IPO-year share jump also trips the split detector
(false 2-for-1), harmless because it sits outside the valuation window.

### fundamentals-ls-did-not-pay

`research/fundamental_ls/STRATEGY.md`, 2026-10-20. Composite of ROA, EBIT/EV, shareholder
yield and 12m earnings growth (sector-neutral ranks, residualised on size and momentum),
decile long/short, cap-capped weights, short-leg floor (no loss-makers, no bottom size
quintile), 10 bp per side + 1%/yr borrow, 117 months.

- **Net −2.2%/yr, Sharpe −0.21, max DD −35%; gross −0.2%.** Ten constructions span gross
  −4.6% to +2.5% and net −6.6% to +0.8%; only the quarterly hold is above zero net, and
  only by trading less. Tilt ×2 / trust-halving move it ±0.2%.
- Both legs rose 12–14%/yr (SPY 15.1%, Sharpe 1.0); with the floor the short leg's median
  (0.9%/mo) beats the long leg's (0.6%). The baseline's spreads lived in the loss-making
  small pocket; the floor that avoids its 54% drawdown removes the short alpha.
- 2019 and 2020 cost 23 points; 2022 +7.6%, 2026 +9.0%.
- Every long leg has negative alpha vs SPY (−2 to −6%/yr). Book-to-market, the dead-value
  control, is the worst row (net −4.7%, t −1.7) — the framework does discriminate.
- Macro: composite +1.8%/yr when the 10y had risen over the prior quarter vs −8.1% when it
  had fallen (t 1.6; earnings value and payout t 1.9). Two rate cycles; a hypothesis, not a
  test. Credit spread and curve: nothing. High VIX mildly bad.

**Why:** Kunj asked to build the composite and costed backtest after the baseline.

**How to apply:** do not trade an unconditional version. Use the composite as a screen
that avoids the lottery pocket in a long book. The single change that would make the
rates hypothesis testable is price history before 2016 (the fundamentals reach 2010; only
Alpaca's price floor stops it) — a sourcing question. Default to quarterly holding and
rank-weighting in any follow-up. See [[fundamentals-baseline-findings]].

### gics-from-sector-spdr-holdings

GICS is proprietary and none of Alpaca, EDGAR, Massive or Robinhood serve it. The
Robinhood `get_equity_fundamentals` sector is a different taxonomy ("Electronic
Technology", "Health Technology", "Finance"), current names only.

What works (2026-10-20): State Street publishes each Select Sector SPDR's holdings as
xlsx at `https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-<fund>.xlsx`
(XLK, XLF, XLV, XLY, XLP, XLE, XLI, XLB, XLU, XLRE, XLC). Membership is the GICS sector;
the eleven files hold the S&P 500 exactly (503 names). The SPTM (S&P 1500) file has a
`Sector` column but it is blank. Invesco's small-cap sector CSV download returned empty
and Vanguard's holdings endpoint is a JS app, so coverage beyond the S&P 500 is inferred
from SIC: `research/fundamental_ls/gics.py` learns the majority sector per 4/3/2-digit SIC
prefix from the labelled names (leave-one-out accuracy 86% / 65% / 58%), then a
hand-written major-group table. `gics_source` records the tier per name.

**Why:** Kunj asked for GICS mapping first, pointing at SSGA's sector page; the page is
only a sector-to-ETF map, the holdings files are the usable part.

**How to apply:** `python -m research.fundamental_ls gics` refreshes it (needs
`openpyxl`, now in requirements). Use `gics_sector` for the thesis and reporting; for
industry-neutral ranks prefer `ff12` or `gics_source in {ssga, sic4}`. Mortgage REITs
(SIC 6798) land in Real Estate; the map is today's GICS, not point-in-time. See
[[sec-edgar-sanctioned]].

### golden-sweep-is-ambiguous

"Golden sweep" refers to two different populations in the Quant Data feed, and
they barely overlap. Measured 2026-09-22:

- **ISO + SWEEP** — the routing fact, that the order really swept multiple
  exchanges. 322 prints above $100k. This is what the repo means and what
  `sweep_alerts.py` watches.
- **`isGoldenSweep`** — the vendor's own badge. 155 prints, of which **only 3
  were ISO**. 80 were multi-leg `MULTI_AUTO_COB` and 70 were `AUTO`, ordinary
  electronic fills.

The badge also already implies roughly $1M of premium — its smallest print that
session was $1,000,273 — so its count does not change when the premium floor is
lowered below $1M. That is the badge's own threshold, not a filter being
ignored. This looked like an API bug and is not.

**Why:** reporting one when the user means the other would be wrong by a factor
of fifty in either direction.

**The user chose the badge.** On 2026-09-23, after the tradeoff was laid out
twice, they set the live alerter to `--golden badge`. ISO mode was producing
about 1 alert a session; the badge produces about 13. Do not re-litigate it.

The caveat that stands: the badge is 43% `MULTI_*_COB`, which is multi-leg, so
the aggressor side describes one leg rather than the position. Direction is
still assigned to those and is less trustworthy there.

**How to apply:** `--golden` accepts `iso`, `badge` or `both`, and changes only
the `golden` stream. Never let it change `iso500`, which exists as the ISO cut
to compare against. See [[quantdata-sweep-alerts]] and [[flow-feed-is-quantdata]].

### guidance-events-benzinga

Guidance is text in the earnings release, not XBRL, so the panel cannot carry it. Alpaca's
`/v1beta1/news` serves Benzinga's archive from 2016 on the bars credentials (historical
lane), and Benzinga writes guidance as structured one-liners ("X Raises FY18 EPS Guidance
from $A-$B to $C-$D vs $E Est", "X Sees Q1 Sales $A-$B vs $C Est", "Reiterates FY24
Outlook"). `research/fundamental_ls/guidance.py` pulls the three days around each filer's
earnings 8-K (Item 2.02 dates from the cached SEC submissions **plus the older-filings
archives** — the main file holds only the latest 1,000 filings, which for heavy Form-4
filers reaches back ~2 years) and parses verb, metric, period, new/prior range, consensus.

Pilot 2026-10-21, 50 largest S&P 500 names, 2,873 lines / 1,842 company-days
(`GUIDANCE.md`): reaction day raise +0.94 pp vs SPY (t 3.0), cut −1.78 (t −4.0), above
consensus +1.47 (t 5.1), below −1.75. Drift in excess of the names' own +2.9%/60-session
baseline (today's top 50 are survivors): raise −1.0 pp (noise), **cut −3.2 pp (t −2.0)**,
**above consensus +1.7 pp (t 2.6)**, above − below **+2.8 pp (t 2.9)**. Exxon furnishes
results under another 8-K item (1 window); Quant Data news has a Guidance topic but history
starts ~2022; Massive's Benzinga endpoints were not entitled.

Wide sample 2026-10-25 (the pull took 39 h — Alpaca throttles the news endpoint far below
the pilot's pace; it is resumable per symbol): 51,152 lines / 40,015 company-days.
**Equal-weight means are skew-inflated** in a 3,000-name universe (unconditional 60-session
mean +3.4 pp vs median −0.4), so read spreads between opposite groups, not excess over the
baseline. Above − below consensus: +6.1 pp on the day, +0.8 pp over 20 sessions (t 4.9),
+1.9 pp over 60 (t 6.8; median +1.1), positive every year; drift is largest in small caps
(+6.1 pp CAR60 after above-consensus guidance). Raise − cut drift is weaker (+1.1 pp, t 2.2).
Monthly signal (sign of latest guidance vs consensus within 92 days, ~490 names/month):
IC +0.022 raw / +0.020 sector-neutral, t 3.7 / 3.6, hit 69%, +1 minus −1 spread +0.47%/mo
(t 3.5), positive in every year.

**Why:** Kunj asked whether we have guidance-raise data and its price impact.

**How to apply:** use guidance *relative to consensus*, not the verb. **Built and backtested
2026-10-26** (STRATEGY.md "The guidance sleeve"): separate dollar-neutral book, long EVERY
covered name guided above consensus, short those below, equal-weight, 92-day lookback,
monthly → +3.3%/yr net, Sharpe 0.55 (t 2.0), max DD −7.4%, beta 0.04, alpha +2.7% (t 1.6),
positive in 10 of 11 years. **Both refinements from the event study cost money**: the size
rule (long mid/small, short large/mid) raised vol 5.9→8.6% and beta 0.04→0.14 for no alpha —
the small-cap drift is a skew-carried mean; the 1-month lookback tripled turnover to 3.7x/mo
and 5.4%/yr of costs, killing it. The **verb sleeve** (raised vs cut) shows +5.8%/yr Sharpe
0.59 but on 9.8% vol, a 48-name short leg and +21%/yr from 2023-24 alone — concentrated,
not better. Correlation with the fundamentals composite −0.32; 50/50
blend = Sharpe 0.42 at 4.8% vol, but the sleeve carries it, so weight toward the sleeve.
Live: daily poll of Alpaca news → `parse_headline` → next session; droplet + Slack; orders
stay in the Robinhood lane. The same cache holds Benzinga
"Reports … vs … Est" lines = press-release dates for the panel's availability rule. See
[[fundamentals-ls-did-not-pay]].

### hedge-starves-options-buying-power

Found 2026-11-20: three of five channel prints (INTC 56P, MU 650C, PANW 330C) were skipped
"options buying power $12k < $13–16k" because the 15:52 hedge on 2026-11-19 had shorted 308 SPY
($221k, 2.4x the $92k account) against ONE ISO lot (17 NVDA 150C 12-18, delta-equivalent
β 1.82 × Δ 0.48 × 100 × 17 × $147). Verified exactly on the account:
options_buying_power = equity − maintenance_margin (30% on a SPY short) − long option market value.
So a full delta hedge of a Kelly-2x call lot eats ~$65k of a ~$88k account and leaves ~$13k.

`hedge_target()` has no cap against equity and no reserve for the next session's stakes; the
exposure is read off the Alpaca position qty, so manual adds to a lot grow the hedge too.

**Why:** the hedge was built at the user's request (net ISO book at the close) but sized before
KELLY_FRAC went to 2.0; nobody looked at the margin side.

**How to apply:** any "why did the bot skip" question: check options BP first, then the SPY
leg. Fix needs the user's decision (cap the hedge, reserve N stakes of BP, or drop --hedge) and
the user's deploy. See [[paper-trader-sweep-signals]], [[alpaca-mcp-setup]].

### hot-sectors-by-year

Built 2026-12-05: `research/hot_sectors/yearly.py` (`--fetch` refreshes), data `data/hot_sectors/`,
out `out/hot_sectors/{etf_yearly,crypto_yearly,top_stocks}.parquet`. Not committed.
Universe: 11 sector SPDRs, 31 hand-picked sub-sector ETFs, every Alpaca USD crypto pair (10 in 2021,
22 now; history starts 2021-01-01, the first open stands in for the 2020 close), top 10 stocks from
panel membership (>= $300M at prior year-end; 2026 from Alpaca daily since the panel ends 2026-10).

Hottest sector: 2021 Energy +53, 2022 Energy +64, 2023 Tech +56, 2024 Comm +35, 2025 Tech +25,
2026 YTD Energy +43. Sub-sector: XOP, OIH, BLOK/SMH, BLOK/SMH, SIL/GDX (+166/+155), CIBR +56.
BTC: +58, −64, +156, +121, −6, −48 (2026 YTD). Top-10 lists are mostly sub-$2bn names, heavy biotech.

**Large caps only (user, 2026-12-05: "no penny stocks or small caps"):** MIN_CAP $10bn at the prior
year-end. The panel's SEC share counts are wrong on a few names (CCRN 37.5bn shares → "$333bn",
CPK, BEEM, UAN, VRNA ADR ~8×), so a turnover floor (avg daily $ volume ≥ 0.2 bp of cap) drops them;
20 borderline caps checked against Robinhood shares outstanding, all within 5%. Never rank on
panel `market_cap` without that floor.

**SNDK split 8:1 on 2026-11-20** (raw 244 → 102 looks like −58%; adjusted +245%). Always use
adjustment="all" for 2026 SNDK returns. See [[cross-sectional-momentum-on-panel]].

### index-and-macro-csv-sanctioned

Research that needs a **daily index level or a macro series** may fetch it directly from the
series' own publisher over HTTP, rather than routing through Alpaca:

- VIX → `https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv` (daily OHLC back to 1990, follow redirects)
- 10-year UST → `https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10&cosd=YYYY-MM-DD`

**Why:** Alpaca has no index and no macro data at all; Massive's indices *and stocks* aggregate
tiers are not entitled on this account (only `/fed/v1/*` economic endpoints work); the Robinhood
index endpoint returns bars only into the agent's context, not to disk. The `data-routing` skill's
"no vendored price CSVs" rule targets pricing a live order off a scraped quote — a different risk
from reading a published history into a research notebook. Approved by the user 2026-09-26 while
building [[regime-detection-replication]].

**How to apply:** use them for research inputs only, cached under the project's `raw/` directory
and re-fetchable from a script. Never for anything that reaches an order — that stays Robinhood MCP
per `execution/PROTOCOL.md`. Equity bars still always come from Alpaca.

Cboe `VIX_History.csv` answers with a **307** (2026-10-25): `curl` without `-L` saves the redirect page over the CSV and `vol_model.py` then dies on a missing `DATE` column. Use `curl -sSL` or `fetch_data.py` (httpx follows redirects). See [[premium-desk]].

### intraday-price-ratio-momentum-null

Tested 2026-11-17, written up in `research/intraday_momentum/INTRADAY_MOMENTUM.md`. The
2016-2023 cross-section is the 99-name ORB universe (not 173: the archive's other names
are 2026-only), ~2,010 sessions, tercile spreads and rank ICs per session, Newey-West t.

- Raw formula at 11:36 → next 126 min: +2.8 bp (t 3.5), hit 0.54, IC 0.006. All four fixes
  applied: +2.7 bp (t 2.3). Gate inverted: +2.3 bp (t 2.7), so the volume gate adds nothing.
  Score shuffled within day: +0.4 bp (t 0.5), so the engine is clean. No year above +6 bp.
- Afternoon (13:42 → 15:48) and to-close windows are reversal in rank terms (IC −0.02,
  t −5) whatever the fixes; spreads within ±1 bp.
- What little continuation exists sits in the first five minutes' direction, not the
  2-hour ratio: with the RelVol gate, the 09:30→09:35 sign gives +3.5 bp (t 3.2) at 11:36
  and +4.9 bp (t 3.4) at 10:30. Still below the ~4-6 bp a daily long-short round trip costs.
- Time-series slope of forward on score: zero in every window.
- A 43-session 2026 holdout shows +14.5 bp raw / +8.9 all-four with the shuffled control at
  −6.7 bp: sampling noise at that length is ±7 bp, so short intraday samples prove nothing.
- Median |last print − 5-min VWAP| at 11:36 is the bounce yardstick (see the note).

**Why:** the user asked whether the daily 126-day score is "how to measure momentum on the
minute scale", then asked for the four fixes to be built and tested.

**How to apply:** do not re-run price-ratio rankings on minute bars, with or without the
fixes. The per-session marks tables (close, vwap, 5-min VWAP, cumulative volume, realised
variance, printed count at 14 fixed minutes) are kept at `data/intraday_marks/` and rebuild
with `research/intraday_momentum/build_marks.py` (~30 min from the archive). Intraday
continuation in this repo is volume-conditioned opening-range direction
([[momentum-orb-paused]]), not a trailing return. Related: [[cross-sectional-momentum-on-panel]],
[[oversold-reversion-is-null]].

### iso-exits-manual-for-now

2026-11-24 day review: two of six exits were dashboard market orders (random client ids,
no `pxqsig` tag). The user: "asts was an iso and im still working on the exit strat, mu i
shouldnt have interfered". So the ISO ladder in paper_trader.py (+20% half, +40% half of
the rest, hold to expiry, dump under +10% once trimmed, add at 15:45 if down 40%) is a
placeholder the user overrides by hand; the AUTO rules are meant to run untouched.

**Why:** the ISO exit is unsettled. The research says expiry is the best unconditional
exit ([[exit-signals-real-marks]]), but at KELLY_FRAC 2.0 an ISO lot is ~17% of the
account (ASTS 148 × $2.06 = $30.5k on $178k), so holding to expiry risks 17% to zero per
print. The exit question is coupled to the size question.

**How to apply:** in a day review, a manual exit on an ISO lot is expected, not an error;
a manual exit on an AUTO lot is the one to flag, and the user agrees. Since 2026-12-02 a
manual exit is booked from the account's fills at the next poll (leg `hand`, "sold by hand"),
so the state no longer needs checking after one. When the ISO exit comes up, frame it with
the size: size the lot for the hold-to-expiry outcome first, then the ladder is a choice
rather than a sizing patch. See [[paper-trader-sweep-signals]],
[[droplet-disk-full-trader-loses-state]].

2026-11-27: every hand exit left the lot "open" in state.json until expiry, when the trader booked it
at −100 % of the bot's cost (MU 620C 11-24: real +$10, ledger −4,320). **Fixed 2026-12-02**: hand sells
are booked from the account's fills (`hand_exit`), lost bot fills recovered, write-offs rebooked at
start-up; deploy pending the user's `deploy_paper.sh` run. Details in [[paper-trader-sweep-signals]].

The **Exit position** button (since 2026-12-01) still records who pressed; an Alpaca-UI exit is now
booked too, just without a name on it. See [[slack-exit-button]].

### jupyter-python3-kernel-is-anaconda

`~/Library/Jupyter/kernels/python3` is Anaconda (`/opt/anaconda3/bin/python`, pandas 2.x) and
`~/Library/Jupyter/kernels/venv` is a *different* project's venv (`futures_derivatives`). Neither is
`pxq_stocks/.venv`, so `jupyter nbconvert --execute` on a repo notebook with the default
`python3` kernel runs under Anaconda: 12x slower, and on 2026-10-05 it raised a pandas
"Can only compare identically-labeled Series" error that the venv does not.

**Why:** the user-level kernelspec shadows ipykernel's native `python3` resolution, so the
executing Jupyter's own interpreter is never used.

**How to apply:** execute with a kernelspec written to the scratchpad, not to the user's config:

```
mkdir -p $S/jupyter/kernels/pxq && echo '{"argv": ["/Users/kunjshah/Downloads/pxq_stocks/.venv/bin/python", "-m", "ipykernel_launcher", "-f", "{connection_file}"], "display_name": "pxq", "language": "python"}' > $S/jupyter/kernels/pxq/kernel.json
JUPYTER_PATH=$S/jupyter .venv/bin/jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.kernel_name=pxq <nb>
```

Then reset `metadata.kernelspec` to `python3` / "Python 3" so the notebook matches its
siblings, **unless the notebook needs a package only the repo venv has** (timesfm[mlx], for one):
then leave the kernelspec on `pxq` / "Python (pxq_stocks)" (a user-level kernelspec that points at
`.venv/bin/python` exists since 2026-10-13) and guard the setup cell with a `sys.prefix` check, or
the user opens it on Anaconda and hits `ModuleNotFoundError` (happened 2026-10-13 with
`timesfm3`). Related: [[sector-regime-detection]], [[timesfm-vol-model]].

### lite-mrvl-merger-arb-open

MRVL is acquiring LITE at a **fixed 4.5 MRVL per LITE share**, all stock, announced
2026-11-02. Write-up `research/merger_arb/MERGER_ARB.md`, tracker
`python -m research.merger_arb.track`.

**CLOSED 2026-11-13** (the day the sweep paper trader was deployed to the same account):
LITE sold 40 @ 578.44 (-$6,942), MRVL covered 180 @ 151.81 (+$6,318), **net -$624**. Both
legs fell ~20% in eleven sessions; the spread moved against the pair by $624, not the break
scenario. Found in the account's fills during the 2026-11-24 since-inception P&L.

Position as entered (Alpaca **paper** PA3GIPVHZV99): long 40 LITE @ 751.99, short 180 MRVL @
186.91. Ratio exact. **Convergence if it closes: $3,564** (11.85% on the long leg).
Entered at a 10.59% discount after the spread widened back from Friday's 4.88% —
that timing was worth $1,840 and was luck, not analysis.

- Nothing is captured. The deal closes in ~9-15 months; until then the P&L is a mark.
- **The hedge is not a hedge on a break** — LITE falls and MRVL rallies on dilution
  relief, so both legs lose. Break scenario -$14,565 (-15.5% of equity) against +$3,564,
  so **breakeven p(close) = 80.3%**. A 9-11% spread is not a market that believes 80%.
- Options were priced and rejected: LITE and MRVL now carry the *same* IV (the market
  already prices LITE as 4.5 MRVL), the synthetic costs 2.7-8.1% to cross, LITE Jan-2028
  quotes 2-up, and a protective put costs 11.6% of notional for 74 days — more than the
  whole edge. On close OCC restates LITE contracts to deliver 450 MRVL shares, so options
  do not monetize at the event.

**Kill conditions:** discount widens past 15%; a second request or formal challenge
lands; the ratio is renegotiated (trade void, close both legs). Early exit at a 3%
discount banks ~$2,560 of the $3,564 without carrying break risk to the end.

**How to apply:** this is a deal-risk bet held for study, unrelated to the one effect
the research supports ([[trade-thesis-is-short-vol]]). Do not scale it.

### load-bars-not-for-live-loops

Found 2026-10-26 profiling the desk's live loop: a warm `build(live=True)` was 15 s, and 14 s
of it was `load_minutes` -> `load_bars` — `gzip.read1`/`gzip.write` and `DataFrame.xs` on each
name's entire 1-minute cache (META's runs 2016-2026, ~1M rows), re-read and re-written on every
call, and pandas work does not parallelise under the GIL (a thread pool bought nothing; the loop's
cycles were 63-72 s). Fix in `research/desk/build.py`: `_MINUTES[(sym, settled)]` loads the 30
settled sessions once per session through the cache layer; `today_minutes()` pulls today's bars
for every name in ONE `client.stock_bars(symbols, "1Min", ...)` request (SIP, the client caps the
end at the 15-minute embargo). Warm cycle: 2 s.

**Why:** the cache layer is built for research pulls (fetch once, reuse for months), not for a
loop that asks for an unsettled tail every 15 seconds.

**How to apply:** any intraday loop over many names — the flow dashboard, the exit monitor's
daily_stats, future desks — should take settled history through the cache once and today's bars
straight from `AlpacaClient.stock_bars`. See [[premium-desk]], [[alpaca-option-bars-expired]].

### market-context-2026q4

Facts established from the news feed on 2026-12-01 (all after the model's training cutoff):

- NVDA: Jensen Huang resigned as CEO ~2026-11-10 amid an affair controversy, was reinstated ~2026-11-23 (stock +31% that day); congressional hearings the week of 11-30; reports of the US government taking a stake. NVDA fell ~36% from its 2026-10-06 high of $243 to $124.50 on 11-20.
- Anthropic IPO'd on Nasdaq as ANT ~2026-11-19, +27% debut, then traded below IPO price; blamed for draining liquidity from AI names.
- Cerebras (CBRS) IPO'd ~2026-05-12 (52w high $386 on 05-14), lock-up expired ~Nov, low $77.84 on 11-05; Q3 2026 revenue $210.8M (+55%), GAAP EPS −0.67 vs −0.14 est; management guides to tripling revenue in 2027; 2026-12-01 multiyear NVDA disaggregated-inference partnership (+26% day). Robinhood get_financials returns null for CBRS and the 10-Q facts are not indexed; use the press release.
- CrowdStrike agreed to buy Zscaler for ~$43.9B all-stock (~2026-11-20). PANW closed CyberArk in FY26 and bought Applied Compute (11-19); a former executive sued PANW alleging accounting fraud on 2026-11-25.
- AVGO: unconfirmed reports 11-20/22 that Google cuts 2027 orders and bypasses AVGO for HBM (−12% on 11-22); reports FQ4 on 2026-12-09.
- Macro: PCE 3.8%, Q3 GDP +4.3%, market pricing Fed hikes for Dec 2026; new US tariffs on 14 trading partners; "AI credit fears" is the selloff narrative.

- SpaceX IPO'd on Nasdaq as **SPCX** on 2026-06-12 at $135 (~$1.77T), closed day one at $160.95; 52w high $225.64 (06-16), low $104.83 (08-03). The listed entity includes xAI/Grok and X (ticker's "AI platform"). 13.58B shares out, ~4.3B float, ~$1.9T cap at $140 in Dec 2026. In the Nasdaq-100 since late June; S&P 500 refused fast entry (12-month seasoning → eligible June 2027 at the earliest). Q3 2026: revenue $14.6B (+161%), net income $4.4B, reported 10-20.
- SpaceX–Tesla merger talks: special committees disclosed 2026-10-20 (SpaceX: Botha, Glein, advised by MS/GS; Tesla: Denholm, Wilson-Thompson, Hartung, advised by Evercore). Reported all-stock with SpaceX as acquirer, ~$3.5T combined; WSJ 11-29 says could be sealed by year end or soon after. Musk recused, 84% of SpaceX votes vs 20% of Tesla; >50% of all outstanding TSLA shares must approve. Analysts expect a ~20% premium to TSLA. Both companies are Texas-incorporated. See [[spcx-tsla-merger-scenarios]].

**How to apply:** do not reason about these names from pre-cutoff priors; the governance and rate backdrop changed in Nov 2026.

- Cybersecurity 2026 (added 2026-12-03): equal-weight basket of 13 names bottomed 2026-04-10 at −31% YTD, then +173% to 12-03 (+89% YTD vs QQQ +10%); PANW/CRWD/OKTA/TENB/FTNT all more than doubled YTD. Drivers on record: 11-18 outages + DHS Iran/NK cyber warning + PANW FQ1 double beat with FY27 revenue guide raised to $14.52-14.57B; 11-30 "AI research raises fears about internet security" (Anthropic); 12-03 the NSA called for an immediate migration to NIST post-quantum cryptography against AI threats, backed by Amazon/Anthropic/Apple/Cloudflare/Google/Microsoft/OpenAI/Oracle, cyber names +14-16% intraday, bitcoin −12% to 2024 lows. See [[cyber-revenue-s-curve]].

- 2026 macro/political backdrop (web search 2026-12-05, news sources, not primary): US captured Maduro in
  Venezuela 2026-01-03; US/Israel–Iran war from ~2026-03-01, Strait of Hormuz effectively shut (Brent
  ~$60 → $85–110), two-week ceasefire ~04-08, interim peace deal ~06-16/19 with the US blockade lifted,
  friction again in July — this is why XLE is +43% YTD; Kevin Warsh confirmed Fed chair 2026-05-13
  (54–45), Powell stays a governor; FOMC hiked 25 bp on 2026-09-16 (DFF 3.63 → 3.88 confirms);
  midterms 2026-11-03: Democrats took both chambers (House ~228, Senate ~54–44 early count).

### massive-mcp-setup

Massive is a hosted HTTP MCP at `https://mcp.massive.com/`, registered 2026-09-22 under
**local scope** for the pxq_stocks project. Auth is **OAuth 2.0** (issuer
`https://auth.massive.com`, dynamic client registration), so it is set up with `/mcp`
in-session, not with an API key in a config file. Rate limit: **5 calls/min**.

Four tools: `search_endpoints` (find an endpoint first), `call_api` (fetch, with
`store_as` to save a table), `query_data` (SQL over stored tables, SQLite dialect with
FTS5), `workspace`.

**Not entitled on the current plan** — both return `Warning [NOT_ENTITLED]`:
`/benzinga/v1/earnings` and `/tmx/v1/corporate-events`. These are the two purpose-built
earnings/corporate-event calendars, so **Massive cannot supply earnings dates here**;
see [[earnings-source-is-robinhood]]. The Benzinga one is otherwise ideal (date, `time`
as HH:MM:SS EST, `date_status`, `.any_of` on ticker) if the plan is ever upgraded.

**Entitled and useful:** `/stocks/filings/8-K/vX/disclosures` (full text + categorized
taxonomy, searchable via FTS5), `/stocks/taxonomies/vX/disclosures`, financials, income
statements, ratios, float, aggregates/bars. Note the 8-K route does **not** substitute
for an earnings calendar: earnings 8-Ks carry their substance in Exhibit 99.1, not the
filing body, so only 5 of ~180 expected earnings filings are tagged `quarterly_earnings`.

Caveat found in use: `.any_of` and `tertiary_category` filters were silently **ignored**
on `/stocks/filings/8-K/vX/disclosures` — it returned all categories. Verify filters
actually applied rather than trusting the row count; filter in SQL via `store_as` instead.

### meta-raw-minute-cache

`data/alpaca_cache/stocks/1Min/sip_raw/META.csv.gz` is contiguous
**2016-01-04 → 2026-10-23**, 2718 sessions (verified: max gap 4 calendar days,
3.6% shortfall vs business days = holidays). Built 2026-10-25 by restoring the
archive (2016→2023-12-29) and fetching raw 2024-01-01 onward, which `BarCache`
merged in place. META therefore has no 2024 hole, unlike every other symbol in
[[archived-minute-bars]]'s coverage.

The fetch narrowed the sidecar's `start` to 2024-01-01 even though the file
kept 2016+; it was hand-corrected back after verifying contiguity. Left alone
it would have sent every pre-2024 request to Alpaca for data already on disk.

**Why:** levels must be built on **raw** prices. On the 2023-09→12 overlap,
`adjustment="all"` puts META's levels a uniform 88 bp (~$3.00, six bins) below
the prices that actually traded, because of the dividend started in 2024Q1.
Volume is unaffected, and within one session the scaling is uniform, so
relative-distance research survives — but a printed level does not.

**How to apply:** default `adjustment="raw"` for anything that quotes a price
level. Use `all` only for return/relative work. See
[[volume-profile-engine]].

### model-universe-excludes-financials-re-utilities

On 2026-10-20 Kunj decided the fundamentals models ignore Financials, Real Estate,
Utilities and names with no GICS sector, "just because their statements are harder to
interpret" — bank leverage, REIT payout rules and regulated utility returns make their
ratios incomparable with an operating company's.

**Why:** the panel's value and quality items (revenue, gross profit, CFO, leverage) have
different meanings for those sectors; 88% revenue coverage among members is mostly banks
tagging none.

**How to apply:** use `in_model` on `data/fundamental_ls/panel_monthly.parquet`
(`panel.EXCLUDED_SECTORS`), not `is_member` alone, for every factor test and backtest.
Cost: about 1,570 of 2,180 members at the latest month-end remain. Sector labels come from
[[gics-from-sector-spdr-holdings]].

### momentum-orb-paused

Momentum ORB is paused as of 2026-09-22 at the user's request. No launchd job for
it is loaded. All six plists stay on disk in `~/Library/LaunchAgents/`
(`com.orb.*` and `com.momentumorb.*`), so re-arming is `launchctl load`.

The four `com.orb.*` jobs were already unloaded before the pause and nothing had
run since 2026-09-16. The two `com.momentumorb.*` jobs were still loaded and
firing 12 times a day, but they point at
`/Users/kunjshah/Downloads/MomentumOrb/alpaca_scheduled_trader.py`, which does
not exist — a deleted project, not this repo. They failed with exit status 2 on
every fire and were unloaded during the pause.

The Alpaca paper account was flat when it was paused, so no flatten was owed.

**Why:** the user redirected the work to real-time Quant Data golden-sweep
alerts, and asked explicitly that nothing ORB-related appear in the Slack bot.

**How to apply:** keep ORB out of new work here unless the user re-opens it.
See [[quantdata-sweep-alerts]] for what replaced it.

### news-politics-predmkt-thesis

Stated 2026-12-05 after every sector timer (momentum, HMM, fed funds, guidance breadth) came back null:
"news/politics is merging heavier with business than in the past, more than just war", and prediction
markets give the odds of events, or show that a market even exists (e.g. "will AAPL buy AMAT"), so
they can score news.

Test plan agreed in the answer: (A) politics share of company news over time + sector variance in
political-news weeks, from the Benzinga wire via Quant Data (`research/sector_news/`, history starts
2021-01; Alpaca archive 2016+ is the throttled fallback); (B1) daily changes in liquid macro/political
market odds → same-day and lagged sector returns — only a LAG is tradable, simultaneity is "scoring";
(B2) company-market creation as an event study + odds calibration — mostly 2025-26, small n.
Catalog: `research/predmkt/catalog.py` → `data/predmkt/{polymarket,kalshi}_events.parquet` (public
gamma-api.polymarket.com /events and api.elections.kalshi.com /trade-api/v2/events, no auth).
Price history next: Polymarket clob prices-history by token id; Kalshi market candlesticks.

**General-news sector rotation (run 2026-12-05, `research/sector_news/test.py`, out `out/sector_news/`):**
394k Benzinga articles on S&P 500 names 2021-01 → 2026-12 via Quant Data; sentiment is GRADED
(SLIGHTLY/MODERATELY/EXTREMELY_BULLISH/BEARISH, 89% neutral) — scored −3..+3; a POSITIVE/NEGATIVE map
reads all zeros. Primary (tone ex earnings, next week): IC +0.024 t 1.2, top3−bottom3 +0.16%/wk t 1.6,
halves +0.38 / −0.06 (fades). Secondary 4-week tone change: spread +0.51% t 2.4, both halves +; one of 8
cells. Rotation top-3 weekly 15.8% CAGR vs EW 12.6% / SPY 13.3%, MDD −15%, vs EW +3.0%/yr t 1.0.
Stock level next-week IC −0.001 (priced instantly). Suggestive, not tradable.
Levered page https://claude.ai/artifact/9hMLg4iUAKpYjLFPi3HhCU (`levered.py` → `levered.json`): long top-3
1x 17.0% (beta 0.75 to SPY, corr 0.81 — sector ETFs ARE the market; signal-only top3−EW +4.0%/yr, t~1.4),
2x long 27.5% (beta 1.5), L/S 2x each side −2.0%/yr MDD −65% (won only 2022). **Benzinga graded labels died:
no rankable week since 2026-05-15** (31 dead weeks; rule: <6 distinct sector tones → EW / cash).

**Odds as news size (run 2026-12-06, `research/predmkt/score.py`, out `out/predmkt/` incl. report_all.txt,
report_strict.txt, odds_curves.json; page section added to the levered artifact):** 13,208 liquid markets
(5,253 PM ≥$250k, 7,955 Kalshi ≥100k contracts), only 5,932 with daily history (most settled Kalshi
markets return no candles), keyword-mapped to sectors. O1 intensity vs same-week |rel return| +0.036 t 1.5;
O2 tone×size null; O3 continuation null. Strict set (1,023 big US, no price-level/foreign) all null too;
its follow rotation −15.5% NET was mostly costs (full weekly turnover ≈ 0.2%/wk ≈ 10%/yr): gross fade +4.4%
t 0.7, net −5.9%. Keyword mapping is the weak link: price-level (WTI/gas/gold) and IPO-timing markets dominate.
Trap: stacking weekly returns gives index level "date"; join to a ("week","sym") frame cross-joins silently.

Scraping reference (user pointed at "this repo", 2026-12-05; assumed ~/Downloads/pxq_sports-main, the
sports-bot repo, last commit 2026-09-16): `pipelines/kalshi/nfl_history.py` (candlesticks live at
`/series/{series}/markets/{ticker}/candlesticks` — `/markets/{ticker}/candlesticks` 404s; bearer auth
helper), `pipelines/polymarket/recorder.py`. Gamma gotchas hit here: `/events` needs
`Accept-Encoding: gzip` above limit 50 (406) and caps offset at ~2,100 (422) — page `/events/keyset`
with `after_cursor` (`next_cursor` / `cursor` params are ignored).

**Why:** the user also runs live Polymarket and Kalshi bots on the droplet, so they know the venues.
**How to apply:** keep the scoring-vs-trading distinction explicit; see [[sector-momentum-regimes-null]].

**Ticker-level follow-up (2026-12-06, research/predmkt/tickers.py, out/predmkt/report_tickers.txt):** user asked to go ticker-specific;
war → defense/oil, politics harder; Fed cut odds → high-growth and high debt/income stocks.
- Company markets (937 mapped, 59 tickers; price-level/mention/election markets dropped): unsigned |dp| barely tracks |abn ret|
  (rank +0.055); signed same-day t 0.5, next day/5-day null; 951 jumps ≥10pts: D0 +0.09%, D+1..5 −0.05%. Null.
- Mideast-war odds DO score the news same day (oil basket t 8.6, airlines t 5.2, defense t 2.0; oil-price markets similar);
  top-10% days (78, nearly all the 2026 Iran war): D0 oil +1.24%, then D+1 open→close oil −0.37% (t −1.9), airlines −0.48% (t −2.1)
  — partial overreaction, not pre-registered, one war. Other wars (Russia/Taiwan/Venezuela) → defense null.
- Fed dovish score validates vs 10y yield (rank −0.29) but growth-minus-value-growth quintile spread is wrong-signed
  (t −1.5) and debt/income spread null, same day and after. Daily odds stamps are evening; lead tests buy the next open.
- 2026-12-06 "smart hedge" check: the war-day fade as a hedged pair (long airlines / short oil after escalation, flipped on
  de-escalation, next open, 20bp costs) with a CAUSAL expanding-quantile threshold is dead: q80/q90/q95 × 1/3/5-day holds,
  t −1.5 to +1.0, win 43-50%, halves flip sign. The in-sample top-10% result was look-ahead plus one war. Do not revive.

### news-watch-droplet

Built 2026-12-03 as a Slack poster for NVDA NBIS NTSK CBRS NET AVGO PANW; the
`#pxq-news` channel was never created, so nothing ever posted. 2026-12-05 the user
said "i dont want to see the news i think its too noisy but on the back end can we
make a sentiment score and impact score" — so it now only scores.

- `research/quantdata/news_watch.py` (collect is the default; `--post` is the old
  Slack path) + `news_score.py` (stdlib scorer) + `news-watch.service` +
  `deploy_news.sh` (RESET=1 for a clean state). Droplet `/opt/sweep-alerts`, alerter
  venv/.env, 192 MB cap, ~107 MB with pyarrow. Rows go to
  `data/news_watch/scores/YYYY-MM.parquet`; `news_watch.py scores` prints the rollup.
- Sentiment is RULES, not a model (user asked "what model"): structured surprises
  for earnings/guidance/ratings/targets, a frozen headline lexicon for the rest.
  Frozen 2026-12-05 before any return was looked at.
- Impact = per-kind intercept + 0.054·ln(1+prior-24h headline count), in daily σ,
  fit 2024-25 (`data/news_scores/impact_table.json`).
- Evidence in `research/news_scores/REPORT.md`: impact ranks |moves| OOS (2026
  top-decile 1.16σ vs bottom-half 0.63σ, Spearman +0.11); sentiment direction null
  for every kind, same window and next 5 sessions; earnings/guidance levels
  overstated in 2026 (4.2σ fit vs 2.5σ realised).
- An Anthropic key exists only in `/root/pxq_sports/.env` (the sports bots' app);
  not used. An LLM scorer would need the user's own key.

**Paused 2026-12-05** at the user's request ("pause this for now"): `systemctl stop` + `disable` on the droplet; unit file, code, state and scores left in place. The user then added "dont run it like on droplet": do NOT restart it on the droplet; if it is ever resumed, ask where it should run first.

**Why:** the user wants the scores as back-end features, not alerts.

**How to apply:** never re-enable Slack posting without being asked. Do not present
net sentiment as a signal; it is a description of the tape. The consensus caveat
still holds: the wire sees ~17/21 firms on NTSK, 11/26 on NBIS; read per-firm rows,
never the wire mean. Related: [[alpaca-news-is-fiscal-ai-batched]],
[[long-term-stock-sleeve]].

### nvda-quantile-regression

`research/quantile_dist/nvda_qr.py`, write-up `QR.md`. Seven quantiles of log close(t+5)/close(t), 13 features (vol state incl. the HMM, market, location, earnings 8-K in window), walk-forward from 2019, monthly refit, rearranged.

- Full QR pinball 1172 vs 1059 for a zero-mean Gaussian scaled by the HMM one-step vol; NW t −3.2. Vol-only QR 1068, a tie. The location features (1m reversal, 12-1 mom, MA distances) fit NVDA's in-sample drift and it does not carry.
- Gaussian on HMM vol covers 90% exactly; left tail slightly too wide, median too low (zero vs drift). Historical 504-session quantiles are best calibrated and widest.
- Fan from 2026-11-19 close 145.98: 90% range ~123–172 under both conditional models; historical 133–160.

**Why:** the user asked what features a quantile regression on NVDA should use to capture next week's price distribution.

**How to apply:** the distribution of a single name over a week is a scaled symmetric shape; only the scale is predictable and [[spy-hmm-variance-only]] already carries it. Do not add location features. The missing feature family is an implied-vol history on the name. Links: [[sweep-drift-underlying-null]], [[oversold-reversion-is-null]].

### odte-worst-trades-runup

On the 34 calls ≥$1M 0-1 dte (2026, 0.3σ exit) the 5 worst (MU 975C 6/05 −74, MU 942.5C 7/24 −71, NBIS −47,
AAPL −21, MU 922.5C 6/11 −19) were not earnings (0/5), not ABOVE_ASK (0/5), not later-in-day, not bigger
premium. What they share: the stock FELL after entry (−0.8% in 30 min vs +0.6% for winners; SPY −23 bp vs +4)
— i.e. the direction was wrong, which is not knowable at the print. At the print: stock up >0.5% in the prior
30 min (4/5; n=13 avg −7.3% vs +16.4%, both halves same sign), upper half of the day's range (4/5), spread >4%
(3/5 — the live trader already parks those). Cuts were picked after looking (7 tried).

Out-of-sample check on the 87 other calls ≥$1.5M <7 dte (0.2σ): Spearman −0.09, up>0.5% +0.1% vs +0.9% —
same sign, far too small to gate on. Consistent with [[winners-vs-losers-nothing-separates]] ("calls into a
run −0.30σ") and [[auto-entry-cuts-tape-momentum-bollinger]]. Recommendation given: log it on every lot, don't
gate. Scripts: charts/worst5.py, oos_run.py in session c032b9d8 scratchpad (features in odte_features.parquet).

### option-expiration-default

When picking an option expiration and the user hasn't named one, always use the third-Friday monthly. Exception: if the premium on that monthly runs over $3,000 per contract, use the next weekly expiration instead.

**Why:** Stated on 2026-09-17 after I chose the Oct 16 monthly on my own for a HOOD chain, then offered to switch to nearer weeklies (9/25, 10/2) so more strikes would fit the account's buying power. They declined that framing and made the monthly the standing default — cost is the only trigger for going shorter-dated, not budget fit or strike proximity.

**How to apply:** Go straight to the third-Friday monthly that still has real time left — the current month's monthly may be days from expiring, in which case skip to the next one. Quote the premium; only if it exceeds $3,000 per contract, pull the following week's expiration and say why you switched. Don't offer weeklies as an alternative for affordability reasons.

### oversold-reversion-is-null

`research/dislocation/` (built 2026-10-21): rolling market/sector/idio attribution plus extension
z-scores. Calibrated on **S&P 500 members ex-Financials** (1.29M symbol-days, 494 names, 2016-2026)
and on **the top 50 by market cap** within that, after the user asked to drop the broad universe
and all financial firms. Forward return = excess over the same-day cross-section of the same
universe, winsorised 1/99 per date, Fama-MacBeth with Newey-West SEs.

**Verdict: no.**

- S&P 500 ex-fin: **not one `z_idio20` bucket clears |t|=2 in either direction**. Deep tail
  (`< -3`) is +0.098%, t 0.86 at h=5.
- S&P 50 ex-fin: deep tail is 783 name-days over 596 dates, **-0.088%, t -0.37**. Nothing on the
  down side reaches |t|=2.
- Composition (beta-drop vs own-name drop) forecasts nothing: every t inside ±1.4.
- Broad universe (prior build, 4.72M rows): deep tail +0.001% t 0.02; raw-move deep tail
  **-0.264%, t -2.12** — the most extended names keep falling. Stretched-*up* short was the only
  robust effect (t -3.39) and it attenuates to t -1.81 on the S&P 500 ex-fin.
- t0 vs t1 (skip-one) agree to a hundredth of a percent, so none of it is bid-ask bounce.

**Two traps recorded:**
1. **Narrowing the universe cost power, not noise.** Smallest detectable effect at |t|=2 is 0.19%
   (broad) / 0.23% (SP500 ex-fin) / **0.47% (SP50)**, against candidate effects of 0.00-0.17%. The
   S&P 50 tables mean "not measurable here", not "zero".
2. **Membership is a single 2026-10-19 SSGA snapshot**, not point-in-time. Names that fell and never
   recovered left the index and are absent, so the sample is *selected to favour* reversion. A
   negative result survives that; any positive result on this universe needs a PIT constituent list.

**Design fix, 2026-10-21:** the first build had no single-session conditioner (EXT_WINDOWS was
(5,20)), so a name that gapped on its own account in one session read as ~0.0 on z_idio20 — a
20-day window averages one day away. `z_idio1` is now in the panel. It was added *after* a live
GOOG trade worked, so every number from it is post-hoc and needs pre-registration before use.

**Daily gap: settled no.** z_idio1 <= -3, h=1, sp50 ex-fin: buying the gap CLOSE (t0) returns
**-0.146%, t -2.22** — continuation, not reversal, and not a bid-ask artefact (sharing the close
biases the measure *up*, we measure down). Only the skip-a-session entry (t1) is positive
(+0.090%, t 1.55; hit 53.8% with date-clustered hit t 2.25). Hit rate significant, mean not.
Decays monotonically with universe width (top50 +0.090 -> top200 +0.036 -> all ex-fin -0.021);
placebo on non-gap days flat. Needs ~484 more event-dates (~6 yrs) to settle the mean.

**Intraday: CLOSED, failed to replicate.** Pre-registered (PREREG_INTRADAY.md, written before the
fetch) and tested on 451 OOS sessions of 2025-26 minute bars for 50 top-50 ex-fin names: primary
cell **-0.007%, t -0.17** vs in-sample +0.066%. The time-of-day mechanism signature vanished
(in-sample t rose 0.70->3.63 through the session; OOS 1.00, -0.33, 0.01, -1.31, -0.17) and the
halves disagree in sign. Statistics are inconclusive — the OOS 95% CI [-0.087, +0.073] *contains*
the in-sample estimate, difference only 1.66 se (p 0.10) — but the upper bound is +0.026% net per
event on ~65 events/yr, so it is closed on **size**, not significance. See OOS_RESULT.md.

**Methodology lesson, cost me a wasted test:** a date-clustered SE scales with the number of
independent DATES, never with row count. I sized the OOS test on event count (~540 expected) but
events cluster at 2.59 per event-date, so I got 301 dates not 460, se 0.041 not 0.025, and a
realised MDE of 0.082 — *larger than the in-sample effect of 0.066*. The test could not have
confirmed the hypothesis even had it persisted exactly. Also: never pre-register "refuted if
mean <= 0" when the MDE dwarfs the effect; use "refuted if the CI excludes the in-sample estimate",
and check realisable power from the built panel before scoring any outcome.

**Superseded — the old 'still open' framing:** ([[research/dislocation/SINGLE_SESSION.md]]): own-account
intraday drop (cross-sectionally de-meaned, no betas) of 3σ by 14:30 ET, held to the close, returns
**+0.117%, t 3.40, 60.1% hit** on a 5-minute-skip entry — so not bid-ask. Monotone in time of day
(nothing at 10:30, t 0.70), 9/30 cells |t|>2 vs 1.5 expected, all clustered 13:30-14:30. BUT: halves
+0.076 (2016-19) -> +0.041 (2022-23) with se doubling, so recent data is underpowered not contrary;
**2020 genuinely inverts (-0.072, hit 47.3%)** — extreme vol flips reversal to continuation. Only
~65 events/yr on 39 names, ~+0.08% net. Settling test = 2025-26 minute bars (archive has no 2024
and only 14 of these names for 2025+).

**Superseded — the old framing:** `z_idio1 < -3`, h=1, S&P 50 ex-fin — **54.6% hit
rate** (n=1102, 732 dates, +0.090%, t 1.55), the highest in the grid, and the deep tail is the
*best* bucket, the right shape for a dislocation mechanism and the opposite of the z_idio20
ordering. Mega-cap specific: nothing on S&P 500 ex-fin (t -0.69). Underpowered, not refuted.
Caveat on the significant-looking `z_idio1 -2 to -1.25` cell (+0.117%, t 2.20): non-monotone
neighbours and a 49.9% hit rate, so the mean rests on a few big winners. 12/216 sp50 cells cross
|t|=2 vs 10.8 expected.

**No intraday coverage.** Every horizon is close-to-close; buying a session low is a different
object and needs minute bars ([[archived-minute-bars]]).

**One cell worth a pre-registered re-test, nothing more:** a *moderate* idio drop (-2 to -1.25σ, not
deeper) in a mega cap gives +0.170% at h=5 (t 2.81), appearing across five correlated cells. It is
non-monotone (deeper buckets do less, backwards for a dislocation mechanism), the five hits are one
test not five, and 9/144 SP50 cells cross |t|=2 against 7.2 expected.

**Why:** consistent with [[fade-settled-no]] on a different population, and with
[[trade-thesis-is-short-vol]] — the vol risk premium is still the only surviving effect.

**How to apply:** use the attribution as an *explanation* of why a name is down, never as an entry
signal. Quote the bucket from `data/dislocation/base_rates.parquet`; do not re-derive. Financials
and non-members get no verdict by design. Do NOT use `is_member` for an index universe — it costs
31 S&P 500 names (META, CMCSA, EL, SPG) to filer-matching artefacts; use
[[gics-from-sector-spdr-holdings]]. Largest open hole: no earnings conditioning
([[earnings-source-is-robinhood]] covers 2025-10 onward only), so repricings and flow are pooled.

### panel-factor-signs-are-preflipped

`research/fundamental_ls/factors.py` carries a sign column, and three characteristics in
`panel_monthly.parquet` / `baseline_signals.parquet` are stored **multiplied by -1** so that a
HIGH value is always the factor's LONG leg:

| column | stored as | high means |
|---|---|---|
| `size` | **-log(market cap)** | SMALL (verified: corr -1.00 with log mcap; NVDA is the most negative) |
| `asset_growth` | negated | CONSERVATIVE (low actual asset growth) |
| `reversal_1m` | negated | last month's LOSER |

`book_to_market`, `gross_profit_to_assets`, `momentum_12_1`, `earnings_yield`, `roe` and the rest
are +1 and read the obvious way.

**Why:** caught 2026-10-28 in `research/desk/factor_cuts.py` — NVDA appeared in the "small cap"
bucket, which is how the error surfaced. The first version of FACTOR_CUTS.md had the size and
investment legs backwards.

**How to apply:** when sorting on these columns, label the buckets from `factors.py`'s sign
column, never from the column name. See [[fundamentals-baseline-findings]], [[premium-desk]].

### paper-trader-sweep-signals

Built 2026-11-13 ("paper trade pxq-options signals on alpaca"; `#pxq-options-signals` is the
Slack channel the droplet alerter posts to). `research/quantdata/paper_trader.py` +
`sweep-paper.service` + `deploy_paper.sh`; README section "Paper-trading the channel on Alpaca".

Design: it does NOT re-screen Quant Data. It tails the alerter's own ledger
(`alerts_<session>.parquet`, a row iff an alert posted) and buys the exact printed contract.
Buy-side only, no COB, ≤20 min old; AUTO not after 15:30, ISO not after 15:55.

**The rules are the user's, stated 2026-11-13** (replaced my $3k cap / 5-session placeholder):
- Size: Kelly. Measured on buy-side rows of data/dashboard_trades.parquet held to expiry
  (n=299): p=0.36, b=2.34, f*=0.088; KELLY_FRAC = 2.0 since 2026-11-17 pm ("i want to increase size", after full Kelly = 1 contract on $5k names), ~$16k/signal on $93k at a tight gap; the gap scale shrinks it; contracts ROUND to nearest, not floor. The user confirmed the +3% target is on the OPTION bid, not the underlying ("the 3% rule is good"). Badge-only
  subset says 0.20 on n=63 — not used.
- ISO (routing contains "ISO"): join immediately; +20% sell half, +40% sell half of the rest,
  hold the rest to expiry (15:30 on expiry day); once trimmed, dump if back under +10%; no stop
  before the first trim; at 15:45 each session, if down ≥40%, add the original size again.
  MY additions: max 3 adds; one add per session.
- AUTO (AUTO/M2S_AUTO/AUCT), revised again 2026-11-16 ("exit at +3% or within 1 hr not two hr",
  the user wrote "for alpaca" meaning the AUTO route): after the 1-hour window, sell only below a CLOCK-SCALED band = z×σ_1h×√(hours left to 15:50)
  (same z=0.2 as the target; flat 3% unit without σ) — 2026-11-18 "i dont wanna over fit… bands need
  to be dynamic" → "do the first one" (the √time option; the others offered were realised-vol
  widening and a pre-registered quantile review after ~100 lots). Inside the band it waits. 15:50
  closes everything. No stop inside the window. Lots record max_gain AND min_gain with times.
  (11-17/18 versions: hard window sell → red-only → flat 0.2σ band.) Earlier: +5%/+10% half ladder
  over 2h (2026-11-13 pm), momentum test (2026-11-13 am). `momentum_agrees` kept uncalled.
- **AUTO entry since 2026-11-23** ("do 1 and 2 and keep it live", after EXECUTION_BACKTEST.md):
  AUTO lots are a QUARTER of full Kelly (`--auto-kelly 0.25`, ~$3.9k on $178k; I first shipped one
  contract and the user corrected it within minutes: "no dont make it one contract for auto do half
  kelly or a quarter" — a fixed contract count is not a size the user accepts); an AUTO print is skipped at first sight when
  (ask−bid)/mid > 4% (`--spread-max`); on a spread ≥ 2% the entry rests at the mid (nearest tick,
  never above the ask) for the 10-min ENTRY_TIMEOUT and is dropped unfilled (`--mid-min`); under 2%
  it crosses at ask×1.02 as before. ISO untouched (Kelly 2x, crossing). Lots record spread_first,
  spread_entry, entry_style; buy_submitted carries style. Deployed by me 2026-11-23 14:50 ET (the
  deploy script ran without a permission denial this time). Tests: the fixture passes LEGACY kwargs
  (auto_frac=None, spread_max=None, mid_min=None) because the fake quote is 24% wide.
- Price gap (asked 2026-11-17: "measure the difference between the executed signal price and our
  execution price, the closer they are the higher we should scale up, if the mid price is too far
  from the signal price then we should wait"): gap = mid / ledger optionPrice − 1 at first sight;
  full Kelly within 1%, linear to 0 at 3% (min 1 contract), parked beyond 3% and re-checked
  every poll until it returns or the print is 20 min old. ONE-SIDED since 2026-11-17 pm ("make the gap only wait if the mid is above the print"): at or
  below the print = full stake; the symmetric version would have parked NVDA at −3.9% (a winner). My readings: scale never exceeds the Kelly stake; thresholds from one session (MU at
  +5.8% was the worst trade). `gaps` subcommand reads state.json (scp from droplet) and buckets
  outcomes by |fill gap| — the calibration data did not exist before this.
- Big + long-dated override (2026-11-17 "if its this large w long dte then we hold", after asking how
  premium vs daily $ volume is computed): AUTO print with premium ≥ 25 bp of the name's 20-day avg
  daily $ volume AND dte > 14 → routed to the ISO rules (trims/add/hold to expiry). Thresholds are
  mine (--big-bp, --big-dte): TTWO 71 bp/3 dte stays a day trade, BIDU 69 bp/59 dte qualifies, rest
  < 7 bp. `prem_bp` is stored on every lot. This is the only longer-hold the user accepted:
- Longer hold for dte > 14 was built 2026-11-17 and REMOVED the same day ("i dont like the longer
  hold idea"); the evidence agreed (4 of 5 such lots lower a day later). Do not re-propose it.
- Sizing look 2026-11-17 (n=12, anecdotal): the two worst lots (TTWO, BIDU) were the two whose
  premium was largest vs the underlying's 20-day $ volume (~70 bp vs <7 bp for the rest); lots
  where the sweep was ~100% of the contract's day volume lost 3 of 4; >14 dte lots −875 vs −31.
- Polling cut 2026-11-17 ("cut the polling to 15s and 5s"): alerter unit --interval 15 (was 60, edited
  by deploy_paper.sh via sed, backup beside the unit), trader --interval 5. Measured lag print→order
  was 10–65 s (median ~40); the gap decomposition showed drift in the first minute (+2–4% on fast
  movers) and the re-quoted ask after a sweep (+4–6%) as the gap's sources, not impact or fills.
- Close summary (2026-11-17 "on the slack channel after market closes i want a paper total PNL
  table"): posted on the open→closed transition of the loop, once a session (meta.summary_session);
  per-lot P&L + day realised/open/total + running total. `summary --session D --post` re-posts.
- AUTO target is σ-scaled since 2026-11-18 ("okay im conviced you can build this function" after a
  plan-mode walkthrough): target = z × σ_1h, z=0.2 since 2026-11-18 pm ("make it 0.2 sigma take profit as well"; 0.25 for one session) (--z), σ_1h = spot×IV×√(60/(252×390))×|Δ|/entry;
  snapshot IV/Δ/spot at fill → ledger print values → flat 3% fallback. Window stays 1h (user's
  choice). Replay on 15 lots could not separate z from fixed 3%; the case is consistency. Lots now
  record max_gain (best bid gain in the hold) so future replays are exact; replay_target.py is the
  trade-bar approximation (BIDU/DELL 11-17 show its two failure modes).
- Exposure + hedge (asked 2026-11-13 "should we beta hedge each position with spy?" → my answer:
  not per position, not AUTO; net ISO book at the close; user said build it): at 15:52 the ISO
  book's β×Δ×100×qty×spot net/gross is logged and posted; `--hedge` (on in the unit) rebalances
  SPY shares to −net/SPY once a session, ≥5-share changes, floor $10k, flattens when empty,
  `pxqhedge-<session>-<n>` ids, report shows the leg separately. Betas from data/spy_betas.parquet
  (refresh with research/sweep_events/spy_betas.py; deploy_paper.sh ships it).
- Gains are the LIVE BID / Alpaca avg_entry_price (changed 2026-11-16 at the user's request after the
  day review): Alpaca marks option positions at the last trade, which on thin contracts sat still while
  the bid passed two exit levels (AMZN 250C: 17 trades all day, +10% print never trimmed). Fallback to
  unrealized_plpc only with no bid. First live session 2026-11-16: 6 AUTO calls, 7 lots, −$666 (−3% of
  $21.9k deployed), 6 of 7 closed on the window not the target; fills within ~1.5% of the indicative touch.

Hardcoded to paper-api; refuses non-`PK` keys. `report` rebuilds the book from
`pxqsig-<id>-<leg>` client ids (in, add1.., x1, x2..), so it runs anywhere.

**Deploy:** `bash research/quantdata/deploy_paper.sh` scp's to
`/opt/sweep-alerts/research/quantdata/paper_trader.py` (+ unit, betas) and restarts the service.
ssh needs the passphrase-locked key in the launchd agent (the only agent on the Mac). 2026-11-26/27
the agent was empty twice after the user ran ssh-add — a passphrase prompt needs a real terminal; the
user's own `deploy_paper.sh` run in Terminal loaded it (AddKeysToAgent + UseKeychain are in
~/.ssh/config), after which I can ssh/deploy with the sandbox off. Live state:
`/opt/sweep-alerts/data/paper_trades/state.json` (NOT data/paper_trader/); journal timestamps are UTC. Never run a Mac copy and the droplet unit
together: separate state.json files, both would buy the same print.

Credentials: `~/.claude/mcp-servers/alpaca.env` held a DEAD key (401 on both hosts); replaced
2026-11-13 with the working paper key from the repo `.env` (backup `alpaca.env.bak-2026-11-13`).
No OPRA agreement on this account: options quotes are the `indicative` feed only.
See [[sweep-alerts-droplet]], [[quantdata-sweep-alerts]], [[sweep-rule-buy-side-only]],
[[alpaca-mcp-setup]], [[exit-signals-real-marks]].

ISO exits are manual while the user works out the strategy; AUTO is hands-off: see [[iso-exits-manual-for-now]] (2026-11-24).

**Market vol log (built 2026-11-25, "keep track of the volatility each day as we trade";
deployed 2026-11-27 14:08 ET by the user; the first `market:` line and `vol_log` row land at the
2026-11-30 close — the restart came after the 11-27 half-day summary):** `Trader.market_vol()`
runs inside `daily_summary` at the close and stores per session in `state.meta["vol_log"]`:
SPY day return, 5- and 20-session realised vol (annualised %), and `iv30` = mean indicative IV
of the ATM SPY call+put on the first monthly ≥ 21 days out (`spy_iv_symbols`; the droplet has
no VIX feed). The summary gains a `market: SPY −0.50% · RV5 49% · RV20 32% · IV30 23%` line.
`paper_trader.py vol --state <state.json>` tables every session's P&L beside SPY / RV5 / RV20
/ IV30 / VIX (SPY and VIX backfilled from Alpaca bars and the Cboe csv for sessions before the
log; IV30 cannot be backfilled) and prints Spearman rank correlations once 10 sessions exist.
Finding so far in [[sweep-returns-vs-vol]].

**2026-11-25 session (7 channel prints after the COB filter):** DELL 275C filled, sold on the
1h band at −19 % and the call closed +25 % above the entry; NVDA 144C 0dte bought at ONE
contract (gap scale: mid 2–3 % over the print at first sight → the 1-contract floor), +$9,
then the call went +150 % in 40 min; AVGO 322.5P band exit −9 %, flat after; CRCL 50C rested
at the mid 10 min, dropped, flat after; SPCX 115P/117P not ordered (spread gate or gap park —
the log would say) and both fell >80 % by the close; MSFT 495P at 14:27 SKIPPED BY THE SPREAD GATE (journal: `spread 10.1% of mid, over 4%`;
the state's events did not carry the skip, the journal did — read the journal before suspecting a
crash) and the put closed +28 %. The trader was alive all day; disk 64 % used on 11-27.

**Week rule (2026-11-25; deployed 2026-11-27 14:08 ET, banner `AUTO over 7 dte: 3h window,
target and band × √3`):** an AUTO lot with dte > LONG_DTE (7, `--long-dte`)
keeps the σ target and band but on a LONG_WINDOW_H unit (3 h, `--long-window`): no band before
3 h, and unit = z × σ_1h × √3, so target and band are both 1.7x wider. One knob; the loosening
follows from it. Lot records `window_h`; entry posts "📅 … over a week out — 3h window, target
and band × √3". History of the ask: "if the dte is greater than a week, we hold the position
for longer than an hour despite the sigma move" → I offered the ISO ladder (recommended),
hold-to-close, multi-session; the user picked hold-to-close; I built it; the user then
corrected "no i want the sigma rule to exit but loosen it" → rebuilt as above. The 3 h is my
number, not fitted (DELL 275C 12/18 that day: band −19 % at 10:48 under 1 h, +25 % at the
close). The 2026-11-17 "i dont like the longer hold idea" was about overnight holds and still
stands against those; this is same-session. Legacy AUTO exit tests pin `long_dte=99` in the
fixture (the test print is 11 dte).

**Hand exits are booked from the account's fills (found 2026-11-27, fixed 2026-12-02 "fix the
zombie booking so hand exits get recorded"):** until then `_rules` with no position returned without
acting while the contract lived, then at `session > expiry` closed the lot from the bot's own fills
only, i.e. −100 % of cost. MU 620C 11-25 (hand-sold 11-24 for a real +$10) was booked −4,320 on 11-27;
NVDA 150C, ASTS 22P and MU 727.5C 12-02 were "open" with nothing held. The fix: `Alpaca.fills(symbol,
after)` reads every filled order on the contract since first sight (the orders endpoint accepts the
full OCC symbol in `symbols`); `Trader._reconcile` books a sell without our client id as leg `hand` /
"sold by hand" (`hand_exit` event), closing what the signal bought oldest-first and NO MORE than that;
a pxqsig fill the state lost (the 11-23 crash loop: NVDA's x1 trim of 34 @ 19.49 never reached
state.json) is recovered under its own leg (`fill_recovered`); a hand BUY is counted (`hand_buy`) and
never booked — the rules still manage whatever the account holds, as before. Runs in `_rules` when
the position is gone or smaller than the fills say (throttled to once a minute per lot,
`reconciled_at`), on an Exit press with no position, and once at start-up (`reconcile_book`) over
open lots with no position and closed lots with no sell fill; a repaired write-off posts `rebooked`
with old/new P&L and moves realised P&L into the right `vol_log` row. `_sold` was split so
`_book_sell` is the one place a sell fill lands; fills now carry the Alpaca order id. Rehearsed
read-only on the 12-02 droplet state: NVDA +45,428 (x1 recovered; the user's own 34 @ 2.80 → 15.40
round trip is NOT the lot's), ASTS +4,440, MU 620C −4,320 → +10, MU 727.5C +195, vol_log 12-01
realised 185 → 380, since-start 43,381. 119 tests. **Deploy was blocked by the permission classifier
on 2026-12-02 12:45 ET** — the user runs `bash research/quantdata/deploy_paper.sh`; backups
`paper_trader.py.bak-20261202` and `state.json.bak-20261202` sit beside the originals on the droplet.
Convention to keep: the account is the record; a "gone" write-off now means expired.

**Spread park + execution log (2026-11-30, "build it with the execution log and ship"):** the
first-sight spread skip became a park like the gap park (`_wait_on` returns "spread" | "gap" |
None; `wait_on`/`spread_last` on the lot; drop reason names the blocker). Trigger: ANT 99P 12-04
$3.0M at 11:09 skipped at 6.6 % wide 8 s after the print, 2.7 % at 15 min, put +3.4 % then; MSFT
495P 11-25 the same (+28 % by the close). Execution log: orders keep bid/ask/mid at submit; `_exec`
at the fill records vs_touch / vs_mid / vs_touch_fill / secs (Alpaca `filled_at`, `parse_ts`
handles 9-digit fractions) on `lot["exec"]` + an `exec` event + a channel clause ("vs ask 3.84
at submit: +1.6%, filled in 36 s"); quote tape per poll in `tape_<session>.jsonl` beside the
state (one line per poll per quoted lot — watch disk; events.jsonl already grows); lot keeps
`best_ask` (entry window) / `best_bid` (hold). `paper_trader.py exec --state` tables fills, $ cost
vs touch, median secs by side/style, hindsight vs best touch. The user asked for this on
2026-11-30 ("each execution we do i want you to analyze the best ask we can buy and the best bid
we can sell it … optimizing execution at the time and point"); I recommended log first, no
placement change until ~30 fills — placement rules unchanged. AMZN 257.5C 11-30 was the worked
example: $80 of a $300 gain vs the touch at submit, drift not spread. 88 tests.

## Tape on each lot (2026-12-01)
`_tape_at_print` runs at first sight (print spot / last SIP daily close before the session − 1,
signed by direction), logged and never gated; `backfill_tape` at start-up fills old lots (reads
`alerts_<session>.parquet` on the droplet for a missing spot; `_prev_close` looks back to the
lot's session, not just 6 bars). `tape` subcommand. First read on the 39 droplet lots: 4 with /
1 flat / 13 against among the closed AUTO lots, hand-exit zombie excluded. See
[[auto-entry-cuts-tape-momentum-bollinger]].

**AUTO sizing split by right (2026-12-04, live):** AUTO calls at ½ Kelly (AUTO_CALL_KELLY_FRAC,
`--auto-call-kelly`), AUTO puts stay ¼ (AUTO_KELLY_FRAC, `--auto-kelly`); ISO unchanged at 2×.
User: "for calls do 1/2 kelly for puts u can stick to 1/4". Stakes are on total account equity
(Alpaca `equity`, open lots included), each lot sized independently — no netting of open lots,
only the options-BP check caps stacking. At $182.7k: calls $7.9k, puts $3.95k, ISO $31.6k.

**0.3σ shadow (2026-12-06):** AUTO calls < 2 dte carry `lot["shadow"]`, a logged-not-traded 0.3σ target (same band, same 15:50 close) that keeps watching the bid after the live 0.2σ sale; Also logs 2x full Kelly size (`qty_kelly`, `cost_kelly`, `pnl_kelly`) so the report shows dollars at 2xK for both exits. `paper_trader.py shadow` tables shadow vs live. Deployed 2026-12-06, not committed. Replay said +3.3 pts/lot on 34 in-sample trades. The user asked for this as a forward test before changing the target.
**Kelly multiples on that cell (2026 replay, real fills, 0.3σ):** 1x $116k, 5x $177k but bootstrap P(<$50k) 3.5%, 10x $130k with 23% P(<$50k); at 0.2σ, 10x loses money. The cell's own growth-optimal f is ~0.36-0.67 in sample, so 5x the book Kelly ≈ full Kelly on an in-sample edge.

**0.3σ is LIVE on 0-1 dte AUTO calls (2026-12-06 evening):** SHORT_CALL_Z 0.3 for AUTO calls < 2 dte, band stays on the 0.2σ unit (`band_pct`), size still ¼ Kelly. The shadow flipped: it now logs the old 0.2σ exit + 2x Kelly dollars; `shadow` report shows 0.2σ vs 0.3σ either way round. Agreed plan: ¼K until ~30 live trades, then 1x if 0.3σ beats 0.2σ by 2+ pts/lot with MU < half, 2x only if it holds. Deployed; not committed. STRATEGY_RULES.md in research/quantdata is the team-facing rules readme (posted to Slack thread 1796592708.550359).
**Entry book + run-up logs (2026-12-06):** `BookRecorder` (own thread + client) writes top of book (bp/bs/bx, ap/as/ax — indicative feed; no depth exists for options and OPRA is not signed: 403) every 1 s from each buy's submit to 125 s after the fill → `data/paper_trades/book_<session>.jsonl`; `depth` subcommand. Every lot also logs `runup_30m` and `range_pos` at first sight (IEX minute bars), shown in `tape`. All on the droplet only; nothing syncs to the Mac. Deployed, not committed.
**AUTO puts 0-7 dte only (2026-12-06):** `AUTO_PUT_DTE_MAX = 7`; AUTO puts over 7 dte are skipped in `consider` (AUTO calls still to the alerter's 14; ISO untouched; the alerter still posts them). From the 8-14 dte replay (353 entries): no exit variant clears noise — 0.3σ·√3 hurts calls (−0.94 pt), band at 1h vs 3h ≈ 0; puts −1.8 to −2.5%/lot under all. Deployed; not committed.

### play-score-does-not-predict

Run 2026-10-28 when Kunj asked to backtest stocks scoring 90+ over 3 months.
`research/desk/score_backtest.py`, write-up `research/desk/SCORE_BACKTEST.md`,
rows in `out/desk/score_backtest.parquet`. 628 buy-side prints, 105 names, 2026-07-28..10-27,
score replayed point-in-time (news and skew terms neutralised, stated in the docstring).

**The score does not separate outcomes.** Spearman with the 5-session move **−0.027** (10-session
−0.047); **+0.008 in H1, −0.047 in H2**; the top quartile underperformed the bottom quartile in
BOTH halves. Buckets are non-monotone and the 0–60 cell beats three of the four above it.
**90+ is 7 prints in 4 names across 5 ticker-weeks**, four of them MU inside its October slide
(mean r5 −8.29%; ex-MU, n=3, −0.71%) — too rare to measure, not a result.

**The profile edge — the centre of the user's thesis — does nothing here:** at an edge +1.17%
(51% hit) vs **+1.47% (53%) for prints with no edge in reach**; edge component correlation +0.003.
By setup nothing clears the sample's own +1.06%/51% drift. Every component correlates ≤ 0, with
technicals the most negative (−0.115), the same direction as [[fade-settled-no]] and MA_GRID §4.

**Why the null is decisive:** the test was IN-SAMPLE — the weights were set 2026-10-26 while
looking at this period — so a positive would only have been the floor for a real test. It is also
measured on the stock; the trade is a long option, which adds theta and IV, so the option version
is strictly worse.

**How to apply:** the desk's plays panel now says "tested, does not predict — read as a
checklist"; do not re-present the score as a ranking or propose reweighting it (six components
each ≈ 0 cannot be reweighted into one that works). Rescuing the setup needs a different
conditioning variable. See [[premium-desk]], [[data-audit-2026-10-26]], [[trade-thesis-is-short-vol]].

### polymarket-vs-options-arb

Built 2026-12-06 at the user's ask (strategy combining stocks and prediction markets; "build A, start with NVDA and SPX").
Code research/predmkt/optarb.py (fetch + panel + report), data data/predmkt/optarb/, panel out/predmkt/optarb_panel.parquet,
report out/predmkt/report_optarb.txt.

- 3,469 resolved markets, 50k market-hours, 286 dates. P_opt = skew-corrected digital from a volume-weighted quadratic IV smile
  on the same hour's OTM option VWAPs (NVDA expiries only on some weekdays; SPY daily). PM vs P_opt corr 0.95.
- Options are closer to the outcome on the strike ladders (Brier 0.100 vs 0.111 NVDA, 0.071 vs 0.092 SPY, t 6-7);
  on SPX/SPY up-or-down the PM is as good or better and the trade is ~null (t 1-1.6). The ladders are where it lives.
- First hour a ladder market's |PM − P_opt| ≥ X, buy the side options call cheap, hold to the close:
  ≥10c: 1,906 trades (9.5/day), +17.9c at 3c half-spread + fee, +9.8c (t 7) entering 1h late; ≥5c +6.6c at 1h delay.
  PM closes only ~16% of the gap per hour; 55% of signals had an unchanged PM price for 4h (stale but still pays after delay).
- Live books 2026-12-06: ladder spreads 4-13c, top-of-book $1-$300, median $9 within 5c of mid; feesEnabled, taker-only
  rate 0.05 (× p(1−p)), makers pay none + 25% rebate. Historical PM series is one price (mid vs last unknown).

**How to apply:** this is the first real edge in the prediction-market work; constraint is capacity, not signal.
Forward logger LIVE since 2026-12-07 ([[predmkt-logger-droplet]]); then maker quoting around P_opt with a stock delta hedge.
Related [[news-politics-predmkt-thesis]], [[predmkt-calibration-edge]], [[alpaca-quote-endpoint-is-iex-only]].

### predmkt-calibration-edge

User direction 2026-12-06: the edge must live inside prediction markets (new, retail still learning); SPY condor archived.
Code research/predmkt/{calibration,kalshi_ba,calib_exec}.py; reports out/predmkt/report_calibration.txt, report_calib_exec.txt.

- Sample: markets with daily history from the news/ticker pulls (leans liquid politics/econ/company/war), Friday 00:00 UTC
  snapshots, last 2 days before close dropped, one snapshot per market (first Friday in the zone) for the trade tests.
- Opposite of textbook favourite-longshot: mid-favourites overpriced, 10-35c slightly underpriced.
- Mid-price Kalshi favourites looked −15c but much of that was wide quotes (WTI brackets); re-run at ask / 1−bid + taker fee.
- Tradeable (PM ≥$100k vol, 1c half-spread; Kalshi bid/ask + fee): buy No on 65-95c: 1,344 mkts, +5.8c, ROI +24%, t 1.8,
  halves +6.5/+5.2c, quarters since 2024 positive 11/12; median hold 34 days. Buy Yes 10-35c: +0.9c, t 3.5 but halves −1.1/+2.9,
  negative every quarter until 2025Q4 — unstable, not a lead.
- Polymarket history is one price series (spread assumed); sample selection leans on keywords + final volume.

**How to apply:** the favourite fade is the lead to pre-register forward; check concentration in multi-outcome "by date" events first.
Related [[news-politics-predmkt-thesis]].

### predmkt-logger-droplet

Deployed 2026-12-07 04:17 UTC at the user's ask ("only if it wont interfere ... or overload anything"). Source
research/predmkt/live_logger.py (self-contained, stdlib + pandas/numpy/pyarrow from the system python); on the box
/opt/predmkt-logger/live_logger.py, output /opt/predmkt-logger/data/<ET date>.parquet (~1.5 MB/day).

- Every 300 s while Alpaca's clock says open; sleeps 10 min otherwise. Markets rediscovered hourly from gamma tags
  `stocks`/`equities` (NVDA/SPY close-above + finish-week ladders, NVDA/SPY/SPX up-or-down as control), resolving ≤7 days out.
- Logs top-5 book levels, P_opt (smile from indicative chain mids, priced at the live IEX trade), executable edges
  incl. the 0.05×p(1−p) taker fee, and chain quote age (indicative feed lag is MEASURED here, unknown before).
- Unit: EnvironmentFile=/opt/premium-desk/.env (shared paper key), MemoryHigh 250M / MemoryMax 350M, Nice 15, CPUWeight 10,
  IO idle, Restart=always. Measured 4 s / 162 MB peak per cycle; box had 1.5 GB available at install.
- Redeploy: scp the file to /opt/predmkt-logger/ && systemctl restart predmkt-logger.

**How to apply:** after ~2-4 weeks, score logged signals against outcomes at the logged ask/bid (no assumed spread).
See [[polymarket-vs-options-arb]], [[premium-desk-on-droplet]] (box constraints).

**2026-12-07: stopped and disabled** at the user's instruction ("dont use polymarket international"). Unit file and code
left at /etc/systemd/system/predmkt-logger.service and /opt/predmkt-logger (no data recorded). The user will build the
recorder for Kalshi / Polymarket US in another repo from research/predmkt/OPTIONS_ANCHORED_STRATEGY.md.

### premium-desk-on-droplet

Deployed 2026-10-29 at the user's request ("push the premium desk ontop the droplet").
`/opt/premium-desk`, unit **`premium-desk.service`**, serving **127.0.0.1:8086** behind
`ssh -N -L 8086:127.0.0.1:8086 root@<droplet>`. Separate from `/opt/sweep-alerts`;
**its own venv** so the live alerter's is untouched. `.env` mode 600 with the Alpaca PAPER keys,
the Quant Data key and `DESK_PROFILE_SESSIONS=20`.

**Two things the old plan ([[desk-live-test-then-droplet]]) had wrong, found on the box:**
the droplet had **no Alpaca credentials** (only Quant Data + Slack), and it had **none of
`backtest/` or the research subpackages** — only quantdata and sweep_events. Both had to be
shipped. Alpaca creds resolve from `~/.claude/mcp-servers/alpaca.env`, not `.env`.

**The memory decision.** The box runs eight live Polymarket bots with real capital and was
already swapping (3.7 of 4 GB). A desk build peaks ~404 MB. So the unit is capped —
`MemoryHigh=550M`, `MemoryMax=750M`, `Nice=10`, `CPUWeight=20`, `IOSchedulingClass=idle`,
`Restart=always` — so the kernel kills the DESK, never a bot. Measured in the unit: 508 MB peak,
42 s cold, **5 s warm** at a 60 s cadence. `load_bars` gunzips a symbol's entire minute history
before slicing, so the peak is transient decompression ([[load-bars-not-for-live-loops]]).

**Still Mac-only:** the earnings calendar (Robinhood MCP), TimesFM (MLX/Apple silicon) and so
`vol_model.parquet`, and the artifact republish (needs a Claude session). Those artefacts are
rsynced from the Mac and the page's stamps strip shows their age. The badge cache self-heals via
`fill_badge_cache`.

**2026-10-29, the user's standing decision: the droplet is the only live surface.** The
five-minute artifact republish job was cancelled at their instruction ("stop updating on the
artifact put the updates on droplet" / "stop asking me to update the artifact"). The claude.ai
link is now a FROZEN snapshot carrying a banner with the tunnel command; do not republish it or
re-create a republish cron unless they ask. The Mac's `serve.py` loop was also stopped — it held
port 8086, which the tunnel needs, so running both blocks `ssh -L 8086:...`.

**The tunnel is a LaunchAgent** (2026-10-30): `com.pxq.desktunnel`, plist versioned at
`research/desk/com.pxq.desktunnel.plist`, installed to `~/Library/LaunchAgents/`, `KeepAlive` so
it reopens after sleep, a dropped link or a droplet reboot; log `/tmp/pxq-desk-tunnel.log`.
It uses the `pxq-droplet` host in the new `~/.ssh/config`.

**Auth gotcha:** `~/.ssh/id_ed25519` is PASSPHRASE-PROTECTED and the passphrase is NOT in the
login Keychain, so agentless auth fails. The LaunchAgent works anyway because launchd exposes
`SSH_AUTH_SOCK` to gui-domain jobs and the agent holds the key — but that **breaks after a Mac
reboot** until `ssh-add --apple-use-keychain ~/.ssh/id_ed25519` is completed (the user started it
2026-10-30 but did not finish entering the passphrase). `~/.ssh/config` already carries
`UseKeychain yes` / `AddKeysToAgent yes`, so once the Keychain entry exists it survives reboots.

**Blocked, deliberately:** installing a dedicated passphrase-less key into the droplet's
`authorized_keys` (restricted to `permitopen="127.0.0.1:8086"`) was denied by the auto-mode
classifier as unauthorized persistence. Do not retry it without the user asking — the Keychain
route reuses the existing key and touches nothing remote.

**Tunnel wedge, found 2026-11-10.** The LaunchAgent's ssh sat 17 h with a TCP connection ESTABLISHED
but no local 8086 listener and nothing logged: stuck in the SSH banner exchange. Cause: the box has
no fail2ban and sshd's `MaxStartups 10:30:100` is kept full by root-login bot scans every few
minutes, so new connections are randomly dropped (109 "kex_exchange_identification: Connection
reset" lines in `/tmp/pxq-desk-tunnel.log`) and one got accepted at TCP level and starved.
`ServerAliveInterval` only runs after a session is up, so it never fired and KeepAlive saw a
"running" process. Fix applied to BOTH plist copies: `-o ConnectTimeout=20` in the ssh args, so a
starved handshake dies in 20 s and KeepAlive retries. Reload with `launchctl bootout gui/$(id -u)/com.pxq.desktunnel
&& launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.pxq.desktunnel.plist`. The lasting fix
(not done) is fail2ban on the droplet. A 10 s curl on `desk.json` (~680 KB) through the tunnel is too
short; use 60 s before concluding the link is dead.

**Lane refresh procedure (done 2026-11-10; the Mac-only lanes had sat at Oct 26-28):** pull
`get_earnings_calendar` (+31 and -31 days, high_market_cap), copy the two dumps to a scratch dir,
`earnings.merge(dir)`; `curl -sSL` the Cboe CSV over `research/regime_detection/raw/vix_history.csv`;
`timesfm_forecast.py` (~12 s daily extension) then `vol_model.py` (~10 s); rsync the four files
(`data/earnings_dates.parquet`, `data/sweep_events/{vol_model,timesfm_forecasts}.parquet`, the VIX csv)
into `/opt/premium-desk` and `systemctl restart premium-desk` (14 s warm). `calendar_age_days` reads
-1 right after a copy because the box is UTC and the stamp subtracts naive ET from naive UTC; it is
cosmetic. The guidance lane (`python -m research.fundamental_ls.guidance --universe model`) was NOT
refreshed and still dates from 2026-10-26. The `com.pxq.voloos` 16:40 job failed 2026-11-09 on an
Alpaca DNS error from the Mac, not a code fault.

**How to apply:** redeploy with `rsync -az research/desk root@...:/opt/premium-desk/research/ &&
systemctl restart premium-desk`. Never bind anything on that box to 0.0.0.0
([[flow-dashboard-droplet]] — no firewall, 8000 already public). See [[premium-desk]].

**Alpaca key, 2026-12-05.** The desk's own paper key (`PKZE…`) died around
2026-11-13 (401 on data, paper and live) and the desk silently served 11-13 data
for three weeks. Fixed by copying the paper trader's pair from
`/opt/sweep-alerts/.env.alpaca-paper` into `/opt/premium-desk/.env` (old file at
`.env.bak-2026-12-05`). The two services now share one key: regenerating the
paper keys breaks both. A failed build leaves the old page up with no alert.

### premium-desk

https://claude.ai/artifact/NXKHhjDhZkjrUy8r82d7Zt — `research/desk/build.py` + `page.html`;
republish `out/desk/index.html` to that URL after `python research/desk/build.py`. Artifact-only
by the user's choice (the droplet option was offered and declined), rebuilt on request.

**The frame is the user's, not the research's.** First built 2026-10-25 around the
short-premium thesis; on 2026-10-26 the user said that was wrong: "the things that matter
here are volume profile, and sweeps, and then catalyst. if there is a sweep that is near the
edge of a volume profile i want to take the trade" — plus "help me know when to sell vs hold
an option", "give me recommendations on plays that look good", and VIX/IV/skew as "the risks
and how heavy the IV is". Rebuilt (v2) as: Plays (one card per name+direction, scored and
ranked, with a plan), Risk gauge, Prints, the Name (profile with every level, stop and target
drawn; IV rank, 25Δ skew, term; catalysts; panel rank; technicals), Lots (HOLD/TRIM/SELL with
the exit rules' records). The honest line is kept on the plays panel: a sweep at a profile
edge is **untested**, not refuted.

Choices worth not re-deriving: edges are levels that existed before the print (prior VA
edges/high/low, naked POCs, 20-session composite VA); POCs are magnets/targets, not edges;
the print's own developing VA is context only — including it made 40/42 prints "at an edge".
At ≤ 0.25 ATR, near ≤ 0.6; stop 0.5 ATR through the edge (0.25 for breakouts). Buy-side only
is a play ([[sweep-rule-buy-side-only]]); house expiry per [[option-expiration-default]].
Score weights are judgement (sweep 20 / edge 30 / tech 15 / fund 15 / catalyst 10 / cost 10).
Term structure must be session-dated; fundamentals rank comes from the cross-sectional panel
(14/22 names), not the two-ticker tear sheet.

**Live (added 2026-10-26 after "ensure all data is accurate and updates in real time"):**
`research/desk/serve.py` rebuilds every 90 s in market hours and serves 127.0.0.1:8086; the
page polls `desk.json` and re-renders in place; a stamps strip shows each lane's "as of" and
goes amber past its cadence. Today's prints come live from Quant Data, spots from Alpaca IEX,
today's profile from the unsettled minute tail (marked developing, never an edge), slow lanes
(IV/skew/news) cached 30 min. What cannot be live: the earnings calendar (MCP only), the vol
model/VIX (daily), the panel (monthly). The artifact is a snapshot, republished every five minutes in market hours by a session cron
job (2026-10-26, after the user twice read the link as 'not updating'; the loop writes
`out/desk/artifact.html`, the job copies it to `artifact_snapshot.html` — the loop rewrites the
first, which broke a publish mid-copy — and publishes with `url`). Warm cycle is 2 s after the
load_bars fix ([[load-bars-not-for-live-loops]]); the loop runs detached with nohup. The
droplet option (always-on) was not deployed — offer it if the user wants it running when the
Mac is closed.

**Why:** the user trades this setup discretionarily and wants the four systems to confirm or
veto it in one place, and wants the cost of the option stated — not a different trade.

**Changed 2026-11-01 at the user's instruction** ("only do the last 3 days of flow, and the edge
and the score should be updating real time not daily"): the print window default is **3 sessions**
(`build(n_sessions=3)`, both CLIs), and the edge, the plan, the play gate and the score are
recomputed **every cycle against the live spot** — payload key `edge` is now the LIVE edge,
`edge_print` keeps the geometry at the moment the sweep fired (the page shows both on the name
panel, "At the print" / "Now"). Consequence to expect: the plays list rotates intraday and a print
that had no edge when it fired can become a play, and vice versa. Levels and ATR14 stay
settled-session (they cannot change intraday; today's developing VA is never an edge), so what
actually moves the score is spot, the option spread, and the 30-min IV-rank/skew lane.

**Added 2026-11-02** ("if i click on a scorecard i want to see the line of the stocks price moving
and calculations as to how the score is being calculated"): the plan card now opens with a price line
(`names.<T>.path` -- 5-minute RTH closes over the window, one subpath per session, levels + print dots
drawn on it) and the score is rendered as its arithmetic from `score.derivation`, which `score_print`
emits (rule in words, each term and its contribution, raw x weight = points, total). Do not re-derive
the score in JS -- the page only renders what Python computed.

**Bursts SCORED (2026-11-02, the user's call, over the stated objection).** `WEIGHTS` is now
sweep 16 / edge 24 / **burst 20** / tech 12 / fund 12 / catalyst 8 / cost 8 — the old six rescaled
by 0.8 so the total stays /100. Raw burst = agreement units (bought 1, sold `BURST_SOLD` 0.5, self
included) / (`BURST_FULL` 4 - 1), capped 1, +0.25 at `BURST_PREMIUM` $5M. Same name AND direction
inside `CLUSTER_MIN` 15 min. It is a component, never a gate. Scoring now happens in a SECOND PASS
after all rows exist, because the term needs its siblings. The page and the evidence state plainly
that this contradicts [[alert-bursts-are-null]] and that SCORE_BACKTEST.md tested the six-component
score, not this one. MU 2026-11-02 is the worked example: 3 BEAR prints / $4.93M / 12 min but only
1 bought, so 0.33 raw = 6.7 pts.

**Bursts shown, not scored (2026-11-02).** `build.py` tags each print with `cluster` — the prints
in the same name and direction inside `CLUSTER_MIN` (15) minutes, with their summed premium, the
span, and how many were BOUGHT — and `score.siblings` is now set for every row, not only plays.
The page shows a "Burst" chip reading "scores nothing" plus a note citing
[[alert-bursts-are-null]]. Asked about MU's three bearish prints in 12 minutes on 2026-11-02:
2 of the 3 were SOLD calls, and MU had already fallen 3.1% from the open before the first one.

**Reduced to a readout 2026-11-02** ("i should be able to see the score for the print, how strong
the print is, our technical sentence framing, von tharp and iv, and volume profile and options
volume etc. make it simple"): `readout(p)` renders the play as EIGHT chips — score, print strength,
volume profile (the live edge), technicals, Tharp market type, IV, option volume, reward/risk —
used by both the play card and the name panel. The card is now header + one setup sentence + the
chips. On the panel the detail rows and the score arithmetic are closed `<details>`, and every
secondary card (risk gauge, Tharp, catalysts, fundamentals, technicals, session profile) is a
`foldCard`: heading + one line of numbers, body closed. Do not re-add a prose line that a chip
already states.

**Prose collapsed 2026-11-02** ("still there is to much text on the page"): every evidence
paragraph and long caption is now a CLOSED `<details class="ev">` (the `note()` helper, plus
wrappers around the static `#ev-*` ids); play cards lost the score-breakdown and since-the-print
detail lines; the plan card's rows no longer repeat what the tiles say. Nothing was deleted — the
honest caveats are one click away. When adding a panel: one-line caption, evidence in a note, no
row that repeats a tile.

**Name panel re-ordered 2026-11-02** ("move the chart with prior sweeps to the bottom ... make it
easy to analyze"): plan card = setup sentence, then a `planTiles` strip of the six decision numbers
(edge distance, entry, stop, target, R:R, cost, since-the-print; green/red outline), then the detail
rows, then the score arithmetic. The chart and `priorSweeps` moved OUT of the narrow column into a
full-width `recordCard` at the foot of the panel — the D0..D5 columns do not fit in the column.
Prior sweeps come from `D.tracker` filtered to the ticker, so they span 25 sessions, not the 3-day
print window.

**Tharp overlay added 2026-11-02** ("also overlay von tharp model for regime detection"):
`tharp_panel` / `tharp_block` in build.py label each name and SPY via
`research/tharp_regime/tharp.classify`, on their OWN daily history from `THARP_START` 2018 —
the ATR% percentile needs 500 ranked days after a 100-day ATR, so the desk's 2024-09 panel
returns an empty frame (that is the trap if this is ever re-plumbed). Surfaces: a tape tile,
a ribbon on the price line and the 20-session chart, a name card. It feeds NOTHING in the
score, and the page says why ([[tharp-market-type-inverted]], [[sweep-regime-cut]]) — the only
live use is the sideways band being the richer vol-premium cell.

**COB routing removed 2026-11-10** ("multi-auto-cob is terrible flow remove it from premum desk"):
`build.EXCLUDE_TRADE_TYPES = ("COB",)` and `drop_trade_types()` run after `A.screen` in both
`screened()` and `screened_counts()`, substring-matching `tradeType`, so MULTI_AUTO_COB,
TIED_MULTI_AUTO_COB and MULTI_AUCT_COB all go. It was 49% of badge prints and 55% of badge premium
over the prior 60 sessions, and 4 of the 6 plays on 2026-11-10. The page caption shows "ex routing
COB". The ALERTER still posts COB prints (its `--trade-type` flag is keep-only); if the user wants
Slack to match, run it with `--trade-type AUTO ISO AUCT`. Consequence: the plays list and the
per-session count chart both shrink by about half.

**Superseded 2026-10-29:** the artifact is frozen and the live desk runs on the droplet —
see [[premium-desk-on-droplet]]. Do not restart the artifact republish job.

**How to apply:** when the user says "plays", "sell vs hold", or "is this technically /
fundamentally right", read this page's fields. Do not reframe it as short vol again. Run
`vol_model.py` before `build.py`, never concurrently. The earnings calendar is only as fresh
as its last MCP pull ([[earnings-source-is-robinhood]]). See [[volume-profile-engine]],
[[badge-flow-is-the-live-population]], [[trade-thesis-is-short-vol]] (the research view,
which the page cites but is not built around).

### print-impact-decomposition

Can the flow be predicted before it comes? Measured on cached Quant Data tapes (they start 1 min
before each print) + Alpaca SIP 1-min stock bars, 579 badge prints 2025-26 with both.

- Option mid from the minute before the print: +3.0% at +2m (t 12), +4.5% at +10m, +6.2% at +60m
  (median +2.4/+2.7/+2.3% — the 60m mean is tail-driven). Same in 2025 and 2026.
- Delta+gamma of the stock move explains 72% (+2m), 80% (+10m), all of it by +60m. Stock in the
  bought direction: +0.13% at 2m (69% of prints positive), +0.19% at 10m, +0.36% at 60m, t 5-7, both
  years. Residual IV/impact bump +0.8-0.9% at 2-10m, gone by 60m (−1.1%).
- Pre-print stock run-up vs 5 random same-name same-session minutes: +0.16% over 30 min (t 2.0
  pooled, 1.4 each year). Calls chase (+0.32% before), puts fade (stock up 0.15% before put buys).
  So the stock does not telegraph the print — the move comes after.
- Caveat: minute bars — the "+2m" window holds up to 59 s before the print. Not reconciled with
  [[sweep-drift-underlying-null]] (that is 5 sessions; this is intraday and may revert).

**Why it matters:** the paper trader enters ~40 s after the print ([[alert-receipt-times]] +34 s
median), after most of the 2-min jump, then pays the spread — why AUTO loses
([[auto-target-vs-band-backtest]]). **Next (offered, not run):** seconds-level stock trades from
alert receipt time → +60m, i.e. is the stock move still there to buy when the alert lands.
Scripts: scratchpad test1.py / stockbars.py (session 153bf165, not committed).

**Follow-up run 2026-12-04 (tick-level, 1,993 prints, Alpaca SIP trades at instants):** stock moves
+9.4 bp in the bought direction print→+34 s (t 12.7, both years) — gone before the alert lands. From
alert receipt: +2.4 bp at 2m, +4.6 bp at 10m (t 2.7; 2025 alone −0.8, does not replicate), +9.3 bp at
60m (median 1.7 — tail), 0 to 15:55 (−8.4 vs control). Excess over same-name random minutes ≈ +5 bp
at 10m, about a stock round-trip cost. **Settled: no tradeable stock leg after the alert.** The only
remaining avenue is the contract's own pre-print tape (test 2, not run). Script test1b.py / ticks.py.

### quantdata-direction-is-side

`sentimentType` in the Quant Data order-flow record is a **deterministic function of
`contractType` x `tradeSideCode`** (verified across 300+ prints, zero exceptions):
buying calls or selling puts is BULLISH, selling calls or buying puts is BEARISH,
MID_MARKET is NEUTRAL. `ABOVE_ASK`/`ASK` are aggressive buyers; `BID`/`BELOW_BID` are
aggressive sellers.

On the golden-sweep screen (ISO + SWEEP + premium >= $1M), **58% of qualifying sweeps
print on the bid** — 52 of 89 across six sampled sessions, carrying $112M of $194M
premium. They are being *sold*, not bought.

**Why:** §1 of `research/sweep_events/strategy.md` reads direction from the sweep's
call/put alone, graded "assumed — untested; the whole strategy rests on it." It is now
tested and inverted for the majority of signals. Established 2026-09-22 while mapping the
API in `research/quantdata/explore_api.ipynb`.

**How to apply:** Fix the sign before backtesting anything downstream — gates, contract
choice and sizing are all conditioned on it. `build_log.py`'s `SWEEPS` tuples do not
record `tradeSideCode`, so the 38 hand-transcribed rows cannot be re-signed and must be
re-pulled. **Resolved 2026-09-29:** drop the sold half — see [[sweep-rule-buy-side-only]]. See [[quantdata-mcp-setup]]
and [[flow-feed-is-quantdata]].

### quantdata-gamma-exposure

Quant Data's `qd_get_exposure_by_strike` / `_by_expiration` / `qd_get_interval_map` /
`qd_get_heat_map(NET_GAMMA_EXPOSURE)` are **open interest x greek with a fixed sign
convention: calls positive, puts negative**. That is the naive "dealers long calls,
short puts" GEX, not trade-side-inferred dealer positioning, even though the feed has
`TRADE_SIDE` on prints. Greek modes: DELTA, GAMMA, VANNA, CHARM. Scaling: RAW,
PER_ONE_DOLLAR_MOVE, PER_ONE_PERCENT_MOVE (SPY net ran about -$6B per 1% on
2026-10-01, in the published-GEX ballpark). Only composite allowed is `SPX+SPY`, no
multiplier rescale. History verified back to sessionDate 2025-10-01.

**Why:** the greek comes from the latest trade per cell, so a 0DTE ATM cell's gamma
explodes into the close: the 2025-10-01 end-of-session snapshot showed 0DTE put exposure
at -$29B against $1.7B of calls, ten times the next expiry. A session-end snapshot
overstates the front expiry.

**How to apply:** the gamma-regime gate on sweeps was tested and REJECTED on 2026-10-01
(`research/sweep_events/GAMMA_REGIME.md`): the sign convention, not gamma, moved the
result, and the magnitude effect was MU. Do not re-propose it as a sweep gate. The strike-level
*liquidity* read was tested and REJECTED on 2026-10-02 (`research/sweep_events/GAMMA_LIQUIDITY.md`):
the heaviest strike ahead neither caps the underlying's excursion nor gets touched less, the
flip side is *more* still, and "heavy local gamma damps realised vol" is entirely the IV
channel — dollar gamma is OI over IV, and ATM entry IV over trailing RV (`iv_ratio`) predicts
the forward RV ratio with clustered t ~ 11 while gamma adds nothing (t 0.6). Use `iv_ratio`
for the will-it-move question; any gamma result must survive it as a control. The expiry-day
pin test (`research/sweep_events/EXPIRY_PIN.md`, 2026-10-05, max pain from
`qd_get_open_interest_by_strike` with `expirationDate` + `sessionDate`, reproduces the vendor's
max pain exactly) is also null for the strategy: max pain and the owned strike sit ~2 sigma from
the expiry open, the pull is absent within half a sigma, and the landing lift is 1-2 points on a
4-9% base — the published order, unresolvable on a trade log. Do not build pinning into the exit. Snapshot at
the decision time with `snapshotTime`, or drop the 0DTE row. The flow sign from opening
prints disagrees with the vendor's on 69% of triggers; carry it or report gross. Access path is the
JSON-RPC wrapper in [[quantdata-mcp-setup]].

### quantdata-mcp-setup

Quant Data ships a **hosted HTTP MCP server** at `https://api.quantdata.us/mcp` (serverInfo
`quantdata-mcp` v1.0.0). Registered 2026-09-22 in `~/.claude.json` under local scope for
`/Users/kunjshah/Downloads/pxq_stocks` as server name `quantdata`, authenticated with an
`Authorization: Bearer qd_...` header. Local scope was chosen deliberately so the API key
never lands in the repo's tracked `.mcp.json`.

**The transport is stateless MCP over HTTPS carrying plain JSON-RPC** — no `initialize`
handshake, no `Mcp-Session-Id` — so `tools/call` works from a bare authenticated POST and
the feed is scriptable from Python, not just callable from Claude's tool layer. Wrapper:
`research/quantdata/client.py`. The REST surface this note originally recorded
(`/v1/options/tool/<name>`) **404s** — verified 2026-09-22 along with six other spellings;
`openapi.json` is 403. JSON-RPC is the only programmatic path.

It exposes 31 `qd_*` tools,
including `qd_get_order_flow_unconsolidated` / `qd_get_order_flow_consolidated` (individual
prints — the sweep source), `qd_get_net_drift`, `qd_get_net_flow`, `qd_get_dark_pool_levels`,
`qd_get_exposure_by_strike`, `qd_get_iv_rank`, `qd_get_max_pain`, and `qd_ping` for a
health check. Most take `{"sessionDate": "YYYY-MM-DD", "filter": {"ticker": "..."}}`.

History runs **at least 12 months** (verified back to 2025-09-22, ~9-23 qualifying ISO
sweeps >= $1M per session), not the ~4 months first assumed. `qd_get_option_price_over_time`
also serves traded OHLC+volume for individual option contracts historically — the piece
Alpaca's lane does not cover. This is the machine-readable path to the feed described in
[[flow-feed-is-quantdata]]; for the print-type taxonomy see `papers/quantdata_trade_types.md`.

### quantdata-sweep-alerts

The user's golden-sweep alert, built 2026-09-22 as
`research/quantdata/sweep_alerts.py`, posting to Slack via
`execution/slack.py`.

The screen the user specified: `SWEEP` consolidation, `ISO` trade type, not an
ETF and not an index, `|delta|` between 0.30 and 0.70. Each alert names ticker,
strike, expiry and call/put — plus direction and aggressor side, because
[[quantdata-direction-is-side]] means call/put alone inverts most signals.

The user did **not** specify a premium floor. $1M is the default, chosen because
it matches `directional.TRIGGER_PREMIUM` and yields ~3 alerts a session; $500k
gives 13, $250k gives 47, no floor gives 472 (measured 2026-09-22). Configurable
with `--premium`.

On 2026-10-01 the user asked for **zero open interest as a gate**: "if oi is
0 then dont post it". It is built into `screen()` unconditionally rather than
left to `--min-oi` (which the unit already sets to 2), so no flag combination
can post a zero-OI print. A missing OI stays "unknown" and passes. The
`--min-vol-oi` new-strike exemption was removed with it.

The user asked on 2026-09-22 to exclude **SNDK**, so the deployed watcher runs
with `--exclude SNDK`. One contract costs a median $15,544. The code default is
still no exclusions; the judgement lives in the service arguments.

On 2026-11-10 the user asked not to see calls or puts on the bid ("i dont want to see calls on
the bid, or puts on the bid"), so the deployed unit now also runs `--side ASK ABOVE_ASK`: only
prints the vendor labels as lifted at or through the offer post. This is the [[sweep-rule-buy-side-only]]
rule applied at the alerter, not only at the desk. The user also pushed back on the inference
itself ("just because its on the bid doesnt mean the call or put is sold") — correct, and the
[[data-audit-2026-10-26]] finding applies: the side label is the vendor's aggressor inference and is
observable against the quote on only 38% of prints. Present it as "most likely bought/sold", never
as fact. Backup of the previous unit: /root/sweep-alerts.service.bak-<date> on the droplet.

Also on 2026-11-10 ("do the same for the alerter", after COB was dropped from the desk): the unit now
runs `--trade-type AUTO ISO AUCT M2S_AUTO AUCT_ISO`. The alerter's flag is keep-only (exact match on
`tradeType`), so this is the list of every non-COB routing type seen in the prior 60 sessions; a new
non-COB type the vendor introduces would be dropped until added here. The desk uses a substring
exclude on "COB" instead ([[premium-desk]]), so the two agree today but drift differently. COB was
49% of badge prints, so Slack volume roughly halves again on top of the buy-side-only cut.

**Why:** "golden" here means ISO, deliberately not the vendor's `isGoldenSweep`
badge — see [[flow-feed-is-quantdata]].

**How to apply:** the live feed is real-time (prints arrive within ~30s) and
carries an `id` field for dedup. Reuse `feeds.sweeps()` and `directional.py`
rather than rebuilding the screen.

**Monitor tag (2026-12-04, live):** every ISO print and every DTE ≥ 30 signal ends with
"👀 @Hemil Patel monitor closely (…)"; ISO adds "overnight hold OK only if hedged" (user's rule:
ISO lots may be held overnight as long as they are hedged). `monitor_line()` in sweep_alerts.py.
Pings via `SLACK_MONITOR_USER=<slack-user-id>` (Hemil, set 2026-12-04) in /opt/sweep-alerts/.env —
the bot has no `users:read`, so the id cannot be looked up; until then the name is plain text.

**2026-12-05: weeklies only, ISO excepted.** The deployed unit runs `--dte-max 14`
(was 60) plus `--iso-dte-max 60` ("for ISO it can be longer"); the desk's `SCREEN`
mirrors both. The user paused 15+ dte "until we figure out a better
strategy for the 30+ day hold" — don't widen it back without asking. **2026-12-21: the ISO cap
stays at 60** — the user declined raising it to 90 after $26M of MSFT 480C (Feb 2027, 64 dte)
ISO sweeps on 12-17 missed only on the cap; don't propose it again unprompted. (The flag lives
in the droplet's unit file, which the deploy button does not touch.) Same day the alerter gained a close
summary on zero-alert days (`day_summary`: sweeps over the floor, "blocked by" counts per
gate, the top 3 near misses one gate away), so a quiet channel is never ambiguous. Same day the
"monitor closely" tag became ISO-only and tags Hemil (SLACK_MONITOR_USER) plus
Mukesh (<slack-user-id>, hardcoded `ISO_MONITOR_IDS`).

### regime-detection-replication

`papers/regime_detection.pdf` (Goswami, US equity bull/bear regimes) was replicated on
2026-09-27 in `research/regime_detection/`, on **2016-10-17 → 2026-09-18 (n=2,494, 65% of the
paper's sample)** because Alpaca equity history starts 2016-01-04.

Every claim replicated, including both negative ones: K=2 by silhouette, Bear annualised vol
32.5% against the paper's 32.5%, persistence beats all three classifiers, the tactical strategy
trades return for risk, the forward-return mechanism holds, and the widened-feature negative
control collapses harder here than in the paper (one cluster = 99.9% of the test window).

**Three things did not replicate**, and they are the useful part:
1. The paper claims sixteen features, names fifteen, uses fourteen in Table 9.
2. Probability of a positive 20-day return after Bear is *lower* than after Bull here (66.3% vs
   69.8%), but checked 2026-10-01 that gap is noise: an episode bootstrap (91 Bear episodes) puts
   the hit-rate difference at −3 pts with a 95% CI of −14 to +8, so neither the paper's inversion
   nor ours is a result. The **mean** advantage is real: CI +0.2% to +2.9%, and it survives removing
   Feb–Jun 2020 (2.12% vs 0.99%). The median is also higher after Bear (3.99% vs 1.65%), so it is a
   location shift, not a fat right tail. Do not describe it as "fewer winners, bigger ones".
3. **The drawdown benefit is one event, not a habit.** Max drawdown improves (−25.7% vs −34.2%),
   but median drawdown is three times *worse*, the strategy is shallower on only 21% of days, and
   removing Feb–Jun 2020 erases the max-drawdown edge entirely. `max_drawdown` is a single order
   statistic and flatters any strategy that trades around volatility spikes.

**The PCA step barely touches the labels** (checked 2026-10-07, `pca_mechanics.ipynb`): full-rank
PCA is a rotation, K-Means on it is identical; the 90% cut moves 2 of 2,506 SPY days and lifts
the training silhouette 0.386 → 0.405. Its value is PC1, which carries 99% of the Bull–Bear
centroid separation and so works as a continuous "depth in regime" score with a per-feature
decomposition (z-score × loading). Kunj asked why a PCA at all; the answer is "the paper's
pipeline, kept for comparability", not a modelling choice of mine. See [[sector-regime-detection]].

Data sources per [[index-and-macro-csv-sanctioned]]. The strategy is **not tradable as built** —
the paper's labels are ex-post (full-sample cluster naming, single training block). A walk-forward
re-estimation is the missing test and nothing should be sized off this until it exists.

### sec-edgar-sanctioned

On 2026-10-20 Kunj approved a plan that pulls fundamentals straight from SEC EDGAR
(`data.sec.gov` companyfacts / submissions / frames, `sec.gov/files/company_tickers_exchange.json`)
with a scripted `httpx` client, under `research/fundamental_ls/`. This is an exception to the
README's "MCP is the source of truth" rule, on the same footing as the Cboe VIX / FRED DGS10
GETs in `research/regime_detection/fetch_data.py` (see [[index-and-macro-csv-sanctioned]]):
no MCP serves point-in-time financial statements, it is the publisher's own feed, and nothing
from it reaches an order.

**Why:** the Robinhood `get_sec_filing_facts` lane is MCP-only, three filings per call, and
carries no `filed` date, so it cannot build a look-ahead-free panel for hundreds of names.
EDGAR companyfacts carries `filed`/`accn`/`form` on every fact and has no segment rows.

**How to apply:** fundamentals for a cross-section go through `research.fundamental_ls.edgar`
(rate limit ≤ 8 req/s, `SEC_USER_AGENT` from `.env`, gzip cache under
`data/fundamental_ls/edgar/`). The per-ticker tear sheet in `research/fundamentals/` keeps its
Robinhood lane; the two reconcile via `validate.reconcile_vendor`. Prices, splits and the asset
master stay on Alpaca REST through `backtest/`. See [[fundamentals-engine]].

### sec-facts-vary-by-filer

Robinhood's `get_sec_filing_facts` has two traps that corrupt a panel without
raising anything:

1. **Concept names are not uniform.** NVDA tags capex
   `PaymentsToAcquireProductiveAssets`; AMD uses
   `PaymentsToAcquirePropertyPlantAndEquipment`. **AMD tags no `Revenues` at
   all** — revenue sits under a contract-with-customer concept. Keying on one
   spelling drops metrics with no error. `sources.REVENUE_CONCEPTS` /
   `CAPEX_CONCEPTS` hold synonyms; prefer the vendor `get_financials` series
   where one exists. Call `get_sec_filing_facts_catalog` with `concept_contains`
   before concluding a company does not report something.

2. **Segment rows dominate.** One NVDA 10-K returned 304 facts for ten concepts,
   217 carrying a dimension axis; `Revenues` had 132 rows of which 9 were the
   consolidated total. Filter `axises == []` or revenue inflates ~10x.

Also: share counts arrive on a **mixed split basis** — NVDA's FY2022 diluted
count is pre-split 2.535B against FY2023's 25.07B, because no pulled filing
restated the oldest comparative year. Alpaca closes are split-adjusted, so
pairing them raw misprices that year by 10x. `valuation.normalise_splits`
detects and rebases.

**Why:** each of these produced a plausible wrong number rather than a failure.

**How to apply:** after any pull, run `sources.validate(T)` — it reconciles SEC
`NetIncomeLoss` to the vendor annuals, the one concept both lanes carry for every
filer tested. See [[fundamentals-engine]].

### sector-and-factor-cuts-null

Run 2026-10-28/29 ("break it down by sector and stock mean counts, then by Fama French factors").
`research/desk/factor_cuts.py`, write-up `research/desk/FACTOR_CUTS.md`, on the 2,861 buy-side
signals in `out/desk/winners.parquet` (226 names, 2024-12..2026-10, 5-session market-adjusted
sigma outcome, clustered by ticker-week).

**52 cells, 2 clear of zero, ~3 expected by chance. Nothing separates.**

**Concentration is the real finding:** 1,368 distinct ticker-weeks for 2,861 signals; **top 10
names = 53%**, top 25 = 75%; MU alone 375 (13%). 98 names have exactly one signal. The feed is
**64% Technology** (1,819 signals, 92 names) and that cell is flat (-0.031). So every sector or
factor cut is mostly a cut of MU/NVDA/TSLA/AMD — the large-cap size bucket is 739 signals from
**8 names**, 35% NVDA.

**Names:** MU -0.222 [-0.470,+0.002] and NVDA +0.153 [-0.021,+0.311] — the two biggest, opposite
signs, both just failing to clear. ASML -0.780 clears on n=32 as 1 of 52 cells (noise).
Suggestive, not significant: names the feed repeats (20+ signals, 28 names) **-0.101** vs names
it does not (198 names) **+0.044**.

**Fama-French: every long-short leg spans zero** — SMB -0.157, HML -0.112, RMW +0.065, CMA -0.055,
UMD +0.017, STR +0.072, MKT +0.045. Joint OLS on within-month ranks, cluster-robust: no |t|>2
(largest book_to_market -1.89), **R² 0.0078**. Panel coverage 77% (foreign filers excluded).

**How to apply:** do not cut this flow by sector or factor expecting structure — it is a
few-name tech feed. Mind [[panel-factor-signs-are-preflipped]] when sorting. The only recurring
tilt across this, [[winners-vs-losers-nothing-separates]] and [[play-score-does-not-predict]] is
that chasing (repeated names, last month's winners, high momentum) is mildly negative, never
clearing alone.

### sector-cc-vol-regime-rotation

Run 2026-12-05. Code `research/sector_cc/` (fetch.py, analyze.py `--report`), data `data/sector_cc/`,
table `out/sector_cc/cycles.parquet` (one row per sector × monthly cycle, 34 months, 11 SPDRs + SPY).
Primary signal fixed in advance: vrp_fc = log(entry ATM IV / EWMA 0.94 RV forecast).

**Splits:** XLB/XLE/XLK/XLU/XLY split 2:1 inside the 2025-11-21 → 12-19 cycle; settle on the
pre-split price (analyze.py does). Unadjusted, one straddle read −47%.

**Results:** premium exists everywhere (RV/IV log −0.09, straddle seller +0.19%/mo of spot).
Cross-section: vrp_fc vs log(RV/IV) IC −0.11, t −2.0 (right sign, 1 of 16 cells); vs straddle
P&L IC +0.03, t 0.5; halves disagree. IV level vs call P&L IC +0.30 t 4.8 is mechanical (premium
scales with IV). Time: SPY Tharp bull vs sideways same; bear = 2 months; month-level corr 0.03.
Rotation top-3 by vrp_fc: call overlay +4.1% summed (t 2.3) vs all-11 −1.1%, but stock +9.4%
vs +44%, so covered-call total +14% vs +43% (SPY CC +44%). Top-3 straddle +16.7% (t 1.9) vs 6.1%.
2σ calls: ~0.06%/mo, no print on a third of sector-months.

**HMM version (same day, `hmm_regime.py`, out `cycles_hmm.parquet`, `hmm_states.parquet`):** the
desk's 2-state zero-mean variance HMM (hmm_core) refit per sector at every monthly entry on returns
from 2020. Stress state is COVID-scale (37–74% vol), so 80% of 2024-26 sector-months read calm, own
stress 8, shared stress 4 (one month, Apr 2025: straddle −6.5%). Pre-set H1 (IV / HMM horizon vol
ranks sectors) null: straddle IC +0.02 t 0.4, top-3 +16.6% t 1.5 (same as vrp_fc). H2 ("post-stress
calm" is richest) null: paired t −0.5 / +0.1. The two vol-rich features give opposite-sign call ICs
(+0.11 vs −0.11), i.e. noise. Next step if pursued: 3 states, or fit from 2022 so stress means
2022/2025-scale vol, not COVID.

**3 states from 2022 + fed funds (same day, `hmm_regime.py --states 3 --start 2022-01-01`,
`rates.py`):** states now split (calm 237 / normal 83 / stress 13 / post-stress 40) but H1 IC +0.005,
H2 t +0.09/+0.67, normal−calm t +0.67. Fed funds (FRED DFF; 12 cutting, 20 hold, 2 hiking months)
and FOMC-in-cycle: all |t| < 0.5 at month level. Only hint: XLU/XLRE/XLF minus rest in cutting
months straddle +0.50% (t 1.87, 12 months) — one cell of many. All-11 unconditional straddle is
itself only t 0.83 over 34 months after a $0.02 haircut.

**How to apply:** a covered call is ~95% the stock, so sector rotation by vol richness is a
stock bet in disguise. If the vol signal is pursued, express it delta-neutral (defined-risk
strangle/condor) and test top-3 straddle out of sample. See [[aapl-wheel-2sd]],
[[trade-thesis-is-short-vol]], [[sector-regime-detection]], [[spy-hmm-variance-only]].

### sector-momentum-regimes-null

Run 2026-12-05, `research/sector_mom/` (states.py = monthly walk-forward 3-state variance HMM per
SPDR from 2016-09-20; momentum.py = H1-H4 fixed in advance; industry_split.py = Moskowitz-Grinblatt
on the fundamentals panel). Out: `out/sector_mom/`.

- H1 sector momentum, 110 months, 11 SPDRs: 12-1 IC +0.005 (t 0.13), top3−bottom3 +0.26%/mo (t 0.6);
  6m/3m/vol-adjusted all null. H2 HMM gate (calm vs stress/post-stress): −0.16%/mo, t −0.14.
  H3 own-stress sector: t −0.04. H4 fed funds: cutting −0.58, hiking −0.07, hold +0.79 (t 1.4);
  sector × rate cells 2 of 33 clear (XLK hold +1.48 t 2.2, XLRE cutting −1.03 t −2.3) = chance.
  Top-3 12-1 rotation CAGR 14.1% vs SPY 14.0%, EW 12.1%; MDD −16% vs −24% is the only difference.
- Stock panel (2017-01 → 2026-10, ~2,000 names): raw 12-1 +0.67%/mo t 1.43; GICS-sector-only +0.17
  (t 0.46); GICS-neutral +0.52; SIC3-neutral +0.20 (t 0.8). July 2026 crash −23% raw, −21% GICS-
  neutral, −7% SIC3-neutral: the crash is semis vs software inside IT. M&G does not replicate on means.

- News rotation (same day, `news_rotation.py`, out `news_rotation*.parquet`): the stock-level guidance-vs-
  consensus signal rolled up to sector breadth (8 sectors, ex Fin/RE/Util; XLE has ~1 guided name a month).
  Breadth IC +0.046 (t 1.2, hit 51%), top2−bottom2 +0.08%/mo (t 0.2); 3-month revision IC −0.002.
  Rotation 14.7% CAGR vs SPY 14.5%, picks XLK 79 of 122 months. The stock-level edge is within-sector
  (sector-neutral IC +0.020 vs raw +0.022), so aggregating it to sectors cancels it.

**How to apply:** do not pitch an HMM or rate-regime sector rotator; it is SPY with a smaller
drawdown at best. For a stock momentum L/S book, neutralise at SIC 3-digit, not GICS, if the goal
is crash control (it costs most of the mean). See [[cross-sectional-momentum-on-panel]],
[[sector-cc-vol-regime-rotation]], [[spy-hmm-variance-only]].

### sector-regime-detection

Built 2026-10-05 in `research/regime_detection/sector.py` + `regime_detection_sector.ipynb`:
the paper's pipeline ([[regime-detection-replication]]) run unchanged on each of the eleven
Select Sector SPDRs at daily granularity, with SPY rebuilt under the same convention.

**Data decisions (each could manufacture a result):** `adjustment="all"` not raw, because sector
yields differ 2–3 pts/yr; **XLF starts 2016-09-19** because Alpaca's dividend adjustment leaves
the XLRE spin-off's −17.8% print in (all/raw ratio 0.827 → 0.832 across the ex-date), and a
truncation invents nothing where a patch would; K forced to 2 with free K reported (every sector
picks 2 anyway). Dividend-adjusted SPY labels agree with the raw replication's on 99.8% of days.

**Findings (as of 2026-10-02):**
- Cyclicals *are* the market regime: φ 0.67–0.79 with SPY's label, in Bear on 68–92% of market
  Bear days. Defensives φ 0.27–0.58 and in their own Bear on 16–23% of market *Bull* days.
  XLE φ 0.35, in Bear on only a third of market Bear days.
- The map shows what SPY's row cannot: 2022 was a growth Bear (XLK/XLC/XLY 85–90%, XLE 9%);
  2023 was a defensive Bear (XLU 60%, XLRE 48%, XLV 45%, XLP 44% vs SPY 14%); 2020 was XLE's.
- **The defensives' own Bear is a rising-rate state** (added 2026-10-06 after Kunj asked "did u
  overlay interest rates" — the claim had been asserted without evidence). With the 10y up >50 bp
  over the trailing 60 sessions, XLV/XLP/XLU/XLRE read Bear 53–57% of days vs 13–25% flat; XLE 3%.
  On own-Bear days (sector Bear, market Bull) the trailing 10y move is +16 to +25 bp vs +1 to +3
  otherwise; XLF is the mirror (−15 bp). Cyclicals are two-sided (Bear after big moves either way).
  As of 2026-10-02 the 10y is 5.24%, 99.9th pct of sample, +70 bp/quarter — the defensives are in
  Bear and XLE is 357 sessions into Bull, exactly that bucket.
- Breadth (share of sectors in Bear) does **not** lead the market label: cross-correlation peaks
  at lag 0, and all 9 apparent leads before Bear onsets contain an earlier market Bear day.
- VIX loads −0.30 to −0.36 on every sector's PC1, so the macro features are not passengers at
  sector level (unlike single stocks); 10y and oil load only on XLE.
- Forward-return mechanism holds in all 11; episode-bootstrap CI off zero in 8 — fails in the
  three growth sectors XLK, XLC, XLY.
- Sitting out a sector's own Bear loses CAGR in 11 of 12 (XLE the exception); defensives lose on
  CAGR, Sharpe and even max drawdown (XLP, XLU). Their Bear is a mild relative-underperformance
  state (22–32% vol vs 35–58% for cyclicals).

**Why:** the user asked for sector regime detection at daily granularity; the sector map's
value is composition, not timing.

**How to apply:** nothing is tradable as built (labels ex-post, same as the replication). The
missing tests in order: walk-forward re-estimation per sector, then a cross-sector rotation
test (Bear-labelled → Bull-labelled sectors vs holding the index). Regenerate tables with
`python -m research.regime_detection.sector` → `out/regime_detection/sectors/`. See
[[jupyter-python3-kernel-is-anaconda]] before executing any notebook in this repo from the CLI.

### slack-exit-button

Built 2026-12-01 ("i want to create exit position button on slack, when we
hit exit it tells us our current pnl") so someone invited to
#pxq-options-signals can monitor the positions. Code: `execution/slack_actions.py`
(Socket Mode listener, Block Kit helpers, `--check` / `--test`),
`Slack.update()` and `respond()` in `execution/slack.py`, and
`say_lot` / `handle_clicks` / `_exit_lot` / `mark` / `post_board` / `book` in
`research/quantdata/paper_trader.py`. 150 tests pass across the three suites.

**Exit** confirms, sells the whole lot through the normal `sell` path (limit
at the bid, market after 3 min), posts the mark at the press (held, blended
entry, bid, open P&L) and then the usual sold line with the realised P&L;
buttons come off the message. **P&L** posts the mark plus the book line.
Resting entry → cancel then sell what filled; parked → drop; closed/selling →
say so; market closed → mark only. The why is `exit button (@name)`, so a
button exit was the one hand exit the ledger booked properly until 2026-12-02; now any hand exit is booked from the account's fills, see [[paper-trader-sweep-signals]] (vs the −100 %
"gone" write-off of an Alpaca-UI exit; see [[iso-exits-manual-for-now]]).

**Status:** LIVE since 2026-12-02 01:17 ET. The user generated the app-level
token and pasted it in chat (so it sits in a conversation log; regenerate it
from Basic Information → App-Level Tokens if that ever matters); it is in
`/opt/sweep-alerts/.env` as `SLACK_APP_TOKEN`, `--check` said
`socket mode: connected`, the journal says `buttons: on`, and the board posted
the 3 open lots (NVDA 150C, ASTS 22P, MU 727.5C) with buttons once. A press
has not yet been seen arrive — the user was asked to press P&L on a board
line as the proof. `slack_sdk` 3.48 is in the box's venv. If presses never
arrive, Interactivity & Shortcuts on the app is the first thing to check.

**Who may press:** `SLACK_EXIT_USERS` (ids or handles, comma-separated);
unset = anyone in the channel, every press logged as a `click` event with the
handle. Default left open on purpose; set it before inviting the monitor if
they should only watch. Related: [[paper-trader-sweep-signals]],
[[slack-webhook-over-token]], [[sweep-alerts-droplet]].

### slack-webhook-over-token

The `pxqstocks` Slack app (workspace `pxq`) bot token carries
`app_mentions:read, calls:write, calls:read, chat:write, incoming-webhook,
commands` — verified 2026-12-01 from the `x-oauth-scopes` header on the
droplet. `/opt/sweep-alerts/.env` holds only `SLACK_BOT_TOKEN` and
`SLACK_CHANNEL=#pxq-options-signals`; there is no webhook on the box, and the
alerter and paper trader have posted through `chat.postMessage` with zero
failures in the journal.

An earlier version of this note said the token lacked `chat:write` and to
prefer a webhook. That was true when written and is no longer so.

**Why it matters:** the token path returns a message `ts`, so the trader can
edit its own messages later (`Slack.update`), which the Exit/P&L buttons rely
on to take buttons down. A webhook could not. See [[slack-exit-button]].

**How to apply:** do not steer the user back to a webhook. If a post fails
with `missing_scope`, re-check the header before assuming anything.

### spcx-tsla-merger-scenarios

Built 2026-12-01 when the user asked what happens to SPCX if it merges with TSLA. Artifact:
https://claude.ai/artifact/B9y8wfjGikgkY9kJidGYev ("SPCX After a Tesla Deal"). Script and data were in the
session scratchpad (`spcx_tsla/analysis.py`, not committed); regenerating means re-pulling bars via
`backtest.data.load_bars` and the Quant Data Jun-2027 SPCX smile.

**Mechanism.** SPCX is the reported acquirer, all stock, so SPCX is the currency. With TSLA at 46.9% of
combined value, each 10 points of headline premium costs SPCX holders ~4.5% and gives TSLA holders ~5%;
the analysts' 20% case is −8.6% for SPCX before any verdict on synergies/control/index flows.

**Model (P-measure judgments, all in the page's Inputs section):** P(sign)=0.65; premium 5/10/20/30% at
15/30/40/15%; market already prices the deal at 50% odds (undisturbed S_u = $144.69 vs $139.65 — the one
input the data cannot pin); verdict N(−1%,3%); P(close|signed)=0.78; P(S&P seats the combined company)=0.40
worth +6%±3%. Branches vs today: no deal 35% → +3.6%; signed-then-breaks 14% → +2.6%; closes 31% → −4.6%;
closes + S&P seat 20% → +1.1%. Mean +0.5%, 90% band −9.4%/+8.3%, P(lower)=0.41, announcement day −1.2%.

**Scale.** SPCX 1σ to Jun-2027 is 37% (IV 51%, realised 62-78%); the merger shifts the centre ~1%.
Options-implied (B-L on the smile, quadratic in log-moneyness; a spline with flat wings spiked at $200)
median $140, P(up)=0.50; the P mixture's $131/0.43 is the zero-drift convention, not the deal.

**Tape.** Cleanest days: 11-24 FT deal teams SPCX −5.7% vs QQQ −2.0%, TSLA flat; 11-30 WSJ both +3%.
10-21/22 are confounded by both Q3 reports. TSLA/SPCX ratio 2.41 pre-talk → 3.03, +26%, more than any
premium, so standalone values moved too and q cannot be backed out of the ratio (it gives >1).

**How to apply:** if a ratio is announced, rebuild as a fixed-ratio pair like [[lite-mrvl-merger-arb-open]]
(TSLA becomes a claim on r×SPCX; track the discount, not either stock). Index-seat scenario is the one
upside branch for SPCX; S&P's 12-month seasoning clears June 2027. Facts in [[market-context-2026q4]].

### spy-hmm-variance-only

Ran 2026-11-10 in `research/regime_detection/hmm_spy.py` (numpy Baum-Welch, means pinned at zero, 12 restarts; walk-forward refit every 21 sessions from 2018; report in `out/regime_detection/hmm_spy.txt`).

- Full sample: calm 9.9% / stress 28.6% annualised, stay 0.983 / 0.958, stress 29% of days. BIC gain over one Gaussian ~1100, so two variance states are real (kurtosis 13).
- Smoothed stress episodes are the obvious ones: 2018 Q4, Feb-Jul 2020, all of 2022 as one 279-session run, Feb-May 2025. Stress means a vol level, not a crash.
- Walk-forward filtered P(stress) > 0.5 orders next-day Parkinson vol monotonically (7% → 16%), direction null (+1 bp, t 0.2).
- But as a one-day log-variance forecast the HMM mixture LOSES to 22-day realised (DM t +2.8 on SE) and to RiskMetrics EWMA (t +3.8). A two-point variance mixture is too coarse; EWMA tracks the level.
- The filtered series flips 193 times in 8.8 years (22/yr); a third of episodes last ≤2 sessions. The sticky prior does not stop one 2% day flipping it.

Sectors (same spec, `hmm_spy.py <TICKER>`, comparison in `hmm_compare.py` / `out/regime_detection/hmm_compare.txt`):
- XLK: calm 15% / stress 37%, kappa vs SPY 0.74. Its own stress Mar-Aug 2026 (96 sessions, SPY shared 32%) and again from 2026-10-13; the one sector with a regime SPY does not have.
- XLE: calm 21% / stress 55%, stress only 16% of days, kappa 0.46. Stress episodes sit inside SPY's (2 of 15 own); it just ignores most SPY stress (2018 Q4, 2025 spring). Not an independent clock, a higher bar.
- XLU: stress 6% of days, 10-session runs, only 2020 and the 2022 rate shocks; kappa 0.24. Crash detector only.
- QQQ (2026-11-11): calm 14% / stress 34%, kappa vs SPY 0.82, filtered corr 0.86. One own episode (May 2019). It is SPY with a higher bar, nothing separate.
- SOXL: calm 65% / stress 147%, kappa 0.60. 8 of 23 episodes are its own (256 sessions): Feb-May 2024, Oct-Dec 2025, and Feb-Sep 2026 (146 sessions, SPY shared 22%). Semis have run their own vol clock since 2024. Only ticker where the HMM is not beaten by 22d realised (DM t 0.7); still loses to EWMA (t 2.2).
- NVDA / AMD (2026-11-11): the verdict REVERSES on single names. NVDA calm 33% / stress 75%, AMD calm 41% / stress 103% with a 5-session stress run. The HMM BEATS 22d realised (DM t −3.8 / −3.7) and EWMA (t −1.9 / −2.2) as a one-day forecast, and the gain is on sessions away from earnings (t −2.0 / −2.1), not on earnings weeks. Earnings explain the stress label only partly: near-earnings sessions are 3x likelier to be stress, but 84% of stress sessions are not near earnings (`hmm_earnings.py`, SEC 8-K Item 2.02 dates). Own episodes (SPY calm): 11 each, 7 of NVDA's and 5 of AMD's contain an earnings date.
- Vol forecast loses to EWMA on the index products (DM t +3 to +6 on SE, QLIKE significant on XLE/XLU). Direction null on all three.

**Why:** the user asked for this after the HMM walkthrough, SPY first, variance only, as the baseline before any sector run.

**On the desk (2026-11-11, "build that"):** `research/desk/build.py::hmm_block` fits the model per feed name once per settled session (warm-started from `out/desk/cache/<SYM>.json`, 4 cold restarts, min 500 sessions) on the closes the Tharp lane already loads (`long_closes`), and the five-session mixture vol is the IV tile's realised leg (`iv_hmm`, "1.30× the vol model"), the third number in the 1σ rows, and a row in the risk-gauge card. `hmm_core.py` is the model; the desk imports only that, guarded, and the deploy must rsync it (README has the line). Write-up: `research/regime_detection/HMM.md`. Not used on SPY; feeds nothing in the score. Deployed to the droplet 2026-11-11 (peak 435 MB, under the 550M cap). Trap found on deploy: a relisted name (NBIS = Yandex after two dark years) collapses a state to zero variance and the block came back all-None; `hmm_block` now fits only after the last gap > 30 days (`HMM_GAP_DAYS`), refuses tapes with > 20% zero returns, and drops a non-finite fit from the warm-start cache.

**How to apply:** do not pitch the HMM as a vol forecaster on an index; on a single name it is the best measured realised leg the desk has. If it earns a place it is as a feature beside HAR+VIX (see [[spy-vol-model-sweep-count]]), or as the probability version of the rule-based labels in [[sector-regime-detection]]. The rule-based claim that defensives/XLE 'run their own clock' reads differently here: they are nested, not independent. XLK's 2026 stress is the one thing worth watching. Links: [[regime-detection-replication]], [[tharp-market-type-inverted]].

### spy-iron-condor-backtest

Run 2026-12-06 at the user's ask ("smart hedge strat", "only on premium rich regimes"). Code research/spy_condor/{fetch,backtest}.py,
data/spy_condor/, report out/spy_condor_report.txt.

Fixed spec: short ±1σ (ATM IV × √T from entry-day VWAPs), wings ±1.5σ, held to expiry, $0.03/leg, gate VIX/RV20 ≥ prior-252 median.
- Monthly gated: 19 trades, RoR −8.6% (t −0.9), win 68%; ungated 33, −3.3%. The gate made monthly WORSE.
- Weekly gated: 76 trades, +2.9% (t 0.8), win 78%; ungated 146, +2.1% (t 0.7).
- Realised/implied move ~0.6-0.8 everywhere (premium exists) but the wing cost + tail losses eat it at 1.5σ wings.
- Sensitivity (6 cells, post hoc): weekly 1σ/2σ gated +4.9% RoR t 2.52, win 82%, worst −66%, MDD −3.3% at 5% risk; halves +2.0/+7.8,
  2026 carries it; ungated same strikes t 1.3. weekly 1.25/1.75 t 2.1. Candidate for a frozen forward test, not proven.

**How to apply:** don't call the gated condor an edge; if revisited, freeze weekly 1σ/2σ + gate as a forward pre-registration
alongside [[vol-gap-prereg-open]]. Ties to [[trade-thesis-is-short-vol]].

### spy-vol-model-sweep-count

Built 2026-10-12 after the user asked to test whether the sweep count predicts next-day vol
beyond VIX (`research/sweep_events/vol_model.py`, write-up `VOL_MODEL.md`). Base: HAR in logs on
Parkinson variance + log VIX² + 5-day VIX change + return/|return| + weekday, expanding refit
daily from 2019. OOS R² 0.57 (1 day), 0.62 (5 sessions), beats HAR+VIX at DM t −5.9 / −3.1.
Inside the 2024-12..2026-10 flow window the ISO count (≥$1M or ≥$250k) adds t 4.1–4.5 to the
5-session range target beside the model's own OOS forecast; out of sample on 340 sessions it
cuts RMSE 3.5% and QLIKE 11% at DM t −1.7 to −1.9. Nothing at 1 day, nothing close-to-close,
badge/ETF/bullish-share counts slightly hurt. VIX − realised (cc) averaged +5.0 vol points,
realised below VIX 85% of sessions; the model's forecast beats VIX as a realised-vol predictor
(corr 0.64 vs 0.60, MAE 4.6 vs 7.6 points).

**Why:** the user's sequence of questions (zero-signal days → mean reversion → vol) ended on
"does the count predict vol beyond VIX"; the half-split said no, the proper model says
"a little, borderline". Pre-registered threshold before use: |DM t| ≥ 2.5 on both y5 and y5cc.

**How to apply:** the count is a feature inside this model, never a standalone signal. Re-run
after `underlying_drift.py --update`; the DM t is the forward test. The base model's 5-session
forecast vs VIX is the variance-premium signal to test next (ROADMAP §2.1 / §2.7b). Report
range-based and close-to-close targets together; Parkinson omits overnight gaps (24% lower).
See [[sweep-drift-underlying-null]], [[exit-signals-real-marks]].

### state-option-inputs-as-horizon-moves

When presenting an option exit or pricing model, express drift as the expected % move of the
underlying at expiry and vol as the one-sigma % move over the remaining hold. Do not show
annualised numbers to the user.

**Why:** On 2026-09-30 a scenario grid labelled drift as ±30%/yr. The user read it as a 30%
swing in NVDA ("an extreme outlier") when it was a ±1.3% expected move over 16 days. The
model was fine; the presentation caused a wrong rejection.

**How to apply:** Convert before printing: move = exp(mu·tau) − 1, one-sigma = sig·sqrt(tau).
Show both columns in any scenario table. See [[user-lsmc-background]]; the model lives in
`research/option_exit/`.

### sweep-alerts-droplet

The golden-sweep watcher runs on the user's droplet at `root@<droplet>`
(hostname `pxq-sports`, Ubuntu 24.04), installed at `/opt/sweep-alerts` as the
systemd unit `sweep-alerts.service`. Deployed and armed 2026-09-22; it fired its first live alert (CRWV) the same afternoon.

It lives there rather than on the laptop because a closed laptop means no poller,
and Quant Data is pull-only — all 31 tools, no webhook or subscription.

Details that are easy to get wrong on that box:

- **It needs `QUANTDATA_API_KEY` set explicitly.** `client.resolve_key()` falls
  back to the bearer token in `~/.claude.json`, which does not exist there.
- **It must use `/opt/sweep-alerts/.env`, never `/root/pxq_sports/.env`.** The
  shared file defines a `SLACK_BOT_TOKEN` for a different app, and inheriting it
  would post these alerts as that bot. The box runs one Slack app per service
  with `<APP>_SLACK_BOT_TOKEN` names.
- **Delivery is the incoming webhook, not the bot token.** The `pxqstocks` app's
  `xoxb-` token was issued with only `app_mentions:read`, `calls:read` and
  `calls:write` — no `chat:write` — so it cannot post. The webhook needs no
  scopes. `Slack.post()` prefers the webhook whenever one is set.
- **The box is busy and small.** Live Kalshi trading bots, ~1 GB RAM free, disk
  74% full. The unit caps memory at 384 MB; the watcher peaks near 113 MB. Keep
  new work there light.
- The venv is `--system-site-packages`: pandas 3.0.5, numpy and pyarrow are
  already system-wide, so the install is 17 MB.

**Why:** the user asked to arm it on the droplet after confirming a sleeping Mac
would miss alerts.

**How to apply:** see [[quantdata-sweep-alerts]] for the screen itself. Deploy
changes by copying the same five files and restarting the unit.

### sweep-drift-underlying-null

On 2026-10-05 the sweep entry was scored in the stock instead of the option
(`research/sweep_events/underlying_drift.py`, write-up `UNDERLYING_DRIFT.md`): favourable move
in units of trailing sigma, beta-adjusted to SPY, paired against five random sessions of the
same name, clustered by ticker-week. Buy-side ≥$500k: 5-session drift vs placebo +0.002σ
[−0.063, +0.069]; ≥$250k −0.013σ ± 0.042σ on 10,984 prints. Sold side flat too. Badge negative.
The only cell clearing zero (1-day, +0.06σ) was +0.13σ in the first half and −0.005σ in the
second. The cumulative forward view decayed from +0.25σ (56 clusters) to zero.

**Why:** option returns could not resolve this (CI ±35 points); in the stock the same prints
give ±0.07σ. It closes the EDGE_TESTS question: the option P&L was the tape plus convexity.
Also caught: dividend-adjusted bars against a raw print spot manufacture a −0.06σ same-day
drift at t = −3.8 — use `adjustment="split"` whenever a vendor spot is the reference.

**How to apply:** do not treat the sweep direction as a directional signal, long or short.
`--update` extends the flow cache and rescores; §5 of the write-up is the forward test. Any
future sweep edge claim should be stated in this space first. The vol fact (RV ≈ 0.93 IV)
remains the only robust result. See [[exit-signals-real-marks]], [[sweep-rule-buy-side-only]].

### sweep-exit-lab-dashboard

Sweep Exit Lab: https://claude.ai/artifact/6rd57Zm8tvCWR55iQKnuko (owned by the user;
declares `db` + `downloads`). Source `out/dashboard/index.html`; data files built by
`python research/sweep_events/dashboard_data.py` (bars/trades/sweeps/golden .js,
caches under `data/`). Republish from this repo with the same file path.

Configs the user saves on the page land in db collection `configs` — read with the
Artifact tool `read_db`, then `research/sweep_events/exit_lab.py` loads an export
into a DataFrame joined to `data/dashboard_trades.parquet` (exact join on
`trade_index` for v2+ exports). Parked configs: [[exit-lab-configs-parked]].

Page needs ~15–20 s to first paint (11 MB of synchronous data); the Chrome
extension could not deliver clicks into the artifact iframe this session, so
verify tab-level changes by reading, not clicking.

### sweep-regime-cut

Run 2026-11-01, `research/sweep_events/regime_cut.py`, write-up `REGIME_CUT.md`,
roadmap item §2.7d. Joins the Tharp labels ([[tharp-market-type-inverted]]) from
the **prior** session's close onto the already-scored tables.

- **The feed cannot be gated on "bear."** The flow window 2024-12 to 2026-10 holds
  **8 bear sessions out of 460**; the golden-badge population puts 17 prints there,
  the option log 18 trades across 6 ticker-weeks. Not a result, a property of the cross.
- **Direction: null in every regime.** bull -0.024σ, sideways -0.006σ, bear +0.195σ,
  all spanning zero; both contrasts span zero; bull flips across halves. One clear cell
  in 24 — bull volatile -0.137σ — negative, i.e. "print into an extended name" again,
  matching the one surviving `MA_GRID.md` cell.
- **Option P&L sideways tilt is MU.** +0.295 falls to +0.114 ex-MU.
- **The lead:** `log(RV5 / entry IV)` is **-0.127 in sideways vs -0.052 in bull**
  (gap -0.088, clustered t -3.6), unchanged by entry IV, name sigma, iv_ratio, prior RV
  or hour; median entry IV and sigma are the same across the two, only realised differs.
  Both halves same sign. Badge-only t -1.7 (287 triggers / 84 ticker clusters).
  **Tharp's volatility band separates nothing** (volatile-quiet gap spans zero).
- **Baseline matters:** SPY's own log(RV5/VIX) by the same label tilts the *other* way
  over 2018-2026 (bull -0.497, sideways -0.373) and is flat inside the vol window, so the
  single-name result is not a market-level regime effect bleeding through — which also
  means it borrows no long-sample support.

**Why:** the regime cut is the Nth conditional cut on this feed and the first one to
move anything; it moved the one effect that was already live, not the dead ones.

**How to apply:** no regime gate on the sweep entry. Condition the short-vol expression
in `WHAT_TO_TRADE.md` on the Market SQN sideways band, as the pre-registered cell in
`REGIME_CUT.md`. Binding constraint is the badge subset (~500-600 triggers to resolve);
the cheap move is extending the vol table back over the full flow window, not waiting.
See also [[sector-and-factor-cuts-null]] and [[winners-vs-losers-nothing-separates]].

### sweep-returns-vs-vol

Asked 2026-11-25 ("is there a correlation between returns and vol?"). Script in the session
scratchpad (`ret_vs_vol.py`); populations: (B) `data/dashboard_trades.parquet` buy-side rows
held to expiry, n=436 over 170 sessions 2025-10..2026-09; (B-badge) the 111 with the vendor
badge; (C) `out/sweep_events/execution_backtest.parquet`, the AUTO-rule replay, 182 lots over
9 sessions; (P) the paper trader's 9 live sessions. Market series: Cboe VIX csv (sanctioned),
SPY daily bars from Alpaca.

- **VIX level (prior close): null** in every population. B session-level Spearman +0.02; the
  tercile means rise (−0.4 / +13 / +49 %) but the medians are −100 / −97 / −42 and the Welch
  test on session means is t 0.9. VIX 1-day change: null. 5-day realised: null.
- **Trailing 20-day SPY realised vol is the one that clears.** B: trade-level rho +0.18,
  session-level +0.21 (p 0.01, 170 sessions); split-half +0.15 (p 0.15) then +0.30 (p 0.01);
  terciles −16 / +17 / +60 % mean, win 28 / 38 / 45 %, P(>+100 %) 17 / 26 / 28 %. Puts carry
  it most (low-RV puts −40 %, high-RV puts +18 %). The tape over the hold (SPY move signed by
  right) explains far more (rho +0.41, t +7.0) and is itself correlated with RV20 (+0.16), but
  in a session-clustered rank regression RV20 keeps t +2.7 beside it. One in-sample cut; the
  pre-registration habit applies before anything is sized on it.
- **(C) and (P) are beta, not vol**: the AUTO sleeve's day P&L tracks SPY's return (+0.67)
  and the VIX change (−0.72) over 9 sessions because the book is net long calls. The +$93.7k
  day was VIX −9.3 / SPY +4.6 %; every losing day was a VIX-up day.

**Why:** the user wants vol tracked beside each day's P&L as the book trades; the live log
needs ~60 sessions before it can say anything, so the historical population answers now.

**How to apply:** when the vol question returns, cite RV20 as the candidate and the tape as
the confound; the VIX level is settled null. The trader's `vol` subcommand (built 2026-11-25,
see [[paper-trader-sweep-signals]]) prints the live table and the rank correlations once 10
sessions exist. See [[spy-vol-model-sweep-count]], [[sweep-regime-cut]],
[[vol-gap-prereg-open]].

### sweep-rule-buy-side-only

The standing entry rule, stated 2026-09-29: **ISO + golden badge, call or put, filled at
`ASK` or `ABOVE_ASK`. Nothing at `BID` or `BELOW_BID`.** Direction then reads off the
right — a call lifted on the offer is bullish, a put lifted on the offer is bearish.

**Why:** it resolves the open question left in [[quantdata-direction-is-side]] — rather
than modelling the aggressor side, drop the sold half entirely. Inside the buy side the
vendor's `sentimentType` agrees with the right on every row (301 CALL→BULL, 134 PUT→BEAR,
zero off-diagonal in the 1,107-trade log), so the ambiguity disappears instead of needing
a sign fix.

**How to apply:** filter `side.isin(["ASK","ABOVE_ASK"])` before anything downstream, and
do not use `vendor_sentiment` or `direction` from the dashboard log as the trade direction
on the full population — they mix buyers and sellers. In the dashboard trade log this
leaves 435 buy-side trades, 111 of them badged, across 53 tickers. `research/sweep_events/ma_grid.py:aggressor()`
implements it and asserts both invariants. See [[golden-sweep-is-ambiguous]].

### tech-confirmation-plus-regime-null

Tested 2026-11-04 (`research/desk/TECH_REGIME_CUT.md`, `tech_regime_cut.py`, 2,947 buy-side badge
prints, 2024-12-02..2026-10-30). Taking only prints where all four `build.tech_checks` pass in the
trade's direction AND Tharp's market type agrees leaves 452 prints: 5-session move −0.093σ
[−0.270, +0.081], 46% positive, −0.133σ [−0.299, +0.035] vs the name-matched placebo. Drop the top
five names (49% of the cell) and it is +0.053 [−0.129, +0.249] — a null, not a negative edge.
Placebo excess is monotone the wrong way across 1/4 → 4/4: +0.026, +0.011, −0.099, −0.112.

**The bear half cannot be asked.** SPY sat in Tharp's bear band on 7 of 480 sessions in the flow
window, so "BEAR print + agreeing market type" is 6 prints (27 using each name's own label).

**Why:** this is the fourth route to the same place as [[play-score-does-not-predict]],
[[winners-vs-losers-nothing-separates]] and [[tharp-market-type-inverted]] — the confirmation
arrives after the move. Direction filters on this feed have now been tried by score, factor,
sector, regime, MA state and technical confirmation; all null.

**How to apply:** do not re-run a *directional* conjunction on this feed. The open variant is the
conjunction against the **vol** side, where `sweep_events/REGIME_CUT.md` §C has the repo's one
regime-conditional effect (RV/IV −0.127 sideways vs −0.052 bull, t −3.6) — that points at selling
premium, consistent with [[trade-thesis-is-short-vol]], not buying direction.

## The vol side, run the same day

Ran the vol version too (`research/desk/VOL_TECH_CUT.md`, `vol_tech_cut.py`, 2,923 prints):
**4/4 confirmation is wrong in sign there as well — it destroys the premium instead of sharpening
it.** In a sideways tape, 4/4 prints run −0.157 log(RV₅/IV) against −0.284 for the rest, gap
**+0.127 [+0.026, +0.226], t +2.44**, interaction `four × sideways` +0.135 (t +2.50) through every
control. Null in a bull tape (−0.015). Survives ex-MU (t +2.27), same sign both halves, weakens to
t +1.45 ex-top-5 names. One cell of ~15 — a pre-registrable lead, not a result.

Mechanism: a 4/4 name in a flat tape is not quieter (realised 0.476 vs 0.478) but its IV is
*cheaper* (0.566 vs 0.603) — the premium is in the messy names. If anything trades, it is the
**inverse** filter.

Also confirmed: `impliedVolatility` in badge_flow is a **percent**, not a decimal
(`sweep_alerts.py:612`); forgetting the /100 puts every log ratio ~4.6 too low. And the REGIME_CUT
§C baseline reproduces to three decimals on a daily-bar estimator (sideways − bull −0.048
[−0.119, +0.022], t −1.34), which is the badge-only figure — the whole-feed t −3.6 does not hold
on badge flow alone.

### tharp-market-type-inverted

Built 2026-11-01 in `research/tharp_regime/` (write-up `THARP.md`). Van K. Tharp
published no academic paper on market types — the method is from his books and
the monthly *Van Tharp Report*, so the implementation is a reconstruction from
his stated spec (Market SQN = 10 x 100-day daily Sharpe for direction; ATR% in
its own trailing percentile for volatility). The bear-side band edges and the
3-year percentile lookback are assumptions, exposed as `TharpConfig` kwargs.

Findings on SPY 2018-05-18 to 2026-10-30 (2,125 days):
- Labels are persistent (bull quiet self-transition 96%) and face-valid, but the
  bear band is only 4.3% of days with a **1-day median run** — 91 days in six
  calendar pockets, 14 of them in the second half.
- Direction predicts 20-day return **backwards**: bull +0.62%, bear +4.22%;
  strong bull is -1.80% vs rest (t -2.12). Circular-shift placebo p = 0.069, so
  the sign is stable across all 7 sensitivity configs and both halves but is not
  significant. It is the same extension-conditional reversion as
  [[fade-settled-no]] reached from another direction.
- Volatility band forecasts volatility monotonically (12.8% -> 18.7%) but is
  dominated by plain trailing realised vol (R² 0.046 vs 0.218 at 20 days). The
  70/85 percentile cut separates nothing.
- Traded long/flat it loses: bull-only 5.6% CAGR vs 12.9% buy-and-hold; the only
  real benefit is drawdown (-16% vs -34%). "Not bear" is worse than buy-and-hold
  on every axis including drawdown.

**Why:** the ask was a Tharp regime algo; the algo works, the trading claim
attached to it does not, and the reason is mechanical (a trailing Sharpe is high
after a run).

**How to apply:** use the labels to describe the tape, never as a return signal
or a vol input. The live thread is Tharp's `strong bull` band as a
parameter-free "extended" gate on the reversion sleeve, with cluster-aware power
accounting — six events, not 2,125 days.

### timesfm-vol-model

Ported into the repo on 2026-10-13: `research/sweep_events/timesfm_forecast.py` caches forecasts to
`data/sweep_events/timesfm_forecasts.parquet` (covariate variant: lvix2, r, absr past-only; from
2017-01-03), `vol_model.py` reads the cache and reports every table against both the full base and
"full base + TimesFM", with a post-cutoff DM line (sessions ≥ 2023-12-01). Write-up: `TIMESFM.md`.
`timesfm[mlx]` 3.0.2 is in requirements.txt and the project .venv (Python 3.13, M3; Apple silicon
only, so the droplet cannot run it). Checkpoint `google/timesfm-3.0-pytorch`, ~1.3 GB in
~/.cache/huggingface. Full rebuild ~1 h; the daily extension ~2 min.

Results (1,950 OOS sessions from 2019-01-02):
- Raw zero-shot ≈ HAR at one day, worse at five (R² 0.488 vs 0.554): the median path mean-reverts
  too fast. It is a learned HAR, not new information: stacked, it displaces lrv22 (0.33 → 0.03).
- Stacked beside the full base: DM t −3.5 / −2.1 / −3.6 on y1 / y5 / y5cc. After the pretraining
  cutoff (717 sessions) only y5cc survives: t −2.2, QLIKE t −3.5, R² 0.232 → 0.254.
- 10-90 band covers 80-82% of next-day log variance zero-shot; the quantiles are the useful new
  object for the variance-premium trade.
- AAPL mechanics notebook (`research/timesfm/timesfm_mechanics.ipynb`, 2026-10-13, caches in
  data/timesfm/): price median = random walk + extrapolated trend (hit rate below "always up");
  raw vol ties HAR at one day, calibrated matches HAR at five, stacked adds nothing to HAR+VIX on SE
  (QLIKE borderline); 10-90 bands cover 80-81% on variance and on 5-day price; raw 5-day vol
  forecast sits 0.21 log points low because it exponentiates a median (integrate exp over the
  quantiles instead); context 2,048 beats 1,024. A fixed window must clamp its start:
  `values[i-CTX+1:i+1]` with a negative start is an empty context and the model returns garbage.
- The ISO count is orthogonal to TimesFM: beside the augmented base its y5 OOS DM t goes −1.9 → −2.1
  ($1M), −1.7 → −1.9 ($250k); y1 and y5cc still null. The 2.5 bar stands.

**Why:** the user asked whether TimesFM could help "our model" and then said "do it" to porting it as
a feature, re-testing the count beside it, and running it forward.

**How to apply:** promotion threshold stated in TIMESFM.md §5: post-cutoff y5cc DM t ≤ −2.5 on both
losses, y5 not moving against it. Never use raw TimesFM at five sessions. Run `timesfm_forecast.py`
before `vol_model.py` when extending the forward test ([[spy-vol-model-sweep-count]]).

### tqqq-0dte-afternoon-short-vol

TQQQ lists Mon/Wed/Fri expiries, so 0DTE exists three days a week. Code `research/tqqq_0dte/`
(fetch.py, backtest.py), data `data/tqqq_0dte/` (stock + option 1Min, Sep 2026 →), out
`out/tqqq_0dte/days.parquet`. Entry = trade VWAP 12:58–13:05 ET (no historical quotes), $0.01/leg
slip, settle at the 15:59 close, half days dropped. Not committed.

**Results.** Past month (11-04 → 12-02, 12 days): ATM straddle +$17/lot total (+$1/day on a $58–159
credit), the afternoon move averaged 0.91× the 13:00 straddle; 11-20 and 11-25 alone cost −$248.
Strangle at ±implied +$90 (83% win), condor ($2 wings) +$86 on 8 fillable days, iron fly −$122,
a 2×-credit stop made it worse. Three months (37 days): straddle +$293, t 0.76.
By the 12:00 CT state: morning range ≥ 3.3× the straddle ("wild") loses, quiet mornings win
(in-sample t 1.6, Spearman 0.24), but a cut fixed on Sep–Oct did NOT work in November.

**Six months, event days excluded (user's rule, 2026-12-04):** `events.py` builds the calendar
(BLS official, Fed official, BEA official, retail sales third-party, ISM by rule) and drops any
expiry day with any release. Mon/Wed TQQQ expiries only began mid-Aug 2026, so 54 expiry days
06-05 → 12-02, 22 with events, 32 clean. Clean: short strangle at ±straddle +$222 (88% win,
worst −$65, t 1.70); straddle +$216 (t 0.63); condor +$53 on 18 fillable days; fly −$134.
Range mornings beat trend mornings again; the walk-forward quiet-morning cut split trade/skip
+$87/+$87, so it adds nothing.

**How to apply:** treat it as no edge yet; the user wants event days excluded entirely, not just the afternoon
window; extend `events.py` FIXED by hand for new months. TQQQ
options are American, physically settled: a short ITM leg at the close is assigned shares.
See [[tqqq-put-rules-backtest]], [[alpaca-option-bars-expired]], [[trade-thesis-is-short-vol]].

### tqqq-put-rules-backtest

Backtest of a 16-rule social-media post (TQQQ, green Ichimoku cloud + RSI<50 + red day +
IV>50%, skip mega-cap earnings weeks, 30 DTE, strike paying 5% of collateral, close at 50%,
30% cash floor / 30% per position, 3 trades a month). Page:
https://claude.ai/artifact/3tRwdouHxikdfs5m2hTePV · code `research/tqqq_csp/`
(engine.py, run_backtest.py, calibrate.py, build_page.py; spec + results in tqqq_csp.md) ·
data `data/tqqq_csp/` (option_bars_1Day.parquet: every TQQQ put, 148 weekly expiries
2024-02 → 2026-11; megacap_earnings.parquet; iv_daily.parquet) · out/tqqq_csp/. Nothing committed.

**Results.** Real tape 2024-01-18 → 2026-12-01, $15K whole contracts: $16,119 (+7.5%, CAGR
+2.5%, MDD −21%), 29 trades, 86% won, 4 assignments cost −$2,913 vs +$4,031 of winners.
TQQQ B&H +110%, QQQ +64%. Fractional +11%; wheel (hold assigned shares to the strike) +24.5%
with −34% MDD; no filters at all +34% (293 trades). Proxy 2016–2026: rules −11% (MDD −37%),
wheel +100%, QQQ +560%, TQQQ +2,382%. Bootstrap: P(reach $100K in 20 yrs) = 0% for the
rules on either layer; post's arithmetic is 5.25%/mo → 3.1 yrs.

**Why:** a 5%-of-strike credit is a strike ~4% under spot on a ~55%-IV fund (1σ/month ≈ 16%);
the 50% buy-back caps winners at 2.5% of collateral and leaves the tail. Filters are noise with
29 trades. Holding assigned shares is just long TQQQ.

**How to apply:**
- Alpaca serves DAILY option bars for expired contracts (`timeframe=1Day`), 100 symbols a call,
  ~20 s for 10k contracts; unexpired contracts 403 ("OPRA agreement is not signed") — fetch
  only expiries < today. Construct OCC symbols from a strike grid; unlisted ones return nothing.
- **Splits inside an option backtest**: TQQQ split 2:1 on 2025-11-20 (also 2017-01-12 3:1,
  2018-05-24, 2021-01-21, 2022-01-13 2:1). OCC turns one $100 put into two $50 puts and the
  symbol changes; without that adjustment the real layer read −24% instead of +7.5%.
  `engine.SPLITS` handles it. Check raw/adj ratio jumps before trusting any raw-price option P&L.
- TQQQ 30-day ATM IV ≈ 0.155 + 2.40 × VIX (R² 0.74; median 55%, >50% on 73% of days);
  the 4%-OTM strike's IV ≈ −0.03 + 3.80 × VIX (skew). The proxy landed within 2 pts of the
  real result on the overlap. Reusable for any TQQQ/VIX-mapped option study.
- Mega-cap earnings dates back to 2015: EDGAR 8-K Item 2.02 via `research/fundamental_ls/edgar.py`
  submissions (+ older "files" chunks); keep the LAST 2.02 filing per quarter (TSLA files
  delivery 8-Ks as 2.02); AVGO pre-2018 is CIK 1649338. Robinhood calendar fills 2025-10 →.
- See [[alpaca-option-bars-expired]], [[sec-edgar-sanctioned]], [[index-and-macro-csv-sanctioned]].

### trade-thesis-is-short-vol

Written 2026-10-20 at the user's request, after they asked how anyone makes money from this
research: `research/WHAT_TO_TRADE.md`, linked from the top-level README and
`sweep_events/ROADMAP.md`. Every number is cited to the file that produced it; all citations
were verified against the files before publishing.

The one surviving effect, confirmed four independent ways: RV/IV median 0.93 on the sweep
contracts in all 12 cycles; iv_ratio predicts the forward RV ratio at clustered t≈11; the ATM
straddle on sweep sessions beat random sessions by 18.6 points for the SELLER (badged 37.6, t 4.5);
SPY realised below VIX on 85% of sessions by 5.0 vol points. Ranked expressions: (1) single-name
short vol at the print — ROADMAP §2.1, pre-registered, data on disk, strongest t in the sweep work;
(2) the index premium sized by the vol model's forecast gap, since the model beats VIX as a realised
predictor (corr 0.64 vs 0.60, MAE 4.6 vs 7.6 pts); (3) the money made by not trading — the long book
was −41%/−42% and the spread is 5–10% of premium, larger than any edge measured.

**Why:** the project began by buying options on sweep signals. Every directional reading is now
closed (drift null to ±0.07σ, exits beaten by hold, gamma/MA/bursts rejected), and the jump
rejection — sweeps precede *smaller* moves and falling vol — is the premium seller's entry
condition. The same fact read the other way round.

**How to apply:** defined-risk structures only; `ACCOUNT_SIZING.md` found a 91% chance of halving
at a 10% cap on a strategy whose tail was *capped*, and short vol has no cap. Do not encode
"hold calls, cut puts" (that is the 2025-26 tape). Run ROADMAP §2.1 before anything else.
See [[sweep-drift-underlying-null]], [[exit-signals-real-marks]], [[spy-vol-model-sweep-count]].

### user-lsmc-background

The user has used least-squares Monte Carlo (Longstaff-Schwartz) in past work and asked for a
real-time sell-vs-continue model for long option positions on that basis (2026-09-30).

**Why:** They can be addressed at the level of continuation values, basis functions, and
P- versus Q-measure without explanation. The productive conversation is about the inputs
(forward vol, drift, IV path), not the regression.

**How to apply:** Skip the LSMC primer. Frame exit questions as "what does the real-world
measure have to look like for hold to beat sell". Prior empirical attempt and its verdict live
in `research/sweep_events/stopping.md`; the model-based prototype and plan are in
`research/option_exit/`. See [[sweep-exit-lab-dashboard]] and [[exit-lab-configs-parked]].

### venue-kalshi-and-polymarket-us-only

Said 2026-12-07: "dont use polymarket international."

**Why:** international Polymarket is not a venue the user trades; edges measured there are not capturable.

**How to apply:** for any prediction-market strategy, recorder or backtest meant for trading, use Kalshi or Polymarket US.
International history may be cited only as motivation, labelled as such. See [[polymarket-vs-options-arb]].

### vol-gap-prereg-open

**OPEN pre-registration.** `research/desk/VOL_PREREG.md`, frozen 2026-11-04 — do not change any
parameter in it while the test is open. Claim: inside a sideways SPY Tharp tape, 4/4 desk
technical confirmation marks a *thinner* vol premium. Statistic `gap = mean(rv_vs_iv5 | 4/4) −
mean(rv_vs_iv5 | not 4/4)`, predicted positive; discovery +0.127 [+0.026, +0.226], t +2.44.

Accrual opens **2026-11-05** (2026-10-31..11-04 discarded as a buffer; discovery ended 10-30).
Runner `research/desk/vol_oos.py` daily, append-only ledger `out/desk/vol_oos.parquet`, running
report `research/desk/VOL_OOS.md`. Stop at 775 scored prints or 2028-11-05; futility stop if the
estimate is negative at ≥400. **No interim result may stop it for success.**

**Why:** the effect is one cell of ~15, non-monotone across checks-passed (3/4 is richest, 4/4
the outlier), and weakens to t +1.45 ex-top-5 names — see [[tech-confirmation-plus-regime-null]].
It survives ex-MU and both halves, which is why it earned a test rather than a trade.

**How to apply:** horizon is ~1.9 years (1.6 qualifying prints per calendar session) for 79%
power at the discovery effect, and only 34% power if the true effect is half that. Say so
whenever it comes up — a null at the stopping date does not mean zero. Two gotchas already paid
for: badge_flow `impliedVolatility` is a **percent**; and `load_bars` returns a shorter history
for recently-listed names when asked from a later start date, so the runner uses `THARP_START`
to match the discovery population.

**Not installed:** the launchd job `research/desk/com.pxq.voloos.plist` is written and lints
clean but the harness blocked arming it — the user must `cp` it to ~/Library/LaunchAgents and
`launchctl load` it. Until then accrual only happens when the script is run by hand.

### volume-profile-dashboard

https://claude.ai/artifact/KGShGLYfRkrnnJjhFczdBS — built 2026-10-25 from the
Dashboard artifact type. Hero chart switches its x-axis between one session's
minutes and an adjustable 2-45 day range; profiles split by hourly bracket on a
light-to-dark ramp (hours are ordered, so sequential, not categorical).

Six attached JSON datasets, all `fixed: true` exports: `vp_sessions` (289
sessions), `vp_bins`/`vp_minutes`/`vp_nodes`/`vp_brackets`/`vp_bracket_stats`
(45 most recent), `vp_composite`/`vp_composite_stats` (every window 2-45,
precomputed in Python so the page never re-derives a value area in JS).

**The export script was never committed** — it ran in the session scratchpad,
so the datasets cannot currently be regenerated. Rewrite it into
`research/volume_profile/` before the next refresh.

The type's own post-write check reports `32 / output / not_a_number` and would
not clear across three page versions; the count never moved, which points at
the prescribed `<th data-field>` header marks whose text is a column label
rather than a number. Not independently verified as correct.

**Why:** composite windows and hourly brackets are the two cuts the user asked
for after the session view; the findings they produced are in
[[volume-profile-engine]].

**How to apply:** update it with the `ArtifactData` tool (store documents, not
a file publish); a new dataset needs an asset upload then a `datasets/<id>`
write. Marked values must carry the bare number — units and words go outside
the marked span, computed values go through a `dash.calc`.

### volume-profile-engine

`research/volume_profile/` (built 2026-10-25): session + developing volume
profile from 1-min bars, with `levels.py` as the CLI. User trades the
session/developing profile intraday, flat by close — that's what it's shaped
for. Engine only; **no edge has been tested.**

The non-obvious part is that bin width decides whether the POC is a level or
noise. On META at a $0.10 grid the heaviest bin holds under 5% of session
volume, so the POC is an argmax over near-ties — median $1.00 and p90 $7.62
disagreement between volume-allocation methods. At $0.50 (~40 bins of the
median session range) it holds 15% and the disagreement goes to zero. So:
always report `poc_share` with a POC, and calibrate the grid on a fixed
252-session window — the snap to 1/2/5 means a shorter lookback can flip the
width and move every level.

`Levels.bimodal()` is a method, not a property, because its thresholds were
picked by eye and it flags 113 of 278 META sessions. Use `dip`/`poc_share`
as continuous features; do not filter a backtest on the flag.

Two findings from the hourly/composite work (2026-10-25), not yet in the repo:
a bracket's POC holds a median **24%** of its own volume against 10.9% for the
session POC, so the hourly POC is the *firmer* statistic — narrower window,
firmer argmax. And the heaviest hour's POC is within two bins of the session
POC in only **27%** of sessions: the day's shelf is built across hours, not
inherited from the busiest one. Composite profiles are worse than either —
only **10 of 44** trailing windows have a POC clearing 7%, and at 5-10 sessions
the value area spans ~75% of the range, because over a trending stretch a
composite traces the path instead of finding a shelf.

**Why:** the repo's directional hypotheses have all nulled ([[sweep-drift-underlying-null]],
[[oversold-reversion-is-null]], [[fade-settled-no]]). Volume profile's real
claim is about path, not direction — traversal speed through LVNs vs chop in
HVNs — which points at [[trade-thesis-is-short-vol]] rather than at an entry
rule.

**How to apply:** read `research/volume_profile/README.md` before changing the
construction; the findings section records why each default is what it is.
Pin `--width 0.5` for META when reproducibility matters. If a pre-registration
gets written, aim it at hourly nodes rather than daily ones. Dashboard at
[[volume-profile-dashboard]].

### winners-vs-losers-nothing-separates

Run 2026-10-28 ("what differentiates the winners from losers").
`research/desk/winners.py`, write-up `research/desk/WINNERS.md`, rows in `out/desk/winners.parquet`.
2,861 buy-side signals with a settled 5-session outcome, 226 names, 2024-12 to 2026-10, outcome =
market-adjusted idiosyncratic move in sigma units, clustered by ticker-week, split halves.

**70 cells scored, 4 cleared zero, chance predicts 3.5 — the scan found nothing.** Two of the four
are mid-terciles with flat tails (classic noise shape). Baseline: −0.067σ, 49% positive.

**1. A concentrated lottery.** p5 −17.9% / median −0.2% / p95 +17.6%; top decile +20.8%,
**53% of all positive P&L comes from the top 10%**, concentrated in MU (59), AMD, NBIS, TSLA —
the same concentration as EDGE_TESTS §2.

**2. The one cell with a mechanism: a call bought into a run.** BULL × high 20-day momentum
**−0.295σ (n=676)**, the biggest cell; `direction = BULL` is the only split-half-stable cell
(−0.193, H1 −0.25 / H2 −0.14) *because* bullish prints cluster on names that already ran (676/1476
vs 278/1385 for bears). Within bulls spearman(momentum, outcome) −0.077. Same direction as
MA_GRID §4, [[fade-settled-no]] and the −0.115 on technicals in [[play-score-does-not-predict]].
The bear side does NOT mirror it (+0.052), so it is a veto candidate, not a law.

**3. Correction worth remembering: "only 30% of signals beat the implied move" is NOT a finding** —
a fairly priced option gives 31.7%, and the fair median ratio is 0.674 (median |Z|), not 1.
Measured right: median 0.639 [0.597, 0.692] vs fair 0.674 → **~5% rich, the CI contains fair**;
mean 0.782 vs 0.798. Flat across IV terciles. So at a 5-session horizon on the badge buy-side
population the premium is thin and **smaller than the 5-10% round-trip spread**. This does not
contradict [[trade-thesis-is-short-vol]], which measured to expiry (RV/IV 0.93) and over 10
sessions — different horizon, different population.

**How to apply:** never compare |move| to a 1-sigma implied move without the 0.674 / 31.7%
benchmark — it manufactures a fake edge. Do not add a momentum filter to the desk off cell 2
alone; it is one cell of seventy with an asymmetric story. See [[premium-desk]].

