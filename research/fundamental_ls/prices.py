"""Prices, splits and the monthly price table, all from Alpaca through ``backtest/``.

Two adjustment bases are needed and neither substitutes for the other:

``raw``
    Actual traded prices. The $5 screen, dollar volume and market cap live
    here — market cap pairs a raw price with a share count on the same split
    basis.
``all``
    Split- and dividend-adjusted, for the return series the backtest holds.

The split table (Alpaca corporate actions) is what moves a share count from the
basis it was filed on to the basis of a later price.
"""
from __future__ import annotations

import logging
import time
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

from backtest.client import AlpacaClient
from backtest.config import Settings, get_settings
from backtest.data import DataError, load_bars, load_calendar
from backtest.writers import read_frame, write_frame

log = logging.getLogger(__name__)

SPLIT_TYPES = "forward_split,reverse_split"
DOLLAR_VOLUME_WINDOW = 63
DOLLAR_VOLUME_MIN_DAYS = 40


def _naive_dates(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Market-time bar stamps -> tz-naive calendar dates."""
    idx = pd.DatetimeIndex(index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    return idx.normalize()


# -- bars ---------------------------------------------------------------------


def fetch_bars(
    symbols: Sequence[str], start: str, end: str, adjustment: str, *,
    batch: int = 50, progress_path: Path | None = None, settings: Settings | None = None,
) -> pd.DataFrame:
    """Pull daily bars into the Alpaca cache, resumably, in multi-symbol batches.

    Symbols already recorded in ``progress_path`` for this adjustment are
    skipped. Returns the progress table (``symbol, adjustment, rows, error``).
    """
    settings = settings or get_settings()
    done = pd.DataFrame(columns=["symbol", "adjustment", "rows", "error"])
    if progress_path and Path(progress_path).is_file():
        done = read_frame(progress_path)
    seen = set(done.loc[done["adjustment"] == adjustment, "symbol"])
    todo = [s for s in symbols if s not in seen]
    log.info("%s: %d of %d symbols to fetch", adjustment, len(todo), len(symbols))
    t0 = time.time()
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        counts, errors = _load_counts(chunk, start, end, adjustment, settings)
        rows = pd.DataFrame({"symbol": chunk, "adjustment": adjustment,
                             "rows": [int(counts.get(s, 0)) for s in chunk],
                             "error": [errors.get(s, "") for s in chunk]})
        done = pd.concat([done, rows], ignore_index=True)
        if progress_path:
            write_frame(done, progress_path, index=False)
        log.info("[%d/%d] %s  %d bars  %.1f min", min(i + batch, len(todo)), len(todo),
                 adjustment, int(rows["rows"].sum()), (time.time() - t0) / 60)
    return done


def _load_counts(chunk: Sequence[str], start: str, end: str, adjustment: str,
                 settings: Settings) -> tuple[dict[str, int], dict[str, str]]:
    """Bar counts per symbol for one batch; a rejected batch is retried one by one.

    Alpaca answers a batch containing one invalid symbol with a 400 for the
    whole request, so a single bad name must not record zero bars for the
    other forty-nine.
    """
    try:
        frame = load_bars(chunk, start, end, "1Day", adjustment=adjustment, settings=settings).frame
        return frame.groupby(level="symbol").size().to_dict(), {}
    except DataError:
        return {}, {}                       # every symbol in the chunk has no bars
    except Exception as exc:                # noqa: BLE001 - recorded, not raised
        if len(chunk) == 1:
            return {}, {chunk[0]: f"{type(exc).__name__}: {exc}"[:200]}
        log.warning("batch of %d rejected (%s); retrying one symbol at a time", len(chunk),
                    f"{type(exc).__name__}: {exc}"[:120])
    counts: dict[str, int] = {}
    errors: dict[str, str] = {}
    for symbol in chunk:
        c, e = _load_counts([symbol], start, end, adjustment, settings)
        counts.update(c)
        errors.update(e)
    return counts, errors


def load_daily(
    symbols: Sequence[str], start: str, end: str, adjustment: str, *,
    batch: int = 200, settings: Settings | None = None,
) -> dict[str, pd.DataFrame]:
    """Wide ``close`` and ``volume`` frames (date x symbol) from the cache.

    Goes through :func:`backtest.data.load_bars`, so anything missing from the
    cache is fetched; run :func:`fetch_bars` first for a large universe so the
    network work is resumable.
    """
    settings = settings or get_settings()
    closes, volumes = [], []
    for i in range(0, len(symbols), batch):
        chunk = list(symbols[i:i + batch])
        try:
            panel = load_bars(chunk, start, end, "1Day", adjustment=adjustment, settings=settings)
        except DataError:
            continue
        close, volume = panel.close, panel.volume
        close.index = _naive_dates(close.index)
        volume.index = _naive_dates(volume.index)
        closes.append(close)
        volumes.append(volume)
    if not closes:
        empty = pd.DataFrame(index=pd.DatetimeIndex([], name="date"))
        return {"close": empty, "volume": empty.copy()}
    close = pd.concat(closes, axis=1).sort_index()
    volume = pd.concat(volumes, axis=1).sort_index()
    close.index.name = volume.index.name = "date"
    return {"close": close, "volume": volume}


# -- calendar -----------------------------------------------------------------


def month_ends(start: str, end: str, *, client: AlpacaClient | None = None,
               settings: Settings | None = None) -> pd.DatetimeIndex:
    """The last session of each month between ``start`` and ``end``."""
    calendar = load_calendar(start, end, client=client, settings=settings)
    if calendar.empty:
        return pd.DatetimeIndex([], name="month_end")
    sessions = pd.DatetimeIndex(pd.to_datetime(calendar.index))
    sessions = sessions[sessions <= pd.Timestamp(end)]
    last = pd.Series(sessions, index=sessions).groupby([sessions.year, sessions.month]).max()
    return pd.DatetimeIndex(sorted(last.values), name="month_end")


# -- monthly table ------------------------------------------------------------


def monthly_price_table(
    close_raw: pd.DataFrame, volume_raw: pd.DataFrame, close_adj: pd.DataFrame,
    ends: pd.DatetimeIndex,
) -> pd.DataFrame:
    """Per ``(month_end, symbol)``: raw price, adjusted price, liquidity, span.

    Rows exist only where the symbol printed a close on that month-end, so a
    delisted name simply stops. ``dollar_volume_63d`` is the trailing median of
    raw close × volume over 63 sessions, NaN until 40 sessions exist.
    """
    ends = pd.DatetimeIndex(ends)
    present = ends[ends.isin(close_raw.index)]
    dollar = (close_raw * volume_raw.reindex(columns=close_raw.columns))
    dv = dollar.rolling(DOLLAR_VOLUME_WINDOW, min_periods=DOLLAR_VOLUME_MIN_DAYS).median()
    n_days = close_raw.notna().rolling(DOLLAR_VOLUME_WINDOW, min_periods=1).sum()
    first = close_raw.apply(lambda s: s.first_valid_index())
    last = close_raw.apply(lambda s: s.last_valid_index())

    price = close_raw.reindex(present).stack(future_stack=True).rename("price")
    table = price.to_frame()
    table["price_adj"] = close_adj.reindex(index=present, columns=close_raw.columns) \
                                  .stack(future_stack=True)
    table["dollar_volume_63d"] = dv.reindex(present).stack(future_stack=True)
    table["n_days_63d"] = n_days.reindex(present).stack(future_stack=True)
    table.index = table.index.set_names(["month_end", "symbol"])
    table = table[table["price"].notna()]
    symbols = table.index.get_level_values("symbol")
    table["first_date"] = pd.to_datetime(first.reindex(symbols).values)
    table["last_date"] = pd.to_datetime(last.reindex(symbols).values)
    return table.sort_index()


# -- splits -------------------------------------------------------------------


def fetch_splits(client: AlpacaClient | None = None, start: str = "2015-01-01",
                 end: str | None = None, settings: Settings | None = None) -> pd.DataFrame:
    """Forward and reverse splits from Alpaca corporate actions, in yearly windows.

    ``ratio = new_rate / old_rate``: 2.0 for a 2-for-1, 0.1 for a 1-for-10
    reverse. Multiply a pre-split share count by it to land on the post-split
    basis.
    """
    settings = settings or get_settings()
    owns = client is None
    client = client or AlpacaClient(settings)
    end = end or date.today().isoformat()
    rows = []
    try:
        for year in range(int(start[:4]), int(end[:4]) + 1):
            lo = max(start, f"{year}-01-01")
            hi = min(end, f"{year}-12-31")
            if lo > hi:
                continue
            for page in client.paginate("/v1beta1/corporate-actions",
                                        {"types": SPLIT_TYPES, "start": lo, "end": hi,
                                         "limit": 1000}):
                actions = page.get("corporate_actions") or {}
                for kind in ("forward_splits", "reverse_splits"):
                    for item in actions.get(kind) or []:
                        rows.append({"symbol": item.get("symbol"), "ex_date": item.get("ex_date"),
                                     "old_rate": item.get("old_rate"), "new_rate": item.get("new_rate"),
                                     "kind": kind})
    finally:
        if owns:
            client.close()
    frame = pd.DataFrame(rows, columns=["symbol", "ex_date", "old_rate", "new_rate", "kind"])
    frame["ex_date"] = pd.to_datetime(frame["ex_date"])
    frame["old_rate"] = pd.to_numeric(frame["old_rate"], errors="coerce")
    frame["new_rate"] = pd.to_numeric(frame["new_rate"], errors="coerce")
    frame = frame.dropna(subset=["symbol", "ex_date", "old_rate", "new_rate"])
    frame = frame[(frame["old_rate"] > 0) & (frame["new_rate"] > 0)]
    frame["ratio"] = frame["new_rate"] / frame["old_rate"]
    return frame.drop_duplicates(["symbol", "ex_date"]).sort_values(["symbol", "ex_date"]) \
                .reset_index(drop=True)


def cumulative_split_factor(splits: pd.DataFrame, symbols: Iterable[str],
                            dates: Iterable) -> np.ndarray:
    """Π ratio over splits with ``ex_date <= date``, per (symbol, date) pair.

    Divide the factor at a later date by the factor at an earlier one to move a
    share count forward across every split between them.
    """
    symbols = np.asarray(list(symbols), dtype=object)
    dates = pd.to_datetime(pd.Series(list(dates))).to_numpy("datetime64[ns]")
    out = np.ones(len(symbols))
    if splits is None or splits.empty:
        return out
    grouped = {s: g.sort_values("ex_date") for s, g in splits.groupby("symbol")}
    for symbol, group in grouped.items():
        mask = symbols == symbol
        if not mask.any():
            continue
        ex = group["ex_date"].to_numpy("datetime64[ns]")
        cum = np.cumprod(group["ratio"].to_numpy(dtype=float))
        idx = np.searchsorted(ex, dates[mask], side="right")
        factor = np.where(idx > 0, cum[np.maximum(idx - 1, 0)], 1.0)
        out[mask] = factor
    return out


# -- symbol reuse -------------------------------------------------------------


def detect_reused_symbols(close_raw: pd.DataFrame, assets: pd.DataFrame | None = None,
                          *, max_gap_sessions: int = 60) -> pd.DataFrame:
    """Flag symbols whose history is spliced from two listings.

    A gap of more than ``max_gap_sessions`` inside the traded span, or the
    asset master listing the symbol as both active and inactive, marks it.
    """
    rows = []
    reused_master = set()
    if assets is not None and "symbol_reused" in assets:
        reused_master = set(assets.loc[assets["symbol_reused"].astype(bool), "symbol"])
    for symbol in close_raw.columns:
        s = close_raw[symbol]
        valid = s.notna().to_numpy()
        gap = 0
        if valid.any():
            first, last = np.argmax(valid), len(valid) - 1 - np.argmax(valid[::-1])
            inside = valid[first:last + 1]
            if not inside.all():
                runs = np.diff(np.flatnonzero(np.concatenate(([1], inside, [1]))))
                gap = int(max(runs) - 1) if len(runs) else 0
        rows.append({"symbol": symbol, "gap_sessions": gap,
                     "symbol_reused": gap > max_gap_sessions or symbol in reused_master})
    return pd.DataFrame(rows, columns=["symbol", "gap_sessions", "symbol_reused"])
