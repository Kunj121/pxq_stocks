"""Run the straddle mean-reversion mechanism test and write every artefact.

    python research/straddle_reversal/run.py

Outputs (out/straddle_reversal/): panel, straddles, chain_close, chain_vwap,
table1_raw, table2_scaled, table3_costs, regressions, quintiles, bootstrap,
equity (daily portfolio returns per variant) — all parquet.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from backtest.writers import write_frame  # noqa: E402
import straddle_reversal as sr  # noqa: E402

NAMES = list(sr.SIGNALS)
COSTS_BPS = [0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500]
pd.set_option("display.width", 200, "display.precision", 3)


def main() -> int:
    t0 = time.time()
    sr.OUT.mkdir(parents=True, exist_ok=True)
    d = sr.load()
    pairs = sr.choose_pairs(d["candidates"], d["option_1Day"])
    panel, straddles = sr.build_panel(pairs, d["option_1Day"], d["close"], d["sessions"], fill="parity")
    panel_nofill, straddles_nofill = sr.build_panel(pairs, d["option_1Day"], d["close"], d["sessions"], fill="none")
    write_frame(panel_nofill, sr.OUT / "panel_nofill.parquet", index=False)
    write_frame(panel, sr.OUT / "panel.parquet", index=False)
    write_frame(straddles, sr.OUT / "straddles.parquet", index=False)
    print(f"stage 1: {len(straddles)} straddles, {len(panel):,} straddle-days, "
          f"{straddles.liquid.mean():.1%} liquid (ex-ante), {straddles.complete.mean():.1%} complete after parity fill "
          f"({straddles_nofill.complete.mean():.1%} before), {panel.filled.mean():.1%} of days parity-filled, "
          f"{straddles.ticker.nunique()} tickers, {straddles.expiry.nunique()} cohorts   {time.time()-t0:.0f}s")
    print(f"  hold-to-expiry return: mean {straddles.ret_to_expiry.mean():.2%}  sd {straddles.ret_to_expiry.std():.2%}  "
          f"median {straddles.ret_to_expiry.median():.2%}   (paper: 1.41% / 90.85% / -15.61%)")
    print(f"  hedge weights: w_call mean {straddles.w_call.mean():.3f}, iv_F median {straddles.iv_F.median():.3f}, "
          f"fallback 50/50 on {straddles.iv_F.isna().sum()}")

    t1_rows, t2_rows, eq = [], [], {}
    chains = {}
    for px_name, px_col in (("close", "price"), ("vwap", "price_vw")):
        ch = sr.chain(panel, straddles, d["sessions"], px_col)
        chains[px_name] = ch
        write_frame(ch, sr.OUT / f"chain_{px_name}.parquet", index=False)
        for skip in (0, 1):
            pos = sr.positions(ch, skip)
            for uni in sr.UNIVERSES:
                port = sr.portfolio(pos, NAMES, universe=uni)
                tag = dict(prices=px_name, skip=skip, universe=uni)
                t1 = sr.table(port, NAMES); t2 = sr.table(port, NAMES, rescale=True)
                for n in NAMES:
                    t1_rows.append({**tag, "strategy": n, **t1.loc[n].to_dict()})
                    t2_rows.append({**tag, "strategy": n, **t2.loc[n].to_dict()})
                eq[(px_name, skip, tag["universe"])] = port
    ch_nf = sr.chain(panel_nofill, straddles_nofill, d["sessions"], "price")
    for skip in (0, 1):
        pos = sr.positions(ch_nf, skip)
        for uni in sr.UNIVERSES:
            port = sr.portfolio(pos, NAMES, universe=uni)
            tag = dict(prices="close_nofill", skip=skip, universe=uni)
            t1 = sr.table(port, NAMES); t2 = sr.table(port, NAMES, rescale=True)
            for n in NAMES:
                t1_rows.append({**tag, "strategy": n, **t1.loc[n].to_dict()})
                t2_rows.append({**tag, "strategy": n, **t2.loc[n].to_dict()})
            eq[("close_nofill", skip, uni)] = port
    table1 = pd.DataFrame(t1_rows); table2 = pd.DataFrame(t2_rows)
    write_frame(table1, sr.OUT / "table1_raw.parquet", index=False)
    write_frame(table2, sr.OUT / "table2_scaled.parquet", index=False)
    equity = pd.concat({f"{k[0]}|skip{k[1]}|{k[2]}": v for k, v in eq.items()}, names=["variant", "date"]).reset_index()
    write_frame(equity, sr.OUT / "equity.parquet", index=False)

    # costs (Eq. 13), close prices, all straddles
    rows = []
    for skip in (0, 1):
        pos = sr.positions(chains["close"], skip)
        for uni in ("all", "liquid"):
            for c in COSTS_BPS:
                port = sr.portfolio(pos, NAMES, universe=uni, cost_bps=c)
                t2 = sr.table(port, NAMES, rescale=False)
                for n in NAMES:
                    rows.append({"skip": skip, "universe": uni, "cost_bps": c, "strategy": n, "Sharpe": t2.loc[n, "Sharpe"]})
    table3 = pd.DataFrame(rows)
    write_frame(table3, sr.OUT / "table3_costs.parquet", index=False)

    # mechanism: pooled regressions and quintile sorts
    regs = []
    for px_name, ch in chains.items():
        for uni in ("all", "liquid"):
            sub = ch if uni == "all" else ch[ch.liquid]
            r = sr.regressions(sub); r.insert(0, "universe", uni); r.insert(0, "prices", px_name); regs.append(r)
    regs = pd.concat(regs, ignore_index=True)
    write_frame(regs, sr.OUT / "regressions.parquet", index=False)
    qs = []
    for px_name, ch in chains.items():
        for uni in ("all", "liquid"):
            sub = ch if uni == "all" else ch[ch.liquid]
            for skip in (0, 1):
                q = sr.quintiles(sub, "norm_20", skip=skip)
                q.insert(0, "skip", skip); q.insert(0, "universe", uni); q.insert(0, "prices", px_name)
                qs.append(q.reset_index(names="bin"))
    qs = pd.concat(qs, ignore_index=True)
    write_frame(qs, sr.OUT / "quintiles.parquet", index=False)

    # bootstrap CIs for the headline Sharpes (close prices, all straddles)
    boot = []
    for px_name in ("close", "vwap"):
        for skip in (0, 1):
            for uni in ("all", "liquid"):
                port = eq[(px_name, skip, uni)]
                for n in ("Long Only", "TSMR", "TSMOM", "MACDMR", "TSHestonMR(1)"):
                    lo, hi = sr.block_bootstrap_sharpe(port[n])
                    boot.append({"prices": px_name, "skip": skip, "universe": uni, "strategy": n,
                                 "Sharpe": sr.metrics(port[n])["Sharpe"], "ci_lo": lo, "ci_hi": hi})
                diff = port["TSMR"] - port["Long Only"]
                lo, hi = sr.block_bootstrap_sharpe(diff)
                boot.append({"prices": px_name, "skip": skip, "universe": uni, "strategy": "TSMR - Long Only",
                             "Sharpe": sr.metrics(diff)["Sharpe"], "ci_lo": lo, "ci_hi": hi})
    boot = pd.DataFrame(boot)
    write_frame(boot, sr.OUT / "bootstrap.parquet", index=False)

    # ------------------------------------------------------------------ print
    cols = ["E[R]", "Vol", "MDD", "Sharpe", "Sortino", "Calmar", "HitRate", "AvgP/AvgL", "Days"]
    for skip in (0, 1):
        print(f"\n=== Table 1 analogue — raw signals, close prices, all straddles, skip={skip} ===")
        t = table1[(table1.prices == "close") & (table1.skip == skip) & (table1.universe == "all")].set_index("strategy")[cols]
        print(t.to_string())
    print("\n=== Sharpe by variant (raw) ===")
    piv = table1.pivot_table(index="strategy", columns=["prices", "universe", "skip"], values="Sharpe").loc[NAMES]
    print(piv.to_string())
    print("\n=== Table 3 analogue — Sharpe vs cost (bps of premium notional traded), close ===")
    for uni in ("all", "liquid"):
        for skip in (0, 1):
            print(f"universe={uni} skip={skip}")
            print(table3[(table3.skip == skip) & (table3.universe == uni)].pivot(index="strategy", columns="cost_bps", values="Sharpe").loc[["Long Only", "TSMR", "TSMOM", "MACDMR", "TSHestonMR(1)"]].to_string())
    print("\n=== Mechanism regressions: next-day vol-scaled return on trailing normalised return (cluster-by-date t) ===")
    print(regs.pivot_table(index=["prices", "universe", "x"], columns="skip", values=["beta", "t", "n"]).to_string())
    print("\n=== Quintiles of trailing 20-day normalised return -> mean next-day vol-scaled return (bp/day) ===")
    print(qs.pivot_table(index=["prices", "universe", "bin"], columns="skip", values=["mean_daily_bp", "t"]).to_string())
    print("\n=== Block-bootstrap 95% CI on Sharpe ===")
    print(boot.to_string(index=False))
    print(f"\ndone in {time.time()-t0:.0f}s -> {sr.OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
