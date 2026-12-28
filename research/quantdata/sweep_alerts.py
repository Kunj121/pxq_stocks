"""Real-time golden-sweep alerts to Slack.

    python research/quantdata/sweep_alerts.py --dry-run    # print, post nothing
    python research/quantdata/sweep_alerts.py              # watch and post
    python research/quantdata/sweep_alerts.py --once       # one pass, for a scheduler

The screen
----------
A print alerts when **all** of these hold:

    tradeConsolidationType   SWEEP
    tradeType                ISO          — it actually swept multiple venues
    underlying               not an ETF, not an index
    |delta|                  0.30 - 0.70
    aggressor side           known (MID_MARKET has none, so no direction)
    premium                  >= PREMIUM_FLOOR

`ISO` is the definition of "golden" used here, and it is deliberately **not**
the vendor's `isGoldenSweep` badge. The badge is a loose unusual-activity
marker: on 2026-09-21 at a $1M floor it flagged 121 prints against 13 for
ISO + SWEEP, overlapping on 9, and 70 of the golden-only prints were `AUTO` —
ordinary electronic fills. See `golden_sweeps()` in feeds.py.

Why the alert names a direction and not just call/put
-----------------------------------------------------
Direction is `contractType` x `tradeSideCode`. Buying calls or selling puts is
bullish; selling calls or buying puts is bearish. **58% of qualifying ISO
sweeps print on the bid** — sold, not bought — so reading a call as bullish
inverts the majority of signals. Every alert carries the contract type you
asked for *and* the side that settles what it means.

Cold start does not blast the backlog
--------------------------------------
The feed serves the whole session, so a first run at noon would otherwise fire
every alert the morning already produced. On a session it has not seen, the
watcher records what has already printed and alerts only on what comes next.
Pass `--backfill` when you genuinely want the day so far.

Cost
----
One paginated call chain per poll. Keep PREMIUM_FLOOR meaningful: the floor is
applied server-side, so a high floor is also a cheap one. Measured on
2026-09-22, a full session after the delta and ETF cuts:

    floor        alerts/session
    $0                      472
    $100k                   122
    $250k                    47
    $500k                    13
    $1M                       3
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "research" / "sweep_events"), str(ROOT)]

import directional as D  # noqa: E402
import feeds as F  # noqa: E402
from client import QuantDataError  # noqa: E402

#: Default premium floor. $1M is the level the directional strategy triggers on
#: (`directional.TRIGGER_PREMIUM`) and keeps the channel to a few alerts a day.
#: Lower it for more coverage; the table in the module docstring is the cost.
PREMIUM_FLOOR = 1_000_000

DELTA_MIN, DELTA_MAX = D.DELTA_MIN, D.DELTA_MAX

#: Premium floor for the *context* pull that measures repeated flow. Much lower
#: than the alert floor on purpose: recurrence is about whether a name is being
#: worked steadily, and $200k prints are evidence of that even though they do
#: not alert on their own. Six sessions at this floor is ~1,900 rows in 1.6s.
CONTEXT_PREMIUM = 100_000

#: Sessions of prior flow used to judge recurrence. 0 disables the context pull.
LOOKBACK_SESSIONS = 5

#: Micro E-mini S&P 500 (/MES) multiplier: $5 per index point, against $50 for
#: the full-size /ES. The micro is what makes this hedge expressible at all at
#: these sizes — a single /ES is ~$340k of notional, more than most alerts.
MES_MULT = 5.0

#: SPX from SPY. SPY tracks 1/10th of the index and the ratio drifts with
#: dividends and tracking error, so this is an approximation of a few points on
#: ~6,800 — well inside the rounding of a fractional contract count.
SPX_PER_SPY = 10.0

#: Budget the hedge is sized against, i.e. what you would actually spend on the
#: option. Contracts = floor(budget / cost per contract). This is a *sizing*
#: parameter and not a screen: it changes the hedge quantity, never whether an
#: alert fires.
HEDGE_BUDGET = 5_000.0

#: Routing types the hedge line refuses to size. Every one of these breaks the
#: assumption the arithmetic rests on — that the print describes a standalone
#: long option whose delta is the position's delta.
#:
#:   MULTI_*_COB   one leg of a spread. The aggressor side describes that leg,
#:                 not the position, so the real delta could be anything, near
#:                 zero included. `format_alert` already says to trust
#:                 `direction` less here; a hedge quantity would be a number
#:                 dressed up as knowledge.
#:   AUCT          an auction fill, not a swept order.
#:
#: Matched as a prefix for the MULTI family rather than listing `MULTI_AUTO_COB`
#: alone: `MULTI_COB` and `MULTI_ISO_COB` are the same mechanism, and a new
#: vendor value in that family should be excluded by default, not silently sized.
HEDGE_EXCLUDED_TYPES = ("AUCT",)
HEDGE_EXCLUDED_PREFIXES = ("MULTI",)

#: Beta older than this is called out in the alert. Beta is estimated over 120
#: sessions and drifts; a number from three months ago is not wrong so much as
#: unaccountable, and the alert should say so rather than present it flat.
BETA_STALE_DAYS = 45

#: Volume / prior open interest. The vendor's `volume` is today's contract
#: volume and `openInterest` is the prior session's close, so the ratio is a
#: like-for-like "how much of today's trade is new". Bands are read, not law:
#: a high ratio says fresh, never which way.
VOL_OI_BANDS = ((0.5, "routine"), (2.0, "notable"), (5.0, "fresh"))
VOL_OI_EXTREME = "investigate"
#: Open interest of zero is not a huge ratio, it is a contract that did not
#: exist yesterday. Division would give inf and hide the more useful fact.
VOL_OI_NEW = "new strike"

#: ISO prints get a "monitor closely" line tagging the desk's monitors; nothing
#: else is tagged. Lots this many days or more to expiry say so in the line. An
#: ISO lot may be held overnight, but only with the hedge on.
MONITOR_DTE = 30
MONITOR_NAME = "Hemil Patel"
#: Slack member id (U…) for the tag. Without it the name prints as plain text
#: and Slack sends no notification — the bot lacks users:read to look it up.
MONITOR_ID_ENV = "SLACK_MONITOR_USER"
#: Extra Slack member ids tagged on ISO prints only (Mukesh).
ISO_MONITOR_IDS = ("U0CPV3VUT0S",)

#: Where fired alerts are recorded. Gitignored with the rest of `data/`.
#: This doubles as the dedup ledger — one artefact, so a restart cannot replay
#: alerts that a separate state file might have disagreed about.
ALERT_DIR = ROOT / "data" / "sweep_alerts"

MARKET_OPEN, MARKET_CLOSE = "09:30", "16:00"
# Feed alarm (2026-12-21): failed polls were only printed to the journal and retried, so
# a dead feed would look exactly like a quiet one in the channel. Built after 12-17/12-18
# passed with no alerts; that turned out to be nothing passing the screen (the feed was
# fine), but the gap was real. A failing or empty feed now says so (`FeedHealth`).
FEED_ALARM_AFTER = 5 * 60      # seconds of failed polls before the channel hears
FEED_ALARM_REPEAT = 60 * 60    # and again this often while it lasts
FEED_EMPTY_AFTER = 60 * 60     # an answering feed with no prints at all for this long

#: Columns kept in the ledger. The raw print has 48; these are the ones an alert
#: is built from plus what makes a fired alert auditable afterwards.
LEDGER_COLUMNS = ["id", "ts", "ticker", "contractType", "strikePrice",
                  "expirationDate", "dte", "direction", "tradeSideCode",
                  "tradeType", "absdelta", "impliedVolatility", "premium", "optionPrice",
                  "stockPrice", "size", "volume", "openInterest", "vol_oi",
                  "isOpeningPosition", "sector",
                  "prior_n", "same_dir_n", "opp_dir_n", "conviction", "aligned",
                  "near_strike_n", "same_expiry_n", "lookback_sessions",
                  "slack_channel", "slack_ts"]

#: What a CALL print must have done, to alert. Puts are never constrained by
#: this: a put's meaning is already carried by its side crossed with its type,
#: and the asymmetry is deliberate rather than an oversight.
#:
#:   any        no constraint (the default, and prior behaviour)
#:   bullish    bought — ASK or ABOVE_ASK, so direction is BULL
#:   above-ask  paid through the offer, the most urgent version
#:
#: `above-ask` is much rarer than it sounds: 77 of 1,135 call prints over
#: 15-22 September, and none at all among the prints that cleared the live
#: screen. See the README before turning it on.
#: What "golden sweep" means when pulling. Two defensible definitions, and they
#: are nearly disjoint, so this is a real choice rather than a knob.
#:
#:   iso    ISO + SWEEP. The routing fact: the order swept multiple exchanges.
#:   badge  the vendor's own `isGoldenSweep`. Its population is entirely SWEEP
#:          consolidation but only 3% ISO — 52% is `AUTO` (ordinary electronic
#:          fills) and 43% `MULTI_AUTO_COB` (multi-leg).
#:   both   carries the badge AND routed as ISO. The strictest reading.
#:
#: Measured over 18-23 September: `iso` yields about 1 alert a session through
#: the full screen, `badge` about 13.
#:
#: **The badge admits multi-leg prints.** A `MULTI_*_COB` is one leg of a
#: spread, so the aggressor side on it describes that leg, not the position.
#: `direction` will still be assigned and should be trusted less there.
GOLDEN_MODES = {
    "iso": {"trade_types": ("ISO",), "golden": None},
    "badge": {"trade_types": None, "golden": True},
    "both": {"trade_types": ("ISO",), "golden": True},
}

CALL_SIDES = {
    "any": None,
    "bullish": ("ASK", "ABOVE_ASK"),
    "above-ask": ("ABOVE_ASK",),
}

SIDE_PHRASE = {
    "ABOVE_ASK": "*paid THROUGH the offer*",
    "ASK": "lifted the ask",
    "BID": "hit the bid",
    "BELOW_BID": "hit below the bid",
}


def session_today() -> str:
    return pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d")


def now_et() -> pd.Timestamp:
    """The loop's clock: one place, so a test can move time."""
    return pd.Timestamp.now(tz="America/New_York")


