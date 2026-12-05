# AlphaPulse Quant v7.2.17 — Independent Unified-Master / Macro-Flows Merger Reaudit

Date: 13 November 2026 (IST)  
Sources: supplied `AlphaPulse_Quant_v7_2_15_Unified_Master_Full_System.zip` and previously built `AlphaPulse_Quant_v7_2_16_Macro_Flows_Resilience_FULL_WINDOWS.zip`.  
Output: `AlphaPulse_Quant_v7_2_17_Unified_Master_Resilience_FULL_WINDOWS.zip`.

## Executive conclusion

**v7.2.16 was NOT a complete upgrade of the uploaded v7.2.15 Unified Master.**
It was derived from a narrower, different v7.2.15 Macro/Flows branch. As a result,
29 of the Unified Master's registered HTTP routes, the Equity Cash Pro source module,
its 38,003-bar historical SQLite cache and six Unified Master regression files
were absent from the v7.2.16 ZIP.

v7.2.17 is rebuilt from the **actual uploaded Unified Master**, and its newer
Macro/Flows resilience changes are selectively merged without removing the older
system's cash-equity/portfolio features. Route-level comparison verifies:

| Metric | Uploaded Unified Master v7.2.15 | Old v7.2.16 | Merged v7.2.17 |
|---|---:|---:|---:|
| HTTP routes (method + path) | 156 | 128 | **157** |
| Unified Master routes missing | — | 29 | **0** |
| v7.2.16 routes missing | — | — | **0** |
| `swingscreener/equity_cash_pro.py` | Yes | No | Yes |
| Bundled `haiku_market_cache.sqlite3` | 38,003 historical bars | Missing | **38,003 historical bars, byte-identical** |
| Unified Master-only test modules | 6 | 0 | 6 |
| Macro/Flows status/diagnostics | Earlier | Extended | Extended |

The historical `ANGELONE_HISTORICAL` SQLite cache covers 7 tokens and three
timeframes from **2026-05-08 to 2026-11-04**. It is not a current/real-time
market-wide feed; 3,226 reference symbols do not imply 3,226 live price series.

## Regression discoveries and corrections

1. **P0 — Missing code/routes from wrong baseline.** Restore complete Unified
   Master `api.py`, `webapp/index.html`, `static/hybrid-ui.js`,
   `swingscreener/equity_cash_pro.py`, all six unique tests and historical bars.
   Preserve Equity Cash Pro valuation, forensics, tax, bitemporal records,
   MWPL/SEBI checks, paper holdings, cost accounting and 14-panel research.
2. **P1 — Cash mutations unprotected by local-token guard.** Old Unified
   Master exempted `/api/equity_cash/*` and `/api/rms/settings` from operator
   authorization. All API writes now require a valid local token, along with
   selected sensitive cash-account reads. The preserved `hybrid-ui.js` routes
   those interactions through `ap64AuthorizedFetch` so 401 can initiate local
   authorization; untrusted origins remain forbidden.
3. **P1 — Stale and falsely successful FII/DII refresh.** Merged newer
   `market_retrieval_succeeded` versus `market_cache_qualified` statuses;
   rejects conflicting same-day NSE and Upstox category records; prefers
   authenticated Upstox observations when source/units/date qualify; falls back
   to a separately configured daily token after analytics-token 401/403.
   Retains the Unified Master's stricter participant classifications,
   delivery-evidence badges, and `load_deals(allow_historical=...)` contract.
4. **P1 — Sparse/duplicate macro bars.** Enforces unique daily sessions and
   bounded 5-/20-session date spans; accepts only dated, coherent market
   history; adds rate-limited `yfinance` fallback after the Yahoo V8 adapter
   fails; keeps the Unified Master's India-local IST calendar rules.
5. **P1 — Invalid observed Macro shocks could raise a 500.** Direct service
   calls intentionally reject `scenario=live` with manual overrides, but the
   Unified Master GET/POST validator did not: now returns HTTP **422** before
   invoking the service. Hypothetical analysis must explicitly use `custom`.
6. **P2 — Browser refresh appeared inactive.** Restored job-completion polling,
   errors for missing local authorization, and dedicated read-only source
   diagnostic links in both the Macro and Flows panels.
