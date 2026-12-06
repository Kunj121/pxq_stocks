"""The desk — a sweep at the edge of a volume profile, checked technically and fundamentally, with a catalyst.

    python research/desk/build.py                        # last 3 sessions of prints -> out/desk/
    python research/desk/build.py --sessions 10 --asof 2026-10-23
    python research/desk/build.py --no-minutes           # skip the 1-minute pulls (no profiles, no edges)
    python research/desk/build.py --names MU AMD         # a subset, for a fast rebuild
    python research/desk/build.py --live                 # today's tape, live spots, the developing profile
    python research/desk/serve.py                        # the live loop on http://127.0.0.1:8086

The play, in the user's words: a sweep that prints near the edge of a volume profile is the
trade, provided the name is technically and fundamentally right and there is a catalyst. The
option's implied vol against its own history, its skew and VIX are the *risk gauge* on what
that option costs, not the trade. This builder scores every screened print on those five
things, ranks the plays, states a plan (entry zone, invalidation, target) off the profile's
levels, and reads each open lot as hold / trim / sell against the exit rules' backtest records.

The edge, the plan, the gate and the score are recomputed EVERY cycle against the live spot --
`edge` is where price sits in today's level set now, `edge_print` keeps the geometry at the
moment the sweep fired. So the plays list rotates intraday: a print that has walked away from
its level stops being a play without waiting for the close.

What the research says about it, honestly: sweep direction was null unconditionally and after
moving averages; a sweep *at a profile edge* was never tested. The score's weights are
judgement, not fitted to forward returns. Each panel carries the document that measured what it
shows, and the page says "untested" where that is the truth.

Inputs, by lane:

    badge flow       data/badge_flow/<session>.parquet         the population the Slack alerter screens
    screen           research/quantdata/sweep_alerts.screen    the deployed screen, the unit's own arguments
    daily bars       Alpaca, adjusted                           realised vol, ATR, the MA stack, the cross age
    minute bars      Alpaca, raw, regular session               session + developing + composite profiles, the edges
    option snapshot  Alpaca indicative feed                     IV, quote and greeks on the swept contract now
    term structure   Quant Data qd_get_term_structure           ATM and 25-delta IV per expiry -> skew, term
    iv rank          Quant Data qd_get_iv_rank                  252-session IV window at 30-day maturity
    news             Quant Data qd_get_news_articles            7-day headline count and titles
    vol model        data/sweep_events/vol_model.parquet        VIX against the SPY forecast; TimesFM beside it
    earnings         data/earnings_dates.parquet                next report, timing, verified; last beat/miss
    guidance         out/fundamental_ls/guidance_days_model     the last guidance line against consensus
    fundamentals     out/fundamental_ls/baseline_signals        cross-sectional rank on the signal families that cleared
                     out/fundamentals/<T>_<date>.json           the tear-sheet score, where a ticker has been pulled
    positions        data/option_exit/positions.json            open lots, marked live by exit_monitor

Nothing here prices an order: Alpaca is the historical lane, and a quote on this page is for
structure. Every number that reaches an order comes from a live Robinhood call made then.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "research" / "quantdata"), str(ROOT / "research" / "sweep_events"),
                str(ROOT / "research" / "option_exit")]

import directional as D                                    # noqa: E402
import sweep_alerts as A                                   # noqa: E402
from backtest.client import AlpacaClient                   # noqa: E402
from backtest.data import _last_settled_date, load_bars    # noqa: E402
from research.technicals.technicals import indicators      # noqa: E402
from research.tharp_regime.tharp import classify as tharp_classify   # noqa: E402
try:
    from research.regime_detection import hmm_core as H                  # noqa: E402
except Exception as _ex:                                                 # the lane degrades, the desk does not
    H = None
    _HMM_IMPORT_ERROR = str(_ex)[:120]
from research.volume_profile.profile import (              # noqa: E402
    _hist, _snap, dense, developing, load_minutes, nodes, session_levels, session_table, value_area,
)

DATA = ROOT / "data"
OUT = ROOT / "out" / "desk"
TEMPLATE = HERE / "page.html"
BADGE_DIR = DATA / "badge_flow"
VOL_MODEL = DATA / "sweep_events" / "vol_model.parquet"
TFM = DATA / "sweep_events" / "timesfm_forecasts.parquet"
VIX_CSV = ROOT / "research" / "regime_detection" / "raw" / "vix_history.csv"
EARNINGS = DATA / "earnings_dates.parquet"
GUIDANCE = ROOT / "out" / "fundamental_ls" / "guidance_days_model.parquet"
PANEL = ROOT / "out" / "fundamental_ls" / "baseline_signals.parquet"
FUNDAMENTALS = ROOT / "out" / "fundamentals"
POSITIONS = DATA / "option_exit" / "positions.json"
EXIT_LOG = DATA / "option_exit" / "exit_monitor_log.parquet"

#: The deployed alerter's own screen (`sweep-alerts.service` runs `--golden badge --dte-max 14
#: --iso-dte-max 60 --min-oi 2 --exclude SNDK --side ASK ABOVE_ASK` at the $1M default, buy-side only since
#: 2026-11-10). The table is the population that reaches Slack.
SCREEN = dict(premium_floor=1_000_000, dte_band=(0.0, 14.0), iso_dte_max=60.0, min_oi=2,
              exclude_tickers=("SNDK",))
#: Routing types the DESK drops on top of the alerter's screen (substring match on `tradeType`).
#: "COB" is the complex-order-book leg of a multi-leg order — MULTI_AUTO_COB, TIED_MULTI_AUTO_COB,
#: MULTI_AUCT_COB. The user called it "terrible flow" on 2026-11-10 and asked for it gone: it was
#: 49% of badge prints and 55% of badge premium over the prior 60 sessions. The alerter drops it too
#: since 2026-11-10 via the keep-only `--trade-type AUTO ISO AUCT M2S_AUTO AUCT_ISO`.
EXCLUDE_TRADE_TYPES = ("COB",)


def drop_trade_types(s: pd.DataFrame, patterns: tuple[str, ...] = EXCLUDE_TRADE_TYPES) -> pd.DataFrame:
    if s.empty or not patterns or "tradeType" not in s:
        return s
    bad = pd.Series(False, index=s.index)
    for pat in patterns:
        bad |= s["tradeType"].astype(str).str.contains(pat, regex=False)
    return s[~bad]
BUY_SIDES = ("ASK", "ABOVE_ASK")   # the standing entry rule: bought, never sold (sweep-rule-buy-side-only)
FRESH = 10                         # sessions. MA_GRID.md §4: the surviving cell is a cross within 10 sessions
HORIZON = 5                        # sessions. Every move on the page is stated over this, never annualised
YEAR = 252
TZ = "America/New_York"
DAILY_START = "2024-09-01"         # enough for SMA200 and a one-year percentile
THARP_START = "2018-05-18"         # the market-type lane needs far more: a 100-day ATR, then 500 ranked days
                                   # before its percentile is trustworthy (tharp_regime/tharp.py VOL_MIN_HISTORY)
#: Minute bars per name, and the signal window the tracker carries. Both are the memory knobs:
#: the settled-minutes cache dominates a build's footprint, so a small box sets DESK_PROFILE_SESSIONS
#: lower rather than running a forked copy of this file.
PROFILE_SESSIONS = int(os.environ.get("DESK_PROFILE_SESSIONS", 30))   # naked-POC scan runs over these
COMPOSITE_SESSIONS = 20            # the multi-session profile whose edges matter over an option's hold
TAPE_HISTORY = 120
COUNT_SESSIONS = 20
TRACK_SESSIONS = int(os.environ.get("DESK_TRACK_SESSIONS", 25))    # signals the five-day tracker carries (daily bars only, cheap)
TRACK_DAYS = 5                    # sessions of forward path per signal
AT_EDGE = 0.10                     # ATR14 units: "at" the level. Prints' median distance is 0.09; edges cover ~36% of a
NEAR_EDGE = 0.20                   # name's 20-session range at 0.10 and ~65% at 0.25, so 0.25 was close to unconditional
NAKED_KEEP = 4                     # the most recent naked POCs that count as edges; older ones only crowd the level set
INVALIDATION_ATR = 0.50            # the plan's stop sits this far through the edge (support / resistance / balance)
BREAK_FAIL_ATR = 0.25              # a breakout or breakdown has failed when price is back this far through the level
TERM_TOPN = 24                     # strikes per expiry from the term structure; the default (~15) misses the 25-delta wings
IV_RANK_LOOKBACK, IV_RANK_MATURITY = 252, 30
NEWS_DAYS = 7
TOP_PLAYS = 8
CLUSTER_MIN = 15                  # minutes: prints in one name and direction this close are one burst, not three signals

#: Play-score weights. Judgement, not fitted — the page says so beside the score.
#: 2026-11-02, at the user's instruction: a same-direction BURST is a component in its own right and
#: is weighted above everything but the edge. The other six keep their relative proportions (the old
#: 20/30/15/15/10/10) and were rescaled by 0.8 to leave room, so the total is still out of 100.
WEIGHTS = {"sweep": 16, "edge": 24, "burst": 20, "tech": 12, "fund": 12, "catalyst": 8, "cost": 8}
#: A burst's raw score. Prints are counted with their side: one bought print is worth a whole unit of
#: agreement, a sold one half — the direction label on a sold call is the aggressor-side rule, not
#: someone buying the move. The print itself is in the count, so `agree` of 1.0 is a lone bought print.
BURST_FULL = 4.0                   # units of agreement that earn the whole component
BURST_SOLD = 0.5                   # what a sold print in the burst is worth; raise to 1.0 to count sides alike
BURST_PREMIUM = 5_000_000          # the burst's combined premium that adds the last quarter

#: What each panel is worth, from the document that measured it (or "untested", where that is the truth).
EVIDENCE = {
    "plays": ("The weights changed on 2026-11-02 (a burst component was added at 20 and the other six rescaled), "
              "so the figures below describe the SIX-component score that was tested, not exactly the one above. "
              "TESTED, AND IT DOES NOT PREDICT. Replayed point-in-time over 628 buy-side prints and 105 "
              "names, 2026-07 to 2026-10 (SCORE_BACKTEST.md): the score's rank correlation with the "
              "5-session move is −0.03, it flips sign across halves, and the top quartile underperformed "
              "the bottom one in BOTH halves. Prints at an edge returned +1.17% against +1.47% for prints "
              "with no edge in reach. The 90+ cell is 7 prints in 4 names and is not measurable. That test "
              "was in-sample — the weights were set looking at this period — which makes the null decisive. "
              "Read this panel as a CHECKLIST that puts the print, the levels, the catalyst and the cost of "
              "the option in one place; the number orders the list, it does not forecast."),
    "edge": ("Recomputed every cycle against the live spot, not at the print: the level set is the last "
             "settled session's (prior VA, naked POCs, 20-session composite -- today's developing VA is never an "
             "edge), ATR14 is the settled one, and the spot is live, so the distance, the setup and the score "
             "move with the tape. The geometry at the moment the sweep fired is kept beside it. "
             "Level engine, and the edge condition was tested in 2026-10 and did not separate outcomes "
             "(+1.17% at an edge vs +1.47% with none, SCORE_BACKTEST.md §3). A POC is a level only when its bin holds ~7%+ "
             "of session volume (volume_profile/README.md §1). Composite windows trace the path over a trend "
             "and their POC rarely clears 7% — their VA edges are shown, their POC is a magnet, not an edge. "
             "Read 'at an edge' against the coverage figure: with a dozen levels in a few ATRs of range, a loose "
             "tolerance makes every print 'at' something (0.25 ATR covered ~65% of the range on 2026-10-23)."),
    "sweep": ("Buy-side only: a print lifted at or above the ask, so direction reads off the right "
              "(sweep-rule-buy-side-only). ISO is the routing fact; the vendor badge marks auto fills and "
              "multi-leg legs too (quantdata/README.md). Sold prints are shown but never a play."),
    "tech": ("Trend, cross state, RSI band and Bollinger %B, from research/technicals. The MA-cross cell that "
             "survived the grid is a NEGATIVE result for a print aligned with a fresh EMA26/SMA100 cross "
             "(−76% vs +27.7%, p 0.004, 30 trades, MA_GRID.md §4) — it is shown as a warning, not a point."),
    "fund": ("Cross-sectional rank on the three signal families that cleared in fundamental_ls/BASELINE.md "
             "(profitability, earnings-value, payout; IC 0.02–0.03): a weak monthly tilt, not a verdict. "
             "Guidance vs consensus is the strongest fundamental signal found (IC +0.02, t 3.7, hit 69%, "
             "GUIDANCE.md). The tear-sheet score, where pulled, is a weighted opinion (fundamentals/README)."),
    "catalyst": ("A report inside the option's life is the catalyst a long option wants and the jump its IV "
                 "already prices — both are true. The sweep strategy excluded these prints, so they were never "
                 "scored (ROADMAP.md §2.7). Dates come from the Robinhood calendar; an unconfirmed date is the "
                 "vendor's placeholder and moves as the quarter approaches (META sat at 28 Oct for a month, then "
                 "reported on the 21st) — it counts 0.7, a confirmed one 1.0. News density is a count, not a "
                 "direction (vendor sentiment is unpopulated, fundamentals/sources.py)."),
    "vol": ("Over a five-session hold on 2,861 of these signals the option was priced about right: median "
            "realised-over-implied move 0.639 against a fair-option benchmark of 0.674, with the clustered "
            "interval reaching 0.692 (WINNERS.md §3) — roughly 5% rich, smaller than the round-trip spread, "
            "and flat across IV terciles, so there is no cheap-IV subset to pick. "
            "IV rank is today's IV against its own 252-session range at 30-day maturity; skew is the 25-delta "
            "put IV minus the 25-delta call IV on the nearest liquid expiry. On these prints the buyer of "
            "volatility overpaid: realised ran at 93% of the implied paid, in all 12 cycles (SIGNAL_EXITS.md §1); "
            "a high IV rank and a steep skew on the side you are buying raise that cost. VIX against the model "
            "is the index version of the same gauge (VOL_MODEL.md §4)."),
    "hmm": ("The vol model on the name is a two-state hidden Markov model on its own daily log returns with the "
            "state means pinned at zero, so it can only tell a calm variance from a stressed one, never a "
            "direction (HMM.md). It is refit after each close on the whole history and filtered to the last "
            "close; the forecast is the mixture variance over the next five sessions, annualised, which is the "
            "realised leg the IV tile divides by. It earned the slot on single names only: on NVDA and AMD it "
            "beats RiskMetrics EWMA and 22-day realised as a one-day forecast out of sample (Diebold-Mariano "
            "t -1.9 / -2.2 against EWMA, -3.8 / -3.7 against realised, 2019-2026), because a name's vol "
            "arrives as a spike that snaps back faster than EWMA decays. On SPY, QQQ, XLK, XLE and XLU it "
            "LOSES to EWMA, so it is not used on the index. Stress minus calm next-day return is null on "
            "every ticker tried, and the filtered state flips 20-30 times a year, so read the probability, "
            "not the label."),
    "regime": ("Van Tharp's market type, reconstructed from his stated spec (Market SQN = 10 x the 100-day daily "
               "Sharpe for direction; ATR% in its own 756-day percentile for volatility) — he published no paper, so "
               "the bear-band edges and the lookback are assumptions (THARP.md). It is a DESCRIPTOR here and nothing "
               "else. On SPY 2018-2026 the direction band predicts the next 20 days BACKWARDS (bull +0.62%, bear "
               "+4.22%; strong bull -1.80% vs rest, t -2.12, circular-shift placebo p 0.069) — a trailing Sharpe is "
               "high after a run, so this is the same extension-conditional reversion as FADE.md from another "
               "direction. The volatility band does forecast volatility monotonically but is dominated by plain "
               "trailing realised vol (R² 0.046 vs 0.218). On THIS feed (REGIME_CUT.md): sweep direction is null in "
               "every band (bull -0.024σ, sideways -0.006σ, bear +0.195σ, all spanning zero), and the feed holds 8 "
               "bear sessions out of 460, so it cannot be gated on bear at all. The ONE thing that moved: the vol "
               "risk premium is about twice as rich in the sideways band — log(RV5 / entry IV) -0.127 sideways vs "
               "-0.052 bull, clustered t -3.6, same sign in both halves. So read the band as context for what an "
               "option costs, never as a reason to take or skip the trade. It feeds nothing in the score."),
    "cluster": ("SCORED since 2026-11-02 at the user's instruction, and weighted above every component but the "
                "edge (20 of 100). Be clear about what that is: the burst test in ALERT_BURSTS.md found consecutive "
                "alerts add NOTHING to the forward move and that a burst marks a move the stock has already made. "
                "This term is a judgement call against that result, not a replication of it, and the weighted total "
                "is no longer the one SCORE_BACKTEST.md tested. Prints are counted by side — bought 1, sold 0.5 — "
                "because a direction label on a sold call is the aggressor-side rule, not someone buying the move. "
                "The forward record at the foot of the name panel is where this will show up if it is wrong. "
                "Prints that land together in one name and direction, inside "
                f"{CLUSTER_MIN} minutes. Shown because it is what the tape did, and scored at zero because it was "
                "tested: consecutive alerts add nothing to the forward move, and a burst marks a move the stock has "
                "already made rather than one it is about to make (ALERT_BURSTS.md). Read the composition, not the "
                "count — sold prints are in it too, and a direction label on a sold call is the aggressor-side rule, "
                "not someone buying downside."),
    "lots": ("No exit rule beat holding to expiry on real marks across 436 buy-side trades (REAL_MARKS.md); "
             "every rule below carries its own record against holding. The read is a checklist with the "
             "evidence attached — the decision is yours."),
    "since": ("The move in the underlying since the print, measured from the vendor's spot on the print "
              "itself. High and low are the water marks over that window on raw minute bars, extended to "
              "the live spot. This is the stock, not the option: an option's P&L over the same window also "
              "carries theta and the IV change, which the quote on the name panel shows."),
    "tracker": ("The forward record, kept plain: every buy-side signal of the last 25 sessions and the "
                "stock's settled closes for five sessions after it, measured from the spot on the print. The "
                "score was tested in sample and did not rank outcomes (SCORE_BACKTEST.md), so this is the "
                "only honest way left to judge the desk — a record that accumulates out of sample, one "
                "session at a time. Read the completed rows; an incomplete one is a position, not a result. "
                "It tracks the STOCK: a long option over the same five sessions also pays theta and rides the "
                "IV change, so the option is strictly worse than what this table shows."),
    "sizing": ("Round-trip bid-ask on one lot is 5–10% of premium, larger than any edge measured. A $10k account "
               "at a 10% per-trade cap had a 91% chance of halving (ACCOUNT_SIZING.md); derive the cap from "
               "equity at each open."),
}


CACHE = OUT / "cache"
#: In-memory caches for the live loop: work that cannot change until the next session settles.
_SETTLED: dict = {}      # (sym, width, settled) -> the complete-session profile work
_EDGES: dict = {}        # (print id, width, settled) -> the edge at the print, fixed once computed
_DAILY: dict = {}        # (tickers, settled) -> the daily panel with its technicals
_THARP: dict = {}        # (tickers, settled) -> Van Tharp market-type labels over the long history
_LONG: dict = {}         # (tickers, settled) -> the long daily closes the Tharp lane loaded, reused by the HMM
_HMM: dict = {}          # (sym, settled) -> the HMM block, fitted once per settled session
HMM_RESTARTS = 4                   # random starts on a name's first fit; later sessions warm-start from the last fit
HMM_MAX_ITER = 300
HMM_MIN_SESSIONS = 500             # a two-state fit on less history than this is not worth showing
HMM_GAP_DAYS = 30                  # a hole in the sessions longer than this is a halt; the fit starts after it
_COUNTS: dict = {}       # (last cached session, n) -> screened prints per session
_MINUTES: dict = {}      # (sym, settled) -> the settled minute frame, loaded once per session through the cache layer
SLOW_TTL_MIN = 30                  # minutes before the vol gauge and the news are re-pulled for a name
RTH = ("09:30", "16:00")


def now_et() -> pd.Timestamp:
    return pd.Timestamp.now(tz=TZ)


def today_session(now: pd.Timestamp | None = None) -> str | None:
    """Today's date if it is a weekday on or after the open; None otherwise. Holidays return empty frames upstream."""
    now = now or now_et()
    if now.weekday() >= 5 or now.strftime("%H:%M") < RTH[0]:
        return None
    return now.strftime("%Y-%m-%d")


