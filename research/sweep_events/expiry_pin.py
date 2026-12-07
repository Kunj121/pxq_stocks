"""Expiry-day pinning at the strike the sweep trade exits into.

The strategy exits at intrinsic on the monthly expiry, so what its exit value depends on
is whether the close is pulled toward the strike where the expiring series' open interest
sits. The expiration-pinning literature finds that effect on expiry day for the expiring
strikes, not as a wall weeks earlier (GAMMA_LIQUIDITY.md). This tests it on the 371
(ticker, expiry) pairs the trade log exits into.

Target: the expiring series' MAX-PAIN strike, computed from `qd_get_open_interest_by_strike`
restricted to that expiration on the expiry session (open interest is published after the
open, so it is known at the open and fixed for the day; the computation reproduces the
vendor's `maxPainStrikePrice` exactly). The local max-OI strike is a secondary target.

Pre-registered, before any outcome was looked at:

  PULL — on expiry day the close is pulled toward the max-pain strike more than on matched
  placebo days. pull = |d_open| - |d_close| in daily-sigma units, where d is the signed log
  distance from the strike. Each expiry day is paired with the same ticker's non-Friday
  sessions within +-40 sessions, each given a reference level at the SAME signed starting
  distance from its own open. The paired difference, expiry minus the mean of its
  placebos, is positive. Clustered by ticker.
  Secondary: the close lands ON the strike (nearest strike to the close is the target)
  more often than the placebo level is landed on.

Everything else is exploratory and labelled so.

    python research/sweep_events/expiry_pin.py     # 371 OI calls, cached under data/expiry_oi/

Writes `data/sweep_expiry_pin.parquet` (one row per pair) and
`out/sweep_events/expiry_pin.txt`.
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
CACHE = ROOT / "data" / "expiry_oi"
OUT = ROOT / "data" / "sweep_expiry_pin.parquet"
TXT = ROOT / "out" / "sweep_events" / "expiry_pin.txt"

LOOKBACK = 20       # sessions of trailing sigma and share ADV
WINDOW = 40         # placebo sessions either side of the expiry
LOCAL_Z = 3.0       # the local max-OI strike is searched within +-3 sigma of the open
NEAR_Z = 0.25       # "near the strike" band, in daily sigma
PACE = 0.15
BOOT = 2000
SEED = 20261005

LINES: list[str] = []


def say(s: str = "") -> None:
    print(s)
    LINES.append(s)


# ----------------------------------------------------------------------------- data
def daily(bars: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Per symbol: one row per session with open, close, high, low, prior close, trailing
    sigma and share ADV as of the prior close."""
    b = bars.copy()
    b["session"] = b["ts"].dt.tz_convert(TZ).dt.normalize().dt.tz_localize(None)
    b = b.sort_values(["symbol", "ts"])
    d = (b.groupby(["symbol", "session"])
         .agg(open=("open", "first"), close=("close", "last"), high=("high", "max"),
              low=("low", "min"), volume=("volume", "sum")).reset_index())
    out = {}
    for sym, g in d.groupby("symbol", sort=False):
        g = g.sort_values("session").reset_index(drop=True)
        g["prev_close"] = g["close"].shift(1)
        lr = np.log(g["close"]).diff()
        g["sigma"] = lr.rolling(LOOKBACK).std().shift(1)
        g["adv"] = g["volume"].rolling(LOOKBACK).mean().shift(1)
        g["dow"] = g["session"].dt.dayofweek
        out[sym] = g
    return out


def oi_grid(q: QuantData, ticker: str, expiry: str) -> pd.DataFrame:
    path = CACHE / f"{ticker}_{expiry}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    text = q.call("qd_get_open_interest_by_strike", ticker=ticker, expirationDate=expiry,
                  sessionDate=expiry)
    if text.startswith('"'):
        text = json.loads(text)
    body = text.partition("\n\n")[2]
    df = pd.read_csv(io.StringIO(body)) if body.strip() else pd.DataFrame()
    if len(df):
        df = df.rename(columns={"strikePrice": "strike", "callOpenInterest": "call",
                                "putOpenInterest": "put"})[["strike", "call", "put"]].astype(float)
    else:
        df = pd.DataFrame(columns=["strike", "call", "put"])
    df.to_parquet(path, index=False)
    time.sleep(PACE)
    return df


