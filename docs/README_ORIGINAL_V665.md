# AlphaPulse Quant v6.6.5 — Reaudited Correctness and Macro Source Integrity

**Release:** 6 November 2026 · **Reaudited source:** v6.6.1 ZIP · **Base:** `AlphaPulse_Quant_v6_6_Integrated_Research_Paper_Full_System(1).zip` · **Operating mode:** local research and guarded PAPER simulation, **never live order execution**.

> **Important:** This is a full Python/FastAPI backend, integrated single-page terminal, scanning and research source, paper-order ledger, tests and Windows launcher. The release is **not certified for unattended trading, not a functioning live-execution platform, and not a live-data subscription**. LIVE/FULL-AUTO broker order actions remain disabled at the API layer. Paper stop and target rules operate **only when the user requests reconciliation against a fresh authenticated Angel One tick**; no exchange stop orders, automatic broker exit, or fill guarantee exist.

## v6.6.5 Server Scan HTTP 401 correction

- **Cause:** `/api/run/scan` requires `X-AlphaPulse-Token`. The v6.6.2 Screener button could send a request without a token, causing HTTP 401 and an unhelpful generic error. The scanner itself was not reached.
- **Fix:** A dedicated, accessible token dialog appears before protected scanner start/stop actions; invalid tokens are rejected locally by an authenticated `/api/operator/check` probe; valid tokens are held in the current tab's `sessionStorage` and added automatically to protected requests. The user-triggered operation proceeds once authorization succeeds. It never exposes a token through the API or bypasses the backend guard. Cancelling does not submit a scan.
- **How to authorize:** Start `start.bat`, click **Run Server Scan**, open `output/operator_token.txt` in the extracted folder (or use your configured `ALPHAPULSE_API_TOKEN`), paste the value in the dialog, and select **Verify & continue**. Alternatively, open **Operations & Access**, paste the token and choose **Save token**. The **Open_Operator_Token.bat** helper opens the local token file in Notepad. Never send this value to anyone.
- **If the server was reinstalled:** A different extracted installation may have a different token. The UI rejects an old token and asks for the current one. `localhost` and `127.0.0.1` use different browser-tab storage. Disable browser extensions only if your own security assessment permits it; the app does not require browser extension access.
- **Security:** Scans still reject unauthenticated commands with HTTP 401. The new `/api/operator/check` returns only authorization status, never the secret. No automatic live order execution is enabled.
- **Validated:** Python/FastAPI authorization tests, JavaScript syntax validation, JS DOM simulation (missing, invalid, valid, cancel), and full offline regression suite. Browser automation in this environment is blocked by the Chromium administrator URL policy; no claim of actual Windows UI acceptance testing is made.

## Windows 11 install and start

1. Extract this ZIP into a **new folder**; do **not overwrite** your current v6.6/v6.5.2 folder. Keep all files together. Install **Python 3.11+**, with Python on PATH and working pip access.
2. Double-click **`start.bat`**. It creates `.venv`, installs requirements if needed, refuses a busy port, starts the API on `127.0.0.1:6080` and opens the **single canonical terminal at `http://127.0.0.1:6080/pro`** only when the v6.6.5 health endpoint is ready. `/tv` and `/classic` are views of the same system rather than independent dashboards.
3. In the terminal's **Operations & Access** section enter the local operator token created at `output/operator_token.txt`. **Never publish this token**. A token is needed for scanner/job control, paper orders, portfolio and audit reads, financial imports and other privileged API commands.
4. The bundled historical chart database contains only **38,003 bars / seven instrument tokens**, not reliable market-wide live price coverage. The 3,226-company reference list is not an authenticated live trading master; missing price, mapping and financial information stays explicitly unavailable.
5. For **read-only quote research**, copy `.env.example` to `.env` and supply your own authorized credentials. Never distribute `.env`. No credentials enable live-order submission in this build.
6. For a historical operational SQLite DB, **close your older app first**, make a **consistent SQLite backup** (including active WAL contents via SQLite backup or after a clean shutdown), then copy the backed-up operational file into `output/alphapulse.sqlite3` in the new folder. v6.6.5 migrates both 9-column v6.6/v6.5.1 and 11-column v6.5.2 paper-position layouts. Confirm your old ledger and verify `GET /api/audit/verify` before using paper order controls. Old positions originating from 9-column records have no old stop/target to recover; set explicit protection manually if desired.
7. Run **`test.bat`** or `python tools/run_offline_tests.py` for the exhaustive local regression suite. It includes computationally heavy quantitative legacy tests. The focused regression suite is `python -m pytest -q tests/test_v662_audited_integration.py tests/test_v661_corrected_integration.py`.
8. Verify the shipped source with `python tools/verify_release_manifest.py` (SHA-256). The manifest is release integrity checking, not a publisher signature.