def cached(sym: str, key: str, ttl_min: float, fn):
    """A per-name JSON cache for the slow lanes; `fn` runs when the entry is missing or older than `ttl_min`."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{sym}.json"
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text())
        except Exception:
            data = {}
    ent = data.get(key)
    now = now_et()
    if ent and (now - pd.Timestamp(ent["fetched_at"])).total_seconds() < ttl_min * 60:
        return ent["value"], ent["fetched_at"]
    value = fn()
    data[key] = {"fetched_at": now.isoformat(timespec="seconds"), "value": value}
    path.write_text(json.dumps(_clean(data)))
    return value, data[key]["fetched_at"]


# ------------------------------------------------------------------ small helpers
def vol_pts(logvar) -> float | None:
    if logvar is None or not np.isfinite(logvar):
        return None
    return float(np.sqrt(np.exp(float(logvar)) * YEAR) * 100)


def move(spot, vol, sessions: int = HORIZON) -> float | None:
    if spot is None or vol is None or not (np.isfinite(spot) and np.isfinite(vol)):
        return None
    return float(spot * vol * np.sqrt(sessions / YEAR))


def bdays(a: str, b: str) -> int:
    return int(np.busday_count(np.datetime64(a), np.datetime64(b)))


def occ_symbol(ticker: str, expiry: str, right: str, strike: float) -> str:
    root = ticker.replace(".", "").replace("/", "")
    return f"{root}{pd.Timestamp(expiry):%y%m%d}{'C' if right == 'CALL' else 'P'}{int(round(strike * 1000)):08d}"


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 15)
    return d.replace(day=15 + (4 - d.weekday()) % 7)


def default_expiry(asof: str, min_days: int = 7) -> str:
    """The standing choice: the third-Friday monthly with real time left (option-expiration-default)."""
    a = pd.Timestamp(asof).date()
    y, m = a.year, a.month
    for _ in range(3):
        tf = third_friday(y, m)
        if (tf - a).days >= min_days:
            return tf.isoformat()
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return tf.isoformat()


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (pd.Timestamp, datetime, date)):
        return o.isoformat()
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return float(o) if math.isfinite(float(o)) else None
    return o


def _naive_dates(idx: pd.Index) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(idx)
    if idx.tz is not None:
        idx = idx.tz_convert(TZ)
    return idx.normalize().tz_localize(None)


# ------------------------------------------------------------------ prints
def badge_files(asof: str) -> list[Path]:
    return [f for f in sorted(BADGE_DIR.glob("*.parquet")) if f.stem <= asof]


def fill_badge_cache(settled: str) -> list[str]:
    """Cache any settled session the badge directory is missing, up to `settled`.

    The desk reads cached sessions for everything but today, so a session that nobody fetched
    after its close becomes a permanent hole in the window — 2026-10-28 went missing exactly that
    way, because the nightly fetch is manual and the republish job only publishes. The loop knows
    the settled date on every cycle, so it is the right place to notice. Empty frames are written
    for holidays, same as `fetch_badge_flow`, so a non-trading day is asked for once and never
    again.
    """
    have = {f.stem for f in BADGE_DIR.glob("*.parquet")}
    if not have:
        return []
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(max(have), settled)]
    missing = [d for d in days if d not in have and d <= settled]
    if not missing:
        return []
    import fetch_badge_flow as FB
    from client import QuantData
    qd = QuantData()
    filled = []
    for day in missing:
        try:
            frame = FB.fetch_session(qd, day)
        except Exception as ex:
            print(f"  badge fill {day}: FAILED {str(ex)[:80]}", file=sys.stderr)
            continue
        BADGE_DIR.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(BADGE_DIR / f"{day}.parquet", index=False)
        filled.append(day)
        print(f"  badge fill {day}: {len(frame)} prints", file=sys.stderr)
    return filled


def screened(files: list[Path], extra: pd.DataFrame | None = None) -> pd.DataFrame:
    frames = [f for f in (pd.read_parquet(f) for f in files) if len(f)]
    if extra is not None and len(extra):
        frames.append(extra)
    if not frames:
        return pd.DataFrame()
    s = drop_trade_types(A.screen(pd.concat(frames, ignore_index=True), **SCREEN))
    if s.empty:
        return s
    return s.assign(direction=D.direction(s)).sort_values("ts").reset_index(drop=True)


def live_prints(session: str) -> pd.DataFrame:
    """Today's badge population straight from the tape — the same pull fetch_badge_flow caches after the close."""
    import fetch_badge_flow as FB
    from client import QuantData
    frame = FB.fetch_session(QuantData(), session)
    return frame


