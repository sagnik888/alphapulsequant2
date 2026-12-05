# AlphaPulse Quant v6.3 — A–Z Cross-Audit, Fix Register & Acceptance Evidence

**Prepared:** 6 Nov 2026 IST.  
**Baseline inspected:** `AlphaPulse_Quant_v6_2_Unified.zip`.  
**Inputs:** the two independent v6.0/v6.1 Markdown comparative audits dated 5 Nov 2026, `Executive Summary (6).docx`, and `AlphaPulse Algo Systems Audit.docx`.

## 1. Evidence calibration: four reports versus the actual v6.2 code

| Report | What was substantiated when checking v6.2 | Caution about claims |
|---|---|---|
| `AlphaPulse_v60_vs_v61_Independent_Audit_2026-11-05(1).md` | Prior release had unauthenticated broker mutations; old browser candles/alternative indicator routes, restricted Pine support, stale limited cache, incomplete contract master. v6.2 still had **unauthenticated live mutations** when no `ALPHAPULSE_API_TOKEN` was set, **hash-generated fake quotes/scanner inputs**, and reachable browser-side scan/backtest fallback. | Its v6.0/v6.1 tests do **not** establish v6.2 or v6.3 readiness. Earlier statement “synthetic waveform reachable” was **not identical** in v6.2: sine generator had been disabled, but *stock-level invented metrics remained active*. |
| `AlphaPulse_Quant_v6_vs_v61_Independent_Comparative_Audit_2026-11-05(1).md` | v6.0 broader route breadth and multiwindow limiter; v6.1 safer operator boundary and edge-triggering. v6.2 retained some strong features but broke the operator boundary and kept duplicate browser computations. | Distinguishes *exposed code paths* from *proven order lifecycle*. 2026 order limits vary by provider and API class; one bucket is not complete regulatory certification. |
| `Executive Summary (6).docx` | Good architecture checklist: ingestion, indicators, event-driven risk, OMS, reconciliation, backtest, security, governance. | **Generic System A/System B** conceptual analysis. Its “85/100 versus 65/100” scores cannot be attributed to real AlphaPulse v6.2 code or validated performance. Reject as evidence of production readiness or alpha. |
| `AlphaPulse Algo Systems Audit.docx` | Useful high-level layering: universe/data → strategy → scoring → backtest → API/storage → UI/broker. Its v6.1 safety emphasis agrees with tested deficiencies. | The report explicitly describes partial ZIP inspection via *compressed printable token blocks* and inferred modules, not full source-level runtime verification. Assertions like “ready for immediate production use” cannot substitute for verified live feeds/fills or end-to-end test evidence. |

### Verified baseline reproduction

At the start, the unmodified ZIP's default offline runner completed **28 passed in 12.93s**. A separate mock-broker `TestClient` request to `POST /api/order/place` in LIVE mode while no API token was configured returned **HTTP 200 and invoked mock.place_order once**. `POST /api/killswitch` also accepted requests without a mandatory token. **Zero real broker orders** were sent. Both behaviors are now rejected. Inspecting Pro Terminal `buildStockObject()` exposed another direct defect: hash-derived reference “prices” and stock-indicator snapshots were created without actual OHLCV; this had not been fully fixed by the v6.2 README's removal of the separate sine-wave OHLCV generator.

## 2. Itemized repair and outstanding issue matrix

`FIXED` means exercised through source review/targeted offline tests; it does **not** mean live-market proven. `LIMITED` indicates a guarded, honest implementation with remaining acceptance work. `OPEN` means a real production gap remains. Multiple issues share an engineering root cause and therefore one implementation may resolve several report recommendations.

