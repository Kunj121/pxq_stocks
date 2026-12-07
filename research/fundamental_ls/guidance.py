"""Guidance events from Benzinga headlines, and what the price did next.

Guidance is text in the earnings release, not an XBRL number, so the panel
cannot carry it. Benzinga writes it as structured one-liners — "WEX Raises
FY2018 EPS Guidance from $7.30-7.70 to $7.75-8.15 vs $7.68 Est", "Apple Sees
Q1 Sales $84B-$87B vs $85.3B Est.", "Home Depot Reiterates FY24 Outlook" —
and Alpaca serves Benzinga's archive from 2016 over the same REST credentials
the bars come from (the historical lane; nothing here reaches an order).

The pull is restricted: for each filer the earnings 8-Ks (Item 2.02) in the
cached SEC submissions give the release dates, and only the three days around
each are fetched. Every headline is classified by the verb (raise, lower,
reaffirm, withdraw, or a new "sees" level), the metric (EPS, revenue, other),
the period, and where the headline states them, the new range, the prior
range and the consensus — so a "sees" line can be scored against consensus.

The event study maps each headline to the session that could first trade on
it (pre-market: that day; after the open: the next session), takes the
symbol's return minus SPY's, and sums it over the reaction day and the
following 5, 20 and 60 sessions, by direction.

    python -m research.fundamental_ls.guidance --top 50     # pull, parse, study
"""
from __future__ import annotations

import argparse
import gzip
import json
import logging
import re
import sys
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from backtest.client import AlpacaClient
from backtest.data import load_bars
from backtest.writers import read_frame, write_frame

from . import DATA, OUT, START
from .baseline import nw_tstat
from .panel import _ns

log = logging.getLogger(__name__)

NEWS_PATH = "/v1beta1/news"
EARNINGS_ITEM = "2.02"
NEWS_DIR = DATA / "news"
MARKET_TZ = "America/New_York"

# -- earnings release dates from the cached submissions -----------------------


def _release_dates(block: dict) -> list[str]:
    return [d for f, d, items in zip(block.get("form", []), block.get("filingDate", []), block.get("items", []))
            if str(f).startswith("8-K") and EARNINGS_ITEM in str(items)]


def earnings_dates(cik: int, cache_dir: Path | None = None) -> pd.DatetimeIndex:
    """Filing dates of the filer's 8-Ks carrying Item 2.02 (results of operations).

    The main submissions file holds only the latest 1,000 filings, which for a
    filer with many Form 4s reaches back a year or two; the older filings sit
    in the archive files it names (``CIK...-submissions-001.json``), read here
    when :func:`fetch_submission_archives` has cached them.
    """
    cache_dir = Path(cache_dir or DATA / "edgar" / "submissions")
    path = cache_dir / f"CIK{int(cik):010d}.json.gz"
    if not path.is_file():
        return pd.DatetimeIndex([])
    payload = json.loads(gzip.decompress(path.read_bytes()))
    filings = payload.get("filings") or {}
    dates = _release_dates(filings.get("recent") or {})
    for archive in filings.get("files") or []:
        apath = cache_dir / (str(archive.get("name", "")).replace(".json", "") + ".json.gz")
        if apath.is_file():
            dates += _release_dates(json.loads(gzip.decompress(apath.read_bytes())))
    return pd.DatetimeIndex(sorted(set(pd.to_datetime(dates))))


def fetch_submission_archives(ciks: Iterable[int], edgar=None) -> int:
    """Cache the older-filings archives each filer's submissions file names. Returns the count fetched."""
    from .edgar import EdgarClient
    owns = edgar is None
    edgar = edgar or EdgarClient()
    fetched = 0
    try:
        for cik in ciks:
            payload = edgar.submissions(int(cik))
            for archive in (payload.get("filings") or {}).get("files") or []:
                name = str(archive.get("name", ""))
                if not name:
                    continue
                key = name.replace(".json", "")
                if not edgar.cached("submissions", key):
                    edgar._cached_json("submissions", key, f"https://data.sec.gov/submissions/{name}")
                    fetched += 1
    finally:
        if owns:
            edgar.close()
    return fetched


