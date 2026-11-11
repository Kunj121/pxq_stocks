"""Do the sector HMM regimes agree with SPY's?

Reads the per-ticker panels written by hmm_spy.py and asks, for each sector against SPY:
agreement of the stress label (smoothed, in-sample, and filtered, walk-forward), Cohen's
kappa, correlation of the filtered probabilities, and for each sector stress episode of five
sessions or more whether SPY was in stress at the same time.

    python research/regime_detection/hmm_compare.py XLK XLE XLU
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "regime_detection"
OUT = ROOT / "out" / "regime_detection"
sys.path.insert(0, str(ROOT / "research" / "regime_detection"))
from hmm_spy import episodes  # noqa: E402


def kappa(a: pd.Series, b: pd.Series) -> float:
    po = (a == b).mean()
    pe = a.mean() * b.mean() + (1 - a.mean()) * (1 - b.mean())
    return (po - pe) / (1 - pe)


def main(tickers: list[str]) -> int:
    spy = pd.read_parquet(DATA / "hmm_spy.parquet")
    lines = []
    rows = []
    for t in tickers:
        d = pd.read_parquet(DATA / f"hmm_{t.lower()}.parquet")
        j = d.join(spy[["p_hi_smooth", "p_hi_filt", "r"]], rsuffix="_spy", how="inner")
        sm, sm_spy = j.p_hi_smooth > 0.5, j.p_hi_smooth_spy > 0.5
        f = j.dropna(subset=["p_hi_filt", "p_hi_filt_spy"])
        fl, fl_spy = f.p_hi_filt > 0.5, f.p_hi_filt_spy > 0.5
        rows.append(dict(
            ticker=t,
            stress_share=sm.mean(),
            agree_smoothed=(sm == sm_spy).mean(),
            kappa_smoothed=kappa(sm, sm_spy),
            agree_filtered=(fl == fl_spy).mean(),
            kappa_filtered=kappa(fl, fl_spy),
            corr_filtered=f.p_hi_filt.corr(f.p_hi_filt_spy),
            corr_returns=j.r.corr(j.r_spy),
            own_stress_spy_calm=(sm & ~sm_spy).mean(),
            spy_stress_own_calm=(~sm & sm_spy).mean(),
        ))
        ep = episodes(sm)
        ep = ep[ep.sessions >= 5].copy()
        spy_share = []
        for _, e in ep.iterrows():
            w = sm_spy.loc[pd.Timestamp(e.start):pd.Timestamp(e.end)]
            spy_share.append(w.mean())
        ep["spy_in_stress"] = np.round(spy_share, 2)
        lines.append(f"\n{t}: smoothed stress episodes of 5+ sessions, with the share of those sessions SPY also called stress")
        lines.append(ep.to_string(index=False))
        own = ep[ep.spy_in_stress < 0.25]
        lines.append(f"{t} episodes SPY mostly did not share: {len(own)} of {len(ep)} ({own.sessions.sum()} sessions)")
    tab = pd.DataFrame(rows).set_index("ticker").round(3)
    head = "sector vs SPY: label agreement, Cohen's kappa, correlation of filtered probabilities\n" + tab.to_string()
    text = head + "\n" + "\n".join(lines) + "\n"
    print(text)
    (OUT / "hmm_compare.txt").write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["XLK", "XLE", "XLU"]))
