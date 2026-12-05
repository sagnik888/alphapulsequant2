# AlphaPulse Quant v6.9.0 — v6.8.2 × Gemini v6.7.0 Cash-Equity Hybrid

**Date:** 11 Nov 2026 · **Scope:** NSE/BSE equity cash research, intraday/swing/positional/multibagger screening and simulated funded cash-paper ledger · **NOT F&O and NOT live broker trading**.

## Verified inputs and methodology

- Base was the exact `AlphaPulse_Quant_v6_8_2_Cash_Equity_Pro_Three_Report_Reaudited_Full.zip`; comparison source was `AlphaPulse_Quant_v6_7_0_Equity_Cash_Pro_System (2).zip`.
- Consolidated requirements from the three original documents (preserved in `reference_reports/`): `Hybrid Audit of Quant Reports(1).docx`, `AI_Investing_Prompts_v3_Audited_Rebuilt 2.docx` and `Final_Research_Report(1).docx`. Any F&O-specific, MWPL, Greeks, strike/expiry or actual broker-order requirements are **out of cash-only scope**.
- Inspected and preserved the source of v6.8.2 including `api.py`, `cash_equity.py`, `cash_fundamental_labs.py`, `cash_snapshot_rank.py`, `hybrid_core.py`, `paper_analytics.py`, `static/*.js`, `webapp/index.html` and prior tests. No screenshots or advertised feature names are treated as proof of execution.
- Integrated mathematics from Gemini concepts into a new independent `cash_hybrid_quant.py`. **Unsafe Gemini instant historical-cache fills, caller-supplied price laundering, invented technical scores, hard-coded company financials, fixed-multiplier benchmark returns, and constant PASS/ACTIVE statuses were not copied.**

## Direct feature mapping

| Area / requested feature | v6.8.2 base | Gemini contribution | v6.9.0 disposition |
|---|---|---|---|
| Single HTML/JS/FastAPI terminal | Present | Some extra tabs | Existing unified terminal retained; new quant panel added in cash workspace |
| 3,226 company research reference | Present, historic snapshot | Five-track router | Measured reference count; active quote count and paper token subset remain separate |
| Multi-timeframe technical / trend / macro | Present, limited data | Alternative ranking logic | Existing scanner and rules retained; no invented technical fields |
| Quality/early growth/value/turnaround ranks | Imported annual and Screener snapshots | Five tracks with seeded defaults | Existing sourced ranks retained; no seeded Gemini annual observations |
| Piotroski / Beneish / DCF / 2x scenarios | Present if complete inputs | More sector math/reverse DCF | Existing warning scores retained; added isolated reverse DCF, assumptions mandatory |
| DSR | Missing | Formula | Added consistent daily-unit diagnostic; heuristic cross-strategy Sharpe variance flagged |
| CSCV/PBO | Missing | Formula | Added bounded 4/6/8/10 partition research diagnostic, not a chronological holdout |
| Triple barrier | Missing | Formula/OOF badge | Added next-open/stop-first/gap-sensitive *descriptive labels*, no fake OOF calibration |
| Wilson sizing | Missing | Wilson-LCB Kelly | Added net-payoff limited risk ceiling as a scenario, never an auto-order or independent probability |
| CUSUM/PSI | Missing | Drift monitor | Added explicit-baseline descriptive diagnostics with no OMS side effects |
| Impact/capacity | Only fees | Square-root impact | Added explicit ADV/volatility/half-spread scenario; does not authorize fills |
| Independent benchmarks | Needed | Gemini benchmark multipliers unsafe | Added comparisons requiring distinct explicitly provided daily benchmark series |
| Paper cashbook / FIFO P&L | Present | Simpler weighted averages | Preserved v6.8.2 funded cash accounting, FIFO, NAV fail-closed, trade journal |
| Paper broker order emulation | 13 NSE reference tokens, authenticated LTP | Historical instant match unsafe | Preserved fresh broker tick gate; added low-level adapter write lock |
| Static “ACTIVE/PASS” | Partial status views | Hard-coded statuses | New quant status reads actual counts and quote readiness, never assumes ready |
| User-authorized Screener export | Present | Not equivalent | Preserved source-dated CSV; no website scraping credentials shipped |
| Original DOCX research reports | Present | N/A | Identical unchanged copies retained |

## Specific fixes implemented