def release_windows(dates: Iterable[pd.Timestamp], before_days: int = 1, after_days: int = 1) -> list[tuple[str, str]]:
    """UTC windows wide enough for a pre-market or after-close release on each date."""
    out = []
    for d in pd.DatetimeIndex(dates):
        start = (d - pd.Timedelta(days=before_days)).strftime("%Y-%m-%dT12:00:00Z")
        end = (d + pd.Timedelta(days=after_days + 1)).strftime("%Y-%m-%dT00:00:00Z")
        out.append((start, end))
    return out


# -- the pull -----------------------------------------------------------------


def fetch_headlines(client: AlpacaClient, symbol: str, start: str, end: str) -> list[dict]:
    rows = []
    params = {"symbols": symbol, "start": start, "end": end, "limit": 50, "sort": "asc",
              "include_content": "false", "exclude_contentless": "false"}
    for page in client.paginate(NEWS_PATH, params):
        for a in page.get("news") or []:
            rows.append({"id": int(a["id"]), "created_at": a["created_at"], "headline": a.get("headline") or "",
                         "symbols": ",".join(a.get("symbols") or []), "source": a.get("source") or "",
                         "url": a.get("url") or "", "symbol": symbol})
    return rows


def pull(symbol_ciks: dict[str, int], *, client: AlpacaClient | None = None,
         news_dir: Path | None = None, since: str = START) -> pd.DataFrame:
    """Headlines around every earnings release for each symbol, cached per symbol.

    Windows already in the symbol's manifest are not refetched.
    """
    news_dir = Path(news_dir or NEWS_DIR)
    news_dir.mkdir(parents=True, exist_ok=True)
    owns = client is None
    client = client or AlpacaClient()
    frames = []
    try:
        for i, (symbol, cik) in enumerate(symbol_ciks.items(), 1):
            path = news_dir / f"{symbol}.parquet"
            manifest = news_dir / f"{symbol}.windows.json"
            done = set(json.loads(manifest.read_text())) if manifest.is_file() else set()
            have = read_frame(path) if path.is_file() else pd.DataFrame()
            dates = earnings_dates(cik)
            dates = dates[dates >= pd.Timestamp(since)]
            rows, new_windows = [], []
            for start, end in release_windows(dates):
                key = f"{start}|{end}"
                if key in done:
                    continue
                rows += fetch_headlines(client, symbol, start, end)
                new_windows.append(key)
            if rows or have.empty:
                frame = pd.concat([have, pd.DataFrame(rows)], ignore_index=True) if rows else have
                if not frame.empty:
                    frame = frame.drop_duplicates("id").sort_values("created_at").reset_index(drop=True)
                    write_frame(frame, path, index=False)
                have = frame
            manifest.write_text(json.dumps(sorted(done | set(new_windows))))
            frames.append(have)
            log.info("guidance: [%d/%d] %s: %d release windows, %d headlines cached", i, len(symbol_ciks),
                     symbol, len(dates), len(have))
    finally:
        if owns:
            client.close()
    out = pd.concat([f for f in frames if not f.empty], ignore_index=True) if frames else pd.DataFrame()
    return out


# -- the parser ---------------------------------------------------------------

VERBS = {
    "raises": 1, "raise": 1, "boosts": 1, "lifts": 1, "increases": 1, "hikes": 1, "ups": 1,
    "lowers": -1, "cuts": -1, "reduces": -1, "trims": -1, "slashes": -1,
    "reaffirms": 0, "reiterates": 0, "maintains": 0, "affirms": 0, "backs": 0, "confirms": 0,
    "narrows": 0, "updates": 0, "adjusts": 0,
    "withdraws": None, "suspends": None, "pulls": None,
}
_CONTEXT = re.compile(r"\b(Guidance|Outlook|Forecast|Sees|Expects|Guides|View|Targets?)\b", re.I)
_NOISE = re.compile(r"Price Target|Maintains (Buy|Hold|Sell|Neutral|Outperform|Overweight|Underweight|Market Perform|"
                    r"Equal-Weight|Positive|Negative|Sector)|Upgrades|Downgrades|Initiates|Analyst|Options|"
                    r"Earnings Preview|Earnings Scheduled|Stocks To Watch|Why .* Stock|Top \d", re.I)
