"""The underlying, minute by minute, around every paper lot of a session.

    python research/quantdata/plot_underlying.py 2026-11-17
    python research/quantdata/plot_underlying.py 2026-11-16 2026-11-17 --open

One panel per lot: the underlying's 1-minute closes for the whole session
(Alpaca, IEX feed), the sweep's print time and the spot it printed at, the
entry and exit fills, and the hold shaded. Reads `data/paper_trades/events.jsonl`
(copy it from the droplet first) and the session's alert ledger. Writes
`out/paper_trades/underlying_<session>.png`.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]
import paper_trader as T  # noqa: E402

ET = ZoneInfo("America/New_York")
EVENTS = ROOT / "data" / "paper_trades" / "events.jsonl"
OUT = ROOT / "out" / "paper_trades"

# dataviz reference palette, light surface
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e1"
SERIES, ENTRY, EXIT, PRINT = "#2a78d6", "#008300", "#e34948", "#52514e"


def lots_for(session: str) -> list[dict]:
    """Entry/exit fills per lot from the events log, keyed by signal id."""
    lots: dict[str, dict] = {}
    for line in EVENTS.read_text().splitlines():
        e = json.loads(line)
        if not e["ts"].startswith(session) or e["event"] not in ("buy_filled", "sell_filled"):
            continue
        l = lots.setdefault(e["id"], {"symbol": e["symbol"], "buys": [], "sells": []})
        ts = datetime.fromisoformat(e["ts"])
        (l["buys"] if e["event"] == "buy_filled" else l["sells"]).append(
            (ts, float(e["price"]), int(e["qty"]), e.get("why", "")))
    ledger = pd.read_parquet(ROOT / "data" / "sweep_alerts" / f"alerts_{session}.parquet")
    ledger["id"] = ledger["id"].astype(str)
    out = []
    for sid, l in lots.items():
        row = ledger[ledger["id"] == sid]
        if not len(row):
            continue
        r = row.iloc[0]
        pnl = sum(q * p for _, p, q, _ in l["sells"]) * 100 - sum(q * p for _, p, q, _ in l["buys"]) * 100
        out.append({**l, "ticker": r["ticker"], "name": f"{r['ticker']} {r['strikePrice']:g}"
                    f"{r['contractType'][0]} {r['expirationDate'][5:]}", "route": T.route_of(r["tradeType"]),
                    "signal_ts": pd.Timestamp(r["ts"]).tz_convert(ET), "signal_spot": float(r["stockPrice"]),
                    "direction": "BULL" if r["contractType"] == "CALL" else "BEAR", "pnl": pnl})
    return sorted(out, key=lambda l: l["signal_ts"])


def minute_bars(api: T.Alpaca, ticker: str, session: str) -> pd.DataFrame:
    out = api.get("/v2/stocks/bars", base=T.DATA_BASE, symbols=ticker, timeframe="1Min",
                  start=f"{session}T14:30:00Z", end=f"{session}T21:00:00Z", feed="iex", limit=10000)
    df = pd.DataFrame((out or {}).get("bars", {}).get(ticker, []))
    if len(df):
        df["t"] = pd.to_datetime(df["t"]).dt.tz_convert(ET)
    return df


def plot(session: str, show: bool = False) -> Path:
    api = T.Alpaca()
    lots = lots_for(session)
    if not lots:
        raise SystemExit(f"no filled lots on {session} in {EVENTS}")
    n = len(lots)
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(7.2 * cols, 3.4 * rows), squeeze=False,
                             facecolor=SURFACE)
    bars_cache: dict[str, pd.DataFrame] = {}
    for ax, lot in zip(axes.flat, lots):
        tk = lot["ticker"]
        if tk not in bars_cache:
            bars_cache[tk] = minute_bars(api, tk, session)
        b = bars_cache[tk]
        ax.set_facecolor(SURFACE)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(GRID)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.tick_params(colors=INK2, labelsize=8)
        if len(b):
            ax.plot(b["t"], b["c"], color=SERIES, linewidth=1.6, solid_joinstyle="round")
        # the hold
        t_in = min(t for t, *_ in lot["buys"])
        t_out = max(t for t, *_ in lot["sells"]) if lot["sells"] else None
        if t_out:
            ax.axvspan(t_in, t_out, color=SERIES, alpha=0.07, linewidth=0)
        # the print: a dashed vertical at the sweep's time, and the spot it saw
        ax.axvline(lot["signal_ts"], color=PRINT, linewidth=1, linestyle=(0, (3, 3)))
        ax.axhline(lot["signal_spot"], color=PRINT, linewidth=0.8, linestyle=(0, (1, 2)))
        spot_at = lambda t: float(b.loc[(b["t"] - t).abs().idxmin(), "c"]) if len(b) else lot["signal_spot"]
        for t, p, q, _ in lot["buys"]:
            ax.plot(t, spot_at(t), marker="o", markersize=9, color=ENTRY, markeredgecolor=SURFACE,
                    markeredgewidth=2, linestyle="none", zorder=5)
            ax.annotate(f"in {t:%H:%M} · {q} @ {p:.2f}", (t, spot_at(t)), xytext=(6, 10),
                        textcoords="offset points", fontsize=8, color=INK)
        for t, p, q, why in lot["sells"]:
            ax.plot(t, spot_at(t), marker="o", markersize=9, color=EXIT, markeredgecolor=SURFACE,
                    markeredgewidth=2, linestyle="none", zorder=5)
            short = why.split(",")[0] if "target" in why or "window" in why or "red" in why else why
            ax.annotate(f"out {t:%H:%M} · {q} @ {p:.2f}\n{short}", (t, spot_at(t)), xytext=(6, -22),
                        textcoords="offset points", fontsize=8, color=INK)
        arrow = "▲" if lot["direction"] == "BULL" else "▼"
        ax.set_title(f"{lot['name']}  {arrow} {lot['route']}  ·  print {lot['signal_ts']:%H:%M} at "
                     f"{lot['signal_spot']:.2f}  ·  P&L {lot['pnl']:+,.0f}", loc="left", fontsize=10,
                     color=INK, pad=8)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=ET))
        ax.xaxis.set_major_locator(mdates.HourLocator(tz=ET))
        ax.set_xlim(datetime.fromisoformat(f"{session}T09:30").replace(tzinfo=ET),
                    datetime.fromisoformat(f"{session}T16:00").replace(tzinfo=ET))
    for ax in axes.flat[n:]:
        ax.set_visible(False)
    fig.suptitle(f"Underlying, 1-minute, around each paper lot · {session} · "
                 f"green = entry fill, red = exit fill, dashed = the sweep's print, dotted = its spot",
                 x=0.01, ha="left", fontsize=10, color=INK2)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"underlying_{session}.png"
    fig.savefig(path, dpi=160, facecolor=SURFACE)
    print(f"wrote {path} — {n} lots")
    if show and sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    return path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("sessions", nargs="+", metavar="YYYY-MM-DD")
    p.add_argument("--open", action="store_true", help="open the PNG in Preview (macOS)")
    a = p.parse_args()
    for s in a.sessions:
        plot(s, show=a.open)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
