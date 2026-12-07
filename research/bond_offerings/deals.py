"""Cluster pricing filings into deals, fetch the term sheet, read off the size.

A single bond offering leaves a burst of filings: the preliminary prospectus
supplement (424B5) on the morning the deal launches, the pricing term sheet
(FWP) that afternoon, and the final supplement (424B2) a day or two later. A
multi-currency deal doubles each of those. So filings within ``CLUSTER_GAP``
days of one another, for one issuer, are one deal, and the deal's date is the
first filing in the cluster.

The FWP is where the numbers are. It is a two-page term sheet that names every
tranche as ``$4,000,000,000 4.200% Senior Notes due 2030``, and it states a
``Trade Date`` -- the afternoon the deal priced, which is the day the market
learned of it. That trade date, where it parses, is the event date; the first
filing date is the fallback.

What this deliberately drops:

exchange offers
    "Offer to exchange" prospectuses raise no money; they swap private notes
    for registered ones. No new cash, no news.
retail structured notes
    Verizon and a few others run continuous programs issuing small
    equity-linked notes under 424B2. The size floor removes them.
merger prospectuses
    424B3 is mostly share-exchange prospectuses (Microsoft/Activision, say).
    They carry no notes tranches, so the parser finds nothing and skips them.
"""
from __future__ import annotations

import gzip
import logging
import os
import random
import re
import time
from pathlib import Path

import httpx
import pandas as pd

from . import DATA

log = logging.getLogger(__name__)

#: Filings this many days apart or less, from one issuer, are one deal. Four
#: covers a Friday launch whose final supplement lands the following Tuesday.
CLUSTER_GAP = pd.Timedelta(days=4)

URL_DOC = "https://www.sec.gov/Archives/edgar/data/{cik}/{accn}/{doc}"
RPS = 6.0

#: Currency marks seen on the cover of a US filer's term sheet.
CURRENCY = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP",
            "C$": "CAD", "A$": "AUD", "¥": "JPY", "CHF": "CHF"}

#: A tranche stated inline on a cover: an amount, an optional coupon, the word
#: Notes (or Debentures/Bonds), and a maturity year. The coupon is optional
#: because floating-rate tranches carry none.
TRANCHE_INLINE = re.compile(
    r"(US\$|C\$|A\$|CHF|[$\u20ac\u00a3\u00a5])\s*"
    r"([\d][\d,]{5,})\s*"                                  # >= 100,000 with separators
    r"(?:aggregate principal amount(?:\s+of)?\s*)?"
    r"((?:\d+\.\d+|\d+)\s*%)?\s*"                          # coupon, if fixed
    r"([A-Za-z()\-,.\u2019' ]{0,60}?)"                     # "Senior", "Floating Rate", ...
    r"(?:Notes|Debentures|Bonds)\s+due\s+"
    r"(?:[A-Z][a-z]+\s+\d{1,2},?\s*)?(\d{4})",
    re.IGNORECASE,
)

#: The other term-sheet layout, where a ``Size:`` or ``Principal Amount:``
#: block lists amounts against tranche nicknames instead of full titles:
#: ``Size: 2028 Notes: $2,500,000,000 2030 Notes: $2,500,000,000``. Searched
#: only inside such a block -- see :func:`_labelled_blocks` -- because a term
#: sheet states several money columns in exactly this shape.
TRANCHE_LABELLED = re.compile(
    r"(\d{4})\s+Notes\s*:?\s*"
    r"(US\$|C\$|A\$|CHF|[$\u20ac\u00a3\u00a5])\s*([\d][\d,]{5,})",
    re.IGNORECASE,
)

#: The ``Total`` row of a 424B's Calculation of Registration Fee table, and the
#: lone aggregate printed above the issuer name on a prospectus-supplement
#: cover. Both state the whole deal in one number, which is what makes them
#: worth having: a tranche sum inherits every typo on the cover, and issuers do
#: make them -- Microsoft's January 2017 supplement reads ``$2,5000,000,000``
#: for a $2.5bn tranche, a tenfold error its own ``Total`` row contradicts.
REGFEE_TOTAL = re.compile(r"Total\s*(?:\(\d\))?\s*\$\s*([\d][\d,]{8,})")

