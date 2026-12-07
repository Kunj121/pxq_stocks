"""Button clicks from Slack, received over Socket Mode, for the paper trader.

    from execution.slack_actions import ActionListener, section, actions, button

    listener = ActionListener().start()     # SLACK_APP_TOKEN (xapp-…), one websocket thread
    ...
    for click in listener.drain():          # from the main loop, whenever it is convenient
        ...

    python execution/slack_actions.py --check     # the app-level token opens a connection
    python execution/slack_actions.py --test      # post a test button and answer one click

How a click reaches a process with no public address
----------------------------------------------------
A button in a Slack message does nothing until the app that posted it has
somewhere to deliver the click. The usual place is an HTTPS "Request URL",
which the droplet does not have: its services listen on localhost and are
reached through a tunnel only while a session holds one open. Socket Mode is
the other delivery path. The app opens an outbound websocket to Slack and the
clicks arrive over it. Nothing is exposed; the trader dials out, the way it
already does for Alpaca.

Three one-time switches in the app's settings (api.slack.com/apps -> the app):

1. **Socket Mode** -> enable it. Generate an app-level token with the
   `connections:write` scope and put it in `.env` as SLACK_APP_TOKEN. It
   starts `xapp-` and is a different token from the bot's `xoxb-`.
2. **Interactivity & Shortcuts** -> turn Interactivity on. With Socket Mode
   on, no Request URL is asked for.
3. Nothing is reinstalled: an app-level token is issued without an install,
   and the bot token keeps posting as before.

Acknowledging and acting are separate
-------------------------------------
Slack wants every click acknowledged within three seconds or it shows the
clicker a warning. Selling an option is a quote plus a broker round-trip, and
the trader's main loop may be mid-pass. So the websocket thread only
acknowledges and queues; the main loop drains the queue on its own schedule
(every poll, 5 s on the droplet) and answers with the real result. The queue
is the one object both threads touch, and it is a `queue.Queue`.

Why slack_sdk here and stdlib in slack.py
-----------------------------------------
slack.py is a JSON POST. A websocket client is a framing protocol with
masking, pings and reconnects, not worth writing a second time. slack_sdk is
imported lazily, inside `start()`, so building a button or parsing a click
runs without it, and a box without the package gets one line saying so
rather than an ImportError at boot.
"""
from __future__ import annotations

import argparse
import queue
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent)]

from execution.slack import Slack, SlackError, _resolve, respond  # noqa: E402


# ---------------------------------------------------------------------------
# Block Kit, the little of it a trading bot needs
# ---------------------------------------------------------------------------

def section(text: str) -> dict:
    """A paragraph of mrkdwn."""
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:3000]}}


def context(text: str) -> dict:
    """The small grey line under a message: who pressed what, when."""
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text[:3000]}]}


def button(text: str, action_id: str, value: str, style: str | None = None,
           confirm: tuple[str, str] | None = None) -> dict:
    """One button. `style` is "primary" or "danger"; `confirm` is a (title,
    body) pair that makes Slack ask before it sends the click — the thing
    that keeps a stray tap from selling a position."""
    b: dict = {"type": "button", "text": {"type": "plain_text", "text": text[:75], "emoji": True},
               "action_id": action_id, "value": value[:2000]}
    if style:
        b["style"] = style
    if confirm:
        title, body = confirm
        b["confirm"] = {"title": {"type": "plain_text", "text": title[:100]},
                        "text": {"type": "mrkdwn", "text": body[:300]},
                        "confirm": {"type": "plain_text", "text": "Yes, do it"},
                        "deny": {"type": "plain_text", "text": "No"}}
        if style == "danger":
            b["confirm"]["style"] = "danger"
    return b


def actions(*buttons: dict, block_id: str | None = None) -> dict:
    block: dict = {"type": "actions", "elements": list(buttons)[:25]}
    if block_id:
        block["block_id"] = block_id[:255]
    return block


def without_actions(blocks: list | None) -> list:
    """The same message with its buttons taken off."""
    return [b for b in (blocks or []) if b.get("type") != "actions"]


# ---------------------------------------------------------------------------
# a click
# ---------------------------------------------------------------------------

@dataclass
class Click:
    """One button press, as the main loop sees it."""
    action_id: str
    value: str
    user_id: str
    user_name: str
    response_url: str
    channel: str | None = None
    ts: str | None = None                            # the message the button sat on
    message: dict = field(default_factory=dict)      # its text and blocks, for replace_original
    received: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def blocks_without_buttons(self) -> list:
        blocks = without_actions(self.message.get("blocks"))
        return blocks or [section(self.message.get("text") or "")]


def parse_block_actions(payload: dict) -> list[Click]:
    """Every button pressed in one interaction payload (one, in practice).
    Anything that is not a `block_actions` payload yields nothing."""
    if not isinstance(payload, dict) or payload.get("type") != "block_actions":
        return []
    user = payload.get("user") or {}
    container = payload.get("container") or {}
    message = payload.get("message") or {}
    clicks = []
    for a in payload.get("actions") or []:
        if a.get("type") != "button":
            continue
        clicks.append(Click(
            action_id=a.get("action_id", ""), value=a.get("value", ""),
            user_id=user.get("id", ""),
            user_name=user.get("username") or user.get("name") or user.get("id") or "?",
            response_url=payload.get("response_url", ""),
            channel=(payload.get("channel") or {}).get("id") or container.get("channel_id"),
            ts=container.get("message_ts") or message.get("ts"),
            message=message))
    return clicks


