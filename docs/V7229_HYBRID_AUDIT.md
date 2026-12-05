# AlphaPulse Quant v7.2.29 — Integrity-Preserving Hybrid Implementation & Reaudit

**Audit date:** 2026-11-13 (Asia/Kolkata)  
**Main codebase:** AlphaPulse Quant v7.2.27 (source integrity / MCX hardening)  
**Research donor:** uploaded v7.2.28 (divergent v7.2.23-descended codebase)  
**Release target:** Windows 11 / Python 3.11–3.13 / one Pro terminal at http://127.1.0.1:6080/pro.  
**Trading permission:** paper/cash-equity research only. Actual broker order placement is not certified or enabled.

## Integration acceptance by requested deliverable

| Requirement | Implementation and source | Integration status | Important limitation |
|---|---|---|---|
| (1) Institutional backtesting | `swingscreener/stats.py`; `service.py` consumes this analytics module; expanded Ulcer, Martin, Omega, Tail, daily CVaR, SQN, median R, streaks, by-holding-period and monthly NAV. Frontend metrics, year/month matrix and ledger filter in existing Backtest tab. | Implemented, endpoint and frontend wired, tested | Statistics depend on correctness of the historical price universe, cost estimates and trade ledger; no proof of positive out-of-sample alpha. |
| (1) Bundled historical viewer | `/api/backtest/cache-diagnostic`; table and CSV download on Backtest tab | Implemented; 182 historical diagnostic rows served in API test | Historical 5-token, long-only ORB example; **not** Stage 2/VCP or portfolio alpha certification; operator/provider provenance not re-authenticated. |
| (2) Cached S1/S2 backtesting | `/api/backtest/s1s2-universe`, frontend TF picker (5m, 15m, 30m, 1H, 1D), symbol drilldown, attribution, chronology-labelled 70/30 split | Implemented, tested; GET accesses **local caches only**, no broker/Yahoo download | Limited to locally available symbols/bars. The split is diagnostic only; no purging, embargo, independent OOS, corporate-action/survivorship re-validation. Sum of per-trade return percentages is **not** portfolio CAGR. |
| (3) Local FII/DII disclosure | `swingscreener/hybrid_flows.py`; GET/authorized POST `/api/flows/operator-disclosure`, single Pro Macro tab CSV file import; schema `Category,Date,NetValue,Unit`; ISO date, INR_CRORE, dedup/conflict, max age, numeric and size controls | Implemented, test fixtures validated, atomic replacement | **Operator files remain explicitly unauthenticated.** They never update the trusted FII/DII signal cache or claim live institutional flow. Official NSE provenance still requires separate verification. |
| (4) MCX value chain | `swingscreener/hybrid_mcx.py`, `/api/mcx/intelligence`; India INR commodity changes mapped to eight sector roles and four hypothetical scenarios | Implemented, tested | Sensitivity weights are *qualitative heuristic research*, not calibrated coefficients. Observed values require v7.2.27 `qualifies_for_dated_coverage`; MCX EOD ≠ live tick data. |
| (5) FRED fallback | `swingscreener/hybrid_fred.py`, `/api/macro/fred-reference`, operator-authorized POST `/api/macro/fred-reference/refresh`; DEXINUS (INR/USD), DGS10 (10-year yield), DTB3 (3-month discount), Brent/WTI/Henry Hub spot. Optional `ALPHAPULSE_FRED_FX_FALLBACK=1` inserts **DEXINUS indicative FX only** after existing sources fail | Implemented; controlled CSV fixtures pass (both current `observation_date` and legacy `DATE` headers) | FRED CSV downloads are not an authenticated trading-price subscription; spot energy references **cannot fill futures benchmarks** and T-bill discount yield is **not** Fed policy rate. External read success not verified here. |
| (6) MCX FX-converted comparison | `/api/mcx/intelligence` returns INR MCX contract/unit, qualified international price/FX as-of and conditional FX-converted reference | Implemented as **indicative research** with strict units/as-of validation; tests pass | Unless metal price/identity/currency and dates are simultaneously source-qualified, reference remains `NOT_CALCULABLE`. This is **not landed import parity**: no matched grade, delivery location, contract tenor, tax, freight, basis, storage, duty or brokerage. No arbitrage signals. |
| (7) Synchronized Macro→stock research | `/api/hybrid/stock-macro-projection`, browser `apHybridRenderMacro` hook in old Macro workflow, display only if `SYNCHRONIZED_DATED_OBSERVATIONS` and `market_data_verified`; no scanner grade overwrite | Implemented, gate and frontend wired, tested | Read-only stock sensitivity rows, not an automatic signal generator or exchange order. Requires real, dated qualified sources to populate observed rows. |
| (8) Unified regressions / Windows acceptance | 55 isolated pytest modules + targeted adversarial hybrid tests; source identity v7.2.29 across backend/launcher/help; release SHA-256 manifest; original 16-check local acceptance and new 16-route hybrid read-only probe | Implemented, verified in the Linux test environment | Windows 11 native installation, connected Angel/Upstox/NSE accounts, current quotes and live trading cannot be certified from offline tests. |

## Macro and MCX safety retained from v7.2.27

