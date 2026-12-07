"""Score sector news with prediction-market odds.

Markets: Polymarket child markets with >= PM_MIN_VOL dollars traded and Kalshi markets with
>= KS_MIN_VOL contracts, opened 2021 or later, from data/predmkt/*_events.parquet. Each is
mapped to sectors by the fixed keyword table SECTOR_KEYS on its event title + question;
broad questions (elections, recession, CPI, shutdown...) map to MARKET.

Weekly odds move: |p(Fri) - p(prev Fri)| of the Yes price, daily history (Polymarket
prices-history fidelity=1440; Kalshi daily candlesticks, bid/ask mid). Sector intensity =
sum over its mapped markets of move x log10(1 + volume), plus the MARKET intensity / 11.

Fixed before looking:
  O1  scoring:  week-t sector intensity vs |week-t relative SPDR return| (rank IC by week)
  O2  tone x size: next-week IC of news tone (sector_news) in high- vs low-intensity sector-weeks
  O3  drift:    next-week relative return x sign(week-t relative return), by intensity tercile.
                Positive in the top tercile = the market under-reacts to big news.
Rotation (O3): each week, in the top-intensity tercile of sectors, long those that rose
relative to the basket and short those that fell; equal weight, one week, 5 bp turnover.

    python research/predmkt/score.py --fetch     # daily histories (resumable), then report
"""
from __future__ import annotations

import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.predmkt.history import KALSHI, get  # noqa: E402

DATA = ROOT / "data" / "predmkt"
OUT = ROOT / "out" / "predmkt"
PM_MIN_VOL = 250_000
KS_MIN_VOL = 100_000
COST = 0.0005
SECTOR_KEYS = {
    "XLE": r"\boil\b|opec|crude|brent|\bwti\b|gas price|natural gas|\biran|hormuz|israel|saudi|venezuela|pipeline|drill|exxon|chevron|energy|lng|refin",
    "XLI": r"tariff|trade deal|trade war|defen[cs]e|\bnato\b|boeing|airline|\bfaa\b|railroad|shipping|infrastructure|\bwar\b|missile|strike on|invade|invasion|ceasefire|military",
    "XLF": r"\bfed\b|federal reserve|rate cut|rate hike|interest rate|\bfomc\b|powell|warsh|\bbank|recession|treasury|debt ceiling|stablecoin|crypto bill|\bsec\b|bitcoin reserve",
    "XLRE": r"\bfed\b|federal reserve|rate cut|rate hike|interest rate|\bfomc\b|mortgage|housing",
    "XLU": r"\bfed\b|federal reserve|rate cut|rate hike|interest rate|\bfomc\b|nuclear|power grid|electricity",
    "XLK": r"\bai\b|openai|nvidia|apple|microsoft|\bchip|semiconductor|export control|tsmc|intel\b|anthropic|xai|grok|gpt|quantum",
    "XLC": r"google|alphabet|\bmeta\b|facebook|netflix|tiktok|twitter|disney|warner|paramount|youtube|spotify",
    "XLY": r"tesla|amazon|retail|\bauto|consumer|starbucks|nike|mcdonald|airbnb|uber|cruise",
    "XLV": r"\bfda\b|drug|vaccine|\brfk\b|kennedy jr|medicare|medicaid|health|pharma|obamacare|\baca\b|pfizer|moderna|eli lilly|ozempic|glp",
    "XLP": r"\begg|grocery|food price|walmart|costco|coca|pepsi|tobacco",
    "XLB": r"copper|steel|aluminum|\bgold\b|lithium|rare earth|mining|fertili",
    "MARKET": r"president|election|recession|shutdown|\bgdp\b|\bcpi\b|inflation|jobs report|unemployment|supreme court|impeach|congress|senate|house of rep|government|tariff|s&p|nasdaq|stock market",
}
SECTORS = [k for k in SECTOR_KEYS if k != "MARKET"]


def select() -> pd.DataFrame:
    rows = []
    pm = pd.read_parquet(DATA / "polymarket_events.parquet")
    for e in pm.itertuples():
        for m in json.loads(e.markets):
            vol = float(m.get("volume") or 0)
            toks = m.get("tokens")
            if vol < PM_MIN_VOL or not toks:
                continue
            toks = json.loads(toks) if isinstance(toks, str) else toks
            rows.append({"venue": "polymarket", "id": m.get("conditionId"), "token": toks[0], "series": None,
                         "text": f"{e.title} | {m.get('q') or ''}", "volume": vol, "start": e.start or e.created,
                         "end": m.get("closedTime") or e.end})
    kf = DATA / "kalshi_events.parquet"
    ks = pd.read_parquet(kf) if kf.exists() else pd.DataFrame(columns=["markets"])
    for e in ks.itertuples():
        for m in json.loads(e.markets):
            vol = float(m.get("volume") or 0)
            if vol < KS_MIN_VOL:
                continue
            rows.append({"venue": "kalshi", "id": m["ticker"], "token": None, "series": e.series,
                         "text": f"{e.title} | {m.get('title') or ''}", "volume": vol,
                         "start": m.get("open_time") or e.open, "end": m.get("close_time") or e.close})
    df = pd.DataFrame(rows).drop_duplicates("id")
    df["start"] = pd.to_datetime(df.start, utc=True, errors="coerce", format="mixed")
    df["end"] = pd.to_datetime(df.end, utc=True, errors="coerce", format="mixed")
    df = df[(df.start >= "2021-01-01") & df.end.notna()]
    low = df.text.str.lower()
    for k, pat in SECTOR_KEYS.items():
        df[k] = low.str.contains(pat, regex=True)
    df = df[df[list(SECTOR_KEYS)].any(axis=1)]
    return df.reset_index(drop=True)


