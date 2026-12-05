# v6.4 Frontend Consolidation & Release Validation

**Source:** user-supplied v6.2 and previously audited/fixed v6.3 guarded research code.  
**Scope of 6.4:** consolidate *user-facing terminals* while retaining the vetted backend/safety posture; do **not** claim broker-execution certification.

## Route migration

| Before | v6.4 | Outcome |
|---|---|---|
| `/` standalone Command Centre | `307 → /pro` | Native Overview tab in one Pro Terminal |
| `/pro` original Pro Research Terminal | `/pro` | The **sole actual web app**; now 11 tabs |
| `/tv` dedicated TV research web app | `307 → /pro?view=tvchart` | Opens original Pro chart/Pine module inside same app |
| `/classic` classic screener web app | `307 → /pro?view=screener` | Opens original Pro screener in same app |
| old duplicate HTML/JS/CSS | removed | One maintained frontend codebase; no parallel browser calculation pipeline |

## Functional inventory

| Component | Existing v6.3 | v6.4 action | Caveat |
|---|---|---|---|
| Pro screener / four setup logic / universe | Yes | Retained, relocated summary into Screener tab | Only verified feed-backed entries are eligible for research signals |
| Trading/chart/Pine/S1-S2 | Yes | Pro advanced chart retained; missing JS callback functions repaired | Pine support is only a restricted research subset, not full TradingView Pine v6 |
| Standalone `static/` TV chart | Yes | Removed frontend; redirect to Pro chart | Its separate custom rendering/UI was not duplicated; core Pro chart functionality retained |
| Command Centre overview/health | Separate | Rebuilt as a native Pro Overview | Uses the same backend health/safety/result endpoints |
| Classic Screener | Duplicate standalone | Removed; uses Pro Screener | Distinct old Classic styling/UX intentionally retired |
| Signal ledger | Fragmented | Added dedicated native view and health summary | From `/api/result/scan`; server may have no scan; no synthetic rows |
| Paper order journal and guard | Server + other UI | Native pending-order form, protected read/cancel, operator panel | No realistic paper fill matching, broker margin/stop processing or performance accounting |
| Macro, flows, intraday, backtests, risk | Original Pro tabs | Preserved | Backend data quality and research assumptions remain unchanged |
| Browser JS/CSS | Legacy CDN and repeated assets | Compiled local CSS; local mini line-chart utility; removed duplicated pages | Mini line chart does not cover entire Chart.js API |
| Live broker placement | Locked in v6.3 | Still locked | Do not enable without independent regulatory, safety, OMS and feed certification |

## Backend boundaries and data provenance

New `static/pro-unified.js` is purely a UI/controller to the existing Python endpoints. It batches duplicate simultaneous identical GET calls, uses no synthetic OHLCV, never computes RSI/ADX/EMA locally for trading signals, and has no second scanner scheduler. The broker API code remains retained for permitted data/read operations, protected by origin/host and operator-token checks. Live-order mutation is hard-locked in API; regression tests assert no broker adapter submission with a mocked connected broker. Sample historic files are **not** current market quotes. The 3,226 reference catalogue includes 1,087 unresolved mappings; default market data does not imply broad-live coverage.

## Release acceptance status

- **27/27 offline tests passed**: `python tools/run_offline_tests.py` (17 v6.3 guarded tests migrated to 6.4 plus 10 new unification tests).
- FastAPI TestClient confirmed `/`, `/tv`, `/classic` redirects and `/pro` 200; static assets 200; health/safety versions 6.4.
- Node JS syntax and `compileall` passed. Headless browser `page.set_content` with locally inlined real assets and health/safety fixtures showed no JavaScript uncaught errors while switching the sampled five tabs. A native Chromium network-navigated acceptance run was **blocked by local administrator policy** and is NOT claimed as passing.
- Removed duplicate frontend bundles; no CDN required to render Pro terminal scaffolding; the browser may still need network for actual market-data providers and Python dependency setup.
- **Not release-accepted**: first-launch on a user's Windows 11 environment, live brokerage authenticated feeds, all scanner/backtest outcomes, exchange-order execution, option contract lifecycle, authenticated trade reconciliations, Pine bar-by-bar parity, enterprise observability and regulatory production controls.

## Next meaningful test gates

1. Windows 11 unpack → `start.bat` → browser tab switch/chart drawing/scan workflow smoke and restart recovery.
2. Validate official contract/master and point-in-time NSE/BSE stock-universe mapping; track unresolved entries and feed provenance.
3. Replay broker-sourced historical 30-second through 1-week candles with agreed sessions, timestamps and gap handling.
4. Compare S1/S2 and Pine subset signals against hosted TradingView golden fixtures, then certify backtest input point-in-time behavior.
5. Independently build and certify broker OMS/RMS, margin, stops, partial fills and kill-state recovery before any consideration of live order enabling.

**Verdict:** one cleaner, guarded local research terminal; **not** a production trading system.
