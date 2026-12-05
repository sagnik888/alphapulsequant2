# AlphaPulse Quant v7.2.6 — independent corrective implementation and retest

**Release audit date:** 12 November 2026 (IST)
**Input:** user-supplied `AlphaPulse_Quant_v7_2_5_Verified_Research_Hybrid_Full(1).zip`
**Output:** `AlphaPulse_Quant_v7_2_6_Hardened_Hybrid_FULL_WINDOWS.zip`
**Scope:** code-level corrections, fixture tests, FastAPI route authorization, local Chromium DOM-to-backend bridge, Windows-launcher source review and package checksum verification. **No broker login or live exchange order certification; no real-market profit evidence.**

## Decision and scope

v7.2.5 remains the authority for cash-equity source checks, real broker **read-only** feeds, funded FIFO **paper** cashbook, cash risk gates, data-universe statuses, multi-timeframe research and single Pro dashboard. This is an incremental hardening release; v6.7.0's client-price paper reconciliation, historical instant fills, synthetic financial records, unsafe optional authorization and invented PASS/ACTIVE certification are not imported.

## Confirmed fixes (reproduced or independently exercised)

| Ref | Severity | Original issue | v7.2.6 fix / evidence |
|---|---|---|---|
| F01 | High | Industrial FCFF and financial forensics accepted Financial Services/Credit Services | Unified explicit denylist for banks, finance/financial, credit, insurance, NBFC, brokerage/broking, asset & wealth management, mutual funds, depositories, capital markets, credit providers, leasing and non-classified issuers; parametric negative tests |
| F02 | High | OOF claims `chronological_no_overlap=True` without knowing when labels were resolved | `outcome_available_at` aligned timestamps REQUIRED, `evaluation_asof` REQUIRED; label release cannot precede its signal or postdate evaluation. Late training outcomes PURGED before holdout; optional `embargo_minutes`; fit requires >=30 eligible rows and both label classes |
| F03 | Medium | Historical financial-scenario test inputs could silently become incomparable annual periods | Require fiscal year ends 300–430 days apart before comparative industrial scoring; additional accounting identity checks |
| F04 | Medium | Forensic normalizations wrote numeric conversions into caller's data dict | Defensive copies of both periods; original input remains untouched |
| F05 | Medium | DCF provided a negative/share valuation without specific warning | Added non-positive scenario warning; no false trading-price endorsement |
| F06 | Medium | Newer API method schema and browser text did not reflect holdout-label availability | Added current `/api/equity/v726/status` and `/api/equity/v726/{method}` behind the original local token guard; legacy `/v725` routes retained; same Full Pro frontend now uses current route and displays required fields |
| F07 | Medium | Windows startup lacked strict Python 3.11–3.13 compatibility preflight and multipart module check | Updated launcher and health identity; startup still one `start.bat` / one Pro terminal. Windows native cold-start NOT run in Linux environment |
| F08 | Medium | Old release manifest check could miss files present but omitted from manifest | Full-directory coverage + path-safety + duplicate/hash checks, with state/venv caches excluded; fresh v7.2.6 manifest will be verified against final ZIP bytes |
| F09 | Medium | Unbounded major dependency updates might break fresh Windows installations | Added upper major-version constraints without claiming a Windows pip install |
| F10 | Medium | Old v7.2.5 expected strings in current-release assertions | Migrated only version/contract assertions to v7.2.6; remaining tests preserved and passed |
| F11 | Medium | Browser acceptance fixture used OOF labels without resolution timestamps | Updated isolated browser fixture; all five methods evaluated against actual v7.2.6 API |

**Conservative classification caveat:** this is a safer denylist against operator-supplied issuer descriptions, **not independently validated NSE/SEBI sector-master verification**. A falsely labelled bank remains a source-data risk. No industrial valuation should be trusted without authoritative issuer classification and dated filings. False positives may conservatively abstain.

## Executed tests

- **Python:** 393/393 tests passed over 27 separate test-file subprocesses (including 45 new targeted tests); all subprocess return codes 0. The combined-process suite showed inconsistent hang behaviour and is not used as release proof.
- **Frontend:** every shipped `static/*.js` passed `node --check`. The local Chromium bridge exercised 39 control workflows, produced 66 FastAPI calls and 0 reported JavaScript exceptions. All five research methods returned computed outputs for explicit artificial fixtures; empty input is rejected. One older DCF research panel reports its missing required baseline data rather than fabricating it.
- **Security checks:** sensitive v7.2.6 research reads and writes reject missing operator tokens (401); invalid financial input returns 422; the v7.2.6 research router exposes no live-order mutation route. Delayed/future/untrusted paper ticks remain ineligible.
- **Release integrity:** `python tools/verify_release_manifest.py` verifies the final extracted distributable and rejects unlisted/mismatched files. Exact count is determined post-packaging.
- **No** broker-linked live order placed. **No** external NSE/BSE live market subscription, Windows 11 native startup, complete 372 UI controls, verified live corporate-action data or independently certified alpha was tested.

## Known blockers / not fixable by standalone offline code adjustments

| Blocker | Why open | Required work |
|---|---|---|
| C01: full cash-market quote coverage | 3,226 names are historic reference rows; included SQLite covers only seven tokens with observations ending 4 Nov 2026 | Authorized broker/NSE securities master, ISIN/corporate actions, live entitlement and symbol coverage reconciliation |
| C02: complete point-in-time annual filings | Inputs and document labels are operator-supplied and can be inaccurate | NSE/BSE filing importer, fiscal normalization, publication timestamp and restatement-aware lineage |
| C03: live OMS | Current release deliberately has no certified broker order lifecycle, exchange stops, partial fills, independent risk watcher or restart readback | Broker-specific certified OMS and controlled end-to-end acceptance on actual account permissions |
| C04: execution-realistic performance | Supplied synthetic fixtures and bundled diagnostic CSV cannot establish profitable live strategies | Independent point-in-time market tapes, broker fee/depth/slippage, OOS, walk-forward, paper-forward evidence |
| C05: exhaustive GUI acceptance | Local browser exercised 39 controls, not every control or Windows-only behaviour | Full manual/automated Windows 11 acceptance, persistence, failure/reconnect, crash/reboot acceptance |
| C06: current tax legislation | Annual module is explicit assumption-driven scenario only | Professional tax review and dated statutory rates/contract note reconciliation |

## Release usage

1. Extract to a new Windows 11 folder (avoid mixing earlier release files).
2. Run `start.bat` using Python 3.11–3.13 installed and an internet connection for missing dependencies.
3. Open only the Pro URL printed by the launcher (`http://127.1.0.1:6080/pro`); keep port 6080 free of older AlphaPulse processes.
4. Enter the locally generated operator token from `output/operator_token.txt` when prompted. Never upload this secret.
5. Open the Forensic / DCF / Tax / Stress PCA / OOF panel. New OOF contract requires both the `outcome_available_at` array and `evaluation_asof` timestamp; old OOF payloads will intentionally produce 422 until updated.
6. Optional integrity check: `python tools/verify_release_manifest.py`. If any hash/unknown source mismatch occurs, re-extract original ZIP.

**Classification:** strengthened local research and *guarded* paper environment, NOT certified autonomous or live broker trading. Claims that all unknown bugs, missing data, strategy weaknesses or execution blockers have been eliminated would be inaccurate.
