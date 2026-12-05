# AlphaPulse Quant v7.2.24 — Independent Data Source Integration and Regression Audit

**Date:** 13 Nov 2026. **Inspected baseline:** User-provided v7.2.23 Windows ZIP containing 296 archive members. **Scope:** All 11 existing Macro/metal series, source recovery/refresher, institutional flows, independent MCX India data, Full Pro Macro & Flows dashboard, security/version/startup integration.

## Baseline defects and gaps

1. **No MCX INR data model:** The original Macro provider mapped only international USD commodity tickers and USD/INR/US Treasury proxies; no Indian exchange contract, expiry, OI or INR local-unit pipeline existed. This was a material *feature gap*, not proof of a Yahoo price bug.
2. **Treating an MCX price as a USD factor would be mathematically wrong:** Brent/WTI/NG/COMEX metals have different deliverables, specifications, geography and currency. They are intentionally **not merged** into a single historical close series, treated as interchangeable or FX-converted without a verified basis differential.
3. **US yields depended on Yahoo and operator broker mappings:** The app had no direct authoritative US Treasury par-yield fallback for 10Y and 3M, leaving two macro channels wholly dependent on unofficial Yahoo access when unmapped.
4. **No MCX refresh/readiness signal in UI/API:** Users could not distinguish a missing Indian quote from a missing international commodity benchmark. Exposes separate seven-contract source coverage now.
5. **Source provenance/freshness hazards:** A downloaded website CSV alone cannot prove authenticity, a zero-volume settlement cannot be called a traded live price, and comparisons across contract expiries cause roll artefacts. The importer labels all three cases explicitly.
6. **Existing unresolved runtime limitations:** v7.2.23's documented 1/6 Macro, 0/5 optional USD metals, missing current authenticated FII/DII and 204 historical deal records are **not cured just by importing MCX**. The current release still depends on actual provider reachability and entitlements.

## Corrections implemented

- `swingscreener/mcx_india.py`: Local official-format CSV ingestion with restricted input directory, bounded files/rows, futures-only filter, whitelist of seven commodity symbols, exact contract-expiry selection, dated closes, PCP/volume/OI, stale and zero-trade tagging, bounded values and missing-field refusal. Only operator-imported **source claimed** MCX is shown, never certified as exchange-authenticated. Optional tokenized broker history uses exact symbol/expiry/unit mappings, is cached separately and re-aged on every read.
- `swingscreener/us_treasury.py`: documented US Treasury XML history via `daily_treasury_yield_curve`, `BC_10YEAR`, `BC_3MONTH`, strict parsing/units/date/size/HTTP checks. Calls are made automatically in production for US yield channels before falling back to Yahoo. Existing `^IRX` factor key is retained for compatibility, but its official 3-month par-yield interpretation is disclosed.
- `swingscreener/macro.py`: official Treasury attempts and source-qualified history checks, with old international futures/yfinance fallback retained. No default values on network failure.
- `api.py`: `GET /api/mcx/india`, operator-authorized `POST /api/mcx/refresh`, independent MCX field in Macro analysis and source diagnostics. Existing risk/OMS authorization behaviour is left intact.
- `webapp/index.html`: dedicated MCX India seven-contract table and manual reload under the existing single Full Pro Macro & Flows tab, preserving separate international USD metals overlay.
- `tools/Refresh_Macro_Metals_Flows.py`: includes independent MCX observation and mapping results in the persisted diagnostics report.
- Windows startup/version and new SHA-256 manifest updated; `data/mcx_import/` excluded from immutable source hashing because it is operator-owned mutable market input. Existing single `start.bat` remains the startup.

## Tested versus not demonstrated

**Confirmed by controlled tests:** MCX CSV parsing, contract and expiry isolation, correct INR units, option/mini/future rejection, missing-close/no-future handling, stale data and 1-day same-contract changes, wrong CSV diagnostics, exact broker mappings, US Treasury 10Y/3M scale, HTTP failure behaviour, API local-only read, operator authorization; previous Macro/Flows/source-recovery and legacy integration tests.

**Not demonstrated:** Successful live MCX or Yahoo data acquisition from the user's PC; broker instrument identity, data subscription, Yahoo unrestricted access, Investing.com license or API; a current full NSE cash FII/DII paired observation; current 6/6 core or 5/5 USD-metals quote coverage; Windows 11 native operation or profitability. The test fixtures are synthetic but **only within tests**; no fictitious market observations are bundled or surfaced as live prices. No certified broker OMS is introduced.

## Required Windows end-to-end verification

1. Verify `start.bat` launches the `v7.2.24` server (no prior port 6080 listener); run `Run_Windows_HTTP_Acceptance.bat`.
2. Import a genuine current MCX futures Bhavcopy CSV into `data/mcx_import/`; click **Reload MCX files**. Inspect original date, exact expiry, source, units and volume/OI. Independently inspect a recently dated observation against the original MCX publication.
3. If authorized, set local exact MCX broker mappings + credentials; enable `MCX_BROKER_AUTO=1`; use `Refresh_Macro_Metals_Flows.bat`, inspect a real broker timestamp and compare exact contract expiry. Do not paste credentials into chat.
4. Run read-only official US Treasury daily XML and Yahoo checks in the refresh report; confirm as-of and units independently. Inspect failed provider attempts instead of treating `HTTP 200` as actual quote coverage.
5. Validate all six core factor histories and five optional international metals *separately*. Check authenticated FII and DII for the **same recent NSE session**; do not mistake 204 old bulk/block disclosures for today's flows.

**Security and scope:** No live-order certification. Existing source-release path checksum verification and local operator token for API writes remain active. MCX market data is for contextual research and does not authorize live trading.
