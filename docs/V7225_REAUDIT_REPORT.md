# AlphaPulse Quant v7.2.25 — Independent Macro, MCX & Flows Reaudit

**Audit date:** 13 November 2026. **Base:** v7.2.24 (`AlphaPulse_Quant_v7_2_24_MCX_India_Treasury_Recovery_FULL_WINDOWS.zip`), inspected directly from the user-provided ZIP. **New release:** v7.2.25. The audit inspected both source code and automated tests, including the FastAPI endpoints, browser-facing Full Pro terminal, factor validation, source adapters, Indian MCX contract data, US Treasury, institutional flows and Windows launcher. This is a **software integrity** audit, not certification of live market sources or real-money trading.

## Findings repaired and verified

| ID | Component | Reproducible v7.2.24 gap | v7.2.25 correction | Regression evidence |
|---|---|---|---|---|
| M01 | MCX status | An expired contract with a recent settlement date counted as fresh | `contract_expired` flag; expired never qualifies for dated coverage | `test_mcx_recent_expired_contract_is_not_counted_as_fresh` |
| M02 | MCX activity | Zero-volume futures settlements counted as fresh observations | `NO_TRADES` label, exclude from dated coverage and downstream directional annotations | `test_mcx_no_trades_is_not_marked_as_qualified` |
| M03 | MCX series | Latest record could be expired while an active expiry existed | Prefer active expiry first; preserve exact-expiry return identity | `test_mcx_prefers_open_contract_to_fresher_expired_settlement` |
| M04 | MCX imports | First 15 alphabetically sorted CSVs could hide newly imported files | Limit applies to latest files by mtime; diagnostic counts skipped files | `test_mcx_recent_operator_files_do_not_get_hidden_by_old_sorted_filenames` |
| M05 | MCX file errors | Stat/size read errors outside import exception guard could abort response | Handle file metadata access inside read guard; report per-file faults | module/API tests |
| M06 | Macro cache | Expired or bad quote could leave obsolete 1/5/20/60-day changes in response/cache | Clear factor-specific shocks and metadata `value` when invalidated | `test_expired_macro_cache_clears_old_shock_fields`; `test_bad_quote_bounds_clear_shocks_but_preserve_other_valid_factor` |
| M07 | MCX frontend | File reload only invoked `GET /api/mcx/india`, so authorized broker was never queried | Preserve read-only CSV reload; add explicit `Refresh mapped MCX broker` using authorized `POST /api/mcx/refresh` | `test_mcx_refresh_button_reaches_authenticated_broker_endpoint_and_preserves_csv_reload` |
| M08 | MCX diagnostics | Broker refresh could be no-op without user-visible reason when disabled/unmapped | `DISABLED_SET_MCX_BROKER_AUTO_1` / `NO_VALID_EXACT_MCX_BROKER_MAPPINGS` statuses | integration/manual contract check |
| M09 | Browser request order | An older live poll could overwrite a newly selected preset | Monotonic request identity and scenario-selection guard | frontend static and JS syntax checks |
| M10 | API shape | GET Macro returned `refresh_job`, POST did not | Unified `refresh_job` metadata on both | API HTTP acceptance + source inspection |
| M11 | Windows identity | Updated release build could fail startup browser/open-when-ready/first-run preflight mismatch | synchronized version/build in FastAPI, browser, startup, preflight, smoke tool | targeted regression reruns |

## What was specifically inspected

- **Six core independent dimensions:** Brent USD/barrel, Henry Hub natural-gas USD/MMBtu, USD/INR, US 10-year yield, US 3-month yield proxy, RBI repo reference. Neither local MCX futures prices nor unverified cached values are allowed to satisfy those international source qualifications. An actual Fed policy rate, Indian G-sec yield and India–US term spread are **not supplied** merely by the current six fields.
- **Five optional international metals:** international USD gold, silver, copper, aluminium and HRC futures remain separate from MCX INR gold, silver, copper, aluminium and rebar.
- **MCX local intelligence:** seven categories, contract expiry, volume, OI, date, source, previous close, explicit stale/expired/no-trades and exact-contract calculation. The MCX website is **not scraped**; CSV authenticity cannot be proven by filename/schema.
- **Official source fallback:** existing US Treasury yield history, Yahoo V8 and yfinance routes, RBI public repo reference, broker history and instrument-unit policy retained. No internet success or genuine latest data was simulated in production.
- **Macro methodology:** 28 sub-industry profiles, six factor sensitivities, compound terms, partial-observed gating, hypothetical presets, optional metals overlay, stock impact, frontend projections. These coefficients are structural analyst assumptions, **not empirically calibrated win probabilities**.
- **Institutional flows:** cached and historical NSE deal disclosures, same-session FII/DII readiness, source-qualified versus unverified amounts and provider diagnostics remain isolated from the commodity pipeline. No authenticated current paired FII/DII observation was obtained in this audit environment.
- **Safety/data provenance:** no fictitious quote fallback, no USD/INR units splicing, no assumption that HTTP 200 means a valid price, no live-order unlock introduced. Historical deal rows cannot substitute for current institutional flows.

