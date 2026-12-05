# AlphaPulse Quant v7.2.7 — Independent code audit, corrections, and verification

**Date:** 12 November 2026 (IST)  
**Upgrade base:** User-supplied AlphaPulse Quant v7.2.6 Hardened Hybrid Full Windows  
**Release:** AlphaPulse Quant v7.2.7 Validated Cash Hybrid  
**Trading domain:** Indian NSE/BSE cash equity research with a cash-paper ledger; live broker order execution is deliberately disabled and **not certified**.

## Executive decision

**Upgrade recommended.** This release addresses reproducible price/time/chart-integrity and package-verification defects missed by the 393-test v7.2.6 regression suite. This is a code and local-integration verification, **not** an authorized broker/exchange feed test or proof of profitability. It does **not** make unattended real-money execution safe.

## Reproduced defects, corrections and negative tests

| ID | Severity | Reproducible issue in v7.2.6 | v7.2.7 corrective action | Verification |
|---|---|---|---|---|
| T01 | High | `Hub.on_tick` substituted local receive time when broker exchange timestamp absent; malformed broker packets could become current chart candles | Mandatory timezone-aware, fresh exchange timestamp; no local timestamp fallback and no chart update without it | Adversarial missing, naive, stale and future timestamp tests |
| T02 | High | Cash symbol mapping used token alone, so a colliding NFO/BSE token could update an NSE cash chart | Require matching exchange segment `exchangeType=1` and approved symbol-token map before accepting a cash/index packet | NSE/NFO/BSE/other collision tests |
| T03 | High | Duplicate and out-of-order packets could replace latest LTP or candle close | Enforce monotonic exchange time, sequence checks for same-stamp packets, reject old/duplicate packets | Earlier, repeated and newer sequence tests |
| T04 | High | Disconnected / missing JWT transport callbacks could still alter shared chart cache | Require active authenticated broker callback before storing or broadcasting a trusted tick | Disconnected and unauthenticated tests |
| T05 | Medium | Non-finite and halted market observations lacked a common entry gate on chart bridge | Reject invalid price, stopped trading state, unrecognized tokens or bad timestamps before touching cache or paper matcher | Parametric rejection tests |
| T06 | Medium | `market.aggregate` chose first open / last close in source-file iteration order, not timestamp order | Chronologically sort normalized exchange bars before time-bucket aggregation | Deliberately shuffled same-minute OHLCV test |
| T07 | Medium | Release SHA256 verification failed after legitimate event/FPI/deals updates or imported calendars / NSE master refresh | Verify immutable source, tests and UI only; exclude explicitly mutable runtime reference/input files, credentials, output, cache | Ephemeral filesystem test checks mutable updates pass, modified JS and unlisted `.py` fail |
| T08 | Medium | Manifest validation was a manual utility rather than a Windows start guard | Added `start.bat` preflight of v7.2.7 source SHA256; fail closed with re-extraction guidance | Batch source review, actual generated ZIP verification, tamper tests |
| T09 | Low | Release metadata, UI label and research API path could refer to v7.2.6 | Synchronized v7.2.7 health, launcher, browser title and `/api/equity/v727` while preserving `v726`/`v725` aliases | API/legacy regression + browser tests |

## Test ledger — *executed*, not inferred

| Check | Result | Conditions |
|---|---|---|
| Legacy + upgraded Python regression suite | **416/416 passed** | 28 independently launched test-file processes; 393 existing tests plus 23 new adversarial tests; zero failed; no live external broker |
| Source compilation | **PASS** | Python `compileall` of backend, market module, package, tools |
| JavaScript static validation | **PASS** | Every shipped `static/*.js` passed `node --check` |
| Chromium DOM -> real FastAPI TestClient bridge | **PASS** | 39 UI workflows, 66 API calls, zero reported JS exceptions |
| Real loopback Uvicorn server | **PASS** | `GET /api/health` 200, `GET /pro` 200, authorized `/api/equity/v727/status` 200 |
| Local API authorization and origin | **PASS** | `/api/equity/v727/status` without token 401; untrusted Origin 403 |
| Broker feed connected/authenticated on live trading account | **NOT TESTED** | No real broker credential, stream subscription or entitlement available |
| Real exchange OMS / fill / protective order | **NOT CERTIFIED** | Intentionally unavailable; paper ledger only |
| Actual Windows 11 first-run launch | **NOT TESTED** | `start.bat` reviewed; execution environment Linux Python 3.13 |
| Complete controls across whole dashboard | **NOT FULLY TESTED** | Chromium covered 39 workflows, not all 372 HTML controls |

