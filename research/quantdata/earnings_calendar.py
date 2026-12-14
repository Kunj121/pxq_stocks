"""The earnings calendar the paper trader reads to leave swings before a report.

    python research/quantdata/earnings_calendar.py build DUMP [DUMP ...]   # -> earnings_calendar.json
    python research/quantdata/earnings_calendar.py show TICKER [TICKER ...]

Source: Robinhood MCP `get_earnings_calendar` (market-wide, 31 days a call), which only
Claude's tool layer can call. A refresh is therefore: pull the next two 31-day windows
with the tool, pass the saved results to `build`, commit `earnings_calendar.json` to
research/paper-replications and push. The trader on the droplet downloads that file from
GitHub (the repo is public) and keeps a copy beside its state, so a failed download falls
back to the last one it had. A weekly scheduled session does the refresh (2026-12-14).

The file is compact: {"asof", "source", "window": [first, last],
"reports": {TICKER: [[date, timing, verified], ...]}} with timing "am", "pm" or null.
One report per ticker and date; where two records disagree on the hour the timing is
null, which the trader reads as before the open — the earlier exit.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "earnings_calendar.json"


def build(paths: list[str | Path], out: Path = OUT, asof: str | None = None) -> dict:
    """Fold one or more saved `get_earnings_calendar` results into the trader's file."""
    seen: dict[tuple[str, str], dict] = {}
    for path in paths:
        for rec in json.loads(Path(path).read_text())["data"]["results"]:
            rep = rec.get("report") or {}
            sym, date = str(rec.get("symbol") or "").upper(), rep.get("date")
            if not sym or not date:
                continue
            timing = rep.get("timing") if rep.get("timing") in ("am", "pm") else None
            verified = bool(rep.get("verified"))
            key = (sym, date[:10])
            old = seen.get(key)
            if old is None:
                seen[key] = {"timing": timing, "verified": verified}
            elif verified and not old["verified"]:
                seen[key] = {"timing": timing, "verified": True}
            elif verified == old["verified"] and timing != old["timing"]:
                old["timing"] = None            # disagreement: the earlier exit
    if not seen:
        raise ValueError("no earnings records in the given files")
    reports: dict[str, list] = {}
    for (sym, date), v in sorted(seen.items()):
        reports.setdefault(sym, []).append([date, v["timing"], v["verified"]])
    dates = sorted(k[1] for k in seen)
    doc = {"asof": asof or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source": "robinhood get_earnings_calendar",
           "window": [dates[0], dates[-1]], "reports": reports}
    out.write_text(json.dumps(doc, separators=(",", ":"), sort_keys=True) + "\n")
    return doc


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "build":
        doc = build(argv[1:])
        n = sum(len(v) for v in doc["reports"].values())
        print(f"{OUT.name}: {n} reports for {len(doc['reports'])} tickers, "
              f"{doc['window'][0]} .. {doc['window'][1]}, asof {doc['asof']}")
        return 0
    if len(argv) >= 2 and argv[0] == "show":
        doc = json.loads(OUT.read_text())
        print(f"asof {doc['asof']} window {doc['window'][0]} .. {doc['window'][1]}")
        for t in argv[1:]:
            print(t.upper(), doc["reports"].get(t.upper(), "not in the window"))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
