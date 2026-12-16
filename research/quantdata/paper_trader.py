"""Paper-trade the #pxq-options-signals alerts on the Alpaca PAPER account.

    python research/quantdata/paper_trader.py              # watch and trade
    python research/quantdata/paper_trader.py --dry-run    # decide, place nothing
    python research/quantdata/paper_trader.py --once       # one pass, then exit
    python research/quantdata/paper_trader.py report       # P&L from the account
    python research/quantdata/paper_trader.py exec         # every fill against the touch
    python research/quantdata/paper_trader.py tape         # each lot's tape at the print, with/against
    python research/quantdata/paper_trader.py depth        # each entry's size vs the ask size, and the mid after the fill
    python research/quantdata/paper_trader.py shadow       # 0-1 dte calls: the traded 0.3σ exit beside the logged 0.2σ one
    python research/quantdata/paper_trader.py runner       # target hits: trend score and a kept-quarter runner (logged only)
    python research/quantdata/paper_trader.py extremes     # every lot's low/high bid and a stop replay (--post: to Slack)

What it trades
--------------
The alerter (`sweep_alerts.py`) writes every print it posts to Slack into
`data/sweep_alerts/alerts_<session>.parquet`. That ledger *is* the channel: a
row exists if and only if an alert went out. This process tails that file and,
for each new row, buys the **same contract the sweep printed on** — same
ticker, strike, expiry and right — on the paper account, as soon as the row
appears. Following the print exactly, rather than re-screening the feed, means
the paper book can never drift from what the channel showed.

Entry gates, in order; the first that fails is logged as the skip reason:

    side        ASK or ABOVE_ASK only — the standing buy-side rule.
    routing     no MULTI_*_COB: one leg of a spread is not a position.
    freshness   at most STALE_SECONDS old when first seen, so a restart or a
                cold start never buys the morning's backlog.
    time        AUTO not after AUTO_LAST_ENTRY (it must close today); ISO not
                after ISO_LAST_ENTRY.
    put dte     AUTO puts only up to AUTO_PUT_DTE_MAX (7) days to expiry; AUTO calls
                run to the alerter's 14 (2026-12-06).
    capacity    MAX_OPEN_LOTS open lots, MAX_NEW_PER_SESSION a day, one lot
                per contract symbol.
    contract    exists on Alpaca and is tradable, with an ask.
    spread      AUTO only: (ask - bid) / mid at most SPREAD_MAX. Over 4 % the
                2026 replay lost 2-5 % a lot because the bid has to climb the
                spread before the target counts (EXECUTION_BACKTEST.md,
                2026-11-23). Since 2026-11-30 a wide spread PARKS the print the
                way a wide gap does: re-checked every poll, entered once it
                narrows, dropped after STALE_SECONDS. The first-sight skip fired
                on re-quote noise, not on structurally wide names: ANT 99P 12-04
                was 6.6 % wide 8 s after the print and 2.7 % fifteen minutes
                later; MSFT 495P on 11-25 was skipped at 10.1 % and closed +28 %.
    cash        options buying power covers the size.

AUTO lots are sized at AUTO_KELLY_FRAC (a quarter of full Kelly, ~$3,800 on
$178k) since 2026-11-23: the sleeve lost 3.35 % a lot live and 1.7 % a lot in
the year's replay, so it runs small until its exit rule pays ("do half kelly
or a quarter"). AUTO calls get AUTO_CALL_KELLY_FRAC (half Kelly 2026-12-04, back to a quarter
2026-12-05), so both sides run at a quarter; `--auto-kelly` / `--auto-call-kelly` change them; ISO keeps KELLY_FRAC. The stake is
priced off the limit it will rest at, and the gap scale still applies. The
entry order depends on the spread at entry: at or
above MID_LIMIT_MIN (2 %) it rests at the mid for ENTRY_TIMEOUT and is dropped
unfilled (two thirds of fills in the replay, half the spread back each time);
under it the mid limit only fills on dips, so it crosses at the ask plus
ENTRY_SLIP as before. ISO lots are untouched: Kelly-sized, crossing.

ISO size is **Kelly, scaled by how close the market still is to the sweep's own
fill**: contracts = round(scale x KELLY_FRAC x f* x equity / cost), at least
one, where f* = p - (1 - p) / b and `scale` comes from the price gap below. The defaults are measured on the
buy-side population of `data/dashboard_trades.parquet` held to expiry
(n = 299): p = 0.36, winners 2.34x losers, f* = 0.088. Full Kelly on a $93k
account is ~$8,100 a signal; the stake at a tight gap is KELLY_FRAC times
that — 2.0, ~$16,000, since 2026-11-17 ("i want to increase size"). Above
1.0 is betting more than the measured edge says; the user chose it knowing
that. `--kelly-p`, `--kelly-b`, `--kelly-frac` change it.

The price gap: measure, scale, wait
------------------------------------
Every ledger row carries the price the sweep actually paid (`optionPrice`).
When a row is first seen the live quote is fetched and the gap is

    gap = mid / print price - 1

At or below the print, and up to GAP_FULL above it, the stake is the full
KELLY_FRAC stake; from there it shrinks linearly to nothing at GAP_WAIT
above (never below one contract); beyond GAP_WAIT above the signal is
**parked**, not bought, and re-checked every poll until the mid comes back
inside the band or STALE_SECONDS pass, when it is dropped. One-sided: a mid
below the print is the same trade cheaper (the symmetric first version
parked NVDA at -3.9 % on 2026-11-17 and it paid +3.7 % two minutes later). Each lot records the gap when first seen, the gap at entry, how long
it waited, the fill against the print (`fill_gap`) and the scale used, so
`gaps` can show whether tight entries actually do better once there are
outcomes to compare. The defaults (1 % / 3 %) come from one session of six
prints, where the only entry over 3 % (MU, +5.8 %) was also the worst; they
are flags, not findings.

Two rule sets, keyed on the print's routing type
-------------------------------------------------
`ISO` (anything containing "ISO": it swept venues) is a swing; everything else
(`AUTO`, `M2S_AUTO`, `AUCT`) is a day trade — **unless the print is big and
long-dated**, in which case it is held under the swing rules too ("if its
this large w long dte then we hold", 2026-11-17). Big means the sweep's
premium is at least BIG_BP basis points of the underlying's 20-session
average daily dollar volume (Alpaca daily bars, shares x VWAP); long-dated
means more than BIG_DTE days to expiry. TTWO on 2026-11-17 was 71 bp but 3
dte; BIDU was 69 bp and 59 dte and would have qualified; nothing else in the
first two days was over 7 bp. The ratio is recorded on every lot as
`prem_bp` whether or not it triggers. The gain every rule tests is the
**live bid against the account's blended entry** (`Trader.gain`): the price a
sale would fetch, so adds blend in automatically and a stale last-trade mark
cannot hide a move.

ISO
    trim   at +20 % sell half; at +40 % sell half of what is left; hold the
           rest to expiry (sold at EXPIRY_EXIT_TIME on expiry day).
    give   once trimmed, if the gain falls back under +10 %, sell the rest.
    earn   sell the whole lot at EARNINGS_EXIT_TIME (15:45) on the last session before an
           earnings report that falls on or before expiry: the day before a before-open
           report, the day of an after-close one; an unknown hour counts as before the open.
           A new ISO print whose exit would be today is skipped; a big AUTO print in that
           spot trades as the AUTO day trade instead (2026-12-14). Calendar: see
           `earnings_calendar.py`.
    add    at ADD_TIME each session, if the position is down ADD_DRAWDOWN or
           worse, buy the original size again — once a session, at most
           MAX_ADDS times.

AUTO
    target sell the whole lot at TARGET_Z x sigma_1h, the option's own expected
           one-hour move as a fraction of its price:
               sigma_1h = spot x IV x sqrt(60 / (252 x 390)) x |delta| / entry
           Trading minutes, not calendar: an intraday horizon accrues vol in
           trading hours. IV and delta come from the Alpaca snapshot at the
           fill, else the ledger's print values, else the target falls back
           to the fixed AUTO_TARGET. Fixed once at the fill and stored on the
           lot (`target_pct`, `sigma_1h`, `target_basis`). Replaces the flat
           +3 % on 2026-11-18: that number was 0.06 sigma on a 135 %-IV put
           and 0.41 sigma on a 45 %-IV call, a different trade every time.
    window after AUTO_WINDOW from the entry fill, sell once the lot is down
           more than the band
               band = TARGET_Z x sigma_1h x sqrt(hours left until AUTO_EOD)
           — the same z as the target, widened by the clock: sigma grows with
           the square root of time, so a wait that can last five hours gets a
           band about 2.2x the one-hour unit at 10:45 and funnels to nothing
           at the close. Near the entry it waits: for the target, for
           AUTO_EOD, or for a break below the band ("if we are near our entry
           price we wait", then "do the first one" — the clock-scaled band
           rather than a second fitted constant — 2026-11-18).
    close  anything still open at AUTO_EOD is sold, whatever the gain.
    week   an AUTO lot with more than LONG_DTE days to expiry keeps the sigma
           rules but on a LONG_WINDOW_H-hour unit instead of one hour: the
           window before the band can fire is LONG_WINDOW_H hours, and the unit
           is the option's expected move over that window,
               unit = TARGET_Z x sigma_1h x sqrt(LONG_WINDOW_H)
           so target and band are both sqrt(LONG_WINDOW_H) wider (1.7x at 3 h).
           One knob, and the loosening follows from it. 2026-11-25: "if the dte is
           greater than a week, we hold the position for longer than an hour
           despite the sigma move", then "i want the sigma rule to exit but
           loosen it" (hold-to-close was built first and replaced). The case that
           day: DELL 275C 12/18, sold on the 1 h band at -19 % at 10:48, +25 % at
           the close. The lot records `window_h`; the entry says so in the channel.
    0-1dte calls under SHORT_CALL_DTE days to expiry take profit at SHORT_CALL_Z (0.3σ) instead,
           the band staying on the 0.2σ unit (`band_pct`) — 2026-12-06, "do step 1,
           0.3σ at 1/4 kelly", from a 34-trade in-sample replay (+3.3 pts a lot).
           Size unchanged. The old 0.2σ exit and a 2x-Kelly sizing are logged
           beside it on every such lot (`shadow`, see `_shadow`).
    (Earlier versions: a +5 %/+10 % half-and-half ladder over two hours, and
    before that a momentum test; the user cut both down on 2026-11-16.)
    runner logged, never traded (2026-12-14): at every AUTO target hit the day's trend score
           (`trend_score`) is recorded and RUNNER_FRAC of the lot is imagined kept, trailed
           out at RUNNER_TRAIL of its peak gain or at AUTO_EOD (`runner`, `track_runners`).
           Each lot also logs its IV against RV20 and the target min(IV, RV_CAP x RV20)
           would have set (`iv_rv`, `event_iv`, `target_rv_pct`).
    (The intraday momentum test is kept in `momentum_agrees` but not called:
    the user set it aside on 2026-11-13.)

Exposure and the SPY hedge
--------------------------
At HEDGE_TIME each session the trader values the open ISO book's market
exposure: beta x delta x 100 x contracts x spot per lot, summed. Beta is the
cached 120-session OLS in `data/spy_betas.parquet` (`spy_betas.py`; a table
older than BETA_STALE_DAYS is flagged), delta is the live signed greek from
the option snapshot, spot the underlying's last trade. The net, the gross and
anything unhedgeable (no beta) are logged and posted every session. AUTO lots
are not in it: they are flat by then.

With `--hedge`, the net is neutralised with SPY shares: target = -net / SPY,
rebalanced once a session at the close with market orders, only when the
change is at least HEDGE_MIN_SHARES, carried only while |net| exceeds
HEDGE_FLOOR, flattened when the ISO book is empty. Orders carry
`pxqhedge-<session>-<n>` client ids and `report` shows the hedge leg on its
own line. Judge it on the dispersion of outcomes, never on its own P&L
(ACCOUNT_SIZING.md section 6).

Exits are day limits at the indicative bid less EXIT_SLIP, replaced by a
market order after EXIT_FALLBACK unfilled. Entries and adds are day limits at
the ask plus ENTRY_SLIP, cancelled after ENTRY_TIMEOUT. The paper fill engine
prices off the real book; the indicative feed only shapes the limit.

Execution log
-------------
Every fill is measured against the touch ("analyze the best ask we can buy
and the best bid we can sell it", 2026-11-30). An order keeps the bid, ask
and mid it saw at submit; at the fill the quote is fetched again and the lot
records, per fill (`exec`, also an `exec` event in the journal):

    vs_touch        buy: fill / ask-at-submit - 1; sell: fill / bid-at-submit - 1
    vs_mid          fill / mid-at-submit - 1 (the half-spread paid)
    vs_touch_fill   the same against the touch at the fill
    secs            submit to fill, from Alpaca's filled_at

and the channel line says so: "vs ask 3.84 at submit: +1.6%, filled in 36 s".
Alongside runs a quote tape: every poll that quotes a lot (first sight, each
wait check, each pending check, each pass over an open lot, each fill) appends
bid/ask to `tape_<session>.jsonl` beside the state, and the lot keeps
`best_ask` (the lowest ask from first sight to the entry fill) and `best_bid`
(the highest bid in the hold): the best this trader could have done with
perfect timing, the ceiling for any timing rule. `exec` tables it all from a
state.json. Caveat: paper fills are synthetic (Alpaca fills a marketable
order at its quote), so this measures placement against the quote, not
impact, and it overstates what a resting order would get live. AMZN 257.5C
on 2026-11-30: 10 lots, $60 over the ask at submit on the buy and $20 under
the bid on the sell, $80 of a $300 gain, almost none of it the 0.5 % spread;
the quote moved in the 36 s between submit and fill.

Tape at the print
-----------------
Every lot records the underlying's move on the day at the print ("log the tape
on each lot", 2026-12-01): `tape` = print spot / prior close - 1, with the
vendor's stockPrice as the spot (the latest trade when the print carries
none) and the last SIP daily close before the session as the base;
`tape_signed` flips the sign for a put, so a positive number is a call into
an up day or a put into a down day, "with the tape". Logged at first sight
(a `tape` event), carried on the channel's bought line ("tape: NVDA +2.3% on
the day, with the call") and tabled by `tape`. Lots from before this date are
backfilled once at start-up from the same daily bars.

It is a log, not a gate. On the 1,004-trade 2026 replay the with/against gap
was +2.4 % a lot (against >1 %: -2.2 %, with >1 %: -0.2 %), the sign held in
both halves, and the clustered t was 1.6: suggestive, short of the bar, and
the best cell only break-even under the current exits. Momentum (daily and
intraday) and Bollinger bands added nothing once an in-progress 15-minute
bar's look-ahead was removed. The live log is where the cut gets the n it
needs; `tape` prints the three buckets beside the replay's numbers. The
`momentum_agrees` helper stays uncalled.

Exit and P&L buttons in the channel
-----------------------------------
Every bought line carries two buttons (2026-12-01: "i want to create exit
position button on slack, when we hit exit it tells us our current pnl",
so that someone invited to the channel can monitor the positions):

    Exit position   Slack asks to confirm, then the whole lot is sold the way
                    the rules sell (a limit at the bid less EXIT_SLIP, market
                    after EXIT_FALLBACK unfilled) and the channel gets the P&L
                    at the moment of the press — contracts held, the blended
                    entry, the bid, the open P&L — followed by the usual sold
                    line with the realised P&L once it fills. The buttons come
                    off the message. A press on a lot whose entry is still
                    resting cancels the entry and sells whatever filled at the
                    next poll; on a parked print it drops the print; on a lot
                    already selling or closed it says so. Outside market hours
                    nothing is sent and the mark is posted instead.
    P&L             the same mark without selling, plus the book: open lots,
                    their open P&L at the bid, the day's realised.

Clicks arrive over Socket Mode (execution/slack_actions.py; SLACK_APP_TOKEN
beside the bot token in the alerter's .env) on a thread that only queues
them; the main loop executes them at its next poll, so a press is acted on
within the poll interval. Without the token the lines post as plain text,
with no buttons, so a button never sits in the channel with nothing listening.
SLACK_EXIT_USERS (comma-separated Slack user ids or handles) limits who may
exit; unset, anyone in the channel can, and every press is logged with the
presser's handle (`click` events; `exit button (@name)` is the sell's reason
and shows in `tape` as "button"). Lots open before the buttons existed get a
board line with buttons once, at the first start after the deploy
(`post_board`); `book` tables the open lots and `book --post` re-posts the
board by hand. A button exit records who pressed it.

Threads (2026-12-15). The alerter writes each alert's Slack message as
`slack_channel`/`slack_ts` in the ledger; the lot keeps it as `thread`, and
every line about that alert replies under it: skips, waits and drops, the
📏/📅 notes, broker errors, bought (with its buttons), sells and button
answers. The close summary, calendar warnings, hedge lines and the board stay
top-level. No ts (webhook-only, a pre-change row, a cold-start backlog) or a
reply Slack refuses: the line posts top-level as before. An exit made any other
way — in the Alpaca UI, or by any order without our client id — is booked
from the account's own fills at the next poll (`hand_exit`; the fill's leg is
`hand`, its reason "sold by hand"), and so is a fill of ours the state lost
(`fill_recovered`). At start-up every open lot with no position and every lot
written off at expiry with no sell fill is reconciled the same way
(`rebooked`). A hand sell closes what the signal bought, oldest first and no
more than that; a hand buy is the account's own trade and is left alone.

Bookkeeping cap and shadow exits (2026-12-16)
---------------------------------------------
A lot manages and sells at most what its own fills bought less sold, whatever the
account holds (`_owned`): on 2026-12-07 MU 662.5C bought 1, took the account's 2 and
sold them, booking +4,010 for a +205 trade. Contracts beyond the lot's fills are left
alone and the channel hears once (`position_extra`); a sell that fills more than the
lot held books only the lot's share (`oversold`); `_reconcile` reads only the lot's
own `pxqsig-<id>-` orders, never another lot's on the same contract.

Three loss rules are logged on every AUTO lot, never traded ("i dont know if i trust
the hard stop", then "yes this shadow stop is a good idea"): a stop at SHADOW_STOP_X
times the lot's target, confirmed over two polls with a sane spread (🔸 in the thread);
a time exit halfway through the window (⏱); and a SHADOW_CAP cost cap on the entry
(on the bought line). The close summary nets each against the real P&L
("shadow exits: ..."). At the first start after the deploy the trader posts every
lot's lowest and highest bid with a replay of seven stops (`extremes`, once).

Paper only, by construction
---------------------------
The trading host is `paper-api.alpaca.markets`, hardcoded. Keys that do not
look like paper keys (prefix `PK`) are refused at start-up.

State
-----
`data/paper_trades/state.json` holds the seen set and every lot; written
atomically after each pass and replayed on start. `events.jsonl` is the audit
trail. `report` needs neither: it rebuilds the book from the account's own
orders, whose client ids are `pxqsig-<signal>-<leg>`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT)]

from execution.slack import _resolve as env_value  # noqa: E402
from execution.slack_actions import Click, actions, button, context, section  # noqa: E402

ET = ZoneInfo("America/New_York")

PAPER_BASE = "https://paper-api.alpaca.markets"
DATA_BASE = "https://data.alpaca.markets"

ALERT_DIR = ROOT / "data" / "sweep_alerts"
STATE_DIR = ROOT / "data" / "paper_trades"
STATE_FILE = STATE_DIR / "state.json"
EVENTS_FILE = STATE_DIR / "events.jsonl"

# -- sizing ------------------------------------------------------------------
KELLY_P = 0.36        # share of buy-side trades that finished positive
KELLY_B = 2.34        # mean winner / mean loser
KELLY_FRAC = 2.0      # twice Kelly at a tight gap ("i want to increase size", 2026-11-17); the gap scale shrinks it
AUTO_CALL_KELLY_FRAC = 0.25  # AUTO calls back to a quarter ("size calls back to 1/4 not 1/2 kelly", 2026-12-05; was 0.5 from 2026-12-04)
AUTO_KELLY_FRAC = 0.25  # AUTO puts; AUTO lots at a quarter of full Kelly ("do half kelly or a quarter", 2026-11-23): the sleeve lost as run, so it runs small until its exit pays
SPREAD_MAX = 0.04     # an AUTO print whose spread is over this fraction of the mid is parked and re-checked every poll until it narrows (2026-11-30; a first-sight skip 11-23..11-30, EXECUTION_BACKTEST.md)
MID_LIMIT_MIN = 0.02  # an AUTO entry on a spread at or above this rests at the mid for ENTRY_TIMEOUT; below it, cross the ask
GAP_FULL = 0.01       # |mid / print - 1| up to here: full stake
GAP_WAIT = 0.03       # beyond here: park the signal and wait for the mid to come back
MAX_OPEN_LOTS = 20
MAX_NEW_PER_SESSION = 10

# -- gates -------------------------------------------------------------------
STALE_SECONDS = 20 * 60
AUTO_LAST_ENTRY = "15:30"
ISO_LAST_ENTRY = "15:55"

# -- ISO rules ---------------------------------------------------------------
ISO_TRIM_1 = 0.20
ISO_TRIM_2 = 0.40
ISO_GIVEBACK = 0.10
ADD_DRAWDOWN = -0.40
ADD_TIME = "15:45"
MAX_ADDS = 3
EXPIRY_EXIT_TIME = "15:30"

# -- AUTO rules --------------------------------------------------------------
BIG_BP = 25.0                 # premium / 20-day avg daily $ volume, in bp: "this large"
BIG_DTE = 14                  # and more than two weeks to expiry: hold under the ISO rules
AUTO_PUT_DTE_MAX = 7          # AUTO puts further out are skipped ("keep auto puts 0-7 days, u can drop anything further for puts",
                              # 2026-12-06): 8-14 dte puts lost under every exit replayed (-1.8 to -2.5 %/lot, t -2.4 as run)
LONG_DTE = 7                  # an AUTO lot further out than this runs the sigma rules on a longer unit (2026-11-25)
LONG_WINDOW_H = 3.0           # that unit, in hours: window before the band, and target/band x sqrt(hours)
AUTO_TARGET = 0.03            # fallback only, when no sigma can be computed
TARGET_Z = 0.2                # target = TARGET_Z x sigma_1h ("make it 0.2 sigma", 2026-11-18; was 0.25)
AUTO_STOP = 0.03              # fallback band (x sqrt hours left) when no sigma
MINUTES_PER_YEAR = 252 * 390
AUTO_WINDOW = timedelta(hours=1)
AUTO_EOD = "15:50"
RUNUP_FLAG = 0.005            # logged as `flag` when the stock rose more than this in the 30 min into the print (log only)
SHORT_CALL_Z = 0.3            # AUTO calls under SHORT_CALL_DTE take profit at 0.3σ, band still on the 0.2σ unit
                              # ("do step 1, 0.3σ at 1/4 kelly", 2026-12-06; 34-trade replay +3.3 pts a lot, in sample)
SHORT_CALL_DTE = 2.0          # 0-1 dte
SHADOW_Z = TARGET_Z           # logged, not traded, on those lots: where the old 0.2σ target would have sold
SHADOW_KELLY = 2.0            # and the dollars at 2x full Kelly, both exits ("shadow log 2x kelly as well", 2026-12-06)
MOMENTUM_LONG_MIN = 15
MOMENTUM_SHORT_MIN = 5
MOMENTUM_MIN_BARS = 8
# Runner shadow (2026-12-14, "sure"): logged, never traded. When an AUTO lot hits its target,
# a quarter is imagined kept and trailed; the day's trend score is recorded beside it so
# `runner` can say whether trend days pay for holding. Thresholds are the ones tested on
# 9/15-12/10 5-minute bars (905 checkpoints): ER over the last hour, VWAP side and slope,
# SPY since the open, day range vs ATR20 with price near the edge.
RUNNER_FRAC = 0.25            # the share imagined kept past the target
RUNNER_TRAIL = 0.5            # the runner sells when its gain falls to this fraction of its peak
RUNNER_AFTER = "11:00"        # the 10:30 checkpoint failed in the test: earlier hits never qualify
RUNNER_SKIP = ("TSLA",)       # no effect in the test
TREND_ER = 0.4
TREND_SPY = 0.002
TREND_ATR = 0.6
TREND_EXT = 0.2
TREND_VWAP_LAG = 30           # minutes: VWAP slope is now against this long ago
# IV against realised vol (logged, never traded): an IV carrying an event premium (earnings
# before expiry) overstates the intraday move the sigma target assumes. The droplet has no
# earnings feed, so the tag is IV / RV20 and the would-be target uses min(IV, RV_CAP x RV20).
RV_CAP = 1.2
# Earnings exit (2026-12-14: "sell before earnings come out ... morning earnings sell day
# before, afternoon earnings sell before the close"). Swings (ISO and big holds) leave at
# EARNINGS_EXIT_TIME on the last session before a report that falls on or before expiry:
# the session before a before-open (or unknown-hour) report, the report day for an after-
# close one. The calendar is earnings_calendar.json, refreshed weekly from Robinhood and
# committed; the trader downloads it from GitHub and keeps a copy beside its state.
EARNINGS_URL = ("https://raw.githubusercontent.com/Kunj121/pxq_stocks/research/paper-replications/"
                "research/quantdata/earnings_calendar.json")
EARNINGS_EXIT_TIME = "15:45"
EARNINGS_REFRESH_H = 6        # re-download at most this often
EARNINGS_STALE_DAYS = 10      # older than this: post a warning (once a session) and keep going
EVENT_IV_RV = 1.5             # IV at least this multiple of RV20 is tagged `event_iv`
# Shadow exits (2026-12-16, "yes this shadow stop is a good idea"): logged, never traded. Each
# AUTO lot records where three loss rules would have acted, so they can be judged on live
# lots before any of them sells anything (see `_shadow_exits`, `shadow_exits_line`):
#   stop       the bid at or below -SHADOW_STOP_X x the lot's own target, on SHADOW_STOP_CHECKS
#              polls in a row spanning at least SHADOW_STOP_HOLD_S, with the spread inside
#              SPREAD_MAX: a one-tick hole in the bid does not count. 2x target, not 1.5x: on
#              the December lots with real bars both MU 12-18 puts fell -14 % inside their
#              first hour and then paid the target; 1.5x (-12 %) would have sold both.
#   time exit  the bid halfway through the lot's window (30 min of 1 h, 90 of 3 h)
#   cost cap   the contracts SHADOW_CAP dollars would have bought at the entry fill
SHADOW_STOP_X = 2.0
SHADOW_STOP_CHECKS = 2
SHADOW_STOP_HOLD_S = 30
SHADOW_TIME_FRAC = 0.5
SHADOW_CAP = 4000.0
SHADOW_STOP_SLIP = 0.01       # replay only: a stop is booked this much under its level
REPLAY_STOPS = (("1.5x target", 1.5, None), ("2x target", 2.0, None), ("2.5x target", 2.5, None),
                ("-8%", None, 0.08), ("-10%", None, 0.10), ("-12%", None, 0.12), ("-15%", None, 0.15))

# -- exposure and hedge ------------------------------------------------------
BETAS_FILE = ROOT / "data" / "spy_betas.parquet"
BETA_STALE_DAYS = 45
HEDGE_TIME = "15:52"
HEDGE_FLOOR = 10_000.0
HEDGE_MIN_SHARES = 5
HEDGE_PREFIX = "pxqhedge"
HEDGE_SYMBOL = "SPY"

# -- execution ---------------------------------------------------------------
ENTRY_SLIP = 0.02
EXIT_SLIP = 0.02
ENTRY_TIMEOUT = 10 * 60
BOOK_EVERY = 1.0              # seconds between top-of-book samples while an entry is being recorded
BOOK_AFTER = 120              # keep recording this long after the entry fills ("record the order book of entries ... 2 min", 2026-12-06)
EXIT_FALLBACK = 3 * 60
RECONCILE_EVERY = 60          # seconds between reads of the account's fills for a lot with no position

BUY_SIDES = ("ASK", "ABOVE_ASK")
CLIENT_PREFIX = "pxqsig"

# -- Slack buttons -----------------------------------------------------------
EXIT_ACTION = "exit"          # action_id of the Exit button; the button's value is the lot id
PNL_ACTION = "pnl"

LEDGER_COLUMNS = ["id", "ts", "ticker", "contractType", "strikePrice",
                  "expirationDate", "dte", "direction", "tradeSideCode",
                  "tradeType", "premium", "optionPrice", "stockPrice", "size",
                  "slack_channel", "slack_ts"]


def thread_of(x: dict | None) -> dict | None:
    """Where replies about an alert go: {"channel", "ts"} of the alert's own Slack
    message, or None to post top-level.

    `x` is a ledger row (the alerter writes `slack_channel`/`slack_ts` since
    2026-12-15), a lot (which keeps the row's thread as `thread`), or a thread dict.
    A ts must be a non-empty string: Slack ts values are ids, and one that went
    through a float has lost the digits that make it point at a message.
    """
    if not isinstance(x, dict):
        return None
    if "slack_ts" in x:                         # a ledger row
        ts, channel = x.get("slack_ts"), x.get("slack_channel")
    elif "thread" in x:                         # a lot
        return thread_of(x["thread"])
    elif "signal_ts" in x or "symbol" in x:     # a lot from before threading
        return None
    else:                                       # a thread dict
        ts, channel = x.get("ts"), x.get("channel")
    if not isinstance(ts, str) or not ts.strip():
        return None
    return {"channel": channel if isinstance(channel, str) and channel.strip() else None,
            "ts": ts.strip()}


class TraderError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------

def occ_symbol(ticker: str, expiration: str, right: str, strike: float) -> str:
    """OCC symbol: root, YYMMDD, C/P, strike x1000 zero-padded to 8."""
    exp = datetime.strptime(expiration[:10], "%Y-%m-%d").strftime("%y%m%d")
    return f"{ticker.upper()}{exp}{right[0].upper()}{int(round(strike * 1000)):08d}"


def third_friday(year: int, month: int) -> datetime:
    d = datetime(year, month, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def spy_iv_symbols(spot: float, now: datetime, min_days: int = 21) -> list[str]:
    """The ATM SPY call and put on the first monthly expiry at least `min_days` out:
    the pair whose mean implied stands in for a 30-day index vol on the droplet,
    where there is no VIX feed."""
    y, m = now.year, now.month
    while True:
        exp = third_friday(y, m)
        if (exp.date() - now.date()).days >= min_days:
            break
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    k = float(round(spot))
    e = exp.strftime("%Y-%m-%d")
    return [occ_symbol(HEDGE_SYMBOL, e, "C", k), occ_symbol(HEDGE_SYMBOL, e, "P", k)]


def vol_line(vol: dict) -> str:
    """One summary line of the market's vol, or nothing when none was measured."""
    parts = []
    if vol.get("spy_ret") is not None:
        parts.append(f"SPY {vol['spy_ret']*100:+.2f}%")
    for key, label in (("rv5", "RV5"), ("rv20", "RV20"), ("iv30", "IV30")):
        if vol.get(key) is not None:
            parts.append(f"{label} {vol[key]:.0f}%")
    return f"market: {' · '.join(parts)}\n" if parts else ""


def route_of(trade_type: str | None) -> str:
    """ISO if the print swept venues (ISO, AUCT_ISO, ...), else AUTO."""
    return "ISO" if "ISO" in str(trade_type or "").upper() else "AUTO"


def tick_size(price: float, penny: bool) -> float:
    if penny:
        return 0.01
    return 0.05 if price < 3 else 0.10


def round_to_tick(price: float, tick: float, up: bool) -> float:
    steps = price / tick
    steps = math.ceil(steps - 1e-9) if up else math.floor(steps + 1e-9)
    return round(max(steps, 1) * tick, 2)


def entry_limit(ask: float, penny: bool, slip: float = ENTRY_SLIP) -> float:
    return round_to_tick(ask * (1 + slip), tick_size(ask, penny), up=True)


def exit_limit(bid: float, penny: bool, slip: float = EXIT_SLIP) -> float:
    return round_to_tick(bid * (1 - slip), tick_size(bid, penny), up=False)


def mid_limit(bid: float, ask: float, penny: bool) -> float:
    """A buy limit at the mid, on the nearest tick, never above the ask."""
    mid = (bid + ask) / 2
    tick = tick_size(mid, penny)
    return min(round(round(mid / tick) * tick, 2), ask)


def spread_of(bid: float, ask: float) -> float | None:
    """(ask - bid) / mid; None without a bid."""
    if bid <= 0 or ask <= 0:
        return None
    return (ask - bid) / ((ask + bid) / 2)


def kelly_fraction(p: float = KELLY_P, b: float = KELLY_B) -> float:
    """f* = p - (1 - p) / b, floored at zero."""
    if b <= 0:
        return 0.0
    return max(0.0, p - (1 - p) / b)


def gap_scale(gap: float, full: float = GAP_FULL, wait: float = GAP_WAIT) -> float:
    """Stake multiplier from the mid / print - 1 gap: 1 at or below the print
    and up to `full` above it, linear to 0 at `wait` above. One-sided since
    2026-11-17 ("make the gap only wait if the mid is above the print"): a mid
    under the sweep's fill is the same trade cheaper, never a reason to wait.
    Callers never size below one contract, and park the signal instead of
    sizing when the gap is past `wait`."""
    g = gap                      # one-sided: at or below the print is a full stake
    if g <= full:
        return 1.0
    if g >= wait:
        return 0.0
    return (wait - g) / (wait - full)


def kelly_contracts(equity: float, ask: float, p: float = KELLY_P, b: float = KELLY_B,
                    frac: float = KELLY_FRAC, scale: float = 1.0) -> int:
    """Whole contracts the Kelly stake buys at the ask; never fewer than one
    when the ask is real. A zero Kelly fraction still joins with one contract:
    the user asked for the signal to be followed, and one is the smallest
    position that follows it."""
    if ask is None or ask <= 0:
        return 0
    stake = scale * frac * kelly_fraction(p, b) * equity
    # nearest whole contract, not the floor: on a $5,300 contract a $8,000 stake
    # is 1.5 contracts, and flooring it threw a third of the stake away
    return max(1, int(round(stake / (ask * 100))))


def half(qty: int) -> int:
    return max(1, math.ceil(qty / 2))


def momentum_agrees(bars: list[dict], direction: str, now: datetime,
                    long_min: int = MOMENTUM_LONG_MIN, short_min: int = MOMENTUM_SHORT_MIN,
                    min_bars: int = MOMENTUM_MIN_BARS) -> bool:
    """Both the `long_min` and `short_min` returns of the underlying point the
    way the position does. `bars` are 1-minute bars with 't' (ISO, UTC) and
    'c'. Too few bars reads as *no* momentum: the conservative branch."""
    cutoff = now - timedelta(minutes=long_min)
    recent = [b for b in bars
              if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= cutoff]
    if len(recent) < min_bars:
        return False
    recent.sort(key=lambda b: b["t"])
    last = float(recent[-1]["c"])
    first = float(recent[0]["c"])
    short_cut = now - timedelta(minutes=short_min)
    short = [b for b in recent
             if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= short_cut]
    if len(short) < 2:
        return False
    sign = 1 if direction == "BULL" else -1
    return sign * (last - first) > 0 and sign * (last - float(short[0]["c"])) > 0


def _bar_t(b: dict) -> datetime:
    return datetime.fromisoformat(str(b["t"]).replace("Z", "+00:00"))


def trend_score(bars: list[dict], spy_bars: list[dict], daily: list[dict], direction: str,
                now: datetime) -> dict | None:
    """The four-part trend-day score at `now`, in the trade's direction (BULL / BEAR).
    `bars` / `spy_bars` are today's 1-minute bars (t, o, h, l, c, v, optional vw) from the
    open; `daily` are prior daily bars (h, l, c) for ATR20, oldest first, today excluded.
    Each part is True / False / None (not measurable); `score` counts the Trues.
    Causal: only bars that began before `now` are used."""
    et = now.astimezone(ET)
    open_ = et.replace(hour=9, minute=30, second=0, microsecond=0)
    day = sorted((b for b in bars if open_ <= _bar_t(b) < now), key=lambda b: b["t"])
    if len(day) < 10:
        return None
    d = 1 if direction == "BULL" else -1
    px = float(day[-1]["c"])
    # efficiency over the last hour, on 5-minute closes (the test's grid; 1-minute ER runs lower)
    hour = [b for b in day if _bar_t(b) >= now - timedelta(minutes=60)]
    c5 = [float(b["c"]) for i, b in enumerate(hour) if (len(hour) - 1 - i) % 5 == 0]
    path = sum(abs(c5[i] - c5[i - 1]) for i in range(1, len(c5)))
    net = c5[-1] - c5[0] if c5 else 0.0
    er = abs(net) / path if path > 0 else None
    er_ok = None if er is None else (er > TREND_ER and d * net > 0)
    # VWAP: price on the trade's side and VWAP sloping that way over the last TREND_VWAP_LAG minutes
    pv = vv = 0.0
    lag = None
    cut = now - timedelta(minutes=TREND_VWAP_LAG)
    for b in day:
        v = float(b.get("v") or 0)
        tp = float(b["vw"]) if b.get("vw") else (float(b["h"]) + float(b["l"]) + float(b["c"])) / 3
        pv += tp * v
        vv += v
        if _bar_t(b) <= cut and vv > 0:
            lag = pv / vv
    vwap = pv / vv if vv > 0 else None
    vwap_ok = None if vwap is None or lag is None else (d * (px - vwap) > 0 and d * (vwap - lag) > 0)
    # SPY since the open
    sd = sorted((b for b in spy_bars if open_ <= _bar_t(b) < now), key=lambda b: b["t"])
    spy_ret = float(sd[-1]["c"]) / float(sd[0]["o"]) - 1 if sd and float(sd[0].get("o") or 0) > 0 else None
    spy_ok = None if spy_ret is None else d * spy_ret > TREND_SPY
    # range: at least TREND_ATR x ATR20 wide and price in the trade-side TREND_EXT of it
    hi = max(float(b["h"]) for b in day)
    lo = min(float(b["l"]) for b in day)
    trs = []
    for i in range(1, len(daily)):
        h, l, pc = float(daily[i]["h"]), float(daily[i]["l"]), float(daily[i - 1]["c"])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atr = sum(trs[-20:]) / len(trs[-20:]) if len(trs) >= 20 else None
    pos = (px - lo) / (hi - lo) if hi > lo else None
    if atr is None or pos is None:
        rng_ok = None
    else:
        edge = pos >= 1 - TREND_EXT if d > 0 else pos <= TREND_EXT
        rng_ok = (hi - lo) >= TREND_ATR * atr and edge
    parts = dict(er_ok=er_ok, vwap_ok=vwap_ok, spy_ok=spy_ok, rng_ok=rng_ok)
    return dict(parts, score=sum(1 for v in parts.values() if v),
                er=None if er is None else round(er, 3),
                vwap_gap=None if vwap is None else round(px / vwap - 1, 5),
                spy_ret=None if spy_ret is None else round(spy_ret, 5),
                range_atr=None if atr is None else round((hi - lo) / atr, 3),
                range_pos=None if pos is None else round(pos, 3))


def runner_qualifies(trend: dict | None, ticker: str, now: datetime) -> bool:
    """The suggested rule: after RUNNER_AFTER, not a RUNNER_SKIP name, on the right side of
    a sloping VWAP and exactly two of the other three (a full 4/4 read as exhaustion in the
    test: 48 % continuation against 55 % at 3)."""
    if not trend or ticker.upper() in RUNNER_SKIP or hhmm(now) < RUNNER_AFTER:
        return False
    return bool(trend.get("vwap_ok")) and trend.get("score") == 3


def realized_vol(closes: list[float], n: int = 20) -> float | None:
    """Annualised close-to-close vol over the last `n` returns."""
    c = [float(x) for x in closes if x and float(x) > 0]
    if len(c) < n + 1:
        return None
    r = [math.log(c[i] / c[i - 1]) for i in range(len(c) - n, len(c))]
    return statistics.stdev(r) * math.sqrt(252) if len(r) > 1 else None


def earnings_exit(reports: list | None, now: datetime, expiry: str, prev_session) -> dict | None:
    """The next report a swing must leave before, or None. `reports` is the ticker's
    [[date, timing, verified], ...] from the calendar; `prev_session(date)` gives the
    trading session before `date`. A report already out (its hour has passed) is skipped,
    and so is one after expiry (the expiry-day exit comes first). Unknown hour reads as
    before the open: the earlier exit."""
    et = now.astimezone(ET)
    for date, timing, verified in sorted(reports or []):
        if date > expiry:
            break
        y, m, d = (int(x) for x in date.split("-"))
        pm = timing == "pm"
        report_at = datetime(y, m, d, 16 if pm else 9, 0 if pm else 30, tzinfo=ET)
        if report_at <= et:
            continue
        sess = date if pm else prev_session(date)
        h, mi = (int(x) for x in EARNINGS_EXIT_TIME.split(":"))
        ys, ms, ds = (int(x) for x in sess.split("-"))
        return {"date": date, "timing": timing, "verified": bool(verified), "session": sess,
                "deadline": datetime(ys, ms, ds, h, mi, tzinfo=ET), "report_at": report_at}
    return None


def earnings_words(ex: dict) -> str:
    when = {"am": "before the open", "pm": "after the close"}.get(ex.get("timing"), "hour unknown")
    return f"earnings {ex['date']} {when}" + ("" if ex.get("verified") else " (unconfirmed)")


def load_betas(path: Path = BETAS_FILE) -> dict[str, tuple[float, datetime | None]]:
    """ticker -> (beta, asof_date). Empty when the table is missing."""
    if not path.is_file():
        return {}
    import pyarrow.parquet as pq
    out = {}
    for r in pq.read_table(path).to_pylist():
        asof = r.get("asof_date")
        if isinstance(asof, str):
            asof = datetime.fromisoformat(asof)
        out[str(r["ticker"]).upper()] = (float(r["beta"]), asof)
    return out


def lot_exposure(beta: float, delta: float, qty: int, spot: float) -> float:
    """Dollars of SPY-equivalent exposure: beta x signed delta x 100 x qty x spot.
    Long a call is positive, long a put negative."""
    return beta * delta * 100 * qty * spot


def hedge_target(net: float, spy: float, floor: float = HEDGE_FLOOR) -> int:
    """SPY shares that neutralise `net`; zero under the floor. Negative = short."""
    if spy <= 0 or abs(net) < floor:
        return 0
    return int(round(-net / spy))


def sigma_1h(spot, iv, delta, price) -> float | None:
    """The option's expected one-hour move as a fraction of its price."""
    try:
        spot, iv, delta, price = float(spot), float(iv), abs(float(delta)), float(price)
    except (TypeError, ValueError):
        return None
    if spot <= 0 or iv <= 0 or delta <= 0 or price <= 0:
        return None
    return spot * iv * math.sqrt(60 / MINUTES_PER_YEAR) * delta / price


def auto_target(sigma: float | None, z: float = TARGET_Z,
                fallback: float = AUTO_TARGET) -> tuple[float, str]:
    """(target fraction, basis). Falls back to the flat target without a sigma."""
    if sigma is None or sigma <= 0:
        return fallback, "fixed"
    return z * sigma, "sigma"


def hours_left(now: datetime, close: str = AUTO_EOD) -> float:
    """Trading hours from `now` until the close-time `close` (HH:MM ET), floored at zero."""
    et = now.astimezone(ET)
    h, m = (int(x) for x in close.split(":"))
    end = et.replace(hour=h, minute=m, second=0, microsecond=0)
    return max(0.0, (end - et).total_seconds() / 3600)


def stop_band(unit: float, hours: float) -> float:
    """The band below entry after the window: `unit` (z x sigma_1h, or the flat
    fallback) scaled by the square root of the hours left to the close."""
    return unit * math.sqrt(max(hours, 0.0))


def tape_side(signed: float | None, edge: float = 0.0) -> str:
    """'with' when the option bets the way the day has already moved, 'against' the
    other way, 'flat' inside ±edge (the report uses 1 %, the live line 0)."""
    if signed is None:
        return ""
    if signed > edge:
        return "with"
    if signed < -edge:
        return "against"
    return "flat"


def parse_ts(s: str | None) -> datetime | None:
    """Alpaca's RFC3339 (up to nine fractional digits, Z), or None."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s).replace("Z", "+00:00"))
    except ValueError:
        return None


def hhmm(now: datetime) -> str:
    return now.astimezone(ET).strftime("%H:%M")


def client_id(signal_id: str, leg: str) -> str:
    return f"{CLIENT_PREFIX}-{signal_id[:8]}-{leg}"


def utc_iso(s: str | None) -> str | None:
    """An ISO timestamp the way Alpaca's query parameters want it: UTC, Z, whole seconds."""
    t = parse_ts(s)
    if t is None:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=ET)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def held_of(lot: dict) -> int:
    """Contracts the lot's own fills say it holds: bought less sold."""
    return (sum(f["qty"] for f in lot["fills"] if f["side"] == "buy")
            - sum(f["qty"] for f in lot["fills"] if f["side"] == "sell"))


