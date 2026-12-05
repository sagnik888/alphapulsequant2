# AlphaPulse Quant v6.8.2 — Independent Three-Report, Cash-Equity-Only Integration and Retest

**Audit date:** 11 November 2026 (Asia/Kolkata). **Baseline artifact:** `AlphaPulse_Quant_v6_8_1_Cash_Equity_Pro_Reaudited_With_Screener_Import.zip`. **Rebuild:** v6.8.2. **Scope:** NSE/BSE cash-equity research, 3,226 historical reference companies, intraday/swing/positional/compounder/turnaround/multibagger *candidate* research, and **funded paper-only BUY/SELL/stop/target/P&L**. **No F&O and no real order API.**

## Executive verdict — what can and cannot be certified

- **Software regression:** **206 passed, 0 failed** (original 193 baseline tests + 13 newly added tests). Python source compilation, all bundled static JavaScript syntax checks and ZIP integrity passed. The new tests use fabricated **software fixtures**, not historical evidence of profitability or genuine exchange fills.
- **Frontend source:** 301 statically declared HTML controls; 219 have IDs and all 219 appear in source scripts. 82 have no ID; eight are form-submit elements without their own explicit handler (normally handled through the form). This proves *references*, NOT correct behavior for every button/toggle. The full runtime DOM contains approximately 451 button/input/select/textarea elements, including dynamically generated controls.
- **Interactive UI/API smoke:** isolated headless Chromium (HTML and scripts inlined because the sandbox restricts network/file navigation), bridged to the actual FastAPI `TestClient`, clicked **six** research/cash panels and one finance-threshold scenario. All returned expected backend data with **zero browser exceptions**. This is **NOT** a complete Windows GUI or authenticated broker end-to-end test.
- **Current stock coverage:** 3,226 reference company rows, **not** 3,226 certified current NSE/BSE tradable instruments, 3,226 warmed scanner feeds or 3,226 paper-executable symbols. The fixed paper quote-match map currently has **13 NSE EQ symbols**; broader real quote-matching is not certified. Newly placed paper orders for unsupported reference symbols now fail explicitly instead of remaining permanently pending.
- **Research truthfulness:** No 2x/3x/5x calibrated probabilities, high accuracy claims, backtest proof of edge or guaranteed stops. User-supplied Screener snapshots and filing facts have provenance and missing-field controls but **are not exchange-certified PIT archives**.
- **Live execution:** permanently blocked. No broker order placement is routed by this release.

## 1. The three original research reports and the cash-only hybrid interpretation

The source documents are preserved byte-for-byte, not rewritten:

| Source | Original contribution retained | Cash-only interpretation |
|---|---|---|
| R1: **AI_Investing_Prompts_v3_Audited_Rebuilt 2.docx** | 22 research workflows, timestamped fact/estimate/uncertainty discipline, screening, DCF, governance, technical validation, portfolio risks, costs, journaling, prompt regression | Retain all applicable stock-investment and cash trading workflows; exclude P15 options; apply P21 as **local paper/data protection**, not live algo routing |
| R2: **Hybrid Audit of Quant Reports(1).docx** | Six tracks A–F, five mathematical gates, M0–M11 logical services, source-time integrity, Piotroski/Beneish/QMJ, triple barriers, DSR/PBO, risk and releases | Adopt A–E (quality, multibagger candidates, turnarounds, swing, cash intraday); **exclude Track F options**; share one cash market/filing cache and paper account |
| R3: **Final_Research_Report(1).docx** | Independent warning on circular T7 synthetic win-rate claims; F01–F28 evidence corrections, PIT replay, reject counterfactual, G0–G11 release matrix | Retain falsifiability, gold fixtures and out-of-sample costs; apply market-data + paper-account gates; classify exchange OMS and derivatives gates **N/A** rather than falsely passed |

The v7 reports disagree about the exact release-gate numbering and some previous v5 formula details; those disagreements are preserved in the requirement ledger. **No simulated Monte Carlo win-rate is accepted as real market alpha**. Original hashes and exact requirements: `docs/UNMODIFIED_SOURCE_REPORT_HASHES.md` and `docs/V680_THREE_REPORT_CASH_ONLY_REQUIREMENTS.md`.

### Combined do/do-not policy

