# AlphaPulse Quant v6.9.3 — Independent Cash-Equity Re-Audit, Defect Ledger and Release Evidence

**Audit date:** 11 November 2026 (India).  
**Base:** shipped `AlphaPulse_Quant_v6_9_2_Cash_Equity_Hybrid_Full.zip`; clean extraction.  
**Output:** v6.9.3 cash equity research and guarded paper-trading terminal.  
**Trading scope:** Indian listed **cash shares only**, intraday, swing, positional and research into longer-term compounders/multibagger *candidates*. Indices may be used only for context and benchmarks. **No derivatives execution, no real broker order submission.**

## Executive result

The v6.9.2 release reproduced its existing **246/246 Python regression suite** on clean extraction. The deeper audit identified an independent three-year financial-history ranker bug and an unsafe assumption that the broker read-only adapter would remain safe merely by denying known write routes. Both were corrected. The new build adds source-dated, operator-supplied NSE EQ token *candidate* reconciliation; an explicitly provisional cash T+1 projection; purged/embargoed chronological walk-forward calculations on supplied events; an unauthenticated L1 depth-based hypothetical partial-fill **scenario**; and an read-only MIS closeout risk monitor. None of these new views authorizes a paper fill or a real broker order.

**Final software verification:** **265/265 Python tests passed**, **23 Chromium DOM-to-FastAPI interactions** and **41 API requests** exercised in the isolated bridge without JavaScript exceptions, static references for **228/228 source ID-bearing controls**, and all shipped JavaScript syntax checks passed. Full Windows acceptance and authenticated quote/depth validation were **not performed**.

The new modules solve *software-integrity and research-methodology* parts of the five priorities; they **do not** complete external-data entitlement, true market-depth simulation, settlement settlement enforcement, PIT corporate filings for the full equity universe, or independent forward-paper evidence. This document deliberately does **not** call the release fully market-ready or free of future defects.

## A. Requirement arbitration across the three unmodified source reports

Retained source files in `reference_reports/` (byte-for-byte unchanged):

* **R1 — AI_Investing_Prompts_v3_Audited_Rebuilt 2.docx**: 22 structured research workflows, source/date evidence, separate statement basis, red-team/reversal checks, costs, position sizing, versioned rule changes, compliance and prompt-test harness.
* **R2 — Hybrid Audit of Quant Reports(1).docx**: consolidated v7 institutional synthesis; explicit formulas and M0–M11 architecture; six tracks A–F, PIT information discipline, sector-specific accounting, triple barrier, DSR/CSCV, portfolio/Oms checks and evidence gates.
* **R3 — Final_Research_Report(1).docx**: independent v7 cash-relevant engineering findings; synthetic T7 is not empirical alpha; dated source master, track-specific signal testing, adverse gaps, correct P&L costs, independent benchmarks, G0–G11 release validation.

The original docs are **requirements proposals and arithmetic checks**, not deployable code or independent evidence that the resulting strategy will make money. We retain their do's and don'ts, with these cash-only exclusions: options, OI/Greeks/expiry/strike selection, F&O MWPL and order routing, and any claim of probabilistic multibagger odds without measured data.

### Five-priority completion matrix

