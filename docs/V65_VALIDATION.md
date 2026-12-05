# AlphaPulse Quant v6.5.1 Hybrid — Independent-Style Release Verification

**Release:** 2026-11-06. Tests run in isolated Linux/Python environment on a loopback FastAPI `TestClient`; no connected credentials, browser-based Windows validation, exchange orders or network quote feeds are involved.

## What passed

`python tools/run_offline_tests.py` — **56/56 PASS**. `python -m pytest -q` — **56/56 PASS**. Both commands use clean test isolation for the v6.5 paper/RMS/fundamentals new suite, together with 27 retained/updated v6.4 UI and guarded research tests.

**29 new hybrid integration tests** together with 27 retained/updated v6.4 tests verify:

- Protected v6.5 RMS, audit, paper-ledger and fundamentals endpoints return **401 without operator token**.
- Fresh DB starts with **zero financial statements, positions, logs and synthetic trade history**.
- Live/AUTO broker orders remain **423 locked** even with operator token.
- Paper creation records `PAPER_PENDING`, enforces full idempotency including side/exchange/stop, and stores a linked audit event.
- Protective stop required and on correct side; unsupported MARKET/stop-limit order types do not bypass the paper limit-only path.
- True *maximum* individual notional ceiling, not the v6.3 defective 2.5x heat threshold; total 20% gross cap enforced across orders.
- Sector count enforced for distinct pending symbols, with configurable max; per-order and total stop heat rejected above ceiling.
- Amendments re-evaluate the authoritative RMS rather than modifying records without risk validation.
- Paper cancellation, kill-switch and audit transitions behave consistently without broker cancel/modify calls.
- A close-only paper LIMIT ticket cannot reverse positions, cannot be amended into an opening trade, and reserves no additional gross/stop heat; pending same-symbol intents prevent conflicting entries. Daily realized P&L uses the India-local session date.
- Watchlist writes require authentication, cannot overwrite an existing reference token owner, and paper matching uses an immutable symbol/token map.
- Paper reconciliation requires authenticated feed identity, trusted subsequent exchange-timestamped last price, and freshness <=10 seconds; old/untrusted/non-crossed ticks do not simulate fills.
- Simulated fill remains idempotent and records signed position, estimated transaction fee, position stop-risk exposure and audit entry; never calls actual broker order placement.
- Append-only SHA256 audit check succeeds; ordinary `UPDATE` and `DELETE` of audit rows fail at the SQLite trigger layer.
- Daily simulated realized P&L loss breaker rejects new intent above threshold.
- Fundamentals status starts empty; source-tagged multi-year annual CSV successfully imports, screens and logs; bad source, unknown symbol, non-finite data and future-asof records are rejected.
- Stale historical chart assessment is not allowed to represent old bars as current.
- Canonical `/pro` and the additional local hybrid JS/template assets are served; no duplicate frontend systems required.

**27 retained/updated v6.4 checks** verify loopback and origin controls, prior order-mutation exploits remaining locked, no browser-generated fictitious bars/prices/win-probabilities, single Pro app routes, source assets, websocket authorization, tests of historical candle and session handling, JavaScript syntax and Python importability.

## Original v6.3 defects remediated in hybrid

| Previous verified defect | v6.5 status |
|---|---|
| Live order mutation endpoint reachable without operator auth | **Fixed by never routing ANY live mutation**, plus guarded HTTP token middleware |
| v6.3 6% heat cap accepted 9.04% modeled heat | **Rebuilt and tested exact cap**; stops mandatory for paper new/amend; no 2.5x slack |
| Sector and daily realized-loss gates described but missing | **Implemented on paper reservations**, with sector mapping identified as indicative and daily-fill fee-aware ledger |
| v6.4 RMS and audit monitoring removed | **Restored in a single Pro Terminal**, authenticated, linked audit chain and risk snapshot |
| v6.4 shipped test-populated operational SQLite | **Removed from release archive**; app creates clean `output/alphapulse.sqlite3` on start |
| Chart staleness metadata conflicting | **Reconciled canonical `stale` field with stricter session-aware `cache_stale`** |
| Single research front-end lacked user financial-statement screen | **Added guarded annual CSV import and transparent fundamental quality filters**, *not automatic financial-feed ingestion* |
| Starting while older app holds port could open wrong version | **New launcher checks port occupancy and verifies v6.5 health before opening `/pro`**; native Windows execution not tested |

## Explicitly NOT certified / not built

1. Real broker authorization, production credentials, account balances, cancel/modify safety under provider outages.
2. True live-market depth-based paper execution; partial fills; auction halts; slippage and latency distributions; cash/FO margin and exchange rulebooks.
3. Auto protective stop/target lifecycle, order bracket reconciliation and mark-to-market open P&L from a verified fresh quote for every symbol.
4. Certified full daily official NSE/BSE/Angel/Upstox current symbol and derivative contract master or full-universe live subscriptions.
5. Full annual statement ingestion (Screener/exchange filings), auditor validity, survivorship bias corrections or calibrated multi-year multibagger selection.
6. Full Pine v6 and TradingView runtime/visual parity; backtest walk-forward out-of-sample performance and production risk controls.
7. Current NSE/SEBI/broker algorithmic order compliance, exchange audits, Windows cold boot and UI screenshots, real-world latency/resource/load acceptance.

**No assurance of a profitable strategy, signal accuracy, real-money execution readiness or platform compliance is implied by 52 offline passes.**
