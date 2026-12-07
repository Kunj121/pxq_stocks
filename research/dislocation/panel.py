"""The calibration panel — every liquid name, every session, attributed.

`research/fundamentals/attribution.py` already answers *why* one name moved. It
cannot answer the second question, which is the one that costs money: **is a
drop of this size, of this composition, usually followed by a bounce?** That
needs the same decomposition run across the whole universe for a decade, with
the forward return attached. This module builds that panel.

Three decisions make the panel usable as evidence rather than as a plausible
backtest.

**Betas are fitted strictly before the day they attribute.** Every window ends
at `t-1`, so the day being decomposed is out of sample. The reasoning is the one
in `attribution.py`: fit beta over the same day whose move you are explaining
and a name that fell 20% on its own news gets a beta that absorbs the fall, and
the idiosyncratic term — the whole object of interest — collapses toward zero.

**The fit is a joint two-factor OLS; the orthogonal split is presentation.**
Market and sector contributions are reported as

    market_part = (b_market + b_sector * gamma) * r_market
    sector_part =  b_sector * (r_sector - gamma * r_market)

which is algebraically the raw `b_market * r_market + b_sector * r_sector`,
re-grouped so the market term is the *total* market effect and the sector term
is strictly the sector's excess over it. Orthogonalising the regressors first
and then fitting would be equivalent only if gamma were re-estimated inside each
window; fitting jointly and re-grouping afterwards is exact without that care.

**Forward returns are recorded from two entry points.** `fwd_*` enters at the
formation close — the realistic live use, where the signal and the entry price
are the same print — and `fwd1_*` skips a session. The skip-1 control is not
decoration: it removed three quarters of the apparent reversal in
`../straddle_reversal/straddle_reversal.md`. An effect that lives only in the
`fwd_*` column is bid-ask bounce, not reversion, and the base-rate tables report
the pair side by side so that cannot be hidden.

Everything reads the on-disk Alpaca cache (`adjustment="all"`), so a build is
offline and takes a couple of minutes. The cache carries delisted names — SIVB,
ATVI and TWTR are all present — so the panel is not survivorship-filtered. It is
not perfectly clean either: a handful of deregistered tickers (FRC) never made
Alpaca's inactive list at all, which `README.md` records as a known limit.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "alpaca_cache" / "stocks" / "1Day" / "sip_all"
PANEL_MONTHLY = ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet"
SSGA = ROOT / "data" / "fundamental_ls" / "gics_ssga.parquet"
OUT = ROOT / "data" / "dislocation"

log = logging.getLogger(__name__)

MARKET = "SPY"

#: GICS sector -> sector SPDR. The SSGA holdings files are the exact S&P 500
#: sector definitions (`gics-from-sector-spdr-holdings`), so this mapping is the
#: inverse of how `gics_sector` was built and introduces no new assumption.
SECTOR_ETF = {
    "Information Technology": "XLK", "Health Care": "XLV", "Financials": "XLF",
    "Consumer Discretionary": "XLY", "Consumer Staples": "XLP", "Energy": "XLE",
    "Utilities": "XLU", "Industrials": "XLI", "Materials": "XLB",
    "Communication Services": "XLC", "Real Estate": "XLRE",
}

#: Rolling beta window, matching `fundamentals/attribution.py` and
#: `sweep_events/spy_betas.py` so a beta here and a hedge sized there agree.
ESTIMATION = 120

#: Scale window for the cumulative-residual z. The denominator is the sd of
#: overlapping `w`-session residual sums measured over this many sessions, not
#: `resid_sd * sqrt(w)`: daily residuals are not independent, and the sqrt rule
#: understates the spread of the sum it is supposed to normalise.
SCALE_WINDOW = 252

#: Extension windows, in sessions. 20 matches the `|z20| > 1` cut that
#: `../sweep_events/FADE.md` found to be the live conditioner, 5 is "this week".
#:
#: **1 is the single-session drop, and it is the question "why is this name down
#: *today*" actually asks.** The first build of this module omitted it, and that
#: was a design error rather than an omission of detail: a name that falls 3% on
#: its own account in one session reads as roughly +0.0 on `z_idio20`, because a
#: 20-session window averages one day away. The 5- and 20-day cuts answer
#: "has this name been bleeding"; only `z_idio1` answers "did it just gap".
EXT_WINDOWS = (1, 5, 20)

#: Forward horizons, in sessions.
HORIZONS = (1, 5, 10, 21)

#: Formation-day filters, both on the *unadjusted* scale the screen would see.
MIN_PRICE = 5.0
MIN_DOLLAR_VOLUME = 5e6


# -- cache ------------------------------------------------------------------- #

def cached_symbols() -> set[str]:
    return {p.name[:-7] for p in CACHE.glob("*.csv.gz")}


def refresh(symbols: list[str], start: str = "2016-01-01") -> None:
    """Top up the on-disk cache for `symbols` through the last settled session.

    The only part of this module that touches the network. The cache is keyed by
    feed and adjustment, so `adjustment="all"` writes the same `sip_all` files
    `load_closes` reads — the live screen stays one call away from current
    without a second copy of the data.
    """
    from backtest.data import load_bars

    end = pd.Timestamp.now(tz="America/New_York").date().isoformat()
    load_bars(symbols, start, end, timeframe="1Day", adjustment="all")


def load_closes(symbols: list[str]) -> pd.DataFrame:
    """Adjusted closes, `date x symbol`, straight off the on-disk cache.

    Bars are read rather than fetched: a panel build touches ~2,000 symbols and
    the network lane would take hours for data already sitting on disk. Stamps
    are UTC in the cache and are normalised to tz-naive session dates, which is
    what the monthly membership table is keyed on.
    """
    have = cached_symbols()
    cols = {}
    for sym in symbols:
        if sym not in have:
            continue
        frame = pd.read_csv(CACHE / f"{sym}.csv.gz", usecols=["timestamp", "close"])
        idx = pd.to_datetime(frame.timestamp, utc=True).dt.tz_convert(
            "America/New_York").dt.tz_localize(None).dt.normalize()
        cols[sym] = pd.Series(frame.close.to_numpy(), index=idx).groupby(level=0).last()
    if not cols:
        raise FileNotFoundError(f"no cached daily bars for any of {symbols[:5]}...")
    return pd.DataFrame(cols).sort_index()


# -- universe ---------------------------------------------------------------- #

def sp500_members() -> set[str]:
    """The S&P 500, from the SSGA sector-SPDR holdings files.

    The eleven XLx holdings files partition the index exactly, so their union is
    the membership list (`gics-from-sector-spdr-holdings`). 503 tickers.

    **This is one snapshot, not a point-in-time series.** The files carry a
    single `asof` date — currently 2026-10-19 — and applying it back to 2016
    means testing on the names that are in the index *today*. The bias has a
    direction and it is worth being explicit about: a name that fell 40% and
    never recovered was dropped from the index and is therefore absent from the
    sample, while the names that fell and came back are all present. That
    **inflates** measured mean reversion. Any reversion found on this universe
    is an upper bound; an absence of reversion is the stronger result, because
    the bias was working in its favour.
    """
    frame = pd.read_parquet(SSGA, columns=["ticker"])
    return {str(t).strip().upper() for t in frame.ticker.dropna()}


def sp500_universe() -> tuple[pd.DataFrame, pd.Series]:
    """The S&P 500 as the universe, with sectors straight from the SSGA files.

    This deliberately bypasses the `is_member` flag that `membership` uses.
    `is_member` is the fundamentals long/short's screen and it requires a matched
    CIK and a recent filing on top of liquidity, which costs 31 index names
    including META, CMCSA, EL, STZ, LEN and SPG — share-class and filer-matching
    artefacts, not liquidity judgements. Index membership is a far stronger
    liquidity screen than a $5 price and $5M of volume, so no further floor is
    applied and the full list is admitted.

    `market_cap` is merged in as *data* rather than as a filter, because the
    top-50 cut needs it to rank. Five names carry no market cap (CBOE, CPT, ESS,
    IVZ, NTRS); all five are Financials or Real Estate, so none of them can
    reach a mega-cap cut, and the top-50 universe is unaffected.
    """
    members = sp500_members()
    ssga = pd.read_parquet(SSGA, columns=["ticker", "gics_sector"])
    ssga["ticker"] = ssga.ticker.str.strip().str.upper()
    sector = ssga.dropna(subset=["gics_sector"]).set_index("ticker").gics_sector
    sector = sector[~sector.index.duplicated()]

    panel = pd.read_parquet(PANEL_MONTHLY, columns=["market_cap"])
    keep = panel[panel.index.get_level_values("symbol").isin(members)]
    return keep.reset_index(), sector


def membership() -> tuple[pd.DataFrame, pd.Series]:
    """Point-in-time formation filter, and one sector per symbol.

    `is_member` from `data/fundamental_ls/panel_monthly.parquet` is the liquid
    common-stock universe (~2,200 names). It is *not* narrowed with `in_model`:
    that flag drops Financials, Real Estate and Utilities for the fundamentals
    long/short (`model-universe-excludes-financials-re-utilities`), a decision
    about accounting comparability that has no bearing on whether a selloff
    reverts. All eleven sectors stay in, and the base-rate tables split by
    sector so the question can be asked rather than assumed.

    Sector is assigned once per symbol, as its modal `gics_sector`, instead of
    point-in-time. Reclassifications are rare and the term it feeds is a sector
    *beta*; carrying a monthly sector through the rolling pass would mean
    re-cutting every window at each change for an effect far below the noise.
    """
    cols = ["gics_sector", "is_member", "price", "dollar_volume_63d", "market_cap"]
    panel = pd.read_parquet(PANEL_MONTHLY, columns=cols)
    panel = panel[panel.is_member.fillna(False)]

    sector = (panel.gics_sector.dropna().groupby(level="symbol")
              .agg(lambda s: s.value_counts().idxmax()))
    keep = panel[(panel.price >= MIN_PRICE)
                 & (panel.dollar_volume_63d >= MIN_DOLLAR_VOLUME)]
    return keep[["market_cap"]].reset_index(), sector


# -- rolling attribution ----------------------------------------------------- #

def _rolling_sums(a: np.ndarray, w: int) -> np.ndarray:
    """Sum of `a` over the `w` entries ending at `t-1`, aligned to `t`.

    NaN before enough history. Cumulative sums rather than `pandas.rolling`:
    the panel runs this eight times per symbol over 2,700 sessions and the
    cumsum form is two orders of magnitude faster.
    """
    cs = np.concatenate([[0.0], np.cumsum(a)])
    out = np.full(len(a), np.nan)
    if len(a) > w:
        out[w:] = cs[w:-1] - cs[:-w - 1]
    return out


def attribute(y: np.ndarray, x1: np.ndarray, x2: np.ndarray,
              w: int = ESTIMATION) -> dict[str, np.ndarray]:
    """Rolling two-factor decomposition of `y` on market `x1` and sector `x2`.

    Every output at index `t` uses only indices `< t`. Returns the betas, the
    orthogonalised market and sector contributions for day `t`, the day's
    residual and the fit's residual sd.
    """
    n = len(y)
    S = {k: _rolling_sums(v, w) for k, v in {
        "y": y, "1": x1, "2": x2, "yy": y * y, "11": x1 * x1, "22": x2 * x2,
        "12": x1 * x2, "y1": y * x1, "y2": y * x2}.items()}
    my, m1, m2 = S["y"] / w, S["1"] / w, S["2"] / w
    c11 = S["11"] - w * m1 * m1
    c22 = S["22"] - w * m2 * m2
    c12 = S["12"] - w * m1 * m2
    cy1 = S["y1"] - w * my * m1
    cy2 = S["y2"] - w * my * m2
    cyy = S["yy"] - w * my * my

    det = c11 * c22 - c12 * c12
    with np.errstate(divide="ignore", invalid="ignore"):
        bad = ~np.isfinite(det) | (np.abs(det) < 1e-18)
        det = np.where(bad, np.nan, det)
        b1 = (c22 * cy1 - c12 * cy2) / det
        b2 = (c11 * cy2 - c12 * cy1) / det
        gamma = np.where(c11 > 0, c12 / c11, np.nan)
        rss = np.maximum(cyy - b1 * cy1 - b2 * cy2, 0.0)
        resid_sd = np.sqrt(rss / max(w - 3, 1))
        r2 = np.where(cyy > 0, 1.0 - rss / cyy, np.nan)
    alpha = my - b1 * m1 - b2 * m2
    fitted = alpha + b1 * x1 + b2 * x2
    beta_market = b1 + b2 * gamma
    return {
        "beta_market": beta_market, "beta_sector": b2, "gamma": gamma,
        "alpha": alpha, "resid_sd": resid_sd, "r2": r2,
        "market_part": beta_market * x1,
        "sector_part": b2 * (x2 - gamma * x1),
        "resid": np.where(np.isfinite(fitted), y - fitted, np.nan),
    }


def _z(cum: np.ndarray, w: int) -> np.ndarray:
    """Standardise a `w`-session sum by the spread of its own recent history.

    The scale uses sums ending at `t-1` only, so the day being scored does not
    set its own denominator. Overlapping sums are correlated, which inflates the
    estimate's own variance but not its centre — acceptable for a scale.
    """
    s = pd.Series(cum)
    sd = s.shift(1).rolling(SCALE_WINDOW, min_periods=SCALE_WINDOW // 2).std()
    return (cum / sd.to_numpy()).astype(float)


def symbol_rows(sym: str, closes: pd.DataFrame, sector: str) -> pd.DataFrame:
    """One symbol's panel rows: attribution, extension z-scores, forward returns."""
    etf = SECTOR_ETF.get(sector, MARKET)
    cols = [c for c in dict.fromkeys([sym, MARKET, etf]) if c in closes]
    frame = closes[cols].dropna()
    if len(frame) < ESTIMATION + max(EXT_WINDOWS) + SCALE_WINDOW // 2:
        return pd.DataFrame()

    # Drop the first row rather than seeding its return at zero: a fabricated
    # flat day would enter 120 estimation windows as real data.
    rets = np.log(frame).diff().iloc[1:]
    frame = frame.iloc[1:]
    y = rets[sym].to_numpy(copy=True)
    x1 = rets[MARKET].to_numpy(copy=True)
    x2 = rets[etf].to_numpy(copy=True) if etf != MARKET else np.zeros(len(y))

    fit = attribute(y, x1, x2)
    out = pd.DataFrame({"date": frame.index, "symbol": sym, "sector": sector,
                        "peer": etf, "close": frame[sym].to_numpy(),
                        "r": y, **fit})

    # Extension: cumulative total and idiosyncratic moves, each standardised by
    # the spread of its own w-session sums. `z_idio` is the headline — it is the
    # part of the drawdown the market and the sector do not account for.
    for w in EXT_WINDOWS:
        cum_r = pd.Series(y).rolling(w).sum().to_numpy()
        cum_i = pd.Series(fit["resid"]).rolling(w).sum().to_numpy()
        out[f"cum_r{w}"] = np.expm1(cum_r) * 100
        out[f"cum_idio{w}"] = np.expm1(cum_i) * 100
        out[f"z_tot{w}"] = _z(cum_r, w)
        out[f"z_idio{w}"] = _z(cum_i, w)
        with np.errstate(divide="ignore", invalid="ignore"):
            out[f"idio_share{w}"] = np.where(np.abs(cum_r) > 1e-4,
                                             cum_i / cum_r, np.nan)

    # Forward log returns from the formation close, and from one session later.
    logc = np.log(frame[sym].to_numpy())
    logm = np.log(frame[MARKET].to_numpy())
    for h in HORIZONS:
        fwd = np.full(len(logc), np.nan)
        fwd[:-h] = logc[h:] - logc[:-h]
        fwd_m = np.full(len(logm), np.nan)
        fwd_m[:-h] = logm[h:] - logm[:-h]
        out[f"fwd{h}"] = np.expm1(fwd) * 100
        out[f"fwd{h}_mkt"] = np.expm1(fwd_m) * 100
        skip = np.full(len(logc), np.nan)
        skip[:-h - 1] = logc[h + 1:] - logc[1:-h]
        out[f"fwd1_{h}"] = np.expm1(skip) * 100
        skip_m = np.full(len(logm), np.nan)
        skip_m[:-h - 1] = logm[h + 1:] - logm[1:-h]
        out[f"fwd1_{h}_mkt"] = np.expm1(skip_m) * 100
    return out


