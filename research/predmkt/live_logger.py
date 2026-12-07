"""Forward paper log for the Polymarket-vs-options gap (see optarb.py for the backtest).  Read-only: places nothing.

Every CYCLE seconds while the US market is open:
  - open Polymarket NVDA / SPY "close above $K on <date>" and "finish week of ... above $K" ladders (plus the
    SPX/SPY/NVDA "Up or Down" dailies as a control), rediscovered hourly from the gamma `stocks` / `equities` tags
  - each market's Yes-token order book, top LEVELS levels a side (clob /books, one batched call)
  - the NVDA / SPY latest IEX trade, and the option chain snapshot for each resolution date (Alpaca, indicative feed)
  - P_opt: a quadratic smile fitted to the chain's OTM implied vols in log-moneyness, priced at the CURRENT stock
    trade (the indicative quotes can lag; their timestamps are logged so the lag is measured, not assumed);
    the skew-corrected digital N(d2) - S phi(d1) sqrt(T) dsigma/dK
  - the executable edges: buy Yes = P_opt - ask - fee, buy No = bid - P_opt - fee  (taker fee 0.05 x p(1-p))
Rows go to OUT_DIR/<ET date>.parquet (rewritten each cycle; a few MB a day).

    python live_logger.py              # loop
    python live_logger.py --once       # one cycle regardless of the clock, print a summary

Env: ALPACA_API_KEY, ALPACA_SECRET_KEY; PREDMKT_LOG_DIR (default ./data/predmkt/live).
"""
from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
import time
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ET = ZoneInfo("America/New_York")
CYCLE = 300
LEVELS = 5
FEE_RATE = 0.05
OUT_DIR = Path(os.environ.get("PREDMKT_LOG_DIR", "data/predmkt/live"))
GAMMA = "https://gamma-api.polymarket.com/events/keyset"
CLOB = "https://clob.polymarket.com"
ALPACA_DATA = "https://data.alpaca.markets"
ALPACA_PAPER = "https://paper-api.alpaca.markets"
TAGS = ("stocks", "equities")
KINDS = {
    "NVDA_ABOVE": (r"^(will )?nvidia \(nvda\) (closes above|close above|finish week of)", "NVDA"),
    "SPY_ABOVE": (r"^(will )?s&p 500 \(spy\) (closes above|close above|finish week of)", "SPY"),
    "SPX_UPDOWN": (r"^s&p 500 \(spx\) up or down on", "SPY"),
    "SPY_UPDOWN": (r"^spy \(spy\) up or down on", "SPY"),
    "NVDA_UPDOWN": (r"^nvidia \(nvda\) up or down on", "NVDA"),
}
BAND = {"NVDA": 0.15, "SPY": 0.05}


def http(url: str, params: dict | None = None, body=None, headers: dict | None = None, tries: int = 3):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    h = {"User-Agent": "pxq-research", "Accept-Encoding": "gzip", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=30) as r:
                b = r.read()
                return json.loads(gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b)
        except Exception:  # noqa: BLE001 - transient network; retry then give up for this cycle
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def alpaca(path: str, params: dict | None = None, base: str = ALPACA_DATA):
    return http(base + path, params, headers={"APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"],
                                               "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"]})


def resolution_date(q: str, now: datetime):
    m = re.search(r"(week of|on|end of) ([A-Z][a-z]+)(?: (\d{1,2}))?", q)
    if not m:
        return None
    if m.group(1) == "end of":
        return None  # month-end ladders: no same-day weekly chain is guaranteed; skip for now
    d = pd.Timestamp(f"{m.group(2)} {m.group(3)} {now.year}")
    if d < pd.Timestamp(now.date()) - pd.Timedelta(days=200):
        d = d.replace(year=now.year + 1)
    if m.group(1) == "week of":
        d = d + pd.Timedelta(days=(4 - d.dayofweek) % 7)
    return d.normalize()


