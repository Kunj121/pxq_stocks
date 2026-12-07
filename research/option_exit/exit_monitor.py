"""Exit signals for open long option positions, to Slack.

The entry side is `research/quantdata/sweep_alerts.py`. This is its counterpart for the
positions it produces: every 15 minutes in regular hours it marks each open option, reads
its state, and posts when an exit *signal* fires. A signal is an observable event — a level
traded through, IV off its entry, an opposing sweep, a time threshold, the model's verdict
flipping — not an instruction. Each one is posted with its own backtest record on the real
option marks (`real_marks.py`, `REAL_MARKS.md`), so the evidence travels with the alert.

    python research/option_exit/exit_monitor.py --status            # mark every position, print, post nothing
    python research/option_exit/exit_monitor.py --once --dry-run    # one pass, print what would post
    python research/option_exit/exit_monitor.py                     # poll in RTH, post to Slack

Positions live in `data/option_exit/positions.json`, one object per lot:

    {"ticker": "NVDA", "expiry": "2026-10-16", "strike": 230, "right": "PUT",
     "qty": 1, "entry": 5.45, "entry_ts": "2026-09-30 13:54", "direction": "BEAR"}

`direction` is the SWEEP's direction (the side you are expressing), which is what the flow
signals are measured against. `entry_iv` and `entry_spot` are filled in on the first run
from the underlying's 15-minute bar at `entry_ts` and written back.

Data: Alpaca for the option snapshot (quote, last, greeks, IV on the indicative feed), the
underlying's latest trade (IEX) and daily bars; Quant Data for the sweeps printed since
entry at the entry screen's own floor. No Robinhood dependency — the Robinhood MCP is only
callable from the tool layer, so a standalone poller cannot read positions from it.

Dedup: `data/option_exit/exit_alerts.parquet` records (position, signal) pairs posted, so a
restart replays nothing. Counted signals (opposing sweeps) re-post when the count rises.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(HERE.parent / "sweep_events"), str(HERE.parent / "quantdata")]

import directional as D                                    # noqa: E402
import lsmc_live as L                                      # noqa: E402
from backtest.client import AlpacaClient                   # noqa: E402
from backtest.data import load_bars                        # noqa: E402
from real_marks import bs_vec, implied_vol_vec, occ_symbol  # noqa: E402

TZ = "America/New_York"
YEAR = 365.0
DATA = ROOT / "data" / "option_exit"
POSITIONS = DATA / "positions.json"
LEDGER = DATA / "exit_alerts.parquet"
FLOW_DIR = DATA / "flow"
ARMS = DATA / "real_marks_arms.parquet"
MARKET_OPEN, MARKET_CLOSE = "09:30", "16:00"
PREMIUM_FLOOR = 1_000_000          # the entry screen's floor; an opposing print must clear it too

# signal key -> (label, arm name in real_marks_arms.parquet whose record is quoted)
SIGNALS = {
    "tp30":      ("+30% bid — a resting +30% limit would fill now", "TP +30% resting limit"),
    "tp50":      ("+50% bid", "TP +50% resting limit"),
    "tp100":     ("+100% bid", "TP +100% resting limit"),
    "stop50":    ("mid down 50% from entry", "stop −50%"),
    "iv_crush":  ("IV 20% below entry", "IV crush 20% below entry"),
    "iv_rich":   ("IV at 1.5x the 20-day realised", "IV rich: IV/RV20 >= 1.50"),
    "hurdle":    ("theta hurdle above 0.25 ATR/day", "theta hurdle > 0.25 ATR"),
    "opp_sweep": ("opposing $1M sweep printed since entry", "opposing $1M sweep, any side"),
    "dte21":     ("21 days to expiry", "time stop 21 DTE"),
    "dte10":     ("10 days to expiry", "time stop 10 DTE"),
    "dte3":      ("3 days to expiry — Robinhood force-closes at 15:30 on expiry day", None),
    "model":     ("LSMC verdict flipped", None),
}


# --------------------------------------------------------------------- positions
def load_positions(path: Path = POSITIONS) -> list[dict]:
    if not path.is_file():
        return []
    rows = json.loads(path.read_text())
    out = []
    for r in rows:
        if r.get("closed"):
            continue
        r = dict(r)
        r["expiry"] = pd.Timestamp(r["expiry"]).strftime("%Y-%m-%d")
        r["right"] = r["right"].upper()
        r["occ"] = occ_symbol(r["ticker"], r["expiry"], r["right"], float(r["strike"]))
        r.setdefault("direction", "BULL" if r["right"] == "CALL" else "BEAR")
        r.setdefault("qty", 1)
        out.append(r)
    return out


def save_positions(rows: list[dict], path: Path = POSITIONS) -> None:
    keep = [{k: v for k, v in r.items() if k != "occ"} for r in rows]
    path.write_text(json.dumps(keep, indent=2, default=str))


def fill_entry_iv(client: AlpacaClient, p: dict) -> dict:
    """Imply the entry IV from the fill against the underlying's 15-minute bar at entry (r = 0)."""
    if p.get("entry_iv") and p.get("entry_spot"):
        return p
    ts = pd.Timestamp(p["entry_ts"]).tz_localize(TZ) if pd.Timestamp(p["entry_ts"]).tz is None else pd.Timestamp(p["entry_ts"])
    start = (ts - pd.Timedelta(minutes=30)).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (ts + pd.Timedelta(minutes=15)).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    r = client._request(client.settings.data_base_url + "/v2/stocks/bars",
                        {"symbols": p["ticker"], "timeframe": "15Min", "start": start, "end": end, "feed": "sip", "limit": 10})
    bars = (r.get("bars") or {}).get(p["ticker"]) or []
    if not bars:
        raise RuntimeError(f"no underlying bar at entry for {p['ticker']} {p['entry_ts']}")
    spot = float(bars[-1]["c"])
    tau = (pd.Timestamp(p["expiry"] + " 16:00", tz=TZ) - ts).total_seconds() / 86400 / YEAR
    iv = float(implied_vol_vec(np.array([p["entry"]]), np.array([spot]), float(p["strike"]), np.array([tau]), p["right"] == "CALL")[0])
    p["entry_spot"], p["entry_iv"] = spot, iv
    return p


