# AlphaPulse Quant v6.5.1 — Full Integrated Workflow and Architecture

## 1. Executable application ownership

- **One launcher:** `start.bat` checks dependencies + guards port 6080. `api.py` hosts the only active Pro Terminal: `webapp/index.html`.
- **One backend API:** FastAPI, Uvicorn, shared `swingscreener.service` stores, `haiku_market_cache.sqlite3` historical OHLCV, and an initially clean `output/alphapulse.sqlite3` for user activity.
- **One frontend identity:** `/pro`, older `/tv` and `/classic` URLs redirect to Pro views; `static/pro-unified.js` maintains one shared auth fetch bridge, `static/hybrid-ui.js` adds RMS/audit/finance controls without reimplementing price scanners.
- **One execution policy:** Broker live order place/modify/cancel/position conversion hard-disabled. This is a technical safety boundary, not a switchable UI label.

## 2. Source data / instrument / quote lifecycle

`data source credentials` -> `provider chain/quotas` -> `instrument mapping` -> `timestamped OHLCV` -> `shared cache` -> `session-aware freshness flags` -> `scanner/backtester/chart study`. Any missing or stale source is shown as source-unverified/historical; it must never imply a live executable signal. Current universe 3,226 reference entries, 2,139 mapped, 1,087 unresolved; no all-market live coverage claim. Cache includes about 38,003 old OHLCV records for 7 tokens. The S1/S2 and Pine subset are retained from v6.4 with no independent TradingView parity certification.

## 3. Research and signal engine lifecycle

1. Operator configures data source and scanning universe; schema/limits validation rejects bad settings.
2. `swingscreener.data`, `service`, `features`, `setups`, `quant`, `score`, `screen`, and `engine_s1_s2.py` apply their technical rule sets to sourced OHLCV. Backtest and intraday variants reuse shared data (no duplicate browser scanner logic).
3. Backend stores source-labelled result; UI renders Research-only signal tables. Win-probability figures remain unavailable unless independently calibrated; the UI does not invent success rates.
4. A signal cannot automatically create a real order; user must explicitly submit a protected paper LIMIT intent.
5. Top-25 factor changes are reconstructed from scan snapshots; they are not an exchange tick-subscription result for all symbols.

## 4. Fundamental research lifecycle

`user obtains annual filings` -> `CSV import with symbol, financial year, source URL/identifier, asof date, annual financial columns` -> `schema+numeric validation` -> `fundamentals SQLite table` -> `3+ annual consecutive rows` -> `revenue/PAT/EPS CAGR, ROCE median, debt/FCF/PE/promoter constraints` -> `transparent rules score 0–100` -> `research table`.

Only complete source-provided measures get points. No missing fields are guessed. This ranks companies against *screening filters*, **not predicted returns/multibagger probabilities**. Financial statement authenticity, restatements, split-adjusted EPS, period comparability and historical date point-in-time selection require an independent validation process.

## 5. Paper OMS, RMS, audit sequence (synchronous)

`Operator token` + `loopback request` -> `symbol belongs to mapped NSE/BSE reference catalog (cash ONLY)` -> `LIMIT price + valid absolute stop` -> `validate token↔symbol, quantity and producttype` -> `idempotency check matching all material fields` -> `paper RMS`: single notional, single stop risk, total paper gross exposure, total stop heat, max symbols, indicative sector concentration and realized daily loss -> `SQLite INSERT pending + audit hash-chain` -> `UI journal`.

- Pretrade uses **filled paper position risk + outstanding pending stop risk**, not just new orders, so moving order state cannot silently erase risk budget.
- Close-only existing-position LIMIT orders use `/api/paper/close`; they are never live broker exits, cannot reverse exposures, and add no new portfolio gross exposure/stop heat. The India-local trading day governs the daily paper loss breaker. Amendment re-evaluates the same limits and cannot silently change instrument/exchange; cancel marks pending only and audits it. Kill-switch persisted, blocks new intents and simulated fill reconciliation while active, but still permits paper cancellation.
- Synchronous local `DB_LOCK` serializes app-level mutation; SQLite persists records and audit-chain entries transactionally. Do **not** run multiple production writers or assume regulator-grade transaction isolation.
- Audit chain SHA-256 links each event's UTC time, action, actor, symbol, status, metadata and predecessor hash. SQLite triggers stop direct row modification. Separate filesystem ownership/backup/WORM requirements remain unimplemented.