def today_minutes(tickers: list[str], session: str) -> dict[str, pd.DataFrame]:
    """Today's regular-session minute bars for every name in ONE request, bypassing the on-disk cache.

    The cache layer gunzips, slices and re-gzips each name's whole minute history on every call
    (META's runs back to 2016) — 14 s of a 15 s warm build. The settled sessions are loaded once
    per session through it; today's tail comes from here. SIP: consolidated volume, and the client
    caps the end at the plan's 15-minute embargo.
    """
    if not tickers:
        return {}
    start = pd.Timestamp(f"{session} {RTH[0]}", tz=TZ)
    end = min(now_et(), pd.Timestamp(f"{session} {RTH[1]}", tz=TZ))
    if end <= start:
        return {}
    fmt = lambda t: t.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    with AlpacaClient() as client:
        raw = client.stock_bars(sorted(set(tickers)), "1Min", fmt(start), fmt(end), adjustment="raw", feed="sip")
    out = {}
    for sym, bars in raw.items():
        if not bars:
            continue
        d = pd.DataFrame(bars).rename(columns={"t": "timestamp", "o": "open", "h": "high", "l": "low", "c": "close",
                                               "v": "volume", "n": "trade_count", "vw": "vwap"})
        d["timestamp"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert(TZ)
        d = d.set_index("timestamp").sort_index().between_time(RTH[0], "15:59")
        d = d[d["volume"] > 0]
        if d.empty:
            continue
        d["session"] = d.index.normalize()
        out[sym] = d[["open", "high", "low", "close", "volume", "trade_count", "vwap", "session"]]
    return out


def spots_live(tickers: list[str]) -> dict[str, float]:
    """Latest trade per name from Alpaca's IEX feed — for structure, never for an order."""
    if not tickers:
        return {}
    with AlpacaClient() as client:
        r = client._request(client.settings.data_base_url + "/v2/stocks/trades/latest",
                            {"symbols": ",".join(sorted(set(tickers))), "feed": "iex"})
    return {k: float(v["p"]) for k, v in (r.get("trades") or {}).items()}


def screened_counts(files: list[Path]) -> list[dict]:
    key = (files[-1].stem if files else "", len(files))
    if key in _COUNTS:
        return list(_COUNTS[key])
    out = []
    for f in files:
        flow = pd.read_parquet(f)
        out.append({"session": f.stem, "n": 0 if flow.empty else int(len(drop_trade_types(A.screen(flow, **SCREEN))))})
    _COUNTS[key] = out
    return list(out)


# ------------------------------------------------------------------ the tape (the index risk gauge)
def vix_asof() -> str | None:
    try:
        raw = pd.read_csv(VIX_CSV)
        col = next(c for c in raw.columns if c.strip().upper() == "DATE")
        return pd.to_datetime(raw[col]).max().strftime("%Y-%m-%d")
    except Exception:
        return None


def tape(asof: str, spy: pd.DataFrame | None, counts: list[dict]) -> dict:
    v = pd.read_parquet(VOL_MODEL)
    v.index = _naive_dates(v.index)
    v = v[v.index <= asof]
    have = v.dropna(subset=["vix", "f_base_y5cc"])
    last = have.iloc[-1]
    mdate = last.name.strftime("%Y-%m-%d")
    try:
        tfm = pd.read_parquet(TFM)
        tfm.index = _naive_dates(tfm.index)
        tfm = tfm[tfm.index <= asof]
    except Exception:
        tfm = pd.DataFrame()
    model_cc, model_pk, vix = vol_pts(last["f_base_y5cc"]), vol_pts(last["f_base_y5"]), float(last["vix"])
    rv5_pk = vol_pts(np.log(last["rv5"])) if last["rv5"] > 0 else None
    band = None
    if len(tfm) and tfm.index[-1] >= have.index[-1]:
        t = tfm.iloc[-1]
        band = {"date": tfm.index[-1].strftime("%Y-%m-%d"), "lo": vol_pts(t["q10_m5"]), "mid": vol_pts(t["q50_m5"]), "hi": vol_pts(t["q90_m5"])}
    oos = have[have.index >= "2019-01-02"]
    gap_hist = oos["vix"] - oos["f_base_y5cc"].map(vol_pts)
    gap = vix - model_cc
    gap_pct = float((gap_hist < gap).mean()) if len(gap_hist) else None
    done = have.dropna(subset=["y5cc"]).tail(250)
    prem = done["vix"] - done["y5cc"].map(vol_pts)
    premium = {"n": int(len(done)), "share_below": float((prem > 0).mean()) if len(done) else None,
               "mean_pts": float(prem.mean()) if len(done) else None}
    spot, rv5_cc, rv20_cc, spy_date = None, None, None, None
    if spy is not None and len(spy):
        spot, spy_date = float(spy["close"].iloc[-1]), spy.index[-1].strftime("%Y-%m-%d")
        lr = np.log(spy["close"]).diff().dropna()
        rv5_cc, rv20_cc = float(lr.tail(5).std() * np.sqrt(YEAR) * 100), float(lr.tail(20).std() * np.sqrt(YEAR) * 100)
    elif np.isfinite(last["close"]):
        spot, spy_date = float(last["close"]), mdate
    hist = []
    for d_, r in have.tail(TAPE_HISTORY).iterrows():
        hist.append({"date": d_.strftime("%Y-%m-%d"), "vix": _f(r["vix"]), "model": vol_pts(r["f_base_y5cc"]),
                     "real": vol_pts(r["y5cc"]) if np.isfinite(r["y5cc"]) else None})
    # a one-word regime read: VIX against the forecast, in words the gauge can use
    heavy = "heavy" if gap_pct is not None and gap_pct >= 0.8 else "light" if gap_pct is not None and gap_pct <= 0.2 else "normal"
    return {"model_date": mdate, "vix_date": vix_asof(), "spy_date": spy_date, "spot": spot, "vix": vix,
            "model_cc": model_cc, "model_pk": model_pk, "gap": gap, "gap_pct": gap_pct, "heavy": heavy,
            "rv5_pk": rv5_pk, "rv5_cc": rv5_cc, "rv20_cc": rv20_cc, "tfm": band, "premium": premium,
            "move_vix": move(spot, vix / 100), "move_model": move(spot, model_cc / 100) if model_cc else None,
            "history": hist, "counts": counts}


# ------------------------------------------------------------------ names: daily bars and technicals
def enrich(d: pd.DataFrame) -> pd.DataFrame:
    """The technicals, the EMA26/SMA100 cross age and close-to-close realised vol, on daily bars."""
    d = indicators(d)
    c = d["close"]
    d["ema26"] = c.ewm(span=26, adjust=False).mean()
    sign = (d["ema26"] > d["sma100"]).astype(float)
    sign[d["sma100"].isna()] = np.nan
    grp = (sign != sign.shift()).cumsum()
    d["cross_age"] = sign.groupby(grp).cumcount().where(sign.notna())   # 0 on the flip session, as ma_grid.add_cross_age
    d["ema_above"] = sign
    lr = np.log(c).diff()
    for n in (10, 20, 60):
        d[f"rv{n}"] = lr.rolling(n).std() * np.sqrt(YEAR)
    return d


def daily_panel(tickers: list[str], asof: str) -> dict[str, pd.DataFrame]:
    key = (tuple(sorted(set(tickers))), asof)
    if key in _DAILY:
        return dict(_DAILY[key])
    f = load_bars(sorted(set(tickers)), DAILY_START, asof, timeframe="1Day").frame
    out = {}
    for sym, g in f.groupby(level="symbol"):
        d = g.droplevel("symbol").copy()
        d.index = _naive_dates(d.index)
        d = d.sort_index()
        d = d[d.index <= asof]
        if len(d) >= 30:
            out[sym] = enrich(d)
    _DAILY[key] = out
    return dict(out)


def tharp_panel(tickers: list[str], asof: str) -> dict[str, pd.DataFrame]:
    """Van Tharp market-type labels per name, on their own long daily history.

    Separate from `daily_panel` because the volatility band is a percentile of ATR% against 500
    prior days — the desk's two-year panel cannot produce one. Cached per settled session.
    """
    key = (tuple(sorted(set(tickers))), asof)
    if key in _THARP:
        return dict(_THARP[key])
    out: dict[str, pd.DataFrame] = {}
    try:
        f = load_bars(sorted(set(tickers)), THARP_START, asof, timeframe="1Day").frame
    except Exception as ex:
        print(f"  tharp panel unavailable: {str(ex)[:120]}", file=sys.stderr)
        _THARP[key] = out
        return {}
    closes: dict[str, pd.Series] = {}
    for sym, g in f.groupby(level="symbol"):
        d = g.droplevel("symbol").copy()
        d.index = _naive_dates(d.index)
        d = d.sort_index()
        d = d[d.index <= asof]
        closes[str(sym)] = d["close"].astype(float)
        try:
            lab = tharp_classify(d[["high", "low", "close"]])
        except Exception:
            continue
        if len(lab):
            out[sym] = lab
    _THARP[key] = out
    _LONG[key] = closes
    return dict(out)


def long_closes(tickers: list[str], asof: str) -> dict[str, pd.Series]:
    """The daily closes `tharp_panel` loaded for these names; call it after that panel."""
    return dict(_LONG.get((tuple(sorted(set(tickers))), asof), {}))


def hmm_block(sym: str, close: pd.Series | None, settled: str, horizon: int = HORIZON) -> dict | None:
    """The name's own two-state, zero-mean HMM on daily log returns, and its vol forecast over the hold.

    Fitted once per settled session on the name's whole daily history (Baum-Welch, HMM.md), warm-started
    from the previous fit kept in the cache file, then filtered to the last close.  `vol5` is the mixture
    variance over the next `horizon` sessions, annualised — the realised leg the page sets beside the
    implied.  Validated on single names only: on NVDA and AMD it beats EWMA and 22-day realised as a
    one-day forecast (DM t about -2 / -4); on SPY, QQQ and the sector ETFs it LOSES to EWMA.  Never a
    direction: the means are pinned at zero and stress minus calm is null on every ticker tried.
    """
    if H is None:
        return {"error": "hmm_core unavailable: " + globals().get("_HMM_IMPORT_ERROR", "")}
    key = (sym, settled)
    if key in _HMM:
        return _HMM[key]
    if close is None or len(close) < HMM_MIN_SESSIONS:
        return None
    close = close[close.index <= settled].dropna()
    close = close[close > 0]
    #: A halt or a relisting (NBIS is Yandex after two dark years) leaves a gap in the sessions and flat
    #: bars either side of it; the history before the gap is another security, and a run of zero returns
    #: collapses one state to zero variance. Fit from the last gap longer than HMM_GAP_DAYS only.
    gaps = close.index.to_series().diff() > pd.Timedelta(days=HMM_GAP_DAYS)
    if gaps.any():
        close = close[close.index >= gaps[gaps].index[-1]]
    r = np.log(close).diff().dropna()
    r = r[np.isfinite(r)]
    if len(r) < HMM_MIN_SESSIONS or (r == 0).mean() > 0.2:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{sym}.json"
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text())
        except Exception:
            data = {}
    ent = data.get("hmm") or {}
    warm = None
    if ent.get("params"):
        try:
            pp = ent["params"]
            warm = (np.array(pp["pi"]), np.array(pp["A"]), np.array(pp["var"]))
        except Exception:
            warm = None
    vals = r.to_numpy(float)
    if ent.get("fit_on") == settled and warm is not None:
        pi, A, var = warm                                  # today's fit is on disk already (a restarted loop)
    else:
        pi, A, var, _ = H.fit(vals, restarts=1 if warm is not None else HMM_RESTARTS, warm=warm,
                              rng=np.random.default_rng(H.SEED), max_iter=HMM_MAX_ITER)
        data["hmm"] = {"fit_on": settled, "params": {"pi": pi.tolist(), "A": A.tolist(), "var": var.tolist()}}
        path.write_text(json.dumps(_clean(data)))
    if not (np.all(np.isfinite(pi)) and np.all(np.isfinite(A)) and np.all(np.isfinite(var)) and var.min() > 0):
        data.pop("hmm", None)                              # never warm-start from a broken fit
        path.write_text(json.dumps(_clean(data)))
        _HMM[key] = None
        return None
    alpha, _, _ = H.forward(H.emission(vals, var), pi, A)
    p_hi = alpha[:, -1]
    var1, varh = H.horizon_variance(alpha[-1], A, var, horizon)
    label = p_hi > 0.5
    run = 1
    while run < len(label) and label[-1 - run] == label[-1]:
        run += 1
    hist = r.index[-COUNT_SESSIONS:]
    block = {
        "fit_on": settled, "n": int(len(r)), "first": r.index[0].strftime("%Y-%m-%d"),
        "p_stress": float(p_hi[-1]), "state": "stress" if label[-1] else "calm", "run": int(run),
        "vol_calm": float(np.sqrt(var[0] * YEAR)), "vol_stress": float(np.sqrt(var[-1] * YEAR)),
        "stay_calm": float(A[0, 0]), "stay_stress": float(A[-1, -1]),
        "vol1": float(np.sqrt(var1 * YEAR)), "vol5": float(np.sqrt(varh * YEAR)), "horizon": horizon,
        "history": [{"date": d.strftime("%Y-%m-%d"), "p": float(v)} for d, v in zip(hist, p_hi[-COUNT_SESSIONS:])],
    }
    _HMM[key] = block
    return block


def tharp_block(lab: pd.DataFrame | None, sessions: int = COUNT_SESSIONS) -> dict | None:
    """Today's market type, the two measurements under it, and the recent run, for the overlay.

    A DESCRIPTOR, never a signal: the direction band predicts the next 20 days backwards on SPY
    (THARP.md) and is null in every band on this feed (REGIME_CUT.md). It is here to say what kind
    of tape the print landed in.
    """
    if lab is None or not len(lab):
        return None
    last = lab.iloc[-1]
    vals = lab["market_type_6"].to_numpy()
    age = 1                                        # sessions the current label has held, including today
    while age < len(vals) and vals[-1 - age] == vals[-1]:
        age += 1
    return {
        "date": lab.index[-1].strftime("%Y-%m-%d"),
        "type": str(last["market_type"]), "type_6": str(last["market_type_6"]),
        "direction": str(last["direction"]), "direction_3": str(last["direction_3"]),
        "volatility": str(last["volatility"]), "volatility_2": str(last["volatility_2"]),
        "sqn": _f(last["market_sqn"]), "atr_pct": _f(last["atr_pct"]), "atr_rank": _f(last["atr_pct_rank"]),
        "run": age, "n": int(len(lab)),
        "share": {k: float(v) for k, v in lab["direction_3"].tail(252).value_counts(normalize=True).items()},
        "history": [{"date": i.strftime("%Y-%m-%d"), "d": str(r["direction_3"]), "v": str(r["volatility_2"]),
                     "sqn": _f(r["market_sqn"]), "type": str(r["market_type_6"])}
                    for i, r in lab.tail(sessions).iterrows()],
    }