Tests execute artificial, isolated broker packets only for *invalid input handling*; they are not synthetic market observations used to create trading signals or simulate real prices. Chromium fixture computations are likewise mathematical acceptance tests rather than actual market history.

### Data coverage and as-of warning

Bundled `haiku_market_cache.sqlite3` contains **38,003 historical bars across 7 distinct tokens**, with its newest bar ending **2026-11-04 09:55 UTC**. This is a historical cache, not a 12 November live feed. The reference `indian_stocks_3226_sorted_by_mcap.csv` lists 3,226 historical rows, **not** independently established current NSE/BSE tradable coverage. Without authorized broker/exchange data, market-wide current price, spread, depth and validated walk-forward outcomes cannot be certified.

### Remaining known capability gaps (not silently claimed fixed)

1. **Real-time full-universe data** — symbol/ISIN/contract-master refresh, corporate actions, broker exchange entitlement, provider limits and per-tick latencies need market-hour integration testing.
2. **Cash-broker execution** — no certified idempotent OMS, broker/exchange readback, partial-fill treatment, real protective stops or post-restart reconciliation. Keep all live orders disabled until a controlled broker acceptance campaign.
3. **Research data provenance** — dated corporate financial filings, public release timestamps, restatements, sector master and benchmark reference series require trusted primary-source imports.
4. **Forward profitability** — the bundled diagnostic and regression fixtures do not demonstrate live win rate, cost-adjusted expectancy or robustness against selection bias; require unbiased out-of-sample and forward paper observation.
5. **Windows/native acceptance** — use a clean 64-bit Windows 11 install with Python 3.11–3.13; test first-start pip install, browser, token file permissions, reconnect and restart across several real market sessions.
6. **Dashboard acceptance** — 39 of 372 HTML controls exercised by actual Chromium bridge; remaining controls need systematic request/response/state-persistence verification.
7. **Statutory tax/fees** — annual tax is assumption-based, cash fees are estimates; do not present as reconciled broker contract notes or current tax advice.

## Upgrade strategy

**Preserved:** single Full Pro React-like HTML/JS dashboard (no layout redesign), 393 original tests, all research engines, paper cashbook FIFO accounting, sensitive API token guard, historical data without synthetic prices, and v7.2.5/v7.2.6 research API compatibility.  
**Updated:** only necessary timing/chart data boundaries, chronological aggregation, immutable-source release integrity and version/manifest contracts.  
**Not added:** real broker order mutations, synthetic market prices, speculative profit guarantees or unauthenticated auto fills.

## Windows install / start

1. Extract the new ZIP to a **clean** folder; do not mix v7.2.6 and v7.2.7 assets.
2. Run `start.bat`, which checks Python 3.11–3.13 and verifies immutable application source checksums, then launches the single Pro server.
3. The launcher opens `http://127.1.0.1:6080/pro` once its own v7.2.7 backend is ready. Close any older instance on port 6080.
4. The locally generated operator token is in `output/operator_token.txt`; do not share it or commit it. Editable `.env` and live local data, cache and output are intentionally not hashed into the release manifest.
5. Run `python tools/verify_release_manifest.py` manually to repeat source integrity verification.

**Classification:** validated local research/guarded PAPER system with hardened cash-chart exchange timestamp handling; NOT a certified autonomous live trading system. The statement “all bugs or missing features fixed” cannot be supported without live broker and complete UI, data and performance verification.
