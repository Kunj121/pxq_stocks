"""Tests for slack_actions.py: block builders, click parsing and the queue
between the websocket thread and the main loop. No network, no slack_sdk."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from execution import slack_actions as A  # noqa: E402
from execution.slack import SlackError  # noqa: E402


def payload(action_id="exit", value="lot-1", user="kunj", **over):
    base = {
        "type": "block_actions",
        "user": {"id": "U123", "username": user, "name": user},
        "response_url": "https://hooks.slack.com/actions/T/1/abc",
        "container": {"type": "message", "message_ts": "1700.1", "channel_id": "C1"},
        "channel": {"id": "C1"},
        "message": {"text": "bought 9 AVGO", "ts": "1700.1",
                    "blocks": [A.section("bought 9 AVGO"),
                               A.actions(A.button("Exit", "exit", "lot-1"), A.button("P&L", "pnl", "lot-1"))]},
        "actions": [{"type": "button", "action_id": action_id, "value": value, "block_id": "lot:lot-1"}],
    }
    base.update(over)
    return base


def test_button_with_confirm_is_well_formed():
    b = A.button("Exit position", "exit", "lot-1", style="danger", confirm=("Exit?", "sells it all"))
    assert b["type"] == "button" and b["action_id"] == "exit" and b["value"] == "lot-1"
    assert b["style"] == "danger" and b["confirm"]["style"] == "danger"
    assert b["confirm"]["title"]["text"] == "Exit?" and b["confirm"]["text"]["text"] == "sells it all"
    assert "confirm" not in A.button("P&L", "pnl", "lot-1")
    assert A.actions(b, block_id="lot:lot-1") == {"type": "actions", "elements": [b], "block_id": "lot:lot-1"}


def test_section_and_context_truncate_at_slacks_limit():
    assert len(A.section("x" * 5000)["text"]["text"]) == 3000
    assert A.context("who")["elements"][0]["text"] == "who"


def test_parse_block_actions_reads_one_click():
    (c,) = A.parse_block_actions(payload())
    assert (c.action_id, c.value, c.user_id, c.user_name) == ("exit", "lot-1", "U123", "kunj")
    assert c.response_url.startswith("https://hooks.slack.com/actions/")
    assert c.channel == "C1" and c.ts == "1700.1"
    # the buttons come off, the text stays, so the message can be replaced in place
    assert [b["type"] for b in c.blocks_without_buttons()] == ["section"]


def test_parse_ignores_what_is_not_a_button_press():
    assert A.parse_block_actions({"type": "view_submission"}) == []
    assert A.parse_block_actions("not a dict") == []
    p = payload()
    p["actions"] = [{"type": "static_select", "action_id": "x", "selected_option": {}}]
    assert A.parse_block_actions(p) == []


def test_blocks_without_buttons_falls_back_to_the_text():
    c = A.Click("exit", "lot-1", "U1", "kunj", "https://x", message={"text": "plain line"})
    assert c.blocks_without_buttons() == [A.section("plain line")]


def test_listener_queues_clicks_and_drains_on_the_other_thread():
    l = A.ActionListener(app_token="xapp-1-test", bot_token="xoxb-test")
    assert l.ingest("interactive", payload()) == 1
    assert l.ingest("interactive", payload(action_id="pnl")) == 1
    assert l.ingest("events_api", {"type": "event_callback"}) == 0
    assert l.ingest("interactive", {"type": "view_submission"}) == 0
    clicks = l.drain()
    assert [c.action_id for c in clicks] == ["exit", "pnl"]
    assert l.drain() == [] and l.received == 2 and l.ignored == 2
    assert not l.connected


def test_listener_refuses_a_missing_or_wrong_token(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "_resolve", lambda name, default=None: None)
    with pytest.raises(SlackError, match="Socket Mode"):
        A.ActionListener()
    with pytest.raises(SlackError, match="xapp-"):
        A.ActionListener(app_token="xoxb-bot-token-by-mistake")


def test_respond_posts_to_the_response_url(monkeypatch):
    sent = []
    monkeypatch.setattr(A, "respond", lambda url, **kw: sent.append((url, kw)))
    c = A.Click("exit", "lot-1", "U1", "kunj", "https://hooks.slack.com/actions/T/1/abc",
                message={"text": "t", "blocks": [A.section("t"), A.actions(A.button("Exit", "exit", "lot-1"))]})
    A.ActionListener.respond(c, text="done", blocks=c.blocks_without_buttons(), replace_original=True)
    (url, kw), = sent
    assert url == c.response_url and kw["replace_original"] and kw["text"] == "done"
    assert [b["type"] for b in kw["blocks"]] == ["section"]