| User priority | v6.9.3 result | Classification and evidence | Still needed |
|---|---|---|---|
| 1. Authorized current NSE/BSE equity quote and identity coverage | Added explicit NSE EQ Angel public scrip-master JSON candidate importer, SHA-256 and source as-of, symbol/token conflict quarantine, ISIN check against bundled NSE EQ + 3,226 reference CSV, per-import history; no change to execution token map. Source read/authentication allowlist in broker adapter. | **Partial.** 19 new tests collectively cover new modules and endpoints, but an operator-supplied master is not an authenticated entitlement. | Trusted current NSE + BSE issuer/series/ISIN data, corporate actions, broker token audit, real subscribed quote access across the intended universe. |
| 2. Realistic paper partial fills, halts, MIS closing and T+1 | Explicit authenticated quote halt flags fail closed. Added L1 visible-size, spread and limit-cross hypothetical partial-fill diagnostic with no ledger mutation. Added intraday MIS closeout warning/overdue alert, no forced fill. Added delivery settlement *projection*, not settlement engine. | **Partial.** L1 scenario math, stop/target and cash-ledger base are tested, but real matcher remains full-fill LTP-based. | Authenticated L2/trades, queue/latency, partial-fill position and reserved-cash transitions, MIS forced close only with executable data, broker/clearing-confirmed settlement and corporate actions. |
| 3. Primary-source financial histories, industry accounting, dated events | Preserved immutable source-dated cash financial facts, Screener CSV and three-report forensic engine; fixed erroneous three-year consecutive FY validation. Master provenance improved. | **Partial.** Software handles source fields and exclusions; data are incomplete and may be operator-declared. | Exchange XBRL/PDF extraction, audited quarterly and annual releases, banking/NBFC insurer KPIs, QMJ, 5–10-year ranks, PEAD/filing/insider/concall timestamps and measured catalysts. |
| 4. PIT strategy evaluation and genuine forward-paper results | Added purged/embargoed chronological event folds with time-aware entry, matured training outcomes, fixed holdout withheld from reported returns; existing DSR/PBO/next-open barrier/benchmarks remain. | **Partial.** Real math on **supplied** records, no validated source or immutable model selection registry. | Non-survivor market archive, robust transaction-cost and rejected-signal datasets, preregistration, calibrated probabilities, multiple-regime and multiweek forward-paper observation. |
| 5. Exhaustive UI, settings/filter/state/restart test | Single `/pro` terminal preserved, new modules exposed via authenticated FastAPI and frontend handlers; static inventory checks and 23 real DOM interactions through TestClient. | **Partial.** No JS exceptions in those interactions. All source controls not individually exercised; Windows and live broker still untested. | Actual Windows 11 Chromium/Edge, all tabs/toggles/filter persistence, power loss/restart, market closed/halted/disconnected/reconnected states, 3,226 universe progressive scanning and latency benchmarks. |

## B. Confirmed bugs / logical gaps and corrections

| ID | Original problem or missing path | Correction and test evidence |
|---|---|---|
| F693-01 | `equity_research_pro.rank` rejected valid exactly-three-consecutive-year financial histories due to incorrect slice pairing; also risked accepting discontinuous years. | Fixed consecutive year evaluation. New tests prove three consecutive reports accepted, missing FY rejected. |
| F693-02 | Angel One low-level broker client denied named mutations but did not enforce an explicit known-good read/auth endpoint list. | `_request` now fails closed for unknown endpoints and direct order/position writes *before* network dispatch. Tests cover unknown mutation route. Real broker write remains disabled. |
| F693-03 | Broker connection read-only state could misdescribe adapter capability. | Session status now truthfully reports read-only. |
| F693-04 | Imported instrument/reference universe had no source-dated broker-token conflict/identity reconciliation view. | Added `cash_master_reconcile.py`, `/api/equity/master/import`, `/api/equity/master/coverage` with SHA-256, recorded source date, conflict quarantine, operator auth and no promotion into paper matching. |
| F693-05 | New coverage GET initially lacked privileged read protection. | Added the exact endpoint to sensitive-path authentication list and negative 401 test. |
| F693-06 | Historical test reports and strategy diagnostics did not expose a purged overlapping event walk-forward evaluation. | Added `cash_walkforward.py`, research endpoint, dashboard method, no future-outcome train contamination; negative input tests and research-only labels. |
| F693-07 | No explicit cash-depth partial-fill stress scenario. | Added L1 visible size, spread and limit-cross model as a **non-mutating** research diagnostic; no fake fills or mark changes. |
| F693-08 | No simple T+1 planning view. | Added provisional session-calendar cash-delivery projection; flags bank/clearing calendar as uncertified and never adjusts the funded balance. |
| F693-09 | Explicit broker tick halt flags lacked a dedicated no-fill path. | Reject `_trusted_feed` ticks with `isHalted` or recognized `tradingStatus` halted/suspended/closed values; tests. |
| F693-10 | Current intraday MIS holdings had no dedicated operator closeout visibility. | Added session-aware read-only closeout risk, open holdings/pending count and 15:00/15:15 IST warning escalation; no forced synthetic close; tests. |
| F693-11 | API, launcher, HTML and release checksums identified prior build. | Updated all to **v6.9.3**, and launcher checks precise `6.9.3-cash-equity-hybrid` build string to avoid opening an older local instance. |
| F693-12 | New UI panels needed actual handlers, error rendering and operator-token API access. | Added master/settlement/MIS panels and ten quant method choices, used `ap64AuthorizedFetch`, tested 23 DOM interactions and returned data through actual FastAPI routes. |