_VERB = re.compile(r"\b(" + "|".join(VERBS) + r")\b", re.I)
_SEES = re.compile(r"\b(Sees|Expects|Guides|Now Expects|Now Sees)\b", re.I)
_METRIC_EPS = re.compile(r"\b(EPS|Earnings Per Share|Net Income|Profit)\b", re.I)
_METRIC_REV = re.compile(r"\b(Revenue|Revenues|Sales|Net Sales|Bookings)\b", re.I)
_PERIOD = re.compile(r"\b(FY\s?'?\d{2,4}|Q[1-4](?:\s?FY)?(?:\s?'?\d{2,4})?|(?:Full[- ]Year|Fiscal)\s?'?\d{2,4}|20\d{2})\b", re.I)
_NUM = r"\$?\s?(\d+(?:[.,]\d+)?)\s?([BMKbmk])?"
_RANGE = re.compile(_NUM + r"(?:\s?(?:-|–|to)\s?" + _NUM + r")?")
_CONSENSUS = re.compile(r"(?:vs\.?|versus|against)\s+(?:a\s+)?(?:consensus\s+(?:of\s+)?)?" + _NUM + r"\s*(?:Est|Consensus|Estimate)",
                        re.I)
_CONSENSUS2 = re.compile(r"consensus\s+(?:of\s+|estimate\s+of\s+)?" + _NUM, re.I)
_PRIOR = re.compile(r"(?:from|prior(?:\s+guidance)?(?:\s+of)?|previously|vs\.?\s+prior(?:\s+guidance)?(?:\s+of)?)\s+" +
                    _NUM + r"(?:\s?(?:-|–|to)\s?" + _NUM + r")?", re.I)
_MONEY_RANGE = re.compile(r"\$\s?(\d+(?:[.,]\d+)?)\s?([BMKbmk])?(?:\s?(?:-|–|to)\s?\$?\s?(\d+(?:[.,]\d+)?)\s?([BMKbmk])?)?")
_NEW = re.compile(r"(?:\bto\b|\bof\b|Sees|Expects|Guides|Now Expects|Now Sees|At Least|Approximately|About|~)\s+"
                  r"(?:Adj\.?\s+|Adjusted\s+|GAAP\s+|Non-GAAP\s+|Core\s+)?(?:EPS|Revenue|Revenues|Sales|Net Sales)?\s*(?:Of\s+|At Least\s+|About\s+|~)?"
                  + _NUM + r"(?:\s?(?:-|–|to)\s?" + _NUM + r")?", re.I)
_SCALE = {"b": 1e9, "m": 1e6, "k": 1e3, None: 1.0, "": 1.0}


def _value(num: str | None, unit: str | None) -> float | None:
    if num is None:
        return None
    return float(num.replace(",", "")) * _SCALE[(unit or "").lower() or None]


def _range(match) -> tuple[float | None, float | None]:
    if match is None:
        return None, None
    g = match.groups()
    lo = _value(g[0], g[1])
    hi = _value(g[2], g[3]) if len(g) > 2 and g[2] else lo
    if lo is not None and hi is not None and hi < lo and (g[3] or g[1]) and (g[3] or "") != (g[1] or ""):
        hi = _value(g[2], g[1])          # "$1.59B-1.62B": the unit belongs to both ends
    return lo, hi


