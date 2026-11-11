"""A two-state, variance-only hidden Markov model on SPY daily returns.

Emissions are Gaussian with the mean pinned at zero in both states, so the model can only
separate regimes by variance.  That is deliberate: every directional cut on this desk has
come back null, and letting the means float hands Baum-Welch a negative-drift "stress" state
that invites a direction trade the data does not support.  With zero means the HMM is forced
to be what it is, a volatility descriptor with a sticky prior.

Three things are reported:

1. The full-sample fit (Baum-Welch, best of several restarts): transition matrix, state
   vols, expected durations, and the smoothed / Viterbi regime episodes.  In-sample.
2. A walk-forward filtered probability of the high-variance state.  Parameters are refit on
   an expanding window every REFIT sessions; the forward filter at t uses only closes up to
   t and parameters fit strictly before t.  This is the only series that could be used live.
3. Whether that filtered state carries anything out of sample: next-session Parkinson
   variance by filtered-probability bucket, the HMM mixture variance as a one-day forecast
   against 22-day realised and RiskMetrics EWMA (Diebold-Mariano), and next-session mean
   return by state as the directional null check.

    python research/regime_detection/hmm_spy.py            # SPY
    python research/regime_detection/hmm_spy.py XLK        # any ticker in the daily cache

Outputs: data/regime_detection/hmm_<ticker>.parquet (daily panel), out/regime_detection/hmm_<ticker>.txt
(the report), hmm_<ticker>_params.parquet (walk-forward refits), hmm_<ticker>.png.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "research" / "sweep_events"), str(HERE)]

from backtest.writers import write_frame          # noqa: E402
from vol_model import dm_test, losses             # noqa: E402

SYMBOL = (sys.argv[1] if len(sys.argv) > 1 else "SPY").upper()
TAG = SYMBOL.lower()
CACHE = ROOT / "data" / "alpaca_cache" / "stocks" / "1Day" / "sip_all" / f"{SYMBOL}.csv.gz"
STORE = ROOT / "data" / "regime_detection" / f"hmm_{TAG}.parquet"
OUT_DIR = ROOT / "out" / "regime_detection"
OOS_START = "2018-01-02"      # two years of training before the first filtered reading
REFIT = 21                    # sessions between walk-forward refits
NW_LAG = 5
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line)
    _report.append(line)


# the model lives in hmm_core so the premium desk can import it without this harness
from hmm_core import (N_STATES, RESTARTS, MAX_ITER, TOL, SEED, emission as _emission,   # noqa: E402,F401
                      forward, backward, fit, viterbi, episodes)


# ------------------------------------------------------------------------ data
def load_spy() -> pd.DataFrame:
    raw = pd.read_csv(CACHE, parse_dates=["timestamp"])
    ts = raw["timestamp"].dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
    d = raw.set_index(ts)[["open", "high", "low", "close"]].astype(float).sort_index()
    d = d[~d.index.duplicated(keep="last")]
    d.index.name = "date"
    d["r"] = np.log(d.close).diff()
    d["pk"] = np.log(d.high / d.low) ** 2 / (4 * np.log(2))      # Parkinson variance, same session
    d["y1"] = np.log(d.pk.shift(-1))                               # next session, in logs
    d["r_next"] = d.r.shift(-1)
    return d.dropna(subset=["r"])


# ------------------------------------------------------------------- walk-forward
def walk_forward(r: pd.Series) -> pd.DataFrame:
    """Filtered P(high-var state) and the one-step mixture variance, causal at every t."""
    rng = np.random.default_rng(SEED)
    idx = r.index
    first = int(np.searchsorted(idx.values, np.datetime64(pd.Timestamp(OOS_START))))
    vals = r.values
    p_hi = np.full(len(r), np.nan)
    var_fc = np.full(len(r), np.nan)
    params = []
    warm = None
    for start in range(first, len(r), REFIT):
        pi, A, var, _ = fit(vals[:start], restarts=3 if warm is not None else RESTARTS, rng=rng, warm=warm)
        warm = (pi, A, var)
        stop = min(start + REFIT, len(r))
        # filter from the beginning with the frozen parameters, read off the block
        alpha, _, _ = forward(_emission(vals[:stop], var), pi, A)
        p_hi[start:stop] = alpha[start:stop, -1]
        # one-step-ahead variance: predicted state mix times state variances
        var_fc[start:stop] = (alpha[start:stop] @ A) @ var
        params.append(dict(date=idx[start], stay_lo=A[0, 0], stay_hi=A[1, 1],
                           vol_lo=np.sqrt(var[0] * 252), vol_hi=np.sqrt(var[1] * 252)))
    return pd.DataFrame({"p_hi_filt": p_hi, "var_hmm": var_fc}, index=idx), pd.DataFrame(params).set_index("date")


# ------------------------------------------------------------------------ main
def main() -> int:
    d = load_spy()
    r = d.r
    say(f"{SYMBOL} daily, dividend-adjusted, {r.index[0].date()} to {r.index[-1].date()}, {len(r)} sessions")
    say(f"unconditional vol {np.sqrt(r.var() * 252):.1%} annualised, kurtosis {r.kurt():.1f}")

    # ---- 1. full-sample fit
    say("\n== 1. Full-sample fit (in-sample, Baum-Welch, zero means) ==")
    pi, A, var, ll = fit(r.values)
    b = _emission(r.values, var)
    alpha, c, _ = forward(b, pi, A)
    beta = backward(b, A, c)
    gamma = alpha * beta
    gamma /= gamma.sum(1, keepdims=True)
    path = viterbi(b, pi, A)
    d["p_hi_smooth"] = gamma[:, 1]
    d["p_hi_insample_filt"] = alpha[:, 1]
    d["viterbi_hi"] = path == 1
    names = ["calm", "stress"]
    say(f"log-likelihood {ll:.1f}")
    say("state     daily vol   annual vol   stay prob   expected run   share of days (smoothed)")
    for j in range(N_STATES):
        say(f"{names[j]:8s}  {np.sqrt(var[j]):8.3%}   {np.sqrt(var[j]*252):8.1%}   {A[j, j]:9.4f}   "
            f"{1/(1-A[j, j]):9.1f} d   {gamma[:, j].mean():8.1%}")
    say("transition matrix (rows from, cols to):")
    say(pd.DataFrame(A, index=names, columns=names).round(4).to_string())
    say(f"stationary share of stress: {(1-A[0,0]) / ((1-A[0,0]) + (1-A[1,1])):.1%}")

    # ---- single-variance comparison: does the second state earn its parameters?
    ll1 = float(np.sum(np.log(_emission(r.values, np.array([r.var()]))[:, 0])))
    k_hmm = N_STATES * (N_STATES - 1) + (N_STATES - 1) + N_STATES   # A rows, pi, vars
    say(f"one-state Gaussian loglik {ll1:.1f}; LR {2*(ll-ll1):.0f} on {k_hmm-1} extra params; "
        f"BIC gain {2*(ll-ll1) - (k_hmm-1)*np.log(len(r)):.0f} (positive favours the HMM)")

    ep = episodes(d.p_hi_smooth > 0.5)
    say(f"\nsmoothed stress episodes (P > 0.5): {len(ep)}, {ep.sessions.sum()} sessions")
    say(ep.to_string(index=False))
    ep_v = episodes(d.viterbi_hi)
    say(f"Viterbi stress episodes: {len(ep_v)}, {ep_v.sessions.sum()} sessions")
    say(ep_v.to_string(index=False))

    # ---- 2. walk-forward filter
    say(f"\n== 2. Walk-forward filtered P(stress), refit every {REFIT} sessions from {OOS_START} ==")
    wf, params = walk_forward(r)
    d = d.join(wf)
    say("parameter drift across refits (annualised vols, stay probabilities):")
    q = params.describe().loc[["min", "50%", "max"]].round(3)
    say(q.to_string())
    say(f"first refit: {params.iloc[0].round(3).to_dict()}")
    say(f"last refit:  {params.iloc[-1].round(3).to_dict()}")
    oos = d.dropna(subset=["p_hi_filt"])
    say(f"filtered series: {len(oos)} sessions, mean P(stress) {oos.p_hi_filt.mean():.3f}, "
        f"share > 0.5: {(oos.p_hi_filt > 0.5).mean():.1%}")
    ep_f = episodes(oos.p_hi_filt > 0.5)
    say(f"filtered stress episodes (P > 0.5): {len(ep_f)}, {ep_f.sessions.sum()} sessions; "
        f"{(ep_f.sessions <= 2).sum()} of them last 2 sessions or fewer")
    say(ep_f[ep_f.sessions >= 5].to_string(index=False))
    flips = (oos.p_hi_filt > 0.5).astype(int).diff().abs().sum()
    say(f"state flips in the filtered series: {int(flips)} ({flips / len(oos) * 252:.1f} per year)")
    say(f"latest reading {oos.index[-1].date()}: P(stress) = {oos.p_hi_filt.iloc[-1]:.3f}, "
        f"one-day vol forecast {np.sqrt(oos.var_hmm.iloc[-1]*252):.1%} annualised")

    # ---- 3. does the filtered state carry anything?
    say("\n== 3. Out-of-sample: does today's filtered state say anything about tomorrow? ==")
    t = oos.dropna(subset=["y1", "r_next"]).copy()
    t["bucket"] = pd.cut(t.p_hi_filt, [-0.01, 0.1, 0.5, 0.9, 1.01], labels=["<0.1", "0.1-0.5", "0.5-0.9", ">0.9"])
    g = t.groupby("bucket", observed=True)
    tab = pd.DataFrame({
        "n": g.size(),
        "next_pk_vol_ann": np.sqrt(np.exp(g.y1.mean()) * 252),
        "next_absret": g.r_next.apply(lambda s: s.abs().mean()),
        "next_ret_mean_bp": g.r_next.mean() * 1e4,
        "next_ret_t": g.r_next.apply(lambda s: s.mean() / s.std() * np.sqrt(len(s))),
    })
    say("by filtered P(stress) bucket (next-session Parkinson vol is the geometric mean, annualised):")
    say(tab.round(3).to_string())
    hi = t[t.p_hi_filt > 0.5].r_next
    lo = t[t.p_hi_filt <= 0.5].r_next
    diff = hi.mean() - lo.mean()
    se = np.sqrt(hi.var() / len(hi) + lo.var() / len(lo))
    say(f"direction: next-day mean return stress minus calm = {diff*1e4:+.1f} bp, t = {diff/se:+.2f} "
        f"(n = {len(hi)} / {len(lo)})")

    # one-day variance forecasts, all close-to-close scale, scored on log next-day Parkinson variance
    t["f_hmm"] = np.log(t.var_hmm)
    t["f_rv22"] = np.log((r ** 2).rolling(22).mean()).reindex(t.index)
    ewma = (r ** 2).ewm(alpha=0.06, adjust=False).mean()                     # RiskMetrics lambda 0.94
    t["f_ewma"] = np.log(ewma).reindex(t.index)
    # the scale bias between c2c and Parkinson is common to all three; remove it with a mean shift
    # fitted on the first year so the comparison is about dynamics, not level
    cal = t.index < t.index[0] + pd.Timedelta(days=365)
    for f in ["f_hmm", "f_rv22", "f_ewma"]:
        t[f] = t[f] + (t.loc[cal, "y1"] - t.loc[cal, f]).mean()
    sc = t[~cal]
    say(f"\none-day log-variance forecasts scored on {len(sc)} sessions from {sc.index[0].date()} "
        f"(level calibrated on the first OOS year, excluded here):")
    rows = []
    for f, label in [("f_hmm", "HMM mixture"), ("f_rv22", "22d realised"), ("f_ewma", "EWMA 0.94")]:
        L = losses(sc.y1, sc[f])
        rows.append(dict(model=label, rmse=np.sqrt(L.se.mean()), mae=L.ae.mean(), qlike=L.qlike.mean()))
    say(pd.DataFrame(rows).round(4).to_string(index=False))
    for f, label in [("f_rv22", "22d realised"), ("f_ewma", "EWMA 0.94")]:
        for loss in ["se", "qlike"]:
            m, tstat, n = dm_test(sc.y1, sc.f_hmm, sc[f], loss=loss, lag=NW_LAG)
            say(f"DM HMM vs {label:13s} [{loss:5s}]: mean diff {m:+.4f}, t = {tstat:+.2f}  (negative favours the HMM)")

    # ---- persist
    keep = ["close", "r", "pk", "y1", "r_next", "p_hi_smooth", "p_hi_insample_filt", "viterbi_hi",
            "p_hi_filt", "var_hmm"]
    write_frame(d[keep], STORE, index=True)
    write_frame(params, OUT_DIR / f"hmm_{TAG}_params.parquet", index=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"hmm_{TAG}.txt").write_text("\n".join(_report) + "\n")
    plot(d, ep)
    say(f"\nwrote {STORE.relative_to(ROOT)}, {OUT_DIR.relative_to(ROOT)}/hmm_{TAG}.txt, hmm_{TAG}.png")
    return 0


def plot(d: pd.DataFrame, ep: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, muted, grid = "#0b0b0b", "#52514e", "#e6e5e1"
    blue, orange, shade = "#2a78d6", "#eb6834", "#d9d8d3"
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 6.4), sharex=True, facecolor="#fcfcfb",
                                   gridspec_kw=dict(height_ratios=[2, 1.2], hspace=0.08))
    for ax in (ax1, ax2):
        ax.set_facecolor("#fcfcfb")
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color(grid)
        ax.tick_params(colors=muted, labelsize=9)
        ax.grid(axis="y", color=grid, linewidth=0.8)
        for _, row in ep.iterrows():
            ax.axvspan(pd.Timestamp(row.start), pd.Timestamp(row.end), color=shade, lw=0, zorder=0)
    ax1.plot(d.index, d.close, color=blue, lw=1.6)
    ax1.set_yscale("log")
    lo, hi = d.close.min(), d.close.max()
    ticks = [t for t in [1, 2, 3, 5, 10, 15, 20, 30, 40, 50, 75, 100, 150, 200, 300, 400, 500, 600, 750, 1000] if lo <= t <= hi]
    ax1.set_yticks(ticks)
    ax1.get_yaxis().set_major_formatter(matplotlib.ticker.FormatStrFormatter("%d"))
    ax1.get_yaxis().set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax1.set_ylabel(f"{SYMBOL} close (log scale)", color=muted, fontsize=9)
    ax1.set_title(f"{SYMBOL}, two-state variance-only HMM: shaded = smoothed P(stress) > 0.5 (in-sample)",
                  loc="left", color=ink, fontsize=11)
    f = d.p_hi_filt
    ax2.plot(f.index, f, color=orange, lw=1.4)
    ax2.axhline(0.5, color=muted, lw=0.8, ls=":")
    ax2.set_ylim(-0.02, 1.02)
    ax2.set_ylabel("filtered P(stress), walk-forward", color=muted, fontsize=9)
    fig.savefig(OUT_DIR / f"hmm_{TAG}.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