| ID | Priority | Finding / A–Z process area | Evidence / action in v6.3 | Status |
|---|---|---|---|---|
| A01 | P0 | Unauthenticated live Angel One order submission | Mandatory operator auth and explicit `LIVE_ORDERS_LOCKED` for any non-PAPER mode; mock broker call count zero | **FIXED/LOCKED** |
| A02 | P0 | Unauthenticated cancel/modify/convert calls | No live broker mutation under any order mode, including convert; mocked regression | **FIXED/LOCKED** |
| A03 | P0 | Kill switch POST unprotected | Operator token required, boolean payload checked, atomic persisted JSON state | **FIXED** |
| A04 | P0 | Invalid/unknown F&O contract paper tokens accepted as plausible broker tokens | Paper only NSE/BSE mapped reference identifiers, internal `PAPER:EXCHANGE:SYMBOL` tokens; NFO refused | **FIXED/GUARDED** |
| A05 | P0 | Fake immediate PAPER_FILLED and fictitious P&L | `PAPER_PENDING` with zero fills; valid cancel/amend only; no simulated fills claimed | **FIXED/NO MATCHING** |
| A06 | P0 | Missing mandatory auth for sensitive broker/account read routes | Token + loopback peer + Origin + Host rejection, guarded `/ws` | **FIXED** |
| A07 | P0 | Reference stock hash-generated prices and prices of 50 named leaders | Removed `REAL_PRICE_ANCHORS`, `_hashSym`, `basePx` and synthetic stock initialization | **FIXED** |
| A08 | P0 | Synthetic stock RSI, ADX, RVOL, FPI, setups, RSI scores before scan | Removed initial 2,139 mapped-stock deterministic profiles; states await verified backend | **FIXED** |
| A09 | P0 | Independent direct Yahoo JS/CORS proxies and alternative live scanner | CORS proxy domains removed; direct browser Yahoo function disabled; server-only scan | **FIXED** |
| A10 | P0 | Browser backtest reports preselected Sharpe, Calmar, simulated max DD & Monte Carlo | Removed the invented client backtest fallback; no result unless server completes | **FIXED** |
| A11 | P0 | Wrong Yahoo fallback interval labelled 3m/10m/4H | Removed frontend chart Yahoo fallback entirely; server timeframe/symbol equality enforced | **FIXED FRONTEND** |
| A12 | P0 | Unverifiable browser on-the-fly chart candles | No waveform synthesis/cache poisoning; chart no-bars state and source/as-of/stale badges | **FIXED FRONTEND** |
| A13 | P0 | Conflicting Pine runtimes / unverifiable browser Pine signals | Browser Pine evaluator explicitly refuses and generates zero signals; backend AST subset retained | **LIMITED** |
| A14 | P0 | Heuristic 32–74% 'empirical win probability' / false half-Kelly optimal | Score remains ranking only; backend returns null/NaN for probabilities/Kelly; UI “Not calibrated” | **FIXED** |
| A15 | P1 | Open NSE cash market after 15:30 | 09:15–15:30 IST gate for regular 2026 cash trading session; special sessions not assumed | **FIXED/LIMITED** |
| A16 | P1 | Lose Upstox per-minute / 30-minute quotas | Retain 1s/1m/30m limiter, conservative group ≤10/s, ≤500/min, ≤2000/30min | **LIMITED** |
| A17 | P1 | Browser vs server duplicated signal/indicator scoring | `scoreAndPlanStock()` no longer changes server grades; local chart/pine/backtest alternatives removed | **FIXED FOR AUTHORITY** |
| A18 | P1 | Unauthenticated CSV import can poison local data | Operator token required for import & deals upload | **FIXED** |
| A19 | P1 | Paper order ID reuse duplications | Atomic SQLite client ID conflict/idempotence; test same request twice/mismatched twice | **FIXED FOR PENDING** |
| A20 | P1 | Changing paper instrument on order modify | Match stored symbol, exchange, internal paper token; reject symbol switch | **FIXED** |
| A21 | P1 | Broker WebSocket availability lost in v6.1 | v6.2 `/ws` kept, now operator-protected and loopback only; heartbeat semantics retained | **RETAINED/GUARDED** |
| A22 | P1 | Extra API server mirrors ports 6000/8765 | Startup binds only 127.0.0.1:6080; Host/Origin checks | **FIXED** |
| A23 | P1 | MTF shared-cache fallback used wrong interval | Service now fails closed when requested timeframe has no valid bars; browser labels matching | **FIXED TARGETED** |
| A24 | P1 | Cache 38,003 OHLCV rows but only seven tokens (five stocks + two indices) | No claim of 2,139 cached intraday stocks; cockpit separates mapping coverage from history | **LIMITED DATASET** |
| A25 | P1 | 1,087 unresolved reference catalog rows | Explicitly shown as unresolved; no fake ticks/tokens generated; official ETL still needed | **OPEN** |
| A26 | P1 | Feed freshness/quality not proven across all bars | Backend source/as-of/stale metadata shown; stale bars flagged; end-to-end broker provenance unverified | **LIMITED** |
| A27 | P1 | Incomplete broker-specific, route-specific 429 handling and rolling 1s/1m/30m quotas | Existing generic limiter preserved/conservatively tuned; live order-rate class not yet implemented | **OPEN FOR PRODUCTION** |
| A28 | P1 | No market-quality 30-second incremental tick aggregation/replay/reconnect checkpoint | Shared feed/cache exists; durable and deterministic tick-to-candle replay not proven | **OPEN** |
| A29 | P0 | No broker-reconciled order state with partial fills/cancel races/stop orders | Live locked; pending paper ledger avoids fake fills, but does not solve production OMS | **OPEN** |
| A30 | P0 | No independent broker-confirmed RMS: margin, freeze quantities, expiry, Greeks, risk limits, portfolio heat | Existing position sizing is heuristic/simulated and cannot be trusted as standalone real RMS | **OPEN** |
| A31 | P0 | No official refreshed NSE/BSE cash and F&O contract master | Historic reference list retained; NFO paper requests rejected; active derivatives master still absent | **OPEN** |
| A32 | P1 | No verified TradingView Pine v6 hosted equivalence / S1/S2 candle parity | Restricted AST scanner rejects unsupported syntax and is labelled non-trade-eligible | **OPEN** |
| A33 | P1 | Backtests susceptible to delisting/survivorship, fills, slippage and point-in-time data | Server-side portfolio/backtest/research retained; no audited real-life backtest quality score | **OPEN** |
| A34 | P1 | No Windows 11 real install/broker credentials/live stream E2E test | Start script improved; local FastAPI TestClient / static browser rendering tested; Windows not available here | **OPEN** |
| A35 | P1 | Custom/holiday sessions other than listed 2026 NSE cash holidays | Closed outside confirmed sessions and outside 2026; special sessions need official feed | **LIMITED** |
| A36 | P2 | Standalone modern UI while retaining Pro features | New responsive vanilla JS/CSS cockpit at `/`, old Pro at `/pro`, TV at `/tv`, classic at `/classic` | **FIXED UI** |
| A37 | P2 | Old Pro CDN dependence and charting fidelity | New cockpit self-contained; Pro still depends on Tailwind and Chart.js CDNs | **OPEN** |
| A38 | P2 | Event journal, real monitoring isolation, shock tests, restart recovery | Some SQLite order/runs and tick streams; durable independent full lifecycle incomplete | **OPEN** |
| A39 | P2 | Complex macro scenario values presented as 'live' | Macro scenario analytical model retained, **not certified live data**; must treat initial macro values as scenarios | **OPEN/PRESENTATION** |
| A40 | P2 | Audit reproducibility and v6.2 historical tests bound to unsafe contract | Created dedicated v6.3 suite and documentation; old suite retained but expected auth/root assumptions now obsolete | **LIMITED** |