def parse_headline(headline: str) -> dict | None:
    """Classify one headline; ``None`` when it is not a guidance line."""
    h = headline.strip()
    if not _CONTEXT.search(h) or _NOISE.search(h):
        return None
    verb = _VERB.search(h)
    direction = None
    kind = None
    if verb:
        kind = verb.group(1).lower()
        direction = VERBS[kind]
        if direction is None:
            kind = "withdraws"
    elif _SEES.search(h):
        kind = "sees"
    else:
        return None
    metric = "eps" if _METRIC_EPS.search(h) else ("revenue" if _METRIC_REV.search(h) else "other")
    period = _PERIOD.search(h)
    cons = _CONSENSUS.search(h) or _CONSENSUS2.search(h)
    consensus = _value(cons.group(1), cons.group(2)) if cons else None
    prior = _PRIOR.search(h)
    prior_lo, prior_hi = _range(prior)
    # The new level is the first dollar figure left once the consensus and the
    # prior range are taken out of the sentence.
    rest = h
    for m in (cons, prior):
        if m:
            rest = rest.replace(m.group(0), " ")
    new_lo, new_hi = _range(_MONEY_RANGE.search(rest))
    mid = (new_lo + new_hi) / 2 if new_lo is not None and new_hi is not None else None
    vs_consensus = float(np.sign(mid - consensus)) if mid is not None and consensus else np.nan
    prior_mid = (prior_lo + prior_hi) / 2 if prior_lo is not None and prior_hi is not None else None
    vs_prior = float(np.sign(mid - prior_mid)) if mid is not None and prior_mid is not None else np.nan
    if direction is None and kind == "sees":
        direction = vs_prior if not np.isnan(vs_prior) else np.nan
    return {"kind": kind, "direction": direction, "metric": metric,
            "period": period.group(1).upper().replace(" ", "") if period else "",
            "new_lo": new_lo, "new_hi": new_hi, "prior_lo": prior_lo, "prior_hi": prior_hi,
            "consensus": consensus, "vs_consensus": vs_consensus, "vs_prior": vs_prior}


def parse(headlines: pd.DataFrame) -> pd.DataFrame:
    """Guidance events, one per qualifying headline, with the trading session they reach."""
    if headlines.empty:
        return pd.DataFrame()
    rows = []
    for r in headlines.itertuples():
        parsed = parse_headline(r.headline)
        if parsed is None:
            continue
        rows.append({"symbol": r.symbol, "id": r.id, "created_at": r.created_at, "headline": r.headline, **parsed})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    ts = pd.to_datetime(out["created_at"], utc=True).dt.tz_convert(MARKET_TZ)
    out["ts"] = ts
    out["session"] = reaction_session(ts)
    return out


def reaction_session(ts: pd.Series) -> pd.Series:
    """The first regular session that can trade on a headline: same day if before
    09:30 ET on a weekday, else the next weekday. Holidays are resolved against
    the bars at study time."""
    local = ts.dt.tz_localize(None)
    before_open = (local.dt.hour * 60 + local.dt.minute) < 9 * 60 + 30
    day = local.dt.normalize()
    candidate = day.where(before_open, day + pd.Timedelta(days=1))
    # roll weekends forward
    dow = candidate.dt.dayofweek
    candidate = candidate + pd.to_timedelta(np.where(dow == 5, 2, np.where(dow == 6, 1, 0)), unit="D")
    return candidate


def daily_events(events: pd.DataFrame) -> pd.DataFrame:
    """One row per (symbol, session): the net direction of that day's guidance lines."""
    if events.empty:
        return pd.DataFrame()
    e = events.copy()
    e["dir"] = e["direction"].astype(float)
    e["vsc"] = e["vs_consensus"].astype(float)
    g = e.groupby(["symbol", "session"])
    out = g.agg(n_lines=("id", "size"), direction=("dir", lambda s: float(np.sign(s.sum())) if s.notna().any() else np.nan),
                any_raise=("dir", lambda s: bool((s > 0).any())), any_lower=("dir", lambda s: bool((s < 0).any())),
                any_withdraw=("kind", lambda s: bool((s == "withdraws").any())),
                vs_consensus=("vsc", lambda s: float(np.sign(s.sum())) if s.notna().any() else np.nan),
                headline=("headline", "first")).reset_index()
    out["label"] = np.select(
        [out["any_withdraw"], out["any_raise"] & ~out["any_lower"], out["any_lower"] & ~out["any_raise"],
         out["any_raise"] & out["any_lower"], out["direction"] == 0],
        ["withdraw", "raise", "lower", "mixed", "reaffirm"], default="new")
    return out


