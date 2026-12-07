"""Fetch the one-month ATM straddle universe the Tan-Roberts-Zohren paper trades, from Alpaca.

For every standard monthly expiry from Feb 2024 on, and every S&P 100 name:

    1. spot = raw daily close on the formation day (the previous monthly expiry)
    2. list every contract Alpaca has for (name, expiry) - expired ones come back as
       status=inactive - and keep the three strikes nearest the money with both legs
    3. pull daily trade bars for those six legs from formation to expiry

The engine picks the nearest-ATM pair whose two legs both printed on the formation day.
Three candidates are fetched so that choice can be made after seeing the bars.

    python research/straddle_reversal/fetch_straddles.py            # resume
    python research/straddle_reversal/fetch_straddles.py --refresh  # refetch bars

Outputs (parquet, data/straddle_reversal/):
    calendar.parquet    NYSE sessions 2023-12 .. 2026-12
    expiries.parquet    cohort table: formation date, expiry date
    stock_1Day.parquet  raw daily OHLCV for the universe
    contracts.parquet   every contract Alpaca returned for (name, expiry)
    candidates.parquet  the chosen strike candidates per (name, cohort)
    option_1Day.parquet daily trade bars for every candidate leg
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient, AlpacaError  # noqa: E402
from backtest.writers import write_frame  # noqa: E402

DATA = ROOT / "data" / "straddle_reversal"
UNIVERSE = HERE / "sp100.csv"
FIRST_EXPIRY_MONTH = "2024-02"     # bars begin 2024-01-18; Jan-19 formation is the first usable
MONEYNESS_BAND = (0.95, 1.05)
N_CANDIDATES = 3
CHUNK = 100
TODAY = pd.Timestamp.today().normalize()


def third_friday(year: int, month: int) -> pd.Timestamp:
    d = pd.Timestamp(year=year, month=month, day=1)
    offset = (4 - d.weekday()) % 7          # Friday = 4
    return d + pd.Timedelta(days=offset + 14)


def expiry_table(sessions: pd.DatetimeIndex) -> pd.DataFrame:
    """Monthly expiries (third Friday, or the prior session when that is a holiday),
    paired with the formation date = the previous expiry."""
    months = pd.period_range("2024-01", TODAY.to_period("M"), freq="M")
    exp = []
    for p in months:
        e = third_friday(p.year, p.month)
        while e not in sessions:
            e -= pd.Timedelta(days=1)
        exp.append(e)
    t = pd.DataFrame({"expiry": exp})
    t["formation"] = t["expiry"].shift(1)
    t = t.dropna()
    t = t[t["expiry"] >= pd.Period(FIRST_EXPIRY_MONTH).to_timestamp()]
    t = t[t["expiry"] < TODAY]                      # completed cohorts only
    return t.reset_index(drop=True)


def occ_root(ticker: str) -> str:
    return ticker.replace(".", "").replace("/", "")


def fetch_contracts(client: AlpacaClient, underlyings: list[str], expiry: pd.Timestamp) -> list[dict]:
    url = f"{client.settings.trading_base_url}/v2/options/contracts"
    rows: list[dict] = []
    for status in ("inactive", "active"):
        params = {"underlying_symbols": ",".join(underlyings),
                  "expiration_date": expiry.strftime("%Y-%m-%d"),
                  "status": status, "limit": 10000}
        while True:
            payload = client._request(url, params)
            for c in payload.get("option_contracts") or []:
                rows.append({"symbol": c["symbol"], "underlying": c["underlying_symbol"],
                             "root": c["root_symbol"], "expiry": c["expiration_date"],
                             "type": c["type"], "strike": float(c["strike_price"]),
                             "status": c["status"], "oi_at_expiry": c.get("open_interest"),
                             "close_at_expiry": c.get("close_price"), "size": c.get("size")})
            token = payload.get("next_page_token")
            if not token:
                break
            params["page_token"] = token
    return rows


def pick_candidates(contracts: pd.DataFrame, spot: float, root: str) -> pd.DataFrame:
    """Strikes with both a call and a put, inside the moneyness band, nearest the money first."""
    c = contracts[(contracts.root == root)]
    if c.empty:
        return c
    has_both = c.groupby("strike")["type"].nunique()
    strikes = has_both[has_both == 2].index.to_numpy()
    lo, hi = spot / MONEYNESS_BAND[1], spot / MONEYNESS_BAND[0]
    strikes = strikes[(strikes >= lo) & (strikes <= hi)]
    if len(strikes) == 0:
        return c.iloc[0:0]
    order = np.argsort(np.abs(np.log(spot / strikes)))
    keep = strikes[order][:N_CANDIDATES]
    out = c[c.strike.isin(keep)].copy()
    out["atm_rank"] = out.strike.map({k: i for i, k in enumerate(keep)})
    return out


def fetch_option_bars(client: AlpacaClient, syms: list[str], start, end) -> list[dict]:
    rows = []
    params = {"symbols": ",".join(syms), "timeframe": "1Day",
              "start": pd.Timestamp(start).strftime("%Y-%m-%d"),
              "end": pd.Timestamp(end).strftime("%Y-%m-%dT23:59:59Z"), "limit": 10000}
    for page in client.paginate("/v1beta1/options/bars", params):
        for occ, bars in (page.get("bars") or {}).items():
            for b in bars:
                rows.append({"occ": occ, "ts": b["t"], "o": b["o"], "h": b["h"], "l": b["l"],
                             "c": b["c"], "v": b["v"], "n": b.get("n"), "vw": b.get("vw")})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    tickers = pd.read_csv(UNIVERSE).ticker.tolist()
    client = AlpacaClient()
    t0 = time.time()

    # 1. sessions and cohorts
    cal = pd.DataFrame(client.calendar("2023-12-01", "2026-12-31"))
    sessions = pd.DatetimeIndex(pd.to_datetime(cal["date"]))
    write_frame(cal, DATA / "calendar.parquet", index=False)
    cohorts = expiry_table(sessions)
    write_frame(cohorts, DATA / "expiries.parquet", index=False)
    print(f"{len(cohorts)} completed cohorts, {cohorts.formation.min():%Y-%m-%d} -> {cohorts.expiry.max():%Y-%m-%d}")

    # 2. raw daily stock bars
    stock_path = DATA / "stock_1Day.parquet"
    if stock_path.exists() and not a.refresh:
        stock = pd.read_parquet(stock_path)
    else:
        bars = client.stock_bars(tickers, "1Day", "2024-01-01", TODAY.strftime("%Y-%m-%d"), adjustment="raw")
        rows = [{"ticker": s, "ts": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"]}
                for s, bs in bars.items() for b in bs]
        stock = pd.DataFrame(rows)
        stock["date"] = pd.to_datetime(stock["ts"], utc=True).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
        write_frame(stock, stock_path, index=False)
    print(f"stock bars: {len(stock):,} rows, {stock.ticker.nunique()} tickers  {time.time()-t0:5.0f}s")
    close = stock.pivot(index="date", columns="ticker", values="c")

    # 3. contracts per expiry
    con_path = DATA / "contracts.parquet"
    have_con = pd.read_parquet(con_path) if con_path.exists() and not a.refresh else pd.DataFrame()
    done_exp = set(pd.to_datetime(have_con.expiry).unique()) if len(have_con) else set()
    frames = [have_con] if len(have_con) else []
    for e in cohorts.expiry:
        if e in done_exp:
            continue
        rows = fetch_contracts(client, tickers, e)
        df = pd.DataFrame(rows)
        print(f"  contracts {e:%Y-%m-%d}: {len(df):>6} contracts, {df.underlying.nunique() if len(df) else 0:>3} underlyings  {time.time()-t0:5.0f}s", flush=True)
        if len(df):
            frames.append(df)
    contracts = pd.concat(frames, ignore_index=True).drop_duplicates("symbol")
    contracts["expiry"] = pd.to_datetime(contracts["expiry"])
    write_frame(contracts, con_path, index=False)

    # 4. candidate strikes per (ticker, cohort)
    cand_rows = []
    for r in cohorts.itertuples():
        con_e = contracts[contracts.expiry == r.expiry]
        for tk in tickers:
            if r.formation not in close.index or pd.isna(close.at[r.formation, tk]):
                continue
            spot = float(close.at[r.formation, tk])
            picked = pick_candidates(con_e, spot, occ_root(tk))
            for p in picked.itertuples():
                cand_rows.append({"ticker": tk, "formation": r.formation, "expiry": r.expiry, "spot": spot,
                                  "strike": p.strike, "type": p.type, "occ": p.symbol, "atm_rank": p.atm_rank,
                                  "oi_at_expiry": p.oi_at_expiry})
    cands = pd.DataFrame(cand_rows)
    write_frame(cands, DATA / "candidates.parquet", index=False)
    cov = cands.groupby("expiry").ticker.nunique()
    print(f"candidates: {len(cands):,} legs, names per cohort min/median/max = {cov.min()}/{int(cov.median())}/{cov.max()}")

    # 5. option bars
    bars_path = DATA / "option_1Day.parquet"
    have = set()
    frames = []
    if bars_path.exists() and not a.refresh:
        old = pd.read_parquet(bars_path)
        have = set(old.occ.unique())
        frames.append(old)
    todo = cands[~cands.occ.isin(have)]
    print(f"option bars: {todo.occ.nunique()} legs to fetch ({len(have)} cached)")
    for (f, e), grp in todo.groupby(["formation", "expiry"]):
        syms = grp.occ.unique().tolist()
        for i in range(0, len(syms), CHUNK):
            chunk = syms[i:i + CHUNK]
            try:
                rows = fetch_option_bars(client, chunk, f, e)
            except AlpacaError as exc:
                print(f"  !! {f:%Y-%m-%d}->{e:%Y-%m-%d} chunk {i}: {exc}", flush=True)
                continue
            got = {x["occ"] for x in rows}
            print(f"  bars {f:%Y-%m-%d}->{e:%Y-%m-%d}  {len(chunk):>3} legs  {len(rows):>6} bars  {len(got):>3} with data  {time.time()-t0:5.0f}s", flush=True)
            if rows:
                frames.append(pd.DataFrame(rows))
    if not frames:
        print("no bars"); return 1
    out = pd.concat(frames, ignore_index=True)
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    out["date"] = out["ts"].dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    out = out.drop_duplicates(["occ", "date"]).sort_values(["occ", "date"]).reset_index(drop=True)
    write_frame(out, bars_path, index=False)
    print(f"\nwrote {len(out):,} daily bars for {out.occ.nunique()} legs -> {bars_path}  {time.time()-t0:5.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
