"""The stages behind ``python -m research.fundamental_ls``.

Each stage reads the artefacts of the one before it, skips work already on
disk unless ``force``, and writes parquet through ``backtest.writers``. A
``tag`` sandboxes a subset run under ``data/fundamental_ls/<tag>/`` so a smoke
test never overwrites the full build; the EDGAR and Alpaca caches are shared.
"""
from __future__ import annotations

import logging
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Sequence

import pandas as pd

from backtest.writers import read_frame, write_frame

from . import DATA, FACTS_FROM, OUT, START
from . import edgar as E
from . import gics as G
from . import panel as PN
from . import prices as P
from . import universe as U
from . import validate as V

log = logging.getLogger(__name__)

VENDOR_TICKERS = ("NVDA", "AMD")   # have Robinhood annuals under data/fundamentals/


class Paths:
    """Where every artefact of one build lives."""

    def __init__(self, tag: str | None = None) -> None:
        self.data = DATA / tag if tag else DATA
        self.out = OUT / tag if tag else OUT
        self.assets_raw = self.data / "assets_raw.parquet"
        self.universe = self.data / "universe.parquet"
        self.name_index = DATA / "name_index.parquet"          # shared: not universe-specific
        self.fetch_progress = self.data / "fetch_progress.parquet"
        self.splits = DATA / "splits.parquet"                   # shared: market-wide
        self.prices_monthly = self.data / "prices_monthly.parquet"
        self.gics_ssga = DATA / "gics_ssga.parquet"                # shared: market-wide
        self.pull_manifest = self.data / "pull_manifest.parquet"
        self.facts_pit = self.data / "facts_pit.parquet"
        self.facts_restated = self.data / "facts_restated.parquet"
        self.facts_std = self.data / "facts_std.parquet"
        self.fundamentals_q = self.data / "fundamentals_q.parquet"
        self.panel_monthly = self.data / "panel_monthly.parquet"
        self.review_unmatched = self.out / "review_unmatched.csv"
        self.review_discovery = self.out / "review_discovery.csv"


def _require(path: Path, stage: str) -> None:
    if not path.is_file():
        raise SystemExit(f"{path} is missing — run the `{stage}` stage first")


def _last_settled() -> str:
    return (date.today() - timedelta(days=1)).isoformat()


# -- universe -----------------------------------------------------------------


def stage_universe(paths: Paths, *, symbols: Sequence[str] | None = None,
                   force: bool = False, rps: float = E.DEFAULT_RPS) -> pd.DataFrame:
    if paths.universe.is_file() and not force:
        log.info("universe: cached %s", paths.universe)
        return read_frame(paths.universe)
    if paths.assets_raw.is_file() and not force:
        assets = read_frame(paths.assets_raw)
    else:
        assets = U.fetch_assets()
        write_frame(assets, paths.assets_raw, index=False)
    log.info("universe: %d assets (%d active)", len(assets), int((assets["status"] == "active").sum()))
    cands = U.candidates(assets)
    if symbols:
        wanted = {s.upper() for s in symbols}
        missing = wanted - set(cands["symbol"])
        if missing:
            log.warning("universe: requested symbols not in the candidate set: %s", sorted(missing))
        cands = cands[cands["symbol"].isin(wanted)]
    with E.EdgarClient(rps=rps) as edgar:
        tickers = edgar.company_tickers_exchange()
    uni = U.map_by_ticker(cands, tickers)
    for col in ("has_bars", "has_usgaap"):
        uni[col] = pd.NA
    uni["first_date"], uni["last_date"] = pd.NaT, pd.NaT
    uni["candidates"] = ""
    uni["gics_sector"], uni["gics_source"] = None, "none"
    log.info("universe: %d candidates, %d matched by ticker", len(uni),
             int((uni["match_method"] != "none").sum()))
    write_frame(uni, paths.universe, index=False)
    return uni


# -- prices -------------------------------------------------------------------


