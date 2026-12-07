"""Parsers and the client, offline."""
from __future__ import annotations

import gzip
import json

import httpx
import pandas as pd
import pytest

from research.fundamental_ls import edgar as E
from research.fundamental_ls.conftest import fact, payload


def test_facts_to_frame_parses_periods_units_and_dates():
    p = payload(7, {"Revenues": [fact("2024-01-01", "2024-03-31", 10.0, "2024-05-01")],
                    "Assets": [fact(None, "2024-03-31", 50.0, "2024-05-01")]})
    f = E.facts_to_frame(p)
    assert set(f["concept"]) == {"Revenues", "Assets"}
    rev = f[f["concept"] == "Revenues"].iloc[0]
    assert rev["start"] == pd.Timestamp("2024-01-01") and rev["filed"] == pd.Timestamp("2024-05-01")
    assert pd.isna(f[f["concept"] == "Assets"].iloc[0]["start"])
    assert f["cik"].dtype == "int64"


def test_facts_to_frame_whitelist_units_and_since():
    p = payload(7, {"Revenues": [fact("2024-01-01", "2024-03-31", 10.0, "2024-05-01"),
                                 fact("2009-01-01", "2009-03-31", 1.0, "2009-05-01")],
                    "Assets": [fact(None, "2024-03-31", 50.0, "2024-05-01")],
                    "Foo": [fact(None, "2024-03-31", 1.0, "2024-05-01")]},
                units={"Foo": "pure"})
    f = E.facts_to_frame(p, {"Revenues"}, since="2010-01-01")
    assert list(f["concept"].unique()) == ["Revenues"] and len(f) == 1
    assert E.facts_to_frame(payload(7, {"Foo": [fact(None, "2024-03-31", 1.0, "2024-05-01")]},
                                    units={"Foo": "pure"})).empty
    assert E.facts_to_frame(E.NOT_FOUND).empty


def test_first_filed_keeps_the_first_public_value_and_last_filed_the_restated_one():
    p = payload(7, {"NetIncomeLoss": [
        fact("2023-01-01", "2023-12-31", 100, "2024-02-15", form="10-K"),
        fact("2023-01-01", "2023-12-31", 100, "2024-01-30", form="8-K"),
        fact("2023-01-01", "2023-12-31", 105, "2025-02-15", form="10-K"),
    ]})
    long = E.facts_to_frame(p)
    first = E.first_filed(long)
    last = E.last_filed(long)
    assert len(first) == 1 and first.iloc[0]["filed"] == pd.Timestamp("2024-01-30")
    assert first.iloc[0]["form"] == "8-K" and first.iloc[0]["val"] == 100
    assert last.iloc[0]["val"] == 105 and last.iloc[0]["filed"] == pd.Timestamp("2025-02-15")


def test_dei_share_classes_are_summed_within_a_filing():
    p = payload(7, {}, dei={E.SHARES_DEI: [
        fact(None, "2024-04-19", 300, "2024-04-25", accn="a1"),   # class A
        fact(None, "2024-04-19", 200, "2024-04-25", accn="a1"),   # class B, same filing
        fact(None, "2024-07-19", 490, "2024-07-25", accn="a2"),
    ]})
    first = E.first_filed(E.facts_to_frame(p))
    april = first[first["end"] == pd.Timestamp("2024-04-19")]
    assert len(april) == 1 and april.iloc[0]["val"] == 500
    assert first[first["end"] == pd.Timestamp("2024-07-19")].iloc[0]["val"] == 490


def test_filings_from_facts_is_distinct_per_accession():
    p = payload(7, {"Revenues": [fact("2024-01-01", "2024-03-31", 1, "2024-05-01", accn="x"),
                                 fact("2023-01-01", "2023-03-31", 1, "2024-05-01", accn="x")]})
    assert len(E.filings_from_facts(E.facts_to_frame(p))) == 1


