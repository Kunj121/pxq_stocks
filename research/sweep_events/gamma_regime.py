"""Gamma regime at the sweep print — hypothesis 1 of the single-name gamma note.

For every simulable trigger in `data/dashboard_trades.parquet`, snapshot Quant Data's
gamma-by-strike at the trigger minute (`snapshotTime`, never the session close — the
close snapshot inflates the expiring row because each cell's greek comes from its last
trade) and reduce it to the handful of regime numbers the matched-placebo test splits on.

Two signs are carried side by side. The vendor's convention is calls positive, puts
negative — "dealers long calls, short puts" — which is an assumption, not an observation.
The *flow* sign flips either leg when the trailing 20 sessions of opening prints in
`data/sweep_flow/` show customers net buying it (ask-side size over bid-side size).
That cache only holds prints >= $100k, so the flow sign reads institutional flow, not
retail; it is still a measurement where the vendor's is a default.

Normalisation: net gamma ($ of delta per 1% move) x trailing daily sigma / trailing
dollar ADV = the share of a typical day's volume that dealer hedging would have to
trade on a typical day's move. Both trailing windows end the session BEFORE the trigger.

    python research/sweep_events/gamma_regime.py        # resumes from the snapshot cache

Writes `data/sweep_gamma_regime.parquet` (one row per trigger) and
`out/dashboard/gamma.js` (`window.GAMMA`, keyed `ticker|entry_ts` exactly as trades.js
keys its records) for `gamma_placebo.js`.
"""
from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "research" / "quantdata"))
from client import QuantData, QuantDataError  # noqa: E402

TZ = "America/New_York"
TRADES = ROOT / "data" / "dashboard_trades.parquet"
BARS = ROOT / "data" / "bars_15min_raw.parquet"
FLOW = ROOT / "data" / "sweep_flow"
CACHE = ROOT / "data" / "gamma_snapshots"
OUT = ROOT / "data" / "sweep_gamma_regime.parquet"
JS = ROOT / "out" / "dashboard" / "gamma.js"

LOOKBACK = 20      # sessions: sigma, dollar ADV, and the flow sign
LOCAL = 0.05       # strikes within +-5% of spot are "local"
FLIP_BAND = 0.10   # search for the sign change within +-10% of spot
PACE = 0.15        # seconds between calls; the server allows 240/min