def targets(grid: pd.DataFrame, open_: float, sigma: float) -> dict:
    k = grid["strike"].to_numpy(float)
    c = grid["call"].to_numpy(float)
    p = grid["put"].to_numpy(float)
    order = np.argsort(k)
    k, c, p = k[order], c[order], p[order]
    pain = np.array([(np.maximum(s - k, 0) * c).sum() + (np.maximum(k - s, 0) * p).sum() for s in k])
    i_pain = int(np.argmin(pain))
    z = np.log(k / open_) / sigma
    local = np.abs(z) <= LOCAL_Z
    i_heavy = int(np.flatnonzero(local)[np.argmax((c + p)[local])]) if local.any() else i_pain

    def spacing(i: int) -> float:
        gaps = []
        if i > 0:
            gaps.append(k[i] - k[i - 1])
        if i < len(k) - 1:
            gaps.append(k[i + 1] - k[i])
        return float(min(gaps)) if gaps else np.nan

    return {"k_pain": float(k[i_pain]), "sp_pain": spacing(i_pain),
            "k_heavy": float(k[i_heavy]), "sp_heavy": spacing(i_heavy),
            "oi_total": float((c + p).sum()), "oi_local": float((c + p)[local].sum()),
            "oi_at_pain": float(c[i_pain] + p[i_pain]), "n_strikes": int(len(k)),
            "_grid": k}


def metrics(open_: float, close: float, prev: float, hi: float, lo: float,
            K: float, sigma: float, half_sp_log: float) -> dict:
    d_open = np.log(open_ / K) / sigma
    d_close = np.log(close / K) / sigma
    d_prev = np.log(prev / K) / sigma
    return {"d_open": d_open, "d_close": d_close,
            "pull": abs(d_open) - abs(d_close), "pull_prev": abs(d_prev) - abs(d_close),
            "at": float(abs(np.log(close / K)) <= half_sp_log),
            "near": float(abs(d_close) <= NEAR_Z),
            "touch": float(lo <= K <= hi),
            "absret": abs(np.log(close / open_)) / sigma}


def placebo_mean(g: pd.DataFrame, j0: int, K: float, open_e: float, prev_e: float,
                 sigma: float, half_sp_log: float) -> tuple[dict, int]:
    """Same ticker, non-Friday sessions within +-WINDOW of the expiry row j0, each with a
    reference level at the same signed log distance from its own open (and prior close)."""
    lo, hi = max(0, j0 - WINDOW), min(len(g), j0 + WINDOW + 1)
    rows = []
    for j in range(lo, hi):
        r = g.iloc[j]
        if j == j0 or r["dow"] == 4 or not np.isfinite(r["prev_close"]):
            continue
        L = r["open"] * K / open_e
        m = metrics(r["open"], r["close"], r["prev_close"], r["high"], r["low"], L, sigma, half_sp_log)
        Lp = r["prev_close"] * K / prev_e
        m["pull_prev"] = abs(np.log(r["prev_close"] / Lp)) / sigma - abs(np.log(r["close"] / Lp)) / sigma
        rows.append(m)
    if not rows:
        return {}, 0
    return pd.DataFrame(rows).mean().to_dict(), len(rows)


# ----------------------------------------------------------------------------- stats
def boot_mean(x: np.ndarray, clusters: np.ndarray, rng: np.random.Generator) -> tuple[float, float, float]:
    """Cluster bootstrap of a one-sample mean."""
    groups = [x[clusters == c] for c in np.unique(clusters)]
    draws = np.empty(BOOT)
    for i in range(BOOT):
        pick = rng.integers(0, len(groups), len(groups))
        draws[i] = np.concatenate([groups[j] for j in pick]).mean()
    return float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5)), float((draws <= 0).mean())


