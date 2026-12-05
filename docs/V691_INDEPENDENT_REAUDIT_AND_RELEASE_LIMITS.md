# AlphaPulse Quant v6.9.1 — Cash-Equity Hybrid: Independent Re-Audit, Fixes and Acceptance Evidence

**Build input:** Exact shipped v6.9.0 ZIP, freshly extracted and baseline-tested, not an earlier unshipped working tree.  
**Comparison basis:** The three original DOCX reports inside `reference_reports/`, plus the stated v6.8.2 × Gemini v6.7.0 hybrid design. Original DOCX files remain byte-identical.  
**Scope:** NSE/BSE **equity cash** intraday, swing, positional, multibagger research and funded simulated paper trading. **No F&O, no live broker writes.**  
**Review time:** 11 November 2026. No authenticated real-time account or exchange depth feed was supplied for end-to-end market acceptance.

## A. Independent baseline reproduction

The exact input v6.9.0 archive passed `226/226` pytest tests on fresh extraction. That validates the original suite but not every feature advertised by three research reports. Source inspection confirmed the quant functions are data-gated and the angel adapter contains a second live-order write barrier. It also confirmed significant limitations: only 13 reference NSE tokens for paper matching, last-trade-price full-quantity hypothetical fills, incomplete source-dated financial coverage, no exchange-level queue/fill certification and incomplete UI runtime acceptance.

## B. New reproducible findings and corrections

| Finding | Severity | Where | Repair in v6.9.1 | Evidence |
|---|---|---|---|---|
| RMS used `PAPER_CAPITAL_INR` from current environment instead of the funded account's immutable `seed_inr`; after changing the configuration, risk percentages and max ticket size could be materially wrong | **High** | `hybrid_core.limits`, `snapshot`, `evaluate`, `apply_simulated_fill`, `protect_paper_position` | Pass SQL connection to the risk-limit calculation; derive actual capital from `cash_equity_account`; cap configured max notional by that capital; retain environment only for initial funding | New tests change initial ₹50,000 funding to a ₹10 lakh environment and prove RMS still uses ₹50,000 and rejects oversized opening ticket |
| On each DB startup, unmatched `paper_fills` rows could be reconstituted into cash movements, silently legitimizing any later orphan row | **Critical accounting integrity** | `cash_equity.initialize` | Historical replay is allowed only at first creation of `cash_equity_movements`; later unmatched fills remain defects, never receive cash automatically | Corrupt-fill regression proves `FILLS_WITHOUT_CASH_MOVEMENT` and blocks new paper order |
| Cash balance sums did not expose a dedicated broker-independent ledger-vs-FIFO integrity report | **High** | `cash_equity`, `api.py` | New read-only `GET /api/cash/integrity`: cash conservation, fill↔movement bijection, FIFO holding quantity, errors, real funded risk capital, legacy migration count | API authorization and corruption tests; status sourced from actual DB, not fixed PASS |
| Trading activity could be accepted even with an orphan fill or FIFO holding mismatch | **High** | Paper order intake and reconcile | Paper open admission and simulated matching fail closed on integrity errors; cancel remains available for risk cleanup | Tests confirm 409 on orphan cash record, and no paper fills on corrupted account despite test fixture tick |
| Paper dashboard had no visible accounting-integrity/readiness state | **Medium** | `webapp/index.html`, `static/cash-pro.js` | Frontend refresh now requests the same protected `/api/cash/integrity` data and displays pass/block and actual risk seed | Headless Chromium bridge shows cash/lot status from real backend with no JS exception |
| Releases and automated startup might select wrong installed system if version metadata inconsistent | **Medium** | API health/safety/OpenAPI, browser, launcher, release checker, tests | Synchronize exact `6.9.1-cash-equity-hybrid` identifier; regenerate release manifest; retest extracted ZIP | Tests and exact build ID checks |