## Corrected v6.6.5 capabilities and end-to-end contract

| Module | Frontend + API integration | Mathematical/operational contract |
| --- | --- | --- |
| Single unified terminal | `/pro`, shared chart/research and Operations UI | No alternate stale server/dashboard; version 6.6.5 in health, launcher and UI |
| Scanner/job control | Token-aware start/stop/sector and historical research actions | Anonymous mutations are rejected, study/scan still callable with token; no generated prices |
| Restricted formula/Pine research | Restored `sqrt`, `log`, `floor`, `ceil`, `round`, `nz` plus protected `/` and `%` | Zero denominators and invalid domains produce missing results (`NaN`), not fake finite values; historically verified Pine parity is **not** claimed |
| Annual fundamentals | Uploaded source-labelled filing CSV, multi-year screens, adjustable `min_years`, `min_roce`, `max_debt` | Median ROE is median of reported years; FCF conversion uses **sum(FCF) / sum(PAT) × 100** only with positive comparable denominator; no fabricated financial years |
| Data coverage | Coverage and quote quality views, reference-master imports | Missing symbols/prices don't receive invented values; no claim that 3,226 companies have a full current feed |
| Exchange calendar | Data-quality warnings; source-labelled year-specific JSON upload | Unsupported future years fail closed as **calendar unverified**, not “fresh”; operator uploads are labelled *not independently verified* |
| Paper risk and limit intent | Order entry, risk/cost preview, amended pending intent controls, journal | Backend RMS independently validates tick, side/qty, notional, stop-risk, portfolio heat, sector count and kill switch; frontend estimates are only indicative |
| Paper filled positions | Reconcile action, SQL ledger, MTM and position controls | Signed quantity, entry-weighted average, fees, realized P&L, stored stop/target and derived stop-risk persist through restart/upgrade; missing quote means no invented unrealized P&L |
| Paper amendment | Form submits authorized `/api/order/modify` using actual persisted paper ID | Pending paper LIMIT intents only; no edit to executed fills; recheck RMS before commit |
| Paper protection | Edit persisted stop/target with `/api/paper/protection`, simulate on `/api/paper/reconcile` | Tightening only on existing stop; operator-triggered fresh authenticated tick strictly later than position update; conservative gap stop and target-at-limit math; no duplicate exit |
| Close-only orders | Position-table “Prepare close” and dedicated ticket | Prefills symbol and max available quantity, **not a fictitious close price**; user must specify and submit a price; no position reversal or double close |
| Security & audit | Operator token, localhost and origin checks, audit journal/verify UI | Controlled state changes, no secret files shipped; local tamper-evidence only, not remotely anchored |

## Important limitations and assumptions

- **No automated live broker execution, continuous stop watcher, real exchange protective orders, complete F&O lifecycle, verified Greeks/OI full-chain, intrabar exchange replay or complete Pine parity.** Do not infer profitability from screen scores.
- Paper order fill is a *modelled event*: operator reconciliation must see a later, fresh, authenticated Angel One last-trade quote crossing a cash LIMIT. It does not prove actual exchange fillability. No market depth, partial order fills, real tax/broker charge invoice, brokerage margin or broker risk reconciliation.
- Paper protective-stop model: for a long position crossed down, assumed exit = `min(stop, observed_tick)`; for a short crossed up, assumed exit = `max(stop, observed_tick)`. Target model fills at the specified target, not the more favorable tick. Both are simulation only.
- Fee scenario defaults to **0.12% per side**, configurable in the existing paper risk model; not an official brokerage fee calculation. A 20% gross exposure cap, 6% heat and 3% daily realized loss threshold are research defaults, not guarantees.
- **Calendar:** bundled verified year is 2026 only; after that, data freshness fails closed until a separate documented year is supplied. User-loaded dates do not become exchange-verified merely by uploading them. See `docs/V661_INTEGRATION_AND_VALIDATION.md`.
- The ZIP contains **no operational `output` SQLite DB, generated operator token, `.env`, WAL files or account state**. Historical chart cache and documented templates are the only preexisting data. Preserve private operational databases by copying/backing them up, never by shipping them in the project ZIP.
- Real-market broker feed, Windows desktop GUI, actual exchange calendars beyond 2026 and full continuous market loads were **not** verified by the offline tests. No internet-dependent production certification is claimed.