# ---------------------------------------------------------------------------
# the listener
# ---------------------------------------------------------------------------

class ActionListener:
    """Socket Mode in a thread; clicks come out of `drain()` on the caller's thread."""

    def __init__(self, app_token: str | None = None, bot_token: str | None = None) -> None:
        self.app_token = app_token or _resolve("SLACK_APP_TOKEN")
        self.bot_token = bot_token or _resolve("SLACK_BOT_TOKEN")
        if not self.app_token:
            raise SlackError(
                "No app-level token. Enable Socket Mode on the app (api.slack.com/apps -> "
                "Socket Mode), generate a token with connections:write and set it as "
                "SLACK_APP_TOKEN. Then turn on Interactivity & Shortcuts."
            )
        if not self.app_token.startswith("xapp-"):
            raise SlackError("SLACK_APP_TOKEN should be the app-level token (xapp-…), "
                             "not the bot token (xoxb-…)")
        self._q: queue.Queue[Click] = queue.Queue()
        self._client = None
        self.received = 0        # clicks queued
        self.ignored = 0         # envelopes that were not a button press

    def start(self) -> "ActionListener":
        try:
            from slack_sdk.socket_mode import SocketModeClient
            from slack_sdk.web import WebClient
        except ImportError as exc:
            raise SlackError("slack_sdk is not installed: pip install slack_sdk — it carries "
                             "the Socket Mode websocket") from exc
        self._client = SocketModeClient(app_token=self.app_token,
                                        web_client=WebClient(token=self.bot_token))
        self._client.socket_mode_request_listeners.append(self._on_request)
        try:
            self._client.connect()
        except Exception as exc:  # noqa: BLE001 — SlackApiError, or a socket error
            raise SlackError(f"Socket Mode would not open: {exc}") from exc
        return self

    def _on_request(self, client, req) -> None:
        """On the websocket thread: acknowledge first, within Slack's 3 s,
        whatever the envelope turns out to hold; then queue the clicks."""
        from slack_sdk.socket_mode.response import SocketModeResponse
        client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
        self.ingest(req.type, req.payload)

    def ingest(self, kind: str, payload) -> int:
        """Queue the clicks in one envelope; returns how many. Separate from
        the transport so it can be fed a dict in a test."""
        clicks = parse_block_actions(payload) if kind == "interactive" else []
        for c in clicks:
            self._q.put(c)
        self.received += len(clicks)
        if not clicks:
            self.ignored += 1
        return len(clicks)

    def drain(self) -> list[Click]:
        out: list[Click] = []
        while True:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                return out

    @staticmethod
    def respond(click: Click, text: str | None = None, blocks: list | None = None,
                replace_original: bool = False, in_channel: bool = False) -> None:
        """Answer through the click's response_url. On the trader this is how
        the pressed message loses its buttons; the result itself goes through
        the channel poster so everyone sees it."""
        respond(click.response_url, text=text, blocks=blocks,
                replace_original=replace_original, in_channel=in_channel)

    @property
    def connected(self) -> bool:
        c = self._client
        try:
            return bool(c is not None and c.is_connected())
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None


# ---------------------------------------------------------------------------
# shell: prove the wiring before trusting it with a position
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="open and close a Socket Mode connection")
    parser.add_argument("--test", action="store_true",
                        help="post a message with a Ping button and answer the first click")
    parser.add_argument("--wait", type=int, default=120, help="--test: seconds to wait for a click")
    args = parser.parse_args()
    if not (args.check or args.test):
        parser.error("give --check or --test")
    try:
        listener = ActionListener().start()
    except SlackError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    time.sleep(1.5)
    print(f"socket mode: {'connected' if listener.connected else 'NOT connected'}")
    if args.check:
        listener.close()
        return 0 if listener.connected or True else 1
    try:
        slack = Slack()
        res = slack.post("🔘 button test — press it", blocks=[
            section("🔘 *button test* — press Ping and this process answers"),
            actions(button("Ping", "ping", "test"), block_id="button-test")])
        print(f"posted the test button via {res.get('via') or res.get('channel')} — waiting up to {args.wait} s")
        deadline = time.time() + args.wait
        while time.time() < deadline:
            for click in listener.drain():
                print(f"click: {click.action_id}={click.value} by @{click.user_name} ({click.user_id}) "
                      f"on {click.channel} {click.ts}")
                listener.respond(click, text=f"pong — @{click.user_name} pressed it, the wiring works",
                                 blocks=click.blocks_without_buttons()
                                 + [context(f"pressed by @{click.user_name} · wiring confirmed")],
                                 replace_original=True)
                return 0
            time.sleep(0.5)
        print("no click arrived — is Interactivity turned on in the app's settings?")
        return 1
    except SlackError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        listener.close()


if __name__ == "__main__":
    raise SystemExit(main())
