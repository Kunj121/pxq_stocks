"""The distribution of NVDA's next five sessions, by quantile regression.

Target: the log return from the close of session t to the close of session t+5.  Seven
quantiles (5, 10, 25, 50, 75, 90, 95) are fitted by linear quantile regression on features known
at the close of t, walk-forward from 2019 with a refit every REFIT sessions on every row whose
target had settled by then.  Fitted quantiles are rearranged (sorted) so they never cross.

Features, four families:
    vol state     log realised var 5 / 22 (close-to-close), log Parkinson var 5, log of the name's
                  HMM one-step variance and its filtered P(stress)  (hmm_spy.py NVDA, walk-forward)
    market        log VIX^2, SPY's filtered P(stress), SPY's 5-session return
    location      1-month return (reversal), 12-1 momentum, distance to the 20 / 50-day MA
    events        an earnings 8-K (SEC Item 2.02) landing inside the window, from EDGAR

Benchmarks, scored on the same out-of-sample rows:
    historical    the empirical quantiles of the target over the last 504 settled rows
    hmm gaussian  z_q * sqrt(5 * HMM one-step variance), zero mean
    rv22 gaussian z_q * rv22 * sqrt(5), zero mean
    qr vol-only   the same regression on the vol-state and market features alone

Scores: pinball loss per quantile and summed (with a Newey-West t on the differential against each
benchmark, lag 5 for the overlapping target), coverage per quantile, and the 90% interval's coverage
and median width.  Then the fan for the next five sessions from the last close.

    python research/quantile_dist/nvda_qr.py

Outputs: data/quantile_dist/nvda_qr.parquet (OOS quantiles per session), out/quantile_dist/nvda_qr.txt,
out/quantile_dist/nvda_qr.png.
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
from scipy.stats import norm
from statsmodels.regression.quantile_regression import QuantReg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "research" / "regime_detection")]
from backtest.writers import write_frame                       # noqa: E402
from hmm_earnings import CIK, earnings_8k_dates, user_agent    # noqa: E402

SYMBOL = "NVDA"
CACHE = ROOT / "data" / "alpaca_cache" / "stocks" / "1Day" / "sip_all"
HMM = ROOT / "data" / "regime_detection"
VIX_CSV = ROOT / "research" / "regime_detection" / "raw" / "vix_history.csv"
STORE = ROOT / "data" / "quantile_dist" / f"{SYMBOL.lower()}_qr.parquet"
OUT = ROOT / "out" / "quantile_dist"
H = 5
QS = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
OOS_START = "2019-01-02"
REFIT = 21
HIST_WINDOW = 504
NW_LAG = 5
VOL = ["lrv5", "lrv22", "lpk5", "lvar_hmm", "p_stress", "lvix2", "p_stress_spy", "spy_r5"]
LOC = ["ret21", "mom12_1", "dist_ma20", "dist_ma50"]
EVT = ["earn_win"]
FEATURES = VOL + LOC + EVT
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


# ------------------------------------------------------------------------ data
def daily(sym: str) -> pd.DataFrame:
    raw = pd.read_csv(CACHE / f"{sym}.csv.gz", parse_dates=["timestamp"])
    ts = raw["timestamp"].dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
    d = raw.set_index(ts)[["open", "high", "low", "close"]].astype(float).sort_index()
    d = d[~d.index.duplicated(keep="last")]
    d.index.name = "date"
    return d


def build_panel() -> pd.DataFrame:
    d = daily(SYMBOL)
    spy = daily("SPY")
    c = d.close
    lr = np.log(c).diff()
    f = pd.DataFrame(index=d.index)
    f["close"] = c
    f["y"] = np.log(c.shift(-H) / c)
    f["lrv5"] = np.log((lr ** 2).rolling(5).mean())
    f["lrv22"] = np.log((lr ** 2).rolling(22).mean())
    pk = np.log(d.high / d.low) ** 2 / (4 * np.log(2))
    f["lpk5"] = np.log(pk.rolling(5).mean())
    f["rv22"] = np.sqrt((lr ** 2).rolling(22).mean())           # daily, for the gaussian benchmark
    hmm = pd.read_parquet(HMM / f"hmm_{SYMBOL.lower()}.parquet")
    f["lvar_hmm"] = np.log(hmm["var_hmm"]).reindex(f.index)
    f["var_hmm"] = hmm["var_hmm"].reindex(f.index)
    f["p_stress"] = hmm["p_hi_filt"].reindex(f.index)
    hs = pd.read_parquet(HMM / "hmm_spy.parquet")
    f["p_stress_spy"] = hs["p_hi_filt"].reindex(f.index)
    f["spy_r5"] = np.log(spy.close / spy.close.shift(5)).reindex(f.index)
    vix = pd.read_csv(VIX_CSV)
    vix["date"] = pd.to_datetime(vix["DATE"])
    f["lvix2"] = np.log((vix.set_index("date")["CLOSE"] / 100) ** 2).reindex(f.index).ffill()
    f["ret21"] = np.log(c / c.shift(21))
    f["mom12_1"] = np.log(c.shift(21) / c.shift(252))
    f["dist_ma20"] = np.log(c / c.rolling(20).mean())
    f["dist_ma50"] = np.log(c / c.rolling(50).mean())
    # earnings: an 8-K filed on session s moves session s+1 (pm release), so a filing on t..t+4 lands in the window
    with httpx.Client(headers={"User-Agent": user_agent(), "Accept-Encoding": "gzip, deflate"}, timeout=30) as cl:
        ed = earnings_8k_dates(CIK[SYMBOL], cl)
    pos = np.searchsorted(f.index.values, ed.values)
    win = np.zeros(len(f), dtype=bool)
    for p in pos:
        win[max(0, p - (H - 1)): p + 1] = True
    f["earn_win"] = win.astype(float)
    f["target_date"] = pd.Series(f.index, index=f.index).shift(-H)
    return f


# -------------------------------------------------------------------- fitting
def fit_quantiles(X: np.ndarray, y: np.ndarray) -> dict[float, np.ndarray]:
    Xc = np.column_stack([np.ones(len(X)), X])
    out = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for q in QS:
            out[q] = QuantReg(y, Xc).fit(q=q, max_iter=2000, p_tol=1e-6).params
    return out


def predict(params: dict[float, np.ndarray], X: np.ndarray) -> np.ndarray:
    Xc = np.column_stack([np.ones(len(X)), X])
    P = np.column_stack([Xc @ params[q] for q in QS])
    return np.sort(P, axis=1)                                   # rearrangement: no crossing


def walk_forward(f: pd.DataFrame, cols: list[str]) -> tuple[pd.DataFrame, dict]:
    rows = f.dropna(subset=cols + ["close"])
    idx = rows.index
    first = int(np.searchsorted(idx.values, np.datetime64(pd.Timestamp(OOS_START))))
    pred = np.full((len(rows), len(QS)), np.nan)
    params = None
    for start in range(first, len(rows), REFIT):
        asof = idx[start]
        train = rows[(rows.target_date <= asof) & rows.y.notna()]     # every row whose target had settled
        params = fit_quantiles(train[cols].to_numpy(float), train.y.to_numpy(float))
        stop = min(start + REFIT, len(rows))
        pred[start:stop] = predict(params, rows.iloc[start:stop][cols].to_numpy(float))
    out = pd.DataFrame(pred, index=idx, columns=[f"q{int(q*100):02d}" for q in QS])
    return out, params


# -------------------------------------------------------------------- scoring
def pinball(y: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """Per-row, per-quantile pinball loss.  Shape (n, len(QS))."""
    e = y[:, None] - Q
    return np.maximum(np.array(QS)[None, :] * e, (np.array(QS)[None, :] - 1) * e)


def nw_t(d: np.ndarray, lag: int = NW_LAG) -> float:
    m = d.mean(); e = d - m
    S = e @ e
    for L in range(1, lag + 1):
        S += 2 * (1 - L / (lag + 1)) * (e[L:] @ e[:-L])
    return m / (np.sqrt(S) / len(d))


def score(name: str, y: np.ndarray, Q: np.ndarray, ref: np.ndarray | None = None) -> dict:
    L = pinball(y, Q)
    cov = (y[:, None] <= Q).mean(0)
    lo, hi = Q[:, 0], Q[:, -1]
    row = dict(model=name, pinball=L.sum(1).mean() * 1e4, cov90=((y >= lo) & (y <= hi)).mean(),
               width90=np.median(hi - lo), med_abs=np.mean(np.abs(Q[:, 3])) * 1e4)
    for q, c in zip(QS, cov):
        row[f"c{int(q*100):02d}"] = c
    if ref is not None:
        d = L.sum(1) - pinball(y, ref).sum(1)
        row["vs_qr_t"] = nw_t(d)
    return row


def main() -> int:
    f = build_panel()
    say(f"{SYMBOL}: {f.index[0].date()} to {f.index[-1].date()}, {len(f)} sessions; target = log close(t+{H}) / close(t)")
    say(f"features: {FEATURES}")

    qr, last_params = walk_forward(f, FEATURES)
    qr_vol, vol_params = walk_forward(f, VOL)
    j = f.join(qr).join(qr_vol, rsuffix="_vol").dropna(subset=["y", "q05", "q05_vol"])
    oos = j[j.index >= OOS_START]
    y = oos.y.to_numpy(float)
    Qqr = oos[[f"q{int(q*100):02d}" for q in QS]].to_numpy(float)
    Qvol = oos[[f"q{int(q*100):02d}_vol" for q in QS]].to_numpy(float)
    z = norm.ppf(QS)
    Qhmm = np.sqrt(H * oos.var_hmm.to_numpy(float))[:, None] * z[None, :]
    Qrv = (oos.rv22.to_numpy(float) * np.sqrt(H))[:, None] * z[None, :]
    # historical: empirical quantiles of the settled targets over the last HIST_WINDOW rows
    settled = f.y.dropna()
    Qhist = np.full_like(Qqr, np.nan)
    for i, t in enumerate(oos.index):
        past = settled[settled.index <= t - pd.Timedelta(days=0)]
        past = past[f.loc[past.index, "target_date"] <= t].tail(HIST_WINDOW)
        Qhist[i] = np.quantile(past, QS)
    say(f"\n== out of sample {oos.index[0].date()} to {oos.index[-1].date()}, {len(oos)} sessions, refit every {REFIT} ==")
    rows = [score("QR, all features", y, Qqr),
            score("QR, vol + market only", y, Qvol, Qqr),
            score("HMM gaussian", y, Qhmm, Qqr),
            score("rv22 gaussian", y, Qrv, Qqr),
            score("historical 504", y, Qhist, Qqr)]
    tab = pd.DataFrame(rows).set_index("model")
    say("pinball = summed pinball loss over the seven quantiles, x1e4, lower is better; vs_qr_t is the Newey-West t "
        "on (model - QR) per row, positive means the QR is better")
    say(tab[["pinball", "vs_qr_t", "cov90", "width90", "med_abs"]].round(4).to_string())
    say("\ncoverage per quantile (share of outcomes at or below the fitted quantile; the nominal level is the column):")
    say(tab[[f"c{int(q*100):02d}" for q in QS]].round(3).to_string())

    # by regime: does the gain come from stress or calm?
    say("\npinball by the name's filtered state at t (QR all vs HMM gaussian, x1e4):")
    for lab, m in [("calm P<0.5", oos.p_stress.to_numpy() < 0.5), ("stress P>=0.5", oos.p_stress.to_numpy() >= 0.5),
                   ("earnings in window", oos.earn_win.to_numpy() > 0), ("no earnings", oos.earn_win.to_numpy() == 0)]:
        a, b = pinball(y[m], Qqr[m]).sum(1), pinball(y[m], Qhmm[m]).sum(1)
        say(f"  {lab:20s} n {m.sum():5d}   QR {a.mean()*1e4:7.1f}   HMM-gauss {b.mean()*1e4:7.1f}   t {nw_t(b - a):+.2f}")

    # what moves which quantile: last fit, coefficient x feature std, in bp of 5-day return
    train = f.dropna(subset=FEATURES + ["y"])
    sd = train[FEATURES].std()
    say(f"\nlast fit ({train.index[-1].date()}): one-sd move in each feature, effect on the quantile in bp of the 5-session return")
    eff = pd.DataFrame({f"q{int(q*100):02d}": last_params[q][1:] * sd.to_numpy() * 1e4 for q in QS}, index=FEATURES)
    eff["spread_95_05"] = eff.q95 - eff.q05
    say(eff.round(0).to_string())

    # the fan from the last close
    last = f.dropna(subset=FEATURES).iloc[-1]
    Xl = last[FEATURES].to_numpy(float)[None, :]
    ql = predict(last_params, Xl)[0]
    px = float(last.close)
    say(f"\n== next {H} sessions from the {last.name.date()} close {px:.2f} ==")
    say("inputs: " + ", ".join(f"{k} {last[k]:+.3f}" for k in FEATURES))
    fan = pd.DataFrame({"quantile": QS, "log_ret": ql, "ret_pct": 100 * (np.exp(ql) - 1), "price": px * np.exp(ql)})
    gh = np.sqrt(H * last.var_hmm) * z
    fan["hmm_gauss_price"] = px * np.exp(gh)
    qv = predict(vol_params, last[VOL].to_numpy(float)[None, :])[0]
    fan["qr_vol_only_price"] = px * np.exp(qv)
    hist_q = np.quantile(settled.tail(HIST_WINDOW), QS)
    fan["historical_price"] = px * np.exp(hist_q)
    say(fan.round(3).to_string(index=False))
    say(f"90% range {px*np.exp(ql[0]):.2f} to {px*np.exp(ql[-1]):.2f} ({100*(np.exp(ql[-1]-ql[0])-1):.1f}% wide); "
        f"median {px*np.exp(ql[3]):.2f} ({100*(np.exp(ql[3])-1):+.2f}%); P(stress) {last.p_stress:.2f}, "
        f"earnings in window: {'yes' if last.earn_win else 'no'}")

    keep = ["close", "y", "target_date"] + FEATURES + [f"q{int(q*100):02d}" for q in QS]
    write_frame(j[keep], STORE, index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{SYMBOL.lower()}_qr.txt").write_text("\n".join(_report) + "\n")
    plot(j, fan, px, last.name)
    say(f"\nwrote {STORE.relative_to(ROOT)}, {OUT.relative_to(ROOT)}/{SYMBOL.lower()}_qr.txt, {SYMBOL.lower()}_qr.png")
    return 0


def plot(j: pd.DataFrame, fan: pd.DataFrame, px: float, asof) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, muted, grid, blue, orange = "#0b0b0b", "#52514e", "#e6e5e1", "#2a78d6", "#eb6834"
    t = j.tail(250)
    fig, ax = plt.subplots(figsize=(12, 5.2), facecolor="#fcfcfb")
    ax.set_facecolor("#fcfcfb")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=muted, labelsize=9)
    ax.grid(axis="y", color=grid, linewidth=0.8)
    # the 5-session-ahead realised return against the fitted 5-95 and 25-75 bands, drawn at t
    ax.fill_between(t.index, 100 * (np.exp(t.q05) - 1), 100 * (np.exp(t.q95) - 1), color=blue, alpha=0.15, lw=0, label="5–95")
    ax.fill_between(t.index, 100 * (np.exp(t.q25) - 1), 100 * (np.exp(t.q75) - 1), color=blue, alpha=0.30, lw=0, label="25–75")
    ax.plot(t.index, 100 * (np.exp(t.q50) - 1), color=blue, lw=1.2, label="median")
    ax.plot(t.index, 100 * (np.exp(t.y) - 1), color=orange, lw=1.0, label="realised, next 5 sessions")
    ax.axhline(0, color=muted, lw=0.8)
    ax.set_ylabel("5-session return, %", color=muted, fontsize=9)
    ax.set_title(f"{SYMBOL}: quantile-regression fan for the next five sessions, walk-forward, last 250 sessions "
                 f"(from {asof.date()}: {fan.price.iloc[0]:.0f} / {fan.price.iloc[3]:.0f} / {fan.price.iloc[-1]:.0f} at 5 / 50 / 95)",
                 loc="left", color=ink, fontsize=10.5)
    ax.legend(loc="upper left", frameon=False, fontsize=9, ncol=4)
    fig.savefig(OUT / f"{SYMBOL.lower()}_qr.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
