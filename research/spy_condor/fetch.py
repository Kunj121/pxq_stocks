"""Daily bars for SPY options on each iron-condor entry day, 2024-01-19 ->.

Two non-overlapping schedules, both entered on an expiry day and held to the next one:
  monthly  third-Friday expiry -> next monthly (>= 21 DTE)
  weekly   Friday expiry -> next Friday expiry (Thursday when Friday is a holiday)
On each entry day: every call and put of the target expiry struck within +-WIDTH of spot
(entry day and the next two sessions, so a strike that did not trade can fall back a day).
Alpaca serves expired contracts only, from 2024-01-18.

    python research/spy_condor/fetch.py

Output: data/spy_condor/{stock_raw_1Day,option_entry_1Day}.parquet
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402
from research.aapl_wheel.fetch import contracts, monthly_expiries  # noqa: E402

OUT = ROOT / "data" / "spy_condor"
START = "2024-01-19"
WIDTH = {"monthly": 0.15, "weekly": 0.08}


def weekly_expiries(c: AlpacaClient, start: str, end: str) -> list[pd.Timestamp]:
    tds = {pd.Timestamp(d["date"]) for d in c.calendar(start, end)}
    return [f if f in tds else f - pd.Timedelta(days=1) for f in pd.date_range(start, end, freq="W-FRI")]


def entry_bars(c: AlpacaClient, entry: pd.Timestamp, exp: pd.Timestamp, spot: float, width: float) -> pd.DataFrame:
    k = contracts(c, exp, "SPY")
    k = k[k.occ.str.startswith("SPY") & ((k.strike - spot).abs() <= width * spot)]
    rows, syms = [], k.occ.tolist()
    for i in range(0, len(syms), 100):
        p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": f"{entry:%Y-%m-%d}",
             "end": f"{entry + pd.Timedelta(days=4):%Y-%m-%d}T23:59:59Z", "limit": 10000}
        for page in c.paginate("/v1beta1/options/bars", p):
            for sym, bars in (page.get("bars") or {}).items():
                rows += [{"occ": sym, "ts": b["t"], "c": b["c"], "vw": b["vw"], "v": b["v"]} for b in bars]
    b = pd.DataFrame(rows)
    if b.empty:
        return b
    b["date"] = pd.to_datetime(b.ts).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    return b.merge(k, on="occ").assign(entry=entry)


def main() -> int:
    c = AlpacaClient()
    today = pd.Timestamp.now().normalize()
    raw = c.stock_bars(["SPY"], "1Day", "2022-01-01", f"{today - pd.Timedelta(days=1):%Y-%m-%d}", adjustment="raw", feed="sip")["SPY"]
    st = pd.DataFrame(raw)
    st["date"] = pd.to_datetime(st["t"]).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    st = st.set_index("date")[["o", "h", "l", "c", "v", "vw"]]
    st.to_parquet(OUT / "stock_raw_1Day.parquet")
    f = OUT / "option_entry_1Day.parquet"
    have = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["entry", "schedule"])
    frames = [have]
    end = f"{today + pd.Timedelta(days=60):%Y-%m-%d}"
    for sched, exps in (("monthly", monthly_expiries(c, START, end)), ("weekly", weekly_expiries(c, START, end))):
        exps = [e for e in exps if e < today and e >= pd.Timestamp(START)]
        done = set(have[have.schedule == sched].entry)
        for entry in exps:
            nxt = [e for e in exps if (e - entry).days >= (21 if sched == "monthly" else 5)]
            if not nxt or entry not in st.index or entry in done:
                continue
            b = entry_bars(c, entry, nxt[0], st.loc[entry, "c"], WIDTH[sched])
            if len(b):
                frames.append(b.assign(schedule=sched))
            print(f"{sched} {entry:%Y-%m-%d} -> {nxt[0]:%Y-%m-%d} bars {len(b)}", flush=True)
    pd.concat(frames, ignore_index=True).to_parquet(f, index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