#: NYSE full-day closures (weekday dates only; a Saturday holiday observed on the
#: Friday is listed as that Friday). Without them the loop polls a closed market: on
#: 2026-12-25 it posted the empty-feed warning and a "0 sweeps" close summary. Half
#: days (13:00 close) are left alone: the morning has prints and the summary still
#: posts at 16:00. Extend before 2028; the loop warns once at start when it runs out.
NYSE_HOLIDAYS = frozenset({
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
})
HOLIDAYS_THROUGH = max(NYSE_HOLIDAYS)[:4]


def market_is_open(now: pd.Timestamp | None = None) -> bool:
    """Weekday, not an NYSE holiday, 09:30-16:00 ET."""
    now = now or pd.Timestamp.now(tz="America/New_York")
    return (now.weekday() < 5 and now.strftime("%Y-%m-%d") not in NYSE_HOLIDAYS
            and MARKET_OPEN <= now.strftime("%H:%M") <= MARKET_CLOSE)


def ledger_path(session: str) -> Path:
    return ALERT_DIR / f"alerts_{session}.parquet"


def load_ledger(session: str) -> pd.DataFrame:
    path = ledger_path(session)
    if path.is_file():
        return pd.read_parquet(path)
    return pd.DataFrame(columns=LEDGER_COLUMNS)


def post_alert(poster, text: str) -> tuple[str | None, str | None]:
    """Post one alert. Returns the (channel, ts) of the Slack message, which the
    paper trader threads its replies under, or (None, None) when there is none.

    With a bot token the channel is named explicitly: that sends the post down
    `chat.postMessage`, which returns the ts, even where a webhook is also
    configured (a webhook post returns no ts). Webhook-only keeps the webhook.
    Raises whatever the poster raises; the caller decides what a failure costs.
    """
    kw = {}
    if getattr(poster, "_token", None) and getattr(poster, "channel", None):
        kw["channel"] = poster.channel
    resp = poster.post(text, **kw)
    if not isinstance(resp, dict):
        return None, None
    ts, channel = resp.get("ts"), resp.get("channel")
    ts = ts.strip() if isinstance(ts, str) and ts.strip() else None
    channel = channel.strip() if isinstance(channel, str) and channel.strip() else None
    return (channel, ts) if ts else (None, None)


def post_alerts(poster, fresh: pd.DataFrame, spx: float | None = None,
                hedge_budget: float | None = None) -> pd.DataFrame:
    """Print and post every fresh alert; return `fresh` with `slack_channel` and
    `slack_ts` filled in (None where nothing was posted). A posting failure is
    printed and never raised: the print is the fallback record, and losing the
    watcher to Slack would lose every later alert too."""
    channels: list[str | None] = []
    stamps: list[str | None] = []
    for row in fresh.itertuples():
        text = format_alert(row, spx, hedge_budget)
        print(f"\n{text}\n")
        channel = ts = None
        if poster:
            try:
                channel, ts = post_alert(poster, text)
            except Exception as exc:  # noqa: BLE001
                print(f"  slack: not sent ({exc})", file=sys.stderr)
        channels.append(channel)
        stamps.append(ts)
    out = fresh.copy()
    out["slack_channel"] = pd.Series(channels, index=fresh.index, dtype=object)
    out["slack_ts"] = pd.Series(stamps, index=fresh.index, dtype=object)
    return out


class FeedHealth:
    """Tells the channel when polling fails or the feed goes empty, and when it is back.

    error(): a poll raised. After FEED_ALARM_AFTER of nothing but failures the channel
    gets one ⚠️ line with the first failure's time, the count and the last error, then
    one every FEED_ALARM_REPEAT while it lasts. ok(): a poll worked; if the alarm was
    out, one ✅ line. A feed that answers but returns no prints at all for
    FEED_EMPTY_AFTER of market time gets one ⚠️ a session (a holiday looks the same,
    and the line says so). Posting never raises: losing the watcher to Slack would
    lose every later alert too."""

    def __init__(self, poster, after: float = FEED_ALARM_AFTER, repeat: float = FEED_ALARM_REPEAT,
                 empty_after: float = FEED_EMPTY_AFTER) -> None:
        self.poster, self.after, self.repeat, self.empty_after = poster, after, repeat, empty_after
        self.first_err: pd.Timestamp | None = None
        self.alarmed_at: pd.Timestamp | None = None
        self.n_err = 0
        self.last_err = ""
        self.session: str | None = None
        self.first_poll: pd.Timestamp | None = None
        self.last_flow: pd.Timestamp | None = None
        self.empty_alarmed = False
        self.said: list[str] = []

    def _say(self, text: str) -> None:
        print(f"\n{text}\n", file=sys.stderr)
        self.said.append(text)
        if not self.poster:
            return
        try:
            post_alert(self.poster, text)
        except Exception as exc:  # noqa: BLE001
            print(f"  slack: feed alarm not sent ({exc})", file=sys.stderr)

    def error(self, now: pd.Timestamp, exc: BaseException) -> None:
        self.n_err += 1
        self.last_err = f"{type(exc).__name__}: {str(exc)[:200]}"
        if self.first_err is None:
            self.first_err = now
        down = (now - self.first_err).total_seconds()
        due = ((self.alarmed_at is None and down >= self.after)
               or (self.alarmed_at is not None and (now - self.alarmed_at).total_seconds() >= self.repeat))
        if due:
            self.alarmed_at = now
            self._say(f"⚠️ alerter · no successful poll since {self.first_err:%a %H:%M} ET "
                      f"({down / 60:.0f} min, {self.n_err} errors) · alerts are NOT going out · "
                      f"last: {self.last_err}")

    def ok(self, now: pd.Timestamp, flow: int | None = None) -> None:
        if self.alarmed_at is not None:
            down = (now - self.first_err).total_seconds() / 60
            self._say(f"✅ alerter · feed back at {now:%H:%M} ET after {down:.0f} min "
                      f"({self.n_err} errors) · alerts are going out again")
        self.first_err, self.alarmed_at, self.n_err, self.last_err = None, None, 0, ""
        session = now.strftime("%Y-%m-%d")
        if session != self.session:
            self.session, self.first_poll, self.last_flow, self.empty_alarmed = session, now, None, False
        if flow is None:
            return
        if flow > 0:
            if self.empty_alarmed:
                self._say(f"✅ alerter · prints are coming in again ({now:%H:%M} ET)")
            self.empty_alarmed, self.last_flow = False, now
            return
        since = self.last_flow or self.first_poll
        if not self.empty_alarmed and (now - since).total_seconds() >= self.empty_after:
            self.empty_alarmed = True
            self._say(f"⚠️ alerter · the feed answers but has returned no prints at all since "
                      f"{since:%H:%M} ET ({(now - since).total_seconds() / 60:.0f} min) · "
                      f"a market holiday, or a feed or subscription problem")


