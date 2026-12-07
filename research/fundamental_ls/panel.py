"""From first-filed XBRL facts to a point-in-time monthly panel.

Four steps, each a pure function on frames:

``standardise``
    Map filer-specific concept names onto a fixed set of line items. Resolution
    is **per period**: for each (filer, item, period) the highest-priority
    concept that reports it wins, so a filer that moved from ``SalesRevenueNet``
    to the ASC 606 concept in 2018 keeps a continuous series.
``quarterlise``
    10-Qs report cash flows year-to-date only and no filing reports a
    standalone Q4, so quarters are differenced out of the cumulatives:
    Q2 = H1 − Q1, Q3 = 9M − H1, Q4 = FY − 9M. A derived quarter becomes public
    when the later of its two inputs was filed.
``ttm``
    Trailing four consecutive quarters, never three annualised.
``build_panel``
    At each month-end, for each symbol, the latest value of every item whose
    filing date is on or before that month-end — a backward ``merge_asof`` on
    ``filed``, after a frontier filter so a late amendment of an old period
    cannot overwrite a newer one.
"""
from __future__ import annotations

import logging
from datetime import date

import numpy as np
import pandas as pd

from .edgar import REPORT_FORMS
from .prices import cumulative_split_factor

log = logging.getLogger(__name__)

# -- line items ---------------------------------------------------------------

ITEMS_FLOW: dict[str, tuple[str, ...]] = {
    "revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
                "SalesRevenueGoodsNet", "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"),
    "cogs": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices",
             "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"),
    "gross_profit": ("GrossProfit",),
    "sga": ("SellingGeneralAndAdministrativeExpense",),
    "rnd": ("ResearchAndDevelopmentExpense",
            "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"),
    "operating_income": ("OperatingIncomeLoss",),
    "pretax_income": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ),
    "interest_expense": ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                         "InterestAndDebtExpense"),
    "income_tax": ("IncomeTaxExpenseBenefit",),
    "net_income": ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic",
                   "IncomeLossFromContinuingOperations"),
    "eps_diluted": ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"),
    "shares_diluted_wavg": ("WeightedAverageNumberOfDilutedSharesOutstanding",
                            "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"),
    "da": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
           "DepreciationAmortizationAndAccretionNet", "Depreciation"),
    "sbc": ("ShareBasedCompensation",),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "dividends": ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends"),
    "buybacks": ("PaymentsForRepurchaseOfCommonStock",),
    "equity_issued": ("ProceedsFromIssuanceOfCommonStock", "ProceedsFromIssuanceOrSaleOfEquity"),
    "cfi": ("NetCashProvidedByUsedInInvestingActivities",),
    "cff": ("NetCashProvidedByUsedInFinancingActivities",),
}

ITEMS_INSTANT: dict[str, tuple[str, ...]] = {
    "total_assets": ("Assets",),
    "current_assets": ("AssetsCurrent",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"),
    "st_investments": ("ShortTermInvestments", "MarketableSecuritiesCurrent",
                       "AvailableForSaleSecuritiesCurrent"),
    "receivables": ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent"),
    "inventory": ("InventoryNet",),
    "ppe_net": ("PropertyPlantAndEquipmentNet",),
    "goodwill": ("Goodwill",),
    "intangibles": ("IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"),
    "total_liabilities": ("Liabilities",),
    "liabilities_and_equity": ("LiabilitiesAndStockholdersEquity",),
    "current_liabilities": ("LiabilitiesCurrent",),
    "debt_current": ("DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
    "debt_long": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligationsNoncurrent",
                  "LongTermDebtAndCapitalLeaseObligations", "LongTermDebt"),
    "taxes_payable": ("AccruedIncomeTaxesCurrent", "TaxesPayableCurrent"),
    "equity": ("StockholdersEquity",),
    "equity_incl_nci": ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
                        "StockholdersEquity"),
    "preferred": ("PreferredStockValue",),
    "minority_interest": ("MinorityInterest",),
    "retained_earnings": ("RetainedEarningsAccumulatedDeficit",),
    "shares_outstanding": ("dei:EntityCommonStockSharesOutstanding", "CommonStockSharesOutstanding",
                           "CommonStockSharesIssued"),
}

