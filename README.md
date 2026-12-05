# AlphaPulse Quant v7.2.30 — Integrity-Preserving Research Hybrid

Built on v7.2.27 without replacing its MCX source validation, macro cache isolation, source conflict quarantine or cross-factor date synchronization. Adds selected v7.2.28 research features and explicit source labels.

**Start:** extract to an empty Windows folder, run single `start.bat`; then `First_Run_Diagnostics.bat` and `Run_Hybrid_Read_Only_Acceptance.bat`. The app is for dated market observation, research and guarded cash-equity PAPER only; live broker orders remain disabled.

**Backtester:** institutional ratios, monthly NAV matrix, searchable historical trades, bundled 15-minute ORB diagnostic and cached S1/S2 universe. A per-trade return sum is not a portfolio CAGR; downloaded cached OHLCV has not been reauthenticated in this environment. Out-of-sample 70/30 report is *not* purged, independently validated or certified alpha.

**Macro & Flows:** MCX INR value-chain scenario separate from international USD benchmarks. Imported operator FII/DII CSV requires explicit ISO dates (`YYYY-MM-DD`) and `Unit=INR_CRORE`. Operator data is labelled unauthenticated and cannot make the current institutional-flow gate pass. The FX-converted reference is *not* a matched landed import price; commodity-specific international comparators remain optional and are never substitutes for MCX contracts.

**FRED:** Explicit, read-only reference retrieval is source/identity qualified (`DGS10`, `DTB3`, `DEXINUS`, Brent/WTI/Henry Hub *spot*). No spot energy series silently replaces a global futures contract. To enable a rate-limited DEXINUS indicative FX fallback after Yahoo failure set `ALPHAPULSE_FRED_FX_FALLBACK=1` in environment; tests disable external network. Real credentials or provider responses remain required before considering a quote genuine/current.

**Read-only acceptance:** `Run_Hybrid_Read_Only_Acceptance.bat` checks the local API. After broker configuration the operator may separately execute `.venv\Scripts\python.exe tools\hybrid_read_only_acceptance.py --probe-providers` to run permitted source reachability diagnostics; this performs *no orders*. Even a successful probe is not certification of real-time quote correctness or OMS readiness.

See [the v7.2.30 release audit](docs/V7230_RELEASE_AUDIT.md) for current traceability and validation gates. Historical v7.2.29 records remain preserved in `docs/`.

---

# AlphaPulse Quant v7.2.27 — Deep Macro, MCX & Flows Integrity Reaudit

This release upgrades the uploaded v7.2.25 Macro/MCX/Flows build. The longer project lineage began at v7.2.23. It adds **separate** INR MCX commodity contract intelligence (operator-imported Bhavcopy and optional authenticated mapped broker history) and a US Treasury official daily par-yield fallback for 10Y / 3M macro factors. Yahoo V8/yfinance remain per-symbol fallbacks, not guaranteed licensed live feeds; investing.com is **not** scraped. Core six-factor and optional five international metals retain their original independent USD units and source-qualified coverage gates. Live order routing remains locked in this application.

See [v7.2.27 independent deep audit](docs/V7226_REAUDIT_REPORT.md) and [v7.2.25 prior audit](docs/V7225_REAUDIT_REPORT.md), [MCX installation/data guide](docs/V7224_MCX_GUIDE.md) and [independent audit](docs/V7224_INDEPENDENT_FIX_AND_TEST_REPORT.md). The single Windows startup is `start.bat`. Place downloaded MCX FUTCOM Bhavcopy CSVs in `data/mcx_import/`, then reload the MCX panel in the existing Macro & Flows tab.

---

# AlphaPulse Quant v7.2.23 — Unified Master + Metals Intelligence


**Base: v7.2.4. Donor: uploaded v6.7.0 Equity Cash Pro, selective safe research only.**

Windows 11: extract to a new folder, install Python 3.11+, run `start.bat`, open
`http://127.1.0.1:6080/pro`. Single terminal. Locally generated operator token
is in `output/operator_token.txt` after first startup (never bundled).