def paired(df: pd.DataFrame, col: str, label: str, rng: np.random.Generator,
           pct: bool = False, cuts: bool = True) -> None:
    d = df.dropna(subset=[f"{col}_e", f"{col}_p"]).copy()
    scale = 100 if pct else 1
    delta = (d[f"{col}_e"] - d[f"{col}_p"]).to_numpy() * scale
    se = delta.std(ddof=1) / np.sqrt(len(delta))
    say(f"\n--- {label}: {col}  (n={len(d)}, names={d['ticker'].nunique()})")
    say(f"    expiry mean {d[f'{col}_e'].mean() * scale:+.3f}   placebo mean {d[f'{col}_p'].mean() * scale:+.3f}   "
        f"paired diff {delta.mean():+.3f}  SE {se:.3f}  t={delta.mean() / se:+.2f}")
    l, u, sh = boot_mean(delta, d["ticker"].to_numpy(), rng)
    say(f"    clustered by ticker   95% CI [{l:+.3f}, {u:+.3f}]  share<=0 {sh:.0%}")
    l, u, sh = boot_mean(delta, d["expiry"].to_numpy(), rng)
    say(f"    clustered by expiry   95% CI [{l:+.3f}, {u:+.3f}]  share<=0 {sh:.0%}  (12 clusters)")
    if cuts:
        for tag, keep in (("ex-MU", d["ticker"] != "MU"),
                          ("ex-top3", ~d["ticker"].isin(["NVDA", "TSLA", "MU"]))):
            e = d[keep]
            dl = (e[f"{col}_e"] - e[f"{col}_p"]).to_numpy() * scale
            l, u, sh = boot_mean(dl, e["ticker"].to_numpy(), rng)
            say(f"    {tag:8s} n={len(e):3d}  diff {dl.mean():+.3f}  t={dl.mean() / (dl.std(ddof=1) / np.sqrt(len(dl))):+.2f}  "
                f"by ticker [{l:+.3f}, {u:+.3f}]")


def by_bins(df: pd.DataFrame, col: str, key: str, edges: list[float], label: str, pct: bool = False) -> None:
    d = df.dropna(subset=[f"{col}_e", f"{col}_p", key]).copy()
    scale = 100 if pct else 1
    say(f"    {label}: paired {col} by {key}")
    for a, b in zip(edges[:-1], edges[1:]):
        e = d[(d[key] >= a) & (d[key] < b)]
        if len(e) < 10:
            continue
        dl = (e[f"{col}_e"] - e[f"{col}_p"]).to_numpy() * scale
        say(f"      [{a:g}, {b:g})  n={len(e):3d}  expiry {e[f'{col}_e'].mean() * scale:+.3f}  "
            f"placebo {e[f'{col}_p'].mean() * scale:+.3f}  diff {dl.mean():+.3f}  "
            f"t={dl.mean() / (dl.std(ddof=1) / np.sqrt(len(dl))):+.2f}")