def epoch_min(ts: pd.Timestamp) -> int:
    """Minutes since the epoch, from a naive New York timestamp — trades.js's key."""
    utc = pd.Timestamp(ts).tz_localize(TZ).tz_convert("UTC")
    return int((utc - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(minutes=1))


def parse(text: str) -> tuple[float, pd.DataFrame]:
    """The tool answers CSV-shaped text behind a `TICKER.stockPrice=` header."""
    if text.startswith('"'):
        text = json.loads(text)
    head, _, body = text.partition("\n\n")
    if "stockPrice=" not in head:
        return np.nan, pd.DataFrame(columns=["strike", "call", "put"])
    spot = float(head.strip().split("=", 1)[1])
    df = pd.read_csv(io.StringIO(body))
    df = df.rename(columns={"strikePrice": "strike", "callExposureSum": "call",
                            "putExposureSum": "put"})[["strike", "call", "put"]]
    return spot, df.astype(float)


def snapshot(q: QuantData, ticker: str, ts: pd.Timestamp) -> tuple[float, pd.DataFrame]:
    path = CACHE / f"{ticker}_{epoch_min(ts)}.parquet"
    if path.exists():
        df = pd.read_parquet(path)
        spot = float(df["spot"].iloc[0]) if len(df) else np.nan
        return spot, df[["strike", "call", "put"]]
    snap = pd.Timestamp(ts).tz_localize(TZ).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    text = q.call("qd_get_exposure_by_strike", ticker=ticker, greekMode="GAMMA",
                  representationMode="PER_ONE_PERCENT_MOVE", snapshotTime=snap)
    spot, df = parse(text)
    df["spot"] = spot
    df.to_parquet(path, index=False)
    time.sleep(PACE)
    return spot, df[["strike", "call", "put"]]


def reduce(df: pd.DataFrame, spot: float, direction: str, s_c: int, s_p: int) -> dict:
    """Collapse the strike profile to regime numbers under both sign conventions.

    `s_c`, `s_p` are the flow signs for calls and puts (+1 = dealer long that leg).
    The vendor convention is (+1, -1).
    """
    if df.empty or not np.isfinite(spot) or spot <= 0:
        return {}
    k = df["strike"].to_numpy()
    c = df["call"].to_numpy()
    p = -df["put"].to_numpy()          # magnitudes; the feed reports puts negative

    def net(mask, sc, sp) -> float:
        return float((sc * c[mask] + sp * p[mask]).sum())

    every = np.ones(len(k), bool)
    local = np.abs(k / spot - 1) <= LOCAL
    above = (k > spot) & (k <= spot * (1 + LOCAL))
    below = (k < spot) & (k >= spot * (1 - LOCAL))
    ahead = above if direction == "BULL" else below

    out = {
        "spot": spot, "n_strikes": int(len(k)),
        "call_sum": float(c.sum()), "put_sum": float(p.sum()),
        "gross": float(c.sum() + p.sum()),
    }
    for tag, (sc, sp) in {"vendor": (1, -1), "flow": (s_c, s_p)}.items():
        out[f"net_{tag}"] = net(every, sc, sp)
        out[f"local_net_{tag}"] = net(local, sc, sp)
        out[f"ahead_net_{tag}"] = net(ahead, sc, sp)
        # flip: the sign change of a 3-strike smoothed net nearest spot, within the band
        band = np.abs(k / spot - 1) <= FLIP_BAND
        kb, nb = k[band], sc * c[band] + sp * p[band]
        flip = np.nan
        if len(kb) >= 3:
            sm = np.convolve(nb, np.ones(3) / 3, mode="same")
            sgn = np.where(sm >= 0, 1, -1)
            idx = np.where(np.diff(sgn) != 0)[0]
            if len(idx):
                mids = (kb[idx] + kb[idx + 1]) / 2
                flip = float(mids[np.argmin(np.abs(mids - spot))])
        out[f"flip_{tag}"] = flip
        out[f"flip_dist_{tag}"] = flip / spot - 1 if np.isfinite(flip) else np.nan
    return out


def daily_bars() -> pd.DataFrame:
    """Trailing sigma and dollar ADV per (symbol, session), as of the PRIOR close."""
    b = pd.read_parquet(BARS)
    b["session"] = b["ts"].dt.tz_convert(TZ).dt.normalize().dt.tz_localize(None)
    b["dv"] = b["close"] * b["volume"]
    d = (b.groupby(["symbol", "session"]).agg(close=("close", "last"), dv=("dv", "sum"))
         .reset_index().sort_values(["symbol", "session"]))
    g = d.groupby("symbol")
    d["lr"] = g["close"].transform(lambda s: np.log(s).diff())
    d["sigma"] = d.groupby("symbol")["lr"].transform(lambda s: s.rolling(LOOKBACK).std())
    d["adv"] = d.groupby("symbol")["dv"].transform(lambda s: s.rolling(LOOKBACK).mean())
    d[["sigma_prior", "adv_prior"]] = d.groupby("symbol")[["sigma", "adv"]].shift(1)
    return d[["symbol", "session", "sigma_prior", "adv_prior"]]


def flow_by_session() -> pd.DataFrame:
    """Opening-print size by aggressor side, per (ticker, session), calls and puts apart."""
    cols = ["ticker", "contractType", "size", "tradeSideCode", "isOpeningPosition", "session"]
    frames = []
    for f in sorted(FLOW.glob("*.parquet")):
        df = pd.read_parquet(f)          # a holiday is cached as an empty, column-less file
        if set(cols) <= set(df.columns) and len(df):
            frames.append(df[cols])
    fl = pd.concat(frames, ignore_index=True)
    fl = fl[fl["isOpeningPosition"].fillna(False).astype(bool)].copy()
    fl["session"] = pd.to_datetime(fl["session"])
    buy = fl["tradeSideCode"].isin(["ASK", "ABOVE_ASK"])
    sell = fl["tradeSideCode"].isin(["BID", "BELOW_BID"])
    is_call = fl["contractType"] == "CALL"
    size = fl["size"].astype(float)
    fl["cb"] = np.where(buy & is_call, size, 0.0)
    fl["cs"] = np.where(sell & is_call, size, 0.0)
    fl["pb"] = np.where(buy & ~is_call, size, 0.0)
    fl["ps"] = np.where(sell & ~is_call, size, 0.0)
    return fl.groupby(["ticker", "session"])[["cb", "cs", "pb", "ps"]].sum().reset_index()


def flow_signs(flow: pd.DataFrame, sessions: np.ndarray, ticker: str,
               session: pd.Timestamp) -> dict:
    """Signs from the LOOKBACK sessions strictly before `session`; vendor default if none."""
    i = int(np.searchsorted(sessions, np.datetime64(session)))
    window = set(sessions[max(0, i - LOOKBACK):i])
    w = flow[(flow["ticker"] == ticker) & flow["session"].isin(window)]
    cb, cs, pb, ps = (float(w[c].sum()) for c in ("cb", "cs", "pb", "ps"))
    s_c = -1 if cb > cs else 1              # customers net buy calls -> dealers short them
    s_p = -1 if (pb + ps == 0 or pb > ps) else 1
    return {"flow_cb": cb, "flow_cs": cs, "flow_pb": pb, "flow_ps": ps,
            "s_c": s_c, "s_p": s_p, "flow_signed": bool(cb + cs + pb + ps > 0)}


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    trades = pd.read_parquet(TRADES)
    trades = trades[trades["simulable"]].copy()
    trades["session"] = pd.to_datetime(trades["session"])
    bars = daily_bars()
    sessions = np.sort(bars["session"].unique())
    flow = flow_by_session()
    q = QuantData()
    print(f"{len(trades)} simulable triggers; {len(list(CACHE.glob('*.parquet')))} cached")

    rows, t0 = [], time.time()
    for n, tr in enumerate(trades.itertuples(index=False), 1):
        ts = pd.Timestamp(tr.entry_ts)
        row = {"ticker": tr.ticker, "entry_ts": ts, "key": f"{tr.ticker}|{epoch_min(ts)}",
               "session": tr.session, "direction": tr.direction, "error": ""}
        row.update(flow_signs(flow, sessions, tr.ticker, tr.session))
        try:
            spot, prof = snapshot(q, tr.ticker, ts)
            row.update(reduce(prof, spot, tr.direction, row["s_c"], row["s_p"]))
        except QuantDataError as exc:
            row["error"] = str(exc)[:200]
        rows.append(row)
        if n % 50 == 0 or n == len(trades):
            print(f"  {n}/{len(trades)}  {time.time() - t0:.0f}s", flush=True)

    out = pd.DataFrame(rows).merge(
        bars.rename(columns={"symbol": "ticker"}), on=["ticker", "session"], how="left")
    scale = out["sigma_prior"] * 100 / out["adv_prior"]   # sigma is a fraction; gamma is per 1%
    for col in ("net_vendor", "net_flow", "local_net_vendor", "local_net_flow",
                "ahead_net_vendor", "ahead_net_flow", "gross"):
        out[f"{col}_norm"] = out[col] * scale
    out["sign_differs"] = (out["s_c"] != 1) | (out["s_p"] != -1)
    out.to_parquet(OUT, index=False)

    keep = [c for c in out.columns if c not in ("entry_ts", "session")]
    recs = out[keep].replace({np.nan: None}).to_dict("records")
    JS.write_text("window.GAMMA=" + json.dumps({r["key"]: r for r in recs}) + ";\n")

    ok = out["net_flow"].notna()
    print(f"\nwrote {OUT.name}: {ok.sum()} with a profile, {(~ok).sum()} without, "
          f"{out['error'].ne('').sum()} errors")
    print(f"flow sign differs from the vendor's on {out['sign_differs'].mean():.0%} of triggers "
          f"(calls flipped {(out['s_c'] == -1).mean():.0%}, puts flipped {(out['s_p'] == 1).mean():.0%})")
    print(f"normalised: {out['net_flow_norm'].notna().sum()} triggers have sigma and ADV")
    print("net_flow_norm quantiles:", out["net_flow_norm"].quantile([.1, .25, .5, .75, .9]).round(4).to_dict())


if __name__ == "__main__":
    main()