def _monthly_table(symbols: list[str], start: str, end: str) -> tuple[pd.DataFrame, dict]:
    """Monthly price table for ``symbols`` from the bar cache, plus the raw daily frames."""
    raw = P.load_daily(symbols, start, end, "raw")
    adj = P.load_daily(symbols, start, end, "all")
    ends = P.month_ends(start, end)
    table = P.monthly_price_table(raw["close"], raw["volume"], adj["close"], ends)
    return table, raw


def _update_spans(uni: pd.DataFrame, table: pd.DataFrame, raw_close: pd.DataFrame,
                  assets: pd.DataFrame | None) -> pd.DataFrame:
    """Stamp has_bars / first_date / last_date / symbol_reused onto the universe."""
    uni = uni.set_index("symbol")
    reused = P.detect_reused_symbols(raw_close, assets).set_index("symbol")
    uni["has_bars"] = uni.index.isin(raw_close.columns)
    span = table.reset_index().groupby("symbol")[["first_date", "last_date"]].first()
    uni["first_date"] = span["first_date"].reindex(uni.index)
    uni["last_date"] = span["last_date"].reindex(uni.index)
    prior = uni["symbol_reused"].astype("boolean").fillna(False).astype(bool) if "symbol_reused" in uni \
        else pd.Series(False, index=uni.index)
    uni["symbol_reused"] = reused["symbol_reused"].reindex(uni.index).fillna(False).astype(bool) | prior
    return uni.reset_index()


def stage_prices(paths: Paths, *, start: str = START, end: str | None = None,
                 force: bool = False) -> pd.DataFrame:
    _require(paths.universe, "universe")
    uni = read_frame(paths.universe)
    symbols = sorted(uni["symbol"].unique())
    end = end or _last_settled()
    for adjustment in ("raw", "all"):
        P.fetch_bars(symbols, start, end, adjustment,
                     progress_path=None if force else paths.fetch_progress)
    if paths.splits.is_file() and not force:
        splits = read_frame(paths.splits)
    else:
        splits = P.fetch_splits(start="2015-01-01", end=end)
        write_frame(splits, paths.splits, index=False)
    table, raw = _monthly_table(symbols, start, end)
    log.info("prices: %d symbols with bars, %d splits", raw["close"].shape[1], len(splits))
    write_frame(table, paths.prices_monthly)
    assets = read_frame(paths.assets_raw) if paths.assets_raw.is_file() else None
    uni = _update_spans(uni, table, raw["close"], assets)
    write_frame(uni, paths.universe, index=False)
    log.info("prices: %d month-ends x %d symbols -> %s", table.index.get_level_values(0).nunique(),
             int(uni["has_bars"].sum()), paths.prices_monthly)
    return table


# -- match --------------------------------------------------------------------


DISCOVERED_EXCHANGE = "DELISTED"