| Do | Don't |
|---|---|
| Keep issuer ISIN, symbol, sector and currency plus source dates and revision lineage | Infer today's trading eligibility from a historical AMFI/NSE reference CSV |
| Separate source-time available financial facts from future revisions | Backfill amended filings into pre-publication research backtests |
| Show source, as-of, missing inputs and evidence classes for scores | Convert a heuristic score into a probability or 95% accuracy assertion |
| Keep different fundamental tracks and sector-specialist checks | Reuse industrial Beneish/Piotroski formula as a bank/NBFC fraud verdict |
| Use market-eligible, authenticated, fresh quote data for paper marks | Fill from delayed Yahoo, a Screener CMP field, or invented candles |
| Use funded BUY, sell-held-only, FIFO shares, side-specific estimated fees and one SQL ledger | Allow cash shorting, synthesize actual brokerage fills, or treat NAV as known with missing marks |
| Version exchange calendars, market rules and assumptions | Mix historical expiry/tax/regulatory eras or hard-code rules as evergreen |
| Compare variants with cost-matched, purged OOS tests and independent forward observation | Use the synthetic T7 example as evidence of actual enhanced profit factor |
| Show an explicit not-supported error for an unfillable cash symbol | Accept indefinitely pending tickets for symbols with no viable quote token |
| Keep source code, app and UX consistent about paper-only operation | Enable any real broker order or position conversion even if broker data credentials are present |
| Ingest only authorized, user-exported Screener CSVs | Embed website passwords or silently crawl/mirror logged-in content |

## 2. Actual 3,226-company coverage finding

A deterministic comparison of `indian_stocks_3226_sorted_by_mcap.csv` against bundled `data/nse_equity_l.csv` produced:

| Bundled snapshot classification | Count | Interpretation |
|---|---:|---|
| NSE EQ symbol **and** ISIN match | **2,065** | Historical match, NOT current certification |
| NSE matching symbol, non-EQ series | **185** | Not approved for normal NSE EQ cash paper fills |
| ISIN match, different NSE symbol | **149** | Corporate-action/rename investigation required |
| ISIN match to only non-EQ series | **23** | Requires series-specific review |
| Symbol/ISIN conflict | **28** | Quarantined from any identity-based promotion |
| No matching NSE reference entry | **776** | Might be BSE-only, delisted, stale, SME or unresolved; no automatic equivalence |
| **Total** | **3,226** | Reference-universe count only |

The dashboard provides pagination, name/symbol/ISIN search, status, category and imported-financial coverage filters. The separate scanner must prove actual timeframe-bar coverage; the cash-paper layer must prove exact authenticated token and quotes. The three sets are not conflated. No bulk market-data scan of all 3,226 currently operates at authenticated feed cadence.

## 3. Findings and fixes — defect-by-defect trace

