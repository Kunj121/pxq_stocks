"""Event study: what a large-cap issuer's stock does around a jumbo bond offering.

The question is the one the 2025-26 AI-capex borrowing wave poses. Meta, Alphabet,
Microsoft, Amazon and Oracle have each come to the investment-grade market for
tens of billions of dollars, and the trade thesis on offer is that the market
punishes (or rewards) the equity when a cash-rich issuer levers up to fund capex.

The event universe comes from SEC EDGAR: a debt shelf takedown prices under Rule
424(b)(2) or 424(b)(5), with the pricing term sheet filed as a free writing
prospectus. The filing is the auditable record. The *announcement*, though, is
earlier: deals launch mid-morning and price that afternoon, so the pricing
supplement is usually filed the next business day. Alpaca's Benzinga news archive
pins the launch, and where it cannot the window is drawn wide enough to contain it.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "bond_offerings"
OUT = ROOT / "out" / "bond_offerings"

#: Alpaca's equity history floor, as in research/fundamental_ls.
START = "2016-01-04"
