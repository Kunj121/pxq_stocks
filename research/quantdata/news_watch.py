"""Watchlist news — the Benzinga wire, via Quant Data, scored for a fixed set of tickers.

    python research/quantdata/news_watch.py run                      # poll and score to disk (default)
    python research/quantdata/news_watch.py scores                   # per-ticker pressure + net sentiment
    python research/quantdata/news_watch.py run --post               # the old Slack path, opt-in
    python research/quantdata/news_watch.py run --post --once --dry-run
    python research/quantdata/news_watch.py consensus                # per-firm analyst table
    python research/quantdata/news_watch.py seed                     # rebuild that table from history

Why this feed and not Alpaca's
------------------------------
Quant Data's `qd_get_news_articles` is the Benzinga wire: the ids are Benzinga's
(`benzinga.com/node/<id>` resolves to the article), the timestamps are
publication time, and every analyst action arrives as a one-line headline in a
fixed grammar that `parse_analyst` turns into firm / action / rating / target.
The NTSK Q3 FY27 release of 2026-12-02 (16:05 ET) was on this wire at 16:06.
Alpaca's news endpoint carried the same headline at 18:01: it is a half-hourly
batch from a different provider now, with no bodies. Neither serves bodies, so
this posts headlines and links.

What gets posted
----------------
One Slack message per ticker per poll, oldest line first. A headline tagged
with more than ROUNDUP_MAX tickers is a market roundup ("10 Stocks Moving
Premarket") and is dropped; a WIIM line ("why is it moving", written per
name) is kept up to WIIM_MAX. Analyst lines are rewritten from the parsed
fields and say where the target moved from, which the headline never does.

The per-firm analyst table
--------------------------
`state.json` keeps the latest action per (ticker, firm), seeded from the last
SEED_DAYS of headlines on first run and updated by every analyst line since.
`consensus` prints it beside the Robinhood ratings snapshot in
`rh_ratings.json` (analyst count, mean target). That snapshot is the anchor
for the firms the wire does not catch: on NTSK the wire has shown 17 of the 21
firms Robinhood counts, and a Bloomberg-style consensus needs the brokers' own
feeds. Refresh the snapshot from a Claude session (the Robinhood MCP is not
reachable from a script); the file records when it was taken.

Dedup and delivery
------------------
Every poll re-reads the last LOOKBACK_MIN minutes and posts what `state.json`
has not seen. An id is marked seen only after its message posted, so a Slack
outage (or a channel the bot has not been invited to yet) delays a headline
rather than losing it, for as long as the lookback window. Roundups are marked
seen without posting.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))
from client import QuantData, QuantDataError  # noqa: E402
import news_score as NS  # noqa: E402

ET = ZoneInfo("America/New_York")
WATCHLIST = ("NVDA", "NBIS", "NTSK", "CBRS", "NET", "AVGO", "PANW")
STATE_DIR = REPO / "data" / "news_watch"
STATE_PATH = STATE_DIR / "state.json"
RH_PATH = STATE_DIR / "rh_ratings.json"
SCORES_DIR = STATE_DIR / "scores"
RECENT_KEEP_H = 48
NODE_URL = "https://www.benzinga.com/node/{id}"

#: More tickers than this on one headline and it is a roundup, not news about
#: a name. WIIM lines are written per name even when a sector move tags many,
#: so they get more room.
ROUNDUP_MAX = 4
WIIM_MAX = 8
LOOKBACK_MIN = 120
COLD_START_HOURS = 24
SEEN_KEEP_DAYS = 3
SEED_DAYS = 180
MAX_LINES = 12
#: ET hours between which the fast interval applies. Earnings land after the
#: close and 8-Ks from 06:00, so the wire matters well outside the session.
DAY_START, DAY_END = 4, 20
ANALYST_TOPICS = ("ANALYST_RATINGS", "PRICE_TARGET", "UPGRADES", "DOWNGRADES",
                  "INITIATION", "REITERATION")
#: Topic tags worth showing beside a headline. The rest ("News", "Markets",
#: "Equities", "Tech"...) say nothing the ticker did not.
SHOW_TOPICS = {"Earnings": "earnings", "Guidance": "guidance", "M&A": "M&A",
               "Legal": "legal", "SEC": "SEC", "Government": "gov",
               "Regulations": "regulation", "Press Releases": "PR",
               "Management": "mgmt", "Contracts": "contract",
               "Offerings": "offering", "Buybacks": "buyback",
               "Dividends": "dividend", "Insider Trades": "insider",
               "Short Sellers": "short seller", "Rumors": "rumor",
               "Earnings Beats": "beat", "Earnings Misses": "miss",
               "After-Hours Center": "after hours",
               "Pre-Market Outlook": "premarket", "WIIM": "why it's moving"}

BUY = {"buy", "strong buy", "overweight", "outperform", "market outperform",
       "positive", "accumulate", "add", "conviction buy", "top pick"}
HOLD = {"hold", "neutral", "equal-weight", "equal weight", "market perform",
        "sector perform", "in-line", "in line", "peer perform", "sector weight",
        "perform", "mixed"}
SELL = {"sell", "underweight", "underperform", "reduce", "negative", "strong sell"}


# -- the wire ------------------------------------------------------------------
@dataclass
class Item:
    id: str
    ts_ms: int
    tickers: dict[str, str]          # ticker -> sentiment tag (always NEUTRAL in practice)
    title: str
    topics: tuple[str, ...]

    @property
    def url(self) -> str:
        return NODE_URL.format(id=self.id)

    @property
    def when(self) -> datetime:
        return datetime.fromtimestamp(self.ts_ms / 1000, tz=timezone.utc).astimezone(ET)


def parse_feed(text: str) -> tuple[list[Item], dict[str, str]]:
    """The tool's CSV, optionally under a `key=value` block, into Items plus meta."""
    meta: dict[str, str] = {}
    if "\n\n" in text:
        head, _, text = text.partition("\n\n")
        for line in head.splitlines():
            key, _, value = line.partition("=")
            if value:
                meta[key.strip()] = value.strip()
    items = []
    for row in csv.DictReader(io.StringIO(text)):
        tickers = {}
        for pair in (row.get("tickers") or "").split(";"):
            if ":" in pair:
                sym, _, tag = pair.partition(":")
                tickers[sym.strip()] = tag.strip()
            elif pair.strip():
                tickers[pair.strip()] = ""
        try:
            ts = int(float(row["publishedTime"]))
        except (KeyError, TypeError, ValueError):
            continue
        topics = tuple(t.strip() for t in (row.get("topics") or "").split(";") if t.strip())
        items.append(Item(str(row["id"]), ts, tickers, (row.get("title") or "").strip(), topics))
    return items, meta


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(qd: QuantData, tickers, start: datetime, end: datetime,
          topics=None, max_pages: int = 5) -> list[Item]:
    """Every article tagged with any of `tickers` in [start, end], newest first."""
    collected: list[Item] = []
    cursor = None
    for _ in range(max_pages):
        args = dict(tickers=list(tickers), startTime=_iso(start), endTime=_iso(end), size=100)
        if topics:
            args["topics"] = list(topics)
        if cursor:
            args["searchAfter"] = cursor
        items, meta = parse_feed(qd.call("qd_get_news_articles", **args))
        collected.extend(items)
        cursor = meta.get("nextSearchAfter")
        if not cursor or len(items) < 100:
            break
        cursor = cursor.split(",")
    return collected


