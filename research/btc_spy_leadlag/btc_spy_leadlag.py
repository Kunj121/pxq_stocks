"""Is BTC a leading indicator of the S&P 500? Scored at the lags a trade could use.

The claim is a lead, so the test is whether BTC's PAST move explains SPY's FUTURE one,
with the two windows cut so they cannot overlap. Crypto trades 24/7 and SPY does not,
which makes the alignment the whole experiment:

    btc_cc     log(btc[16:00 ET, t] / btc[16:00 ET, t-1])   BTC cut at the equity close
    btc_on     log(btc[09:00 ET, t] / btc[16:00 ET, t-1])   BTC overnight, 30 min pre-open
    btc_rth    log(btc[16:00 ET, t] / btc[09:00 ET, t])     BTC across the US session
    spy_cc     log(spy_close[t] / spy_close[t-1])
    spy_co     log(spy_open[t] / spy_close[t-1])            the gap
    spy_oc     log(spy_close[t] / spy_open[t])              the session, tradable from the open
    spy_pre    log(spy[09:00 ET, t] / spy_close[t-1])       SPY's OWN premarket print

btc_on ends at 09:00 ET and spy_oc starts at 09:30 ET, so that pair is strictly causal and
tradable. spy_pre is the control that decides the question: a predictor of the gap is only
interesting if it beats the pre-open tape of the thing being predicted.

Section 8 deliberately reproduces the artefact that makes BTC look like a strong leader --
Alpaca's crypto 1Day bar is a UTC day, so tz-converting it to ET and normalising lands it
on the prior ET date while it still contains the next US session.

    python research/btc_spy_leadlag/btc_spy_leadlag.py
    python research/btc_spy_leadlag/btc_spy_leadlag.py --start 2021-01-01 --intraday-start 2024-01-01

Outputs: data/btc_spy_leadlag/daily_panel.parquet (one row per session, every series),
data/btc_spy_leadlag/intraday_panel.parquet (15-min RTH returns),
out/btc_spy_leadlag/leadlag.txt (the report).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT)]

from backtest.data import load_bars  # noqa: E402

OUT_DIR = ROOT / "out" / "btc_spy_leadlag"
STORE = ROOT / "data" / "btc_spy_leadlag"
ET = "America/New_York"
LAGS = 5                  # daily lags for the Granger tests and the cross-correlation
INTRADAY_LAGS = 4         # 15-min lags, i.e. one hour
HAC = 5
BOOT = 2000               # weekly block bootstrap draws
SEED = 11
_report: list[str] = []


def say(*parts):
    line = " ".join(str(p) for p in parts)
    print(line, flush=True)
    _report.append(line)


# ----------------------------------------------------------------- bar helpers
def et_daily(symbols: str, start: str, end: str, **kw) -> pd.DataFrame:
    """Daily OHLC for one symbol, indexed by naive ET session date."""
    panel = load_bars(symbols, start, end, "1Day", **kw)
    frame = pd.DataFrame({f: panel.field(f)[symbols] for f in ("open", "high", "low", "close")})
    frame.index = frame.index.tz_convert(ET).normalize().tz_localize(None)
    return frame


def et_intraday(symbols: str, start: str, end: str, timeframe: str, **kw) -> pd.DataFrame:
    panel = load_bars(symbols, start, end, timeframe, session="extended", **kw)
    frame = pd.DataFrame({f: panel.field(f)[symbols] for f in ("open", "close")})
    frame.index = frame.index.tz_convert(ET)
    return frame


def price_at(frame: pd.DataFrame, hour: int, minute: int = 0, field: str = "open") -> pd.Series:
    """The print at a wall-clock ET time, one per date.

    Alpaca stamps a bar with its START, so the open of the bar beginning at 16:00 ET is the
    16:00 print -- not the close of that bar, which is an hour or 15 minutes later.
    """
    hit = frame[(frame.index.hour == hour) & (frame.index.minute == minute)]
    return hit.groupby(hit.index.normalize().tz_localize(None))[field].first()


# ------------------------------------------------------------------ statistics
def hac_ols(y: np.ndarray, columns: list[np.ndarray], names: list[str], label: str):
    model = sm.OLS(y, sm.add_constant(np.column_stack(columns))).fit(
        cov_type="HAC", cov_kwds={"maxlags": HAC}
    )
    say(f"  {label}: n={int(model.nobs)} R2={model.rsquared:.4f}")
    for name, beta, t, p in zip(["const"] + names, model.params, model.tvalues, model.pvalues):
        say(f"     {name:<12} beta={beta:+.4f}  t={t:+6.2f}  p={p:.3f}")
    return model


def granger(y: pd.Series, x: pd.Series, lags: int, label: str):
    """Does x's history explain y beyond y's own history? F-test on the added block."""
    frame = pd.DataFrame({"y": y, "x": x}).dropna()
    for lag in range(1, lags + 1):
        frame[f"y{lag}"] = frame.y.shift(lag)
        frame[f"x{lag}"] = frame.x.shift(lag)
    frame = frame.dropna()
    own = [f"y{lag}" for lag in range(1, lags + 1)]
    both = own + [f"x{lag}" for lag in range(1, lags + 1)]
    restricted = sm.OLS(frame.y.values, sm.add_constant(frame[own].values)).fit()
    full = sm.OLS(frame.y.values, sm.add_constant(frame[both].values)).fit()
    f = ((restricted.ssr - full.ssr) / lags) / (full.ssr / full.df_resid)
    p = 1 - stats.f.cdf(f, lags, full.df_resid)
    say(f"  {label}: F({lags},{int(full.df_resid)})={f:.2f}  p={p:.4g}  "
        f"dR2={full.rsquared - restricted.rsquared:+.5f}  n={int(full.nobs)}")
    return f, p


def block_ci(frame: pd.DataFrame, statistic, label: str):
    """Weekly block bootstrap: returns cluster by week, so weeks are the resampling unit."""
    rng = np.random.default_rng(SEED)
    weeks = [g for _, g in frame.groupby(frame.index.to_period("W"))]
    draws = []
    for _ in range(BOOT):
        pick = rng.integers(0, len(weeks), len(weeks))
        sample = pd.concat([weeks[i] for i in pick])
        value = statistic(sample)
        if np.isfinite(value):
            draws.append(value)
    low, high = np.percentile(draws, [2.5, 97.5])
    say(f"  {label}: point={statistic(frame):+.4f}  95% CI [{low:+.4f}, {high:+.4f}]  "
        f"({len(weeks)} weekly blocks)")
    return low, high


# ------------------------------------------------------------------ panel build
def build_daily(start: str, end: str) -> pd.DataFrame:
    spy = et_daily("SPY", start, end)
    # Today's daily bar is a partial session until the close; it would contaminate the last
    # row's spy_oc and spy_cc, so it is dropped rather than scored.
    today = pd.Timestamp.now(tz=ET).normalize().tz_localize(None)
    spy = spy[spy.index < today]
    qqq = et_daily("QQQ", start, end).reindex(spy.index)
    btc_hour = et_intraday("BTC/USD", start, end, "1Hour", asset_class="crypto")
    spy_15m = et_intraday("SPY", start, end, "15Min")

    btc_16, btc_09 = price_at(btc_hour, 16), price_at(btc_hour, 9)
    spy_09 = price_at(spy_15m, 9)

    sessions = spy.index
    prior = pd.Series(sessions, index=sessions).shift()

    panel = pd.DataFrame(index=sessions)
    panel["spy_open"], panel["spy_close"] = spy.open, spy.close
    panel["spy_cc"] = np.log(spy.close).diff()
    panel["spy_oc"] = np.log(spy.close / spy.open)
    panel["spy_co"] = np.log(spy.open / spy.close.shift())
    panel["qqq_cc"] = np.log(qqq.close).diff()
    panel["btc_cc"] = np.log(btc_16.reindex(sessions).values / btc_16.reindex(prior).values)
    panel["btc_on"] = np.log(btc_09.reindex(sessions).values / btc_16.reindex(prior).values)
    panel["btc_rth"] = np.log(btc_16.reindex(sessions).values / btc_09.reindex(sessions).values)
    panel["spy_pre"] = np.log(spy_09.reindex(sessions).values / spy.close.shift().values)
    panel["rv20"] = panel.spy_cc.rolling(21).std().shift()

    # the mis-aligned series of section 8: the UTC crypto day, tz-converted and normalised
    btc_utc_day = load_bars("BTC/USD", start, end, "1Day", asset_class="crypto").field("close")["BTC/USD"]
    btc_utc_day.index = btc_utc_day.index.tz_convert(ET).normalize().tz_localize(None)
    panel["btc_cc_utcbar"] = np.log(btc_utc_day.reindex(sessions)).diff()
    return panel


def build_intraday(start: str, end: str) -> pd.DataFrame:
    """15-min returns inside the US session only, with the overnight seams dropped."""
    btc = et_intraday("BTC/USD", start, end, "15Min", asset_class="crypto")
    spy = et_intraday("SPY", start, end, "15Min")
    rth = lambda f: f[((f.index.hour > 9) | ((f.index.hour == 9) & (f.index.minute >= 30)))
                      & (f.index.hour < 16)]
    frame = pd.concat([rth(btc).close.rename("btc"), rth(spy).close.rename("spy")],
                      axis=1, sort=True).dropna()
    returns = np.log(frame).diff()
    same_day = returns.index.normalize() == returns.index.to_series().shift().dt.normalize()
    return returns[same_day].dropna()


# --------------------------------------------------------------------- sections
def section_1(panel: pd.DataFrame):
    say("\n=== 1. Session-aligned daily cross-correlation (k > 0 = BTC leads SPY) ===")
    frame = panel.dropna(subset=["spy_cc", "btc_cc"])
    for k in range(-LAGS, LAGS + 1):
        x, y = frame.btc_cc.shift(k), frame.spy_cc
        keep = x.notna() & y.notna()
        r, p = stats.pearsonr(x[keep], y[keep])
        tag = "  <- contemporaneous" if k == 0 else ""
        say(f"  lag {k:+d}: corr={r:+.3f}  p={p:.3f}  n={int(keep.sum())}{tag}")
    lead = frame.dropna(subset=["btc_cc"]).assign(btc_lag=lambda d: d.btc_cc.shift()).dropna()
    block_ci(lead, lambda s: stats.pearsonr(s.btc_lag, s.spy_cc)[0], "lag +1 corr, weekly block CI")


def section_2(panel: pd.DataFrame):
    say(f"\n=== 2. Granger causality, daily, {LAGS} lags ===")
    frame = panel.dropna(subset=["spy_cc", "btc_cc", "qqq_cc"])
    granger(frame.spy_cc, frame.btc_cc, LAGS, "BTC -> SPY")
    granger(frame.btc_cc, frame.spy_cc, LAGS, "SPY -> BTC")
    granger(frame.qqq_cc, frame.btc_cc, LAGS, "BTC -> QQQ")


def section_3(panel: pd.DataFrame):
    say("\n=== 3. The overnight window: does BTC beat SPY's own premarket on the gap? ===")
    frame = panel.dropna(subset=["btc_on", "spy_co", "spy_pre", "spy_oc", "spy_cc"])
    say(f"  n={len(frame)} sessions")
    for target in ("spy_co", "spy_oc", "spy_cc"):
        r, p = stats.pearsonr(frame.btc_on, frame[target])
        say(f"  corr(btc_on, {target}) = {r:+.3f}  p={p:.4g}")
    hac_ols(frame.spy_co.values, [frame.btc_on.values], ["btc_on"], "gap ~ BTC overnight")
    hac_ols(frame.spy_co.values, [frame.spy_pre.values], ["spy_pre"], "gap ~ SPY premarket")
    hac_ols(frame.spy_co.values, [frame.btc_on.values, frame.spy_pre.values],
            ["btc_on", "spy_pre"], "gap ~ both")
    say(f"  corr(btc_on, spy_pre) = {np.corrcoef(frame.btc_on, frame.spy_pre)[0, 1]:+.3f}")


def section_4(panel: pd.DataFrame):
    say("\n=== 4. The tradable window: open -> close, and close -> close ===")
    frame = panel.dropna(subset=["btc_on", "spy_oc", "spy_cc", "spy_pre"])
    hac_ols(frame.spy_cc.values, [frame.btc_on.values], ["btc_on"], "SPY close->close ~ BTC overnight")
    hac_ols(frame.spy_cc.values, [frame.btc_on.values, frame.spy_pre.values],
            ["btc_on", "spy_pre"], "SPY close->close ~ both")
    hac_ols(frame.spy_oc.values, [frame.btc_on.values], ["btc_on"], "SPY open->close ~ BTC overnight")
    hac_ols(frame.spy_oc.values, [frame.btc_on.values, frame.spy_pre.values],
            ["btc_on", "spy_pre"], "SPY open->close ~ both")
    block_ci(frame, lambda s: np.polyfit(s.btc_on, s.spy_oc, 1)[0],
             "open->close beta on btc_on, weekly block CI")


def section_5(panel: pd.DataFrame):
    say("\n=== 5. Stability: BTC overnight -> SPY open->close, by year and vol regime ===")
    frame = panel.dropna(subset=["btc_on", "spy_oc"])
    for year, group in frame.groupby(frame.index.year):
        if len(group) < 40:
            continue
        r, p = stats.pearsonr(group.btc_on, group.spy_oc)
        beta = np.polyfit(group.btc_on, group.spy_oc, 1)[0]
        say(f"  {year}: n={len(group):3d}  beta={beta:+.3f}  corr={r:+.3f}  p={p:.3f}")
    regime = panel.dropna(subset=["btc_on", "spy_oc", "rv20"])
    terciles = pd.qcut(regime.rv20, 3, labels=["low vol", "mid vol", "high vol"])
    for label, group in regime.groupby(terciles, observed=True):
        r, p = stats.pearsonr(group.btc_on, group.spy_oc)
        say(f"  {label}: n={len(group):3d}  corr={r:+.3f}  p={p:.3f}")
    lag = panel.dropna(subset=["btc_cc", "spy_cc"]).assign(btc_lag=lambda d: d.btc_cc.shift()).dropna()
    for year, group in lag.groupby(lag.index.year):
        if len(group) < 40:
            continue
        r, p = stats.pearsonr(group.btc_lag, group.spy_cc)
        say(f"  {year}: lag+1 daily corr={r:+.3f}  p={p:.3f}  n={len(group)}")


def section_6(panel: pd.DataFrame):
    say("\n=== 6. Tails: is the crash-warning story a lead or the gap? ===")
    frame = panel.dropna(subset=["btc_on", "spy_cc", "spy_oc", "spy_co"])
    cut = frame.spy_cc.quantile(0.05)
    worst = frame[frame.spy_cc <= cut]
    say(f"  SPY worst 5% of sessions (n={len(worst)}, threshold {cut*100:.2f}%):")
    say(f"     BTC overnight negative on {np.mean(worst.btc_on < 0):.0%} of them "
        f"(base rate {np.mean(frame.btc_on < 0):.0%})")
    say(f"     mean BTC overnight {worst.btc_on.mean()*1e4:+.0f}bp vs {frame.btc_on.mean()*1e4:+.0f}bp overall")
    say(f"     of the loss, gap {worst.spy_co.mean()*1e4:+.0f}bp and open->close "
        f"{worst.spy_oc.mean()*1e4:+.0f}bp")
    for threshold in (-0.02, -0.03):
        sel = frame[frame.btc_on < threshold]
        t = sel.spy_oc.mean() / (sel.spy_oc.std() / np.sqrt(len(sel)))
        say(f"  after BTC overnight < {threshold:.0%}: n={len(sel)}  SPY open->close "
            f"{sel.spy_oc.mean()*1e4:+.1f}bp (t={t:+.2f})  "
            f"P(SPY in worst 5%)={np.mean(sel.spy_cc <= cut):.1%} vs 5.0% base")
    say("  conditional means of SPY open->close, by quintile of |BTC overnight|:")
    quint = pd.qcut(frame.btc_on.abs(), 5, labels=False)
    table = frame.assign(q=quint).groupby("q").agg(
        n=("spy_oc", "size"), mean_oc_bp=("spy_oc", lambda s: s.mean() * 1e4),
        mean_abs_oc_bp=("spy_oc", lambda s: s.abs().mean() * 1e4))
    for q, row in table.iterrows():
        say(f"     Q{int(q)+1}: n={int(row.n):4d}  mean={row.mean_oc_bp:+6.1f}bp  "
            f"mean|.|={row.mean_abs_oc_bp:6.1f}bp")


def section_7(intraday: pd.DataFrame):
    say("\n=== 7. Intraday, 15-min bars inside the US session ===")
    say(f"  n={len(intraday)} bars, {intraday.index.min().date()} .. {intraday.index.max().date()}")
    for k in range(-INTRADAY_LAGS, INTRADAY_LAGS + 1):
        x, y = intraday.btc.shift(k), intraday.spy
        keep = x.notna() & y.notna()
        r, p = stats.pearsonr(x[keep], y[keep])
        say(f"  lag {k:+d} ({k*15:+4d} min): corr={r:+.4f}  p={p:.3f}")
    granger(intraday.spy, intraday.btc, INTRADAY_LAGS, "BTC -> SPY")
    granger(intraday.btc, intraday.spy, INTRADAY_LAGS, "SPY -> BTC")


def section_8(panel: pd.DataFrame):
    say("\n=== 8. The artefact: the UTC crypto day, normalised to ET ===")
    frame = panel.dropna(subset=["spy_cc", "btc_cc_utcbar", "btc_cc"])
    for k in (0, 1, 2):
        x, y = frame.btc_cc_utcbar.shift(k), frame.spy_cc
        keep = x.notna() & y.notna()
        r, p = stats.pearsonr(x[keep], y[keep])
        say(f"  mis-aligned 1Day bar, lag {k:+d}: corr={r:+.3f}  p={p:.3g}")
    granger(frame.spy_cc, frame.btc_cc_utcbar, LAGS, "BTC(UTC bar) -> SPY  [SPURIOUS]")
    say("  the same lags on the 16:00 ET cut, for contrast:")
    for k in (0, 1, 2):
        x, y = frame.btc_cc.shift(k), frame.spy_cc
        keep = x.notna() & y.notna()
        r, p = stats.pearsonr(x[keep], y[keep])
        say(f"  16:00 ET cut,            lag {k:+d}: corr={r:+.3f}  p={p:.3g}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", default="2021-01-01", help="first session of the daily panel")
    parser.add_argument("--end", default=None, help="last session (default: today)")
    parser.add_argument("--intraday-start", default="2024-01-01",
                        help="15-min panel start; crypto 15-min history is heavy before this")
    args = parser.parse_args()
    end = args.end or pd.Timestamp.now(tz=ET).strftime("%Y-%m-%d")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    STORE.mkdir(parents=True, exist_ok=True)

    panel = build_daily(args.start, end)
    intraday = build_intraday(args.intraday_start, end)
    panel.to_parquet(STORE / "daily_panel.parquet")
    intraday.to_parquet(STORE / "intraday_panel.parquet")

    usable = panel.dropna(subset=["spy_cc", "btc_cc"])
    say(f"BTC/USD vs SPY lead-lag -- {usable.index.min().date()} .. {usable.index.max().date()}, "
        f"{len(usable)} sessions")
    say(f"daily panel {STORE / 'daily_panel.parquet'}  intraday panel {STORE / 'intraday_panel.parquet'}")
    say(f"overnight window present on {int(panel.btc_on.notna().sum())} sessions, "
        f"SPY premarket print on {int(panel.spy_pre.notna().sum())}")

    section_1(panel)
    section_2(panel)
    section_3(panel)
    section_4(panel)
    section_5(panel)
    section_6(panel)
    section_7(intraday)
    section_8(panel)

    report = OUT_DIR / "leadlag.txt"
    report.write_text("\n".join(_report) + "\n")
    print(f"\nwrote {report}")


if __name__ == "__main__":
    main()