def stage_match(paths: Paths, *, start: str = START, end: str | None = None,
                symbols: Sequence[str] | None = None, force: bool = False,
                rps: float = E.DEFAULT_RPS) -> pd.DataFrame:
    """Two recoveries of delisted names, then the review file.

    1. Inactive Alpaca assets that kept their ticker: name-match against the
       frames index, confirmed by the filer's own 10-K/10-Q dates.
    2. Filers in the frames index with no current ticker (Alpaca lists most of
       them under a CUSIP, or not at all): the ticker embedded in their
       10-K/10-Q document names, confirmed by Alpaca serving bars under it
       inside the filer's reporting window.
    """
    _require(paths.prices_monthly, "prices")
    uni = read_frame(paths.universe)
    table = read_frame(paths.prices_monthly)
    end = end or _last_settled()
    with E.EdgarClient(rps=rps) as edgar:
        if paths.name_index.is_file() and not force:
            index = read_frame(paths.name_index)
        else:
            index = U.frames_name_index(edgar)
            write_frame(index, paths.name_index, index=False)
        log.info("match: name index has %d (cik, name) pairs", len(index))

        has_bars = uni["has_bars"].fillna(False).astype(bool)
        unmatched = uni[(uni["match_method"] == "none") & has_bars]
        windows = uni[has_bars].set_index("symbol")[["first_date", "last_date"]]
        matched = U.map_by_name(unmatched, index, edgar, windows)
        if not matched.empty:
            uni = uni.set_index("symbol")
            m = matched.set_index("symbol")
            for col in ("cik", "sec_name", "match_method", "match_score", "candidates"):
                uni.loc[m.index, col] = m[col]
            uni = uni.reset_index()
        log.info("match: name-matched %d of %d unmatched inactive assets",
                 int((matched["match_method"] != "none").sum()) if not matched.empty else 0, len(unmatched))

        known_ciks = uni["cik"].dropna().astype(int)
        # Only symbols that already have a filer "own" their ticker. An unmatched
        # inactive asset with the same symbol is the very row a derivation fills.
        mapped_symbols = uni.loc[uni["cik"].notna(), "symbol"]
        cands, rejected = U.discover_delisted(edgar, index, known_ciks=known_ciks,
                                              known_symbols=mapped_symbols, symbols=symbols)
    log.info("match: %d delisted filers with a document-derived ticker, %d rejected",
             len(cands), len(rejected))
    confirmed = pd.DataFrame()
    if not cands.empty:
        new_symbols = sorted(cands["symbol"].unique())
        for adjustment in ("raw", "all"):
            P.fetch_bars(new_symbols, start, end, adjustment,
                         progress_path=None if force else paths.fetch_progress)
        raw = P.load_daily(new_symbols, start, end, "raw")
        spans = pd.DataFrame({"first_date": raw["close"].apply(lambda s: s.first_valid_index()),
                              "last_date": raw["close"].apply(lambda s: s.last_valid_index())})
        ok = U.confirm_with_bars(cands, spans)
        confirmed = cands[ok].copy()
        unconfirmed = cands[~ok].assign(reason="no bars inside the reporting window")
        rejected = pd.concat([rejected, unconfirmed[["cik", "sec_name", "symbol", "reason"]]],
                             ignore_index=True)
        log.info("match: %d of %d document-derived tickers confirmed by bars", len(confirmed), len(cands))
    if not confirmed.empty:
        # A confirmed ticker that is already an (unmatched) asset row gets its CIK
        # there; only genuinely new symbols are appended.
        existing = uni["symbol"].isin(confirmed["symbol"])
        if existing.any():
            uni = uni.set_index("symbol")
            fill = confirmed.set_index("symbol")
            hit = uni.index[uni.index.isin(fill.index)]
            uni.loc[hit, "cik"] = fill.loc[hit, "cik"].values
            uni.loc[hit, "sec_name"] = fill.loc[hit, "sec_name"].values
            uni.loc[hit, "match_method"] = "document"
            uni.loc[hit, "match_score"] = fill.loc[hit, "n_docs"].astype(float).values
            uni = uni.reset_index()
            log.info("match: %d document-derived tickers filled existing asset rows", len(hit))
            confirmed = confirmed[~confirmed["symbol"].isin(hit)]
    if not confirmed.empty:
        rows = pd.DataFrame({
            "symbol": confirmed["symbol"], "name": confirmed["sec_name"],
            "exchange": DISCOVERED_EXCHANGE, "status": "delisted", "tradable": False,
            "shortable": False, "asof": pd.Timestamp(date.today()), "symbol_reused": False,
            "symbol_key": confirmed["symbol_key"], "name_norm": confirmed["name_norm"],
            "cik": confirmed["cik"].astype("Int64"), "sec_name": confirmed["sec_name"],
            "match_method": "document", "match_score": confirmed["n_docs"].astype(float),
            "candidates": "", "has_bars": True, "has_usgaap": pd.NA,
            "first_date": pd.NaT, "last_date": pd.NaT,
        })
        uni = pd.concat([uni[~uni["symbol"].isin(rows["symbol"])], rows], ignore_index=True)
        uni["cik"] = uni["cik"].astype("Int64")

    symbols_all = sorted(uni["symbol"].unique())
    table, raw = _monthly_table(symbols_all, start, end)
    write_frame(table, paths.prices_monthly)
    assets = read_frame(paths.assets_raw) if paths.assets_raw.is_file() else None
    uni = _update_spans(uni, table, raw["close"], assets)
    write_frame(uni, paths.universe, index=False)
    log.info("match: %s", uni["match_method"].value_counts().to_dict())

    review = U.review_unmatched(uni, table)
    paths.review_unmatched.parent.mkdir(parents=True, exist_ok=True)
    review.to_csv(paths.review_unmatched, index=False)
    rejected.to_csv(paths.review_discovery, index=False)
    log.info("match: %d liquid names unmatched -> %s; %d discovery rejections -> %s",
             len(review), paths.review_unmatched, len(rejected), paths.review_discovery)
    return uni


