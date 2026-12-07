"""Sentiment and impact scores for one wire headline about one ticker.

    from news_score import score
    s = score(title, topics, ticker, n_tickers, prev_pt=None)
    s.kind, s.sentiment, s.impact, s.parts

Stdlib only, so it runs beside news_watch.py on the droplet.

Sentiment, −1..+1
-----------------
Structured headlines are scored from their numbers, because Benzinga writes
them in a fixed grammar and the numbers carry the news:

| kind          | score                                                        |
|---------------|--------------------------------------------------------------|
| earnings      | ½·sign(EPS beat/miss) + ½·tanh(sales surprise / 3%)          |
| guidance      | tanh(guide midpoint vs consensus / 3%); raise/lower words ±½ when no Est |
| rating        | upgrade +0.7 · downgrade −0.7 · initiate buy +0.4 / hold 0 / sell −0.6 |
| target        | 0.6·tanh(PT change / 25%); raises/lowers ±0.3 when the prior PT is unknown |

Everything else is scored by a fixed headline lexicon (LEX_POS / LEX_NEG):
(pos − neg) / (pos + neg + 1), with a negator in the two words before a hit
flipping it. The lexicon and every weight above were frozen on 2026-12-05
before any headline was matched to a return; see research/news_scores/.

`move` headlines ("Why Is X Stock Falling", WIIM lines, "Shares Slide") report
a price move that already happened. They are scored like any other text, but
the kind says so, and the research keeps them out of every predictive test:
their sentiment is the past return restated.

Impact
------
Expected absolute abnormal move after the headline, in units of the stock's
own daily σ: a per-kind baseline plus a term in the number of headlines the
name had over the prior 24 hours (see `expected_impact`). The table is fit on
2024–2025 and shipped as data/news_scores/impact_table.json; until that file
exists every kind gets the pooled mean. Roundups score zero impact.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

ROUNDUP_MAX = 4
KINDS = ("earnings", "guidance", "rating", "target", "move", "corporate",
         "legal", "other", "roundup")

# -- frozen 2026-12-05 ------------------------------------------------------------
LEX_POS = frozenset("""
beat beats tops topped exceeds exceeded surpass surpasses record records strong stronger
upgrade upgrades upgraded raise raises raised boost boosts boosted surge surges surged
soar soars soared jump jumps jumped rally rallies rallied climb climbs climbed gain gains
gained rise rises rising rose higher win wins won award awarded awards approve approves
approved approval partnership partners partner expands expand expansion launch launches
launched deal deals contract contracts buyback repurchase outperform bullish upside
accelerate accelerates accelerating acceleration growth demand breakthrough optimism
optimistic rebound rebounds rebounded recover recovers recovery reinstated reinstates
compelling confidence wins secures secured selected adds added inclusion
""".split())
LEX_NEG = frozenset("""
miss misses missed lowers lowered cut cuts downgrade downgrades downgraded weak weaker
weakness fall falls fell falling drop drops dropped slide slides slid slump slumps tumble
tumbles tumbled plunge plunges plunged sink sinks sank tank tanks tanked decline declines
declined lower loss losses warn warns warning probe probes investigation investigating
subpoena subpoenaed lawsuit lawsuits sue sues sued fraud scandal ban bans banned restrict
restricts restriction restrictions tariff tariffs delay delays delayed halt halts halted
recall resign resigns resigned resignation layoffs layoff dilution dilutive bearish
downside concern concerns selloff sell-off crash crashes death overvalued smuggling
smuggled lied slash slashes slashed scrutiny fine fined penalty breach default defaults
underperform short-seller exits exit removal removed suspend suspends suspended
""".split())
NEGATORS = frozenset("not no never without fails fail denies deny".split())

# Patterns that mark a headline as reporting a move already made.
_MOVE = re.compile(
    r"(why is .{1,60}(stock|shares)|shares are trading (higher|lower)|"
    r"(stock|shares) (is |are )?(surg|soar|jump|fall|drop|slid|slide|tank|plung|sink|"
    r"ris|climb|gain|rall|tumbl|declin|trad(ing)? (higher|lower))|"
    r"52-week (high|low)|moving (higher|lower)|stocks? moving|"
    r"(higher|lower) (on|in) (monday|tuesday|wednesday|thursday|friday))",
    re.IGNORECASE)

_ANALYST = re.compile(
    r"^(?P<firm>.+?) (?P<action>Maintains|Reiterates|Upgrades|Downgrades|"
    r"Initiates Coverage On|Reinstates|Resumes|Assumes|Reaffirms|Reinitiates)\b\s*(?P<rest>.*)$")
_PT = re.compile(r"\$(?P<pt>[0-9][0-9,]*(?:\.[0-9]+)?)")
_ON = re.compile(r"^(?P<rating>[A-Z][A-Za-z\- ]*?) [Oo]n ")
_TO = re.compile(r" to (?P<rating>[A-Z][A-Za-z\- ]*?)(?:,|$)")
_WITH = re.compile(r"[Ww]ith (?P<rating>[A-Z][A-Za-z\- ]*?) Rating")

BUY = {"buy", "strong buy", "overweight", "outperform", "market outperform",
       "positive", "accumulate", "add", "conviction buy", "top pick"}
HOLD = {"hold", "neutral", "equal-weight", "equal weight", "market perform",
        "sector perform", "in-line", "in line", "peer perform", "sector weight",
        "perform", "mixed"}
SELL = {"sell", "underweight", "underperform", "reduce", "negative", "strong sell"}

_NUM = r"\$\(?-?[0-9][0-9,]*(?:\.[0-9]+)?\)?[KMB]?"
_EARN = re.compile(
    rf"EPS (?P<eps>{_NUM}) (?P<eword>Beats|Misses|In-Line|Inline|Meets|Matches) (?P<est>{_NUM})"
    rf"(?: Estimate)?(?:.*?Sales (?P<sales>{_NUM}) (?P<sword>Beat|Miss|In-Line|Inline|Meet|Match)\w* (?P<sest>{_NUM}))?",
    re.IGNORECASE)
_SEES = re.compile(
    rf"Sees (?:(?P<period>Q\d|FY\s?\d{{2,4}}|FY)\b)?[^;]*?(?P<what>Sales|Revenue|Adj\.? EPS|EPS)"
    rf"[^;$]*?(?P<lo>{_NUM})(?:\s*-\s*(?P<hi>{_NUM}))? vs (?P<est>{_NUM}) Est", re.IGNORECASE)
_GUIDE_TO = re.compile(
    rf"(?P<verb>Raises|Lowers|Cuts|Affirms|Reaffirms|Maintains) (?P<period>FY\s?\d{{2,4}}|Q\d)[^;]*?"
    rf"(?P<what>Sales|Revenue|Adj\.? EPS|EPS) Guidance (?:from [^;]*? to |of )"
    rf"(?P<lo>{_NUM})(?:\s*-\s*(?P<hi>{_NUM}))?(?: vs (?P<est>{_NUM}) Est)?", re.IGNORECASE)
_GUIDE_WORD = re.compile(r"\b(Raises|Lowers|Cuts|Boosts|Slashes)\b[^;]{0,40}\b(Guidance|Outlook|Forecast)",
                         re.IGNORECASE)

IMPACT_PATH = Path(__file__).resolve().parents[2] / "data" / "news_scores" / "impact_table.json"
_IMPACT: dict | None = None


# -- parsing helpers ---------------------------------------------------------------
def money(text: str | None) -> float | None:
    """'$1.2B' → 1.2e9, '$(0.07)' → −0.07, None → None."""
    if not text:
        return None
    t = text.strip().replace(",", "")
    neg = "(" in t or "-" in t[:2]
    t = t.strip("$()-")
    mult = 1.0
    if t and t[-1] in "KMB":
        mult = {"K": 1e3, "M": 1e6, "B": 1e9}[t[-1]]
        t = t[:-1]
    try:
        value = float(t) * mult
    except ValueError:
        return None
    return -value if neg else value


def surprise(actual: float | None, est: float | None) -> float | None:
    """Relative surprise, safe for small and negative estimates."""
    if actual is None or est is None:
        return None
    denom = max(abs(est), 1e-9)
    if abs(est) < 0.05:                    # an EPS of a few cents: use the absolute gap
        denom = 0.05
    return (actual - est) / denom


def parse_analyst(title: str) -> dict | None:
    m = _ANALYST.match(title.strip())
    if not m:
        return None
    firm, action, rest = m.group("firm").strip(), m.group("action"), m.group("rest")
    rating = None
    if action in ("Maintains", "Reiterates", "Reaffirms") or " on " in f" {rest}":
        found = _ON.match(rest)
        rating = found.group("rating") if found else None
    if rating is None and action in ("Upgrades", "Downgrades"):
        found = _TO.search(rest)
        rating = found.group("rating") if found else None
    if rating is None:
        found = _WITH.search(rest)
        rating = found.group("rating") if found else None
    if rating is None and action in ("Maintains", "Reiterates"):
        return None
    pt_found = _PT.search(rest)
    pt = float(pt_found.group("pt").replace(",", "")) if pt_found else None
    low = rest.lower()
    if "raises" in low:
        move = "raises"
    elif "lowers" in low or "cuts" in low:
        move = "lowers"
    elif "announces" in low:
        move = "sets"
    elif pt is not None:
        move = "keeps"
    else:
        move = None
    return {"firm": firm, "action": action.lower().replace("initiates coverage on", "initiates"),
            "rating": rating.strip() if rating else None, "pt": pt, "move": move}


def rating_bucket(rating: str | None) -> str | None:
    if not rating:
        return None
    key = rating.lower().strip()
    return "buy" if key in BUY else "hold" if key in HOLD else "sell" if key in SELL else None


def lexicon(title: str) -> tuple[float, int, int]:
    words = re.findall(r"[a-z][a-z\-']*", title.lower())
    pos = neg = 0
    for i, w in enumerate(words):
        hit = 1 if w in LEX_POS else -1 if w in LEX_NEG else 0
        if not hit:
            continue
        if any(p in NEGATORS for p in words[max(0, i - 2):i]):
            hit = -hit
        if hit > 0:
            pos += 1
        else:
            neg += 1
    return (pos - neg) / (pos + neg + 1), pos, neg


# -- the score ---------------------------------------------------------------------
@dataclass
class Score:
    kind: str
    sentiment: float
    impact: float
    parts: dict = field(default_factory=dict)


def classify(title: str, topics: tuple[str, ...] | list[str], n_tickers: int) -> str:
    topics = set(topics)
    if n_tickers > ROUNDUP_MAX and "WIIM" not in topics:
        return "roundup"
    if _EARN.search(title):
        return "earnings"
    if _SEES.search(title) or _GUIDE_TO.search(title):
        return "guidance"
    parsed = parse_analyst(title)
    if parsed:
        return "rating" if parsed["action"] in ("upgrades", "downgrades", "initiates",
                                                 "reinstates", "resumes", "assumes",
                                                 "reinitiates") else "target"
    if "WIIM" in topics or _MOVE.search(title):
        return "move"
    if topics & {"M&A", "Contracts", "Management", "Offerings", "Buybacks",
                 "Dividends", "Press Releases", "IPOs", "Asset Sales"}:
        return "corporate"
    if topics & {"Legal", "SEC", "Regulations", "Government", "Politics"}:
        return "legal"
    if "Guidance" in topics and _GUIDE_WORD.search(title):
        return "guidance"
    return "other"


def _sentiment(kind: str, title: str, prev_pt: float | None) -> tuple[float, dict]:
    if kind == "roundup":
        return 0.0, {}
    if kind == "earnings":
        m = _EARN.search(title)
        eword = m.group("eword").lower()
        e_sign = 1 if eword.startswith("beat") else -1 if eword.startswith("miss") else 0
        s_surp = surprise(money(m.group("sales")), money(m.group("sest")))
        s_part = math.tanh(s_surp / 0.03) if s_surp is not None else 0.0
        return 0.5 * e_sign + 0.5 * s_part, {"eps_sign": e_sign, "sales_surprise": s_surp}
    if kind == "guidance":
        best = None
        for rx in (_GUIDE_TO, _SEES):
            for m in rx.finditer(title):
                lo, hi, est = money(m.group("lo")), money(m.group("hi")), money(m.group("est"))
                mid = (lo + hi) / 2 if (lo is not None and hi is not None) else lo
                surp = surprise(mid, est)
                what = m.group("what").lower()
                is_sales = "sales" in what or "revenue" in what
                if surp is not None and (best is None or (is_sales and not best[1])):
                    best = (surp, is_sales)
        if best is not None:
            return math.tanh(best[0] / 0.03), {"guide_surprise": best[0], "on_sales": best[1]}
        word = _GUIDE_WORD.search(title)
        if word:
            v = word.group(1).lower()
            return (0.5 if v in ("raises", "boosts") else -0.5), {"guide_word": v}
        s, p, n = lexicon(title)
        return s, {"lex_pos": p, "lex_neg": n}
    if kind in ("rating", "target"):
        a = parse_analyst(title)
        bucket = rating_bucket(a["rating"])
        if a["action"] == "upgrades":
            s = 0.7
        elif a["action"] == "downgrades":
            s = -0.7
        elif kind == "rating":
            s = {"buy": 0.4, "hold": 0.0, "sell": -0.6}.get(bucket, 0.0)
        elif a["pt"] is not None and prev_pt:
            s = 0.6 * math.tanh((a["pt"] / prev_pt - 1) / 0.25)
        else:
            s = {"raises": 0.3, "lowers": -0.3}.get(a["move"], 0.0)
        return s, {"firm": a["firm"], "action": a["action"], "rating": a["rating"],
                   "pt": a["pt"], "prev_pt": prev_pt, "bucket": bucket}
    s, p, n = lexicon(title)
    return s, {"lex_pos": p, "lex_neg": n}


def impact_table(path: Path = IMPACT_PATH) -> dict:
    global _IMPACT
    if _IMPACT is None:
        try:
            _IMPACT = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            _IMPACT = {}
    return _IMPACT


def expected_impact(kind: str, sentiment: float, table: dict | None = None,
                    prior24: int = 0) -> float:
    """E|abnormal move| in daily σ: a_kind + b_kind·|sentiment| + c·ln(1 + prior24).

    `prior24` is how many non-move, non-roundup headlines the ticker had in the
    24 hours before this one. A busy tape moves more, and that count is known
    at publication, unlike the stories written after the stock has moved.
    """
    if kind == "roundup":
        return 0.0
    table = impact_table() if table is None else table
    row = (table.get("kinds") or {}).get(kind)
    base = (float(table.get("pooled", 0.0)) if row is None
            else row["a"] + row.get("b", 0.0) * abs(sentiment))
    return max(0.0, base + float(table.get("c_prior24", 0.0)) * math.log1p(max(prior24, 0)))


def score(title: str, topics, ticker: str, n_tickers: int, prev_pt: float | None = None,
          table: dict | None = None, prior24: int = 0) -> Score:
    kind = classify(title, tuple(topics), n_tickers)
    s, parts = _sentiment(kind, title, prev_pt)
    s = max(-1.0, min(1.0, s))
    return Score(kind, round(s, 4), round(expected_impact(kind, s, table, prior24), 4), parts)
