# AlphaPulse Quant v7.2.15 — End-to-End Forensic Merger & Upgrade Audit

1. **Release Identity (`7.2.15`)**: Unified version alignment across `api.py`, `start.bat`, `tools/open_when_ready.py`, `tools/verify_release_manifest.py` (`docs/V7215_RELEASE_SHA256.txt`), and `webapp/index.html`.
2. **P0-P3 SQLite Table Initialization (`_connect()`)**: `ecp.ensure_p0_p3_tables(conn)` is automatically invoked inside `_connect()`, ensuring `pit_security_master`, `pit_corporate_actions`, `bitemporal_filing_ledger`, `counterfactual_rejection_ledger`, and `validation_trial_counter` coexist with `paper_position_exchange_clock`.
3. **Midnight-to-05:30 AM IST Date Alignment (`swingscreener/macro.py`, `swingscreener/macro_sources.py`, `api.py`)**: Replaced `datetime.now(timezone.utc).date()` with `ist_now().date()` so Indian market observations stamped on a new IST calendar day between 00:00 AM and 05:30 AM IST are never falsely rejected as future dates.
4. **Vectorized 3-Leg VCP + Strict VCP Union (`swingscreener/screen.py`)**: Preserved `F["vcp_confirmed"]` from `swingscreener/features.py` and OR-combined it with `cash_strategy_v722.strict_vcp`.
5. **Complete Frontend Control & Horizon Track Wiring (`webapp/index.html`)**:
   - Restored `#ap67-seed-fundamentals-btn` in `#ap65-fundamentals-research`.
   - Added all 4 horizon track preset pills (`horizon_intraday`, `horizon_swing`, `horizon_positional`, `horizon_multibagger`) and their filter predicates in `applyFiltersAndRender()`.
   - Wired `computeJsActionVerdict(item)` and `assignHorizonTracks(item)` in `buildStockObject()` and `applyBackendScanPayload()`.
   - Rendered both `v7.2.0` (`actionVerdict`, `vcpConfirmed`, `eligibilityStage`) and `v7.2.13` (`cashActionForStock`) badges in `renderScreenerTable()` and `selectStockForInspector()`.
   - Restored `scoreAndPlanStock(item, forceRecalc)`, `POST /api/rms/settings` sync on `#btnApplyRiskSettings`, 2026 CNC Delivery + MIS Intraday statutory & square-root impact cost simulator, 3,226-stock NSE+BSE TradingView search modal (`ALL`/`NSE`/`BSE`), `1W` range bar counts, and `allow_multi_source: true` on chart paper tickets.
6. **Verification Summary**: `529/529` offline tests passing across `40` suites (`0` failed), `289/289` HTML IDs wired (`0` unreferenced), `NODE_UI_PASS`, and `249/249` SHA-256 checksums verified.
