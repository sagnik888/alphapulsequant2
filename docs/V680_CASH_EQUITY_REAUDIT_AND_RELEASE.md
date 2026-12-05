# AlphaPulse Quant v6.8.0 — Independent Three-Report Cash-Equity Re-Audit and Upgrade

**Audit date:** 11 November 2026 (Asia/Kolkata). **Input baseline:** `AlphaPulse_Quant_v6_7_0_Cash_Equity_Research_Paper_Full.zip` (current prior release). **Scope:** NSE/BSE CASH EQUITY research, analysis and conditional PAPER trading. Derivatives intentionally excluded. The three original source DOCX files are preserved without edits; see `docs/UNMODIFIED_SOURCE_REPORT_HASHES.md`.

## Executive verdict

This release makes material, testable improvements to paper cash accounting, point-in-time annual-fundamentals handling, source-dated forensic analytics and research decision journaling while retaining the existing scanner, research terminal, broker read adapters and paper risk engine. **Not all proposals in the three reports have been implemented**. This is a system of cash-equity research and conditional paper fills, not an exchange-identical stock simulator, live broker OMS, full forensic investment research terminal or a validated alpha strategy. New data-aware functions are intentionally blank or not rated without supplied authentic data.

**Actual test evidence:** 188 passing bundled automated Python tests, including 19 new v6.8 tests for source-timestamp validity, financial-source conflicts, forensic formula units, bank/NBFC specialization, DCF, multibagger scenario arithmetic, FIFO fee allocation, cash NAV completeness, no-order decision journal, API authorization/integration, DAY order expiry, immutable same-minute NAV history and historical as-of leakage. Node syntax check on new JS and the terminal's inline scripts, Python compileall; ZIP integrity and SHA-256 source copies are checked at release packaging. These checks **do not measure trading accuracy or produce a profit track record**.

## 1. Source review and boundary of interpretation

**R1**: `AI_Investing_Prompts_v3_Audited_Rebuilt 2.docx`, dated 10 Nov 2026, covers 22 prompts, evidence/source timestamps, DCF, forensic governance, strategy tests, portfolio sizing, journal, Indian tax and AI prompt testing. Cash Prompt 15 (options) excluded by user, while quality of general equity analysis remains in scope.

**R2**: `Hybrid Audit of Quant Reports(1).docx` (80 pages), v7.0, specifies Tracks A–F, five-layer funnel, M0–M11 services, sector forensic rules, PIT financial records, 14 UI panels, G0–G9 release gates and mathematical corrections. Track F derivatives and futures/option overlays in D/E are excluded by user. R2's backtested sample arithmetic and simulations are not empirical alpha.

**R3**: `Final_Research_Report(1).docx` (19 pages), v7.0, elaborates F01–F28 and P71–P82 (with P77 excluded for options), validates some arithmetic fixtures, and defines G0–G11. R3 explicitly notes no true PIT market backtest/real OMS certification in its source audit. Its implementation specifications are requirements, not code already present in AlphaPulse.

The original v5/v6 documents discussed by R2/R3 were not separately provided for independent reproduction in this rebuild; this audit relies on their presentation inside R2/R3 and tests executable AlphaPulse code independently.

## 2. Prior v6.7.0 baseline retained

- Unified Windows-compatible local `/pro` FastAPI/HTML terminal, technical charting/scanning, multi-timeframe indicator studies, sector/macro signal panels and costed historical research.
- Cash-only paper order mode with limit, stop protection, max order notional, capital limits, funded buying power, no naked stock shorts and a kill switch.
- Authenticated Angel One NSE-equity read-only quotes for conditional match/mark; delayed Yahoo and historical caches cannot authorize paper fills.
- Audit-linked SQLite order, paper positions, fills, ledger, configurable paper account and local operator token. Real broker order submission remains disabled.
- Existing annual fundamentals importer, quality/early-growth/turnaround/value factor ranking, backtesting and market/source health checks.

## 3. New changes in v6.8.0: tested code paths

### A. Research-accounting separation and FIFO realized P&L

- **Problem:** prior cash overview mixed initial BUY acquisition charges with daily realized P&L. That can make P&L look 'realized' before shares sell.
- **Fix:** `paper_analytics.fifo_report()` reconstructs each BUY lot in fill order and matches later SELLs FIFO, prorates entry charges, separately deducts exit charges, reports gross/net outcomes, winning/losing closes, transaction lot trail, deferred fees and invalid ledger records. The underlying paper account cashbook is unchanged.
- **Endpoint/UI:** `/api/cash/performance` and cash paper performance panel; `/api/cash/overview` now distinguishes `realized_pnl_after_fees_inr` from `legacy_booked_fill_pnl_inr` and `open_entry_fees_deferred_inr`.
- **Caveat:** assumed paper fill prices and charge schedules, not real depository settlement, contract-note fees or tax-lot filing rules.