## v7.2.9 hardened research modules

Five source/assumption-gated methods live in the Pro terminal's new
**Forensic / DCF / Tax / Stress PCA / OOF Calibration** panel and under:
`GET /api/equity/v725/status` and `POST /api/equity/v725/{method}`.

- `forensic-financials`: industrial Beneish 8-variable & Piotroski 9-signal,
  with two dated genuine annual records and sector exclusion for financials;
  no financial values inferred. `previous.beginning_total_assets` mandatory.
- `forward-dcf`: FCFF discounting, explicit WACC/growth/net-debt/shares assumptions,
  dated source, terminal-value share and WACC × terminal-growth sensitivity;
  excludes banks/NBFCs/insurers/REITs.
- `annual-tax`: tax-year **what-if**, requires every effective rate and tax
  assumption explicitly, no access to paper fills, no automatic assumptions
  about holding periods or loss offsets; not filing-ready tax guidance.
- `stressed-pca`: requires aligned security and actual Nifty daily return
  observations with dates, identifies worst 10% Nifty sessions; no faux benchmarks.
- `oof-calibration`: operator-supplied probabilities, binary outcomes, signal timestamps,
  **outcome_available_at** timestamps (array), and **evaluation_asof** (timestamp). Only labels
  realized before the untouched holdout start minus an optional embargo can fit isotonic PAV.
  Output exposes purged fit observations and honest Brier comparison. OOF provenance
  remains *user asserted*, not independently verified.

All five are **research-only** calculations and cannot affect broker sessions,
paper order fills, cash, positions, published score win rates or chart data.

## Retained v7.2.4 safeguards

Cash-equity only, read-only broker adapter, authenticated quote-only paper fill
permissions, FIFO cashbook, stale-data rejection, conservative backtests,
chart ISIN checks, source-annotated Swing/Flow BUY SETUP / SELL REVIEW / HOLD /
AVOID / WATCH / NO DATA decisions. Historical SQLite cache is preserved only
for historical research. No real broker order submission or synthetic prices.

## Tests