#: Summed only for periods where the item's own total is absent.
ADDITIVE: dict[str, tuple[str, ...]] = {
    "sga": ("SellingAndMarketingExpense", "GeneralAndAdministrativeExpense"),
    "debt_current": ("LongTermDebtCurrent", "ShortTermBorrowings", "CommercialPaper"),
}
#: item -> (minuend, subtrahend), computed where the item itself is absent.
DERIVED_SUB: dict[str, tuple[str, str]] = {
    "gross_profit": ("revenue", "cogs"),
    "total_liabilities": ("liabilities_and_equity", "equity_incl_nci"),
}
ITEM_UNITS = {"eps_diluted": "USD/shares", "shares_diluted_wavg": "shares",
              "shares_outstanding": "shares"}
TTM_MEAN = frozenset({"shares_diluted_wavg"})
LAG_ITEMS = ("total_assets", "equity", "shares_outstanding")

#: Duration bands in days, wide enough for 52/53-week fiscal calendars.
BANDS = {"Q": (80, 100), "H": (170, 190), "9M": (260, 285), "FY": (350, 380)}
POSITION = {"Q": 1, "H": 2, "9M": 3, "FY": 4}
#: Consecutive quarter ends are this far apart.
GAP_MIN, GAP_MAX = 80, 100
LAG_DAYS, LAG_TOLERANCE = 365, 20

RECENT_FILING_DAYS = 456
#: Sectors whose statements do not read like an operating company's — bank
#: leverage, REIT payout rules, regulated utility returns — and the names with
#: no sector at all. Decided 2026-10-20; `in_model` carries it.
EXCLUDED_SECTORS = ("Financials", "Real Estate", "Utilities")
MIN_MARKET_CAP = 3e8
MIN_PRICE = 5.0
MIN_DOLLAR_VOLUME = 2e6

QUARTER_COLUMNS = ["cik", "item", "period_start", "period_end", "value", "filed",
                   "derived", "inputs", "form", "concept"]


def whitelist() -> set[str]:
    """Every concept the panel reads, for :func:`edgar.facts_to_frame`."""
    out: set[str] = set()
    for items in (ITEMS_FLOW, ITEMS_INSTANT, ADDITIVE):
        for concepts in items.values():
            out.update(concepts)
    return out


def unit_for(item: str) -> str:
    return ITEM_UNITS.get(item, "USD")


# -- standardise --------------------------------------------------------------


def _concept_keys(facts: pd.DataFrame) -> pd.Series:
    tax = facts["taxonomy"].astype(str)
    con = facts["concept"].astype(str)
    return pd.Series(np.where(tax == "us-gaap", con, tax + ":" + con), index=facts.index)