# -- analyst headlines ----------------------------------------------------------
_ACTION = re.compile(
    r"^(?P<firm>.+?) (?P<action>Maintains|Reiterates|Upgrades|Downgrades|"
    r"Initiates Coverage On|Reinstates|Resumes|Assumes|Reaffirms|Reinitiates)\b"
    r"\s*(?P<rest>.*)$")
_PT = re.compile(r"\$(?P<pt>[0-9][0-9,]*(?:\.[0-9]+)?)")
_ON = re.compile(r"^(?P<rating>[A-Z][A-Za-z\- ]*?) [Oo]n ")
_TO = re.compile(r" to (?P<rating>[A-Z][A-Za-z\- ]*?)(?:,|$)")
_WITH = re.compile(r"[Ww]ith (?P<rating>[A-Z][A-Za-z\- ]*?) Rating")


def parse_analyst(title: str) -> dict | None:
    """Firm, action, rating, target and how the target moved — or None.

    Benzinga's analyst headlines come in a dozen fixed shapes:
      X Maintains Buy on N, Raises Price Target to $9
      X Reiterates Overweight on N, Maintains $9 Price Target
      X Upgrades N to Buy, Announces $9 Price Target
      X Downgrades N to Hold, Lowers Price Target to $9
      X Initiates Coverage On N with Overweight Rating, Announces Price Target of $9
      X Reiterates Hold on Nto Hold            (a malformed one the wire does emit)
    """
    m = _ACTION.match(title.strip())
    if not m:
        return None
    firm, action, rest = m.group("firm").strip(), m.group("action"), m.group("rest")
    rating = None
    if action in ("Maintains", "Reiterates", "Reaffirms") or " on " in f" {rest}":
        found = _ON.match(rest)
        rating = found.group("rating") if found else None
    if rating is None and action in ("Upgrades", "Downgrades"):
        found = _TO.search(rest)
        rating = found.group("rating") if found else None
    if rating is None:
        found = _WITH.search(rest)
        rating = found.group("rating") if found else None
    if rating is None and action in ("Maintains", "Reiterates"):
        return None                      # "Maintains Price Target" without a rating: not an action line
    pt_found = _PT.search(rest)
    pt = float(pt_found.group("pt").replace(",", "")) if pt_found else None
    low = rest.lower()
    if "raises" in low:
        move = "raises"
    elif "lowers" in low or "cuts" in low:
        move = "lowers"
    elif "announces" in low:
        move = "sets"
    elif pt is not None:
        move = "keeps"
    else:
        move = None
    return {"firm": firm, "action": action.lower().replace("initiates coverage on", "initiates"),
            "rating": rating.strip() if rating else None, "pt": pt, "move": move}


