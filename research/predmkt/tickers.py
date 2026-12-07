"""Score news on individual tickers with prediction-market odds.

Two kinds of market, both from data/predmkt/*_events.parquet (Polymarket >= PM_MIN_VOL dollars,
Kalshi >= KS_MIN_VOL contracts, opened 2021 or later):

  company  the market names a listed company (ALIASES, the S&P 500 names from the SSGA holdings,
           or a "(TICKER)" tag) and is not a price-level / mention / search-rank market (MECHANICAL),
           whose odds are the stock price restated.  Signed by SIGN_POS / SIGN_NEG on the text;
           unmatched markets stay unsigned (sign 0) and only enter the unsigned test.
  theme    war and oil markets mapped by hand to baskets (THEMES): Middle East escalation ->
           long defense + oil producers, short airlines; other wars -> defense; oil-price
           "above" markets -> oil producers, short airlines.  De-escalation wording flips the sign.

Daily odds: the last print stamped before midnight ET of trading day D (Polymarket stamps 00:00 UTC,
Kalshi 00:00 ET, both after the 16:00 close).  dp_D = p_D - p_{D-1 session}.
Stock: abnormal return = return - SPY return.  Same day = close D-1 -> close D.  Lead = open D+1 ->
close D+k, so it starts after the odds stamp.

Fixed before looking:
  C1  company, unsigned: does |dp| line up with |abnormal return| the same day?  (rank corr, pooled)
  C2  company, signed:   sign x dp vs abnormal return the same day (is the sign table right?)
  C3  company, signed:   sign x dp on D vs abnormal return open D+1 -> close D+1 and D+5
                         (+ = the stock under-reacts to the odds and catches up)
  T1  theme:  daily signed theme score vs basket abnormal return the same day
  T2  theme:  score on D vs basket abnormal return open D+1 -> close D+1 and D+5
  Event study: |dp| >= JUMP days, signed abnormal return on D-1, D and D+1..D+5.

    python research/predmkt/tickers.py --fetch   # odds histories + stock bars (resumable), then report
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.predmkt.score import daily_ks, daily_pm  # noqa: E402

DATA = ROOT / "data" / "predmkt"
OUT = ROOT / "out" / "predmkt"
PM_MIN_VOL = 50_000
KS_MIN_VOL = 20_000
JUMP = 0.10
ET = "America/New_York"

ALIASES = {
    "NVDA": r"nvidia|jensen huang", "AAPL": r"\bapple\b|tim cook|iphone", "MSFT": r"microsoft",
    "GOOGL": r"google|alphabet|youtube|waymo", "AMZN": r"amazon|\baws\b", "META": r"\bmeta\b|facebook|instagram|zuckerberg|whatsapp",
    "TSLA": r"tesla|robotaxi|cybertruck|\bfsd\b|optimus", "NFLX": r"netflix", "MSTR": r"microstrategy|saylor|\bstrategy\b.*bitcoin",
    "COIN": r"coinbase", "HOOD": r"robinhood", "PLTR": r"palantir", "GME": r"gamestop", "EBAY": r"\bebay\b", "BA": r"boeing",
    "INTC": r"\bintel\b", "AMD": r"\bamd\b", "AVGO": r"broadcom", "ORCL": r"\boracle\b", "DIS": r"disney", "WMT": r"walmart",
    "UBER": r"\buber\b", "JPM": r"jpmorgan|jamie dimon", "GS": r"goldman sachs", "BRK.B": r"berkshire", "LLY": r"eli lilly",
    "PFE": r"pfizer", "MRNA": r"moderna", "XOM": r"exxon", "CVX": r"chevron", "LMT": r"lockheed", "CRM": r"salesforce",
    "SPCX": r"spacex", "ANT": r"anthropic", "WBD": r"warner bros", "PSKY": r"paramount", "CMCSA": r"comcast",
    "GM": r"general motors", "F": r"ford motor", "RIVN": r"rivian", "SNAP": r"\bsnap(chat)?\b", "SPOT": r"spotify",
    "ABNB": r"airbnb", "TSM": r"\btsmc\b|taiwan semiconductor", "MU": r"\bmicron\b", "SMCI": r"super ?micro", "IBM": r"\bibm\b",
    "UNH": r"unitedhealth", "NVO": r"novo nordisk", "DAL": r"delta air", "UAL": r"united airlines", "AAL": r"american airlines",
    "PYPL": r"paypal", "MA": r"mastercard", "DJT": r"trump media|truth social", "KO": r"coca.cola", "PEP": r"pepsi",
    "X": r"u\.?s\.? steel|nippon steel", "NKE": r"\bnike\b", "SBUX": r"starbucks", "MCD": r"mcdonald", "COST": r"costco",
    "CRWD": r"crowdstrike", "ZS": r"zscaler", "PANW": r"palo alto networks", "CBRS": r"cerebras", "ARM": r"arm holdings",
    "RDDT": r"reddit", "DASH": r"doordash", "SHOP": r"shopify", "BABA": r"alibaba",
}
EXTRAS = ["MSTR", "GME", "SPCX", "ANT", "RIVN", "SNAP", "SPOT", "TSM", "NVO", "DJT", "X", "CBRS", "ARM", "RDDT", "SHOP", "BABA", "ZS"]
# auto-derived single-word names that are ordinary words, places or people
AUTO_SKIP = {"TARGET", "AMERICAN", "GENERAL", "PROGRESSIVE", "SOUTHERN", "DOMINION", "CONSTELLATION", "PUBLIC", "BOOKING",
             "MOSAIC", "CORNING", "UNITED", "GLOBAL", "INTERNATIONAL", "DIGITAL", "PRINCIPAL", "EQUITY", "REGENCY", "CARRIER",
             "VISTRA", "SOLVENTUM", "ALPHABET", "APPLE", "MICROSOFT", "VERTEX", "CINTAS", "XYLEM", "CENTENE", "HUMANA",
             "ENTERGY", "AMEREN", "ASSURANT", "GARTNER", "LENNOX", "MASCO", "PULTEGROUP", "ROLLINS", "SNAP", "STEEL", "DOLLAR"}
MECHANICAL = (r"close (above|below|at|over|under)|closes? (above|below)|up or down|what will .{0,40}hit|\bhit \$|reach \$|\$\d|above ___|"
              r"below ___|market cap|largest company|most valuable|searched|say during|earnings call|mention|price (on|at|of|range)|"
              r"all.time high|\bath\b|finish (above|below)|trading (above|below)|\bipo closing|opening price|share price")
# not company news: races, rankings, people lists
NOT_COMPANY = (r"election|nominee|president|prime minister|richest|best ai model|top ai model|ai model for|post this week|leader of|"
               r"mayor|governor|senate|person of the year|searched|\bpope\b|time 100")
SIGN_NEG = (r"out as|resign|step down|steps down|\bfired\b|new .{0,30}ceo|next ceo|ceo named|replace|bankrupt|lawsuit|\bsued\b|"
            r"\bfine[ds]?\b|\bban\b|banned|delist|recall|investigat|antitrust|break.?up|layoff|sells? any|\bsell\b|miss|downgrade|"
            r"delay|cancel|halt|removed|block|reject|leave|leaves|crash|hack|outage|affair|divorce|scandal|testify|charged|indict|arrest")
SIGN_POS = (r"rejoin|reinstat|\bbeat\b|launch|release|approv|\bpass\b|acquire|\bbuy\b|purchase|partner|added to|join|split|dividend|"
            r"unveil|\bhold\b|record|deliver|exceed|announce|sign|win\b|wins\b|award|contract|ship")
ESC = r"strike|attack|invade|invasion|\bwar\b|missile|bomb|close|closed|blockade|military|troops|declare|nuclear|enter|kill|capture|regime|fall|ousted|out as|sanction|seize"
DEESC = (r"ceasefire|cease-fire|peace|truce|\bdeal\b|agreement|accord|talks|negotiat|reopen|\blift|\bends\b|\bended\b|end the war|"
         r"end of (military|the war|war|hostilities|operations|conflict)|withdraw|release|normal|\bmeet")
DEF = ["LMT", "NOC", "RTX", "GD", "LHX", "HII"]
OIL = ["XOM", "CVX", "COP", "OXY", "EOG", "DVN", "APA", "HAL", "SLB", "FANG"]
AIR = ["DAL", "UAL", "AAL", "LUV"]
THEMES = {
    # name: (text regex, sign rule, {basket: direction})
    "mideast_war": (r"\biran|israel|hormuz|houthi|hezbollah|hamas|gaza|\bsaudi|yemen|red sea|khamenei|tehran", "war",
                    {"DEF": 1, "OIL": 1, "AIR": -1}),
    "other_war": (r"russia|ukraine|putin|zelensk|\bnato\b|taiwan|china invade|north korea|venezuela|maduro", "war", {"DEF": 1}),
    "oil_price": (r"\bwti\b|brent|crude|oil price|price of oil|gas price|gasoline|\bopec", "level", {"OIL": 1, "AIR": -1}),
}
THEMES["fed_cut"] = (r"\bfed\b|\bfomc\b|federal reserve|fed funds|rate cut|cut rates|interest rate", "fed", {"GROWTH": 1, "DEBT": 1})
NOT_FED = (r"bank of canada|\becb\b|european central|bank of england|\bboe\b|bank of japan|\bboj\b|\brba\b|reserve bank|\bsnb\b|"
           r"banxico|riksbank|norges|\bpboc\b|turkey|brazil|india|chair|nominat|confirm|\bfire\b|powell out|how many|\d+ (?:rate )?cuts|"
           r"\d+ (?:rate )?hikes|mortgage|treasury|yield|\b0 ?bps|0 times|no change|unchanged|pause|\bhold")
BASKETS = {"DEF": DEF, "OIL": OIL, "AIR": AIR}
TOP_N = 1000  # largest non-financial names in the panel each month; quintile spreads are built inside them


def universe() -> dict[str, str]:
    """ticker -> lowercase regex.  Manual aliases first; S&P 500 names auto-derived from SSGA where distinctive."""
    g = pd.read_parquet(ROOT / "data" / "fundamental_ls" / "gics_ssga.parquet")
    out = dict(ALIASES)
    drop = r"\b(INC|CORP|CORPORATION|CO|LTD|PLC|NV|N V|SA|AG|CL|CLASS|A|B|C|HOLDINGS?|GROUP|THE|COMPANY|COS|TECHNOLOGIES|TECH|INTL|DE|NEW)\b"
    for t, n in zip(g.ticker, g.name):
        if t in out:
            continue
        name = re.sub(r"\s+", " ", re.sub(drop, " ", re.sub(r"[^A-Z0-9& ]", " ", n.upper()))).strip()
        if not name or name in AUTO_SKIP or (" " not in name and len(name) < 6):
            continue
        out[t] = r"\b" + re.escape(name.lower()) + r"\b"
    return out


def catalog() -> pd.DataFrame:
    rows = []
    for e in pd.read_parquet(DATA / "polymarket_events.parquet").itertuples():
        for m in json.loads(e.markets):
            vol, toks = float(m.get("volume") or 0), m.get("tokens")
            if vol < PM_MIN_VOL or not toks:
                continue
            toks = json.loads(toks) if isinstance(toks, str) else toks
            rows.append({"venue": "polymarket", "id": m.get("conditionId"), "token": toks[0], "series": None, "title": e.title,
                         "q": m.get("q") or "", "volume": vol, "start": e.start or e.created, "end": m.get("closedTime") or e.end})
    for e in pd.read_parquet(DATA / "kalshi_events.parquet").itertuples():
        for m in json.loads(e.markets):
            vol = float(m.get("volume") or 0)
            if vol < KS_MIN_VOL:
                continue
            rows.append({"venue": "kalshi", "id": m["ticker"], "token": None, "series": e.series, "title": e.title,
                         "q": m.get("title") or "", "volume": vol, "start": m.get("open_time") or e.open,
                         "end": m.get("close_time") or e.close})
    df = pd.DataFrame(rows).drop_duplicates("id")
    df["start"] = pd.to_datetime(df.start, utc=True, errors="coerce", format="mixed")
    df["end"] = pd.to_datetime(df.end, utc=True, errors="coerce", format="mixed")
    df = df[(df.start >= "2021-01-01") & df.end.notna()].reset_index(drop=True)
    df["text"] = (df.title + " | " + df.q).str.lower()
    return df


def company_map(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (market, ticker) with its sign."""
    uni = universe()
    syms = set(uni)
    rows = []
    mech = df.text.str.contains(MECHANICAL, regex=True) | df.text.str.contains(NOT_COMPANY, regex=True)
    for r, is_mech in zip(df.itertuples(), mech):
        if is_mech:
            continue
        hits = {t for t, pat in uni.items() if re.search(pat, r.text)}
        hits |= {t for t in re.findall(r"\(([A-Z]{1,5})\)", f"{r.title} | {r.q}") if t in syms}
        if not hits or len(hits) > 3:
            continue
        neg, pos = re.search(SIGN_NEG, r.text), re.search(SIGN_POS, r.text)
        base = -1 if neg else (1 if pos else 0)
        if re.search(r"next ceo|new .{0,30}ceo", r.text) and re.search(r"jensen huang|tim cook|elon musk|satya", r.q.lower()):
            base = 1  # the incumbent's own line in a successor market
        verb = re.search(r"acquire|\bbuy\b|merge|takeover|bid for", r.text)
        for t in hits:
            s = base
            if verb and len(hits) > 1:  # the named target gains; the acquirer is left unsigned
                m = re.search(uni[t], r.text)
                s = 1 if m and m.start() > verb.start() else 0
            rows.append({"id": r.id, "sym": t, "sign": s})
    return pd.DataFrame(rows)


