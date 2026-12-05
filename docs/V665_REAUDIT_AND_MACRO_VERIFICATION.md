# AlphaPulse Quant v6.6.5 — Re-audit, Macro Price Integrity and Upgrade Verification

**Assessment date:** 10 November 2026 · **Release scope:** Complete Windows/HTML/JavaScript single-page web frontend and Python/FastAPI research/paper backend, bundled source, tests, scripts and local historical cache.  
**Working base:** `AlphaPulse_Quant_v6_6_4_Full_Correctness_Upgrade.zip` supplied in the previous turn. **The separately named** `AlphaPulse_Quant_v6_6_4_Upgraded_Full_System.zip` **was not accessible**, despite searching the available conversation and Library files. Thus no claim is made about differences against that particular unseen ZIP.  
**Audit basis:** (A) `AlphaPulse_Quant_v6_6_3_Deep_Code_Audit_and_Upgrade_Blueprint(1).md`, (B) `read understand test investigate n audit and anal....docx`; previous v6.6.4 implementation report; direct v6.6.4 and patched v6.6.5 source inspection; automated and browser-mocked smoke tests. Note that reports are *claims*, not tests.  
**Release grade:** Corrected research + guarded paper release. **No live broker certification**, no profitability or out-of-sample win-rate claim, no genuine current tick feed.

## A. Executive conclusion

The largest user-visible defect in v6.6.4 was **macro market-data fabrication**. The backend initialized macro observations to seemingly current but hardcoded prices (Brent $74.80, gas $2.78, USD-INR ₹84.35, US 10Y 4.28%, U.S. short rate 4.55%, RBI repo 6.25%, India G-Sec 6.78%). The browser maintained its **own hardcoded values** and performed a separate macro score computation. If one Yahoo ticker arrived, the backend treated the collection as live even though other prices remained defaults. In addition, `^IRX`—a 13-week Treasury-bill yield—was incorrectly described as the **Federal Reserve policy rate**. These are material analytical errors, not harmless display issues.

v6.6.5 removes fake runtime spot quotes, introduces individual market-data quality/provenance, separates a dated RBI policy reference from the Yahoo daily data, and makes the Macro tab a read-only view of the Python macro calculation. Failed or stale feeds produce `UNAVAILABLE` instead of plausible numbers. A 28-sub-industry model is still available for *clearly hypothetical scenarios*, not claimed market calls.

## B. One-by-one findings and implementation status

**Legend:** `FIXED & TESTED` means offline test and/or direct reproduction; `RETAINED` means a v6.6.4 correction still present; `PARTIAL` means not end-to-end certified; `OPEN` means intentionally unimplemented.