#: The pricing date a term sheet states outright. For an investment-grade deal
#: this is the afternoon of the morning it launched, so it is the day the
#: equity market first saw the offering.
#: The header that opens a principal-amount block. A term sheet lists several
#: columns in the labelled shape -- public offering price, underwriting
#: discount, and net proceeds -- and only this one is the deal size.
LABELLED_HEADER = re.compile(
    r"(?:Aggregate\s+)?Principal\s+Amount\s*:|\bSize\s*:", re.IGNORECASE)

#: The next field label, which ends the block. ``2030 Notes:`` is a row inside
#: the block rather than a new field, and so is the bare ``Notes:`` left when a
#: row label is split across markup, so both are excluded -- without that, the
#: first row's own label ends the block and the block is empty.
LABELLED_END = re.compile(
    r"\s(?!Notes\s*:)(?!\d{4}\s+Notes)[A-Z][A-Za-z()\u2019' ]{3,45}:\s")

TRADE_DATE = re.compile(r"Trade\s*Date\s*:?\s*([A-Z][a-z]+\s+\d{1,2},\s*\d{4})")

#: An exchange offer swaps privately placed notes for registered ones. No cash
#: is raised and nothing is announced, so these are not funding events.
EXCHANGE_OFFER = re.compile(r"offer(?:ing)?\s+to\s+exchange|exchange\s+offer", re.IGNORECASE)

#: Equity-linked retail notes, issued continuously in small size off the same
#: shelf. Corporate funding they are not.
STRUCTURED = re.compile(
    r"market\s+linked|equity\s+linked|linked\s+to\s+the\s+performance|"
    r"buffered|autocallable|contingent\s+income|digital\s+notes", re.IGNORECASE)

DEAL_COLUMNS = ["symbol", "cik", "group", "deal_date", "trade_date", "event_date",
                "n_filings", "first_form", "source_form", "accession", "usd_notional",
                "notional_by_ccy", "n_tranches", "max_maturity", "min_maturity",
                "is_exchange_offer", "is_structured", "doc_url"]


# -- clustering ---------------------------------------------------------------


def cluster(filings: pd.DataFrame, *, gap: pd.Timedelta = CLUSTER_GAP) -> pd.DataFrame:
    """Label each filing with a per-issuer deal id. Adds ``deal_id``, ``deal_date``."""
    frame = filings.sort_values(["symbol", "filing_date"]).copy()
    new_deal = (frame.groupby("symbol")["filing_date"].diff() > gap) | \
               (frame["symbol"] != frame["symbol"].shift())
    frame["deal_id"] = new_deal.cumsum()
    frame["deal_date"] = frame.groupby("deal_id")["filing_date"].transform("min")
    return frame


# -- document fetch -----------------------------------------------------------


class DocFetcher:
    """Throttled, gzip-cached GET for Archives documents.

    The same fair-access discipline the XBRL client keeps: a request a sixth of
    a second, a 403 treated as the ten-minute block, every body cached so a
    re-parse never touches the network.
    """

    def __init__(self, user_agent: str, *, cache_dir: Path | None = None, rps: float = RPS):
        self.cache_dir = Path(cache_dir or DATA / "docs")
        self.min_interval = 1.0 / rps
        self._last = 0.0
        self.requests = self.cache_hits = self.misses = 0
        self._http = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=90.0, follow_redirects=True)

    def __enter__(self): return self
    def __exit__(self, *exc): self._http.close()

    def text(self, cik: int, accession: str, doc: str) -> str | None:
        """The document as collapsed plain text, or None if EDGAR has no such file."""
        accn = accession.replace("-", "")
        path = self.cache_dir / f"{accn}_{doc}.txt.gz"
        if path.is_file():
            self.cache_hits += 1
            body = gzip.decompress(path.read_bytes()).decode("utf-8", "replace")
            return body or None
        url = URL_DOC.format(cik=int(cik), accn=accn, doc=doc)
        body = ""
        for attempt in range(5):
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self._http.get(url)
            except httpx.TransportError:
                time.sleep(2 ** attempt * (0.75 + 0.5 * random.random()))
                continue
            self.requests += 1
            if r.status_code == 200:
                body = plain_text(r.text)
                break
            if r.status_code in (403, 429):
                log.warning("EDGAR %d on %s; backing off", r.status_code, url)
                time.sleep(600 if r.status_code == 403 else 10)
                continue
            if r.status_code == 404:
                self.misses += 1
                break
            time.sleep(2 ** attempt)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(body.encode()))
        os.replace(tmp, path)
        return body or None


