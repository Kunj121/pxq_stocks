"""Replay the paper trader's AUTO entry mechanics on the channel's own prints.

    python research/quantdata/backtest_execution.py fetch --since 2026-01-01
    python research/quantdata/backtest_execution.py run   --since 2026-01-01
    python research/quantdata/backtest_execution.py reconcile --state state.json

The question (2026-11-23): the AUTO sleeve pays the ask and sells the bid on
2-10 % wide contracts. Which fix pays — gating on the ask instead of the mid
(option 2), or working the order at the mid instead of crossing (option 3)?

Population: `data/badge_flow/` screened exactly as the droplet unit screens it
(premium >= $1M, 0-60 dte, OI >= 2, no SNDK, buy side, the unit's trade types),
AUTO route only (no ISO), printed 09:30-15:30 ET, first print per contract per
session, index underlyings dropped (Alpaca cannot trade them).

Quote path: Quant Data's unconsolidated flow lists every trade on the contract
with the bid and ask at that moment. Between trades the quote is carried
forward; before the first trade the print's own quote is used. That makes every
variant slightly pessimistic on thin contracts in the same way, so the
comparison between variants is fair and the absolute level is approximate —
`reconcile` measures the gap against the eight live lots with full records.

Entry variants (the live code's constants: 40 s arrival lag, gate full at 1 %
and park beyond 3 %, 20 min stale, 10 min entry timeout):

    asrun      gate on mid/print, fill at the ask            (what runs today)
    askgate    gate on ask/print, fill at the ask            (option 2)
    midlimit   mid gate, limit at the mid, 10 min, else skip (option 3)
    midq       mid gate, limit at mid + 1/4 spread            (option 3, softer)
    both       ask gate + limit at the mid                   (2 + 3)
    spread4    asrun, skip when the spread is over 4 % of mid (reference)

A limit fills on the `through` standard: a later trade printed at or below the
limit. `--touch` relaxes it to the ask reaching the limit. Exits are identical
across variants and mirror `paper_trader._auto`: target 0.2 x sigma_1h on the
bid, after one hour sell below the clock-scaled band, flat at 15:50; sells fill
at the bid. `--midexit` works the exit at bid + 1/4 spread for 3 min first.
"""
from __future__ import annotations

import argparse
import inspect
import math
import sys
import time
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import client as qc  # noqa: E402
import sweep_alerts as sa  # noqa: E402

ET = ZoneInfo("America/New_York")
BADGE = ROOT / "data" / "badge_flow"
CACHE = ROOT / "data" / "quantdata_trades"
OUT = ROOT / "out" / "sweep_events"

LAG_S = 40
GAP_WAIT = 0.03
STALE = timedelta(minutes=20)
ENTRY_TIMEOUT = timedelta(minutes=10)
EXIT_FALLBACK = timedelta(minutes=3)
WINDOW = timedelta(hours=1)
LAST_ENTRY = (15, 30)
EOD = (15, 50)
Z = 0.2
FALLBACK = 0.03
MINUTES_PER_YEAR = 252 * 390
UNIT_TYPES = ("AUTO", "ISO", "AUCT", "M2S_AUTO", "AUCT_ISO")
VARIANTS = ("asrun", "askgate", "midlimit", "midq", "both", "spread4")
INCLUDES = ["TRADE_TIME", "OPTION_PRICE", "SIZE", "BID_PRICE", "ASK_PRICE", "TRADE_SIDE", "TRADE_TYPE"]


def osi_of(r) -> str:
    e = str(r["expirationDate"])[:10].replace("-", "")[2:]
    return f"{r['ticker']}{e}{'C' if r['contractType'] == 'CALL' else 'P'}{int(round(float(r['strikePrice']) * 1000)):08d}"


def population(since: str | None, until: str | None) -> pd.DataFrame:
    files = sorted(BADGE.glob("*.parquet"))
    frames = []
    for f in files:
        s = f.stem
        if (since and s < since) or (until and s > until):
            continue
        d = sa.screen(pd.read_parquet(f), premium_floor=1e6, dte_band=(0, 60), min_oi=2,
                      exclude_tickers=("SNDK",))
        if len(d):
            d = d.copy()
            d["session"] = s
            frames.append(d)
    p = pd.concat(frames, ignore_index=True)
    p = p[p["tradeSideCode"].isin(("ASK", "ABOVE_ASK")) & p["tradeType"].isin(UNIT_TYPES)]
    p = p[~p["tradeType"].astype(str).str.contains("ISO")]
    if "isIndex" in p:
        p = p[~p["isIndex"].fillna(False).astype(bool)]
    ts = pd.to_datetime(p["ts"]).dt.tz_convert(ET)
    hm = ts.dt.hour * 60 + ts.dt.minute
    p = p[(hm >= 9 * 60 + 30) & (hm <= LAST_ENTRY[0] * 60 + LAST_ENTRY[1])]
    p = p.assign(osi=p.apply(osi_of, axis=1), ts=ts).sort_values("ts")
    p = p.drop_duplicates(["session", "osi"], keep="first").reset_index(drop=True)
    return p


