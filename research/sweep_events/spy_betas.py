"""SPY betas for the alert universe, cached to `data/spy_betas.parquet`.

The alert watcher cannot compute these itself: beta needs 120 sessions of daily
history per ticker, and pulling that per alert would put a multi-second Alpaca
round trip in the path of a signal that is only actionable for minutes. So it is
precomputed here and read as a table.

Beta is the OLS slope of the ticker's daily log returns on SPY's over the last
`BETA_SESSIONS` completed sessions — the same estimator
`hedged_backtest.betas()` uses inside the backtest, so a hedge sized live and a
hedge sized in a replay agree.

**The table goes stale.** Beta drifts, and a name whose beta was measured three
months ago is being hedged on an old number. `asof_date` is written into every row so
a consumer can refuse or warn; `sweep_alerts` warns past `STALE_DAYS`. The
column is `asof_date`, not `asof`: `DataFrame.asof` is a real pandas method, so
`frame.asof` on the short name silently returns the method rather than the
column — the same collision `market_cap.py` hit.

    python research/sweep_events/spy_betas.py                 # refresh the alert universe
    python research/sweep_events/spy_betas.py NVDA MU TSLA     # refresh named tickers
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

DATA = ROOT / "data"
STORE = DATA / "spy_betas.parquet"
BETA_SESSIONS = 120
BETA_MIN_SESSIONS = 60
STALE_DAYS = 45


def universe() -> list[str]:
    """Every ticker that has ever triggered, plus anything in the recent flow."""
    names: set[str] = set()
    log = DATA / "dashboard_trades.parquet"
    if log.exists():
        names |= set(pd.read_parquet(log, columns=["ticker"]).ticker.unique())
    flow_dir = DATA / "sweep_flow"
    if flow_dir.exists():
        recent = sorted(flow_dir.glob("*.parquet"))[-40:]
        for f in recent:
            # A session with no qualifying prints is written as an empty frame
            # with no schema, which raises on a projected read. Skipping it is
            # right: it contributes no tickers either way.
            try:
                names |= set(pd.read_parquet(f, columns=["ticker"]).ticker.unique())
            except Exception:
                continue
    return sorted(n for n in names if isinstance(n, str) and n and n != "SPY")


def build(tickers: list[str] | None = None) -> pd.DataFrame:
    from backtest.data import load_bars

    tickers = tickers or universe()
    end = pd.Timestamp.now(tz="America/New_York").normalize()
    start = (end - pd.Timedelta(days=int(BETA_SESSIONS * 2.2))).date().isoformat()
    print(f"{len(tickers)} tickers · daily bars {start} .. {end.date()}")

    rows, missing = [], []
    for i in range(0, len(tickers), 40):
        batch = tickers[i:i + 40]
        try:
            close = load_bars(batch + ["SPY"], start, end.date().isoformat(),
                              timeframe="1Day", adjustment="all").field("close")
        except Exception as exc:                       # a bad symbol must not sink the batch
            print(f"  batch {i//40}: {type(exc).__name__} — retrying one at a time")
            close = None
            for t in batch:
                try:
                    c = load_bars([t, "SPY"], start, end.date().isoformat(),
                                  timeframe="1Day", adjustment="all").field("close")
                    close = c if close is None else close.join(c[[t]], how="outer")
                except Exception:
                    missing.append(t)
        if close is None or "SPY" not in close:
            continue
        rets = np.log(close).diff()
        spy = rets["SPY"]
        for t in batch:
            if t not in rets:
                missing.append(t); continue
            pair = pd.concat([rets[t], spy], axis=1).dropna().tail(BETA_SESSIONS)
            if len(pair) < BETA_MIN_SESSIONS:
                missing.append(t); continue
            x, y = pair.iloc[:, 1].values, pair.iloc[:, 0].values
            rows.append({"ticker": t, "beta": float(np.cov(x, y, ddof=1)[0, 1] / np.var(x, ddof=1)),
                         "sessions": len(pair), "asof_date": end.tz_localize(None).normalize()})
        print(f"  {min(i + 40, len(tickers))}/{len(tickers)} …", flush=True)

    frame = pd.DataFrame(rows).sort_values("ticker").reset_index(drop=True)
    frame.to_parquet(STORE, index=False)
    if missing:
        print(f"  no beta for {len(missing)}: {', '.join(sorted(set(missing))[:12])}"
              f"{' …' if len(missing) > 12 else ''}")
    return frame


def frame() -> pd.DataFrame:
    if not STORE.exists():
        raise FileNotFoundError(f"{STORE} missing — run spy_betas.py")
    return pd.read_parquet(STORE)


def lookup(ticker: str) -> tuple[float | None, int]:
    """(beta, days_stale). `(None, -1)` when the table has no row for the ticker."""
    try:
        f = frame()
    except FileNotFoundError:
        return None, -1
    hit = f[f.ticker == ticker]
    if not len(hit):
        return None, -1
    asof = pd.Timestamp(hit.asof_date.iloc[0])
    stale = (pd.Timestamp.now().normalize() - asof).days
    return float(hit.beta.iloc[0]), int(stale)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    out = build(args or None)
    print(f"\nwrote {STORE} — {len(out)} tickers")
    print(f"  beta: median {out.beta.median():.2f}  p10 {out.beta.quantile(.1):.2f}  "
          f"p90 {out.beta.quantile(.9):.2f}  asof {out.asof_date.iloc[0].date()}")
