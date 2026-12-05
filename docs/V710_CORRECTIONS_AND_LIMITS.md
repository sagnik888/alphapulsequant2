# AlphaPulse Quant v7.1.0 — Cash Equity Pro Hybrid
## Source-code correction, frontend/backend wiring and retest report

**Release scope:** NSE/BSE cash-equity research and guarded funded PAPER trading only. No derivatives execution, no real broker order submission. Built from the uploaded v7.0.0 unified cash-equity application, guided by the independent second-pass v7.0 audit and its three retained research specifications. This report distinguishes **tested software behavior** from **unverified market inputs/strategy performance**.

## Audit-to-fix traceability

| Audit | v7.0 issue reproduced | v7.1 implementation | Acceptance evidence |
|---|---|---|---|
| F01 | A bank can receive a generic nonfinancial quality score | Five-track A/B/C ranking now requires an independently recorded source-dated sector in `cash_filing_facts`, checked with declared publication/receipt times. Unknown/mismatched financial sectors abstain; BANK/NBFC/INSURER/REIT/INVIT never receive industrial grades. Existing Piotroski/Beneish sector protections retained. | Bank, industrial and missing-sector fixtures; `INSUFFICIENT_SECTOR_DATA`, `FINANCIAL_SECTOR_SPECIALIST_REQUIRED` |
| F02 | An earlier-session MIS holding may appear normal next morning | `cash_intraday_risk` reconstructs surviving intraday FIFO buy lots from cash movements, compares their IST session dates, and declares `MIS_OVERNIGHT_BREACH` even if position `updated` changed later. Old/unknown pending MIS orders are listed separately. No imaginary forced fill. | Prior-session remaining-lot test at 10:30 IST, same-session negative control |
| F03 | Unified cost scenario NSE levy differs from paper ledger | `cash_fee_schedule.py` is the single effective-dated scenario charge calculator. `cash_equity.fees` and `cash_unified_v70.cost_scenario` invoke exactly the same calculation for each BUY/SELL leg, including rounding, schedule ID and optional scenario-only overrides. Each new paper fill's existing JSON fee record includes schedule metadata. | Delivery/CNC/MIS and NSE/BSE parity assertions for every fee component; override isolation |
| F04 | Misleading benchmark excess-return label | API research key renamed `strategy_excess_total_return_pct_vs_benchmark` (strategy minus benchmark, same units); legacy inverted key removed. | 30-observation independent-series direction test |
| F05 | Years-old market observations produce apparently current regimes | Five-state regime input now accepts `CURRENT` or `HISTORICAL_REPLAY` purpose with `max_age_minutes`. Stale CURRENT observations return `STALE_FOR_CURRENT_DECISION`, no live state/multiplier. Explicit replay keeps scenario outputs separate from trading decisions. | Stale and replay tests, no automatic change to paper risk |
| F06 | D swing and E intraday five-track rows permanently empty | Internal completed `scan`/`intraday` jobs now publish a read-only, in-memory source-annotated event contract. D requires actual source, valid dated completed price, triggered graded setup and trading-plan readiness. E additionally requires Angel One/Upstox provider identity, broker-sourced completed bar, cash-session gate and recency. Missing or expired events abstain. Research is never order permission. | Source-accept/reject, stale-data, synthetic reject, broker-vs-Yahoo, and completed job integration tests |
| F07 | Re-running UI inventory silently changes a source file in the release manifest | UI inventory tool is read-only by default; intentional `--write` creates versioned `docs/V710_FRONTEND_CONTROL_INVENTORY.json`. Release checksum manifest generated only after deliberate inventory write. | SHA-256 before/after default inventory run |

### Additional gap corrected
The annual-data ranker's old 500-result cap could conceal eligible companies when the 3,226-company reference universe was used. The internal calculation now examines up to 3,226 dated issuer records **when those financial records actually exist**. API presentation remains limited/paginated for responsiveness. This does **not** create 3,226 verified filings, tokens, quotes or stock recommendations.

## Code-level integration paths