- Independent **international USD Macro** and **MCX INR** commodity pipelines. No cross-mapping that causes INR crude contracts to meet Brent USD futures requirements.
- MCX `FUTCOM` instrument-type / contract expiry / traded volume / same-contract-date contradictory close / abnormal return filters.
- MCX broker-mapping revocation safeguards and no stale mapped provider data qualification after mapping removal.
- In-process Macro cache isolated by effective configuration, defensive copies, stale-factor revalidation, duplicate-value conflict quarantine.
- Daily Macro factor **cross-factor as-of date synchronization** separate from event-driven RBI policy references.
- Missing or inconsistent market inputs **fail closed**: no observed Macro-to-stock directional ranking. Hypothetical scenarios explicitly separated.
- Version/startup/HTTP identity guards from the protected base, with local operator authorization on mutated endpoints.
- Actual cash/F&O broker orders, exchange-native stops and restart reconciliation **remain unimplemented/not certified**. No change made to elevate paper permissions.

## Adversarial tests and fixes made during hybrid development

1. `INR_CRORE` failed CSV import despite being specified: normalized underscores in the unit parser; verified acceptable vs `INR` and stale/future/nonfinite data rejected.
2. Duplicate conflicting FII/DII values for the same investor/date: quarantined conflicting group, no promotion into trusted cache.
3. FRED current CSV `observation_date` header was rejected by the initial parser (which expected `DATE`): both formats now accepted, with exact expected series-ID, dated minimum history, source freshness and intra-date conflicts enforced.
4. FRED wrong header/series, future records, stale/short history and nonpositive values: rejected by parser; no spot-to-futures substitution.
5. MCX scenario with no data: hypothetical value-chain sensitivities are separated from observed prices, and never marked actionable.
6. FX-converted comparison with misaligned observation dates or steel-rebar/HRC mismatch: blocked, labelled not calculable.
7. Unauthenticated API mutations, invalid MCX scenarios and unknown S1/S2 timeframes: protected/422, no unverified signals returned.
8. Authenticated flow imports now use unique, same-directory temporary files followed by atomic replacement, avoiding a shared `.tmp` race.
9. Local `GET` S1/S2 analysis deliberately does not invoke network-capable raw-bar fetch methods.

## Regression and integration verification

- **55 isolated regression test modules:** 704 passing cases initially, followed by one additional accepted-FRED-header case (705 total reconciled passing cases). A focused post-repair run of 26 hybrid/flows tests also passed.
- **New hybrid integration module:** 18 passing cases after the CSV header repair.
- **Original focused Macro/MCX/backtest tests:** 47 cases passed after integration.
- **API TestClient smoke:** app health reports v7.2.29, 182 trade records returned, cache-only S1/S2 and the newly added Macro/MCX/FRED/flows endpoints respond, protected writes reject unauthenticated requests.
- **JavaScript/DOM:** 15/15 JavaScript syntax checks passed, and an isolated headless-browser DOM interaction smoke passed for backtest widgets, 182 diagnostics, MCX roles, FX rows and blocked Macro projection. Full Chromium navigation to loopback was blocked by the container administrator; browser-to-server render on Windows was not certified.
- **Mutable source cache:** the writable `haiku_market_cache.sqlite3` is shipped as a starter cache but excluded from immutable release hashes, preventing legitimate cache refreshes from invalidating startup.
- **Clean-extracted ZIP acceptance:** 314/314 SHA-256 manifest files, CRC clean, 27 targeted packaged tests, 16/16 original HTTP cases and 16/16 hybrid read-only cases from a separately started extracted server.
- **Source checksum and clean ZIP / real loopback HTTP validation:** see `V7229_PACKAGED_ACCEPTANCE.json` included alongside this report in the finalized archive.
- `docs/V7229_REGRESSION_RESULTS.json` holds module names and individual pass counts. Tests ran from Linux container, not native Windows 11.

## Explicit readiness verdict

**Ready for local Windows installation and offline/read-only/paper acceptance testing** after first-run diagnostics. **Not certified for real-money live execution.** Data readiness requires observing and reconciling actual current broker quotes, international Macro 6/6 factors, metals 5/5, MCX 7/7 authenticated/qualified contract observations and independently authenticated current NSE institutional disclosures. The bundled cache is not sufficient evidence of source provenance. Any live feed may fail due to API credentials, exchange subscription, permissions, holiday windows or source rate limits.

### Installation and verification

1. Extract the ZIP to a **clean new** Windows folder and use **one** `start.bat` (do not merge with v7.2.27/v7.2.28 directories).
2. Run `First_Run_Diagnostics.bat`, `Run_Windows_HTTP_Acceptance.bat` and `Run_Hybrid_Read_Only_Acceptance.bat` after the server is ready.
3. In the Pro terminal, open Macro & Flows for MCX scenario, FRED reference and FII/DII operator disclosure. Open Backtest for institutional metrics, monthly matrix, bundled diagnostic and cached S1/S2.
4. Only with authorized broker configuration, optionally run `.venv\Scripts\python.exe tools\hybrid_read_only_acceptance.py --probe-providers` to probe source reachability (no trading orders).
5. Read source freshness, as-of, source class, conflict diagnostics and incomplete-coverage warnings. Do not use scenario sensitivities or indicative spot/FX conversions as execution triggers.
