# Independent A–Z Audit: AlphaPulse Quant v6.3 Enterprise vs v6.4 Full Pro Research Terminal

**Audit date:** 6 November 2026 (IST)  
**Inputs:** Two user-uploaded ZIP files, checked independently.  
**Scope:** Contents and architecture, endpoint behavior, static frontend review, mocked broker/security validation, offline package tests, SQLite inspection, market-data provenance, research/trading workflow completeness.  
**Excluded:** Actual authenticated broker sessions, exchange orders, performance under real live traffic, Windows 11 GUI, certified Pine parity, real-money trading or regulatory certification.

## Executive verdict

**Best foundation for a single-screen research application: v6.4.** It has a canonical `/pro` workspace with 11 native sections, redirects old app entry points, strengthens loopback/operator-token protections, and *hard-locks* broker order mutations. Its paper order system records unfilled intents, not supposed fills.

**Broader legacy OMS/risk/audit feature footprint: v6.3, but not safe as delivered.** It retains `/api/rms/status`, `/api/audit/logs`, simulated paper fills and conditional live-order pathways. Its auth and risk claims have significant verified defects. It should not be used as the real-money base without rebuilding those parts.

**Production live trading: neither.** No verified live feed at scale, certified F&O contract lifecycle, consistent authoritative RMS, broker fill reconciliation, point-in-time backtest validation or real-money acceptance tests.

## Package inventory and provenance

| Item | v6.3 | v6.4 |
|---|---:|---:|
| ZIP files | 67 | 65 |
| Total uncompressed | ~12.67 MB | ~10.97 MB |
| Python files | 39 | 41 |
| Main frontend | Several parallel apps and copies | Single `/pro` source and redirects |
| Common unchanged files between packages | \- | 38 files byte-identical |
| Manifest integrity from ORIGINAL ZIP bytes | 66/66 verified | 64/64 verified |
| Official packaged offline test suite | 29/29 pass | 27/27 pass |
| Executable source root | `api.py` | `api.py` |
| Windows startup | `start.bat` | Revised `start.bat` |

**Important comparison constraint:** Both official regression suites are non-identical and do not measure full functional coverage. Test totals do not constitute a winner score. The v6.4 historical `tests/test_v6_master.py` is retained for older contracts but not its official acceptance gate.

## Tested backend workflows

1. **Startup and routing:** FastAPI instantiated successfully for both. v6.3 returned 200 on `/`, `/pro`, `/tv`, `/classic`; v6.4 returned 307 redirects `/→/pro`, `/tv→/pro?view=tvchart`, `/classic→/pro?view=screener`; `/pro` returned 200.
2. **Health/universe/results:** 200 on both; v6.4 reported its `6.4.0-unified-pro` version and `LIVE_LOCKED_PAPER_PENDING`; `/api/result/scan` initially returned null (not synthetic populated rows).
3. **Cached chart engine:** GET `/api/tv/analyze?symbol={RELIANCE|SBIN|NIFTY}&tf=15m` returned 200 for each instrument on BOTH packages with 450 cached bars and S1/S2/Pine result objects. These are HISTORICAL results, not live signals. A NumPy division runtime warning occurred in Pine RVOL code for zero-volume cases.
4. **Broker-order protection:** Mocked broker `modify_order` and `cancel_order` calls were reached through unauthenticated v6.3 HTTP requests in the conditions described below. v6.4 rejected unauthenticated requests with HTTP 401 and made no mocked broker mutation calls; its authenticated LIVE routing is also 423-locked under the packaged tests.
5. **Data/OMS records:** Both original ZIPs include sample/test output records; their presence is verified directly from ORIGINAL ZIP database bytes, not created by this audit.
6. **Browser:** Real Chromium navigation to local HTTP was blocked by the execution environment (`ERR_BLOCKED_BY_ADMINISTRATOR`), despite backend startup succeeding. v6.4 includes source/DOM/JavaScript checks; the author-provided headless fixture test is NOT proof of real Windows browser operation.

## Data inventory

