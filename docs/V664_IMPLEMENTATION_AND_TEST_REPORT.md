# AlphaPulse Quant v6.6.4 — Source-Audited Repair Release

**Build date:** 10 Nov 2026 | **Source base:** `alphapulsequant-main (1).zip` (v6.6.3)
**Input audits:** `AlphaPulse_Quant_v6_6_3_Deep_Code_Audit_and_Upgrade_Blueprint(1).md` and `read understand test investigate n audit and anal....docx`.

## Executive classification

This is a **correctness, security and deterministic-model repair release** for the original unified FastAPI research / paper-trading system. It is **not** a full implementation of the two reports' longer-term ML, point-in-time backtesting, streaming data-warehouse, broker-specific order-management or regulatory-certification proposals. Real broker order routing remains disabled by design.

The previous dashboard, research screeners, market/fundamental/macro engines, simulated paper ledger, instrument list, TradingView-style chart interface and start.bat remain in the package. This is a full application source ZIP, not a stand-alone patch.

## Audit → actual code outcomes

| Finding | Disposition | Implementation / tests |
|---|---|---|
| SEC-01 unauthenticated scanner and job mutations | **FIXED, offline regression verified** | All `POST/PUT/PATCH/DELETE` requests under `/api/` require local operator token; sensitive GET endpoints also guarded. New `test_v664_critical_regressions.py` checks multiple routes; legacy insecure assertions corrected. |
| SEC-02 frontend authentication bypass | **FIXED, Node tested** | `ap64EnsureOperator()` now verifies or opens modal; previous `isScan` exception removed; `<dialog>` restored to unified HTML; `node tools/test_operator_frontend_node.js` passes. |
| SEC-03 broker credential mutation without auth | **FIXED, offline tested** | Broker credential/token routes guarded; UI-supplied credentials are no longer persisted silently into plaintext `.env`. OS keyring integration is **NOT IMPLEMENTED**. |
| SEC-04 untrusted webhook buffer | **HARDENED, integration pending** | Webhook POST and event-list GET now require operator token. This deliberately fails closed for unauthenticated external broker push events. A provider-supported signed webhook / mutually authenticated ingress must be designed before external webhook automation. |
| SEC-05 runtime environment token readback mismatch | **FIXED by removing redundant per-order checks** | Order routes rely on one cached startup operator-token authority instead of a second read of mutable environment variable. Rotating process token still requires clean controlled restart. |
| DATA-01 absolute staleness bypass | **FIXED, synthetic regression** | `Chain._fresh` now checks both peer freshness and **absolute IST calendar age**, rejecting bars older than configured `max_stale_days`. Holiday/session-aware per-timeframe SLAs are future work. |
| DATA-02 Yahoo partial batch permanently blacklists symbols | **FIXED, mocked regression** | Partial failures retry instead of adding to `_unindexed`; direct v8 fallback attempts remaining tickers. Result still depends on Yahoo transport and external access. |
| DATA-03 missing `open` synthesized from `close` | **FIXED, regression** | `_norm` rejects invalid OHLC rather than creating prices; volume missingness is not yet comprehensively flagged per provider. |
| DATA-04 Upstox current-day candles use historical API | **FIXED, mocked official V3 path** | Historical completed sessions via historical endpoint; current-day via `/v3/historical-candle/intraday/{key}/{unit}/{interval}`, merged and de-duplicated by timestamp. A real authenticated Upstox session was NOT run. |
| UI-01 fabricated entry, stops, targets and indicators | **FIXED for Pro UI result mapper, regression** | Missing calculated values remain `None`/JSON `null`, with `tradePlanReady`, `priceQuality`, `planQuality`, `missingFeatures`; no invented `qty=1`, change=0 or 100.1/96/108 price plan. Other older frontend analytics may still contain UI-side fallback assumptions. |
| RISK-01 forced minimum quantity 1 | **FIXED, source checked** | Quantities clamp to zero when any budget/plan is invalid. Additional whole-screen zero-budget fixture remains recommended. |
| BT heat before entry slippage | **FIXED, source checked** | Heat is evaluated against post-slippage net fill and final affordable quantity. A formal end-to-end portfolio-heat fixture with adversarial slippage remains recommended. |
| Dual S2 gap-stop fills at stop instead of worse open | **FIXED, deterministic regression** | S2 long/short now checks adverse open first; test captures an open at 90 and records 90. |
| S2 signal-bar close used as actual entry | **FIXED, deterministic regression** | S2 signal produces `PENDING_NEXT_BAR_OPEN_RESEARCH`; execution opens on next observed candle, using previous-bar ATR for stop. Entry fields tagged as research fills, pending intents are not misreported as executions. |
| S2 candlestick Harami mislabeled | **FIXED, source checked** | Bull/Bear Harami no longer fall through to Piercing/Dark Cloud label. Pattern trend-context calibration remains open. |
| Pine `plot(max(open,close))` comma argument failure | **FIXED, deterministic regression** | Parser splits top-level comma-separated arguments while retaining parentheses and quotes. Does not claim full Pine Script semantic parity. |
| Pine dynamic scalar `last value` look-ahead | **FIXED / explicit unsupported** | A time-varying parameter to `ta.ema` etc rejects with a clear causal-execution error instead of backfilling future final value. Supported constant scalar params remain valid. |
| Pydantic v1/v2 `mode` constraint | **MITIGATED, tested under current environment** | Endpoint explicitly checks supported `single`/`universe` values. Exact Pydantic v1 Windows compatibility still needs separate environment testing. |
| OPS-01 old 19 SHA256 mismatches | **FIXED in newly rebuilt file inventory** | `tools/verify_release_manifest.py` verifies fresh `docs/V664_RELEASE_SHA256.txt` across the exact newly packaged files. Original v6.6.3 manifest retained as historical artifact only. |
| Frontend displayed user broker ID / public IP as hardcoded default | **FIXED** | Unsupported static broker client/IP/connected status replaced with unverified labels; real status loaded from backend when authorized. |
| Paper RMS manual protective exits only | **NOT YET FIXED** | A continuous independent order/stop watchdog requires authenticated streaming, durable restart semantics and separate execution certification. Disabling UI notices without this implementation would be unsafe. |
| Deterministic multi-timeframe golden parity | **PARTIAL** | Existing rule tests plus 11 new regression tests pass. Full Pine vs Python vs live screen vs historical replay at every timeframe is not yet certified. |
| Point-in-time universe, full historical fundamentals, corporate actions | **NOT YET IMPLEMENTED** | Existing current-universe backtests remain subject to survivorship and data-vintage biases. |
| Six-factor regime, factor orthogonalization, Kelly / calibrated win probability | **NOT IMPLEMENTED** | Existing heuristic score retained; `est_win_prob` and `kelly_half_pct` intentionally unavailable until leakage-safe out-of-sample calibration. |
| Broker WebSocket continuous tick → marketwide signal engine | **NOT INTEGRATED/CERTIFIED** | Existing broker adapters preserved; current authenticated API streaming coverage not tested. |
| New vectorized S1/S2 or full Pine AST compiler | **NOT IMPLEMENTED** | No unsupported 15x, 25x or 40x performance promise. Current targeted correctness patches do not establish speed-ups. |
| Walk-forward 5-fold purge/embargo/DSR/PBO | **NOT IMPLEMENTED** | Current tournament uses single 60/40 split; any probability/profitability claims remain unverified. |