def rating_bucket(rating: str | None) -> str | None:
    if not rating:
        return None
    key = rating.lower().strip()
    if key in BUY:
        return "buy"
    if key in HOLD:
        return "hold"
    if key in SELL:
        return "sell"
    return None


# -- state ----------------------------------------------------------------------
def load_state(path: Path = STATE_PATH) -> dict:
    if path.is_file():
        try:
            state = json.loads(path.read_text())
            state.setdefault("seen", {})
            state.setdefault("analysts", {})
            return state
        except json.JSONDecodeError:
            print(f"state unreadable, starting fresh: {path}", file=sys.stderr)
    return {"seen": {}, "analysts": {}}


def save_state(state: dict, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
    os.replace(tmp, path)


def prune_seen(state: dict, now_ms: int, keep_days: int = SEEN_KEEP_DAYS) -> None:
    cutoff = now_ms - keep_days * 86_400_000
    state["seen"] = {k: v for k, v in state["seen"].items() if v >= cutoff}


def record_analyst(state: dict, ticker: str, item: Item, parsed: dict) -> dict | None:
    """Store the latest action per firm; return the firm's previous entry."""
    table = state["analysts"].setdefault(ticker, {})
    prev = previous_action(state, ticker, parsed["firm"], item.id)
    current = table.get(parsed["firm"])
    if current and current.get("id") != item.id and current.get("ts_ms", 0) > item.ts_ms:
        return prev                      # already have something newer (seeding out of order)
    table[parsed["firm"]] = {
        "rating": parsed["rating"], "pt": parsed["pt"], "action": parsed["action"],
        "move": parsed["move"], "date": item.when.strftime("%Y-%m-%d"),
        "ts_ms": item.ts_ms, "id": item.id,
        "prev_pt": prev.get("pt") if prev else None,
    }
    return prev


def previous_action(state: dict, ticker: str, firm: str, item_id: str) -> dict | None:
    """The firm's entry before `item_id`. The seed runs ahead of the live
    poll, so the stored "latest" is often this very headline; then the
    previous target is the one it recorded, not itself.
    """
    entry = (state["analysts"].get(ticker) or {}).get(firm)
    if not entry:
        return None
    if entry.get("id") == item_id:
        return {"pt": entry.get("prev_pt")} if entry.get("prev_pt") is not None else None
    return entry


# -- screening and formatting ---------------------------------------------------
def screen(item: Item, watch) -> tuple[str, list[str], str] | None:
    """(kind, our tickers, lead ticker) if the item should post, else None."""
    mine = [t for t in item.tickers if t in watch]
    if not mine:
        return None
    is_wiim = "WIIM" in item.topics
    if len(item.tickers) > (WIIM_MAX if is_wiim else ROUNDUP_MAX):
        return None
    if parse_analyst(item.title):
        kind = "analyst"
    elif is_wiim:
        kind = "wiim"
    else:
        kind = "news"
    return kind, mine, mine[0]


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _money(value: float | None) -> str:
    if value is None:
        return "?"
    return f"${value:,.0f}" if float(value).is_integer() else f"${value:,.2f}"


def analyst_line(parsed: dict, prev: dict | None) -> str:
    rating = parsed["rating"] or "?"
    verb = {"maintains": "keeps", "reiterates": "keeps", "upgrades": "*upgrades to*",
            "downgrades": "*downgrades to*", "initiates": "initiates at"}.get(
                parsed["action"], parsed["action"])
    text = f"{parsed['firm']} {verb} {rating}"
    if parsed["pt"] is not None:
        move = {"raises": "raises PT to", "lowers": "lowers PT to",
                "sets": "PT", "keeps": "PT"}.get(parsed["move"], "PT")
        text += f", {move} {_money(parsed['pt'])}"
        prev_pt = prev.get("pt") if prev else None
        if prev_pt is not None and prev_pt != parsed["pt"]:
            pct = (parsed["pt"] / prev_pt - 1) * 100
            text += f" (from {_money(prev_pt)}, {pct:+.0f}%)"
    return text


def format_post(ticker: str, entries: list[tuple[Item, str, list[str], dict | None, dict | None]],
                today=None) -> str:
    """One message for one ticker. `entries` are (item, kind, mine, parsed, prev), oldest first.

    A stamp carries the date when the line is not from `today` (an after-hours
    print sits in the same group as the next morning's notes).
    """
    today = today or datetime.now(ET).date()
    lines = [f"*{ticker}*  ·  {len(entries)} new"]
    shown = entries[-MAX_LINES:]
    if len(entries) > MAX_LINES:
        lines.append(f"• … {len(entries) - MAX_LINES} earlier lines omitted")
    for item, kind, mine, parsed, prev in shown:
        when = item.when
        stamp = when.strftime("%H:%M") if when.date() == today else when.strftime("%m-%d %H:%M")
        if kind == "analyst" and parsed:
            body = f"<{item.url}|{_esc(analyst_line(parsed, prev))}>"
        else:
            body = f"<{item.url}|{_esc(item.title)}>"
        tags = [SHOW_TOPICS[t] for t in item.topics if t in SHOW_TOPICS]
        if kind == "wiim" and "why it's moving" not in tags:
            tags.insert(0, "why it's moving")
        also = [t for t in mine[1:]]
        trail = ""
        if tags:
            trail += "  _" + " · ".join(dict.fromkeys(tags[:3])) + "_"
        if also:
            trail += f"  (also {', '.join(also)})"
        lines.append(f"• {stamp}  {body}{trail}")
    return "\n".join(lines)


# -- the loop ---------------------------------------------------------------------
def is_day(now: datetime) -> bool:
    return now.weekday() < 5 and DAY_START <= now.hour < DAY_END


def seed(qd: QuantData, state: dict, tickers, days: int = SEED_DAYS) -> int:
    """Fill the analyst table from `days` of analyst-topic headlines."""
    now = datetime.now(ET)
    items = fetch(qd, tickers, now - timedelta(days=days), now + timedelta(minutes=5),
                  topics=ANALYST_TOPICS, max_pages=15)
    count = 0
    for item in sorted(items, key=lambda i: i.ts_ms):
        parsed = parse_analyst(item.title)
        if not parsed:
            continue
        mine = [t for t in item.tickers if t in tickers]
        if len(mine) != 1:
            continue
        record_analyst(state, mine[0], item, parsed)
        count += 1
    return count


def process(items: list[Item], state: dict, tickers, poster, dry_run: bool,
            post: bool = True) -> tuple[int, int]:
    """Route unseen items; returns (messages posted or printed, roundups dropped).

    Items are marked seen only once their message is delivered (or when nothing
    was to be delivered), so a failed post is retried next poll.
    """
    fresh = [i for i in items if i.id not in state["seen"]]
    grouped: dict[str, list] = {}
    dropped = 0
    for item in sorted(fresh, key=lambda i: i.ts_ms):
        hit = screen(item, tickers)
        if hit is None:
            state["seen"][item.id] = item.ts_ms
            dropped += 1
            continue
        kind, mine, lead = hit
        grouped.setdefault(lead, []).append((item, kind, mine))

    sent = 0
    for ticker in sorted(grouped):
        entries = []
        for item, kind, mine in grouped[ticker]:
            parsed = parse_analyst(item.title) if kind == "analyst" else None
            prev = previous_action(state, ticker, parsed["firm"], item.id) if parsed else None
            entries.append((item, kind, mine, parsed, prev))
        text = format_post(ticker, entries)
        delivered = True
        if post:
            print(f"\n{text}\n")
            if poster is not None and not dry_run:
                try:
                    poster.post(text)
                except Exception as exc:  # noqa: BLE001 — never lose the watcher to Slack
                    print(f"  slack: not sent, will retry ({exc})", file=sys.stderr)
                    delivered = False
        if delivered:
            sent += 1
            for item, kind, mine, parsed, prev in entries:
                state["seen"][item.id] = item.ts_ms
                if parsed:
                    record_analyst(state, ticker, item, parsed)
    return sent, dropped


def score_items(items: list[Item], state: dict, tickers) -> list[dict]:
    """Score every unseen item for every watchlist ticker on it; mark it seen.

    Oldest first, so each headline's prior-24h count and each analyst's prior
    target are what was known when it was published. The analyst table is
    updated from single-ticker analyst lines, as in the posting path.
    """
    recent = state.setdefault("recent", {})
    rows = []
    for item in sorted((i for i in items if i.id not in state["seen"]), key=lambda i: i.ts_ms):
        mine = [t for t in item.tickers if t in tickers]
        for ticker in mine:
            a = parse_analyst(item.title)
            prev = previous_action(state, ticker, a["firm"], item.id) if a else None
            window = [t for t in recent.get(ticker, []) if item.ts_ms - 86_400_000 <= t < item.ts_ms]
            sc = NS.score(item.title, item.topics, ticker, len(item.tickers),
                          prev_pt=(prev or {}).get("pt"), prior24=len(window))
            rows.append({"id": item.id, "ts": item.when.isoformat(), "ts_ms": item.ts_ms,
                         "ticker": ticker, "kind": sc.kind, "sentiment": sc.sentiment,
                         "impact": sc.impact, "prior24": len(window), "n_tickers": len(item.tickers),
                         "title": item.title, "topics": ";".join(item.topics), "url": item.url})
            if sc.kind not in ("roundup", "move"):
                recent.setdefault(ticker, []).append(item.ts_ms)
            if a and len(mine) == 1:
                record_analyst(state, ticker, item, a)
        state["seen"][item.id] = item.ts_ms
    cutoff = (max((i.ts_ms for i in items), default=0) - RECENT_KEEP_H * 3_600_000)
    for ticker in list(recent):
        recent[ticker] = sorted(t for t in recent[ticker] if t >= cutoff)
    return rows


def append_scores(rows: list[dict], root: Path = SCORES_DIR) -> int:
    """Append to the month's parquet (data/news_watch/scores/YYYY-MM.parquet)."""
    if not rows:
        return 0
    import pyarrow as pa
    import pyarrow.parquet as pq

    root.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, list[dict]] = {}
    for r in rows:
        by_month.setdefault(r["ts"][:7], []).append(r)
    for month, part in by_month.items():
        path = root / f"{month}.parquet"
        new = pa.Table.from_pylist(part)
        if path.exists():
            old = pq.read_table(path)
            seen = set(zip(old.column("id").to_pylist(), old.column("ticker").to_pylist()))
            keep = [r for r in part if (r["id"], r["ticker"]) not in seen]
            if not keep:
                continue
            new = pa.concat_tables([old, pa.Table.from_pylist(keep, schema=old.schema)])
        tmp = path.with_suffix(".tmp")
        pq.write_table(new, tmp)
        os.replace(tmp, path)
    return len(rows)