### Preexisting verified invariants retained

* Account capital is persisted and used as risk denominator; cash ledger cannot be silently rebuilt from unmatched fills.
* FIFO holdings and cash movements are reconciled for quantity, gross, fees, fill price and cash delta; corrupted accounts halt further fills and new exposures.
* NSE position symbol aliases do not create duplicate paper positions; overdue DAY orders expire and cannot be revived on amend.
* New cash orders only for pre-reviewed small NSE token map; no historical Yahoo/cached/CSV price used for new live-session paper fills.
* Local broker adapter and API reject any real order write, including position conversion and GTT mutations. Users may connect read-only market data if separately entitled.
* Scenario scores and quant diagnostics are not published as verified win probabilities or validated market alpha.

## C. Current strategy and filter assessment

| Track or filter | Strength | Limitation / required tuning |
|---|---|---|
| Intraday technical scan (VWAP/ORB/MTF/indicators) | Existing scanner and market-clock gating, with research signal tables | Requires genuine tick-to-bars, quote subscriptions, correct volume and bar-close semantics for hundreds/thousands of symbols; benchmark net slippage in active session. |
| Swing/BTST and positional cash | Technical + elementary annual financial/trend filters | Must preserve last known-at announcement; test trade-count, holding horizon, funding cost, corporate actions and survivorship. |
| Quality compounders | Forensic quality screens, source-dated financial observations | 3-year acceptance fixed; 5–10-year continuity, sector cohorts, moat/ROIC persistence and analyst falsifiers are incomplete. |
| Early growth / multibagger | Explicit sales/EPS/valuation/dilution scenario, labeled as research | 2x/3x/5x scenarios are arithmetic paths, *not probabilities*, and ignore unobserved delisting, dilution and survivor risk. |
| Value / turnaround | Separate candidate style, PAT/FCF/debt heuristics and DCF | Needs peak-cycle safeguards, balance-sheet repair indicators, debt maturity, related party and audit caveats. |
| Broker/cash eligibility | Fresh authenticated quotes + token+symbol gate, session rule, account heat and limits | Only 13 previous paper-token mappings; BSE quotes, ISIN effective dates, exchange notices and live feed coverage not certified. |
| DSR/PBO/triple barrier | Tested numerical formulations from supplied data; conservative adverse gaps | Outcome probability needs unique PIT event archive, embargo, independent baseline, calibrated scores and forward paper sampling; descriptive fixtures do not prove alpha. |

**Do not** copy synthetic win-rate or profit-factor claims from reports into the terminal. The source reports explicitly reject the 66.33% simulation as a market backtest. **Do not** transform user-supplied L1 into an actual fill or user-uploaded financials into exchange-certified filing facts. **Do** expose input provenance, as-of clocks, cohort eligibility, missing data and independent costs.

## D. Stock-universe integrity — reference is not eligibility