## 3. Test evidence and boundaries

| Check | Result | What that demonstrates |
|---|---|---|
| Unmodified supplied v6.2 default offline runner | 28/28, 12.93s | Baseline self-tests passed but missed unsafe order behavior and fabricated stock metrics |
| Mocked connected live broker / no token before upgrade | HTTP 200, mock place call **one** | v6.2's unauthenticated live path was real and reproducible |
| v6.3 new test suite | **17/17 passed** | Operator barrier, broker zero-call, paper state, NFO instrument refusal, no synthetic browser stock data/backtest, score/Kelly nulls, calendar, limiter, JS/Python syntax |
| Original v6.2 suite after earlier v6.3 safety patch | **23 passed, 5 failed** | Five expect the previous `/` page or unauthenticated order behavior; not hidden as green |
| Further original-suite rerun | **timed out** during tests | Not counted as successful rerun; old network-sensitive runner is not a v6.3 release acceptance suite |
| Browser-rendered cockpit static layout | Captured PNG with real packaged historical cache injected via local snapshot | Visual CSS/rendering only; browser navigation blocked by environment Chromium policy |
| Windows 11 startup, actual broker connectivity, order fill, outage drill, TradingView-hosted parity | **NOT TESTED** | These must be externally accepted before production; live orders remain locked |