def lot_pnl(lot: dict) -> float:
    """Realised P&L over every fill on the lot, in dollars; anything unsold counts as nothing."""
    return round(sum(f["qty"] * f["price"] * (1 if f["side"] == "sell" else -1)
                     for f in lot["fills"]) * 100, 2)


def lot_cost(lot: dict) -> float:
    """Dollars paid for every contract the lot bought."""
    return sum(f["qty"] * f["price"] for f in lot.get("fills", []) if f["side"] == "buy") * 100


def avg_entry(lot: dict) -> float:
    """The lot's blended entry from its own buy fills (0 with none)."""
    buys = [f for f in lot.get("fills", []) if f["side"] == "buy"]
    n = sum(f["qty"] for f in buys)
    return sum(f["qty"] * f["price"] for f in buys) / n if n else 0.0


def replayable(lot: dict) -> bool:
    """A closed AUTO lot with a recorded low and a target: enough to replay a stop on."""
    return (lot.get("route") == "AUTO" and lot.get("status") == "closed"
            and lot.get("min_gain") is not None and lot.get("target_pct") is not None
            and lot_cost(lot) > 0 and any(f["side"] == "sell" for f in lot.get("fills", [])))


def stop_level(lot: dict, mult: float | None, flat: float | None) -> float:
    """A stop as a positive fraction: `mult` x the lot's own target, or a flat fraction."""
    return flat if flat is not None else mult * float(lot["target_pct"])


def stop_replay(lots: list[dict], variants=REPLAY_STOPS,
                slip: float = SHADOW_STOP_SLIP) -> tuple[list[dict], int]:
    """Replay each stop on the closed AUTO lots from their recorded lowest bid (`min_gain`).
    The low is tracked from the fill to the exit, so a lot whose low reached the stop would
    have been sold there: booked at the level less `slip`, on the lot's cost. A lot that
    never got that low keeps its real P&L. It ignores the confirmation the live shadow
    needs (two polls), so it fires a little more often than the shadow would. Returns one
    row per variant and how many closed AUTO lots had no recorded low."""
    auto = [l for l in lots if l.get("route") == "AUTO" and l.get("status") == "closed"
            and any(f["side"] == "buy" for f in l.get("fills", []))]
    ok = [l for l in auto if replayable(l)]
    actual = sum(float(l.get("pnl") if l.get("pnl") is not None else lot_pnl(l)) for l in ok)
    rows = []
    for label, mult, flat in variants:
        total, stopped, winners_hit, saved, lost = 0.0, 0, 0, 0.0, 0.0
        for l in ok:
            real = float(l.get("pnl") if l.get("pnl") is not None else lot_pnl(l))
            lvl = stop_level(l, mult, flat)
            if float(l["min_gain"]) <= -lvl:
                pnl = -(lvl + slip) * lot_cost(l)
                stopped += 1
                if real > 0:
                    winners_hit += 1
                if pnl >= real:
                    saved += pnl - real
                else:
                    lost += real - pnl
            else:
                pnl = real
            total += pnl
        rows.append({"label": label, "total": round(total, 2), "actual": round(actual, 2),
                     "stopped": stopped, "winners_stopped": winners_hit,
                     "saved": round(saved, 2), "cost": round(lost, 2), "n": len(ok)})
    return rows, len(auto) - len(ok)


def extremes_rows(lots: list[dict]) -> list[dict]:
    """Every lot that bought something: entry, lowest and highest bid gain in the hold, when
    the low came, and how it ended. The raw material for any stop or exit replay."""
    out = []
    for l in lots:
        if not any(f["side"] == "buy" for f in l.get("fills", [])):
            continue
        sells = [f for f in l["fills"] if f["side"] == "sell"]
        cost = lot_cost(l)
        pnl = float(l.get("pnl") if l.get("pnl") is not None else lot_pnl(l)) if l["status"] == "closed" else None
        low_min = None
        if l.get("min_gain_at") and l.get("opened_at"):
            try:
                low_min = round((datetime.fromisoformat(l["min_gain_at"])
                                 - datetime.fromisoformat(l["opened_at"])).total_seconds() / 60)
            except ValueError:
                low_min = None
        how = sells[-1].get("why", "") if sells else l["status"]
        how = next((w for k, w in (("target", "target"), ("band", "band"), ("end of day", "eod"),
                                   ("exit button", "button"), ("by hand", "hand"), ("expiry", "expiry"),
                                   ("trim", "trim"), ("gave back", "giveback"), ("report", "earnings"))
                    if k in how), how[:10])
        out.append({"session": l.get("entry_session", ""), "lot": name_of(l), "route": l.get("route", ""),
                    "qty": sum(f["qty"] for f in l["fills"] if f["side"] == "buy"),
                    "entry": round(avg_entry(l), 2), "cost": round(cost, 2),
                    "target": l.get("target_pct"), "low": l.get("min_gain"), "low_min": low_min,
                    "high": l.get("max_gain"), "ret": None if pnl is None or not cost else pnl / cost,
                    "pnl": pnl, "how": how, "status": l["status"]})
    return sorted(out, key=lambda r: (r["session"], r["lot"]))


def extremes_text(lots: list[dict], chunk: int = 30) -> list[str]:
    """`extremes_rows` and the stop replay as Slack messages, each a code block of at most
    `chunk` rows. One per chunk, so a long book never hits a message limit."""
    rows = extremes_rows(lots)
    pct = lambda v: "" if v is None else f"{v*100:+.1f}%"
    w = max([len(r["lot"]) for r in rows] + [8])
    head = (f"{'date':10} {'lot':<{w}} {'rt':4} {'qty':>3} {'in':>7} {'tgt':>6} {'low':>7} {'@min':>4} "
            f"{'high':>7} {'ret':>7} {'P&L':>7}  how")
    lines = [f"{r['session']:10} {r['lot']:<{w}} {r['route'][:4]:4} {r['qty']:>3} {r['entry']:>7.2f} "
             f"{pct(r['target']):>6} {pct(r['low']):>7} {'' if r['low_min'] is None else r['low_min']:>4} "
             f"{pct(r['high']):>7} {pct(r['ret']):>7} "
             f"{'' if r['pnl'] is None else format(r['pnl'], '+,.0f'):>7}  {r['how']}" for r in rows]
    msgs = []
    for i in range(0, max(len(lines), 1), chunk):
        part = lines[i:i + chunk] or ["no lots with fills"]
        title = (f"📈 paper · every lot's lowest and highest bid in the hold "
                 f"({i // chunk + 1}/{max(1, -(-len(lines) // chunk))})")
        msgs.append(f"{title}\n```\n{head}\n" + "\n".join(part) + "\n```")
    reps, missing = stop_replay(lots)
    if reps and reps[0]["n"]:
        rl = [f"{'stop':12} {'total':>8} {'vs real':>8} {'stopped':>7} {'winners':>7} {'saved':>7} {'cost':>7}"]
        for r in reps:
            rl.append(f"{r['label']:12} {r['total']:>+8,.0f} {r['total'] - r['actual']:>+8,.0f} "
                      f"{r['stopped']:>7} {r['winners_stopped']:>7} {r['saved']:>+7,.0f} {-r['cost']:>+7,.0f}")
        msgs.append(f"🧪 paper · stop replay on {reps[0]['n']} closed AUTO lots (real total "
                    f"{reps[0]['actual']:+,.0f})\n```\n" + "\n".join(rl) + "\n```\n"
                    f"a lot whose recorded low reached the stop is booked at the stop "
                    f"-{SHADOW_STOP_SLIP*100:g}%; the rest keep their real P&L · "
                    f"{missing} closed AUTO lot(s) have no recorded low and are left out")
    return msgs


# ---------------------------------------------------------------------------
# Alpaca, paper only
# ---------------------------------------------------------------------------

