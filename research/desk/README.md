# desk — a sweep at the edge of a volume profile

One page around one play, in the user's words: **a sweep that prints near the edge of a
volume profile is the trade, if the name is technically and fundamentally right and there is
a catalyst.** The option's implied vol against its own history, its skew and VIX are the
*risk gauge* on what that option costs — not the trade. The page scores every print that
cleared the deployed sweep screen on those five things, ranks the plays, states a plan off
the profile's levels, and reads each open lot as hold / trim / sell.

```bash
source .venv/bin/activate
python research/desk/serve.py                       # LIVE: http://127.0.0.1:8086 — rebuilds every 15 s in market hours
python research/desk/build.py                       # one snapshot of the last 3 sessions -> out/desk/
python research/desk/build.py --live                # one snapshot including today's tape and developing profile
python research/desk/build.py --sessions 10 --asof 2026-10-23
python research/desk/build.py --no-minutes          # skip the 1-minute pulls; no profiles, no edges
python research/desk/build.py --names MU AMD        # a subset, for a fast rebuild
pytest research/desk/test_build.py -q               # the pure pieces, no network
```

Then republish `out/desk/index.html` to the existing artifact (pass its URL as `url`) — the
artifact is a snapshot; the live page is the localhost one.

## The window, and what moves in real time

The print window is the **last 3 sessions** (`--sessions`, default 3). Within it, the **edge, the
plan, the play gate and the score are recomputed on every build** against the live spot: the level
set and ATR14 come from the last settled session (they cannot change intraday, and today's
developing VA is context, never an edge), the spot is Alpaca's latest trade, and the option's
spread is a fresh snapshot. So `edge` is where price sits *now* and the plays list rotates
through the session; `edge_print` keeps the geometry at the moment the sweep fired, shown beside
it on the name panel. Slower inputs inside the score are honest about their cadence: technicals
are complete daily bars (by design -- the in-progress bar never enters a moving average), IV rank
and 25-delta skew re-pull per name on the 30-minute slow-lane cache, fundamentals and the
earnings calendar are daily or slower. The stamps strip ages each lane.

## Clicking a play

Selecting a card (or a row) opens the name panel, and the plan card leads with **the stock itself**:
the last 3 sessions of 5-minute closes (`names.<T>.path`), one subpath per session so the overnight
gap stays a gap, with the live edge, the stop, the target and the swept strike drawn across it and a
dot on every print of that name -- hover for its contract, premium, side and score. Under it the score
is shown as the sum it is: `score.derivation` carries, per component, the rule in words, every term
that fired (and every one that did not), its contribution, then `raw x weight = points`, ending in the
total. Nothing is re-derived in the page -- the arithmetic is emitted by `score_print`, so what you
read is what was computed.

## The readout

A play is eight values, built once by `readout(p)` and used by both the card and the name panel:
**Score · The print** (strength word + premium, routing, side) **· Volume profile** (the live edge)
**· Technicals** (checks passed) **· Market type** (Tharp) **· IV** (rank, skew, vs realised)
**· Option volume** (today, vs OI) **· Reward / risk** (with the stop and target). Green and red
outlines carry the judgement. Above them sits one sentence — the setup framing — and nothing else.

## Bursts

A print carries `cluster` when others in the same name **and direction** landed within
`CLUSTER_MIN` (15) minutes: the count, the summed premium, the span, and how many were bought.

Since 2026-11-02 it is a **scored component, weighted 20 of 100** — above everything but the edge
— at the user's instruction. The raw score counts agreement by side (`BURST_SOLD`: a bought print
1, a sold one 0.5, the print itself included), reaches 1.0 at `BURST_FULL` units, and takes
+0.25 when the burst totals `BURST_PREMIUM`. The other six weights were rescaled by 0.8 to keep
the total out of 100, so `WEIGHTS` is now 16/24/20/12/12/8/8.

**This contradicts the measurement and the page says so.** ALERT_BURSTS.md found consecutive
alerts add nothing to the forward move and that a burst marks a move already made; SCORE_BACKTEST.md
tested the six-component score, not this one. The burst is a component, never a gate — it cannot
make a sold print or an edgeless one into a play. Watch the forward record at the foot of the name
panel: that is where it will show up if it is wrong.

## Prose on the page