# -------------------------------------------------------------------------- data
def snapshots(client: AlpacaClient, occs: list[str]) -> dict:
    r = client._request(client.settings.data_base_url + "/v1beta1/options/snapshots",
                        {"symbols": ",".join(occs), "feed": "indicative"})
    return r.get("snapshots") or {}


def spots(client: AlpacaClient, tickers: list[str]) -> dict[str, float]:
    r = client._request(client.settings.data_base_url + "/v2/stocks/trades/latest",
                        {"symbols": ",".join(sorted(set(tickers))), "feed": "iex"})
    return {k: float(v["p"]) for k, v in (r.get("trades") or {}).items()}


def daily_stats(tickers: list[str]) -> dict[str, dict]:
    """20-session realised vol, ATR14, and the last 250 log returns, per ticker."""
    f = load_bars(sorted(set(tickers)), "2024-09-01", timeframe="1Day").frame
    out = {}
    for sym, g in f.groupby(level="symbol"):
        d = g.droplevel("symbol").sort_index()
        lr = np.log(d["close"]).diff().dropna()
        pc = d["close"].shift(1)
        tr = pd.concat([d["high"] - d["low"], (d["high"] - pc).abs(), (d["low"] - pc).abs()], axis=1).max(axis=1)
        out[sym] = {"rv20": float(lr.tail(20).std() * np.sqrt(252)), "rv10": float(lr.tail(10).std() * np.sqrt(252)),
                    "rv60": float(lr.tail(60).std() * np.sqrt(252)), "atr14": float(tr.tail(14).mean()),
                    "hist": lr.tail(250).values}
    return out


