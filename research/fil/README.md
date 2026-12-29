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
