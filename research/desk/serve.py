"""The desk, live: rebuild on a loop and serve it on localhost.

    python research/desk/serve.py                      # http://127.0.0.1:8086 — every 15 s in market hours, every 10 min outside
    python research/desk/serve.py --once               # one live build, then exit
    python research/desk/serve.py --every 60 --port 8090

Each cycle runs `build.build(live=True)`: today's prints straight from the tape, live spots,
today's developing profile from Alpaca's unsettled minutes, option quotes and greeks, the lots
marked; the vol gauge and the news re-pull per name when their cache is older than
`--slow-ttl` minutes. The page polls `desk.json` and re-renders in place, keeping the sort,
the filters and the selected name. Bound to 127.0.0.1 — nothing here is for the open internet.

What this loop cannot refresh: the earnings calendar (Robinhood MCP, tool layer only — ask
Claude to re-pull and merge), the vol model and VIX (daily, after the close: run
`vol_model.py`), the guidance cache and the fundamentals panel (daily / monthly jobs).
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import sys
import threading
import time
import traceback
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402


def market_hours(now: pd.Timestamp | None = None) -> bool:
    now = now or B.now_et()
    hm = now.strftime("%H:%M")
    return now.weekday() < 5 and "09:25" <= hm <= "16:05"


def rebuild(args) -> bool:
    t0 = time.time()
    try:
        payload = B.build(args.asof, args.sessions, minutes=not args.no_minutes, names=args.names,
                          live=not args.settled, slow_ttl=args.slow_ttl)
    except Exception:
        print(f"[{B.now_et():%H:%M:%S}] build failed:\n{traceback.format_exc()[-1500:]}", file=sys.stderr)
        return False
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "desk.json.tmp"
    tmp.write_text(json.dumps(payload, separators=(",", ":")))
    tmp.replace(out / "desk.json")                       # atomic: a poll never reads a half-written file
    if B.TEMPLATE.is_file():
        # The template is an artifact fragment (no <html>/<head>: the artifact wrapper adds them, with a
        # charset). Served raw, the browser guesses windows-1252 and every dash becomes mojibake, so the
        # served copy gets a minimal skeleton of its own. The artifact keeps the bare fragment.
        body = B.render(payload).replace("__DESK_LIVE__", "desk.json")
        html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
                '</head><body style="margin:0">' + body + '</body></html>')
        (out / "index.html").write_text(html, encoding="utf-8")
        # the bare fragment for the claude.ai artifact, republished on a schedule so the link moves too
        (out / "artifact.html").write_text(B.render(payload), encoding="utf-8")
    st = payload.get("stamps", {})
    print(f"[{B.now_et():%H:%M:%S}] built in {time.time() - t0:.0f}s · {len(payload['prints'])} prints · {len(payload['plays'])} plays · "
          f"prints {str(st.get('prints', '—'))[11:19]} · quotes {str(st.get('quotes', '—'))[11:19]} · "
          f"profiles {st.get('profiles', '—')} · vol {str(st.get('vol_gauge', '—'))[11:19]}", file=sys.stderr)
    return True


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *a):                      # the loop's own line is enough
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")    # the page asks with If-Modified-Since; a 304 costs nothing
        super().end_headers()


def serve(port: int, directory: Path) -> threading.Thread:
    handler = functools.partial(Quiet, directory=str(directory))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    print(f"serving {directory} on http://127.0.0.1:{port}/index.html", file=sys.stderr)
    return t


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=15, help="seconds between builds in market hours")
    ap.add_argument("--idle", type=int, default=600, help="seconds between builds outside market hours")
    ap.add_argument("--port", type=int, default=8086)
    ap.add_argument("--once", action="store_true", help="one build, no server")
    ap.add_argument("--settled", action="store_true", help="no live tape: the last settled session only")
    ap.add_argument("--asof", default=None)
    ap.add_argument("--sessions", type=int, default=3)
    ap.add_argument("--no-minutes", action="store_true")
    ap.add_argument("--names", nargs="*", default=None)
    ap.add_argument("--slow-ttl", type=float, default=B.SLOW_TTL_MIN)
    ap.add_argument("--out", default=str(B.OUT))
    args = ap.parse_args()
    if args.once:
        return 0 if rebuild(args) else 1
    serve(args.port, Path(args.out))
    while True:
        started = time.time()
        rebuild(args)
        wait = (args.every if market_hours() else args.idle) - (time.time() - started)
        time.sleep(max(5.0, wait))


if __name__ == "__main__":
    sys.exit(main())