def plain_text(html: str) -> str:
    """Strip tags and entities, collapse whitespace. Enough for a cover page."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    text = re.sub(r"<[^>]+>", " ", text)
    text = (text.replace("&nbsp;", " ").replace("&#160;", " ")
                .replace("&amp;", "&").replace("&#8217;", "’")
                .replace("&#8216;", "‘").replace("&#8211;", "-")
                .replace("&#36;", "$").replace("&euro;", "€")
                .replace("&#8364;", "€").replace("&pound;", "£"))
    return re.sub(r"\s+", " ", text).strip()


# -- parsing ------------------------------------------------------------------


TRANCHE_COLUMNS = ["currency", "amount", "coupon", "maturity", "floating", "layout"]

#: How a term sheet names a tranche that has no fixed coupon.
FLOATING = re.compile(r"float|FRN|SOFR", re.IGNORECASE)


def tranches(text: str, *, scan_chars: int = 60_000) -> pd.DataFrame:
    """Unique tranches named on the cover: ``currency, amount, coupon, maturity``.

    A term sheet states each tranche more than once -- in the cover headline, in
    the ``Principal Amount`` table, in the registration fee table -- so matches
    are deduplicated on (currency, amount, coupon, maturity). Two tranches
    identical in all four would be the same bond, so the dedupe cannot drop a
    real one. Both cover layouts are read; which one a filer uses is a matter of
    its counsel's house style, and some documents carry both.
    """
    window = text[:scan_chars]
    rows = []
    for mark, amount, coupon, descriptor, year in TRANCHE_INLINE.findall(window):
        rows.append({"currency": CURRENCY.get(mark.strip(), "USD"),
                     "amount": float(amount.replace(",", "")),
                     "coupon": (coupon or "").replace(" ", "") or None,
                     "maturity": int(year),
                     "floating": bool(FLOATING.search(descriptor)),
                     "layout": "inline"})
    for year, mark, amount in _labelled_matches(window):
        rows.append({"currency": CURRENCY.get(mark.strip(), "USD"),
                     "amount": float(amount.replace(",", "")),
                     "coupon": None, "maturity": int(year), "floating": False,
                     "layout": "labelled"})
    frame = pd.DataFrame(rows, columns=TRANCHE_COLUMNS)
    frame = frame[frame["amount"] >= 100_000]
    if frame.empty:
        return frame.reset_index(drop=True)
    # One bond is one (currency, coupon, maturity). A cover restates it several
    # times, so the repeats are votes: take the amount stated most often, and
    # the smaller on a tie. This is what catches a fat-fingered extra zero --
    # the correct figure appears in the fee table and the headline, the typo
    # once -- and it cannot merge two real tranches, because two bonds from one
    # issuer with the same coupon and the same maturity are the same bond.
    key = ["layout", "currency", "coupon", "maturity", "floating"]
    # dropna=False: a floating-rate tranche has no coupon, and the labelled
    # layout never carries one. Grouping without it discards both outright.
    votes = (frame.groupby(key + ["amount"], dropna=False).size().rename("votes").reset_index()
                  .sort_values(["votes", "amount"], ascending=[False, True]))
    out = (votes.drop_duplicates(key)
                .drop(columns="votes")
                .sort_values(["layout", "maturity"])
                .reset_index(drop=True)[TRANCHE_COLUMNS])
    return _drop_second_columns(out)


def _drop_second_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Discard an unidentified amount at a maturity that already has a real tranche.

    Cover tables carry more than one money column. Comcast's October 2018 term
    sheet states, for each tranche, both the principal amount and the net
    proceeds to the issuer after underwriting discount; flattened to text the
    proceeds figure also lands next to "Notes due 2025", and read naively it
    becomes a second $2.49bn tranche beside the real $3.0bn one. That is how a
    $27bn deal reads as $44.9bn.

    A tranche is *identified* if the filing gave it a coupon or called it
    floating rate. An amount at a maturity that already has an identified
    tranche, and which carries neither mark, is another column of that same row.

    Maturity alone cannot make this call. A first draft dropped every
    coupon-less amount at a maturity that had a coupon, on the reasoning that a
    floating-rate tranche would sit at its own maturity -- and turned CVS's
    $40bn Aetna financing into $38bn, because that deal paired floating and
    fixed notes at both 2020 and 2021. The filing says "Floating Rate Notes"
    where it means one, so that is what is read.
    """
    if frame.empty:
        return frame
    identified = frame["coupon"].notna() | frame["floating"].to_numpy()
    anchors = frame.loc[identified, ["layout", "currency", "maturity"]].drop_duplicates()
    if anchors.empty:
        return frame
    marked = frame.merge(anchors.assign(_anchored=True), how="left",
                         on=["layout", "currency", "maturity"])
    keep = identified.to_numpy() | marked["_anchored"].isna().to_numpy()
    return frame.loc[keep].reset_index(drop=True)