**Important scope note:** The accounting audit is an *internal conservation and lot-integrity test*. It is not a real broker contract-note audit, a proof of settled shares, or a certification that any paper fill was executable. Legacy reconstructed histories are explicitly counted and status-labelled as estimates.

## C. Three-report requirements — merged Indian cash-equity disposition

The reports are research/design specifications, not finished programs. We kept valid do/don't requirements and deliberately omitted their F&O-specific contracts.

| Dimension | What the reports require | Verified in v6.9.1 | Remains missing / cannot be certified |
|---|---|---|---|
| Identity / M0–M4 | ISIN/series/effective-dated master, PIT source timestamps, adjusted histories, corporate actions, provenance | 3,226 reference-company explorer, source-dated imports, identity mismatch flags | Independent current NSE/BSE certification for all companies; delistings/revisions/corporate-action PIT data; full authorized quote entitlement |
| Investment tracks | Separate quality compounders, early growth/multibaggers, turnarounds, swing/intraday; no universal quality blacklist | Heuristic factor ranks, cash labs, equity technical scanner, multibagger *scenarios* | Validated 2x/3x/5x outcomes, track-specific baseline histories, complete company financial archives |
| Accounting / forensic | Beneish, Piotroski, QMJ; bank/NBFC sector exceptions; related parties, auditor and pledge alerts | Piotroski/Beneish with input constraints; data-gated partial sector logic | Full QMJ, nine-industry accounting breadth, filings-backed governance & auditor chronology |
| Valuation | Intrinsic range, reverse DCF, scenario/negative-case tests | Explicit-input reverse DCF and research scenarios | Automatic primary-source data, credible WACC source, cash-flow line-item reconciliation, industry-specific models |
| Catalysts | PIT earnings/PEAD, guidance, insider dealings, promoter events, capital allocation | Existing news/macro overlay, partial event monitoring | Exchange timestamp lineage and research-proven PEAD, order-win, insider/concalls detectors |
| Model diagnostics | No synthetic alpha masquerading as empirical; triple barrier, CSCV/PBO, DSR, missing-data abstention, calibrated probabilities | Eight separately tested opt-in quant diagnostics, next-open barrier logic, explicit unverified statuses | Genuine purged out-of-sample calibration, forward-paper dataset, independent controls with authentic historical labels |
| Cash risk / paper OMS | Realistic cash buying power, stop/target, long-only portfolio unless MIS shorting separately certified, no broker orders | Funded cash ledger, FIFO accounting, paper limit orders, close-only sell, daily caps, risk persisted to funded capital, integrity gates | Bid/ask & depth-aware partial fills, queue position, MIS short and square-off certification, delivery settlement/DP corporate actions |
| Operational UI | One backend and terminal, every setting wired, source/uncertainty status, persistent audit | Unified `/pro`, source-reference control inventory, targeted runtime browser flows, audit API | Click-by-click Windows proof for all controls, data source/setting persistence for each workstream, authenticated broker test |
| Source discipline | Never use LLM-recalled prices, fabricated financials, synthetic benchmarks, F&O costs in cash trading | Quant requires explicit supplied observations; conservative source label; price matching only for fresh authenticated map | Full live-source completeness and licensed market feed validation |

### Strict financial/data rules retained

- **Do not** infer live signed trade flow or L2 depth from bar OHLCV or EOD delivery data.
- **Do not** quote calibrated probabilities, model win rates, multibagger odds or live trade readiness from software fixtures.
- **Do not** use older financial revisions in a point-in-time study if publication timestamps make them unavailable.
- **Do not** auto-migrate financial/price values from browser-supplied input into paper order fills.
- **Do not** silently treat the 3,226 reference companies as 3,226 verified live-tradeable equities.
- **Do** measure Indian-cash fees explicitly as an estimate; actual contract notes, DP charges, taxes, settlement and statutory versions require independent integration.

### Excluded by scope

Derivative Greeks, F&O ban/MWPL calculations, futures/options lot and expiry handling, index option exercise STT, derivatives strategy execution, derivatives account Greeks, and ALL real broker order placement.

