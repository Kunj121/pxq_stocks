"""Dealer gamma as a liquidity map — does the strike profile at the print say how far the
underlying moves, and where it stops?

GAMMA_REGIME.md rejected net gamma as a *gate* on the contract's return against its
placebos. This is the deferred pair of tests from its §4 — the pin and realised-vol tests —
scored on the underlying's path from 15-minute bars, not on option P&L. Features come from
the per-strike snapshots gamma_regime.py cached at the trigger minute, so no new Quant
Data calls.

Pre-registered before any outcome was looked at:

  1. PIN — heavy local gamma damps. The 5-session realised-vol ratio (forward RV from
     15-min bars over the trailing 20-session RV, same estimator) is lower in the top
     tercile of gross gamma within +-2 daily sigma of spot, normalised by sigma x ADV,
     than in the bottom tercile. Sign-free, so the vendor-vs-flow sign cannot move it.
  2. WALL — the heaviest strike ahead caps the move. Among triggers with a wall 0.5-4 daily
     sigma ahead in the trade direction, the 5-session favourable excursion as a fraction
     of the wall distance is lower when the wall is strong (top tercile of its normalised
     gross) than weak (bottom tercile).

Both clustered by ticker, both repeated ex-MU and ex-top-3 names, as gamma_placebo.js did.
Everything else is exploratory and labelled so.

    python research/sweep_events/gamma_liquidity.py

Writes `data/sweep_gamma_liquidity.parquet` (one row per trigger: features + path outcomes)
and `out/sweep_events/gamma_liquidity.txt`.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

TZ = "America/New_York"
TRADES = ROOT / "data" / "dashboard_trades.parquet"
BARS = ROOT / "data" / "bars_15min_raw.parquet"
REGIME = ROOT / "data" / "sweep_gamma_regime.parquet"
CACHE = ROOT / "data" / "gamma_snapshots"
OUT = ROOT / "data" / "sweep_gamma_liquidity.parquet"
TXT = ROOT / "out" / "sweep_events" / "gamma_liquidity.txt"

LOOKBACK = 20          # sessions of trailing RV
LOCAL_Z = 2.0          # "local" = strikes within +-2 daily sigma of spot
BAND_Z = 4.0           # wall search: 0 < z <= 4 daily sigma ahead (or behind)
WALL_MIN_Z = 0.5       # claim 2 needs the wall at least half a sigma away
HORIZONS = (0, 1, 5)   # sessions after the trigger session; 0 = rest of the trigger day
BARS_PER_SESSION = 26  # 09:30 .. 15:45
BOOT = 2000
SEED = 20261002

LINES: list[str] = []


def epoch_min(ts: pd.Timestamp) -> int:
    """Minutes since the epoch from a naive New York timestamp — gamma_regime.py's cache key."""
    utc = pd.Timestamp(ts).tz_localize(TZ).tz_convert("UTC")
    return int((utc - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(minutes=1))


def say(s: str = "") -> None:
    print(s)
    LINES.append(s)


# ----------------------------------------------------------------------------- features
def features(prof: pd.DataFrame, spot: float, sigma_d: float, adv: float,
             direction: str, s_c: int, s_p: int) -> dict:
    """Strike-level liquidity numbers in daily-sigma distance units.

    Exposure is $ of delta per 1% move. x sigma(%) / $ADV turns it into the share of a
    typical day's volume dealers would trade on a one-sigma day — the same scale as
    gamma_regime.py's `*_norm` columns, but per strike.
    """
    if prof.empty or not np.isfinite(spot) or spot <= 0 or not np.isfinite(sigma_d) or not np.isfinite(adv):
        return {}
    k = prof["strike"].to_numpy(float)
    c = prof["call"].to_numpy(float)
    p = -prof["put"].to_numpy(float)       # magnitudes; the feed reports puts negative
    scale = sigma_d * 100 / adv
    w = (c + p) * scale                    # gross, normalised
    nv = (c - p) * scale                   # vendor sign: calls +, puts -
    nf = (s_c * c + s_p * p) * scale       # flow sign
    z = np.log(k / spot) / sigma_d
    sgn = 1.0 if direction == "BULL" else -1.0
    za = sgn * z                           # positive = ahead of the trade

    local = np.abs(z) <= LOCAL_Z
    out = {"n_local": int(local.sum()), "local_gross": float(w[local].sum())}
    if local.any() and w[local].sum() > 0:
        out["local_top_share"] = float(w[local].max() / w[local].sum())
    else:
        out["local_top_share"] = np.nan

    # one-sigma barrier directly ahead
    b1 = (za > 0) & (za <= 1)
    out["ahead1_gross"] = float(w[b1].sum())
    out["ahead1_net_vendor"] = float(nv[b1].sum())
    out["ahead1_net_flow"] = float(nf[b1].sum())

    for tag, mask in (("wall", (za > 0) & (za <= BAND_Z)), ("sup", (za < 0) & (za >= -BAND_Z))):
        if not mask.any() or w[mask].sum() <= 0:
            out.update({f"{tag}_k": np.nan, f"{tag}_z": np.nan, f"{tag}_w": np.nan,
                        f"{tag}_share": np.nan, f"{tag}_nv": np.nan, f"{tag}_nf": np.nan})
            continue
        idx = np.flatnonzero(mask)
        i = idx[np.argmax(w[idx])]
        out[f"{tag}_k"] = float(k[i])
        out[f"{tag}_z"] = float(abs(za[i]))
        out[f"{tag}_w"] = float(w[i])
        out[f"{tag}_share"] = float(w[i] / w[mask].sum())
        out[f"{tag}_nv"] = float(nv[i])
        out[f"{tag}_nf"] = float(nf[i])

    # which strikes in the ahead band are local peaks of gross (beat both neighbours)?
    order = np.argsort(k)
    ks, ws, zas = k[order], w[order], za[order]
    peak = np.zeros(len(ks), bool)
    peak[1:-1] = (ws[1:-1] > ws[:-2]) & (ws[1:-1] > ws[2:])
    band = (zas > 0) & (zas <= BAND_Z)
    out["band_n"] = int(band.sum())
    out["band_peak_share"] = float(peak[band].mean()) if band.any() else np.nan
    out["_grid_k"] = ks[band]
    out["_grid_peak"] = peak[band]
    return out


# ----------------------------------------------------------------------------- outcomes
def session_index(bars: pd.DataFrame) -> dict[str, tuple[np.ndarray, pd.DataFrame]]:
    """Per symbol: sorted session dates and the bars (naive New York) sorted by time."""
    b = bars.copy()
    b["ts"] = b["ts"].dt.tz_convert(TZ).dt.tz_localize(None)
    b["date"] = b["ts"].dt.normalize()
    b = b.sort_values(["symbol", "ts"])
    out = {}
    for sym, g in b.groupby("symbol", sort=False):
        g = g.reset_index(drop=True)
        out[sym] = (np.sort(g["date"].unique()), g)
    return out


def rv_daily(close: np.ndarray, prev: float | None = None) -> float:
    """Daily-equivalent realised vol from a run of 15-min closes, overnight gaps included."""
    c = close if prev is None else np.concatenate([[prev], close])
    if len(c) < 3:
        return np.nan
    r = np.diff(np.log(c))
    return float(np.sqrt(np.sum(r * r) * BARS_PER_SESSION / len(r)))


def path(sym_sessions: np.ndarray, g: pd.DataFrame, entry_ts: pd.Timestamp, entry: float,
         direction: str, sigma_d: float, feat: dict) -> dict:
    sgn = 1.0 if direction == "BULL" else -1.0
    day = entry_ts.normalize()
    j0 = int(np.searchsorted(sym_sessions, np.datetime64(day)))
    out = {}
    if j0 >= len(sym_sessions) or sym_sessions[j0] != np.datetime64(day):
        out["path_error"] = "no bars on trigger session"
        return out
    # trailing RV from the LOOKBACK sessions before the trigger session
    prior = g[(g["date"] >= sym_sessions[max(0, j0 - LOOKBACK)]) & (g["date"] < day)]
    out["rv_prior"] = rv_daily(prior["close"].to_numpy()) if len(prior) else np.nan
    after = g[g["ts"] > entry_ts]
    hi, lo, cl, dt = (after[c].to_numpy() for c in ("high", "low", "close", "date"))
    for h in HORIZONS:
        if j0 + h >= len(sym_sessions):
            continue
        end = sym_sessions[j0 + h]
        m = dt <= end
        if m.sum() < 2:
            continue
        up, dn = np.log(hi[m] / entry), np.log(entry / lo[m])
        fav, adv_ = (up, dn) if sgn > 0 else (dn, up)
        out[f"mfe{h}"] = float(fav.max() / sigma_d)
        out[f"mae{h}"] = float(adv_.max() / sigma_d)
        out[f"term{h}"] = float(sgn * np.log(cl[m][-1] / entry) / sigma_d)
        out[f"rv{h}"] = rv_daily(cl[m], prev=entry)
        out[f"nbars{h}"] = int(m.sum())
        kw = feat.get("wall_k", np.nan)
        if np.isfinite(kw):
            beyond = (hi[m] >= kw) if sgn > 0 else (lo[m] <= kw)
            out[f"wall_touch{h}"] = bool(beyond.any())
            cb = (cl[m] >= kw) if sgn > 0 else (cl[m] <= kw)
            out[f"wall_close{h}"] = bool(cb.any())
        ks = feat.get("_grid_k")
        if ks is not None and len(ks) and h == 5:
            # the strike the 5-session extreme lands nearest to, if inside the band
            ext = entry * np.exp(sgn * fav.max())
            z_ext = out["mfe5"]
            if z_ext <= BAND_Z:
                i = int(np.argmin(np.abs(ks - ext)))
                out["ext_at_peak"] = bool(feat["_grid_peak"][i])
                out["ext_at_wall"] = bool(ks[i] == kw)
    return out


def vol_regime(bars: pd.DataFrame) -> pd.DataFrame:
    """Trailing 20- and 120-session close-to-close sigma per (symbol, session), prior close."""
    b = bars.copy()
    b["session"] = b["ts"].dt.tz_convert(TZ).dt.normalize().dt.tz_localize(None)
    d = b.groupby(["symbol", "session"])["close"].last().reset_index().sort_values(["symbol", "session"])
    d["lr"] = d.groupby("symbol")["close"].transform(lambda x: np.log(x).diff())
    g = d.groupby("symbol")["lr"]
    d["s20"] = g.transform(lambda x: x.rolling(20).std())
    d["s120"] = g.transform(lambda x: x.rolling(120, min_periods=60).std())
    d[["s20", "s120"]] = d.groupby("symbol")[["s20", "s120"]].shift(1)
    d["vol_regime"] = np.log(d["s20"] / d["s120"])
    return d[["symbol", "session", "vol_regime"]].rename(columns={"symbol": "ticker"})


# ----------------------------------------------------------------------------- stats
def ols_cluster(df: pd.DataFrame, y: str, xs: list[str], by: str) -> tuple[np.ndarray, np.ndarray, int, int]:
    """OLS with a cluster-robust sandwich by `by`. Returns beta, se, n, clusters."""
    d = df[[y] + xs + [by]].replace([np.inf, -np.inf], np.nan).dropna()
    X = np.column_stack([np.ones(len(d))] + [d[x].to_numpy(float) for x in xs])
    Y = d[y].to_numpy(float)
    beta = np.linalg.lstsq(X, Y, rcond=None)[0]
    e = Y - X @ beta
    bread = np.linalg.inv(X.T @ X)
    meat = np.zeros((X.shape[1], X.shape[1]))
    for idx in d.groupby(by).indices.values():
        u = X[idx].T @ e[idx]
        meat += np.outer(u, u)
    G, (n, k) = d[by].nunique(), X.shape
    V = bread @ meat @ bread * (G / (G - 1)) * ((n - 1) / (n - k))
    return beta, np.sqrt(np.diag(V)), n, G


def double_sort(df: pd.DataFrame, ctrl: str, key: str, y: str, label: str, pct: bool = False) -> None:
    """lo - hi on `key` within each tercile of `ctrl`, then the plain average of the three."""
    d = df.dropna(subset=[ctrl, key, y]).copy()
    d["c3"] = tercile(d, ctrl)
    scale = 100 if pct else 1
    diffs = []
    say(f"    double sort: {y} lo - hi on {key} within terciles of {ctrl}  ({label})")
    for c in ("lo", "mid", "hi"):
        e = d[d["c3"] == c].copy()
        e["t3"] = tercile(e, key)
        A, B = e[e["t3"] == "lo"], e[e["t3"] == "hi"]
        diff, se, t = welch(A[y].to_numpy() * scale, B[y].to_numpy() * scale)
        diffs.append(diff)
        say(f"      {ctrl} {c:3s}  n={len(e):4d}  lo - hi {fmt(diff)}  t={t:+.2f}")
    say(f"      average over the three {fmt(float(np.mean(diffs)))}")


def tercile(df: pd.DataFrame, key: str) -> pd.Series:
    v = df[key]
    q1, q2 = v.quantile([1 / 3, 2 / 3])
    return pd.Series(np.where(v <= q1, "lo", np.where(v <= q2, "mid", "hi")), index=df.index)


def welch(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    d = a.mean() - b.mean()
    se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return float(d), float(se), float(d / se) if se > 0 else np.nan


def cluster_ci(a: pd.DataFrame, b: pd.DataFrame, y: str, by: str,
               rng: np.random.Generator) -> tuple[float, float, float]:
    """Clustered bootstrap of mean(a) - mean(b): resample clusters within each side."""
    ga = [v[y].to_numpy() for _, v in a.groupby(by)]
    gb = [v[y].to_numpy() for _, v in b.groupby(by)]
    draws = np.empty(BOOT)
    for i in range(BOOT):
        xa = np.concatenate([ga[j] for j in rng.integers(0, len(ga), len(ga))])
        xb = np.concatenate([gb[j] for j in rng.integers(0, len(gb), len(gb))])
        draws[i] = xa.mean() - xb.mean()
    return (float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5)),
            float((draws < 0).mean()))