def flow_since(ticker: str, since: pd.Timestamp, today: str) -> pd.DataFrame:
    """Qualifying sweeps on `ticker` from the entry session to today, under the entry screen.

    Past sessions are cached once under data/option_exit/flow/; today's is refetched each
    poll. Direction is right x aggressor side, as everywhere else in this repo.
    """
    import feeds as F   # noqa: E402  (lazy: needs the Quant Data key)
    FLOW_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for s in pd.bdate_range(since.tz_convert(TZ).tz_localize(None).normalize(), today):
        sess = s.strftime("%Y-%m-%d")
        cache = FLOW_DIR / f"{ticker}_{sess}.parquet"
        if cache.is_file() and sess != today:
            frames.append(pd.read_parquet(cache))
            continue
        try:
            fl = F.sweeps(sess, premium_min=PREMIUM_FLOOR, tickers=[ticker])
        except Exception as ex:                      # a flow outage must not stop the marks
            print(f"  flow {ticker} {sess}: {ex}")
            continue
        fl.to_parquet(cache, index=False)          # today's file is overwritten each poll
        frames.append(fl)
    if not frames:
        return pd.DataFrame()
    fl = pd.concat(frames, ignore_index=True)
    if fl.empty:
        return fl
    fl["ts"] = pd.to_datetime(fl["ts"], utc=True).dt.tz_convert(TZ)
    fl["absdelta"] = fl["greeks.delta"].abs() if "greeks.delta" in fl else np.nan
    fl["direction"] = D.direction(fl)
    ok = fl["direction"].notna() & fl["absdelta"].between(D.DELTA_MIN, D.DELTA_MAX)
    if "isETF" in fl:
        ok &= ~D.is_fund(fl)
    fl = fl[ok & (fl["ts"] > since)]
    return fl.sort_values("ts")


# ------------------------------------------------------------------------- state
def mark_position(p: dict, snap: dict, spot: float, stats: dict, flow: pd.DataFrame, now: pd.Timestamp,
                  with_model: bool = True) -> dict:
    q, tr, gk = snap.get("latestQuote") or {}, snap.get("latestTrade") or {}, snap.get("greeks") or {}
    bid, ask = float(q.get("bp") or np.nan), float(q.get("ap") or np.nan)
    last = float(tr.get("p") or np.nan)
    mid = np.nanmean([bid, ask]) if not (np.isnan(bid) and np.isnan(ask)) else last
    K, is_call = float(p["strike"]), p["right"] == "CALL"
    expiry = pd.Timestamp(p["expiry"] + " 16:00", tz=TZ)
    tau = max((expiry - now).total_seconds(), 0) / 86400 / YEAR
    iv = snap.get("impliedVolatility")
    iv = float(iv) if iv else float(np.nan_to_num(implied_vol_vec(np.array([mid]), np.array([spot]), K, np.array([tau]), is_call)[0], nan=np.nan))
    entry_iv, entry_spot = float(p["entry_iv"]), float(p["entry_spot"])
    elapsed = max((now - pd.Timestamp(p["entry_ts"]).tz_localize(TZ)).total_seconds(), 0) / 86400 / YEAR
    sgn = 1 if p["direction"] == "BULL" else -1
    spot_ret = spot / entry_spot - 1
    fav_sigma = sgn * spot_ret / (entry_iv * np.sqrt(max(elapsed, 1 / YEAR)))
    theta = gk.get("theta")
    delta = gk.get("delta")
    atr = stats.get("atr14", np.nan)
    hurdle = abs(theta) / max(abs(delta), 1e-6) / atr if theta is not None and delta is not None and atr else np.nan
    opp = flow[flow["direction"] != p["direction"]] if len(flow) else flow
    same = flow[flow["direction"] == p["direction"]] if len(flow) else flow
    st = dict(
        ticker=p["ticker"], occ=p["occ"], right=p["right"], strike=K, expiry=p["expiry"], qty=int(p["qty"]),
        direction=p["direction"], entry=float(p["entry"]), entry_iv=entry_iv, entry_spot=entry_spot,
        spot=spot, spot_ret=spot_ret, fav_sigma=fav_sigma, bid=bid, ask=ask, last=last, mid=mid,
        ret_mid=mid / p["entry"] - 1, ret_bid=bid / p["entry"] - 1 if not np.isnan(bid) else np.nan,
        pnl=(mid - p["entry"]) * 100 * int(p["qty"]), dte=tau * YEAR, iv=iv, iv_rel=iv / entry_iv - 1 if iv else np.nan,
        rv20=stats.get("rv20", np.nan), iv_rv=iv / stats["rv20"] if iv and stats.get("rv20") else np.nan,
        delta=delta, theta=theta, hurdle_atr=hurdle, opp_n=len(opp), same_n=len(same),
        opp_last=(opp["ts"].iloc[-1].strftime("%d %b %H:%M") if len(opp) else ""),
        opp_premium=float(opp["premium"].sum()) if len(opp) else 0.0,
        spread_pct=(ask - bid) / mid if mid and not np.isnan(bid) else np.nan,
    )
    if with_model and tau * YEAR >= 1.0 and mid and mid > 0 and not np.isnan(bid):
        try:
            c = L.Contract(S0=spot, K=K, right=p["right"], mark=mid, bid=bid, ask=ask, entry=float(p["entry"]),
                           expiry=expiry, now=now)
            sig = stats.get("rv20") or c.iv
            o = L.evaluate(c, sig, 0.0, n=20_000)
            st.update(model_sig=sig, model_sigma_move=sig * np.sqrt(c.tau_now), model_sell_now=c.sell_pnl_now(),
                      model_hold=o["E_pnl_hold"], model_policy=o["E_pnl"], model_edge=o["edge"],
                      model_p_win=o["p_win"], model_verdict="HOLD" if o["edge"] > 0 else "SELL")
            try:
                st["model_indiff"] = L.indifference_move(c, sig)
            except Exception:
                st["model_indiff"] = np.nan
        except Exception as ex:
            st["model_error"] = str(ex)[:80]
    return st