# -- the event study ----------------------------------------------------------

WINDOWS = ((1, 5), (1, 20), (1, 60))


def daily_returns(symbols: Iterable[str], start: str, end: str, benchmark: str = "SPY",
                  batch: int = 300) -> pd.DataFrame:
    """Daily split-and-dividend-adjusted returns, date x symbol, benchmark included."""
    symbols = sorted(set(symbols) | {benchmark})
    pieces = []
    for i in range(0, len(symbols), batch):
        try:
            close = load_bars(symbols[i:i + batch], start, end, "1Day", adjustment="all").close
        except Exception as exc:  # noqa: BLE001 - a batch with no bars at all
            log.warning("returns: batch %d skipped (%s)", i, exc)
            continue
        close.index = pd.DatetimeIndex(close.index).tz_localize(None).normalize()
        pieces.append(close)
    close = pd.concat(pieces, axis=1).sort_index()
    return close.pct_change()


def abnormal_returns(symbols: Iterable[str], start: str, end: str, benchmark: str = "SPY",
                     sectors: pd.Series | None = None, returns: pd.DataFrame | None = None) -> pd.DataFrame:
    """Daily symbol return minus a benchmark: SPY, or the equal-weight mean of the
    symbol's GICS sector across ``symbols`` when ``sectors`` (symbol -> sector) is given."""
    ret = returns if returns is not None else daily_returns(symbols, start, end, benchmark)
    if benchmark not in ret.columns and sectors is None:
        raise RuntimeError(f"benchmark {benchmark} has no bars in the returns frame")
    cols = [c for c in ret.columns if c != benchmark]
    if sectors is None:
        return ret[cols].sub(ret[benchmark], axis=0)
    out = pd.DataFrame(index=ret.index, columns=cols, dtype=float)
    sec = pd.Series(sectors).reindex(cols)
    for name, members in sec.groupby(sec).groups.items():
        block = ret[list(members)]
        out[list(members)] = block.sub(block.mean(axis=1), axis=0)
    return out


def event_study(days: pd.DataFrame, ar: pd.DataFrame) -> pd.DataFrame:
    """Per event: reaction-day abnormal return and cumulative abnormal returns after it."""
    if days.empty:
        return pd.DataFrame()
    sessions = ar.index
    pos = pd.Series(np.arange(len(sessions)), index=sessions)
    rows = []
    for r in days.itertuples():
        if r.symbol not in ar.columns:
            continue
        s = pd.Timestamp(r.session)
        idx = sessions.searchsorted(s)                      # first session on or after the candidate
        if idx >= len(sessions):
            continue
        col = ar[r.symbol].to_numpy()
        row = {"symbol": r.symbol, "session": sessions[idx], "label": r.label, "direction": r.direction,
               "vs_consensus": r.vs_consensus, "ar_0": col[idx]}
        for a, b in WINDOWS:
            seg = col[idx + a: idx + b + 1]
            row[f"car_{a}_{b}"] = float(np.nansum(seg)) if len(seg) == b - a + 1 and not np.isnan(seg).all() else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def unconditional(ar: pd.DataFrame, symbols: Iterable[str] | None = None, step: int = 5) -> pd.DataFrame:
    """The same statistics on every session (one in ``step``) for the same names, no event.

    Today's largest names became large by outperforming, so every event
    category drifts up against SPY; this row is what to subtract.
    """
    cols = [c for c in ar.columns if symbols is None or c in set(symbols)]
    sessions = ar.index[::step]
    days = pd.DataFrame([{"symbol": c, "session": s, "label": "unconditional", "direction": np.nan,
                          "vs_consensus": np.nan} for c in cols for s in sessions])
    return event_study(days, ar)


