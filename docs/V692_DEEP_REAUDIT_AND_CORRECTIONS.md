# AlphaPulse Quant v6.9.2 — Independent second-pass source, accounting, integration & release audit

**Date:** 11 November 2026. **Application boundary:** NSE/BSE Indian **equity cash** research, intraday/swing/positional/multibagger research scenarios, and local funded paper simulation. No derivatives and **no real broker order submissions**. This report was prepared by inspecting and testing the **shipped v6.9.1 archive**, not accepting earlier release claims as sufficient evidence.

## 1. Evidence reviewed and baseline reproduced

- `AlphaPulse_Quant_v6_9_1_Cash_Equity_Hybrid_Full.zip`, including the application, source files, read-only broker adapters, paper OMS, financial/PIT modules, 3,226-row historical universe, HTML/JS and all bundled tests.
- The three unchanged source reports in `reference_reports/`: `Hybrid Audit of Quant Reports(1).docx`, `AI_Investing_Prompts_v3_Audited_Rebuilt 2.docx`, `Final_Research_Report(1).docx`. They define analytical and engineering **design goals**, not demonstrated profitable strategies.
- The earlier v6.9.0 and v6.9.1 integration/release audit notes and comparison findings embedded in `docs/`.
- Clean-extraction baseline: **235/235 Python tests passed** before any v6.9.2 code changes. This establishes only the prior automated test suite's coverage.

## 2. Confirmed new defects and exact repairs

| Priority | Finding in v6.9.1 | Correction in v6.9.2 | Evidence |
|---|---|---|---|
| **P0** | A cash movement could have altered `cash_delta_inr`, `gross_inr`, quantity, price or fee and still receive a green cash-integrity state if a fill row was present. Its cash-balance equation recomputed from the same potentially altered data, so it was not independently probative. | Recompute gross, directional cash delta and fee expectations from fill events, compare all movement identifiers/quantities/price/fee and reject unbalanced/non-finite records; new `FILL_CASH_ECONOMICS_MISMATCH` details. | Five parameterized corruption tests; all block new paper entries. |
| **P0** | `RELIANCE` and `RELIANCE-EQ` could be separate portfolio position keys. The former integrity map silently overwrote rather than summed canonical alias quantities. | Canonical NSE symbols on **new** paper tickets, aggregate and detect duplicate aliases in older holdings, expose alias details and fail closed for opening positions until identity is reconciled. | Canonical idempotency + duplicate-alias + legacy-position regression tests. |
| **P1** | Normalizing newly issued orders risked making a historical `-EQ` holding impossible to close. | Close-only paper exits preserve the exact persisted legacy position key; protection can resolve a unique legacy alias, and rejects ambiguous duplicates. | Old-alias close-only acceptance regression. |
| **P1** | An older `PAPER_PENDING` DAY order could be modified after the IST session boundary without immediately persisting its expiry. | Persist expiry at amendment entry; reject expired paper orders with HTTP 409. A new current-session order is required. | Backdated DAY-order amendment test. |
| **P1** | Dashboard only said the cash ledger failed without identifying which movements or aliases were inconsistent, and could retain a stale green state after a failed fetch. | Added readonly details of failed movement checks, duplicate symbol aliases and holding/lot mismatches; connection failure visibly resets the status to UNVERIFIED. | DOM/API path and frontend-source regressions. |
| **P2** | Current release version was still v6.9.1 in launcher, exact-build probe, API health, HTML title and tests. | Synchronized the v6.9.2 release identity, test expectations and new release checksum verifier; retained prior-version reports as archive history. | Full regression, browser-bridge, fresh-ZIP manifest verification. |

**Important safety:** These corrections do not make old broker fills authentic, upgrade the quote feed, create market depth, or remove paper execution disclaimers. Corruption detection blocks new hypothetical fills; a closed-position risk-reducing cancellation remains possible even when cash integrity is blocked.

## 3. Consolidated three-report requirements — cash-only status

The reports disagree on several thresholds and contain synthetic numerical demonstrations that are *not market evidence*. The correct engineering choice is to implement source/provenance and statistical validation rules, **not to copy synthetic win-rate targets or constant return multipliers**. The original reports remain unchanged.

| Requirement group | Required do's and don'ts | v6.9.2 assessment |
|---|---|---|
| **Source provenance / PIT identity (M0–M4)** | Authoritative ISIN/exchange/series; as-known timestamps; revisions/corporate actions; avoid survivor bias; no fabricated current prices. | **Partial:** 3,226-row reference coverage, snapshot discrepancies, source-dated fact/version imports and conflict checks. **Not certified:** up-to-date official listings, full corporate-action histories, current quote rights for 3,226 securities. |
| **Five cash-only research tracks** | Quality compounders, early growth/multibagger, turnaround/value, swing and intraday; independent cohorts/horizons; no universal accounting blacklist. | **Partial:** heuristic quality/growth/value ranking, scenario calculations and technical screening. Track-specific market outcome labels and PIT fundamentals are not comprehensively implemented. |
| **Financial forensics** | Sector-specific Piotroski/Beneish/QMJ, cash conversion, pledges, related-party and auditor changes, financial sector exceptions. | **Partial:** defined-input Piotroski/Beneish with missing-data and financial-sector limits. Full QMJ, banks/NBFC/insurance factors and primary-source governance chronology still missing. |
| **Valuation / multibaggers** | DCF and reverse DCF with independent assumptions; show dilution, source quality and 2x/3x/5x scenarios, never calibrated odds without data. | **Partial:** DCF/reverse DCF and arithmetic multibagger scenarios. No validated prediction of 2x/3x/5x returns or automatically reconciled exchange filings. |
| **Event detection & macro** | Earnings/publication-time PEAD, order wins, guidance/insider/promoter events, sector leadership and dated macro inputs. | **Partial:** event and macro overlays. Dedicated time-aligned audited PEAD/insider/filing extraction and empirical alpha tests missing. |
| **Quant model honesty** | Triple-barrier next-executable price, ambiguity, DSR, CSCV/PBO, Wilson net-cost cap, CUSUM, independent benchmarks, purged OOS and calibration. | **Partial:** eight separately exposed **data-gated research** methods pass numerical software tests. No measured historical win-rate calibration, full purged OOS, untouched holdout or validated market alpha. |
| **Funded cash paper account** | BUY/sell-held limits, paper cash, reservation, controls, FIFO fees, P&L, NAV, immutable audit and fail-closed reconciler. | **Implemented for supported software scenarios:** these paths are present and newly hardened against altered cash movements and duplicate identities. **Not exchange-equivalent:** no real order execution, L2 fills, partial fills or final T+1/corporate-action accounting. |
| **One terminal and UI/backend contracts** | Single dashboard; meaningful controls, persistent settings and truthfully measured source/readiness state. | **Partial:** integrated `/pro`, source-referenced controls and 18 tested DOM↔FastAPI interactions. Remaining interactive controls and Windows GUI acceptance are **not all certified**. |
| **Cash-only execution and risk** | No F&O/Greeks/order routing; only permitted exchange cash symbols; no unverified market/order permissions. | Real broker writes remain locked; selected historical endpoints still return 410/423. Only **13** reviewed NSE paper tick mappings; no validated multi-provider cash OMS. |