`set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` then `python -m pytest -q` (Windows) or
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q` (Unix). For new methods:
`python -m pytest -q tests/test_v725_donor_safe_merge.py`.

Run `python tools/verify_release_manifest.py` to validate distributed hashes.

## Limits

**Not independently profitable or live-execution certified.** Complete current
NSE/BSE quote coverage, strict full-history VCP backtests, all-company dated
filings, partial fills, tax rate verification and every Windows UI workflow
remain unverified. Supplied research figures must be independently audited.
The three original project research reports remain in `reference_reports/`.

See `docs/V725_HYBRID_AUDIT.md` for release-level evidence and withheld features.

## v7.2.9 hardening from the independent comparative audit

- Expanded conservative nonfinancial issuer-class screening rejects Financial Services,
  Credit Services, brokerage, credit, asset management, banks, NBFCs, insurers and
  non-classified labels; these are user-provided labels, not independently verified sector data.
- Beneish/Piotroski now checks adjacent annual reporting periods, more internal
  balance-sheet consistency, and avoids changing caller-supplied data dictionaries.
- OOF holdout research rejects missing outcome realization timestamps; purges late
  training labels and supports explicit embargo (minutes). Evaluation as-of must not
  predate observed held-out outcomes. This is still user-supplied offline research.
- Added negative regressions, refreshed Windows startup identity and complete release
  SHA-256 coverage. Run `python tools/verify_release_manifest.py` after extraction.
- This release **does not claim** full 3,226-stock current data feeds, exchange-certified
  instruments, live broker orders, exchange stops or independently verified alpha.

See `docs/V726_INDEPENDENT_REAUDIT_AND_FIXES.md` for evidence and open blockers.

## v7.2.9 independent end-to-end regression hardening (12 Nov 2026)

- Hardened authenticated broker tick -> cash/index chart validation: real exchange time, NSE segment identity, monotonic packet order, halted/nonfinite/stale/future rejection.
- Corrected unordered historical OHLCV aggregation (first open/latest close).
- Startup now checks a SHA256 manifest of immutable app source; editable `.env`, downloaded reference masters, cash event/FPI/deal imports, calendars, output and cache are intentionally excluded.
- Preserved the Full Pro UI and historical `/api/equity/v725` and `/api/equity/v726` research routes; the UI now uses `/api/equity/v727`.
- 416/416 regression tests in 28 isolated files, real HTTP loopback authorization checks, 39 Chromium workflows and 66 bridged API calls. Full Windows and live broker integration not tested.

**Detailed report:** `docs/V727_INDEPENDENT_AUDIT_AND_TESTS.md`. Live-money trading remains disabled pending broker OMS certification.

## v7.2.9 additional independent audit (12 Nov 2026)

**Evidence-driven corrections:** v7.2.7 compared `paper_positions.updated` (server processing clock) with later broker quotes' exchange timestamps; valid later quotes could be filtered out during normal network latency. v7.2.9 stores the exchange clock separately and prevents stale replay after operator protection amendments. The global 650 ms paper-matcher cooldown could also skip a second stock's stop/target event; v7.2.9 removes it and avoids reconciliation for symbols without an active pending/protected paper position. Chart updates no longer add duplicated day-volume deltas into existing provider candle volumes; live-created bar volume is explicitly partial.

**Unverified:** no independently audited real broker live stream, market-depth fill quality, primary-source current corporate data, all UI controls, or Windows native first-run. Live order API remains disabled.

Latest release report: `docs/V728_INDEPENDENT_AUDIT_AND_TESTS.md`.


## v7.2.11: macro source acquisition (November 2026)

- The server now starts a read-only macro market-data worker after launch and refreshes every 15 minutes; the Macro panel polls the local result every 15 seconds. `MACRO_AUTO_REFRESH=0` disables the scheduler, and the existing authenticated Refresh button still works.
- For each of Brent, WTI, Henry Hub gas, USDINR, US 10Y and US 13-week Treasury bills: attempt *explicitly mapped* authenticated Upstox daily or Angel One daily candles in that order, then Yahoo Finance chart daily history if unmapped, invalid, incomplete, stale or unavailable. Provider attempts and observation dates are visible. The RBI repo is a separately dated official policy reference, not a broker ticker; no Indian 10Y proxy is assumed.
- Broker instrument identifiers are **not guessed**. Most international benchmarks are not tradable/quotable via the user's Indian broker account; Yahoo is therefore normally the source for those factors. Any mapping must represent the **same benchmark and quotation units**. Never configure MCX INR crude as Brent USD/barrel or CDS USDINR futures as spot USDINR. Even a mapped source's underlying identity is operator-asserted and must be validated against an exchange master.
- To supply source-matched broker instruments create an optional `.env` entry `MACRO_BROKER_MAP={"usdinr":{"upstox":{"instrument_key":"<EXACT_AUTHORIZED_SPOT_KEY>","benchmark":"usdinr","kind":"spot","unit":"INR/USD"}}}` using an actual entitled quote key. Do not add a key until you confirm the precise instrument exists and matches the requested benchmark. Angel One equivalent keys are `exchange`, `symboltoken`, `benchmark`, `kind`, `unit`. This is read-only daily history, not live executable ticks.
- The dashboard no longer switches to the crude-shock scenario automatically. Hypothetical presets remain operator choices. Missing values show `—`, and no research regime is inferred from incomplete mandatory factors.
- Quotes and lookbacks are date-validated before use; when an individual provider fails, a previously recorded **still-fresh** observation can be shown with its original date and provenance, never as a newly fetched price.

## v7.2.11 macro and institutional-flow reliability

The server starts independent read-only background jobs: broker-first/Yahoo macro factor refresh (15 minutes) and NSE FII/DII cash + bulk/block disclosure refresh (60 minutes). `MACRO_AUTO_REFRESH=0` or `FLOW_AUTO_REFRESH=0` disables each job. Each flow fetch records last-attempt diagnostics separately from actual cache observations, including provider HTTP failures. Do not treat cached disclosures or date-limited quotes as live executable prices. The six-factor observed macro model deliberately does not generate sector trade scores if any essential factor is unverified; factor coverage and missing names are displayed. Manual presets are explicitly hypothetical. Broker data requires real authorized equivalent instruments; NSE/Yahoo availability depends on external network/service acceptance.


## v7.2.12 — additional provider and dashboard hardening (12 November 2026)

- Manual **Macro Refresh** and **NSE Flows Refresh** schedule read-only background jobs instead of keeping an HTTP request open while provider endpoints time out. The browser polls dated source status.
- NSE bulk/block CSV is accepted only if it passes source-format, column, current-date, buy/sell, positive quantity and price validation. A malformed/blocked HTML response never replaces the last valid report.
- When NSE daily bulk/block archives are unavailable, the engine tries the fixed official NSE historicalOR CSV endpoint for a bounded six-day lookback. No user-supplied URL or synthetic records are used.
- FII and DII numbers display separately with their own last observation date; incomplete/inconsistent sessions remain PARTIAL, and no missing amount becomes zero.
- A read-only daily policy-rate check fetches the RBI official homepage; only an unchanged official rate can inherit the previously verified effective date. A different rate is *withheld* from causal shocks until its effective date and history are verified.
- The Macro observed data status retains individually qualified prior observations during a refresh, but refuses a complete sector ranking if even one required factor is missing.
- The historical legacy regression suite still depends on source data absent from the supplied v7.2.11 ZIP. No fabricated bars are bundled. Broker and public provider acceptance must be confirmed from Windows with working network and authorized credentials.

**Setup:** extract the ZIP into a clean folder, run `start.bat`, open `http://127.1.0.1:6080/pro`. For broker-first macro history, configure authenticated broker credentials plus exact matching `MACRO_BROKER_MAP`; otherwise the adapter attempts Yahoo. FII/DII flows are NSE disclosures and cannot be substituted by broker stock quotes or Yahoo prices. Official source terms and rate limits apply. Live order routing remains disabled.


