# AlphaPulse Quant v6.6.1 — Build, Integration & Validation Report

**Date:** 6 November 2026 (IST)  
**Package:** `AlphaPulse_Quant_v6_6_1_Unified_Research_Paper_System_Corrected.zip`  
**Starting codebase:** v6.6 Integrated Research & Paper Full System, not v6.5.1.  
**Other source compared:** v6.5.2 paper OMS, fundamentals and safe-expression capabilities.

## Verdict

An integrated **local research + guarded paper simulation** source release was built with the API, HTML terminal, supporting JavaScript, data-quality controls, database migrations, restored financial-screen and expression math, broker-quote dependent reconciliation and dedicated regression tests. It **is not** a production/live broker execution release. No real-money order dispatch was enabled.

## Coverage of verified v6.6 regressions

| Priority | Former defect / lost capability | Status in v6.6.1 |
| --- | --- | --- |
| P1 | v6.5.2 11-column paper positions fail to fill under v6.6's 9-column insert | Fixed: additive schema migration and explicit named SQL columns; both earlier layouts tested |
| P1 | Unauthenticated job stop and scanner start | Fixed for job-control and sensitive mutation routes; UI updated to send token; anonymous 401 tested |
| P1 | Future 2027 year falsely classified old daily bar as fresh | Fixed: no automatic trust beyond bundled calendar year, source-labelled user-supplied year import |
| P1 | Silent fallback to an alternate temporary operational SQLite DB | Fixed: explicit failure if configured DB unusable, rather than silently changing account/state |
| P1 | Paper stop and target dropped from filled positions | Fixed: persisted levels, operator edit with tightening only and bounded risk, operator-reconcile-only level simulation |
| P2 | Stop-loss gap pricing unrealistic | Fixed: long stop uses worse of stop/tick; short stop uses worse of stop/tick, targets use set level, no optimistic price improvement |
| P2 | Paper order amend, close preparation and MTM missing in frontend | Restored: amend form with backend RMS recheck, close-prefill without fabricated price, fresh-quote-only MTM in position table |
| P2 | Missing financial screening ROE, FCF and custom filters | Restored: ROE median, aligned FCF/PAT ratio, minimum years/minimum ROCE/maximum debt ratio fields |
| P2 | Restricted expression sqrt/log/round/floor/ceil/nz removed | Restored as allowlisted math; non-finite or invalid operations yield NaN rather than infinity/zero |
| P2 | Wrong UI version and missing chain head prefix | Corrected UI title/banner and local audit-head identification |
| P2 | Scenario paper risk/cost preview reduced | Restored indicative notional, stop-distance risk and one-side fee preview; backend RMS remains authoritative |
| Supply chain | Source integrity not valid after code changes | New version-specific release manifest with SHA-256 and ZIP integrity check |

## Data and engine integration

**Single frontend:** `/pro` is the canonical screen. HTML communicates with FastAPI through same-origin routes; `pro-unified.js` handles operator orders, and `hybrid-ui.js` handles paper risk, position MTM, fundamentals, calendar and research diagnostics. Buttons making protected scanner/portfolio mutations send the stored operator token. `/tv` and `/classic` use the same terminal.

**Backend:** `api.py` serves workspace, data reads, authenticated job actions and guarded paper endpoints; `hybrid_core.py` provides risk and order-ledger calculations; `hybrid_fundamentals.py` processes source-labelled filings; `swingscreener/safe_expression.py` handles restricted quantitative formulas; `swingscreener/sessions.py` supplies session/date quality control. Historical OHLCV and all-stock catalog remain separate from account/paper ledger.

**Paper arithmetic:** opening intents are *not* filled until subsequent operator-driven reconciliation on later authenticated fresh Angel One cash last-trade ticks. Matching is simulated at the limit rather than a favorable tick. A long stop crossed downward is simulated at `min(stop, tick)`; short crossed upward at `max(stop, tick)`; a target crossed at its set target. Realized trade P&L uses signed position quantity and entry average, with estimated fees; MTM unrealized P&L unavailable when tick is absent, invalid or stale. Amendments and tightened stops are rechecked for maximum stop risk and portfolio heat.

**Annual fundamentals:** `ROE_median = median(ROE_year_1…ROE_year_n)`; `FCF_conversion_percent = 100 * sum(FCF_valid_years) / sum(PAT_corresponding_years)` only with valid years and positive PAT sum. Unknown values do not become invented fundamental signals.

**Calendar:** after the bundled 2026 reference calendar, daily-bar recency is not trusted without explicitly imported provenance-labelled future-year schedule. An upload is a reference *provided by the operator*, not independent exchange verification. F&O calendar and option expiry are not proven.

## Verification performed

| Check | Result |
| --- | --- |
| Full offline pytest suite, including old quant research regression tests | **111 passed, 0 failed** (`151.59s` on Linux tool runtime) |
| Targeted new integration tests for database, paper math, auth and safety | **12 passed** (included in full suite) |
| Focused post-UI amendment source changes | **26 passed, 0 failed** |
| Python module compilation | **Passed** |
| Node syntax check of both standalone UI modules and extracted inline UI JavaScript | **Passed** |
| Release SHA-256 manifest | Verified all shipped files (see package verifier) |
| ZIP archive integrity (`ZipFile.testzip`) | **Passed** |
| Extracted package API smoke test | `/api/health` 200, `/api/safety` 200, `/pro` 200, anonymous `/api/stop/scan` 401, anonymous paper positions 401, live execution false |
| Broker production data and Windows desktop startup | **NOT TESTED** |
| Full 3,226-stock coverage, full Pine v6 parity, stock-picking win rate / profitability | **NOT VALIDATED** |
| Real broker order placement or stop execution | **Intentionally disabled** |

**Source data limitation:** The bundled historical market cache has 38,003 bars across **seven tokens** while the reference catalog lists 3,226 companies, with unresolved mappings; this release does not fabricate missing coverage. The historical cache is a research fixture, not a current exchange-certified feed.

## Installation safeguards

1. Extract the ZIP into a new folder; do **not overwrite** the original installation.
2. Review `README.md` and the included `docs/V661_FIX_MATRIX.md` and `docs/V661_INTEGRATION_AND_VALIDATION.md`.
3. Back up your legacy operational SQLite DB **after shutting down the old application or through SQLite's safe backup method**. Only then copy the safe backup to the new `output/alphapulse.sqlite3` to trigger additive migration. Check counts and audit ledger.
4. Run `start.bat` on Windows with Python 3.11+, network for first-run dependencies and unused local port 6080.
5. Authenticate using the locally generated `output/operator_token.txt`, protect the token, and use broker credentials **for authorized quote research only**.
6. Run `python tools/verify_release_manifest.py` and `test.bat` for local verification. Never enable real execution based on this simulated test evidence.

## Remaining production blockers

Market-wide current licensed feed and correct symbol/token/ISIN mapping; NSE/BSE full exchange/special sessions for future years and option expiry; independent Pine-versus-Python cross-timeframe tests; unattended and crash-safe broker OMS; broker-authoritative order/fill/stop monitoring and reconciliation; audit-pinned market and financial data; validated realistic options margin and charges; concurrency/performance tests; actual Windows startup and UI testing; strategy out-of-sample and forward profitability validation.

**Release classification:** offline-validated research and guarded PAPER simulation, **not unattended/live-money-ready**.
