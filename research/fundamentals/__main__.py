"""CLI: python -m research.fundamentals NVDA [--news-days 30] [--no-write]"""
from __future__ import annotations

import argparse
import sys

from . import engine, sources as S


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.fundamentals")
    ap.add_argument("ticker")
    ap.add_argument("--news-days", type=int, default=30)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args(argv)

    try:
        p = engine.run(args.ticker, news_days=args.news_days, write=not args.no_write)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    s = p["score"]
    print(f"\n{p['ticker']}  ·  {p['profile']['sector']} / {p['profile']['industry']}")
    print(f"{'score':<12} {s['score']:.0f}/100  ({s['band']}, "
          f"{s['weight_coverage']:.0%} of intended weight available)\n")
    for c in s["contributions"]:
        bar = "#" * int(round((c["score"] or 0) / 5))
        val = f"{c['score']:.0f}" if c["score"] is not None else "n/a"
        print(f"  {c['bucket']:<10} w={c['weight']:.2f}  {val:>3}  "
              f"{c['coverage']:<5} {bar}")

    print("\nwhy it moved")
    for label, w in p["attribution"]["windows"].items():
        print(f"  {label:<4} {w['total_pct']:+7.1f}%  = mkt {w['market_pct']:+6.1f} "
              f"+ sec {w['sector_pct']:+6.1f} + own {w['idio_pct']:+6.1f}   {w['verdict']}")

    if p["flags"]:
        print("\nflags")
        for f in p["flags"]:
            print(f"  [{f['level']:<5}] {f['text']}")
    print(f"\n{len(p['limits'])} limits recorded · payload in out/fundamentals/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
