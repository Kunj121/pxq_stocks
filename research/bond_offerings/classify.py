"""What the money is for, and what else was happening that week.

Two labels decide whether a deal belongs in the sample and what it means.

Use of proceeds is the economics. "We intend to use the net proceeds for
general corporate purposes, which may include capital expenditures" is a very
different announcement from "to fund the cash consideration for our pending
acquisition of X", and different again from "to repay our outstanding 2026
notes". The first levers the balance sheet to build; the second buys an asset
whose own merits dominate the stock reaction; the third changes nothing about
the firm's assets at all. Prospectuses state which, under a heading of that
name, so there is no need to guess.

Earnings proximity is the confound. A large issuer is in a blackout until it
reports and then comes to market in the days after, so a bond deal and an
earnings print are not independent events -- Meta's October 2025 deal priced the
morning after a print that moved the stock 11%. Any deal inside
``EARNINGS_EXCLUSION`` sessions of a release is flagged, and the headline
results are run on the deals that are clear of one.
"""
from __future__ import annotations

import logging
import re

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

#: Sessions either side of an 8-K Item 2.02 release within which a deal's
#: abnormal return cannot be separated from the earnings reaction.
EARNINGS_EXCLUSION = 5

USE_OF_PROCEEDS = re.compile(r"Use\s+of\s+Proceeds", re.IGNORECASE)

#: How long a passage is taken to be once its heading is found.
PASSAGE_CHARS = 2500

#: What the real section says and a table of contents never does. A prospectus
#: names "Use of Proceeds" in both tables of contents, in the summary, in a
#: cross-reference and over the section itself; the first occurrence is almost
#: always the contents line -- ``Use of Proceeds S-8 Capitalization S-9`` -- and
#: reading 2,500 characters from there yields a list of page numbers. That is
#: why an earlier draft labelled 295 deals ``unknown``, Meta's $30bn among them.
PROCEEDS_PROSE = re.compile(
    r"net\s+proceeds|we\s+intend\s+to\s+use|proceeds\s+(?:from|of)\s+(?:this|the)\s+"
    r"(?:offering|sale)|will\s+be\s+used", re.IGNORECASE)

#: A contents line is followed by where to turn -- ``S-8``, ``4``, ``iv``. The
#: section itself is followed by a sentence. This is the discriminator, rather
#: than how far away the heading is or what words appear nearby, because a
#: cross-reference ("See “Use of Proceeds.”") sits inside prose about proceeds
#: and would pass any test based on surrounding wording.
TOC_PAGE_REFERENCE = re.compile(r"^[\s.\u2026]*(?:S-)?[0-9ivxl]+\b", re.IGNORECASE)

#: Searched inside the use-of-proceeds passage. The category that matches
#: *earliest* wins, because a prospectus states the operative purpose first and
#: then qualifies it. "General corporate purposes, which may include capital
#: expenditures and the repayment of indebtedness" is a general-purpose deal
#: that happens to list two things it might do, whereas "to repay our 3.500%
#: notes due 2026 and for general corporate purposes" is a refinancing. A fixed
#: priority order cannot tell those apart -- whichever of capex and refinancing
#: it ranked higher would mislabel one of them -- but reading order can.
#: The tuple order below is only the tie-break when two categories match at the
#: same position.
PROCEEDS_PATTERNS = (
    ("acquisition", r"acquisition|merger|business combination|pending purchase of"),
    ("refinancing", r"repay|redeem|refinanc|retire|tender offer|commercial paper"),
    ("buyback",     r"repurchase(?:s)? of (?:our )?(?:common )?(?:stock|shares)|"
                    r"share repurchase|return(?:ing)? capital"),
    ("general",     r"general corporate purposes"),
    ("capex",       r"capital expenditure|data cent|infrastructure|property and equipment"),
)

#: Asked of the passage regardless of which label won, because the label is
#: one choice and these are not exclusive.
MENTIONS = {
    "capex": r"capital expenditure|data cent|infrastructure|property and equipment",
    "buyback": r"repurchase(?:s)? of (?:our )?(?:common )?(?:stock|shares)|share repurchase",
    "refi": r"repay|redeem|refinanc|retire|tender offer|commercial paper",
    "acquisition": r"acquisition|merger|business combination",
}


