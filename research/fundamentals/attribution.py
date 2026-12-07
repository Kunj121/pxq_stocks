"""Why the stock moved — return attribution against market and sector.

A fundamental verdict is worthless next to a price move nobody has explained.
But most of a single stock's move usually is not about the stock: it is the
market, and then its sector. So every window is split three ways

    total = market beta x market return
          + sector beta x sector return (orthogonalised)
          + idiosyncratic

and only the third term needs a company-specific story. **A move that is all
beta is a non-event** — it says the name did what its risk profile implied, and
the engine says so rather than inventing a narrative for it.

Three things make this an honest decomposition rather than a plausible-looking
one:

**Betas are rolling and strictly out of sample.** Each day's contribution uses
betas fitted on the `ESTIMATION_SESSIONS` ending the *previous* session. Fitting
beta over the same days whose move you are attributing is circular — a stock
that jumped 20% on its own news gets a beta absorbing that jump, and the
idiosyncratic term it should have produced collapses toward zero.

A single beta fitted once before the window fails differently, and badly, on long
windows: applied to a whole year it is 18 months stale by the end, and the
sector and idiosyncratic terms blow up in opposite directions to reconcile
against the total. An early build of this module reported NVDA's 1-year move as
`market +28.1 + sector +45.7 + own -47.9` for a +25.9% total — arithmetically
fine, economically meaningless. Re-fitting daily keeps every term inside a range
the data can support.

**The sector factor is orthogonalised to the market.** SMH and SPY correlate
around 0.8, so a raw two-factor regression splits their shared variance
arbitrarily between the coefficients and the two contributions stop being
separately readable. Regressing the sector on the market first and keeping the
residual makes the market term the full market effect and the sector term
strictly the sector's *excess* over it — additive, and interpretable one at a
time. Where no sector ETF maps, the peer is SPY, its residual is identically
zero, and the sector term vanishes instead of double-counting the market.

**Alpha is not counted as explained.** The intercept is idiosyncratic drift, so
the idiosyncratic term is the residual *including* alpha: total minus the two
factor contributions. Folding alpha into "explained" would let a name with
persistent own-name drift read as pure beta.

Returns are logs so the daily terms sum to the window term without a
cross-product correction; the reported figures are converted back to percent.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

MARKET = "SPY"

#: Sessions in each rolling beta fit, matching `sweep_events/spy_betas.py` so a
#: beta here and a hedge sized there agree.
ESTIMATION_SESSIONS = 120
MIN_ESTIMATION_SESSIONS = 60

#: Attribution windows, in sessions. ~1 week, ~1 month, ~1 quarter, ~1 year.
WINDOWS = {"5d": 5, "1m": 21, "3m": 63, "1y": 252}

#: A residual this many standard deviations from zero is a stock-specific event
#: worth naming a cause for. The sd is the rolling fit's own residual sd, so the
#: bar widens in volatile regimes instead of flagging every day in a selloff.
EVENT_Z = 2.0

#: Below this absolute window return the market/sector/idio *shares* are not
#: reported: dividing near-offsetting components by a total near zero produces
#: percentages in the hundreds that mean nothing.
FLAT_THRESHOLD_PCT = 1.0


def load_closes(symbols: list[str], sessions: int) -> pd.DataFrame:
    """Adjusted daily closes for `symbols`, at least `sessions` rows deep.

    Alpaca only — the repo's historical lane. `adjustment="all"` matters here:
    on a split-unadjusted series a 10-for-1 split reads as a -90% idiosyncratic
    day and would dominate every residual in the window.
    """
    from backtest.data import load_bars

    end = pd.Timestamp.now(tz="America/New_York").normalize()
    start = (end - pd.Timedelta(days=int(sessions * 1.6))).date().isoformat()
    closes = load_bars(symbols, start, end.date().isoformat(),
                       timeframe="1Day", adjustment="all").field("close")
    return closes.dropna(how="all")


def _fit(y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, float, float]:
    """OLS with intercept -> (coefficients incl. intercept, residual sd, R^2)."""
    design = np.column_stack([np.ones(len(X)), X])
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ coef
    dof = max(len(y) - design.shape[1], 1)
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = (1.0 - float((resid ** 2).sum()) / ss_tot) if ss_tot > 0 else float("nan")
    return coef, float(np.sqrt((resid ** 2).sum() / dof)), r2


def rolling_fit(rets: pd.DataFrame, ticker: str, peer: str,
                span: int) -> pd.DataFrame:
    """Per-day betas, each fitted only on sessions strictly before that day.

    Returns a frame over the last `span` sessions carrying the market and sector
    betas, the orthogonalisation coefficient, the alpha, the fit's residual sd
    and R^2, plus that day's factor returns and the day's residual.
    """
    single = peer == MARKET or peer not in rets
    cols = [c for c in dict.fromkeys([ticker, MARKET] + ([] if single else [peer]))]
    frame = rets[cols].dropna()
    if len(frame) < ESTIMATION_SESSIONS + 2:
        return pd.DataFrame()

    span = min(span, len(frame) - ESTIMATION_SESSIONS)
    rows = []
    for pos in range(len(frame) - span, len(frame)):
        est = frame.iloc[max(0, pos - ESTIMATION_SESSIONS):pos]
        if len(est) < MIN_ESTIMATION_SESSIONS:
            continue
        mkt_e = est[MARKET].to_numpy()
        var_m = float(np.var(mkt_e, ddof=1))
        if not var_m > 0:
            continue
        if single:
            gamma, sec_e = 0.0, np.zeros(len(est))
        else:
            gamma = float(np.cov(mkt_e, est[peer].to_numpy(), ddof=1)[0, 1] / var_m)
            sec_e = est[peer].to_numpy() - gamma * mkt_e

        coef, sd, r2 = _fit(est[ticker].to_numpy(), np.column_stack([mkt_e, sec_e]))
        day = frame.iloc[pos]
        r_mkt = float(day[MARKET])
        r_sec = 0.0 if single else float(day[peer]) - gamma * r_mkt
        alpha, beta_m, beta_s = float(coef[0]), float(coef[1]), float(coef[2])
        rows.append({
            "date": frame.index[pos], "r_ticker": float(day[ticker]),
            "r_market": r_mkt, "r_sector": r_sec,
            "alpha": alpha, "beta_market": beta_m, "beta_sector": beta_s,
            "gamma": gamma, "resid_sd": sd, "r2": r2,
            "market_part": beta_m * r_mkt, "sector_part": beta_s * r_sec,
            "resid": float(day[ticker]) - (alpha + beta_m * r_mkt + beta_s * r_sec),
        })
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()


def decompose(ticker: str, peer: str, windows: dict[str, int] | None = None) -> dict:
    """Split each window's return into market, sector and idiosyncratic parts.

    `peer` is the sector ETF from `sources.peer_etf`. Passing `MARKET` as the
    peer is legal and collapses the model to a single factor.
    """
    windows = windows or WINDOWS
    ticker, peer = ticker.upper(), peer.upper()
    symbols = list(dict.fromkeys([ticker, MARKET, peer]))
    need = max(windows.values()) + ESTIMATION_SESSIONS + 10
    closes = load_closes(symbols, need)
    if ticker not in closes:
        raise ValueError(f"Alpaca served no bars for {ticker}")

    rets = np.log(closes).diff().dropna(how="all")
    single = peer == MARKET or peer not in rets
    fit = rolling_fit(rets, ticker, peer, span=max(windows.values()))

    out: dict = {"ticker": ticker, "peer": None if single else peer,
                 "market": MARKET, "sessions": int(len(rets)),
                 "asof": str(rets.index[-1].date()),
                 "estimation_sessions": ESTIMATION_SESSIONS,
                 "beta_market_latest": None, "beta_sector_latest": None,
                 "windows": {}, "events": []}
    if fit.empty:
        return out

    out["beta_market_latest"] = float(fit.beta_market.iloc[-1])
    out["beta_sector_latest"] = None if single else float(fit.beta_sector.iloc[-1])
    out["beta_market_range"] = [float(fit.beta_market.min()), float(fit.beta_market.max())]

    for label, w in windows.items():
        if len(fit) < w:
            continue
        tail = fit.iloc[-w:]
        total = float(tail.r_ticker.sum())
        market_part = float(tail.market_part.sum())
        sector_part = float(tail.sector_part.sum())
        idio = total - market_part - sector_part

        # Log contributions are additive; scale all three by the same factor
        # that turns the log total into a simple return so the parts still sum
        # to the headline number.
        scale = (np.expm1(total) / total) if abs(total) > 1e-9 else 1.0
        pct = lambda x: float(x * scale * 100)                        # noqa: E731

        entry = {
            "sessions": int(w),
            "total_pct": float(np.expm1(total) * 100),
            "market_pct": pct(market_part), "sector_pct": pct(sector_part),
            "idio_pct": pct(idio),
            "beta_market_mean": float(tail.beta_market.mean()),
            "beta_sector_mean": None if single else float(tail.beta_sector.mean()),
            "r2_mean": float(tail.r2.mean()),
            "market_move_pct": float(np.expm1(tail.r_market.sum()) * 100),
        }
        if abs(entry["total_pct"]) >= FLAT_THRESHOLD_PCT:
            explained = (market_part + sector_part) / total
            entry["explained_share"] = float(explained)
            entry["idio_share"] = float(idio / total)
            entry["verdict"] = _verdict(explained, entry["total_pct"],
                                        entry["market_pct"] + entry["sector_pct"])
        else:
            entry["explained_share"] = entry["idio_share"] = None
            entry["verdict"] = "flat — no move to explain"
        out["windows"][label] = entry

    z = fit.resid / fit.resid_sd.replace(0.0, np.nan)
    hits = fit.assign(z=z).dropna(subset=["z"])
    hits = hits[hits.z.abs() >= EVENT_Z].sort_values("z", key=lambda s: -s.abs())
    out["events"] = [{
        "date": str(i.date()),
        "move_pct": float(np.expm1(r.r_ticker) * 100),
        "idio_pct": float(np.expm1(r.resid) * 100),
        "z": float(r.z),
    } for i, r in hits.iterrows()]
    return out


#: Above this, the factors did not merely explain the move — they over-predicted
#: it, and the gap is the name lagging its own risk profile.
OVERSHOOT = 1.25


def _verdict(explained: float, total_pct: float, implied_pct: float) -> str:
    """One line on whether the move needs a company-specific explanation.

    The upper bound matters. An `explained_share` of 2.3 is not "pure beta": it
    means market and sector implied more than twice the delivered move, and the
    residual is a large *negative* own-name term. NVDA's 1-year window is the
    live example — SMH returned +89% against NVDA's +26%, so beta implied ~+60%
    and the name lagged its sector by 63 points. Reading that as "no stock story
    needed" would invert the most important thing on the page.
    """
    direction = "up" if total_pct > 0 else "down"
    if explained > OVERSHOOT:
        return (f"lagged its beta — market and sector implied {implied_pct:+.0f}%, "
                f"it delivered {total_pct:+.0f}%")
    if explained >= 0.8:
        return (f"beta — the {direction} move is what its risk profile implied, "
                "no stock story needed")
    if explained >= 0.5:
        return (f"mostly beta — the {direction} move is majority market/sector, "
                "with a modest own-name tilt")
    if explained >= 0.2:
        return f"mixed — market and sector explain a minority of the {direction} move"
    if explained >= -0.2:
        return f"idiosyncratic — the {direction} move is essentially all its own"
    return (f"against beta — the name moved {direction} while market and sector "
            "pulled the other way")