def ma_state(d: pd.DataFrame, session: str, direction: str) -> dict:
    """The EMA26/SMA100 state a print on `session` could have seen: the prior close."""
    prior = d[d.index < session]
    if prior.empty or not np.isfinite(prior["cross_age"].iloc[-1]):
        return {"cross_age": None, "aligned": None, "fresh_aligned": False}
    r = prior.iloc[-1]
    above = bool(r["ema_above"] == 1.0)
    aligned = above if direction == "BULL" else (not above)
    age = int(r["cross_age"])
    return {"cross_age": age, "aligned": aligned, "fresh_aligned": bool(aligned and age <= FRESH)}


def technicals_block(d: pd.DataFrame) -> dict:
    last = d.iloc[-1]
    px = float(last["close"])
    bbw = d["bb_width"].dropna()
    pieces = [("px", px)] + [(k, _f(last[k])) for k in ("sma20", "sma50", "sma100", "sma200") if _f(last[k])]
    return {
        "close": px, "date": d.index[-1].strftime("%Y-%m-%d"),
        "sma20": _f(last["sma20"]), "sma50": _f(last["sma50"]), "sma100": _f(last["sma100"]), "sma200": _f(last["sma200"]),
        "ema26": _f(last["ema26"]), "stack": " > ".join(k for k, _ in sorted(pieces, key=lambda kv: -kv[1])),
        "gap200": (px / last["sma200"] - 1) if _f(last["sma200"]) else None,
        "rsi14": _f(last["rsi14"]), "adx": _f(last["adx"]), "pdi": _f(last["pdi"]), "mdi": _f(last["mdi"]),
        "atr14": _f(last["atr14"]), "bb_width": _f(last["bb_width"]),
        "bb_width_pct": float((bbw < last["bb_width"]).mean()) if len(bbw) and _f(last["bb_width"]) else None,
        "bb_pctb": _f(last["bb_pctb"]),
        "cross_age_now": int(last["cross_age"]) if np.isfinite(last["cross_age"]) else None,
        "ema_above_now": bool(last["ema_above"] == 1.0) if np.isfinite(last["ema_above"]) else None,
        "rv10": _f(last["rv10"]), "rv20": _f(last["rv20"]), "rv60": _f(last["rv60"]),
        "vol_ratio": (float(last["volume"] / last["vol20"]) if _f(last["vol20"]) else None),
    }


def tech_checks(tech: dict, direction: str) -> dict:
    """Four yes/no checks in the trade's direction; the fraction passed feeds the score."""
    bull = direction == "BULL"
    px, s50, rsi, pctb = tech.get("close"), tech.get("sma50"), tech.get("rsi14"), tech.get("bb_pctb")
    above = tech.get("ema_above_now")
    checks = {}
    if px is not None and s50 is not None:
        checks["trend (close vs SMA50)"] = (px > s50) if bull else (px < s50)
    if above is not None:
        checks["cross (EMA26 vs SMA100)"] = above if bull else (not above)
    if rsi is not None:
        checks["RSI in band"] = (40 <= rsi <= 70) if bull else (30 <= rsi <= 60)
    if pctb is not None:
        checks["not extended (%B)"] = (pctb < 1.0) if bull else (pctb > 0.0)
    n = len(checks)
    return {"checks": checks, "passed": int(sum(checks.values())), "n": n,
            "fraction": (sum(checks.values()) / n) if n else None}


# ------------------------------------------------------------------ names: fundamentals, catalysts, vol gauge
_PANEL = None
FAMILIES = {"profitability": ["gross_profit_to_assets", "roe", "operating_margin"],
            "earnings_value": ["earnings_yield", "cfo_to_price", "fcf_yield"],
            "payout": ["shareholder_yield"]}


def panel_ranks() -> pd.DataFrame | None:
    """Within-month percentile ranks on the signal families that cleared, for the latest month."""
    global _PANEL
    if _PANEL is not None:
        return _PANEL
    if not PANEL.is_file():
        return None
    s = pd.read_parquet(PANEL)
    me = s.index.get_level_values("month_end")
    last = s.xs(me.max(), level="month_end")
    ranks = pd.DataFrame({k: last[v].rank(pct=True).mean(axis=1) for k, v in FAMILIES.items()})
    ranks["composite"] = ranks.mean(axis=1)
    ranks["gics_sector"] = last["gics_sector"]
    ranks["market_cap"] = last["market_cap"]
    ranks.attrs["month"] = me.max().strftime("%Y-%m-%d")
    ranks.attrs["n"] = int(len(last))
    _PANEL = ranks
    return ranks


def fund_block(sym: str) -> dict | None:
    r = panel_ranks()
    if r is None or sym not in r.index:
        return None
    x = r.loc[sym]
    return {"month": r.attrs["month"], "n_universe": r.attrs["n"], "composite": _f(x["composite"]),
            "profitability": _f(x["profitability"]), "earnings_value": _f(x["earnings_value"]), "payout": _f(x["payout"]),
            "sector": x["gics_sector"], "market_cap": _f(x["market_cap"])}


def earnings_block(earn: pd.DataFrame, sym: str, asof: str) -> dict | None:
    e = earn[earn["symbol"] == sym].sort_values("date")
    if e.empty:
        return None
    nxt = e[e["date"] >= asof].head(1)
    prev = e[(e["date"] < asof) & e["eps_actual"].notna()].tail(1)
    out = {}
    if len(nxt):
        r = nxt.iloc[0]
        out["next"] = {"date": r["date"].strftime("%Y-%m-%d"), "timing": r["timing"], "verified": bool(r["verified"]),
                       "sessions_away": bdays(asof, r["date"].strftime("%Y-%m-%d")), "eps_estimate": _f(r["eps_estimate"])}
    if len(prev):
        r = prev.iloc[0]
        est, act = _f(r["eps_estimate"]), _f(r["eps_actual"])
        out["last"] = {"date": r["date"].strftime("%Y-%m-%d"), "sessions_ago": bdays(r["date"].strftime("%Y-%m-%d"), asof),
                       "eps_estimate": est, "eps_actual": act,
                       "beat": (act > est) if (est is not None and act is not None) else None}
    return out or None


def guidance_block(guid: pd.DataFrame, sym: str, asof: str) -> dict | None:
    g = guid[(guid["symbol"] == sym) & (guid["session"] <= asof)].sort_values("session")
    if g.empty:
        return None
    r = g.iloc[-1]
    vs = _f(r["vs_consensus"])
    return {"session": r["session"].strftime("%Y-%m-%d"), "sessions_ago": bdays(r["session"].strftime("%Y-%m-%d"), asof),
            "label": r["label"], "vs_consensus": None if vs is None else int(vs), "headline": str(r["headline"])[:160],
            "n_lines": int(r["n_lines"])}


def tearsheet_block(sym: str) -> dict | None:
    files = sorted(FUNDAMENTALS.glob(f"{sym}_*.json"))
    if not files:
        return None
    j = json.loads(files[-1].read_text())
    return {"generated": j.get("generated"), "score": _f(j["score"]["score"]), "band": j["score"]["band"],
            "buckets": {k: _f(v["score"]) for k, v in j.get("buckets", {}).items()},
            "flags": [f for f in j.get("flags", []) if f.get("level") in ("warn", "red", "critical")][:4]}


def news_block(sym: str) -> dict | None:
    try:
        from research.fundamentals import sources as S
        n = S.news(sym, days=NEWS_DAYS, max_pages=1)
    except Exception as ex:
        return {"error": str(ex)[:120]}
    if n is None or n.empty:
        return {"n": 0, "headlines": []}
    rows = n.sort_values("ts", ascending=False).head(5)
    return {"n": int(len(n)), "days": NEWS_DAYS,
            "headlines": [{"ts": pd.Timestamp(r["ts"]).strftime("%d %b %H:%M"), "title": str(r["title"])[:140],
                           "topics": str(r.get("topics", ""))[:80]} for _, r in rows.iterrows()]}


def vol_gauge(sym: str, asof: str) -> dict:
    """IV rank at 30-day maturity, and ATM / 25-delta IV per liquid expiry from the term structure."""
    out: dict = {}
    try:
        from client import QuantData
        qd = QuantData()
    except Exception as ex:
        return {"error": str(ex)[:120]}
    try:
        f, _ = qd.frame("qd_get_iv_rank", ticker=sym, lookBackPeriod=IV_RANK_LOOKBACK, maturity=IV_RANK_MATURITY)
        if len(f):
            f = f.sort_values("sessionDate")
            last_day = f["sessionDate"].max()
            rank = {}
            for ct, g in f[f["sessionDate"] == last_day].groupby("contractType"):
                r = g.iloc[-1]
                lo, hi, iv = _f(r["windowMinIv"]), _f(r["windowMaxIv"]), _f(r["lastIv"])
                rank[ct.lower()] = {"iv": iv, "lo": lo, "hi": hi,
                                    "rank": ((iv - lo) / (hi - lo)) if None not in (iv, lo, hi) and hi > lo else None}
            out["iv_rank"] = {"date": str(last_day), "maturity": IV_RANK_MATURITY, "lookback": IV_RANK_LOOKBACK, **rank}
    except Exception as ex:
        out["iv_rank_error"] = str(ex)[:120]
    try:
        # Ask for the session itself: the bare call serves a thin "latest known" snapshot off-hours
        # (66 rows for MU, nothing at all for 13 of 22 names on a Sunday); the dated one is the chain.
        f, meta = qd.frame("qd_get_term_structure", ticker=sym, sessionDate=asof, topN=TERM_TOPN)
        if f is None or len(f) == 0 or "expirationDate" not in f:
            f, meta = qd.frame("qd_get_term_structure", ticker=sym, topN=TERM_TOPN)
        out["spot_qd"] = _f(meta.get("stockPrice")) if isinstance(meta, dict) else None
        term = []
        if f is None or len(f) == 0 or "expirationDate" not in f:
            f = pd.DataFrame(columns=["expirationDate", "contractType", "delta", "iv"])
            out["term_note"] = "no term structure served for this name"
        for exp, g in f.groupby("expirationDate"):
            c, p = g[g.contractType == "CALL"], g[g.contractType == "PUT"]
            if len(g) < 6 or c.empty or p.empty:
                continue
            atm = g.iloc[(g.delta.abs() - 0.5).abs().argsort().iloc[0]]
            c25 = c.iloc[(c.delta - 0.25).abs().argsort().iloc[0]]
            p25 = p.iloc[(p.delta + 0.25).abs().argsort().iloc[0]]
            if abs(abs(atm.delta) - 0.5) > 0.15 or abs(c25.delta - 0.25) > 0.12 or abs(p25.delta + 0.25) > 0.12:
                continue
            term.append({"expiry": str(exp), "dte": bdays(asof, str(exp)), "n": int(len(g)),
                         "atm": _f(atm.iv), "c25": _f(c25.iv), "p25": _f(p25.iv),
                         "skew": _f(p25.iv - c25.iv), "skew_ratio": _f(p25.iv / c25.iv) if c25.iv else None})
        out["term"] = term
        cands = [t for t in term if t["dte"] >= 5]                 # a 0–3 DTE expiry's 25-delta IV is noise
        out["skew30"] = min(cands, key=lambda t: abs(t["dte"] - 30)) if cands else None
    except Exception as ex:
        out["term_error"] = str(ex)[:120]
    return out


# ------------------------------------------------------------------ the profile, the edges, the plan
LOWER = {"VAL", "prior VAL", "prior low", "composite VAL"}
UPPER = {"VAH", "prior VAH", "prior high", "composite VAH"}


def level_side(name: str, price: float, spot: float, atr: float) -> str:
    if name in LOWER:
        return "lower"
    if name in UPPER:
        return "upper"
    # POCs and nodes: a magnet, sided by where it sits unless the print is on it
    if abs(spot - price) <= AT_EDGE * atr:
        return "mid"
    return "upper" if price > spot else "lower"


def setup_for(direction: str, side: str) -> str:
    if side == "mid":
        return "balance"
    if direction == "BULL":
        return "support" if side == "lower" else "breakout"
    return "resistance" if side == "upper" else "breakdown"


def nearest_edge(spot: float, levels: list[dict], atr: float, direction: str) -> dict | None:
    """The closest level, its distance in ATR, whether the print is at / near it, and the setup it implies."""
    if not levels or not atr or not np.isfinite(atr) or atr <= 0:
        return None
    best = min(levels, key=lambda l: abs(spot - l["price"]))
    dist = (spot - best["price"]) / atr
    status = "at" if abs(dist) <= AT_EDGE else "near" if abs(dist) <= NEAR_EDGE else "none"
    side = level_side(best["name"], best["price"], spot, atr)
    return {"level": best["name"], "price": best["price"], "dist_atr": float(dist), "dist_pct": spot / best["price"] - 1,
            "status": status, "side": side, "setup": setup_for(direction, side) if status != "none" else "none"}