def fmt(x: float, d: int = 2) -> str:
    return "   nan" if not np.isfinite(x) else f"{x:+.{d}f}"


def split_report(df: pd.DataFrame, key: str, y: str, label: str, rng: np.random.Generator,
                 lo_first: bool = True, pct: bool = False, extra_cuts: bool = True) -> None:
    """Tercile table on `key`, then lo - hi with Welch t and ticker-clustered CI."""
    d = df.dropna(subset=[key, y]).copy()
    d["t3"] = tercile(d, key)
    say(f"\n--- {label}: {y} by terciles of {key}  (n={len(d)}, names={d['ticker'].nunique()})")
    cut = d[key].quantile([1 / 3, 2 / 3]).to_numpy()
    say(f"    cuts {cut[0]:.4g} / {cut[1]:.4g}")
    scale = 100 if pct else 1
    for t in ("lo", "mid", "hi"):
        s = d[d["t3"] == t]
        mu_share = (s["ticker"] == "MU").mean()
        say(f"    {t:3s}  n={len(s):4d} names={s['ticker'].nunique():3d} MU={mu_share:4.0%}  "
            f"mean {fmt(s[y].mean() * scale)}  median {fmt(s[y].median() * scale)}")
    A, B = (d[d["t3"] == "lo"], d[d["t3"] == "hi"]) if lo_first else (d[d["t3"] == "hi"], d[d["t3"] == "lo"])
    name = "lo - hi" if lo_first else "hi - lo"
    diff, se, t = welch(A[y].to_numpy() * scale, B[y].to_numpy() * scale)
    say(f"    {name:12s} {fmt(diff)}  SE {se:.2f}  t={t:+.2f}")
    l, u, sh = cluster_ci(A, B, y, "ticker", rng)
    say(f"    {name:12s} clustered by ticker  95% CI [{fmt(l * scale)}, {fmt(u * scale)}]  share<0 {sh:.0%}")
    if extra_cuts:
        for tag, keep in (("ex-MU", d["ticker"] != "MU"),
                          ("ex-top3", ~d["ticker"].isin(["NVDA", "TSLA", "MU"])),
                          ("first/ticker-session", ~d.duplicated(["ticker", "session"])),
                          ("ex-Friday", d["session"].dt.dayofweek != 4)):
            e = d[keep].copy()
            e["t3"] = tercile(e, key)
            A, B = (e[e["t3"] == "lo"], e[e["t3"] == "hi"]) if lo_first else (e[e["t3"] == "hi"], e[e["t3"] == "lo"])
            if len(A) < 20 or len(B) < 20:
                continue
            diff, se, t = welch(A[y].to_numpy() * scale, B[y].to_numpy() * scale)
            l, u, sh = cluster_ci(A, B, y, "ticker", rng)
            say(f"    {name} {tag:22s} n={len(e):4d}  {fmt(diff)}  t={t:+.2f}  "
                f"by ticker [{fmt(l * scale)}, {fmt(u * scale)}]  share<0 {sh:.0%}")