| ID | Severity | Before | Implemented correction / evidence | Result |
|---|---|---|---|---|
| F01 | **Critical** | Paper dashboard realized figures differed between legacy fill basis and fee-allocated FIFO reporting | `cash_equity.reconcile_fifo_equity` makes *closed FIFO after fees* authoritative, labels legacy fill diagnostic separately | **Fixed; buy/partial-sell tests** |
| F02 | **Critical** | After partial SELL, open cost could use original position average rather than surviving FIFO lots | Open FIFO shares recomputed from `paper_analytics.fifo_report` and weighted by surviving lot qty; entry fees deferred to open shares | **Fixed; end-to-end partial-sell test** |
| F03 | **Critical** | Inconsistent position and FIFO records could still produce an apparently complete valuation | Fail-close to `equity_inr=None` / `total_pnl_inr=None`; expose `fifo_lot_consistency_errors` and block NAV capture | **Fixed; corruption fixture** |
| F04 | **High** | Cash UI's unrealized figure and average-cost table were ambiguous | Show *Open FIFO average*, deferred BUY fees and **net** unrealized; full quote state separate from integrity and no-holdings state | **Fixed; UI source and bridge** |
| F05 | **High** | A symbol/ISIN identifier could be silently disregarded if the other matched | Screener import rejects any explicitly supplied unknown source ID, prevents misattributed financial ratios | **Fixed; conflict tests** |
| F06 | **High** | Conflicting same-date imported fundamental revisions could yield arbitrary preferred ranking | Snapshot ranking quarantines same-date contradictory metrics and reports conflict count | **Fixed; 2-version test** |
| F07 | **High** | Screener CSV imported but no safe, transparent user-facing quality/growth/value shortlist existed | New backend `cash_snapshot_rank.py`, authorized `/api/equity/screener/snapshot-rank`, UI source-dated filters/results | **Added; API and browser tests** |
| F08 | **High** | Snapshot filters risked accepting unknown values or synthetic coverage assumptions | Explicit metric-missing exclusion, `score_is_probability=false`, `current_quote_verified=false`, no prices or trade readiness | **Fixed; missing-input and no-quote tests** |
| F09 | **High** | Paper order ticket could be accepted for a historical mapped company with *no* code-reviewed matching broker token; BUY cash could remain reserved forever | Cash-only `/api/order/place` returns **422 NO_AUTHENTICATED_CASH_TOKEN_MAPPING** on unsupported NSE/BSE symbols | **Fixed; guarded-order test** |
| F10 | **High** | Four distinct UI release strings (6.8.0, 6.8.1, 6.9.0, launcher 6.8.0) | Standardized v6.8.2 headings and `release_build`, updated version-aware tests | **Fixed** |
| F11 | **High** | Startup helper identified prior releases by API schema `version=6.8.0`, potentially opening older instance | `tools/open_when_ready.py` requires **exact** `release_build=6.8.2-cash-equity-pro`; `start.bat` uses matching release label | **Fixed; launcher test** |
| F12 | **Medium** | Portfolio with **zero** holdings incorrectly announced `FULL QUOTES` | New UI says `NO HOLDINGS`; quote proof only asserted for actual positions | **Fixed; browser test** |
| F13 | **Medium** | User-local research and imported snapshot dates used UTC, rejecting valid local current dates before UTC rollover | Screener and snapshot rank now validate against **Asia/Kolkata** date; UI dates IST | **Fixed; boundary-date regression** |
| F14 | **Medium** | First-load market regime looked asserted as RISK-ON without a verified scan | Default state `UNKNOWN`; only source-backed price/sector relative strength included in ranking sample | **Fixed; frontend source contract** |
| F15 | **Medium** | 3,226 historical catalog could be represented as live tradable or live-scored | Dashboard reference-only labels, `paperTradeReady=false`, count shows reference rather than current trade eligibility | **Improved; source checks** |
| F16 | **Medium** | Few reproducible UI/API click tests; static ID occurrence mistaken for integration proof | Separate 301-control source census plus isolated Chromium/FastAPI read workflow test; failures and limits documented | **Partial, verification improved** |
| F17 | **Medium** | Same-minute NAV duplicate overwrote initial observation | `paper_analytics.mark_snapshot` keeps initial observation on minute conflict | **Fixed; regression from existing suite** |
| F18 | **Medium** | Previous-session DAY orders could persist indefinitely | Existing `hybrid.expire_previous_day_cash_orders` retained and tested on interactions | **Prior release fixed; no independent scheduler** |
| F19 | **Critical** | Production-grade 3,226 live scan/quote coverage is absent | No safe substitute for broker-master/current subscription and genuine data; fail closed | **OPEN / external data required** |
| F20 | **Critical** | Bid/ask, queue/partial fills and independent nonstop MIS stop/closeout absent | Clearly disclosed; do not claim exchange-identical paper execution | **OPEN / major engine work** |
| F21 | **Medium** | Bundled release checksum validator pointed to nonexistent v6.7 manifest | `tools/verify_release_manifest.py` now checks the actual v6.8.2 source manifest | **Fixed / release checksum verified** |

### FIFO accounting identity and how it was tested

For every **complete authenticated mark**:

`PAPER_NAV = cash_balance + Σ (open_share_qty × fresh_trusted_LTP)`

`PAPER_NAV − starting_cash = net_closed_FIFO_realized + Σ (open_share_qty × trusted_LTP − open_FIFO_cost − remaining_allocated_BUY_fees)`

Closed FIFO realized includes the matched acquisition fees **and** sale fees; legacy fill-level realized is separately reported as a diagnostic, not portfolio profit. A difference beyond the rounding tolerance or any FIFO/holding quantity disagreement results in no certified NAV. The test performs a funded BUY, authenticated software-fixture quote fill, partial SELL, fresh mark and ledger NAV capture, asserting this equality and quantity preservation. This is software accounting correctness, not real market-price proof.

## 4. Frontend-to-backend wiring assessment

