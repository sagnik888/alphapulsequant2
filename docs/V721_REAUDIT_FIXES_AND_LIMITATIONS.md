# AlphaPulse Quant v7.2.1 — Independent Source/Strategy/Chart Re-audit

**Date:** 11 November 2026. **Scope:** NSE/BSE cash-equity-only research and funded *paper* simulation. **Base:** exact v7.2 distributed ZIP. **Release:** v7.2.1 Source Integrity Patch. This is not a certified live-money trading system and does not submit broker orders.

## Audit outcome and evidence

The previous v7.2 source already addressed the major v7.1 strategy-pipeline audit issues, including fictional intraday-study fallback results, missing Nifty benchmark rel-strength defaults, source-date checks for completed 15-minute research bars, and the CASH BUY/SELL/HOLD/AVOID research column. A repeat code and negative-control review found **additional gaps in older chart routes, cached Pine scan freshness and event-safe BUY labeling**.

### New v7.2.1 changes

| ID | Existing gap and risk | Change | Evidence / status |
|---|---|---|---|
| R01 / High | Unknown numeric chart token could fall back to **RELIANCE** in the legacy resolver | Unknown tokens now return 404; known token conflicting with supplied symbol returns 409 | Automated negative controls, legacy history and S1/S2 API tests |
| R02 / High | Older `/api/chart/{key}` and `/api/bars/{symbol}` did not apply the newer identity validator | Both enforce registered reference identity and reject cross-ISIN ambiguity; legacy daily chart returns source/identity metadata | API 404 and 409 regression tests |
| R03 / High | Pine universe scan considered last-bar signals fresh even when the entire dataset was historical | `is_fresh` requires both a recent signal index **and** a nonstale underlying bar source. Exposes `bar_data_stale`, `bar_data_asof`, `source_age_seconds`, and `market_readiness` | Fixture with last-bar signal on 4 Nov classified stale as of 11 Nov; suite test |
| R04 / High | Event-risk gate for research `BUY SETUP` required `eventDays` to be non-null, even 0 (earnings today) | Requires numeric finite `event_days > 14`; invalid/unknown/near-term event produces WAIT/WATCH | Seven event-distance and malformed-data tests |
| R05 / High | Local reference search returned symbol strings in `symboltoken` and `instrumenttype='EQ'` as though broker-verified | Local candidates now have no broker token and are identified as `REFERENCE_EQ_UNVERIFIED`, `broker_token_verified=false`, `paper_ready=false`. Respects NSE/BSE selection | Source/permission and exchange-specific search tests |
| R06 / Medium | `/api/history` and cached S1/S2 observations could be mistaken for paper-fill-ready current quotes | Historical responses include actual `last_bar_time`, `data_state` and `paper_fill_eligible=false`; S1/S2 output declares historical research-only usage | FastAPI tests with actual included historical cache |
| R07 / Medium | Release indicators needed consistency | Versioned frontend, FastAPI, Windows launcher, health-check helper and manifest to v7.2.1 | Release identity and checksum checks |

**Compatibility:** The generic Pine scan API keeps its legacy `status='ok'`; this does *not* mean live signal quality. Operational classification is in `market_readiness`, and each hit's `is_fresh`/`bar_data_stale`. One prior test was changed to reject a non-reference synthetic test symbol on the legacy chart route, consistent with the stronger identity contract; it was not deleted.

## Re-tested existing v7.2 corrections

The base system retains the earlier protections: no fictional intraday edge fallback; no fake positive RS when Nifty benchmark is missing; correct description of QuantFund daily-short-term proxy instead of 15-minute confluence; FPI confirmation requires source/delivery conditions; uncertain FII/DII participant classification remains inferred; `UNKNOWN` market regime on absent benchmark; `NO DATA` and source-gated research actions; chart 404/409/422 and stale-data metadata; fail-closed paper ownership status; cash-ledger reconciliation and real-broker order lockdown.

### What a green test does NOT establish

- **3,226 rows are a reference catalog, not 3,226 current, verified NSE/BSE streaming securities.** There are 3,219 unique primary keys and seven duplicate keys in the shipped CSV. The prior fixed paper-quote matching map covered only 13 NSE identifiers; no entitlement-certified 3,226-stock data feed was supplied.
- The 1W/1D/15m QuantFund score remains a **daily proxy**, not independently calculated, timestamp-aligned 15m confluence.
- Full multi-pivot VCP detection, truly independently verified FPI/DII company-level attribution, real order-book partial fills, exchange-accurate T+1 settlement and complete sector-specific financial histories are still incomplete.
- Existing strategy weights/grade thresholds and 0–100 scores are **heuristics**, not calibrated win probabilities or demonstrated after-cost positive alpha. A forward-paper trial and untouched, point-in-time, purged OOS tests remain necessary.
- The browser acceptance is a **DOM/FastAPI bridge** in isolated offline mode. It does not certify every Windows setting, all ~3,226 chart instruments, fresh broker streaming, actual queued order-book fills or GUI restart persistence.
- The full pytest suite occasionally **lingers after printing its pass summary**. Assertions passed; this exit/teardown issue remains an operational-test concern and is not incorrectly represented as fixed.

## Test procedure and results

- Clean v7.2 baseline: 312/312 passing assertions (pytest exit was observed to linger).
- v7.2.1 code: **319/319 passing Python assertions** (312 inherited plus 7 negative controls), with pytest post-summary process linger still observed.
- Focused updated negative controls and v7.2 regression: 18/18 passed with a clean exit.
- Local Chromium + actual HTML scripts bridged to isolated FastAPI: **23 interactions / 41 calls / 0 JavaScript exceptions**.
- Twelve external JS files passed `node --check`; release manifest verifies all shipped source files excluding its own manifest.
- Three original DOCX reports preserved unchanged. Operational account database, tokens, passwords and session files excluded.

## Known external dependencies and deployment boundary

The release is intended for local Windows 11 experimentation with a valid, authorized quote subscription when available. The authenticated broker feed is read-only; paper fills require a separate, fresh quote, not a historical chart, CSV import, scanner signal or backtest record. No live broker orders are permitted. Do not infer that all reference companies are currently listed, paper-ready or have price histories at every timeframe.

## Priority next engineering phases

1. Enforce one canonical current exchange security master by ISIN, actual trading series, corporate actions and active broker quote-token mapping for the desired NSE/BSE cash universe.
2. Implement explicit 1W/1D/15m confluence using independently sourced *closed* 15m bars; test session/market holiday boundaries and stale failures.
3. Implement strict multi-leg VCP, pocket-pivot location and actual paper fill matching with partial fills from allowable depth/quotes, preserving FIFO/cash ledger invariants.
4. Validate signals per horizon using no-lookahead PIT filings/corporate actions, preregistered cost assumptions, purged walk-forward and prospective paper samples.
5. Complete Windows 11 click/persist/restart acceptance for all operational controls and independent stale/disconnected/HTTP 429 failures.