1. **Stale test manifest:** updated the obsolete `V670` regression check to `V690`; new independent manifest generated during release packaging.
2. **Inconsistent release identity:** API health/safety/operator/OpenAPI, HTML title/header, `start.bat` and exact-release `open_when_ready.py` now use v6.9.0 identifiers.
3. **New quant math** executes only on explicit supplied inputs; rejects missing/non-finite returns, invalid OHLC, impossible DCF assumptions and incorrectly sized matrices.
4. **Next-open price discipline:** triple-barrier entry never uses the same signal closing price; double-touched candle assumes stop first and gaps use the actual next open.
5. **No false calibration:** barrier label outputs contain `calibrated_probability: null`; DSR and PBO outputs state that no independent deployment proof exists.
6. **Independent benchmark evidence:** strategy comparisons compute supplied benchmarks, not percentages copied from strategy returns.
7. **Quote/fill separation:** no new quant method can submit an order or pass a manually supplied quote into the canonical paper ledger.
8. **Source/coverage UI:** readiness endpoint reports actual active authenticated cash quotes and the 13-token reference map, not 3,226 “tradable” symbols.
9. **Broker write defense:** the Angel One adapter explicitly raises before `placeOrder`, `modifyOrder`, `cancelOrder`, `convertPosition`, GTT and related write routes; read-only endpoints remain usable.
10. **Operator control wiring:** new buttons/select and editable JSON input call authenticated FastAPI methods; validation errors are surfaced, not masked by placeholder success.

## Testing

- **226/226 Python regression tests passed** in this build: 206 inherited/updated, 20 additional quantitative/API/defense tests. Local numerical fixtures are **arithmetic tests, not market returns or verified investment performance**.
- **Targeted Playwright/Chromium frontend tests:** clicked `cashhybrid-readiness`, `cashhybrid-run`, missing JSON error handling, `cashuniv-refresh`, `cashpro-refresh`, intercepted real API responses using a local TestClient bridge. All 5 controls produced expected UI states with **0 JavaScript exceptions** and correct `/api/equity/quant/status` and `/api/equity/quant/dsr` calls. DOM contained **455 button/input/select/textarea elements**, not all individually exercised.
- **All shipped JavaScript:** `node --check` syntax validation performed during packaging; source manifest and fresh-extraction verification performed after package creation.
- **Live-market acceptance:** NOT performed; no authenticated broker account, exchange L2 book, 3,226-symbol quote feed or real cash settlement input was supplied.

## Unresolved priority queue — not misrepresented as fixed

| Priority | Remaining issue / proof needed | Why this release cannot claim full readiness |
|---|---|---|
| P0 | Authenticate today's full NSE/BSE cash security master and token/ISIN mapping, corporate actions, 3,226 coverage | Bundled snapshot and 13-token map cannot certify 3,226 current trade-ready stocks |
| P0 | Authorized quote/depth streaming, freshness, reconnects, per-instrument provider entitlements | Research data is not executable quote evidence |
| P0 | Partial fills, spread/depth and price/volume impact, queue behavior, trading halt/circuit and intraday short MIS closeout | LTP full-fill estimates cannot reproduce exchange fills |
| P0 | Broker contract-note reconciliation, delivery T+1, dividends, splits, DP and physical holdings, tax-year treatments | Fee estimates and FIFO ledger are useful but incomplete cash settlement accounting |
| P1 | Quarterly/annual point-in-time sources with exchange timestamp, revisions and sector-specific nine-vertical forensic metrics | User-declared Screener snapshots alone do not certify factual completeness |
| P1 | Filing/event PEAD, insider, order-book conversions, catalyst source scheduling, thesis falsifiers | Current market/news layers do not establish complete event-history evidence |
| P1 | Purged embargoed walk-forward, matched independent benchmarks with real source histories, OOF calibrated meta labels, negative controls | New research math is only a diagnostic utility until empirical protocols are met |
| P1 | Validated, individually calibrated 2x/3x/5x multibagger outcomes, accounting for delistings/dilution | Scenarios are not realized outcome probabilities |
| P1 | Cash-only portfolio-wide exposure/correlation/sector caps across all strategies and paper dispositions | Existing risk checks only cover a subset of professional workflow needs |
| P2 | Every UI toggle/filter/panel action, persistence across restart, failure and recovery in a real Windows browser | Static references plus 5 clicked smoke controls do not certify 455 controls |
| P2 | Multi-week forward-paper outcomes with authenticated data, drawdowns, actioned alerts and model drift | No evidence of profit or execution efficiency has been established |

### Release classification

**Delivered:** functioning Python/FastAPI + HTML/JS source ZIP, cash-only paper account with guarded pre-existing matching, additional research diagnostics, security hardening and verified local tests.

**Not delivered:** 3,226-stock certified real-time feed, all-horizons statistically validated alpha, full institutional financial-data supply chain, full Windows GUI acceptance, exchange-matched partial fills, reliable automatic MIS square-off, or zero defects. No real broker orders can be submitted.

**Recommended next implementation:** certify a genuine instrument/quote master and exchange-depth-aware partial-fill simulator before claiming “live-equivalent paper trading”; then build complete PIT filings and quantitative forward validation. Do not treat research formula count as measurement of predictive power.
