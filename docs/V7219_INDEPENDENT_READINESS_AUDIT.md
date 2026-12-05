# AlphaPulse Quant v7.2.19 — Unified Master Operational Readiness Audit

13 November 2026 · Source-level and offline/loopback testing. The original v7.2.18 Unified Master + Provider Recovery archive is the baseline.

## Change set

- Preserves Unified Master equity research, paper portfolio, risk and strategy APIs, Macro Scenario, Flows, stock reference, and historical SQLite bars (38,003 stored observations). The preserved cache is not current whole-universe coverage.
- Adds a bounded, operator-initiated **read-only provider reachability probe**: Yahoo USD/INR, NSE market FII/DII and Upstox NSE-cash FII and DII. It detects HTTP denial/rate limiting, invalid schemas and aged responses separately. It does not import prices, mutate the trading cache, or route orders.
- Adds `/api/system/readiness` reporting macro factor completeness, independently qualified institutional data, authenticated cash-quote count against the reference universe, and explicit OMS/Windows certification blockers. This endpoint does **not** certify full cash-universe coverage or broker execution.
- Adds a dashboard source-check button and readiness/diagnostics links without removing the main Full Pro terminal. Provider probing is subject to the existing local operator-token gate.
- Adds an offline Windows first-run diagnostics script and optional local-provider probe batch script; neither requires disclosure of credentials in the generated report.
- Retains the live order lock. No attempts to certify broker execution without credentials, controlled partial/reject fill tests and independent position reconciliation.

## Independent tests and limitations

- Full isolated Python suite: **46/46 test files passed**, 601 passed tests, according to the saved per-file test results. Test fixtures simulate source responses; these cannot prove real data availability.
- Provider source probes were tested with injected success, 403, invalid JSON, stale data, malformed and missing-token responses.
- The packaged historical SQLite cache is limited to historical tokens and does not demonstrate current 3,226-symbol exchange coverage.
- Genuine NSE/Upstox live FII/DII, six dated qualified Macro factors, fresh complete stock-universe quotes, native Windows 11 first run, browser clicks on the target machine and actual OMS fills **remain unverified or unimplemented**.
- Do not use this research/paper release for unattended live-money execution.

## Windows steps to diagnose actual feed gaps

1. Extract to a NEW folder, run `start.bat` on Windows 11 and verify Python 3.11–3.13 prerequisites.
2. Run `First_Run_Diagnostics.bat` and inspect `output/first_run_diagnostics.json`. It reports whether required modules, source configurations, historical bars and the release checksum are present; it does not contain credentials.
3. Open `http://127.1.0.1:6080/pro` and the diagnostic endpoints `/api/system/readiness` and `/api/data-source/diagnostics`.
4. Run `Test_Market_Providers.bat` after the app has installed dependencies, or use the read-only `Test actual provider access` control in Macro/Flows with the local operator token.
5. Compare provider response status, observation dates and valid values. `VALID_DATED_RESPONSE` means **one source endpoint supplied a dated schema-valid response**, not that six macro factors or 3,226 instruments are available.
6. Broker token names: `UPSTOX_ANALYTICS_TOKEN`/`UPSTOX_ACCESS_TOKEN` for Upstox FII/DII; `MACRO_BROKER_MAP` for exact, unit-compatible benchmark instruments. Do not share token or `.env` files.

## Live trading acceptance still required

Develop a separate, broker-certified OMS with instrument master, account consent, pretrade controls, idempotent create/cancel/modify, exchange-acknowledged protective stops, partial/rejected fill reconciliation, persisted event journal, restart reconciliation, rate limits, daily DD and emergency kill controls. Run authorized broker sandbox and supervised limited-live acceptance before enabling any account order route. This release deliberately leaves the live gate locked.
