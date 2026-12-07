"""Can this contract pay, if the signal is right?

A companion to `gates.py`, asking the opposite question. The gates ask *"is the
regime favourable?"* — a predictive claim, and one that `oos_test.py` showed does
not survive out of sample (the nine-gate paper state came in 3.6pp **behind**
random entry on H2; the fitted composite 69pp behind). Nothing here predicts
anything. These three checks are **accounting**: they ask whether the structure
can turn a correct call into money, and they stay valid whether or not the sweep
edge is ever established.

    from deployability import evaluate
    evaluate(spot=540.58, strike=520, expiry="2026-10-16", right="P",
             option_price=14.925, iv=0.5782, delta=-0.333, theta=-0.7478,
             bid=14.30, ask=15.55, daily=bars, now="2026-10-01 14:34")

The three:

1. **vol_edge**   — is implied below what the name actually delivers over a
                    window matched to the hold? Long premium needs RV >= IV.
2. **theta_hurdle** — theta/delta converts decay into the underlying drift
                    required to stand still, measured against the name's ATR.
                    Scored in ATR, deliberately NOT in sigma: see the identity
                    note on `MAX_HURDLE_ATR`.
3. **spread_tax**  — round-trip bid/ask as a fraction of premium. On one lot this
                    is routinely larger than any edge measured in EDGE_TESTS.md.

**Provenance.** The repo convention (`notes/entry_gate_checks.md` §1) is that a
sourced threshold and an invented one never share a table unmarked. Only the
spread limit is sourced:

    spread_tax     <= 0.10 per side   papers/intraday_signal.md §8 ("5-10%")
    vol_edge       RV/IV >= 1.0       MINE — the breakeven of the vega leg, so
                                      arguably definitional, but untested here
    theta_hurdle   <= 0.25 ATR/day    MINE — see MAX_HURDLE_ATR for the reasoning
                                      and for the sigma version that does not work

None of the three has been scored against outcomes. They are filters on
structural viability, not evidence of edge.

Measured across the 112 scoreable sweeps in `sweeps.parquet`
(`run_deployability.py`): vol_edge passes 27.7%, theta_hurdle 87.5% — the latter
biting only on short-dated contracts (70% pass at 0-7 DTE, 100% at 21+). Only
`vol_edge` really discriminates, and the direction is informative — three
quarters of logged sweeps were priced ABOVE the name's own hold-matched
realised vol, which is what EDGE_TESTS.md §4 found by another route.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

#: Sourced: papers/intraday_signal.md §8. Per side, against the mid.
MAX_SPREAD_PER_SIDE = 0.10
#: MINE. RV/IV below 1 means you are paying more for vol than the name has been
#: delivering — survivable, but it has to be earned back by direction alone.
MIN_RV_OVER_IV = 1.0
#: MINE. Net directional drift required per day, as a fraction of one ATR.
#: ATR is undirected daily range, so needing a quarter of it as *net* drift every
#: day is already demanding: over n days the requirement grows like n while
#: diffusion only delivers sqrt(n).
MAX_HURDLE_ATR = 0.25

#: The sigma-normalised version of the same quantity is an IDENTITY, not a test.
#: With BS-consistent greeks at r = 0,
#:
#:     req_total / (S sigma sqrt(T))  ==  phi(d1) / (2 |delta|)
#:
#: which is a pure function of moneyness — S, sigma and T all cancel. Over the
#: delta band gates.py already enforces (0.40-0.70) it can only take values
#: 0.25-0.48, so a threshold of 1.0 passes 99% of real contracts and tells you
#: nothing `delta_ok` has not already said. Kept as a reported diagnostic so the
#: cancellation is visible, never as a gate.
MAX_HURDLE_SIGMA = 1.0


def _wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def atr(daily: pd.DataFrame, n: int = 14) -> float:
    h, l, c = daily.high, daily.low, daily.close
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()],
                   axis=1).max(axis=1)
    return float(_wilder(tr, n).iloc[-1])


def realised_vol(daily: pd.DataFrame, sessions: int) -> float:
    """Annualised close-to-close vol over the trailing `sessions` bars."""
    r = np.log(daily.close).diff().dropna()
    if len(r) < max(5, sessions // 2):
        return float("nan")
    return float(r.tail(sessions).std() * np.sqrt(252))


def evaluate(*, spot: float, strike: float, expiry, right: str,
             option_price: float, iv: float, delta: float, theta: float,
             bid: float, ask: float, daily: pd.DataFrame,
             now=None, multiplier: float = 100.0) -> dict:
    """Three structural checks on one long-premium contract.

    `iv` as a decimal, `theta` per calendar day in dollars-per-share, `delta`
    signed. `daily` is that symbol's daily OHLCV, newest bar last, and must end
    **before or at** `now` — no peeking, same rule as `gates.py`.
    """
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now()
    now = now.tz_localize(None) if now.tzinfo else now
    exp = pd.Timestamp(expiry) + pd.Timedelta(hours=16)
    dte = (exp - now).total_seconds() / 86400
    right = right.upper()[0]

    # Bad input must raise, never pass. An expired contract floors dte at a
    # minute, which drives hurdle_sigma to ~0 and SILENTLY returns a pass; a
    # missing quote makes the spread 0.00 and does the same. Both are caller
    # bugs, and a deployability gate that green-lights them is worse than no
    # gate at all.
    if dte <= 0:
        raise ValueError(f"expiry {expiry} is not after {now}: dte={dte:.3f}")
    if not (bid > 0 and ask > 0) or ask < bid:
        raise ValueError(f"need a live two-sided quote, got bid={bid} ask={ask}")
    if option_price <= 0:
        raise ValueError(f"option_price must be positive, got {option_price}")

    # --- 1. vol edge ------------------------------------------------------
    # Window matched to the hold: a 15-day option is not priced off 252-day vol.
    # Floored at 10 so a 2-day contract still gets a measurable estimate.
    win = int(min(max(10, round(dte * 252 / 365)), 60))
    rv = realised_vol(daily, win)
    rv_over_iv = rv / iv if iv > 0 else float("nan")
    # This check is the window-sensitive one, and silently picking a window is
    # how it misleads: on DELL 2026-10-01 the matched 10d window reads 0.90x
    # while 20d reads 1.44x, because a single earnings gap sits 20 sessions back
    # and not 10. Report the term structure so the fragility is visible, and
    # flag when the verdict is not stable across it.
    rv_term = {w: realised_vol(daily, w) for w in (10, 20, 60)}
    votes = [v / iv >= MIN_RV_OVER_IV for v in rv_term.values()
             if np.isfinite(v) and iv > 0]
    rv_stable = bool(votes) and (all(votes) or not any(votes))

    # --- 2. theta hurdle --------------------------------------------------
    # theta/delta is the underlying move per day that exactly offsets decay.
    req_per_day = abs(theta) / abs(delta) if delta else float("nan")
    req_total = req_per_day * dte
    a = atr(daily)
    sigma_h = spot * iv * np.sqrt(dte / 365)          # market's own 1-sigma
    hurdle_atr = req_per_day / a if a else float("nan")
    hurdle_sigma = req_total / sigma_h if sigma_h else float("nan")

    # --- 3. spread tax ----------------------------------------------------
    mid = (bid + ask) / 2 if (bid and ask) else option_price
    per_side = (ask - bid) / mid if mid else float("nan")
    round_trip = 2 * (ask - bid) / option_price if option_price else float("nan")

    checks = {
        "vol_edge": bool(rv_over_iv >= MIN_RV_OVER_IV) if np.isfinite(rv_over_iv) else False,
        "theta_hurdle": bool(hurdle_atr <= MAX_HURDLE_ATR) if np.isfinite(hurdle_atr) else False,
        "spread_tax": bool(per_side <= MAX_SPREAD_PER_SIDE) if np.isfinite(per_side) else False,
    }
    failed = [k for k, v in checks.items() if not v]
    return {
        "dte": round(dte, 2), "right": right, "spot": spot, "strike": strike,
        # 1
        "iv": round(iv * 100, 2), "rv_window": win, "rv": round(rv * 100, 2),
        "rv_over_iv": round(rv_over_iv, 2),
        "rv_minus_iv": round((rv - iv) * 100, 2),
        "rv_10": round(rv_term[10] * 100, 2), "rv_20": round(rv_term[20] * 100, 2),
        "rv_60": round(rv_term[60] * 100, 2), "rv_stable": rv_stable,
        # 2
        "theta_per_day": round(theta, 4), "delta": round(delta, 4),
        "req_pts_per_day": round(req_per_day, 2),
        "req_pts_total": round(req_total, 1),
        "req_pct_total": round(req_total / spot * 100, 2),
        "atr14": round(a, 2), "hurdle_atr": round(hurdle_atr, 2),
        "sigma_horizon": round(sigma_h, 2), "hurdle_sigma": round(hurdle_sigma, 2),
        # 3
        "bid": bid, "ask": ask, "spread_per_side_pct": round(per_side * 100, 2),
        "round_trip_pct_of_premium": round(round_trip * 100, 1),
        "theta_per_day_dollars": round(theta * multiplier, 2),
        **checks,
        "n_passed": sum(checks.values()),
        "deployable": not failed,
        "failed": ",".join(failed),
    }


def explain(r: dict) -> str:
    """The dict as the three sentences a human needs."""
    ok = lambda b: "PASS" if b else "FAIL"            # noqa: E731
    return "\n".join([
        f"{r['right']} {r['strike']:g} · {r['dte']:.1f} DTE · spot {r['spot']:.2f}"
        f"   -> {'DEPLOYABLE' if r['deployable'] else 'BLOCKED: ' + r['failed']}"
        f"  ({r['n_passed']}/3)",
        f"  [{ok(r['vol_edge'])}] vol edge      IV {r['iv']:.1f}% vs RV({r['rv_window']}d) "
        f"{r['rv']:.1f}%  = {r['rv_over_iv']:.2f}x ({r['rv_minus_iv']:+.1f} vol pts)"
        + ("" if r["rv_stable"] else
           f"   <-- UNSTABLE: RV 10/20/60d = {r['rv_10']:.0f}/{r['rv_20']:.0f}/"
           f"{r['rv_60']:.0f}%, verdict flips across windows"),
        f"  [{ok(r['theta_hurdle'])}] theta hurdle  needs {r['req_pts_per_day']:.2f} pts/day "
        f"= {r['req_pts_total']:.0f} pts ({r['req_pct_total']:.1f}%) by expiry"
        f"  -> {r['hurdle_atr']:.2f} ATR/day"
        f"   (={r['hurdle_sigma']:.2f} sigma, an identity — diagnostic only)",
        f"  [{ok(r['spread_tax'])}] spread tax    {r['bid']:.2f}/{r['ask']:.2f} = "
        f"{r['spread_per_side_pct']:.1f}% per side, "
        f"{r['round_trip_pct_of_premium']:.0f}% of premium round trip",
    ])


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("symbol")
    p.add_argument("--strike", type=float, required=True)
    p.add_argument("--expiry", required=True, help="YYYY-MM-DD")
    p.add_argument("--right", required=True, choices=["C", "P", "c", "p"])
    p.add_argument("--price", type=float, required=True, help="option mark")
    p.add_argument("--spot", type=float, required=True)
    p.add_argument("--iv", type=float, required=True, help="decimal, e.g. 0.578")
    p.add_argument("--delta", type=float, required=True)
    p.add_argument("--theta", type=float, required=True, help="per day, signed")
    p.add_argument("--bid", type=float, required=True)
    p.add_argument("--ask", type=float, required=True)
    p.add_argument("--now", help="valuation time (default: now)")
    p.add_argument("--daily-start", default="2025-01-01")
    a = p.parse_args()

    from backtest.data import load_bars                  # noqa: PLC0415
    daily = load_bars(a.symbol.upper(), a.daily_start, timeframe="1Day").frame
    daily = daily.xs(a.symbol.upper(), level="symbol").sort_index()
    # No peeking: drop anything at or after the valuation time, which also drops
    # today's in-progress bar when --now is during the session.
    if a.now:
        idx = daily.index
        idx = idx.tz_localize(None) if getattr(idx, "tz", None) is not None else idx
        daily = daily[idx.normalize() < pd.Timestamp(a.now).normalize()]

    r = evaluate(spot=a.spot, strike=a.strike, expiry=a.expiry, right=a.right,
                 option_price=a.price, iv=a.iv, delta=a.delta, theta=a.theta,
                 bid=a.bid, ask=a.ask, daily=daily, now=a.now)
    print(explain(r))
    return 0 if r["deployable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