def load_scores(days: float = 7, root: Path = SCORES_DIR) -> list[dict]:
    import pyarrow.parquet as pq

    cutoff = int((datetime.now(ET) - timedelta(days=days)).timestamp() * 1000)
    rows = []
    for path in sorted(root.glob("*.parquet"))[-2:]:
        rows += [r for r in pq.read_table(path).to_pylist() if r["ts_ms"] >= cutoff]
    return rows


#: The rollup's half-life. Impact is measured to the next close, so a headline's
#: weight is mostly gone after two sessions.
HALF_LIFE_H = 24.0


def rollup(rows: list[dict], ticker: str, now_ms: int, half_life_h: float = HALF_LIFE_H) -> dict:
    """Per-ticker summary: pressure = Σ impact·decay (expected |move| still in play,
    in daily σ); net sentiment = impact-and-decay-weighted mean sentiment of the
    non-move headlines. Move reports and roundups carry no weight."""
    lam = math.log(2) / (half_life_h * 3_600_000)
    mine = [r for r in rows if r["ticker"] == ticker and r["kind"] not in ("roundup", "move")]
    w = [r["impact"] * math.exp(-lam * max(0, now_ms - r["ts_ms"])) for r in mine]
    pressure = sum(w)
    net = (sum(wi * r["sentiment"] for wi, r in zip(w, mine)) / pressure) if pressure > 0 else 0.0
    last24 = [r for r in mine if now_ms - r["ts_ms"] <= 86_400_000]
    top = max(last24, key=lambda r: r["impact"], default=None)
    return {"ticker": ticker, "pressure": pressure, "net_sentiment": net,
            "n24": len(last24), "top": top}