### Deliberate exclusions

No futures/options strategy, F&O MWPL/ban calculation, expiry/lot/Greeks, option exercise tax or real broker market/stop orders are implemented. These were excluded as requested, not omitted by mistake. The mathematical research engines may use user-supplied cash equity observations, but never turn those into current broker prices or paper fills.

## 4. Tested facts about the 3,226-row universe

The historical reference CSV holds **3,226** rows. Comparison against the bundled, *not certified current*, NSE snapshot yielded: **2,065** matching NSE EQ symbols+ISIN, **185** matching non-EQ series, **149** changed/unknown symbol but matching ISIN, **23** non-EQ by ISIN, **28** symbol/ISIN conflicts and **776** unmatched. These counts are historical snapshot diagnostics only; they are **not** claims of exchange listing, verified fundamentals, eligible screener signals or live trading entitlement. There are only **13** source-reviewed NSE cash tokens in the preexisting paper matcher. A complete current NSE/BSE master, authorized broker quote feed and instrument-level empirical evidence remain unavailable.

## 5. Software verification / numerical boundaries

| Check | Evidence and outcome | Limit |
|---|---|---|
| Original distributed v6.9.1 | Fresh-extraction `pytest -q`: **235 passed** | Old coverage did not test cash-row economics or alias positions. |
| Rebuilt v6.9.2 | `pytest -q`: **246 passed** (235 previous + 11 new regression cases). | Unit/integration software fixtures, not real market outcomes. |
| Financial and OMS negative paths | Tampered gross/fee/cash/price/quantity all reported as failed integrity and rejected opening BUY; alias duplicate and stale DAY amend rejected; legacy alias close preserved. | Synthetic corruption cases in isolated SQLite. |
| Frontend event/API bridge | Chromium ran the real HTML/JS against isolated FastAPI TestClient through a test-network adapter: **18 tested interactions**, 8 separate quant methods, universe search control, **33 API calls**, no JS exceptions. | Browser direct local-server navigation blocked by environment; this is NOT Windows GUI proof or live-feed validation. |
| Static frontend audit | 305 static controls: 223 ID-bearing controls have source references; 82 no IDs, of which 8 are `type=submit` buttons inside named forms. Runtime DOM also contains 455 input/button/select/textarea elements. | A source reference alone never proves a real click handler, persistence or complete control functionality. |
| JS syntax & operator auth | `node --check` on all JS and node operator dialog simulator; PASS. | Not a full desktop login test. |
| Market and broker safety | All real broker-write routes remain forbidden by API and Angel adapter barriers. Paper filling requires fresh authenticated broker ticks, not Yahoo/cache/CSV. | Actual broker authentication, quotes, depth, session fills and reconnects not tested here. |
| Release archive | SHA-256 source manifest, archived report hash comparison, clean extraction plus suite rerun. | Offline packaging and regression only. |

## 6. Priority remaining gaps — do not certify as done

1. **P0 external market data:** authorized current NSE/BSE full instrument master (ISIN, series, exchange, token, compliance eligibility), corporate actions and realistic continuous cash quote coverage. Cannot infer from a 3,226-row reference list, a stale NSE snapshot or Screener.in exports.
2. **P0 execution realism:** a depth/size/spread and latency-based partial-fill simulator; exchange halts/price bands; separately governed intraday short and mandatory closeout; settlement/DP and corporate-action adjustments. The existing last-price, full-quantity paper matching remains a simplified hypothesis.
3. **P1 fundamentals:** audited point-in-time quarterly/annual histories across each eligible company; sector-specific financial rules and independent PEAD/filing/insider detection.
4. **P1 quant proof:** genuine backtests on unselected PIT history, purged walk-forward/holdout, independent benchmarks and forward paper measurements net of fill/fee stress; calibrate outcome odds only after the evidence exists.
5. **P2 UI:** exhaustive multi-state event, filter, toggle, persistence and restart testing in actual Windows 11; broker connected/disconnected/reconnected tests and latency evidence.

**Release classification:** v6.9.2 is a hardened, source-reproducible cash-equity research and **limited paper-trading** application. It is not a complete 3,226-stock live-market-scanning or exchange-equivalent fill simulator. No fixed win rate, zero-bug assurance or production readiness is claimed.