# -- gics ---------------------------------------------------------------------


def stage_gics(paths: Paths, *, force: bool = False) -> pd.DataFrame:
    """Exact GICS sectors from the Select Sector SPDR holdings, SIC-inferred for the rest."""
    _require(paths.universe, "universe")
    uni = read_frame(paths.universe)
    labelled = G.fetch_sector_holdings(force=force)
    G.write_snapshot(labelled, paths.gics_ssga)
    uni = G.assign_gics(uni, labelled)
    write_frame(uni, paths.universe, index=False)
    counts = uni["gics_source"].value_counts(dropna=False).to_dict()
    log.info("gics: sources %s", counts)
    acc = G.loo_accuracy(uni, labelled)
    log.info("gics: leave-one-out accuracy of the SIC tiers on %d labelled names: %.3f  by tier %s",
             acc["n"], acc["accuracy"] or 0, {t: round(v["accuracy"], 3) for t, v in acc["by_tier"].items()})
    return uni


# -- pull ---------------------------------------------------------------------


def stage_pull(paths: Paths, *, force: bool = False, refresh: bool = False,
               rps: float = E.DEFAULT_RPS) -> pd.DataFrame:
    _require(paths.universe, "universe")
    uni = read_frame(paths.universe)
    ciks = sorted(int(c) for c in uni["cik"].dropna().unique())
    previous = read_frame(paths.pull_manifest).set_index("cik") if paths.pull_manifest.is_file() else None
    rows = []
    t0 = time.time()
    with E.EdgarClient(rps=rps) as edgar:
        for i, cik in enumerate(ciks, 1):
            key = f"CIK{cik:010d}"
            sub = edgar.submissions(cik, force=force or refresh)
            meta = E.submissions_meta(sub)
            latest = meta.get("latest_report_filed")
            prev_latest = None
            if previous is not None and cik in previous.index:
                prev_latest = previous.loc[cik, "latest_report_filed"]
                prev_latest = None if pd.isna(prev_latest) else str(prev_latest)
            need = force or not edgar.cached("companyfacts", key) or (
                refresh and latest is not None and (prev_latest is None or latest > prev_latest))
            facts = edgar.companyfacts(cik, force=need)
            has_facts = bool(facts.get("facts")) and not facts.get("_not_found")
            rows.append({"cik": cik, "sec_name": meta.get("name"), "sic": meta.get("sic"),
                         "latest_report_filed": latest, "has_facts": has_facts,
                         "pulled_at": pd.Timestamp.now().floor("s")})
            if i % 200 == 0 or i == len(ciks):
                log.info("pull: [%d/%d] %d requests, %d cache hits, %.1f min", i, len(ciks),
                         edgar.requests, edgar.cache_hits, (time.time() - t0) / 60)
    manifest = pd.DataFrame(rows)
    write_frame(manifest, paths.pull_manifest, index=False)

    uni = uni.set_index("symbol")
    by_cik = manifest.set_index("cik")
    cik = uni["cik"]
    uni["has_usgaap"] = cik.map(by_cik["has_facts"]).astype("boolean").fillna(False).astype(bool)
    uni["sic"] = cik.map(by_cik["sic"]).astype("Int64")
    uni["ff12"] = uni["sic"].map(U.ff12).astype("int64")
    name_from_sec = cik.map(by_cik["sec_name"])
    uni["sec_name"] = uni["sec_name"].where(uni["sec_name"].notna(), name_from_sec)
    write_frame(uni.reset_index(), paths.universe, index=False)
    log.info("pull: %d CIKs, %d with us-gaap facts", len(manifest), int(manifest["has_facts"].sum()))
    return manifest


