"""Does an ASK alert call the direction? Hit rates, not means.

For every ASK / dte < 14 / single-leg alert (entry one minute after the print),
the share of signals whose signed P&L is positive at each minute, and the share
that reach a target before a stop inside 30 minutes — the version of "called it
right" that does not count a 1bp wobble as a forecast.

Reads the 60-minute paths cached by ask_exits.py; nothing is reloaded.

    python research/sweep_events/ask_hit_rate.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "quantdata")]

import alert_bursts as AB                  # noqa: E402
import ask_exits as AX                     # noqa: E402

MINUTES = (1, 3, 5, 10, 15, 30, 60)
COST = 0.05                                # a 5bp round trip, in percent
RACE = (0.10, 0.25, 0.50)                  # target = stop, in percent
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


def share(ind: np.ndarray, weeks: np.ndarray) -> str:
    s = AB.cluster_stats(ind.astype(float), weeks)
    star = " *" if s["lo"] > 0.5 or s["hi"] < 0.5 else ""
    return f"{s['mean']:>6.1%}  [{s['lo']:.1%}, {s['hi']:.1%}]{star:<2}"


def hit_table(C, H, L, meta, label):
    say(f"\n  {label}  (n={len(C)}, {meta.week.nunique()} ticker-weeks)")
    say(f"  {'at minute':<12}{'P&L > 0':>26}{'P&L > 5bp cost':>28}")
    for m in MINUTES:
        ok = C[m].notna().values
        say(f"  {m:>6}m     {share((C[m].values[ok] > 0), meta.week.values[ok]):>26}"
            f"{share((C[m].values[ok] > COST), meta.week.values[ok]):>28}")
    # ever positive is nearly meaningless and is shown to say so
    ever = (H.iloc[:, 1:31].max(axis=1) > 0).values
    say(f"  {'ever > 0 by 30m':<12}{share(ever, meta.week.values):>26}   (noise crosses zero; not a forecast)")
    say(f"\n  {'reaches target before stop, within 30 min':<44}{'right':>8}{'wrong':>8}{'neither':>9}{'right | decided':>26}")
    hv, lv = H.values, L.values
    for x in RACE:
        right = np.zeros(len(C), bool); wrong = np.zeros(len(C), bool)
        for i in range(len(C)):
            for m in range(1, 31):
                if np.isnan(hv[i, m]):
                    break
                if lv[i, m] <= -x:
                    wrong[i] = True; break
                if hv[i, m] >= x:
                    right[i] = True; break
        dec = right | wrong
        say(f"  ±{x:.2f}%{'':<38}{right.mean():>8.1%}{wrong.mean():>8.1%}{(~dec).mean():>9.1%}"
            f"{share(right[dec], meta.week.values[dec]):>26}")


def main() -> int:
    (C, H, L, V), meta = AX.load_paths()
    say(f"ASK · dte < 14 · single leg · {len(C)} signals · entry 1 min after the print · signed by direction")
    say("  'right' = the stock moved the way the bought contract pointed (call up, put down).")
    say("  Intervals are ticker-week cluster bootstraps; * marks a share whose interval excludes 50%.")
    hit_table(C, H, L, meta, "all signals")
    for lab, m in (("dte < 5", meta.dte < 5), ("dte 5-13", meta.dte >= 5)):
        hit_table(C[m.values], H[m.values], L[m.values], meta[m.values].reset_index(drop=True), lab)
    say("\n=== by what was bought, P&L > 0 at 30 min ===")
    for lab, m in (("bought calls (long)", meta.direction == "BULL"), ("bought puts (short)", meta.direction == "BEAR")):
        ok = (C[30].notna() & m).values
        say(f"  {lab:<24}n={ok.sum():>4}  {share((C[30].values[ok] > 0), meta.week.values[ok])}")
    say("\n=== by name, P&L > 0 at 10 and 30 min (names with 15+ signals) ===")
    d = pd.DataFrame({"ticker": meta.ticker, "w10": C[10] > 0, "w30": C[30] > 0, "ok30": C[30].notna()})
    g = d.groupby("ticker").agg(n=("w10", "size"), win10=("w10", "mean"), win30=("w30", "mean"))
    g = g[g.n >= 15].sort_values("n", ascending=False)
    say("  " + g.to_string(float_format=lambda x: f"{x:.1%}").replace("\n", "\n  "))
    (AX.OUT / "ask_hit_rate.txt").write_text("\n".join(_report))
    say(f"\nreport -> {AX.OUT / 'ask_hit_rate.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