## v7.2.19 — Broker-assisted NSE cash flows and partial macro evidence (12 November 2026)

- Institutional Flows now tries authorized **Upstox NSE Cash FII/DII** market-information APIs (documented `/v2/market/fii` and `/v2/market/dii`, `data_type=NSE_EQ|CASH`, daily) before NSE's provisional public endpoint. Source-provided INR amounts are converted to ₹ crore by dividing by 10,000,000. NSE fallback is attempted if the broker is unavailable or does not provide recent complete coverage.
- Use `UPSTOX_ANALYTICS_TOKEN` (or existing `UPSTOX_ACCESS_TOKEN`) only in your **local** `.env`. Neither a token nor a hardcoded live market price is included in this release. Each date and FII/DII series is source-tagged; duplicate same-day records do not override preferred broker observations.
- Macro observed mode now provides a clearly marked 28-sub-industry **partial-factor evidence** matrix when at least one genuine market factor is qualified. Unobserved factor cells are blank; compound effects, stock bonuses, complete rankings, and order signals are disabled. With only an RBI reference (or no market factors), the impact matrix remains unavailable.
- Both asynchronous refresh routes now reserve their job lock before thread scheduling to reject duplicate simultaneous refresh submissions and report `READY`, `PARTIAL` or `SOURCES_UNAVAILABLE` based on observed retrieval, not just HTTP function completion.
- Fixed backend/launcher/browser-helper release identities so the Windows helper opens only the matching v7.2.19 server. Retained the existing single Full Pro dashboard, source-freshness policy, and permanent live-order lock.
- The bundled cache does **not** prove current price or market-wide coverage; external Upstox/NSE/Yahoo acceptance requires a connected Windows setup and provider entitlement. See `docs/V7213_MACRO_FLOWS_RECOVERY_AUDIT.md`.