GATE_LABELS = {"premium": "premium", "delta": "delta", "direction": "no direction",
               "dte": "days to expiry", "zero_oi": "zero OI", "vol_oi": "vol/OI",
               "min_oi": "OI", "call_side": "call side", "contract": "call/put",
               "side": "side", "trade_type": "trade type", "expiry": "expiry",
               "signal_time": "time", "fund": "fund/ETF", "ticker": "excluded ticker"}


def _miss_detail(row, gate: str, kw: dict) -> str:
    """What the one failed gate saw, against its limit."""
    if gate == "dte":
        lo, hi = kw.get("dte_band", (0.0, float("inf")))
        iso = kw.get("iso_dte_max")
        cap = iso if (iso is not None and row["tradeType"] == "ISO") else hi
        return f"{row['dte']:.0f} dte (cap {cap:g})" if row["dte"] > cap else f"{row['dte']:.0f} dte (min {lo:g})"
    if gate == "delta":
        lo, hi = kw.get("delta_band", (DELTA_MIN, DELTA_MAX))
        return f"Δ {row['absdelta']:.2f} (band {lo:g}-{hi:g})"
    if gate == "vol_oi":
        return f"vol/OI {row['vol_oi']:.1f} (min {kw.get('min_vol_oi'):g})"
    if gate == "min_oi":
        return f"OI {row['openInterest']:.0f} (min {kw.get('min_oi')})"
    if gate in ("side", "call_side"):
        return f"side {row['tradeSideCode']}"
    if gate == "contract":
        return f"{row['contractType'].lower()}s off"
    if gate == "expiry":
        return f"expiry {row['expirationDate']} outside the window"
    return GATE_LABELS.get(gate, gate)


#: Lower premium floors the close summary re-runs the screen at, as a check that the
#: feed and the screen are working on a quiet day: nothing is posted or traded at these.
SHADOW_FLOORS = (500_000, 250_000)


def shadow_counts(frame: pd.DataFrame, screen_kw: dict,
                  floors: tuple[float, ...] = SHADOW_FLOORS) -> str:
    """How many prints would have passed the live screen at each lower floor, every
    other gate unchanged. Counting only: the alerter never posts or trades these."""
    kw = {k: v for k, v in screen_kw.items() if k != "premium_floor"}
    out = []
    for f in floors:
        sub = frame[frame["premium"] >= f] if len(frame) else frame
        n = int(pd.DataFrame(gates(sub, premium_floor=f, **kw), index=sub.index)
                .all(axis=1).sum()) if len(sub) else 0
        out.append(f"${f / 1e3:g}k → {n:,} of {len(sub):,}")
    return "at lower floors (count only, not alerted): " + " · ".join(out)


def day_summary(session: str, frame: pd.DataFrame | None, screen_kw: dict, alerted: int,
                as_of: pd.Timestamp | None = None, top: int = 3) -> str:
    """One line for the close of a day with no alerts, so a quiet channel is never
    ambiguous: how many prints over the alert floor the feed carried, what blocked them,
    and the biggest near misses (one gate away, by premium, a contract's prints summed).

    "Blocked by" counts a print once per gate it fails, so the counts can add to more
    than the total. Structural gates (trade type, funds, excluded tickers, zero OI, no
    direction) block but are never near misses: they are choices about what kind of
    print alerts, not about how close it came."""
    kw = dict(screen_kw)
    floor = kw.get("premium_floor", PREMIUM_FLOOR)
    head = f"📭 alerter · {session} close · {alerted} alerts"
    if frame is None:
        return f"{head} · no successful poll today, nothing to summarise"
    when = f" (feed as of {as_of:%H:%M} ET)" if as_of is not None else ""
    big = frame[frame["premium"] >= floor] if len(frame) else frame
    if not len(big):
        line = (f"{head} · the feed carried {len(frame):,} sweeps, none ≥ ${floor / 1e6:g}M"
                f"{when}")
        return f"{line}\n{shadow_counts(frame, kw)}" if len(frame) else line
    g = pd.DataFrame(gates(big, **kw), index=big.index)
    passed = int(g.all(axis=1).sum())
    blocked = (~g).sum().sort_values(ascending=False)
    blocked = blocked[blocked > 0]
    parts = [f"{GATE_LABELS.get(k, k)} {v:,}" for k, v in blocked.items()]
    line = (f"{head} · {len(big):,} sweeps ≥ ${floor / 1e6:g}M on the tape{when}, "
            f"{passed} passed the screen")
    if passed:
        line += " (dropped by the flow-history filter)"
    if parts:
        line += " · blocked by: " + " · ".join(parts)
    fails = (~g).sum(axis=1)
    one = big[fails == 1]
    if len(one):
        gate = (~g.loc[one.index]).idxmax(axis=1)
        one = one.assign(_gate=gate)
        one = one[~one["_gate"].isin(STRUCTURAL_GATES)]
    near = []
    if len(one):
        grp = (one.groupby(["ticker", "contractType", "strikePrice", "expirationDate", "_gate"],
                           sort=False)
                  .agg(premium=("premium", "sum"), n=("premium", "size"),
                       first=("ts", "min"))
                  .sort_values("premium", ascending=False).head(top))
        for (tk, ct, k, exp, gate), r in grp.iterrows():
            sample = one[(one["ticker"] == tk) & (one["contractType"] == ct)
                         & (one["strikePrice"] == k) & (one["expirationDate"] == exp)].iloc[0]
            prints = f"{r['n']} prints" if r["n"] > 1 else "1 print"
            near.append(f"{tk} {k:g}{ct[0]} {exp} · ${r['premium'] / 1e6:.1f}M in {prints} · "
                        f"missed on {_miss_detail(sample, gate, kw)}")
    if near:
        line += "\nclosest misses:\n" + "\n".join(f"• {n}" for n in near)
    return f"{line}\n{shadow_counts(frame, kw)}"



def _alerted(ledger: pd.DataFrame) -> int:
    """Alerts already posted this session, by the ledger: a cold-start backlog row is
    in the ledger too, but was never posted and so has no Slack ts."""
    return int(ledger["slack_ts"].notna().sum()) if "slack_ts" in ledger.columns else 0


def post_close_summary(poster, text: str) -> None:
    """The close line. Never raises: it is the last thing a session does, and a Slack
    failure here must not take the next session's alerts with it."""
    print(f"\n{text}\n", file=sys.stderr)
    if not poster:
        return
    try:
        post_alert(poster, text)
    except Exception as exc:  # noqa: BLE001
        print(f"  slack: close summary not sent ({exc})", file=sys.stderr)


def append_ledger(session: str, rows: pd.DataFrame) -> None:
    ALERT_DIR.mkdir(parents=True, exist_ok=True)
    keep = [c for c in LEDGER_COLUMNS if c in rows.columns]
    combined = pd.concat([load_ledger(session), rows[keep]], ignore_index=True)
    combined.to_parquet(ledger_path(session), index=False)


def _et(value: str, end_of_day: bool = False) -> pd.Timestamp:
    """Parse a user-supplied date or datetime as Eastern.

    A bare `YYYY-MM-DD` used as an upper bound means the end of that day. Read
    literally it would mean 00:00, so `--signal-max 2026-09-22` would exclude
    the entire session it names — a filter that silently returns nothing is
    worse than one that errors.
    """
    stamp = pd.Timestamp(value)
    if end_of_day and stamp == stamp.normalize() and len(str(value).strip()) <= 10:
        stamp = stamp + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    return stamp.tz_localize("America/New_York") if stamp.tz is None else stamp


