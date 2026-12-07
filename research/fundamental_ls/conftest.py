"""Offline fixtures: synthetic companyfacts payloads and frames. No network."""
from __future__ import annotations

import pandas as pd
import pytest

from research.fundamental_ls import edgar as E


def fact(start, end, val, filed, *, accn=None, form="10-Q", fy=None, fp=None):
    row = {"end": end, "val": val, "accn": accn or f"acc-{filed}", "form": form, "filed": filed}
    if start is not None:
        row["start"] = start
    if fy is not None:
        row["fy"], row["fp"] = fy, fp
    return row


def payload(cik: int, concepts: dict[str, list[dict]], *, dei: dict[str, list[dict]] | None = None,
            units: dict[str, str] | None = None, name: str = "TEST CO") -> dict:
    """A companyfacts payload. ``concepts`` maps us-gaap concept -> rows (USD unless ``units``)."""
    units = units or {}
    facts: dict = {"us-gaap": {}, "dei": {}}
    for concept, rows in concepts.items():
        facts["us-gaap"][concept] = {"units": {units.get(concept, "USD"): rows}}
    for concept, rows in (dei or {}).items():
        facts["dei"][concept] = {"units": {"shares": rows}}
    return {"cik": cik, "entityName": name, "facts": facts}


@pytest.fixture
def apple_like() -> dict:
    """One fiscal year the way a September filer reports it: Q1 standalone and
    YTD cumulatives in each 10-Q, FY in the 10-K; cash flow YTD only; an 8-K
    earnings release ahead of the 10-K."""
    ni = [
        fact("2023-10-01", "2023-12-30", 100, "2024-02-02"),                        # Q1
        fact("2023-10-01", "2024-03-30", 190, "2024-05-03"),                        # H1
        fact("2023-12-31", "2024-03-30", 90, "2024-05-03"),                         # Q2 standalone
        fact("2023-10-01", "2024-06-29", 270, "2024-08-02"),                        # 9M
        fact("2024-03-31", "2024-06-29", 80, "2024-08-02"),                         # Q3 standalone
        fact("2023-10-01", "2024-09-28", 390, "2024-10-31", form="8-K"),            # FY via 8-K
        fact("2023-10-01", "2024-09-28", 390, "2024-11-01", form="10-K"),           # FY via 10-K
        fact("2023-10-01", "2024-09-28", 395, "2025-11-01", form="10-K"),           # restated comparative
    ]
    cfo = [
        fact("2023-10-01", "2023-12-30", 150, "2024-02-02"),
        fact("2023-10-01", "2024-03-30", 280, "2024-05-03"),
        fact("2023-10-01", "2024-06-29", 400, "2024-08-02"),
        fact("2023-10-01", "2024-09-28", 560, "2024-11-01", form="10-K"),
    ]
    assets = [
        fact(None, "2023-12-30", 1000, "2024-02-02"),
        fact(None, "2024-03-30", 1100, "2024-05-03"),
        fact(None, "2024-06-29", 1200, "2024-08-02"),
        fact(None, "2024-09-28", 1300, "2024-11-01", form="10-K"),
    ]
    shares = [
        fact(None, "2024-01-19", 1000, "2024-02-02"),
        fact(None, "2024-04-19", 990, "2024-05-03"),
        fact(None, "2024-07-19", 980, "2024-08-02"),
        fact(None, "2024-10-18", 9700, "2024-11-01", form="10-K"),   # after a 10:1 on 2024-10-10
    ]
    return payload(1, {"NetIncomeLoss": ni, "NetCashProvidedByUsedInOperatingActivities": cfo,
                       "Assets": assets}, dei={E.SHARES_DEI: shares})


@pytest.fixture
def apple_facts(apple_like) -> pd.DataFrame:
    return E.first_filed(E.facts_to_frame(apple_like))