def test_submissions_meta_extracts_the_fields_the_universe_needs():
    sub = {"cik": "0000000007", "name": "TEST CO", "sic": "3571", "sicDescription": "Computers",
           "tickers": ["TST"], "exchanges": ["Nasdaq"], "fiscalYearEnd": "0926", "category": "LAF",
           "formerNames": [{"name": "OLD CO", "from": "2001-01-01", "to": "2010-01-01"}],
           "filings": {"recent": {"form": ["8-K", "10-Q", "10-K", "4"],
                                  "filingDate": ["2024-05-02", "2024-05-01", "2023-11-03", "2024-06-01"]}}}
    meta = E.submissions_meta(sub)
    assert meta["sic"] == 3571 and meta["tickers"] == ["TST"]
    assert meta["latest_report_filed"] == "2024-05-01"
    assert meta["report_dates"] == ["2023-11-03", "2024-05-01"]
    assert meta["former_names"][0][0] == "OLD CO"
    assert E.submissions_meta(E.NOT_FOUND) == {}


def test_user_agent_requires_a_contact(monkeypatch, tmp_path):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.setattr(E, "ROOT", tmp_path)
    with pytest.raises(E.EdgarError):
        E.user_agent()
    monkeypatch.setenv("SEC_USER_AGENT", '"pxq test me@example.com"')
    assert E.user_agent() == "pxq test me@example.com"


def _client(tmp_path, handler, **kw) -> E.EdgarClient:
    client = E.EdgarClient("pxq test me@example.com", cache_dir=tmp_path, rps=100, **kw)
    client._http = httpx.Client(transport=httpx.MockTransport(handler),
                                headers={"User-Agent": client.user_agent})
    client._sleep_backoff = lambda *a, **k: None
    return client


def test_client_caches_gzipped_and_serves_from_cache(tmp_path):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        assert request.headers["User-Agent"] == "pxq test me@example.com"
        return httpx.Response(200, json={"cik": 7, "entityName": "X", "facts": {}})

    client = _client(tmp_path, handler)
    assert client.companyfacts(7)["cik"] == 7
    assert client.companyfacts(7)["cik"] == 7
    assert len(calls) == 1 and client.cache_hits == 1
    path = client.cache_path("companyfacts", "CIK0000000007")
    assert json.loads(gzip.decompress(path.read_bytes()))["cik"] == 7


def test_client_caches_a_404_as_not_found(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404, text="no")

    client = _client(tmp_path, handler)
    assert client.companyfacts(9) == E.NOT_FOUND
    assert client.companyfacts(9) == E.NOT_FOUND
    assert len(calls) == 1


def test_client_retries_429_then_succeeds(tmp_path):
    seen = []

    def handler(request):
        seen.append(1)
        if len(seen) == 1:
            return httpx.Response(429, text="slow down", headers={"retry-after": "0"})
        return httpx.Response(200, json={"fields": ["cik", "name", "ticker", "exchange"],
                                         "data": [[7, "TEST CO", "TST", "Nasdaq"]]})

    client = _client(tmp_path, handler)
    frame = client.company_tickers_exchange()
    assert len(seen) == 2 and frame.iloc[0]["ticker"] == "TST"


def test_client_frame_returns_cik_and_entity_name(tmp_path):
    def handler(request):
        assert "frames/us-gaap/Assets/USD/CY2022Q4I.json" in str(request.url)
        return httpx.Response(200, json={"data": [{"accn": "a", "cik": 718877,
                                                   "entityName": "ACTIVISION BLIZZARD,\xa0INC.",
                                                   "loc": "US-CA", "end": "2022-12-31", "val": 1}]})

    frame = _client(tmp_path, handler).frame("Assets", "CY2022Q4I")
    assert frame.iloc[0]["cik"] == 718877 and frame.iloc[0]["period"] == "CY2022Q4I"


def test_facts_to_frame_takes_the_cik_hint_when_the_payload_omits_it():
    p = {"entityName": "ZeroStack Corp.", "facts": {"dei": {E.SHARES_DEI: {"units": {"shares": [
        fact(None, "2024-03-31", 100, "2024-05-01")]}}}}}
    assert E.facts_to_frame(p).empty
    f = E.facts_to_frame(p, cik=1790169)
    assert len(f) == 1 and f.iloc[0]["cik"] == 1790169


def test_facts_filed_before_their_period_end_are_dropped():
    p = payload(7, {"Revenues": [fact("2025-01-01", "2025-12-31", 10.0, "2024-05-01"),   # mis-dated
                                 fact("2024-01-01", "2024-03-31", 10.0, "2024-05-01")]})
    f = E.facts_to_frame(p)
    assert len(f) == 1 and f.iloc[0]["end"] == pd.Timestamp("2024-03-31")
