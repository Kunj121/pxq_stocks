"""SVI smile logger for the paper trader. Read-only sidecar: logs, never trades.

For every new paper entry it fits a raw-SVI smile to that contract's expiry
and records what the trader's target would have been had its IV come from the
smile instead of the contract's own snapshot. Nothing here changes a rule.

Separation from the live trader is the point of this file:

  * It is its OWN process. It does not import paper_trader.py and is not
    imported by it; the trader's code, unit and deploy list are untouched.
  * It only READS the trader's files: it tails events.jsonl for `buy_filled`
    (leg "in") and reads state.json (atomically replaced by the trader, so a
    read never sees half a file). It writes only svi_<session>.jsonl beside
    them and its own svi_logger.offset.
  * Its Alpaca calls are market-data GETs only (an option chain snapshot and
    a stock snapshot, ~2 per fill). It holds no order code at all.
  * Standard library + requests, both already on the droplet. No numpy.

What it logs per fill (all IVs annualised the way Alpaca's are):
  iv_snapshot     the contract's own Alpaca snapshot IV (what the trader uses)
  iv_mid          IV backed out of the contract's own bid/ask mid
  iv_fit          the SVI smile's IV at the contract's strike
  residual        iv_mid - iv_fit: > 0 means the strike is rich vs its neighbours
  sigma_1h_*      the trader's sigma_1h formula with each IV
  target_fit      the target the trader WOULD have set from iv_fit
  p_touch_*       the smile's (driftless) probability of the underlying move the
                  target needs happening before 15:50
plus the fit itself (a, b, rho, m, sigma, RMSE, strikes used).

    python research/quantdata/svi_logger.py follow            # the sidecar
    python research/quantdata/svi_logger.py fit AAPL260116C00250000   # one-off check
    python research/quantdata/svi_logger.py report            # residual vs outcome

Install (by hand, later, only if wanted) as its own unit beside sweep-paper;
it needs the same EnvironmentFile lines for the paper keys.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STATE_DIR = ROOT / "data" / "paper_trades"
STATE_FILE = STATE_DIR / "state.json"
EVENTS_FILE = STATE_DIR / "events.jsonl"
OFFSET_FILE = STATE_DIR / "svi_logger.offset"
DATA_BASE = "https://data.alpaca.markets"

# mirror of the trader's conventions, copied (not imported) so this file can
# never pull the trader's module into a second process
MINUTES_PER_YEAR = 252 * 390
AUTO_EOD = "15:50"
TARGET_Z = 0.2
SHORT_CALL_Z = 0.3
SHORT_CALL_DTE = 2.0

MAX_REL_SPREAD = 0.60       # drop quotes wider than this fraction of mid
MIN_POINTS = 5              # fewer usable strikes than this -> no fit
SETTLE_S = 5                # wait after a fill so the trader's `target` event is written


# ---------------------------------------------------------------- math

def ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black(fwd: float, k: float, t: float, vol: float, right: str) -> float:
    """Undiscounted Black-76 price. Rates are ignored: at 0-60 dte they move
    IV by far less than the bid/ask does."""
    if vol <= 0 or t <= 0:
        return max(0.0, (fwd - k) if right == "C" else (k - fwd))
    sd = vol * math.sqrt(t)
    d1 = (math.log(fwd / k) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    if right == "C":
        return fwd * ncdf(d1) - k * ncdf(d2)
    return k * ncdf(-d2) - fwd * ncdf(-d1)


def implied_vol(price: float, fwd: float, k: float, t: float, right: str,
                lo: float = 1e-4, hi: float = 8.0) -> float | None:
    """Bisection. None when the price is outside what any vol can produce."""
    if price <= 0 or t <= 0:
        return None
    intrinsic = max(0.0, (fwd - k) if right == "C" else (k - fwd))
    if price <= intrinsic + 1e-9 or price >= (fwd if right == "C" else k):
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if black(fwd, k, t, mid, right) > price:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-6:
            break
    return 0.5 * (lo + hi)


def svi_w(k: float, a: float, b: float, rho: float, m: float, s: float) -> float:
    """Raw SVI total implied variance at log-moneyness k."""
    x = k - m
    return a + b * (rho * x + math.sqrt(x * x + s * s))


def _solve3(m: list[list[float]], v: list[float]) -> list[float] | None:
    """3x3 linear solve by Cramer's rule."""
    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-18:
        return None
    out = []
    for j in range(3):
        mj = [row[:] for row in m]
        for i in range(3):
            mj[i][j] = v[i]
        out.append(det(mj) / d)
    return out


