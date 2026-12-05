# AlphaPulse Quant v7.2.4 — Independent Re-Audit, Backtest Integrity & Corrections

**Scope:** Distributed AlphaPulse Quant v7.2.3 cash-equity-only Windows ZIP; no derivatives and no real broker orders. **Audit date:** 12 November 2026. **Source of truth:** executable code and bundled historical database. Synthetic unit-test fixtures are used solely for falsification and regression, not as performance evidence.

## 1. Baseline and implementation verification

- Baseline from the exact v7.2.3 ZIP: **332/332 Python tests passed** on a clean extraction.
- v7.2.4: **340/340 Python tests passed** (one combined pytest process, plugin autoload disabled), including **8 new negative-control tests**.
- UI bridge: **32 real frontend interactions / 55 isolated FastAPI calls; 0 JavaScript page exceptions**. This is not all-controls Windows desktop acceptance and not an authenticated broker session.
- Live broker order execution is still disabled; no research OHLCV/CSV can be used to simulate an exchange fill.

## 2. Reproduced issues and changes

| ID | Severity | Defect / misleading assumption in v7.2.3 | v7.2.4 remediation | Test |
|---|---|---|---|---|
| B01 | **High** | 15-minute study calculates returns from the **signal bar close**, although the label is known only when the candle closes | Entry is **next 15-minute bar OPEN**; exit is the later same-session bar CLOSE; unavailable entry/exit bars are not filled | `test_intraday_next_open_not_same_bar_close_and_no_overnight_fills` |
| B02 | High | Intraday study can use the last **in-progress candle** as a realized outcome when fetched during a session | Current incomplete bar is dropped using actual IST request timestamp and interval; study returns its assumptions explicitly | `test_intraday_study_excludes_incomplete_last_candle` |
| B03 | High | For a **held** position, if the session opens above the take-profit but trades below the stop intraday, backtest checked the stop first and falsely assigned a stop loss | Observed opening gap crosses an existing target **before** intrabar high/low ambiguity; gap-stop still handled conservatively | `test_target_crossed_at_open_precedes_intrabar_stop_for_held_position` |
| B04 | High | The older single-stock backtest helper could assume an entry then stop when a next-day OHLC low may have happened **before** the trigger-high | Ambiguous low-before-trigger next-day bars are rejected, not turned into synthetic fill chronology | `test_ambiguous_intrabar_trigger_before_stop_is_never_assumed` |
| B05 | High | Full portfolio NAV uses last-observed price during missing holding bars without clearly communicating interim-stale valuation | Expose exact `unverified_nav_dates`, `nav_mark_coverage_complete`, and prominent `PARTIAL_LAST_OBSERVED_PRICE_CARRY_FORWARD` statistical/UI warning | `test_unobserved_middle_position_candle_is_exposed_in_portfolio_nav` |
| B06 | High | An incomplete benchmark can be silently forward-filled into an apparently genuine benchmark curve and excess CAGR | An incomplete/nonpositive benchmark is labeled `INCOMPLETE_UNADJUSTED_BENCHMARK_DO_NOT_FORWARD_FILL` and omitted from benchmark metrics/curve | `test_no_uncorrected_bootstrap_claims_certified_alpha_or_benchmark_fills` |
| B07 | Medium | `edge_significant` can be true based on a small, **unadjusted IID trade-bootstrap CI**, which is not independent alpha evidence | `edge_significant=None`; preserve the numeric fact as `iid_bootstrap_lower_positive`, and state explicitly it is not calibrated or independently validated | Same test plus frontend check |
| B08 | **High** | Research parameter conversion silently replaces explicit **zero** with a default (`risk_pct=0` becomes 0.75%); negative slippage can produce better-than-executable prices | Validate all risk/position/holding/cost parameters as finite, bounded inputs; reject zero/impossible settings rather than silently defaulting; no negative slippage | `test_negative_or_nonfinite_slippage_and_impossible_capital_are_rejected` |
| B09 | Medium | Intraday scanner UI substitutes a plausible `1.0x` relative-volume figure for missing volume, and colorizes unadjusted t-statistics like validated alpha | Missing RVOL displays `--`; exploratory t-statistics render neutrally, UI describes gross next-open to later-close convention | UI syntax / DOM bridge |
| B10 | Low | Release startup can attach to a different older backend version on the same port | v7.2.4 exact build ID coordinated across health endpoint, launcher, HTML, checksums and release tests | Release/version tests |

**Intentional scope:** The existing funded cash paper-order ledger, broker quote verification, chart identity handling and kill switch are retained. This release does not pretend to add real order-book partial fills or 3,226 live instrument feeds.

## 3. Historical-data and reproducible backtest evidence

The ZIP's **unverified** historical cache consists of approximately 38,003 intraday bars at 5m/15m/30m, last dated **4 November 2026**. It does not contain the daily/weekly point-in-time price archive needed to backtest Stage-2/VCP, EMA20/50 swing, positional or multibagger strategies. The reference universe's 3,226 rows are not exchange certification or a live quotation entitlement.