## Verification ledger

- `python -m compileall -q .` — PASS on Linux Python runtime.
- `python -m pytest -q tests --disable-warnings --maxfail=5` — expected **149 passed** (138 original suites + 11 new tests) after freezing manifest.
- `node --check static/pro-unified.js` — PASS.
- `node tools/test_operator_frontend_node.js` — `NODE_UI_PASS`.
- `python tools/verify_release_manifest.py` — expected all packaged tracked file hashes matching after archive freeze.
- FastAPI `TestClient` critical route admission tests — PASS.
- Direct real-world AngelOne / Upstox / Yahoo live market feeds — **NOT VERIFIED** (network/account credentials and exchange entitlement unavailable in offline harness).
- Native Windows 11 `.bat`, all 11 views in Chromium, complete market hours run, broker session restart and real fills — **NOT VERIFIED**.

The 11 regression additions use **only fabricated price bars in isolated tests**, not in production feeds. No synthetic market feed has been enabled in the running application.

## Remaining priorities and acceptance gates

1. **P1 data/coverage:** ensure every symbol/timeframe and every score factor carries source, market-asof, receive-asof, missing reason and verified session freshness; broker WebSocket plus session-aware gap repair and data-quality screen.
2. **P1 execution semantics:** Pine scalar/tuple/MTF parity and actual intrabar event ordering across S1/S2/portfolio simulator; independently verify partial stops and same-bar fill policy.
3. **P1 research integrity:** point-in-time universe, corporate actions, historical public fundamentals and flow vintage; event-time availability parity in scan and backtest; complete configuration-dependent cache invalidation.
4. **P2 intelligence:** rolling purged walk-forward, OOS calibrated estimates, confidence intervals, net-of-cost forecast, conditional market-regime/sector training and baseline comparison. No Kelly orders without calibration evidence.
5. **P2 paper and production operations:** independent paper watchdog with verified tick freshness, bounded latency, restart-safe event state; then **separate** broker-approved live OMS project and exchange-compliant activation.

## Official reference paths (information, not validation of broker integration)

- Upstox V3 current intraday: https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/
- Upstox V3 historical: https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/
- SEBI 2025 retail algo framework timeline: https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf

## Build provenance and safe operations

The archive includes original code, market cache and stock master. Original archived audit/release documents are preserved. It excludes any newly generated `operator_token.txt`, `.env`, local paper-trading database, local operational logs and Python bytecode. On first start, a new local operator token is generated; obtain it with `Open_Operator_Token.bat`. Keep broker keys out of shared ZIPs and plaintext repositories.