Every explanation is a closed `<details class="ev">` — the `note()` helper in `page.html`, or a
`<details>` wrapper around the static `#ev-*` paragraphs — and every secondary card on the name
panel is a `foldCard`: heading plus one line of numbers, body closed until asked for. Nothing was deleted; it is one click
away and the page opens with numbers. Keep it that way when adding a panel: a caption is one
line, the evidence goes in a note, and anything the tiles already say does not get repeated in
the rows below them.

## The contract's own tape

`option_now` keeps the snapshot's `dailyBar` and `prevDailyBar` as well as the quote, so every
print carries **today's volume on that exact contract** (`now.volume`, `trades`, `vwap`, the
session's high/low, and the prior session's volume) at no extra API cost. The row adds `vol_oi`
and `vol_vs_print`. It reads as a tile on the plan card, a line in the detail rows and a column
in the prints table, green when volume is at or above open interest. Mind the denominator: the
OI is the vendor's figure **at the print**, not today's — OI settles overnight, so the ratio is
indicative, not exact.

## Reading one play

The name panel is ordered the way the decision is made. The plan card opens with a strip of the
six numbers it turns on — distance to the edge, entry, stop, target, reward/risk, what the option
costs, and the move since the print — each outlined green or red so a bad one is visible without
reading. Under it sit the detail rows and then the score as its arithmetic. The **record card runs
full width at the foot of the panel**: the price line with every sweep drawn on it, then
`priorSweeps` — every buy-side sweep this name printed in the tracker window with what the stock
did for five sessions after each (D0..D5, best, worst), topped by four tiles (how many prior
sweeps, how many went their way, the mean move, mean best/worst). That table is the only
out-of-sample read on the desk; the score above it is not.

## The market-type overlay (Van Tharp)

`tharp_panel` labels every name on the desk, and SPY, with Van Tharp's market type —
`research/tharp_regime/tharp.py`, Market SQN (10 x the 100-day daily Sharpe) for direction,
ATR% in its own 756-day percentile for volatility. It loads its own daily history from
`THARP_START` (2018) because the percentile needs 500 ranked days after a 100-day ATR; the
desk's two-year panel cannot produce one. Cached per settled session, ~0.3 s for the load and
0.03 s a name. It shows up as a tape tile (SPY's type), a ribbon over the price line and under
the 20-session chart (colour = direction, solid = the volatile band), and a card on the name
panel.

**It feeds nothing.** The direction band predicts the next 20 days backwards on SPY (THARP.md)
and is null in every band on this feed (REGIME_CUT.md), which also holds only 8 bear sessions
in 460. The one cell that moved anything is the vol risk premium being about twice as rich in
the sideways band (log RV5/IV -0.127 vs -0.052, clustered t -3.6) — context for what the option
costs, not a reason to take or skip the trade. The panel says so on the page.

## Live, and what "live" covers

`serve.py` runs `build(live=True)` on a loop and serves `out/desk/` on 127.0.0.1 (never
0.0.0.0). The page polls `desk.json` every 20 s (a 304 costs nothing) and re-renders in place —
sort, filters, selected name and scroll all survive. **The claude.ai artifact is a snapshot**:
nothing in the artifact runtime can poll a server from a browser tab (`files` needs a
claude.ai/code project, `mcp` host servers answer only in the desktop app). The loop writes
`out/desk/artifact.html` (the bare fragment) every cycle, and a session cron job in Claude Code
copies it to `artifact_snapshot.html` and republishes it every five minutes in market hours —
so the link moves at a five-minute cadence while that session is alive (session-only, expires
after seven days; re-create it with CronCreate). The banner on the link says so. A strip under the header stamps every lane with its own
"as of" and turns a stamp amber when it is older than its cadence:

| Lane | Cadence | How |
|---|---|---|
| today's prints | every build | `fetch_badge_flow.fetch_session(today)` straight from Quant Data; cached sessions for the rest of the window |
| spots | every build | Alpaca latest trade, IEX — structure only |
| today's developing profile | every build | Alpaca's unsettled 1-minute tail on the **SIP** feed — consolidated volume, but 15 minutes delayed on this plan (the IEX feed is real-time and carries ~3% of volume, useless for a profile); the value area is marked *developing* and is never an edge |
| option quotes, IV, greeks | every build | Alpaca indicative snapshot on every live swept contract |
| lots | every build | `exit_monitor.mark_all` on open lots |
| IV rank, skew, term, news | every 30 min per name (`--slow-ttl`) | Quant Data, cached in `out/desk/cache/<SYM>.json` |
| daily bars, technicals | once per settled session | Alpaca; the in-progress bar never enters a moving average |
| vol model, VIX | daily after the close | `vol_model.py` — not in the loop |
| vol model on the name (HMM) | once per settled session, in the loop | `hmm_block` fits `research/regime_detection/hmm_core.py` on the name's history from 2018, warm-started from `out/desk/cache/<SYM>.json`; the IV tile's realised leg (HMM.md) |
| earnings calendar | before each season | Robinhood MCP via Claude, then `earnings.merge()` — **cannot be scripted**; the stamp goes amber after 7 days |
| guidance, fundamentals panel | daily / monthly jobs | their own pipelines |

Build time: the first cycle pulls every slow lane and the settled minutes (~3 min for 22 names).
After that the complete-session profile work, each print's edge, the daily panel, the per-session
counts and the settled minute frames are cached in memory until the next session settles, and
today's bars for every name come in **one** Alpaca request — a warm cycle is **~2 seconds**.
Never route a live loop through `load_bars` for minutes: the cache layer gunzips, slices and
re-gzips each name's whole minute history on every call (META's runs back to 2016), which was
14 s of a 15 s build and 60+ s of a cycle under the GIL.

