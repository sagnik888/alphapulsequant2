# AlphaPulse Quant v7.2.18 — Independent Unified-Master Retest & Provider Recovery

Date: 13 November 2026 (IST)

## Source inputs and scope
- User-uploaded **AlphaPulse Quant v7.2.15 Unified Master Full System ZIP**.
- Prior **v7.2.16 Macro/Flows Resilience ZIP**.
- Rebuilt **v7.2.17 Unified Master + Resilience ZIP** (base for this re-audit).
- The user-provided ChatGPT share link opened a sign-in/empty shared-content page in the external viewer. The independent comparison therefore uses the actual available source archives, the earlier task text supplied in this conversation and the v7.2.17 merger report; inaccessible contents of that link were not invented.

## Cross-version preservation result
- All explicit API route/method registrations from v7.2.15 Unified Master, v7.2.16 Macro/Flows and v7.2.17 merger remain present in v7.2.18.
- v7.2.18 retains `swingscreener/equity_cash_pro.py`, Equity Cash Pro routes, portfolio/paper ledgers, valuation and research endpoints, original static Full Pro JavaScript and the 8,417,280-byte historical SQLite cache (SHA-256 prefix `fad4b66c1ede4801e497385c`, unchanged from the user-supplied v7.2.15 Unified Master).
- Restored historical observations are **NOT** a full-market or live broker feed (38,003 bars limited to seven tokens).

## Newly reproduced failures
1. **High — NSE daily bulk/block HTTP error skipped historical fallback**: `swingscreener/flows.py:download_deals` issued a `continue` on HTTP 403/429/503, never requesting the independent NSE historicalOR CSV endpoint. Before correction, three different error-code cases failed; corrected to try the independently validated historical source for all daily HTTP and transport failures.
2. **High — Transport exception prevented historical backup**: daily archive timeout/connection error exited the per-kind block. Rewritten fallback control flow attempts historicalOR even when the primary request raises an exception, without using guessed prices or user-supplied URLs.
3. **High — Invalid NSE delivery response permanently marked missing**: `load_delivery` used 200 + fixed byte count as acceptance, then marked previous dates `.miss` after unexpected 200 HTML. Fixed with parseable CSV schema/rows checks, retryable transient errors and a seven-day negative-cache recheck.
4. **Medium — Valid compact delivery records rejected**: byte-count threshold discarded correct small CSVs. The loader now validates the actual `SYMBOL`/`DELIV_PER` columns and rows, rather than an arbitrary payload size.
5. **Medium — Network failure risked corrupting cached disclosures**: the fallback is now only persisted following strict original NSE CSV date, side, quantity, price and symbol checks; invalid/empty responses never replace previously verified cached files.

## New tests
- `tests/test_v7218_reaudit_regressions.py`: daily archive HTTP 403/429/503 fallback, transport exception fallback, preservation of cached reports during source failures, invalid-HTML rejection, valid compact delivery file acceptance, Unified Master route/cache integrity.
- All fresh-source tests use controlled synthetic TEST fixtures; none are presented as real exchange observations.

## Key unresolved problems and certification boundary
- External live Yahoo/Upstox/NSE/RBI connectivity has **not** been verified with the user's credentials and local Windows network. Provider HTTP success alone is not proof of usable data.
- Macro observed analysis still depends on all six qualified dated factor observations; a successful 28-industry **hypothetical** calculation is not evidence of current macro feeds.
- NSE market-level FII/DII daily flows are separate from single-stock bulk/block disclosures. The repaired NSE disclosure fallback cannot manufacture unavailable FII/DII totals.
- The original 38,003-bar cache is historical and limited; a real market-wide scan requires live/delayed authorized ingestion, instrument-master reconciliation, and corporate actions.
- No live broker OMS/exchange-native stop/fill reconciliation was certified. The application retains a hard live-order lock.
- Full Chromium user clicks and native Windows 11 installation have not been certified. Operator token and paper databases are not shipped in the release.

## Verification (completed)
- New failure-first tests: **5 confirmed failures** in v7.2.17 before fixes, with passing regressions after fixes.
- Full test-file sweep on upgraded worktree: **45/45 files passed**. The complete updated suite was re-executed against the extracted ZIP, including all new targeted cases.
- Static cross-branch inventory: zero lost explicit routes from any of the three predecessor builds.
- SHA-256 of original historical cache remains unchanged.
- The startup utility and backend release identity are synchronized at `7.2.18-unified-master-provider-recovery`.

## Installation
1. Extract new ZIP into a clean folder; do not overlay v7.2.15–v7.2.17 application directories.
2. Run `start.bat` on Windows with Python 3.11–3.13 and internet available for initial dependencies.
3. Browse `http://127.1.0.1:6080/pro`; verify `/api/health` and `/api/data-source/diagnostics`.
4. To check actual NSE provider readiness, inspect Flows refresh diagnostics for `deals`: `daily_HTTP_...` and `historical_VALID_DISCLOSURE` are separate evidence. `market_retrieval_succeeded` refers to market FII/DII, not single-stock disclosures.
5. Keep tokens in the local installation only. Never upload `.env`, `output/operator_token.txt`, paper-account databases or broker keys.
6. Run `python tools/verify_release_manifest.py` to verify source integrity; market import files are mutable and excluded from immutable hashes.

## Final fresh-archive verification — executed, not inferred

- **593/593 Python tests passed**, all **45/45 isolated test files**; zero failed, skipped or timed-out test files. Executed on a clean extraction of the v7.2.18 ZIP before this documentation-only manifest refresh.
- **15/15 actual loopback FastAPI HTTP checks passed**: health, `/pro` dashboard, observed/hypothetical Macro, safe Macro input rejection (422), Flows status, source diagnostics, authenticated/unauthenticated cash reads, blocked refresh without token (401), untrusted Origin (403), permanent live conversion lock (423), and version identity.
- All **157 HTTP routes and one WebSocket route** registered by v7.2.17 are still present; zero missing from the user's Unified Master v7.2.15 or narrower v7.2.16 branch.
- All original dashboard JavaScript bytes are unchanged from v7.2.17, and the historical SQLite database bytes are unchanged from the uploaded v7.2.15 Unified Master.
- Clean ZIP **260/260 SHA-256 source manifest entries**, archive integrity `testzip()==None`, and no generated operator token or paper account database included.
- All market observations used in newly added tests are synthetic *unit-test fixtures only* and are not included as live trading data.
- Broker/NSE/Yahoo external-provider success and complete native browser/Windows 11 acceptance **remain unverified**. These results cannot establish live trading profitability, execution safety or full-market coverage.