# ----------------------------------------------------------------------------- main
def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    trades = pd.read_parquet(TRADES)
    trades = trades[trades["simulable"]].copy()
    trades["expiry"] = pd.to_datetime(trades["expiry"]).dt.strftime("%Y-%m-%d")
    pairs = (trades.groupby(["ticker", "expiry"])
             .agg(n_trades=("ret", "size"), mean_ret=("ret", "mean")).reset_index())
    bars = pd.read_parquet(BARS)
    D = daily(bars)
    q = QuantData()
    say(f"{len(pairs)} (ticker, expiry) pairs from {trades['ticker'].nunique()} names and "
        f"{pairs['expiry'].nunique()} monthly expiries; {len(list(CACHE.glob('*.parquet')))} grids cached")

    rows, t0 = [], time.time()
    for n, pr in enumerate(pairs.itertuples(index=False), 1):
        row = {"ticker": pr.ticker, "expiry": pr.expiry, "n_trades": pr.n_trades, "mean_ret": pr.mean_ret}
        g = D.get(pr.ticker)
        ex = pd.Timestamp(pr.expiry)
        if g is None or not (g["session"] == ex).any():
            row["error"] = "no bars on expiry"
            rows.append(row)
            continue
        j0 = int(np.flatnonzero(g["session"] == ex)[0])
        r = g.iloc[j0]
        if not (np.isfinite(r["sigma"]) and np.isfinite(r["prev_close"])):
            row["error"] = "no trailing sigma"
            rows.append(row)
            continue
        try:
            grid = oi_grid(q, pr.ticker, pr.expiry)
        except QuantDataError as exc:
            row["error"] = str(exc)[:160]
            rows.append(row)
            continue
        if len(grid) < 3:
            row["error"] = "empty grid"
            rows.append(row)
            continue
        sigma = float(r["sigma"])
        tg = targets(grid, float(r["open"]), sigma)
        row.update({k: v for k, v in tg.items() if not k.startswith("_")})
        row.update({"open": r["open"], "close": r["close"], "prev_close": r["prev_close"],
                    "sigma": sigma, "adv": r["adv"], "oi_share_adv": tg["oi_total"] * 100 / r["adv"],
                    "oi_local_share_adv": tg["oi_local"] * 100 / r["adv"]})
        for tag, K, sp in (("pain", tg["k_pain"], tg["sp_pain"]), ("heavy", tg["k_heavy"], tg["sp_heavy"])):
            half = 0.5 * sp / K if np.isfinite(sp) else 0.0
            me = metrics(r["open"], r["close"], r["prev_close"], r["high"], r["low"], K, sigma, half)
            mp, npl = placebo_mean(g, j0, K, float(r["open"]), float(r["prev_close"]), sigma, half)
            # mirror level on the same day: same log distance, opposite side of the open
            Lm = float(r["open"]) ** 2 / K
            mm = metrics(r["open"], r["close"], r["prev_close"], r["high"], r["low"], Lm, sigma, half)
            row[f"K_{tag}"] = K
            row[f"n_placebo_{tag}"] = npl
            for k_, v in me.items():
                row[f"{tag}_{k_}_e"] = v
            for k_, v in mp.items():
                row[f"{tag}_{k_}_p"] = v
            row[f"{tag}_pull_m"] = mm["pull"]
            row[f"{tag}_at_m"] = mm["at"]
            row[f"{tag}_near_m"] = mm["near"]
        rows.append(row)
        if n % 50 == 0 or n == len(pairs):
            print(f"  {n}/{len(pairs)}  {time.time() - t0:.0f}s", flush=True)

    df = pd.DataFrame(rows)
    df.to_parquet(OUT, index=False)
    rng = np.random.default_rng(SEED)
    ok = df[df["error"].isna()] if "error" in df else df
    ok = ok.dropna(subset=["pain_pull_e", "pain_pull_p"])
    say(f"{len(ok)} pairs scored ({df['error'].notna().sum() if 'error' in df else 0} dropped); "
        f"placebo days per pair median {ok['n_placebo_pain'].median():.0f}")
    say(f"max pain vs open: median |d_open| {ok['pain_d_open_e'].abs().median():.2f} sigma; "
        f"max pain == local max-OI strike on {(ok['K_pain'] == ok['K_heavy']).mean():.0%} of pairs; "
        f"expiring OI = {ok['oi_share_adv'].median():.2f} x share ADV (median)")
    say(f"expiry-day |close/open| {ok['pain_absret_e'].mean():.2f} sigma vs placebo days {ok['pain_absret_p'].mean():.2f} "
        f"(ratio {ok['pain_absret_e'].mean() / ok['pain_absret_p'].mean():.2f})")

    # the pre-registered measures use the pain_* prefix; rename for the helpers
    def view(prefix: str) -> pd.DataFrame:
        v = ok.copy()
        for c in list(v.columns):
            if c.startswith(prefix + "_"):
                v[c[len(prefix) + 1:]] = v[c]
        return v

    P = view("pain")
    say("\n=== 1. PRE-REGISTERED: pull toward the max-pain strike vs matched placebo days ===")
    paired(P, "pull", "claim", rng)
    say("    from the prior close instead of the open:")
    paired(P, "pull_prev", "claim / prior close", rng, cuts=False)
    say("\n=== 1b. PRE-REGISTERED secondary: the close lands ON the strike ===")
    paired(P, "at", "nearest strike to the close is max pain (pct)", rng, pct=True)
    paired(P, "near", f"close within {NEAR_Z} sigma (pct)", rng, pct=True, cuts=False)
    paired(P, "touch", "strike traded through during the day (pct)", rng, pct=True, cuts=False)

    say("\n=== 2. EXPLORATORY: same-day mirror level (controls for the day itself) ===")
    for col in ("pull", "at", "near"):
        d = P.dropna(subset=[f"{col}_e", f"{col}_m"])
        dl = (d[f"{col}_e"] - d[f"{col}_m"]).to_numpy()
        se = dl.std(ddof=1) / np.sqrt(len(dl))
        l, u, sh = boot_mean(dl, d["ticker"].to_numpy(), rng)
        say(f"    {col:5s} toward max pain {d[f'{col}_e'].mean():+.3f} vs toward mirror {d[f'{col}_m'].mean():+.3f}  "
            f"diff {dl.mean():+.3f}  t={dl.mean() / se:+.2f}  by ticker [{l:+.3f}, {u:+.3f}]")

    say("\n=== 3. EXPLORATORY: by starting distance (pinning needs the strike in reach) ===")
    P["abs_d_open"] = P["d_open_e"].abs()
    by_bins(P, "pull", "abs_d_open", [0, 0.5, 1, 2, 99], "pull")
    by_bins(P, "at", "abs_d_open", [0, 0.5, 1, 2, 99], "at (pct)", pct=True)
    by_bins(P, "near", "abs_d_open", [0, 0.5, 1, 2, 99], "near (pct)", pct=True)

    say("\n=== 4. EXPLORATORY: by how heavy the expiring series is (OI contracts x 100 / share ADV) ===")
    q3 = P["oi_share_adv"].quantile([1 / 3, 2 / 3]).to_numpy()
    by_bins(P, "pull", "oi_share_adv", [0, q3[0], q3[1], 1e9], "pull")
    by_bins(P, "at", "oi_share_adv", [0, q3[0], q3[1], 1e9], "at (pct)", pct=True)
    near = P[P["abs_d_open"] <= 1]
    say(f"    strikes within 1 sigma of the open only (n={len(near)}):")
    by_bins(near, "pull", "oi_share_adv", [0, q3[0], q3[1], 1e9], "pull")
    by_bins(near, "at", "oi_share_adv", [0, q3[0], q3[1], 1e9], "at (pct)", pct=True)

    say("\n=== 5. EXPLORATORY: the local max-OI strike as the target instead of max pain ===")
    H = view("heavy")
    paired(H, "pull", "pull toward local max-OI strike", rng, cuts=False)
    paired(H, "at", "close lands on it (pct)", rng, pct=True, cuts=False)

    say("\n=== 6. EXPLORATORY: the trades — is the close pulled toward the strike the trade owns? ===")
    tr = trades.merge(ok[["ticker", "expiry", "sigma", "K_pain", "sp_pain"]].drop_duplicates(["ticker", "expiry"]),
                      on=["ticker", "expiry"], how="inner")
    out_rows = []
    for t in tr.itertuples(index=False):
        g = D[t.ticker]
        j0 = int(np.flatnonzero(g["session"] == pd.Timestamp(t.expiry))[0])
        r = g.iloc[j0]
        half = 0.5 * t.sp_pain / t.strike if np.isfinite(t.sp_pain) else 0.0
        me = metrics(r["open"], r["close"], r["prev_close"], r["high"], r["low"], float(t.strike), t.sigma, half)
        mp, npl = placebo_mean(g, j0, float(t.strike), float(r["open"]), float(r["prev_close"]), t.sigma, half)
        out_rows.append({"ticker": t.ticker, "expiry": t.expiry, "strike": t.strike, "ret": t.ret,
                         "own_vs_pain": np.log(t.strike / t.K_pain) / t.sigma,
                         "own_is_pain": float(t.strike == t.K_pain),
                         "pull_e": me["pull"], "pull_p": mp.get("pull", np.nan),
                         "at_e": me["at"], "at_p": mp.get("at", np.nan),
                         "d_open": me["d_open"], "d_close": me["d_close"]})
    T = pd.DataFrame(out_rows)
    say(f"    {len(T)} trades; owned strike IS the max-pain strike on {T['own_is_pain'].mean():.0%}; "
        f"median |owned - max pain| {T['own_vs_pain'].abs().median():.2f} sigma; "
        f"median |open - owned| on expiry day {T['d_open'].abs().median():.2f} sigma")
    paired(T, "pull", "pull toward the OWNED strike", rng, cuts=False)
    paired(T, "at", "close lands on the owned strike (pct)", rng, pct=True, cuts=False)
    T["abs_d_open"] = T["d_open"].abs()
    by_bins(T, "pull", "abs_d_open", [0, 0.5, 1, 2, 99], "pull toward owned strike")
    for lab, m in (("owned == max pain", T["own_is_pain"] == 1), ("owned != max pain", T["own_is_pain"] == 0)):
        s_ = T[m]
        say(f"    {lab:20s} n={len(s_):4d}  mean ret {s_['ret'].mean():+.1%}  median {s_['ret'].median():+.1%}  "
            f"expired worthless {(s_['ret'] <= -0.99).mean():.0%}")

    say("\n=== 6b. EXPLORATORY: is the pull a few expiry days' market moves? ===")
    say("    paired pull by expiry date (max pain target, pairs | owned strike target, trades)")
    pe = P.assign(dl=P["pull_e"] - P["pull_p"]).groupby("expiry")["dl"].agg(["size", "mean"])
    te = T.assign(dl=T["pull_e"] - T["pull_p"]).groupby("expiry")["dl"].agg(["size", "mean"])
    for ex in pe.index:
        say(f"      {ex}  pairs n={int(pe.loc[ex, 'size']):3d} pull {pe.loc[ex, 'mean']:+.3f}   "
            f"trades n={int(te.loc[ex, 'size']) if ex in te.index else 0:4d} pull {te.loc[ex, 'mean'] if ex in te.index else float('nan'):+.3f}")
    say(f"    expiries with positive pull: pairs {(pe['mean'] > 0).sum()}/{len(pe)}, trades {(te['mean'] > 0).sum()}/{len(te)}")
    say("    by which side of the open the target sits (a market-wide move helps one side only):")
    for lab, frame, dcol in (("max pain, pairs", P, "d_open_e"), ("owned strike, trades", T, "d_open")):
        for side, m in (("target ABOVE open", frame[dcol] < 0), ("target BELOW open", frame[dcol] > 0)):
            e = frame[m]
            dl = (e["pull_e"] - e["pull_p"]).to_numpy()
            l, u, sh = boot_mean(dl, e["expiry"].to_numpy(), rng)
            say(f"      {lab:22s} {side:18s} n={len(e):4d}  diff {dl.mean():+.3f}  "
                f"t={dl.mean() / (dl.std(ddof=1) / np.sqrt(len(dl))):+.2f}  by expiry [{l:+.3f}, {u:+.3f}]")
    say("    expiry-day close/open return in sigma, signed, mean across pairs (is expiry day a down day?):")
    r_e = np.log(ok["close"] / ok["open"]) / ok["sigma"]
    say(f"      mean {r_e.mean():+.3f}  by expiry: " + ", ".join(f"{ex[2:7]} {v:+.2f}" for ex, v in r_e.groupby(ok["expiry"]).mean().items()))

    say("\n=== 7. CONTEXT: who are the pairs ===")
    say(f"    top names by pairs: {ok['ticker'].value_counts().head(6).to_dict()}")
    say(f"    pairs per expiry: {ok['expiry'].value_counts().sort_index().to_dict()}")

    TXT.parent.mkdir(parents=True, exist_ok=True)
    TXT.write_text("\n".join(LINES) + "\n")
    say(f"\nwrote {OUT.relative_to(ROOT)} and {TXT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
