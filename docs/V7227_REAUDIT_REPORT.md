# AlphaPulse Quant v7.2.27 — Fourth Independent Macro, MCX & Flows Reaudit

**Audit date:** 13 November 2026  
**Base release:** `AlphaPulse_Quant_v7_2_26_Macro_MCX_Flows_Deep_Integrity_FULL_WINDOWS.zip` (actual uploaded ZIP).  
**New release:** `AlphaPulse_Quant_v7_2_27_Macro_MCX_Flows_Hardening_FULL_WINDOWS.zip`.  
**Scope:** Macro market factors, dated source validation, official Treasury feed, MCX imported/broker contract history, FII/DII source-handling preservation, browser ↔ API diagnostics, regressions, release integrity and local HTTP checks.  
**Limit:** An offline integration test is **not** evidence of a live broker entitlement, verified current market-data coverage, native Windows success, or profitable forecasting.

## Executive findings

Previous v7.2.26 tests failed to cover seven additional classes of source-integrity and synchronization risk. Five new failure-first scenarios were reproduced and failed on the untouched v7.2.26 engine; an additional cross-factor as-of scenario failed after the first repair pass. All received explicit corrections with tests. In contrast to earlier releases, **six individually qualified observations do not automatically imply a synchronized cross-market state**.

| ID | Reproduced defect in v7.2.26 | Repair in v7.2.27 | Guard |
|---|---|---|---|
| A01 | A historical MCX broker row retained an `AUTHENTICATED_` source tag after broker mapping was disabled; it counted as `1/7` qualified | A cached broker row is **diagnostic-only** unless its stored exact contract-map fingerprint still matches the enabled operator mapping | `test_mcx_cached_broker_quote_without_current_mapping_does_not_qualify` |
| A02 | An unmatched cached broker close could outrank an equally dated valid operator Bhavcopy close, then trigger a false cross-source conflict | Select valid eligible contract quotes before diagnostic-only ones; ignore unmapped broker rows when comparing same-session settlements and prior closes | `test_mcx_expired_or_unmapped_broker_quote_cannot_hide_valid_operator_quote` |
| A03 | A Yahoo/provider daily DataFrame with two materially inconsistent closes for one session was collapsed by `groupby(...).last()`, fabricating a 50% crude shock in the fixture | Reject conflicting same-day quoted series (`CONFLICTING_DAILY_CLOSE`) instead of silently picking the last | `test_macro_rejects_conflicting_same_day_provider_candles` |
| A04 | Duplicate US Treasury XML entries with conflicting same-date par yields were resolved arbitrarily by last record | Quarantine dates with inconsistent duplicate yields; exact duplicates remain admissible | `test_treasury_conflicting_duplicate_date_is_quarantined` |
| A05 | A February 20-session rate calculation could omit December of the preceding year when January had fewer than 22 dated sessions | Load prior calendar-year Treasury rows in both January and February, using the official documented yearly endpoint | `test_treasury_february_bootstrap_loads_previous_year_for_20_day_shocks` |
| A06 | All six core factors could pass individual 7-calendar-day freshness tests, despite a lagging daily instrument producing a nearly week-old cross-asset date mix | Add strict **maximum four-calendar-day** observation-date spread across five daily market factors. RBI repo is event-driven and excluded from this daily spread, but remains independently verified. A date mismatch withholds `is_live_synced` even at `6/6` individual coverage | `test_macro_all_six_factors_present_but_asof_mismatch_is_not_synchronized`; allowed-alignment counterpart |
| A07 | The Macro dashboard reported factor coverage, but no separate cross-factor date synchronization status | Publish `source_sync_status` and `cross_factor_asof_span_days` through Macro response and show them alongside coverage/freshness in the existing frontend | Browser regression + API integration |

### Newly enforced data policy

**MCX mapped broker history:** Source-tagged data cached by an earlier mapping is displayed for diagnosis but **not** re-certified merely because it remains on disk. Mapping checks include provider, exact instrument key/token, expiry, unit and contract identity; SHA-256 fingerprint changes whenever any identity field changes. A fresh authorized broker fetch creates current tagged rows; the historical cache remains read-only non-executable data. No credentials are stored in the fingerprint.

**International Macro:** Two materially conflicting daily closes cannot masquerade as separate trading sessions or produce a valid Brent/NatGas/FX shock. Individual history checks and conservative bounds still apply. Imported MCX INR futures cannot replace USD/COMEX international references.

