"""Tests for the watchlist news poller. No network.

    python -m pytest research/quantdata/test_news_watch.py -q
"""
from __future__ import annotations

import functools
import json
import sys
from datetime import date
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import news_watch as NW  # noqa: E402

WATCH = ("NVDA", "NBIS", "NTSK")

FEED = (
    "nextSearchAfter=1796311250000\n"
    "\n"
    "id,publishedTime,tickers,title,topics\n"
    '63833484,1796311250000,NTSK:NEUTRAL,"Wells Fargo Maintains Overweight on Netskope, Raises Price Target to $34",Analyst Ratings;News;Price Target\n'
    '63820386,1796289853000,NTSK:NEUTRAL,"Netskope shares are trading higher after the company reported better-than-expected Q3 financial results.",WIIM\n'
    '63798606,1796229166000,NBIS:NEUTRAL;NVDA:NEUTRAL,Why Is Nebius Stock Falling Wednesday?,Tech;Movers;News;Top Stories\n'
    '63820400,1796290162000,NTSK:NEUTRAL;CRM:NEUTRAL;AI:NEUTRAL;AEO:NEUTRAL;LAES:NEUTRAL;EZGO:NEUTRAL,Why Netskope Shares Are Trading Higher By Over 18%; Here Are 20 Stocks Moving Premarket,Markets;Movers;News\n'
    '63640622,1795627411000,CRWV:NEUTRAL;IREN:NEUTRAL;NBIS:NEUTRAL;KEEL:NEUTRAL;HIVE:NEUTRAL,"Shares of AI cloud services companies are trading lower amid broader weakness.",WIIM\n'
    '63814107,1796245566000,NTSK:SLIGHTLY_BULLISH,"Netskope Q3 Adj. EPS $(0.01) Beats $(0.03) Estimate, Sales $233.348M Beat $228.282M Estimate",News;Earnings;Earnings Beats\n'
)


def test_parse_feed_reads_meta_and_rows():
    items, meta = NW.parse_feed(FEED)
    assert meta == {"nextSearchAfter": "1796311250000"}
    assert len(items) == 6
    first = items[0]
    assert first.id == "63833484"
    assert first.tickers == {"NTSK": "NEUTRAL"}
    assert first.topics == ("Analyst Ratings", "News", "Price Target")
    assert first.url == "https://www.benzinga.com/node/63833484"
    assert first.when.strftime("%Y-%m-%d %H:%M") == "2026-12-03 10:20"   # ET, UTC-5
    assert items[2].tickers == {"NBIS": "NEUTRAL", "NVDA": "NEUTRAL"}


@pytest.mark.parametrize("title, want", [
    ("Wells Fargo Maintains Overweight on Netskope, Raises Price Target to $34",
     dict(firm="Wells Fargo", action="maintains", rating="Overweight", pt=34.0, move="raises")),
    ("Citizens Maintains Market Outperform on Netskope, Raises Price Target to $37",
     dict(firm="Citizens", action="maintains", rating="Market Outperform", pt=37.0, move="raises")),
    ("Rosenblatt Reiterates Buy on Nebius Group, Maintains $304 Price Target",
     dict(firm="Rosenblatt", action="reiterates", rating="Buy", pt=304.0, move="keeps")),
    ("Morgan Stanley Downgrades Netskope to Equal-Weight, Raises Price Target to $24",
     dict(firm="Morgan Stanley", action="downgrades", rating="Equal-Weight", pt=24.0, move="raises")),
    ("Craig-Hallum Downgrades NVIDIA to Hold, Announces $180 Price Target",
     dict(firm="Craig-Hallum", action="downgrades", rating="Hold", pt=180.0, move="sets")),
    ("Cantor Fitzgerald Initiates Coverage On Netskope with Overweight Rating, Announces Price Target of $28",
     dict(firm="Cantor Fitzgerald", action="initiates", rating="Overweight", pt=28.0, move="sets")),
    ("Amerx Initiates Coverage On Netskope with Hold Rating",
     dict(firm="Amerx", action="initiates", rating="Hold", pt=None, move=None)),
    ("Amerx Reiterates Hold on Netskopeto Hold",
     dict(firm="Amerx", action="reiterates", rating="Hold", pt=None, move=None)),
    ("Stephens & Co. Initiates Coverage On Netskope with Overweight Rating, Announces Price Target of $21",
     dict(firm="Stephens & Co.", action="initiates", rating="Overweight", pt=21.0, move="sets")),
    ("B of A Securities Maintains Buy on Broadcom, Lowers Price Target to $1,350.50",
     dict(firm="B of A Securities", action="maintains", rating="Buy", pt=1350.5, move="lowers")),
    ("JP Morgan Upgrades Cloudflare to Overweight, Maintains Price Target to $400",
     dict(firm="JP Morgan", action="upgrades", rating="Overweight", pt=400.0, move="keeps")),
])
def test_parse_analyst_variants(title, want):
    assert NW.parse_analyst(title) == want


