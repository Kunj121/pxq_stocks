"""Mega-cap earnings dates 2016-2026 from EDGAR 8-K Item 2.02 filings.

Rule 7 of the post skips "big tech earnings weeks". The repo's Robinhood earnings
table starts 2025-10, so the history comes from each filer's 8-K index: an 8-K whose
items include 2.02 (Results of Operations) is the earnings release, filed the same
day or the morning after. Output: data/tqqq_csp/megacap_earnings.parquet.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from research.fundamental_ls.edgar import EdgarClient  # noqa: E402

CIKS = {"NVDA": 1045810, "MSFT": 789019, "AAPL": 320193, "GOOGL": 1652044,
        "AMZN": 1018724, "META": 1326801, "TSLA": 1318605, "AVGO": 1730168, "AVGO_old": 1649338}
OUT = ROOT / "data" / "tqqq_csp" / "megacap_earnings.parquet"


def filings(client: EdgarClient, cik: int) -> pd.DataFrame:
    sub = client.submissions(cik)
    frames = [pd.DataFrame(sub["filings"]["recent"])]
    for f in sub["filings"].get("files", []):
        url = f"https://data.sec.gov/submissions/{f['name']}"
        frames.append(pd.DataFrame(client._cached_json("files", f["name"].replace(".json", ""), url)))
    df = pd.concat(frames, ignore_index=True)
    return df[["form", "filingDate", "items", "reportDate"]]


def main() -> int:
    rows = []
    with EdgarClient() as c:
        for tkr, cik in CIKS.items():
            f = filings(c, cik)
            e = f[(f.form.isin(["8-K", "8-K/A"])) & f["items"].fillna("").str.contains("2.02")]
            for r in e.itertuples():
                rows.append({"symbol": tkr, "filed": pd.Timestamp(r.filingDate), "report_date": pd.Timestamp(r.reportDate) if r.reportDate else pd.NaT})
            print(tkr, len(e), "8-K 2.02 filings", f.filingDate.min(), "->", f.filingDate.max())
    df = pd.DataFrame(rows).sort_values(["symbol", "filed"])
    df = df[df.filed >= "2015-06-01"]
    df["symbol"] = df.symbol.str.replace("_old", "", regex=False)
    # TSLA files 2.02 8-Ks for quarterly deliveries too (days after quarter end); the
    # earnings release is the last 2.02 filing in each calendar quarter for every name.
    df["q"] = df.filed.dt.to_period("Q")
    df = df.sort_values("filed").groupby(["symbol", "q"], as_index=False).last().drop(columns="q")
    df.to_parquet(OUT, index=False)
    print(df.groupby("symbol").filed.agg(["count", "min", "max"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
