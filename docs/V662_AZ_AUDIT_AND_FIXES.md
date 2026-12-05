# AlphaPulse Quant v6.6.2 — independent A–Z source audit, fixes and acceptance

**Date:** 6 November 2026 (IST)  
**Starting material:** user-uploaded complete v6.6.1 source ZIP, audited after clean extraction.  
**Deliverable:** complete corrected v6.6.2 Python backend + unified frontend, tests, launcher, reference data and source. **Supervised research and paper-only simulation**, with live execution locked.

## Source audit and verified defects

| Priority | Reproduced defect/regression in v6.6.1 | Change in v6.6.2 | Regression evidence |
|---|---|---|---|
| P1 | Clean v6.6.1 package initially passed only **110/111**, not prior claimed 111/111: canonical terminal title missed `Full Pro Research Terminal` | Restore canonical terminal identifier; keep one `/pro` interface, update API, UI, Windows startup and readiness version | `test_v64_guarded_research`, v6.6.2 release identity test |
| P1 | Stop-scan cleared the job slot and marked idle before the worker actually stopped; a second scan could overlap and canceled results could overwrite new output | Shared cancellation flags; `stopping` state while worker owns slot; single coordinator publishes results only on success after cancellation recheck, atomically; cross-job serialization | Cancellation barrier test with blocked worker, retained slot, 409, canceled DB history, preserved prior output |
| P1 | Unfilled close-only paper LIMIT could block an otherwise triggered simulated stop | Protective levels take precedence during operator reconciliation, atomically cancel same-symbol pending PAPER tickets and journal events, then model the protective exit | Stop-priority integration with close-only ticket, quote gap, flat position, audit verification |
| P1 | Paper order API could accept take-profit on losing side and replay an idempotency key with an altered target | Back-end side/price/stop/target validation, stop/target tick precision, include target in idempotency comparison | Long/short target rejection, changed-target 409, original identical request suppressed |
| P1 | Per-ticket stop risk under capped but *combined* scale-in could exceed single-position risk budget | Risk evaluator tests consolidated filled position plus incoming leg, rejects missing/mismatched stops/targets and unknown legacy stop risk | Consolidated risk cap and unknown-stop tests |
| P1 | Macro scenario endpoint fetched live Yahoo data even for a hypothetical scenario; could stall or pollute deterministic scenarios | Custom/preset scenarios entirely offline and labeled as assumptions; only explicit operator refresh attempts to query live indicators | Deterministic no-network scenario test, original macro-sector test |
| P1 | No real cross-asset feed could trigger reuse of archived calibrations as current impact scores; fallback also assigned invented `B` grades / technical score 62 to 300 stocks | Live macro analysis fails closed as unavailable when current feed not verified; no technical stock ranking without a real scanner snapshot; unknown source quotes are NULL | New macro non-fabrication tests; existing macro and scoring suites |
| P2 | String `"false"` coerced to boolean `True` in bar-completion toggle; refresh/compare settings could silently coerce strings | Strict JSON boolean validation in scanner config and job launch; invalid values 400, proper false accepted | Seven toggle/config regressions |
| P2 | Browser-supplied numeric token mapping could alter the global reference token-symbol map | Reject known token/symbol conflict; browser watchlist never edits reviewed reference maps | Manual source inspection and authenticated API contracts |
| P2 | Loader still required `6.6.1` and startup script/UI version was inconsistent | Update `start.bat`, health, OpenAPI, frontend and `open_when_ready.py` to `6.6.2` | Version/string contract and extracted application smoke test |
| P2 | Source release checksum would become obsolete after edits | New version-specific SHA256 manifest with path inventory and archive integrity checks | `tools/verify_release_manifest.py`, ZIP test |

## Feature/function integration matrix