def daily_pm(token: str) -> pd.Series:
    h = get(f"https://clob.polymarket.com/prices-history?market={token}&interval=max&fidelity=1440").get("history", [])
    if not h:
        return pd.Series(dtype=float)
    s = pd.Series([x["p"] for x in h], index=pd.to_datetime([x["t"] for x in h], unit="s", utc=True))
    return s[~s.index.duplicated()]


def daily_ks(series: str, ticker: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    rows, s, stop = [], int(start.timestamp()), int(end.timestamp())
    while s < stop:
        e = min(s + 4000 * 86400, stop)
        for c in get(f"{KALSHI}/series/{series}/markets/{ticker}/candlesticks?start_ts={s}&end_ts={e}&period_interval=1440").get("candlesticks", []) or []:
            b, a = (c.get("yes_bid") or {}).get("close_dollars"), (c.get("yes_ask") or {}).get("close_dollars")
            if b not in (None, "") and a not in (None, ""):
                rows.append((c["end_period_ts"], (float(b) + float(a)) / 2))
        s = e
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series([r[1] for r in rows], index=pd.to_datetime([r[0] for r in rows], unit="s", utc=True))


def fetch(sel: pd.DataFrame) -> None:
    out = DATA / "daily"
    out.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(sel.itertuples()):
        f = out / f"{r.venue}_{re.sub(r'[^A-Za-z0-9_.-]', '_', r.id)[:120]}.parquet"
        if f.exists():
            continue
        s = daily_pm(r.token) if r.venue == "polymarket" else daily_ks(r.series, r.id, r.start, r.end + pd.Timedelta(days=1))
        s.rename("p").to_frame().to_parquet(f)
        if i % 200 == 0:
            print(f"{i}/{len(sel)} {r.venue} {r.text[:60]} {len(s)} days", flush=True)
        time.sleep(0.03)


def weekly_moves(sel: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for r in sel.itertuples():
        f = DATA / "daily" / f"{r.venue}_{re.sub(r'[^A-Za-z0-9_.-]', '_', r.id)[:120]}.parquet"
        if not f.exists():
            continue
        p = pd.read_parquet(f).p
        if len(p) < 3:
            continue
        # Friday-close sampling, 16:00 ET cut: shift by +8h so a print after Friday's close counts next week
        wk = p.groupby((p.index.tz_convert("America/New_York") + pd.Timedelta(hours=8)).tz_localize(None)
                       .to_period("W-FRI").end_time.normalize()).last()
        mv = wk.diff().abs().dropna()
        w = math.log10(1 + r.volume)
        for d, v in mv.items():
            rows.append({"week": d, "id": r.id, "move": v, "wmove": v * w, **{k: getattr(r, k) for k in SECTOR_KEYS}})
    return pd.DataFrame(rows)


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return x.mean() / x.std(ddof=1) * math.sqrt(len(x)) if len(x) > 2 else np.nan


def report(sel: pd.DataFrame) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    mv = weekly_moves(sel)
    print(f"{sel.id.nunique():,} markets selected ({(sel.venue == 'polymarket').sum()} Polymarket, {(sel.venue == 'kalshi').sum()} Kalshi); "
          f"{mv.id.nunique():,} with history; {len(mv):,} market-weeks")
    print("markets per sector:", {k: int(sel[k].sum()) for k in SECTOR_KEYS})
    inten = pd.DataFrame({k: mv[mv[k]].groupby("week").wmove.sum() for k in SECTOR_KEYS}).fillna(0)
    for k in SECTORS:
        inten[k] = inten[k] + inten["MARKET"] / len(SECTORS)
    it = inten[SECTORS].stack().rename("intensity").reset_index().rename(columns={"level_1": "sym"})

    w = pd.read_parquet(ROOT / "data" / "sector_mom" / "close_adj_1Day.parquet").resample("W-FRI").last()
    r0 = (w / w.shift(1) - 1)[SECTORS]
    r1 = (w.shift(-1) / w - 1)[SECTORS]
    # name the index levels to match `it`, or join() cross-joins week x date
    named = lambda x, n: x.rename_axis(["week", "sym"]).rename(n)  # noqa: E731
    rel0 = named(r0.sub(r0.mean(axis=1), axis=0).stack(), "rel0")
    rel1 = named(r1.sub(r1.mean(axis=1), axis=0).stack(), "rel1")
    raw1 = named(r1.stack(), "fwd1")
    p = it.set_index(["week", "sym"]).join(rel0).join(rel1).join(raw1).reset_index().dropna(subset=["rel0", "rel1"])
    p = p[p.week >= "2021-02-01"]
    assert not p.duplicated(["week", "sym"]).any() and p.groupby("week").size().max() <= len(SECTORS)
    tone = pd.read_parquet(ROOT / "out" / "sector_news" / "sector_week.parquet")[["week", "sym", "tone_ex"]]
    p = p.merge(tone, on=["week", "sym"], how="left")
    p["itile"] = p.groupby("week").intensity.transform(lambda x: pd.qcut(x.rank(method="first"), 3, labels=False))
    p.to_parquet(OUT / "sector_week_odds.parquet", index=False)
    print(f"{p.week.nunique()} weeks; median sector intensity {p.intensity.median():.3f}")

    ic = p.groupby("week").apply(lambda g: g.intensity.corr(g.rel0.abs(), method="spearman") if g.intensity.nunique() > 3 else np.nan).dropna()
    print(f"\nO1 scoring: rank IC(intensity, |same-week relative return|) {ic.mean():+.3f} (t {tstat(ic):+.2f}, {len(ic)} wks, hit {(ic > 0).mean():.0%})")
    mk = inten["MARKET"].reindex(r0.index).fillna(0)
    spy = (w.SPY / w.SPY.shift(1) - 1).abs()
    print(f"   market-wide: corr(MARKET intensity, |SPY week return|) {mk.corr(spy, method='spearman'):+.3f}")

    print("\nO2 tone x size: next-week rank IC of tone_ex within intensity groups")
    for lab, g in (("high intensity (top tercile)", p[p.itile == 2]), ("low (bottom two)", p[p.itile < 2])):
        g = g.dropna(subset=["tone_ex"])
        ic2 = g.groupby("week").apply(lambda x: x.tone_ex.corr(x.rel1, method="spearman") if x.tone_ex.nunique() > 2 else np.nan).dropna()
        print(f"   {lab:30s} IC {ic2.mean():+.3f} (t {tstat(ic2):+.2f}, {len(ic2)} wks)")

    print("\nO3 drift: next-week relative return x sign(this-week relative return), %/wk, by intensity tercile")
    p["cont"] = p.rel1 * np.sign(p.rel0)
    for t in (0, 1, 2):
        x = p[p.itile == t].groupby("week").cont.mean()
        print(f"   tercile {t} ({['low', 'mid', 'high'][t]}): {100 * x.mean():+.3f}%/wk (t {tstat(x):+.2f}, {len(x)} wks)")
    d = p[p.itile == 2].groupby("week").cont.mean() - p[p.itile == 0].groupby("week").cont.mean()
    print(f"   high - low: {100 * d.mean():+.3f}%/wk (t {tstat(d):+.2f})")
    h = sorted(p.week.unique())[len(p.week.unique()) // 2]
    for lab, g in (("1st half", p[p.week < h]), ("2nd half", p[p.week >= h])):
        x = g[g.itile == 2].groupby("week").cont.mean()
        print(f"   high tercile {lab}: {100 * x.mean():+.3f}%/wk (t {tstat(x):+.2f})")

    print("\nRotation (O3): top-intensity tercile each week, long relative winners / short relative losers, 1x each side")
    rets = {}
    for d, g in p[p.itile == 2].groupby("week"):
        L, S = g[g.rel0 > 0], g[g.rel0 < 0]
        if len(L) and len(S):
            rets[d] = L.fwd1.mean() - S.fwd1.mean() - 4 * COST
    r = pd.Series(rets).sort_index()
    eq = (1 + r).cumprod()
    print(f"   {len(r)} weeks: CAGR {100 * (eq.iloc[-1] ** (52 / len(r)) - 1):+.1f}%  vol {100 * r.std() * math.sqrt(52):.1f}%  "
          f"Sharpe {r.mean() / r.std() * math.sqrt(52):.2f}  MDD {100 * (eq / eq.cummax() - 1).min():.0f}%  t {tstat(r):+.2f}")
    r.to_frame("ls").to_parquet(OUT / "o3_rotation.parquet")
    top = mv.groupby("id").move.sum().sort_values(ascending=False).head(12)
    print("\nlargest cumulative odds movers:", [sel.set_index("id").text.get(i, "")[:70] for i in top.index])


def main() -> int:
    sel = select()
    if "--fetch-only" in sys.argv:
        venue = sys.argv[sys.argv.index("--venue") + 1] if "--venue" in sys.argv else None
        fetch(sel[sel.venue == venue] if venue else sel)
        return 0
    sel.to_parquet(DATA / "selected_markets.parquet", index=False)
    if "--fetch" in sys.argv:
        fetch(sel)
    report(sel)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
