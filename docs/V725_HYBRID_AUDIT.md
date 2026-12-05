# AlphaPulse Quant v7.2.5 — v6.7.0 Research Hybrid on v7.2.4

**Audit/packaging date:** 12 November 2026. **Scope:** Indian NSE/BSE listed cash-equity research and guarded paper trading. This is a software integration and regression report, **not** an independent demonstration of profitable strategies or validated real-money execution.

## Sources and base selection

- Base, preserved as authority for live quote authorization, source/identity mapping, charting, cashbook, FIFO positions and paper fills: `AlphaPulse_Quant_v7_2_4_Cash_Equity_Backtest_Validation_Full.zip` (215 entries).
- Selective analytical donor: `AlphaPulse_Quant_v6_7_0_Equity_Cash_Pro_System (3).zip` (114 entries). The donor's internal versioning is inconsistent (parts of its runtime still say v6.6.5); the hybrid resolves to consistent v7.2.5 build metadata.
- Reference comparison: `AlphaPulse_v670_vs_v724_Independent_Comparison.md`.

## What was retained from v7.2.4

The complete original FastAPI/frontend, scanner logic and source freshness, authenticated local API middleware, chart security-master/ISIN checking, five data-gated research tracks, cash fee schedule, cash-only funded FIFO paper account, order reconciliation and audit/integrity logic, existing DSR/CSCV/PBO/triple barrier/Wilson/CUSUM/benchmark diagnostics, historical cache and Windows launcher. Real broker orders remain disabled. Historical/replay quote paths cannot authorize live-session paper fills.

## What the donor adds *safely* in v7.2.5

| Feature | v7.2.5 implementation | Gating and conservatism |
|---|---|---|
| Industrial forensic 8+9 | Eight-factor Beneish M-score with component ratios; nine-signal Piotroski F-score incl. consistent beginning-asset scale | Two published financial periods, explicit financial-document reference/as-of, full fields, positive denominators, financial-sector exclusion, no imputation |
| Forward intrinsic FCFF | Multi-year FCFF DCF, WACC × terminal-growth scenario grid, terminal-value concentration | User-supplied dated FCFF, shares, net debt, WACC, forecast and terminal assumptions. Excludes banks/NBFCs/insurers/REITs |
| Annual tax-year what-if | Separate STCG/LTCG/MIS/dividend buckets, caller-assumed effective rates and exemption, unnetted loss disclosure | No connection to paper fills or assumed holding periods; no purported current statute/tax certification; no default tax rates |
| Nifty stressed PCA | Correlation and effective independent PCA bets on the actual bottom decile of supplied benchmark returns | 100+ dated rows, aligned 2–40 stock series and actual Nifty observations, no simulated time series, missing-data rejection |
| Out-of-fold probability calibration | Monotonic isotonic/PAV fitting on chronological first 70% with Brier measurement only on untouched last 30% | 80+ dated OOF probability/outcome pairs supplied by operator; chronology and two-class checks; no claim to verify true OOF origin or alpha |

**Integration:** `cash_v725_research.py` (standalone, no database/broker/filesystem dependencies); `GET /api/equity/v725/status` and `POST /api/equity/v725/{method}` in the existing `api.py`; new `static/cash-v725-research.js` and an embedded research panel in `/pro`. All endpoints require the local operator token under the existing middleware. No new trading engine or broker adapter was imported.

## Excluded donor defects

1. Historical 4-November cache prices and Yahoo delayed quotes used for instant BUY/SELL paper fills — **not copied**.
2. Optional operator authorization and direct broker order methods — **not copied**.
3. Hard-coded seed annual statements for 12 companies, synthetic valuations and default technical scores — **not copied**.
4. Benchmark returns numerically derived as fractions of strategy results and fallback synthetic series — **not copied**.
5. Static 20/20 PASS operational fault-suite and 14/14 ACTIVE institutional panels — **not copied**.
6. Donor paper portfolio engine and immediate simulated fills — **not copied**. The authoritative v7.2.4 funded paper ledger remains unchanged.
7. Donor assumption that every closed delivery trade is STCG, and inclusion of unverified fixed tax rates — **replaced with separate explicit tax what-if**.

## Test evidence

- Cleaned working tree: **348/348 Python tests passed**, across **26 separate test-file processes**. The original 340 v7.2.4 assertions were preserved and eight new donor-integration tests added. The combined long-running pytest process was observed to stall in a legacy test; the separately completed test-file runs avoid that process-state interference. A single-process clean exit is **not certified**.
- New regressions: industrial financial-sector exclusion, missing fields, point-in-time financial publication gate, 8+9 outputs, WACC valuation sensitivity, explicit tax rates, real Nifty stress-date selection, time-ordered OOF probabilities and untouched holdout, endpoint token authorization, nonmutation of paper account, route whitelist and single terminal wiring.
- Chromium/FastAPI test bridge with real frontend scripts: **39 user-interface interactions, 66 API calls, zero JavaScript exceptions**, including five new research methods and empty-JSON negative validation. This is a local browser acceptance harness, not Windows 11 certification of every dashboard control.
- All shipped standalone JavaScript passes `node --check` (verify on released ZIP); the internal SHA-256 manifest is verified against packaged sources. The three original `reference_reports/` DOCX files and historical chart research cache remain unchanged.

## Data / accuracy limitations

The included 3,226-company CSV is a historic reference list, not a verified live quote universe. Historical SQLite bars end on 4 November 2026, and do not provide comprehensive point-in-time daily/weekly histories for validation of VCP/Stage-2, pocket pivots or multibagger classifications. All five new donor diagnostics use **operator-supplied** observations and assumptions; their outputs are not independently verified filing truth, tax advice, calibrated profits, or tradable BUY/SELL decisions. One cash paper OMS and read-only broker adapter are retained; genuine depth/partial fills, full instrument master reconciliation, current 3,226 stock streams and OOS profitability remain incomplete. 

## Recommended next tasks

- Import exchange-/broker-verified current instrument master with dated ISIN actions, data entitlements and daily/intraday/weekly coverage.
- Build financial PIT source verification, especially original exchange-filing timestamps, before using forensic scores as primary selection gates.
- Test revised strategy parameters with purged/embargoed walk-forward and genuine untouched OOS samples, after costs and survivorship/corporate-action adjustments.
- Add bid/ask, partial-fill, queue and settlement realism in **the existing** funded paper ledger; no separate instant order shortcut.
- Reconcile local annual-tax scenario rates with tax advisers and effective-dated legislation/broker contract notes before making real decisions.

**Classification:** v7.2.5 is a completed *selective safe-research integration* of five complementary analytical functions into v7.2.4, not a wholesale donor merger. Retains stronger security, evidence and paper-order protections. Real-money order execution remains disabled.