def attach_size(study: pd.DataFrame, panel: pd.DataFrame, q: int = 3) -> pd.DataFrame:
    """Market-cap tercile of each event's name at the month-end before the event (within the panel's members)."""
    if study.empty:
        return study
    mc = panel["market_cap"].reset_index()
    mc["bucket"] = mc.groupby("month_end")["market_cap"].transform(
        lambda x: pd.qcut(x.rank(method="first"), q, labels=["small", "mid", "large"]) if x.notna().sum() >= q else None)
    mc = mc.dropna(subset=["bucket"])
    mc["month_end"] = _ns(mc["month_end"])
    mc = mc.sort_values("month_end")
    st = study.copy()
    st["session"] = _ns(st["session"])
    st = st.sort_values("session")
    merged = pd.merge_asof(st, mc[["month_end", "symbol", "bucket"]].rename(columns={"month_end": "prior_month_end"}),
                           left_on="session", right_on="prior_month_end", by="symbol", direction="backward",
                           tolerance=pd.Timedelta(days=45))
    merged["size_bucket"] = merged["bucket"].astype(object).fillna("unknown")
    return merged.drop(columns=["bucket"])


def monthly_signal(days: pd.DataFrame, month_ends: pd.DatetimeIndex, lookback_days: int = 92) -> pd.DataFrame:
    """At each month-end, the most recent guidance within ``lookback_days``:
    ``vs_consensus`` sign, ``direction`` sign, and days since. Indexed (month_end, symbol)."""
    if days.empty:
        return pd.DataFrame()
    d = days[["symbol", "session", "direction", "vs_consensus", "label"]].copy()
    d["session"] = _ns(d["session"])
    d = d.sort_values("session")
    me = pd.DataFrame({"month_end": _ns(pd.Series(pd.DatetimeIndex(month_ends)))})
    syms = d["symbol"].unique()
    left = pd.DataFrame({"month_end": np.repeat(me["month_end"].values, len(syms)),
                         "symbol": np.tile(syms, len(me))})
    left["month_end"] = _ns(left["month_end"])
    left = left.sort_values("month_end")
    out = pd.merge_asof(left, d, left_on="month_end", right_on="session", by="symbol", direction="backward",
                        tolerance=pd.Timedelta(days=lookback_days))
    out["days_since"] = (out["month_end"] - out["session"]).dt.days
    out = out.dropna(subset=["session"]).rename(columns={"vs_consensus": "guidance_vs_consensus",
                                                          "direction": "guidance_direction"})
    return out.set_index(["month_end", "symbol"])[["guidance_vs_consensus", "guidance_direction", "label", "days_since"]]


def summarise(study: pd.DataFrame, by: str = "label") -> pd.DataFrame:
    cols = ["ar_0"] + [f"car_{a}_{b}" for a, b in WINDOWS]
    rows = []
    for key, g in study.groupby(by):
        row = {by: key, "n": int(len(g))}
        for c in cols:
            s = g[c].dropna()
            row[f"{c}_mean"] = float(s.mean()) if len(s) else np.nan
            row[f"{c}_median"] = float(s.median()) if len(s) else np.nan
            row[f"{c}_t"] = float(s.mean() / s.std() * np.sqrt(len(s))) if len(s) > 2 and s.std() > 0 else np.nan
            row[f"{c}_hit"] = float((s > 0).mean()) if len(s) else np.nan
        rows.append(row)
    return pd.DataFrame(rows).set_index(by)


# -- driver -------------------------------------------------------------------


def model_names() -> dict[str, int]:
    """Every symbol that was ever in the modelling universe, symbol -> CIK."""
    panel = read_frame(DATA / "panel_monthly.parquet")[["in_model", "primary_symbol", "cik"]]
    ever = panel[panel["in_model"] & panel["primary_symbol"]].reset_index().groupby("symbol")["cik"].first()
    return {s: int(c) for s, c in ever.items()}