def vol_oi(flow: pd.DataFrame) -> pd.Series:
    """Today's volume over prior open interest. NaN where OI is zero.

    NaN rather than infinity, because a zero-OI contract is a *new strike*
    rather than a contract with an enormous ratio, and the two deserve
    different words in an alert.
    """
    oi = flow["openInterest"].where(flow["openInterest"] > 0)
    return flow["volume"] / oi


def vol_oi_band(ratio: float, open_interest) -> str:
    """The interpretation attached to a ratio. Says fresh, never says which way."""
    if open_interest is not None and not pd.isna(open_interest) and open_interest == 0:
        return VOL_OI_NEW
    if pd.isna(ratio):
        return "?"
    for threshold, label in VOL_OI_BANDS:
        if ratio < threshold:
            return label
    return VOL_OI_EXTREME


def prepare(flow: pd.DataFrame) -> pd.DataFrame:
    """Attach the derived columns every other function here expects."""
    if not len(flow):
        return flow
    flow = flow.copy()
    flow["absdelta"] = flow["greeks.delta"].abs()
    flow["direction"] = D.direction(flow)
    # Signed premium makes one-sidedness measurable: bullish adds, bearish
    # subtracts, and a print with no aggressor counts zero rather than being
    # forced onto a side. Mirrors directional.load().
    flow["signed_premium"] = flow["premium"] * flow["direction"].map(
        {"BULL": 1, "BEAR": -1}).fillna(0)
    flow["vol_oi"] = vol_oi(flow)
    return flow


def screen(flow: pd.DataFrame, premium_floor: float = PREMIUM_FLOOR,
           delta_band: tuple[float, float] = (DELTA_MIN, DELTA_MAX),
           dte_band: tuple[float, float] = (0.0, float("inf")),
           iso_dte_max: float | None = None,
           min_vol_oi: float = 0.0, min_oi: int = 0,
           call_side: str = "any",
           contract_types: tuple[str, ...] = (),
           sides: tuple[str, ...] = (),
           trade_types: tuple[str, ...] = (),
           expiry_min: str | None = None, expiry_max: str | None = None,
           signal_min: str | None = None, signal_max: str | None = None,
           exclude_funds: bool = True,
           exclude_tickers: tuple[str, ...] = ()) -> pd.DataFrame:
    """Apply the per-print alert screen to a frame of ISO sweep prints.

    Every band is inclusive at both ends. Defaults are the permissive ones
    except `delta_band`, so adding a parameter never silently narrows what
    already alerts.

    `exclude_tickers` defaults to **empty**, unlike `directional.triggers()`,
    which drops SNDK. That exclusion is about what a contract costs to buy, not
    about whether the print is a real signal — a position-sizing rule has no
    business suppressing an alert. Pass it explicitly if you want it.

    **Zero open interest never passes**, whatever the flags say. A contract
    nobody held at the prior close is a strike with no history to read the
    print against, and it was asked for as a gate rather than a floor: not
    something a deployment can switch off by leaving `min_oi` at zero. A
    *missing* open interest is unknown rather than zero and is let through,
    by this and by every floor below.

    `min_vol_oi` has no new-strike exemption any more. It used to let a
    zero-OI contract past any ratio floor as the freshest thing on the tape;
    with the gate above, that contract cannot alert at all, so the exemption
    would only have contradicted it.

    `contract_types` keeps only CALL or only PUT; `sides` keeps only the named
    aggressor sides; `trade_types` keeps only the named routing types (`ISO`,
    `AUTO`, `MULTI_AUTO_COB` and the rest). All are empty by default, meaning
    no constraint.

    `trade_types` filters what was already pulled, so it composes with any
    `GOLDEN_MODES` choice rather than replacing it. Note what that combination
    costs in badge mode: only ~3% of badge prints are ISO, so
    `trade_types=("ISO",)` there took 63 alerts to 3 over four sessions.

    There is no separate sentiment filter because there is no separate thing to
    filter: the vendor's `sentimentType` agrees with `direction` on 100% of
    prints (BULLISH/BEARISH/NEUTRAL against BULL/BEAR/None), being the same
    function of contract type and aggressor side. Filtering `direction` *is*
    filtering sentiment.

    `call_side` constrains CALL prints only — see `CALL_SIDES`. Puts pass
    whatever they did, which is the asymmetry being asked for, not a bug.

    `expiry_min` / `expiry_max` bound the **absolute** expiration date, as
    `YYYY-MM-DD`. They are independent of `dte_band`, which bounds the same
    thing relatively; use the absolute form to pin one expiry cycle and the
    relative form for a rolling window.

    `iso_dte_max`, when set, replaces the top of `dte_band` for ISO prints
    only: the short-dated cap applies to everything else, while ISO may run
    further out (2026-12-05: weeklies only, "for ISO it can be longer").

    `signal_min` / `signal_max` bound **when the print happened** — the date
    the signal was given, not the date it expires. Both accept `YYYY-MM-DD` or
    `YYYY-MM-DD HH:MM`, read as Eastern. A bare date on `signal_max` means the
    end of that day rather than midnight at its start, so
    `signal_min=signal_max="2026-09-22"` selects that whole session instead of
    nothing, which is what anyone typing one date means.

    `min_oi` is the stricter, opt-in floor above the gate. Open interest is
    an integer, so "greater than 1" is `min_oi=2`.
    """
    if not len(flow):
        return flow
    if "direction" not in flow.columns:
        flow = prepare(flow)
    hit = pd.concat(gates(flow, premium_floor=premium_floor, delta_band=delta_band,
                          dte_band=dte_band, iso_dte_max=iso_dte_max, min_vol_oi=min_vol_oi,
                          min_oi=min_oi, call_side=call_side, contract_types=contract_types,
                          sides=sides, trade_types=trade_types, expiry_min=expiry_min,
                          expiry_max=expiry_max, signal_min=signal_min, signal_max=signal_max,
                          exclude_funds=exclude_funds, exclude_tickers=exclude_tickers),
                    axis=1).all(axis=1)
    return flow[hit].sort_values("ts").reset_index(drop=True)


#: Gates a print can fail that are a choice about *what kind* of print alerts, not how
#: close it came: a near miss on one of these is not a near miss (day_summary).
STRUCTURAL_GATES = ("direction", "zero_oi", "trade_type", "fund", "ticker", "signal_time")


def gates(flow: pd.DataFrame, premium_floor: float = PREMIUM_FLOOR,
          delta_band: tuple[float, float] = (DELTA_MIN, DELTA_MAX),
          dte_band: tuple[float, float] = (0.0, float("inf")),
          iso_dte_max: float | None = None,
          min_vol_oi: float = 0.0, min_oi: int = 0,
          call_side: str = "any",
          contract_types: tuple[str, ...] = (),
          sides: tuple[str, ...] = (),
          trade_types: tuple[str, ...] = (),
          expiry_min: str | None = None, expiry_max: str | None = None,
          signal_min: str | None = None, signal_max: str | None = None,
          exclude_funds: bool = True,
          exclude_tickers: tuple[str, ...] = ()) -> dict[str, pd.Series]:
    """`screen`'s gates by name, each a boolean Series (True = passes). A print alerts
    when it passes all of them; `screen` is exactly that, so the close summary's
    "blocked by" counts are the screen itself rather than a copy of it. Only the gates
    a deployment switched on are present. `flow` must already be `prepare`d."""
    if call_side not in CALL_SIDES:
        raise ValueError(f"call_side must be one of {sorted(CALL_SIDES)}")
    lo, hi = delta_band
    dte_lo, dte_hi = dte_band
    if iso_dte_max is not None:
        dte_hi = flow["tradeType"].eq("ISO").map({True: iso_dte_max, False: dte_hi})
    g = {"premium": flow["premium"] >= premium_floor,
         "delta": flow["absdelta"].between(lo, hi),
         "direction": flow["direction"].notna(),
         "dte": flow["dte"].ge(dte_lo) & flow["dte"].le(dte_hi),
         # The zero-OI gate. Unconditional, and not the same test as the
         # floor below: a null here is unknown and passes, where a literal
         # zero never does.
         "zero_oi": flow["openInterest"].fillna(-1) != 0}
    if min_vol_oi > 0:
        g["vol_oi"] = flow["vol_oi"] >= min_vol_oi
    if min_oi > 0:
        # A null open interest is unknown, not zero, so it is not silently
        # treated as failing a floor it was never measured against.
        g["min_oi"] = flow["openInterest"].fillna(min_oi) >= min_oi
    allowed = CALL_SIDES[call_side]
    if allowed:
        is_call = flow["contractType"] == "CALL"
        g["call_side"] = ~is_call | (flow["tradeSideCode"].isin(allowed)
                                     & (flow["direction"] == "BULL"))
    if contract_types:
        g["contract"] = flow["contractType"].isin(contract_types)
    if sides:
        g["side"] = flow["tradeSideCode"].isin(sides)
    if trade_types:
        g["trade_type"] = flow["tradeType"].isin(trade_types)
    if expiry_min or expiry_max:
        e = pd.Series(True, index=flow.index)
        if expiry_min:
            e &= flow["expirationDate"] >= expiry_min
        if expiry_max:
            e &= flow["expirationDate"] <= expiry_max
        g["expiry"] = e
    if signal_min or signal_max:
        t = pd.Series(True, index=flow.index)
        if signal_min:
            t &= flow["ts"] >= _et(signal_min)
        if signal_max:
            t &= flow["ts"] <= _et(signal_max, end_of_day=True)
        g["signal_time"] = t
    if exclude_funds:
        g["fund"] = ~D.is_fund(flow)
    if exclude_tickers:
        g["ticker"] = ~flow["ticker"].isin(exclude_tickers)
    return {k: v.fillna(False).astype(bool) if v.dtype == object else v for k, v in g.items()}


