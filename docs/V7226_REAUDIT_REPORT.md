# AlphaPulse Quant v7.2.26 — Independent Deep Macro, MCX & Flows Reaudit

**Audit date:** 13 November 2026  
**Audited input:** the user-provided `AlphaPulse_Quant_v7_2_25_Macro_MCX_Flows_Reaudit_FULL_WINDOWS.zip`.  
**Upgraded output:** `AlphaPulse_Quant_v7_2_26_Macro_MCX_Flows_Deep_Integrity_FULL_WINDOWS.zip`.  
**Scope:** source and data integrity, Macro/MCX/Metals/Flows pipelines, browser↔API synchronization, operational jobs, regression and packaging verification. This does **not** certify real-time feeds, a broker account, live order management, historical predictive edge, or returns.

## Summary

The v7.2.25 offline tests passed, but the additional failure-first tests reproduced erroneous MCX coverage, incorrect instrument classification, contradictory contract closes, extreme daily returns, source-cache bleed, and an international futures quotation discrepancy. The v7.2.26 correction does not replace international USD benchmarks with MCX INR futures and does not substitute assumed values for missing current data. The existing stock selection and paper-trading UI are retained.

## Reproduced defects, implemented fixes, and regression evidence

| Finding | Reproduced v7.2.25 defect | v7.2.26 correction | Verification |
|---|---|---|---|
| D01 — MCX missing volume | FUTCOM record without any volume counted as `1/7` qualified coverage | Imported records require known, positive volume; keep their quote visible with `UNVERIFIED_VOLUME` warning | `test_missing_volume_is_diagnostic_not_qualified` |
| D02 — wrong instrument | `FUTIDX` row labelled `GOLD` was treated as a Gold commodity future | Only `FUTCOM` instrument rows qualify for commodity-futures importer | `test_futidx_row_named_like_commodity_is_not_accepted` |
| D03 — same-contract conflicts | Different close prices for identical contract+expiry+date counted without conflict diagnosis | Material same-session conflicts suppress qualification and directional percent change; flag `CONFLICTING_CLOSE` | duplicate conflict and identical-close tests |
| D04 — implausible previous close | ₹140,000 compared with ₹100 created `+139900%` as though genuine | Changes above 40% in either direction are quarantined as suspect; retain date/quote as diagnostic | `test_outlier_previous_close_suppresses_false_direction` |
| D05 — mixed-source history | Prior day's close of a different provider could be used in the 1D comparison | Same source and same expiry required when reconstructing previous close; no inferred rolling adjustment | `test_no_previous_close_from_different_source` |
| D06 — MCX broker cache shrinkage | A short new broker download overwrote longer previously cached exact-contract history | Merge and deduplicate broker history by key+expiry+date, within a bounded recent history | `test_broker_rolling_cache_does_not_erase_prior_exact_contract` |
| D07 — Macro cache scope | A recently cached observation could be reused across independent `Config.cache_dir` settings | Explicit resolved cache identity, re-evaluate when config changes | `test_macro_cache_isolation_by_operator_configuration` |
| D08 — returned object mutation | Nested factor metadata could be mutated by a caller and alter future results | Deep defensive copies for cached Macro responses | `test_macro_cache_response_is_defensive_copy` |
| D09 — cached factor aging | A cached factor could remain qualified for up to 60 seconds after an as-of boundary | Revalidate date, source status, price and shocks on every response even in the 60s window | `test_macro_cache_reages_even_inside_60_second_ttl` |
| D10 — MCX HTTP stall | Authenticated MCX broker refresh executed in the request handler; sequential broker calls could stall the browser | Authorized POST schedules daemon task; read-only GET status; job lock; UI polls job completion and fetches local snapshot | `test_mcx_refresh_is_nonblocking_and_authorized` |
| D11 — stale frontend MCX render | Overlapping MCX snapshot reads could render in completion rather than request order | Monotonic frontend request identity; ignore superseded responses | static+endpoint tests |
| D12 — Yahoo adjusted commodity close | Yahoo V8 `adjclose` adjustment could replace actual futures market settlement (fixture 101 -> 50.5), distorting observed USD commodities | Preserve unadjusted daily close for `market_session_date=True` Macro/across-assets, retain existing adjusted-equity route | `test_yahoo_cross_asset_preserves_unadjusted_contract_close` |
| D13 — UI short-rate source | Constant UI label implied a specific `^IRX` series even when official US Treasury par yields were selected | Label displays the short-term-yield *proxy* with Treasury/`^IRX` distinction | HTML regression+Node syntax |
| D14 — file churn | A disappearing file during MCX newest-file ordering could raise `OSError` | Guard `stat()` during enumeration; malformed/import failures remain diagnosed without a server crash | MCX file tests + defensive inspection |

**Anomaly policy:** the ±40% daily MCX price move threshold is a conservative rejection threshold, **not a calibrated prediction rule**. An outlier may be genuine; it remains available as a diagnostic for operator review but is not used as an independent directional signal. Same-date conflicting source prices are quarantined rather than silently averaged or treated as a reliable market observation.

## Source hierarchy and numeric model