def discover(now: datetime) -> pd.DataFrame:
    rows, seen = [], set()
    for tag in TAGS:
        cur = None
        for _ in range(20):
            p = {"tag_slug": tag, "closed": "false", "limit": 100}
            if cur:
                p["after_cursor"] = cur
            d = http(GAMMA, p)
            events = d.get("events", []) if isinstance(d, dict) else d
            for e in events:
                title = (e.get("title") or "").lower()
                kind = next((k for k, (pat, _) in KINDS.items() if re.search(pat, title)), None)
                if not kind:
                    continue
                for m in e.get("markets") or []:
                    if m.get("closed") or m.get("conditionId") in seen:
                        continue
                    toks = m.get("clobTokenIds")
                    toks = json.loads(toks) if isinstance(toks, str) else toks
                    outs = m.get("outcomes")
                    outs = json.loads(outs) if isinstance(outs, str) else outs
                    if not toks or not outs or outs[0].lower() not in ("yes", "up"):
                        continue
                    q = m.get("question") or ""
                    date = resolution_date(q, now)
                    if date is None or date < pd.Timestamp(now.date()) or date > pd.Timestamp(now.date()) + pd.Timedelta(days=7):
                        continue
                    k = re.search(r"\$([\d,]+(?:\.\d+)?)", q)
                    if kind.endswith("ABOVE") and not k:
                        continue
                    seen.add(m.get("conditionId"))
                    rows.append({"kind": kind, "und": KINDS[kind][1], "id": m.get("conditionId"), "token": toks[0], "q": q,
                                 "K": float(k.group(1).replace(",", "")) if k else np.nan, "date": date,
                                 "fees": bool(m.get("feesEnabled"))})
            cur = d.get("next_cursor") if isinstance(d, dict) else None
            if not cur or not events:
                break
    return pd.DataFrame(rows)


def books(tokens: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(tokens), 100):
        for b in http(f"{CLOB}/books", body=[{"token_id": t} for t in tokens[i:i + 100]]) or []:
            bids = sorted(((float(x["price"]), float(x["size"])) for x in b.get("bids", [])), reverse=True)[:LEVELS]
            asks = sorted((float(x["price"]), float(x["size"])) for x in b.get("asks", []))[:LEVELS]
            out[b.get("asset_id")] = {"bids": bids, "asks": asks, "book_ts": b.get("timestamp")}
    return out


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs(S, K, T, v, call):
    d1 = (math.log(S / K) + v * v * T / 2) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    return S * ncdf(d1) - K * ncdf(d2) if call else K * ncdf(-d2) - S * ncdf(-d1)


def iv(price, S, K, T, call):
    if T <= 0 or price <= max(0.0, S - K if call else K - S) + 1e-4:
        return np.nan
    lo, hi = 1e-3, 5.0
    if bs(S, K, T, hi, call) < price:
        return np.nan
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs(S, K, T, mid, call) < price else (lo, mid)
    return (lo + hi) / 2


def chain(und: str, date: pd.Timestamp, S: float) -> pd.DataFrame:
    rows, tok = [], None
    while True:
        p = {"feed": "indicative", "expiration_date": f"{date:%Y-%m-%d}", "limit": 1000,
             "strike_price_gte": round(S * (1 - BAND[und]), 2), "strike_price_lte": round(S * (1 + BAND[und]), 2)}
        if tok:
            p["page_token"] = tok
        d = alpaca(f"/v1beta1/options/snapshots/{und}", p)
        for occ, s in (d.get("snapshots") or {}).items():
            q = s.get("latestQuote") or {}
            if not q.get("bp") or not q.get("ap"):
                continue
            rows.append({"occ": occ, "type": "call" if occ[len(und) + 6] == "C" else "put",
                         "strike": int(occ[-8:]) / 1000, "bid": q["bp"], "ask": q["ap"], "quote_t": q.get("t"),
                         "alpaca_iv": s.get("impliedVolatility")})
        tok = d.get("next_page_token")
        if not tok:
            return pd.DataFrame(rows)


def smile(ch: pd.DataFrame, S: float, T: float):
    otm = ch[((ch.type == "call") & (ch.strike >= S)) | ((ch.type == "put") & (ch.strike < S))].copy()
    otm["mid"] = (otm.bid + otm.ask) / 2
    otm = otm[(otm.mid > 0.02) & (otm.ask - otm.bid <= 0.5 * otm.mid + 0.05)]
    if len(otm) < 5:
        return None
    v = np.array([iv(r.mid, S, r.strike, T, r.type == "call") for r in otm.itertuples()])
    ok = np.isfinite(v)
    k = np.log(otm.strike.values[ok] / S)
    if ok.sum() < 5 or k.min() > -0.002 or k.max() < 0.002:
        return None
    X = np.column_stack([np.ones_like(k), k, k * k])
    return np.linalg.lstsq(X, v[ok], rcond=None)[0]


def digital(S, K, T, sm) -> float:
    a, b, c = sm
    k = math.log(K / S)
    v = max(a + b * k + c * k * k, 0.02)
    dv = (b + 2 * c * k) / K
    d1 = (math.log(S / K) + v * v * T / 2) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    phi = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    return min(max(ncdf(d2) - S * phi * math.sqrt(T) * dv, 0.0), 1.0)