| ID | Defect or requirement from either report | Result in v6.6.5 | Evidence / qualification |
|---|---|---|---|
| 01 | Unauthenticated scan/job routes | **RETAINED** | Operator guard in API middleware; 401 on missing token; prior Node regression included in tests |
| 02 | Missing scanner authorization dialog / UI bypass | **RETAINED** | `ap64AuthorizedFetch` and operator dialog retained; Node UI test passes |
| 03 | Unprotected broker credential routes | **RETAINED** | Protected by backend middleware; runtime UI credentials not written to `.env` by default |
| 04 | Stale broker token 401 on paper order endpoints | **RETAINED** | v6.6.4 unified authorization and prior tests retained; live broker auth not available |
| 05 | Unauthenticated webhook flooding | **RETAINED with caveat** | Local operator authorization required; no provider-specific cryptographic webhook signature implemented |
| 06 | Historic daily candles accepted despite configured freshness limit | **RETAINED** | v6.6.4 strict `Chain._fresh` and regression coverage |
| 07 | Yahoo partial failure permanently marks symbols unindexed | **RETAINED** | v6.6.4 retry/error classification |
| 08 | Missing OHLC fields substituted from close | **FIXED & TESTED** | v6.6.4 provider normalization plus v6.6.5 unscreened service cache/reshape path; no synthetic candle bodies |
| 09 | UI invented entry/stop/target and indicators | **RETAINED** | v6.6.4 null/availability behavior |
| 10 | Position sizing forced minimum one share | **RETAINED** | v6.6.4 minimum-zero quantity gate |
| 11 | S2 gap losses assumed fill at stop instead of adverse open | **RETAINED** | v6.6.4 adverse-gap exit correction; not independently demonstrated on authenticated broker prices |
| 12 | S2 same-bar entry at signal close | **RETAINED** | v6.6.4 next-bar open policy; full S1/S2 multi-exit candle-order parity remains open |
| 13 | S1/S2 Harami pattern labels incorrect | **RETAINED** | Corrected labels and regression in v6.6.4 |
| 14 | Swing backtest heat checked before slippage | **RETAINED** | Post-slippage entry used in position heat check |
| 15 | Unknown same-bar trigger/stop order in daily OHLC simulation | **FIXED & TESTED** | Such entries are skipped with `UNKNOWN_INTRABAR_TRIGGER_STOP_ORDER` evidence; independent intraday replay needed for less conservative estimates |
| 16 | Pine nested argument splitting and scalar look-ahead | **PARTIAL** | Targeted patch from v6.6.4; **not a complete Pine v6 AST parser** nor TradingView parity certification |
| 17 | Release SHA256 mismatch in 19 v6.6.3 files | **FIXED on this release** | v6.6.5 manifest generated from frozen final files; extracted ZIP manifest verification required at package time |
| 18 | Backtest `_prepare` cache ignores important settings | **FIXED & TESTED** | Key includes normalized full configuration hash, stock master and watched auxiliary data metadata; bounded TTL |
| 19 | Backtest vs scanner feature time availability | **OPEN** | Point-in-time event store and strict scan/replay factor parity are not fully implemented |
| 20 | Current-universe survivorship/delisting bias | **OPEN** | Historical point-in-time NSE/BSE constituent archive, delisted names and fundamentals absent |
| 21 | Macro fake prices in backend and HTML | **FIXED & TESTED** | No static quote in `_MACRO_CACHE` or frontend; partial observations do not become whole-feed live data |
| 22 | Incorrect RBI repo `6.25%` | **FIXED with expiry** | Official date-stamped 5.50% reference observed 10 Nov 2026; no automatic RBI policy release ingestion; expires after 14d |
| 23 | Mislabelled Fed policy from Yahoo `^IRX` | **FIXED & TESTED** | `us13w_tbill_pct` remains distinct; `us_fed_rate_pct` explicitly `null` |
| 24 | Faked Indian sovereign yield and spread | **FIXED** | `india_10y_gsec_pct`/`india_us_spread_bps` `null` without contemporaneous authorized source |
| 25 | All macro factors called live if any quote updated | **FIXED & TESTED** | Source, timestamp, unit, status per six Yahoo tickers + official RBI reference, entire model suppressed on incomplete critical axes |
| 26 | Cross-feed macro quote units and staleness | **FIXED & TESTED** | 7 calendar-day cap on delayed daily observations; yield 10× conventions normalized; futures and indicative FX clearly labelled |
| 27 | Duplicate JavaScript vs Python macro scoring | **FIXED & BROWSER-MOCK TESTED** | Frontend renders API `sub_industries`/`channels`; presets/custom scenarios computed by backend only |
| 28 | Scenario scores mistaken for real calls | **FIXED** | `HYPOTHETICAL_NOT_LIVE` and explanatory UI; numerical price-return forecasts removed |
| 29 | Privileged macro refresh available by normal GET | **FIXED & TESTED** | `refresh_live=true` protected by operator authorization (401 unauthenticated) |
| 30 | Expired RBI reference silently reused | **FIXED & TESTED** | 14-day expiry; after expiry official reference becomes unavailable until reverified |
| 31 | Walk-forward single train/test split and statistical multiple-testing bias | **OPEN** | No purged anchored rolling validation, DSR/PBO or true out-of-time market-cycle holdouts yet |
| 32 | ML probability / Kelly based on uncalibrated heuristic | **OPEN intentionally** | Never manufacture a win probability or real-money Kelly stake without trustworthy OOS labels and transaction-cost evaluation |
| 33 | Pure Python indicator loops; performance claims | **OPEN** | No verified 15–40× vectorization speedup or 150ms scan of 3,226 symbols; benchmark first |
| 34 | Continuous protective order watcher | **OPEN** | Paper reconciliation remains controlled; live certified OMS/reconciliation/emergency protection absent |
| 35 | Authentic broker WebSocket, option Greeks, per-symbol complete feed | **OPEN** | Requires active entitlements and integration tests with actual broker; Yahoo daily quotes are delayed/research-only |
| 36 | Windows 11 fresh-launch and full real browser navigation | **PARTIAL** | Linux local HTTP smoke and Chromium JS/component smoke passed; Windows host startup, broker auth and browser-to-real-server E2E not certified |

