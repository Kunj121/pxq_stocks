"""Walk-forward 3-state variance HMM per sector SPDR, one refit per month-end, 2016 ->.

Each month-end the model is refit on the ticker's own daily log returns from START up to
that close (warm-started from the previous month) and the filtered state at the close is
kept. Labels are causal; the means are pinned at zero, so a state is a volatility level.
XLF starts after the 2016-09-19 XLRE spin-off print that Alpaca's adjustment leaves in.

    python research/sector_mom/states.py

Output: data/sector_mom/{close_adj_1Day,hmm_states}.parquet
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402
from research.regime_detection import hmm_core as H  # noqa: E402
from research.sector_cc.hmm_regime import NAMES, fit_n  # noqa: E402

OUT = ROOT / "data" / "sector_mom"
SYMS = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SPY"]
START = "2016-09-20"
MIN_OBS = 250
N = 3


def main() -> int:
    c = AlpacaClient()
    end = f"{pd.Timestamp.now().normalize() - pd.Timedelta(days=1):%Y-%m-%d}"
    raw = c.stock_bars(SYMS, "1Day", START, end, adjustment="all", feed="sip")
    rows = [{"sym": s, "t": b["t"], "close": b["c"]} for s, bs in raw.items() for b in bs]
    px = pd.DataFrame(rows)
    px["date"] = pd.to_datetime(px.t).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    close = px.pivot(index="date", columns="sym", values="close")
    close.to_parquet(OUT / "close_adj_1Day.parquet")
    ret = np.log(close).diff()
    month_ends = list(close.groupby(close.index.to_period("M")).apply(lambda g: g.index.max()))
    rng = np.random.default_rng(H.SEED)
    out = []
    for sym in SYMS:
        r_all, warm = ret[sym].dropna(), None
        for me in month_ends:
            r = r_all[r_all.index <= me].to_numpy()
            if len(r) < MIN_OBS:
                continue
            pi, A, var, _ = fit_n(r, N, restarts=2 if warm else 8, rng=rng, warm=warm)
            warm = (pi, A, var)
            alpha = H.forward(H.emission(r, var), pi, A)[0]
            out.append({"sym": sym, "date": me, "state": NAMES[N][int(alpha[-1].argmax())],
                        "p_stress": alpha[-1, -1], "p_calm": alpha[-1, 0],
                        "recent_stress": bool((alpha[-22:-1, -1] > 0.5).any())})
        print(sym, "done", flush=True)
    pd.DataFrame(out).to_parquet(OUT / "hmm_states.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