def plan_for(spot: float, levels: list[dict], atr: float, direction: str, edge: dict | None) -> dict | None:
    """Entry zone at the edge, invalidation through it, target at the next level the trade's way."""
    if not levels or not atr or not np.isfinite(atr) or atr <= 0:
        return None
    bull = direction == "BULL"
    beyond = [l for l in levels if (l["price"] > spot + AT_EDGE * atr) if bull] if bull else \
             [l for l in levels if l["price"] < spot - AT_EDGE * atr]
    target = (min(beyond, key=lambda l: l["price"]) if bull else max(beyond, key=lambda l: l["price"])) if beyond else None
    if edge and edge["status"] != "none":
        anchor = edge["price"]
        if edge["setup"] in ("support", "resistance", "balance"):
            inval = anchor - INVALIDATION_ATR * atr if bull else anchor + INVALIDATION_ATR * atr
            entry = f"at {edge['level']} {anchor:.2f}"
        else:                                   # breakout / breakdown: back through the level is the failure
            inval = anchor - BREAK_FAIL_ATR * atr if bull else anchor + BREAK_FAIL_ATR * atr
            entry = f"through {edge['level']} {anchor:.2f}, holding"
    else:
        inval = spot - INVALIDATION_ATR * atr if bull else spot + INVALIDATION_ATR * atr
        entry = "no edge in reach — spot"
    risk = abs(spot - inval)
    reward = abs(target["price"] - spot) if target else None
    return {"entry": entry, "invalidation": float(inval), "target": target, "risk": float(risk),
            "reward": reward, "rr": (reward / risk) if (reward is not None and risk > 0) else None}


def _naked_before(t: pd.DataFrame, upto: int) -> list[dict]:
    """POCs of sessions before row `upto` that no later session (before `upto`) traded through."""
    out = []
    for i in range(max(0, upto - PROFILE_SESSIONS), upto):
        p = t["poc"].iloc[i]
        later = t.iloc[i + 1:upto]
        if later.empty or not ((later["lo"] <= p) & (later["hi"] >= p)).any():
            out.append({"date": t.index[i].strftime("%Y-%m-%d"), "poc": float(p)})
    return out


def settled_profile(sym: str, m: pd.DataFrame, width: float, settled: str, d: pd.DataFrame) -> dict | None:
    """Everything about the COMPLETE sessions: the session table, its histograms, the last session's
    levels and nodes, the composite, the naked POCs, the coverage. Cached per (name, grid, settled
    session), because none of it moves until the next session settles."""
    key = (sym, width, settled)
    if key in _SETTLED:
        return _SETTLED[key]
    m_c = m[m["session"].dt.strftime("%Y-%m-%d") <= settled]
    if m_c.empty:
        return None
    t = session_table(m_c, width=width)
    if t.empty:
        return None
    sessions = list(t.index)
    hists = {s_: _hist(m_c[m_c["session"] == s_], width, "vwap") for s_ in sessions}

    def composite(upto: int) -> dict | None:
        lo = max(0, upto - COMPOSITE_SESSIONS)
        if upto - lo < 5:
            return None
        h = pd.concat([hists[s_] for s_ in sessions[lo:upto]]).groupby(level=0).sum()
        lv = value_area(h, width)
        return {"poc": lv.poc, "vah": lv.vah, "val": lv.val, "poc_share": _f(lv.poc_share), "n": upto - lo}

    day = sessions[-1]
    bars = m_c[m_c["session"] == day]
    lv = session_levels(bars, width=width)
    hd = dense(hists[day], width)
    hvn, lvn = nodes(hists[day], width)
    dev_path = developing(bars, width=width, every=15)
    comp_now = composite(len(sessions))
    naked_now = _naked_before(t, len(sessions))
    r = t.iloc[-1]
    atr = d["atr14"]
    atr_now = float(atr.iloc[-1]) if len(atr) and np.isfinite(atr.iloc[-1]) else float("nan")
    levels = [{"name": "VAH", "price": lv.vah, "kind": "edge"}, {"name": "VAL", "price": lv.val, "kind": "edge"},
              {"name": "POC", "price": lv.poc, "kind": "magnet"},
              {"name": "high", "price": lv.hi, "kind": "extreme"}, {"name": "low", "price": lv.lo, "kind": "extreme"}]
    if len(t) > 1:
        levels += [{"name": "prior VAH", "price": float(r["prior_vah"]), "kind": "edge"}, {"name": "prior VAL", "price": float(r["prior_val"]), "kind": "edge"},
                   {"name": "prior high", "price": float(r["prior_hi"]), "kind": "extreme"}, {"name": "prior low", "price": float(r["prior_lo"]), "kind": "extreme"}]
    levels += [{"name": f"naked POC {nk['date'][5:]}", "price": nk["poc"], "kind": "edge"} for nk in naked_now[-NAKED_KEEP:]]
    if comp_now:
        levels += [{"name": "composite VAH", "price": comp_now["vah"], "kind": "edge"}, {"name": "composite VAL", "price": comp_now["val"], "kind": "edge"},
                   {"name": "composite POC", "price": comp_now["poc"], "kind": "magnet"}]
    levels += [{"name": "HVN", "price": x, "kind": "magnet"} for x in hvn] + [{"name": "LVN", "price": x, "kind": "node"} for x in lvn]
    coverage = None
    edge_px = np.array([l["price"] for l in levels if l["kind"] == "edge"])
    if len(edge_px) and np.isfinite(atr_now) and atr_now > 0:
        rng_lo, rng_hi = float(t["lo"].tail(20).min()), float(t["hi"].tail(20).max())
        grid = np.linspace(rng_lo, rng_hi, 2000)
        dist = np.min(np.abs(grid[:, None] - edge_px[None, :]), axis=1) / atr_now
        coverage = {"at": float((dist <= AT_EDGE).mean()), "near": float((dist <= NEAR_EDGE).mean()),
                    "n_edges": int(len(edge_px)), "range_atr": (rng_hi - rng_lo) / atr_now}
    va_w = t["vah"] - t["val"]
    block = {
        "edge_coverage": coverage,
        "session": day.strftime("%Y-%m-%d"), "width": width, "bins": int(lv.bins), "minutes": int(len(bars)),
        "poc": lv.poc, "vah": lv.vah, "val": lv.val, "vwap": lv.vwap, "hi": lv.hi, "lo": lv.lo,
        "open": float(bars["open"].iloc[0]), "close": float(bars["close"].iloc[-1]), "volume": lv.volume,
        "poc_share": _f(lv.poc_share), "poc2": _f(lv.poc2), "poc2_share": _f(lv.poc2_share), "dip": _f(lv.dip),
        "bimodal": bool(lv.bimodal()), "hvn": hvn, "lvn": lvn, "naked": naked_now[-8:],
        "prior": {k: _f(r[f"prior_{k}"]) for k in ("poc", "vah", "val", "vwap", "hi", "lo", "close")},
        "composite": comp_now,
        "va_width": _f(va_w.iloc[-1]), "va_width_pct": float(va_w.rank(pct=True).iloc[-1]),
        "poc_share_median": _f(t["poc_share"].median()), "n_sessions": int(len(t)),
        "hist": [[float(lo), float(v)] for lo, v in hd.items()],
        "developing": [{"t": ts.strftime("%H:%M"), "poc": _f(x["poc"]), "vah": _f(x["vah"]), "val": _f(x["val"]), "volume": _f(x["volume"])}
                       for ts, x in dev_path.iterrows()],
        "sessions": [{"date": s_.strftime("%Y-%m-%d"), "poc": _f(x["poc"]), "vah": _f(x["vah"]), "val": _f(x["val"]), "hi": _f(x["hi"]),
                      "lo": _f(x["lo"]), "close": _f(x["close"]), "open": _f(x["open"]), "poc_share": _f(x["poc_share"]),
                      "bimodal": bool(x["bimodal"])} for s_, x in t.tail(20).iterrows()],
    }
    S = {"t": t, "sessions": sessions, "hists": hists, "composite": composite, "levels": levels, "block": block, "m_c": m_c}
    _SETTLED[key] = S
    return S


def name_profile(sym: str, asof: str, settled: str, width: float, prints: pd.DataFrame, d: pd.DataFrame,
                 m: pd.DataFrame | None = None):
    """The session profile now, the levels now, and each print's edge geometry at the moment it printed.

    `asof` may be a session in progress (then its bars come from Alpaca's unsettled tail and its
    value area is DEVELOPING — context, never an edge); `settled` is the last complete session.
    `m` is the minute frame when the caller already loaded it. The complete-session work is cached.
    Returns (profile_block | None | {"error"}, {print_id: edge}, levels_now, {print_id: dev_levels}).
    """
    if m is None:
        start = (pd.Timestamp(asof) - pd.Timedelta(days=int(PROFILE_SESSIONS * 1.6))).strftime("%Y-%m-%d")
        try:
            m = load_minutes(sym, start, asof)
        except Exception as ex:
            return {"error": str(ex)[:160]}, {}, [], {}
    if m is None or m.empty:
        return None, {}, [], {}
    S = settled_profile(sym, m, width, settled, d)
    if S is None:
        return None, {}, [], {}
    t, sessions, hists, composite = S["t"], S["sessions"], S["hists"], S["composite"]
    atr = d["atr14"]

    def levels_for(i: int, dev: dict | None) -> list[dict]:
        out = []
        if i >= 1:
            r = t.iloc[i - 1]
            out += [{"name": "prior VAH", "price": float(r["vah"]), "kind": "edge"}, {"name": "prior VAL", "price": float(r["val"]), "kind": "edge"},
                    {"name": "prior POC", "price": float(r["poc"]), "kind": "magnet"}, {"name": "prior high", "price": float(r["hi"]), "kind": "extreme"},
                    {"name": "prior low", "price": float(r["lo"]), "kind": "extreme"}]
            for nk in _naked_before(t, i)[-NAKED_KEEP:]:
                out.append({"name": f"naked POC {nk['date'][5:]}", "price": nk["poc"], "kind": "edge"})
            c = composite(i)
            if c:
                out += [{"name": "composite VAH", "price": c["vah"], "kind": "edge"}, {"name": "composite VAL", "price": c["val"], "kind": "edge"},
                        {"name": "composite POC", "price": c["poc"], "kind": "magnet"}]
        if dev:
            out += [{"name": "VAH", "price": dev["vah"], "kind": "dev"}, {"name": "VAL", "price": dev["val"], "kind": "dev"},
                    {"name": "POC", "price": dev["poc"], "kind": "dev"}]
        return out

    def developing_at(session_ts, upto_ts) -> dict | None:
        bars = m[m["session"] == session_ts]
        upto = bars[bars.index <= upto_ts] if upto_ts is not None else bars
        if len(upto) < 15:
            return None
        lv = value_area(_hist(upto, width, "vwap"), width)
        return {"poc": lv.poc, "vah": lv.vah, "val": lv.val, "minutes": int(len(upto))}

    edges, devs = {}, {}
    for _, p in prints.iterrows():
        ck = (p["id"], width, settled)
        if ck in _EDGES:
            edges[p["id"]], devs[p["id"]] = _EDGES[ck]
            continue
        s_ = pd.Timestamp(p["session"]).tz_localize(TZ)
        i = sessions.index(s_) if s_ in t.index else len(sessions)
        dev = developing_at(s_, p["ts"])
        prior_atr = atr[atr.index < p["session"]]
        a = float(prior_atr.iloc[-1]) if len(prior_atr) and np.isfinite(prior_atr.iloc[-1]) else float("nan")
        lv_list = levels_for(i, dev)
        e = nearest_edge(float(p["stockPrice"]), [l for l in lv_list if l["kind"] == "edge"], a, p["direction"])
        if e:
            e["atr"] = a
            e["dev"] = dev
            e["outside_value"] = (float(p["stockPrice"]) > dev["vah"] or float(p["stockPrice"]) < dev["val"]) if dev else None
        edges[p["id"]], devs[p["id"]] = e, dev
        if p["session"] <= settled or (dev is not None):        # fixed once the print's own minutes are in
            _EDGES[ck] = (e, dev)

    block = dict(S["block"])
    levels_now = list(S["levels"])
    px = block["close"]
    today = None
    if asof > settled:
        tb = m[m["session"] == pd.Timestamp(asof).tz_localize(TZ)]
        if len(tb) >= 15:
            dv = developing(tb, width=width, every=15)
            lvt = value_area(_hist(tb, width, "vwap"), width)
            px = float(tb["close"].iloc[-1])
            today = {"session": asof, "minutes": int(len(tb)), "poc": lvt.poc, "vah": lvt.vah, "val": lvt.val,
                     "poc_share": _f(lvt.poc_share), "open": float(tb["open"].iloc[0]), "last": px,
                     "hi": float(tb["high"].max()), "lo": float(tb["low"].min()),
                     "where": ("above" if px > lvt.vah else "below" if px < lvt.val else "inside"),
                     "developing": [{"t": ts.strftime("%H:%M"), "poc": _f(x["poc"]), "vah": _f(x["vah"]), "val": _f(x["val"]), "volume": _f(x["volume"])}
                                    for ts, x in dv.iterrows()],
                     "asof": tb.index[-1].strftime("%H:%M")}
            levels_now += [{"name": "today VAH", "price": today["vah"], "kind": "dev"}, {"name": "today VAL", "price": today["val"], "kind": "dev"},
                           {"name": "today POC", "price": today["poc"], "kind": "dev"}]
    block.update({"where": ("above" if px > block["vah"] else "below" if px < block["val"] else "inside"),
                  "today": today, "last_px": px, "levels": levels_now,
                  "minutes_asof": m.index[-1].strftime("%Y-%m-%d %H:%M")})
    return block, edges, levels_now, devs