def run(tickers, interval: int, night_interval: int, once: bool, dry_run: bool,
        backfill_hours: float, channel: str | None, post: bool = False) -> int:
    if not post:
        return collect(tickers, interval, night_interval, once)
    poster = None
    if not dry_run:
        from execution.slack import Slack, SlackError
        try:
            poster = Slack(channel=channel)
        except SlackError as exc:
            print(f"FATAL: {exc}", file=sys.stderr)
            return 1
    try:
        qd = QuantData()
    except QuantDataError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 1

    state = load_state()
    cold = not state["seen"]
    missing = [t for t in tickers if not state["analysts"].get(t)]
    if missing:
        try:
            n = seed(qd, state, tickers)
            print(f"analyst table seeded: {n} actions over {SEED_DAYS} days for "
                  f"{', '.join(missing)}")
            save_state(state)
        except QuantDataError as exc:
            print(f"seed failed, table stays empty for now: {str(exc)[:120]}", file=sys.stderr)

    target = (poster.channel if poster else None) or "(stdout)"
    print(f"news watch · {' '.join(tickers)} · every {interval}s "
          f"({night_interval}s nights/weekends) · to {target} · "
          f"{len(state['seen'])} ids already seen")

    if cold:
        # Record the backlog without posting it, the way the alerter does: a
        # live feed is not a request to have the last day replayed.
        now = datetime.now(ET)
        try:
            backlog = fetch(qd, tickers, now - timedelta(hours=COLD_START_HOURS),
                            now + timedelta(minutes=5))
        except QuantDataError as exc:
            print(f"FATAL: {exc}", file=sys.stderr)
            return 1
        keep_ms = int((now - timedelta(hours=backfill_hours)).timestamp() * 1000)
        quiet = [i for i in backlog if i.ts_ms < keep_ms]
        for item in quiet:
            state["seen"][item.id] = item.ts_ms
        print(f"cold start: {len(quiet)} headlines in the last {COLD_START_HOURS}h "
              f"marked seen" + (f", posting the last {backfill_hours:g}h" if backfill_hours else
                                " (--backfill H to post the last H hours)"))
        save_state(state)

    if poster is not None and not dry_run:
        try:
            poster.post(f"news watch armed · {' '.join(tickers)} · "
                        f"every {interval}s, {night_interval}s overnight")
        except Exception as exc:  # noqa: BLE001
            print(f"  slack: startup line not sent ({exc})", file=sys.stderr)

    while True:
        now = datetime.now(ET)
        try:
            items = fetch(qd, tickers, now - timedelta(minutes=LOOKBACK_MIN),
                          now + timedelta(minutes=5))
            sent, dropped = process(items, state, tickers, poster, dry_run)
            prune_seen(state, int(now.timestamp() * 1000))
            save_state(state)
            if sent or dropped:
                print(f"{now:%H:%M:%S} ET · {sent} message(s), {dropped} roundup(s) dropped")
        except QuantDataError as exc:
            print(f"  feed error, retrying next poll: {str(exc)[:120]}", file=sys.stderr)
        if once:
            return 0
        time.sleep(interval if is_day(now) else night_interval)