def _inner(ks, ws, m, s):
    """For fixed (m, sigma) raw SVI is linear in (a, b*rho, b): least squares."""
    xs = [k - m for k in ks]
    ys = [math.sqrt(x * x + s * s) for x in xs]
    cols = [[1.0] * len(ks), xs, ys]
    ata = [[sum(ci[n] * cj[n] for n in range(len(ks))) for cj in cols] for ci in cols]
    atb = [sum(ci[n] * ws[n] for n in range(len(ks))) for ci in cols]
    sol = _solve3(ata, atb)
    if sol is None:
        return None
    a, c, b = sol
    if b <= 0 or abs(c) >= b:
        return None
    rho = c / b
    if a + b * s * math.sqrt(1 - rho * rho) < 0:      # total variance must stay >= 0
        return None
    sse = sum((a + c * x + b * y - w) ** 2 for x, y, w in zip(xs, ys, ws))
    return sse, (a, b, rho, m, s)


def fit_svi(ks: list[float], ws: list[float]) -> tuple[float, ...] | None:
    """Raw SVI (a, b, rho, m, sigma) by grid over (m, sigma) with the linear
    inner solve, refined twice around the best cell. Pure Python."""
    if len(ks) < MIN_POINTS:
        return None
    lo, hi = min(ks), max(ks)
    span = max(hi - lo, 1e-3)
    ms = [lo - 0.25 * span + i * 1.5 * span / 24 for i in range(25)]
    ss = [0.002 * (1.4 ** i) for i in range(20)]           # 0.002 .. ~1.2
    best = None
    for m in ms:
        for s in ss:
            r = _inner(ks, ws, m, s)
            if r and (best is None or r[0] < best[0]):
                best = r
    if best is None:
        return None
    dm, ds = 1.5 * span / 24, 1.4
    for _ in range(2):
        _, (a, b, rho, m0, s0) = best
        dm, ds = dm / 4, math.sqrt(ds)
        for i in range(-4, 5):
            for j in range(-4, 5):
                r = _inner(ks, ws, m0 + i * dm, s0 * ds ** j)
                if r and r[0] < best[0]:
                    best = r
    return best[1]


def p_touch(spot: float, barrier: float, vol: float, years: float) -> float | None:
    """Driftless GBM probability of touching `barrier` within `years`."""
    if spot <= 0 or barrier <= 0 or vol <= 0 or years <= 0:
        return None
    return min(1.0, 2.0 * ncdf(-abs(math.log(barrier / spot)) / (vol * math.sqrt(years))))


def sigma_1h(spot, iv, delta, price) -> float | None:
    """Same formula as paper_trader.sigma_1h (copied, not imported)."""
    try:
        spot, iv, delta, price = float(spot), float(iv), abs(float(delta)), float(price)
    except (TypeError, ValueError):
        return None
    if spot <= 0 or iv <= 0 or delta <= 0 or price <= 0:
        return None
    return spot * iv * math.sqrt(60 / MINUTES_PER_YEAR) * delta / price


def hours_left(now: datetime, close: str = AUTO_EOD) -> float:
    et = now.astimezone(ET)
    h, m = (int(x) for x in close.split(":"))
    return max(0.0, (et.replace(hour=h, minute=m, second=0, microsecond=0) - et).total_seconds() / 3600)


# ---------------------------------------------------------------- chain -> smile

def parse_occ(symbol: str) -> tuple[str, str, str, float]:
    """(ticker, YYYY-MM-DD, 'C'|'P', strike) from an OCC symbol."""
    root, ymd, right, k = symbol[:-15], symbol[-15:-9], symbol[-9], int(symbol[-8:]) / 1000
    return root, f"20{ymd[:2]}-{ymd[2:4]}-{ymd[4:]}", right, k


def years_to_expiry(expiry: str, now: datetime) -> float:
    end = datetime.fromisoformat(expiry).replace(hour=16, tzinfo=ET)
    return max((end - now).total_seconds(), 1800) / (365.0 * 86400)