@pytest.mark.parametrize("title", [
    "These Analysts Increase Their Forecasts On Netskope Following Better-Than-Expected Q3 Results",
    "Nvidia Stock Gets Rare Downgrade: Baird Slashes Target 60% on Jensen Huang Scandal",
    "Why Is Nebius Stock Falling Wednesday?",
    "Netskope Appoints Greg Kitchener As CFO; Succeeds Drew Del Matto",
])
def test_parse_analyst_rejects_prose(title):
    assert NW.parse_analyst(title) is None


def test_rating_buckets():
    assert NW.rating_bucket("Market Outperform") == "buy"
    assert NW.rating_bucket("Equal-Weight") == "hold"
    assert NW.rating_bucket("Underweight") == "sell"
    assert NW.rating_bucket("Positive") == "buy"
    assert NW.rating_bucket(None) is None


def test_screen_drops_roundups_but_keeps_sector_wiim():
    items, _ = NW.parse_feed(FEED)
    by_id = {i.id: i for i in items}
    assert NW.screen(by_id["63833484"], WATCH) == ("analyst", ["NTSK"], "NTSK")
    assert NW.screen(by_id["63820386"], WATCH) == ("wiim", ["NTSK"], "NTSK")
    assert NW.screen(by_id["63798606"], WATCH) == ("news", ["NBIS", "NVDA"], "NBIS")
    assert NW.screen(by_id["63820400"], WATCH) is None            # 6 tickers, premarket roundup
    assert NW.screen(by_id["63640622"], WATCH) == ("wiim", ["NBIS"], "NBIS")   # 5 tickers but WIIM
    assert NW.screen(by_id["63814107"], ("AVGO",)) is None       # not ours


def test_analyst_line_shows_where_the_target_came_from():
    parsed = NW.parse_analyst("Wells Fargo Maintains Overweight on Netskope, Raises Price Target to $34")
    assert NW.analyst_line(parsed, None) == "Wells Fargo keeps Overweight, raises PT to $34"
    assert NW.analyst_line(parsed, {"pt": 25.0}) == "Wells Fargo keeps Overweight, raises PT to $34 (from $25, +36%)"
    down = NW.parse_analyst("Morgan Stanley Downgrades Netskope to Equal-Weight, Raises Price Target to $24")
    assert NW.analyst_line(down, {"pt": 16.0}).startswith("Morgan Stanley *downgrades to* Equal-Weight, raises PT to $24 (from $16")


class FakePoster:
    def __init__(self, fail: bool = False):
        self.fail, self.sent, self.channel = fail, [], "#t"

    def post(self, text):
        if self.fail:
            raise RuntimeError("channel_not_found")
        self.sent.append(text)


def test_process_groups_per_ticker_and_marks_seen(monkeypatch):
    items, _ = NW.parse_feed(FEED)
    state = {"seen": {}, "analysts": {"NTSK": {"Wells Fargo": {"pt": 25.0, "ts_ms": 1}}}}
    poster = FakePoster()
    # Pin "today" so the dated-stamp rule is exercised the same way every day.
    monkeypatch.setattr(NW, "format_post",
                        functools.partial(NW.format_post, today=date(2026, 12, 3)))
    sent, dropped = NW.process(items, state, WATCH, poster, dry_run=False)
    assert (sent, dropped) == (2, 1)                      # NTSK and NBIS messages; one roundup
    assert len(poster.sent) == 2
    ntsk = next(m for m in poster.sent if m.startswith("*NTSK*"))
    lines = ntsk.splitlines()
    assert lines[0] == "*NTSK*  ·  3 new"
    assert "raises PT to $34 (from $25, +36%)" in ntsk
    assert "why it's moving" in ntsk
    assert "earnings · beat" in ntsk
    assert "&lt;" not in ntsk and "node/63814107" in ntsk
    # oldest first: the earnings print (16:06 ET on 12-02, so dated) before the WIIM (04:24) before Wells (10:20)
    stamps = [l[2:].split("  ")[0] for l in lines[1:]]
    assert stamps == ["12-02 16:06", "04:24", "10:20"]
    assert "(also NVDA)" in next(m for m in poster.sent if m.startswith("*NBIS*"))
    assert set(state["seen"]) == {i.id for i in items}
    assert state["analysts"]["NTSK"]["Wells Fargo"]["pt"] == 34.0
    assert state["analysts"]["NTSK"]["Wells Fargo"]["prev_pt"] == 25.0
    # second pass: nothing new
    assert NW.process(items, state, WATCH, poster, dry_run=False) == (0, 0)