def cache_path(r) -> Path:
    return CACHE / r["session"] / f"{r['osi']}.parquet"


def _client():
    cls = next(v for v in vars(qc).values() if inspect.isclass(v) and hasattr(v, "pages"))
    return cls()


def fetch(pop: pd.DataFrame, refetch: bool = False) -> None:
    c = _client()
    todo = [r for _, r in pop.iterrows() if refetch or not cache_path(r).is_file()]
    print(f"{len(pop)} prints, {len(todo)} to fetch", flush=True)
    t0 = time.time()
    for n, r in enumerate(todo, 1):
        ts = pd.Timestamp(r["ts"])
        start = (ts - timedelta(minutes=1)).tz_convert("UTC")
        end = ts.replace(hour=15, minute=56, second=0, microsecond=0).tz_convert("UTC")
        try:
            df = c.pages("qd_get_order_flow_unconsolidated", page_size=1000, osi=r["osi"],
                         startTime=start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         endTime=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         sortField="TRADE_TIME", sortDirection="ASCENDING", includes=INCLUDES)
        except Exception as exc:  # noqa: BLE001 — one bad contract must not stop the pull
            print(f"  {r['session']} {r['osi']}: {str(exc)[:120]}", file=sys.stderr, flush=True)
            continue
        path = cache_path(r)
        path.parent.mkdir(parents=True, exist_ok=True)
        if len(df):
            df = df[["ts", "bidPrice", "askPrice", "optionPrice", "size", "tradeSideCode", "tradeType"]]
        else:
            df = pd.DataFrame(columns=["ts", "bidPrice", "askPrice", "optionPrice", "size", "tradeSideCode", "tradeType"])
        df.to_parquet(path, index=False)
        if n % 50 == 0 or n == len(todo):
            print(f"  {n}/{len(todo)} · {time.time() - t0:.0f}s", flush=True)


# ---------------------------------------------------------------------------
# the replay
# ---------------------------------------------------------------------------
class Path_:
    """The contract's quote path as arrays: times (ns, UTC), bid, ask, trade px."""

    def __init__(self, trades: pd.DataFrame, r) -> None:
        if len(trades):
            t = pd.to_datetime(trades["ts"]).dt.tz_convert("UTC")
            self.t = t.values.astype("datetime64[ns]").astype(np.int64)
            self.bid = trades["bidPrice"].to_numpy(float)
            self.ask = trades["askPrice"].to_numpy(float)
            self.px = trades["optionPrice"].to_numpy(float)
        else:
            self.t = np.array([], dtype=np.int64)
            self.bid = self.ask = self.px = np.array([])
        self.bid0, self.ask0 = float(r["bidPrice"]), float(r["askPrice"])
        self.n = len(self.t)

    @staticmethod
    def ns(ts: pd.Timestamp) -> int:
        return int(pd.Timestamp(ts).tz_convert("UTC").value)

    def quote(self, t_ns: int) -> tuple[float, float]:
        i = np.searchsorted(self.t, t_ns, side="right") - 1
        if i < 0:
            return self.bid0, self.ask0
        return float(self.bid[i]), float(self.ask[i])

    def next_index(self, t_ns: int) -> int:
        """Index of the first event strictly after t_ns, or n."""
        return int(np.searchsorted(self.t, t_ns, side="right"))


def sigma_1h(r, price: float) -> float | None:
    try:
        spot, iv, delta = float(r["stockPrice"]), float(r["impliedVolatility"]), abs(float(r["greeks.delta"]))
    except (TypeError, ValueError, KeyError):
        return None
    if iv > 3:  # the badge flow stores percent
        iv /= 100
    if spot <= 0 or iv <= 0 or delta <= 0 or price <= 0:
        return None
    return spot * iv * math.sqrt(60 / MINUTES_PER_YEAR) * delta / price


def _fill_limit(path: Path_, t_ns: int, limit: float, horizon_ns: int, touch: bool) -> int | None:
    """First event index in (t, t+horizon] where a buy limit fills."""
    i = path.next_index(t_ns)
    while i < path.n and path.t[i] <= t_ns + horizon_ns:
        hit = (path.ask[i] <= limit) if touch else (path.px[i] <= limit)
        if hit:
            return i
        i += 1
    return None