def smile(chain: dict[str, dict], spot: float, t: float) -> dict:
    """Usable OTM quotes -> forward, (k, w) points, fit. `chain` maps OCC
    symbol -> Alpaca snapshot (latestQuote bp/ap)."""
    rows = {}
    for sym, snap in chain.items():
        q = (snap or {}).get("latestQuote") or {}
        bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
        if bid <= 0 or ask <= bid:
            continue
        mid = 0.5 * (bid + ask)
        if (ask - bid) / mid > MAX_REL_SPREAD:
            continue
        _, _, right, k = parse_occ(sym)
        rows.setdefault(k, {})[right] = mid
    # forward from put-call parity at the strikes nearest spot
    both = sorted((k for k, v in rows.items() if "C" in v and "P" in v), key=lambda k: abs(k - spot))
    fwd = median([k + rows[k]["C"] - rows[k]["P"] for k in both[:3]]) if both else spot
    if not (0.5 * spot < fwd < 1.5 * spot):
        fwd = spot
    ks, ws, ivs = [], [], []
    for k in sorted(rows):
        right = "P" if k < fwd else "C"
        px = rows[k].get(right)
        if px is None:
            continue
        iv = implied_vol(px, fwd, k, t, right)
        if iv is None:
            continue
        ks.append(math.log(k / fwd))
        ws.append(iv * iv * t)
        ivs.append(iv)
    params = fit_svi(ks, ws)
    out = {"fwd": fwd, "n": len(ks), "params": params, "rmse": None,
           "k_range": [round(min(ks), 4), round(max(ks), 4)] if ks else None}
    if params:
        fit_iv = [math.sqrt(max(svi_w(k, *params), 0.0) / t) for k in ks]
        out["rmse"] = math.sqrt(sum((f - v) ** 2 for f, v in zip(fit_iv, ivs)) / len(ks))
    return out


def iv_at(sm: dict, strike: float, t: float) -> float | None:
    if not sm.get("params"):
        return None
    w = svi_w(math.log(strike / sm["fwd"]), *sm["params"])
    return math.sqrt(w / t) if w > 0 else None


# ---------------------------------------------------------------- the record

def analyse(symbol: str, price: float, chain: dict, spot: float, now: datetime,
            lot: dict | None = None, target_ev: dict | None = None) -> dict:
    """Everything logged for one fill. Pure: no I/O."""
    ticker, expiry, right, strike = parse_occ(symbol)
    t = years_to_expiry(expiry, now)
    sm = smile(chain, spot, t)
    own = (chain.get(symbol) or {})
    q = own.get("latestQuote") or {}
    bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
    iv_snap = own.get("impliedVolatility")
    delta = (own.get("greeks") or {}).get("delta")
    iv_mid = implied_vol(0.5 * (bid + ask), sm["fwd"], strike, t, right) if bid > 0 and ask > bid else None
    iv_fit = iv_at(sm, strike, t)

    lot = lot or {}
    dte = lot.get("dte")
    route = lot.get("route")
    short_call = route == "AUTO" and right == "C" and float(dte if dte is not None else 99) < SHORT_CALL_DTE
    z = SHORT_CALL_Z if short_call else TARGET_Z
    win = float(lot.get("window_h") or 1.0)

    s_snap = sigma_1h(spot, iv_snap, delta, price)
    s_fit = sigma_1h(spot, iv_fit, delta, price)
    tgt_fit = None if s_fit is None else z * s_fit * math.sqrt(win)
    tgt_live = lot.get("target_pct")

    hrs = hours_left(now)
    yrs = hrs * 60 / MINUTES_PER_YEAR          # trading time, the trader's convention

    def touch(tgt):
        """P(underlying makes the move the option target needs, before 15:50)."""
        if tgt is None or delta in (None, 0) or spot <= 0:
            return None
        move = tgt * price / abs(float(delta))
        barrier = spot + move if right == "C" else spot - move
        vol = iv_at(sm, barrier, t) or iv_fit or (float(iv_snap) if iv_snap else None)
        return None if barrier <= 0 or not vol else p_touch(spot, barrier, vol, yrs)

    a = sm["params"]
    return {
        "ts": now.isoformat(timespec="seconds"), "id": lot.get("id"), "symbol": symbol,
        "ticker": ticker, "expiry": expiry, "right": right, "strike": strike, "route": route,
        "dte": dte, "price": price, "spot": spot, "fwd": round(sm["fwd"], 4), "t_years": t,
        "bid": bid, "ask": ask, "delta": delta,
        "iv_snapshot": iv_snap, "iv_mid": iv_mid, "iv_fit": iv_fit,
        "residual": None if iv_mid is None or iv_fit is None else iv_mid - iv_fit,
        "fit_ok": a is not None, "fit_n": sm["n"], "fit_rmse": sm["rmse"], "k_range": sm["k_range"],
        "svi": None if a is None else dict(zip(("a", "b", "rho", "m", "sigma"), a)),
        "z": z, "window_h": win,
        "sigma_1h_snapshot": s_snap, "sigma_1h_fit": s_fit, "sigma_1h_live": lot.get("sigma_1h"),
        "target_live": tgt_live, "target_basis_live": lot.get("target_basis"), "target_fit": tgt_fit,
        "hours_left": round(hrs, 3),
        "p_touch_live": touch(tgt_live), "p_touch_fit": touch(tgt_fit),
        "target_event": target_ev,
    }


