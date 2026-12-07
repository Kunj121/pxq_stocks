"""US scheduled macro events, 2026-06-01 -> 2026-12-04, for excluding 0DTE days.

Sources: BLS monthly schedules (bls.gov/schedule/2026/MM_sched_list.htm) for CPI, PPI,
jobs, JOLTS; federalreserve.gov for FOMC decisions, minutes and Beige Book; bea.gov
full schedule for GDP and PCE; fedratecalc.com (third-party) for Census retail sales;
ISM by its fixed rule (manufacturing 1st business day, services 3rd, 10:00 ET);
Jackson Hole chair speech is the Friday of the symposium week (approximate).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[2] / "data" / "tqqq_0dte" / "events.parquet"

FIXED = [
    # BLS (official)
    ("2026-06-02", "10:00", "JOLTS"), ("2026-06-05", "08:30", "Jobs"), ("2026-06-10", "08:30", "CPI"),
    ("2026-06-11", "08:30", "PPI"), ("2026-06-30", "10:00", "JOLTS"), ("2026-07-02", "08:30", "Jobs"),
    ("2026-07-14", "08:30", "CPI"), ("2026-07-15", "08:30", "PPI"), ("2026-08-04", "10:00", "JOLTS"),
    ("2026-08-07", "08:30", "Jobs"), ("2026-08-12", "08:30", "CPI"), ("2026-08-13", "08:30", "PPI"),
    ("2026-09-01", "10:00", "JOLTS"), ("2026-09-04", "08:30", "Jobs"), ("2026-09-10", "08:30", "PPI"),
    ("2026-09-11", "08:30", "CPI"), ("2026-09-29", "10:00", "JOLTS"), ("2026-10-02", "08:30", "Jobs"),
    ("2026-10-14", "08:30", "CPI"), ("2026-10-15", "08:30", "PPI"), ("2026-11-03", "10:00", "JOLTS"),
    ("2026-11-06", "08:30", "Jobs"), ("2026-11-10", "08:30", "CPI"), ("2026-11-13", "08:30", "PPI"),
    ("2026-12-01", "10:00", "JOLTS"), ("2026-12-04", "08:30", "Jobs"),
    # Federal Reserve (official)
    ("2026-06-17", "14:00", "FOMC"), ("2026-07-29", "14:00", "FOMC"), ("2026-09-16", "14:00", "FOMC"),
    ("2026-10-28", "14:00", "FOMC"), ("2026-07-08", "14:00", "FOMC minutes"),
    ("2026-08-19", "14:00", "FOMC minutes"), ("2026-10-07", "14:00", "FOMC minutes"),
    ("2026-11-18", "14:00", "FOMC minutes"), ("2026-06-03", "14:00", "Beige Book"),
    ("2026-07-15", "14:00", "Beige Book"), ("2026-09-02", "14:00", "Beige Book"),
    ("2026-10-14", "14:00", "Beige Book"), ("2026-11-25", "14:00", "Beige Book"),
    ("2026-08-21", "10:00", "Jackson Hole chair speech (approx)"),
    # BEA (official)
    ("2026-06-25", "08:30", "GDP + PCE"), ("2026-07-30", "08:30", "GDP + PCE"),
    ("2026-08-26", "08:30", "GDP + PCE"), ("2026-09-30", "08:30", "PCE"),
    ("2026-10-29", "08:30", "GDP + PCE"), ("2026-11-25", "08:30", "GDP + PCE"),
    # Census retail sales (third-party calendar)
    ("2026-06-17", "08:30", "Retail sales"), ("2026-07-16", "08:30", "Retail sales"),
    ("2026-08-14", "08:30", "Retail sales"), ("2026-09-16", "08:30", "Retail sales"),
    ("2026-10-15", "08:30", "Retail sales"), ("2026-11-17", "08:30", "Retail sales"),
]


def ism(trading_days: pd.DatetimeIndex) -> list[tuple[str, str, str]]:
    out = []
    for _, days in pd.Series(trading_days, index=trading_days).groupby(trading_days.to_period("M")):
        out.append((f"{days.iloc[0]:%Y-%m-%d}", "10:00", "ISM manufacturing"))
        out.append((f"{days.iloc[2]:%Y-%m-%d}", "10:00", "ISM services"))
    return out


def build(trading_days: pd.DatetimeIndex) -> pd.DataFrame:
    ev = pd.DataFrame(FIXED + ism(trading_days), columns=["date", "time_et", "event"])
    ev["date"] = pd.to_datetime(ev["date"])
    ev = ev[(ev.date >= "2026-06-01") & (ev.date <= "2026-12-04")].sort_values("date")
    ev.to_parquet(OUT, index=False)
    return ev
