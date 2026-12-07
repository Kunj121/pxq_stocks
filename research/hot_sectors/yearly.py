"""Hottest sector, sub-sector and crypto asset, and the top 10 stocks, for each year
2021 -> 2026 YTD.

Return = last close of the prior year to last close of the year (dividend- and
split-adjusted). Sectors are the 11 Select Sector SPDRs; sub-sectors are a fixed list of
US industry/theme ETFs (chosen for coverage, listed below); crypto is every USD pair
Alpaca serves plus a crypto-equity basket. Stocks: the fundamentals panel's membership
(price >= $5, liquid) with market cap >= MIN_CAP ($10bn) at the prior year-end, large caps only;
2021-2025 from panel_monthly month-end prices, 2026 YTD from Alpaca daily bars.

    python research/hot_sectors/yearly.py            # fetch (cached) + report
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backtest.client import AlpacaClient  # noqa: E402

DATA = ROOT / "data" / "hot_sectors"
OUT = ROOT / "out" / "hot_sectors"
YEARS = [2021, 2022, 2023, 2024, 2025, 2026]
SECTORS = {"XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLV": "Health Care",
           "XLI": "Industrials", "XLY": "Cons. Discretionary", "XLP": "Cons. Staples", "XLU": "Utilities",
           "XLB": "Materials", "XLRE": "Real Estate", "XLC": "Communication"}
SUBSECTORS = {
    "SMH": "Semiconductors", "IGV": "Software", "CIBR": "Cybersecurity", "SKYY": "Cloud",
    "XBI": "Biotech", "IHI": "Medical devices", "KRE": "Regional banks", "IAI": "Brokers & exchanges",
    "ITA": "Aerospace & defense", "JETS": "Airlines", "XHB": "Homebuilders", "XRT": "Retail",
    "XOP": "Oil & gas E&P", "OIH": "Oil services", "GDX": "Gold miners", "SIL": "Silver miners",
    "COPX": "Copper miners", "XME": "Metals & mining", "URA": "Uranium", "NLR": "Nuclear",
    "TAN": "Solar", "ICLN": "Clean energy", "LIT": "Lithium & battery", "PAVE": "Infrastructure",
    "BOTZ": "Robotics & AI", "ARKK": "Disruptive innovation", "BLOK": "Blockchain stocks",
    "UFO": "Space", "KWEB": "China internet", "MJ": "Cannabis", "PEJ": "Leisure & travel",
}
CRYPTO_EQ = ["COIN", "MSTR", "MARA", "RIOT", "CLSK", "HUT"]
REF = ["SPY", "QQQ"]
MIN_CAP = 10e9  # large caps only: >= $10bn at the prior year-end
# A real large cap trades a real share of itself; below this the SEC share count is wrong
# (CCRN 37.5bn shares, CPK, BEEM, UAN). Drops a few legit thin lines too (BF.A, CQP).
MIN_TURNOVER_BP = 0.2


def year_ends(idx: pd.DatetimeIndex) -> dict[int, pd.Timestamp]:
    s = pd.Series(idx, index=idx)
    return s.groupby(idx.year).max().to_dict()


def yearly(close: pd.DataFrame) -> pd.DataFrame:
    ye = year_ends(close.index)
    rows = {}
    for y in YEARS:
        if y - 1 not in ye or y not in ye:
            continue
        a, b = close.loc[ye[y - 1]], close.loc[ye[y]]
        rows[y] = b / a - 1
    return pd.DataFrame(rows)


def stock_close(c: AlpacaClient, syms: list[str], start: str, end: str) -> pd.DataFrame:
    rows = []
    for i in range(0, len(syms), 100):
        bars = c.stock_bars(syms[i:i + 100], "1Day", start, end, adjustment="all", feed="sip")
        rows += [{"sym": s, "t": b["t"], "c": b["c"]} for s, bs in bars.items() for b in bs]
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df.t).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    return df.pivot_table(index="date", columns="sym", values="c")


def crypto_close(c: AlpacaClient, end: str) -> pd.DataFrame:
    assets = c._request(f"{c.settings.trading_base_url}/v2/assets", {"asset_class": "crypto"})
    pairs = sorted({a["symbol"] for a in assets if a["symbol"].endswith("/USD") and a.get("tradable")})
    pairs = [p for p in pairs if not p.startswith(("USDC", "USDT", "USDG", "PYUSD"))]
    bars = c.crypto_bars(pairs, "1Day", "2020-12-25", end)
    rows = [{"sym": s.replace("/USD", ""), "t": b["t"], "o": b["o"], "c": b["c"]} for s, bs in bars.items() for b in bs]
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df.t).dt.tz_localize(None).dt.normalize()
    close = df.pivot_table(index="date", columns="sym", values="c")
    # history starts 2021-01-01: use that day's open as the 2020 year-end print
    first = df[df.date == df.date.min()].set_index("sym").o
    close.loc[pd.Timestamp("2020-12-31")] = first
    return close.sort_index()


def fetch() -> None:
    c = AlpacaClient()
    end = f"{pd.Timestamp.now().normalize() - pd.Timedelta(days=1):%Y-%m-%d}"
    etf = stock_close(c, list(SECTORS) + list(SUBSECTORS) + CRYPTO_EQ + REF, "2020-12-20", end)
    etf.to_parquet(DATA / "etf_close.parquet")
    crypto_close(c, end).to_parquet(DATA / "crypto_close.parquet")
    p = pd.read_parquet(ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet",
                        columns=["is_member", "market_cap"])
    dec25 = p.xs(pd.Timestamp("2025-12-31"), level="month_end") if pd.Timestamp("2025-12-31") in p.index.get_level_values(0) else None
    if dec25 is None:
        me = p.index.get_level_values(0)
        dec25 = p.xs(me[me.year == 2025].max(), level="month_end")
    mem = dec25[dec25.is_member.fillna(False).astype(bool)].index.tolist()
    stock_close(c, mem, "2025-12-20", end).to_parquet(DATA / "stocks_2026_close.parquet")


def top_stocks() -> dict[int, pd.DataFrame]:
    p = pd.read_parquet(ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet",
                        columns=["price_adj", "is_member", "market_cap", "sec_name", "gics_sector",
                                 "dollar_volume_63d", "n_days_63d", "shares_outstanding"])
    me = p.index.get_level_values("month_end")
    ye = {y: me[me.year == y].max() for y in range(2020, 2026)}
    px = p.price_adj.unstack("symbol")
    out = {}
    for y in YEARS:
        a = ye[y - 1]
        start = p.xs(a, level="month_end")
        turn = 1e4 * start.dollar_volume_63d / start.n_days_63d.clip(lower=1) / start.market_cap
        mem = start[start.is_member.fillna(False).astype(bool) & (start.market_cap >= MIN_CAP)
                    & (turn >= MIN_TURNOVER_BP)]
        if y <= 2025:
            r = px.loc[ye[y], mem.index] / px.loc[a, mem.index] - 1
        else:
            s26 = pd.read_parquet(DATA / "stocks_2026_close.parquet")
            r = s26.iloc[-1].reindex(mem.index) / s26.loc[s26.index[s26.index.year == 2025].max()].reindex(mem.index) - 1
        t = pd.DataFrame({"return": r, "cap_start_$bn": mem.market_cap / 1e9, "shares": mem.shares_outstanding,
                          "name": mem.sec_name,
                          "sector": mem.gics_sector}).dropna(subset=["return"])
        out[y] = t.sort_values("return", ascending=False)
    return out


def report() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    etf = yearly(pd.read_parquet(DATA / "etf_close.parquet"))
    cry = yearly(pd.read_parquet(DATA / "crypto_close.parquet"))
    tops = top_stocks()
    pct = lambda x: f"{100 * x:+.0f}%"  # noqa: E731
    ytd = pd.read_parquet(DATA / "etf_close.parquet").index.max().date()
    for y in YEARS:
        lab = f"{y} YTD (to {ytd})" if y == 2026 else str(y)
        print(f"\n===== {lab}  |  SPY {pct(etf.loc['SPY', y])}  QQQ {pct(etf.loc['QQQ', y])} =====")
        s = etf.loc[list(SECTORS), y].sort_values(ascending=False)
        print("Sectors:  " + "  ".join(f"{SECTORS[k]} {pct(v)}" for k, v in s.items()))
        ss = etf.loc[list(SUBSECTORS), y].dropna().sort_values(ascending=False)
        print("Sub-sectors top 5:  " + "  ".join(f"{SUBSECTORS[k]} ({k}) {pct(v)}" for k, v in ss.head(5).items()))
        print("Sub-sectors bottom 3:  " + "  ".join(f"{SUBSECTORS[k]} ({k}) {pct(v)}" for k, v in ss.tail(3).items()))
        cr = cry[y].dropna().sort_values(ascending=False)
        core = "  ".join(f"{k} {pct(cr[k])}" for k in ("BTC", "ETH", "SOL") if k in cr)
        eq = etf.loc[CRYPTO_EQ, y].dropna()
        print(f"Crypto:  {core}  | best coin {cr.index[0]} {pct(cr.iloc[0])} ({len(cr)} coins, median {pct(cr.median())})"
              f"  | crypto stocks EW {pct(eq.mean())} ({', '.join(f'{k} {pct(v)}' for k, v in eq.items())})")
        t = tops[y].head(10)
        print(f"Top 10 stocks ({len(tops[y])} names >= ${MIN_CAP / 1e9:.0f}bn at start):")
        for sym, r in t.iterrows():
            print(f"   {sym:6s} {pct(r['return']):>8s}  {str(r['name'])[:34]:34s} {r['sector']}  (${r['cap_start_$bn']:.1f}bn at start)")
    etf.to_parquet(OUT / "etf_yearly.parquet")
    cry.to_parquet(OUT / "crypto_yearly.parquet")
    pd.concat({y: t.head(25) for y, t in tops.items()}, names=["year"]).to_parquet(OUT / "top_stocks.parquet")


if __name__ == "__main__":
    if "--fetch" in sys.argv or not (DATA / "etf_close.parquet").exists():
        fetch()
    report()