# ----------------------------------------------------------------------------- main
def main() -> None:
    trades = pd.read_parquet(TRADES)
    trades = trades[trades["simulable"]].copy()
    trades["session"] = pd.to_datetime(trades["session"])
    trades["entry_ts"] = pd.to_datetime(trades["entry_ts"])
    trades["key"] = [f"{t}|{epoch_min(ts)}" for t, ts in zip(trades["ticker"], trades["entry_ts"])]
    reg = pd.read_parquet(REGIME).drop_duplicates("key")
    reg_cols = ["key", "s_c", "s_p", "flow_signed", "sign_differs", "spot", "sigma_prior", "adv_prior",
                "flip_dist_vendor", "flip_dist_flow", "gross_norm", "local_net_vendor_norm",
                "local_net_flow_norm", "net_flow_norm", "net_vendor_norm"]
    tr = trades.merge(reg[reg_cols], on="key", how="left", suffixes=("", "_reg"))
    bars = pd.read_parquet(BARS)
    idx = session_index(bars)
    tr = tr.merge(vol_regime(bars), on=["ticker", "session"], how="left")
    say(f"{len(tr)} simulable triggers; {tr['spot'].notna().sum()} with a cached profile; "
        f"{tr['sigma_prior'].notna().sum()} with sigma/ADV")

    rows = []
    for t in tr.itertuples(index=False):
        row = {"ticker": t.ticker, "session": t.session, "entry_ts": t.entry_ts, "key": t.key,
               "direction": t.direction, "entry_spot": t.entry_spot, "sigma_d": t.sigma_prior,
               "adv": t.adv_prior, "spot_snap": t.spot, "s_c": t.s_c, "s_p": t.s_p,
               "sign_differs": t.sign_differs, "flip_dist_vendor": t.flip_dist_vendor,
               "flip_dist_flow": t.flip_dist_flow, "gross_norm": t.gross_norm,
               "local_net_vendor_norm": t.local_net_vendor_norm,
               "local_net_flow_norm": t.local_net_flow_norm, "ret": t.ret,
               "isGoldenSweep": t.isGoldenSweep, "side": t.side, "vol_regime": t.vol_regime,
               "hour": t.entry_ts.hour + t.entry_ts.minute / 60, "entry_iv": t.entry_iv}
        f = {}
        pth = CACHE / f"{t.ticker}_{epoch_min(t.entry_ts)}.parquet"
        if pth.exists() and np.isfinite(t.sigma_prior) and np.isfinite(t.adv_prior):
            prof = pd.read_parquet(pth)
            # distances are measured from the real entry spot, the snapshot's spot only
            # checks alignment
            f = features(prof[["strike", "call", "put"]], float(t.entry_spot), float(t.sigma_prior),
                         float(t.adv_prior), t.direction, int(t.s_c), int(t.s_p))
        row.update({k: v for k, v in f.items() if not k.startswith("_")})
        if t.ticker in idx and np.isfinite(t.sigma_prior):
            sess, g = idx[t.ticker]
            row.update(path(sess, g, t.entry_ts, float(t.entry_spot), t.direction,
                            float(t.sigma_prior), f))
        rows.append(row)
    df = pd.DataFrame(rows)
    for h in HORIZONS:
        df[f"lrv{h}"] = np.log(df[f"rv{h}"] / df["rv_prior"])
        df[f"still{h}"] = (df[f"term{h}"].abs() < 0.5 * np.sqrt(h + 0.5)).astype(float)
        df.loc[df[f"term{h}"].isna(), f"still{h}"] = np.nan
    df["local_gross_vf"] = df["local_gross"] / (df["sigma_d"] * 100)   # sum gross / $ADV, no sigma
    with np.errstate(divide="ignore"):
        df["log_lg"] = np.log(df["local_gross"]).replace(-np.inf, np.nan)
        df["log_lg_vf"] = np.log(df["local_gross_vf"]).replace(-np.inf, np.nan)
    df["log_sigma"] = np.log(df["sigma_d"])
    df["log_adv"] = np.log(df["adv"])
    df["log_iv"] = np.log(df["entry_iv"])
    df["iv_ratio"] = np.log(df["entry_iv"] / (df["sigma_d"] * np.sqrt(252)))   # IV vs trailing RV
    df["wall_er5"] = df["mfe5"] / df["wall_z"]
    df["wall_er1"] = df["mfe1"] / df["wall_z"]
    df["ahead1_pos_vendor"] = df["ahead1_net_vendor"] > 0
    df["ahead1_pos_flow"] = df["ahead1_net_flow"] > 0
    df.to_parquet(OUT, index=False)
    rng = np.random.default_rng(SEED)

    ok = df.dropna(subset=["local_gross", "rv_prior", "rv5"])
    say(f"features + 5-session path for {len(ok)} triggers across {ok['ticker'].nunique()} names; "
        f"snapshot spot vs entry spot: median |diff| "
        f"{(ok['spot_snap'] / ok['entry_spot'] - 1).abs().median():.2%}")
    say(f"strikes within +-{LOCAL_Z:.0f} sigma: median {ok['n_local'].median():.0f} "
        f"(10-90%: {ok['n_local'].quantile(.1):.0f}-{ok['n_local'].quantile(.9):.0f}); "
        f"wall found ahead for {ok['wall_z'].notna().mean():.0%}, median distance "
        f"{ok['wall_z'].median():.2f} sigma, median share of band gross {ok['wall_share'].median():.0%}")
    say(f"baseline 5-session log RV ratio: mean {ok['lrv5'].mean():+.3f}  median {ok['lrv5'].median():+.3f} "
        f"(negative = vol fell after the print, as the jump test found)")
    say(f"baseline mfe5 {ok['mfe5'].median():.2f} sigma, mae5 {ok['mae5'].median():.2f}, "
        f"|term5| < 0.5 sigma_5: {ok['still5'].mean():.0%}")

    say("\n=== 1. PRE-REGISTERED: PIN — heavy local gross gamma damps realised vol ===")
    say("    claim: heavy local gamma has the LOWER forward/trailing RV ratio, so lo - hi > 0")
    split_report(df, "local_gross", "lrv5", "claim 1", rng)
    say("    same split, 1-session horizon (hedging is intraday; the snapshot ages fast)")
    split_report(df, "local_gross", "lrv1", "claim 1 / h=1", rng, extra_cuts=False)
    say("    same split, rest of trigger day")
    split_report(df, "local_gross", "lrv0", "claim 1 / h=0", rng, extra_cuts=False)

    say("\n=== 1b. CONFOUND CHECK: trailing sigma sits inside the normaliser ===")
    say("    local_gross = sum(gross) x sigma_d / ADV, and lrv5 = log(forward RV / trailing RV).")
    say("    Plain vol mean reversion would make high-sigma names score 'heavy' AND see vol fall.")
    say(f"    corr(log local_gross, log sigma_d) = {df[['log_lg', 'log_sigma']].corr().iloc[0, 1]:+.2f}; "
        f"corr(log sum gross / ADV, log sigma_d) = {df[['log_lg_vf', 'log_sigma']].corr().iloc[0, 1]:+.2f}")
    split_report(df, "sigma_d", "lrv5", "sigma alone", rng, extra_cuts=False)
    split_report(df, "vol_regime", "lrv5", "vol regime (sigma20 / sigma120) alone", rng, extra_cuts=False)
    split_report(df, "local_gross_vf", "lrv5", "VOL-FREE: sum gross / ADV", rng)
    split_report(df, "local_gross_vf", "lrv1", "VOL-FREE, h=1", rng, extra_cuts=False)
    double_sort(df, "sigma_d", "local_gross", "lrv5", "sigma-matched")
    double_sort(df, "vol_regime", "local_gross", "lrv5", "regime-matched")
    double_sort(df, "sigma_d", "local_gross_vf", "lrv5", "sigma-matched, vol-free key")
    say("    OLS of lrv5, ticker-clustered t in brackets:")
    for xs in (["log_lg"], ["log_lg", "log_sigma"], ["log_lg", "log_sigma", "vol_regime"],
               ["log_lg", "log_sigma", "vol_regime", "log_adv", "hour"],
               ["log_lg_vf", "vol_regime", "log_adv", "hour"]):
        b, se, n, G = ols_cluster(df, "lrv5", xs, "ticker")
        terms = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.1f}]" for i, x in enumerate(xs))
        say(f"      n={n} clusters={G}: {terms}")
    say("    same regressions on lrv1:")
    for xs in (["log_lg", "log_sigma", "vol_regime", "log_adv", "hour"],
               ["log_lg_vf", "vol_regime", "log_adv", "hour"]):
        b, se, n, G = ols_cluster(df, "lrv1", xs, "ticker")
        terms = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.1f}]" for i, x in enumerate(xs))
        say(f"      n={n} clusters={G}: {terms}")

    say("    -- IV channel: dollar gamma ~ OI / IV, so heavy gamma can just mean low IV, and")
    say("       IV below trailing RV is the option market's own forecast that vol will fall.")
    say(f"    corr(log local_gross, iv_ratio) = {df[['log_lg', 'iv_ratio']].corr().iloc[0, 1]:+.2f}; "
        f"corr(log local_gross, log IV) = {df[['log_lg', 'log_iv']].corr().iloc[0, 1]:+.2f}")
    split_report(df, "iv_ratio", "lrv5", "IV / trailing RV alone", rng, extra_cuts=False)
    double_sort(df, "iv_ratio", "local_gross", "lrv5", "IV-ratio-matched")
    say("    OLS of lrv5 with the IV controls, ticker-clustered t in brackets:")
    for xs in (["log_lg", "iv_ratio"], ["log_lg", "log_sigma", "iv_ratio"],
               ["log_lg", "log_sigma", "log_iv", "vol_regime"],
               ["log_lg", "log_sigma", "iv_ratio", "vol_regime", "log_adv", "hour"]):
        b, se, n, G = ols_cluster(df, "lrv5", xs, "ticker")
        terms = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.1f}]" for i, x in enumerate(xs))
        say(f"      n={n} clusters={G}: {terms}")
    say("    same on lrv1:")
    for xs in (["log_lg", "log_sigma", "iv_ratio"],
               ["log_lg", "log_sigma", "iv_ratio", "vol_regime", "log_adv", "hour"]):
        b, se, n, G = ols_cluster(df, "lrv1", xs, "ticker")
        terms = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.1f}]" for i, x in enumerate(xs))
        say(f"      n={n} clusters={G}: {terms}")

    say("    -- what the IV ratio means for a long-premium entry: log(5-session RV / entry IV daily)")
    df["rv_vs_iv5"] = np.log(df["rv5"] / (df["entry_iv"] / np.sqrt(252)))
    df["rv_vs_iv1"] = np.log(df["rv1"] / (df["entry_iv"] / np.sqrt(252)))
    d = df.dropna(subset=["iv_ratio", "rv_vs_iv5"]).copy()
    d["t3"] = tercile(d, "iv_ratio")
    say(f"    iv_ratio overall: median {d['iv_ratio'].median():+.3f} (IV above trailing RV when positive); "
        f"RV5 beat entry IV on {(d['rv_vs_iv5'] > 0).mean():.0%} of triggers, mean log {d['rv_vs_iv5'].mean():+.3f}")
    for t in ("lo", "mid", "hi"):
        s_ = d[d["t3"] == t]
        say(f"      iv_ratio {t:3s} n={len(s_):4d}  RV5/IV {s_['rv_vs_iv5'].mean():+.3f}  beat {(s_['rv_vs_iv5'] > 0).mean():.0%}  "
            f"RV1/IV {s_['rv_vs_iv1'].mean():+.3f}  contract ret {s_['ret'].mean():+.1%}")
    say("    -- buy-side subset (side in ASK/ABOVE_ASK), the standing entry rule:")
    buy = df[df["side"].isin(["ASK", "ABOVE_ASK"])]
    for xs in (["log_lg", "log_sigma"], ["log_lg", "log_sigma", "iv_ratio"]):
        b, se, n, G = ols_cluster(buy, "lrv5", xs, "ticker")
        terms = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.1f}]" for i, x in enumerate(xs))
        say(f"      lrv5 n={n} clusters={G}: {terms}")
    gold = buy[buy["isGoldenSweep"]]
    b, se, n, G = ols_cluster(gold, "lrv5", ["log_lg", "log_sigma", "iv_ratio"], "ticker")
    say(f"      badged buy-side only, n={n} clusters={G}: log_lg {b[1]:+.3f} [{b[1] / se[1]:+.1f}]  iv_ratio {b[3]:+.3f} [{b[3] / se[3]:+.1f}]")

    say("\n=== 2. PRE-REGISTERED: WALL — the heaviest strike ahead caps the excursion ===")
    say("    claim: strong wall -> lower mfe5 / wall distance; lo - hi > 0")
    w = df[(df["wall_z"] >= WALL_MIN_Z)]
    split_report(w, "wall_w", "wall_er5", "claim 2", rng)
    say("    the same with the wall's share of band gross as the strength measure")
    split_report(w, "wall_share", "wall_er5", "claim 2 / share", rng, extra_cuts=False)
    say("    1-session horizon")
    split_report(w, "wall_w", "wall_er1", "claim 2 / h=1", rng, extra_cuts=False)
    say("    and raw mfe5 in sigma, same split (distance NOT controlled)")
    split_report(w, "wall_w", "mfe5", "claim 2 / raw mfe", rng, extra_cuts=False)

    say("\n=== 3. EXPLORATORY: touch and close-through rates at the wall ===")
    for h in (1, 5):
        d = w.dropna(subset=[f"wall_touch{h}"]).copy()
        d["t3"] = tercile(d, "wall_w")
        say(f"  h={h}: touch / close-beyond by wall strength tercile (distance band {WALL_MIN_Z}-{BAND_Z} sigma)")
        for t in ("lo", "mid", "hi"):
            s = d[d["t3"] == t]
            say(f"    {t:3s} n={len(s):4d}  median z_wall {s['wall_z'].median():.2f}  "
                f"touch {s[f'wall_touch{h}'].mean():.0%}  close-beyond {s[f'wall_close{h}'].mean():.0%}")
        near = d[d["wall_z"] <= 1.5]
        near = near.assign(t3=tercile(near, "wall_w"))
        say(f"    walls within 1.5 sigma only (n={len(near)}):")
        for t in ("lo", "mid", "hi"):
            s = near[near["t3"] == t]
            say(f"    {t:3s} n={len(s):4d}  median z_wall {s['wall_z'].median():.2f}  "
                f"touch {s[f'wall_touch{h}'].mean():.0%}  close-beyond {s[f'wall_close{h}'].mean():.0%}")

    say("\n=== 4. EXPLORATORY: wall sign — does the move get through a short-gamma wall more often? ===")
    d = w.dropna(subset=["wall_touch5"])
    for tag, col in (("vendor", "wall_nv"), ("flow", "wall_nf")):
        pos, neg = d[d[col] > 0], d[d[col] < 0]
        say(f"  {tag:6s} sign at the wall: dealers LONG n={len(pos):4d} touch5 {pos['wall_touch5'].mean():.0%} "
            f"close-beyond5 {pos['wall_close5'].mean():.0%} er5 {pos['wall_er5'].mean():+.2f} | "
            f"dealers SHORT n={len(neg):4d} touch5 {neg['wall_touch5'].mean():.0%} "
            f"close-beyond5 {neg['wall_close5'].mean():.0%} er5 {neg['wall_er5'].mean():+.2f}")
    say("  one-sigma barrier directly ahead, net sign:")
    for tag in ("vendor", "flow"):
        col = f"ahead1_pos_{tag}"
        for lab, m in (("dealers long (damp)", df[col] & df["ahead1_gross"].notna()),
                       ("dealers short (amplify)", ~df[col] & df["ahead1_gross"].notna())):
            s = df[m].dropna(subset=["mfe5", "lrv5"])
            say(f"    {tag:6s} {lab:24s} n={len(s):4d}  mfe5 {s['mfe5'].mean():.2f}  "
                f"term5 {s['term5'].mean():+.2f}  lrv5 {s['lrv5'].mean():+.3f}  lrv1 {s['lrv1'].mean():+.3f}")

    say("\n=== 5. EXPLORATORY: spot vs flip — below the flip dealers are short, moves should run ===")
    for tag in ("vendor", "flow"):
        col = f"flip_dist_{tag}"
        d = df.dropna(subset=[col, "lrv5", "mfe5"])
        # BULL above the flip is in long-gamma territory; BEAR below it likewise
        above = d[col] < 0            # flip below spot -> spot above flip
        for lab, m in (("spot above flip (long gamma)", above), ("spot below flip (short gamma)", ~above)):
            s = d[m]
            say(f"  {tag:6s} {lab:30s} n={len(s):4d}  lrv5 {s['lrv5'].mean():+.3f}  lrv1 {s['lrv1'].mean():+.3f}  "
                f"mfe5 {s['mfe5'].mean():.2f}  |term5| {s['term5'].abs().mean():.2f}  still5 {s['still5'].mean():.0%}")
        say(f"    (no flip within +-10% for {df[col].isna().sum()} triggers)")
        for dr in ("BULL", "BEAR"):
            for lab, m in (("above", above), ("below", ~above)):
                s_ = d[m & (d["direction"] == dr)]
                say(f"      {dr} spot {lab} flip  n={len(s_):4d}  lrv5 {s_['lrv5'].mean():+.3f}  "
                    f"|term5| {s_['term5'].abs().mean():.2f}  still5 {s_['still5'].mean():.0%}")

    say("\n=== 6. EXPLORATORY: 'why it won't move' — the pin rate ===")
    say("    still5 = |5-session terminal move| < 0.5 sigma_5. Chance under a driftless normal: 38%.")
    split_report(df, "local_gross", "still5", "pin rate by local gross", rng, lo_first=False, pct=True,
                 extra_cuts=False)
    split_report(df, "local_gross_vf", "still5", "pin rate by VOL-FREE local gross", rng,
                 lo_first=False, pct=True, extra_cuts=False)
    split_report(df, "sigma_d", "still5", "pin rate by sigma alone", rng, lo_first=False, pct=True,
                 extra_cuts=False)
    double_sort(df, "sigma_d", "local_gross_vf", "still5", "sigma-matched, vol-free key (lo - hi, so negative = heavy pins more)", pct=True)
    for xs in (["log_lg_vf", "log_sigma", "vol_regime", "log_adv", "hour"],):
        b, se, n, G = ols_cluster(df, "still5", xs, "ticker")
        terms = "  ".join(f"{x} {b[i + 1]:+.3f} [{b[i + 1] / se[i + 1]:+.1f}]" for i, x in enumerate(xs))
        say(f"    OLS still5 n={n} clusters={G}: {terms}")
    split_report(df, "local_top_share", "still5", "pin rate by local concentration", rng,
                 lo_first=False, pct=True, extra_cuts=False)
    split_report(df, "local_gross", "still1", "pin rate (1 session) by local gross", rng,
                 lo_first=False, pct=True, extra_cuts=False)

    say("\n=== 7. EXPLORATORY: where does the 5-session extreme land? ===")
    d = df.dropna(subset=["ext_at_peak", "band_peak_share"])
    say(f"    extremes inside the {BAND_Z}-sigma band: {len(d)} of {df['mfe5'].notna().sum()} "
        f"({(df['mfe5'] > BAND_Z).mean():.0%} ran beyond the band)")
    say(f"    extreme's nearest strike is a local gross peak: {d['ext_at_peak'].mean():.1%}  "
        f"vs peak share of band strikes {d['band_peak_share'].mean():.1%} "
        f"(lift {d['ext_at_peak'].mean() / d['band_peak_share'].mean():.2f}x)")
    say(f"    extreme's nearest strike is THE wall: {d['ext_at_wall'].mean():.1%}  "
        f"vs 1/band_n {(1 / d['band_n']).mean():.1%} "
        f"(lift {d['ext_at_wall'].mean() / (1 / d['band_n']).mean():.2f}x)")
    for lab, m in (("ex-MU", d["ticker"] != "MU"), ("ex-top3", ~d["ticker"].isin(["NVDA", "TSLA", "MU"]))):
        e = d[m]
        say(f"    {lab:8s} n={len(e)}  at peak {e['ext_at_peak'].mean():.1%} vs {e['band_peak_share'].mean():.1%}; "
            f"at wall {e['ext_at_wall'].mean():.1%} vs {(1 / e['band_n']).mean():.1%}")

    say("\n=== 8. CONTEXT: direction baseline on the path outcomes ===")
    for dr in ("BULL", "BEAR"):
        s = df[(df["direction"] == dr)].dropna(subset=["mfe5"])
        say(f"  {dr}  n={len(s):4d}  mfe5 {s['mfe5'].mean():.2f}  mae5 {s['mae5'].mean():.2f}  "
            f"term5 {s['term5'].mean():+.2f}  lrv5 {s['lrv5'].mean():+.3f}")

    TXT.parent.mkdir(parents=True, exist_ok=True)
    TXT.write_text("\n".join(LINES) + "\n")
    say(f"\nwrote {OUT.relative_to(ROOT)} and {TXT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