## D. Coverage facts actually checked

The bundled 3,226-row reference set classifies against its *historical NSE snapshot* as follows:

| Status | Count |
|---|---:|
| NSE EQ symbol + ISIN match | 2,065 |
| NSE non-EQ series | 185 |
| ISIN match but symbol changed/unknown | 149 |
| ISIN non-EQ series | 23 |
| Symbol/ISIN conflict | 28 |
| No NSE snapshot match | 776 |
| **Total reference rows** | **3,226** |

Actual preexisting paper-match token map: **13 NSE cash instruments**, not 3,226. No live feed was authenticated in this audit. Missing current verification is **not** a coding-test failure that can be solved by renaming a symbol or manufacturing a token.

## E. Test matrix and limits

| Test class | Evidence | Result |
|---|---|---|
| Baseline exact v6.9.0 ZIP | `pytest -q` after fresh extract | 226 passed |
| Revised v6.9.1 Python suite | Original suite + new risk and accounting tests | **235 passed** |
| New risk and integrity cases | Funded-account mismatch, cap mismatch, orphan fill, FIFO inventory corruption, new-order block, cancellation escape, reconcile block | **9 passed** |
| UI static source references | All controls with `id` referenced somewhere; reference alone is not a handler proof | 223/223; 305 static controls, 82 lack IDs |
| Chromium + FastAPI integration | Actual DOM click/change/input → authenticated API → visible result | **15 interactions**, eight quant methods, no JS exceptions |
| JavaScript | Node `--check` all shipped JS | Passed |
| Broker write lock | Existing regression tests for direct Angel adapter and API live-lock | Passed; no live orders enabled |
| Release integrity | Full SHA-256 source manifest and independent archive verification | Verify after packaging |

**Browser acceptance limitation:** 455 rendered interactive elements were observed, but only 15 targeted interactions were run. The rest cannot responsibly be labelled complete end-to-end certification. Browser tests used local deterministic software fixtures and did not perform a Windows desktop session, authenticate a broker, or acquire exchange depth.

## F. Remaining release blockers prioritized

**P0 / must not claim complete:**

1. Acquire a current official Indian cash security master and legitimate broker feed with validated NSE/BSE symbol/ISIN/token mapping for the intended universe. Do not silently make unmapped references paper-tradable.
2. Replace single-LTP full-fill assumption with audited bid/ask, volume, partial-fill and queue-aware model, conditional on actual market-data permissions. Until then, 'fills' are hypothetical.
3. Add robust session-driven MIS lifecycle (short sells only if explicitly governed), market halts/circuits, broker restart and mandatory square-off; prohibit assumptions of guaranteed stops.
4. Validate actual settlement T+1, security corporate actions, charges and adjustments against independent provider/exchange records.

**P1 / research quality:**

5. Primary-source quarterly/annual PIT facts for the complete covered universe, with audit lineages and survivorship handling.
6. Complete nine-sector forensic/accounting logic, filings/catalyst chronology, true multibagger outcome labels and turnarounds.
7. Purged walk-forward, empirical calibration, nested holdout, independently observed benchmarks and long forward-paper evaluation.

**P2 / operational acceptance:**

8. Exhaustive controls/settings/toggle/panel browser acceptance (including negative-path and persistence/restart cases) in Windows 11 with actual connected data.
9. Continuous latency/refresh/quote-reconnect/broker-limit evidence, alert effectiveness and restart recovery logs.

## G. Final classification

**Delivered:** Reproducible and releasable **v6.9.1 cash-equity research + limited paper-trading software** with improved capital risk denominator, safer legacy migration, accounting diagnostics and cash-OMS integrity gating; authenticated data required for any fill simulation. All real broker writes remain disabled.

**Not established:** 3,226 actively eligible live-quoted stocks; exchange-identical fills; complete institutional financial research across every company; statistically demonstrated trading alpha; 100% GUI acceptance; production certification or a guarantee of being bug-free.