def top_names(n: int) -> dict[str, int]:
    """The n largest S&P 500 members by market cap at the latest month-end, symbol -> CIK."""
    panel = read_frame(DATA / "panel_monthly.parquet")[["market_cap", "is_member", "primary_symbol", "gics_source", "cik"]]
    me = panel.index.get_level_values("month_end")
    last = panel[(me == me.max()) & panel["is_member"] & panel["primary_symbol"] & (panel["gics_source"] == "ssga")]
    top = last.sort_values("market_cap", ascending=False).head(n)
    return {s: int(c) for s, c in zip(top.index.get_level_values("symbol"), top["cik"])}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.fundamental_ls.guidance")
    ap.add_argument("--top", type=int, default=50, help="largest S&P 500 names by market cap")
    ap.add_argument("--symbols", help="comma-separated symbols instead of --top")
    ap.add_argument("--universe", choices=("top", "model"), default="top",
                    help="'model': every name ever in the modelling universe")
    ap.add_argument("--no-pull", action="store_true", help="parse and study what is cached")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "backtest.client", "backtest.data"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.symbols:
        uni = read_frame(DATA / "universe.parquet").dropna(subset=["cik"]).set_index("symbol")["cik"]
        names = {s.upper(): int(uni[s.upper()]) for s in args.symbols.split(",") if s.upper() in uni.index}
    elif args.universe == "model":
        names = model_names()
    else:
        names = top_names(args.top)
    log.info("guidance: %d names: %s", len(names), " ".join(list(names)[:20]) + (" ..." if len(names) > 20 else ""))
    tag = "model" if args.universe == "model" else ("symbols" if args.symbols else f"top{args.top}")

    if args.no_pull:
        frames = [read_frame(NEWS_DIR / f"{s}.parquet") for s in names if (NEWS_DIR / f"{s}.parquet").is_file()]
        headlines = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    else:
        n = fetch_submission_archives(names.values())
        log.info("guidance: %d older-filings archives fetched from EDGAR", n)
        headlines = pull(names)
    log.info("guidance: %d headlines in release windows", len(headlines))
    events = parse(headlines)
    days = daily_events(events)
    log.info("guidance: %d guidance lines -> %d symbol-days; labels %s", len(events), len(days),
             days["label"].value_counts().to_dict() if len(days) else {})
    out = Path(OUT)
    write_frame(events.drop(columns=["ts"]) if "ts" in events else events, out / f"guidance_events_{tag}.parquet", index=False)
    write_frame(days, out / f"guidance_days_{tag}.parquet", index=False)

    panel = read_frame(DATA / "panel_monthly.parquet")[["market_cap", "gics_sector", "in_model", "primary_symbol"]]
    # Bars only up to the panel's last date: that span is in the cache, so no
    # batch goes to the network (a dropped connection mid-run cost the SPY batch once).
    end = pd.Timestamp(panel.index.get_level_values("month_end").max()).strftime("%Y-%m-%d")
    sectors = panel.reset_index().dropna(subset=["gics_sector"]).groupby("symbol")["gics_sector"].last()
    returns = daily_returns(names, START, end)
    results = {}
    for bench in ("spy", "sector"):
        ar = abnormal_returns(names, START, end, returns=returns, sectors=sectors if bench == "sector" else None)
        step = 5 if len(names) <= 500 else 21          # ~0.4M reference windows for the wide universe
        study = pd.concat([event_study(days, ar), unconditional(ar, names, step=step)], ignore_index=True)
        study = attach_size(study, panel)
        write_frame(study, out / f"guidance_study_{tag}_{bench}.parquet", index=False)
        results[bench] = study
    pd.set_option("display.width", 240)
    print(f"\nparse coverage: {len(events)} guidance lines from {len(headlines)} headlines; "
          f"{events['consensus'].notna().mean():.0%} carry a consensus, {events['prior_lo'].notna().mean():.0%} a prior range")
    for bench, study in results.items():
        print(f"\n==== abnormal return vs {bench.upper()} ====")
        summ = summarise(study, "label")
        u = summ.loc["unconditional"]
        print(summ[["n", "ar_0_mean", "ar_0_t", "ar_0_hit", "car_1_20_mean", "car_1_20_t", "car_1_60_mean", "car_1_60_t", "car_1_60_median"]].round(4).to_string())
        sub = study[study["vs_consensus"].notna()].copy()
        sub["vs"] = np.where(sub["vs_consensus"] > 0, "above consensus", np.where(sub["vs_consensus"] < 0, "below consensus", "in line"))
        print("\nby new guidance vs consensus:")
        print(summarise(sub, "vs")[["n", "ar_0_mean", "ar_0_t", "car_1_20_mean", "car_1_20_t", "car_1_60_mean", "car_1_60_t"]].round(4).to_string())
        ex = summ.loc[[i for i in summ.index if i != "unconditional"], ["n"]].copy()
        for c in ("ar_0", "car_1_20", "car_1_60"):
            ex[f"{c}_excess"] = (summ[f"{c}_mean"] - u[f"{c}_mean"]) * 100
        print("\nexcess over the unconditional drift (pp):"); print(ex.round(2).to_string())
        sz = sub[sub["vs"] != "in line"].copy()
        sz["group"] = sz["size_bucket"].astype(str) + " / " + sz["vs"]
        print("\nby size tercile (vs consensus):")
        print(summarise(sz, "group")[["n", "ar_0_mean", "ar_0_t", "car_1_20_mean", "car_1_20_t", "car_1_60_mean", "car_1_60_t"]].round(4).to_string())
        write_frame(summ, out / f"guidance_summary_{tag}_{bench}.parquet")

    # the monthly signal, scored like the baseline signals on the modelling universe
    sig_path = OUT / "baseline_signals.parquet"
    if sig_path.is_file():
        from .baseline import monthly_ic, summarise_series, decile_spread
        frame = read_frame(sig_path)
        month_ends = pd.DatetimeIndex(sorted(frame.index.get_level_values("month_end").unique()))
        sig = monthly_signal(days, month_ends)
        frame = frame.join(sig, how="left")
        for col in ("guidance_vs_consensus", "guidance_direction"):
            frame[col] = frame[col].astype(float)
        write_frame(frame[["ret_fwd", "gics_sector", "market_cap", "guidance_vs_consensus", "guidance_direction", "days_since"]],
                    out / f"guidance_signal_{tag}.parquet")
        print("\n==== as a monthly signal on the modelling universe (last guidance within 92 days) ====")
        for col in ("guidance_vs_consensus", "guidance_direction"):
            cov = frame[col].notna().groupby(level="month_end").sum()
            for neutral in (None, "gics_sector"):
                ic = monthly_ic(frame, col, neutral_by=neutral, min_names=100)
                st = summarise_series(ic)
                print(f"{col:24s} {'sector-neutral' if neutral else 'raw':15s} names/month {cov.mean():6.0f}  "
                      f"IC {st['mean']:+.4f}  t {st['t_nw']:+.2f}  hit {st['hit_rate']:.2f}  months {st['n_months']}")
            # a three-way sort: above vs below consensus / raised vs cut, equal-weight, next-month return
            sub = frame[frame[col].notna()]
            grp = sub.groupby([sub.index.get_level_values("month_end"), np.sign(sub[col])])["ret_fwd"].mean().unstack()
            if 1.0 in grp and -1.0 in grp:
                spread = (grp[1.0] - grp[-1.0]).dropna()
                st = summarise_series(spread)
                print(f"{'':24s} {'+1 minus -1 next-month return':31s} mean {st['mean']*100:+.2f}%  t {st['t_nw']:+.2f}  months {st['n_months']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