def entry(r, path: Path_, variant: str, touch: bool = False) -> dict | None:
    print_px = float(r["optionPrice"])
    t_print = Path_.ns(r["ts"])
    t_last = Path_.ns(pd.Timestamp(r["ts"]).replace(hour=LAST_ENTRY[0], minute=LAST_ENTRY[1], second=0, microsecond=0))
    t_stale = t_print + int(STALE.total_seconds() * 1e9)
    gate = "ask" if variant in ("askgate", "both") else "mid"
    order = "cross" if variant in ("asrun", "askgate", "spread4") else ("midq" if variant == "midq" else "mid")
    t_now = t_print + LAG_S * 10**9
    first = True
    while t_now <= min(t_stale, t_last):
        b, a = path.quote(t_now)
        if a <= 0 or b <= 0 or a < b:
            return None
        mid = (a + b) / 2
        spread = (a - b) / mid
        if first and variant == "spread4" and spread > 0.04:
            return {"skip": "spread"}
        ref = a if gate == "ask" else mid
        gap = ref / print_px - 1
        if first:
            seen = {"mid_gap": mid / print_px - 1, "ask_gap": a / print_px - 1, "spread": spread}
        first = False
        if gap <= GAP_WAIT:
            if order == "cross":
                return {**seen, "t": t_now, "fill": a, "waited_s": (t_now - t_print) / 1e9 - LAG_S}
            limit = mid if order == "mid" else mid + (a - b) / 4
            j = _fill_limit(path, t_now, limit, int(ENTRY_TIMEOUT.total_seconds() * 1e9), touch)
            if j is None:
                return {**seen, "skip": "limit unfilled"}
            return {**seen, "t": int(path.t[j]), "fill": limit, "waited_s": (t_now - t_print) / 1e9 - LAG_S}
        i = path.next_index(t_now)
        if i >= path.n:
            return {**seen, "skip": "never came back"}
        t_now = int(path.t[i])
    return {**(seen if not first else {}), "skip": "never came back"}


def exit_(r, path: Path_, t_entry: int, fill: float, midexit: bool = False) -> dict:
    sig = sigma_1h(r, fill)
    target = Z * sig if sig else FALLBACK
    unit = target if sig else FALLBACK
    t_eod = Path_.ns(pd.Timestamp(r["ts"]).replace(hour=EOD[0], minute=EOD[1], second=0, microsecond=0))
    t_window = t_entry + int(WINDOW.total_seconds() * 1e9)

    def sell(i_or_t, why):
        t = int(path.t[i_or_t]) if isinstance(i_or_t, (int, np.integer)) and why != "eod" else i_or_t
        b, a = path.quote(t)
        px = b
        if midexit and b > 0:
            limit = b + (a - b) / 4
            j = path.next_index(t)
            h = t + int(EXIT_FALLBACK.total_seconds() * 1e9)
            px = None
            while j < path.n and path.t[j] <= h:
                if path.px[j] >= limit:
                    px = limit
                    break
                j += 1
            if px is None:
                px = path.quote(h)[0]
        return {"exit": px, "t_exit": t, "why": why, "target": target, "sigma": sig}

    i = path.next_index(t_entry)
    while i < path.n and path.t[i] <= t_eod:
        b = path.bid[i]
        gain = b / fill - 1
        if gain >= target:
            return sell(i, "target")
        if path.t[i] >= t_window:
            hours = max(0.0, (t_eod - path.t[i]) / 3.6e12)
            band = unit * math.sqrt(hours)
            if gain <= -band:
                return sell(i, "band")
        i += 1
    return sell(t_eod, "eod")


def replay(pop: pd.DataFrame, variants=VARIANTS, touch: bool = False, midexit: bool = False) -> pd.DataFrame:
    rows = []
    for _, r in pop.iterrows():
        p = cache_path(r)
        if not p.is_file():
            continue
        path = Path_(pd.read_parquet(p), r)
        base = {"session": r["session"], "osi": r["osi"], "ticker": r["ticker"], "print": float(r["optionPrice"]),
                "premium": float(r["premium"]), "n_trades": path.n, "spread_print": (path.ask0 - path.bid0) / ((path.ask0 + path.bid0) / 2) if path.ask0 > 0 else None}
        for v in variants:
            e = entry(r, path, v, touch)
            row = {**base, "variant": v}
            if e is None:
                row.update(skip="no quote")
            elif "skip" in e:
                row.update({k: e.get(k) for k in ("mid_gap", "ask_gap", "spread")}, skip=e["skip"])
            else:
                x = exit_(r, path, e["t"], e["fill"], midexit)
                row.update({k: e.get(k) for k in ("mid_gap", "ask_gap", "spread", "fill", "waited_s")},
                           t_entry=pd.Timestamp(e["t"], tz="UTC").tz_convert(ET), **x,
                           ret=x["exit"] / e["fill"] - 1, fill_gap=e["fill"] / float(r["optionPrice"]) - 1)
            rows.append(row)
    return pd.DataFrame(rows)