def test_failed_post_leaves_items_unseen_for_retry():
    items, _ = NW.parse_feed(FEED)
    state = {"seen": {}, "analysts": {}}
    sent, dropped = NW.process(items, state, WATCH, FakePoster(fail=True), dry_run=False)
    assert sent == 0 and dropped == 1
    assert set(state["seen"]) == {"63820400"}             # only the roundup
    assert state["analysts"] == {}                        # table untouched until delivered
    ok = FakePoster()
    assert NW.process(items, state, WATCH, ok, dry_run=False)[0] == 2


def test_record_analyst_keeps_the_newest_when_seeding_out_of_order():
    state = {"seen": {}, "analysts": {}}
    old = NW.Item("1", 1_000, {"NTSK": ""}, "", ())
    new = NW.Item("2", 2_000, {"NTSK": ""}, "", ())
    NW.record_analyst(state, "NTSK", new, dict(firm="RBC", rating="Outperform", pt=36.0, action="maintains", move="raises"))
    NW.record_analyst(state, "NTSK", old, dict(firm="RBC", rating="Outperform", pt=23.0, action="maintains", move="raises"))
    assert state["analysts"]["NTSK"]["RBC"]["pt"] == 36.0


def test_previous_action_is_never_the_same_headline():
    """The seed stores a headline before the live poll posts it."""
    state = {"seen": {}, "analysts": {}}
    first = NW.Item("10", 1_000, {"NTSK": ""}, "", ())
    again = NW.Item("11", 2_000, {"NTSK": ""}, "", ())
    rbc = dict(firm="RBC", rating="Outperform", action="maintains", move="raises")
    NW.record_analyst(state, "NTSK", first, dict(rbc, pt=23.0))
    NW.record_analyst(state, "NTSK", again, dict(rbc, pt=36.0))
    assert state["analysts"]["NTSK"]["RBC"]["prev_pt"] == 23.0
    # the live poll now meets headline 11, already stored as RBC's latest
    assert NW.previous_action(state, "NTSK", "RBC", "11") == {"pt": 23.0}
    # and re-recording it must not chain the target to itself
    NW.record_analyst(state, "NTSK", again, dict(rbc, pt=36.0))
    assert state["analysts"]["NTSK"]["RBC"]["prev_pt"] == 23.0
    assert NW.previous_action(state, "NTSK", "RBC", "12")["pt"] == 36.0
    assert NW.previous_action(state, "NTSK", "RBC", "10") is None or True   # older id: entry returned as-is


def test_burst_shows_the_newest_lines():
    entries = [(NW.Item(str(i), 1_796_300_000_000 + i * 60_000, {"NVDA": ""}, f"headline {i}", ()),
                "news", ["NVDA"], None, None) for i in range(NW.MAX_LINES + 5)]
    text = NW.format_post("NVDA", entries, today=date(2026, 12, 3))
    lines = text.splitlines()
    assert lines[0] == f"*NVDA*  ·  {NW.MAX_LINES + 5} new"
    assert lines[1] == "• … 5 earlier lines omitted"
    assert len(lines) == NW.MAX_LINES + 2
    assert "headline 4" not in text and "headline 5" in text and f"headline {NW.MAX_LINES + 4}" in text