- Reference CSV: **3,226 stocks**, from a historic AMFI H1 2026 catalogue and other named lists, not a broker-authoritative daily tradable universe.
- `GET /api/universe` reports: **2,139 mapped**, **1,902 NSE-listed**, **237 BSE-only**, **1,087 unresolved**. Mapped != tradeable today.
- Bundled `haiku_market_cache.sqlite3`: **38,003** OHLCV rows, **7 unique instrument tokens**, primarily **5m (13,360), 15m (21,459), 30m (3,184)**; latest bar 4 November 2026. This cache does not cover all 3,226 names.
- Bundled `output/alphapulse.sqlite3`: contains **260 bars for `SYM0`**, a test-like token, alongside prior test runs and paper order records. Both originals include `TEST_IDEMP_001` with **`PAPER_FILLED`** even though v6.4 no longer creates paper fills. The release should ship a clean database or mark historical fixtures as isolated test data.
- `data/fpi_holding.csv` contains only a header; FPI fundamentals are not ready by default. Sample deals and sparse event CSV data are not continuous verified exchange feeds.
- Historical source `ANGELONE_HISTORICAL` does not prove a currently authenticated Angel One connection.
- `service.get_shared_bars` has two parallel staleness signals (`stale` and `cache_stale`) that can conflict for old 15m data. Verified: RELIANCE returned `stale=False`, `cache_stale=True`, `live_eligible=False`; front-end chart logic uses `cache_stale` too but API consumers could misinterpret `stale`.

## A–Z capability matrix

Legend: **Implemented** = identifiable code/path, not a claim of production accuracy; **Partial** = visible logic but meaningful missing dependencies/validation; **Absent** = no evidence of full workflow. 

| Domain | v6.3 | v6.4 | Evidence / limitation |
|---|---|---|---|
| Single unified frontend | Partial | Implemented | v6.3 parallel `/`, `/pro`, `/tv`, `/classic`; v6.4 one `/pro` |
| Desktop Windows launcher | Partial | Improved | Both have `.bat`; neither launched in real Windows here |
| NSE/BSE reference catalogue | Partial | Partial | 3,226 reference rows, 1,087 unresolved |
| Official daily instrument master | Partial | Partial | Broker loader exists, but no validated populated current master in ZIP |
| Full 3,226-stock live feed | Unverified | Unverified | Bundled cache covers 7 tokens only |
| Shared OHLCV cache | Implemented | Implemented | Shared store and SQLite paths |
| Auto data provider fallback | Partial | Partial | Angel, Upstox, Yahoo code; no credential/feed acceptance test |
| Streaming real-time updates | Partial | Partial | Angel WebSocket adapter/server routes, not live-tested |
| Multi-timeframe OHLCV | Implemented | Implemented | 1m through weekly path; resampling and sessions still require market replay |
| S1/S2 independent engines | Implemented | Implemented | Same byte-identical `engine_s1_s2.py`, no golden TradingView parity |
| Four base setup engine | Implemented | Implemented | Breakout, RS leader, pullback, bounce |
| Mean reversion / OB-OS | Implemented | Implemented | Modules and endpoints, no operational performance certification |
| VCP, Pocket Pivot, RSI, MACD, ADX, AVWAP, VWAP | Implemented | Implemented | Technical feature pipeline; exact accuracy unproven |
| Custom Pine Script v6 | Partial | Partial | Restricted interpreter subset, not complete TradingView Pine runtime |
| Trading charts/drawings | Present | Present in Pro | v6.4 removes distinct legacy TV renderer; full manual parity untested |
| Screener ranking / scoring | Implemented | Implemented | Some win probabilities properly disabled as uncalibrated |
| Top 25 RSI/ADX/RVOL change | Implemented on scan snapshots | Same | `_factor_leaders`, requires valid snapshot; not continuous live tick analytics |
| Fundamental financial statement ingestion | Absent as integrated pipeline | Absent | No full revenue/PAT/EPS/ROE/ROCE/debt/FCF multi-year data pipeline |
| Multibagger quality/valuation ranking | Absent as comprehensive model | Absent | Technical trend screens alone cannot provide fundamental multibagger selection |
| Market/sector macro context | Partial | Partial | Mix of macro-model templates and data inputs; verify live source provenance |
| FII/DII/FPI, block/bulk data | Partial | Partial | Interfaces/import overlays; FPI CSV empty by default |
| Fundamental event/earnings risk | Partial | Partial | CSV-based dates, requires reliable live event ingestion |
| Historical event backtest | Implemented | Implemented | Daily event and portfolio model; no broker-grade OOS/walk-forward acceptance |
| Realistic live F&O backtester | Absent | Absent | Expiries/Greeks/margin/fills/slippage have not been fully certified |
| Paper orders | Simulated immediate fill | Unfilled intent journal | Different behavior; neither full matched-order simulator |
| Live broker execution | Conditional insecure pathway | Hard-disabled | v6.4 is safer, not live-ready |
| Full six-gate pretrade RMS | Claimed; demonstrably incomplete | Not present | v6.3 risk limit tested below |
| OMS cancellations/amendments | Partial, insecure live path | Safe pending-paper-only | Not full exchange fill reconciliation |
| Broker positions/holdings (read) | Endpoints | Protected endpoints | Only meaningful when authenticated and broker connected |
| Audit/event governance log | Present | Removed | v6.3 `/api/audit/logs` 200; v6.4 404 |
| RMS status endpoint | Present | Removed | v6.3 `/api/rms/status` 200; v6.4 404 |
| Local auth/access boundary | Weak | Stronger | v6.4 token + loopback origin/host guard |
| Portfolio risk, P&L ledger | Partial | Partial | Backtest portfolio support; no complete real-time trade lifecycle |
| Performance/load/latency certification | Absent | Absent | No 3,226-live-scan, API saturation or end-to-end latency benchmarks |
| Release package SHA integrity | Passed | Passed | Hash manifests verified from ORIGINAL archive bytes |

