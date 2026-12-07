"""CLI: python -m research.fundamental_ls <stage> [options]

Stages run in this order; ``all`` runs them all::

    universe   Alpaca asset master (active + inactive) -> candidates -> ticker-exact CIKs
    prices     daily bars (raw + all), split table, monthly price table
    match      name-match delisted symbols onto SEC filers; review file for the rest
    gics       GICS sector per name: Select Sector SPDR holdings, SIC-inferred for the rest
    pull       submissions + companyfacts per CIK into the EDGAR cache
    panel      facts -> first-filed -> standardised -> quarterly -> point-in-time monthly panel
    validate   look-ahead, vendor reconcile, quarter identity, coverage, splits, frames, duplicates

``--symbols NVDA,AMD`` restricts every stage to those names and writes under a
``subset`` tag so the full build is untouched.
"""
from __future__ import annotations

import argparse
import logging
import sys

from . import START
from . import edgar as E
from . import pipeline as PL


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.fundamental_ls",
                                 description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=(*PL.STAGES, "all"))
    ap.add_argument("--symbols", help="comma-separated subset (implies --tag subset)")
    ap.add_argument("--tag", help="sandbox this build under data/fundamental_ls/<tag>/")
    ap.add_argument("--start", default=START)
    ap.add_argument("--end", default=None, help="last bar date; defaults to yesterday")
    ap.add_argument("--force", action="store_true", help="redo cached work in the stage")
    ap.add_argument("--refresh", action="store_true",
                    help="pull: re-read submissions and re-pull companyfacts with newer filings")
    ap.add_argument("--rps", type=float, default=E.DEFAULT_RPS, help="EDGAR requests/sec (max 10)")
    ap.add_argument("--no-8k", action="store_true", help="panel: ignore 8-K earnings-release facts")
    ap.add_argument("--restated", action="store_true", help="panel: also write facts_restated.parquet")
    ap.add_argument("--no-frames", action="store_true", help="validate: skip the frames spot check")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "backtest.client", "backtest.data"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] if args.symbols else None
    tag = args.tag or ("subset" if symbols else None)
    paths = PL.Paths(tag)
    stages = PL.STAGES if args.stage == "all" else (args.stage,)
    try:
        for stage in stages:
            if stage == "universe":
                PL.stage_universe(paths, symbols=symbols, force=args.force, rps=args.rps)
            elif stage == "prices":
                PL.stage_prices(paths, start=args.start, end=args.end, force=args.force)
            elif stage == "match":
                PL.stage_match(paths, start=args.start, end=args.end, symbols=symbols,
                               force=args.force, rps=args.rps)
            elif stage == "gics":
                PL.stage_gics(paths, force=args.force)
            elif stage == "pull":
                PL.stage_pull(paths, force=args.force, refresh=args.refresh, rps=args.rps)
            elif stage == "panel":
                PL.stage_panel(paths, no_8k=args.no_8k, restated=args.restated, rps=args.rps)
            elif stage == "validate":
                PL.stage_validate(paths, frames=not args.no_frames, rps=args.rps)
    except E.EdgarError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