def fired(st: dict) -> dict[str, float | int]:
    """Signal key -> value for every signal currently true. Counted signals carry their count."""
    f = {}
    if not np.isnan(st.get("ret_bid", np.nan)):
        for k, lvl in (("tp30", .3), ("tp50", .5), ("tp100", 1.0)):
            if st["ret_bid"] >= lvl:
                f[k] = 1
    if st["ret_mid"] <= -0.5:
        f["stop50"] = 1
    if not np.isnan(st.get("iv_rel", np.nan)) and st["iv_rel"] <= -0.2:
        f["iv_crush"] = 1
    if not np.isnan(st.get("iv_rv", np.nan)) and st["iv_rv"] >= 1.5:
        f["iv_rich"] = 1
    if not np.isnan(st.get("hurdle_atr", np.nan)) and st["hurdle_atr"] > 0.25:
        f["hurdle"] = 1
    if st["opp_n"] >= 1:
        f["opp_sweep"] = int(st["opp_n"])
    for k, d in (("dte21", 21), ("dte10", 10), ("dte3", 3)):
        if st["dte"] <= d:
            f[k] = 1
    if st.get("model_verdict"):
        f["model"] = st["model_verdict"]
    return f


# ------------------------------------------------------------------------ record
def load_arms() -> pd.DataFrame:
    if ARMS.is_file():
        a = pd.read_parquet(ARMS)
        return a[a.population == "buy-side"].set_index("arm")
    return pd.DataFrame()


def evidence(arms: pd.DataFrame, key: str) -> str:
    arm = SIGNALS[key][1]
    if arm is None or arm not in arms.index:
        return ""
    r = arms.loc[arm]
    return (f"backtest, 436 buy-side trades on real marks: vs hold {r.vs_hold:+.0%} "
            f"[{r.lo:+.0%}, {r.hi:+.0%}] · calls {r.bull_vs_hold:+.0%} · puts {r.bear_vs_hold:+.0%} · "
            f"beat holding in {int(r.cycles_pos)}/{int(r.cycles)} cycles")


def _n(x, fmt=",.2f", dash="?"):
    return dash if x is None or (isinstance(x, float) and np.isnan(x)) else format(x, fmt)