## C. Macro engine: exact corrections and semantics

The engine retains **28 causal sub-industry sensitivity profiles** and six factor axes (energy, gas, USD-INR, US 10Y, US short-term bill-yield proxy, RBI rate). Their coefficients and textual economic narratives are research heuristics, **not measured stock return forecasts or statistically calibrated causal elasticities**. Scenarios therefore show illustrative effects only.

1. **Sources:** backend `swingscreener/macro.py` fetches `BZ=F`, `CL=F`, `NG=F`, `INR=X`, `^TNX`, `^IRX` using the Yahoo V8 daily adapter on explicit refresh. It tracks statuses individually and does not infer India market spot or FX fixing prices from these symbols. Brent/WTI/Henry Hub are futures; `INR=X` is a non-official indicative FX series; `^TNX` and `^IRX` are yield proxies.
2. **No fabricated data:** backend macro cache starts empty; HTML macro fields render `—` when absent. No fallback hardcoded quote is used to make the terminal look active.
3. **Freshness:** each daily series requires 22 valid rows and latest completed observation no older than seven calendar days; delayed daily pricing is explicitly **not** broker tick data. Bad dates, invalid units and provider failures mark a factor unusable.
4. **Official RBI:** `data/macro_policy_reference.json` holds 5.50% reference checked 2026-11-10 (effective 2026-10-07), with URL. This is a dated snapshot and expires after 14 days unless independently updated. It is not an official live API.
5. **US short rate:** `^IRX` maps to `us13w_tbill_pct`, **never** to `us_fed_rate_pct`. The residual factor key `fed_chg_bps` exists for compatibility with older sensitivity profiles, but is explicitly a Treasury-bill **proxy**, not Federal Reserve policy.
6. **Unverified Indian bond:** no credible India 10-year G-Sec ticker/source available in this release, so this rate and derived India–US spread are withheld rather than guessed.
7. **All factors or no model:** if any mandatory macro input fails, the composite live sector ranking is withheld (`status=unavailable`); per-factor verified quotes and the RBI reference remain available individually, with `factor_quality`.
8. **One calculation:** `GET /api/macro/analyze` provides the authoritative sub-industry score output consumed by the HTML; frontend never computes its own sector shock sensitivities. Manual presets and all six custom shocks use this same API and are tagged hypothetical.
9. **Risk limitations:** sensitivities are sector-wide heuristics; no active portfolio or order is placed based on the macro response; no claim of instant quote validity, genuine order-flow or empirically demonstrated causal performance.

### What actual quotes were verified externally

RBI published the policy rate of **5.50%** in its October 2026 communication. The 2026-11-09 RBI-published FX reference was about **₹93.8579/USD**, and Yahoo quoted **^TNX ~4.864%** for the November 9 close. These snapshots were research validation *of the old numbers being wrong*, **not** automatically embedded as runtime market prices.

Sources: https://www.rbi.org.in/ ; https://rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=63742 ; https://finance.yahoo.com/quote/%5ETNX/ ; https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html

## D. Test ledger and evidence boundaries