def _labelled_blocks(text: str) -> list[str]:
    """The regions of a term sheet that state principal amounts.

    Alphabet's November 2025 term sheet is why this exists. It lists, each in
    the same ``2030 Notes: $...`` shape, the public offering price, the
    underwriting discount and "Proceeds Net of Aggregate Underwriting Discount",
    alongside the actual "Aggregate Principal Amount". Read without regard to
    which block it is in, the labelled layout returns the net proceeds -- which
    is how a $17.5bn deal reads as $16.87bn, every tranche shaded down by its
    own underwriting fee.
    """
    blocks = []
    for header in LABELLED_HEADER.finditer(text):
        rest = text[header.end():header.end() + 4000]
        end = LABELLED_END.search(rest)
        blocks.append(rest[:end.start()] if end else rest)
    return blocks


def _labelled_matches(text: str) -> list[tuple[str, str, str]]:
    out = []
    for block in _labelled_blocks(text):
        out.extend(TRANCHE_LABELLED.findall(block))
    return out


def regfee_total(text: str, *, scan_chars: int = 20_000) -> float | None:
    """The ``Total`` of the registration fee table, in the filing's own currency.

    Present on most 424B filings before 2022, when the fee table moved out to an
    EX-FILING FEES exhibit. Where it exists it is the single most trustworthy
    number in the document: the issuer computed a fee from it.
    """
    matches = [float(m.replace(",", "")) for m in REGFEE_TOTAL.findall(text[:scan_chars])]
    matches = [m for m in matches if m >= 1_000_000]
    return max(matches) if matches else None


def size_estimates(text: str, *, scan_chars: int = 60_000) -> dict:
    """Every independent read of the deal's size, plus their disagreement.

    Three estimates, none of them trusted alone: the registration fee ``Total``,
    the sum of inline-layout tranches, and the sum of labelled-layout tranches.
    ``usd_notional`` is the median of whichever are available, which outvotes a
    single bad read, and ``size_spread`` is max/min across them -- the flag that
    says a human should look at this deal before it enters a table.
    """
    tr = tranches(text, scan_chars=scan_chars)
    usd = tr[tr["currency"] == "USD"]
    out: dict = {"n_tranches": 0, "max_maturity": None, "min_maturity": None,
                 "notional_by_ccy": "", "usd_notional": None, "size_spread": None,
                 "est_regfee": None, "est_inline": None, "est_labelled": None}
    if not tr.empty:
        # Report the currency split off the layout that found more of the deal;
        # the other one is the same bonds seen through a different house style.
        fuller = tr.groupby("layout")["amount"].sum().idxmax()
        by_ccy = tr[tr["layout"] == fuller].groupby("currency")["amount"].sum()
        out["notional_by_ccy"] = ";".join(f"{c}:{v:.0f}" for c, v in by_ccy.items())
        out["max_maturity"] = int(tr["maturity"].max())
        out["min_maturity"] = int(tr["maturity"].min())
    for layout, key in (("inline", "est_inline"), ("labelled", "est_labelled")):
        part = usd[usd["layout"] == layout]
        if not part.empty:
            out[key] = float(part["amount"].sum())
            out["n_tranches"] = max(out["n_tranches"], int(len(part)))
    out["est_regfee"] = regfee_total(text)
    # Every inline tranche carrying a coupon or a floating-rate mark means the
    # filing identified each one, and the sum is then the deal itself rather
    # than an inference about it.
    inline_rows = tr[(tr["layout"] == "inline") & (tr["currency"] == "USD")]
    out["inline_identified"] = bool(
        len(inline_rows) and (inline_rows["coupon"].notna() | inline_rows["floating"]).all())
    present = [v for v in (out["est_regfee"], out["est_inline"], out["est_labelled"])
               if v is not None and v > 0]
    out["usd_notional"] = reconcile(out["est_regfee"], out["est_inline"],
                                    out["est_labelled"],
                                    inline_identified=out["inline_identified"])
    if present:
        out["size_spread"] = max(present) / min(present)
    return out