def status_line(st: dict) -> str:
    arrow = "🟢" if st["direction"] == "BULL" else "🔴"
    model = ""
    if st.get("model_verdict"):
        model = (f"\nmodel (1σ ±{st['model_sigma_move']:.1%} over the hold, no view): hold E[P&L] ${st['model_hold']:+,.0f} · "
                 f"sell now ${st['model_sell_now']:+,.0f} · policy ${st['model_policy']:+,.0f} → *{st['model_verdict']}*"
                 + (f" · indifference move {st['model_indiff']:+.1%}" if not np.isnan(st.get("model_indiff", np.nan)) else ""))
    flow = (f"flow since entry: {st['same_n']} same way · {st['opp_n']} opposing"
            + (f" (last {st['opp_last']}, ${st['opp_premium']:,.0f})" if st["opp_n"] else ""))
    return (f"{arrow} *{st['ticker']}* {st['right']} ${_n(st['strike'], 'g')} exp {st['expiry']} ({st['dte']:.0f}dte) × {st['qty']}\n"
            f"entry {st['entry']:.2f} → bid/ask {_n(st['bid'])}/{_n(st['ask'])} · mid {_n(st['mid'])} ({st['ret_mid']:+.0%}) · P&L ${st['pnl']:+,.0f}\n"
            f"spot {st['spot']:,.2f} ({st['spot_ret']:+.1%} · {st['fav_sigma']:+.1f}σ in your favour) · "
            f"IV {_n(st['iv'] * 100 if st['iv'] else None, '.0f')}% vs {st['entry_iv'] * 100:.0f}% at entry ({_n(st['iv_rel'], '+.0%')}) · "
            f"IV/RV20 {_n(st['iv_rv'], '.2f')} · Δ {_n(st['delta'], '.2f')} · θ/Δ/ATR {_n(st['hurdle_atr'], '.2f')}\n"
            f"{flow}{model}")


def format_signal(st: dict, key: str, value, arms: pd.DataFrame) -> str:
    label = SIGNALS[key][0]
    if key == "opp_sweep":
        label = f"{value} opposing $1M sweep{'s' if value > 1 else ''} since entry — last {st['opp_last']} ET, ${st['opp_premium']:,.0f}"
    if key == "model":
        label = f"LSMC verdict now *{value}* (edge ${st['model_edge']:+,.0f}/contract at 1σ ±{st['model_sigma_move']:.1%})"
    ev = evidence(arms, key)
    return f"⚑ *EXIT SIGNAL · {key}* — {label}\n{status_line(st)}" + (f"\n_{ev}_" if ev else "")


# ------------------------------------------------------------------------ ledger
STATE_LOG = DATA / "exit_monitor_log.parquet"


def log_states(states: list[dict]) -> None:
    """Append every poll's position state — the forward test's raw material (REAL_MARKS.md §6.5)."""
    if not states:
        return
    DATA.mkdir(parents=True, exist_ok=True)
    f = pd.DataFrame(states)
    f.insert(0, "polled_at", pd.Timestamp.now(tz=TZ).isoformat())
    f["fired"] = [",".join(f"{k}={v}" for k, v in fired(s).items()) for s in states]
    if STATE_LOG.is_file():
        f = pd.concat([pd.read_parquet(STATE_LOG), f], ignore_index=True)
    f.to_parquet(STATE_LOG, index=False)


def load_ledger() -> pd.DataFrame:
    if LEDGER.is_file():
        return pd.read_parquet(LEDGER)
    return pd.DataFrame(columns=["occ", "signal", "value", "ts"])


def already(ledger: pd.DataFrame, occ: str, key: str, value) -> bool:
    rows = ledger[(ledger.occ == occ) & (ledger.signal == key)]
    if rows.empty:
        return False
    if key in ("opp_sweep", "model"):
        return str(rows.iloc[-1]["value"]) == str(value)
    return True


# -------------------------------------------------------------------------- run
def session_today() -> str:
    return pd.Timestamp.now(tz=TZ).strftime("%Y-%m-%d")


def market_is_open(now=None) -> bool:
    now = now or pd.Timestamp.now(tz=TZ)
    return now.weekday() < 5 and MARKET_OPEN <= now.strftime("%H:%M") <= MARKET_CLOSE