## 6. Paper fill and simulated position ledger

`/api/paper/reconcile` requires valid operator access + inactive kill switch + active authenticated Angel One connection. Takes the latest server-side broker ticks only (not user-supplied prices), validates trusted callback marker, NSE cash token mapping, well-formed tz-aware exchange timestamp, 10-second recency of exchange stamp and local receipt, and occurrence strictly after intent creation. Only if `last trade price <= BUY LIMIT` or `last trade price >= SELL LIMIT`, it marks the paper order as `PAPER_SIMULATED_FILL`, with conservative **limit-price** assumed fill. Source is branded a hypothetical last-trade simulation, not actual order-book match.

Only fixed reference broker token IDs can authorize cash paper matching; mutable user watchlists cannot relabel a token to simulate a fill. The `paper_fills` and signed `paper_positions` tables record quantity, average estimated fill, per-leg illustrative fees, realized fees-adjusted P&L and modeled remaining position stop risk. **No automatic protective stop or bracket execution**, live mark-to-market or broker order lifecycle is implemented. A paper order may sit pending forever without a live feed/reconcile. No *real* buy/sell order can be routed from this workflow.

## 7. UI screens and endpoints

| Section | Function and API path |
|---|---|
| Overview | `/api/health`, `/api/result/scan`, `/api/safety` |
| Screener | `/api/scan`, `/api/run/scan`, results and historical ranking |
| Chart & Pine | `/api/tv/analyze`, `/api/tv/pine/scan`, `/api/signals/s1-s2` |
| Signals & Paper | `/api/order/place`, `/api/order/modify`, `/api/order/cancel`, `/api/oms/orders`, `/api/paper/reconcile`, `/api/paper/positions`, `/api/paper/fills`, `/api/paper/close` |
| Backtest | `/api/bt`, `/api/bt_runs`, service backtester |
| Research | Existing historic research + `/api/fundamentals/status`, `/api/fundamentals/import`, `/api/fundamentals/screen` |
| Macro & Flows | `/api/macro/analyze`, overlaid data sources and research context |
| Intraday & OB/OS | Existing intraday research and mean-reversion engines |
| Data & API | Provider diagnostics, source freshness, token IDs, quota telemetry |
| Risk & Costs | Existing position sizing and Indian-cost research calculators, NOT current broker account risk |
| Operations & Access | `/api/safety`, `/api/rms/status`, `/api/audit/logs`, `/api/audit/verify`, `/api/killswitch` |

## 8. Security / deployment invariants

- Application restricted to `127.0.0.1`, and rejects nonloopback clients/hosts plus untrusted browser origins in HTTP middleware.
- Operator token required for protected reads and mutations. Created locally if not configured; kept out of API responses. Do not share `.env`, the token or `.sqlite3` activity files.
- No link, button, API or environment variable enables real-money order submissions. Development can separately read broker positions/holdings if connected, but the server **must not create/update/cancel** actual orders.
- Validates paper request numbers, stop geometry, symbol-token consistency, and explicit mode; rejects fabricated F&O contracts.
- The official NSE/BSE and broker/master import flows are not equivalent to having a live certified contract database bundled in this ZIP.

## 9. Missing high-priority expansion gates

Before considering live usage: exchange-approved account access and connectivity, authoritative refreshed cash and derivative masters, F&O lot/tick/margin/expiry rules, user-specific kill switches and account reconciliations, orders/trades/fill status replication, partial fill and settlement handling, protective stop automation, multi-source historical point-in-time fundamentals and adjustments, end-to-end tick-to-trade trace, real market calendar special sessions, Golden/Pine parity and 3,226-symbol full-universe provider throughput testing. Independent compliance/security review is mandatory.

**The correct readiness label is local research + constrained paper simulation, NOT production live trading.**
