# AlphaPulse Quant v7.2.12 — Macro and Flows Provider Hardening

Release date: 12 November 2026. Parent: user-supplied AlphaPulse Quant v7.2.11 ZIP.

## Corrected

1. Rejected HTML, invalid CSV column shapes, future-dated deal rows, and bad prices or quantities before NSE bulk/block disclosures enter the cache; existing valid files survive failed provider responses.
2. Added bounded official NSE historicalOR CSV fallback when NSE daily bulk/block CSV is missing/invalid. This is a best-effort official source, not a guaranteed externally reachable feed.
3. FII and DII last observations are independent, with separate as-of dates. Incomplete or nonmatching days are labeled PARTIAL, never silently zeroed or jointly hidden.
4. Manual Macro and Flows refresh operations run in background threads behind authenticated POST endpoints and report progress through local GET endpoints, preventing browser stalls during external timeouts.
5. Official RBI homepage read-only policy check runs daily and on manual macro refresh. Unchanged official rates inherit only previously verified effective dates; changed rates are not qualified until a verified decision/effective date exists.
6. A valid policy rate but missing historical rate-change information no longer causes invalid observed macro arithmetic or is treated as a complete six-factor scenario.
7. During a macro refresh, retain individually date-qualified preceding observations and display in-progress state, rather than blanking previously valid values.
8. Observed macro factors require an actual dated 5d/20d change history, not merely a fresh latest price. Missing histories are marked CHANGE_HISTORY_UNAVAILABLE instead of becoming zero-impact shocks.
9. Preserved the existing single Full Pro terminal, all earlier API aliases, risk controls, local origin and operator-token protections, and live-order lock.

## Test evidence

- 33 isolated regression files were run during the build. Five long-standing source-data-dependency tests in `test_cross_legacy_v6.py` fail because the supplied release lacks historical bars; the source inputs were not fabricated. The newer factor-change qualification was regression-tested and an obsolete fixture updated to supply its purported 5-day change. One old macro-test mock needed signature compatibility, corrected and rerun.
- Targeted new v7.2.12 source-integrity regressions include NSE false-200 HTML, CSV schema/date checks, archive fallback, FII/DII independent dates, RBI official unchanged/changed/unreachable cases, and authenticated nonblocking refresh routes.
- Chromium actual UI bridge executed 40 actions and 72 backend calls with no JS exception (including both new refresh controls and hypothetical/observed Macro modes). This is not native Windows or live provider certification.
- Real broker, Yahoo and NSE external market-data delivery remain dependent on credentials, official source availability, local networking, and applicable source terms. The app does not synthesize live prices.

## Operational constraints

Macro observed full causal sector rankings require six qualified dated inputs: Brent, Henry Hub, USD/INR, US10Y, US13W and official RBI change; WTI is optional. A preset is always a separately labeled hypothetical analysis. NSE FII/DII amounts are disclosure records, not trade-by-trade broker quotes. Cash FPI beneficial ownership is not authenticated from client name alone. No autonomous real-order OMS is certified. Native Windows cold-install testing and forward performance testing are still outstanding.