| Frontend section or workflow | Backend and shared state | Status / boundary |
|---|---|---|
| Unified terminal `/pro`, `/classic`, `/tv` | Same FastAPI app, shared JS/CSS and market cache | Integrated / compatibility redirects. No separate old dashboard |
| Stock universe, sort, multi-filter, scanner settings | Universe CSV, `swingscreener` modules, `/api/universe`, `/api/run/scan`, `/api/state`, `/api/result/*` | Controls stay synchronized; only valid market-data observations can be assessed |
| Intraday VWAP/ORB, swing, multitimeframe, historical research | Shared price store + intraday cache, strategy and research engines, guarded job coordinator | Distinct jobs serialized to prevent writes colliding; no confirmed exact Pine v6 parity |
| Chart and restricted Pine | `/api/tv/analyze`, `/api/tv/pine/scan`, `engine_s1_s2`, restricted math; chart cache | No general TradingView Pine interpreter or broker-certified tick history |
| Macro-sector impact & scenario filters | `/api/macro/analyze`, `swingscreener.macro`; scenario presets vs current live mode | Hypothetical scenarios explicitly labeled; absent live cross-asset data yields unavailable/no stock macro scores |
| Research fundamentals | `/api/fundamentals/*`, user-uploaded source-labelled years, ROE median, aligned FCF conversion | Missing years and unverified filings are not inferred |
| Scanner/job toggles | Frontend POST + token, Python `_cfg`, `J`, `TASKS`, `CANCEL_EVENTS`, atomic result files | Stop is **cooperative**, and a still-running worker retains its slot; no instantaneous abort guarantee |
| Paper OMS placement, modification, cancellation | `/api/order/*`, `hybrid_core.evaluate`, SQLite `orders`, audit chain | Limits apply to pending orders and filled exposure; no exchange orders |
| Paper protection, partial closes, simulated fills | `/api/paper/*`, authenticated later Angel One cash ticks, `paper_positions`, `paper_fills` | Only operator-triggered reconciliation, protective wins over unfilled close ticket, pessimistic gap pricing |
| Portfolio / RMS / MTM | `hybrid.snapshot`, trusted quote subset, `/api/rms/status`, `/api/paper/mark-to-market` | Missing current quote → no invented P&L; missing stop → unknown heat |
| Settings, security, diagnostics and kill switch | `.env` defaults, operator token, protected API, calendar import, audit logger, release verification | Anonymous mutations rejected; calendar future-year provenance fail closed; kill switch blocks new paper exposure |

## Mathematical correctness and modeling caveats

- Per-ticket stop exposure = `abs(entry_limit - stop) × quantity`. For a scale-in, existing filled risk plus intended risk must remain beneath the single-position ceiling; portfolio projected heat includes positions and pending commitments.
- Gross exposure = filled absolute position notional plus pending opening notional; a close-only order does **not** constitute new gross exposure.
- Filled position quantity is signed; average entry and realized P&L are updated at simulated fill time. Estimated one-side fee defaults to 0.12% (an illustrative input, not actual Indian transaction charges).
- Stop-cross gap for a long assumes `min(stop, observed last trade)`; short assumes `max(stop, observed last trade)`. Target exit assumes *target price*, not the more optimistic observed last trade. This is not order-book proof and ignores partial fills/depth.
- Stop and target updates are persisted and evaluated only when an authenticated cash tick is fresh, later than order/position state, and operator requests reconciliation. **No continuous watcher, guaranteed SL, or broker-native protective order.**
- Macro preset overrides are **what-if assumptions**, not market observations. Unknown macro physical price/yield fields are NULL instead of historical placeholders; live-derived scores absent without a verified refresh.
- Financial ROE median is the median of valid reported ROEs. FCF conversion is `100 × sum(FCF valid years) / sum(PAT corresponding years)` with positive comparable denominator.
- Completed-bar setting requires JSON boolean; stale-bar logic fails closed for unsupported calendar years; all market mappings and financial imports retain data-source labels.

## Test evidence / important limits

- A clean v6.6.1 original ZIP independently reproduced the initial **110 passed, one failed** terminal identity test.
- Final repaired project: **130 pytest tests passed, zero failed** in one complete offline run on Linux/Python 3.13.5 (24.86s); existing quantitative suites and expanded v6.6.2 tests included. The earlier runtime stall was caused by unneeded macro network I/O and is corrected.
- Python modules compile. Standalone JavaScript and full embedded terminal script pass Node.js syntax checks. HTML DOM IDs are unique; scanner, settings, paper, data quality and security API contracts are checked with FastAPI TestClient. SHA256 release manifest and ZIP pass verification after packaging.
- These checks use **controlled offline test fixtures**; test instruments, simulated fills and dates in the suite are **not live NSE/BSE quotations**. Tests do not validate predicted win rates, signal accuracy or profitability.
- **Not independently exercised:** real Angel One/Upstox feed and socket disconnect/recovery, live broker order execution (hard disabled), real exchange stop fill, Windows 11 desktop `start.bat`, a full Chromium GUI click-through (browser network sandbox denied localhost), large-universe sustained load or multi-broker concurrency.
- Reference CSV has **3,226 companies**, but about **1,087 mappings are unresolved**. Shipped historical chart cache is only **38,003 bars / seven tokens**, not full-universe or continuously updated market coverage. No 2027+ official exchange-calendar verification is bundled.

## Release instructions

Extract to a **new** folder; do not overwrite v6.6.1 or copy user credentials into the ZIP. Start with `start.bat` from the extracted root on Windows with Python 3.11+ installed. It uses local port 6080 and opens `/pro` once `/api/health` confirms v6.6.2. Read `README.md` first. Preserve existing paper database using SQLite's backup facility after shutting down the prior system, then copy backup to `output/alphapulse.sqlite3` before starting. Check `GET /api/audit/verify` after migration. The installer creates `.venv` and installs runtime requirements on first use (requires internet). Local operator token is generated into `output/operator_token.txt` and is **not** included in the ZIP.

**Release decision:** Suitable for **supervised research and offline-tested paper-simulation development**, *not for real-money automated trading or unattended protective execution*.