#: Strike proximity counted as "the same neighbourhood", as a fraction of the
#: trigger's strike. 10% is wide enough that 85/90/95 on a $87 name all count,
#: narrow enough that a $11 strike does not absorb a $30 one.
STRIKE_NEIGHBOURHOOD = 0.10


def context(session: str, lookback: int = LOOKBACK_SESSIONS,
            premium_min: float = CONTEXT_PREMIUM,
            golden: str = "iso") -> pd.DataFrame:
    """Prior sessions of ISO sweep flow, for judging recurrence.

    Pulled at a much lower premium floor than the alert itself: a $200k print
    does not deserve an alert but is real evidence that a name is being worked.
    Six sessions is roughly 1,900 rows and under two seconds, so this is
    refreshed once per session rather than per poll.

    Returns empty when `lookback` is 0, which disables recurrence entirely.
    """
    if lookback <= 0:
        return pd.DataFrame()
    end = pd.Timestamp(session) - pd.Timedelta(days=1)
    start = end - pd.Timedelta(days=lookback * 2 + 4)   # calendar slack for weekends
    frame = F.sweeps(start=start.strftime("%Y-%m-%d"),
                     end=end.strftime("%Y-%m-%d"), premium_min=premium_min,
                     **GOLDEN_MODES[golden])
    if not len(frame):
        return frame
    sessions = sorted(frame["session"].unique())[-lookback:]
    return prepare(frame[frame["session"].isin(sessions)]).reset_index(drop=True)


def recurrence(hits: pd.DataFrame, flow: pd.DataFrame) -> pd.DataFrame:
    """Attach repeated-flow features to each alert, point-in-time.

    One large print can be a hedge. The same direction turning up again and
    again in a name — especially near the same strike or expiry — is the thing
    worth noticing, so every feature here counts only prints that had **already
    happened** when the trigger printed.

    `conviction` is net over gross signed premium in [-1, +1] and `aligned` is
    that signed toward the trigger's own direction, so +1 means the prior flow
    agreed completely and -1 means it was entirely the other way. The ratio is
    used rather than a count because a raw count of prior sweeps correlates
    +0.41 with merely being a heavily traded name and only -0.03 with the
    ratio: counting selects the usual suspects, not conviction.

    Returns `hits` unchanged, plus null feature columns, when there is no
    context to judge against — a missing history is not a reason to drop a
    signal.
    """
    blank = {"prior_n": pd.NA, "same_dir_n": pd.NA, "opp_dir_n": pd.NA,
             "conviction": float("nan"), "aligned": float("nan"),
             "same_expiry_n": pd.NA, "near_strike_n": pd.NA,
             "lookback_sessions": 0}
    if not len(hits):
        return hits
    # `session` is what orders the lookback. The live feed always supplies it;
    # a hand-built frame may not, and losing enrichment beats losing the alert.
    if not len(flow) or "session" not in flow or "session" not in hits:
        return hits.assign(**blank)

    combined = pd.concat([flow, hits], ignore_index=True)
    combined = combined.drop_duplicates(subset="id").sort_values("ts")

    scored = D.confirm(combined, hits, lookback_sessions=len(
        combined["session"].unique()))

    extra = []
    for row in hits.itertuples():
        window = combined[(combined["ticker"] == row.ticker)
                          & (combined["ts"] < row.ts)]
        same_dir = window[window["direction"] == row.direction]
        span = abs(row.strikePrice) * STRIKE_NEIGHBOURHOOD
        extra.append({
            "same_expiry_n": int((same_dir["expirationDate"] == row.expirationDate).sum()),
            "near_strike_n": int((same_dir["strikePrice"] - row.strikePrice).abs().le(span).sum()),
            "lookback_sessions": int(flow["session"].nunique()),
        })
    return pd.concat([scored.reset_index(drop=True),
                      pd.DataFrame(extra)], axis=1)


def _num(value, fmt: str = ",.0f", dash: str = "?") -> str:
    """Format a number, or a dash when the vendor left the field empty."""
    return dash if value is None or pd.isna(value) else format(value, fmt)


def _fields(row) -> dict:
    """A plain dict of one row, whether it arrived as a namedtuple or a Series.

    Attribute access is not safe here. `size` is a real column in this feed and
    also a pandas attribute, so `row.size` on a Series silently returns the
    element count instead of the trade size — the right type, a plausible
    number, and completely wrong. Going through a dict removes the whole class
    of collision, `index` and `count` included.
    """
    if hasattr(row, "_asdict"):          # itertuples namedtuple
        return dict(row._asdict())
    return dict(row)                      # Series or mapping


def spx_level(session: str) -> float | None:
    """SPX, approximated as the last SPY print x 10.

    Uses the QD feed the watcher already authenticates against rather than
    adding an index subscription. Returns None when the pull fails — the hedge
    line is then omitted, which is the correct behaviour: a hedge sized off a
    guessed index level is worse than no hedge line at all.
    """
    try:
        bars = F.stock_bars("SPY", session, period="ONE_HOUR")
    except QuantDataError:
        return None
    if not len(bars) or "closePrice" not in bars:
        return None
    return float(bars["closePrice"].iloc[-1]) * SPX_PER_SPY