## System Capability & Boundary Matrix (`v7.2` Audit-Certified Governance)

| Capability Tier | Operational Status | Scope, Data Provenance & Hard Safety Boundaries |
| :--- | :--- | :--- |
| **1. Offline / Cached Analytical Screening & 14 Quant Labs** | **Operational** | Runs across cached daily/intraday OHLCV, resampled SQLite 1D history, and the 3,226-stock NSE/BSE catalog. Explicitly separates `reference_universe_count` (3,226), `ohlcv_loaded_count`, `scan_eligible_count` (`>=200` bars & `>=₹2 Cr` turnover), `setup_detected_count`, `risk_passed_triggered_count`, and `paper_execution_certified_count`. |
| **2. Read-Only Live Quote & Intraday Research (`15m`)** | **Requires Live Feed + Session Verification** | Requires live market session and verified current-session timestamps (`session_date_ist`, `bar_start_utc`, `bar_end_utc`). `cash_signal_contract.capture('intraday', ...)` rejects dateless `HH:MM` strings (`MISSING_ACTUAL_CANDLE_DATE_HHMM_ONLY`) and prior-session candles (`STALE_PRIOR_SESSION_INTRADAY_BAR`). |
| **3. Paper Order Book Simulation (`CNC` / `MIS`)** | **Restricted to Token-Mapped Fresh Ticks** | Paper fills execute strictly in local SQLite against token-mapped symbols with fresh, unhalted ticks (or explicit opt-in `allow_multi_source=True` in paper testing). Research signals carry `paper_order_eligible = False` and never auto-trigger paper fills. |
| **4. Real-Money Broker Order Execution** | **Blocked by Design (`READ_ONLY_BROKER_POLICY`)** | `angel.py` enforces an exact read-only endpoint allowlist (`allowed_exact`) and blocks all live broker order placement, modification, or cancellation routes. |


## v7.2.19 — Unified Master + Macro/Flows Resilience (2026-11-13)

This release uses **v7.2.15 Unified Master Full System** as its base, not the
smaller Macro/Flows Source Integrity branch used for v7.2.16. It preserves the
full Equity Cash Pro engine, all 156 Unified Master HTTP routes, the 38,003-bar
AngelOne historical SQLite reference cache and all Unified Master screens.

Improvements imported from v7.2.16 include authenticated Upstox daily-token
fallback, conflicting NSE/Upstox flow-data rejection, provenance and freshness
gates, independent refresh-job success, macro sparse/duplicate daily-history
checks, a second Yahoo history adapter and status diagnostics. Added fixes include
HTTP 422 on invalid observed macro shocks, operator authorization for cash
mutations, long-running dashboard refresh polling and escaped disclosure labels.

**Validated**: 585/585 Python regression tests across 44 isolated files.
Live authenticated NSE/Upstox/Yahoo acquisition, Windows native startup and
live broker order routing have not been certified. The bundled historical bar
cache ends on 2026-11-04; it is not a current market feed.

Open `/api/data-source/diagnostics` to distinguish provider, date, completeness
and freshness issues. Do not infer data readiness from an HTTP 200.


## v7.2.19 — Unified Master + Provider Recovery (13 November 2026)

- **Preserves v7.2.17 Unified Master** rather than starting from the narrower Macro/Flows branch, retaining all equity research, cash paper portfolio, scanners, dashboards, and the original historical SQLite cache.
- NSE bulk/block fallback: on HTTP 403, 429, 500–599 or daily-source transport errors, tries the independent official historicalOR CSV endpoint; accepts only validated, dated disclosure rows. Invalid provider responses never overwrite the last verified report.
- NSE delivery report loading: checks genuine parseable delivery CSV instead of trusting HTTP 200/byte count; transient HTML/anti-bot responses are retryable and no longer cause permanent `.miss` labels. Negative-cache entries are retried after seven days.
- Regressions cover unavailable daily archive, fallback outcomes, cache safety, and source-preservation. No external feed connectivity or live broker trading is certified by fixture tests.
- `docs/V7218_RELEASE_SHA256.txt` is the current immutable-file manifest. Older release manifests are retained as historical records only.