**No real trade, broker account, personal credentials or exchange order used in tests.** Client-side display of values in cache must never be mistaken for fresh external market data. The 3,226-row CSV is not an official current contract master.

## 4. Acceptance gates before considering real-money routing (not implemented)

1. Obtain NSE/BSE broker official daily symbol+ISIN cash/F&O masters with expiry, lot, strike, freeze qty, tick and corporate-action handling; validate 2,139 mapped and 1,087 unresolved and separate actual exchange eligibility.
2. Verify licensed broker feed with exchange timestamp UTC→IST, provider provenance and TTL per instrument/TF, 30s tick-to-candle finalization, historical as-of and stale/reconnect semantics. Record exact scans and no fake data.
3. Implement single-source indicator engine/position state machine with durable event IDs, replay checkpoints, deduplication across rotation, restart/disconnection and trading session special days.
4. Obtain TradingView-hosted Pine goldens for S1/S2 plus relevant styles; compare time, MTF request.security semantics, intrabar, lookahead, SL/TP and event ordering bar-for-bar. Do not claim full Pine v6.
5. Build **isolated** broker OMS+RMS with explicit authenticated approval, broker/exchange ACK, partial fills, protective stops, cancel/replace races, NSE F&O physical settlement, margin, portfolio/sector/correlation, daily drawdown and kill persistence. Simulated submitted order != real fill.
6. Meet SEBI/broker static-IP, order type, rate window, technical approval and API obligations as applicable; obtain account-specific checks and test compliance on an actual Windows 11 machine.
7. Validate backtests with point-in-time constituents, delivery costs, spreads, slippage, walk-forward hold-outs and market-regime shifts; only then calibrate output probabilities and use sizing methods like Kelly.
8. Run paper and monitored market-data soak tests, chaos/restart replay, auth and data-poisoning tests and daily alarm acceptance. Re-enable live execution **only in a separately certified release**, never by flipping this version's env vars.

## 5. External standards (verification links)

- SEBI retail algo framework applicability extension: https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html
- NSE exchange holidays and official reference updates: https://www.nseindia.com/resources/exchange-communication-holidays
- Upstox API rate-limit matrix: https://upstox.com/developer/api-documentation/rate-limiting/
- TradingView does not run Pine within self-hosted Advanced Charts: https://www.tradingview.com/charting-library-docs/latest/resources/Frequently-Asked-Questions/

**Final readiness determination:** functional **offline research-development and paper-intent** build with meaningful frontend/backend safety fixes; **not certified live trading**, not a production OMS, and not a Pine v6 replica. Do not attribute any user-visible score or demo-like output to a proven win probability or a live exchange feed without independent validation.
