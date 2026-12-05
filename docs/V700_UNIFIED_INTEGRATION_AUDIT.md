# AlphaPulse Quant v7.0 — Independent Unified Integration & Acceptance Audit

**Scope:** v6.9.3 cash-equity guarded-paper ZIP (authoritative base), supplied v6.9.0 Unified Cash Equity Pro ZIP (feature donor), three original research DOCX reports, single `/pro` terminal. Audit completed 11 November 2026 (IST). All data/price/equity examples in unit tests are labeled mathematical fixtures; no live broker session was connected, no real order sent, no official 3,226-symbol live-data coverage was validated. Software correctness is not strategy profitability.

## Decisions and inherited core

Use the v6.9.3 FastAPI, funded paper cashbook, FIFO lots, cash movements, integrity checks, risk caps, operator authorization, Angel One adapter-level broker-write allowlist, current authenticated broker tick eligibility and protected order lifecycle. Do **not** replace these with donor Unified code. All prior AlphaPulse technical scanners, macro, multi-timeframe/chart, CSV import, annual revisions, risk and paper ledger remain in the package.

## Merge ledger

| Source | Capability | v7.0 status / decision | Evidence & constraints |
|---|---|---|---|
| v6.9.3 | Safe funded cash paper OMS, buy/sell-held, fee-estimated FIFO, audit | **Retained** | `cash_equity.py`, `api.py`, original integration tests; full-fill LTP model remains approximate |
| v6.9.3 | Current authenticated tick gate; Yahoo/history is NOT fill data | **Retained** | `_fresh_authenticated_cash_ticks` and paper reconcile routes; no stale instant fill |
| v6.9.3 | Immutable operator-declared financial revisions | **Retained** | `equity_research_pro.py`; declared as-of is not independently verified public broadcast |
| Unified v6.9.0 | Five cash-only tracks A–E | **Safely reimplemented** | `cash_unified_v70.py:five_track_research`; A/B/C require source-dated imported annuals, D/E require unavailable separately authenticated trading inputs; never synthesize scores |
| Unified v6.9.0 | Nine-sector accounting/valuation requirements | **Safely reimplemented** | `cash_unified_v70.py:sector_profile`; sector only inferred from user-provided industry label, no bank P/E or industrial forensic misapplication |
| Unified v6.9.0 | Cash delivery/MIS fee and impact | **Rebuilt as parameterized scenario** | `cost_scenario` cash NSE/BSE only; itemized fees/rates; no implied broker-confirmed contract note, live fill or personal income-tax calculation |
| Unified v6.9.0 | PEAD / event catalyst | **Rebuilt research diagnostic** | `pead_scenario`; explicit public-time vs decision-time and actual vs expected operating earnings; day-1 outcome is not evidence of announcement-time predictive power |
| Unified v6.9.0 | SAST cash insider events | **Rebuilt research diagnostic** | `insider_event_scenario`; dated source reference and event classification, no default filing or implied exchange verification |
| Unified v6.9.0 | Concall guidance credibility | **Rebuilt descriptive diagnostic** | `concall_scenario`; 6+ matched forecast/actual quarters and source reference, no implied transcript authentication |
| Unified v6.9.0 | Five-state market regime | **Rebuilt research diagnostic** | `regime_scenario`; all market breadth, trend, VIX/term structure and correlation observations explicitly supplied; cannot adjust paper RMS or authorize entries |
| v6.9.3 / Unified | DSR, PBO, triple barrier, reverse DCF, Wilson, CUSUM, independent benchmarks | **Inherited verified research functions from base** | `cash_hybrid_quant.py` and `cash_walkforward.py`, no fake strategy benchmark multipliers |
| v6.9.3 | NSE EQ reference 3,226, 2,065 historical EQ matches and token importer | **Retained with strict labels** | `cash_universe_readiness.py`, `cash_master_reconcile.py`; only 13 fixed paper token mappings and no 3,226 live feed entitlement evidence |
| Unified v6.9.0 | Synthetic seeded financials / cache instant paper fill | **Excluded intentionally** | No imported `swingscreener/equity_cash_pro.py` (donor contains unsafe seed and instant market-fill routines) |
| Unified v6.9.0 | Artificial benchmark/NULL placebo returns | **Excluded intentionally** | use only independently supplied benchmark return series from `cash_hybrid_quant.py` |
| Unified v6.9.0 | Static 20-case fault PASS and all 14 ACTIVE badges | **Excluded** | new `/api/equity/unified/status` reports 15 measured/limited prerequisite statuses, never asserts certified readiness |
| Unified v6.9.0 | Tokenless loopback mutation bypass; bundled `operator_token.txt` | **Excluded** | previous base middleware requires token for sensitive reads and all POSTs; package excludes output, sessions, `.env` and tokens |
| Unified v6.9.0 | Raw broker mutation methods | **Excluded** | v6.9.3 adapter forbids real trading requests; F&O/Greeks routes remain disabled |

