# AlphaPulse Quant v7.2.21 — Independent Filter, Data and Engine Reaudit

**Baseline:** v7.2.20 Unified Master + Metals Intelligence. **Scope:** cash stock decision gates, swing/Stage-2/VCP filters, Pine subset scanner, price-return calculations, anchored VWAP, horizon classification, Macro cache integrity, dashboard Macro defaults and application compatibility. No execution certification is asserted.

## Reproduced defects and corrections

| Criticality | Original counterexample | Correction |
| --- | --- | --- |
| High | Cash `isTriggered="false"` was `bool(...) == True`, enabling a false research BUY. | Explicit boolean parsing for trigger/distribution flags; negative, missing, `NaN` and arbitrary text do not imply confirmation. |
| High | Infinite target or nonfinite stop/entry could satisfy a positive risk-plan comparison. | Requires finite, positive, strictly ordered entry/stop/target before a BUY research setup. |
| High | `NaN` VCP, squeeze and volume-dryness flags could become True in Pandas `.astype(bool)`. | Conservative numeric/boolean gate, including the strict confirmation tier and RS leader proxy; preserves actual NumPy/Pandas boolean True. |
| High | NaN Pine conditions following False could produce rising-edge BUY signals. | Central finite-aware boolean semantics across AST logical operators, `where`, explicit and implicit plotshape conditions. |
| High | Stage-2 or VCP `NaN` and string `"false"` could promote a stock into swing horizon. | Shared fail-closed flag parser in both duplicated cash horizon classifiers, preserving real NumPy boolean flags. |
| Medium | All-NaN lows crashed anchored swing-low VWAP; missing-price candles could add volume without price to VWAP denominator. | Skip invalid anchor windows; exclude invalid-price bar volume and turnover jointly. |
| Medium | Pandas `.pct_change()` legacy default could forward-fill missing observations, creating artificial 0% returns. | Explicit `fill_method=None` in quant, indicators, stock features, equity-cash and performance statistics. |
| Medium | Valid-looking dated Macro cache could qualify absurd price units or historic changes. | Reject cached price-unit and change outliers; distinguish **missing historical change** from **invalid cached change**. These limits are anomaly checks, not empirical return forecasts. |
| Medium | Initial Macro strip showed hardcoded `-2.4%`, `+0.38%`, yield and RBI change placeholders. | Display em dash until a backend observation or explicitly selected scenario is rendered. |

## Preserved features

- Original registered API route set (157 unique paths in this release); no API route intentionally removed.
- Six independent core Macro factors and the original 28 sub-industries, plus 5 optional metals and 12 metal value chains.
- NSE deal and Upstox FII/DII read-only acquisition adapters and provider/source diagnostics.
- Equity Cash Pro, guarded paper ledger, backtesting, risk gating, dashboard, Windows launcher and operator-token protection.
- Historical 8.42 MB SQLite cache is byte-identical to v7.2.20; this is historical data, **not** market-wide current coverage.

## Evidence and test limitations

- The original unified all-in-one pytest process stalled at 22% during shared-process tests. Isolated file execution was used to avoid provider-related stalls. Full clean-extraction isolated sweep: 48/48 files passed with 632 tests and no timeouts on the preceding v7.2.21 candidate. A further positive NumPy-boolean regression was added afterward and must be included in the final release check.
- 11 new adversarial tests cover false booleans, nonfinite risk plans, NaN technical confirmations, nan-aware VWAP, invalid source dates, cache limits, horizon misclassification and spurious Pine alerts.
- Real local FastAPI routes passed 16/16 positive and negative HTTP checks, including HTTP 401 protection and HTTP 422 live-scenario input rejection; observed Macro reported 1/6 core factors qualified and FII/DII current coverage missing in this environment.
- Chromium loopback navigation failed with `ERR_BLOCKED_BY_ADMINISTRATOR`; full browser interaction and native Windows 11 cold installation remain **unverified**. Static HTML/JS, HTTP endpoints and Python regressions do not replace those tests.
- Without authenticated real broker feeds and reachable NSE/Yahoo hosts, live six-factor Macro prices, live FII/DII cash observations and complete NSE cash universe coverage **cannot be certified**.
- Broker live-order OMS remains intentionally locked; partial-fill, protective stop, restart reconciliation and production failover testing must be completed before any real-money execution.
- This release does not establish a statistically proven win rate, positive expected net P&L or dependable monthly return.

## How to diagnose the still-missing real values

1. Extract into a clean Windows directory, run `start.bat`, then `First_Run_Diagnostics.bat`.
2. Open the Full Pro terminal at `http://127.1.0.1:6080/pro` and inspect Macro/Flows.
3. Request `GET /api/data-source/diagnostics` and `GET /api/system/readiness` for each factor's dated source, provider attempts and missing reasons.
4. Initiate the existing read-only provider probe using authorized operator access (`POST /api/data-source/probe`).
5. For each factor, verify correct benchmark, unit, session date, non-future timestamp, sufficiently dense daily history, and actual provider entitlement; *do not* set a dummy price to make coverage appear complete.
6. Confirm Upstox/NSE cash FII/DII responses with real session dates and currency units. Preserve incomplete or conflicting observations as unavailable.
7. Verify the browser UI and full native startup on the actual Windows 11 host. Keep live OMS disabled pending separate certification.