def price_path(m: pd.DataFrame | None, sessions: list[str], step: int = 5) -> dict | None:
    """Regular-session closes every `step` minutes over the desk's window — the line under the plan.

    One entry per session so the page draws a continuous line without inventing bars across the
    overnight gap. Downsampled because the payload carries every name: 5 minutes is ~78 points a
    session, enough to see where price actually sits against a level.
    """
    if m is None or not len(sessions):
        return None
    out = []
    for d in sessions:
        bars = m[m["session"] == pd.Timestamp(d).tz_localize(TZ)]
        if bars.empty:
            continue
        bars = bars.between_time(*RTH)
        if bars.empty:
            continue
        r = bars["close"].resample(f"{step}min").last().dropna()
        if r.empty:
            continue
        out.append({"date": d, "t": [t.strftime("%H:%M") for t in r.index],
                    "c": [round(float(x), 4) for x in r.values]})
    if not out:
        return None
    return {"step": step, "sessions": out}


def since_print(m: pd.DataFrame | None, ts, ref: float | None, direction: str,
                live: float | None = None) -> dict | None:
    """What the underlying has done since the print: now, and the high and low water marks.

    `ref` is the vendor's spot on the print itself, so the move is measured from the price the
    print saw. Minute bars are raw and the vendor spot is raw, which is the basis the data audit
    established — never mix an adjusted close in here. The last SIP minute lags 15 minutes on this
    plan, so `live` (IEX, real-time) extends the window to now and is folded into the extremes.
    """
    if m is None or ref is None or not np.isfinite(ref) or ref <= 0:
        return None
    w = m[m.index > pd.Timestamp(ts)]
    highs = list(w["high"]) if len(w) else []
    lows = list(w["low"]) if len(w) else []
    last = float(w["close"].iloc[-1]) if len(w) else None
    now = live if live is not None else last
    if now is not None:
        highs.append(now)
        lows.append(now)
    if not highs:
        return {"bars": 0, "now_pct": None, "max_pct": None, "min_pct": None}
    hi, lo = float(max(highs)), float(min(lows))
    sgn = 1.0 if direction == "BULL" else -1.0
    pct = (now / ref - 1) if now is not None else None
    return {
        "bars": int(len(w)), "ref": float(ref), "now": now, "hi": hi, "lo": lo,
        "now_pct": pct, "max_pct": hi / ref - 1, "min_pct": lo / ref - 1,
        "fav_pct": (sgn * pct) if pct is not None else None,         # signed the trade's way
        "best_pct": sgn * ((hi / ref - 1) if direction == "BULL" else (lo / ref - 1)),
        "worst_pct": sgn * ((lo / ref - 1) if direction == "BULL" else (hi / ref - 1)),
        "last_bar": w.index[-1].strftime("%d %b %H:%M") if len(w) else None,
        "basis": "live" if live is not None else "minute",
    }


def forward_path(d: pd.DataFrame, session: str, ref: float | None, direction: str,
                 days: int = TRACK_DAYS, live: float | None = None) -> list[dict] | None:
    """The signal's own session close, then each of the next `days` settled closes.

    Measured from `ref`, the vendor's spot on the print, so day 0 already carries whatever the
    stock did between the print and that session's close. Only COMPLETE daily bars become a
    settled point, which is why the newest signals are short.

    A signal that printed TODAY has no settled bar at all. Dropping it would hide the current
    session from a tracker whose whole job is the forward record, so it gets a provisional day 0
    from the live mark, flagged `provisional` and never counted as complete.
    """
    if d is None or ref is None or not np.isfinite(ref) or ref <= 0:
        return None
    sgn = 1.0 if direction == "BULL" else -1.0
    after = d[d.index >= pd.Timestamp(session)]
    if after.empty:
        if live is None or not np.isfinite(live):
            return None
        pct = live / ref - 1
        return [{"day": 0, "date": session, "close": float(live), "pct": pct, "fav": sgn * pct,
                 "hi": pct, "lo": pct, "provisional": True}]
    out = []
    for i in range(min(days + 1, len(after))):
        bar = after.iloc[i]
        c = float(bar["close"])
        out.append({"day": i, "date": after.index[i].strftime("%Y-%m-%d"), "close": c,
                    "pct": c / ref - 1, "fav": sgn * (c / ref - 1),
                    "hi": float(bar["high"]) / ref - 1, "lo": float(bar["low"]) / ref - 1})
    return out


def track_prints(files: list[Path], settled: str, names: list[str] | None = None) -> pd.DataFrame:
    """The buy-side signals of the last TRACK_SESSIONS sessions — the tracker's population."""
    win = [f for f in files if f.stem <= settled][-TRACK_SESSIONS:]
    frames = [x for x in (pd.read_parquet(f) for f in win) if len(x)]
    if not frames:
        return pd.DataFrame()
    s = A.screen(pd.concat(frames, ignore_index=True), **SCREEN)
    if s.empty:
        return s
    s = s[(~s["isIndex"]) & (~s["isETF"]) & s["tradeSideCode"].isin(BUY_SIDES)]
    if names:
        s = s[s["ticker"].isin(names)]
    return s.assign(direction=D.direction(s)).sort_values("ts")


def tracker(sig: pd.DataFrame, daily: dict[str, pd.DataFrame],
            live_spot: dict[str, float] | None = None) -> list[dict]:
    """Each signal with the stock's settled closes for five sessions after it.

    Deliberately cheap — no profiles, no vol gauge, no option quotes: the daily bars already
    loaded and the path. The score was tested in sample and did not rank outcomes
    (SCORE_BACKTEST.md), so this forward record is the only honest way left to judge the desk.
    """
    rows = []
    for _, p in sig.iterrows():
        d = daily.get(p["ticker"])
        path = forward_path(d, p["session"], _f(p["stockPrice"]), p["direction"],
                            live=(live_spot or {}).get(p["ticker"]))
        if not path:
            continue
        rows.append({
            "id": p["id"], "ticker": p["ticker"], "session": p["session"], "time": p["ts"].strftime("%H:%M"),
            "direction": p["direction"], "cp": "C" if p["contractType"] == "CALL" else "P",
            "strike": float(p["strikePrice"]), "expiry": str(p["expirationDate"]),
            "premium": _f(p["premium"]), "trade_type": p["tradeType"], "side": p["tradeSideCode"],
            "ref": _f(p["stockPrice"]), "path": path, "days": len(path) - 1,
            "complete": bool(len(path) - 1 >= TRACK_DAYS and not path[-1].get("provisional")),
            "provisional": bool(path[-1].get("provisional")),
            "last_pct": path[-1]["pct"], "last_fav": path[-1]["fav"],
            "best": max(x["hi"] if p["direction"] == "BULL" else -x["lo"] for x in path),
            "worst": min(x["lo"] if p["direction"] == "BULL" else -x["hi"] for x in path),
        })
    return rows


# ------------------------------------------------------------------ the contract now
def option_now(prints: pd.DataFrame, asof: str) -> dict[str, dict]:
    live = prints[prints["expirationDate"].astype(str) > asof]
    occs = sorted(set(live["occ"]))
    out: dict[str, dict] = {}
    if not occs:
        return out
    with AlpacaClient() as client:
        for i in range(0, len(occs), 50):
            chunk = occs[i:i + 50]
            try:
                r = client._request(client.settings.data_base_url + "/v1beta1/options/snapshots",
                                    {"symbols": ",".join(chunk), "feed": "indicative"})
            except Exception as ex:
                for o in chunk:
                    out[o] = {"error": str(ex)[:120]}
                continue
            for o, snap in (r.get("snapshots") or {}).items():
                q, tr, gk = snap.get("latestQuote") or {}, snap.get("latestTrade") or {}, snap.get("greeks") or {}
                #: The contract's own tape today, free in the same snapshot: volume against open
                #: interest says whether the position is still being traded or just sitting there.
                db, pb = snap.get("dailyBar") or {}, snap.get("prevDailyBar") or {}
                bid, ask = _f(q.get("bp")), _f(q.get("ap"))
                mid = (bid + ask) / 2 if bid is not None and ask is not None else _f(tr.get("p"))
                out[o] = {"iv": _f(snap.get("impliedVolatility")), "bid": bid, "ask": ask, "mid": mid, "last": _f(tr.get("p")),
                          "quote_ts": q.get("t"), "delta": _f(gk.get("delta")), "theta": _f(gk.get("theta")),
                          "vega": _f(gk.get("vega")), "gamma": _f(gk.get("gamma")),
                          "spread_pct": ((ask - bid) / mid if bid is not None and ask is not None and mid else None),
                          "volume": int(db["v"]) if db.get("v") is not None else None,
                          "trades": int(db["n"]) if db.get("n") is not None else None, "vwap": _f(db.get("vw")),
                          "day": str(db.get("t"))[:10] or None, "day_hi": _f(db.get("h")), "day_lo": _f(db.get("l")),
                          "day_open": _f(db.get("o")), "prev_volume": int(pb["v"]) if pb.get("v") is not None else None, "prev_close": _f(pb.get("c"))}
    return out


# ------------------------------------------------------------------ the score
def score_print(p: dict, nb: dict, edge: dict | None) -> dict:
    """The five things, each 0..1, weighted into 0..100. Judgement weights (WEIGHTS)."""
    buy = p["side"] in BUY_SIDES
    bull = p["direction"] == "BULL"
    # sweep: bought, size, routing
    sweep = 0.0
    if buy:
        sweep = 0.5 + (0.25 if (p["premium"] or 0) >= 2_000_000 else 0.0) + (0.25 if p["trade_type"] == "ISO" else 0.0)
    # edge: at / near, and a setup that makes sense for the direction
    edge_s = 0.0
    if edge and edge["status"] == "at":
        edge_s = 1.0 if edge["setup"] != "balance" else 0.5
    elif edge and edge["status"] == "near":
        edge_s = 0.5 if edge["setup"] != "balance" else 0.25
    # technicals
    tc = tech_checks(nb.get("tech") or {}, p["direction"])
    tech = tc["fraction"] if tc["fraction"] is not None else 0.5
    # fundamentals: panel rank aligned, guidance aligned, last report beat aligned
    checks = {}
    fb = nb.get("fund")
    if fb and fb.get("composite") is not None:
        checks["panel rank aligned"] = (fb["composite"] >= 0.5) if bull else (fb["composite"] <= 0.5)
    g = nb.get("guidance")
    if g and g.get("vs_consensus") is not None and g["vs_consensus"] != 0:
        checks["guidance aligned"] = (g["vs_consensus"] > 0) if bull else (g["vs_consensus"] < 0)
    e = nb.get("earnings") or {}
    if (e.get("last") or {}).get("beat") is not None:
        checks["last report aligned"] = e["last"]["beat"] if bull else (not e["last"]["beat"])
    fund = (sum(checks.values()) / len(checks)) if checks else 0.5
    # catalyst: a report inside the contract's life, else recent guidance or dense news
    cat, cat_why = 0.0, "none found"
    nxt = e.get("next")
    unconfirmed = " (unconfirmed by the vendor)" if nxt and not nxt.get("verified") else ""
    if nxt and p.get("dte_now") is not None and nxt["sessions_away"] <= max(p["dte_now"], 0):
        cat, cat_why = (1.0 if nxt.get("verified") else 0.7), f"earnings {nxt['date']}{unconfirmed} inside the contract's life"
    elif nxt and nxt["sessions_away"] <= 15:
        cat, cat_why = 0.6, f"earnings {nxt['date']}{unconfirmed} in {nxt['sessions_away']} sessions, after this expiry"
    elif g and g.get("sessions_ago", 99) <= 30:
        cat, cat_why = 0.5, f"guidance line {g['sessions_ago']} sessions ago"
    nw = nb.get("news") or {}
    if cat < 0.5 and (nw.get("n") or 0) >= 8:
        cat, cat_why = 0.4, f"{nw['n']} headlines in {NEWS_DAYS} days"
    # burst: same name, same direction, inside CLUSTER_MIN — counted by side, premium as a kicker
    cl = p.get("cluster")
    burst, burst_why = 0.0, "a lone print"
    if cl:
        agree = cl["bought"] + BURST_SOLD * (cl["n"] - cl["bought"])
        burst = min(1.0, max(0.0, (agree - 1.0) / (BURST_FULL - 1.0)))
        if (cl["premium"] or 0) >= BURST_PREMIUM:
            burst = min(1.0, burst + 0.25)
        burst_why = (f"{cl['n']} {p['direction']} prints in {cl['span_min']} min "
                     f"({cl['bought']} bought, {cl['n'] - cl['bought']} sold) · {cl['premium'] / 1e6:.2f}M")
    # cost: IV rank, skew on the side bought, spread
    cost, cost_why = 1.0, []
    vg = nb.get("vol") or {}
    ivr = (vg.get("iv_rank") or {}).get("call" if bull else "put") or {}
    if ivr.get("rank") is not None and ivr["rank"] >= 0.7:
        cost -= 0.4; cost_why.append(f"IV rank {ivr['rank']:.0%}")
    sk = vg.get("skew30") or {}
    if sk.get("skew") is not None:
        if (not bull and sk["skew"] >= 5) or (bull and sk["skew"] <= -3):
            cost -= 0.3; cost_why.append(f"skew {sk['skew']:+.1f} pts against the side bought")
    sp = (p.get("now") or {}).get("spread_pct")
    if sp is not None and sp >= 0.05:
        cost -= 0.3; cost_why.append(f"spread {sp:.0%} of mid")
    cost = max(cost, 0.0)
    parts = {"sweep": sweep, "edge": edge_s, "burst": burst, "tech": tech, "fund": fund, "catalyst": cat, "cost": cost}
    total = sum(WEIGHTS[k] * v for k, v in parts.items())
    #: The arithmetic, written down: every term that moved a component, so the page can show the
    #: sum rather than a bar. `delta` is what the term added (or subtracted); `on` is whether it fired.
    prem = p["premium"] or 0
    deriv = {
        "sweep": {"base": 0.0, "rule": "0.50 bought at or above the ask + 0.25 if premium >= $2M + 0.25 if ISO routing",
                  "terms": [{"label": f"bought ({p['side']})" if buy else f"sold ({p['side']}) — never a play", "delta": 0.5 if buy else 0.0, "on": buy},
                            {"label": f"premium ${prem / 1e6:.2f}M vs the $2M mark" + ("" if buy else " — moot, the print was sold"),
                             "delta": 0.25 if (buy and prem >= 2_000_000) else 0.0, "on": bool(buy and prem >= 2_000_000)},
                            {"label": f"routing {p['trade_type']}" + ("" if p["trade_type"] == "ISO" else " — not an intermarket sweep"),
                             "delta": 0.25 if (buy and p["trade_type"] == "ISO") else 0.0, "on": bool(buy and p["trade_type"] == "ISO")}]},
        "edge": {"base": 0.0, "rule": f"at (<= {AT_EDGE:.2f} ATR) = 1.00 · near (<= {NEAR_EDGE:.2f} ATR) = 0.50 · halved when the nearest level is a 'balance' setup · against the LIVE spot",
                 "terms": [{"label": (f"{edge['status']} {edge['level']} {edge['price']:.2f}, {abs(edge['dist_atr']):.2f} ATR away — {edge['setup']}"
                                      + (", halved: balance" if edge["setup"] == "balance" else "")) if edge else "no level in reach",
                            "delta": edge_s, "on": edge_s > 0}]},
        "burst": {"base": 0.0, "rule": f"same name and direction inside {CLUSTER_MIN} minutes · a bought print counts 1, "
                                        f"a sold one {BURST_SOLD} · {BURST_FULL:.0f} units of agreement earn it all, +0.25 if the burst totals ${BURST_PREMIUM / 1e6:.0f}M",
                  "terms": [{"label": burst_why, "delta": burst, "on": burst > 0}]},
        "tech": {"base": 0.0, "rule": f"fraction of {tc['n'] or 4} checks passed in the trade's direction"
                                      + ("" if tc["fraction"] is not None else " — no technicals, scored 0.50 neutral"),
                 "terms": [{"label": k, "delta": (1 / tc["n"]) if (v and tc["n"]) else 0.0, "on": bool(v)} for k, v in (tc.get("checks") or {}).items()]},
        "fund": {"base": 0.0, "rule": "fraction of the aligned fundamental checks"
                                      + ("" if checks else " — nothing on file, scored 0.50 neutral"),
                 "terms": [{"label": k, "delta": (1 / len(checks)) if v else 0.0, "on": bool(v)} for k, v in checks.items()]},
        "catalyst": {"base": 0.0, "rule": "report inside the contract's life 1.00 (0.70 unconfirmed) · within 15 sessions 0.60 · guidance in 30 sessions 0.50 · 8+ headlines 0.40",
                     "terms": [{"label": cat_why, "delta": cat, "on": cat > 0}]},
        "cost": {"base": 1.0, "rule": "starts at 1.00, less 0.40 for IV rank >= 70%, 0.30 for skew against the side bought, 0.30 for a spread >= 5% of mid",
                 "terms": ([{"label": w, "delta": -d, "on": True} for w, d in zip(cost_why, [0.4 if w.startswith("IV rank") else 0.3 for w in cost_why])]
                           or [{"label": "IV rank, skew and spread all tolerable", "delta": 0.0, "on": False}])},
    }
    for k, v in deriv.items():
        v["weight"], v["raw"], v["points"] = WEIGHTS[k], parts[k], WEIGHTS[k] * parts[k]
    return {"total": float(total), "parts": parts, "points": {k: WEIGHTS[k] * v for k, v in parts.items()},
            "derivation": deriv, "weights": WEIGHTS,
            "tech_checks": tc, "fund_checks": checks, "catalyst_why": cat_why, "cost_why": cost_why, "burst_why": burst_why,
            "is_play": bool(buy and edge is not None and edge["status"] != "none" and not p["expired"] and (p.get("dte_now") or 0) >= 2)}