- **Six core Macro factors:** Brent USD/barrel, Henry Hub USD/MMBtu, USD/INR, US 10-year percentage yield, US short-term 3-month/13-week yield *proxy*, and RBI official repo reference. Price/yield units, shock history, as-of dates and bounded values must independently qualify; otherwise 6/6 is withheld. ^IRX / Treasury 3-month rates **must not be described as the Fed policy target**.
- **Five optional USD international metals:** gold (USD/troy oz), silver (USD/troy oz), copper (USD/lb), aluminium (USD/metric tonne), and US Midwest HRC (USD/short ton). Optional coverage is separate from core 6/6 readiness and from INR MCX categories.
- **MCX Indian commodities:** Gold, Silver, Copper, Aluminium, Crude Oil, Natural Gas and Steel Rebar, keyed by exchange symbol and expiry. Operator-imported EOD files are *not exchange-origin authenticated*. Broker historical closes are source-tagged but **not** real-time executable quotes. A missing source remains missing; prices are not converted from MCX INR contracts to substitute for unrelated USD benchmarks.
- **Official Treasury:** retrieved via the published year/month-scoped XML feed; 3M *par yield* and 10Y par yield are treated as dated yield observations, not interchangeable with CBOE index price scales or the FOMC target rate.
- **Flows:** authenticated Upstox `/v2/market/fii` and `/v2/market/dii` or provisional NSE cash-market disclosures. Source-qualified FII and DII must match in date and qualify as current; bulk/block disclosures and legacy cached reports are not replacements for institutional cash activity.
- **Impact math:** 28 sub-industry sensitivity profiles and second-order regime rules remain analyst-authored structural assumptions, **not trained coefficients, verified forecasts or calibrated stock win probabilities**. Observed incomplete factors cannot grant live Macro rankings.

Source references (verified publicly during the audit): MCX official data-feed product description `https://www.mcxindia.com/technology/datafeed`; US Treasury official XML documentation `https://home.treasury.gov/treasury-daily-interest-rate-xml-feed`; Upstox 2026 analytics announcement `https://upstox.com/developer/api-documentation/announcements/analytics-apis/`; NSE provisional FII/DII page `https://www.nseindia.com/reports/fii-dii`.

## Regression and acceptance verification

- Baseline before repairs: **59/59** focused Macro/MCX/metals/integrity tests passed, despite the documented untested defects.
- New deep-integrity suite: **13/13** tests passed, including a deliberately first-failing Yahoo adjusted-close fixture.
- **53 test modules / 678 test cases reconciled as passing** using isolated pytest subprocesses: the initial inventory run reported 52 pass modules, one module with a stale `V7225_RELEASE_SHA256.txt` release-identity expectation (10 pass + 1 fail), and zero timeouts. That assertion was correctly updated for the new manifest and the entire module rerun **11/11 passing**. This is a reconciled per-file result, **not** a single uninterrupted full-suite run.
- **Release verification passed:** full Python compilation, **2 inline browser JavaScript scripts and 12 standalone JS files** syntax checked, immutable release manifest **299/299 SHA-256 checks passed** on a clean ZIP extraction, archive CRC clean, and **16/16 packaged read-only HTTP acceptance checks passed** from the extracted copy. Acceptance includes GET Macro/live and shock scenario routes, MCX source/refresh status, original Pro dashboard, auth rejections, and invalid-scenario rejection.
- **Authorized local integration passed:** `POST /api/macro/analyze` returns consistent `mcx_india` and `refresh_job` diagnostics. With insufficient current qualified Macro inputs, the *live* scenario correctly returns no invented 28-sector ranking; the separate `crude_spike` **hypothetical** preset produces 28 sub-industry rows with `scenario_mode=HYPOTHETICAL_NOT_LIVE`. An authenticated `POST /api/mcx/refresh` returns without blocking, and the status endpoint reports `NO_QUALIFIED_BROKER_OBSERVATIONS` with broker integration disabled (`0/7`), rather than claiming data recovery.
- These packaged checks verify request/response integration, source-policy fail-closed behaviour and release integrity **offline**; they are not evidence of actual external quote, provider-account, broker-stream, or Windows deployment readiness.

## Important outstanding limitations

1. **6/6 genuinely current Macro factor coverage is not confirmed on the user's Windows or broker connection**. Rate limits, Yahoo response shape, provider entitlement and external reachability cannot be certified by mock fixtures.
2. **5/5 international metals and 7/7 MCX Indian commodities are not independently live-verified**. MCX requires genuine operator-downloaded Bhavcopy files or explicitly authorized and mapped broker instrument histories; its public pages must not be treated as an unrestricted streaming API.
3. **Current authenticated paired FII/DII was not retrieved from a real account** in this environment. The available methods do not warrant fabricating an authenticated provider response.
4. **MCX operator files cannot be cryptographically authenticated solely by header/date/price checks**; negative/zero/undocumented volume and conflicting closes are explicitly marked unavailable for qualified interpretation.
5. **Macro profitability/forecast accuracy and trade execution safety are not certified.** Real-money use requires properly timestamped historical replay, publication-lag and roll modeling, out-of-sample calibration, broker entitlement checks, and an independently certified OMS with stop/reconciliation/kill-switch behaviour.
6. **Windows 11 actual operation is not certified from Linux.** Use the included single `start.bat` and HTTP smoke tool on a fresh Windows extraction, then inspect every factor's source, status, freshness, units and provider errors.

## Installation and verification

Extract v7.2.26 into a new Windows folder. Close any prior server using port 6080, and launch only the new `start.bat`. Run `First_Run_Diagnostics.bat` and `Run_Windows_HTTP_Acceptance.bat`; confirm the displayed `release_build` matches `7.2.26-macro-mcx-flows-deep-integrity`. In Macro & Flows, inspect missing-factor reasons and all five optional metals separately. Import genuine `FUTCOM` Bhavcopy CSVs into `data/mcx_import/`, click **Reload MCX files**, and inspect contract/expiry/volume/change warnings. To refresh broker MCX, configure exact approved contract mappings and credentials, enable `MCX_BROKER_AUTO=1`, then click **Refresh mapped MCX broker**; pollable status reports only the attempt's actual outcome. Current NSE cash FII/DII still needs successful real source acquisition.