| UI / source group | Backend contract / state | Test and remaining limitation |
|---|---|---|
| 3,226 research universe explorer, search, EQ/ISIN status, category, financial coverage, pages | `GET /api/equity/universe/readiness` with source comparison and SQL imported-fact counts | Endpoint and browser refresh pass; current exchange status **not authenticated** |
| Screener authorized CSV import and snapshot coverage | `POST /api/equity/screener-export/import`, `GET /api/equity/screener-export/status` | Upload/auth/conflict tests and browser coverage refresh pass; website crawling **not present** |
| New Quality / Growth / Value snapshot filters | `GET /api/equity/screener/snapshot-rank` | Three styles + numeric input filters + conflicting dates + browser click pass; **not historical PIT**, only imported symbols |
| Multi-year quality / early-growth / value / turnaround | `GET /api/equity/research/pro` | API and browser refresh pass; verified source depth and sector specialist data missing |
| Manual filing facts + Piotroski / Beneish | `/api/equity/filings/*`, `/api/equity/forensic/*` | Existing numeric fixtures pass; no authenticated filings or bank-specific forensic scoring |
| DCF + 2x/3x/5x scenario | cash research endpoints and frontend scenario buttons | Existing mathematical tests pass; outputs are **assumptions**, no calibrated odds |
| Paper cash summary / holdings / fill ledger | `/api/cash/overview`, `/api/cash/ledger` | API + browser view; FIFO and fees corrected; not an exchange fill |
| Paper BUY and close SELL | `/api/order/place`, `/api/paper/close`, `/api/paper/reconcile`, cash RMS | Offline full workflow tests pass; no independent broker OMS, no partial fill/depth |
| FIFO realized performance + NAV history | `/api/cash/performance`, `/api/cash/nav/capture` | Dedicated tests, browser refresh; true daily mark series unavailable with gaps |
| Legacy scanner, indicators, timeframe/filter/macro controls | `/api/run/{kind}`, `/api/market/*`, cached bars, long-standing static scripts | Legacy tests pass; individual settings/toggles and live/current 3,226 symbol outputs **not certified** |
| Local operator token / kill switch | Middleware read/write auth, broker locked routes | 401 checks, G0/G1 safety regression; not externally audited cyber-security |

**Source-control census:** 301 static form controls, 219 named IDs all referenced in code, 82 controls without IDs, 8 no-ID submit buttons with form-scoped handling requiring individual event validation. **Do not interpret 219/219 as 219 verified working controls.** Chromium/ASGI bridge exercised only the enumerated six panels plus one changed filter and did not click every legacy toggle, complex backtest, chart tool, broker subscription UI, file-upload form or live WebSocket workflow. Direct `file://`/`127.0.0.1` Chromium navigation was restricted in this build environment; the bridge injected page scripts and routed read-only `fetch` through the in-process backend. This does not qualify as a real Windows browser port acceptance.

## 5. Revised 60-requirement synthesis and actual release classification

The unmodified **60-row** original cash-equity requirement crosswalk is in `docs/V680_THREE_REPORT_CASH_ONLY_REQUIREMENTS.md`. It covers 22 R1 prompts, Tracks A–E, M0–M11 and G0–G11. Its baseline classification was **11 implemented / 30 partial / 17 missing / 2 intentionally N/A**, **not** a readiness percentage. v6.8.2 improves F01–F18 above, but **does not upgrade any broad incomplete institutional requirement to fully certified** merely because a UI button or simple unit test now exists.

**Highest priority OPEN work, in engineering order:**