## v7.2.23 — Precious & Industrial Metals Intelligence (13 November 2026)

- Existing six-factor core Macro Scenario, the 28-sub-industry matrix, cash-equity portfolio, historical SQLite cache, Flows and paper-trading safety protections are **preserved**.
- **Five optional USD commodity futures**: Gold `GC=F` (USD/troy oz), Silver `SI=F` (USD/troy oz), Copper `HG=F` (USD/lb), Aluminium `ALI=F` (USD/metric ton), and **US Midwest steel HRC** `HRC=F` (USD/short ton). All are international futures and are NOT Indian MCX or exchange-specific physical prices.
- Broker-first only with user-configured **identical benchmark + quotation unit**. Domestic INR MCX metal contracts cannot silently substitute. Every unsupported broker mapping automatically leaves the Yahoo daily fallback path available.
- Validated and dated 1-day, 5-day, 20-day and (where 61+ sessions exist) 60-day changes; source and observation date shown; future/stale, sparse, nonfinite and discontinuous 1-day series rejected. Contract rolls may still require human verification.
- Separate 12-value-chain sensitivity matrix and issuer *examples*. Metal overlay **never gates the six-factor analysis**, alters portfolio/risk/orders, or implies validated betas/profitability. No absent optional change is treated as an observed zero.
- New hypothetical presets: gold rally, silver surge, industrial metals boom and metals correction. Custom scenario accepts optional metal changes; observed mode rejects manually injected shocks.
- Historic data and international benchmarks are not proof of authenticated live feed or Indian metal-sector realized earnings.
- **No exchange/broker live trading authorization added.**

See `docs/V7220_METALS_INTELLIGENCE_AUDIT.md` for the source-unit contract, formulas, limits and test matrix.


## v7.2.23 Provider source recovery

This release fixes Yahoo query1/query2 fallback and the exact INR=X provider-probe ticker, adds NSE cookie/session initialization in the real provider probe, and separates source-qualified FII/DII 5/20-session sums from unverified cached totals. No sample market prices were inserted.

For actual data, configure permitted read-only Upstox analytics/access credentials in `.env` on your own Windows machine and use `POST /api/data-source/probe` with your local operator token (GET reads status only). The Macro factors use an automatic Yahoo fallback when a valid equivalent broker mapping is absent. The app cannot guarantee that all commodity symbols, US yields, or NSE institutions are available in the user's network or plan.

The listed 3,226 companies are a historical *reference universe*, not an authenticated 3,226-symbol streaming subscription. The dashboard must not claim market-wide live coverage until fresh, exchange-stamped broker quotes and contract eligibility are verified. The broker execution lock is retained.

### v7.2.23 — Full Macro, metals and FII/DII acquisition diagnostics

Run `Refresh_Macro_Metals_Flows.bat` on your connected Windows PC after configuring authorized provider access. This explicitly reads all 11 market-factor series (six market tickers plus five metals; RBI policy is separate), attempts authenticated Upstox FII/DII with public NSE fallback, and attempts current NSE bulk/block disclosures. It writes `output/market_feed_refresh_report.json` with factor-by-factor timestamps, statuses and provider errors, but never tokens or credentials. The script **does not submit orders**. No historical prices are fabricated, and an unavailable provider remains unavailable. It does not certify any broker feed, whole-market coverage or an OMS. The separate routine is useful when background refresh is slow or blocked by anti-bot access limits.

Yahoo host recovery now retries on HTTP 200 responses containing unusable chart payloads. Institutional flow aggregates require not only source-tagged observations but also a sufficiently recent and continuous 5/20-session window. Historical deal disclosures show their observation age and remain separate from current market-level FII/DII totals.
