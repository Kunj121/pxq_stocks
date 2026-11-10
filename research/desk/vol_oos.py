"""Out-of-sample accrual for the sideways 4/4 vol gap. Spec frozen in VOL_PREREG.md.

    python research/desk/vol_oos.py              # fetch, log new prints, score matured ones, report
    python research/desk/vol_oos.py --report     # report only, touch nothing
    python research/desk/vol_oos.py --since 2026-11-05 --no-fetch

Run daily after the close. Every parameter here is fixed by `VOL_PREREG.md` and must not be
changed while the test is open; the pass condition lives there, not in this file.

THE LEDGER IS APPEND-ONLY. A print is written once, with the regime and technical state it had
at the time, and its outcome is filled in exactly once — when its fifth forward session settles.
Nothing is ever rescored. `scored_on` records when the outcome was written, so a row that changed
after the fact is visible. If you need to change the spec, close the test and start a new file.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(ROOT / "research" / "quantdata"), str(ROOT / "research" / "sweep_events")]

import build as B                                          # noqa: E402
import directional as D                                    # noqa: E402
import sweep_alerts as A                                   # noqa: E402
from backtest.data import load_bars                        # noqa: E402
from research.tharp_regime.tharp import classify as tharp_classify   # noqa: E402

LEDGER = ROOT / "out" / "desk" / "vol_oos.parquet"
FLOW = ROOT / "data" / "badge_flow"
#: VOL_PREREG.md: accrual begins here. 2026-10-31..11-04 are a deliberate buffer.
START = "2026-11-05"
STOP_N, STOP_DATE = 775, "2028-11-05"
FUTILITY_N = 400
RV_WIN, YEAR = 5, 252.0
COLS = ["id", "session", "ticker", "direction", "four", "passed", "n_checks", "entry_iv",
        "premium", "dte", "spy_dir3", "spy_type", "spy_sqn", "logged_on",
        "rv5", "rv_vs_iv5", "scored_on"]


def say(m=""): print(m, flush=True)


def spy_labels(asof: str) -> pd.DataFrame:
    b = load_bars(["SPY"], B.THARP_START, asof, timeframe="1Day").frame.xs("SPY", level="symbol")
    b.index = pd.DatetimeIndex(b.index).tz_convert(B.TZ).normalize().tz_localize(None)
    return tharp_classify(b.sort_index()[["high", "low", "close"]])


def label_before(lab: pd.DataFrame, sess: pd.Timestamp) -> dict | None:
    prior = lab[lab.index < sess]
    if prior.empty:
        return None
    r = prior.iloc[-1]
    if not np.isfinite(r["market_sqn"]):
        return None
    return {"dir3": str(r["direction_3"]), "type": str(r["market_type_6"]), "sqn": float(r["market_sqn"])}


def collect(settled: str, since: str) -> pd.DataFrame:
    """Qualifying prints in sideways sessions from `since` to `settled`, with PIT state."""
    files = sorted(p for p in FLOW.glob("*.parquet") if since <= p.stem <= settled)
    if not files:
        return pd.DataFrame(columns=COLS)
    f = pd.concat([pd.read_parquet(p) for p in files], ignore_index=True)
    s = A.screen(f, **B.SCREEN)
    s = s[(~s["isIndex"]) & (~s["isETF"])].assign(direction=lambda x: D.direction(x))
    s = s[s["tradeSideCode"].isin(B.BUY_SIDES)]
    if s.empty:
        return pd.DataFrame(columns=COLS)

    lab = spy_labels(settled)
    keep, rows = {}, []
    for sess in sorted(s["session"].unique()):
        sl = label_before(lab, pd.Timestamp(sess))
        keep[sess] = sl if (sl and sl["dir3"] == "sideways") else None
    s = s[s["session"].map(lambda x: keep.get(x) is not None)]
    if s.empty:
        return pd.DataFrame(columns=COLS)

    today = pd.Timestamp.now(tz=B.TZ).strftime("%Y-%m-%d %H:%M")
    for sym, g in s.groupby("ticker"):
        try:
            # THARP_START, not DAILY_START: load_bars returns a SHORTER history for a
            # recently-listed name when asked from the later date (SPCX 98 bars vs 309),
            # and the discovery run used THARP_START. Same start = same population.
            bars = load_bars([sym], B.THARP_START, settled, timeframe="1Day").frame.xs(sym, level="symbol")
        except Exception:
            continue
        bars.index = pd.DatetimeIndex(bars.index).tz_convert(B.TZ).normalize().tz_localize(None)
        if len(bars) < 260:
            continue
        d = B.enrich(bars.sort_index())
        for _, p in g.iterrows():
            sess = pd.Timestamp(p["session"])
            prior = d[d.index < sess]
            if len(prior) < 220:
                continue
            tc = B.tech_checks(B.technicals_block(prior), p["direction"])
            iv = B._f(p["impliedVolatility"])
            iv = (iv / 100.0) if iv else None
            if iv is None or not (0.05 <= iv <= 5.0):
                continue
            sl = keep[p["session"]]
            rows.append({"id": p["id"], "session": p["session"], "ticker": sym,
                         "direction": p["direction"],
                         "four": bool(tc["n"] == 4 and tc["passed"] == 4),
                         "passed": tc["passed"], "n_checks": tc["n"], "entry_iv": iv,
                         "premium": B._f(p["premium"]), "dte": B._f(p["dte"]),
                         "spy_dir3": sl["dir3"], "spy_type": sl["type"], "spy_sqn": sl["sqn"],
                         "logged_on": today, "rv5": np.nan, "rv_vs_iv5": np.nan, "scored_on": None})
    return pd.DataFrame(rows, columns=COLS)


def score(led: pd.DataFrame, settled: str) -> tuple[pd.DataFrame, int]:
    """Fill the outcome for rows whose fifth forward session has settled. Never rescores."""
    due = led[led["rv_vs_iv5"].isna()]
    if due.empty:
        return led, 0
    now = pd.Timestamp.now(tz=B.TZ).strftime("%Y-%m-%d %H:%M")
    n = 0
    for sym, g in due.groupby("ticker"):
        try:
            b = load_bars([sym], B.THARP_START, settled, timeframe="1Day").frame.xs(sym, level="symbol")
        except Exception:
            continue
        b.index = pd.DatetimeIndex(b.index).tz_convert(B.TZ).normalize().tz_localize(None)
        lr = np.log(b.sort_index()["close"]).diff()
        fwd = lr.shift(-1).rolling(RV_WIN).std(ddof=1).shift(-(RV_WIN - 1))
        for i, r in g.iterrows():
            ts = pd.Timestamp(r["session"])
            if ts not in fwd.index:
                continue
            rv = fwd.loc[ts]
            if not np.isfinite(rv) or rv <= 0:
                continue                                   # window not complete yet
            led.loc[i, "rv5"] = float(rv)
            led.loc[i, "rv_vs_iv5"] = float(np.log(rv / (r["entry_iv"] / np.sqrt(YEAR))))
            led.loc[i, "scored_on"] = now
            n += 1
    return led, n


def gapstat(f: pd.DataFrame, boot: int = 4000, seed: int = 7) -> dict | None:
    a = f["four"].to_numpy(bool)
    if a.sum() < 5 or (~a).sum() < 5:
        return None
    y = f["rv_vs_iv5"].to_numpy(float)
    wk = (f["ticker"] + "-" + pd.to_datetime(f["session"]).dt.strftime("%G%V")).to_numpy()
    u, inv = np.unique(wk, return_inverse=True)
    sa = np.bincount(inv, weights=y * a, minlength=len(u)); ca = np.bincount(inv, weights=a * 1.0, minlength=len(u))
    sb = np.bincount(inv, weights=y * ~a, minlength=len(u)); cb = np.bincount(inv, weights=(~a) * 1.0, minlength=len(u))
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(u), size=(boot, len(u)))
    with np.errstate(invalid="ignore", divide="ignore"):
        d = sa[pick].sum(1) / ca[pick].sum(1) - sb[pick].sum(1) / cb[pick].sum(1)
    gap = float(y[a].mean() - y[~a].mean())
    return {"gap": gap, "lo": float(np.nanpercentile(d, 2.5)), "hi": float(np.nanpercentile(d, 97.5)),
            "lo1": float(np.nanpercentile(d, 5.0)), "t": float(gap / np.nanstd(d)),
            "na": int(a.sum()), "nb": int((~a).sum()), "clusters": int(len(u)),
            "ma": float(y[a].mean()), "mb": float(y[~a].mean())}


def report(led: pd.DataFrame) -> None:
    scored = led[led["rv_vs_iv5"].notna()]
    pend = len(led) - len(scored)
    say("=" * 96)
    say("SIDEWAYS 4/4 VOL GAP — OUT OF SAMPLE.  Spec: research/desk/VOL_PREREG.md (frozen 2026-11-04)")
    say("=" * 96)
    if led.empty:
        say(f"\nNo qualifying prints yet. Accrual opens {START}; a session counts only when SPY's "
            f"Tharp band is sideways at the prior close.")
        return
    say(f"\naccrual {led.session.min()} .. {led.session.max()}  ·  "
        f"{led.session.nunique()} sideways sessions  ·  {len(led)} logged  ·  "
        f"{len(scored)} scored, {pend} awaiting their 5th forward session")
    say(f"progress to the stopping rule: {len(scored)}/{STOP_N} prints "
        f"({len(scored)/STOP_N:.0%})  or  {STOP_DATE}")
    if scored.empty:
        say("\nNothing scored yet — no statistic is computed until a print has a complete window.")
        return
    g = gapstat(scored)
    if g is None:
        say(f"\n{len(scored)} scored but one arm is under 5 prints — no statistic yet "
            f"({int(scored.four.sum())} at 4/4, {int((~scored.four).sum())} not).")
    else:
        say(f"\n  4/4 technicals    n {g['na']:>4}   mean {g['ma']:+.3f}")
        say(f"  not 4/4           n {g['nb']:>4}   mean {g['mb']:+.3f}")
        say(f"\n  GAP (predicted positive)  {g['gap']:+.3f}   "
            f"95% CI [{g['lo']:+.3f}, {g['hi']:+.3f}]   one-sided 95% bound {g['lo1']:+.3f}   "
            f"t {g['t']:+.2f}   {g['clusters']} ticker-weeks")
        say(f"  discovery was             +0.127   95% CI [+0.026, +0.226]   t +2.44   429 ticker-weeks")
        if len(scored) >= FUTILITY_N and g["gap"] < 0:
            say("\n  *** FUTILITY BOUNDARY HIT — point estimate negative at >= 400 scored prints.")
            say("      Per VOL_PREREG.md the claim is abandoned. Close the file as a fail.")
        elif len(scored) >= STOP_N:
            say("\n  *** STOPPING N REACHED — evaluate the four pass conditions in VOL_PREREG.md.")
        else:
            say("\n  Interim. No interim result may stop this test for success "
                "(VOL_PREREG.md, Interim looks).")
    say("\n  pre-specified diagnostics (VOL_PREREG.md amendment — NOT pass conditions):")
    for lab, sub in (("trimmed |rv_vs_iv5| <= 1.5", scored[scored["rv_vs_iv5"].abs() <= 1.5]),
                     ("one print per ticker-week",
                      scored.assign(_w=scored["ticker"] + "-" + pd.to_datetime(scored["session"]).dt.strftime("%G%V"))
                            .sort_values("session").groupby("_w").head(1))):
        d = gapstat(sub)
        say(f"    {lab:<28}" + (f"{d['gap']:+.3f} [{d['lo']:+.3f}, {d['hi']:+.3f}]  t {d['t']:+.2f}"
                                f"   n {d['na']} vs {d['nb']}" if d else "— too few"))
    say("\n  diagnostic — gradient by checks passed (recorded, NOT a pass condition):")
    for k in range(5):
        s = scored[scored["passed"] == k]
        if len(s) >= 5:
            say(f"    {k}/4   n {len(s):>4}   mean {s['rv_vs_iv5'].mean():+.3f}")
        elif len(s):
            say(f"    {k}/4   n {len(s):>4}   —")
    say(f"\n  top names so far: {dict(scored.ticker.value_counts().head(5))}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--report", action="store_true", help="report only; write nothing")
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--since", default=START)
    a = ap.parse_args()

    led = pd.read_parquet(LEDGER) if LEDGER.is_file() else pd.DataFrame(columns=COLS)
    if a.report:
        report(led)
        return 0

    settled = pd.Timestamp.now(tz=B.TZ).strftime("%Y-%m-%d")
    if not a.no_fetch:
        try:
            subprocess.run([sys.executable, str(ROOT / "research" / "sweep_events" / "fetch_badge_flow.py"),
                            a.since, settled], check=False, timeout=900)
        except Exception as ex:
            say(f"  fetch skipped: {str(ex)[:100]}")
    have = sorted(p.stem for p in FLOW.glob("*.parquet"))
    settled = max([h for h in have if h <= settled] or [settled])

    fresh = collect(settled, a.since)
    new = fresh[~fresh["id"].isin(set(led["id"]))] if len(led) else fresh
    if len(new):
        led = pd.concat([led, new], ignore_index=True)
        say(f"logged {len(new)} new qualifying prints")
    else:
        say("no new qualifying prints")

    led, n = score(led, settled)
    if n:
        say(f"scored {n} prints whose 5-session window completed")
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    led.to_parquet(LEDGER, index=False)
    say(f"ledger: {len(led)} rows -> {LEDGER}\n")
    report(led)
    return 0


if __name__ == "__main__":
    sys.exit(main())