def theme_map(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for name, (pat, rule, _) in THEMES.items():
        hit = df[df.text.str.contains(pat, regex=True) & ~df.text.str.contains(r"largest company|market cap|searched|mention|\bsay\b", regex=True)]
        if rule == "fed":
            hit = hit[~hit.text.str.contains(NOT_FED, regex=True)]
        for r in hit.itertuples():
            if rule == "fed":  # dovish = Yes on a cut / lower rate, hawkish = Yes on a hike; holds are left out
                s = 1 if re.search(r"\bcut|lower|decrease|reduce", r.text) else (-1 if re.search(r"hike|raise|increase", r.text) else 0)
                if not s and re.search(r"fed funds|target rate|upper bound", r.text):  # level markets: a higher rate is hawkish
                    s = -1 if re.search(r"above|over|higher", r.text) else (1 if re.search(r"below|under|lower", r.text) else 0)
            elif rule == "war":
                s = -1 if re.search(DEESC, r.text) else (1 if re.search(ESC, r.text) else 0)
            else:
                s = -1 if re.search(r"below|under|\blow\b|lower|fall|drop|decrease", r.text) else (
                    1 if re.search(r"above|over|\bhigh\b|higher|rise|exceed|reach|hit", r.text) else 0)
            if s:
                rows.append({"id": r.id, "theme": name, "sign": s})
    return pd.DataFrame(rows)


def spread_members() -> dict[str, pd.DataFrame]:
    """Month-end quintile members among the TOP_N largest non-financials: high vs low revenue growth, high vs low debt/income.

    Revenue growth = TTM revenue / TTM revenue 12 months earlier - 1.  Debt/income = (current + long debt) / TTM net income;
    a loss-maker with debt ranks above every profitable name (most levered), one with no debt ranks lowest.
    """
    p = pd.read_parquet(ROOT / "data" / "fundamental_ls" / "panel_monthly.parquet",
                        columns=["is_member", "is_financial", "market_cap", "revenue_ttm", "net_income_ttm", "debt_long", "debt_current"])
    p = p[p.is_member & ~p.is_financial.fillna(False).astype(bool)].copy()
    p["growth"] = p.revenue_ttm / p.groupby(level="symbol").revenue_ttm.shift(12) - 1
    debt = p.debt_long.fillna(0) + p.debt_current.fillna(0)
    ni = p.net_income_ttm
    p["lev"] = np.where(ni > 0, debt / ni, np.where(debt > 0, 1e6 + debt / 1e9, -1.0))
    p["rk"] = p.groupby(level="month_end").market_cap.rank(ascending=False)
    p = p[p.rk <= TOP_N]
    out = {}
    for f in ("growth", "lev"):
        x = p.dropna(subset=[f])
        q = x.groupby(level="month_end")[f].transform(lambda v: pd.qcut(v.rank(method="first"), 5, labels=False))
        out[f] = q.rename("q").reset_index()
    return out


def spread_returns(members: dict[str, pd.DataFrame], rets: list[pd.DataFrame]) -> dict[str, list[pd.Series]]:
    """Daily top-minus-bottom quintile return per factor; members from the last month-end strictly before the day."""
    out = {}
    for f, lab in (("growth", "GROWTH"), ("lev", "DEBT")):
        m = members[f]
        ends = pd.DatetimeIndex(sorted(m.month_end.unique()))
        legs = {e: (g[g.q == 4].symbol.tolist(), g[g.q == 0].symbol.tolist()) for e, g in m.groupby("month_end")}
        series = []
        for r in rets:
            vals = {}
            for d in r.index:
                i = ends.searchsorted(d) - 1
                if i < 0:
                    continue
                hi, lo = legs[ends[i]]
                row = r.loc[d]
                vals[d] = row.reindex(hi).mean() - row.reindex(lo).mean()
            series.append(pd.Series(vals))
        out[lab] = series
    return out


def fetch(sel: pd.DataFrame, workers: int = 8) -> None:
    """Daily odds histories into data/predmkt/daily/ (same files as score.py), resumable, in parallel."""
    from concurrent.futures import ThreadPoolExecutor
    out = DATA / "daily"
    out.mkdir(parents=True, exist_ok=True)
    todo = [r for r in sel.itertuples() if not (out / f"{r.venue}_{re.sub(r'[^A-Za-z0-9_.-]', '_', r.id)[:120]}.parquet").exists()]
    print(f"fetching {len(todo)} odds histories", flush=True)

    def one(r):
        s = daily_pm(r.token) if r.venue == "polymarket" else daily_ks(r.series, r.id, r.start, r.end + pd.Timedelta(days=1))
        s.rename("p").to_frame().to_parquet(out / f"{r.venue}_{re.sub(r'[^A-Za-z0-9_.-]', '_', r.id)[:120]}.parquet")

    with ThreadPoolExecutor(workers) as ex:
        for i, _ in enumerate(ex.map(one, todo)):
            if i % 500 == 0:
                print(f"{i}/{len(todo)}", flush=True)


def session_odds(ids: pd.DataFrame, sessions: pd.DatetimeIndex) -> pd.DataFrame:
    """id x session matrix of the Yes price as of each session's evening (last print stamped before midnight ET)."""
    cols = {}
    for r in ids.itertuples():
        f = DATA / "daily" / f"{r.venue}_{re.sub(r'[^A-Za-z0-9_.-]', '_', r.id)[:120]}.parquet"
        if not f.exists():
            continue
        p = pd.read_parquet(f).p
        if len(p) < 3:
            continue
        d = (p.index.tz_convert(ET) - pd.Timedelta(minutes=1)).tz_localize(None).normalize()
        s = pd.Series(p.values, index=d).groupby(level=0).last()
        # stamps on a weekend or holiday roll forward to the next session's pre-open; keep the last per session
        pos = sessions.searchsorted(s.index)
        ok = pos < len(sessions)
        s = pd.Series(s.values[ok], index=sessions[pos[ok]]).groupby(level=0).last()
        cols[r.id] = s
    return pd.DataFrame(cols).reindex(sessions)


def bars(syms: list[str], start: str = "2021-01-01", end: str | None = None) -> pd.DataFrame:
    f = DATA / "stocks_1Day.parquet"
    have = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["sym"])
    need = sorted(set(syms) - set(have.sym))
    if need:
        from backtest.client import AlpacaClient
        end = end or (pd.Timestamp.now(ET) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        rows = []
        with AlpacaClient() as c:
            for i in range(0, len(need), 100):
                bs = c.stock_bars(need[i:i + 100], "1Day", start, end, adjustment="all", feed="sip")
                rows += [{"sym": s, "t": b["t"], "o": b["o"], "c": b["c"]} for s, bb in bs.items() for b in bb]
        new = pd.DataFrame(rows)
        if len(new):
            new["date"] = pd.to_datetime(new.t).dt.tz_convert(ET).dt.normalize().dt.tz_localize(None)
            have = pd.concat([have, new.drop(columns="t")], ignore_index=True)
            have.to_parquet(f, index=False)
    return have


def nw_t(y: np.ndarray, x: np.ndarray, lags: int) -> tuple[float, float]:
    """OLS slope of y on x with a Newey-West t."""
    m = np.isfinite(y) & np.isfinite(x)
    y, x = y[m], x[m]
    X = np.column_stack([np.ones_like(x), x])
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    u = y - X @ b
    Xu = X * u[:, None]
    S = Xu.T @ Xu
    for L in range(1, lags + 1):
        w = 1 - L / (lags + 1)
        G = Xu[L:].T @ Xu[:-L]
        S += w * (G + G.T)
    XtXi = np.linalg.inv(X.T @ X)
    V = XtXi @ S @ XtXi
    return b[1], b[1] / math.sqrt(V[1, 1])


def returns(px: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Same-day abnormal return, and lead abnormal returns open D+1 -> close D+1 / D+5."""
    o = px.pivot_table(index="date", columns="sym", values="o")
    c = px.pivot_table(index="date", columns="sym", values="c")
    same = c.pct_change(fill_method=None)
    l1 = c.shift(-1) / o.shift(-1) - 1
    l5 = c.shift(-5) / o.shift(-1) - 1
    ab = lambda r: r.sub(r["SPY"], axis=0)  # noqa: E731
    return ab(same), ab(l1), ab(l5)


def panel(dp: pd.DataFrame, mp: pd.DataFrame, vol: pd.Series, same, l1, l5) -> pd.DataFrame:
    """Ticker-day: volume-weighted signed and unsigned odds change of the ticker's markets, joined to returns."""
    long = dp.stack().rename("dp").reset_index().rename(columns={"level_0": "date", "level_1": "id"})
    long = long[long.dp != 0].merge(mp, on="id")
    long["w"] = np.log10(1 + long.id.map(vol))
    long["sdp"] = long.sign * long.dp * long.w
    long["adp"] = long.dp.abs() * long.w
    long["big"] = long.dp.abs() >= JUMP
    g = long.groupby(["date", "sym"]).agg(sdp=("sdp", "sum"), adp=("adp", "sum"), maxdp=("dp", lambda x: x.abs().max()),
                                         signed=("sign", lambda x: (x != 0).any()), n=("id", "size"))
    g = g.reset_index()
    st = lambda r, n: r.stack().rename(n).rename_axis(["date", "sym"])  # noqa: E731
    g = g.set_index(["date", "sym"]).join(st(same, "ab0")).join(st(l1, "ab1")).join(st(l5, "ab5")).reset_index()
    return g.dropna(subset=["ab0"])


def report(df: pd.DataFrame, mp: pd.DataFrame, tm: pd.DataFrame) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    members = spread_members()
    fac_syms = set(pd.concat([m[m.q.isin([0, 4]) & (m.month_end >= "2020-12-01")].symbol for m in members.values()]))
    px = bars(sorted(set(mp.sym) | set(DEF + OIL + AIR) | fac_syms | {"SPY"}))
    same, l1, l5 = returns(px)
    sessions = same.index
    vol = df.set_index("id").volume
    used = df[df.id.isin(set(mp.id) | set(tm.id))]
    dp = session_odds(used, sessions).diff()
    dp = dp.where(dp.abs() < 0.9)  # a resolved market jumping to 0/1 is kept; a broken print is not

    print(f"company markets mapped: {mp.id.nunique():,} ({(mp.sign != 0).groupby(mp.id).any().sum():,} signed) "
          f"on {mp.sym.nunique()} tickers; with odds history: {mp.id.isin(dp.columns[dp.notna().any()]).groupby(mp.id).any().sum():,}")
    p = panel(dp, mp, vol, same, l1, l5)
    p.to_parquet(OUT / "ticker_day_odds.parquet", index=False)
    print(f"ticker-days with an odds move and a stock bar: {len(p):,} ({p.sym.nunique()} tickers, {p.date.nunique()} sessions)")
    print("by ticker:", p.groupby("sym").size().sort_values(ascending=False).head(20).to_dict())

    rc = p.adp.corr(p.ab0.abs(), method="spearman")
    big, rest = p[p.maxdp >= JUMP], p[p.maxdp < JUMP]
    print(f"\nC1 unsigned: rank corr(|dp|, |abn ret| same day) {rc:+.3f} over {len(p):,} ticker-days")
    print(f"   |abn ret| on |dp|>={JUMP:.2f} days {100 * big.ab0.abs().mean():.2f}% (n {len(big)}) vs other odds days "
          f"{100 * rest.ab0.abs().mean():.2f}% (n {len(rest)})")
    base = same.drop(columns="SPY").stack().abs()
    base = base[base.index.get_level_values(1).isin(p.sym.unique())]
    print(f"   all days for the same tickers: {100 * base.mean():.2f}%")

    s = p[p.signed & (p.sdp != 0)].sort_values("date")
    print(f"\nC2/C3 signed: {len(s):,} ticker-days, {s.sym.nunique()} tickers")
    for col, lab, lag in (("ab0", "same day", 2), ("ab1", "next day open->close", 2), ("ab5", "D+1 open -> D+5 close", 6)):
        b, t = nw_t(s[col].values, s.sdp.values, lag)
        ic = s.sdp.corr(s[col], method="spearman")
        print(f"   {lab:24s} slope {100 * b:+.2f}%/unit  NW t {t:+.2f}  rank corr {ic:+.3f}")
    es = []
    for r in s[s.maxdp >= JUMP].itertuples():
        sg = np.sign(r.sdp)
        if r.date not in same.index or r.sym not in same:
            continue
        i = same.index.get_loc(r.date)
        row = {"date": r.date, "sym": r.sym, "sgn": sg}
        for k in range(-1, 6):
            if 0 <= i + k < len(same):
                row[k] = sg * same[r.sym].iloc[i + k]
        es.append(row)
    es = pd.DataFrame(es)
    if len(es):
        es.to_parquet(OUT / "ticker_jump_events.parquet", index=False)
        print(f"\nEvent study, signed |dp|>={JUMP:.2f} jumps ({len(es)} events, {es.sym.nunique()} tickers): signed abnormal return %")
        for k in range(-1, 6):
            x = es[k].dropna()
            print(f"   D{k:+d}: {100 * x.mean():+.2f}% (t {x.mean() / x.std() * math.sqrt(len(x)):+.2f}, n {len(x)})")
        cum = es[[1, 2, 3, 4, 5]].sum(axis=1, min_count=5).dropna()
        print(f"   D+1..D+5 cumulative: {100 * cum.mean():+.2f}% (t {cum.mean() / cum.std() * math.sqrt(len(cum)):+.2f})")

    print("\nThemes (signed odds sum per session, volume-weighted) vs basket abnormal return")
    print(f"   markets: {tm.groupby('theme').id.nunique().to_dict()}")
    bk = {k: same[v].mean(axis=1) for k, v in BASKETS.items()}
    bk1 = {k: l1[v].mean(axis=1) for k, v in BASKETS.items()}
    bk5 = {k: l5[v].mean(axis=1) for k, v in BASKETS.items()}
    # factor spreads are long-short, so the SPY leg cancels; same/l1/l5 are SPY-adjusted, which is fine for a difference
    for k, (a, b_, c_) in spread_returns(members, [same[same.index >= "2021-01-01"], l1[l1.index >= "2021-01-01"],
                                                    l5[l5.index >= "2021-01-01"]]).items():
        bk[k], bk1[k], bk5[k] = a, b_, c_
    rows = []
    for name, (_, _, legs) in THEMES.items():
        ids = tm[tm.theme == name]
        cols = [i for i in ids.id if i in dp.columns]
        sg = ids.drop_duplicates("id").set_index("id").sign.reindex(cols)
        w = np.log10(1 + vol.reindex(cols))
        score = (dp[cols] * sg * w).sum(axis=1, min_count=1).fillna(0)
        score = score[score.index >= "2021-02-01"]
        print(f"   {name}: {len(cols)} markets with history, {int((score != 0).sum())} sessions with a move")
        for b, d in legs.items():
            y0, y1, y5 = (d * x[b].reindex(score.index) for x in (bk, bk1, bk5))
            out = {"theme": name, "basket": b, "dir": d}
            for lab, y, lag in (("same", y0, 2), ("lead1", y1, 2), ("lead5", y5, 6)):
                bb, t = nw_t(y.values, score.values, lag)
                out[lab] = bb
                out[lab + "_t"] = t
            rows.append(out)
            print(f"     {b} x{d:+d}: same {100 * out['same']:+.2f}% (t {out['same_t']:+.2f})  next day {100 * out['lead1']:+.2f}% "
                  f"(t {out['lead1_t']:+.2f})  D+1..5 {100 * out['lead5']:+.2f}% (t {out['lead5_t']:+.2f})  per unit of score")
        score.rename("score").to_frame().to_parquet(OUT / f"theme_{name}.parquet")
    pd.DataFrame(rows).to_parquet(OUT / "theme_tests.parquet", index=False)


def main() -> int:
    df = catalog()
    mp, tm = company_map(df), theme_map(df)
    sel = df[df.id.isin(set(mp.id) | set(tm.id))]
    sel.to_parquet(DATA / "ticker_markets.parquet", index=False)
    mp.to_parquet(DATA / "ticker_map.parquet", index=False)
    tm.to_parquet(DATA / "theme_map.parquet", index=False)
    if "--map-only" in sys.argv:
        x = mp.merge(df[["id", "title", "q", "volume"]], on="id")
        print(x.groupby("sym").agg(n=("id", "size"), vol=("volume", "sum")).sort_values("vol", ascending=False).head(50).to_string())
        pd.set_option("display.width", 250)
        pd.set_option("display.max_colwidth", 90)
        print(x.sort_values("volume", ascending=False).drop_duplicates("title").head(70)[["sym", "sign", "title", "volume"]].to_string())
        y = tm.merge(df[["id", "title", "q", "volume"]], on="id")
        print(y.groupby(["theme", "sign"]).size())
        print(y.sort_values("volume", ascending=False).drop_duplicates("title").head(50)[["theme", "sign", "title", "q"]].to_string())
        return 0
    if "--fetch" in sys.argv:
        fetch(sel)
    report(df, mp, tm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