* CSV historical reference rows: **3,226**.
* Bundled (potentially old) NSE EQ `symbol + ISIN` matches: **2,065**.
* Other earlier-classified rows: 185 non-EQ series; 149 ISIN with differing symbol; 23 non-EQ by ISIN; 28 conflict; 776 with no bundled NSE match. These counts are **historical snapshot diagnostics** and cannot establish today's exchange status.
* **13** existing source-reviewed NSE paper-matching token references. Neither importing new public broker master data nor uploading a Screener.in export makes the other ~3,213 stocks paper executable.
* The new master reconciliation can label symbol/token candidates with dated source hashes, but until a **read-only authenticated quote entitlements** check and current NSE/BSE identity reconciliation pass, only the preexisting authenticated matcher remains eligible.

## E. End-to-end validation matrix

| Evidence | Outcome | What it does not certify |
|---|---|---|
| v6.9.2 clean-extracted baseline | 246/246 Python tests passed | Missed FY slice error and broker allowlist gap |
| v6.9.3 complete suite | **265/265 passed** | No real exchange quote/depth or strategy-profitability verification |
| New focused tests | **19/19 passed**, master source/conflicts/auth, no token promotion, calendar, walkforward, best-bid/ask scenario, halts, 3-year ranking, low-level broker locks, MIS closeout | Uses fixtures and isolated SQLite |
| Chromium DOM↔FastAPI bridge | **23 UI interactions**, **41 API calls**, **0 JS exceptions**; cash account/performance, universe filter, import coverage, T+1, MIS and 10 quant methods | Browser bridge routes via TestClient; no real Windows GUI, file-selector upload or live broker |
| Static HTML controls | **311 source controls**, **228 ID-bearing / 228 source-referenced**, **83 without IDs**; runtime contains **461** controls incl. dynamically generated | Reference presence is not click/input/persistence certification |
| JS syntax | All shipped `static/*.js` checked | Not full browser state acceptance |
| Packaging | Manifest hashes, ZIP archive, three unchanged original DOCX reports, clean extraction and repeat suite | No operational DB, exchange feed certification or autonomous trading |

## F. What remains genuinely incomplete (not hidden)

1. **P0 Quote and company coverage:** no signed/current NSE+BSE 3,226-issuer coverage, no full broker read-only entitlement proof, no complete sector and equity volume history. Offline container cannot authenticate subscriptions. Import is candidate research only.
2. **P0 Exchange-like simulated fills:** existing paper matcher is full-quantity LTP crossing rather than authenticated L2 price/time priority and partial fills. L1 diagnostic is separate by design. Full auto closeout, short-sale MIS and contract-note settlement are missing. Current T+1 projection is not a cash availability ledger.
3. **P1 Corporate financial research:** no comprehensive point-in-time NSE/BSE filing/quarterly/XBRL archive for every issuer, no verified sector-wide forensic comparison or properly measured PEAD/insider/concall pipeline.
4. **P1 Statistical proof:** a purged computation now exists, but it consumes supplied records rather than independently curated unlabeled history and does not provide an irrevocable preregistered holdout, event-level calibration or multiweek forward-paper profits.
5. **P2 Complete frontend state acceptance:** the real DOM/JS tests cover 23 operations only; desktop controls, toggles, all persistence and disconnected/reconnected broker states have not been fully certified. There is no Windows GUI automated test harness in this Linux container.

## G. Release classification

**v6.9.3: improved, reproducibly software-tested Indian cash-equity research terminal with an audited, funded but non-exchange-identical paper account; NO real broker orders.** Research and system integrity have improved; 3,226-stock live scanning, full financial history, all UI toggles, real market depth, calibrated win probabilities, forward profitability and live OMS certification are **not claimed**.

The source ZIP, tests and this report are provided so additional fixes can be independently reproduced. Do not merge operational account databases from older releases without a backup and an explicit migration audit.