def prev_close(und: str, now: datetime) -> float:
    d = alpaca(f"/v2/stocks/{und}/bars", {"timeframe": "1Day", "start": (now - timedelta(days=10)).strftime("%Y-%m-%d"),
                                          "feed": "iex", "adjustment": "raw", "limit": 20})
    bars = [b for b in d.get("bars") or [] if pd.Timestamp(b["t"]).tz_convert(ET).date() < now.date()]
    return bars[-1]["c"] if bars else np.nan


def cycle(mk: pd.DataFrame, now: datetime) -> pd.DataFrame:
    rows = []
    bk = books(mk.token.tolist())
    for und, g in mk.groupby("und"):
        t = alpaca(f"/v2/stocks/{und}/trades/latest", {"feed": "iex"})["trade"]
        S, s_t = float(t["p"]), t["t"]
        pc = prev_close(und, now) if g.kind.str.endswith("UPDOWN").any() else np.nan
        for date, gd in g.groupby("date"):
            close = datetime(date.year, date.month, date.day, 16, 0, tzinfo=ET)
            T = (close - now).total_seconds() / (365 * 86400)
            if T <= 60 / (365 * 86400):
                continue
            ch = chain(und, date, S)
            sm = smile(ch, S, T) if len(ch) else None
            q_age = None
            if len(ch):
                qt = pd.to_datetime(ch.quote_t, utc=True, errors="coerce")
                q_age = (pd.Timestamp(now) - qt.median()).total_seconds()
            for r in gd.itertuples():
                if r.kind.endswith("UPDOWN"):
                    if date.date() != now.date():
                        continue  # the line is the prior close: only defined on the day
                    K = pc
                else:
                    K = r.K
                b = bk.get(r.token, {"bids": [], "asks": []})
                bid = b["bids"][0][0] if b["bids"] else np.nan
                ask = b["asks"][0][0] if b["asks"] else np.nan
                p = digital(S, K, T, sm) if sm is not None and np.isfinite(K) else np.nan
                fee = lambda x: FEE_RATE * x * (1 - x) if r.fees else 0.0  # noqa: E731
                rows.append({"ts": pd.Timestamp(now), "kind": r.kind, "und": und, "id": r.id, "q": r.q, "date": date, "K": K,
                             "S": S, "S_t": s_t, "T_h": T * 365 * 24, "p_opt": p, "bid": bid, "ask": ask,
                             "bid_sz": b["bids"][0][1] if b["bids"] else np.nan, "ask_sz": b["asks"][0][1] if b["asks"] else np.nan,
                             "edge_buy_yes": p - ask - fee(ask) if np.isfinite(ask) else np.nan,
                             "edge_buy_no": bid - p - fee(1 - bid) if np.isfinite(bid) else np.nan,
                             "bids": json.dumps(b["bids"]), "asks": json.dumps(b["asks"]), "fees": r.fees,
                             "chain_n": len(ch), "quote_age_s": q_age,
                             "smile": json.dumps([float(x) for x in sm]) if sm is not None else None})
    return pd.DataFrame(rows)


def market_open() -> bool:
    return bool(alpaca("/v2/clock", base=ALPACA_PAPER).get("is_open"))


def append(df: pd.DataFrame, now: datetime) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    f = OUT_DIR / f"{now:%Y-%m-%d}.parquet"
    if f.exists():
        df = pd.concat([pd.read_parquet(f), df], ignore_index=True)
    tmp = f.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(f)
    return f


def main() -> int:
    once = "--once" in sys.argv
    mk, found_at = None, None
    while True:
        try:
            now = datetime.now(ET)
            if once or market_open():
                if mk is None or found_at is None or now - found_at > timedelta(hours=1) or now.date() != found_at.date():
                    mk, found_at = discover(now), now
                    print(f"{now:%H:%M} discovered {len(mk)} markets {mk.kind.value_counts().to_dict() if len(mk) else {}}", flush=True)
                if len(mk):
                    df = cycle(mk, now)
                    if len(df):
                        f = append(df, now)
                        live = df[df.p_opt.notna()]
                        best = max(live.edge_buy_yes.max(), live.edge_buy_no.max()) if len(live) else np.nan
                        print(f"{now:%H:%M} {len(df)} rows ({len(live)} priced) -> {f.name}; best edge {100 * best:+.1f}c; "
                              f"quote age {df.quote_age_s.median():.0f}s", flush=True)
                if once:
                    return 0
                time.sleep(CYCLE - (time.time() % CYCLE))
            else:
                mk = None
                time.sleep(600)
        except Exception:  # noqa: BLE001 - never die on one bad cycle; systemd restarts on a real crash
            traceback.print_exc()
            if once:
                return 1
            time.sleep(120)


if __name__ == "__main__":
    raise SystemExit(main())