# ------------------------------------------------------------------ lots: hold / trim / sell
def lot_read(st: dict, fired: dict, plan: dict | None, spot: float | None) -> dict:
    """A checklist read of an open lot: SELL / TRIM / HOLD with each reason's record key."""
    reasons, verdict = [], "HOLD"
    bull = st.get("direction") == "BULL"
    if "stop50" in fired:
        verdict = "SELL"; reasons.append(("stop50", "mid is 50% below entry"))
    if "dte3" in fired:
        verdict = "SELL"; reasons.append(("dte3", "three sessions to expiry"))
    if plan and spot is not None and plan.get("invalidation") is not None:
        lost = spot < plan["invalidation"] if bull else spot > plan["invalidation"]
        if lost:
            verdict = "SELL"; reasons.append(("level", f"close {spot:.2f} is through the invalidation {plan['invalidation']:.2f}"))
    if verdict != "SELL":
        hit_target = plan and plan.get("target") and spot is not None and ((spot >= plan["target"]["price"]) if bull else (spot <= plan["target"]["price"]))
        if hit_target:
            verdict = "TRIM"; reasons.append(("level", f"target {plan['target']['name']} {plan['target']['price']:.2f} reached"))
        for k in ("tp100", "tp50", "tp30"):
            if k in fired:
                verdict = "TRIM"; reasons.append((k, f"bid is {k[2:]}% above entry")); break
        if "iv_crush" in fired:
            verdict = "TRIM" if verdict == "HOLD" else verdict; reasons.append(("iv_crush", "IV is 20% below entry"))
        if "dte10" in fired:
            verdict = "TRIM" if verdict == "HOLD" else verdict; reasons.append(("dte10", "ten sessions to expiry"))
        elif "dte21" in fired:
            reasons.append(("dte21", "21 sessions to expiry — theta from here"))
    if fired.get("model") == "SELL":
        reasons.append(("model", "LSMC verdict SELL"))
    if "opp_sweep" in fired:
        reasons.append(("opp_sweep", f"{fired['opp_sweep']} opposing $1M sweep(s) since entry"))
    return {"verdict": verdict, "reasons": reasons}


def lots_block(asof: str, names: dict, daily: dict) -> list[dict]:
    if not POSITIONS.is_file():
        return []
    raw = json.loads(POSITIONS.read_text())
    log = pd.read_parquet(EXIT_LOG) if EXIT_LOG.is_file() else pd.DataFrame()
    try:
        import exit_monitor as X
        arms = X.load_arms()
    except Exception:
        X, arms = None, pd.DataFrame()
    live_states: dict[str, dict] = {}
    open_rows = [p for p in raw if not p.get("closed") and str(p["expiry"]) > asof]
    if open_rows and X is not None:
        try:
            pos = X.load_positions()
            pos = [p for p in pos if p["expiry"] > asof]
            with AlpacaClient() as client:
                for st in X.mark_all(pos, client, with_flow=True, with_model=True):
                    live_states[st["occ"]] = st
        except Exception as ex:
            live_states["__error__"] = {"error": str(ex)[:160]}
    out = []
    for p in raw:
        occ = occ_symbol(p["ticker"], p["expiry"], p["right"], float(p["strike"]))
        status = "closed" if p.get("closed") else ("expired" if str(p["expiry"]) < asof else "open")
        st = live_states.get(occ)
        last = None
        if st is None and len(log) and "occ" in log:
            m = log[log["occ"] == occ].sort_values("polled_at")
            if len(m):
                r = m.iloc[-1]
                last = {k: _clean(r[k]) for k in ("polled_at", "spot", "mid", "ret_mid", "pnl", "dte", "iv", "iv_rel", "rv20",
                                                   "iv_rv", "delta", "theta", "model_verdict", "fired") if k in r.index}
        fired = X.fired(st) if (st is not None and X is not None) else {}
        evid = {k: X.evidence(arms, k) for k in fired} if (fired and X is not None and len(arms)) else {}
        nb = names.get(p["ticker"]) or {}
        d = daily.get(p["ticker"])
        atr = (nb.get("tech") or {}).get("atr14")
        spot = (st or {}).get("spot") or (nb.get("tech") or {}).get("close")
        plan = plan_for(spot, [l for l in (nb.get("levels") or []) if l["kind"] in ("edge", "magnet", "extreme")], atr,
                        p.get("direction", "BULL" if p["right"] == "CALL" else "BEAR"), None) if (spot and atr and nb.get("levels")) else None
        read = lot_read({**p, "direction": p.get("direction")}, fired, plan, spot) if status == "open" else None
        out.append({"ticker": p["ticker"], "occ": occ, "right": p["right"], "strike": float(p["strike"]), "expiry": p["expiry"],
                    "qty": int(p.get("qty", 1)), "direction": p.get("direction"), "entry": _f(p.get("entry")),
                    "entry_ts": p.get("entry_ts"), "entry_iv": _f(p.get("entry_iv")), "entry_spot": _f(p.get("entry_spot")),
                    "status": status, "note": p.get("note"), "last_mark": last,
                    "live": {k: _clean(v) for k, v in st.items()} if st else None,
                    "fired": fired, "evidence": evid, "plan": plan, "read": read,
                    "error": live_states.get("__error__", {}).get("error") if status == "open" and st is None else None})
    return out


