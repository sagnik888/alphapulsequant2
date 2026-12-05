# AlphaPulse Quant v7.2.23 — Independent Macro, Metals & Institutional Flows Source-Recovery Audit

**Audit date:** 13 November 2026  
**Base:** v7.2.22 Unified Master + Source Recovery, supplied Windows ZIP.  
**New release:** v7.2.23 Unified Master + Live Data Recovery.  
**Scope:** All six core Macro factors (including official dated RBI policy reference), five optional metals, official NSE bulk/block disclosures, market-level NSE/Upstox FII/DII, and source diagnostics. The larger Unified Master trading-research application and guarded paper accounting are preserved.

## Executive findings

The prior clean-install observation (1/6 core qualified, 0/5 metals, unavailable current FII/DII and 52 symbols in bundled NSE disclosure reports) is **not proof that the economic model has failed**. The application could not obtain dated external provider history in this execution environment: attempted HTTPS connections to Yahoo Finance, NSE and Upstox failed with connection/name-resolution errors, and no broker tokens were provided. No code patch can create legitimate dated exchange quotes without a reachable provider or credentials. **These live values remain unverified after this upgrade.**

The review nevertheless reproduced and corrected four material software/data-readiness defects:

1. **Yahoo HTTP-200-but-empty result:** `YahooProvider._download_v8_single()` returned immediately when the first Yahoo host returned HTTP 200 with an empty `chart.result`, missing quote, blank closes or a truncated candle series. It therefore skipped the other official Yahoo hostname. The provider now retries the independent hostname within the existing bounded request/rate-limit schedule. Fully invalid responses remain missing rather than manufacturing quotes.
2. **Misleading latest institutional flow:** A later unverified legacy FII/DII cache value could obscure a slightly older exchange-source-tagged observation. The market-flow result now exposes `verified_fii_last`, `verified_dii_last` and their dates separately, preserving the older legacy fields only for backward-compatible research; current-signal readiness remains blocked on source-qualified paired observations.
3. **Sparse 5/20-session rolling totals:** Five dated, source-tagged rows separated by large gaps could be reported as a normal five-session institutional trend. Qualified rollups now require recent and reasonably continuous observation windows. Source-tagged but sparse observations remain individually visible, without promoting the aggregate to a certified signal.
4. **NSE disclosures vs live data:** The Flows diagnostics now expose deal observation date, age in calendar days and a conservative disclosure-provenance label; client-name categorization is explicitly heuristic and does not establish actual FII/DII beneficial ownership.

## Operational workflow added

`Refresh_Macro_Metals_Flows.bat` runs `tools/Refresh_Macro_Metals_Flows.py` from the local Windows installation. It attempts actual broker-first/Yahoo-fallback history for the Macro series and five metals; checks official RBI policy; attempts Upstox NSE-cash FII/DII with official NSE fallback; attempts official NSE bulk/block downloads; and saves `output/market_feed_refresh_report.json` (per-factor dates, source and status, without credentials). It is an **explicit read-only refresh**, not a research-only fake feed and not an execution permission. The pre-existing independent automatic background refresh remains available.

The original six-factor engine and the five optional metals are unchanged mathematically. No unit-incompatible Indian MCX contract is silently used for a USD commodity benchmark. Existing historical market SQLite data is preserved byte-for-byte from the supplied base.

## Regression and acceptance evidence

| Check | Result |
|---|---|
| Pre-existing + new Python regression tests, isolated into five nonoverlapping groups | **647 passed; zero failed in completed groups** |
| New v7.2.23 failure-path and one-click refresh tests | **8 passed** (included in 647) |
| Explicit provider/metal/flow targeted group | 61 passed |
| Unified Master / portfolio / backtest group | 117 passed |
| Core Macro/Flows/merger group | 99 passed |
| Historic quantitative/backtest/paper group | 135 passed |
| Early legacy and general integration group | 235 passed |
| Real local app acceptance (health, Full Pro, observed Macro, Flows, readiness, source diagnostics, provider-probe read, authorization boundary) | All inspected endpoints returned expected statuses, including HTTP 401 for unauthorized probe POST |
| Registered API path+method declarations lost versus v7.2.22 | **0 of 160** |
| Source ZIP and checksum verification | Completed on a freshly extracted distributable (see package verification) |

The five isolated groups were used because an all-in-one run stalled in older shared-state tests. Passing these tests confirms regression expectations and offline controlled-provider behavior; it **does not establish live Yahoo/NSE/Upstox access, full market coverage, native Windows 11 compatibility or trading profitability**.

## Required real-provider acceptance on Windows

1. Install the ZIP into a clean Windows folder. Start `start.bat` and check the single terminal at `http://127.1.0.1:6080/pro`.
2. If available, configure your genuine `UPSTOX_ANALYTICS_TOKEN` or `UPSTOX_ACCESS_TOKEN` in the local `.env`, without sharing it. Broker Macros are attempted only when an exact unit/benchmark mapping is configured; otherwise Yahoo is tried automatically.
3. Run `Refresh_Macro_Metals_Flows.bat` and inspect `output/market_feed_refresh_report.json`. Confirm **observation dates and units** for Brent, Henry Hub gas, USD/INR, US 10Y yield, US 13-week yield, the RBI policy record, gold, silver, copper, aluminium and HRC steel.
4. Confirm a current, source-qualified FII **and** DII amount with the correct trading-session dates. Missing or one-sided flow data must stay partial, not `READY`.
5. Confirm separately that NSE bulk/block disclosures have genuine transaction records and a recent disclosed date. A 52-symbol historical disclosure cache does **not** represent current institutional turnover.
6. Check `/api/data-source/diagnostics` and `/api/system/readiness` for unresolved provider access, currency/unit and freshness blockers. Actual orders remain disabled and require a separate certified OMS.

**Limitations:** The present execution environment cannot resolve the Yahoo, NSE or Upstox domains from application Python and has no broker authorizations. It is therefore impossible to demonstrate actual six-factor or five-metal source completeness and current FII/DII values here. No sample numbers, invented prices, backfilled transactions or forged verification dates were inserted. Windows-native installation and external market-data entitlements require a test on the user's machine.