# -- build ------------------------------------------------------------------- #

def build(limit: int | None = None, write: bool = True,
          universe: str = "sp500") -> pd.DataFrame:
    """Build the panel and write it to parquet.

    `universe="sp500"` is the default: index members only, which is the sample
    the model is calibrated on. `"broad"` is the original ~2,000-name liquid
    universe, kept because it is the only way to check whether a result is a
    property of the market or of the mega-cap corner of it.
    """
    keep, sector = (sp500_universe() if universe == "sp500" else membership())
    symbols = sorted(set(keep.symbol) & cached_symbols() & set(sector.index))
    if limit:
        symbols = symbols[:limit]
    log.info("panel: %d symbols", len(symbols))

    factors = load_closes([MARKET] + sorted(set(SECTOR_ETF.values())))
    rows = []
    for i, sym in enumerate(symbols, 1):
        try:
            # Left join, never inner: XLC only lists from 2018-06, and an inner
            # join against the whole factor block would truncate every symbol in
            # the panel to the youngest ETF's history. `symbol_rows` drops NaN
            # over the two columns it actually uses.
            closes = load_closes([sym]).join(factors, how="left")
        except FileNotFoundError:
            continue
        frame = symbol_rows(sym, closes, sector[sym])
        if not frame.empty:
            rows.append(frame)
        if i % 250 == 0:
            log.info("  %d/%d", i, len(symbols))

    panel = pd.concat(rows, ignore_index=True)

    # Attach the market cap known at the *previous* month end. On the broad
    # universe this doubles as the formation filter — a row survives only if the
    # symbol cleared the price and dollar-volume screens then — while on the
    # S&P 500 universe membership is the screen and the merge only carries the
    # cap across for the size cuts, so a missing cap must not drop the row.
    keep = keep.assign(
        month_end=pd.to_datetime(keep.month_end).astype("datetime64[ns]"))
    panel["date"] = panel.date.astype("datetime64[ns]")
    panel = pd.merge_asof(
        panel.sort_values("date"), keep.sort_values("month_end"),
        left_on="date", right_on="month_end", by="symbol",
        tolerance=pd.Timedelta(days=45), direction="backward")
    if universe != "sp500":
        panel = panel[panel.month_end.notna()]
    panel = panel.drop(columns=["month_end"])


    if write:
        OUT.mkdir(parents=True, exist_ok=True)
        panel.to_parquet(OUT / "panel.parquet", index=False)
        log.info("wrote %s (%d rows)", OUT / "panel.parquet", len(panel))
    return panel


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(prog="python -m research.dislocation.panel")
    ap.add_argument("--universe", choices=("sp500", "broad"), default="sp500")
    build(universe=ap.parse_args().universe)