def cluster_t(ret: pd.Series, groups: pd.Series) -> float:
    m = ret.mean()
    g = (ret - m).groupby(groups).sum()
    se = math.sqrt((g**2).sum()) / len(ret)
    return m / se if se > 0 else float("nan")


def summarise(res: pd.DataFrame, stake: float = 10_000) -> pd.DataFrame:
    out = []
    base = res[(res.variant == "asrun") & res.ret.notna()].set_index(["session", "osi"])["ret"]
    for v, d in res.groupby("variant", sort=False):
        e = d[d.ret.notna()]
        w, l = e[e.ret > 0], e[e.ret <= 0]
        paired = e.set_index(["session", "osi"])["ret"]
        common = paired.index.intersection(base.index)
        diff = (paired.loc[common] - base.loc[common]) if len(common) else pd.Series(dtype=float)
        out.append({"variant": v, "prints": len(d), "entered": len(e), "fill%": len(e) / max(len(d), 1),
                    "mean%": e.ret.mean() * 100, "median%": e.ret.median() * 100,
                    "t(session)": cluster_t(e.ret, e.session) if len(e) > 2 else float("nan"),
                    "win%": len(w) / max(len(e), 1) * 100, "avg win%": w.ret.mean() * 100, "avg loss%": l.ret.mean() * 100,
                    "fill vs print%": e.fill_gap.mean() * 100,
                    "$ at 10k/lot": e.ret.sum() * stake,
                    "Δ vs asrun (paired)%": diff.mean() * 100 if len(diff) else float("nan"),
                    "Δ t": cluster_t(diff, pd.Series([i[0] for i in diff.index], index=diff.index)) if len(diff) > 2 else float("nan"),
                    "n paired": len(diff)})
    return pd.DataFrame(out).set_index("variant")


def main() -> int:
    global LAG_S
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("fetch", "run", "reconcile"))
    ap.add_argument("--since"); ap.add_argument("--until")
    ap.add_argument("--refetch", action="store_true")
    ap.add_argument("--touch", action="store_true", help="limit fills when the ask reaches it, not only on a trade through it")
    ap.add_argument("--midexit", action="store_true", help="work exits at bid + 1/4 spread for 3 min, then the bid")
    ap.add_argument("--lag", type=int, default=LAG_S)
    ap.add_argument("--state", help="reconcile: the droplet's state.json")
    ap.add_argument("--out", default=str(OUT / "execution_backtest.parquet"))
    a = ap.parse_args()
    LAG_S = a.lag
    pop = population(a.since, a.until)
    if a.cmd == "fetch":
        fetch(pop, a.refetch)
        return 0
    res = replay(pop, touch=a.touch, midexit=a.midexit)
    if a.cmd == "reconcile":
        import json
        lots = json.load(open(a.state))["lots"].values()
        live = {l["symbol"]: l for l in lots if l.get("route") == "AUTO" and l.get("fills")}
        d = res[(res.variant == "asrun") & res.osi.isin(live)]
        print(f"{'lot':24} {'live ask':>8} {'bt fill':>8} {'live fill':>9} {'live exit':>9} {'bt exit':>8} {'live ret':>8} {'bt ret':>7} {'bt why':>7}")
        for _, x in d.iterrows():
            l = live[x.osi]; buys = [f for f in l["fills"] if f["side"] == "buy"]; sells = [f for f in l["fills"] if f["side"] == "sell"]
            lf = buys[0]["price"]; le = sells[0]["price"] if sells else float("nan")
            print(f"{x.osi:24} {'':>8} {x.fill if pd.notna(x.fill) else float('nan'):8.2f} {lf:9.2f} {le:9.2f} {x.exit if pd.notna(x.get('exit')) else float('nan'):8.2f} {le/lf*100-100:+7.1f}% {x.ret*100 if pd.notna(x.ret) else float('nan'):+6.1f}% {str(x.get('why')):>7}")
        return 0
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    res.to_parquet(a.out, index=False)
    pd.set_option("display.width", 250); pd.set_option("display.float_format", lambda v: f"{v:,.2f}")
    print(f"population {len(pop)} prints, {res.osi.nunique()} with a quote path · lag {LAG_S}s · fills on the "
          f"{'touch' if a.touch else 'through'} standard · exits at the {'worked mid' if a.midexit else 'bid'}")
    print(summarise(res).to_string())
    e = res[res.ret.notna() & (res.variant == "asrun")]
    print("\nas-run skips:", res[res.variant == "asrun"].skip.value_counts().to_dict())
    print("as-run exits:", e.why.value_counts().to_dict())
    for v in ("midlimit", "midq", "both"):
        print(f"{v} skips:", res[res.variant == v].skip.value_counts().to_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