# ---------------------------------------------------------------- I/O

class Data:
    """Market-data GETs only. Paper keys, the same env the trader reads."""

    def __init__(self) -> None:
        import requests
        key = os.environ.get("ALPACA_API_KEY") or os.environ.get("APCA_API_KEY_ID")
        sec = os.environ.get("ALPACA_SECRET_KEY") or os.environ.get("APCA_API_SECRET_KEY")
        if not key or not sec:
            raise SystemExit("ALPACA_API_KEY / ALPACA_SECRET_KEY not set")
        if not key.startswith("PK"):
            raise SystemExit("refusing: key does not look like a paper key (prefix PK)")
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec,
                               "accept": "application/json"})

    def get(self, path: str, **params) -> dict:
        for attempt in range(3):
            r = self.s.get(DATA_BASE + path, params=params, timeout=15)
            if r.status_code == 429 and attempt < 2:
                time.sleep(2 ** attempt + 1)
                continue
            r.raise_for_status()
            return r.json() if r.text else {}
        return {}

    def chain(self, ticker: str, expiry: str) -> dict[str, dict]:
        out, token = {}, None
        for _ in range(10):                                 # <= 10 pages, 1000 each
            p = {"feed": "indicative", "expiration_date": expiry, "limit": 1000}
            if token:
                p["page_token"] = token
            j = self.get(f"/v1beta1/options/snapshots/{ticker}", **p)
            out.update(j.get("snapshots") or {})
            token = j.get("next_page_token")
            if not token:
                break
        return out

    def spot(self, ticker: str) -> float | None:
        j = self.get("/v2/stocks/snapshots", symbols=ticker, feed="iex")
        v = (j or {}).get(ticker) or {}
        return float(v["latestTrade"]["p"]) if v.get("latestTrade") else None


def read_lot(lot_id: str | None) -> dict | None:
    if not lot_id or not STATE_FILE.is_file():
        return None
    try:
        return (json.loads(STATE_FILE.read_text()).get("lots") or {}).get(lot_id)
    except (OSError, json.JSONDecodeError):
        return None