| Check | Verification | Meaning |
|---|---|---|
| Python suite, original + new adversarial | **160/160 tests PASS** on working copy | 149 retained + 11 newly added macro/data/backtest tests |
| Missing, stale and partial Yahoo macro | **PASS, deterministic fixture** | Incomplete Yahoo returns do not cause a live composite ranking |
| Yield 10× convention, ^IRX not actual Fed policy | **PASS, deterministic fixture** | Quote units and field labels held separately |
| Dated repo reference expiry | **PASS** | Reference becomes invalid after 14 days |
| Unauthenticated macro refresh | **PASS HTTP 401** | Expensive refresh protected even on GET |
| Backtest same-candle ambiguous entry | **PASS** | Outcome recorded as skipped, not a fabricated trade |
| Frontend Node auth dialog simulation | **PASS** | Existing operator script blocked unauthorized scan action |
| Inline bundled JS syntax / Python compileall | **PASS** | Syntax only, no trading outcome evidence |
| Chromium browser component smoke | **PASS** | Injected actual HTML, CSS and bundled scripts; mocked macro API: 28 rows in scenario, unavailable status on live no-feed, no JS errors |
| Local real HTTP server | **PASS** | /pro, /api/health, /api/safety, /api/macro/analyze responded successfully |
| Full human Windows acceptance | **NOT TESTED** | No Windows 11 desktop or broker account in this environment |
| Authenticated Yahoo internet feed during market hours | **NOT VERIFIED** | External price retrieval depends on provider access and rate limits |
| Live AngelOne/Upstox/Zerodha order book, Greeks, fills | **NOT VERIFIED / NOT CERTIFIED** | No connected account or licensed real-time feed; real broker orders disabled |
| Historical predictive advantage | **NOT VERIFIED** | No statistically independent, survivorship-free, net-of-cost research dataset |

## E. Getting the fixed system running

1. Extract the full **v6.6.5** ZIP into a new Windows folder. Do not overwrite a running install or copy unknown state files from the old folder.
2. Double-click `start.bat`. Dependencies install locally into `.venv` if needed; check that port **6080** is unused. Open `http://127.0.0.1:6080/pro`.
3. Open `Open_Operator_Token.bat` for the local operator token. It is created on the local device and is **not** supplied in the ZIP. Enter it when a privileged action requests it.
4. In the **Macro** tab, click the explicit **Refresh source-qualified quotes** action to request delayed daily Yahoo observations. Read the per-factor status and as-of values. Missing quotes will display as unavailable rather than 2024–25 historical examples.
5. Select a **hypothetical macro preset** to test all 28 sub-industries even without live quotes; do not treat scenario scores as real trading instructions.
6. Run `test.bat` (or Python `-m pytest -q tests`) and `python tools/verify_release_manifest.py` on the extracted archive.
7. Broker authentication and live OMS are separate tasks; this release runs guarded paper/research operations only. For migrating an existing paper ledger, first take a consistent SQLite backup with the old app shut down and follow `README.md` migration instructions.

## F. Next prioritized work, not falsely marked fixed

- **P0 data**: authenticated licensed market data + current-session broker WebSockets, reconciliation, per-factor source cadence, official RBI and Indian G-Sec adapters; historical quality/entitlement and data timestamp audit.
- **P0 risk**: independent protective and position watcher with durable stop and exchange-fill reconciliation before any real orders; one authoritative broker-risk gate and compliance approvals.
- **P1 quant**: complete signal/backtest single truth and point-in-time constituents, corporate events, realistic fills and cost/slippage, walking OOS validation across multiple market regimes.
- **P1 API/UX**: full browser-to-live-server E2E test with token dialogues, data-feed errors and Windows start/stop; persistent source-quality monitoring and diagnostics.
- **P2 intelligence**: measured regime-conditioned benchmarks, score calibration and *optional* calibrated ML only if unseen forward-period net expectancy improves. Absolutely no claimed 85–95% win rate without evidence.

**Final assessment:** This release fixes the observable macro mispricing/display problem by enforcing *truth or unavailable*. It does **not** make a free delayed Yahoo source into a guaranteed real-time broker-grade signal engine. Code correctness and source honesty are prerequisites to useful trading intelligence, not proof of investment performance.