| File | What |
|---|---|
| `build.py` | the builder — screens the prints, pulls per-name data, scores, plans, writes `out/desk/desk.json` and `index.html` |
| `page.html` | the page template; `__DESK_DATA__` is replaced by the payload |
| `serve.py` | the live loop: rebuild every 15 s in market hours, serve on localhost, atomic sidecar writes |
| `test_build.py` | invariants on the edge geometry, the plan, the score and the lot read |

## What is on it

| Region | What it shows |
|---|---|
| **Plays** | one card per name and direction for every *bought*, unexpired print at or near an edge, ranked by the score: the setup sentence, the swept contract and the house expiry, the plan (entry zone, invalidation, target, reward/risk, the 1σ five-session move), the score breakdown, the catalyst, the cost |
| **Risk gauge** | VIX against the vol model's five-session forecast in one word (heavy / normal / light), the gap's percentile since 2019, the 1σ index move, realised-below-VIX over 250 sessions, the TimesFM band, screened prints per session |
| **Prints** | every print in the window: side → direction, premium, the nearest edge at the print in ATR, the setup, the score, tech checks passed, fundamental rank, catalyst, IV rank and skew on the side bought, next earnings |
| **The name** | the plan card; the session profile with every level drawn and labelled (composite VA, prior session, naked POCs, the swept strike, the stop and the target, the ±1σ bracket), the developing POC, twenty sessions of value areas with the composite VA; the vol gauge (IV rank for calls and puts, 25Δ skew per expiry, the term structure); catalysts (earnings, guidance, headlines); fundamentals (panel rank by family, tear sheet); technicals with the four checks |
| **Open lots** | `positions.json`, marked live by the exit monitor: HOLD / TRIM / SELL with each reason's backtest record, the plan's stop and target, the LSMC verdict |

## On the droplet

Deployed 2026-10-29 as `premium-desk.service` at `/opt/premium-desk`, serving
**127.0.0.1:8086** behind the SSH tunnel — the box has no firewall and already exposes 8000
publicly, so nothing here binds to 0.0.0.0 (`flow-dashboard-droplet`).

```bash
ssh -N -L 8086:127.0.0.1:8086 root@192.241.254.230     # then http://127.0.0.1:8086/index.html
ssh root@192.241.254.230 'systemctl status premium-desk'
ssh root@192.241.254.230 'journalctl -u premium-desk -n 50 --no-pager | grep "built in"'
```

Layout: its **own** venv (`/opt/premium-desk/.venv`, 341 MB) so the live alerter's venv is never
touched; `.env` at mode 600 carrying the Alpaca **paper** keys, the Quant Data key and the
`DESK_*` knobs; code and the 58 MB of data artefacts rsynced from this repo.

