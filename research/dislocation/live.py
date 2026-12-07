"""One name, right now: why it is down, how unusual that is, and what to do.

The report answers three questions in order, and refuses to answer the third
without the first two.

**Why is it down.** The same rolling two-factor decomposition the panel was
built on, so the number on screen and the number the base rates were calibrated
from come out of one function (`panel.symbol_rows`). A drop that is market and
sector is not a dislocation — it is the name doing what its beta said it would,
and there is no company-specific story to find.

**How unusual is the drop.** Two z-scores, and they mean different things. The
*own* z standardises the cumulative idiosyncratic return — the part the factors
do not explain — against the spread of its own recent history, so it answers
"how strange is this for this name". The *total* z does the same to the raw
move, and is the `|z20| > 1` extension cut `../sweep_events/FADE.md` identified.
Both are relative to the name's own distribution, so a 6% fall in a 60-vol name
and a 2% fall in a 15-vol name can be compared.

**Whether to enter.** Quoted, not invented. The bucket this name is in today is
looked up in `data/dislocation/base_rates.parquet` and the measured mean,
t-statistic and hit rate are printed with the cost subtracted. Where the
measured edge does not clear the cost, the report says so, and that is the
common case — the prior from the repo's own work is that extension-conditional
reversion is real in sign and roughly +0.7% over five sessions, which pays in
shares and does not pay in options (`fade-settled-no`).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import base_rates as B, panel as P

ROOT = Path(__file__).resolve().parents[2]
EARNINGS = ROOT / "data" / "earnings_dates.parquet"

#: Attribution windows for the live report, in sessions. `1d` is there for the
#: intraday case: when a name is down today the first question is how much of
#: *today* is the market, and a 5-session window buries that.
WINDOWS = {"1d": 1, "5d": 5, "20d": 20, "63d": 63}

#: Horizon the entry verdict is quoted at, and the entry convention. `t1` is the
#: skip-a-session measurement: it is the honest one, and it is also what a
#: next-morning order actually gets.
VERDICT_H = 5
VERDICT_ENTRY = "t1"


def sector_of(ticker: str) -> str:
    """GICS sector: the SSGA holdings for an index member, else the SIC-inferred
    sector from the monthly panel.

    An unmapped name falls back to SPY as its own peer, which collapses the
    model to one factor and zeroes the sector term rather than inventing one.
    """
    ticker = ticker.upper()
    ssga = pd.read_parquet(P.SSGA, columns=["ticker", "gics_sector"])
    hit = ssga[ssga.ticker.str.strip().str.upper() == ticker]
    if len(hit) and pd.notna(hit.gics_sector.iloc[0]):
        return str(hit.gics_sector.iloc[0])
    try:
        col = pd.read_parquet(P.PANEL_MONTHLY, columns=["gics_sector"])
        s = col.xs(ticker, level="symbol", drop_level=True).gics_sector.dropna()
    except (FileNotFoundError, KeyError):
        return ""
    return str(s.value_counts().idxmax()) if len(s) else ""


def universe_of(ticker: str) -> tuple[str | None, str]:
    """Which calibration universe this name belongs to, and a note for the user.

    The base rates are measured on index members excluding Financials, and
    separately on the 50 largest of those. A name outside that set has no
    calibrated row, and the report says so rather than quoting a number from a
    population the name is not in.
    """
    ticker = ticker.upper()
    if ticker not in P.sp500_members():
        return None, "not an S&P 500 member — the base rates do not cover it"
    if sector_of(ticker) in B.DROP_SECTORS:
        return None, ("a Financials name — held out of the model universe, "
                      "so no base rate applies")
    try:
        panel = B.load(columns=["date", "symbol", "sector", "market_cap"])
    except FileNotFoundError:
        return "sp500_ex_fin", ""
    last = B.restrict(panel[panel.date == panel.date.max()], top_n=B.TOP_N)
    if ticker in set(last.symbol):
        return "sp50_ex_fin", f"in the top {B.TOP_N} by market cap"
    return "sp500_ex_fin", f"S&P 500 ex-Financials, outside the top {B.TOP_N}"


def earnings_flag(ticker: str, asof: pd.Timestamp) -> dict | None:
    """Nearest known earnings date, if the table happens to cover the window.

    A warning only. The table spans 2025-10 onward, so it cannot condition the
    base rates — see `base_rates`. It still matters for a live decision: a drop
    into or out of a print is a repricing on new information, which is the case
    where mean reversion has the weakest claim.
    """
    if not EARNINGS.exists():
        return None
    frame = pd.read_parquet(EARNINGS, columns=["symbol", "date", "timing"])
    frame = frame[frame.symbol == ticker.upper()]
    if frame.empty:
        return None
    days = (frame.date - asof).dt.days
    near = days.abs().idxmin()
    return {"date": str(frame.date[near].date()), "days_away": int(days[near]),
            "timing": frame.timing[near]}


def snapshot(ticker: str, fetch: bool = True,
             live_prices: dict[str, float] | None = None) -> dict:
    """Attribution, extension z-scores and the quoted base rate for one name.

    `live_prices` scores an intraday or hypothetical entry: pass the candidate
    price for `ticker` together with the *current* prices of SPY and the sector
    ETF, and one extra session is appended to the close series before the
    rolling fit runs. Nothing about the method changes — the betas still come
    from windows ending the prior settled session, which is what they would be
    on a real next-day bar — so the z-scores answer "where would this name sit
    if it printed here" rather than being extrapolated.

    All three prices are required together. Supplying a price for the stock and
    letting the factors stay at yesterday's close would attribute the whole
    intraday move to the company, inventing an idiosyncratic drop out of a
    market-wide one.
    """
    ticker = ticker.upper()
    sector = sector_of(ticker)
    etf = P.SECTOR_ETF.get(sector, P.MARKET)
    factors = [P.MARKET] + ([etf] if etf != P.MARKET else [])
    if fetch:
        P.refresh([ticker] + factors)

    closes = P.load_closes([ticker]).join(P.load_closes(factors), how="left")
    if live_prices:
        missing = {ticker, *factors} - set(live_prices)
        if missing:
            raise ValueError(
                f"live_prices needs a price for every series; missing {missing}")
        stamp = pd.Timestamp.now(tz="America/New_York").normalize().tz_localize(None)
        if stamp <= closes.index[-1]:
            stamp = closes.index[-1] + pd.Timedelta(days=1)
        closes.loc[stamp] = [live_prices[c] for c in closes.columns]
        closes = closes.sort_index()
    rows = P.symbol_rows(ticker, closes, sector)
    if rows.empty:
        raise ValueError(f"not enough history for {ticker} to fit a rolling beta")

    last = rows.iloc[-1]
    asof = pd.Timestamp(last.date)
    out = {"ticker": ticker, "asof": str(asof.date()), "close": float(last.close),
           "hypothetical": bool(live_prices),
           "sector": sector or "unmapped", "peer": etf,
           "beta_market": float(last.beta_market),
           "beta_sector": None if etf == P.MARKET else float(last.beta_sector),
           "r2": float(last.r2), "sessions": int(len(rows)),
           "windows": {}, "z": {}, "earnings": earnings_flag(ticker, asof)}
    out["universe"], out["universe_note"] = universe_of(ticker)

    for label, w in WINDOWS.items():
        tail = rows.iloc[-w:]
        total = float(tail.r.sum())
        market = float(tail.market_part.sum())
        sec = float(tail.sector_part.sum())
        idio = total - market - sec
        # Scale all three log contributions by the one factor that turns the log
        # total into a simple return, so the parts still sum to the headline.
        scale = (np.expm1(total) / total) if abs(total) > 1e-9 else 1.0
        out["windows"][label] = {
            "sessions": w,
            "total_pct": float(np.expm1(total) * 100),
            "market_pct": float(market * scale * 100),
            "sector_pct": float(sec * scale * 100),
            "idio_pct": float(idio * scale * 100),
            "idio_share": (float(idio / total) if abs(np.expm1(total) * 100) >= 1.0
                           else None),
        }

    for field in ("z_idio1", "z_idio5", "z_idio20",
                  "z_tot1", "z_tot5", "z_tot20"):
        out["z"][field] = (float(last[field]) if np.isfinite(last[field])
                           else None)
    out["idio_share20"] = (float(last.idio_share20)
                           if np.isfinite(last.idio_share20) else None)
    out["verdict"] = quote(out)
    return out


def quote(snap: dict, h: int = VERDICT_H, entry: str = VERDICT_ENTRY) -> dict:
    """Look this name's buckets up in the calibration grid and quote them.

    Returns one entry per cut, each carrying the measured excess mean, the
    Newey-West t, the hit rate and the mean net of the stock round trip. No
    threshold is applied here beyond reporting whether `net_pct` is positive:
    the table decides, and where the table has nothing the report says nothing.
    """
    path = B.OUT_DATA / "base_rates.parquet"
    if not path.exists():
        return {"available": False,
                "reason": "run `python -m research.dislocation.base_rates` first"}
    universe = snap.get("universe")
    if universe is None:
        return {"available": False,
                "reason": snap.get("universe_note", "outside the model universe")}
    grid = pd.read_parquet(path)
    grid = grid[(grid.h == h) & (grid.entry == entry) & (grid.benchmark == "xs")
                & (grid.universe == universe)]

    def bucket_for(field: str) -> str | None:
        v = snap["z"].get(field)
        if v is None:
            return None
        # `right=True` to match `pandas.cut`, which the grid was bucketed with:
        # its intervals are (a, b], so a value sitting exactly on a bin edge
        # belongs to the bucket *below* it. The default left-closed digitize
        # would quote the neighbouring row for every exact boundary.
        idx = int(np.digitize([v], B.Z_BINS[1:-1], right=True)[0])
        return B.Z_LABELS[idx]

    quotes = {}
    for cut, field in (("z_idio1", "z_idio1"), ("z_idio5", "z_idio5"),
                       ("z_idio20", "z_idio20"), ("z_tot20", "z_tot20")):
        bucket = bucket_for(field)
        hit = grid[(grid.cut == cut) & (grid.bucket == bucket)]
        if bucket and len(hit):
            r = hit.iloc[0]
            quotes[cut] = {"bucket": bucket, "n": int(r.n), "days": int(r.days),
                           "mean_pct": float(r.mean_pct), "t": float(r.t),
                           "hit_rate": float(r.hit_rate),
                           "net_pct": float(r.net_pct)}

    share = snap.get("idio_share20")
    if snap["z"].get("z_tot20") is not None and snap["z"]["z_tot20"] <= -1.25 \
            and share is not None:
        label = pd.cut([share], bins=[-np.inf, 0.25, 0.6, 1.0, np.inf],
                       labels=["beta (<25% own)", "mixed (25-60%)",
                               "mostly own (60-100%)", "overshoot (>100%)"])[0]
        hit = grid[(grid.cut == "composition") & (grid.bucket == label)]
        if len(hit):
            r = hit.iloc[0]
            quotes["composition"] = {
                "bucket": str(label), "n": int(r.n), "days": int(r.days),
                "mean_pct": float(r.mean_pct), "t": float(r.t),
                "hit_rate": float(r.hit_rate), "net_pct": float(r.net_pct)}
    return {"available": True, "h": h, "entry": entry, "universe": universe,
            "cost_pct": B.STOCK_COST_PCT, "cuts": quotes}


def level_for_z(ticker: str, target_z: float, market: float, peer: float,
                field: str = "z_idio20", fetch: bool = False) -> float | None:
    """The price at which `field` would reach `target_z`, holding factors fixed.

    The inverse of the report, and the more useful direction when a name is not
    yet stretched: rather than asking whether today's level is unusual, it says
    what level *would* be. Bisection on `snapshot`, which keeps the answer
    consistent with the published z by construction instead of re-deriving the
    scale analytically and drifting from it.

    Returns `None` if the target is not reachable inside a 60% drawdown, which
    is the point at which a price path stops being a dislocation and starts
    being a different company.
    """
    etf = P.SECTOR_ETF.get(sector_of(ticker), P.MARKET)

    def z_at(price: float) -> float:
        prices = {ticker.upper(): price, P.MARKET: market}
        if etf != P.MARKET:
            prices[etf] = peer
        return snapshot(ticker, fetch=False, live_prices=prices)["z"][field]

    if fetch:
        P.refresh([ticker, P.MARKET] + ([etf] if etf != P.MARKET else []))
    hi = snapshot(ticker, fetch=False)["close"]
    lo = hi * 0.4
    if z_at(lo) > target_z:
        return None
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if z_at(mid) < target_z:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0