**Date synchronization:** `factor_coverage=6/6` means each required factor met its individual data/history rules; `source_sync_status=SYNCHRONIZED_DATED_OBSERVATIONS` additionally means the five daily market factors are within **four calendar days** of one another. `CROSS_FACTOR_DATE_MISMATCH` or incomplete factors disable observed full-six-factor sector rankings. A 4-day skew cap is a conservative operating rule, not a statistically calibrated prediction or proof that a market was open on every intermediate date.

**US Treasury:** Uses the official documented XML endpoints for par yields with independent daily dates. Official 3-month *par yield* is not the Fed funds target and must not be represented as the ^IRX bill-discount quote. Provider failure does not generate estimated prices.

**Institutional flows:** The previously tested Upstox/NSE FII/DII path, paired-day validation, exact source labels and missing-data behaviour are retained. This release does not claim to have authenticated an actual live FII/DII response. Provisional NSE cash values must not be confused with bulk/block equity disclosures.

## Validation evidence

- Baseline targeted v7.2.26 tests: **81 passed** before patches.
- Failure-first: **5 failures reproduced** on unchanged v7.2.26, plus the new cross-factor date mismatch check reproduced while adding the synchronization test.
- New v7.2.27 targeted test cases: **9/9 passed**, including an enabled valid broker mapping and its subsequent invalidation after a mapping change.
- All existing Macro/MCX source-format, cache, financial-flow and dashboard verification tests were rerun alongside the new tests.
- Full application isolated regression inventory: **54/54 modules and 687/687 test cases passed; 0 failures and 0 timeouts**.
- Complete Python compilation: **passed**.
- Browser JavaScript: **2 inline scripts + 12 standalone scripts pass Node syntax check**.
- Clean extracted ZIP: **303/303 immutable-source SHA-256 checks passed on a clean extracted archive**; **16/16** local HTTP acceptance checks.

The regression inventory is per-test-module subprocess execution, not a single uninterrupted `pytest` run. Test fixtures intentionally contain invented numbers to validate rejection behaviour; the running application does not substitute these for external prices.

## Operational gaps and risk acceptance

1. The six international Macro drivers are **not proven 6/6 currently available** on the user's provider connection. Successful mocked acquisition proves code branches, not permission/latency/reachability at the actual broker or Yahoo site.
2. The five international metals and seven MCX India commodity categories remain **unverified for complete current external coverage**. MCX operator CSVs are **format validated, not exchange-origin authenticated**. Authorized broker mappings and provider rights are required for account-dependent data.
3. Current paired NSE/Upstox FII/DII observations have **not been independently obtained from a user-authenticated live source** in this release.
4. The stock-sensitivity coefficients and hypothetical scenarios remain analyst-designed structural assumptions, not calibrated causal effects, audited performance or profit probabilities.
5. Linux-side tests do **not** certify Windows 11 native startup or broker-session authentication. No live order management, protective stop routing, recovery reconciliation or profitability guarantee is claimed.
6. A locally edited broker-cache file cannot be cryptographically proved exchange-origin without provider-signed records. The mapped-source fingerprint is a configuration identity check, **not an exchange signature**.

## Installation and operator acceptance

1. Extract v7.2.27 in a **fresh folder**, separate from v7.2.26. Preserve your own `.env`, imported files and approved broker mapping separately; do not overwrite an older installation.
2. Close any running old AlphaPulse server on loopback port **6080**. Start with the sole `start.bat` launcher. Check `GET /api/health` returns `release_build=7.2.27-macro-mcx-flows-asof-integrity`.
3. Run `First_Run_Diagnostics.bat` and `Run_Windows_HTTP_Acceptance.bat` to verify local prerequisites and route behavior. In Macro & Flows, inspect each factor's as-of/source/units, `source_sync_status`, factor coverage, optional-metal coverage, and MCX per-contract expiry and volume warnings.
4. If using MCX imported official-format data, place genuine operator-downloaded `FUTCOM` files in `data/mcx_import/` and select **Reload MCX files**. If you enable `MCX_BROKER_AUTO=1`, supply an exact current entitlement-supported contract mapping and authorized credentials; use the separate nonblocking broker refresh.
5. For live feeds, collect local provider diagnostics over actual market sessions and verify timestamps, contract and adjustment rules, rate limits, published disclosures and the two individual FII/DII dates before treating the Macro panel as operationally ready.

**Verdict:** The identified v7.2.26 software defects are corrected under repeatable offline tests. Source-level, synchronization and source-freshness logic is stronger in v7.2.27; this is not certification that every market source, analytical hypothesis or live trading component is functioning end to end on the operator's environment.
