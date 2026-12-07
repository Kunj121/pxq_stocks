"""Point-in-time fundamentals panel from SEC EDGAR XBRL.

The data layer for a cross-sectional long/short equity strategy ranked on
fundamentals. It pulls, cleans and lays out a monthly panel in which every
number is stamped with the date it became public, so a backtest cannot see a
quarter before the filing that disclosed it. The strategy itself is not here;
see README.md for what the panel exposes to it.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "fundamental_ls"
OUT = ROOT / "out" / "fundamental_ls"

#: Alpaca's equity history floor. The price panel, and so the backtest window,
#: starts here.
START = "2016-01-04"

#: Earliest fiscal period end kept from EDGAR. Five years before START so that
#: growth and accrual lookbacks exist from the first month of the panel.
FACTS_FROM = "2010-01-01"