### B. Portfolio NAV and drawdown are NOT invented when quotes are missing

- **Fix:** `paper_analytics.mark_snapshot()` records only complete fresh authenticated marks for *every* open holding. Missing price, stale quote or marked-over-unauthorized data prevents an equity snapshot; incomplete gaps are not filled with synthetic figures.
- **Endpoints/UI:** `/api/cash/nav/capture` with `/api/cash/performance` observed equity curve, observed peak-to-trough percentage drawdown and daily mark-to-mark change (if at least two marks exist).
- **Caveat:** this is observation-based NAV, not a continuous tick-accurate account replay. Reported DD is a *sampled* minimum; actual between-sample drawdown may be larger.

### C. Source-dated accounting statements and forensic formulas

- **Fix:** `cash_fundamental_labs.py` adds strict CSV with explicit `published_at_utc`, `received_at_utc`, `revision_id`, `source_url`, `statement_basis`, `sector_group` and 30+ optional accounting fields; immutable content hashes. Only disclosures known both at publication and receipt cutoffs can appear in as-of search. Same-timestamp contradictory versions are quarantined.
- **New research:** dimensionally correct nine-signal Piotroski F-score, eight-variable Beneish M-score if inputs present, CFO-cash conversion context. No input imputation. Bank/NBFC/financial issuers are NOT forced through industrial ratios; specialist metrics are displayed and marked incomplete.
- **Endpoints/UI:** `/api/equity/filings/import`, `/api/equity/filings/status`, `/api/equity/forensic/{symbol}` with filing importer/X-ray; blank CSV template shipped.
- **Important:** user-supplied statement source links and timestamps are **not independently verified by NSE or BSE**. The database is versioned, but does not yet meet exchange-certified PIT data requirements.

### D. Cash multibagger and valuation *scenarios*, not prediction

- **Fix:** deterministic 2x/3x/5x arithmetic scenario from explicit EPS CAGR, entry/exit valuation, dilution and dividends; simple discounted FCF valuation, net debt and per-share result from explicit cost-of-capital and terminal-growth assumptions.
- **Endpoints/UI:** `/api/equity/scenario/multibagger`, `/api/equity/scenario/dcf` with corresponding cash research panels.
- **Caveat:** no survival model, statistical event probability, sector peer historical valuation, independent forecast, reverse DCF or investment return evidence. A scenario reaching 2x is **not** evidence of future multibagger probability.

### E. Research decision audit independent of OMS

- **Fix:** `cash_decision_journal.py` keeps immutable and idempotent approved/rejected/abstained observations with source, factor snapshot hash, signal track and stated reason. Tracks: quality/compounder, multibagger, turnaround, value, swing and cash intraday. **No journal entry becomes an order**.
- **Endpoint/UI:** `/api/equity/decisions` GET/POST, candidate ledger panel.
- **Caveat:** counterfactual forward economic outcomes for rejected signals still absent and cannot be estimated without historical quote+decision timestamp data.

### F. Historical annual as-of and paper DAY order longevity

- **Fix:** explicit `asof` basic fundamental screen now uses immutable `equity_fundamental_versions`, skips same-date-only availability and quarantines same-date conflicting revisions; separate default *current-state* table remains as convenience to avoid breaking old imports.
- **Fix:** `hybrid.expire_previous_day_cash_orders()` expires older, unfilled `PAPER_PENDING` requests at the next IST date boundary when a new place, close or tick-reconcile occurs. Releases reservations and logs a hash-chained audit event. This is **DAY-only paper**, not a claim of broker time-in-force or AMO support.
- **Tests:** historical-future-year leakage regression and expiration of old BUY/close intentions without changing already filled tickets.

## 4. User-requested end-to-end workflow: actual implementation versus expectations

