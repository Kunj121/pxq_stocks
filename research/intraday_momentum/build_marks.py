"""Reduce 1-minute bars to a per-session table of fixed-minute marks.

For every symbol and session, at each mark minute: the last close, the minute
VWAP, a trailing 5-minute volume-weighted price (a less bouncy anchor than the
last print), cumulative volume since 09:30, cumulative realised variance of
1-minute log returns since 09:30, and the count of minutes that actually
printed. Everything at a mark is known at that minute; nothing looks forward.

    python -m research.intraday_momentum.build_marks --tar ~/pxq_archive/alpaca_1min_sip_raw_2026-09-24.tar \
        --out data/intraday_marks/archive_2016_2023.parquet
    python -m research.intraday_momentum.build_marks --dir data/alpaca_cache/stocks/1Min/sip_raw \
        --out data/intraday_marks/live_2026.parquet
"""
from __future__ import annotations

import argparse, glob, gzip, os, tarfile, time as _t
from datetime import time
import numpy as np, pandas as pd

MARKS = ["09:30", "09:35", "10:00", "10:30", "11:00", "11:36", "12:00", "13:00", "13:42", "14:00", "15:00", "15:30", "15:48", "15:59"]
MARK_MIN = {int(h) * 60 + int(m) for h, m in (x.split(":") for x in MARKS)}
COLS = ["timestamp", "close", "vwap", "volume"]


def reduce_symbol(df: pd.DataFrame, sym: str) -> pd.DataFrame | None:
    ts = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/New_York")
    df = df.drop(columns="timestamp"); df.index = ts
    df = df[(df.index.time >= time(9, 30)) & (df.index.time <= time(15, 59))]
    if df.empty:
        return None
    days = sorted(set(df.index.date))
    grid = pd.DatetimeIndex([t for d in days for t in pd.date_range(f"{d} 09:30", f"{d} 15:59", freq="1min", tz="America/New_York")])
    g = df.reindex(grid)
    day = grid.date
    printed = g["close"].notna()
    g[["close", "vwap"]] = g[["close", "vwap"]].groupby(day).ffill()
    g["volume"] = g["volume"].fillna(0.0)
    g["vwap"] = g["vwap"].where(g["volume"] > 0, g["close"])
    pv = (g["vwap"] * g["volume"]).groupby(day).rolling(5, min_periods=1).sum().reset_index(level=0, drop=True)
    vv = g["volume"].groupby(day).rolling(5, min_periods=1).sum().reset_index(level=0, drop=True)
    g["vwap5"] = (pv / vv.replace(0.0, np.nan)).fillna(g["close"])
    lr = np.log(g["close"]).groupby(day).diff().fillna(0.0)
    g["rv"] = (lr ** 2).groupby(day).cumsum()
    g["cum_vol"] = g["volume"].groupby(day).cumsum()
    g["printed_cum"] = printed.astype(int).groupby(day).cumsum()
    mins = g.index.hour * 60 + g.index.minute
    k = g[np.isin(mins, list(MARK_MIN))].copy()
    k["symbol"] = sym; k["date"] = pd.to_datetime(k.index.date); k["mark"] = k.index.strftime("%H:%M")
    return k.reset_index(drop=True)[["symbol", "date", "mark", "close", "vwap", "vwap5", "cum_vol", "rv", "printed_cum"]]


def iter_sources(tar: str | None, directory: str | None):
    if tar:
        with tarfile.open(os.path.expanduser(tar)) as tf:
            for m in tf.getmembers():
                base = os.path.basename(m.name)
                if not base.endswith(".csv.gz") or base.startswith("._"):
                    continue
                yield base.split(".")[0], gzip.open(tf.extractfile(m))
    else:
        for f in sorted(glob.glob(os.path.join(directory, "*.csv.gz"))):
            yield os.path.basename(f).split(".")[0], f


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tar"); ap.add_argument("--dir"); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rows, t0 = [], _t.time()
    for i, (sym, src) in enumerate(iter_sources(a.tar, a.dir)):
        try:
            df = pd.read_csv(src, usecols=COLS)
        except Exception as e:  # a truncated live file, or a bad member
            print(f"skip {sym}: {type(e).__name__}", flush=True); continue
        k = reduce_symbol(df, sym)
        if k is not None:
            rows.append(k)
        if i % 20 == 0:
            print(f"{i+1} {sym} {len(df):,} rows {(_t.time()-t0)/60:.1f} min", flush=True)
    out = pd.concat(rows, ignore_index=True)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    out.to_parquet(a.out, index=False)
    print(f"wrote {a.out} {out.shape} {out['symbol'].nunique()} names {(_t.time()-t0)/60:.1f} min", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
