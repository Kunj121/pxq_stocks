"""Run every variant of the TQQQ cash-secured-put rules and write the artefacts.

    python research/tqqq_csp/run_backtest.py

Outputs under out/tqqq_csp/: equity_*.parquet, trades_*.parquet, summary.json, report.txt.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine import Params, RealChain, load_inputs, metrics, simulate  # noqa: E402

OUT = HERE.parents[1] / "out" / "tqqq_csp"
OUT.mkdir(parents=True, exist_ok=True)
END = "2026-12-01"
TARGET = 100_000.0


def bh(df: pd.DataFrame, col: str, start, end, equity0=15_000.0) -> pd.Series:
    s = df.loc[start:end, col].dropna()
    return equity0 * s / s.iloc[0]


def run_set(df, mode, start, chain, variants: dict[str, Params]) -> tuple[pd.DataFrame, dict]:
    rows, results = [], {}
    for name, p in variants.items():
        r = simulate(df, p, mode, start, END, chain=chain)
        m = metrics(r["equity"].equity, r["trades"])
        f = r["flags"]
        rows.append({"variant": name, **{k: m.get(k) for k in ["final", "total_return", "cagr", "max_dd", "sharpe", "n_trades", "win_rate", "assigned_rate", "avg_days", "avg_moneyness", "avg_yield", "sum_win", "sum_loss", "worst_trade", "trades_per_month"]},
                     "setups": f["setups"], "blocked_capital": f["blocked_capital"], "cap_breach": f["cap_breach"]})
        results[name] = r
        print(f"  {mode:5s} {name:22s} final {m['final']:>10,.0f}  ret {m['total_return']:+.1%}  cagr {m['cagr']:+.1%}  mdd {m['max_dd']:.1%}  n {m.get('n_trades', 0):>3}  win {m.get('win_rate', float('nan')):.0%}", flush=True)
    return pd.DataFrame(rows), results


def bootstrap_to_target(monthly: pd.Series, equity0=15_000.0, target=TARGET, block=6, n_paths=20_000, max_years=20, seed=7) -> dict:
    """Stationary block bootstrap of the strategy's monthly returns: how long to x6.67, and
    how often a 50% drawdown comes first."""
    rng = np.random.default_rng(seed)
    r = monthly.values
    n = len(r)
    horizon = max_years * 12
    years_hit, bust_first, hit = [], 0, 0
    for _ in range(n_paths):
        path = np.empty(horizon)
        i = 0
        while i < horizon:
            s = rng.integers(0, n)
            L = rng.geometric(1 / block)
            seg = np.take(r, np.arange(s, s + L) % n)
            k = min(L, horizon - i)
            path[i:i + k] = seg[:k]
            i += k
        eq = equity0 * np.cumprod(1 + path)
        peak = np.maximum.accumulate(np.concatenate([[equity0], eq]))[1:]
        dd_hit = np.argmax(eq / peak <= 0.5) if (eq / peak <= 0.5).any() else horizon + 1
        t_hit = np.argmax(eq >= target) if (eq >= target).any() else horizon + 1
        if t_hit <= horizon:
            hit += 1
            years_hit.append((t_hit + 1) / 12)
            if dd_hit < t_hit:
                bust_first += 1
        elif dd_hit <= horizon:
            bust_first += 1
    yrs = np.array(years_hit)
    return {"p_reach_20y": hit / n_paths, "p_reach_5y": float((yrs <= 5).sum() / n_paths), "p_reach_10y": float((yrs <= 10).sum() / n_paths),
            "median_years_if_reached": float(np.median(yrs)) if len(yrs) else None, "p_halved_before_target": bust_first / n_paths,
            "monthly_mean": float(monthly.mean()), "monthly_sd": float(monthly.std()), "months": int(n)}


def main() -> int:
    df = load_inputs()
    ch = RealChain()
    base = Params()
    real_start = ch.first
    summary: dict = {"end": END, "real_start": real_start.date().isoformat(), "proxy_start": "2016-01-04",
                     "params": {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(base).items()}}

    # ---------------------------------------------------------------- real layer
    print("real layer")
    real_variants = {
        "rules_15k": base,
        "rules_15k_fractional": replace(base, fractional=True),
        "rules_100k": replace(base, equity0=100_000),
        "rules_15k_exit_close": replace(base, fractional=True, exit_on="close"),
        "wheel_15k": replace(base, wheel=True),
        "wheel_15k_fractional": replace(base, fractional=True, wheel=True),
        "unfiltered_fractional": replace(base, fractional=True, use_cloud=False, use_rsi=False, use_red=False, use_iv=False, use_earnings=False, max_per_month=99),
        "no_cloud": replace(base, fractional=True, use_cloud=False),
        "no_rsi": replace(base, fractional=True, use_rsi=False),
        "no_red_day": replace(base, fractional=True, use_red=False),
        "no_iv": replace(base, fractional=True, use_iv=False),
        "no_earnings": replace(base, fractional=True, use_earnings=False),
        "no_month_cap": replace(base, fractional=True, max_per_month=99),
        "leading_cloud": replace(base, fractional=True, cloud_col="green_lead"),
        "price_above_cloud": replace(base, fractional=True, cloud_col="above_cloud"),
    }
    real_tab, real_res = run_set(df, "real", real_start, ch, real_variants)
    real_tab.to_parquet(OUT / "real_variants.parquet", index=False)
    for k in ["rules_15k", "rules_15k_fractional", "wheel_15k", "unfiltered_fractional"]:
        real_res[k]["equity"].to_parquet(OUT / f"equity_real_{k}.parquet")
        real_res[k]["trades"].to_parquet(OUT / f"trades_real_{k}.parquet", index=False)

    # ---------------------------------------------------------------- proxy on the overlap (validation)
    print("proxy on the real window")
    ov_variants = {"proxy_rules_fractional": replace(base, fractional=True), "proxy_unfiltered": replace(base, fractional=True, use_cloud=False, use_rsi=False, use_red=False, use_iv=False, use_earnings=False, max_per_month=99)}
    ov_tab, ov_res = run_set(df, "proxy", real_start, None, ov_variants)
    ov_tab.to_parquet(OUT / "proxy_overlap_variants.parquet", index=False)
    ov_res["proxy_rules_fractional"]["equity"].to_parquet(OUT / "equity_proxy_overlap.parquet")

    # ---------------------------------------------------------------- proxy 2016 ->
    print("proxy layer 2016 ->")
    px_variants = {
        "rules": replace(base, fractional=True),
        "wheel": replace(base, fractional=True, wheel=True),
        "unfiltered": replace(base, fractional=True, use_cloud=False, use_rsi=False, use_red=False, use_iv=False, use_earnings=False, max_per_month=99),
        "no_cloud": replace(base, fractional=True, use_cloud=False),
        "no_rsi": replace(base, fractional=True, use_rsi=False),
        "no_red_day": replace(base, fractional=True, use_red=False),
        "no_iv": replace(base, fractional=True, use_iv=False),
        "no_earnings": replace(base, fractional=True, use_earnings=False),
        "no_month_cap": replace(base, fractional=True, max_per_month=99),
        "leading_cloud": replace(base, fractional=True, cloud_col="green_lead"),
        "price_above_cloud": replace(base, fractional=True, cloud_col="above_cloud"),
        "no_take_profit": replace(base, fractional=True, take_profit=0.0),
        "yield_3pct": replace(base, fractional=True, target_yield=0.03),
        "iv_min_70": replace(base, fractional=True, iv_min=0.70),
        "half_size": replace(base, fractional=True, max_pos_frac=0.15, max_deployed_frac=0.35),
    }
    px_tab, px_res = run_set(df, "proxy", "2016-01-04", None, px_variants)
    px_tab.to_parquet(OUT / "proxy_variants.parquet", index=False)
    for k in ["rules", "wheel", "unfiltered"]:
        px_res[k]["equity"].to_parquet(OUT / f"equity_proxy_{k}.parquet")
        px_res[k]["trades"].to_parquet(OUT / f"trades_proxy_{k}.parquet", index=False)

    # ---------------------------------------------------------------- benchmarks
    bench = {}
    for label, start in [("real", real_start), ("proxy", "2016-01-04")]:
        for col in ["c", "qqq"]:
            s = bh(df, col, start, END)
            bench[f"{label}_{'TQQQ' if col == 'c' else 'QQQ'}"] = metrics(s)
    pd.DataFrame({"TQQQ": bh(df, "c", "2016-01-04", END), "QQQ": bh(df, "qqq", "2016-01-04", END)}).to_parquet(OUT / "benchmarks.parquet")

    # ---------------------------------------------------------------- yearly table (proxy)
    yearly = pd.DataFrame({
        "rules": px_res["rules"]["equity"].equity.resample("YE").last().pct_change(),
        "wheel": px_res["wheel"]["equity"].equity.resample("YE").last().pct_change(),
        "unfiltered": px_res["unfiltered"]["equity"].equity.resample("YE").last().pct_change(),
        "TQQQ": df.loc["2016-01-04":END, "c"].resample("YE").last().pct_change(),
        "QQQ": df.loc["2016-01-04":END, "qqq"].resample("YE").last().pct_change(),
    })
    first = {}
    for name, res in [("rules", px_res["rules"]), ("wheel", px_res["wheel"]), ("unfiltered", px_res["unfiltered"])]:
        e = res["equity"].equity
        first[name] = e.loc[:"2016-12-31"].iloc[-1] / e.iloc[0] - 1
    first["TQQQ"] = df.loc["2016-12-31", "c"] / df.loc["2016-01-04", "c"] - 1 if "2016-12-31" in df.index else df.loc[:"2016-12-31", "c"].iloc[-1] / df.loc["2016-01-04", "c"] - 1
    first["QQQ"] = df.loc[:"2016-12-31", "qqq"].iloc[-1] / df.loc["2016-01-04", "qqq"] - 1
    yearly.iloc[0] = pd.Series(first)
    yearly.index = yearly.index.year
    yearly.to_parquet(OUT / "yearly_proxy.parquet")
    trades_per_year = px_res["rules"]["trades"].groupby(px_res["rules"]["trades"].entry.dt.year).size()

    # ---------------------------------------------------------------- the $100K question
    boot = {}
    for name, res in [("proxy_rules", px_res["rules"]), ("proxy_wheel", px_res["wheel"]), ("real_rules_fractional", real_res["rules_15k_fractional"])]:
        m = res["equity"].equity.resample("ME").last().pct_change().dropna()
        boot[name] = bootstrap_to_target(m)
    # the post's own arithmetic: 5% of collateral, closed at 50%, 3 a month, 70% deployed, no losers
    boot["post_arithmetic"] = {"monthly": 0.025 * 3 * 0.7, "years_to_target": float(np.log(TARGET / 15_000) / np.log(1 + 0.025 * 3 * 0.7) / 12)}

    summary.update({
        "real": real_tab.set_index("variant").to_dict(orient="index"),
        "proxy_overlap": ov_tab.set_index("variant").to_dict(orient="index"),
        "proxy": px_tab.set_index("variant").to_dict(orient="index"),
        "benchmarks": bench, "yearly": yearly.round(4).reset_index().rename(columns={"index": "year"}).to_dict(orient="records"),
        "trades_per_year_proxy": {int(k): int(v) for k, v in trades_per_year.items()},
        "bootstrap": boot,
    })

    def clean(o):
        if isinstance(o, dict):
            return {str(k): clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, (np.floating, float)):
            return None if np.isnan(o) else float(o)
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (pd.Timestamp,)):
            return o.date().isoformat()
        return o
    (OUT / "summary.json").write_text(json.dumps(clean(summary), indent=1))
    print("\nbenchmarks:", {k: f"{v['total_return']:+.1%} (mdd {v['max_dd']:.0%})" for k, v in bench.items()})
    print("yearly (proxy):\n", yearly.round(3).to_string())
    print("trades/yr:", trades_per_year.to_dict())
    print("bootstrap:", json.dumps(clean(boot), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