def collect(tickers, interval: int, night_interval: int, once: bool) -> int:
    """The default: score every headline and append it to disk. Posts nothing."""
    try:
        qd = QuantData()
    except QuantDataError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 1
    state = load_state()
    missing = [t for t in tickers if not state["analysts"].get(t)]
    if missing:
        try:
            n = seed(qd, state, tickers)
            print(f"analyst table seeded: {n} actions over {SEED_DAYS} days")
        except QuantDataError as exc:
            print(f"seed failed, table stays empty for now: {str(exc)[:120]}", file=sys.stderr)
    table = NS.impact_table()
    print(f"news scores · {' '.join(tickers)} · every {interval}s ({night_interval}s nights/weekends) · "
          f"to {SCORES_DIR} · impact table {'fit ' + table.get('fit', '?') if table else 'MISSING (pooled 0)'}")
    first = not state.get("recent")
    while True:
        now = datetime.now(ET)
        # The first pass reads a full day so the prior-24h counts start warm.
        span = timedelta(hours=COLD_START_HOURS) if first else timedelta(minutes=LOOKBACK_MIN)
        try:
            items = fetch(qd, tickers, now - span, now + timedelta(minutes=5),
                          max_pages=20 if first else 5)
            rows = score_items(items, state, tickers)
            append_scores(rows)
            prune_seen(state, int(now.timestamp() * 1000))
            save_state(state)
            first = False
            if rows:
                big = max(rows, key=lambda r: r["impact"])
                print(f"{now:%H:%M:%S} ET · {len(rows)} scored · top {big['ticker']} {big['kind']} "
                      f"impact {big['impact']:.2f} sent {big['sentiment']:+.2f}: {big['title'][:70]}")
        except QuantDataError as exc:
            print(f"  feed error, retrying next poll: {str(exc)[:120]}", file=sys.stderr)
        if once:
            return 0
        time.sleep(interval if is_day(now) else night_interval)