class Alpaca:
    """The handful of REST calls the trader needs. Paper host, no other."""

    def __init__(self, key: str | None = None, secret: str | None = None,
                 timeout: float = 20.0) -> None:
        key = key or os.environ.get("ALPACA_API_KEY") or os.environ.get("APCA_API_KEY_ID")
        secret = (secret or os.environ.get("ALPACA_SECRET_KEY")
                  or os.environ.get("APCA_API_SECRET_KEY"))
        if not key or not secret:
            raise TraderError("ALPACA_API_KEY / ALPACA_SECRET_KEY not set")
        if not key.startswith("PK"):
            raise TraderError("refusing: key does not look like a paper key (prefix PK)")
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                               "accept": "application/json"})
        self.timeout = timeout

    def _call(self, method: str, url: str, **kw):
        for attempt in range(4):
            r = self.s.request(method, url, timeout=self.timeout, **kw)
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 404:
                return None
            if r.status_code >= 400:
                raise TraderError(f"{method} {url.split('/v')[-1]}: {r.status_code} {r.text[:160]}")
            return r.json() if r.text else {}
        raise TraderError(f"{method} {url}: gave up")

    def get(self, path: str, base: str = PAPER_BASE, **params):
        return self._call("GET", base + path, params=params)

    def account(self) -> dict:
        return self.get("/v2/account")

    def clock(self) -> dict:
        return self.get("/v2/clock")

    def contract(self, symbol: str) -> dict | None:
        return self.get(f"/v2/options/contracts/{symbol}")

    def daily_dollar_volume(self, ticker: str, sessions: int = 20) -> float | None:
        """Mean of shares x VWAP over the last `sessions` daily bars."""
        start = (datetime.now(timezone.utc) - timedelta(days=sessions * 2 + 10)).strftime("%Y-%m-%d")
        out = self.get("/v2/stocks/bars", base=DATA_BASE, symbols=ticker, timeframe="1Day",
                       start=start, feed="sip", limit=sessions * 2 + 10) or {}
        bars = (out.get("bars", {}) or {}).get(ticker, [])[-sessions:]
        if not bars:
            return None
        return sum(b["v"] * b["vw"] for b in bars) / len(bars)

    def daily_closes(self, ticker: str, sessions: int = 26) -> list[tuple[str, float]]:
        """(date, close) for the last `sessions` daily bars, oldest first."""
        start = (datetime.now(timezone.utc) - timedelta(days=sessions * 2 + 10)).strftime("%Y-%m-%d")
        out = self.get("/v2/stocks/bars", base=DATA_BASE, symbols=ticker, timeframe="1Day",
                       start=start, feed="sip", limit=sessions * 2 + 10) or {}
        bars = (out.get("bars", {}) or {}).get(ticker, [])[-sessions:]
        return [(b["t"][:10], float(b["c"])) for b in bars]

    def daily_bars(self, ticker: str, sessions: int = 22) -> list[dict]:
        """The last `sessions` daily bars (t, o, h, l, c, v), oldest first."""
        start = (datetime.now(timezone.utc) - timedelta(days=sessions * 2 + 10)).strftime("%Y-%m-%d")
        out = self.get("/v2/stocks/bars", base=DATA_BASE, symbols=ticker, timeframe="1Day",
                       start=start, feed="sip", limit=sessions * 2 + 10) or {}
        return (out.get("bars", {}) or {}).get(ticker, [])[-sessions:]

    def sessions(self, start: str, end: str) -> list[str]:
        return [d["date"] for d in self.get("/v2/calendar", start=start, end=end) or []]

    def quotes(self, symbols: list[str]) -> dict[str, dict]:
        """Latest top of book for several contracts in one call: bp/bs/bx and ap/as/ax
        (price, size in contracts, exchange) and the quote time `t`."""
        out = self.get("/v1beta1/options/quotes/latest", base=DATA_BASE,
                       symbols=",".join(symbols), feed="indicative")
        return (out or {}).get("quotes", {}) or {}

    def quote(self, symbol: str) -> dict | None:
        out = self.get("/v1beta1/options/quotes/latest", base=DATA_BASE,
                       symbols=symbol, feed="indicative")
        return (out or {}).get("quotes", {}).get(symbol)

    def minute_bars(self, ticker: str, minutes: int) -> list[dict]:
        start = (datetime.now(timezone.utc) - timedelta(minutes=minutes + 1)).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        out = self.get("/v2/stocks/bars", base=DATA_BASE, symbols=ticker,
                       timeframe="1Min", start=start, feed="iex", limit=minutes + 5)
        return (out or {}).get("bars", {}).get(ticker, []) or []

    def option_snapshots(self, symbols: list[str]) -> dict[str, dict]:
        out = self.get("/v1beta1/options/snapshots", base=DATA_BASE,
                       symbols=",".join(symbols), feed="indicative", limit=len(symbols))
        return (out or {}).get("snapshots", {}) or {}

    def stock_spots(self, tickers: list[str]) -> dict[str, float]:
        out = self.get("/v2/stocks/snapshots", base=DATA_BASE,
                       symbols=",".join(tickers), feed="iex") or {}
        return {k: float(v["latestTrade"]["p"]) for k, v in out.items()
                if v and v.get("latestTrade")}

    def positions(self) -> dict[str, dict]:
        return {p["symbol"]: p for p in self.get("/v2/positions") or []}

    def submit_stock(self, symbol: str, side: str, qty: int, cid: str) -> dict:
        body = {"symbol": symbol, "qty": str(qty), "side": side, "type": "market",
                "time_in_force": "day", "client_order_id": cid}
        return self._call("POST", PAPER_BASE + "/v2/orders", json=body)

    def order(self, order_id: str) -> dict | None:
        return self.get(f"/v2/orders/{order_id}")

    def orders(self, status: str = "all", limit: int = 500, **params) -> list[dict]:
        return self.get("/v2/orders", status=status, limit=limit, **params) or []

    def fills(self, symbol: str, after: str | None = None) -> list[dict]:
        """Every filled order on one contract since `after` (RFC 3339), oldest fill first:
        the account's own record of what was bought and sold there, by us or by hand."""
        params: dict = {"symbols": symbol}
        if after:
            params["after"] = after
        out = [o for o in self.orders(status="closed", limit=500, **params)
               if o.get("symbol") == symbol and float(o.get("filled_qty") or 0) > 0]
        return sorted(out, key=lambda o: o.get("filled_at") or o.get("submitted_at") or "")

    def submit(self, symbol: str, side: str, qty: int, intent: str, cid: str,
               limit_price: float | None = None) -> dict:
        body = {"symbol": symbol, "qty": str(qty), "side": side,
                "type": "limit" if limit_price else "market",
                "time_in_force": "day", "position_intent": intent,
                "client_order_id": cid}
        if limit_price:
            body["limit_price"] = f"{limit_price:.2f}"
        return self._call("POST", PAPER_BASE + "/v2/orders", json=body)

    def cancel(self, order_id: str) -> None:
        self._call("DELETE", f"{PAPER_BASE}/v2/orders/{order_id}")


# ---------------------------------------------------------------------------
# ledger and state
# ---------------------------------------------------------------------------

def read_ledger(session: str, alert_dir: Path = ALERT_DIR) -> list[dict]:
    """Rows of today's alert ledger, oldest first. Empty when there is none.

    pyarrow only: the droplet has ~400 MB to spare and pandas is 60 MB of it.
    A half-written file (the alerter rewrites it in place) raises, and the
    caller simply tries again next poll.
    """
    path = alert_dir / f"alerts_{session}.parquet"
    if not path.is_file():
        return []
    import pyarrow.parquet as pq
    table = pq.read_table(path)
    cols = [c for c in LEDGER_COLUMNS if c in table.column_names]
    rows = table.select(cols).to_pylist()
    for r in rows:
        ts = r["ts"]
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=ET)
        r["ts"] = ts.astimezone(ET)
    return sorted(rows, key=lambda r: r["ts"])


