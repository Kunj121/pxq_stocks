# Strategy rules — what runs, and who watches it

Current as of 2026-12-06 (evening). Everything here trades the **Alpaca paper account** only;
nothing places real orders. The code is the source of truth: `sweep_alerts.py` (the
screen), `paper_trader.py` (entries, exits, sizing, hedge, logs), and the two systemd
units on the droplet (`sweep-alerts.service`, `sweep-paper.service`). Update this file
when a constant or a unit flag changes.

## At a glance

| Strategy | Status | Entries | Exits | A human needs to… |
|---|---|---|---|---|
| Sweep alerter → `#pxq-options-signals` | live | — | — | nothing; it posts on its own. Tags Hemil + Mukesh on ISO only |
| **AUTO** (day trade: calls 0–14 dte, puts 0–7 dte) | live | **automated** | **automated** | **leave it alone.** A hand exit on an AUTO lot is a mistake to flag |
| **ISO** (swing, 0–60 dte) | live | **automated** | bot ladder runs, but **exits are manual** while the ISO exit is unsettled | **monitor every ISO lot** and exit by hand (Exit button, or Alpaca) |
| SPY hedge on the ISO book | live (`--hedge`) | automated at 15:52 | automated | glance at the 15:52 exposure post |
| 0.2σ / 2x-Kelly shadow on 0–1 dte AUTO calls | logging only | — | — | review `paper_trader.py shadow` weekly; nothing trades on it |
| Tape and execution logs | logging only | — | — | review `tape` / `exec` occasionally |
| Premium Desk | live page, no orders | human | human | it is decision support for hand trades |
| Momentum ORB | **paused** 2026-09-22 | — | — | nothing |
| News watch | **paused** 2026-12-05 | — | — | nothing |

## 1. The screen (sweep alerter)

`sweep-alerts.service`, polling Quant Data every 15 s. An alert posts, and a row lands in
`data/sweep_alerts/alerts_<session>.parquet`, only if the print passes all of:

- premium ≥ **$1M**
- side **ASK or ABOVE_ASK** (buy-side only); direction reads off the right (call = bull, put = bear)
- trade type AUTO, ISO, AUCT, M2S_AUTO or AUCT_ISO, and carries the vendor's golden **badge**
- |delta| **0.3–0.7**
- days to expiry: **0–14** for everything except ISO; **ISO 0–60**
- open interest ≥ 2
- not SNDK

The ledger *is* the channel: the paper trader buys exactly the printed contract (same
ticker, strike, expiry, right) for every row, so the book cannot drift from what Slack showed.

## 2. Entry gates (both routes)

In order; the first that fails is logged as the skip reason.

1. side ASK/ABOVE_ASK; no multi-leg `MULTI_*_COB`
2. seen within **20 min** of the print (a restart never buys the backlog)
3. time: AUTO not after **15:30**, ISO not after **15:55**
4. at most **20** open lots, **10** new a day, one lot per contract
5. tradable on Alpaca, with an ask
6. **price gap** = mid / sweep's fill − 1: full stake up to +1 %, shrinking to nothing at +3 %;
   beyond +3 % the print is **parked** and re-checked every poll (dropped after 20 min).
   A mid *below* the print is always a full stake
7. AUTO only, **spread** > 4 % of mid: parked until it narrows (dropped after 20 min)
8. AUTO **puts** more than **7 days** to expiry are skipped (AUTO calls run to 14)
9. options buying power covers the size

**Routing:** anything with "ISO" in its trade type → ISO rules; everything else → AUTO rules.
(A "big and long-dated" AUTO print — ≥ 25 bp of the name's daily $ volume and > 14 dte — would
go to ISO rules, but the 14-dte screen means no AUTO print can qualify today.)

## 3. Sizing

Full Kelly f* = p − (1 − p)/b with p = 0.36, b = 2.34 → **8.65 % of equity**.

| Route | Multiple | Stake on ~$181k |
|---|---|---|
| AUTO calls | ¼ Kelly | ~$3,900 |
| AUTO puts | ¼ Kelly | ~$3,900 |
| ISO | **2x Kelly** | ~$31,000 |

Contracts = round(stake / price), at least one; the gap scale (§2.6) multiplies the stake.

Entry orders: AUTO on a spread ≥ 2 % rests at the **mid** for 10 min, then is dropped;
under 2 % (and every ISO) crosses at the ask + 0.02, cancelled after 10 min.

## 4. AUTO exits — fully automated

Every rule tests the **live bid against the blended entry** (what a sale would fetch).