def print_scores(tickers, days: float = 3) -> None:
    rows = load_scores(days)
    now_ms = int(datetime.now(ET).timestamp() * 1000)
    print(f"{'ticker':6s} {'pressure':>8s} {'net sent':>8s} {'24h':>4s}  top headline, last 24h (impact, sentiment)")
    for t in tickers:
        r = rollup(rows, t, now_ms)
        top = r["top"]
        tail = (f"{top['kind']} {top['impact']:.2f} {top['sentiment']:+.2f}  {top['title'][:70]}"
                if top else "-")
        print(f"{t:6s} {r['pressure']:8.2f} {r['net_sentiment']:+8.2f} {r['n24']:4d}  {tail}")
    print("\npressure: expected |abnormal move| still in play, in daily σ (a quiet session is ~0.66).\n"
          "net sent: impact-weighted sentiment. It did NOT predict direction out of sample; see\n"
          "research/news_scores/REPORT.md. Read it as a description of the tape, not a signal.")


# -- consensus ---------------------------------------------------------------------
def consensus_table(state: dict, ticker: str, stale_days: int = 90) -> dict:
    table = state["analysts"].get(ticker, {}) or {}
    today = datetime.now(ET).date()
    rows = []
    for firm, entry in table.items():
        age = (today - datetime.strptime(entry["date"], "%Y-%m-%d").date()).days
        rows.append({"firm": firm, "rating": entry.get("rating"), "pt": entry.get("pt"),
                     "prev_pt": entry.get("prev_pt"), "date": entry["date"],
                     "stale": age > stale_days, "bucket": rating_bucket(entry.get("rating"))})
    rows.sort(key=lambda r: (r["pt"] is None, -(r["pt"] or 0)))
    pts = sorted(r["pt"] for r in rows if r["pt"] is not None)
    median = None
    if pts:
        mid = len(pts) // 2
        median = pts[mid] if len(pts) % 2 else (pts[mid - 1] + pts[mid]) / 2
    counts = {b: sum(1 for r in rows if r["bucket"] == b) for b in ("buy", "hold", "sell")}
    return {"rows": rows, "n": len(rows), "n_pt": len(pts),
            "mean": sum(pts) / len(pts) if pts else None, "median": median,
            "counts": counts, "latest": max((r["date"] for r in rows), default=None)}


