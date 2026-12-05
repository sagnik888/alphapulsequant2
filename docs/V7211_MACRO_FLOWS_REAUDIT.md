# AlphaPulse Quant v7.2.11 — Macro / Flows Reliability Audit

Date: 12 November 2026. Base: full user-supplied v7.2.10 Windows ZIP.

Confirmed defects corrected:
1. Flows lacked an independent startup/periodic NSE FII/DII data acquisition worker; added hourly read-only fetch, separate from the macro 15-minute worker.
2. FII/DII API failed silently on blocked, malformed, future-dated and nonfinite records; added response validation, atomic cache writes and dated provider-attempt diagnostics.
3. NSE bulk/block data failure did not expose HTTP errors; added explicit diagnostics.
4. Invalid/empty deal import files could raise an exception in load_deals; header-only files now return empty status without HTTP 500.
5. Negative quantities, invalid transaction sides and future deal dates now fail closed.
6. Yahoo Treasury-yield history could normalize values above 15 individually, manufacturing shocks when historical scale mixed; now requires 21 comparison observations in a single consistent scale.
7. Observed Macro factors now report completeness (0–6 qualified) and missing names; incomplete data remains non-actionable.
8. User's Macro Run button could unexpectedly convert the live observed mode into hypothetical analysis when all six boxes were filled; now custom hypothetical is explicitly selected.
9. Dashboard automatically polls local Flows status; restart/version/manifest rules updated.

Verification:
- 448 passing Python tests across 32 isolated test files (one historical old manifest assertion corrected and rerun).
- Five pre-existing legacy failures remain because test_cross_legacy_v6.py assumes historical chart/scanner bars and unregistered synthetic symbols absent from v7.2.10; one cache-dependent test skipped.
- Ten new targeted v7.2.11 cases and an additional new header-only regression (11 total) passed.
- 16/16 real loopback HTTP acceptance checks passed, including /pro, /api/flows/status, live and hypothetical/custom macro, authorization and origin checks.
- JavaScript syntax validated with Node. Full interactive browser and native Windows startup are not verified here.
- Broker-connected macro historical series, Yahoo availability, actual NSE FII/DII and bulk/block outbound refresh were not independently verifiable without credentials/network acceptance. Never substitute synthetic prices or make live-return claims.

Flows depends on the NSE participant reporting endpoint; Yahoo stock prices and broker LTPs cannot replace official FII/DII cash figures. This build is research / guarded paper only. Autonomous live OMS is not certified.