| Stage | Current code workflow | Result / boundary |
|---|---|---|
| 1 Find NSE/BSE stock | Existing reference equity universe and data adapters | Broad research universe; no complete live universe |
| 2 Validate research data | Source health and basic filings, enriched manual bitemporal facts | Partially source-qualified; exchange publication not certified |
| 3 Filter/analyze | Technical scanner, four fundamental scores, F/M forensic, DCF/scenarios | Useful research software, not audited comprehensive institutional model |
| 4 Decide & journal | Cash-only candidate journal, source/snapshot/abstention record | Independent of OMS, with no claim of forecast probability |
| 5 Paper BUY | Frontend form -> authenticated API -> cash account/risk -> pending LIMIT | Capital reserved; no position until simulated fill |
| 6 Paper matching | Fresh subsequent authenticated broker NSE EQ tick, open market, crossed limit | Full assumed LTP fill only; not spread/depth/queue exact |
| 7 Paper SELL | Close-only approved up to held quantity -> later tick -> FIFO close | No negative holdings; no actual order API |
| 8 Position risk | Stop/target trigger at later qualifying fresh tick, paper risk engine | Not a broker stop; not a continuous independent watchdog |
| 9 P&L and equity | Holdings mark, cash cashbook, FIFO closed P&L, complete NAV snapshots | Fees modeled; unverified marks show unavailable |
| 10 Session/restart | DAY expiry when next API action reconciles; DB retains positions/fills | Pending orders no longer silently trade next day; independent always-on EOD process absent |
| 11 Audit | Hash chain, idempotent order and decision IDs, automated code tests | Software and accounting validation; live market forward-paper untested |

## 5. Tests and realistic-fill limits

**Executed:** `python -m pytest -q --disable-warnings`: **188 passed**. Node parses `static/cash-labs-v68.js`, `static/cash-pro.js` and single terminal inline JS; Python `compileall` passes. FastAPI `TestClient` covers protected routes, imported financial statements, equity decision logging and forensic calculations; benchmark and macro read-only feeds remain informational only. Cash order paper close, risk limits, cash movements, and next authenticated quote requirements are tested by the existing suite.

**Not executed:** Windows 11 GUI click acceptance; actual authenticated Angel One session and quote stream with subscription entitlements; real NSE/BSE tick/depth historical tape replay; invoice-based brokerage taxes; broad stock-universe no-stale provenance; true broker fill slippage/partial execution; long-run forward paper outcomes; reproducible empirical strategy alpha and full SEBI broker live OMS certification. These remain unverified or out of scope.

## 6. Outstanding high-impact fixes in next engineering cycle (NOT claimed complete)

**P0 Data integrity and paper realism:** effective-dated corporate action/ISIN/security master; exchange-certified filings and quarterly XBRL; all NSE/BSE cash token mapping; tiered authorized quote subscriptions; bid/ask/depth-aware partial fill, realistic gaps and market impact; continuous paper stop/EOD MIS time-close; T+1/DP delivery and settlement; feed audit/replay and startup integrity fixtures.

**P1 Forensic professional research:** sector peer QMJ and valuation medians, fully automated auditor/pledge/RPT disclosures, cash ROIC and reinvestment, banks/NBFC specialist accounting, management/concall, earnings surprise and PEAD, genuine multibagger labels across delisted names, reverse DCF, critical value-trap/balance sheet repair, thesis challenger.

**P1 Quant credibility:** triple barrier with ambiguous-bar handling, purged/embargoed OOS, DSR/CSCV/PBO, source-tagged trial registry, shadow strategy and negative controls, calibrated outcome probabilities, net Kelly only on true labeled/independent events, clustered/bootstrap gap/fee risk.

**P2 Interfaces and operational QA:** complete 14 report-defined tabs (without duplicates), unified signal state, systematic source-specific per-field quality, audited cash tax-year ledger, prompt claim test harness, Windows GUI end-to-end automation and operational fault injection.

## 7. Release classification

**Suitable now:** local source-code research/development, CSV-supported non-predictive fundamental and forensic calculations, accounting-consistent paper OMS studies and offline integration testing.

**Conditionally usable with a verified read-only broker quote session:** observe hypothetical NSE cash limit fills for the supported 13 paper tokens, paper holdings and partial observed NAV; never call them real fills or executable returns.

**Not certified:** all-NSE/BSE live-quote coverage; broker-equivalent real-time matching; full financial source verification; profit/win-rate confidence; production cash-account settlement; any real broker order functionality.

**Decision:** provide full v6.8.0 ZIP as a tested *cash research and paper simulation build*, not as profitable/exchange-certified automation. Future cash P&L and a measurable forward paper strategy track record require actually feeding the authorized market data and running the program during market hours.

See `docs/V680_THREE_REPORT_CASH_ONLY_REQUIREMENTS.md` for the detailed 60-item requirement trace, source comparisons, all 22 R1 prompts and G0–G11 gate statuses.