**The box runs eight live Polymarket bots with real capital and was already swapping**, so the
unit is capped rather than trusted: `MemoryHigh=550M` throttles it, `MemoryMax=750M` kills it,
`Nice=10` / `CPUWeight=20` / `IOSchedulingClass=idle` make it yield. Under pressure the kernel
reclaims from the desk and, if it must, kills the desk — never a bot holding positions;
`Restart=always` brings it back on the next cycle. Measured: 404 MB for a cold build, 508 MB
peak in the unit, 42 s cold and **5 s warm** at a 60-second cadence.

`DESK_PROFILE_SESSIONS=20` (from 30) trims the settled-minutes cache, which is what dominates
the footprint — `load_bars` gunzips a symbol's whole minute history before slicing, so the peak
is transient decompression rather than retention.

**Redeploy:**

```bash
rsync -az --exclude='__pycache__' research/desk root@192.241.254.230:/opt/premium-desk/research/
rsync -az research/regime_detection/hmm_core.py root@192.241.254.230:/opt/premium-desk/research/regime_detection/   # the name's vol model
ssh root@192.241.254.230 'systemctl restart premium-desk'
```

**What the droplet still cannot do.** The earnings calendar is a Robinhood MCP pull, so it is
refreshed from the Mac and rsynced. TimesFM needs MLX (Apple silicon), so `vol_model.parquet`
and `timesfm_forecasts.parquet` are shipped from the Mac too and go stale until they are — the
page's stamps strip shows how stale. The artifact republish needs a Claude session and does not
run here at all. The badge cache *is* self-healing: `fill_badge_cache` fetches any missed settled
session on the next cycle.


### Keeping the tunnel up

`com.pxq.desktunnel.plist` is a LaunchAgent that holds the forward open and reopens it after
sleep, a dropped link or a droplet reboot:

```bash
cp research/desk/com.pxq.desktunnel.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.pxq.desktunnel.plist
launchctl print gui/$(id -u)/com.pxq.desktunnel | head -20     # state, last exit
tail -f /tmp/pxq-desk-tunnel.log
```

**It needs the key passphrase in the login Keychain**, because a LaunchAgent at login has no
ssh-agent. `~/.ssh/id_ed25519` is passphrase-protected and was only reachable through the agent,
so run this once (it prompts for the passphrase):

```bash
ssh-add --apple-use-keychain ~/.ssh/id_ed25519
```

`~/.ssh/config` defines the `pxq-droplet` host with `UseKeychain yes`, which is what lets ssh
read that passphrase without an agent. Without this step the job fails silently at every login
with `Permission denied (publickey)` in the log.

To stop it: `launchctl bootout gui/$(id -u)/com.pxq.desktunnel`.

## The edge, exactly

A print's **edge** is the nearest level that **existed before the print**, in ATR14 units:
the prior session's VAH, VAL, high and low; naked POCs of the last 30 sessions; the
20-session composite VAH and VAL. *At* is ≤ 0.25 ATR, *near* ≤ 0.6. POCs (prior, composite,
HVNs) are **magnets, not edges**: they serve as targets. The print's own session's developing
value area is context only — early in a session it is just the price, and including it made
40 of 42 prints "at an edge" on the first build.

The **setup** follows from the side of the edge and the direction: a bullish print at a lower
edge is *support*, at an upper edge *breakout*; a bearish print at an upper edge is
*resistance*, at a lower edge *breakdown*; on a magnet, *balance*. The **plan** puts the
invalidation 0.5 ATR through the edge (0.25 for a breakout or breakdown, where back through
the level is the failure) and the target at the next edge or magnet the trade's way.

## The score

Judgement weights, stated beside the score and not fitted to anything: sweep 20 (bought;
+ size ≥ $2M; + ISO routing), edge 30 (at / near, halved on a magnet), technicals 15 (trend,
cross state, RSI band, %B — in the trade's direction), fundamentals 15 (panel rank, guidance
vs consensus, last report — aligned with the direction), catalyst 10 (a report inside the
contract's life; else recent guidance or dense news), cost 10 (minus IV rank ≥ 70% on the side
bought, skew against that side, spread ≥ 5%). Sold prints score zero on the sweep and are
never plays.

## Honest status

The research tested sweeps unconditionally (direction null, ±0.07σ at five sessions) and
sweeps after moving averages (no positive cell). **A sweep at a profile edge was never
tested.** The page says so on the plays panel. The event harness in `ROADMAP.md` §2.2 is the
tool that would score it; the per-print `edge` field in `out/desk/desk.json` is its input.

## Inputs, by lane