def standardise(facts: pd.DataFrame) -> pd.DataFrame:
    """One row per (cik, item, period), resolved per period by concept priority.

    Input is the first-filed long frame. Output columns:
    ``cik, item, kind, start, end, val, filed, form, concept``.
    """
    cols = ["cik", "item", "kind", "start", "end", "val", "filed", "form", "concept"]
    if facts.empty:
        return pd.DataFrame(columns=cols)
    keys = _concept_keys(facts)
    is_flow = facts["start"].notna()
    pieces = []
    for kind, items in (("flow", ITEMS_FLOW), ("instant", ITEMS_INSTANT)):
        for item, concepts in items.items():
            prio = {c: i for i, c in enumerate(concepts)}
            mask = keys.isin(prio) & (facts["unit"] == unit_for(item)) & (is_flow if kind == "flow" else ~is_flow)
            if not mask.any():
                continue
            sel = facts.loc[mask, ["cik", "start", "end", "val", "filed", "form"]].copy()
            sel["concept"] = keys[mask].values
            sel["priority"] = sel["concept"].map(prio)
            sel["item"] = item
            sel["kind"] = kind
            pieces.append(sel)
    if not pieces:
        return pd.DataFrame(columns=cols)
    std = pd.concat(pieces, ignore_index=True)
    # For one period the FIRST-FILED value wins whatever concept carried it: a
    # restated comparative tagged under a higher-priority concept a year later
    # must not replace the number the market saw first. Among rows filed the
    # same day (NetIncomeLoss and ProfitLoss in one 10-K), the concept that
    # covers the most periods for this filer wins, then whitelist priority —
    # so a filer stays on one definition rather than mixing two.
    coverage = std.groupby(["cik", "item", "concept"], sort=False)["end"].transform("size")
    std["n_periods"] = coverage
    std = std.sort_values(["cik", "item", "start", "end", "filed", "n_periods", "priority"],
                          ascending=[True, True, True, True, True, False, True], kind="stable")
    std = std.drop_duplicates(["cik", "item", "start", "end"], keep="first")

    extra = []
    for item, comps in ADDITIVE.items():
        mask = keys.isin(comps) & (facts["unit"] == "USD") & is_flow
        if not mask.any():
            continue
        comp = facts.loc[mask, ["cik", "start", "end", "val", "filed", "form"]]
        agg = (comp.groupby(["cik", "start", "end"], sort=False)
                   .agg(val=("val", "sum"), filed=("filed", "max"), form=("form", "first"))
                   .reset_index())
        agg["item"], agg["kind"], agg["concept"] = item, "flow", "additive"
        extra.append(_anti_join(agg, std[std["item"] == item], ["cik", "start", "end"]))
    for item, (a, b) in DERIVED_SUB.items():
        left = std[std["item"] == a][["cik", "start", "end", "val", "filed", "form"]]
        right = std[std["item"] == b][["cik", "start", "end", "val", "filed"]]
        if left.empty or right.empty:
            continue
        both = left.merge(right, on=["cik", "start", "end"], suffixes=("", "_b"))
        both["val"] = both["val"] - both["val_b"]
        both["filed"] = both[["filed", "filed_b"]].max(axis=1)
        both = both.drop(columns=["val_b", "filed_b"])
        both["item"], both["concept"] = item, "derived"
        both["kind"] = "flow" if a in ITEMS_FLOW else "instant"
        extra.append(_anti_join(both, std[std["item"] == item], ["cik", "start", "end"]))
    # Equity attributable to the parent, for filers that tag only the total
    # including minority interest (AT&T among them): subtract the minority
    # interest where it is reported, else take the total.
    total = std[std["item"] == "equity_incl_nci"][["cik", "start", "end", "val", "filed", "form"]]
    if not total.empty:
        nci = std[std["item"] == "minority_interest"][["cik", "end", "val"]].rename(columns={"val": "nci"})
        eq = total.merge(nci, on=["cik", "end"], how="left")
        eq["val"] = eq["val"] - eq["nci"].fillna(0.0)
        eq = eq.drop(columns="nci")
        eq["item"], eq["kind"], eq["concept"] = "equity", "instant", "derived"
        extra.append(_anti_join(eq, std[std["item"] == "equity"], ["cik", "start", "end"]))
    if extra:
        std = pd.concat([std[cols], *[e[cols] for e in extra if not e.empty]], ignore_index=True)
    return std[cols].sort_values(["cik", "item", "end", "start"]).reset_index(drop=True)


def _anti_join(frame: pd.DataFrame, existing: pd.DataFrame, on: list[str]) -> pd.DataFrame:
    if existing.empty:
        return frame
    marked = frame.merge(existing[on].drop_duplicates(), on=on, how="left", indicator=True)
    return marked[marked["_merge"] == "left_only"].drop(columns="_merge")


# -- quarterlise --------------------------------------------------------------