def find_target_event(lot_id: str, tail_bytes: int = 200_000) -> dict | None:
    """The trader's `target` event for this lot, from the end of events.jsonl."""
    try:
        with EVENTS_FILE.open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - tail_bytes))
            lines = f.read().decode(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") == "target" and e.get("id") == lot_id:
            return {k: e.get(k) for k in ("basis", "sigma_1h", "target", "z", "window")}
    return None


def log_fill(api: Data, ev: dict, now: datetime | None = None) -> dict | None:
    now = now or datetime.now(ET)
    sym, price = ev.get("symbol"), ev.get("price")
    if not sym or price is None:
        return None
    ticker, expiry, _, _ = parse_occ(sym)
    rec = analyse(sym, float(price), api.chain(ticker, expiry), api.spot(ticker) or 0.0, now,
                  lot=read_lot(ev.get("id")) or {"id": ev.get("id")},
                  target_ev=find_target_event(ev.get("id")))
    path = STATE_DIR / f"svi_{now.astimezone(ET):%Y-%m-%d}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    return rec


def follow(poll: float = 2.0) -> None:
    """Tail events.jsonl and log every new entry fill. Starts at the end of the
    file (or the saved offset) so a restart never re-logs old fills."""
    api = Data()
    pos = int(OFFSET_FILE.read_text()) if OFFSET_FILE.is_file() else (
        EVENTS_FILE.stat().st_size if EVENTS_FILE.is_file() else 0)
    print(f"svi_logger: following {EVENTS_FILE} from byte {pos}", flush=True)
    while True:
        try:
            if EVENTS_FILE.is_file():
                size = EVENTS_FILE.stat().st_size
                if size < pos:                               # rotated or truncated
                    pos = 0
                if size > pos:
                    with EVENTS_FILE.open("rb") as f:
                        f.seek(pos)
                        chunk = f.read(size - pos)
                    keep = chunk.rfind(b"\n") + 1           # only whole lines
                    for line in chunk[:keep].decode(errors="replace").splitlines():
                        try:
                            ev = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if ev.get("event") == "buy_filled" and ev.get("leg") == "in":
                            time.sleep(SETTLE_S)
                            try:
                                r = log_fill(api, ev)
                                if r:
                                    print(f"  svi {r['symbol']}: fit={r['fit_ok']} n={r['fit_n']} "
                                          f"iv snap/mid/fit={_p(r['iv_snapshot'])}/{_p(r['iv_mid'])}/"
                                          f"{_p(r['iv_fit'])} target live/fit={_p(r['target_live'])}/"
                                          f"{_p(r['target_fit'])}", flush=True)
                            except Exception as exc:  # noqa: BLE001 — one bad fill never stops the log
                                print(f"  svi {ev.get('symbol')}: {exc}", file=sys.stderr, flush=True)
                    pos += keep
                    OFFSET_FILE.write_text(str(pos))
        except Exception as exc:  # noqa: BLE001
            print(f"svi_logger: {exc}", file=sys.stderr, flush=True)
        time.sleep(poll)


def _p(x) -> str:
    return "—" if x is None else f"{float(x)*100:.1f}%"


# ---------------------------------------------------------------- report

def report() -> int:
    recs = []
    for p in sorted(STATE_DIR.glob("svi_*.jsonl")):
        recs += [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    if not recs:
        print("no svi logs yet")
        return 0
    lots = (json.loads(STATE_FILE.read_text()).get("lots") or {}) if STATE_FILE.is_file() else {}
    ok = [r for r in recs if r.get("fit_ok")]
    print(f"{len(recs)} fills logged · fit ok {len(ok)} ({len(ok)/len(recs):.0%}) · median RMSE "
          f"{_p(median([r['fit_rmse'] for r in ok])) if ok else '—'}")
    rows = []
    for r in ok:
        lot = lots.get(r.get("id")) or {}
        if lot.get("status") != "closed":
            continue
        cost = sum(f["qty"] * f["price"] for f in lot.get("fills", []) if f["side"] == "buy")
        sold = sum(f["qty"] * f["price"] for f in lot.get("fills", []) if f["side"] == "sell")
        mg = lot.get("max_gain")
        rows.append({"res": r.get("residual"), "ret": sold / cost - 1 if cost else None,
                     "hit_live": None if mg is None or r.get("target_live") is None else mg >= r["target_live"],
                     "hit_fit": None if mg is None or r.get("target_fit") is None else mg >= r["target_fit"],
                     "p_live": r.get("p_touch_live"), "p_fit": r.get("p_touch_fit")})
    print(f"closed lots with a fit: {len(rows)}")
    if not rows:
        return 0
    for name, sel in (("rich  (resid > +2 vol pts)", lambda x: x["res"] is not None and x["res"] > 0.02),
                      ("fair  (within ±2)", lambda x: x["res"] is not None and abs(x["res"]) <= 0.02),
                      ("cheap (resid < -2)", lambda x: x["res"] is not None and x["res"] < -0.02)):
        g = [x for x in rows if sel(x) and x["ret"] is not None]
        if g:
            print(f"  {name}: n={len(g)}  mean return {sum(x['ret'] for x in g)/len(g):+.1%}")
    for k, pk in (("live", "p_live"), ("fit", "p_fit")):
        g = [x for x in rows if x[f"hit_{k}"] is not None and x[pk] is not None]
        if g:
            print(f"  {k} target: hit {sum(x[f'hit_{k}'] for x in g)/len(g):.0%} vs smile-implied "
                  f"{sum(x[pk] for x in g)/len(g):.0%} (n={len(g)})")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("follow")
    f = sub.add_parser("fit")
    f.add_argument("symbol")
    f.add_argument("--price", type=float, default=None)
    sub.add_parser("report")
    a = ap.parse_args()
    if a.cmd == "follow":
        follow()
    elif a.cmd == "fit":
        api = Data()
        ticker, expiry, _, _ = parse_occ(a.symbol)
        ch = api.chain(ticker, expiry)
        q = (ch.get(a.symbol) or {}).get("latestQuote") or {}
        px = a.price or 0.5 * (float(q.get("bp") or 0) + float(q.get("ap") or 0))
        print(json.dumps(analyse(a.symbol, px, ch, api.spot(ticker) or 0.0, datetime.now(ET)),
                         indent=1, default=str))
    else:
        return report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