def mark_all(positions: list[dict], client: AlpacaClient, with_flow: bool = True, with_model: bool = True) -> list[dict]:
    now = pd.Timestamp.now(tz=TZ)
    today = session_today()
    changed = False
    for p in positions:
        if not (p.get("entry_iv") and p.get("entry_spot")):
            fill_entry_iv(client, p)
            changed = True
    if changed:
        save_positions(positions)
    snaps = snapshots(client, [p["occ"] for p in positions])
    sp = spots(client, [p["ticker"] for p in positions])
    stats = daily_stats([p["ticker"] for p in positions])
    out = []
    for p in positions:
        snap = snaps.get(p["occ"])
        if snap is None or p["ticker"] not in sp:
            print(f"  no snapshot for {p['occ']}")
            continue
        since = pd.Timestamp(p["entry_ts"]).tz_localize(TZ) if pd.Timestamp(p["entry_ts"]).tz is None else pd.Timestamp(p["entry_ts"])
        fl = flow_since(p["ticker"], since, today) if with_flow else pd.DataFrame()
        out.append(mark_position(p, snap, sp[p["ticker"]], stats.get(p["ticker"], {}), fl, now, with_model))
    return out


def run_once(client: AlpacaClient, dry_run: bool, with_flow: bool, with_model: bool, poster=None) -> int:
    positions = load_positions()
    if not positions:
        print(f"no open positions in {POSITIONS}")
        return 0
    arms = load_arms()
    ledger = load_ledger()
    states = mark_all(positions, client, with_flow, with_model)
    log_states(states)
    new_rows, posted = [], 0
    for st in states:
        for key, val in fired(st).items():
            if already(ledger, st["occ"], key, val):
                continue
            text = format_signal(st, key, val, arms)
            print("\n" + text)
            if not dry_run and poster is not None:
                try:
                    poster.post(text)
                    posted += 1
                except Exception as ex:
                    print(f"  slack: {ex}")
                    continue
            new_rows.append({"occ": st["occ"], "signal": key, "value": str(val), "ts": pd.Timestamp.now(tz=TZ).isoformat()})
    if new_rows and not dry_run:
        DATA.mkdir(parents=True, exist_ok=True)
        pd.concat([ledger, pd.DataFrame(new_rows)], ignore_index=True).to_parquet(LEDGER, index=False)
    return posted


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--status", action="store_true", help="mark every position and print its state; post nothing")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--post-status", action="store_true", help="with --status, also post the table to Slack")
    ap.add_argument("--interval", type=int, default=900)
    ap.add_argument("--no-flow", action="store_true", help="skip Quant Data (no key, or save calls)")
    ap.add_argument("--no-model", action="store_true", help="skip the LSMC line")
    a = ap.parse_args()
    client = AlpacaClient()
    poster = None
    if not a.dry_run and not a.status or a.post_status:
        try:
            from execution.slack import Slack
            poster = Slack()
        except Exception as ex:
            print(f"slack unavailable, running dry: {ex}")
    if a.status:
        positions = load_positions()
        if not positions:
            print(f"no open positions in {POSITIONS}")
            return 0
        states = mark_all(positions, client, not a.no_flow, not a.no_model)
        text = "\n\n".join(status_line(s) for s in states)
        print(text)
        for s in states:
            f = fired(s)
            print(f"  signals live for {s['occ']}: {', '.join(f'{k}={v}' for k, v in f.items()) or 'none'}")
        if a.post_status and poster is not None:
            poster.post("*Open option positions*\n\n" + text)
        return 0
    if a.once:
        run_once(client, a.dry_run, not a.no_flow, not a.no_model, poster)
        return 0
    print(f"polling every {a.interval}s in regular hours · dry_run={a.dry_run}")
    while True:
        if market_is_open():
            try:
                run_once(client, a.dry_run, not a.no_flow, not a.no_model, poster)
            except Exception as ex:
                print(f"{pd.Timestamp.now(tz=TZ):%H:%M:%S} poll failed: {ex}")
        time.sleep(a.interval)


if __name__ == "__main__":
    raise SystemExit(main())