| Input | Where | Lane |
|---|---|---|
| prints | `data/badge_flow/<session>.parquet` — the vendor badge population the droplet alerter screens; `fetch_badge_flow.py` extends it | Quant Data |
| screen | `sweep_alerts.screen` with the unit's arguments: $1M, DTE ≤ 60, OI ≥ 2, ex SNDK | — |
| daily bars | adjusted, from 2024-09 — realised vol, ATR, the MA stack, the cross age | Alpaca |
| minute bars | raw, regular session, ~30 sessions per name — session, developing and composite profiles | Alpaca |
| contract now | indicative option snapshot at the last close — IV, quote, greeks | Alpaca |
| term structure, IV rank | `qd_get_term_structure` (session-dated), `qd_get_iv_rank` (252 sessions, 30-day maturity) | Quant Data |
| news | `qd_get_news_articles`, 7 days, via `research/fundamentals/sources.news` | Quant Data |
| vol model | `data/sweep_events/vol_model.parquet`; `timesfm_forecasts.parquet` beside it | `vol_model.py`, `timesfm_forecast.py` |
| VIX | `research/regime_detection/raw/vix_history.csv` from Cboe | see the trap below |
| earnings | `data/earnings_dates.parquet` | Robinhood calendar, ingested |
| guidance | `out/fundamental_ls/guidance_days_model.parquet` | Benzinga via Alpaca news |
| fundamentals | `out/fundamental_ls/baseline_signals.parquet` (within-month percentile on profitability, earnings-value and payout); `out/fundamentals/<T>_<date>.json` where pulled | `fundamental_ls`, the `/fundamentals` skill |
| lots | `data/option_exit/positions.json`, `exit_monitor_log.parquet`, `real_marks_arms.parquet` | `exit_monitor.py` |

Nothing on the page prices an order. Alpaca is the historical lane; a quote here is for
structure, and the number that reaches an order comes from a live Robinhood call made then.

## Traps

- **The developing value area is not an edge for a print in the same session.** See above;
  it is carried as `kind: dev` and drawn as context.
- **Ask the term structure for the session, with `topN=24`.** The bare `qd_get_term_structure`
  call serves a thin "latest known" snapshot off-hours — 66 rows for MU, nothing at all for 13
  of 22 names on a Sunday — and the default `topN` keeps ~15 strikes nearest the money per
  expiry, too few to reach the 25-delta wings, so the skew read fell back to same-day expiries
  (GEV showed +174 pts). `sessionDate=<asof>, topN=24` returns 20–50 strikes per expiry; the
  skew read is the expiry nearest 30 days among those with ≥ 5 sessions left, else none.
- **The Cboe URL is a 307.** `curl` without `-L` saves the redirect page over the CSV and
  the vol model then fails on a missing `DATE` column. `curl -sSL` or `fetch_data.py` are fine.
- **Do not run `vol_model.py` and `build.py` at the same time.** Both extend the SPY daily
  cache; run the model first, then the desk.
- **The model row can trail the desk.** The tape marks its tiles stale when the model date is
  behind `asof`.
- **An expired contract keeps the print's IV.** The indicative snapshot has nothing to say
  about it; the row is muted and `iv_basis` says `print`.
- **The grid width is the engine's rule on relative range** (252 sessions, 40 bins, snapped
  to 1/2/5, × the last close), because a name that re-priced inside the year otherwise
  inherits a grid from its old price (MRNA drew $0.05 bins at ~$199 on dollar range).
- **Re-pull the earnings calendar before each season, and merge it.** The store is only as
  fresh as its last MCP pull; on 2026-10-26 it was a month old and carried placeholders (META
  28 Oct against a verified report on the 21st, AAPL 29 Oct against a confirmed 2 Nov). Pull
  `get_earnings_calendar` for the next 31 days and the last 31, save the dumps, and run
  `research/sweep_events/earnings.merge(dump_dir)` — `ingest()` rebuilds the store from one
  directory and discards everything else. Unconfirmed dates are shown in words and count 0.7.
- **The candidate list is the badge population**, not ISO. That is what fires in Slack; the
  routing type is a column and `ISO only` is a chip.
- **The panel covers 14 of this week's 22 names** — foreign filers (ASML, TSM, MELI) and some
  others have no row; the fundamentals check then falls back to guidance and the last report,
  and to a neutral 0.5 when nothing is available.