## Frontend and backend integration

- New panel `#v70-unified-panel` is part of the original single `/pro` Research workspace: five-track as-of date/limit/run/readiness, industry/accounting requirements, parameterized cash-costs, PEAD, promoter insider, guidance and five-state regime JSON scenario selection.
- `static/cash-unified-v70.js` is loaded with the existing source files and calls **only** `window.ap64AuthorizedFetch`; all new POST requests pass through the original operator-token and origin/loopback middleware. JSON fields have server-side numerical, date and product validation.
- API routes: `GET /api/equity/unified/status`, `GET /api/equity/unified/tracks`, `POST /api/equity/unified/{method}`. No new endpoint changes cash, quote state, order mode, portfolio risk settings or broker sessions.
- Control source inventory: 318 HTML controls (235 with IDs, 235 referenced; 83 without IDs), while the runtime DOM test saw 468 controls (235 with IDs). These are inventory counts, not full functional certification.
- Measured readiness values include absence of current authenticated quotes, depth, clearing confirmation, unverified financials, and disabled live broker execution; no artificial green checks.

## Test evidence

1. Fresh ZIP v6.9.3 base regression: **265/265 Python tests passed**.
2. v7.0 merged regression: **286/286 Python tests passed**, comprising base regressions plus 21 new merge checks. New cases cover track availability/as-of leakage, sector model applicability, fee arithmetic and invalid F&O product rejection, PEAD publication-time lookahead, five market regimes, real-source references for SAST/concall, missing-data handling, API authorization and unchanged cash ledger.
3. Headless Chromium loading the **real dashboard JS** and using isolated FastAPI TestClient: **32 UI interactions**, **55 API calls**, **0 JS exceptions**. This includes the new Unified as-of track ranking, backend readiness and six scenario selectors, plus the original ten quantitative diagnostics, stock-universe filter and selected paper-account controls.
4. `node --check` for every shipped JS file: PASS. `python -m compileall` and OpenAPI import: PASS.
5. Manifest SHA-256 verified for distributed source files; original three DOCX source reports unchanged. Clean extraction and full test suite run from packaged ZIP were performed during release acceptance.

## Explicit outstanding engineering limitations — NOT fixed by this merge

| Severity | Limit | What is required |
|---|---|---|
| P0 | 3,226 historical reference rows != current NSE/BSE trade eligibility | current official instruments/ISIN and corporate actions plus authenticated broker master/entitlements |
| P0 | Only 13 preexisting paper quote tokens; not full market | broader licensed cash live feed, per-symbol dynamic token authentication |
| P0 | Last-traded-price full fills, no real queue/L2/partial fills | broker-authorized L1/L2 streaming and replay/partial fill + latency models; L1 math scenario alone is insufficient |
| P0 | No complete MIS cash shorting and mandatory square-off | coherent intraday cash lifecycle, permission/settlement/short exposure rules and market clock |
| P1 | No independent exchange PIT financial history for all stocks | source-verified filing broadcast times, standalone/consolidated and sector-specific primary filings, revisions and delistings |
| P1 | PEAD/insider/concall are user-supplied diagnostics only | authentic timestamps, price and realized outcome histories, true prior forecast availability and out-of-sample evidence |
| P1 | No independently validated multibagger win rates/probabilities | multi-year survivorship-safe financial + trade-adjusted returns, dilution, corporate actions, base-rate calibration and forward outcome checks |
| P1 | Charge and tax scenarios not exact contract notes | broker fee schedules, contract-note reconciliation, exchange-effective dated levies, audited tax-year ledger |
| P1 | Only targeted browser/API workflows tested | complete 468 runtime-control UAT, settings persistence/readback, cold/restart, 401/429, disconnect, outage and Windows 11 acceptance |
| P1 | Long-term order protections and exchange settlement not certified | independent OMS and simulated position watchdog, market-depth reconciliation, clearing holiday/corporate-action settlement |
| P2 | Offline tests ≠ live-market alpha / safe real-money trading | multiweek authenticated forward paper, untouched walk-forward and actual exchange/broker certification before considering a separate live OMS |

**Verdict:** v7.0 is a *source-gated, cash-only unified research-and-guarded-paper hybrid* with improved research breadth, while retaining the v6.9.3 accounting/safety foundation. It is **not** a no-bug guarantee, an exchange-equivalent trading simulator, an authenticated 3,226-symbol live feed, or a real-money trading terminal. Real broker order submission remains disabled by design.
