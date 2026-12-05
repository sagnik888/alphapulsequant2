# AlphaPulse Quant v7.2.13 — Independent Macro & Flows Recovery Reaudit

Audit date: 12 November 2026. Source: supplied `AlphaPulse_Quant_v7_2_12_Macro_Flows_Provider_Hardened_FULL_WINDOWS.zip`. This is a static-code, isolated regression and loopback-HTTP audit, **not** an authenticated NSE/Upstox/Yahoo production feed certification.

## Reproduced failure mechanisms

1. **Observed macro incomplete:** clean v7.2.12 starts with only one qualified factor (RBI repo reference) of six. The five international/market inputs remain missing until authenticated remote observations arrive; this is **not** a crash of the scenario engine. An explicit hypothetical preset returns 28 sub-industries. A valid observed recommendation must never be inferred from missing inputs.
2. **Flows data not current:** cached bulk/block NSE disclosures return 52 symbols across 204 rows, but the NSE market-level FII/DII cash series is missing. Disclosure transactions do **not** supply market-level FII/DII net flows.
3. **Missing broker-first FII/DII source:** v7.2.12 only downloaded market-level flows from the NSE public webpage. An authenticated Upstox read-only FII/DII cash API can provide broker-first flow data, but was not connected.
4. **Refresh job race:** concurrent manual or scheduled refresh calls could both enter before the worker acquired the job lock; duplicate provider requests and contradictory status could result.
5. **Partial verified macro evidence:** the prior observed endpoint returned no matrix until 6/6 factors qualified. This hid even independently dated, verified partial observations. Partial calculations cannot be treated as a complete trade recommendation.
6. **Windows auto-open gate:** `tools/open_when_ready.py` checks exact release_build and must match backend to open the Full Pro terminal. Mismatched versions silently skip browser opening.
7. **Historical test data:** original package is missing the bundled SQLite OHLCV history that some inherited v6 chart tests require. This is not repairable by inventing prices. An example legacy test checks for `SHARED_SQLITE_15M_AGG` with no backing bars and fails.

## Implemented changes

- New credential-aware Upstox NSE cash FII/DII read-only fetch (`/v2/market/fii`, `/v2/market/dii`, `data_type=NSE_EQ|CASH`, `interval=1D`), using local `UPSTOX_ANALYTICS_TOKEN` or `UPSTOX_ACCESS_TOKEN`; no token included in package. Validates response schema, timestamps, future dates, currency and finite/nonnegative buy/sell values.
- Converts **INR monetary amounts to ₹ crore using division by 10,000,000**, recording per-source provenance. If no usable Upstox observations or historical coverage, falls back to public NSE with stricter validation. For the same date and category, authenticated Upstox takes precedence over NSE.
- Macro observed mode can display a **28-sector partial-sensitivity matrix only if at least one valid non-RBI market factor is present**. Missing factor contributions are `null`, composite impact is `null`, confidence/bonuses cannot imply a tradable signal, and 1/6 RBI-only remains unavailable. Preset calculations remain explicitly hypothetical.
- Refresh lock acquired **before** starting worker; duplicate clicks return `ALREADY_RUNNING`. Macro refresh job status includes factor coverage and missing names, and source state is not fabricated.
- Preserved Full Pro UI while showing partial evidence warning, source status, outstanding factor gaps, and Upstox/NSE attempt diagnostics. Corrected version labels and exact Windows browser-open version gate to `7.2.13-macro-flows-recovery`.
- Updated stale test assertions that literally expected the previous version; unchanged functional expectations in those files. Added 10 targeted negative-path tests, all pass.
- Included release SHA-256 manifest and excluded mutable imported data, local caches, credentials and generated paper-account databases from code-signature enforcement.

## Verification evidence

- Untouched baseline v7.2.12: **55/55 focused macro and flows tests passed**, despite unavailable live market observations.
- Upgrade: **65/65 focused Macro/Flows tests passed**, including **10 new tests** for Upstox INR→crore normalization, token absence, invalid/future timestamps, wrong segment, broker preference and partial macro safety, and refresh job serialization.
- Isolated cross-component regression sweep: in the **33 non-legacy test files**, original first run recorded 435 passed, 11 release-identity assertion failures, and 1 skipped. The 11 outdated assertions were corrected and their affected nine files retested: 179/179 passed. The complete 33-file sweep was not rerun as one final process after those assertion changes. The computationally heavy v6 legacy test file exceeded a 115-second time limit; a selected six-test subset produced 5 passed / 1 failure caused by absent historical 15-minute SQLite bars. Thus **the complete legacy suite is not fully green**.
- Genuine loopback Uvicorn HTTP: **10/10 acceptance checks passed** including health, Full Pro HTML, observed macro, hypothetical scenario, flows, admin protection (401) and untrusted-origin rejection (403). Application explicitly binds to `127.1.0.1`, not `127.0.0.1`.
- Browser: Chromium navigation was blocked by this execution environment's administrator policy (`ERR_BLOCKED_BY_ADMINISTRATOR`). Interactive browser acceptance **not verified**. Inline dashboard JavaScript passed Node syntax check.
- Real Upstox/NSE/Yahoo fetch: tested only with **mocked provider responses**, not authenticated internet feed; no broker secrets were available. Successful remote acquisition and reliable full-market coverage remain unverified.
- No synthetic OHLCV inserted; no broker orders enabled; paper fills do not constitute certified actual execution.

## How to validate on Windows 11

1. Extract into a fresh folder. Install Python 3.11–3.13 according to launcher requirements. Run `start.bat` from this folder, which opens `http://127.1.0.1:6080/pro` after the expected v7.2.13 health version.
2. Use a local, non-shared `.env` and a valid Upstox token with access to the NSE cash FII/DII endpoints (`UPSTOX_ANALYTICS_TOKEN` or `UPSTOX_ACCESS_TOKEN`). When no token is present, the program falls back to NSE; unreachable sources must appear as unavailable. Do not embed credentials in shared ZIPs.
3. For the six macro factors, configure exact equivalent and unit-checked broker mappings, where supported; otherwise Yahoo fallback is used for supported series. The RBI rate uses its own separately dated official reference. INR crude futures must not substitute for USD Brent without a validated conversion.
4. Open Macro Scenario > Observed Data; inspect the 6-factor coverage, observation timestamps and refresh job. A complete observed 28-industry matrix requires six qualified factors. The partial matrix never authorizes trades.
5. Open Institutional Flows > status; verify FII/DII values carry independent dates and source labels. Press Refresh; inspect Upstox versus NSE attempts, last error, and provider response. Remember that historical bulk/block transaction disclosures are not market-level flows.
6. Confirm live orders remain disabled until independently certified broker OMS, fill reconciliation, protective exchange stops and risk controls are integrated and acceptance-tested.

## Outstanding gaps

- No real external broker/NSE/Yahoo credentialed integration test in this environment; current 6/6 macro factor coverage and current market FII/DII cannot be asserted.
- Missing historical OHLCV SQLite data prevents inherited scanner/chart tests from completing; stock-universe coverage not restored artificially.
- Native Windows and real Chromium UI acceptance blocked/unperformed.
- Broker live OMS, stop protection and restart reconciliation not certified.
- Strategy win rate, realized return and drawdown not established by mocked and regression tests.

**Conclusion:** v7.2.13 corrects reproducible state and ingestion defects, improves transparent partial data reporting, and adds provider-aware NSE cash FII/DII acquisition logic. It is not a guarantee that provider endpoints will be accessible from every Windows network or that market data will be complete at startup.
