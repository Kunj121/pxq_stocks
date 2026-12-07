"""Assemble the results page: inject out/tqqq_csp artefacts into template.html."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "out" / "tqqq_csp"
PAGE_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
sys.path.insert(0, str(HERE))
from engine import load_inputs  # noqa: E402


def weekly(s: pd.Series) -> dict:
    w = s.resample("W-FRI").last().dropna()
    w = pd.concat([s.iloc[:1], w, s.iloc[-1:]])
    w = w[~w.index.duplicated()]
    return {"t": [d.strftime("%Y-%m-%d") for d in w.index], "v": [round(float(x), 2) for x in w.values]}


def main() -> int:
    S = json.loads((OUT / "summary.json").read_text())
    df = load_inputs()
    real_start, end = S["real_start"], S["end"]

    def bh(col, start):
        s = df.loc[start:end, col].dropna()
        return 15_000 * s / s.iloc[0]

    real_eq = {
        "rules": weekly(pd.read_parquet(OUT / "equity_real_rules_15k.parquet").equity),
        "wheel": weekly(pd.read_parquet(OUT / "equity_real_wheel_15k.parquet").equity),
        "unfiltered": weekly(pd.read_parquet(OUT / "equity_real_unfiltered_fractional.parquet").equity),
        "TQQQ": weekly(bh("c", real_start)), "QQQ": weekly(bh("qqq", real_start)),
    }
    proxy_eq = {
        "rules": weekly(pd.read_parquet(OUT / "equity_proxy_rules.parquet").equity),
        "wheel": weekly(pd.read_parquet(OUT / "equity_proxy_wheel.parquet").equity),
        "unfiltered": weekly(pd.read_parquet(OUT / "equity_proxy_unfiltered.parquet").equity),
        "TQQQ": weekly(bh("c", "2016-01-04")), "QQQ": weekly(bh("qqq", "2016-01-04")),
    }
    tr = pd.read_parquet(OUT / "trades_real_rules_15k.parquet")
    tr = tr[tr.occ != "shares"].sort_values("entry")
    ledger = [{"entry": r.entry.strftime("%Y-%m-%d"), "exit": r.exit.strftime("%Y-%m-%d"), "expiry": r.expiry.strftime("%Y-%m-%d"),
               "strike": float(r.strike), "n": float(r.n), "sale": round(float(r.sale), 2), "exit_price": round(float(r.exit_price), 2),
               "pnl": round(float(r.pnl), 2), "how": r.how, "moneyness": round(float(r.moneyness), 3), "iv": round(float(r.iv_entry), 3) if pd.notna(r.iv_entry) else None,
               "days": int(r.days), "spot_in": round(float(r.spot_entry), 2), "spot_out": round(float(r.spot_exit), 2)} for r in tr.itertuples()]
    iv = pd.read_parquet(ROOT / "data" / "tqqq_csp" / "iv_daily.parquet").dropna(subset=["iv_atm"])
    b, a = np.polyfit(iv.vix, iv.iv_atm, 1)
    sel = iv.dropna(subset=["iv_sel"])
    b2, a2 = np.polyfit(sel.vix, sel.iv_sel, 1)
    calib = {"atm": {"a": round(a, 3), "b": round(b, 2), "r2": round(1 - (iv.iv_atm - (a + b * iv.vix)).var() / iv.iv_atm.var(), 3), "n": int(len(iv))},
             "sel": {"a": round(a2, 3), "b": round(b2, 2), "r2": round(1 - (sel.iv_sel - (a2 + b2 * sel.vix)).var() / sel.iv_sel.var(), 3), "n": int(len(sel))},
             "iv_median": round(float(iv.iv_atm.median()), 3), "share_above_50": round(float((iv.iv_atm > .5).mean()), 3),
             "moneyness_median": round(float(sel.money_sel.median()), 3), "yield_median": round(float(sel.yield_sel.median()), 4)}
    d = df.loc[real_start:end]
    filters = {"days": int(len(d)), "green": int(d.green.sum()), "rsi": int((d.rsi < 50).sum()), "red": int(d.red.sum()),
               "no_earn": int((~d.earn_week).sum()), "all_four": int((d.green & (d.rsi < 50) & d.red & ~d.earn_week).sum())}
    dp = df.loc["2016-01-04":end]
    filters_proxy = {"days": int(len(dp)), "all_four": int((dp.green & (dp.rsi < 50) & dp.red & ~dp.earn_week).sum()), "earn_weeks_share": round(float(dp.earn_week.mean()), 3)}
    data = {"summary": S, "real_eq": real_eq, "proxy_eq": proxy_eq, "ledger": ledger, "calib": calib, "filters": filters, "filters_proxy": filters_proxy,
            "spot_now": round(float(df.raw.iloc[-1]), 2), "spot_date": df.index[-1].strftime("%Y-%m-%d")}
    tpl = (HERE / "template.html").read_text()
    html = tpl.replace("__DATA__", json.dumps(data, separators=(",", ":")))
    out = PAGE_DIR / "tqqq_put_rules.html"
    out.write_text(html)
    print(f"wrote {out} ({len(html) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
