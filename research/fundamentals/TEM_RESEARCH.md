# Tempus AI (TEM) — fundamental research note

As of 2026-11-23. Price $57.24, market cap $10.4B, EV ≈ $11.0B. 52-week range
$40.77–$89.09; the stock is 36% off its 2026-09-29 high after a six-session,
−25% slide into 11/17 (beta ≈ 3.5, AI-complex selloff, Personalis overhang).
Engine score 56/100 (fair) — payload `out/fundamentals/TEM_2026-11-23.json`,
tear sheet https://claude.ai/artifact/S3eRFxnNpY8ponQYzhzWnu (TEM tab).

Store: `data/fundamentals/TEM/` (Robinhood lane + FY2025 10-K facts; Q3'26
10-Q facts in `tenq` notes below). `sources.validate("TEM")` → ok, 2 years
reconciled.

## What the business is

Two segments. **Diagnostics** (74% of 9M26 revenue): oncology NGS (xT solid
tumour, xF liquid, xR RNA), hereditary cancer testing (Ambry Genetics, acquired
2025-02-03), and MRD (Personalis' NeXT Personal, which Tempus has distributed
exclusively since 2023). **Data & Applications** (26%): Insights (multimodal
data licensing to pharma), Trials/Next, AI applications. The flywheel is that
sequencing generates the data pharma licenses, and the licences fund the
sequencing. ~50M patient records, >80% outside oncology, from >8,000 providers.

## Past earnings — seven prints since the June 2024 IPO

| Quarter | Reported | Revenue $M | YoY | EPS est → actual | Notes |
|---|---|---|---|---|---|
| Q1'25 | 2025-05-06 | 255.7 | +75% | −0.27 → −0.24 | Ambry consolidated from Feb 3 |
| Q2'25 | 2025-08-08 | 314.6 | +90% | −0.34 → −0.22 | FY25 guide → $1.26B |
| Q3'25 | 2025-11-04 | 334.2 | +85% | −0.25 → −0.11 | first positive adj. EBITDA ($1.5M); FY25 → $1.265B |
| Q4'25 | 2026-02-24 | 367.2 | +36% | −0.14 → −0.04 | FY25 $1,271.8M (+83%); FY26 guide ~$1.59B rev / ~$65M adj. EBITDA |
| Q1'26 | 2026-05-05 | 348.1 | +36% | −0.25 → −0.13 | FY26 → $1.59–1.60B |
| Q2'26 | 2026-07-30 | 382.5 | +22% | −0.20 → −0.04 | GAAP NI +$5.6M on unrealized gains; FY26 → $1.595–1.605B; PSNL deal 7/20 |
| Q3'26 | 2026-11-02 | 411.5 | +23% | −0.13 → +0.07 | adj. EBITDA $25.6M; FY26 → $1.60–1.605B |

Pattern: 7/7 EPS beats, revenue beats of roughly 1–2% where consensus is
known (Q3'25 $334.2M vs $328.7M; Q3'26 $411.5M vs $409.4M), and a $5–10M
guidance nudge almost every quarter. Adjusted EBITDA guidance has stayed at
~$65M all year while revenue guidance crept up, i.e. the beats are being
reinvested, not dropped. The headline deceleration from +85% to +23% is Ambry
lapping (FY25 Diagnostics revenue $955M included $363M of Ambry); the engine's
"decelerated 78pp" flag is that artefact.

Q3'26 composition:
- Oncology revenue $172.6M, +28%; unit volume +32% (accelerating).
- Hereditary $111.3M, +3% — lapping 2025 share gains from a competitor's
  financial trouble; unit growth "returned to low double digits" in Sep/Oct.
- Data & Applications $108.1M, +33%; Insights +29%; YTD licensing bookings
  >$550M.