7. **P2 — Unescaped disclosure labels.** Flow table symbol, HTML attribute,
   flow flag and text labels are escaped before insertion into markup.
8. **P2 — Version drift.** The launcher, verified browser opener, health/safety
   API identity and immutable-file manifest use v7.2.17 consistently.

## Tests and evidence

- Full isolated Python suite: **585 passed / 585 collected** across
  **44 of 44 test files**, with no failed assertions and no timeouts.
- Includes the previous v7.2.16 Macro/Flows tests and all six Unified Master
  test modules that had been omitted from the smaller branch.
- Added **7 merger-specific tests** for endpoint/source preservation, source
  cache, authentication, diagnostics, observed/hypothetical separation and UI.
- Baseline tests updated only where the new contract explicitly requires an
  authorized local operator or `scenario='custom'`, and one outdated cache
  status assertion to reflect the source-provenance hardening. Calculations and
  success thresholds were not relaxed.
- Embedded source strings of older release notes remain available as history;
  only the `docs/V7217_RELEASE_SHA256.txt` manifest is authoritative for
  the v7.2.17 package.

## Remaining non-certified / incomplete functionality

- Authenticated live Upstox, Angel One, NSE, Yahoo, RBI responses were **not**
  accepted and certified from the user's own Windows credentials; mocked
  provider adapters are not proof of real feed readiness.
- The macro observed six-factor matrix can remain incomplete if Brent, gas,
  FX, US yields or RBI change histories are absent, stale or mismapped.
- FII and DII cash market observations require valid, dated exchange-segment
  source records. Bulk/block disclosures are not market-level FII/DII totals.
- 38,003 historical bars are limited to seven tokens. A backtest based on them
  is not evidence of a market-wide trading signal, an unbiased expectancy or
  a profitable win rate.
- The application remains **guarded research and paper execution only**. No
  real broker OMS, exchange-native stops, fill reconciliation or restart
  certification was completed. Do not bypass the permanent live-order lock.
- Native Windows 11 cold installation, paid broker entitlements, and full
  interactive Chromium dashboard acceptance remain outside this environment's
  verified scope.

## Windows install / investigation

1. Extract the ZIP into a **new, empty** folder; do not overwrite a running
   v7.2.15 or v7.2.16 installation.
2. Run `start.bat`; install Python 3.11–3.13 and dependencies on first launch.
3. Open `http://127.1.0.1:6080/pro` and verify `GET /api/health` reports
   `release_build=7.2.17-unified-master-resilience`.
4. Open `/api/data-source/diagnostics` and compare Macro `coverage`,
   `missing_factors`, provider attempts and Flows `market_cache_qualified`
   against `market_retrieval_succeeded`. HTTP 200 does not prove live feeds.
5. Use `Open_Operator_Token.bat` only for this local installation. Never share
   `.env`, access tokens, paper-position DB or `output/operator_token.txt`.
6. Verify integrity with `python tools/verify_release_manifest.py`. This
   validates immutable source/assets, not mutable market imports or credentials.

## Scope of assurance

Verified software properties: preservation of all source routes from both
branches, syntax/HTTP/refusal checks, isolated regression contracts and release
integrity. **Not verified:** external provider success, complete live-data
coverage, Windows hardware installation, market forecasting accuracy, or
real-money autonomous execution.

## Final extracted-release validation (executed)

- All-file isolated Python regression suite on merger worktree: **585 passed / 585 executed in 44/44 test files**, no failures/timeouts.
- Targeted integrated tests on an extracted release: **25/25 passed** (Unified Master routes/institutional logic + Macro/Flows resilience).
- Actual isolated loopback HTTP server: **16/16 passed**, including startup, `/pro` dashboard, health/safety, hypothetical and observed Macro, Flows, diagnostics, observed-shock HTTP 422, protected refresh and cash-account controls, authorized cash read/write paths, host origin 403 and disabled live order conversion 423.
- Extracted ZIP SHA-256 release manifest: **256/256 immutable files verified**.
- Embedded browser JavaScript syntax: `node --check` passed. Complete interactive browser clicks were not executed.
- The 38,003 bundled historical bars match the user's uploaded Unified Master SHA-256; no fabricated bars were added.

These are application/software tests, not authenticated external-provider certification or a profitable strategy backtest.
