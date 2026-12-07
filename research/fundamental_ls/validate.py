"""The checks that make the panel trustworthy, each a function on frames.

(a) no look-ahead, (b) reconcile against the vendor annuals the per-ticker
engine already holds, (c) quarters sum to the fiscal year, (d) coverage by
year, (e) share-count jumps explained by the split table, (f) frames spot
check, (g) no duplicates. ``run_all`` prints the summary and writes the
detail tables under ``out/fundamental_ls/``.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from backtest.writers import write_frame

from . import OUT
from .edgar import EdgarClient
from .panel import ITEMS_FLOW, ITEMS_INSTANT, _ns, band_of
from .universe import closest_names  # noqa: F401  (re-exported for the review file)

log = logging.getLogger(__name__)

NICE_RATIOS = (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50, 100)
JUMP_THRESHOLD = 1.5
VENDOR_TOLERANCE = 1e6


# (a) --------------------------------------------------------------------------

def no_lookahead(panel: pd.DataFrame, quarters: pd.DataFrame) -> dict:
    """Nothing in the panel is visible before it was filed."""
    month_end = panel.index.get_level_values("month_end")
    late = panel["filed_latest"].notna() & (panel["filed_latest"] > month_end)
    before_period = quarters["filed"] < quarters["period_end"]
    return {"panel_rows_filed_after_month_end": int(late.sum()),
            "quarters_filed_before_period_end": int(before_period.sum()),
            "ok": bool(late.sum() == 0 and before_period.sum() == 0)}


# (b) --------------------------------------------------------------------------

def reconcile_vendor(std: pd.DataFrame, ticker: str, cik: int,
                     items: tuple[str, ...] = ("net_income", "revenue")) -> dict:
    """Fiscal-year SEC values vs the Robinhood annuals in data/fundamentals/<T>/.

    The same $1M tolerance as ``research.fundamentals.sources.validate``.
    Returns ``ok=None`` when the vendor file is absent.
    """
    from research.fundamentals import sources as S

    vendor = S.financials(ticker, "annual")
    out = {"ticker": ticker, "cik": int(cik), "checked": 0, "mismatches": [], "ok": None}
    if vendor.empty:
        out["reason"] = "no vendor annual file"
        return out
    fy = std[(std["cik"] == cik) & (std["kind"] == "flow")].copy()
    fy["band"] = band_of((fy["end"] - fy["start"]).dt.days + 1)
    fy = fy[fy["band"] == "FY"]
    for item in items:
        col = {"net_income": "net_income", "revenue": "revenue"}[item]
        sec = fy[fy["item"] == item].set_index("end")["val"]
        for row in vendor.itertuples():
            end = pd.Timestamp(row.period_end_date)
            near = sec[(sec.index >= end - pd.Timedelta(days=5)) & (sec.index <= end + pd.Timedelta(days=5))]
            if near.empty or pd.isna(getattr(row, col)):
                continue
            out["checked"] += 1
            delta = float(near.iloc[0]) - float(getattr(row, col))
            if abs(delta) > VENDOR_TOLERANCE:
                out["mismatches"].append({"item": item, "period_end": str(end.date()),
                                          "sec": float(near.iloc[0]), "vendor": float(getattr(row, col)),
                                          "delta": delta})
    out["ok"] = (not out["mismatches"]) if out["checked"] else None
    return out


# (c) --------------------------------------------------------------------------

#: Per-share and weighted-average items do not sum across quarters.
NON_ADDITIVE = frozenset({"eps_diluted", "shares_diluted_wavg"})


def quarter_identity(quarters: pd.DataFrame, std: pd.DataFrame,
                     *, rel_tol: float = 0.005, abs_tol: float = 1e6) -> tuple[pd.DataFrame, dict]:
    """Σ(Q1..Q4) equals the fiscal-year row, within rounding.

    A residual handful of violations is expected: when a filer restates an
    earlier quarter inside the year, the first-filed standalone quarters no
    longer sum to the first-filed year-to-date row. That is point-in-time
    working as intended; the check is for parse errors, which are large and
    many.
    """
    quarters = quarters[~quarters["item"].isin(NON_ADDITIVE)]
    fy = std[(std["kind"] == "flow") & ~std["item"].isin(NON_ADDITIVE)].copy()
    fy["band"] = band_of((fy["end"] - fy["start"]).dt.days + 1)
    fy = fy[fy["band"] == "FY"][["cik", "item", "start", "end", "val"]]
    if fy.empty or quarters.empty:
        return pd.DataFrame(), {"years_checked": 0, "violations": 0, "ok": True}
    q = quarters[["cik", "item", "period_start", "period_end", "value"]].copy()
    q["period_end"], q["period_start"] = _ns(q["period_end"]), _ns(q["period_start"])
    q = q.sort_values("period_end")
    fy["start"], fy["end"] = _ns(fy["start"]), _ns(fy["end"])
    fy_sorted = fy.sort_values("end").rename(columns={"end": "fy_end", "start": "fy_start", "val": "fy_val"})
    labelled = pd.merge_asof(q, fy_sorted, left_on="period_end", right_on="fy_end",
                             by=["cik", "item"], direction="forward",
                             tolerance=pd.Timedelta(days=370))
    labelled = labelled[(labelled["fy_end"].notna()) & (labelled["period_start"] >= labelled["fy_start"])]
    sums = (labelled.groupby(["cik", "item", "fy_end"])
                    .agg(n=("value", "size"), q_sum=("value", "sum"), fy_val=("fy_val", "first"))
                    .reset_index())
    full = sums[sums["n"] == 4].copy()
    full["diff"] = full["q_sum"] - full["fy_val"]
    full["tol"] = np.maximum(abs_tol, rel_tol * full["fy_val"].abs())
    bad = full[full["diff"].abs() > full["tol"]]
    return bad.reset_index(drop=True), {"years_checked": int(len(full)), "violations": int(len(bad)),
                                        "ok": bool(len(bad) == 0)}


# (d) --------------------------------------------------------------------------

def coverage_by_year(panel: pd.DataFrame) -> pd.DataFrame:
    """At each December month-end: filers and members with the core items."""
    core = ["revenue_ttm", "net_income_ttm", "total_assets", "cfo_ttm"]
    me = panel.index.get_level_values("month_end")
    dec = panel[me.month == 12]
    rows = []
    for year, g in dec.groupby(dec.index.get_level_values("month_end").year):
        members = g[g["is_member"]]
        rows.append({
            "year": int(year), "symbols_priced": int(len(g)), "with_cik": int(g["has_cik"].sum()),
            "members": int(len(members)),
            "members_with_core": int(members[core].notna().all(axis=1).sum()),
            **{f"with_{c}": int(g[c].notna().sum()) for c in core},
        })
    return pd.DataFrame(rows)


# (e) --------------------------------------------------------------------------

def share_jumps(panel: pd.DataFrame, splits: pd.DataFrame) -> pd.DataFrame:
    """Month-over-month share-count jumps past 1.5x, and whether a split explains them."""
    s = panel["shares_outstanding"].reset_index().sort_values(["symbol", "month_end"])
    s["prev"] = s.groupby("symbol")["shares_outstanding"].shift(1)
    s["prev_month_end"] = s.groupby("symbol")["month_end"].shift(1)
    s["ratio"] = s["shares_outstanding"] / s["prev"]
    jumps = s[(s["ratio"] > JUMP_THRESHOLD) | (s["ratio"] < 1 / JUMP_THRESHOLD)].copy()
    if jumps.empty:
        return pd.DataFrame(columns=["symbol", "month_end", "prev", "shares_outstanding", "ratio",
                                     "snapped", "split_in_month", "explained"])
    forward = np.where(jumps["ratio"] > 1, jumps["ratio"], 1 / jumps["ratio"])
    jumps["snapped"] = [min(NICE_RATIOS, key=lambda r: abs(r - f)) for f in forward]
    explained = []
    for row in jumps.itertuples():
        if splits is None or splits.empty:
            explained.append(False)
            continue
        hit = splits[(splits["symbol"] == row.symbol) & (splits["ex_date"] > row.prev_month_end)
                     & (splits["ex_date"] <= row.month_end)]
        explained.append(bool(len(hit)))
    jumps["split_in_month"] = explained
    jumps["explained"] = jumps["split_in_month"]
    return jumps.reset_index(drop=True)


# (f) --------------------------------------------------------------------------

def frames_spot_check(edgar: EdgarClient, insts: pd.DataFrame, ciks: set[int],
                      periods: tuple[str, ...] = ("CY2019Q4I", "CY2023Q4I")) -> pd.DataFrame:
    """Our ``total_assets`` instants vs the frames API filer set at two dates."""
    rows = []
    ours = insts[insts["item"] == "total_assets"]
    for period in periods:
        frame = edgar.frame("Assets", period)
        theirs = set(frame["cik"].astype(int)) & ciks
        end = pd.to_datetime(frame["end"]).mode()
        end = end.iloc[0] if len(end) else pd.NaT
        mine = set(ours[(ours["period_end"] >= end - pd.Timedelta(days=45))
                        & (ours["period_end"] <= end + pd.Timedelta(days=45))]["cik"].astype(int)) & ciks \
            if pd.notna(end) else set()
        rows.append({"period": period, "frame_end": end, "frame_filers_in_universe": len(theirs),
                     "ours": len(mine), "overlap": len(theirs & mine),
                     "ours_not_in_frame": len(mine - theirs), "frame_not_ours": len(theirs - mine)})
    return pd.DataFrame(rows)


# (g) --------------------------------------------------------------------------

def duplicates(quarters: pd.DataFrame, panel: pd.DataFrame) -> dict:
    dup_q = int(quarters.duplicated(["cik", "item", "period_end"]).sum()) if not quarters.empty else 0
    dup_p = int(panel.index.duplicated().sum())
    body = panel[panel["has_cik"] & panel["primary_symbol"]].reset_index()
    multi = int(body.duplicated(["cik", "month_end"]).sum()) if not body.empty else 0
    return {"duplicate_quarters": dup_q, "duplicate_panel_rows": dup_p,
            "multiple_primary_symbols": multi, "ok": dup_q == 0 and dup_p == 0 and multi == 0}


# -- driver -------------------------------------------------------------------

def run_all(panel: pd.DataFrame, quarters: pd.DataFrame, std: pd.DataFrame, insts: pd.DataFrame,
            splits: pd.DataFrame, universe: pd.DataFrame, *, edgar: EdgarClient | None = None,
            out_dir: Path | None = None, vendor_tickers: dict[str, int] | None = None) -> dict:
    out_dir = Path(out_dir or OUT)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict = {}

    summary["lookahead"] = no_lookahead(panel, quarters)
    summary["vendor"] = {}
    for ticker, cik in (vendor_tickers or {}).items():
        summary["vendor"][ticker] = reconcile_vendor(std, ticker, cik)
    bad, ident = quarter_identity(quarters, std)
    write_frame(bad, out_dir / "quarter_identity.parquet", index=False)
    summary["quarter_identity"] = ident
    cov = coverage_by_year(panel)
    write_frame(cov, out_dir / "coverage.parquet", index=False)
    summary["coverage"] = cov.to_dict("records")
    jumps = share_jumps(panel, splits)
    write_frame(jumps, out_dir / "share_jumps.parquet", index=False)
    summary["share_jumps"] = {"jumps": int(len(jumps)),
                              "unexplained": int((~jumps["explained"]).sum()) if len(jumps) else 0}
    if edgar is not None:
        ciks = set(universe["cik"].dropna().astype(int))
        frames = frames_spot_check(edgar, insts, ciks)
        write_frame(frames, out_dir / "frames_check.parquet", index=False)
        summary["frames"] = frames.to_dict("records")
    summary["duplicates"] = duplicates(quarters, panel)

    (out_dir / "validate_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    _print(summary)
    return summary


def _print(summary: dict) -> None:
    la = summary["lookahead"]
    print(f"(a) look-ahead: {'OK' if la['ok'] else 'FAIL'} — "
          f"{la['panel_rows_filed_after_month_end']} panel rows, "
          f"{la['quarters_filed_before_period_end']} quarters")
    for t, v in summary["vendor"].items():
        status = "OK" if v["ok"] else ("n/a" if v["ok"] is None else "FAIL")
        print(f"(b) vendor {t}: {status} — {v['checked']} checked, {len(v['mismatches'])} mismatches")
        for m in v["mismatches"][:5]:
            print(f"      {m['item']} {m['period_end']}: sec {m['sec']:.3e} vendor {m['vendor']:.3e}")
    qi = summary["quarter_identity"]
    print(f"(c) quarter identity: {'OK' if qi['ok'] else 'FAIL'} — "
          f"{qi['violations']} of {qi['years_checked']} fiscal years off")
    print("(d) coverage by year:")
    for r in summary["coverage"]:
        print(f"      {r['year']}: {r['symbols_priced']:5d} priced, {r['with_cik']:5d} with CIK, "
              f"{r['members']:5d} members, {r['members_with_core']:5d} with core items")
    sj = summary["share_jumps"]
    print(f"(e) share jumps: {sj['jumps']} jumps, {sj['unexplained']} unexplained by the split table")
    for r in summary.get("frames", []):
        print(f"(f) frames {r['period']}: frame {r['frame_filers_in_universe']}, ours {r['ours']}, "
              f"overlap {r['overlap']}, ours-not-in-frame {r['ours_not_in_frame']}")
    d = summary["duplicates"]
    print(f"(g) duplicates: {'OK' if d['ok'] else 'FAIL'} — quarters {d['duplicate_quarters']}, "
          f"panel {d['duplicate_panel_rows']}, multi-primary {d['multiple_primary_symbols']}")