def band_of(days: pd.Series) -> pd.Series:
    """Q / H / 9M / FY by duration in days; NaN outside every band."""
    out = pd.Series(None, index=days.index, dtype=object)
    for name, (lo, hi) in BANDS.items():
        out[(days >= lo) & (days <= hi)] = name
    return out


def quarterlise(flows: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Standalone quarters plus quarters differenced from year-to-date rows.

    Returns ``(quarters, stats)``. Quarter columns: :data:`QUARTER_COLUMNS`.
    ``filed`` on a derived quarter is the later of its two inputs' filing dates
    — the first day both were public.
    """
    stats = {"rows": 0, "out_of_band": 0, "standalone": 0, "derived": 0, "fallback": 0}
    f = flows[flows["kind"] == "flow"].copy() if "kind" in flows else flows.copy()
    if f.empty:
        return pd.DataFrame(columns=QUARTER_COLUMNS), stats
    stats["rows"] = len(f)
    f["days"] = (f["end"] - f["start"]).dt.days + 1
    f["band"] = band_of(f["days"])
    stats["out_of_band"] = int(f["band"].isna().sum())
    f = f.dropna(subset=["band"])
    f["pos"] = f["band"].map(POSITION).astype(int)
    f = f.sort_values(["cik", "item", "start", "pos", "filed"], kind="stable")
    f = f.drop_duplicates(["cik", "item", "start", "pos"], keep="first")

    standalone = f[f["band"] == "Q"]
    quarters = pd.DataFrame({
        "cik": standalone["cik"], "item": standalone["item"],
        "period_start": standalone["start"], "period_end": standalone["end"],
        "value": standalone["val"], "filed": standalone["filed"], "derived": False,
        "inputs": "Q", "form": standalone["form"], "concept": standalone["concept"],
    })

    cum = f[["cik", "item", "start", "end", "val", "filed", "form", "concept", "pos", "band"]]
    prev = cum[["cik", "item", "start", "pos", "end", "val", "filed", "band", "concept"]].rename(
        columns={"end": "prev_end", "val": "prev_val", "filed": "prev_filed", "band": "prev_band",
                 "concept": "prev_concept"})
    prev = prev.assign(pos=prev["pos"] + 1)
    joined = cum[cum["pos"] >= 2].merge(prev, on=["cik", "item", "start", "pos"], how="left")
    # A cumulative under one concept minus a cumulative under another is not a
    # quarter of anything; treat the previous row as absent.
    cross = joined["prev_val"].notna() & (joined["prev_concept"] != joined["concept"])
    joined.loc[cross, ["prev_val", "prev_end", "prev_filed", "prev_band"]] = [np.nan, pd.NaT, pd.NaT, None]
    have = joined[joined["prev_val"].notna()]
    derived = pd.DataFrame({
        "cik": have["cik"], "item": have["item"],
        "period_start": have["prev_end"] + pd.Timedelta(days=1), "period_end": have["end"],
        "value": have["val"] - have["prev_val"],
        "filed": have[["filed", "prev_filed"]].max(axis=1), "derived": True,
        "inputs": have["band"].astype(str) + "-" + have["prev_band"].astype(str),
        "form": have["form"], "concept": have["concept"],
    })
    fallback = _fallback_from_standalone(joined[joined["prev_val"].isna()], quarters)

    pieces = [p for p in (quarters, derived, fallback) if not p.empty]
    if not pieces:
        return pd.DataFrame(columns=QUARTER_COLUMNS), stats
    out = pd.concat(pieces, ignore_index=True)
    out = out.sort_values(["cik", "item", "period_end", "derived", "filed"], kind="stable")
    out = out.drop_duplicates(["cik", "item", "period_end"], keep="first")
    for col in ("period_start", "period_end", "filed"):
        out[col] = pd.to_datetime(out[col])
    out["derived"] = out["derived"].astype(bool)
    stats["standalone"] = int((~out["derived"]).sum())
    stats["derived"] = int(out["derived"].sum())
    stats["fallback"] = int(out["inputs"].astype(str).str.endswith("sumQ").sum())
    return out[QUARTER_COLUMNS].reset_index(drop=True), stats


def _fallback_from_standalone(missing: pd.DataFrame, quarters: pd.DataFrame) -> pd.DataFrame:
    """Cumulative minus the standalone quarters it spans, when the previous
    cumulative is absent. Rare in practice, so a plain loop."""
    if missing.empty or quarters.empty:
        return pd.DataFrame(columns=QUARTER_COLUMNS)
    by_group = {k: g for k, g in quarters.groupby(["cik", "item"], sort=False)}
    rows = []
    for row in missing.itertuples():
        group = by_group.get((row.cik, row.item))
        if group is None:
            continue
        inside = group[(group["period_start"] >= row.start) & (group["period_end"] < row.end)
                       & (group["concept"] == row.concept)]
        if len(inside) != row.pos - 1 or inside.empty:
            continue
        gap = (row.end - inside["period_end"].max()).days
        if not GAP_MIN <= gap <= GAP_MAX:
            continue
        rows.append({
            "cik": row.cik, "item": row.item,
            "period_start": inside["period_end"].max() + pd.Timedelta(days=1),
            "period_end": row.end, "value": row.val - inside["value"].sum(),
            "filed": max(row.filed, inside["filed"].max()), "derived": True,
            "inputs": f"{row.band}-sumQ", "form": row.form, "concept": row.concept,
        })
    return pd.DataFrame(rows, columns=QUARTER_COLUMNS)


# -- ttm ----------------------------------------------------------------------


def ttm(quarters: pd.DataFrame) -> pd.DataFrame:
    """Trailing four consecutive quarters. Columns ``cik, item, period_end, value, filed, derived``."""
    cols = ["cik", "item", "period_end", "value", "filed", "derived"]
    if quarters.empty:
        return pd.DataFrame(columns=cols)
    q = quarters.sort_values(["cik", "item", "period_end"]).reset_index(drop=True)
    g = q.groupby(["cik", "item"], sort=False)
    ok = pd.Series(True, index=q.index)
    values = [q["value"]]
    fileds = [q["filed"]]
    deriveds = [q["derived"].astype(bool)]
    prev_end = q["period_end"]
    for k in (1, 2, 3):
        end_k = g["period_end"].shift(k)
        gap = (prev_end - end_k).dt.days
        ok &= gap.between(GAP_MIN, GAP_MAX)
        values.append(g["value"].shift(k))
        fileds.append(g["filed"].shift(k))
        deriveds.append(g["derived"].shift(k).astype("boolean").fillna(False).astype(bool))
        prev_end = end_k
    stacked = pd.concat(values, axis=1)
    out = pd.DataFrame({
        "cik": q["cik"], "item": q["item"], "period_end": q["period_end"],
        "value": stacked.sum(axis=1), "filed": pd.concat(fileds, axis=1).max(axis=1),
        "derived": pd.concat(deriveds, axis=1).any(axis=1),
    })
    mean_items = out["item"].isin(TTM_MEAN)
    out.loc[mean_items, "value"] = stacked.loc[mean_items].mean(axis=1)
    return out[ok].reset_index(drop=True)


def instants(std: pd.DataFrame) -> pd.DataFrame:
    """Balance-sheet levels: ``cik, item, period_end, value, filed, form, concept``."""
    cols = ["cik", "item", "period_end", "value", "filed", "form", "concept"]
    if std.empty:
        return pd.DataFrame(columns=cols)
    ins = std[std["kind"] == "instant"]
    out = pd.DataFrame({
        "cik": ins["cik"], "item": ins["item"], "period_end": ins["end"], "value": ins["val"],
        "filed": ins["filed"], "form": ins["form"], "concept": ins["concept"],
    }).sort_values(["cik", "item", "period_end"]).reset_index(drop=True)
    return clean_share_counts(out)


#: A share count that disagrees with its neighbours by this factor is a scale
#: error in the filing (a count tagged in thousands or millions), not a split:
#: no listed company has a 1-for-100 split and reverts next quarter.
SCALE_ERROR_RATIO = 100.0
SCALE_WINDOW = 4


def clean_share_counts(insts: pd.DataFrame, item: str = "shares_outstanding") -> pd.DataFrame:
    """Rescale or drop isolated share counts tagged at the wrong scale.

    Seen in the wild: YUM at 3.67e14 shares for one quarter, EEFT at 5e16. A
    row whose value is off by 100x or more from the median of both the four
    counts before it and the four after it is corrected by the power of 1,000
    that brings it within 1.5x of them, and dropped if none does. A persistent
    change (only the earlier neighbours disagree) is left alone — that is a
    merger, an offering, or a real reverse split.
    """
    mask = insts["item"] == item
    if not mask.any():
        return insts
    s = insts[mask].sort_values(["cik", "period_end"]).copy()
    g = s.groupby("cik", sort=False)["value"]
    before = pd.concat([g.shift(k) for k in range(1, SCALE_WINDOW + 1)], axis=1).median(axis=1)
    after = pd.concat([g.shift(-k) for k in range(1, SCALE_WINDOW + 1)], axis=1).median(axis=1)
    ratio_b = s["value"] / before
    ratio_a = s["value"] / after
    off = lambda r: (r >= SCALE_ERROR_RATIO) | (r <= 1 / SCALE_ERROR_RATIO)       # noqa: E731
    both_off = off(ratio_b) & off(ratio_a)
    # Series that are short or start with the error have only one neighbour side.
    one_sided = (before.isna() & off(ratio_a)) | (after.isna() & off(ratio_b))
    bad = (both_off | one_sided).fillna(False)
    if not bad.any():
        return insts
    ref = pd.concat([before, after], axis=1).mean(axis=1)
    power = np.round(np.log10(s["value"] / ref) / 3) * 3
    rescaled = s["value"] / np.power(10.0, power)
    # A genuine scale error is off by an exact power of 1,000, so the rescaled
    # value lands close to its neighbours; anything looser is dropped.
    fits = ((rescaled / ref).between(1 / 1.5, 1.5)).fillna(False)
    fix = bad & fits
    drop = bad & ~fits
    s.loc[fix, "value"] = rescaled[fix]
    s.loc[fix, "concept"] = s.loc[fix, "concept"].astype(str) + ":rescaled"
    log.info("share counts: %d rescaled, %d dropped as scale errors", int(fix.sum()), int(drop.sum()))
    s = s[~drop]
    return pd.concat([insts[~mask], s], ignore_index=True).sort_values(["cik", "item", "period_end"]) \
             .reset_index(drop=True)


def with_lag4q(rows: pd.DataFrame) -> pd.DataFrame:
    """Attach the value from four quarters earlier to each row.

    Adds ``value_lag4q, period_end_lag4q, filed_lag4q`` and ``avail`` = the
    later of the two filing dates, which is when the pair became usable.
    """
    if rows.empty:
        return rows.assign(value_lag4q=np.nan, period_end_lag4q=pd.NaT, filed_lag4q=pd.NaT,
                           avail=rows["filed"] if "filed" in rows else pd.NaT)
    cur = rows.copy()
    cur["period_end"] = _ns(cur["period_end"])
    cur = cur.sort_values("period_end").reset_index(drop=True)
    lag = cur[["cik", "item", "period_end", "value", "filed"]].rename(columns={
        "period_end": "period_end_lag4q", "value": "value_lag4q", "filed": "filed_lag4q"})
    lag["key"] = lag["period_end_lag4q"] + pd.Timedelta(days=LAG_DAYS)
    lag = lag.sort_values("key").reset_index(drop=True)
    out = pd.merge_asof(cur, lag, left_on="period_end", right_on="key", by=["cik", "item"],
                        tolerance=pd.Timedelta(days=LAG_TOLERANCE), direction="nearest")
    out["avail"] = out[["filed", "filed_lag4q"]].max(axis=1)
    return out.drop(columns="key")


# -- as-of --------------------------------------------------------------------


def _ns(series: pd.Series) -> pd.Series:
    """Nanosecond, tz-naive datetimes: parquet round-trips and parsed strings
    otherwise disagree on resolution and merge_asof refuses to join them."""
    s = pd.to_datetime(series)
    if getattr(s.dt, "tz", None) is not None:
        s = s.dt.tz_localize(None)
    return s.astype("datetime64[ns]")


def frontier(rows: pd.DataFrame, *, avail: str = "filed") -> pd.DataFrame:
    """Rows that advanced the latest-known period when they were filed.

    An amendment of an old period filed after a newer period is already public
    must never become "the latest value"; dropping it here keeps the as-of join
    monotone in period.
    """
    if rows.empty:
        return rows
    r = rows.sort_values(["cik", "item", avail, "period_end"], kind="stable")
    running = r.groupby(["cik", "item"], sort=False)["period_end"].cummax()
    return r[r["period_end"] >= running]


def as_of(left: pd.DataFrame, rows: pd.DataFrame, columns: dict[str, str], *,
          avail: str = "filed") -> pd.DataFrame:
    """Backward as-of join of ``rows`` onto ``left`` by ``cik`` on ``month_end >= avail``.

    ``columns`` maps row columns to the names they take in ``left``.
    """
    left = left.copy()
    left["month_end"] = _ns(left["month_end"])
    left = left.sort_values("month_end", kind="stable")
    if rows.empty:
        for new in columns.values():
            left[new] = np.nan
        return left
    r = rows[["cik", avail, *columns]].copy()
    r[avail] = _ns(r[avail])
    r = r.sort_values(avail, kind="stable").rename(columns=columns)
    r["cik"] = r["cik"].astype("int64")
    merged = pd.merge_asof(left, r, left_on="month_end", right_on=avail, by="cik",
                           direction="backward")
    return merged.drop(columns=[avail]) if avail not in columns.values() else merged


# -- the panel ----------------------------------------------------------------

ID_COLUMNS = ["cik", "sec_name", "exchange", "status", "sic", "ff12", "gics_sector", "gics_source",
              "match_method", "has_usgaap", "symbol_reused"]


def build_panel(
    prices_monthly: pd.DataFrame, universe: pd.DataFrame, quarters: pd.DataFrame,
    ttms: pd.DataFrame, insts: pd.DataFrame, splits: pd.DataFrame, filings: pd.DataFrame,
    *, today: str | date | None = None,
) -> pd.DataFrame:
    """The point-in-time monthly panel, indexed by ``(month_end, symbol)``."""
    today = pd.Timestamp(today or date.today())
    pm = prices_monthly.reset_index()
    uni = universe[["symbol", *[c for c in ID_COLUMNS if c in universe]]].drop_duplicates("symbol")
    left = pm.merge(uni, on="symbol", how="left")
    for col in ID_COLUMNS:
        if col not in left:
            left[col] = None
    left["has_cik"] = left["cik"].notna()
    left["has_price"] = True
    left["is_financial"] = left["ff12"].eq(11)

    body = left[left["has_cik"]].copy()
    body["cik"] = body["cik"].astype("int64")
    body = body.sort_values("month_end", kind="stable")

    for item in ITEMS_FLOW:
        q = frontier(quarters[quarters["item"] == item])
        names = {"value": f"{item}_q"}
        if item == "net_income":
            names.update(period_end="period_end_latest", derived="derived_any")
            q = q.assign(filed_latest=q["filed"])
            names["filed_latest"] = "filed_latest"
        body = as_of(body, q, names)
        body = as_of(body, frontier(ttms[ttms["item"] == item]), {"value": f"{item}_ttm"})
    for item in ITEMS_INSTANT:
        ins = frontier(insts[insts["item"] == item])
        names = {"value": item}
        if item == "shares_outstanding":
            names["period_end"] = "shares_basis_date"
        body = as_of(body, ins, names)
    for item in LAG_ITEMS:
        lag = frontier(with_lag4q(insts[insts["item"] == item]), avail="avail")
        names = {"value_lag4q": f"{item}_lag4q"}
        if item == "shares_outstanding":
            names["period_end_lag4q"] = "shares_lag4q_basis_date"
        body = as_of(body, lag, names, avail="avail")

    # Share counts on the price's split basis, and market cap.
    sym = body["symbol"].to_numpy()
    f_now = cumulative_split_factor(splits, sym, body["month_end"])
    basis = body["shares_basis_date"].fillna(body["month_end"])
    f_basis = cumulative_split_factor(splits, sym, basis)
    body["shares_reported"] = body["shares_outstanding"]
    body["shares_outstanding"] = body["shares_reported"] * f_now / f_basis
    f_today = cumulative_split_factor(splits, sym, pd.Series(today, index=body.index))
    body["cum_split_adj"] = f_today / f_now
    lag_basis = body["shares_lag4q_basis_date"].fillna(body["month_end"])
    f_lag = cumulative_split_factor(splits, sym, lag_basis)
    body["shares_outstanding_lag4q"] = body["shares_outstanding_lag4q"] * f_now / f_lag
    body["market_cap"] = body["price"] * body["shares_outstanding"]

    reports = filings[filings["form"].isin(REPORT_FORMS)].copy()
    reports["last_report_filed"] = reports["filed"]
    body = as_of(body, reports, {"last_report_filed": "last_report_filed"})
    body["has_recent_filing"] = (
        (body["month_end"] - body["last_report_filed"]).dt.days <= RECENT_FILING_DAYS
    ).fillna(False)

    body["filed_lag_days"] = (body["month_end"] - body["filed_latest"]).dt.days
    body["period_lag_days"] = (body["month_end"] - body["period_end_latest"]).dt.days
    item_cols = [f"{i}_q" for i in ITEMS_FLOW] + [f"{i}_ttm" for i in ITEMS_FLOW] + list(ITEMS_INSTANT)
    body["n_items"] = body[item_cols].notna().sum(axis=1)

    rest = left[~left["has_cik"]].copy()
    panel = pd.concat([body, rest], ignore_index=True)
    for col in ("has_recent_filing", "derived_any", "symbol_reused", "has_usgaap", "is_financial"):
        panel[col] = panel[col].astype("boolean").fillna(False).astype(bool)

    dv = panel["dollar_volume_63d"].fillna(-1.0)
    panel["primary_symbol"] = False
    with_cik = panel["has_cik"]
    if with_cik.any():
        best = dv[with_cik].groupby([panel.loc[with_cik, "cik"], panel.loc[with_cik, "month_end"]]).idxmax()
        panel.loc[best.values, "primary_symbol"] = True

    panel["size_ok"] = panel["market_cap"].ge(MIN_MARKET_CAP).fillna(False)
    panel["price_ok"] = panel["price"].ge(MIN_PRICE).fillna(False)
    panel["liquid_ok"] = panel["dollar_volume_63d"].ge(MIN_DOLLAR_VOLUME).fillna(False)
    panel["is_member"] = (panel["has_price"] & panel["has_cik"] & panel["has_recent_filing"]
                          & panel["size_ok"] & panel["price_ok"] & panel["liquid_ok"])
    sector = panel["gics_sector"] if "gics_sector" in panel else pd.Series(None, index=panel.index)
    panel["in_model"] = panel["is_member"] & sector.notna() & ~sector.isin(EXCLUDED_SECTORS)
    panel["cik"] = panel["cik"].astype("Int64")
    return panel.set_index(["month_end", "symbol"]).sort_index()