1. **P0—Verified 3,226-company current security universe:** official NSE/BSE instrument updates, active security status, ISIN/renames/delistings, watchlist vs trading rights, BSE-only status; preserve historical as-of identities.
2. **P0—Authorized broker quote coverage:** provider-specific rates/subscription permissions, tick freshness, cross-provider identity and timestamps, multi-TF bars/warmup for all supported symbols; dynamic, authenticated cash token map to replace current 13 static matches.
3. **P0—Realistic cash paper matching:** bid/ask/spread, partial fills, volume/depth/slippage, rejection/retry, FIFO queue assumptions, source-separated simulated fills, independent stop/target watchdog and halt/gap cases.
4. **P0—India cash-market lifecycle:** actual MIS auto-squareoff, DAY expiry independent of operator activity, T+1/DP delivery, dividends/splits/bonus/demerger, exchange and broker fee effective dates and historical share cost adjustments.
5. **P1—Fundamental PIT warehouse:** XBRL/filings, quarterly data, official publish/received/revision timestamps, consolidated/standalone basis; full cash conversion and auditor/governance; sector specializations for financials, insurers, REITs.
6. **P1—Professional valuation and catalyst tracks:** cohort QMJ, peer and own P/E/EV/EBITDA, reverse DCF/ROIC/WACC, PEAD and result-surprise events, transcripts, corporate orders, insider/promoter changes, thesis falsifiers.
7. **P1—True multibagger evaluation:** dilution/survival/delisting-adjusted 2x/3x/5x labels across correctly sampled horizons; *no* 2x probability until credible out-of-sample calibration.
8. **P1—Quant verification:** de-duplicated signal outcomes, triple barriers, purged/embargoed walk-forward, DSR/CSCV/PBO, negative controls, transaction/impact costs, cluster stress, benchmark-specific empirical evidence.
9. **P1—Portfolio and P&L governance:** issuer/sector/correlation caps and stress, broker contract-note cost comparison, continuous verified mark series/drawdown, cash reconciliation across restarts, daily loss and overnight risk.
10. **P2—Complete UX acceptance:** automated interaction tests for each of the 301 static controls and dynamic descendants; verify every setting's input→request→validated backend→SQL persistence→UI reload with a live browser, and test Windows BAT + authenticated market feed end-to-end.

### G0–G11 classification, cash-only

| Gate | Current status |
|---|---|
| G0 claim provenance | **PARTIAL**: source status/missing labels; full claim-audit not implemented |
| G1 issuer/instrument identity | **PARTIAL**: snapshot cross-check, not current official master |
| G2 PIT chronology | **PARTIAL**: revision history + conflicts; no complete official publication feed |
| G3 formula correctness | **PARTIAL**: unit fixtures for forensic, fee, scenario and ledger; wider sector math untested |
| G4 multi-TF market engine | **PARTIAL**: technical cache; full 3,226 current tick/bar parity unverified |
| G5 signal and eligibility detector | **PARTIAL**: safety gates; empirical signal/expiry/timing validation missing |
| G6 model edge and calibration | **NOT PASSED**: no purged OOS and independent calibrated forward signal data |
| G7 risk and costs | **PARTIAL**: cash funded + estimated charges; no real fill/slippage/invoice source |
| G8 UI/persistence | **PARTIAL**: 206 tests + bridged browser subset, not every control on Windows |
| G9 forward paper evidence | **NOT PASSED**: no authentic multi-session paper trade record and bid/ask modeling |
| G10 live order compliance | **N/A**, user explicitly forbids live broker orders |
| G11 real broker OMS | **N/A**, user explicitly forbids live broker orders |

**Final suitability:** Offline development/research and **conditional** authenticated-tick cash paper simulation with verified accounting test fixtures. **Not** a fully certified 3,226-stock real-time terminal, not exchange-identical paper trading, not statistically established profit-making strategies, and not a fully validated GUI release. Only enable paper matching on supported mapped NSE cash symbols after authorizing a source-qualified quote stream. Real broker order submissions remain disabled.

## 6. Release, reproducibility and installation

- Tested: `python -m pytest -q tests` → **206 passed**; Python compilation and all `static/*.js` `node --check` passed; archive CRC check passed.
- `tools/audit_frontend_controls.py` writes `docs/V682_FRONTEND_CONTROL_INVENTORY.json`; each row has an individual source selector/JS reference and flags lack of end-to-end certification. Backend provides **96 FastAPI `/api/` route paths**; a route being registered is not a tested UI contract.
- Windows: unzip into a **new** directory, run `start.bat`, use **one** Pro terminal at `http://127.0.0.1:6080/pro`. Startup checks the exact `release_build` to avoid opening an earlier instance. Python 3.11+ required. Back up any existing paper-account database consistently **before migration**; runtime SQLite `output` and secrets are excluded from release archive. Nothing is sent to real broker order APIs.
- The three original source DOCX reports under `reference_reports/` have exactly the same SHA-256 as the uploads. No website login password is stored or used.
- Current repo and demo/offline data are not proof of live or exchange certification. Any attached fixture prices in tests are deliberately artificial and never used for a real decision.
