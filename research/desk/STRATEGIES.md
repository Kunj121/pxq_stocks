# Strategy board

One page with every strategy's stage. Update it when anything moves.

Each strategy goes through the same gates: **written rules → backtest on held-out
years → paper trading → live.** Each one keeps its own capital and P&L.

| Strategy | Stage | Where | Done | Next |
|---|---|---|---|---|
| **Large sweeps** | **Live on paper** (droplet, Alpaca paper) | `research/quantdata/` (alerter, `paper_trader.py`) | +$49,583 realised over 74 lots (as of 2026-12-29). Slack cards, thread replies, close summaries | Fix lots that buy, never fill, and drop out of every report (META 715C, 2026-12-29). Deploy the lower-floor count line (88dab7d) after hours |
| **FIL** (sell puts, fund LEAPS) | Development, backtest built | `research/fil/`, plan in `DATA_PURCHASE_PREREG.md` | Put-book engine, monthly name selection, 22 tests | Run on the Mac with Alpaca 2024+ option bars. Decide the core/dynamic budget split. Optional ThetaData for pre-2024 |
| **SP** (squeeze play) | Development, plan only | `SHORT_SQUEEZE.md` | Watchlist rules, profitability tiers, detection layers, size-scaled sweep floor, test plan | Borrow-fee pull, `research/squeeze/screen.py`, shadow watch, backtest |
| **Sector rotation** (momentum + flow + news) | Development, baseline run | `SECTOR_ROTATION.md` | Monthly momentum baseline 2000–2026; price-shock trigger rejected | Shadow flow-by-theme log, news pull, H1–H4 backtest |
| **Long-only stocks** | Idea | — | — | Write the rules down. The point-in-time EDGAR panel (`research/fundamental_ls`) can be reused |
| **Pyramiding** (size up winners, cut losers; independent position checker) | Idea, plan only | `PYRAMIDING.md` | First check: intraday moves don't continue (5-min autocorrelation ≈ 0, 30-min −0.04), so price-only adds are rejected at minute horizons | Test continuation on our own lots; larger-sample check with flow and news conditions; separate droplet for the checker |

## Shared parts

- **Sweep feed** (Quant Data): live strategy, SP ignition, rotation flow score.
- **Size measure** `prem_bp` (premium vs daily dollar volume): paper trader, SP, rotation.
- **Quality screen** (EDGAR panel): FIL names, long-only.
- **Earnings and event calendar:** FIL's no-earnings rule, SP catalysts, rotation news layer.

## Standing rules

- Nothing changes the live alerter or trader during market hours. Deploy before 09:30 or after about 16:05 ET.
- Live screen settings, such as the ISO cap of 60, change only with a written, tested reason.
- No orders without explicit approval. Robinhood: only the MCP account (…8486).
