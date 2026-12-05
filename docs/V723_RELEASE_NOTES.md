# AlphaPulse Quant v7.2.3 — Backtest / Scanner Integrity Re-Audit

## What changed

1. **Research honesty** (`webapp/index.html`): removed a browser fallback that fabricated 16 variant performance rows, six signal-study rows, and a fixed 0.74 rank correlation when a backend job failed. The UI now clears results and reports `NO_VALIDATED_STUDY`. Valid results require `data_policy=REAL_ONLY` and a nonempty server tournament. Backtest IID bootstrap language no longer claims verified trading alpha.
2. **Stale signal exclusion** (`swingscreener/{panel,features,screen}.py`): missing-source stock bars may be carried forward for historical continuity but cannot borrow yesterday's volume, pass current-bar eligibility or generate a new research trigger on today's scan date.
3. **Price-execution consistency** (`swingscreener/engine.py`): no entry/stop/target/time exit from a forward-filled, unobserved source bar; if the final session lacks a quote for an open holding, the engine reports an unresolved position instead of an imaginary liquidation.
4. **Fail-closed statistics** (`swingscreener/{stats,service}.py`): terminal unpriced positions produce `UNVERIFIED_TERMINAL_VALUATION`, no Sharpe/portfolio expectancy or ordinary equity-curve success report. IID trade-bootstrap results expressly disclose their limitations.
5. **Honest validation split** (`swingscreener/research.py`): in-sample interval ends on the date before the out-of-sample interval begins. The API and dashboard disclose `NOT purged/embargoed` — a chronological holdout alone is insufficient to certify deployment.
6. **Reproducible constrained historical-case diagnostic** (`tools/cache_orb_diagnostic.py`): one specified 15-minute long-only opening-range breakout research rule, next-bar entries, 1.5R targets, stop-first ambiguity and a configurable flat cost stress. Saves `docs/backtest_cache_v723/diagnostic_{summary.json,trades.csv}`. This is NOT the Stage-2/VCP scanner backtest and does not mutate account or signal state.
7. **New negative-control tests** (`tests/test_v723_backtest_integrity.py`) plus correction to an older test that had been asserting stale Yahoo candles were acceptable as fresh signals.

## Historical-cache evidence

- **38,003** historical candles total; no daily/weekly data in shipped cache.
- Five equity tokens with 15m candles: RELIANCE, SBIN, INFY, TCS and ITC; two index tokens have zero-volume reference prices, not stock-volume flow.
- Most recent bar: **4 Nov 2026**; no authenticated live quote/feed tested.
- Illustrative first-hour ORB diagnostic, across 5 equity tokens: **182** event observations in **548** included symbol-sessions (69 symbol-sessions excluded for incompleteness).
- At a **25 bps round-trip cost assumption**: 40.66% positive net observations, mean net per event **-0.1066%**. Last chronological segment (76 observations) **+0.0329%** average — too little evidence for a stable predictive advantage.
- Flat cost scenario sensitivity: at 10 bps mean +0.0434% per observation; at 40 bps mean -0.2566%. These are isolated signal outcomes, not funded multi-position portfolio P&L.
- No official exchange historical-quote cross-validation, contract-note costs, queue, gap/partial-fill proof or 3,226-universe daily history.

## Deliberately incomplete

- Actual full-universe authentic historical backtest for Stage-2/VCP, pocket pivot, FPI/FII/DII, MTF and multibagger research requires more source history and point-in-time source timestamps.
- No live broker streaming or 3,226-stock authorization/candle/depth certification.
- No actual partially filled paper OMS, queue-aware execution, exchange settlement reconciliation or independently validated trading edge.
- Full Windows GUI clicks/restart testing not conducted by the Linux container.
- No real broker orders. Historical-cache and math diagnostics are read-only.