def print_consensus(state: dict, tickers, rh: dict | None, stale_days: int) -> None:
    for ticker in tickers:
        c = consensus_table(state, ticker, stale_days)
        print(f"\n{ticker}  wire: {c['n']} firms, {c['n_pt']} with targets · "
              f"mean {_money(c['mean'])} · median {_money(c['median'])} · "
              f"buy {c['counts']['buy']} / hold {c['counts']['hold']} / sell {c['counts']['sell']}"
              f" · latest {c['latest'] or '-'}")
        anchor = (rh or {}).get(ticker)
        if anchor:
            n_rh = anchor["buy"] + anchor["hold"] + anchor["sell"]
            print(f"{' ' * len(ticker)}  robinhood: {n_rh} analysts · buy {anchor['buy']} / "
                  f"hold {anchor['hold']} / sell {anchor['sell']} · mean {_money(anchor['mean'])}"
                  f" · range {_money(anchor['low'])}–{_money(anchor['high'])}"
                  f" (snapshot {rh.get('as_of', '?')}, their table "
                  f"{(anchor.get('updated_at') or 'undated')[:10]})")
            if c["n"]:
                print(f"{' ' * len(ticker)}  wire sees {c['n']} of {n_rh} firms")
        if not c["rows"]:
            print("      (no analyst actions on the wire yet — run `seed`)")
            continue
        print(f"      {'firm':<28} {'rating':<18} {'PT':>8} {'prev':>8}  date")
        for r in c["rows"]:
            flag = "*" if r["stale"] else " "
            print(f"     {flag}{r['firm']:<28} {(r['rating'] or '?'):<18} "
                  f"{_money(r['pt']):>8} {_money(r['prev_pt']) if r['prev_pt'] else '':>8}  {r['date']}")
    print(f"\n* = older than {stale_days} days")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="poll the wire and score it to disk (add --post for Slack)")
    r.add_argument("--tickers", nargs="+", default=list(WATCHLIST), metavar="TICKER")
    r.add_argument("--interval", type=int, default=60, help="seconds between polls, 04:00-20:00 ET weekdays")
    r.add_argument("--night-interval", type=int, default=300, help="seconds between polls otherwise")
    r.add_argument("--once", action="store_true", help="single pass, then exit")
    r.add_argument("--dry-run", action="store_true", help="print, post nothing")
    r.add_argument("--backfill", type=float, default=0.0, metavar="HOURS",
                   help="on a cold start, post the last HOURS of headlines instead of marking them seen")
    r.add_argument("--channel", default=os.environ.get("NEWS_CHANNEL"),
                   help="Slack channel; default $NEWS_CHANNEL, else SLACK_CHANNEL")
    r.add_argument("--post", action="store_true",
                   help="post headlines to Slack instead of only scoring them (off by default)")

    sc = sub.add_parser("scores", help="per-ticker pressure and net sentiment from the scored log")
    sc.add_argument("--tickers", nargs="+", default=list(WATCHLIST), metavar="TICKER")
    sc.add_argument("--days", type=float, default=3)

    c = sub.add_parser("consensus", help="per-firm analyst table beside the Robinhood snapshot")
    c.add_argument("--tickers", nargs="+", default=list(WATCHLIST), metavar="TICKER")
    c.add_argument("--stale", type=int, default=90, metavar="DAYS")

    s = sub.add_parser("seed", help="rebuild the analyst table from the wire's history")
    s.add_argument("--tickers", nargs="+", default=list(WATCHLIST), metavar="TICKER")
    s.add_argument("--days", type=int, default=SEED_DAYS)

    args = p.parse_args()
    tickers = tuple(t.upper() for t in args.tickers)

    if args.cmd == "run":
        return run(tickers, args.interval, args.night_interval, args.once, args.dry_run,
                   args.backfill, args.channel, post=args.post)
    if args.cmd == "scores":
        print_scores(tickers, args.days)
        return 0
    if args.cmd == "seed":
        state = load_state()
        for t in tickers:
            state["analysts"][t] = {}
        n = seed(QuantData(), state, tickers, args.days)
        save_state(state)
        print(f"seeded {n} analyst actions over {args.days} days for {' '.join(tickers)}")
        return 0
    if args.cmd == "consensus":
        rh = json.loads(RH_PATH.read_text()) if RH_PATH.is_file() else None
        print_consensus(load_state(), tickers, rh, args.stale)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