## Independently confirmed high-priority defects

### P0 — v6.3 unauthenticated live broker mutation routes

- `api.py` middleware around lines 530–537 checks the browser `Origin` but **does not enforce operator auth** on all sensitive endpoints.
- Its order-modify route around lines 1878–1938 checks `ALPHAPULSE_API_TOKEN` **only if configured** and can invoke `hub.broker.modify_order` without a live unlock gate when a mocked broker is connected.
- Its order-cancel route around lines 1941–1975 can invoke `hub.broker.cancel_order` with `ALPHAPULSE_UNLOCK_LIVE_ORDERS=1` **without a mandatory admin token** when the optional API token is not configured.
- **Reproduced with a mocked connected broker only**, no real external call. v6.4 rejects these requests and hard-locks broker mutations.

### P0 — v6.3's advertised six-gate RMS is not fully enforced

- `_evaluate_pretrade_rms()` (`api.py`, roughly lines 1574–1641) implements notional, tick-band, open-count and heat checks, **but not the promised sector concentration and daily loss circuits**.
- Its projected portfolio heat is compared against `max_heat_pct * 2.5`, not the advertised hard `max_heat_pct`.
- **Reproduced:** A mock/test sizing request at Rs 1,000 × 600 shares with stop Rs 850 passed and reported **9.04% projected heat** despite a **6.0% configured limit**. There was no real broker submission.
- v6.4 removes this RMS function; the remaining paper notional/stop geometry checks do not replace complete RMS.

### P1 — v6.4 governance observability regression

- v6.4 `GET /api/rms/status` = **404** and `GET /api/audit/logs` = **404**, though both return 200 in v6.3.
- v6.4 SQLite setup no longer defines the v6.3 `audit_trail` schema. It still has OMS rows and a persisted paper kill switch but no append-only audit journal for their actions.
- Any future compliant trading build needs server-side authenticated, tamper-evident logging and a consistent risk telemetry endpoint.

### P1 — Paper OMS lacks a complete state machine in either version

- v6.3 instantly stamps `PAPER_FILLED` at modeled price without checking any market order book or passage of time. Its fee/slippage *estimates* should not be confused with actual fill matching.
- v6.4 records `PAPER_PENDING`, supports idempotency and cancellation/amendment, and deliberately makes **zero fills**, so it cannot yet calculate trade-level realized P&L or stop/target exit performance.
- Neither has a certifiable partial-fill, order lifetime, bid/ask, slippage, margin, fee-by-instrument, stop-trigger, option-expiry and mark-to-market reconciliation pipeline.

### P1 — Data provenance and full-universe readiness

- A 3,226-row *reference list* plus seven cached instruments is not a live or complete market database.
- The current F&O instrument master, active weekly/monthly expiries and lot-size/strike/tick/price-band details need daily broker/exchange refresh and historical point-in-time snapshots.
- Point-in-time survivorship-bias and corporate-action testing are not documented as release-accepted for the backtest results.
- Sample/test SQLite records included in both original ZIPs should be removed from production state or isolated under test fixtures.

### P1 — Chart/cache freshness representation

- The backend returns `stale=False` and `cache_stale=True` simultaneously for stale/off-market 15m bars. v6.4's chart frontend checks `cache_stale` and labels historical data, which is a mitigation, but downstream consumers of the other flag may make incorrect assumptions.
- Normalize to a single authoritative data-quality enum (`LIVE_VERIFIED`, `DELAYED_VERIFIED`, `HISTORICAL_STALE`, `UNAVAILABLE`) and separately report timestamp, last completed session and source provenance.

### P1 — Features not yet present for multibagger research

- Missing end-to-end ingestion and history for revenue, EPS/PAT, ROE/ROCE, operating/FCF margin, debt, working capital, valuations, promoter pledging, dilutions, auditor/related-party alerts, guidance, earnings surprises and peer comparisons.
- Missing quality-growth and valuation factor score with reliable forward-test metrics and a traceable fundamental data source.
- A technical breakout screen can find price momentum candidates but is not independently a fundamental multibagger engine.