class State:
    def __init__(self, path: Path = STATE_FILE, events: Path = EVENTS_FILE) -> None:
        self.path, self.events = path, events
        self.seen: set[str] = set()
        self.lots: dict[str, dict] = {}
        self.meta: dict = {}
        if path.is_file():
            raw = json.loads(path.read_text())
            self.seen = set(raw.get("seen", []))
            self.lots = raw.get("lots", {})
            self.meta = raw.get("meta", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"seen": sorted(self.seen), "lots": self.lots,
                                   "meta": self.meta}, indent=1, default=str))
        os.replace(tmp, self.path)

    def event(self, kind: str, **fields) -> None:
        if kind == "skip":
            # counted per session so the close summary can say how many signals it passed on
            day = fields.get("session") or datetime.now(ET).strftime("%Y-%m-%d")
            skips = self.meta.setdefault("skips", {})
            skips[day] = skips.get(day, 0) + 1
        self.events.parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": datetime.now(ET).isoformat(timespec="seconds"), "event": kind, **fields}
        with self.events.open("a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        print(f"  {kind}: " + " ".join(f"{k}={v}" for k, v in fields.items()), flush=True)

    def tape(self, session: str, **fields) -> None:
        """One bid/ask observation of a lot, appended to tape_<session>.jsonl beside the state."""
        path = self.path.with_name(f"tape_{session}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps(fields, default=str) + "\n")

    def live_lots(self) -> list[dict]:
        return [l for l in self.lots.values() if l["status"] in ("pending", "open")]

    def waiting_lots(self) -> list[dict]:
        return [l for l in self.lots.values() if l["status"] == "waiting"]

    def entries_today(self, session: str) -> int:
        return sum(1 for l in self.lots.values()
                   if l.get("entry_session") == session and l["status"] != "skipped")


# ---------------------------------------------------------------------------
# the trader
# ---------------------------------------------------------------------------

def describe(r: dict) -> str:
    return (f"{r['ticker']} {r['strikePrice']:g}{r['contractType'][0]} {r['expirationDate'][5:]}"
            f" · {r['tradeType']} {r['tradeSideCode']} ${r['premium']/1e6:.1f}M at {r['ts']:%H:%M}")


def name_of(lot: dict) -> str:
    return f"{lot['ticker']} {lot['strike']:g}{lot['right'][0]} {lot['expiry'][5:]}"


class BookRecorder:
    """Top of book around every entry, once a second, to book_<session>.jsonl beside the
    state ("can we record the order book of entries ... in the next 2 min", 2026-12-06).

    Listed options publish no consolidated depth, and the account has no OPRA feed, so
    the "book" is what Alpaca's indicative feed carries: best bid and ask with their
    sizes and exchanges. That is enough to see whether an order fits inside the size
    shown at the ask, and whether the quote moves after it fills. Recording runs from
    the buy's submission (through a mid limit's whole rest) to BOOK_AFTER seconds after
    the fill, on its own thread and its own client so the trading loop's 5 s poll is
    untouched; one batched request a second while anything is being recorded."""

    def __init__(self, api, path_for, every: float = BOOK_EVERY) -> None:
        self.api, self.path_for, self.every = api, path_for, every
        self.watch: dict[str, dict] = {}
        self.lock = threading.Lock()
        self._stop = threading.Event()

    def follow(self, lot: dict, until: datetime, phase: str, qty: int | None = None) -> None:
        """Record `lot` until `until`, tagging samples with `phase` (crossing, resting,
        after_fill, unfilled). A later call moves the end and the phase."""
        with self.lock:
            self.watch[lot["id"]] = {"symbol": lot["symbol"], "session": lot["entry_session"],
                                     "until": until, "phase": phase, "qty": qty}

    def sample(self, now: datetime) -> int:
        """One sample of every followed contract; drops the finished ones. Returns lines written."""
        with self.lock:
            for k in [k for k, w in self.watch.items() if w["until"] < now]:
                del self.watch[k]
            watch = {k: dict(w) for k, w in self.watch.items()}
        if not watch:
            return 0
        try:
            qs = self.api.quotes(sorted({w["symbol"] for w in watch.values()}))
        except (TraderError, requests.RequestException) as exc:
            print(f"  book: {exc}", file=sys.stderr)
            return 0
        n = 0
        for k, w in watch.items():
            q = qs.get(w["symbol"])
            if not q:
                continue
            rec = {"ts": now.isoformat(timespec="milliseconds"), "id": k, "symbol": w["symbol"],
                   "phase": w["phase"], "qty": w["qty"], "bp": q.get("bp"), "bs": q.get("bs"),
                   "bx": q.get("bx"), "ap": q.get("ap"), "as": q.get("as"), "ax": q.get("ax"),
                   "qt": q.get("t")}
            path = self.path_for(w["session"])
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            n += 1
        return n

    def _loop(self) -> None:
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                self.sample(datetime.now(ET))
            except Exception as exc:  # noqa: BLE001 — a bad sample must never kill the recorder
                print(f"  book: {exc}", file=sys.stderr)
            self._stop.wait(max(0.0, self.every - (time.monotonic() - t0)))

    def start(self) -> "BookRecorder":
        threading.Thread(target=self._loop, name="book", daemon=True).start()
        return self

    def stop(self) -> None:
        self._stop.set()


class Trader:
    def __init__(self, api: Alpaca, state: State, *, dry_run: bool = False, poster=None,
                 alert_dir: Path = ALERT_DIR, kelly_p: float = KELLY_P,
                 kelly_b: float = KELLY_B, kelly_frac: float = KELLY_FRAC,
                 hedge: bool = False, hedge_floor: float = HEDGE_FLOOR,
                 betas: dict | None = None, gap_full: float = GAP_FULL,
                 gap_wait: float = GAP_WAIT, big_bp: float = BIG_BP,
                 big_dte: float = BIG_DTE, long_dte: float = LONG_DTE,
                 long_window: float = LONG_WINDOW_H, z: float = TARGET_Z,
                 auto_frac: float | None = AUTO_KELLY_FRAC, spread_max: float = SPREAD_MAX,
                 mid_min: float = MID_LIMIT_MIN, listener=None,
                 auto_call_frac: float | None = AUTO_CALL_KELLY_FRAC,
                 exit_users: set[str] | None = None, book: BookRecorder | None = None,
                 earnings_url: str | None = None) -> None:
        self.api, self.state = api, state
        # earnings calendar: downloaded from earnings_url (None: only the local copy is read)
        self.earnings_url = earnings_url
        self.cal: dict | None = None
        self._cal_at: datetime | None = None
        self._prev: dict[str, str] = {}
        self.book = book            # top-of-book recorder around entries; None records nothing
        # listener: an ActionListener whose drain() yields the channel's button presses;
        # None means the lines post without buttons. exit_users: who may press Exit (all, if empty)
        self.listener, self.exit_users = listener, set(exit_users or ())
        self.buttons = listener is not None
        # auto_frac: multiple of full Kelly for AUTO lots; None sizes them like ISO (kelly_frac)
        self.auto_frac, self.spread_max, self.mid_min = auto_frac, spread_max, mid_min
        # auto_call_frac: AUTO calls' multiple; None sizes calls like puts (auto_frac)
        self.auto_call_frac = auto_call_frac
        self.dry_run, self.poster, self.alert_dir = dry_run, poster, alert_dir
        self.kelly = dict(p=kelly_p, b=kelly_b, frac=kelly_frac)
        self.hedge, self.hedge_floor = hedge, hedge_floor
        self.betas = load_betas() if betas is None else betas
        self.gap_full, self.gap_wait = gap_full, gap_wait
        self.big_bp, self.big_dte = big_bp, big_dte
        self.long_dte, self.long_window = long_dte, long_window
        self.z = z
        self._adv: dict[str, float | None] = {}
        self._pc: dict[tuple[str, str], float | None] = {}   # (ticker, session) -> prior close
        self._daily: dict[tuple[str, str], list[dict]] = {}  # (ticker, session) -> prior daily bars

    def premium_bp(self, ticker: str, premium: float) -> float | None:
        """The sweep's premium as basis points of the name's average daily $ volume."""
        if ticker not in self._adv:
            try:
                self._adv[ticker] = self.api.daily_dollar_volume(ticker)
            except TraderError as exc:
                print(f"  daily volume for {ticker}: {exc}", file=sys.stderr)
                self._adv[ticker] = None
        adv = self._adv[ticker]
        return None if not adv else premium / adv * 1e4

    # -- helpers --------------------------------------------------------------
    def say(self, text: str, blocks: list | None = None, thread: dict | None = None) -> dict | None:
        """Print, and post to the channel when there is a poster. Returns the
        post's response (`channel` and `ts` on the bot-token path) or None.

        `thread` is the alert row or lot the message is about (see `thread_of`):
        when it carries the alert's Slack message, the line goes in that thread.
        A reply Slack refuses (thread gone, webhook-only poster) is posted
        top-level instead, so nothing is lost to threading."""
        print(text, flush=True)
        if self.poster is None:
            return None
        kw = {"blocks": blocks} if blocks else {}
        where = thread_of(thread)
        if where is not None:
            try:
                return self.poster.post(text, channel=where["channel"], thread_ts=where["ts"], **kw)
            except Exception as exc:  # noqa: BLE001
                print(f"  slack: thread reply not sent, posting top-level ({exc})", file=sys.stderr)
        try:
            return self.poster.post(text, **kw)
        except Exception as exc:  # noqa: BLE001
            print(f"  slack: not sent ({exc})", file=sys.stderr)
            return None

    def skip(self, r: dict, why: str, session: str | None = None, quiet: bool = False) -> None:
        """Log the skip, and post it (2026-12-15, after a DELL 315P alert went untraded with
        nothing in the channel to say why) unless `quiet`: bid-side, multi-leg and stale prints
        are never candidates and would only add noise."""
        self.state.event("skip", id=r["id"], print=describe(r), why=why,
                         session=session or r["ts"].strftime("%Y-%m-%d"))
        if not quiet:
            self.say(f"⏭️ paper · {describe(r)} · skipped: {why}", thread=r)

    # -- the channel's buttons ------------------------------------------------
    def say_lot(self, lot: dict, text: str, threaded: bool = True) -> None:
        """A lot's line with its Exit and P&L buttons under it while clicks can
        be received; plain text otherwise. The message is remembered on the
        lot so the buttons come down when it closes. `threaded` puts it in the
        alert's thread; the book listings pass False and stay top-level."""
        thread = lot if threaded else None
        if not self.buttons:
            self.say(text, thread=thread)
            return
        res = self.say(text, blocks=[section(text), self._buttons(lot)], thread=thread)
        if res is None:
            return
        posted = lot.setdefault("slack", [])
        if res.get("ts"):
            posted.append({"channel": res.get("channel"), "ts": res["ts"], "text": text})

    def _buttons(self, lot: dict) -> dict:
        name = name_of(lot)
        return actions(
            button("Exit position", EXIT_ACTION, lot["id"], style="danger",
                   confirm=(f"Exit {name}?",
                            f"Sells everything the paper book holds in {name} at the bid — a limit, "
                            f"market after {EXIT_FALLBACK // 60} min unfilled — and posts the P&L.")),
            button("P&L", PNL_ACTION, lot["id"]),
            block_id=f"lot:{lot['id']}")

    def _retire_buttons(self, lot: dict, note: str, click: Click | None = None) -> None:
        """Take the buttons off every message that carried them for this lot —
        the pressed one through its response_url, the rest by editing — and
        leave `note` under each. Failures are printed, never raised: a dead
        button left in the channel is an annoyance, not a lost exit."""
        if click is not None and click.response_url and self.listener is not None:
            try:
                self.listener.respond(click, text=note, replace_original=True,
                                      blocks=click.blocks_without_buttons() + [context(note)])
            except Exception as exc:  # noqa: BLE001
                print(f"  slack: button not retired ({exc})", file=sys.stderr)
        for m in lot.get("slack") or []:
            if click is not None and m.get("ts") == click.ts:
                continue
            if not m.get("ts") or not hasattr(self.poster, "update"):
                continue
            try:
                self.poster.update(m["channel"], m["ts"], m.get("text", ""),
                                   blocks=[section(m.get("text", "")), context(note)])
            except Exception as exc:  # noqa: BLE001
                print(f"  slack: button not retired ({exc})", file=sys.stderr)
        if "slack" in lot:
            lot["slack"] = []

    def mark(self, lot: dict, positions: dict | None = None, q: dict | None = None) -> dict:
        """Where the lot stands now: contracts held, the blended entry, the bid,
        the open P&L on what is held and the P&L banked by earlier sells. The
        bid, not the last trade, for the reason `gain` gives."""
        if positions is None:
            try:
                positions = self.api.positions()
            except TraderError:
                positions = {}
        pos = positions.get(lot["symbol"]) or {}
        buys = [f for f in lot["fills"] if f["side"] == "buy"]
        qb = sum(f["qty"] for f in buys)
        avg_fills = sum(f["qty"] * f["price"] for f in buys) / qb if qb else 0.0
        avg = float(pos.get("avg_entry_price") or 0) or avg_fills or float(lot.get("entry_price") or 0)
        qty = int(float(pos["qty"])) if pos else int(lot.get("qty") or 0)
        if q is None:
            try:
                q = self.api.quote(lot["symbol"]) or {}
            except TraderError:
                q = {}
        bid = float(q.get("bp") or 0)
        mark = bid if bid > 0 else (float(pos.get("current_price") or 0) or avg)
        banked = sum((f["price"] - avg) * f["qty"] for f in lot["fills"] if f["side"] == "sell") * 100
        open_pnl = (mark - avg) * qty * 100
        return {"qty": qty, "avg": avg, "bid": bid, "mark": mark,
                "basis": "bid" if bid > 0 else "mark", "open": open_pnl,
                "pct": (mark / avg - 1) if avg else 0.0, "banked": banked,
                "total": open_pnl + banked, "cost": qb * avg_fills * 100}

    def book_line(self, session: str, positions: dict | None = None) -> str:
        opens = [l for l in self.state.lots.values() if l["status"] == "open"]
        total = sum(self.mark(l, positions)["total"] for l in opens)
        realised = sum(float(l.get("pnl") or 0) for l in self.state.lots.values()
                       if l["status"] == "closed" and l.get("exit_session") == session)
        return f"book: {len(opens)} open, open P&L {total:+,.0f} · today realised {realised:+,.0f}"

    def post_board(self) -> int:
        """Give every open lot that has no button message one: lots opened
        before the buttons existed, or whose bought line never reached Slack.
        Once per lot — the key is left on the lot even when it holds nothing."""
        opens = [l for l in self.state.lots.values() if l["status"] == "open" and "slack" not in l]
        if not opens or not self.buttons:
            return 0
        positions = self.api.positions()
        for lot in sorted(opens, key=lambda l: l.get("opened_at") or ""):
            since = (lot.get("opened_at") or "")[:16].replace("T", " ")
            self.say_lot(lot, f"📋 paper · open · {mark_text(lot, self.mark(lot, positions))} · "
                              f"*{lot['route']}* · in since {since}", threaded=False)
        return len(opens)

    def handle_clicks(self, now: datetime, session: str, market_open: bool = True) -> int:
        """Act on every button pressed since the last poll. Returns how many."""
        if self.listener is None:
            return 0
        clicks = self.listener.drain()
        for c in clicks:
            try:
                self._click(c, now, session, market_open)
            except (TraderError, requests.RequestException) as exc:
                print(f"  click {c.action_id} by @{c.user_name}: {exc}", file=sys.stderr)
                self.say(f"🔘 paper · {c.action_id} by @{c.user_name} failed: {exc}",
                         thread=self.state.lots.get(c.value))
        return len(clicks)

    def _click(self, c: Click, now: datetime, session: str, market_open: bool) -> None:
        lot = self.state.lots.get(c.value)
        self.state.event("click", action=c.action_id, user=c.user_name, lot=c.value,
                         symbol=lot["symbol"] if lot else None)
        who = f"@{c.user_name}"
        if lot is None:
            self.say(f"🔘 paper · {who} pressed {c.action_id} on a lot this book does not know "
                     f"({c.value[:8]}…)")
            return
        if c.action_id == PNL_ACTION:
            positions = self.api.positions()
            self.say(f"🔎 paper · {mark_text(lot, self.mark(lot, positions))} · "
                     f"{self.book_line(session, positions)} · asked by {who}", thread=lot)
            return
        if c.action_id != EXIT_ACTION:
            self.say(f"🔘 paper · unknown button {c.action_id!r} from {who}")
            return
        if self.exit_users and not ({c.user_id, c.user_name} & self.exit_users):
            self.state.event("click_refused", user=c.user_name, lot=lot["id"], why="not on SLACK_EXIT_USERS")
            self.say(f"✋ paper · exit of {name_of(lot)} by {who} refused: not on the exit list", thread=lot)
            return
        self._exit_lot(lot, who, now, session, market_open, c)

    def _exit_lot(self, lot: dict, who: str, now: datetime, session: str, market_open: bool,
                  click: Click | None = None) -> None:
        """The Exit button, for whatever state the lot is in."""
        name, status = name_of(lot), lot["status"]
        why = f"exit button ({who})"
        if status in ("closed", "skipped"):
            self._retire_buttons(lot, f"{status} · {who} pressed Exit at {hhmm(now)} ET", click)
            pnl = lot.get("pnl")
            self.say(f"🔘 paper · {name} is already {status}"
                     + (f" · lot P&L {pnl:+,.0f}" if pnl is not None else "") + f" · {who}", thread=lot)
            return
        if status == "waiting":
            lot["status"] = "skipped"
            self.state.event("dropped", id=lot["id"], symbol=lot["symbol"], why=why)
            self._retire_buttons(lot, f"dropped by {who} at {hhmm(now)} ET", click)
            self.say(f"🔘 paper · {name} was parked, never bought — dropped · {who}", thread=lot)
            return
        if lot.get("sell_order"):
            so = lot["sell_order"]
            self.say(f"🔘 paper · {name}: already selling {so['qty']} ({so['why']}) since "
                     f"{so['submitted'][11:16]} · {who}", thread=lot)
            return
        if not market_open:
            self.say(f"🔘 paper · {name}: market closed, nothing sent · "
                     f"{mark_text(lot, self.mark(lot))} · {who}", thread=lot)
            return
        if lot.get("buy_order"):
            bo = lot["buy_order"]
            if bo.get("id"):
                self.api.cancel(bo["id"])
            lot["exit_request"] = {"why": why, "at": now.isoformat(timespec="seconds")}
            self.state.event("exit_requested", id=lot["id"], symbol=lot["symbol"], by=who,
                             pending=bo["leg"])
            self._retire_buttons(lot, f"exit requested by {who} at {hhmm(now)} ET", click)
            self.say(f"🔘 paper · {name}: cancelled the resting {bo['leg']} order ({bo['qty']} at "
                     f"{bo['limit']:.2f}); whatever filled sells at the next poll · {who}", thread=lot)
            return
        positions = self.api.positions()
        pos = positions.get(lot["symbol"])
        if pos is None:
            try:
                self._reconcile(lot, session, now)
            except TraderError as exc:
                print(f"  {name}: fills not read ({exc})", file=sys.stderr)
            if lot["status"] == "closed":
                self.say(f"🔘 paper · {name}: already sold by hand · lot P&L {lot['pnl']:+,.0f} · {who}", thread=lot)
            else:
                self.say(f"🔘 paper · {name}: no position on the account and no fill that explains "
                         f"it — written off at expiry · {who}", thread=lot)
            return
        qty = self._owned(lot, int(float(pos["qty"])), session)
        lot["qty"] = qty
        if qty <= 0:
            self.say(f"🔘 paper · {name}: the account holds {pos['qty']} but this lot's own fills hold "
                     f"none — nothing sold · {who}", thread=lot)
            return
        m = self.mark(lot, positions)
        lot["exit_by"] = who
        self.sell(lot, qty, why, now)
        so = lot["sell_order"]
        how = (f"limit {so['limit']:.2f}, market after {EXIT_FALLBACK // 60} min"
               if so["limit"] else "at market")
        self._retire_buttons(lot, f"exit requested by {who} at {hhmm(now)} ET", click)
        self.say(f"🔘 paper · exit {who} · {mark_text(lot, m)} · selling {qty} at {how}", thread=lot)

    def buy(self, lot: dict, qty: int, leg: str, now: datetime, limit: float | None = None) -> None:
        """Submit a buy (entry or add) and park it on the lot as pending. Without
        `limit` it crosses: the ask plus ENTRY_SLIP. With one it rests there
        (the mid, for a 2-4 % spread) and `_check_buy` drops the lot unfilled
        after ENTRY_TIMEOUT."""
        q = self.api.quote(lot["symbol"]) or {}
        ask, bid = float(q.get("ap") or 0), float(q.get("bp") or 0)
        if ask <= 0:
            raise TraderError(f"no ask for {lot['symbol']}")
        style = "cross" if limit is None else "mid"
        limit = entry_limit(ask, lot["penny"]) if limit is None else min(limit, ask)
        lot["buy_order"] = {"leg": leg, "qty": qty, "limit": limit, "ask": ask, "bid": bid,
                            "mid": (bid + ask) / 2 if bid > 0 else None, "style": style,
                            "submitted": now.isoformat(), "id": None}
        if self.dry_run:
            self.state.event("dry_buy", id=lot["id"], leg=leg, symbol=lot["symbol"],
                             qty=qty, limit=limit)
            lot["buy_order"] = None
            return
        order = self.api.submit(lot["symbol"], "buy", qty, "buy_to_open",
                                client_id(lot["id"], leg), limit)
        lot["buy_order"]["id"] = order["id"]
        if self.book is not None:
            self.book.follow(lot, now + timedelta(seconds=ENTRY_TIMEOUT + BOOK_AFTER),
                             "resting" if style == "mid" else "crossing", qty)
        self.state.event("buy_submitted", id=lot["id"], leg=leg, symbol=lot["symbol"],
                         qty=qty, limit=limit, ask=ask, style=style, order=order["id"])

    def sell(self, lot: dict, qty: int, why: str, now: datetime, market: bool = False) -> None:
        q = self.api.quote(lot["symbol"]) or {}
        bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
        limit = None if market or bid <= 0 else exit_limit(bid, lot["penny"])
        leg = f"x{lot['sell_n'] + 1}"
        lot["sell_n"] += 1
        order = self.api.submit(lot["symbol"], "sell", qty, "sell_to_close",
                                client_id(lot["id"], leg), limit)
        lot["sell_order"] = {"leg": leg, "qty": qty, "limit": limit, "why": why, "bid": bid,
                             "ask": ask, "mid": (bid + ask) / 2 if bid > 0 and ask > 0 else None,
                             "style": "market" if limit is None else "limit",
                             "submitted": now.isoformat(), "id": order["id"]}
        self.state.event("sell_submitted", id=lot["id"], symbol=lot["symbol"], qty=qty,
                         limit=limit, bid=bid, why=why, order=order["id"])

    # -- entries --------------------------------------------------------------
    def consider(self, r: dict, now: datetime, session: str) -> None:
        sid = r["id"]
        if sid in self.state.seen:
            return
        self.state.seen.add(sid)

        if r["tradeSideCode"] not in BUY_SIDES:
            return self.skip(r, "printed on the bid, not followed", quiet=True)
        if "COB" in str(r.get("tradeType") or ""):
            return self.skip(r, "multi-leg routing", quiet=True)
        age = (now - r["ts"]).total_seconds()
        if age > STALE_SECONDS:
            return self.skip(r, f"stale, {age/60:.0f} min old when first seen", quiet=True)
        route = route_of(r.get("tradeType"))
        prem_bp = self.premium_bp(r["ticker"], float(r["premium"]))
        dte = None if r.get("dte") is None else float(r["dte"])
        big = (route == "AUTO" and prem_bp is not None and prem_bp >= self.big_bp
               and dte is not None and dte > self.big_dte)
        if big:
            route = "ISO"
        if route == "ISO":
            ex = self.earnings_for(r["ticker"], now, r["expirationDate"][:10])
            if ex is not None and ex["session"] <= session:
                why = f"{earnings_words(ex)}: a swing would have to sell by {EARNINGS_EXIT_TIME} today"
                if not big:
                    return self.skip(r, f"ISO print, {why}")
                big, route = False, "AUTO"      # a big print still trades, as the day trade it is
                self.state.event("big_earnings", id=sid, ticker=r["ticker"], why=why)
        if route == "AUTO" and r["contractType"] == "PUT" and dte is not None and dte > AUTO_PUT_DTE_MAX:
            return self.skip(r, f"AUTO put {dte:.1f} dte, over {AUTO_PUT_DTE_MAX} (AUTO puts trade 0-{AUTO_PUT_DTE_MAX} dte only)")
        window_h = (self.long_window if (route == "AUTO" and dte is not None and dte > self.long_dte)
                    else 1.0)
        last = ISO_LAST_ENTRY if route == "ISO" else AUTO_LAST_ENTRY
        if hhmm(now) > last:
            return self.skip(r, f"{route} print after {last} ET")
        if len(self.state.live_lots()) >= MAX_OPEN_LOTS:
            return self.skip(r, f"{MAX_OPEN_LOTS} lots already open")
        if self.state.entries_today(session) >= MAX_NEW_PER_SESSION:
            return self.skip(r, f"{MAX_NEW_PER_SESSION} entries already today")

        expiry = r["expirationDate"][:10]
        symbol = occ_symbol(r["ticker"], expiry, r["contractType"], r["strikePrice"])
        if any(l["symbol"] == symbol for l in self.state.live_lots() + self.state.waiting_lots()):
            return self.skip(r, f"already long or waiting on {symbol}")
        contract = self.api.contract(symbol)
        if not contract or not contract.get("tradable", False):
            return self.skip(r, f"{symbol} not tradable on Alpaca")
        q = self.api.quote(symbol) or {}
        bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
        if ask <= 0:
            return self.skip(r, f"no ask for {symbol}")
        spread = spread_of(bid, ask)

        lot = {"id": sid, "symbol": symbol, "ticker": r["ticker"], "right": r["contractType"],
               "strike": r["strikePrice"], "expiry": expiry, "route": route,
               "direction": "BULL" if r["contractType"] == "CALL" else "BEAR",
               "signal_ts": r["ts"].isoformat(), "signal_side": r["tradeSideCode"],
               "signal_type": r.get("tradeType"), "signal_premium": r["premium"],
               "signal_price": r["optionPrice"], "signal_spot": r.get("stockPrice"),
               "dte": dte, "prem_bp": None if prem_bp is None else round(prem_bp, 1), "big": big,
               "window_h": window_h,
               "signal_iv": None if r.get("impliedVolatility") is None else float(r["impliedVolatility"]) / 100,
               "signal_delta": None if r.get("absdelta") is None else float(r["absdelta"]),
               "max_gain": None, "max_gain_at": None, "min_gain": None, "min_gain_at": None,
               "penny": bool(contract.get("ppind")), "last_entry": last,
               "entry_session": session, "status": "waiting", "qty": 0, "stage": 0,
               "adds": 0, "last_add": None, "sell_n": 0, "buy_order": None,
               "sell_order": None, "fills": [], "first_seen": now.isoformat(),
               "gap_first": None, "mid_first": None, "gap_entry": None, "mid_entry": None,
               "scale": None, "waited_s": 0, "fill_gap": None, "size": 0, "kelly_equity": None,
               "spread_first": spread, "spread_entry": None, "entry_style": None,
               "spread_last": spread, "wait_on": None, "best_ask": None, "best_ask_at": None,
               "best_bid": None, "best_bid_at": None, "exec": [],
               "prev_close": None, "tape_spot": None, "tape": None, "tape_signed": None,
               "runup_30m": None, "range_pos": None, "thread": thread_of(r)}
        self.state.lots[sid] = lot
        self._tape_at_print(lot, session)
        self._runup_at_print(lot, now)
        if big:
            self.state.event("big", id=sid, symbol=symbol, prem_bp=lot["prem_bp"], dte=dte,
                             why="premium vs daily $ volume over the floor and long-dated: swing rules")
            self.say(f"📏 paper · {name_of(lot)} · ${r['premium']/1e6:.1f}M is {prem_bp:.0f} bp of "
                     f"{r['ticker']}'s daily $ volume at {dte:.0f} dte — held under the ISO rules", thread=lot)
        if window_h != 1.0:
            self.state.event("window", id=sid, symbol=symbol, dte=dte, hours=window_h)
            self.say(f"📅 paper · {name_of(lot)} · {dte:.0f} dte, over a week out — {window_h:g}h window, "
                     f"target and band × √{window_h:g}", thread=lot)
        self._tape(lot, bid, ask, now, "entry")
        gap = self._measure(lot, bid, ask, first=True)
        on = self._wait_on(lot, spread, gap)
        if on == "spread":
            # 2026-11-30: a wide spread parks the print instead of skipping it. On a fresh
            # strike the quote is widest in the first minute and narrows within a few
            # (ANT 99P: 6.6 % at 8 s, 2.7 % at 15 min); the first-sight skip fired on that.
            wide = ("no bid yet" if spread is None
                    else f"spread {spread*100:.1f}% of mid, over {self.spread_max*100:g}%")
            self.state.event("wait", id=sid, symbol=symbol, on="spread",
                             spread=None if spread is None else f"{spread*100:.1f}%")
            self.say(f"⏳ paper · {name_of(lot)} · {wide} — waiting up to "
                     f"{STALE_SECONDS//60} min for it to narrow", thread=lot)
            return
        if on == "gap":
            self.state.event("wait", id=sid, symbol=symbol, on="gap", print=lot["signal_price"],
                             mid=lot["mid_first"], gap=f"{gap*100:+.1f}%")
            self.say(f"⏳ paper · {name_of(lot)} · sweep paid {lot['signal_price']:.2f}, mid "
                     f"{lot['mid_first']:.2f} ({gap*100:+.1f}%) — over {self.gap_wait*100:.0f}%, "
                     f"waiting up to {STALE_SECONDS//60} min", thread=lot)
            return
        self._enter(lot, now, session, bid, ask, gap)

    def _wait_on(self, lot: dict, spread: float | None, gap: float | None) -> str | None:
        """What the print still has to wait for: a spread inside SPREAD_MAX (AUTO only),
        then a mid inside GAP_WAIT of the sweep's fill. None when it can be entered."""
        lot["spread_last"] = spread
        on = None
        if (lot["route"] == "AUTO" and self.spread_max is not None
                and (spread is None or spread > self.spread_max)):
            on = "spread"
        elif gap is not None and gap > self.gap_wait:
            on = "gap"
        lot["wait_on"] = on
        return on

    def _tape(self, lot: dict, bid: float, ask: float, now: datetime, phase: str) -> None:
        """One quote on the tape, and the best touch so far: the lowest ask from first
        sight to the entry fill, the highest bid in the hold."""
        if ask <= 0:
            return
        self.state.tape(lot["entry_session"], ts=now.isoformat(timespec="seconds"), id=lot["id"],
                        symbol=lot["symbol"], phase=phase, bid=bid, ask=ask)
        if phase == "entry" and (lot.get("best_ask") is None or ask < lot["best_ask"]):
            lot["best_ask"], lot["best_ask_at"] = ask, now.isoformat(timespec="seconds")
        if phase == "hold" and bid > 0 and (lot.get("best_bid") is None or bid > lot["best_bid"]):
            lot["best_bid"], lot["best_bid_at"] = bid, now.isoformat(timespec="seconds")

    def _exec(self, lot: dict, side: str, od: dict, qty: int, price: float, now: datetime,
              o: dict | None = None) -> dict:
        """The fill against the touch at submit and at the fill, kept on the lot and logged."""
        try:
            q = self.api.quote(lot["symbol"]) or {}
        except TraderError:
            q = {}
        bid_f, ask_f = float(q.get("bp") or 0), float(q.get("ap") or 0)
        self._tape(lot, bid_f, ask_f, now, "hold" if side == "buy" else "exit")
        filled_at = parse_ts((o or {}).get("filled_at")) or now
        submitted = datetime.fromisoformat(od["submitted"])
        secs = max(0.0, (filled_at - submitted).total_seconds())
        touch = od.get("ask") if side == "buy" else od.get("bid")
        touch_f = ask_f if side == "buy" else bid_f
        mid = od.get("mid")
        rel = lambda base: None if not base or base <= 0 else price / base - 1
        rec = {"leg": od["leg"], "side": side, "qty": qty, "price": price, "limit": od.get("limit"),
               "style": od.get("style"), "submitted": od["submitted"],
               "filled": filled_at.isoformat(timespec="seconds"), "secs": round(secs, 1),
               "bid_submit": od.get("bid"), "ask_submit": od.get("ask"), "mid_submit": mid,
               "bid_fill": bid_f or None, "ask_fill": ask_f or None,
               "vs_touch": rel(touch), "vs_mid": rel(mid), "vs_touch_fill": rel(touch_f)}
        lot.setdefault("exec", []).append(rec)
        pct = lambda v: None if v is None else f"{v*100:+.2f}%"
        self.state.event("exec", id=lot["id"], symbol=lot["symbol"], side=side, leg=od["leg"],
                         qty=qty, price=price, touch=touch, vs_touch=pct(rec["vs_touch"]),
                         vs_mid=pct(rec["vs_mid"]), touch_fill=touch_f or None,
                         vs_touch_fill=pct(rec["vs_touch_fill"]), secs=f"{secs:.0f}s")
        return rec

    def _exec_note(self, lot: dict, rec: dict) -> str:
        """The channel's execution clause: the fill against the touch at submit, the time
        to fill, and the best touch the tape saw."""
        touch = rec["ask_submit"] if rec["side"] == "buy" else rec["bid_submit"]
        if not touch or rec["vs_touch"] is None:
            return ""
        note = (f" · vs {'ask' if rec['side'] == 'buy' else 'bid'} {touch:.2f} at submit: "
                f"{rec['vs_touch']*100:+.1f}%, filled in {rec['secs']:.0f} s")
        if rec["side"] == "buy" and lot.get("best_ask") and lot["best_ask"] < touch - 1e-9:
            note += f", low ask {lot['best_ask']:.2f} while waiting"
        if rec["side"] == "sell" and lot.get("best_bid") and lot["best_bid"] > rec["price"] + 1e-9:
            note += f", high bid {lot['best_bid']:.2f} at {lot['best_bid_at'][11:16]} in the hold"
        return note

    def _prev_close(self, ticker: str, session: str) -> float | None:
        """The last daily close before `session`, cached per name and day. Today's own
        bar, when the feed already has a partial one, is never the base."""
        key = (ticker, session)
        if key not in self._pc:
            # the bars end today; a backfilled lot's session may be weeks back
            back = (datetime.now(ET).date() - datetime.fromisoformat(session).date()).days
            closes = [c for d, c in self.api.daily_closes(ticker, 6 + max(0, back))
                      if d < session and c]
            self._pc[key] = float(closes[-1]) if closes else None
        return self._pc[key]

    def _tape_at_print(self, lot: dict, session: str, live: bool = True) -> bool:
        """The underlying's move from the prior close to the print, signed by the option's
        direction, kept on the lot and logged. A log, never a gate: the 2026 replay put the
        with/against gap at +2.4 %/lot, clustered t 1.6 (2026-11-30). True when measured."""
        try:
            spot = lot.get("signal_spot")
            if not spot and live:          # a print with no spot: the latest trade, now
                spot = self.api.stock_spots([lot["ticker"]]).get(lot["ticker"])
            pc = self._prev_close(lot["ticker"], session)
        except TraderError as exc:
            print(f"  tape: not measured for {name_of(lot)} ({exc})", file=sys.stderr)
            return False
        if not spot or not pc:
            lot.update(prev_close=pc, tape_spot=None if not spot else float(spot))
            return False
        tape = float(spot) / pc - 1
        signed = tape if lot["direction"] == "BULL" else -tape
        lot.update(prev_close=pc, tape_spot=float(spot), tape=round(tape, 5),
                   tape_signed=round(signed, 5))
        self.state.event("tape", id=lot["id"], symbol=lot["symbol"], spot=float(spot), prev_close=pc,
                         day=f"{tape*100:+.2f}%", signed=f"{signed*100:+.2f}%", side=tape_side(signed))
        return True

    def _runup_at_print(self, lot: dict, now: datetime) -> bool:
        """The underlying's last 30 minutes into the print and where it sat in the day's
        range, kept on the lot and logged ("add the logging", 2026-12-06). A log, never a
        gate: on the 34 0-1 dte calls >= $1M of 2026, 4 of the 5 worst came after a run-up
        over 0.5 % (-7.3 % a lot vs +16.4 %), but on 87 other calls it was +0.1 vs +0.9,
        and the cut was picked after looking. IEX minute bars from the open; the spot is
        the print's own. True when measured."""
        spot = lot.get("tape_spot") or lot.get("signal_spot")
        try:
            t_print = datetime.fromisoformat(lot["signal_ts"]).astimezone(ET)
        except (KeyError, ValueError, TypeError):
            return False
        open_ = t_print.replace(hour=9, minute=30, second=0, microsecond=0)
        if not spot or t_print <= open_:
            return False
        try:
            bars = self.api.minute_bars(lot["ticker"], int((now - open_).total_seconds() // 60) + 2)
        except TraderError as exc:
            print(f"  run-up: not measured for {name_of(lot)} ({exc})", file=sys.stderr)
            return False
        day = [b for b in bars if open_ <= datetime.fromisoformat(b["t"].replace("Z", "+00:00")) <= t_print]
        if not day:
            return False
        cut = t_print - timedelta(minutes=30)
        before = [b for b in day if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) <= cut]
        hi, lo = max(float(b["h"]) for b in day), min(float(b["l"]) for b in day)
        hi, lo = max(hi, float(spot)), min(lo, float(spot))
        runup = float(spot) / float(before[-1]["c"]) - 1 if before else None
        pos = (float(spot) - lo) / (hi - lo) if hi > lo else None
        lot.update(runup_30m=None if runup is None else round(runup, 5),
                   range_pos=None if pos is None else round(pos, 3))
        self.state.event("runup", id=lot["id"], symbol=lot["symbol"],
                         runup_30m=None if runup is None else f"{runup*100:+.2f}%",
                         range_pos=None if pos is None else f"{pos*100:.0f}%",
                         flag=runup is not None and runup > RUNUP_FLAG)
        return True

    def _tape_note(self, lot: dict) -> str:
        """The channel's tape clause on the bought line."""
        if lot.get("tape") is None:
            return ""
        side = tape_side(lot["tape_signed"])
        if side == "flat":
            return f" · tape: {lot['ticker']} flat on the day"
        return (f" · tape: {lot['ticker']} {lot['tape']*100:+.1f}% on the day, "
                f"{side} the {lot['right'].lower()}")

    def backfill_tape(self) -> int:
        """Lots from before the tape was logged get it once, at start-up, from the same
        daily bars (print spot / close before the entry session). Returns how many."""
        n = 0
        ledgers: dict[str, dict[str, float | None]] = {}
        for lot in self.state.lots.values():
            if "tape" in lot or not lot.get("entry_session"):
                continue
            sess = lot["entry_session"]
            if not lot.get("signal_spot"):
                # lots from before signal_spot was kept: the session's ledger still has the print
                if sess not in ledgers:
                    try:
                        ledgers[sess] = {r["id"]: r.get("stockPrice") for r in read_ledger(sess, self.alert_dir)}
                    except Exception:  # noqa: BLE001 — no ledger, or a half-written one: no spot from it
                        ledgers[sess] = {}
                lot["signal_spot"] = ledgers[sess].get(lot["id"])
            if self._tape_at_print(lot, sess, live=False):
                n += 1
            lot.setdefault("tape", None)
            lot.setdefault("tape_signed", None)
        return n

    def _measure(self, lot: dict, bid: float, ask: float, first: bool = False) -> float | None:
        """Mid against the sweep's own fill. None when the print carries no price."""
        mid = (bid + ask) / 2 if bid > 0 else ask
        ps = lot.get("signal_price")
        gap = None if not ps or ps <= 0 else mid / float(ps) - 1
        if first:
            lot["mid_first"], lot["gap_first"] = round(mid, 2), gap
        lot["mid_entry"], lot["gap_entry"] = round(mid, 2), gap
        return gap

    def _enter(self, lot: dict, now: datetime, session: str, bid: float, ask: float,
               gap: float | None) -> None:
        scale = 1.0 if gap is None else gap_scale(gap, self.gap_full, self.gap_wait)
        acct = self.api.account()
        equity = float(acct.get("equity") or 0)
        auto = lot["route"] == "AUTO"
        spread = spread_of(bid, ask)
        # 2026-11-23: on a 2-4 % spread rest at the mid for ENTRY_TIMEOUT (half the spread
        # back on two thirds of fills); under 2 % a mid limit only fills on dips, so cross
        style = ("mid" if (auto and self.mid_min is not None and spread is not None
                           and spread >= self.mid_min) else "cross")
        limit = mid_limit(bid, ask, lot["penny"]) if style == "mid" else None
        kelly = dict(self.kelly)
        if auto and self.auto_frac is not None:
            call = lot["right"] == "CALL" and self.auto_call_frac is not None
            kelly["frac"] = self.auto_call_frac if call else self.auto_frac
        qty = kelly_contracts(equity, limit if limit else ask, scale=scale, **kelly)
        cost = qty * (limit if limit else entry_limit(ask, lot["penny"])) * 100
        bp = float(acct.get("options_buying_power") or 0)
        lot.update(scale=round(scale, 3), size=qty, kelly_equity=equity,
                   spread_entry=spread, entry_style=style,
                   waited_s=int((now - datetime.fromisoformat(lot["first_seen"])).total_seconds()))
        if bp < cost:
            lot["status"] = "skipped"
            why = f"options buying power ${bp:,.0f} < ${cost:,.0f} for {qty}"
            self.state.event("skip", id=lot["id"], print=name_of(lot), session=session, why=why)
            self.say(f"⏭️ paper · {name_of(lot)} · skipped: {why}", thread=lot)
            return
        lot["status"] = "pending"
        self.state.event("size", id=lot["id"], symbol=lot["symbol"], gap=None if gap is None
                         else f"{gap*100:+.1f}%", scale=lot["scale"], qty=qty,
                         spread=None if spread is None else f"{spread*100:.1f}%", style=style,
                         limit=limit, waited=f"{lot['waited_s']}s")
        try:
            self.buy(lot, qty, "in", now, limit=limit)
        except TraderError as exc:
            lot["status"] = "skipped"
            self.state.event("skip", id=lot["id"], print=name_of(lot), why=str(exc), session=session)
            self.say(f"⏭️ paper · {name_of(lot)} · skipped: the buy order was refused ({str(exc)[:160]})", thread=lot)
        if self.dry_run:
            lot["status"] = "dry"

    def _check_waiting(self, lot: dict, now: datetime, session: str) -> None:
        age = (now - datetime.fromisoformat(lot["signal_ts"])).total_seconds()
        if age > STALE_SECONDS or hhmm(now) > lot["last_entry"]:
            lot["status"] = "skipped"
            if lot.get("wait_on") == "spread":
                sp = lot.get("spread_last")
                why = (f"spread never came under {self.spread_max*100:g}% of mid in {age/60:.0f} min "
                       f"(last {'no bid' if sp is None else f'{sp*100:.1f}%'})")
            else:
                why = (f"mid never came within {self.gap_wait*100:.0f}% of the print in "
                       f"{age/60:.0f} min (last gap {lot['gap_entry']*100:+.1f}%)")
            self.state.event("skip", id=lot["id"], print=name_of(lot), why=why, session=session)
            self.say(f"⏳ paper · {name_of(lot)} · dropped: {why}", thread=lot)
            return
        q = self.api.quote(lot["symbol"]) or {}
        bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
        if ask <= 0:
            return
        self._tape(lot, bid, ask, now, "entry")
        gap = self._measure(lot, bid, ask)
        if self._wait_on(lot, spread_of(bid, ask), gap):
            return
        self._enter(lot, now, session, bid, ask, gap)

    # -- lot management -------------------------------------------------------
    def manage(self, now: datetime, session: str) -> None:
        for lot in self.state.waiting_lots():
            try:
                self._check_waiting(lot, now, session)
            except TraderError as exc:
                print(f"  {name_of(lot)}: {exc}", file=sys.stderr)
        lots = self.state.live_lots()
        if not lots:
            return
        positions = self.api.positions()
        for lot in lots:
            try:
                if lot.get("buy_order"):
                    self._check_buy(lot, now, session)
                if (lot.get("exit_request") and lot["status"] == "open"
                        and not lot.get("buy_order") and not lot.get("sell_order")):
                    # Exit was pressed while the entry rested; the cancel has settled
                    req = lot.pop("exit_request")
                    if lot["qty"] > 0:
                        self.sell(lot, lot["qty"], req["why"], now)
                        self.say(f"🔘 paper · {name_of(lot)}: {lot['qty']} filled before the cancel, "
                                 f"selling it · {req['why']}", thread=lot)
                if lot.get("sell_order"):
                    self._check_sell(lot, now, session)
                if lot["status"] == "open" and not lot.get("sell_order"):
                    self._rules(lot, now, session, positions)
            except TraderError as exc:
                print(f"  {name_of(lot)}: {exc}", file=sys.stderr)

    def _check_buy(self, lot: dict, now: datetime, session: str) -> None:
        bo = lot["buy_order"]
        o = self.api.order(bo["id"]) or {}
        filled = int(float(o.get("filled_qty") or 0))
        status = o.get("status", "?")
        age = (now - datetime.fromisoformat(bo["submitted"])).total_seconds()
        done = status in ("filled", "canceled", "expired", "rejected")
        if not done and age > ENTRY_TIMEOUT:
            self.api.cancel(bo["id"])
            self.state.event("buy_cancelled", id=lot["id"], leg=bo["leg"], filled=filled,
                             age=f"{age:.0f}s")
            done = True
        if not done:
            try:
                q = self.api.quote(lot["symbol"]) or {}
                self._tape(lot, float(q.get("bp") or 0), float(q.get("ap") or 0), now, "entry")
            except TraderError:
                pass
            return
        lot["buy_order"] = None
        if self.book is not None:
            # a few seconds past BOOK_AFTER so the report always has a sample at the mark
            self.book.follow(lot, now + timedelta(seconds=BOOK_AFTER + 5 if filled else 30),
                             "after_fill" if filled else "unfilled", filled or bo["qty"])
        if filled:
            price = float(o.get("filled_avg_price") or bo["limit"])
            rec = self._exec(lot, "buy", bo, filled, price, now, o)
            lot["fills"].append({"leg": bo["leg"], "side": "buy", "qty": filled,
                                 "price": price, "session": session, "order": bo.get("id")})
            lot["qty"] += filled
            if lot["status"] == "pending":
                lot["status"] = "open"
                lot["entry_price"] = price
                lot["size"] = filled
                lot["opened_at"] = now.isoformat()
                ps = lot.get("signal_price")
                lot["fill_gap"] = None if not ps else price / float(ps) - 1
                self._set_target(lot, price)
            self.state.event("buy_filled", id=lot["id"], leg=bo["leg"], symbol=lot["symbol"],
                             qty=filled, price=price, position=lot["qty"])
            cap_note = ""
            if bo["leg"] == "in":
                try:
                    cap_note = self._shadow_cap(lot, filled, price)
                except Exception as exc:  # noqa: BLE001 — a log, never allowed to stop a fill
                    print(f"  cost cap for {name_of(lot)}: {exc}", file=sys.stderr)
            verb = "bought" if bo["leg"] == "in" else f"added {bo['leg']}:"
            if bo["leg"] == "in" and lot["route"] == "AUTO" and lot.get("target_pct") is not None:
                tgt = lot["target_pct"]
                sig = lot.get("sigma_1h")
                gap_note_t = (f" · target +{tgt*100:.1f}% ({lot.get('target_z') or self.z:g}σ, σ1h {sig*100:.0f}%, {lot['target_basis']})"
                              if lot["target_basis"] != "fixed" else f" · target +{tgt*100:.1f}% (fixed, no σ)")
            else:
                gap_note_t = ""
            gap_note = ""
            if bo["leg"] == "in" and lot.get("fill_gap") is not None:
                gap_note = (f" · sweep paid {lot['signal_price']:.2f}, we paid "
                            f"{lot['fill_gap']*100:+.1f}% · scale {lot['scale']:.2f}"
                            + (f" after {lot['waited_s']//60} min wait" if lot["waited_s"] > 90 else ""))
                if lot.get("spread_entry") is not None:
                    gap_note += (f" · spread {lot['spread_entry']*100:.1f}%, "
                                 + ("rested at the mid" if lot.get("entry_style") == "mid" else "crossed"))
            self.say_lot(lot, f"📄 paper · {verb} {filled} {name_of(lot)} @ {price:.2f} "
                              f"(${filled*price*100:,.0f}) · *{lot['route']}* · signal "
                              f"{lot['signal_side']} ${lot['signal_premium']/1e6:.1f}M at "
                              f"{lot['signal_ts'][11:16]}{gap_note}{gap_note_t}"
                              f"{self._tape_note(lot) if bo['leg'] == 'in' else ''}{self._exec_note(lot, rec)}"
                              f"{cap_note}")
        elif lot["status"] == "pending":
            lot["status"] = "skipped"
            lot.pop("exit_request", None)
            self.state.event("entry_dead", id=lot["id"], symbol=lot["symbol"], status=status)

    def _check_sell(self, lot: dict, now: datetime, session: str) -> None:
        so = lot["sell_order"]
        o = self.api.order(so["id"]) or {}
        filled = int(float(o.get("filled_qty") or 0))
        status = o.get("status", "?")
        age = (now - datetime.fromisoformat(so["submitted"])).total_seconds()
        if status == "filled":
            self._sold(lot, so, filled, float(o.get("filled_avg_price") or 0), session, now, o)
            return
        dead = status in ("canceled", "expired", "rejected")
        if not dead and so["limit"] and age > EXIT_FALLBACK:
            self.api.cancel(so["id"])
            dead = True
        if not dead:
            return
        if filled:
            self._sold(lot, so, filled, float(o.get("filled_avg_price") or 0), session, now, o)
        remaining = so["qty"] - filled
        lot["sell_order"] = None
        if remaining > 0 and lot["status"] == "open":
            self.state.event("sell_market", id=lot["id"], symbol=lot["symbol"], qty=remaining,
                             why=so["why"])
            self.sell(lot, remaining, so["why"], now, market=True)

    def _book_sell(self, lot: dict, leg: str, qty: int, price: float, session: str, why: str,
                   order: str | None = None) -> tuple[float, float, float]:
        """Record one sell fill on the lot and close the lot when nothing is left. Returns
        the fill's P&L in dollars, its return on the blended entry, and that entry."""
        rec = {"leg": leg, "side": "sell", "qty": qty, "price": price, "session": session, "why": why}
        if order:
            rec["order"] = order
        lot["fills"].append(rec)
        lot["qty"] -= qty
        bought = [f for f in lot["fills"] if f["side"] == "buy"]
        avg = sum(f["qty"] * f["price"] for f in bought) / max(1, sum(f["qty"] for f in bought))
        pnl = (price - avg) * qty * 100
        pct = (price / avg - 1) * 100 if avg else 0.0
        if lot["qty"] <= 0:
            lot["status"] = "closed"
            lot["exit_session"] = session
            lot["pnl"] = lot_pnl(lot)
        return pnl, pct, avg

    def _sold(self, lot: dict, so: dict, qty: int, price: float, session: str,
              now: datetime | None = None, o: dict | None = None) -> None:
        rec = self._exec(lot, "sell", so, qty, price, now or datetime.now(ET), o)
        lot["sell_order"] = None
        held = held_of(lot)
        if qty > held:
            # never book more than the lot bought: the rest of the fill was not the lot's
            self.state.event("oversold", id=lot["id"], symbol=lot["symbol"], filled=qty, lot=held,
                             price=price, why="sell filled more than the lot held; booked the lot's share")
            self.say(f"⚠️ paper · {name_of(lot)}: sell filled {qty} but the lot held {held} — "
                     f"booking {held}", thread=lot)
            qty = held
        if qty <= 0:
            return
        pnl, pct, avg = self._book_sell(lot, so["leg"], qty, price, session, so["why"], so.get("id"))
        left = f" · {lot['qty']} left" if lot["qty"] > 0 else " · flat"
        self.state.event("sell_filled", id=lot["id"], symbol=lot["symbol"], qty=qty,
                         price=price, pnl=f"{pnl:+,.0f}", why=so["why"], left=lot["qty"])
        self.say(f"📄 paper · sold {qty} {name_of(lot)} @ {price:.2f} · {pnl:+,.0f} "
                 f"({pct:+.0f}% vs {avg:.2f}) · {so['why']}{left}"
                 + (f" · lot P&L {lot['pnl']:+,.0f}" if lot["status"] == "closed" else "")
                 + self._exec_note(lot, rec), thread=lot)
        if lot["status"] == "closed":
            self._retire_buttons(lot, f"closed · lot P&L {lot['pnl']:+,.0f} · {so['why']}")

    def _set_target(self, lot: dict, price: float) -> None:
        """Fix the AUTO target at the fill: snapshot IV/delta and live spot first,
        the print's values second, the flat fallback last."""
        iv = delta = spot = None
        basis = "snapshot"
        try:
            snap = self.api.option_snapshots([lot["symbol"]]).get(lot["symbol"]) or {}
            iv = snap.get("impliedVolatility")
            delta = (snap.get("greeks") or {}).get("delta")
            spot = self.api.stock_spots([lot["ticker"]]).get(lot["ticker"])
        except TraderError as exc:
            print(f"  snapshot for {lot['symbol']}: {exc}", file=sys.stderr)
        sig = sigma_1h(spot, iv, delta, price)
        if sig is None:
            basis = "print"
            sig = sigma_1h(lot.get("signal_spot"), lot.get("signal_iv"), lot.get("signal_delta"), price)
        short_call = (lot["route"] == "AUTO" and lot["right"] == "CALL"
                      and float(lot.get("dte") or 99) < SHORT_CALL_DTE)
        z = SHORT_CALL_Z if short_call else self.z
        tgt, kind = auto_target(sig, z)
        band, _ = auto_target(sig, self.z)  # the band keeps the 0.2σ unit whatever the target
        w = float(lot.get("window_h") or 1.0)
        if w != 1.0:
            tgt = tgt * math.sqrt(w)        # the expected move over the window, not over one hour
            band = band * math.sqrt(w)
        lot["sigma_1h"] = sig
        lot["target_pct"] = tgt
        lot["band_pct"] = band
        lot["target_z"] = z if kind == "sigma" else None
        lot["target_basis"] = basis if kind == "sigma" else "fixed"
        if kind == "sigma":
            try:
                self._iv_rv(lot, iv if basis == "snapshot" else lot.get("signal_iv"), tgt)
            except Exception as exc:  # noqa: BLE001 — a log, never allowed to stop a fill
                print(f"  iv/rv for {name_of(lot)}: {exc}", file=sys.stderr)
        self.state.event("target", id=lot["id"], symbol=lot["symbol"], basis=lot["target_basis"],
                         sigma_1h=None if sig is None else f"{sig*100:.1f}%", target=f"{tgt*100:.2f}%",
                         z=lot["target_z"], window=f"{w:g}h")
        if short_call and kind == "sigma":
            k = dict(self.kelly, frac=SHADOW_KELLY)
            q2 = kelly_contracts(float(lot.get("kelly_equity") or 0), price,
                                 scale=float(lot.get("scale") or 1.0), **k)
            lot["shadow"] = {"z": SHADOW_Z, "target_pct": tgt * SHADOW_Z / z, "status": "open",
                             "kelly": SHADOW_KELLY, "qty_kelly": q2, "cost_kelly": round(q2 * price * 100, 2)}

    def _track(self, lot: dict, gain: float, now: datetime) -> None:
        """The best bid-based gain seen during the hold, so any target can be
        replayed exactly later instead of guessed from trade bars."""
        if lot.get("max_gain") is None or gain > lot["max_gain"]:
            lot["max_gain"] = round(gain, 5)
            lot["max_gain_at"] = now.isoformat(timespec="seconds")
        if lot.get("min_gain") is None or gain < lot["min_gain"]:
            lot["min_gain"] = round(gain, 5)
            lot["min_gain_at"] = now.isoformat(timespec="seconds")

    # -- what the account did without us ---------------------------------------
    def _reconcile_due(self, lot: dict, now: datetime) -> bool:
        """Read the account's fills for a lot at most once a minute: a lot whose position
        is gone for good (expired) would otherwise ask on every poll until written off."""
        last = lot.get("reconciled_at")
        if last and (now - datetime.fromisoformat(last)).total_seconds() < RECONCILE_EVERY:
            return False
        lot["reconciled_at"] = now.isoformat(timespec="seconds")
        return True

    def _reconcile(self, lot: dict, session: str, now: datetime) -> list[dict]:
        """Book what the account did to this lot that the state never saw: a fill of ours
        lost between the fill and the save (the 2026-11-23 crash loop), and sells made by
        hand — in the Alpaca UI, or by any order without our client id (found 2026-11-27:
        MU 620C was hand-sold +$10 and booked -4,320 at expiry). A hand sell closes what
        the signal bought, oldest first and no more than that; a hand buy is the account's
        own trade and is counted, not booked. Returns the fills booked."""
        was_open = lot["status"] == "open"
        since = lot.get("first_seen") or lot.get("opened_at") or lot.get("signal_ts")
        orders = self.api.fills(lot["symbol"], utc_iso(since))
        known_legs = {f["leg"] for f in lot["fills"]}
        known_ids = {f.get("order") for f in lot["fills"] if f.get("order")}
        booked: list[dict] = []
        hand_buys = 0
        for o in orders:
            if o.get("id") in known_ids:
                continue
            qty, price = int(float(o["filled_qty"])), float(o.get("filled_avg_price") or 0)
            at = parse_ts(o.get("filled_at")) or parse_ts(o.get("submitted_at")) or now
            when = at.astimezone(ET)
            fill_session = when.strftime("%Y-%m-%d")
            cid = o.get("client_order_id") or ""
            ours = cid.startswith(CLIENT_PREFIX + "-")
            if ours and not cid.startswith(client_id(lot["id"], "")):
                continue                # another lot's order on the same contract: its fill, not ours
            if ours:
                leg = cid.split("-", 2)[-1]
                if leg in known_legs:
                    continue
                known_legs.add(leg)
                if o["side"] == "buy":
                    rec = {"leg": leg, "side": "buy", "qty": qty, "price": price,
                           "session": fill_session, "order": o.get("id")}
                    lot["fills"].append(rec)
                    booked.append(rec)
                    self.state.event("fill_recovered", id=lot["id"], symbol=lot["symbol"], leg=leg,
                                     side="buy", qty=qty, price=price, session=fill_session)
                    continue
                why = f"{leg} fill found on the account, lost from the state"
            else:
                if o["side"] == "buy":
                    hand_buys += qty
                    continue
                leg, why = "hand", "sold by hand"
            held = held_of(lot)
            n = min(qty, held)
            if n <= 0:
                continue
            lot["qty"] = held
            pnl, pct, avg = self._book_sell(lot, leg, n, price, fill_session, why, o.get("id"))
            rec = lot["fills"][-1]
            rec["at"] = when.isoformat(timespec="seconds")
            booked.append(rec)
            self.state.event("hand_exit" if not ours else "fill_recovered", id=lot["id"],
                             symbol=lot["symbol"], leg=leg, side="sell", qty=n, price=price,
                             session=fill_session, pnl=f"{pnl:+,.0f}", left=lot["qty"], order=o.get("id"))
            stamp = f"{when:%H:%M}" if fill_session == session else f"{when:%m-%d %H:%M}"
            left = f" · {lot['qty']} left" if lot["qty"] > 0 else " · flat"
            self.say(f"📄 paper · sold {n} {name_of(lot)} @ {price:.2f} · {pnl:+,.0f} "
                     f"({pct:+.0f}% vs {avg:.2f}) · {why} at {stamp}{left}"
                     + (f" · lot P&L {lot['pnl']:+,.0f}" if lot["status"] == "closed" else "")
                     + " · booked from the account's fills", thread=lot)
            if lot["status"] == "closed" and was_open:
                self._retire_buttons(lot, f"closed · lot P&L {lot['pnl']:+,.0f} · {why}")
                if lot["exit_session"] < session:
                    # that session's summary has already gone out without this fill
                    self._vol_log_adjust(lot["exit_session"], lot["pnl"])
                was_open = False
        if hand_buys:
            self.state.event("hand_buy", id=lot["id"], symbol=lot["symbol"], qty=hand_buys,
                             why="bought by hand on the lot's contract: the account's trade, not the lot's")
        return booked

    def _vol_log_adjust(self, session: str | None, delta: float) -> None:
        """Move realised P&L into a past session's vol_log row, when that session has one:
        the summary that wrote it did not know about this fill."""
        row = (self.state.meta.get("vol_log") or {}).get(session or "")
        if not row or not delta:
            return
        for k in ("realised", "day"):
            row[k] = round(float(row.get(k) or 0) + delta, 2)

    def reconcile_book(self, now: datetime) -> int:
        """At start-up: every open lot with no position on the account, and every lot
        written off at expiry with no sell fill, gets the account's fills booked. The
        lots hand-exited before 2026-12-02 repair themselves this way. Returns how many
        lots changed."""
        session = now.strftime("%Y-%m-%d")
        positions = self.api.positions()
        n = 0
        for lot in list(self.state.lots.values()):
            open_gone = lot["status"] == "open" and lot["symbol"] not in positions
            written_off = (lot["status"] == "closed" and bool(lot["fills"])
                           and not any(f["side"] == "sell" for f in lot["fills"]))
            if not (open_gone or written_off):
                continue
            was = float(lot.get("pnl") or 0) if written_off else None
            old_exit = lot.get("exit_session") if written_off else None
            try:
                booked = self._reconcile(lot, session, now)
            except TraderError as exc:
                print(f"  {name_of(lot)}: fills not read ({exc})", file=sys.stderr)
                continue
            if not booked:
                continue
            n += 1
            if written_off:
                lot["pnl"] = lot_pnl(lot)
                sells = [f for f in lot["fills"] if f["side"] == "sell"]
                if sells:
                    lot["exit_session"] = sells[-1]["session"]
                self._vol_log_adjust(old_exit, -was)
                if lot["exit_session"] < session:
                    self._vol_log_adjust(lot["exit_session"], lot["pnl"])
                self.state.event("rebooked", id=lot["id"], symbol=lot["symbol"], was=f"{was:+,.0f}",
                                 pnl=f"{lot['pnl']:+,.0f}", exit_session=lot["exit_session"])
                self.say(f"📄 paper · {name_of(lot)} rebooked · lot P&L {lot['pnl']:+,.0f}, was "
                         f"{was:+,.0f} written off at expiry · the account's fills say otherwise", thread=lot)
        return n

    # -- the rules ------------------------------------------------------------
    def _rules(self, lot: dict, now: datetime, session: str, positions: dict) -> None:
        pos = positions.get(lot["symbol"])
        if pos is None:
            # nothing on the account: sold by hand, a fill of ours the state lost, or expired
            if self._reconcile_due(lot, now):
                try:
                    self._reconcile(lot, session, now)
                except TraderError as exc:
                    print(f"  {name_of(lot)}: fills not read ({exc})", file=sys.stderr)
                if lot["status"] == "closed":
                    return
            if session > lot["expiry"] or lot["qty"] <= 0:
                lot["status"] = "closed"
                lot["exit_session"] = session
                lot["pnl"] = lot_pnl(lot)
                self.state.event("gone", id=lot["id"], symbol=lot["symbol"],
                                 why="no position and no unbooked fill on the account: expired")
                self._retire_buttons(lot, f"closed · no position on the account · lot P&L {lot['pnl']:+,.0f}")
            return
        acct = int(float(pos["qty"]))
        mismatch = acct < held_of(lot) or (acct > held_of(lot) and not lot.get("buy_order")
                                           and lot.get("extra_seen") != acct)
        if mismatch and self._reconcile_due(lot, now):
            # fewer on the account than our fills say: part of the lot was sold outside the book;
            # more: a fill of ours the state lost (an add resting is not read: its fill is booked
            # by _check_buy, and reading it here as well would count it twice)
            try:
                self._reconcile(lot, session, now)
            except TraderError as exc:
                print(f"  {name_of(lot)}: fills not read ({exc})", file=sys.stderr)
            if lot["status"] == "closed":
                return
        qty = self._owned(lot, acct, session)
        lot["qty"] = qty
        if qty <= 0:
            return
        try:
            q = self.api.quote(lot["symbol"]) or {}
        except TraderError:
            q = {}
        self._tape(lot, float(q.get("bp") or 0), float(q.get("ap") or 0), now, "hold")
        gain = self.gain(lot, pos, q)
        self._track(lot, gain, now)
        clock = hhmm(now)
        if lot["route"] == "AUTO":
            try:
                self._shadow_exits(lot, qty, gain, q, now)
            except Exception as exc:  # noqa: BLE001 — a log, never allowed to touch the rules below
                print(f"  shadow exits for {name_of(lot)}: {exc}", file=sys.stderr)

        # the one rule both routes share: never carry an option through expiry
        if session >= lot["expiry"] and clock >= EXPIRY_EXIT_TIME:
            return self.sell(lot, qty, "expiry day", now)
        if lot["route"] == "ISO":
            ex = self.earnings_for(lot["ticker"], now, lot["expiry"])
            if ex is not None and now >= ex["deadline"]:
                return self.sell(lot, qty, f"{earnings_words(ex)}: out before the report", now)
        if lot["route"] == "ISO":
            self._iso(lot, qty, gain, now, session, clock)
        else:
            self._auto(lot, qty, gain, now, clock)

    def _owned(self, lot: dict, acct: int, session: str) -> int:
        """Contracts this lot may sell: what the account holds, never more than the lot's own
        fills bought less sold. On 2026-12-07 MU 662.5C bought 1, the account held 2, the
        lot took the account's 2 and sold them: +4,010 booked for a +205 trade. Whatever
        the account holds beyond the lot's fills belongs to something else (another lot,
        a hand trade, another strategy) and is left alone; the channel hears once."""
        held = held_of(lot)
        own = max(0, min(acct, held))
        if acct > held and not lot.get("buy_order"):     # an add resting: its fill is on the way
            if lot.get("extra_seen") != acct:
                lot["extra_seen"] = acct
                self.state.event("position_extra", id=lot["id"], symbol=lot["symbol"], account=acct,
                                 lot=held, why="the account holds more than the lot bought: not ours, not sold")
                self.say(f"⚠️ paper · {name_of(lot)}: the account holds {acct}, this lot's own fills "
                         f"{held} · managing {own}, the other {acct - own} is left alone", thread=lot)
        elif lot.get("extra_seen") is not None:
            lot["extra_seen"] = None
        return own

    def _shadow_exits(self, lot: dict, qty: int, gain: float, q: dict, now: datetime) -> None:
        """The shadow stop and the shadow time exit, logged and never traded (see SHADOW_STOP_X).
        Each fires at most once a lot, records the bid, the gain and the dollars it would have
        booked on the contracts held, and says so under the alert. Runs on the quote the rules
        already read: no extra call to the broker."""
        bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
        avg = avg_entry(lot)
        if bid <= 0 or avg <= 0 or not lot.get("opened_at") or lot.get("target_pct") is None:
            return
        spread = spread_of(bid, ask)
        opened = datetime.fromisoformat(lot["opened_at"])
        mins = round((now - opened).total_seconds() / 60, 1)
        at = now.isoformat(timespec="seconds")

        st = lot.get("shadow_stop")
        if st is None:
            st = lot["shadow_stop"] = {"x": SHADOW_STOP_X, "pct": round(SHADOW_STOP_X * float(lot["target_pct"]), 5),
                                       "status": "watching", "below": 0, "below_since": None}
        wide = self.spread_max if self.spread_max is not None else SPREAD_MAX
        if st["status"] == "watching" and spread is not None and spread <= wide:
            if gain <= -st["pct"]:
                st["below"] += 1
                st["below_since"] = st["below_since"] or at
                held_s = (now - datetime.fromisoformat(st["below_since"])).total_seconds()
                if st["below"] >= SHADOW_STOP_CHECKS and held_s >= SHADOW_STOP_HOLD_S:
                    pnl = round((bid - avg) * qty * 100, 2)
                    st.update(status="fired", at=at, minutes=mins, bid=bid, gain=round(gain, 5),
                              qty=qty, pnl=pnl)
                    self.state.event("shadow_stop", id=lot["id"], symbol=lot["symbol"], bid=bid,
                                     gain=f"{gain*100:+.1f}%", stop=f"-{st['pct']*100:.1f}%",
                                     qty=qty, pnl=f"{pnl:+,.0f}", minutes=mins)
                    self.say(f"🔸 paper · shadow stop · {name_of(lot)} · would have sold {qty} at "
                             f"{bid:.2f} ({gain*100:+.1f}%, stop -{st['pct']*100:.1f}% = "
                             f"{SHADOW_STOP_X:g}x target) at {hhmm(now)} → {pnl:+,.0f} · not traded",
                             thread=lot)
            else:
                st["below"], st["below_since"] = 0, None

        te = lot.get("shadow_time")
        w = float(lot.get("window_h") or 1.0)
        half = timedelta(hours=w * SHADOW_TIME_FRAC)
        if te is None and now - opened >= half + timedelta(minutes=10):
            # halfway passed while nobody watched (a lot open across the deploy, a restart):
            # the bid now is not the bid then, so it is recorded as missed, not guessed
            lot["shadow_time"] = {"frac": SHADOW_TIME_FRAC, "missed": True, "at": at}
        elif te is None and now - opened >= half:
            pnl = round((bid - avg) * qty * 100, 2)
            lot["shadow_time"] = {"frac": SHADOW_TIME_FRAC, "at": at, "minutes": mins, "bid": bid,
                                  "gain": round(gain, 5), "qty": qty, "pnl": pnl}
            self.state.event("shadow_time", id=lot["id"], symbol=lot["symbol"], bid=bid,
                             gain=f"{gain*100:+.1f}%", qty=qty, pnl=f"{pnl:+,.0f}", minutes=mins)
            self.say(f"⏱ paper · shadow time exit · {name_of(lot)} · halfway ({w * SHADOW_TIME_FRAC * 60:.0f} min), "
                     f"no target yet: would have sold {qty} at {bid:.2f} ({gain*100:+.1f}%) → {pnl:+,.0f} "
                     f"· not traded", thread=lot)

    def _shadow_cap(self, lot: dict, filled: int, price: float) -> str:
        """At an AUTO entry fill: the contracts SHADOW_CAP dollars would have bought, logged.
        Returns the note for the bought line (empty when the cap does not bind)."""
        cost = filled * price * 100
        if lot.get("route") != "AUTO" or price <= 0 or cost <= SHADOW_CAP:
            return ""
        cap_qty = max(1, int(SHADOW_CAP // (price * 100)))
        if cap_qty >= filled:
            return ""
        lot["shadow_cap"] = {"cap": SHADOW_CAP, "qty": cap_qty, "of": filled, "cost": round(cost, 2)}
        self.state.event("shadow_cap", id=lot["id"], symbol=lot["symbol"], cap=SHADOW_CAP,
                         qty=cap_qty, of=filled, cost=f"{cost:,.0f}")
        return f" · cost cap ${SHADOW_CAP:,.0f}: would have bought {cap_qty}, not {filled} (logged only)"

    def gain(self, lot: dict, pos: dict, q: dict | None = None) -> float:
        """The lot's gain as the **bid** against the blended entry: what a sale
        would fetch now, not what the last print said. Alpaca marks an option
        position at its last trade, and on 2026-11-16 AMZN 250C traded 17 times
        all day: the mark sat still while the quote moved through two exit
        levels. Falls back to the account's own unrealized_plpc only when there
        is no bid."""
        avg = float(pos.get("avg_entry_price") or 0)
        if q is None:
            try:
                q = self.api.quote(lot["symbol"]) or {}
            except TraderError:
                q = {}
        bid = float(q.get("bp") or 0)
        if bid > 0 and avg > 0:
            return bid / avg - 1
        return float(pos.get("unrealized_plpc") or 0)

    def _iso(self, lot: dict, qty: int, gain: float, now: datetime, session: str,
             clock: str) -> None:
        if lot["stage"] == 0 and gain >= ISO_TRIM_1:
            lot["stage"] = 1
            return self.sell(lot, half(qty), f"+{gain*100:.0f}%, first trim at +20%", now)
        if lot["stage"] == 1 and gain >= ISO_TRIM_2:
            lot["stage"] = 2
            return self.sell(lot, half(qty), f"+{gain*100:.0f}%, second trim at +40%", now)
        if lot["stage"] >= 1 and gain < ISO_GIVEBACK:
            return self.sell(lot, qty, f"gave back to {gain*100:+.0f}% after trimming", now)
        if (clock >= ADD_TIME and gain <= ADD_DRAWDOWN and lot["adds"] < MAX_ADDS
                and lot.get("last_add") != session and session < lot["expiry"]):
            lot["adds"] += 1
            lot["last_add"] = session
            self.state.event("add", id=lot["id"], symbol=lot["symbol"], gain=f"{gain*100:+.0f}%",
                             n=lot["adds"])
            self.buy(lot, lot["size"], f"add{lot['adds']}", now)

    def _shadow(self, lot: dict, gain: float, now: datetime) -> None:
        """The other target, logged and never traded: same bid gain, same band and
        same 15:50 close as the live lot, only the target differs. The live 0-1 dte
        call sells at 0.3σ and the shadow is the old 0.2σ; each lot records both
        z's, so the report reads either order. It
        keeps watching the quote after the live lot sells, so the two exits can be
        compared lot by lot (`shadow` subcommand)."""
        sh = lot.get("shadow")
        if not sh or sh["status"] != "open":
            return
        if sh.get("max_gain") is None or gain > sh["max_gain"]:
            sh["max_gain"] = round(gain, 5)
        w = float(lot.get("window_h") or 1.0)
        why = None
        if gain >= sh["target_pct"]:
            why = "target"
        elif hhmm(now) >= AUTO_EOD:
            why = "eod"
        elif now - datetime.fromisoformat(lot["opened_at"]) >= timedelta(hours=w):
            if gain <= -stop_band(lot.get("band_pct", lot.get("target_pct", AUTO_TARGET)), hours_left(now)):
                why = "band"
        if why is None:
            return
        sh.update(status="closed", why=why, gain=round(gain, 5), at=now.isoformat(timespec="seconds"),
                  minutes=round((now - datetime.fromisoformat(lot["opened_at"])).total_seconds() / 60, 1))
        if sh.get("cost_kelly"):
            sh["pnl_kelly"] = round(sh["cost_kelly"] * gain, 2)
        self.state.event("shadow", id=lot["id"], symbol=lot["symbol"], z=sh["z"], why=why,
                         gain=f"{gain*100:+.1f}%", target=f"{sh['target_pct']*100:.1f}%",
                         live_open=lot["status"] == "open",
                         kelly2x=None if not sh.get("qty_kelly") else
                         f"{sh['qty_kelly']} for ${sh['cost_kelly']:,.0f}, {sh['pnl_kelly']:+,.0f}")

    def track_shadows(self, now: datetime, session: str) -> None:
        """Shadows whose live lot has already sold: keep reading the bid against the
        entry until the 0.3σ target, the band or 15:50. A shadow left over from an
        earlier session (the trader was down at 15:50) closes as 'lost', with no gain."""
        for lot in self.state.lots.values():
            sh = lot.get("shadow")
            if not sh or sh["status"] != "open":
                continue
            if lot["status"] in ("pending", "open") and not lot.get("sell_order"):
                continue                    # still held: _auto checks it on the same quote
            if lot.get("entry_session") != session:
                sh.update(status="closed", why="lost", gain=None, at=now.isoformat(timespec="seconds"))
                continue
            buys = [f for f in lot.get("fills", []) if f["side"] == "buy"]
            n = sum(f["qty"] for f in buys)
            avg = sum(f["qty"] * f["price"] for f in buys) / n if n else float(lot.get("entry_price") or 0)
            try:
                q = self.api.quote(lot["symbol"]) or {}
            except TraderError as exc:
                print(f"  shadow {name_of(lot)}: {exc}", file=sys.stderr)
                continue
            bid = float(q.get("bp") or 0)
            if bid <= 0 or avg <= 0:
                if hhmm(now) >= AUTO_EOD:
                    sh.update(status="closed", why="eod", gain=None, at=now.isoformat(timespec="seconds"))
                continue
            self._shadow(lot, bid / avg - 1, now)

    # -- earnings calendar ---------------------------------------------------
    def _cal_path(self) -> Path:
        return self.state.path.parent / "earnings_calendar.json"

    def refresh_calendar(self, now: datetime, session: str) -> None:
        """Download the calendar at most every EARNINGS_REFRESH_H hours; on failure keep the
        copy in hand or the one beside the state. A stale or missing calendar is posted
        once a session and changes nothing: swings then trade on the other rules alone."""
        if self._cal_at is not None and now - self._cal_at < timedelta(hours=EARNINGS_REFRESH_H):
            return
        self._cal_at = now
        if self.earnings_url:
            try:
                r = requests.get(self.earnings_url, timeout=10)
                r.raise_for_status()
                doc = r.json()
                if isinstance(doc.get("reports"), dict) and doc.get("asof"):
                    self.cal = doc
                    tmp = self._cal_path().with_suffix(".tmp")
                    tmp.write_text(json.dumps(doc, separators=(",", ":")))
                    tmp.replace(self._cal_path())
            except Exception as exc:  # noqa: BLE001
                print(f"  earnings calendar: download failed ({str(exc)[:120]})", file=sys.stderr)
        if self.cal is None and self._cal_path().is_file():
            try:
                self.cal = json.loads(self._cal_path().read_text())
            except Exception as exc:  # noqa: BLE001
                print(f"  earnings calendar: local copy unreadable ({exc})", file=sys.stderr)
        self._cal_note(now, session)

    def _cal_note(self, now: datetime, session: str) -> None:
        """Once a session: warn on a stale or missing calendar, and list the open swings
        with a report before expiry and when each will be sold."""
        if self.state.meta.get("cal_note") == session:
            return
        self.state.meta["cal_note"] = session
        if self.cal is None:
            if self.earnings_url:
                self.say("⚠️ paper · earnings calendar missing: swings are not being cut before reports")
            return
        try:
            asof = datetime.fromisoformat(str(self.cal["asof"]).replace("Z", "+00:00"))
            age = (now - asof).total_seconds() / 86400
        except (KeyError, ValueError, TypeError):
            age = None
        if age is None or age > EARNINGS_STALE_DAYS:
            self.say(f"⚠️ paper · earnings calendar is {'of unknown age' if age is None else f'{age:.0f} days old'}"
                     f" (window to {self.cal.get('window', ['', '?'])[-1]}): swings still cut on what it has; "
                     f"the weekly refresh may have failed")
        lines = []
        for lot in self.state.live_lots():
            if lot.get("route") != "ISO":
                continue
            ex = self.earnings_for(lot["ticker"], now, lot["expiry"])
            if ex is not None:
                lines.append(f"{name_of(lot)}: {earnings_words(ex)} → sell {ex['session']} {EARNINGS_EXIT_TIME}")
        self.state.event("earnings_calendar", asof=self.cal.get("asof"), window=self.cal.get("window"),
                         swings_with_reports=lines)
        if lines:
            self.say("📅 paper · swings with a report before expiry:\n" + "\n".join(lines))

    def _prev_session(self, date: str) -> str:
        """The trading session before `date`, from Alpaca's calendar; weekdays if it fails."""
        if date not in self._prev:
            prev = None
            try:
                d = datetime.fromisoformat(date)
                got = self.api.sessions((d - timedelta(days=10)).strftime("%Y-%m-%d"),
                                        (d - timedelta(days=1)).strftime("%Y-%m-%d"))
                got = [x for x in got if x < date]
                prev = got[-1] if got else None
            except Exception as exc:  # noqa: BLE001
                print(f"  calendar before {date}: {exc}", file=sys.stderr)
            if prev is None:
                d = datetime.fromisoformat(date) - timedelta(days=1)
                while d.weekday() >= 5:
                    d -= timedelta(days=1)
                prev = d.strftime("%Y-%m-%d")
            self._prev[date] = prev
        return self._prev[date]

    def earnings_for(self, ticker: str, now: datetime, expiry: str) -> dict | None:
        """The next report a swing in `ticker` expiring `expiry` must leave before, or None
        (no calendar, ticker not in it, or nothing before expiry)."""
        if not self.cal:
            return None
        try:
            return earnings_exit(self.cal["reports"].get(ticker.upper()), now, expiry, self._prev_session)
        except Exception as exc:  # noqa: BLE001 — a bad row must not stop the loop
            print(f"  earnings for {ticker}: {exc}", file=sys.stderr)
            return None

    def _prior_daily(self, ticker: str, session: str) -> list[dict]:
        key = (ticker, session)
        if key not in self._daily:
            bars = self.api.daily_bars(ticker, 22)
            self._daily[key] = [b for b in bars if str(b["t"])[:10] < session]
        return self._daily[key]

    def _iv_rv(self, lot: dict, iv, tgt: float) -> None:
        """Log the IV the target used against the name's 20-day realised vol, and the target
        that IV capped at RV_CAP x RV20 would have set (sigma is linear in IV). Never traded."""
        try:
            iv = float(iv)
        except (TypeError, ValueError):
            return
        if iv <= 0:
            return
        rv = realized_vol([c for _, c in self.api.daily_closes(lot["ticker"], 26)])
        if not rv:
            return
        ratio = iv / rv
        lot.update(iv_used=round(iv, 4), rv20=round(rv, 4), iv_rv=round(ratio, 3),
                   event_iv=ratio >= EVENT_IV_RV,
                   target_rv_pct=round(tgt * min(1.0, RV_CAP * rv / iv), 5))
        self.state.event("iv_rv", id=lot["id"], symbol=lot["symbol"], iv=f"{iv*100:.0f}%",
                         rv20=f"{rv*100:.0f}%", ratio=round(ratio, 2), event_iv=lot["event_iv"],
                         target=f"{tgt*100:.2f}%", target_rv=f"{lot['target_rv_pct']*100:.2f}%")

    def _start_runner(self, lot: dict, gain: float, now: datetime) -> None:
        """At the live target: score the day in the trade's direction and open the runner
        shadow, a RUNNER_FRAC slice imagined kept and trailed (see `_runner`). Opened on
        every target hit, whether or not the rule qualifies, so `runner` can compare both."""
        if lot.get("runner"):
            return
        trend = None
        try:
            et = now.astimezone(ET)
            mins = int((et - et.replace(hour=9, minute=30, second=0, microsecond=0)).total_seconds() // 60) + 2
            if mins > 10:
                session = et.strftime("%Y-%m-%d")
                bars = self.api.minute_bars(lot["ticker"], mins)
                spy = self.api.minute_bars(HEDGE_SYMBOL, mins)
                trend = trend_score(bars, spy, self._prior_daily(lot["ticker"], session),
                                    "BULL" if lot["right"] == "CALL" else "BEAR", now)
        except Exception as exc:  # noqa: BLE001
            print(f"  trend score for {name_of(lot)}: {exc}", file=sys.stderr)
        ok = runner_qualifies(trend, lot["ticker"], now)
        qty = held_of(lot) or int(lot.get("qty") or 0)
        keep = int(round(qty * RUNNER_FRAC))           # whole contracts: 1-2 keep none, 3-5 keep 1, 6-10 keep 2
        lot["runner"] = {"status": "open", "frac": RUNNER_FRAC, "trail": RUNNER_TRAIL,
                         "qty": qty, "keep": keep,
                         "sold_gain": round(gain, 5), "peak": round(gain, 5),
                         "started": now.isoformat(timespec="seconds"),
                         "trend": trend, "qualifies": ok}
        self.state.event("runner_open", id=lot["id"], symbol=lot["symbol"], gain=f"{gain*100:+.1f}%",
                         score=None if trend is None else trend["score"], qualifies=ok,
                         **({} if trend is None else {k: trend[k] for k in
                                                      ("er_ok", "vwap_ok", "spy_ok", "rng_ok")}))

    def _runner(self, lot: dict, gain: float, now: datetime) -> None:
        """Trail the imagined runner: sell when its gain falls to RUNNER_TRAIL of its peak,
        or at AUTO_EOD. The blended lot is (1 - frac) at the target plus frac at this exit."""
        rn = lot.get("runner")
        if not rn or rn["status"] != "open":
            return
        if gain > rn["peak"]:
            rn["peak"] = round(gain, 5)
            rn["peak_at"] = now.isoformat(timespec="seconds")
        why = None
        if hhmm(now) >= AUTO_EOD:
            why = "eod"
        elif gain <= rn["peak"] * rn["trail"]:
            why = "trail"
        if why is None:
            return
        f = rn["frac"]
        blended = (1 - f) * rn["sold_gain"] + f * gain
        # the same blend in whole contracts, and the whole lot held as the runner (the only
        # way a 1-contract lot can run): the report reads all three
        q, k = rn.get("qty") or 0, rn.get("keep") or 0
        whole = (q - k) / q * rn["sold_gain"] + k / q * gain if q else None
        rn.update(status="closed", why=why, gain=round(gain, 5), blended=round(blended, 5),
                  vs_target=round(blended - rn["sold_gain"], 5),
                  vs_target_whole=None if whole is None else round(whole - rn["sold_gain"], 5),
                  vs_target_all=round(gain - rn["sold_gain"], 5), at=now.isoformat(timespec="seconds"))
        self.state.event("runner", id=lot["id"], symbol=lot["symbol"], why=why,
                         runner=f"{gain*100:+.1f}%", peak=f"{rn['peak']*100:+.1f}%",
                         blended=f"{blended*100:+.2f}%", vs_target=f"{(blended - rn['sold_gain'])*100:+.2f}%",
                         qualifies=rn["qualifies"])

    def track_runners(self, now: datetime, session: str) -> None:
        """Read the bid for every open runner shadow until it trails out or 15:50: one
        batched quote call a poll however many are open, so the load does not grow with
        them. One left over from an earlier session (the trader was down at 15:50) closes
        as 'lost'."""
        live = []
        for lot in self.state.lots.values():
            rn = lot.get("runner")
            if not rn or rn["status"] != "open":
                continue
            if lot.get("entry_session") != session:
                rn.update(status="closed", why="lost", gain=None, at=now.isoformat(timespec="seconds"))
                continue
            live.append(lot)
        if not live:
            return
        try:
            qs = self.api.quotes(sorted({l["symbol"] for l in live})) or {}
        except TraderError as exc:
            print(f"  runners: quotes not read ({exc})", file=sys.stderr)
            return
        for lot in live:
            rn = lot["runner"]
            buys = [f for f in lot.get("fills", []) if f["side"] == "buy"]
            n = sum(f["qty"] for f in buys)
            avg = sum(f["qty"] * f["price"] for f in buys) / n if n else float(lot.get("entry_price") or 0)
            bid = float((qs.get(lot["symbol"]) or {}).get("bp") or 0)
            if bid <= 0 or avg <= 0:
                if hhmm(now) >= AUTO_EOD:
                    rn.update(status="closed", why="eod", gain=None, at=now.isoformat(timespec="seconds"))
                continue
            self._runner(lot, bid / avg - 1, now)

    def _auto(self, lot: dict, qty: int, gain: float, now: datetime, clock: str) -> None:
        self._shadow(lot, gain, now)
        opened = datetime.fromisoformat(lot["opened_at"])
        if clock >= AUTO_EOD:
            return self.sell(lot, qty, f"end of day at {gain*100:+.0f}%", now)
        w = float(lot.get("window_h") or 1.0)       # one hour, or LONG_WINDOW_H for a lot over a week out
        sigma_based = lot.get("target_basis", "fixed") != "fixed"
        unit_how = (f"{lot.get('target_z') or self.z:g}σ" if sigma_based else "fixed") + (f"·√{w:g}h" if w != 1.0 else "")
        target = lot.get("target_pct", AUTO_TARGET)
        if gain >= target:
            self.sell(lot, qty, f"+{gain*100:.1f}%, target +{target*100:.1f}% ({unit_how})", now)
            try:                            # after the sale is in: the bar reads never delay it
                self._start_runner(lot, gain, now)
            except Exception as exc:  # noqa: BLE001 — a log, never allowed to touch the sale
                print(f"  runner for {name_of(lot)}: {exc}", file=sys.stderr)
            return
        if now - opened >= timedelta(hours=w):
            unit = lot.get("band_pct", target) if sigma_based else AUTO_STOP * math.sqrt(w)
            left = hours_left(now)
            band = stop_band(unit, left)
            if gain <= -band:
                return self.sell(lot, qty, f"{gain*100:+.1f}% after the {w:g}h window, below the "
                                           f"-{band*100:.1f}% band ({unit_how} × √{left:.1f}h)", now)

    # -- exposure and hedge ---------------------------------------------------
    def exposure(self, positions: dict, now: datetime) -> dict:
        """Beta-adjusted exposure of every open lot, from live greeks and spots.
        AUTO lots are flat by the close; the ISO book is what is left."""
        lots = [l for l in self.state.lots.values()
                if l["status"] == "open" and l["symbol"] in positions]
        out = {"net": 0.0, "gross": 0.0, "lots": [], "unhedged": [], "stale": []}
        if not lots:
            return out
        greeks = self.api.option_snapshots([l["symbol"] for l in lots])
        spots = self.api.stock_spots(sorted({l["ticker"] for l in lots}))
        for l in lots:
            qty = int(float(positions[l["symbol"]]["qty"]))
            delta = (greeks.get(l["symbol"]) or {}).get("greeks", {}).get("delta")
            spot = spots.get(l["ticker"])
            beta, asof = self.betas.get(l["ticker"], (None, None))
            if beta is None or delta is None or not spot:
                why = "no beta" if beta is None else ("no delta" if delta is None else "no spot")
                out["unhedged"].append(f"{name_of(l)} ({why})")
                continue
            if asof is not None:
                age = (now.replace(tzinfo=None) - asof.replace(tzinfo=None)).days
                if age > BETA_STALE_DAYS:
                    out["stale"].append(f"{l['ticker']} {age}d")
            x = lot_exposure(beta, float(delta), qty, spot)
            out["lots"].append({"lot": name_of(l), "qty": qty, "beta": round(beta, 2),
                                "delta": round(float(delta), 3), "spot": spot,
                                "exposure": round(x)})
            out["net"] += x
            out["gross"] += abs(x)
        return out

    def close_of_day(self, now: datetime, session: str, positions: dict) -> None:
        """Once a session at HEDGE_TIME: log the book's exposure; with --hedge,
        rebalance the SPY leg to neutralise the net."""
        if hhmm(now) < HEDGE_TIME or self.state.meta.get("close_session") == session:
            return
        self.state.meta["close_session"] = session
        x = self.exposure(positions, now)
        spy_pos = positions.get(HEDGE_SYMBOL)
        held = int(float(spy_pos["qty"])) if spy_pos else 0
        self.state.event("exposure", session=session, net=f"{x['net']:+,.0f}",
                         gross=f"{x['gross']:,.0f}", lots=len(x["lots"]),
                         unhedged=len(x["unhedged"]), stale=len(x["stale"]), spy_held=held)
        for l in x["lots"]:
            self.state.event("exposure_lot", **l)
        if x["lots"] or x["unhedged"] or held:
            line = (f"📐 close · open book net ${x['net']:+,.0f} · gross ${x['gross']:,.0f} · "
                    f"{len(x['lots'])} lots")
            if x["unhedged"]:
                line += f" · unhedgeable: {', '.join(x['unhedged'])}"
            if x["stale"]:
                line += f" · beta stale: {', '.join(x['stale'])}"
            line += f" · SPY held {held:+d}"
            self.say(line)
        if not self.hedge:
            return
        try:
            spy = self.api.stock_spots([HEDGE_SYMBOL]).get(HEDGE_SYMBOL, 0.0)
        except TraderError as exc:
            print(f"  hedge: no SPY spot ({exc})", file=sys.stderr)
            return
        target = hedge_target(x["net"], spy, self.hedge_floor) if x["lots"] else 0
        diff = target - held
        if abs(diff) < HEDGE_MIN_SHARES and not (target == 0 and held != 0):
            self.state.event("hedge_hold", target=target, held=held, spy=spy)
            return
        if self.dry_run:
            self.state.event("dry_hedge", target=target, held=held, diff=diff, spy=spy)
            return
        n = self.state.meta.get("hedge_n", 0)
        legs = []
        # one order cannot cross zero on Alpaca: close first, then open the other side
        if held and (held > 0) != (target > 0) and target != 0:
            legs.append(("sell" if held > 0 else "buy", abs(held)))
            legs.append(("sell" if target < 0 else "buy", abs(target)))
        else:
            legs.append(("buy" if diff > 0 else "sell", abs(diff)))
        for side, qty in legs:
            n += 1
            o = self.api.submit_stock(HEDGE_SYMBOL, side, qty, f"{HEDGE_PREFIX}-{session}-{n}")
            self.state.event("hedge_order", side=side, qty=qty, target=target, held=held,
                             net=f"{x['net']:+,.0f}", spy=spy, order=o["id"])
        self.state.meta["hedge_n"] = n
        self.say(f"🛡 hedge · SPY {held:+d} → {target:+d} shares at ${spy:,.2f} "
                 f"(${target*spy:+,.0f} vs net ${x['net']:+,.0f})")

    # -- the day's P&L, posted once after the close ---------------------------
    def market_vol(self, session: str, now: datetime) -> dict:
        """The market's vol on the session, measured at the close so each day's P&L
        has it beside it: SPY's return, its 5- and 20-session realised vol
        (annualised %), and the ATM ~30-day implied from the indicative snapshot.
        The question "do we make money in high or low vol" is asked of this log
        (`vol` subcommand), not of one week's memory."""
        closes = self.api.daily_closes(HEDGE_SYMBOL, 26)
        if closes and closes[-1][0] < session:
            spot = self.api.stock_spots([HEDGE_SYMBOL]).get(HEDGE_SYMBOL)
            if spot:
                closes.append((session, float(spot)))
        px = [c for _, c in closes if c]
        out: dict = {}
        if len(px) >= 2:
            out["spy_ret"] = round(px[-1] / px[-2] - 1, 5)
        rets = [math.log(b / a) for a, b in zip(px, px[1:])]
        for n, key in ((5, "rv5"), (20, "rv20")):
            if len(rets) >= n:
                out[key] = round(statistics.stdev(rets[-n:]) * math.sqrt(252) * 100, 1)
        if px:
            try:
                snaps = self.api.option_snapshots(spy_iv_symbols(px[-1], now))
                ivs = [s.get("impliedVolatility") for s in snaps.values()
                       if s and s.get("impliedVolatility")]
                if ivs:
                    out["iv30"] = round(100 * sum(ivs) / len(ivs), 1)
            except TraderError as exc:
                print(f"  vol: no SPY implied ({exc})", file=sys.stderr)
        return out

    def daily_summary(self, session: str, post: bool = True) -> str | None:
        """One table to the channel after the close: every lot that opened or
        closed today with its P&L, anything still open marked at the bid, the
        day's total and the running total since the book started."""
        if self.state.meta.get("summary_session") == session:
            return None
        lots = [l for l in self.state.lots.values()
                if l.get("entry_session") == session or l.get("exit_session") == session]
        lots = [l for l in lots if l["status"] in ("open", "closed", "exiting")]
        try:
            positions = self.api.positions()
        except TraderError:
            positions = {}
        rows, realised, unreal = [], 0.0, 0.0
        for l in sorted(lots, key=lambda l: l.get("signal_ts", "")):
            cost = sum(f["qty"] * f["price"] for f in l["fills"] if f["side"] == "buy") * 100
            if l["status"] == "closed":
                pnl = float(l.get("pnl") or 0)
                if l.get("exit_session") == session:
                    realised += pnl
                how = next((f.get("why", "") for f in reversed(l["fills"]) if f["side"] == "sell"), "")
                rows.append((name_of(l), l["route"], l["size"], pnl, pnl / cost if cost else 0.0,
                             "closed", how))
            else:
                pos = positions.get(l["symbol"])
                qty = int(float(pos["qty"])) if pos else l["qty"]
                avg = float(pos["avg_entry_price"]) if pos else (l.get("entry_price") or 0)
                mark = float(pos["current_price"]) if pos else avg
                sold = sum((f["price"] - avg) * f["qty"] for f in l["fills"] if f["side"] == "sell") * 100
                pnl = (mark - avg) * qty * 100 + sold
                unreal += pnl
                rows.append((name_of(l), l["route"], qty, pnl, pnl / cost if cost else 0.0,
                             "open", f"marked {mark:.2f} vs {avg:.2f}"))
        skipped = self.state.meta.get("skips", {}).get(session, 0)
        total_since = sum(float(l.get("pnl") or 0) for l in self.state.lots.values()
                          if l["status"] == "closed")
        day = realised + unreal
        try:
            vol = self.market_vol(session, datetime.now(ET))
        except Exception as exc:  # noqa: BLE001 — the summary stands without the market line
            vol = {}
            print(f"  vol: not measured ({exc})", file=sys.stderr)
        self.state.meta.setdefault("vol_log", {})[session] = {
            **vol, "realised": round(realised, 2), "open": round(unreal, 2), "day": round(day, 2)}
        w = max([len(r[0]) for r in rows] + [8])
        lines = [f"{'lot':<{w}}  {'route':<5} {'qty':>3} {'P&L':>8} {'ret':>6}  how"]
        for name, route, qty, pnl, ret, status, how in rows:
            lines.append(f"{name:<{w}}  {route:<5} {qty:>3} {pnl:>+8,.0f} {ret*100:>+5.0f}%  {how[:38]}")
        if not rows:
            lines.append("no lots today")
        text = (f"📊 paper · {session} close\n```\n" + "\n".join(lines) + "\n```\n"
                f"day: realised {realised:+,.0f} · open {unreal:+,.0f} · *total {day:+,.0f}* · "
                f"{sum(1 for r in rows if r[5]=='closed')} closed, {sum(1 for r in rows if r[5]=='open')} open, "
                f"{skipped} skipped\n"
                f"{vol_line(vol)}"
                f"{self._logging_line(session)}"
                f"{self.shadow_exits_line(session)}"
                f"since start: {total_since:+,.0f} realised over "
                f"{sum(1 for l in self.state.lots.values() if l['status']=='closed')} lots")
        self.state.meta["summary_session"] = session
        self.state.event("summary", session=session, realised=f"{realised:+,.0f}",
                         open=f"{unreal:+,.0f}", day=f"{day:+,.0f}", since=f"{total_since:+,.0f}")
        if post:
            self.say(text)
        self.state.save()
        return text

    def _logging_line(self, session: str) -> str:
        """What the shadow logs recorded today, so the channel shows they are working without
        reading the droplet's files: IV/RV on AUTO fills, runner shadows on target hits, and the
        earnings calendar in hand. Empty when there is nothing to say."""
        try:
            auto = [l for l in self.state.lots.values() if l.get("entry_session") == session
                    and l.get("route") == "AUTO" and any(f["side"] == "buy" for f in l.get("fills", []))]
            ivrv = [l for l in auto if l.get("iv_rv") is not None]
            hot = [l for l in ivrv if l.get("event_iv")]
            hits = [l for l in auto if any("target" in str(f.get("why", "")) for f in l.get("fills", [])
                                           if f["side"] == "sell")]
            runs = [l for l in hits if l.get("runner")]
            done = [l["runner"] for l in runs if l["runner"].get("vs_target") is not None]
            qual = sum(1 for l in runs if l["runner"].get("qualifies"))
            parts = []
            if auto:
                parts.append(f"iv/rv {len(ivrv)}/{len(auto)} fills" + (f" ({len(hot)} event-iv)" if hot else ""))
            if hits:
                parts.append(f"runner {len(runs)}/{len(hits)} target hits, {qual} qualifying"
                             + (f", trailed {statistics.mean(r['vs_target'] for r in done)*100:+.2f} pts vs target"
                                if done else ""))
            if self.cal:
                parts.append(f"earnings calendar {str(self.cal.get('asof', '?'))[:10]}")
            elif self.earnings_url:
                parts.append("earnings calendar MISSING")
            return ("logging: " + " · ".join(parts) + "\n") if parts else ""
        except Exception as exc:  # noqa: BLE001 — the summary stands without it
            print(f"  logging line: {exc}", file=sys.stderr)
            return ""

    def shadow_exits_line(self, session: str) -> str:
        """The day's shadow exits against what the lots really did, for the close summary:
        the stop, the halfway time exit (all of them, and only those red at halfway) and the
        cost cap. Dollars are the shadow's P&L minus the lot's real P&L. Empty with no AUTO
        lot closed today."""
        try:
            lots = [l for l in self.state.lots.values() if l.get("entry_session") == session
                    and l.get("route") == "AUTO" and l.get("status") == "closed"
                    and any(f["side"] == "buy" for f in l.get("fills", []))]
            if not lots:
                return ""
            real = lambda l: float(l.get("pnl") if l.get("pnl") is not None else lot_pnl(l))
            fmt = lambda d: (f"saved ${d:,.0f}" if d >= 0 else f"cost ${-d:,.0f}")
            fired = [l for l in lots if (l.get("shadow_stop") or {}).get("status") == "fired"]
            d_stop = [l["shadow_stop"]["pnl"] - real(l) for l in fired]
            parts = [f"stop {len(fired)}/{len(lots)} fired"
                     + (f" · saved ${sum(d for d in d_stop if d > 0):,.0f} / cost ${-sum(d for d in d_stop if d < 0):,.0f}"
                        f" (net {sum(d_stop):+,.0f})" if fired else "")]
            timed = [l for l in lots if (l.get("shadow_time") or {}).get("pnl") is not None]
            if timed:
                d_all = sum(l["shadow_time"]["pnl"] - real(l) for l in timed)
                red = [l for l in timed if l["shadow_time"]["gain"] < 0]
                d_red = sum(l["shadow_time"]["pnl"] - real(l) for l in red)
                parts.append(f"halfway exit {len(timed)} reached: all {fmt(d_all)}"
                             + (f", only the {len(red)} red {fmt(d_red)}" if red else ", none red"))
            capped = [l for l in lots if l.get("shadow_cap")]
            if capped:
                d_cap = sum(real(l) * l["shadow_cap"]["qty"] / l["shadow_cap"]["of"] - real(l) for l in capped)
                parts.append(f"cost cap ${SHADOW_CAP:,.0f} on {len(capped)}: {fmt(d_cap)}")
            return "shadow exits: " + " · ".join(parts) + "\n"
        except Exception as exc:  # noqa: BLE001 — the summary stands without it
            print(f"  shadow exits line: {exc}", file=sys.stderr)
            return ""

    def post_extremes(self, once_key: str | None = "extremes_posted") -> int:
        """Every lot's lowest and highest bid and the stop replay, to the channel. With
        `once_key`, only if the state has never posted it (the first start after the
        deploy); the key is set before posting, so a Slack failure never repeats it on
        every restart. Returns the messages sent."""
        if once_key and self.state.meta.get(once_key):
            return 0
        if once_key:
            self.state.meta[once_key] = datetime.now(ET).isoformat(timespec="seconds")
            self.state.save()
        msgs = extremes_text(list(self.state.lots.values()))
        for m in msgs:
            self.say(m)
        return len(msgs)

    # -- loop -----------------------------------------------------------------
    def pass_once(self, now: datetime | None = None) -> None:
        now = now or datetime.now(ET)
        session = now.strftime("%Y-%m-%d")
        try:
            self.refresh_calendar(now, session)
        except Exception as exc:  # noqa: BLE001
            print(f"  earnings calendar: {exc}", file=sys.stderr)
        try:
            rows = read_ledger(session, self.alert_dir)
        except Exception as exc:  # noqa: BLE001 — half-written parquet, try next poll
            print(f"  ledger unreadable, retrying: {str(exc)[:100]}", file=sys.stderr)
            rows = []
        for r in rows:
            try:
                self.consider(r, now, session)
            except TraderError as exc:
                print(f"  entry failed for {describe(r)}: {exc}", file=sys.stderr)
                self.state.event("skip", id=r["id"], print=describe(r), session=session,
                                 why=f"error: {str(exc)[:200]}")
                self.say(f"⚠️ paper · {describe(r)} · not entered, broker error: {str(exc)[:160]}", thread=r)
        self.manage(now, session)
        self.track_shadows(now, session)
        try:
            self.track_runners(now, session)
        except Exception as exc:  # noqa: BLE001 — a log, never allowed to stop the loop
            print(f"  runners: {exc}", file=sys.stderr)
        if hhmm(now) >= HEDGE_TIME and self.state.meta.get("close_session") != session:
            try:
                self.close_of_day(now, session, self.api.positions())
            except TraderError as exc:
                print(f"  close of day failed: {exc}", file=sys.stderr)
        self.state.save()


def run(interval: int = 15, once: bool = False, dry_run: bool = False, slack: bool = True,
        kelly_p: float = KELLY_P, kelly_b: float = KELLY_B, kelly_frac: float = KELLY_FRAC,
        hedge: bool = False, hedge_floor: float = HEDGE_FLOOR,
        gap_full: float = GAP_FULL, gap_wait: float = GAP_WAIT,
        big_bp: float = BIG_BP, big_dte: float = BIG_DTE, long_dte: float = LONG_DTE,
        long_window: float = LONG_WINDOW_H, z: float = TARGET_Z,
        auto_frac: float | None = AUTO_KELLY_FRAC, spread_max: float = SPREAD_MAX,
        mid_min: float = MID_LIMIT_MIN,
        auto_call_frac: float | None = AUTO_CALL_KELLY_FRAC) -> int:
    api = Alpaca()
    acct = api.account()
    f = kelly_fraction(kelly_p, kelly_b)
    print(f"paper account {acct['id'][:8]}… · equity ${float(acct['equity']):,.0f} · "
          f"options BP ${float(acct['options_buying_power']):,.0f} · level "
          f"{acct.get('options_trading_level')} · Kelly p={kelly_p} b={kelly_b} f*={f:.3f} "
          f"x{kelly_frac} = ${kelly_frac*f*float(acct['equity']):,.0f}/signal · "
          f"{'DRY RUN' if dry_run else 'live paper orders'} · "
          f"{'SPY hedge on, floor $' + format(hedge_floor, ',.0f') if hedge else 'exposure logged, no hedge'}",
          flush=True)
    betas = load_betas()
    ages = [(datetime.now() - a.replace(tzinfo=None)).days for _, a in betas.values() if a is not None]
    print(f"betas: {len(betas)} tickers, oldest {max(ages) if ages else '?'}d"
          + (" — STALE, run research/sweep_events/spy_betas.py" if ages and max(ages) > BETA_STALE_DAYS else ""))
    poster = None
    if slack and not dry_run:
        try:
            from execution.slack import Slack
            poster = Slack()
        except Exception as exc:  # noqa: BLE001
            print(f"slack off: {exc}", file=sys.stderr)
    listener = None
    exit_users = {u.strip().lstrip("@") for u in (env_value("SLACK_EXIT_USERS") or "").split(",")
                  if u.strip()}
    if poster is not None:
        if env_value("SLACK_APP_TOKEN"):
            try:
                from execution.slack_actions import ActionListener
                listener = ActionListener().start()
                print("buttons: on — Exit and P&L presses arrive over Socket Mode · "
                      + (f"exits limited to {', '.join(sorted(exit_users))}" if exit_users
                         else "anyone in the channel may exit (set SLACK_EXIT_USERS to limit it)"),
                      flush=True)
            except Exception as exc:  # noqa: BLE001 — the trader runs without buttons, and says so
                print(f"buttons: off ({exc})", file=sys.stderr)
        else:
            print("buttons: off — no SLACK_APP_TOKEN. Enable Socket Mode on the Slack app and set "
                  "it beside SLACK_BOT_TOKEN (execution/slack_actions.py)", flush=True)
    state = State()
    book = BookRecorder(Alpaca(), lambda s: state.path.with_name(f"book_{s}.jsonl")).start()
    print(f"book: top of book (bid/ask, sizes, exchanges) every {BOOK_EVERY:g} s from each buy's "
          f"submission to {BOOK_AFTER} s after its fill → book_<session>.jsonl", flush=True)
    trader = Trader(api, state, book=book, dry_run=dry_run, poster=poster, kelly_p=kelly_p,
                    kelly_b=kelly_b, kelly_frac=kelly_frac, hedge=hedge,
                    hedge_floor=hedge_floor, betas=betas, gap_full=gap_full, gap_wait=gap_wait,
                    big_bp=big_bp, big_dte=big_dte, long_dte=long_dte, long_window=long_window, z=z,
                    auto_frac=auto_frac, auto_call_frac=auto_call_frac, spread_max=spread_max,
                    mid_min=mid_min, listener=listener, exit_users=exit_users,
                    earnings_url=EARNINGS_URL)
    print(f"gap: full stake within {gap_full*100:g}%, wait beyond {gap_wait*100:g}% of the sweep's fill")
    af = kelly_frac if auto_frac is None else auto_frac
    cf = af if auto_frac is None or auto_call_frac is None else auto_call_frac
    eq = float(acct['equity'])
    print(f"AUTO size: calls x{cf:g} Kelly = ${cf*f*eq:,.0f}, puts x{af:g} = ${af*f*eq:,.0f}/signal · park a spread over "
          f"{spread_max*100:g}% of mid until it narrows ({STALE_SECONDS//60} min) · rest at the mid for {ENTRY_TIMEOUT//60} min from "
          f"{mid_min*100:g}% spread, cross the ask under it")
    print(f"big print: >= {big_bp:g} bp of daily $ volume and > {big_dte:g} dte → ISO rules")
    print(f"AUTO over {long_dte:g} dte: {long_window:g}h window, target and band × √{long_window:g} (calls only: "
          f"AUTO puts over {AUTO_PUT_DTE_MAX} dte are skipped)")
    print(f"AUTO target: {z:g} x σ1h of the option, {SHORT_CALL_Z:g} x on calls under {SHORT_CALL_DTE:g} dte "
          f"(band stays {z:g}; {SHADOW_Z:g}σ and {SHADOW_KELLY:g}x Kelly logged beside) · fixed {AUTO_TARGET*100:g}% when no σ · "
          f"after 1h sell below -{z:g} x σ1h x √(hours to {AUTO_EOD}), wait inside it")
    print(f"{len(state.seen)} signals already seen · {len(state.live_lots())} lots live · "
          f"{len(state.waiting_lots())} waiting")
    try:
        n = trader.backfill_tape()
        if n:
            state.save()
            print(f"tape: backfilled {n} lots from before 2026-12-01 (print spot / prior close, signed)")
    except (TraderError, requests.RequestException) as exc:
        print(f"  tape backfill: {exc}", file=sys.stderr)
    try:
        n = trader.reconcile_book(datetime.now(ET))
        if n:
            state.save()
            print(f"book: {n} lot(s) booked from the account's fills — sold by hand, or a fill the state lost")
    except (TraderError, requests.RequestException) as exc:
        print(f"  reconcile: {exc}", file=sys.stderr)
    if poster is not None and not dry_run:
        try:
            n = trader.post_extremes()
            if n:
                print(f"extremes: posted every lot's low/high and the stop replay ({n} message(s)), once")
        except Exception as exc:  # noqa: BLE001 — a report, never allowed to stop the start
            print(f"  extremes: {exc}", file=sys.stderr)
    print(f"shadow (logged only): stop at {SHADOW_STOP_X:g}x target on {SHADOW_STOP_CHECKS} polls over "
          f"{SHADOW_STOP_HOLD_S}s · halfway time exit · cost cap ${SHADOW_CAP:,.0f}")
    if listener is not None:
        try:
            n = trader.post_board()
            if n:
                state.save()
                print(f"board: posted {n} open lot(s) with buttons — they predate the buttons")
        except (TraderError, requests.RequestException) as exc:
            print(f"  board: {exc}", file=sys.stderr)

    was_open = None
    while True:
        now = datetime.now(ET)
        try:
            is_open = api.clock().get("is_open", False)
        except (TraderError, requests.RequestException) as exc:
            print(f"  clock: {exc}", file=sys.stderr)
            is_open = False
        try:
            # presses first, so an exit asked for goes in before this poll's rules pass
            if trader.handle_clicks(now, now.strftime("%Y-%m-%d"), market_open=bool(is_open)):
                state.save()
        except requests.RequestException as exc:
            print(f"  network (click): {exc}", file=sys.stderr)
        if is_open:
            try:
                trader.pass_once(now)
            except requests.RequestException as exc:
                # a dropped connection is a retry next poll, not a crash
                print(f"  network: {exc}", file=sys.stderr)
        elif is_open != was_open and not once:
            # once per transition: the journal must not fill with an idle line every poll
            print(f"market closed ({now:%H:%M} ET) — idle", flush=True)
            if was_open:
                # the session just ended under our watch: post the day's table
                try:
                    trader.daily_summary(now.strftime("%Y-%m-%d"))
                except (TraderError, requests.RequestException) as exc:
                    print(f"  summary: {exc}", file=sys.stderr)
        was_open = is_open
        if once:
            return 0
        time.sleep(interval)


# ---------------------------------------------------------------------------
# report: the book as the account tells it
# ---------------------------------------------------------------------------

def report() -> int:
    api = Alpaca()
    every = sorted((o for s in ("closed", "open") for o in api.orders(status=s, limit=500)),
                   key=lambda o: o["submitted_at"])
    ours = lambda o: (o.get("client_order_id") or "").startswith(CLIENT_PREFIX + "-")
    book: dict[str, dict] = {}
    for o in every:
        if not ours(o):
            continue
        _, sid, leg = o["client_order_id"].split("-", 2)
        b = book.setdefault(sid, {"symbol": o["symbol"], "buys": [], "sells": [],
                                  "first": o["submitted_at"], "hand": 0.0})
        q = float(o.get("filled_qty") or 0)
        if not q:
            continue
        (b["buys"] if o["side"] == "buy" else b["sells"]).append((q, float(o["filled_avg_price"])))
    # a sell without our client id closes what a signal bought on that contract, oldest lot
    # first and no more than it bought; a hand buy is the account's own trade
    for o in every:
        q = float(o.get("filled_qty") or 0)
        if ours(o) or o["side"] != "sell" or not q:
            continue
        for b in sorted((b for b in book.values() if b["symbol"] == o["symbol"]
                         and b["first"] <= o["submitted_at"]), key=lambda b: b["first"]):
            left = sum(x for x, _ in b["buys"]) - sum(x for x, _ in b["sells"])
            n = min(q, left)
            if n <= 0:
                continue
            b["sells"].append((n, float(o["filled_avg_price"])))
            b["hand"] += n
            q -= n
            if q <= 0:
                break
    positions = api.positions()
    rows, realised, unrealised = [], 0.0, 0.0
    for sid, b in sorted(book.items(), key=lambda kv: kv[1]["first"]):
        qb = sum(q for q, _ in b["buys"])
        if not qb:
            rows.append((b["symbol"], "no fill", "", "", "", ""))
            continue
        pb = sum(q * p for q, p in b["buys"]) / qb
        qs = sum(q for q, _ in b["sells"])
        ps = sum(q * p for q, p in b["sells"]) / qs if qs else float("nan")
        pnl = (ps - pb) * qs * 100 if qs else 0.0
        realised += pnl
        left = qb - qs
        pos = positions.get(b["symbol"])
        if left > 0 and pos:
            mark = float(pos["current_price"])
            upl = (mark - pb) * left * 100
            unrealised += upl
            rows.append((b["symbol"], "open", f"{qb:g}", f"{pb:.2f}",
                         f"{ps:.2f}" if qs else f"mark {mark:.2f}", f"{pnl+upl:+,.0f}"))
        else:
            status = ("hand" if b["hand"] else "closed") if qs else "gone"
            rows.append((b["symbol"], status, f"{qb:g}", f"{pb:.2f}",
                         f"{ps:.2f}" if qs else "", f"{pnl:+,.0f}"))
    hedge = [o for o in every if (o.get("client_order_id") or "").startswith(HEDGE_PREFIX + "-")
             and float(o.get("filled_qty") or 0)]
    if not rows and not hedge:
        print("no paper signal orders on the account yet")
        return 0
    w = max(len(r[0]) for r in rows)
    print(f"{'contract':<{w}}  {'status':<7} {'qty':>4} {'in':>8} {'out':>11} {'P&L':>9}")
    for r in rows:
        print(f"{r[0]:<{w}}  {r[1]:<7} {r[2]:>4} {r[3]:>8} {r[4]:>11} {r[5]:>9}")
    print(f"\nrealised {realised:+,.0f} · open {unrealised:+,.0f} · "
          f"{sum(r[1] in ('closed', 'hand') for r in rows)} closed "
          f"({sum(r[1]=='hand' for r in rows)} by hand), {sum(r[1]=='open' for r in rows)} open")
    if hedge:
        flow = sum(float(o["filled_qty"]) * float(o["filled_avg_price"])
                   * (1 if o["side"] == "sell" else -1) for o in hedge)
        pos = positions.get(HEDGE_SYMBOL)
        mv = float(pos["market_value"]) if pos else 0.0
        held = int(float(pos["qty"])) if pos else 0
        print(f"hedge leg: {len(hedge)} SPY fills · held {held:+d} · P&L {flow + mv:+,.0f} "
              f"(cash {flow:+,.0f}, mark {mv:+,.0f}) — a path, not an edge")
    return 0


def mark_text(lot: dict, m: dict) -> str:
    """One lot's standing, the way the P&L and Exit presses say it."""
    if m["qty"] <= 0 and lot["status"] == "closed":
        return f"{name_of(lot)}: closed · lot P&L {float(lot.get('pnl') or 0):+,.0f}"
    text = (f"{name_of(lot)}: {m['qty']} held at {m['avg']:.2f}, {m['basis']} {m['mark']:.2f} → "
            f"{m['open']:+,.0f} ({m['pct']*100:+.1f}%)")
    if abs(m["banked"]) > 0.5:
        text += f" · banked {m['banked']:+,.0f} on earlier sells · lot {m['total']:+,.0f}"
    return text


def book_report(state_path: Path = STATE_FILE, post: bool = False, api: Alpaca | None = None) -> int:
    """The open lots marked at the bid. With `post`, each goes to the channel
    with its buttons when SLACK_APP_TOKEN is set (the running trader receives
    the presses). Never writes the state: the trader owns state.json."""
    api = api or Alpaca()
    state = State(state_path, state_path.with_name("events.jsonl"))
    poster = None
    if post:
        from execution.slack import Slack
        poster = Slack()
    t = Trader(api, state, poster=poster, betas={})
    t.buttons = post and bool(env_value("SLACK_APP_TOKEN"))
    opens = sorted((l for l in state.lots.values() if l["status"] == "open"),
                   key=lambda l: l.get("opened_at") or "")
    if not opens:
        print("no open lots")
        return 0
    positions = api.positions()
    session = datetime.now(ET).strftime("%Y-%m-%d")
    w = max(len(name_of(l)) for l in opens)
    print(f"{'lot':<{w}}  {'route':<5} {'qty':>4} {'in':>7} {'bid':>7} {'open':>8} {'ret':>7} {'banked':>8}  since")
    for l in opens:
        m = t.mark(l, positions)
        print(f"{name_of(l):<{w}}  {l['route']:<5} {m['qty']:>4} {m['avg']:>7.2f} {m['mark']:>7.2f} "
              f"{m['open']:>+8,.0f} {m['pct']*100:>+6.1f}% {m['banked']:>+8,.0f}  "
              f"{(l.get('opened_at') or '')[:16].replace('T', ' ')}")
    print(t.book_line(session, positions))
    if post:
        for l in opens:
            since = (l.get("opened_at") or "")[:16].replace("T", " ")
            t.say_lot(l, f"📋 paper · open · {mark_text(l, t.mark(l, positions))} · *{l['route']}* · "
                         f"in since {since}", threaded=False)
        print(f"posted {len(opens)} lot(s)" + (" with buttons" if t.buttons else
              " without buttons (no SLACK_APP_TOKEN)"))
    return 0


def gaps(state_path: Path = STATE_FILE) -> int:
    """Every signal's price gap beside its outcome, from a state.json."""
    if not state_path.is_file():
        print(f"no state at {state_path} — scp it: "
              f"scp pxq-droplet:/opt/sweep-alerts/data/paper_trades/state.json {state_path}")
        return 1
    lots = list(json.loads(state_path.read_text()).get("lots", {}).values())
    lots = [l for l in lots if l.get("gap_first") is not None or l.get("fill_gap") is not None]
    if not lots:
        print("no lots with a measured gap yet")
        return 0
    pct = lambda v: "" if v is None else f"{v*100:+.1f}%"
    print(f"{'lot':20s} {'route':5s} {'bp':>5s} {'dte':>4s} {'print':>7s} {'gap@seen':>8s} {'gap@entry':>9s} {'wait':>5s} "
          f"{'scale':>5s} {'qty':>3s} {'fill':>7s} {'fill gap':>8s} {'σ1h':>5s} {'tgt':>6s} {'max':>6s} {'min':>6s} {'status':8s} {'P&L':>7s}")
    buckets: dict[str, list] = {}
    for l in sorted(lots, key=lambda l: l.get("signal_ts", "")):
        pnl = l.get("pnl")
        fill = l.get("entry_price")
        print(f"{name_of(l):20s} {l['route']:5s} {('' if l.get('prem_bp') is None else f'{l['prem_bp']:.0f}'):>5s} "
              f"{('' if l.get('dte') is None else f'{l['dte']:.0f}'):>4s} "
              f"{l['signal_price'] or 0:7.2f} {pct(l.get('gap_first')):>8s} "
              f"{pct(l.get('gap_entry')):>9s} {str(l.get('waited_s', 0)//60)+'m':>5s} "
              f"{l.get('scale') or 0:5.2f} {l.get('size') or 0:3d} {fill or 0:7.2f} "
              f"{pct(l.get('fill_gap')):>8s} "
              f"{('' if l.get('sigma_1h') is None else f'{l['sigma_1h']*100:.0f}%'):>5s} "
              f"{('' if l.get('target_pct') is None else f'{l['target_pct']*100:+.1f}%'):>6s} "
              f"{('' if l.get('max_gain') is None else f'{l['max_gain']*100:+.1f}%'):>6s} "
              f"{('' if l.get('min_gain') is None else f'{l['min_gain']*100:+.1f}%'):>6s} "
              f"{l['status']:8s} {('' if pnl is None else f'{pnl:+,.0f}'):>7s}")
        if pnl is not None and fill and l.get("fill_gap") is not None:
            g = abs(l["fill_gap"])
            key = "≤1%" if g <= GAP_FULL else ("1-3%" if g <= GAP_WAIT else ">3%")
            cost = fill * (l.get("size") or 0) * 100
            if cost:
                buckets.setdefault(key, []).append(pnl / cost)
    if buckets:
        print("\nclosed lots by |fill gap|: mean return on premium (n)")
        for k in ("≤1%", "1-3%", ">3%"):
            if k in buckets:
                v = buckets[k]
                print(f"  {k:5s} {sum(v)/len(v)*100:+6.1f}%  (n={len(v)})")
        print("  a bucket under n=30 is a list of trades, not a rate")
    return 0


def exec_report(state_path: Path = STATE_FILE) -> int:
    """Every fill against the touch, from a state.json: what we paid over the ask at
    submit, what we got under the bid, how long the fill took, and the best touch the
    tape saw in the window."""
    if not state_path.is_file():
        print(f"no state at {state_path} — scp it: "
              f"scp pxq-droplet:/opt/sweep-alerts/data/paper_trades/state.json {state_path}")
        return 1
    lots = list(json.loads(state_path.read_text()).get("lots", {}).values())
    rows = [(l, r) for l in sorted(lots, key=lambda l: l.get("signal_ts", ""))
            for r in (l.get("exec") or [])]
    if not rows:
        print("no fills with an execution record yet (recorded since 2026-11-30)")
        return 0
    pct = lambda v: "" if v is None else f"{v*100:+.2f}%"
    num = lambda v: "" if v is None else f"{v:.2f}"
    print(f"{'lot':20s} {'side':4s} {'leg':4s} {'style':6s} {'qty':>3s} {'touch':>6s} {'limit':>6s} "
          f"{'fill':>6s} {'vs touch':>8s} {'vs mid':>7s} {'@fill':>7s} {'secs':>5s} {'best':>6s} {'$ cost':>7s}")
    cost_by_side: dict[str, list] = {}
    secs_by_style: dict[str, list] = {}
    best_left = total_cost = 0.0
    for l, r in rows:
        buy = r["side"] == "buy"
        touch = r.get("ask_submit") if buy else r.get("bid_submit")
        best = l.get("best_ask") if buy else l.get("best_bid")
        sign = 1 if buy else -1
        cost = None if r.get("vs_touch") is None else r["vs_touch"] * touch * r["qty"] * 100 * sign
        if cost is not None:
            total_cost += cost
            cost_by_side.setdefault(r["side"], []).append(r["vs_touch"] * sign)
        if best:
            best_left += (r["price"] - best if buy else best - r["price"]) * r["qty"] * 100
        secs_by_style.setdefault(f"{r['side']}/{r.get('style') or '?'}", []).append(r.get("secs") or 0)
        cost_s = "" if cost is None else f"{cost:+,.0f}"
        print(f"{name_of(l):20s} {r['side']:4s} {r['leg']:4s} {str(r.get('style') or ''):6s} {r['qty']:3d} "
              f"{num(touch):>6s} {num(r.get('limit')):>6s} {r['price']:6.2f} {pct(r.get('vs_touch')):>8s} "
              f"{pct(r.get('vs_mid')):>7s} {pct(r.get('vs_touch_fill')):>7s} {r.get('secs') or 0:5.0f} "
              f"{num(best):>6s} {cost_s:>7s}")
    print(f"\nexecution cost vs the touch at submit: ${total_cost:+,.0f} over {len(rows)} fills "
          f"(positive = paid over the ask, sold under the bid)")
    for side in ("buy", "sell"):
        v = cost_by_side.get(side)
        if v:
            print(f"  {side:4s} n={len(v):<3d} mean {sum(v)/len(v)*100:+.2f}% of the touch")
    for k, v in sorted(secs_by_style.items()):
        v = sorted(v)
        print(f"  {k:12s} n={len(v):<3d} median {v[len(v)//2]:.0f} s to fill")
    print(f"vs the best touch the tape saw (low ask before the entry, high bid in the hold): "
          f"${best_left:+,.0f} left on the table — hindsight, the ceiling for any timing rule")
    print("paper fills are synthetic: this is placement against the quote, not impact")
    return 0


def depth_report(state_path: Path = STATE_FILE) -> int:
    """Each recorded entry from book_*.jsonl beside a state.json: our size against the
    size shown at the ask when the buy went in, and the mid 5 s, 30 s and 120 s after
    the fill was seen, against the mid at that moment. Copy the book files with the state:
    scp 'pxq-droplet:/opt/sweep-alerts/data/paper_trades/book_*.jsonl' <dir beside the state>"""
    files = sorted(state_path.parent.glob("book_*.jsonl"))
    if not files:
        print(f"no book_*.jsonl beside {state_path} (recorded since 2026-12-06); scp them from the droplet")
        return 1
    recs: dict[str, list[dict]] = {}
    for fpath in files:
        for line in fpath.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            recs.setdefault(r["id"], []).append(r)
    lots = json.loads(state_path.read_text()).get("lots", {}) if state_path.is_file() else {}
    mid = lambda r: (r["bp"] + r["ap"]) / 2 if r.get("bp") and r.get("ap") else None
    bp = lambda a, b: "" if a is None or b is None else f"{(b / a - 1) * 1e4:+.0f}"
    print(f"{'lot':20s} {'style':8s} {'qty':>4s} {'ask sz':>6s} {'fits':4s} {'spread':>6s} "
          f"{'mid':>8s} {'+5s bp':>7s} {'+30s bp':>7s} {'+120s bp':>8s} {'ask sz +30s':>11s}")
    for k, rs in recs.items():
        rs.sort(key=lambda r: r["ts"])
        first = rs[0]
        fills = [r for r in rs if r["phase"] == "after_fill"]
        l = lots.get(k, {})
        name = name_of(l) if l else first["symbol"]
        qty = (fills[0]["qty"] if fills else first["qty"]) or 0
        a_sz = first.get("as")
        fits = "" if a_sz is None else ("yes" if qty <= a_sz else "NO")
        sp = (f"{(first['ap'] - first['bp']) / mid(first) * 100:.1f}%" if mid(first) else "")
        if not fills:
            print(f"{name:20s} {first['phase']:8s} {qty:>4} {a_sz if a_sz is not None else '':>6} {fits:4s} {sp:>6s} "
                  f"{'unfilled' if any(r['phase'] == 'unfilled' for r in rs) else 'no fill yet':>8s}")
            continue
        t0 = datetime.fromisoformat(fills[0]["ts"])
        at = lambda sec: next((r for r in fills if (datetime.fromisoformat(r["ts"]) - t0).total_seconds() >= sec), None)
        m0 = mid(fills[0])
        r5, r30, r120 = at(5), at(30), at(120)
        print(f"{name:20s} {first['phase']:8s} {qty:>4} {a_sz if a_sz is not None else '':>6} {fits:4s} {sp:>6s} "
              f"{'' if m0 is None else f'{m0:.2f}':>8s} {bp(m0, r5 and mid(r5)):>7s} {bp(m0, r30 and mid(r30)):>7s} "
              f"{bp(m0, r120 and mid(r120)):>8s} {'' if not r30 else r30.get('as'):>11}")
    print("\nbp of the mid; 'fits' = our contracts <= the size shown at the ask when the buy went in. "
          "Top of book only (indicative feed): no depth behind the touch.")
    return 0


def shadow_report(state_path: Path = STATE_FILE) -> int:
    """The 0.3σ and 0.2σ exits side by side on every 0-1 dte AUTO call, one
    traded and the other the shadow, priced at SHADOW_KELLY x full Kelly too."""
    if not state_path.is_file():
        print(f"no state at {state_path} — scp it: "
              f"scp pxq-droplet:/opt/sweep-alerts/data/paper_trades/state.json {state_path}")
        return 1
    lots = [l for l in json.loads(state_path.read_text()).get("lots", {}).values() if l.get("shadow")]
    if not lots:
        print(f"no shadowed lots yet (AUTO calls under {SHORT_CALL_DTE:g} dte, logged since 2026-12-06)")
        return 0
    pct = lambda v: "" if v is None else f"{v*100:+.1f}%"
    print(f"{'lot':20s} {'session':10s} {'traded':6s} {'how':8s} {'0.2σ':>7s} {'0.3σ':>7s} {'diff':>7s} "
          f"{'2xK qty':>7s} {'2xK cost':>9s} {'2xK@0.2σ':>9s} {'2xK@0.3σ':>9s}")
    diffs = []
    usd = {0.2: 0.0, 0.3: 0.0, "n": 0}
    money = lambda v: "" if v is None else f"{v:+,.0f}"
    for l in sorted(lots, key=lambda l: l.get("signal_ts", "")):
        sh = l["shadow"]
        sells = [f for f in l.get("fills", []) if f["side"] == "sell"]
        buys = [f for f in l.get("fills", []) if f["side"] == "buy"]
        n = sum(f["qty"] for f in buys)
        live = None
        if l["status"] == "closed" and sells and n:
            avg = sum(f["qty"] * f["price"] for f in buys) / n
            live = sum(f["qty"] * f["price"] for f in sells) / sum(f["qty"] for f in sells) / avg - 1
        how = (sells[-1].get("why", "") if sells else "")
        how = next((w for k, w in (("target", "target"), ("band", "band"), ("end of day", "eod"),
                                   ("exit button", "button"), ("by hand", "hand")) if k in how), how[:8])
        live_z = l.get("target_z") or TARGET_Z
        g = {round(live_z, 2): live, round(sh["z"], 2): sh.get("gain")}
        g2, g3 = g.get(0.2), g.get(0.3)
        d = None if g2 is None or g3 is None else g3 - g2
        if d is not None:
            diffs.append(d)
        cost = sh.get("cost_kelly")
        d2 = None if g2 is None or not cost else cost * g2
        d3 = None if g3 is None or not cost else cost * g3
        if d2 is not None and d3 is not None:
            usd[0.2] += d2; usd[0.3] += d3; usd["n"] += 1
        print(f"{name_of(l):20s} {l.get('entry_session', ''):10s} {f'{live_z:g}σ':6s} {how:8s} "
              f"{pct(g2):>7s} {pct(g3):>7s} {pct(d):>7s} {sh.get('qty_kelly') or '':>7} "
              f"{'' if not cost else f'{cost:,.0f}':>9s} {money(d2):>9s} {money(d3):>9s}")
    if diffs:
        print(f"\n{len(diffs)} closed: 0.3σ minus 0.2σ {statistics.mean(diffs)*100:+.2f} pts a lot on average "
              f"(the replay said +3.3 on 34 trades; the traded side is the sale price, the shadow the bid it saw)")
    if usd["n"]:
        print(f"at {SHADOW_KELLY:g}x full Kelly on those {usd['n']}: ${usd[0.2]:+,.0f} at 0.2σ, ${usd[0.3]:+,.0f} at 0.3σ "
              f"(each lot sized off that morning's equity, not compounded)")
    return 0


def extremes_report(state_path: Path = STATE_FILE, post: bool = False) -> int:
    """Every lot's lowest and highest bid in the hold and the stop replay (`extremes_text`),
    printed; with `post`, to the channel too. Reads state.json, never writes it."""
    if not state_path.is_file():
        print(f"no state at {state_path}")
        return 1
    lots = list(json.loads(state_path.read_text()).get("lots", {}).values())
    msgs = extremes_text(lots)
    for m in msgs:
        print(m)
    if post:
        from execution.slack import Slack
        poster = Slack()
        for m in msgs:
            poster.post(m)
        print(f"posted {len(msgs)} message(s)")
    return 0


def runner_report(state_path: Path = STATE_FILE) -> int:
    """The runner shadow and the IV/RV tag, from a state.json: every AUTO lot that hit its
    target, the trend score then, and what keeping RUNNER_FRAC with a trailing stop would have
    added; then the lots whose IV ran over EVENT_IV_RV x RV20 and whether the capped target
    would have been reached (the lot's `max_gain`, the best bid seen while held)."""
    if not state_path.is_file():
        print(f"no state at {state_path} — scp it: "
              f"scp pxq-droplet:/opt/sweep-alerts/data/paper_trades/state.json {state_path}")
        return 1
    lots = list(json.loads(state_path.read_text()).get("lots", {}).values())
    pct = lambda v: "" if v is None else f"{v*100:+.1f}%"
    run = [l for l in lots if l.get("runner")]
    if not run:
        print("no runner shadows yet (logged on AUTO target hits since 2026-12-14)")
    else:
        print(f"{'lot':20s} {'session':10s} {'qty':>3s} {'keep':>4s} {'score':>5s} {'qual':>4s} {'target':>7s} "
              f"{'peak':>7s} {'runner':>7s} {'how':5s} {'1/4-tgt':>8s} {'whole':>7s} {'all-tgt':>8s}")
        by = {True: [], False: []}
        alt = {True: {"whole": [], "all": []}, False: {"whole": [], "all": []}}
        f2 = lambda v: "" if v is None else format(v * 100, "+.2f")
        for l in sorted(run, key=lambda l: l.get("signal_ts", "")):
            rn = l["runner"]
            tr = rn.get("trend") or {}
            qk = bool(rn.get("qualifies"))
            if rn.get("vs_target") is not None:
                by[qk].append(rn["vs_target"])
                for key, field in (("whole", "vs_target_whole"), ("all", "vs_target_all")):
                    if rn.get(field) is not None:
                        alt[qk][key].append(rn[field])
            print(f"{name_of(l):20s} {l.get('entry_session', ''):10s} {rn.get('qty', ''):>3} {rn.get('keep', ''):>4} "
                  f"{tr.get('score', ''):>5} {'yes' if qk else 'no':>4s} {pct(rn.get('sold_gain')):>7s} "
                  f"{pct(rn.get('peak')):>7s} {pct(rn.get('gain')):>7s} {rn.get('why', 'open'):5s} "
                  f"{f2(rn.get('vs_target')):>8s} {f2(rn.get('vs_target_whole')):>7s} {f2(rn.get('vs_target_all')):>8s}")
        for k, v in by.items():
            if v:
                w, a = alt[k]["whole"], alt[k]["all"]
                print(f"{'qualifying' if k else 'not qualifying'}: {len(v)} closed, pts a lot vs selling all at "
                      f"target: keep {RUNNER_FRAC:.0%} {statistics.mean(v)*100:+.2f}"
                      + (f" · in whole contracts {statistics.mean(w)*100:+.2f}" if w else "")
                      + (f" · hold the whole lot {statistics.mean(a)*100:+.2f}" if a else "")
                      + f" ({RUNNER_TRAIL:.0%}-of-peak trail)")
    ev = [l for l in lots if l.get("iv_rv") is not None]
    if ev:
        hot = [l for l in ev if l.get("event_iv")]
        print(f"\nIV/RV20 on {len(ev)} lots; {len(hot)} at {EVENT_IV_RV:g}x or more")
        for l in sorted(hot, key=lambda l: l.get("signal_ts", "")):
            mg = l.get("max_gain")
            hit = lambda t: "" if mg is None or t is None else ("hit" if mg >= t else "miss")
            print(f"  {name_of(l):20s} {l.get('entry_session', ''):10s} IV {l['iv_used']*100:.0f}% "
                  f"RV {l['rv20']*100:.0f}% x{l['iv_rv']:.1f}  target {pct(l.get('target_pct'))} "
                  f"{hit(l.get('target_pct'))}  capped {pct(l.get('target_rv_pct'))} "
                  f"{hit(l.get('target_rv_pct'))}  best {pct(mg)}")
    return 0


def tape_report(state_path: Path = STATE_FILE, edge: float = 0.01) -> int:
    """Every lot's tape at the print beside its outcome, from a state.json, and the AUTO
    sleeve in three buckets (with the tape by over `edge`, flat, against) next to the 2026
    replay's numbers. The log that decides whether the cut ever becomes a gate."""
    if not state_path.is_file():
        print(f"no state at {state_path} — scp it: "
              f"scp pxq-droplet:/opt/sweep-alerts/data/paper_trades/state.json {state_path}")
        return 1
    lots = [l for l in json.loads(state_path.read_text()).get("lots", {}).values()
            if l.get("tape") is not None]
    if not lots:
        print("no lots with a tape yet (logged since 2026-12-01; older lots are backfilled at start-up)")
        return 0
    pct = lambda v: "" if v is None else f"{v*100:+.1f}%"

    def how_of(l: dict) -> str:
        sells = [f for f in l.get("fills", []) if f["side"] == "sell"]
        if not sells:
            # closed with no sell fill at all: a write-off from before hand exits were booked
            # (2026-12-02), or a contract that really expired unsold
            return "hand?" if l["status"] == "closed" else ""
        why = sells[-1].get("why", "")
        for key, word in (("by hand", "hand"), ("exit button", "button"), ("target", "target"), ("band", "band"),
                          ("end of day", "eod"),
                          ("expir", "expiry"), ("giveback", "giveback")):
            if key in why:
                return word
        return why[:10] if why else ""

    print(f"{'lot':20s} {'route':5s} {'session':10s} {'spot':>8s} {'prev':>8s} {'day':>6s} "
          f"{'signed':>7s} {'side':7s} {'run30':>6s} {'range':>5s} {'status':7s} {'how':8s} {'P&L':>7s} {'ret':>6s}")
    buckets: dict[str, list] = {}
    hand = 0
    for l in sorted(lots, key=lambda l: l.get("signal_ts", "")):
        pnl = l.get("pnl")
        cost = sum(f["qty"] * f["price"] for f in l.get("fills", []) if f["side"] == "buy") * 100
        ret = None if pnl is None or not cost else pnl / cost
        side = tape_side(l["tape_signed"], edge)
        how = how_of(l)
        rpos = "" if l.get("range_pos") is None else f"{l['range_pos']*100:.0f}%"
        print(f"{name_of(l):20s} {l['route']:5s} {l.get('entry_session', ''):10s} "
              f"{l.get('tape_spot') or 0:8.2f} {l.get('prev_close') or 0:8.2f} {pct(l['tape']):>6s} "
              f"{pct(l['tape_signed']):>7s} {side:7s} {pct(l.get('runup_30m')):>6s} {rpos:>5s} {l['status']:7s} {how:8s} "
              f"{('' if pnl is None else f'{pnl:+,.0f}'):>7s} {pct(ret):>6s}")
        if l["route"] == "AUTO" and l["status"] == "closed" and ret is not None:
            if how in ("hand", "hand?"):
                hand += 1
            else:
                buckets.setdefault(side, []).append((ret, pnl, how))
    if buckets:
        print(f"\nclosed AUTO lots by the tape at the print (edge {edge*100:g}%):")
        print(f"  {'side':8s} {'n':>3s} {'mean ret':>9s} {'win':>5s} {'band':>5s} {'P&L':>8s}   2026 replay")
        replay = {"with": "-0.2%/lot, win 68%, band 30% (n=295)",
                  "flat": "between: the replay cut at 1%",
                  "against": "-2.2%/lot, win 55%, band 40% (n=470)"}
        for side in ("with", "flat", "against"):
            v = buckets.get(side)
            if not v:
                continue
            rets = [r for r, _, _ in v]
            print(f"  {side:8s} {len(v):3d} {sum(rets)/len(rets)*100:+8.1f}% "
                  f"{sum(r > 0 for r in rets)/len(v)*100:4.0f}% {sum(h == 'band' for _, _, h in v)/len(v)*100:4.0f}% "
                  f"{sum(p for _, p, _ in v):+8,.0f}   {replay[side]}")
        print("  a bucket under n=30 is a list of trades, not a rate; the replay's gap was +2.4%/lot at "
              "clustered t 1.6 — the cut becomes a gate only if this log clears what the replay could not")
    if hand:
        print(f"  {hand} closed AUTO lot{'s' if hand > 1 else ''} sold by hand left out of the buckets: "
              f"not the rule's exit (a '?' is a legacy write-off with no sell fill at all)")
    return 0


VIX_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"


def _ranks(v: list[float]) -> list[float]:
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x: list, y: list) -> tuple[float | None, int]:
    """Rank correlation over the pairs where both are present; (rho, n)."""
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None, len(pairs)
    rx, ry = _ranks([a for a, _ in pairs]), _ranks([b for _, b in pairs])
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    return (cov / math.sqrt(vx * vy) if vx and vy else None), len(pairs)


def vol_report(state_path: Path = STATE_FILE, api: Alpaca | None = None, min_n: int = 10) -> int:
    """Every session's P&L beside the market's vol that day — SPY's return, its 5-
    and 20-session realised vol, the ATM 30-day implied the trader snapshotted at
    the close, and the VIX close from Cboe — then the rank correlation of P&L with
    each once `min_n` sessions exist. Sessions before the live log get SPY and VIX
    filled from history; the implied cannot be backfilled. Reads a state.json (scp
    it from the droplet first, like `gaps`)."""
    if not state_path.is_file():
        print(f"no state at {state_path} — scp it: "
              f"scp pxq-droplet:/opt/sweep-alerts/data/paper_trades/state.json {state_path}")
        return 1
    raw = json.loads(state_path.read_text())
    log = (raw.get("meta") or {}).get("vol_log", {}) or {}
    pnl: dict[str, float] = {}
    for l in (raw.get("lots") or {}).values():
        if l.get("status") == "closed" and l.get("exit_session"):
            pnl[l["exit_session"]] = pnl.get(l["exit_session"], 0.0) + float(l.get("pnl") or 0)
    sessions = sorted(set(pnl) | set(log))
    if not sessions:
        print("no closed lots and no vol log yet")
        return 0
    hist: dict[str, dict] = {}
    if api is not None:
        try:
            closes = api.daily_closes(HEDGE_SYMBOL, 300)
            px = [c for _, c in closes]
            rets = [math.log(b / a) for a, b in zip(px, px[1:])]
            for i, (d, _) in enumerate(closes):
                row: dict = {}
                if i >= 1:
                    row["spy_ret"] = px[i] / px[i - 1] - 1
                for n, key in ((5, "rv5"), (20, "rv20")):
                    if i >= n:
                        row[key] = statistics.stdev(rets[i - n:i]) * math.sqrt(252) * 100
                hist[d] = row
        except TraderError as exc:
            print(f"  no SPY history ({exc})", file=sys.stderr)
    vix: dict[str, float] = {}
    try:
        for line in requests.get(VIX_CSV, timeout=15).text.splitlines()[1:]:
            parts = line.split(",")
            if len(parts) >= 5 and parts[0].count("/") == 2:
                m, d, y = parts[0].split("/")
                vix[f"{y}-{m}-{d}"] = float(parts[4])
    except Exception as exc:  # noqa: BLE001 — the table stands without the VIX column
        print(f"  no VIX from Cboe ({str(exc)[:60]})", file=sys.stderr)
    rows = []
    for s_ in sessions:
        live = {k: v for k, v in (log.get(s_) or {}).items() if v is not None}
        v = {**hist.get(s_, {}), **live}
        v["vix"] = vix.get(s_)
        v["pnl"] = pnl[s_] if s_ in pnl else float(live.get("day") or 0.0)
        v["session"] = s_
        rows.append(v)
    f = lambda v, fmt: "" if v is None else format(v, fmt)
    print(f"{'session':10s} {'P&L':>9s} {'SPY':>7s} {'RV5':>5s} {'RV20':>5s} {'IV30':>5s} {'VIX':>6s}")
    for r in rows:
        print(f"{r['session']:10s} {r['pnl']:>+9,.0f} {f(None if r.get('spy_ret') is None else r['spy_ret']*100, '+.2f'):>6s}% "
              f"{f(r.get('rv5'), '.0f'):>5s} {f(r.get('rv20'), '.0f'):>5s} {f(r.get('iv30'), '.0f'):>5s} {f(r.get('vix'), '.1f'):>6s}")
    n = len(rows)
    if n < min_n:
        print(f"\n{n} sessions — the rank correlation waits for {min_n}; the log adds one row a session")
        return 0
    print(f"\nrank correlation of session P&L with ({n} sessions):")
    for key, label in (("spy_ret", "SPY return"), ("rv5", "RV5"), ("rv20", "RV20"),
                       ("iv30", "IV30"), ("vix", "VIX")):
        rho, m = spearman([r.get(key) for r in rows], [r["pnl"] for r in rows])
        print(f"  {label:10s} " + ("—" if rho is None else f"rho {rho:+.2f}") + f"  (n {m})")
    print("a long-call book tracks the tape by construction; read the SPY row as beta, "
          "the vol rows as the question")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("command", nargs="?", default="run",
                   choices=["run", "report", "gaps", "summary", "vol", "exec", "tape", "book", "shadow", "depth", "runner",
                            "extremes"])
    p.add_argument("--session", default=None, help="summary: the session to summarise (default today)")
    p.add_argument("--post", action="store_true",
                   help="summary/book: post it to Slack as well as printing")
    p.add_argument("--state", default=str(STATE_FILE),
                   help="gaps/exec/vol/tape: state.json to read (scp it from the droplet first)")
    p.add_argument("--gap-full", type=float, default=GAP_FULL,
                   help="|mid/print - 1| up to which the full Kelly stake is used")
    p.add_argument("--gap-wait", type=float, default=GAP_WAIT,
                   help="beyond this gap the signal is parked until the mid comes back")
    p.add_argument("--big-bp", type=float, default=BIG_BP,
                   help="premium as bp of the name's 20-day avg daily $ volume that counts as big")
    p.add_argument("--big-dte", type=float, default=BIG_DTE,
                   help="a big AUTO print over this many days to expiry is held under the ISO rules")
    p.add_argument("--long-dte", type=float, default=LONG_DTE,
                   help="an AUTO lot over this many days to expiry runs the sigma rules on the long window")
    p.add_argument("--long-window", type=float, default=LONG_WINDOW_H,
                   help="hours in that window: no band before it, target and band x sqrt(hours)")
    p.add_argument("--z", type=float, default=TARGET_Z,
                   help="AUTO target as a multiple of the option's expected one-hour move")

    p.add_argument("--interval", type=int, default=15, help="seconds between polls")
    p.add_argument("--once", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="decide and log, place nothing")
    p.add_argument("--kelly-p", type=float, default=KELLY_P, help="win probability")
    p.add_argument("--kelly-b", type=float, default=KELLY_B, help="mean win / mean loss")
    p.add_argument("--kelly-frac", type=float, default=KELLY_FRAC,
                   help="multiple of full Kelly at a tight gap (default 2.0)")
    p.add_argument("--hedge", action="store_true",
                   help="neutralise the ISO book's net beta with SPY shares at the close")
    p.add_argument("--hedge-floor", type=float, default=HEDGE_FLOOR,
                   help="carry a hedge only when |net exposure| exceeds this")
    p.add_argument("--no-slack", action="store_true", help="do not post fills to Slack")
    p.add_argument("--auto-kelly", type=float, default=AUTO_KELLY_FRAC,
                   help="multiple of full Kelly for AUTO puts (default 0.25; ISO uses --kelly-frac)")
    p.add_argument("--auto-call-kelly", type=float, default=AUTO_CALL_KELLY_FRAC,
                   help="multiple of full Kelly for AUTO calls (default 0.25)")
    p.add_argument("--spread-max", type=float, default=SPREAD_MAX,
                   help="park an AUTO print whose spread is over this fraction of the mid until it narrows")
    p.add_argument("--mid-min", type=float, default=MID_LIMIT_MIN,
                   help="AUTO entries on a spread at or above this rest at the mid; below, cross")
    a = p.parse_args()
    try:
        if a.command == "report":
            return report()
        if a.command == "gaps":
            return gaps(Path(a.state))
        if a.command == "book":
            return book_report(Path(a.state), post=a.post)
        if a.command == "exec":
            return exec_report(Path(a.state))
        if a.command == "tape":
            return tape_report(Path(a.state))
        if a.command == "shadow":
            return shadow_report(Path(a.state))
        if a.command == "runner":
            return runner_report(Path(a.state))
        if a.command == "depth":
            return depth_report(Path(a.state))
        if a.command == "extremes":
            return extremes_report(Path(a.state), post=a.post)
        if a.command == "vol":
            try:
                api: Alpaca | None = Alpaca()
            except TraderError:
                api = None
            return vol_report(Path(a.state), api)
        if a.command == "summary":
            api = Alpaca()
            state = State(Path(a.state), Path(a.state).with_name("events.jsonl"))
            poster = None
            if a.post:
                from execution.slack import Slack
                poster = Slack()
            t = Trader(api, state, poster=poster, betas={})
            session = a.session or datetime.now(ET).strftime("%Y-%m-%d")
            state.meta.pop("summary_session", None)
            text = t.daily_summary(session, post=a.post)
            print(text)
            return 0
        return run(interval=a.interval, once=a.once, dry_run=a.dry_run, slack=not a.no_slack,
                   kelly_p=a.kelly_p, kelly_b=a.kelly_b, kelly_frac=a.kelly_frac,
                   hedge=a.hedge, hedge_floor=a.hedge_floor,
                   gap_full=a.gap_full, gap_wait=a.gap_wait, big_bp=a.big_bp, big_dte=a.big_dte, long_dte=a.long_dte, long_window=a.long_window,
                   z=a.z, auto_frac=a.auto_kelly, spread_max=a.spread_max, mid_min=a.mid_min,
                   auto_call_frac=a.auto_call_kelly)
    except TraderError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nstopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