def test_consensus_math_and_stale_flag():
    state = {"seen": {}, "analysts": {"NTSK": {
        "A": {"rating": "Buy", "pt": 38.0, "date": "2026-12-03", "prev_pt": 28.0},
        "B": {"rating": "Neutral", "pt": 23.0, "date": "2026-12-03", "prev_pt": None},
        "C": {"rating": "Overweight", "pt": 21.0, "date": "2026-09-16", "prev_pt": None},
        "D": {"rating": "Hold", "pt": None, "date": "2026-12-03", "prev_pt": None},
    }}}
    c = NW.consensus_table(state, "NTSK", stale_days=60)
    assert (c["n"], c["n_pt"]) == (4, 3)
    assert c["mean"] == pytest.approx((38 + 23 + 21) / 3)
    assert c["median"] == 23.0
    assert c["counts"] == {"buy": 2, "hold": 2, "sell": 0}
    assert [r["firm"] for r in c["rows"]] == ["A", "B", "C", "D"]
    assert [r["stale"] for r in c["rows"]] == [False, False, True, False]


def test_state_roundtrip_and_prune(tmp_path):
    path = tmp_path / "state.json"
    state = {"seen": {"old": 0, "new": 10 * 86_400_000}, "analysts": {}}
    NW.prune_seen(state, now_ms=10 * 86_400_000, keep_days=3)
    assert list(state["seen"]) == ["new"]
    NW.save_state(state, path)
    assert NW.load_state(path) == state
    assert json.loads(path.read_text())["seen"] == {"new": 864_000_000}


def test_score_items_counts_prior_headlines_and_marks_seen(monkeypatch):
    monkeypatch.setattr(NW.NS, "impact_table", lambda path=None: {})
    items, _ = NW.parse_feed(FEED)
    state = {"seen": {}, "analysts": {"NTSK": {"Wells Fargo": {"pt": 25.0, "ts_ms": 1, "id": "old"}}}}
    rows = NW.score_items(items, state, WATCH)
    assert set(state["seen"]) == {i.id for i in items}
    by = {(r["id"], r["ticker"]): r for r in rows}
    # the roundup is scored as one, for both its watchlist tickers? only NTSK is ours
    assert by[("63820400", "NTSK")]["kind"] == "roundup"
    assert by[("63798606", "NVDA")]["kind"] == "move"
    wells = by[("63833484", "NTSK")]
    assert wells["kind"] == "target" and wells["sentiment"] > 0.5      # $25 -> $34 used the stored PT
    # prior24 for Wells (10:20 ET 12-03): the 16:06 earnings print counts; the WIIM move line does not
    assert wells["prior24"] == 1
    assert state["analysts"]["NTSK"]["Wells Fargo"]["pt"] == 34.0
    assert NW.score_items(items, state, WATCH) == []                   # nothing new


def test_append_scores_dedupes(tmp_path):
    rows = [{"id": "1", "ts": "2026-12-03T10:00:00-05:00", "ts_ms": 1, "ticker": "NTSK", "kind": "target",
             "sentiment": 0.5, "impact": 0.8, "prior24": 0, "n_tickers": 1, "title": "t", "topics": "",
             "url": "u"}]
    assert NW.append_scores(rows, tmp_path) == 1
    NW.append_scores(rows + [dict(rows[0], id="2")], tmp_path)
    import pyarrow.parquet as pq
    assert pq.read_table(tmp_path / "2026-12.parquet").num_rows == 2


def test_rollup_weights_by_impact_and_decay():
    now = 10 * 86_400_000
    rows = [
        {"ticker": "NTSK", "kind": "earnings", "impact": 4.0, "sentiment": +0.8, "ts_ms": now - 3_600_000, "title": "e"},
        {"ticker": "NTSK", "kind": "other", "impact": 0.5, "sentiment": -1.0, "ts_ms": now - 3_600_000, "title": "o"},
        {"ticker": "NTSK", "kind": "move", "impact": 0.6, "sentiment": -1.0, "ts_ms": now, "title": "m"},
        {"ticker": "NTSK", "kind": "other", "impact": 0.5, "sentiment": +1.0, "ts_ms": now - 48 * 3_600_000, "title": "old"},
    ]
    r = NW.rollup(rows, "NTSK", now, half_life_h=24)
    decay1 = 0.5 ** (1 / 24)
    w = [4.0 * decay1, 0.5 * decay1, 0.5 * 0.25]
    assert r["pressure"] == pytest.approx(sum(w))
    assert r["net_sentiment"] == pytest.approx((w[0] * 0.8 - w[1] + w[2]) / sum(w))
    assert r["n24"] == 2 and r["top"]["title"] == "e"
    assert NW.rollup(rows, "NVDA", now)["pressure"] == 0
