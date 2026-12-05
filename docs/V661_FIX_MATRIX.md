# v6.6.1 Verified Audit Fix Matrix

| Defect or regression | v6.6.1 change | Evidence/test | Caveat |
| --- | --- | --- | --- |
| v6.5.2 11-column → v6.6 9-column SQLite crash on paper fills | Add missing columns for old 9-column schema; preserve 11-column records; migrations table; explicit named insert/upsert | `test_legacy_position_tables_migrate_without_loss`, `test_legacy_eleven_column_table_accepts_new_paper_fill` | Back up DB before first start |
| v6.5.2 stop/target dropped from v6.6 positions | Persist stop and target with each paper position, editable protection and operator-run stop/target simulator | `test_operator_reconciliation_stop_gap_is_conservative_and_idempotent`, `test_operator_target_simulation_uses_target_price_not_optimistic_tick` | No continuous watcher / no real broker fills |
| Stop gap priced optimistically | For long stop, min(stop,tick); short max(stop,tick); target at target | Deterministic crossing tests in `test_v661_corrected_integration.py` | One sampled last-trade tick cannot reproduce actual order-book fills |
| Pending paper amendment button missing | UI amendment; backend RMS re-evaluation and persisted paper ID lookup | `test_operator_amend_changes_pending_limit_stop_target_with_risk_recheck` | Filled orders immutable |
| Missing close preparation | Position button prefills cash symbol/quantity but not a price | `test_frontend_backend_contract_and_explicit_warning` | Still requires operator limit price and trusted tick |
| v6.6 paper P&L not displayed in position table | Join marked-to-market API with position table, null when unavailable | API smoke; JS syntax | Requires authenticated quote feed |
| v6.5.2 ROE / FCF dropped | Source-labelled annual ROE median and aligned sum(FCF)/sum(PAT) percent; filter controls | `test_fundamental_roe_and_aligned_fcf_math` | Depends on accuracy of imported statements |
| Safe expression regressions | Restricted `sqrt`, `log`, `floor`, `ceil`, `round`, `nz`, safe div/mod | `test_math_functions_and_undefined_values_are_not_fabricated` | These are not unrestricted TradingView Pine functions |
| Unknown future year calendar falsely marked stale as false | Calendar fail-closed and source-labelled year upload; propagate calendar status to quality UI | `test_calendar_unknown_year_fails_closed_and_curated_year_is_source_labelled` | Imported calendars are not independently verified |
| Anonymous POST `/api/stop/scan` returned 200 | Operator-token required for all job starts/stops and known mutations; frontend sends token | `test_all_job_mutators_reject_anonymous_before_job_lookup` | Loopback origin restrictions remain |
| Silent shared temp operational DB fallback | Fail startup with descriptive error, never select a hidden shared database | `test_fail_closed_database_error_never_creates_temp_fallback` | User must repair original DB or permissions |
| Version inconsistency | 6.6.1 UI title/status, API, startup and manifest | API/front-end checks; release inventory | Old archived docs intentionally retain old version names |
| Paper order cost details reduced | Show local scenario notional, risk and one-side 0.12% fee with explicit backend RMS authority | JS syntax, API order and RMS checks | Not a complete fees/taxes calculator |
| Audit-chain identifier removed from v6.6 UI | Display the locally verified SHA-256 chain head prefix with verified event count | Audit verify API + integrated UI | A locally writable DB is not remotely anchored or independently notarized |
| Integrity mismatch between old release and new files | Fresh SHA256 manifest from packaged bytes | `tools/verify_release_manifest.py`; ZIP CRC | Manifest verifies bits, not authorship |

**Test scope:** The new v6.6.1 focused suite covers paper migration, math, auth, calendar, and frontend/API. Also run original legacy research suites. Trading with real-money APIs remains disabled.