def proceeds_passage(text: str, *, chars: int = PASSAGE_CHARS) -> str:
    """The prose that states the use of proceeds, skipping contents lines.

    Takes the first occurrence of the heading whose following text actually
    reads like a statement of proceeds. Falls back to the cover, which is where
    a term sheet puts it when it says anything at all.
    """
    for match in USE_OF_PROCEEDS.finditer(text):
        passage = text[match.end():match.end() + chars]
        if TOC_PAGE_REFERENCE.match(passage):
            continue
        if PROCEEDS_PROSE.search(passage[:400]):
            return passage
    return text[:6000]


def use_of_proceeds(text: str) -> tuple[str, str, dict[str, bool]]:
    """``(label, evidence, mentions)`` from the prospectus's Use of Proceeds section.

    Falls back to scanning the cover when the section is missing, which happens
    on a term sheet -- an FWP incorporates the supplement rather than repeating
    it.
    """
    passage = proceeds_passage(text)
    mentions = {f"mentions_{k}": bool(re.search(v, passage, re.IGNORECASE))
                for k, v in MENTIONS.items()}
    hits = []
    for rank, (label, pattern) in enumerate(PROCEEDS_PATTERNS):
        found = re.search(pattern, passage, re.IGNORECASE)
        if found:
            hits.append((found.start(), rank, label, found))
    if not hits:
        return "unknown", "", mentions
    _pos, _rank, label, found = min(hits)
    start = max(found.start() - 60, 0)
    return (label,
            re.sub(r"\s+", " ", passage[start:found.end() + 120]).strip(),
            mentions)


def label_proceeds(deals: pd.DataFrame, clustered: pd.DataFrame, fetcher) -> pd.DataFrame:
    """Add ``proceeds`` and ``proceeds_evidence`` to the deal table.

    Reads the prospectus supplements rather than the term sheet, since the term
    sheet does not carry the section. Everything is already in the document
    cache by this point, so this costs no requests.
    """
    labels, evidence, mention_rows = [], [], []
    groups = {k: v for k, v in clustered.groupby(["symbol", "deal_date"])}
    blank = {f"mentions_{k}": False for k in MENTIONS}
    for deal in deals.itertuples():
        rows = groups.get((deal.symbol, deal.deal_date))
        label, why, mentions = "unknown", "", dict(blank)
        if rows is not None:
            # Supplements first: they carry the section. The term sheet is a
            # fallback for the handful of filers who summarise proceeds there.
            order = rows.assign(rank=rows["form"].map(
                {"424B5": 0, "424B2": 1, "424B3": 2, "FWP": 3}).fillna(4))
            for row in order.sort_values(["rank", "filing_date"]).itertuples():
                text = fetcher.text(row.cik, row.accession, row.primary_doc)
                if not text:
                    continue
                label, why, mentions = use_of_proceeds(text)
                if label != "unknown":
                    break
        labels.append(label)
        evidence.append(why)
        mention_rows.append(mentions)
    out = deals.copy()
    out["proceeds"] = labels
    out["proceeds_evidence"] = evidence
    for key in blank:
        out[key] = [m.get(key, False) for m in mention_rows]
    return out


def flag_earnings(deals: pd.DataFrame, earnings: dict[str, pd.DatetimeIndex],
                  sessions: pd.DatetimeIndex, *, exclusion: int = EARNINGS_EXCLUSION,
                  date_column: str = "event_date") -> pd.DataFrame:
    """Add ``days_from_earnings`` (signed, in sessions) and ``near_earnings``.

    The distance is counted in trading sessions, not calendar days, so a Friday
    print and the following Monday's deal are one session apart rather than
    three.
    """
    out = deals.copy()
    distances = []
    for deal in out.itertuples():
        dates = earnings.get(deal.symbol)
        when = pd.Timestamp(getattr(deal, date_column))
        if dates is None or len(dates) == 0 or pd.isna(when):
            distances.append(np.nan)
            continue
        deal_loc = int(sessions.searchsorted(when))
        locs = sessions.searchsorted(pd.DatetimeIndex(dates))
        gaps = deal_loc - locs
        distances.append(int(gaps[np.argmin(np.abs(gaps))]))
    out["days_from_earnings"] = distances
    out["near_earnings"] = out["days_from_earnings"].abs() <= exclusion
    return out