## Tests and verification

- **All 52 test files executed in isolated pytest subprocesses.** The initial batch reported 50 files passing; two files had one failure each solely because release-identity assertions expected the former release build and manifest name. Both were corrected and rerun together: **30/30 tests passed**. Final reconciled suite: **665 test cases passing** across all 52 files, **0 known remaining failing regression cases**, **0 timeouts**. This is a reconciled isolated-suite result, not one monolithic uninterrupted run.
- **Seven additional v7.2.25-specific test cases** explicitly cover MCX expiry, zero-volume, open-contract selection, newer imports, stale/bad Macro caches and frontend request wiring.
- JavaScript inline-source syntax checked with Node; Python sources compiled.
- **Clean extracted Windows-package HTTP acceptance (Linux test host): 12/12 expected HTTP responses passed.** Includes `/api/health`, Full Pro page, source diagnostics, read-only Macro/MCX, scenario calculation, and unauthorized write gates. Additional authorized API checks passed: POST Macro scenario returned **28 sub-industry results**, MCX and refresh metadata; POST MCX refresh returned explicit disabled-broker diagnostic when `MCX_BROKER_AUTO=0`. This does not certify native Windows or provider connectivity.
- **SHA-256 release manifest: 295/295 immutable files verified on clean extraction; ZIP CRC: no corrupt members.**
- Clean ZIP integrity and local HTTP acceptance should be rerun on each user's own Windows machine; source manifest and smoke tools are included.

## Boundaries and outstanding work

1. **Real live six-factor/optional-metal coverage is not certified.** Successful fixtures do not establish Yahoo accessibility, entitlement, rate limits or observation timeliness from the user's PC. The system must continue to display missing/unavailable rather than fabricate current prices.
2. **Real MCX feed availability is not certified.** Bring genuine exchange-format futures Bhavcopy files (`data/mcx_import`) or authorized instrument mappings; ensure `MCX_BROKER_AUTO=1` and exact expiry + unit. MCX site terms/licensing may restrict automated access.
3. **Current FII and DII are not certified.** A current, same-session pair from an authorized provider or verified NSE provisional disclosure is required. Historical bulk/block disclosures may be useful context but do not fill that requirement.
4. **Macro predictive accuracy not proven.** Sub-industry elasticities and compound regimes require out-of-sample testing, benchmark calibration, publication-lag modeling and audit of look-ahead/future information before their numbers are treated as investable alpha.
5. **Live brokerage and Windows 11 end-to-end certification were not performed.** Login/account protection, exchange stops, order reconciliation and emergency controls cannot be considered live-execution ready from source tests alone.

## User acceptance checklist

1. Extract the `v7.2.25` ZIP to a **new folder** and use the single `start.bat` (close the old 6080 backend first).
2. Run `Run_Windows_HTTP_Acceptance.bat`; ensure it displays the new release build and local HTTP results.
3. In Macro & Flows, inspect the six-factor and five-metals dated source diagnostics; confirm the factor qualifies only with real history and correct units.
4. Copy recently downloaded genuine MCX FUTCOM Bhavcopy CSV files into `data/mcx_import`; click **Reload MCX files**. Check commodity, expiry, quote unit, date, OI/volume, stale/expired/zero-trades fields against official source files.
5. For authorized MCX broker data, configure exact mapping and permitted access, set `MCX_BROKER_AUTO=1`, then use **Refresh mapped MCX broker**. Read the configuration-specific error message if no broker connection is configured.
6. Check current NSE FII and DII on the **same session**, or keep the dashboard in unavailable/partial state. Re-run a server scan only after provider-status checks; refreshing source tables is not a verified live stock scan.

**Release judgment:** v7.2.25 fixes the reproduced integration defects and passes the offline regression set. It is **not appropriate to describe it as 6/6 live Macro, 5/5 live metals, 7/7 live MCX or fully certified trading-ready** until real sources and Windows host checks are observed.
