"""Classify the index into Tharp market types and test whether the label pays.

    python -m research.tharp_regime.run_tharp

Reads ``data/tharp_bars.parquet`` (written by ``fetch.py``) and writes, under
``out/tharp_regime/``:

    labels.parquet              per-day market type, SQN score, ATR% and rank
    direction_base_rates.parquet   forward returns by 5-band direction
    direction3_base_rates.parquet  ... and by the collapsed 3-band direction
    volatility_base_rates.parquet  forward returns by volatility band
    type6_base_rates.parquet       forward returns by the six market types
    forward_vol.parquet            realised forward vol by volatility band
    vol_forecast_r2.parquet        the band against a plain trailing-vol benchmark
    placebo.parquet                circular-shift null for the bull-bear gap
    transitions.parquet            day-to-day transition matrix
    episode_summary.parquet        run lengths per state
    halves.parquet                 the bull-bear gap in each sample half
    overlays.parquet               costed long/flat overlays
    overlay_performance.parquet    their CAGR / Sharpe / drawdown
    sensitivity.parquet            band edges and windows moved around
    summary.json                   the numbers the write-up quotes
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from research.tharp_regime import evaluate as ev
from research.tharp_regime.tharp import TharpConfig, classify

REPO = Path(__file__).resolve().parents[2]
BARS = REPO / "data" / "tharp_bars.parquet"
OUT = REPO / "out" / "tharp_regime"

#: The overlays worth costing.  "bull only" is what Tharp's readers do with the
#: call; "not bear" is the weaker version that only steps aside in a downtrend.
OVERLAYS: dict[str, set[str]] = {
    "bull_only": {"bull"},
    "not_bear": {"bull", "sideways"},
    "bear_only": {"bear"},
}

#: Sensitivity runs.  The point is whether the conclusion survives the band
#: edges, not whether a better edge exists -- nothing here is selected on.
SENSITIVITIES: tuple[TharpConfig, ...] = (
    TharpConfig(label="published"),
    TharpConfig(label="sqn_window_50", sqn_window=50),
    TharpConfig(label="sqn_window_200", sqn_window=200, sqn_cap=200),
    TharpConfig(label="sqn_edges_half", sqn_edges=(-0.735, -0.35, 0.35, 0.735)),
    TharpConfig(label="sqn_edges_double", sqn_edges=(-2.94, -1.40, 1.40, 2.94)),
    TharpConfig(label="atr_window_21", atr_window=21),
    TharpConfig(label="vol_lookback_expanding", vol_lookback=None),
)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    bars = pd.read_parquet(BARS)
    labels = classify(bars)

    written: dict[str, int] = {}

    def write(name: str, obj: pd.DataFrame | pd.Series) -> None:
        frame = obj.to_frame() if isinstance(obj, pd.Series) else obj
        frame.to_parquet(OUT / f"{name}.parquet")
        written[name] = len(frame)

    write("labels", labels)
    write("direction_base_rates", ev.conditional_table(labels, "direction"))
    write("direction3_base_rates", ev.conditional_table(labels, "direction_3"))
    write("volatility_base_rates", ev.conditional_table(labels, "volatility"))
    write("type6_base_rates", ev.conditional_table(labels, "market_type_6"))
    write("forward_vol", ev.vol_table(labels))
    write("vol_forecast_r2", ev.vol_forecast_r2(labels))

    placebo = pd.DataFrame(
        [
            ev.placebo_gap(labels, "direction_3", "bull", "bear", horizon)
            for horizon in ev.HORIZONS
        ]
    )
    write("placebo", placebo)

    write("transitions", ev.transition_matrix(labels["market_type_6"]))
    write("episode_summary", ev.episode_summary(labels["direction_3"]))
    write(
        "halves",
        pd.concat(
            [
                ev.halves(labels, "direction_3", "bull", "bear", horizon).assign(horizon=horizon)
                for horizon in ev.HORIZONS
            ]
        ).reset_index(drop=True),
    )

    curves, perf = {}, {}
    for name, states in OVERLAYS.items():
        result = ev.overlay(labels, states)
        curves[name] = result["strategy_equity"]
        perf[name] = ev.performance(result["strategy_return"])
        perf[name]["turnover_trades"] = float(result["turnover"].sum())
        perf[name]["avg_exposure"] = float(result["exposure"].mean())
    benchmark = ev.overlay(labels, {"bull", "sideways", "bear"})
    curves["buy_and_hold"] = benchmark["benchmark_equity"]
    perf["buy_and_hold"] = ev.performance(benchmark["benchmark_return"])
    perf["buy_and_hold"]["turnover_trades"] = 1.0
    perf["buy_and_hold"]["avg_exposure"] = 1.0
    write("overlays", pd.DataFrame(curves))
    write("overlay_performance", pd.DataFrame(perf))

    rows = []
    for config in SENSITIVITIES:
        alt = classify(bars, config)
        gap20 = ev.hac_gap(
            ev.forward_return(alt["close"], 20), alt["direction_3"].astype(str) == "bull", 20
        )
        rows.append(
            {
                "config": config.label,
                "days": len(alt),
                "bull_share": float((alt["direction_3"].astype(str) == "bull").mean()),
                "bear_share": float((alt["direction_3"].astype(str) == "bear").mean()),
                "bull_gap_20d": gap20[0],
                "t_bull_gap_20d": gap20[1],
                "placebo_p_20d": ev.placebo_gap(alt, "direction_3", "bull", "bear", 20)[
                    "p_two_sided"
                ],
            }
        )
    write("sensitivity", pd.DataFrame(rows))

    unconditional = ev.hac_mean(ev.forward_return(labels["close"], 20), 20)
    summary = {
        "symbol_file": str(BARS.relative_to(REPO)),
        "observations": int(len(labels)),
        "start": str(labels.index.min().date()),
        "end": str(labels.index.max().date()),
        "direction_share": labels["direction"].value_counts(normalize=True).round(4).to_dict(),
        "volatility_share": labels["volatility"].value_counts(normalize=True).round(4).to_dict(),
        "unconditional_20d_mean": unconditional[0],
        "unconditional_20d_t": unconditional[1],
        "placebo_20d": placebo.loc[placebo["horizon"] == 20].iloc[0].to_dict(),
        "current": {
            "date": str(labels.index.max().date()),
            "market_type": str(labels["market_type"].iloc[-1]),
            "market_sqn": float(labels["market_sqn"].iloc[-1]),
            "atr_pct": float(labels["atr_pct"].iloc[-1]),
            "atr_pct_rank": float(labels["atr_pct_rank"].iloc[-1]),
        },
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=str))

    for name, rows_written in written.items():
        print(f"{rows_written:>6,} rows -> out/tharp_regime/{name}.parquet")
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