- Research track API: `GET /api/equity/unified/tracks` → `cash_unified_v70.five_track_research` → source-dated `equity_research_pro.rank` plus `cash_fundamental_labs.select_asof` sector eligibility; D/E are obtained from `cash_signal_contract.snapshot`, never from caller-submitted fabricated candidates.
- Scanner event path: completed background `scan`/`intra` jobs in `api._task` → internal `cash_signal_contract.capture` → five-track read-only response. Canceled/failed jobs are not published; no file import or research endpoint can inject these events.
- Intraday provider lineage: `swingscreener.data.Chain.fetch_intraday` records provider per symbol → `swingscreener.service.intraday` reports that identity. Yahoo/public/delayed bars never become *current* E intraday candidates.
- Paper risk and fees: authenticated paper-order API retains the v6.9.3 authoritative cash ledger, FIFO, stop/position checks, and broker-write locks. New fee estimates share `cash_fee_schedule.py`. Pure research endpoints do not mutate orders, account funding, fills, or positions.
- Presentation: `static/cash-unified-v70.js` (legacy filename retained for existing HTML references) reports source eligibility/exclusion and scanner lineage, rather than silently displaying empty or default grades.

## Verification evidence

- Original v7.0.0 baseline: 286 reported regression tests in the independent prior audit.
- v7.1.0 code: **301 collected tests** across 20 test modules. The **complete combined suite passed 301/301 tests in 55.66 seconds** with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`; a prior run with the container's extra third-party pytest plugins enabled stalled in the legacy audit-chain test. All 20 files had also passed in isolated processes (299/299 prior to the final two test additions). Both results are software evidence, not live-market validation.
- UI: `tools/v710_dom_bridge.py` ran the actual frontend scripts against an isolated FastAPI test client: **32 interactions, 55 API calls, zero reported JS exceptions**, including cash account/integrity views, quant diagnostics and unified scenarios. This is not a full real Windows acceptance test.
- Static UI inventory: 318 source-HTML controls, 235 with IDs and 235 referenced in scripts, 83 without IDs (9 without inline or data-action). Source mention is not proof of functional wiring for each individual toggle.
- All 11 shipped JavaScript files pass Node syntax validation; compileall of Python sources passed.

## Remaining limitations (do not mark complete)

1. **3,226-stock coverage is a historical reference universe.** Only 2,065 previously matched NSE EQ symbol + ISIN in the bundled static snapshot and only 13 existing paper-match tokens were code-reviewed. Authorized current NSE/BSE security, token and live quote feeds are still required for broader readiness.
2. **No exchange-equivalent paper fills.** The simulator does not yet perform genuine L1/L2 queue-aware partial fills, broker-native stop acknowledgments, clearing-certified settlement, forced MIS liquidation or complete slippage/latency calibration. The new MIS screen alerts but sends no order.
3. **Research models are incomplete for financial sectors.** Banks/NBFCs, insurers, trusts need independently sourced sector metrics and specialist valuation models; v7.1 conservatively abstains instead of applying wrong nonfinancial scores.
4. **No verified trading edge.** The fundamental source timestamps remain operator declared, PEAD/forensic models are research tools, and DSR/PBO/triple-barrier scenarios are not sufficient evidence of out-of-sample profitability or multibagger probabilities.
5. **Incomplete full UI acceptance.** The 32 successful interactions do not certify all 318 source controls, persistent settings after restart, real broker error handling, or every Windows 11 launch environment.
6. **Effective-dated fees remain estimates.** The unified fee assumptions are *not* an authenticated current broker contract note or a complete personal-tax calculator. Users should reconcile broker charges against their notes and official effective-date changes.
7. **Risk monitoring remains read-only.** The closeout monitor correctly flags overnight MIS exposure but an independently scheduled position watchdog and broker/clearing statements are not yet certified.

## Operator instructions

Extract the ZIP into a **new** folder and run `start.bat` on Windows 11 with Python 3.11+. The launcher validates exact `7.1.0-unified-cash-equity-hybrid` backend health on `127.0.0.1:6080` and refuses to open another installed build on an already-occupied port. Back up any previous operational paper-account DB independently; do not overwrite it during extraction. No broker passwords/operator tokens/real trading database are shipped. All live broker order writes remain disabled.

**Verdict:** This is a materially corrected and retested v7.1 *cash-only research and guarded paper application*, not an all-3,226-stock authenticated live-data platform and not certified for real-money automated execution. No guaranteed win rate, zero-defect claim or trading profitability claim is justified by these tests.