def hedge_line(row, spx: float | None, budget: float = HEDGE_BUDGET) -> str:
    """How much /MES neutralises this position's market beta.

    The position being hedged is **the contract in the alert, bought**, sized to
    `budget`. Long a call is positive delta, long a put negative, so the sign
    falls out of `direction` and the hedge direction with it: a bullish signal
    carries positive SPY-equivalent exposure and is hedged by *selling* futures.

        exposure  = beta x delta x 100 x contracts x spot      ($ of underlying)
        /MES      = -exposure / (SPX x 5)                      (contracts)

    `beta` comes from the cached table (`spy_betas.py`), not computed here: it
    needs 120 sessions of daily history per name, which is not something to put
    in the path of a signal that is actionable for minutes.

    Fractional contracts are reported as asked. They are **not tradeable** —
    /MES fills in whole contracts — so the rounded quantity and the beta the
    rounding leaves behind are shown beside it, because at these sizes the
    residual is often a large fraction of the hedge rather than a rounding
    detail.

    Prints must be single-leg swept orders to be sized at all — see
    `HEDGE_EXCLUDED_TYPES`. Returns "" when beta or the index level is
    unavailable. Every branch that
    cannot produce a number says so in the alert rather than falling back to a
    default, because a wrong hedge is a second position, not a missing one.
    """
    f = _fields(row)
    ticker = f["ticker"]

    kind = f.get("tradeType")
    kind = "" if kind is None or pd.isna(kind) else str(kind)
    if kind in HEDGE_EXCLUDED_TYPES or kind.startswith(HEDGE_EXCLUDED_PREFIXES):
        why = "multi-leg" if kind.startswith(HEDGE_EXCLUDED_PREFIXES) else "auction fill"
        return f"\nhedge: not sized — {kind} ({why}, delta is not the position's)"

    import spy_betas as B

    beta, stale = B.lookup(ticker)
    if beta is None:
        return f"\n/MES hedge: no beta for {ticker} (run spy_betas.py)"
    if spx is None:
        return "\n/MES hedge: SPX level unavailable"

    price, spot, delta = f.get("optionPrice"), f.get("stockPrice"), f.get("absdelta")
    if any(v is None or pd.isna(v) for v in (price, spot, delta)) or price <= 0:
        return ""

    per_contract = float(price) * 100
    contracts = int(budget // per_contract)
    if contracts < 1:
        return (f"\n/MES hedge: 1 contract costs ${per_contract:,.0f}, "
                f"over the ${budget:,.0f} budget")

    signed = float(delta) if f["direction"] == "BULL" else -float(delta)
    exposure = beta * signed * 100 * contracts * float(spot)
    mes = -exposure / (spx * MES_MULT)

    verb = "SELL" if mes < 0 else "BUY"
    whole = round(mes)
    if whole == 0:
        residual = f"under 1 contract — leaves ${abs(exposure):,.0f} unhedged if skipped"
    else:
        # exposure + mes*SPX*MULT == 0 by construction, so rounding mes to
        # `whole` leaves exactly this much market exposure on the book.
        left = exposure + whole * spx * MES_MULT
        residual = f"{verb} {abs(whole)} whole -> ${abs(left):,.0f} left unhedged"

    warn = f" · beta {stale}d old" if stale >= BETA_STALE_DAYS else ""
    return (f"\nhedge: {verb} {abs(mes):.2f} /MES  "
            f"({contracts} contract{'s' if contracts != 1 else ''} @ ${budget:,.0f} · "
            f"β {beta:.2f}{warn} · {'-' if exposure < 0 else ''}"
            f"${abs(exposure):,.0f} SPY-equiv · SPX {spx:,.0f})"
            f"\n  {residual}")


def monitor_line(f) -> str:
    """The "monitor closely" tag for ISO prints, else ""."""
    kind = f.get("tradeType")
    iso = kind is not None and not pd.isna(kind) and str(kind) == "ISO"
    dte = f.get("dte")
    long_dated = dte is not None and not pd.isna(dte) and dte >= MONITOR_DTE
    if not iso:
        return ""
    uid = os.environ.get(MONITOR_ID_ENV, "").strip()
    who = f"<@{uid}>" if uid else f"@{MONITOR_NAME}"
    who = " ".join([who] + [f"<@{i}>" for i in ISO_MONITOR_IDS])
    why = " · ".join(([f"{int(dte)}dte"] if long_dated else []) + ["ISO"])
    return f"\n👀 {who} monitor closely ({why}) · ISO: overnight hold OK only if hedged"


def format_alert(row, spx: float | None = None,
                 hedge_budget: float | None = None) -> str:
    """One print as a Slack message. Ticker, strike, expiry and type lead.

    Four lines, plus a fifth when recurrence context is available:
    *what contract*, *how it was read*, *what it cost*, *today's context*, and
    *how it sits against recent sessions*.

    `size` and `volume` are paired deliberately. `size` is this print alone;
    `volume` is everything that contract traded today, so the two together say
    whether the sweep IS the day's activity or merely joins it. Open interest
    is the denominator that makes volume mean something — volume above open
    interest is the standard read for positions being opened, not closed.

    Cost per contract is `optionPrice * 100`, shown because it is the number
    that decides whether a signal is actionable at all: SNDK prints near
    $13,550 a contract against IBRX at $169. `optionPrice * 100 * size`
    reconciles to `premium` within a rounding error, the gap being that a sweep
    fills at several prices while `optionPrice` reports one.

    `impliedVolatility` arrives already scaled as a percent (72.8, not 0.728).

    The routing type leads the second line, **bold when it is `ISO`**. In badge
    mode most prints are not: 52% are `AUTO` electronic fills and 43% are
    multi-leg `MULTI_*_COB`, whose aggressor side describes one leg rather than
    the position. Showing it costs nothing and makes that visible per alert,
    where filtering on it would cut 63 alerts to 3 over four sessions.

    When `hedge_budget` is set, a sixth section gives the /MES quantity that
    neutralises the position's beta to SPY — see `hedge_line`. Off by default,
    because it needs a cached beta table and would otherwise print a failure
    notice on every alert.
    """
    f = _fields(row)
    strike = f"{f['strikePrice']:,.2f}".rstrip("0").rstrip(".")
    arrow = "🟢" if f["direction"] == "BULL" else "🔴"
    side = SIDE_PHRASE.get(f["tradeSideCode"], f["tradeSideCode"])
    # The full date, not just the clock. Scrolling back through Slack, "13:27"
    # alone is unreadable — you are relying on Slack's own message timestamp to
    # tell you which session a signal belongs to, and that is the delivery time,
    # not the print time. They differ whenever the watcher restarts or catches up.
    when = pd.Timestamp(f["ts"]).tz_convert("America/New_York").strftime(
        "%a %d %b %H:%M:%S")
    dte = f"{int(f['dte'])}dte" if pd.notna(f.get("dte")) else "?dte"

    # `or "?"` is not enough: a missing value arrives as NaN, which is truthy,
    # so the alert would read "nan" where it means "not supplied".
    kind = f.get("tradeType")
    kind = "?" if kind is None or pd.isna(kind) else str(kind)
    # Bold only ISO: it is the one value that says the order genuinely swept
    # multiple exchanges, and bolding everything would emphasise nothing.
    kind = f"*{kind}*" if kind == "ISO" else kind

    spot = _num(f.get("stockPrice"), ",.2f")
    size = _num(f.get("size"))
    volume = _num(f.get("volume"))
    oi = _num(f.get("openInterest"))
    iv = _num(f.get("impliedVolatility"), ",.1f")

    price = f.get("optionPrice")
    each = _num(price, ",.2f")
    per_contract = _num(None if price is None or pd.isna(price) else price * 100)

    band = vol_oi_band(f.get("vol_oi", float("nan")), f.get("openInterest"))
    if band == VOL_OI_NEW:
        ratio = f" ({VOL_OI_NEW})"
    elif pd.isna(f.get("vol_oi", float("nan"))):
        ratio = ""
    else:
        ratio = f" ({f['vol_oi']:.1f}x — {band})"

    # The recurrence line is omitted rather than shown empty: with no context
    # pulled there is nothing to say, and "0 prior" would read as evidence of
    # absence rather than absence of evidence.
    recur = ""
    prior = f.get("prior_n")
    if prior is not None and not pd.isna(prior):
        days = int(f.get("lookback_sessions") or 0)
        same = int(f.get("same_dir_n") or 0)
        aligned = f.get("aligned")
        agree = ("" if aligned is None or pd.isna(aligned)
                 else f" · conviction {aligned:+.2f}")
        near = int(f.get("near_strike_n") or 0)
        expiry_n = int(f.get("same_expiry_n") or 0)
        recur = (f"\n{days}d flow: {int(prior)} prior · {same} same way"
                 f"{agree} · {near} near strike · {expiry_n} same expiry")

    hedge = "" if hedge_budget is None else hedge_line(row, spx, hedge_budget)

    return (
        f"{arrow} *{f['ticker']}* {f['contractType']} ${strike} "
        f"exp {f['expirationDate']} ({dte})\n"
        f"{kind} · {f['direction']} · {side} · Δ {f['absdelta']:.2f} · IV {iv}%\n"
        f"${f['premium']:,.0f} premium · ${each} ea · "
        f"${per_contract} per contract · {when} ET\n"
        f"spot ${spot} · size {size} · vol {volume} vs OI {oi}{ratio}"
        f"{recur}{hedge}{monitor_line(f)}"
    )


def poll(session: str, seen: set[str], premium_floor: float,
         exclude_tickers: tuple[str, ...] = (), ctx: pd.DataFrame | None = None,
         min_conviction: float | None = None, min_prior: int = 0,
         golden: str = "iso", stats: dict | None = None, **screen_kw) -> pd.DataFrame:
    """Fetch, screen, score recurrence, and return prints not already in `seen`.
    `stats`, when given, gets `flow`: how many prints the feed returned before any
    screen, so a feed that answers with nothing can be told from a quiet screen.

    Today's flow is fetched at the *context* floor rather than the alert floor,
    so sub-threshold prints on the same name still count toward recurrence.
    That costs about 0.2s a poll and is what makes intraday repetition visible
    at all.

    The recurrence filters let a print through when its features are null. A
    name with no history is unproven, not disproven, and dropping it would make
    the filter quietly reject every first sighting.
    """
    fetch_floor = min(CONTEXT_PREMIUM, premium_floor)
    flow = prepare(F.sweeps(session, premium_min=fetch_floor,
                            **GOLDEN_MODES[golden]))
    if stats is not None:
        stats["flow"] = len(flow)
        stats["frame"] = flow       # the whole session so far: the close summary reads it
        stats["screen"] = dict(premium_floor=premium_floor, exclude_tickers=exclude_tickers,
                               **screen_kw)
    if not len(flow):
        return pd.DataFrame()

    hits = screen(flow, premium_floor=premium_floor,
                  exclude_tickers=exclude_tickers, **screen_kw)
    if not len(hits):
        return hits
    fresh = hits[~hits["id"].astype(str).isin(seen)]
    if not len(fresh):
        return fresh

    history = (pd.concat([ctx, flow], ignore_index=True)
               if ctx is not None and len(ctx) else flow)
    fresh = recurrence(fresh.reset_index(drop=True), history)

    if min_prior:
        fresh = fresh[fresh["same_dir_n"].fillna(min_prior) >= min_prior]
    if min_conviction is not None:
        fresh = fresh[fresh["aligned"].fillna(min_conviction) >= min_conviction]
    return fresh.reset_index(drop=True)


def run(premium_floor: float = PREMIUM_FLOOR, interval: int = 60,
        once: bool = False, dry_run: bool = False, backfill: bool = False,
        exclude_tickers: tuple[str, ...] = (), session: str | None = None,
        delta_band: tuple[float, float] = (DELTA_MIN, DELTA_MAX),
        dte_band: tuple[float, float] = (0.0, float("inf")),
        iso_dte_max: float | None = None,
        min_vol_oi: float = 0.0, min_oi: int = 0, call_side: str = "any",
        contract_types: tuple[str, ...] = (), sides: tuple[str, ...] = (),
        trade_types: tuple[str, ...] = (),
        expiry_min: str | None = None, expiry_max: str | None = None,
        signal_min: str | None = None, signal_max: str | None = None,
        golden: str = "iso", lookback: int = LOOKBACK_SESSIONS,
        min_conviction: float | None = None, min_prior: int = 0,
        hedge_budget: float | None = None) -> int:
    poster = None
    if not dry_run:
        from execution.slack import Slack, SlackError
        try:
            poster = Slack()
        except SlackError as exc:
            print(f"FATAL: {exc}", file=sys.stderr)
            return 1

    session = session or session_today()
    screen_kw = dict(delta_band=delta_band, dte_band=dte_band,
                     iso_dte_max=iso_dte_max,
                     min_vol_oi=min_vol_oi, min_oi=min_oi,
                     call_side=call_side, contract_types=contract_types,
                     sides=sides, trade_types=trade_types,
                     expiry_min=expiry_min, expiry_max=expiry_max,
                     signal_min=signal_min, signal_max=signal_max)
    if golden not in GOLDEN_MODES:
        print(f"FATAL: --golden must be one of {sorted(GOLDEN_MODES)}", file=sys.stderr)
        return 1
    filters = dict(min_conviction=min_conviction, min_prior=min_prior,
                   golden=golden)

    def load_context(day: str) -> pd.DataFrame:
        if lookback <= 0:
            return pd.DataFrame()
        try:
            frame = context(day, lookback=lookback, golden=golden)
            print(f"context: {len(frame)} prints over "
                  f"{frame['session'].nunique() if len(frame) else 0} prior sessions")
            return frame
        except QuantDataError as exc:
            # Recurrence is enrichment, not the signal. Losing it must not stop
            # the watcher from alerting on today's prints.
            print(f"context unavailable, recurrence disabled: {str(exc)[:90]}",
                  file=sys.stderr)
            return pd.DataFrame()

    ledger = load_ledger(session)
    seen: set[str] = set(ledger["id"].astype(str)) if len(ledger) else set()
    cold = not len(ledger)

    dte_note = ("" if dte_band == (0.0, float("inf"))
                else f" · dte {dte_band[0]:g}-{dte_band[1]:g}")
    if iso_dte_max is not None:
        dte_note += f" (ISO {dte_band[0]:g}-{iso_dte_max:g})"
    voi_note = "" if min_vol_oi <= 0 else f" · vol/OI >= {min_vol_oi:g}"
    # The gate is always on, so the banner always says so; a floor above 1
    # subsumes it and is stated instead.
    oi_note = f" · OI >= {min_oi:,}" if min_oi > 1 else " · OI > 0"
    call_note = "" if call_side == "any" else f" · calls {call_side}"
    exp_note = "".join(f" · expiry {op} {v}" for op, v in
                       ((">=", expiry_min), ("<=", expiry_max)) if v)
    sig_note = "".join(f" · signal {op} {v}" for op, v in
                       ((">=", signal_min), ("<=", signal_max)) if v)
    gold_note = f" · golden={golden}"
    cp_note = f" · {'/'.join(contract_types).lower()} only" if contract_types else ""
    side_note = f" · side {'/'.join(sides).lower()}" if sides else ""
    hedge_note = ("" if hedge_budget is None
                  else f" · hedge /MES @ ${hedge_budget:,.0f}")
    type_note = f" · type {'/'.join(trade_types)}" if trade_types else ""
    print(f"session {session} · floor ${premium_floor:,.0f} · "
          f"delta {delta_band[0]}-{delta_band[1]}{dte_note}{voi_note}{oi_note}{call_note}{exp_note}{sig_note}{gold_note}{cp_note}{side_note}{type_note}{hedge_note} · "
          f"funds excluded · {len(seen)} already alerted")
    ctx = load_context(session)

    health = FeedHealth(poster)
    # Close summary (2026-12-21): on a day with no alerts, one line at the close with what
    # the screen saw, so "nothing qualified" and "something is wrong" look different.
    alerted_today = _alerted(ledger)
    last_ok: tuple[dict, pd.Timestamp] | None = None   # the session's last good poll
    summarised = False
    pending_cold = False
    if cold and not backfill:
        # Record the backlog as seen without posting it. Wanting to know about
        # a sweep in real time is not the same as wanting the morning replayed.
        try:
            backlog = poll(session, set(), premium_floor, exclude_tickers,
                           ctx=ctx, **filters, **screen_kw)
        except Exception as exc:  # noqa: BLE001
            # Not fatal any more (2026-12-21): exiting here restarted into the same failure
            # with no alarm. The backlog is marked at the first poll that works instead.
            print(f"cold start failed, retrying in the loop: {str(exc)[:160]}", file=sys.stderr)
            pending_cold = True
        else:
            if len(backlog):
                append_ledger(session, backlog)
                seen |= set(backlog["id"].astype(str))
                print(f"cold start: {len(backlog)} prints already today, marked seen "
                      f"(--backfill to post them)")

    if session[:4] > HOLIDAYS_THROUGH:
        print(f"warning: NYSE_HOLIDAYS ends in {HOLIDAYS_THROUGH}; holidays will be polled "
              f"as trading days until it is extended", file=sys.stderr)
    while True:
        now = now_et()
        if now.strftime("%Y-%m-%d") != session:
            session = now.strftime("%Y-%m-%d")     # rolled past midnight
            seen, cold = set(load_ledger(session)["id"].astype(str)), True
            alerted_today, last_ok, summarised = _alerted(load_ledger(session)), None, False
            print(f"--- new session {session} ---")
            ctx = load_context(session)            # yesterday is history now

        if market_is_open(now) and pending_cold:
            stats: dict = {}
            try:
                backlog = poll(session, set(), premium_floor, exclude_tickers,
                               ctx=ctx, stats=stats, **filters, **screen_kw)
                backlog = backlog[~backlog["id"].astype(str).isin(seen)] if len(backlog) else backlog
                if len(backlog):
                    append_ledger(session, backlog)
                    seen |= set(backlog["id"].astype(str))
                print(f"cold start (late): {len(backlog)} prints already today, marked seen")
                pending_cold = False
                health.ok(now, stats.get("flow"))
                last_ok = (stats, now)
            except Exception as exc:  # noqa: BLE001 — retried, and the channel hears if it lasts
                print(f"  feed error, retrying next poll: {str(exc)[:120]}", file=sys.stderr)
                health.error(now, exc)
        elif market_is_open(now):
            stats = {}
            try:
                fresh = poll(session, seen, premium_floor, exclude_tickers,
                             ctx=ctx, stats=stats, **filters, **screen_kw)
                # One index pull per pass with alerts, not one per alert: SPX
                # moves far less between two prints in the same poll than the
                # cost of a second call is worth.
                spx = spx_level(session) if (hedge_budget is not None
                                             and len(fresh)) else None
                if len(fresh):
                    # The ledger is written after the posts so each row carries
                    # its message's ts: the trader threads its replies there.
                    fresh = post_alerts(poster, fresh, spx, hedge_budget)
                    seen |= set(fresh["id"].astype(str))
                    append_ledger(session, fresh)
                    alerted_today += len(fresh)
                health.ok(now, stats.get("flow"))
                last_ok = (stats, now)
            except Exception as exc:  # noqa: BLE001 — any failure: retried, and the channel hears if it lasts
                print(f"  feed error, retrying next poll: {str(exc)[:120]}",
                      file=sys.stderr)
                health.error(now, exc)
        elif (last_ok is not None and not summarised
              and now.strftime("%H:%M") >= MARKET_CLOSE):
            # The first pass after the close of a session that polled. Days with alerts
            # say enough already; a quiet one gets one line on what the screen saw.
            summarised = True
            if alerted_today == 0:
                stats, at = last_ok
                try:
                    text = day_summary(session, stats.get("frame"), stats.get("screen", {}),
                                       alerted_today, as_of=at)
                except Exception as exc:  # noqa: BLE001 — a summary bug must not stop the loop
                    text = f"📭 alerter · {session} close · 0 alerts · (summary failed: {exc})"
                post_close_summary(poster, text)
        elif not once:
            print(f"\rmarket closed ({now:%H:%M} ET) — idle", end="", flush=True)

        if once:
            return 0
        time.sleep(interval)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--premium", type=float, default=PREMIUM_FLOOR,
                   help=f"minimum premium (default {PREMIUM_FLOOR:,})")
    p.add_argument("--interval", type=int, default=60, help="seconds between polls")
    p.add_argument("--once", action="store_true", help="single pass, then exit")
    p.add_argument("--dry-run", action="store_true", help="print alerts, post nothing")
    p.add_argument("--backfill", action="store_true",
                   help="on a fresh session, post the prints already on the tape")
    p.add_argument("--exclude", nargs="*", default=[], metavar="TICKER",
                   help="tickers to suppress (e.g. --exclude SNDK)")
    p.add_argument("--session", help="override the session date, YYYY-MM-DD")
    p.add_argument("--delta-min", type=float, default=DELTA_MIN)
    p.add_argument("--delta-max", type=float, default=DELTA_MAX)
    p.add_argument("--dte-min", type=float, default=0.0,
                   help="minimum days to expiry (default: no minimum)")
    p.add_argument("--dte-max", type=float, default=float("inf"),
                   help="maximum days to expiry (default: no maximum)")
    p.add_argument("--iso-dte-max", type=float, default=None,
                   help="maximum days to expiry for ISO prints, replacing "
                        "--dte-max for them only (default: same as --dte-max)")
    p.add_argument("--min-vol-oi", type=float, default=0.0, metavar="RATIO",
                   help="minimum volume/open-interest (default: off)")
    p.add_argument("--min-oi", type=int, default=0, metavar="N",
                   help="minimum open interest, inclusive, on top of the "
                        "built-in rule that zero open interest never alerts. "
                        "Open interest is an integer, so 'greater than 1' is "
                        "--min-oi 2")
    p.add_argument("--call-side", choices=sorted(CALL_SIDES), default="any",
                   help="what a CALL must have done: 'bullish' (ASK or "
                        "ABOVE_ASK) or 'above-ask' (strictly through the "
                        "offer). Puts are never constrained")
    p.add_argument("--expiry-min", metavar="YYYY-MM-DD",
                   help="earliest expiration date, inclusive")
    p.add_argument("--expiry-max", metavar="YYYY-MM-DD",
                   help="latest expiration date, inclusive")
    p.add_argument("--contract", nargs="*", default=[], choices=["CALL", "PUT"],
                   metavar="TYPE", help="keep only CALL or only PUT")
    p.add_argument("--side", nargs="*", default=[], metavar="SIDE",
                   choices=list(D.BUY_SIDES) + list(D.SELL_SIDES) + ["MID_MARKET"],
                   help="keep only these aggressor sides, e.g. --side ABOVE_ASK")
    p.add_argument("--trade-type", nargs="*", default=[], metavar="TYPE",
                   help="keep only these routing types, e.g. --trade-type ISO. "
                        "Composes with --golden rather than replacing it")
    p.add_argument("--golden", choices=sorted(GOLDEN_MODES), default="iso",
                   help="what counts as a golden sweep: 'iso' (routing), "
                        "'badge' (the vendor's isGoldenSweep) or 'both'")
    p.add_argument("--signal-min", metavar="WHEN",
                   help="earliest print time: YYYY-MM-DD or 'YYYY-MM-DD HH:MM', "
                        "Eastern")
    p.add_argument("--signal-max", metavar="WHEN",
                   help="latest print time. A bare date means the end of that day")
    p.add_argument("--lookback", type=int, default=LOOKBACK_SESSIONS,
                   metavar="SESSIONS",
                   help=f"prior sessions used to judge recurrence "
                        f"(default {LOOKBACK_SESSIONS}; 0 disables)")
    p.add_argument("--min-prior", type=int, default=0, metavar="N",
                   help="require N prior same-direction prints on the ticker")
    p.add_argument("--hedge-budget", type=float, default=None, metavar="USD",
                   help="append the /MES quantity that hedges the position's "
                        "SPY beta, sized to this option budget (e.g. "
                        f"--hedge-budget {HEDGE_BUDGET:,.0f}). Needs "
                        "data/spy_betas.parquet — run spy_betas.py")
    p.add_argument("--min-conviction", type=float, default=None, metavar="X",
                   help="require aligned conviction >= X, in [-1, 1]")
    args = p.parse_args()

    try:
        return run(premium_floor=args.premium, interval=args.interval,
                   once=args.once, dry_run=args.dry_run, backfill=args.backfill,
                   exclude_tickers=tuple(t.upper() for t in args.exclude),
                   session=args.session,
                   delta_band=(args.delta_min, args.delta_max),
                   dte_band=(args.dte_min, args.dte_max),
                   iso_dte_max=args.iso_dte_max,
                   min_vol_oi=args.min_vol_oi, min_oi=args.min_oi,
                   call_side=args.call_side, expiry_min=args.expiry_min,
                   expiry_max=args.expiry_max, signal_min=args.signal_min,
                   signal_max=args.signal_max,
                   contract_types=tuple(args.contract), sides=tuple(args.side),
                   trade_types=tuple(t.upper() for t in args.trade_type),
                   golden=args.golden,
                   lookback=args.lookback,
                   min_conviction=args.min_conviction, min_prior=args.min_prior,
                   hedge_budget=args.hedge_budget)
    except KeyboardInterrupt:
        print("\nstopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
