"""CLI: python -m research.dislocation NVDA | --screen [--up] [--top 25]"""
from __future__ import annotations

import argparse
import sys


def _report(snap: dict) -> None:
    beta_s = ("" if snap["beta_sector"] is None
              else f" · beta_{snap['peer']} {snap['beta_sector']:+.2f}")
    print(f"\n{snap['ticker']}  {snap['close']:.2f}  ·  {snap['sector']}  "
          f"(peer {snap['peer']})  ·  as of {snap['asof']}")
    if snap.get("hypothetical"):
        print(f"HYPOTHETICAL entry at {snap['close']:.2f} — one session appended "
              f"to the close series at live factor prices")
    if snap.get("universe_note"):
        print(f"universe  {snap['universe'] or 'none'} — {snap['universe_note']}")
    print(f"beta_SPY {snap['beta_market']:.2f}{beta_s} · R2 {snap['r2']:.2f} "
          f"· {snap['sessions']} sessions fitted")

    print("\nwhy it is down")
    print(f"  {'win':<5}{'total%':>9}{'market':>9}{'sector':>9}"
          f"{'own':>9}{'own share':>11}")
    for label, w in snap["windows"].items():
        share = "n/a" if w["idio_share"] is None else f"{w['idio_share']:.0%}"
        print(f"  {label:<5}{w['total_pct']:>9.2f}{w['market_pct']:>9.2f}"
              f"{w['sector_pct']:>9.2f}{w['idio_pct']:>9.2f}{share:>11}")

    print("\nhow unusual (z vs the name's own recent distribution)")
    for k, v in snap["z"].items():
        print(f"  {k:<10}{'n/a' if v is None else f'{v:+.2f}'}")

    e = snap["earnings"]
    if e:
        print(f"\nearnings  {e['date']} ({e['timing']}), {e['days_away']:+d} days "
              f"— warning only, not in the base rates")

    v = snap["verdict"]
    if not v["available"]:
        print(f"\nno base rates: {v['reason']}")
        return
    print(f"\nmean reversion, h={v['h']} sessions, entry {v['entry']} "
          f"(skip one session), excess over the same-day cross-section")
    print(f"  calibrated on {v['universe']}")
    print(f"  {'cut':<14}{'bucket':<22}{'n':>9}{'mean%':>8}{'t':>7}"
          f"{'hit':>7}{'net%':>8}")
    for cut, q in v["cuts"].items():
        print(f"  {cut:<14}{q['bucket']:<22}{q['n']:>9,}{q['mean_pct']:>8.3f}"
              f"{q['t']:>7.2f}{q['hit_rate']:>7.1%}{q['net_pct']:>8.3f}")
    print(f"  cost assumed {v['cost_pct']:.2f}% round trip, shares")

    tradable = [c for c, q in v["cuts"].items()
                if q["net_pct"] > 0 and abs(q["t"]) >= 2.0 and q["mean_pct"] > 0]
    if tradable:
        print(f"\n  -> measured edge clears cost with |t| >= 2 on: "
              f"{', '.join(tradable)}")
    else:
        print("\n  -> no cut both clears the round trip and reaches |t| = 2. "
              "No entry on this evidence.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.dislocation")
    ap.add_argument("ticker", nargs="?")
    ap.add_argument("--screen", action="store_true", help="rank the universe")
    ap.add_argument("--up", action="store_true", help="screen the stretched-up side")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--universe", choices=("sp500_ex_fin", "sp50_ex_fin"),
                    default="sp500_ex_fin",
                    help="screen: which calibration universe to rank")
    ap.add_argument("--refresh", action="store_true",
                    help="top up the bar cache and rebuild the panel first")
    ap.add_argument("--no-fetch", action="store_true",
                    help="per-ticker: skip the cache top-up, read disk only")
    ap.add_argument("--price", type=float,
                    help="score a hypothetical entry price instead of the last "
                         "close; requires --market and --peer at live prices")
    ap.add_argument("--market", type=float, help="live SPY price, with --price")
    ap.add_argument("--peer", type=float,
                    help="live sector-ETF price, with --price")
    args = ap.parse_args(argv)

    if args.screen or not args.ticker:
        if not args.screen:
            ap.error("give a ticker, or --screen")
        from .screen import main as screen_main
        return screen_main(side="up" if args.up else "down", top=args.top,
                           refresh=args.refresh, universe=args.universe)

    from .live import sector_of, snapshot
    from . import panel as P

    prices = None
    if args.price is not None:
        if args.market is None:
            ap.error("--price needs --market (live SPY) so the move is split "
                     "between the market and the name")
        etf = P.SECTOR_ETF.get(sector_of(args.ticker), P.MARKET)
        if etf != P.MARKET and args.peer is None:
            ap.error(f"--price needs --peer (live {etf})")
        prices = {args.ticker.upper(): args.price, P.MARKET: args.market}
        if etf != P.MARKET:
            prices[etf] = args.peer
    try:
        _report(snapshot(args.ticker, fetch=not args.no_fetch,
                         live_prices=prices))
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