- **σ1h**, fixed at the fill: spot × IV × √(60 / (252 × 390)) × |delta| / entry
  (snapshot greeks, else the print's, else a flat 3 % target)
- **Target:** sell the whole lot when the bid gain ≥ **0.2 × σ1h**; on **calls under 2 dte (0–1 dte), 0.3 × σ1h**
  (since 2026-12-06, still ¼ Kelly; the band below stays on the 0.2σ unit)
- **Band** (after the first hour): sell if the bid gain ≤ −0.2 × σ1h × √(hours left to 15:50).
  Inside the band it waits
- **Close:** anything open at **15:50** is sold. AUTO is never held overnight
- **> 7 dte:** same rules on a 3-hour unit — no band for 3 h, target and band × √3
- Sells: limit at bid − 0.02, replaced by a market order after 3 min unfilled

## 5. ISO exits — monitored by hand

The bot's ladder is running, but it is a **placeholder**: the ISO exit strategy is open and
ISO lots are exited by hand when the user judges it. At 2x Kelly one ISO lot is ~17 % of the
account, so watch them.

What the bot will do on its own if nobody intervenes:

- **Trim 1:** bid gain ≥ +20 % → sell half
- **Trim 2:** ≥ +40 % → sell half of what is left
- **Giveback:** once trimmed, gain back under +10 % → sell the rest
- **Add:** at 15:45, if down 40 % or worse → buy the original size again (once a session, max 3)
- **Expiry day:** anything left is sold at **15:30**

Hand exits are booked from the account's fills at the next poll, so selling in Alpaca or with
the **Exit position** button in Slack both keep the books right. The button posts the P&L at
the press and records who pressed it.

## 6. SPY hedge — automated

At **15:52** the trader sums the open ISO book's exposure (beta × delta × 100 × contracts ×
spot; 120-session betas from `data/spy_betas.parquet`, flagged if > 45 days old) and posts it.
With `--hedge` on (it is), it holds −net/SPY shares, rebalanced once a session by market
order, only when |net| > $10k and the change is ≥ 5 shares; flattened when the ISO book is
empty. AUTO lots are flat by then and not in it.

## 7. Logs that do not trade

- **Shadow on 0–1 dte AUTO calls:** records where the old 0.2σ target would have sold (same
  band, same 15:50 close) beside the traded 0.3σ, and prices both at **2x Kelly**.
  `paper_trader.py shadow`. The 0.3σ switch rests on 34 in-sample trades; the plan is ¼ Kelly
  until ~30 live trades, 1x if 0.3σ still beats 0.2σ by 2+ pts a lot with MU under half,
  2x only if that holds. (No lot was ever traded under the first, reversed version.)
- **Tape at the print:** the underlying's day move at the print, with/against the option. `tape`
- **Execution:** every fill vs the touch at submit and at fill, plus a quote tape. `exec`

## 8. Daily monitoring checklist

- **ISO lots:** watch them; exit by hand when you decide (this is the one manual job)
- **AUTO lots:** do not touch. If one was exited by hand, note why
- **15:52 post:** exposure and hedge went through
- **Parked / skipped prints:** a run of "buying power" skips means the ISO book or hedge is
  starving AUTO (happened 2026-11-20)
- **Service health:** `sweep-watchdog.timer` checks hourly and posts to this channel if the
  disk runs low (< 3 GB) or `sweep-alerts` / `sweep-paper` stops or crash-loops; silent while
  healthy. By hand: `systemctl is-active sweep-alerts sweep-paper` on the droplet
- **Weekly:** `paper_trader.py shadow` and `tape`

## 10. Deploying a change (from a phone too)

GitHub → Actions → **Deploy to droplet** → Run workflow: pick the branch, the part (`trader`, `alerter`,
`watchdog`) and `deploy`, `rollback` or `status`. It deploys that branch's latest commit: the droplet runs the
part's tests on it first (a failure changes nothing), backs up the live files, swaps them in and restarts; if
the service does not come back up it restores the backup on its own. The key it uses can run nothing on the
droplet but that script (research/deploy/droplet_deploy.sh). Unit files and `.env` are still by hand.
Emergency shell from a phone: DigitalOcean → the droplet → Access → Launch Droplet Console.

## 9. Changelog of the rules

| Date | Change |
|---|---|
| 2026-11-17 | ISO size to 2x Kelly; one-sided gap scale |
| 2026-11-18 | AUTO target 0.2σ (was 0.25σ, before that a flat +3 %); clock-scaled band |
| 2026-11-23 | AUTO to ¼ Kelly; mid-limit entries on 2–4 % spreads |
| 2026-11-25 | AUTO > 7 dte on a 3-hour unit |
| 2026-11-30 | wide spreads park instead of skip |
| 2026-12-01 | Exit / P&L buttons; tape logged on every lot |
| 2026-12-02 | hand exits booked from the account's fills |
| 2026-12-05 | screen to 0–14 dte, ISO 0–60; Mukesh tagged on ISO; AUTO calls back to ¼ Kelly |
| 2026-12-06 | 0.3σ and 2x-Kelly shadow on 0–1 dte AUTO calls (log only) |
| 2026-12-06 (later) | 0–1 dte AUTO calls trade the 0.3σ target at ¼ Kelly; 0.2σ moves to the shadow |
| 2026-12-06 (later) | AUTO puts only 0–7 dte; 8–14 dte puts lost under every exit replayed |