# -- panel --------------------------------------------------------------------


def stage_panel(paths: Paths, *, no_8k: bool = False, restated: bool = False,
                rps: float = E.DEFAULT_RPS) -> pd.DataFrame:
    for path, stage in ((paths.prices_monthly, "prices"), (paths.pull_manifest, "pull")):
        _require(path, stage)
    uni = read_frame(paths.universe)
    manifest = read_frame(paths.pull_manifest)
    table = read_frame(paths.prices_monthly)
    splits = read_frame(paths.splits) if paths.splits.is_file() else pd.DataFrame()
    ciks = sorted(int(c) for c in manifest.loc[manifest["has_facts"], "cik"])
    concepts = PN.whitelist()
    pit, late = [], []
    t0 = time.time()
    with E.EdgarClient(rps=rps) as edgar:
        for i, cik in enumerate(ciks, 1):
            long = E.facts_to_frame(edgar.companyfacts(cik), concepts, since=FACTS_FROM, cik=cik)
            if no_8k and not long.empty:
                long = long[~long["form"].astype(str).str.startswith("8-K")]
            if long.empty:
                continue
            pit.append(E.first_filed(long))
            if restated:
                late.append(E.last_filed(long))
            if i % 500 == 0 or i == len(ciks):
                log.info("panel: parsed [%d/%d] %.1f min", i, len(ciks), (time.time() - t0) / 60)
    facts = pd.concat(pit, ignore_index=True) if pit else E._empty_facts()
    write_frame(facts, paths.facts_pit, index=False)
    if restated and late:
        write_frame(pd.concat(late, ignore_index=True), paths.facts_restated, index=False)
    log.info("panel: %d first-filed facts for %d filers", len(facts), facts["cik"].nunique())

    std = PN.standardise(facts)
    write_frame(std, paths.facts_std, index=False)
    quarters, stats = PN.quarterlise(std)
    log.info("panel: quarterlise %s", stats)
    ttms = PN.ttm(quarters)
    insts = PN.instants(std)
    long = pd.concat([
        quarters.assign(kind="flow"),
        ttms.assign(kind="ttm", period_start=pd.NaT, inputs="TTM", form=None, concept=None),
        insts.assign(kind="instant", period_start=pd.NaT, derived=False, inputs="I"),
    ], ignore_index=True)[["cik", "item", "kind", "period_start", "period_end", "value", "filed",
                           "derived", "inputs", "form", "concept"]]
    write_frame(long, paths.fundamentals_q, index=False)

    filings = E.filings_from_facts(facts)
    panel = PN.build_panel(table, uni, quarters, ttms, insts, splits, filings)
    write_frame(panel, paths.panel_monthly)
    log.info("panel: %d rows x %d columns, %d members -> %s", len(panel), panel.shape[1],
             int(panel["is_member"].sum()), paths.panel_monthly)
    return panel


# -- validate -----------------------------------------------------------------


def stage_validate(paths: Paths, *, frames: bool = True, rps: float = E.DEFAULT_RPS) -> dict:
    _require(paths.panel_monthly, "panel")
    panel = read_frame(paths.panel_monthly)
    long = read_frame(paths.fundamentals_q)
    std = read_frame(paths.facts_std)
    splits = read_frame(paths.splits) if paths.splits.is_file() else pd.DataFrame()
    uni = read_frame(paths.universe)
    quarters = long[long["kind"] == "flow"]
    insts = long[long["kind"] == "instant"]
    vendor = {}
    by_symbol = uni.dropna(subset=["cik"]).set_index("symbol")["cik"]
    for ticker in VENDOR_TICKERS:
        if ticker in by_symbol.index:
            vendor[ticker] = int(by_symbol[ticker])
    edgar = E.EdgarClient(rps=rps) if frames else None
    try:
        return V.run_all(panel, quarters, std, insts, splits, uni, edgar=edgar,
                         out_dir=paths.out, vendor_tickers=vendor)
    finally:
        if edgar is not None:
            edgar.close()


STAGES = ("universe", "prices", "match", "gics", "pull", "panel", "validate")