# ------------------------------------------------------------------ build
def build(asof: str | None = None, n_sessions: int = 3, minutes: bool = True, names: list[str] | None = None,
          live: bool = False, slow_ttl: float = SLOW_TTL_MIN) -> dict:
    """One payload. `live` adds today's tape, live spots and the developing profile on top of the cached sessions."""
    settled = _last_settled_date().isoformat()
    filled = fill_badge_cache(settled)                 # a session nobody fetched after its close is a hole
    cached_files = badge_files(settled)
    if not cached_files:
        raise SystemExit(f"no badge flow cached on or before {settled} — run fetch_badge_flow.py")
    today = today_session() if live else None
    if asof is None:
        asof = today or cached_files[-1].stem
    settled_session = cached_files[-1].stem if cached_files[-1].stem <= asof else asof
    stamps: dict = {}
    extra = None
    if today and asof == today:
        try:
            extra = live_prints(today)
            stamps["prints"] = now_et().isoformat(timespec="seconds")
        except Exception as ex:
            stamps["prints_error"] = str(ex)[:120]
    window = [f for f in cached_files if f.stem <= asof][-(n_sessions - (1 if extra is not None else 0) or 1):]
    prints = screened(window, extra)
    if names:
        prints = prints[prints["ticker"].isin(names)]
    prints = prints.copy()
    prints["occ"] = [occ_symbol(t, e, c, k) for t, e, c, k in
                     zip(prints["ticker"], prints["expirationDate"].astype(str), prints["contractType"], prints["strikePrice"])]
    tickers = sorted(prints["ticker"].unique())
    first = window[0].stem if window else asof
    win_sessions = [f.stem for f in window]
    if today and asof == today and today not in win_sessions:
        win_sessions.append(today)
    print(f"{len(prints)} prints / {len(tickers)} names cleared the screen over {first}..{asof}"
          + (f" ({len(extra)} live prints today)" if extra is not None else ""), file=sys.stderr)

    counts = screened_counts(cached_files[-COUNT_SESSIONS:])
    if extra is not None and len(extra):
        counts.append({"session": today, "n": int(len(A.screen(extra, **SCREEN))), "live": True})
    sig = track_prints(cached_files, settled_session, names)
    if extra is not None and len(extra):                    # today's signals belong in the tracker too
        today_sig = A.screen(extra, **SCREEN)
        if len(today_sig):
            today_sig = today_sig[(~today_sig["isIndex"]) & (~today_sig["isETF"])
                                  & today_sig["tradeSideCode"].isin(BUY_SIDES)]
            if names:
                today_sig = today_sig[today_sig["ticker"].isin(names)]
            if len(today_sig):
                today_sig = today_sig.assign(direction=D.direction(today_sig))
                sig = pd.concat([sig, today_sig], ignore_index=True).sort_values("ts")
    track_names = sorted(set(sig["ticker"]) - set(tickers)) if len(sig) else []
    daily = daily_panel(tickers + track_names + ["SPY"], settled_session)        # complete bars only; the in-progress bar never enters a moving average
    spy = daily.pop("SPY", None)
    tharp = tharp_panel(tickers + ["SPY"], settled_session)                      # market type, on its own long history
    closes = long_closes(tickers + ["SPY"], settled_session)                      # the same bars, for the name's HMM
    earn = pd.read_parquet(EARNINGS)
    earn["date"] = pd.to_datetime(earn["date"])
    guid = pd.read_parquet(GUIDANCE) if GUIDANCE.is_file() else pd.DataFrame(columns=["symbol", "session"])
    guid["session"] = pd.to_datetime(guid["session"])
    now = option_now(prints, asof)
    stamps["quotes"] = now_et().isoformat(timespec="seconds") if now else None
    live_spot = {}
    if live:
        try:
            live_spot = spots_live(tickers)
            stamps["spots"] = now_et().isoformat(timespec="seconds")
        except Exception as ex:
            stamps["spots_error"] = str(ex)[:120]

    minutes_by: dict[str, pd.DataFrame | Exception] = {}
    if minutes and tickers:
        syms = [t_ for t_ in tickers if t_ in daily]
        start_m = (pd.Timestamp(settled_session) - pd.Timedelta(days=int(PROFILE_SESSIONS * 1.6))).strftime("%Y-%m-%d")
        for sym in syms:                                      # the settled sessions: once per session, through the cache
            key = (sym, settled_session)
            if key not in _MINUTES:
                try:
                    mm_ = load_minutes(sym, start_m, settled_session)
                    for c_ in ("open", "high", "low", "close", "vwap"):   # float32 halves the cache that dominates RSS
                        if c_ in mm_:
                            mm_[c_] = mm_[c_].astype("float32")
                    _MINUTES[key] = mm_
                except Exception as ex:
                    _MINUTES[key] = ex
        today_by: dict[str, pd.DataFrame] = {}
        if today and asof == today:
            try:
                today_by = today_minutes(syms, today)
                stamps["minutes_fetch"] = now_et().isoformat(timespec="seconds")
            except Exception as ex:
                stamps["minutes_error"] = str(ex)[:120]
        for sym in syms:
            base = _MINUTES[(sym, settled_session)]
            if isinstance(base, Exception):
                minutes_by[sym] = base
                continue
            tb = today_by.get(sym)
            minutes_by[sym] = pd.concat([base, tb]) if tb is not None and len(tb) else base

    names_out: dict[str, dict] = {}
    edges_all: dict[str, dict] = {}
    vol_stamp, news_stamp = None, None
    for sym in tickers:
        d = daily.get(sym)
        if d is None:
            names_out[sym] = {"error": "no daily bars"}
            continue
        rel = float(((d["high"] - d["low"]) / d["close"]).tail(252).median())
        width = _snap(rel * float(d["close"].iloc[-1]) / 40)
        psym = prints[prints["ticker"] == sym]
        print(f"  {sym}", file=sys.stderr)
        vol, vol_stamp = cached(sym, "vol", slow_ttl, lambda: vol_gauge(sym, settled_session))
        news, news_stamp = cached(sym, "news", slow_ttl, lambda: news_block(sym))
        block = {
            "tech": technicals_block(d),
            "earnings": earnings_block(earn, sym, asof),
            "guidance": guidance_block(guid, sym, asof),
            "fund": fund_block(sym),
            "tearsheet": tearsheet_block(sym),
            "news": news, "vol": vol,
            "tharp": tharp_block(tharp.get(sym)),
            "hmm": hmm_block(sym, closes.get(sym), settled_session),
            "sector": psym["sector"].iloc[0], "industry": psym["industry"].iloc[0],
            "default_expiry": default_expiry(asof),
            "spot_live": live_spot.get(sym),
        }
        if minutes:
            mm = minutes_by.get(sym)
            if isinstance(mm, Exception):
                prof, edges, levels_now = {"error": str(mm)[:160]}, {}, []
            else:
                prof, edges, levels_now, _ = name_profile(sym, asof, settled_session, width, psym, d, m=mm)
                block["path"] = price_path(mm, win_sessions)      # the line the plan is drawn on
            block["profile"] = prof
            block["levels"] = levels_now
            edges_all.update(edges)
        names_out[sym] = block

    rows = []
    for _, p in prints.iterrows():
        sym = p["ticker"]
        d = daily.get(sym)
        nb = names_out.get(sym, {})
        tech = nb.get("tech") or {}
        pr = nb.get("profile") if isinstance(nb.get("profile"), dict) and "error" not in (nb.get("profile") or {}) else None
        spot = nb.get("spot_live") or (pr or {}).get("last_px") or tech.get("close")
        rv20, atr = tech.get("rv20"), tech.get("atr14")
        hmm = nb.get("hmm") if isinstance(nb.get("hmm"), dict) and "error" not in (nb.get("hmm") or {}) else None
        vol_hmm5 = hmm["vol5"] if hmm else None
        iv_print = _f(p["impliedVolatility"]) / 100 if _f(p["impliedVolatility"]) else None
        snap = now.get(p["occ"]) or {}
        iv_now = snap.get("iv")
        iv = iv_now if iv_now else iv_print
        expiry = str(p["expirationDate"])
        edge_print = edges_all.get(p["id"])                 # geometry at the moment it printed: fixed, history
        edge_levels = [l for l in (nb.get("levels") or []) if l["kind"] == "edge"]
        plan_levels = [l for l in (nb.get("levels") or []) if l["kind"] in ("edge", "magnet", "extreme")]
        #: The edge that drives the plan, the gate and the score is the one in front of you NOW: today's
        #: level set against the live spot, recomputed every cycle. A print that fired at an edge and has
        #: since walked away from it is no longer that trade, so it leaves the plays list on its own.
        edge = nearest_edge(spot, edge_levels, atr, p["direction"]) if (spot and atr and edge_levels) else None
        row = {
            "id": p["id"], "ts": p["ts"].isoformat(), "time": p["ts"].strftime("%H:%M"), "session": p["session"],
            "ticker": sym, "cp": "C" if p["contractType"] == "CALL" else "P", "right": p["contractType"],
            "strike": float(p["strikePrice"]), "expiry": expiry, "dte_print": _f(p["dte"]),
            "dte_now": bdays(asof, expiry), "expired": expiry < asof or (expiry == asof and not live),
            "side": p["tradeSideCode"], "buy_side": p["tradeSideCode"] in BUY_SIDES, "direction": p["direction"],
            "premium": _f(p["premium"]), "size": int(p["size"]), "price_print": _f(p["optionPrice"]),
            "spot_print": _f(p["stockPrice"]), "iv_print": iv_print,
            "oi": int(p["openInterest"]) if _f(p["openInterest"]) is not None else None,
            "vol_oi": ((snap.get("volume") or 0) / _f(p["openInterest"])) if _f(p["openInterest"]) else None,
            "vol_vs_print": ((snap.get("volume") or 0) / int(p["size"])) if int(p["size"]) else None,
            "opening": bool(p["isOpeningPosition"]), "trade_type": p["tradeType"], "money": p["moneyness.moneyType"],
            "sector": p["sector"], "occ": p["occ"], "now": snap or None, "iv_basis": "now" if iv_now else "print",
            "iv": iv, "rv20": rv20, "iv_rv": (iv / rv20) if iv and rv20 else None,
            "vol_hmm5": vol_hmm5, "iv_hmm": (iv / vol_hmm5) if iv and vol_hmm5 else None, "move_hmm": move(spot, vol_hmm5),
            "spot": spot, "spot_basis": "live" if nb.get("spot_live") else ("minute" if (pr or {}).get("last_px") else "close"),
            "move_iv": move(spot, iv), "move_rv": move(spot, rv20),
            "strike_dist": (float(p["strikePrice"]) / spot - 1) if spot else None,
            "ma": ma_state(d, p["session"], p["direction"]) if d is not None else {"cross_age": None, "aligned": None, "fresh_aligned": False},
            "edge": edge, "edge_print": edge_print,
            "plan": plan_for(spot, plan_levels, atr, p["direction"], edge) if (spot and atr and plan_levels) else None,
            "live_today": bool(today and p["session"] == today),
            "since": since_print(minutes_by.get(sym) if not isinstance(minutes_by.get(sym), Exception) else None,
                                 p["ts"], _f(p["stockPrice"]), p["direction"], nb.get("spot_live")),
        }
        rows.append(row)                                 # scored below: the burst term needs every row first

    #: Prints that land together in one name and direction. Described, never scored: consecutive
    #: alerts add nothing to the forward move and a burst marks a move already made (ALERT_BURSTS.md).
    groups: dict = {}
    for r in rows:
        groups.setdefault((r["ticker"], r["direction"]), []).append(r)
    for g in groups.values():
        g.sort(key=lambda r: r["ts"])
        for r in g:
            t0 = pd.Timestamp(r["ts"])
            near = [o for o in g if abs((pd.Timestamp(o["ts"]) - t0).total_seconds()) <= CLUSTER_MIN * 60]
            if len(near) < 2:
                r["cluster"] = None
                continue
            ts = [pd.Timestamp(o["ts"]) for o in near]
            r["cluster"] = {"n": len(near), "bought": sum(1 for o in near if o["buy_side"]),
                            "premium": float(sum(o["premium"] or 0 for o in near)),
                            "span_min": int((max(ts) - min(ts)).total_seconds() // 60),
                            "first": min(ts).strftime("%H:%M"), "last": max(ts).strftime("%H:%M")}

    for r in rows:
        r["score"] = score_print(r, names_out.get(r["ticker"]) or {}, r["edge"])

    ranked = sorted([r for r in rows if r["score"]["is_play"]], key=lambda r: -r["score"]["total"])
    plays, seen = [], {}
    for r in ranked:
        key = (r["ticker"], r["direction"])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] == 1:
            plays.append(r)
    for r in rows:                                   # every print knows how many share its name and side
        r["score"]["siblings"] = len(groups[(r["ticker"], r["direction"])]) - 1

    import os
    cal_pulled = datetime.fromtimestamp(os.path.getmtime(EARNINGS)).astimezone().isoformat(timespec="minutes") if EARNINGS.is_file() else None
    stamps.update({
        "badge_filled": filled or None,
        "cache_gap": [d.strftime("%Y-%m-%d") for d in pd.bdate_range(cached_files[-1].stem, settled)][1:] or None,
        "built": now_et().isoformat(timespec="seconds"), "live": bool(live), "asof": asof, "settled": settled_session,
        "profiles": max([((nb.get("profile") or {}).get("minutes_asof") or "") for nb in names_out.values()] or [""]) or None,
        "vol_gauge": vol_stamp, "news": news_stamp,
        "calendar_pulled": cal_pulled, "calendar_age_days": (int((now_et().tz_localize(None) - pd.Timestamp(cal_pulled).tz_localize(None)).days) if cal_pulled else None),
        "panel_month": panel_ranks().attrs["month"] if panel_ranks() is not None else None,
        "guidance_last": guid["session"].max().strftime("%Y-%m-%d") if len(guid) else None,
    })
    tp = tape(settled_session, spy, counts)
    tp["tharp"] = tharp_block(tharp.get("SPY"))      # the market's own type, the overlay's baseline
    stamps["model_date"], stamps["vix_date"] = tp["model_date"], tp["vix_date"]
    return _clean({
        "generated": now_et().isoformat(timespec="seconds"),
        "asof": asof, "settled": settled_session, "live": bool(live),
        "window": [first, asof], "n_sessions": len(window) + (1 if extra is not None else 0),
        "screen": {**SCREEN, "exclude_trade_types": list(EXCLUDE_TRADE_TYPES),
                   "population": "vendor isGoldenSweep badge (what the alerter runs), less COB multi-leg routing"},
        "params": {"at_edge_atr": AT_EDGE, "near_edge_atr": NEAR_EDGE, "invalidation_atr": INVALIDATION_ATR,
                   "composite_sessions": COMPOSITE_SESSIONS, "horizon": HORIZON, "weights": WEIGHTS, "top_plays": TOP_PLAYS},
        "tape": tp, "stamps": stamps,
        "tracker": tracker(sig, daily, live_spot), "track": {"sessions": TRACK_SESSIONS, "days": TRACK_DAYS},
        "plays": [r["id"] for r in plays[:TOP_PLAYS]],
        "prints": rows, "names": names_out, "lots": lots_block(asof, names_out, daily),
        "evidence": EVIDENCE,
        "sources": {
            "badge_flow": f"{first}..{asof} ({len(cached_files)} sessions cached" + (", today live)" if extra is not None else ")"),
            "vol_model": VOL_MODEL.relative_to(ROOT).as_posix(), "earnings": EARNINGS.relative_to(ROOT).as_posix(),
            "guidance": GUIDANCE.relative_to(ROOT).as_posix() if GUIDANCE.is_file() else None,
            "panel": (PANEL.relative_to(ROOT).as_posix() + f" (month {panel_ranks().attrs['month']}, {panel_ranks().attrs['n']} names)") if panel_ranks() is not None else None,
            "tearsheets": sorted({f.stem.split("_")[0] for f in FUNDAMENTALS.glob("*_*.json")}),
            "positions": POSITIONS.relative_to(ROOT).as_posix(),
        },
    })


def render(payload: dict) -> str:
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.read_text().replace("__DESK_DATA__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--asof", default=None, help="last session on the desk (default: last settled with badge flow)")
    ap.add_argument("--sessions", type=int, default=3, help="sessions of prints to carry")
    ap.add_argument("--no-minutes", action="store_true", help="skip the 1-minute pulls; no profiles, no edges")
    ap.add_argument("--names", nargs="*", default=None, help="restrict to these tickers")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--live", action="store_true", help="add today's tape, live spots and the developing profile")
    ap.add_argument("--slow-ttl", type=float, default=SLOW_TTL_MIN, help="minutes before the vol gauge and news are re-pulled")
    a = ap.parse_args()
    payload = build(a.asof, a.sessions, minutes=not a.no_minutes, names=a.names, live=a.live, slow_ttl=a.slow_ttl)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "desk.json").write_text(json.dumps(payload, separators=(",", ":")))
    if TEMPLATE.is_file():
        (out / "index.html").write_text(render(payload))
        print(f"wrote {out / 'index.html'}", file=sys.stderr)
    else:
        print(f"no template at {TEMPLATE}; wrote the payload only", file=sys.stderr)
    print(f"wrote {out / 'desk.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