The `tools/cache_orb_diagnostic.py` historical-only 15m first-hour opening-range example uses *five* cached equity names, **182** trade-like observations, next-bar entry and conservative stop-first ambiguous outcomes. Its arithmetic is rerunnable; the source feed is **not independently exchange-tape authenticated**. It is **not** the AlphaPulse VCP/Stage-2 engine or a filled paper portfolio.

| Historical-cache diagnostic | Result |
|---|---:|
| Observations | 182 |
| Net win fraction with a **hypothetical** 25 bps round-trip drag | 40.66% |
| Mean gross signal return | +0.1434% |
| Mean net return with 10 bps drag | +0.0434% |
| Mean net return with 25 bps drag | **−0.1066%** |
| Mean net return with 40 bps drag | −0.2566% |
| Early chronological 106 observations, 25 bps | −0.2067% |
| Later chronological 76 observations, 25 bps | +0.0329% |

**No profitability/accuracy conclusion follows.** Costs are scenarios, not contract notes; labels are exploratory and not multiple-test adjusted. The later positive mean is small and unverified. Reported `t_clustered` values from the 15-minute signal study are **in-sample diagnostics** and are explicitly not independent probability forecasts.

## 4. Full-system subsystem assessment

| Module | Tested software capability | Unresolved certification gap |
|---|---|---|
| Cash-only instrument master | 3,226 historical references, identity checks and source-dated imports | Only 2,065 NSE EQ ISIN/symbol matches in the bundled snapshot, 13 fixed paper token mappings, some duplicate ticker keys; no full current exchange/broker entitlement |
| Stage-2, VCP and pocket pivot | Structural and proxy signal formulas with optional strict research filters | Multi-year PIT daily/weekly history, broker-authenticated breadth, true Indian-market net-OOS evidence |
| Intraday / QuantFund | Existing actual closed 15m detector and standalone genuine 1W+1D+15m supplied-data lab; **next-open** study corrected | Full-universe automatic 3-TF streaming, independent after-cost validation, tick-level execution |
| FPI/FII/DII / catalysts | Read-only source-dated overlays, unverified/inferred states separated | Complete exchange/filing provenance and independently established stock-specific beneficial ownership flow |
| Charting | Canonical identity/timeframe and missing-data gates | Each of 3,226 stocks and every advertised timeframe is **not** confirmed chart-ready |
| Paper orders and ledger | Funded long cash BUY/sell-held, FIFO, cash reservations, fee estimates, account-integrity readback | Exchange-grade L2 queue matching, partial fills, genuine stop acknowledgement, delivery/corporate-action reconciliation |
| Portfolio backtesting | Daily event engine, source-bar masks, next-session entry, cost model, disjoint IS/OOS windows, missing-final-price fail closed | Today's-universe survivorship, incomplete PIT financials, real fill/slippage capture, multiple-comparison-corrected calibration |
| Frontend | 32 DOM/API interactions through local TestClient; relevant JS syntax checks | Exhaustive click/persistence/restart/Windows browser and authenticated live-data test absent |

## 5. Exchange data constraints

NSE's 2026 equities holiday calendar lists **10 November 2026** as a cash-market holiday and states the regular trading session is **09:15–15:30 IST**, subject to special sessions. NSE Clearing describes **T+1 / selected T+0** settlement, excluding intervening exchange and banking holidays. The 2026 tax circular confirms delivery-equity STT remains **0.1% on both purchase and sale**. These are external exchange references, not validations of a broker-specific full cost schedule.

Official references:
- NSE equities holidays and market hours: https://www.nseindia.com/resources/exchange-communication-holidays
- NSE Clearing settlement: https://www.nseindia.com/static/products-services/equity-market-settlement-cycle
- NSE STT and transaction levies: https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies

## 6. Explicit remaining priorities

1. Obtain authorized, effective-dated NSE/BSE instrument and corporate-action histories plus complete broker quote entitlements, with actual readiness counts instead of inferred 3,226 live coverage.
2. Collect multi-year point-in-time adjusted daily/weekly bars and authenticated intraday ticks for delisted/current constituents; preserve revisions and missing values.
3. Build production-equivalent *paper* L1/L2-aware partial fills, amend/cancel race control, restart reconciliation, independent stops, intraday lifecycle and tax/settlement ledgers. Never enable real broker order routing through the research pipeline.
4. Backtest each horizon with non-overlapping event labels, strict next-trade execution, purged walk-forward, untouched OOS, independent benchmarks, recorded accepted/rejected signals and net-after-cost sensitivity.
5. Exhaustively test every frontend setting/filter/alert/panel on Windows 11, including browser restarts, authentication errors, disconnected brokers and stale quotes.

**Final classification:** **v7.2.4 is a more logically conservative research/backtest and guarded-paper build than v7.2.3.** The defects in the correction ledger have passing automated tests; that does not certify all historical signals or identify a statistically profitable trading strategy. No real broker orders are permitted.
