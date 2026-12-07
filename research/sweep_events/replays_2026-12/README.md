# Replays, December 2026

Scripts behind the 2026-12-05/06 sweep-strategy work. They were written in a session scratchpad and
are kept here as a record; paths inside them point at that scratchpad (`pop1531.pkl`, the dashboard
HTML, the `tvb` pickles) and need re-pointing to rerun. Quote tapes come from
`data/quantdata_trades/`, the population from `backtest_execution.population`. Findings are in
`research/NOTES_FOR_CLAUDE.md`.

**call_signal_replays/** — the Call Signal Replays dashboard (artifact Afn7tXdbJH3EnBEvcx2r8h)
- `replay.py`: replays a trade's exit on the full quote tape (matched all 34 dashboard exits exactly)
- `build3.py`, `page3.py`: the 0.3σ tab for 0-1 dte calls
- `split60.py`, `win50.py`, `winfn.py`: results before/after 60 min; the stop band starting at 30-60 min; time as a function (null)
- `worst5.py`, `worst5_lib.py`, `oos_run.py`: what the 5 worst 0-1 dte calls shared (30-min run-up) and its out-of-sample check
- `redo.py`: first attempt on the dashboard's downsampled paths (does not match; kept for the record)
- `shares.py`, `etf.py`: the stock and a real 2x ETF (NVDL, MUU ...) bought at the option's fill and sold at its exit

**auto_15_31/** — AUTO 15-31 dte, premium >= $1M (dashboard RGhramsxFgFcA3xXBHvyuj; `dashboard_page.html` is its page)
- `replay.py` intraday replay with the live entry; `daily.py` 1-10 day marks from Alpaca option bars; `stats.py`
- `stock.py` the underlying after the print; `mcap.py`, `mcap2.py`, `ratio_test.py` premium / market cap
- `placebo.py` calls >= $2M vs matched no-print calls (the 10-day "edge" is the placebo)
- `dte814.py` AUTO 8-14 dte exit variants (none clears noise; puts lose under all)

**levered_shares/** — AUTO 0-2 dte, options vs margin-levered shares on the same signal (`pop.py`, `lev.py`, `lib.py`)