- MRD ~12,000 tests in the quarter (vs 4,700 in Q4'25); only ~15% of the
  sales force sells it, gated by reimbursement.

Margins and cash:
- Gross margin 53.8% (FY23) → 55.0% (FY24) → 62.7% (FY25) → 64.8% GAAP /
  65.9% non-GAAP in Q3'26. Diagnostics 62.4%, Data & Apps 71.5%.
- Operating loss barely moved: −$61.0M (Q3'25) → −$56.9M (Q3'26). The gap to
  adjusted EBITDA is stock comp: $50.8M in Q3 incl. payroll tax; SBC was 9.8%
  of revenue in FY25 and 13.6% in 9M26 — rising, not falling.
- GAAP net loss −$14.9M in Q3 flatters: it includes +$42.8M unrealized gains
  on marketable equity securities (largely the Personalis stake). Ex-gains
  the quarter is roughly −$58M.
- Operating cash flow −$214M (FY23), −$189M (FY24), −$218M (FY25), then
  −$71.6M for 9M26 vs −$181M a year earlier. Capex ~$21M/yr, so 9M26 FCF ≈
  −$88M. Stated policy: reinvest two-thirds of incremental gross profit, let
  one-third drop; "after another couple years, that flips."

Balance sheet (2026-09-30): cash $590M; marketable equity securities $259M
($47M current + $212M non-current, mostly the PSNL stake that extinguishes in
the merger); the "$854M cash and marketable securities" headline includes
both plus $5M restricted. Debt: $750M 0.75% converts due 2030 (conv. $84.19,
8.9M shares), $460M 0% converts due 2032 (conv. $69.26, 6.6M shares), $176M
convertible promissory note; revolver and term loan repaid. Net debt ≈ $0.5B.

Quality-of-revenue flag: related parties are a quarter of Data & Apps.
9M26 revenue from Pathos AI (Lefkofsky co-founded) was $65.9M and from SB
Tempus $6.2M — ~25% of segment revenue, ~6% of total. The October BMS/Pathos
Alzheimer's licence ($55M over 5 years) is also paid by Pathos.

## Valuation

| Basis | Multiple |
|---|---|
| P/S, trailing twelve months ($1,509M) | 6.9x |
| EV / 2026 guide ($1.60B) | 6.8x |
| EV / 2027 consensus ($1.98B, +24%) | 5.5x |
| Own history since Aug 2025 (engine) | 19th percentile; median 7.9x, range 5.3–13.5x |

Natera trades ~14x sales (Fool, 11/19). Street: 11 Buy / 12 Hold / 0 Sell,
mean target $89.6 (range $70–120). Post-Q3: Jefferies up to Hold / $70 from
Underperform / $35; BTIG $100, Cantor $92, Baird $92, Needham $89, H.C.
Wainwright $85. 2027 EBITDA is the live debate: TD Cowen cited 7% vs 11%
margin consensus ($140M–$220M on $1.98B); management would not confirm either.

## Catalysts, dated where possible

1. **2026-11-30 — Personalis vote.** ISS and Glass Lewis in favour; close
   "late in Q4" or early 2027, regulatory review already cleared. Terms: $16.25
   per PSNL share, floating ratio capped at 0.3356 TEM shares (cap binds below
   $48.42), Tempus may pay cash for up to 50% of shares. Dilution: up to ~18%
   of Class A at the cap, ~15% at $57, ~7.5% if the cash election is used in
   full. PSNL Q3'26: revenue $25.6M, 13,157 NeXT Personal tests, operating loss
   −$35.5M in the quarter, i.e. ~$140M/yr of burn Tempus absorbs. Management:
   "even absorbing their losses we still expect improvements in EBITDA."
2. **2027-01-01 — xT CDx pricing.** Tumour-only FDA approval (2026-05-29)
   moves the whole solid-tumour DNA portfolio onto the FDA-approved xT CDx and
   its ~$4,500 Medicare ADLT rate, vs ~$2,900 LDT. Management: "about $80
   million of uplift in oncology ASP in 2027" — ~5% of 2026 revenue at nearly
   100% incremental gross margin. Target ASP ~$750 higher "over the next
   couple years."
3. **2027-02-23 (tentative) — Q4 print and first 2027 guide.** Consensus
   revenue ~$1.98B; the EBITDA margin (7% vs 11%) and how PSNL losses are
   netted are what the stock will trade on.
4. **2027 — MRD reimbursement.** Medicare covers three MRD categories for
   2026; colorectal is the next expected. Sales-force ungating is explicitly
   tied to coverage, per-test gross profit expected positive around mid-2027,
   with growth weighted to 2H27–2028. Management frames MRD as a "$20B+"
   market and expects to be "number 1 or number 2."
5. **xF+ liquid biopsy PMA.** New assay version "under design controls";
   slides cite ~$550 ASP uplift on approval. No submission or decision date.
6. **Pharma data contracts (visibility 2027–2029).** AstraZeneca renewal
   (8-K 2026-11-18): $200M of fees over 2027–2031 with a $32M/yr floor, term
   extends to 2032 if unmet. BMS: up to $137.5M over five years (Oct 2026).
   Merck/Moderna: multi-year collaboration on individualized neoantigen
   therapy commercialization, no dollar figure.
7. **Smaller optionality.** FDA 510(k) clearances for ECG-PH (2026-08-24) and
   ECG-MR (2026-09-28); 100,000-whole-genome research platform (multi-year);
   SB Tempus (Japan JV). Trial matching has been de-emphasised: "I do not
   think it is going to scale into a billion dollar business."

## Risks for a multi-year holder

- **Dilution compounding.** Diluted share count 63M (2023) → 120M (2024) →
  174M (2025) → 181M (Q3'26); PSNL adds up to 18%; converts add 15.5M shares
  above $69/$84; SBC at 13.6% of revenue. Per-share value grows well behind
  the company.
- **Reimbursement.** CLFS/PAMA rate pressure (asked about hereditary;
  management sees no material impact and expects rates to drift up), and MRD
  coverage timing, which gates the PSNL thesis.
- **Hereditary has stalled at +3%**; the 2025 growth was partly borrowed from
  a competitor's stumble. Low-double-digit units is the recovery case.
- **Not GAAP profitable**, and the Q3 GAAP figure is flattered by mark-to-
  market gains on the PSNL stake.
- **Beta 3.5.** The engine attributes −35pp of the 1-year return to the name
  itself; the 5-day −19.5% was mostly own-name. This moves 3x the tape.
- **Governance and related parties.** Founder Class B super-voting; ~25% of
  Data & Apps revenue from Pathos and SB Tempus.

## Engine caveats

- The "2-for-1 split" correction is a false positive: the 2023→2024 share
  jump is the IPO and preferred conversion. It only touches pre-2024 counts,
  which sit outside the valuation window, so the P/S history is unaffected.
- TEM tags diluted shares in thousands; `valuation.py` now rescales against
  the vendor count (this run was the first filer to need it).
- Quality bucket (47) penalises negative ROE and net margin, which are
  structural for a reinvesting growth company; read it with the cash-flow
  trajectory, not the level.
- Surprise bucket uses only the beat rate: EPS estimates are negative, so the
  percentage-surprise metrics are undefined.

## What would change the read

Up: 2027 guide with ≥10% EBITDA margin after PSNL; MRD colorectal coverage;
hereditary units back to mid-teens; SBC falling as a share of revenue.
Down: ADLT rate challenge or CLFS cuts on xT; PSNL burn not shrinking by
mid-2027; another equity-linked raise; related-party share of Data & Apps
rising rather than falling.

## Sources

Robinhood MCP (fundamentals, financials, earnings, ratings, SEC facts for the
FY2025 10-K and Q3'26 10-Q); Q3'26 press release (8-K ex. 99.1, 2026-11-02);
Q3'26 call transcript (Motley Fool); AstraZeneca amendment 8-K (2026-11-18);
Personalis DEFM14A / SC 13E3 / 10-Q; convert pricing 8-Ks (2025-07-03,
2026-05-12); Investing.com Q3 slides summary; analyst notes via Investing.com,
Benzinga, MarketBeat; Natera multiple via Motley Fool (2026-11-19).
