# FIL put book

Puts are sold only on names we want to own; assignment is kept. Rules are in
`put_book.Rules`, following `research/desk/DATA_PURCHASE_PREREG.md` §3.2 (0.25 delta, about 30
days, expiry before the next earnings report, buy back at 50 %, strike x 100 never above cash).

First test: real Alpaca daily option bars, 2024-02 onward, on the book set on 2026-12-28
(`TARGETS` in `run_put_book.py`). Run on the Mac (needs the Alpaca keys and
`SEC_USER_AGENT` in `.env`), not on the droplet:

```bash
source .venv/bin/activate
python -m research.fil.run_put_book fetch      # option bars, resumable
python -m research.fil.run_put_book earnings   # report dates from EDGAR 8-K Item 2.02
python -m research.fil.run_put_book run        # prints the table, writes research/fil/results/
python -m pytest research/fil -q
```

`run` compares the 50 % rule (the decision variant) with holding to expiry, half-spreads of 2 %
and 8 % instead of 4 %, buying the same names outright on day one, and SPY.

Limits: bars are trade prices, not quotes, so fills use a modelled half-spread; dividends on
assigned shares are not counted; a put whose life spans a split is not sold.

## Dynamic selection (`select.py`)

Rebuilt every month end from data public then; acts from the next trading day.

- **Core** (`TARGETS`, "the ones I like"): keeps its target while it passes the fundamentals
  health check (growth, profit or improving margin, debt). Missing history (a recent listing)
  is not held against a core name. Failing health: no new puts, shares sold.
- **Dynamic** ("stocks to sell options on"): whole-universe names passing the full screen
  (health, `in_model`, market cap >= $10 B, >= 25 % off the 52-week high) and the option check
  (a ~0.25-delta 30-day put with implied vol >= 20-day realised vol, one contract fits the
  slot), ranked by drawdown into `n_slots` slots. A name keeps its slot while it still passes
  the screen; failing it means the shares are sold and the slot refilled.
- Budget: `core_frac` of capital across core names by their weights, the rest equally across
  the slots.

```bash
python -m research.fundamental_ls all                     # EDGAR panel, once (~1.5 h, ~3 GB)
python -m research.fil.run_put_book screen                # -> data/fil/candidates.json
python -m research.fil.run_put_book fetch --from-screen
python -m research.fil.run_put_book earnings --from-screen
python -m research.fil.run_put_book run --dynamic
```
