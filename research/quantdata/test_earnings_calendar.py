import json
from datetime import datetime
from pathlib import Path

import earnings_calendar as E
import paper_trader as T


def _dump(tmp_path: Path, name: str, rows: list) -> Path:
    p = tmp_path / name
    p.write_text(json.dumps({"data": {"results": rows}}))
    return p


def _rec(sym, date, timing, verified):
    return {"symbol": sym, "report": {"date": date, "timing": timing, "verified": verified}}


def test_build_dedupes_prefers_verified_and_nulls_disagreement(tmp_path):
    a = _dump(tmp_path, "a.txt", [_rec("MU", "2026-12-17", "pm", False), _rec("MU", "2026-12-17", "pm", True),
                                  _rec("X", "2026-12-20", "am", False), _rec("X", "2026-12-20", "pm", False),
                                  _rec("Y", "2027-01-05", "xx", True)])
    out = tmp_path / "cal.json"
    doc = E.build([a], out, asof="2026-12-14T00:00:00Z")
    assert doc["reports"]["MU"] == [["2026-12-17", "pm", True]]
    assert doc["reports"]["X"] == [["2026-12-20", None, False]]
    assert doc["reports"]["Y"] == [["2027-01-05", None, True]]
    assert doc["window"] == ["2026-12-17", "2027-01-05"] and json.loads(out.read_text()) == doc


def test_committed_calendar_reads_in_the_trader():
    doc = json.loads(E.OUT.read_text())
    assert doc["asof"] and doc["reports"]
    for sym, reps in doc["reports"].items():
        for date, timing, verified in reps:
            assert len(date) == 10 and timing in ("am", "pm", None) and isinstance(verified, bool)
    now = datetime.fromisoformat(doc["window"][0] + "T08:00:00").replace(tzinfo=T.ET)
    for sym, reps in list(doc["reports"].items())[:200]:
        T.earnings_exit(reps, now, "2099-01-01", lambda d: d)