#: Two independent reads this close together are the same number, not a
#: coincidence; deal sizes are round.
AGREE_TOLERANCE = 0.02


def reconcile(regfee: float | None, inline: float | None,
              labelled: float | None, *, inline_identified: bool = False) -> float | None:
    """One size from up to three reads of the same document.

    A fully identified inline tranche list wins outright. If the filing gave
    every tranche a coupon or called it floating rate, then the list is the
    offering, and no subtotal found elsewhere in the document should override
    it. Alphabet's November 2025 final supplement is the case in point: its
    eight tranches sum to exactly the $17.5bn deal, while a ``Total`` elsewhere
    on the page reads $3.97bn, and preferring the latter understated the deal
    by three quarters.

    Failing that, agreement: any two estimates within ``AGREE_TOLERANCE`` of one
    another are taken as the answer. Failing that the registration fee total,
    because the issuer paid a fee computed from it. With none of those, the
    smaller tranche sum -- a cover typo adds a digit far more often than it
    drops one, since the stray keystroke has to land inside a run of zeros.

    A median is deliberately not used: with exactly two estimates it returns
    their midpoint, a number neither read supports.
    """
    if inline_identified and inline:
        return float(inline)
    present = [v for v in (regfee, inline, labelled) if v is not None and v > 0]
    if not present:
        return None
    if len(present) == 1:
        return float(present[0])
    for i, a in enumerate(present):
        for b in present[i + 1:]:
            if abs(a - b) / max(a, b) <= AGREE_TOLERANCE:
                return float(min(a, b))
    if regfee:
        return float(regfee)
    return float(min(present))


def trade_date(text: str) -> pd.Timestamp | None:
    """The ``Trade Date`` a pricing term sheet states, if it states one."""
    match = TRADE_DATE.search(text[:40_000])
    if not match:
        return None
    try:
        return pd.Timestamp(match.group(1))
    except ValueError:
        return None


# -- deal assembly ------------------------------------------------------------

#: A cluster whose tranche union and registration fee total disagree by more
#: than this is reported for review rather than trusted.
RECONCILE_TOLERANCE = 0.15