## Documentation

- `docs/V665_REAUDIT_AND_MACRO_VERIFICATION.md`: v6.6.5 full re-audit, macro corrections, test ledger and honest coverage limitations.

- `docs/V661_FIX_MATRIX.md`: audited regression → implementation → evidence.
- `docs/V661_INTEGRATION_AND_VALIDATION.md`: API, paper math, calendar import, security and limits.
- `docs/V662_RELEASE_SHA256.txt`: complete source release manifest.
- `docs/V66_*`: retained as **historical v6.6 material**, not this release's acceptance criteria.

**Status:** v6.6.5 corrected and independently reaudited. **Offline regression tests pass**, including original quantitative suites and new cancellation, RMS, macro-source and UI/API contracts. Real money execution remains disabled. See `docs/V665_REAUDIT_AND_MACRO_VERIFICATION.md` for verified defects, detailed changes and remaining acceptance limits.

## v6.6.5 fail-closed correctness upgrade (10 November 2026)

The core scanner, 11-tab Pro dashboard and guarded paper workflows remain in this
package. See `docs/V664_IMPLEMENTATION_AND_TEST_REPORT.md` for the detailed audit-to-code
verification matrix and residual limitations. Compared with the supplied 6.6.3 ZIP,
API commands now require a locally generated operator token. Use
`Open_Operator_Token.bat` after the server first starts to locate the local token;
enter it in Operations & Access or the operator authorization dialog.
The token is not embedded in the ZIP. Broker credentials supplied by the UI are
process-only and are deliberately no longer written to plaintext `.env`.
For persistent configuration, provide the required environment variables securely
through a user-managed secret mechanism. Broker webhooks now require the local token;
there is no externally verifiable provider-HMAC integration in this offline release.

Research use and guarded paper simulation only. No live broker orders, historical
win-rate certification, current full-universe stock coverage or Windows production
acceptance have been established. Upstox V3 current-day candle requests require a
valid token; unauthorized/invalid/unavailable calls fall back to the existing source
chain without inventing market prices.


## v6.6.5 Re-audit: macro data integrity (2026-11-10)

The quoted macro prices in v6.6.4 were invalid defaults, not current quotes. This
release removes hardcoded spot prices from HTML and the Python cache and displays
per-factor source, market as-of and status. Clicking **Refresh source-qualified
quotes** requests the six Yahoo daily series from the server. The system will NOT
substitute old rates if a series is missing or stale, and it will NOT publish a
composite live macro score unless all six required axes are evidenced.

The **RBI repo rate reference of 5.50%** is a specifically sourced snapshot
observed November 10, 2026, effective October 7, 2026. It is NOT a live feed and
automatically expires after 14 days unless the operator replaces the dated
reference file with official verification. **^IRX is the US 13-week T-bill yield,
not the Federal Reserve's target policy rate.** Brent (BZ=F), WTI (CL=F) and
Henry Hub natural gas (NG=F) are futures, not Indian spot market prices.

The Macro tab is now a **backend-driven display**; JavaScript no longer invents
independent sector scores or expected price-return percentages. Hypothetical
scenarios remain available and are conspicuously marked NON-LIVE. A live cross-
asset macro status means *qualified delayed daily Yahoo quotes plus dated RBI
reference*, NOT broker-grade streaming. No multi-provider quote reconciliation
or auto-updated official policy API is installed. Full macro scores may be
unavailable if one of the required feeds fails; that is intended.

Additional corrections: research cache now keys all configuration inputs and
watched source-file metadata and expires after TTL; OHLC backtests record and
skip entries with unknowable same-bar high/low ordering; unknown unscreened OHLC
rows are not silently fabricated. Operator token now protects remote-refresh GET.

Full NSE historical constituent archives, online MACRO source entitlements,
continuous paper watchdog, live broker OMS, Windows Chromium e2e run, ML/Kelly
calibration and walk-forward purged validation are **not implemented or certified**.

Official source reference: https://www.rbi.org.in/ and
https://rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=63742
