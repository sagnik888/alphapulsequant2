# AlphaPulse Quant v7.2.8 — Independent End-to-End Reaudit & Upgrade

**Audit date:** 12 November 2026 (IST)  
**Source:** The v7.2.7 Validated Cash Hybrid Full Windows ZIP, freshly extracted.  
**Result:** v7.2.8 Cash Paper Clock Integrity edition, with code changes, regression tests, and release validation.

## Executive outcome

v7.2.7's bundled tests passed, but a new analysis of the broker-tick → paper-position → stop/target chain found two high-priority timing defects, plus a chart-volume integrity problem. v7.2.8 fixes these within the existing single Full Pro UI and guarded-paper backend. It remains a research/guarded-PAPER application, **not an autonomous live trading application**.

## Reproduced defects and implemented corrections

| ID | Severity | v7.2.7 issue | v7.2.8 correction | Independent test |
|---|---|---|---|---|
| 728-01 | High | `hybrid_core.evaluate_protective_levels` rejected a genuinely later exchange quote when its exchange timestamp was earlier than `paper_positions.updated`, which is local processing time. This happens with network and processing latency. | New `paper_position_exchange_clock` table records the opening/matching quote's exchange UTC timestamp separately from the local journal/DB timestamp. Protective eligibility uses source exchange chronology, while historical positions without verified clocks retain conservative fallback. | Simulated 3-second broker latency with a later stop quote; stop now simulated at the worse observed price, position flattened, FIFO cash/audit integrity preserved. |
| 728-02 | High | A protection change could interact incorrectly with quotes whose exchange timestamp preceded the operator's edit. | Sidecar records `protection_amended_utc`; no changed stop/target is triggered by a quote already published before that edit. | Replay-before-amendment rejected; subsequently later quote accepted. |
| 728-03 | High | The global 650 ms `_CASH_LAST_AUTOMATCH` throttle skipped an authenticated stop/target match for another stock when two symbols updated close together. | Removed cross-symbol cooldown. Each accepted quote for a paper-matching token checks whether that symbol has active pending/protected exposure; only relevant symbols trigger reconciler. Single matcher lock retained, with a bounded two-second wait. | Back-to-back RELIANCE + HDFCBANK cases both considered; idle-symbol tick does not start a reconciliation. |
| 728-04 | Medium/High | Applying cumulative broker day-volume deltas to a downloaded OHLC candle could double count traded shares and distort a volume indicator. | Provider-existing candles retain their volume. A newly broker-created bucket has **partial** tick-derived volume (starts at 0); subsequent strictly ordered, same-session cumulative deltas are added only in that tick-created bucket. Cache metadata labels volume completeness. | Existing candle volume stays at 150 when broker day-volume rises 200→210; subsequent newly tick-created bucket accumulates verified 5-share delta. |
| 728-05 | Low | Release, API and UI metadata referred to v7.2.7 only. | Bumped all active release/health/launcher/HTML labels to v7.2.8, exposed `/api/equity/v728`, kept `v727`, `v726`, `v725` aliases, and rebuilt a fresh v7.2.8 checksum manifest. | Local HTTP status, alias, authorization and JavaScript syntax checks. |

## Independent A/B reproduction against original v7.2.7

The new v7.2.8 tests were also executed against the **unmodified** original v7.2.7 code to distinguish regression coverage from merely exercising new code. All three selected original defects were reproduced:

- Exchange-time/local-time inversion: original `evaluate_protective_levels` produced 0 simulated stop exits when 1 was required by the later broker quote.
- Global auto-match suppression: original matching invoked only once across two back-to-back stocks, instead of twice.
- Volume-overlap arithmetic: original provider candle volume increased from 150 to 160 on a broker volume delta already contained in that provider candle.

All three selected cases, together with the three other new boundary tests, pass in v7.2.8. This A/B test uses **controlled test fixtures**, not real market events.