def parse_cluster(rows: pd.DataFrame, fetcher: DocFetcher) -> dict:
    """One deal from one cluster of filings.

    Every filing in the cluster is read, not just the term sheet, for two
    reasons. A preliminary supplement states no amounts -- they are not set
    until the deal prices that afternoon -- so the document carrying the numbers
    is not knowable in advance. And a deal launched in two currencies files a
    separate supplement for each, so the whole size is only visible across them.

    Each document is sized on its own by :func:`size_estimates`, and the deal
    takes the **largest** per-document figure in each currency rather than a sum
    or a union of tranches. That choice is what keeps the arithmetic honest. The
    three filings of one deal all describe the same bonds, so adding them triples
    it; and pooling their tranches before deduplicating does not help either,
    because the two cover layouts disagree about whether a tranche has a coupon
    -- the inline layout records ``(USD, 4.200%, 2030)`` and the labelled layout
    records ``(USD, None, 2030)`` for the same bond, which no key over those
    fields can collapse. Taking a maximum over documents sidesteps both: the
    final supplement states the whole deal, and the preliminary one stating
    nothing cannot drag the figure down.

    The cost is that a cluster holding two genuinely separate same-currency
    offerings reports only the larger. ``size_disagreement`` records when that
    may have happened, by comparing the largest per-document figure with the
    second largest.
    """
    per_doc, trade_dates = [], []
    exchange = structured = False
    for row in rows.itertuples():
        text = fetcher.text(row.cik, row.accession, row.primary_doc)
        if not text:
            continue
        head = text[:40_000]
        exchange |= bool(EXCHANGE_OFFER.search(head))
        structured |= bool(STRUCTURED.search(head))
        when = trade_date(text)
        if when is not None:
            trade_dates.append(when)
        estimates = size_estimates(text)
        if estimates["usd_notional"] or estimates["notional_by_ccy"]:
            per_doc.append({"form": row.form, "accession": row.accession,
                            "primary_doc": row.primary_doc, "cik": int(row.cik),
                            **estimates})
    first = rows.iloc[0]
    out = {
        "symbol": first["symbol"], "cik": int(first["cik"]), "group": first["group"],
        "deal_date": first["deal_date"], "n_filings": len(rows),
        "first_form": first["form"], "source_form": None, "accession": None,
        "doc_url": None, "trade_date": min(trade_dates) if trade_dates else pd.NaT,
        "is_exchange_offer": exchange, "is_structured": structured,
        "usd_notional": None, "notional_by_ccy": "", "n_tranches": 0,
        "max_maturity": None, "min_maturity": None, "est_regfee": None,
        "size_spread": None, "size_disagreement": None,
    }
    if per_doc:
        # A size with no tranche behind it is not a size. The registration fee
        # table alone can be a shelf total or an unrelated subtotal, and with no
        # tranche list there is nothing to check it against -- which is how 3M
        # came to show a $18bn offering it never made.
        sized = [d for d in per_doc if d["usd_notional"] and d["n_tranches"]]
        if sized:
            best = max(sized, key=lambda d: d["usd_notional"])
            out.update({
                "usd_notional": best["usd_notional"],
                "n_tranches": best["n_tranches"],
                "max_maturity": best["max_maturity"],
                "min_maturity": best["min_maturity"],
                "est_regfee": best["est_regfee"],
                "size_spread": best["size_spread"],
                "source_form": best["form"], "accession": best["accession"],
                "doc_url": URL_DOC.format(cik=best["cik"],
                                          accn=best["accession"].replace("-", ""),
                                          doc=best["primary_doc"]),
            })
            others = sorted((d["usd_notional"] for d in sized), reverse=True)[1:]
            if others and others[0] > 0:
                out["size_disagreement"] = others[0] / best["usd_notional"]
        # Each currency takes its own largest document, so a euro tranche can
        # never be added to or confused with the dollar size.
        by_ccy: dict[str, float] = {}
        for doc in per_doc:
            for part in filter(None, doc["notional_by_ccy"].split(";")):
                ccy, value = part.split(":")
                by_ccy[ccy] = max(by_ccy.get(ccy, 0.0), float(value))
        out["notional_by_ccy"] = ";".join(f"{c}:{v:.0f}" for c, v in sorted(by_ccy.items()))
    # The trade date is the afternoon the deal priced; without one, the first
    # filing of the cluster is the closest the record comes to the announcement.
    out["event_date"] = out["trade_date"] if pd.notna(out["trade_date"]) else out["deal_date"]
    return out


def build_deals(clustered: pd.DataFrame, fetcher: DocFetcher, *,
                log_every: int = 100) -> pd.DataFrame:
    """Parse every cluster into a deal row."""
    rows, groups = [], list(clustered.groupby("deal_id", sort=True))
    for i, (_deal_id, part) in enumerate(groups, 1):
        rows.append(parse_cluster(part.sort_values("filing_date"), fetcher))
        if i % log_every == 0:
            log.info("%d/%d clusters (requests=%d cached=%d missing=%d)",
                     i, len(groups), fetcher.requests, fetcher.cache_hits, fetcher.misses)
    frame = pd.DataFrame(rows)
    return frame.sort_values(["symbol", "event_date"]).reset_index(drop=True)