### P2 — Test/packaging and claims

- Both original SHA manifests pass. However, the included test databases are not clean operational starts.
- v6.3's user-visible API health still identifies itself as `6.0.0-master` and safety as v6.2-era, despite the package claiming v6.3.
- v6.4's bundled tests cover API/auth/HTML contracts rather than full interactive market workflows. An old v6.2-era test file is not part of the v6.4 official gate.
- No Windows native cold-start proof, real browser navigation, exchange-rate saturation, minute-by-minute live feed replay, or unattended crash/restart recovery test has been completed.

## Critical product/workflow evaluation

**Current researched pipeline (both):** reference universe → resolve cash symbols → provider chain attempts daily or intraday OHLCV → write/read cache → compute technical features and four setups/mean reversion → rank/filter/score → store latest scan → serve Pro/Classic/signal tabs → optional backtest/indicator/Pine-subset research. This is a *real but conditional* workflow: successful coverage depends on credentials and provider availability; no broad scan was verified here.

**Current charts/Pine:** 7 instrument-token historical cache → share/resample OHLCV → run technical overlays, S1/S2 and Pine-subset evaluator → return bar annotations to UI. Tested on three cached symbols. Not a full Pine compiler, TradingView replica, or signal-accurate parity guarantee.

**Current paper trading:** select symbol → submit order intent → (v6.3 instantly labels as simulated fill; v6.4 persists pending only) → view/cancel/amend. Lacks a full mark-to-market, partial fills, stop/target and broker reconciliation system.

**Needed institutional-quality trading pipeline:** daily point-in-time master and session calendar → verified real-time bars/ticks and feed failover with explicit source clocks → portfolio-wide scheduling and caching → signal replay and Pine parity checks → independent risk and OMS preflight → isolated paper matching engine → position/stop/target state machine → portfolio/sector/expiry and kill limits → append-only governance journal → end-of-day reconciliation and restart recovery → phased broker sandbox/certification before any live orders.

## Recommendation and readiness

- **Use v6.4 as the frontend and research baseline**, with live execution disabled. Restore the *useful concepts* of v6.3's RMS dashboard and audit trail only after correcting and verifying their implementations. Do not copy insecure mutation code back.
- **Research UI readiness:** v6.4 **conditional local research prototype**, not a certified market data product; accessible cached research is possible immediately after startup, but current broad coverage needs data provider configuration.
- **Full paper-trading readiness:** neither; v6.4 has safer pending-order journaling but needs fill matching, risk state and P&L lifecycle.
- **Live Indian stocks/F&O automated trading:** **neither version is ready**.

### Mandatory go-live gates

1. Clean test fixtures from user-facing SQLite and add schema migration/restart recovery tests.
2. Restore a *correct* risk firewall (notional, tick, position heat, sector, drawdown, correlated exposure, max size, portfolio and expiry rules) under mandatory authorization.
3. Add authenticated, append-only action audit logging and restore `/api/rms/status` telemetry.
4. Daily authoritative exchange/broker instrument and expiry master including F&O contract metadata and historical snapshots; reject invalid contracts.
5. Demonstrate full coverage/provenance of the intended NSE/BSE universe, with per-symbol staleness/failed-feed dashboards.
6. Certify chart/indicator/S1/S2 vs reference golden OHLCV, sessions, timezones and historical Pine outputs.
7. Validate 3,226-stock throughput, backpressure, rate limits and failover on the intended Windows 11 machine.
8. Build and validate historical + real-time paper matching, risk/P&L and real broker trade/order reconciliation with partial fills.
9. Produce point-in-time walk-forward/OOS backtest results, corporate-action and realistic Indian fee/slippage treatment.
10. Complete native Windows cold boot/restart/UI and broker-sandbox acceptance; obtain independent broker and compliance signoff before enabling live execution.

## External cross-checks

- Upstox official instruments documentation: https://upstox.com/developer/api-documentation/instruments/ — published BOD instrument master is refreshed daily, includes F&O contract attributes, recommends stable instrument keys, cautions that exchange tokens may be reused.
- Angel One SmartAPI documentation: https://smartapi.angelbroking.com/docs — official tradable instrument file and authenticated order/data APIs.
- TradingView Pine overview: https://www.tradingview.com/support/solutions/43000561836-what-is-pine-script/ — real Pine runtime supports indicator/strategy/library semantics not fully recreated in this Python subset.

**Final decision: v6.4 is the superior safer *research front-end base*. v6.3 is not preferable for live use despite its larger apparent OMS/RMS feature count. Neither ZIP is a finished live algo or multibagger-fundamentals research system.**