## Test and acceptance ledger

| Validation | Result | Limits |
|---|---|---|
| Unchanged v7.2.7 suite, before modifications | **416/416 passed in 28 test files** | Confirms baseline only, not completeness of test coverage. |
| Upgraded v7.2.8 test suite | **422/422 passed in 29 isolated processes/files** | 6 new negative-path tests, legacy regressions retained. No real broker feed. |
| Executed extra tests | **6/6 passed** | Price/time/volume arithmetic-only fixtures, not claimed exchange executions or authentic market observations. |
| Local loopback Uvicorn HTTP | **15/15 targeted checks passed** | `/api/health`, `/pro`, research endpoints old/new, token 401, origin 403, live order 423, cash accounting. |
| Python source compilation | **PASS** | Backend, market modules, research modules, test sources and tools. |
| Every shipped static JavaScript source | **PASS, node --check** | Static syntax verification; not visual acceptance. |
| Browser navigation | **BLOCKED BY TEST ENVIRONMENT** | Chromium navigation returned `net::ERR_BLOCKED_BY_ADMINISTRATOR` even for `data:` and `file:` URLs. A fresh end-user browser workflow was therefore **not verified** this turn. Previous 39-workflow bridge results are not reused as new execution evidence. |
| Release SHA256 manifest / extracted ZIP | **VERIFIED after packaging** | Immutable code, UI, tests and docs; market data and secrets remain mutable by design. |
| Native Windows `start.bat` first-run | **NOT TESTED** | Linux host; needs Windows 11 + installed Python testing. |
| Real Angel One/Upstox/Zerodha market session and real fills | **NOT TESTED** | Requires authorized broker session, exchange master and trading-hour observation. No real order mutations. |

## Remaining material gaps and why they are not claimed fixed

1. **Live current market data**: No connected authenticated NSE/BSE broker feed in this environment. Hardcoded cash token map is a limited research/paper subset, not a current full-universe contract master. Bundled historical data are not live.
2. **Live broker OMS**: Broker-authorized idempotent orders, actual exchange fills, partial fills, native stops, kill-switch account readback and restart reconciliation are absent. Risk controls cover paper intents only.
3. **Full-stack browser acceptance**: All UI controls, storage persistence and chart redraw under a genuine connected browser remain to be exercised. Browser sandbox blocked direct navigation; static checks and HTTP route tests are not equivalent.
4. **Market quality and provenance**: Corporate-action adjustments, primary-source financial point-in-time provenance, current holidays/instrument validity, bid/ask depth, market impact, exact broker fees and reliable clock synchronization require verification.
5. **Stop protection SLA**: The improved auto-match path is **not** an independent exchange-native stop or guarantee. High-volume socket/SQLite backpressure, transient tick drop on contention and disconnect/restart supervision need market-hour certification.
6. **Model quality/profitability**: No independent walk-forward history, leakage-free forward paper performance or verified success rate was established. Research scenarios are not trading recommendations.
7. **Operational acceptance**: Dependency installation, antivirus/firewall, startup/upgrade migrations, file permissions and multi-day market-session endurance require Windows-native testing.

## Release content and startup

- Single `start.bat` opens the retained Full Pro terminal once the correct v7.2.8 server is healthy at `http://127.1.0.1:6080/pro`.
- `python tools/verify_release_manifest.py` checks immutable app files. Mutable `.env`, local credentials, market imports and state are intentionally excluded.
- `test.bat` runs packaged unit and integration tests.
- The ZIP does **not** contain an operator token, active broker session, generated paper account DB or test-generated quote data.
- Research endpoint aliases `/api/equity/v725`, `/api/equity/v726`, `/api/equity/v727` remain valid; the new UI uses `/api/equity/v728`.

**Assessment:** A verified code-level improvement of the paper quote lifecycle and chart data integrity; **NOT** proof that every bug, feature gap or live-trading requirement has been completed.
