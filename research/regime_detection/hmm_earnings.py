"""Are a single name's HMM stress sessions just its earnings weeks?

Earnings dates come from the SEC 8-K filings carrying Item 2.02 (results of operations),
pulled through the repo's EDGAR client.  For each ticker: the share of smoothed stress
sessions that fall within +-WINDOW sessions of an earnings 8-K, against the share of all
sessions that do; the same for the walk-forward filtered state; and how many of the
stress episodes SPY did not share contain an earnings date.

    python research/regime_detection/hmm_earnings.py NVDA AMD
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "regime_detection"
OUT = ROOT / "out" / "regime_detection"
sys.path.insert(0, str(ROOT / "research" / "regime_detection"))
from hmm_spy import episodes  # noqa: E402

CIK = {"NVDA": 1045810, "AMD": 2488}
WINDOW = 2


def user_agent() -> str:
    ua = os.environ.get("SEC_USER_AGENT") or dotenv_values(ROOT / ".env").get("SEC_USER_AGENT")
    if not ua:
        raise SystemExit("SEC_USER_AGENT not set")
    return ua


def earnings_8k_dates(cik: int, client: httpx.Client) -> pd.DatetimeIndex:
    """Filing dates of 8-Ks with Item 2.02, across the recent block and the older paginated files."""
    base = "https://data.sec.gov/submissions/"
    sub = client.get(f"{base}CIK{cik:010d}.json").json()
    blocks = [sub["filings"]["recent"]] + [
        client.get(base + f["name"]).json() for f in sub["filings"].get("files", [])
    ]
    dates = []
    for b in blocks:
        df = pd.DataFrame({k: b[k] for k in ("form", "filingDate", "items")})
        hit = df[(df.form.str.startswith("8-K")) & (df["items"].fillna("").str.contains("2.02"))]
        dates += list(pd.to_datetime(hit.filingDate))
    return pd.DatetimeIndex(sorted(set(dates)))


def main(tickers: list[str]) -> int:
    lines = []
    with httpx.Client(headers={"User-Agent": user_agent(), "Accept-Encoding": "gzip, deflate"}, timeout=30) as c:
        for t in tickers:
            d = pd.read_parquet(DATA / f"hmm_{t.lower()}.parquet")
            spy = pd.read_parquet(DATA / "hmm_spy.parquet")
            ed = earnings_8k_dates(CIK[t], c)
            ed = ed[(ed >= d.index[0]) & (ed <= d.index[-1])]
            # map each 8-K to the session index; a pm release lands on the next session's return,
            # so the window is centred one session after the filing
            pos = np.searchsorted(d.index.values, ed.values)
            near = np.zeros(len(d), dtype=bool)
            for p in pos:
                near[max(0, p - WINDOW + 1): min(len(d), p + WINDOW + 1)] = True
            d["near_earn"] = near
            sm = d.p_hi_smooth > 0.5
            fl = d.p_hi_filt > 0.5
            lines.append(f"\n{t}: {len(ed)} earnings 8-Ks {ed[0].date()} to {ed[-1].date()}, window +-{WINDOW} sessions "
                         f"covers {near.mean():.1%} of sessions")
            lines.append(f"  smoothed stress sessions near earnings: {d.near_earn[sm].mean():.1%} "
                         f"(base rate {near.mean():.1%}); share of near-earnings sessions in stress: {sm[d.near_earn].mean():.1%} "
                         f"vs {sm[~d.near_earn].mean():.1%} away")
            f = d.dropna(subset=["p_hi_filt"])
            lines.append(f"  filtered stress sessions near earnings: {f.near_earn[f.p_hi_filt > 0.5].mean():.1%} "
                         f"(base rate {f.near_earn.mean():.1%})")
            # own episodes: SPY calm on 75%+ of the sessions
            sm_spy = (spy.p_hi_smooth > 0.5).reindex(d.index).fillna(False)
            ep = episodes(sm)
            ep = ep[ep.sessions >= 5].copy()
            ep["spy_share"] = [sm_spy.loc[pd.Timestamp(a):pd.Timestamp(b)].mean() for a, b in zip(ep.start, ep.end)]
            ep["has_earnings"] = [d.near_earn.loc[pd.Timestamp(a):pd.Timestamp(b)].any() for a, b in zip(ep.start, ep.end)]
            own = ep[ep.spy_share < 0.25]
            shared = ep[ep.spy_share >= 0.25]
            lines.append(f"  own episodes (SPY calm): {len(own)}, of which {own.has_earnings.sum()} contain an earnings date; "
                         f"shared episodes: {len(shared)}, of which {shared.has_earnings.sum()} do")
            lines.append("  own episodes:")
            lines.append("  " + own.to_string(index=False).replace("\n", "\n  "))
            # the forecast question: HMM vs EWMA on earnings vs non-earnings sessions
            sys.path.insert(0, str(ROOT / "research" / "sweep_events"))
            from vol_model import dm_test
            r = d.r
            tt = f.dropna(subset=["y1"]).copy()
            tt["f_hmm"] = np.log(tt.var_hmm)
            tt["f_ewma"] = np.log((r ** 2).ewm(alpha=0.06, adjust=False).mean()).reindex(tt.index)
            cal = tt.index < tt.index[0] + pd.Timedelta(days=365)
            for col in ["f_hmm", "f_ewma"]:
                tt[col] = tt[col] + (tt.loc[cal, "y1"] - tt.loc[cal, col]).mean()
            sc = tt[~cal]
            for label, mask in [("all", np.ones(len(sc), bool)), ("near earnings", sc.near_earn.values),
                                ("away from earnings", ~sc.near_earn.values)]:
                s = sc[mask]
                m, tstat, n = dm_test(s.y1, s.f_hmm, s.f_ewma, loss="se")
                lines.append(f"  DM HMM vs EWMA [se], {label:20s}: n {n:5d}, mean diff {m:+.4f}, t = {tstat:+.2f}")
    text = "\n".join(lines) + "\n"
    print(text)
    (OUT / "hmm_earnings.txt").write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["NVDA", "AMD"]))
