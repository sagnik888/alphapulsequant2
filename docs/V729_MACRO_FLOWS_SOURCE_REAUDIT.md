# AlphaPulse Quant v7.2.9 — Independent Macro/Flows Reaudit

Audit basis: original v7.2.8 packaged ZIP, examined and modified 12 November 2026.

## Reproduced diagnosis

1. Startup macro analysis deliberately requested `scenario=live` without invoking an outbound market-data fetch. The six-factor gate correctly returned `NO_VERIFIED_LIVE_MACRO_DATA` on empty provider cache, which left the entire macro table blank. Preset `crude_spike` computed 28 sector rows offline, confirming the calculator itself was operational.
2. The macro Run button unconditionally set `custom=true` and rejected blank inputs even when a non-live preset was selected. This was a frontend logic bug.
3. Macro observations lasted only in process-local memory. A normal restart could show no observed factors even after a previous manual refresh.
4. Initial HTML markup embedded a fictitious-looking Brent quote `$74.8 (-3.2%)`; the value was not a live observation and did not come from a provider.
5. Flow rows were drawn primarily from the last scan's stock objects. NSE bulk/block disclosed transactions already bundled in `data/deals/*.csv` were not loaded into the frontend independently on startup.
6. The NSE FII/DII acquisition had no dedicated terminal refresh/status view, so a missing, blocked, or unqualified feed was difficult to distinguish from a broken calculation.
7. FII/DII `np.nansum` on missing historical categories silently implied zero flow instead of missing data.
8. Invalid cache date keys could cause the flow-status read to lose even valid cached date context.
9. The frontend shipped prefilled hypothetical deal, FPI and event records that users might mistake for sourced trades.
10. The macro preset validator initially rejected historical `scenario=custom` API calls; this compatible, explicitly hypothetical route was restored and regression-tested.

## v7.2.9 corrections

- Macro scenario: deterministic offline 28-sub-industry analysis now appears with an unmistakable `HYPOTHETICAL` label if verified current factor data is missing; the 6-factor live gate remains fail-closed.
- Presets run without six blank custom shocks. Custom shocks are applied only when explicitly entered. Unknown scenario names/nonfinite or out-of-range factors return HTTP 422.
- Source-qualified Yahoo daily-factor snapshots are written to `cache/macro_factor_observations.json` on explicit refresh and revalidated by observation date on restart. Quotes older than the required TTL become unavailable. This does not create a new real-time source.
- Flows GET `/api/flows/status` exposes cache date, source labels, recent NSE deal disclosures and explicit FPI/market availability. It operates without a stock scan or external network access.
- Flows POST `/api/flows/refresh` is operator-token protected and explicitly attempts external NSE FII/DII and bulk/block downloads; an NSE firewall/blocker never produces synthetic balances.
- Flow matrix displays source-qualified, cached disclosures independently of scanner results and clearly says institution type is inferred from client name, not confirmed beneficial ownership.
- 5/20-session FII/DII sums remain `null` unless all requested observations exist; future-dated and malformed history entries are not promoted to fresh values.
- Removed hardcoded macro spot quote and prefilled transaction/FPI/event examples from dashboard text areas.
- Preserved existing Full Pro layout, guarded paper OMS, account ledgers and existing research APIs and browser asset filenames.

## Verification and security

- Test fixtures only; artificial quotes are not shipped as production market-data records.
- Tests include missing/stale/partial FII/DII, standalone flows API, operator token and origin rejection, invalid macro scenario inputs, dated macro cache retention and expiration, and absence of hardcoded dashboard prices/examples.
- Python compilation, embedded JS syntax, loopback HTTP API integration, and freshly extracted ZIP manifest are checked separately.
- Chromium in this execution environment blocks navigation to localhost with `ERR_BLOCKED_BY_ADMINISTRATOR`; no interactive browser acceptance is claimed.
- The actual NSE/Yahoo provider's reliability must be tested using an authorized network connection; no live broker session, exchange order or confirmed profitable strategy is represented by these tests.

## Remaining development/certification gaps

1. Reliable, authorized NSE and broker subscriptions with a production freshness-service SLA (including exchange trading-day calendar and provider fallback diagnostics).
2. Verified daily FII/DII cash data and audited sector/FPI shareholding disclosures; participant classification from bulk/block client name remains heuristic.
3. Federally/sovreign rate source alignment: US Treasury 13-week yield is **not** the Federal Reserve policy rate, while India 10Y G-Sec remains unavailable without a separate authorized reference.
4. 3,226-stock reference list does not imply 3,226 live data subscriptions, current eligibility, or validated market prices.
5. End-to-end user acceptance on actual Windows 11 and a working broker connection; complete click-by-click UI testing was not possible in the restricted sandbox.
6. Actual broker OMS with certified protective stops, partial fills, exchange rejection handling and restart reconciliation remains a separate implementation and risk certification program.
7. Empirical walk-forward, market-regime validation and forward paper observation before extrapolating accuracy/win rate.

## Official source context

- NSE equity reports and daily bulk/block files: https://www.nseindia.com/all-reports
- NSE bulk and block historical disclosures: https://www.nseindia.com/report-detail/display-bulk-and-block-deals

These references substantiate source categories, not guaranteed third-party access or refreshed readings in the ZIP.
