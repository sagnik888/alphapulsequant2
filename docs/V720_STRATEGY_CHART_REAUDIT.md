# AlphaPulse Quant v7.2.0 — Cash Equity Strategy, Charting & Decision-Pipeline Re-Audit

**Audit date:** 11 November 2026  
**Base:** Actual v7.1 ZIP and its independent strategy-pipeline audit  
**Scope:** NSE/BSE cash research, intraday/swing/positional/multibagger filtering, **research-only** decisions, charts and funded paper simulator. Futures/options and real broker order submission are not in scope.

## Executive results

- Baseline v7.1: **301 existing tests passed**. The v7.2 development suite subsequently reported **312/312 passing test assertions** (301 inherited + 11 new regression tests). A FastAPI/Chromium DOM bridge completed **32 frontend interactions and 55 API requests with no JavaScript exceptions**. These are offline/test-fixture results, not real NSE quote or profit evidence.
- The strategy scanner calculates substantial technical features, but not every feature name represented a fulfilled signal condition. v7.2 changes the behavior to **abstain on insufficient evidence**, and describes **weekly + daily + daily-short-term proxy** accurately rather than claiming a genuine 15-minute factor.
- A new **Cash Action / Reason** column in the **NSE/BSE Unified Swing & Flow Table** shows `BUY SETUP (RESEARCH)`, `SELL / EXIT REVIEW`, `HOLD / MONITOR`, `AVOID`, `WAIT / WATCH` or `NO DATA`. `SELL` is limited to a detected existing paper holding; no naked cash-equity short sale is implied. A BUY research setup requires a source-dated scan, an A/B grade, supported setup, actual trigger, stop/target and known event status. **None of these labels authorizes an order or represents a calibrated probability.**
- The chart service now returns explicit reference-identity, source and timeframe readiness metadata and does **not synthesize candles** for empty or unsupported feeds. It refuses unknown symbols (404), unsupported timeframes (422) and ambiguous symbols whose reference rows have different ISINs (409). The frontend prevents late earlier chart requests from overwriting the newest instrument selection, and accepts only backend-resolved canonical aliases.

## Detailed finding-by-finding disposition

| Audit ID | Prior defect / missing behavior | v7.2 action | Disposition |
|---|---|---|---|
| C01 | Browser substituted six fictional profitable intraday-study rows on failed backend study | Deleted synthetic fallback; explicit `NO VALIDATED STUDY` and zero rows | **Software fix tested** |
| C02 | Intraday completed bar dated from `HH:MM` and current request date | Strict `bar_start_utc`, `bar_end_utc`, `session_date_ist`, 15-minute completeness and age validation | **Software fix tested** |
| C03 | MTF score described as 1W/1D/15m while third factor was daily proxy | Truthful `1W/1D/DAILY_ST_PROXY_NO_15M`; separate intraday research requires actual completed 15m data | **Mislabel corrected; full 15m confluence not built** |
| C04 | Frontend CSV imports mutated local institutional flags despite backend upload failure | Apply only successful server-returned records; failed import leaves research state unchanged | **Software fix; negative-input path reviewed** |
| C05 | FPI confirmed label did not require delivery/filing timestamp | Require positive multi-quarter holdings, supplied publication availability, price-volume confirmation and `deliv_ratio>=1.25` | **Rule fixed; upstream filing authenticity unverified** |
| C06 | Missing benchmark produced positive `rs_excess`, false leadership | Missing benchmark yields NaN relative metrics; singleton percentile not 100 | **Software fix tested** |
| C07 | Broker/dealer names inferred as institution type | Bulk/block institutional class explicitly `INFERRED`; no official stock-specific FII ownership claim | **Label/score correction; primary data incomplete** |
| C08 | UI used credible default `er20`, residual momentum, MTF scores or safe event dates | Missing values fail evidence-based presets; no event-safe pass on null | **Software fix, targeted checks** |
| C09 | VCP overlapping-window proxy called confirmed multi-leg contraction | Labels use **VCP proxy**, not confirmed multi-leg VCP | **Label fixed; strict VCP detector still a research enhancement** |
| C10 | 0–100 heuristic score could be mistaken for win probability | Probability remains absent, score explicitly heuristic and research-only | **Classification corrected; calibration remains unavailable** |
| C11 | Setup/score did not translate clearly to buy/sell/hold/avoid | Source-gated cash-action classification, reason column, paper holdings readback | **Software fix tested** |
| C12 | Index/VIX missing could yield plausible neutral regime | Explicit `UNKNOWN`/`DATA_INCOMPLETE`, no positive risk-on multiplier | **Software fix tested** |
| C13 | Intraday candidate freshness weaker than daily | Reject old-session, date-free or unfinished broker 15m bars; source status distinguished | **Software fix tested; no live feed certification** |
| C14 | 3,226 reference rows conflated with tradable/data-ready equities | Explicit reference vs scan/paper readiness; API preserves legacy `tradable` count but labels it reference-only | **Semantics improved; exchange verification incomplete** |
| C15 | Frontend fabricated numerical regime score from text labels | Reads actual backend regime points or displays UNKNOWN | **Software fix reviewed** |
| C16 | Control IDs existed without certified behavior/persistence | New control-to-API wiring, static audit plus Chromium/FastAPI smoke tests | **Partial: not every Windows control exercised** |

### Additional defects found while implementing v7.2

1. **API host mismatch:** frontend and Windows startup helper previously used `127.2.0.1`, while FastAPI bound `127.1.0.1`. Corrected both to the backend's intended loopback hostname.
2. **Ambiguous tickers:** bundled 3,226-row reference map has **3,219 unique key strings and 7 duplicate keys**; six duplicate keys repeat an ISIN with contradictory names, and **KALYANI maps to two different ISINs**. Ambiguous cross-ISIN chart selection now fails with HTTP 409. Same-ISIN duplicates carry a company-name conflict warning; manual reference cleanup is required.
3. **Chart state race:** an older asynchronous chart request could replace the bars for a newer selection; guarded with sequence numbers.
4. **Canonical alias mismatch:** the browser previously rejected a valid backend-resolved symbol if the requested BSE alias differed from its canonical key. Now accepts only the backend's `instrument_identity.symbol` resolution.
5. **Cash holdings readback failure:** paper position API failures now make BUY research labels `WAIT / HOLDINGS UNVERIFIED` rather than assuming no holdings.
6. **Indicator gaps rendered as measured facts:** absent RS/ER/RSI/Connors/volume fields now render `N/A` or sort below measured values, rather than using favorable numeric placeholders.
7. **Provider telemetry:** backend health failures now show `Provider telemetry unavailable`; the browser no longer fills in fake rate-utilization measurements.
8. **Research reason string:** missing relative strength prints `UNAVAILABLE` instead of a default `50`.

## Chart coverage matrix — do not confuse mapping with a feed

| Dimension | Observed status |
|---|---|
| Company reference rows | 3,226 |
| Unique reference keys | 3,219 |
| Cross-ISIN duplicate ticker keys | 1 (`KALYANI`) |
| Same-ISIN duplicate name mappings | 6 ticker keys |
| Previous local official-snapshot NSE EQ identity matches | Approximately 2,065; historical comparison, not live exchange membership |
| Prior fixed paper-match token mappings | 13; **not** 3,226 live quotes |
| Chart timeframes accepted by API | 1m, 3m, 5m, 10m, 15m, 30m, 1H, 4H, 1D, 1W (actual bar data may be missing) |
| Indicators, dual S1/S2 and limited Pine evaluation | Derived from the **same retrieved actual bars**; no substitute bars if a source is empty |
| Real-time authenticated chart feed for every security | **NOT CERTIFIED** |

The research chart backend distinguishes `BARS_AVAILABLE_RESEARCH_ONLY` and `NO_SOURCE_BARS_FOR_SELECTED_TIMEFRAME`. Data age and provenance remain visible. An instrument existing in the reference CSV does not imply a currently quoted or tradable cash equity.

## Trading decisions — semantics and limitations

- **BUY SETUP (RESEARCH):** source-dated A/B setup, trigger and defined stop/target, event coverage present, no bearish/falling-knife flag. **Not** an automatic paper BUY; cash OMS independently requires a fresh authenticated quote, symbol mapping, session, buying power and risk gates.
- **SELL / EXIT REVIEW:** open paper holding with bearish evidence or crossed protective level. Requires separate verification of live quotes; no broker order is sent.
- **HOLD / MONITOR:** confirmed paper holding without a presently detected exit warning.
- **AVOID:** downside/knife/distribution evidence for a stock without detected holdings; **not** a short-sale signal.
- **WAIT / WATCH:** no sufficiently qualified research trigger or missing event coverage.
- **NO DATA:** no trustworthy price, source or as-of date; reference-listed alone is insufficient.

These are qualitative rules, **not** independently trained, statistically calibrated success probabilities. Intraday, swing, positional and multibagger horizons require separately validated models; a high score in one is not evidence for another.

## Automation and safety evidence

- Python suite: **312 passing assertions** on the working-tree run, comprised of 301 inherited and 11 new tests for researched source/date/flow/decision/chart invariants. No failures observed in assertions; one previous shared-process pytest runner lingered after printing the summary, so the release validation also uses separated test processes where necessary.
- Real DOM + FastAPI TestClient: **32 frontend interactions, 55 calls, 0 JavaScript exceptions**. Tested existing cash account, risk, universe, fundamental, quant diagnostics, five research tracks and negative-input responses. This is **not** a comprehensive Windows 11 click-through of every control.
- The new chart route test uses a stubbed empty market-data provider to prove missing-data status, alias identity, and 404/409/422 behavior. **No authenticated broker 15m/1D live dataset was present.**
- Source-code restriction: actual broker order placement remains disabled in the built application. Paper trade history, fees and P&L remain simulations.

## Outstanding engineering/research work (not claims of completion)

1. Current, entitlement-verified instrument and price providers for all desired NSE/BSE cash equities, including ISIN/series changes and current volume/depth; eliminate duplicate reference records.
2. Authentic, publisher-verified FPI/FII/DII ownership/transaction evidence and financial statement revisions. A user-supplied `published_at` is not automatically a regulator-certified filing.
3. Genuine timestamp-aligned weekly/daily/15-minute three-frame confluence, with explicit source metadata for each timeframe, instead of the corrected daily-short-term proxy.
4. Strict multi-swing VCP recognition, pocket-pivot price/MA location, stop-first trade outcomes and per-horizon cost-adjusted untouched out-of-sample/forward-paper results.
5. Exchange-realistic partial paper fills, order-book liquidity, protective stop acknowledgments, settlement and price-band sessions—**not implemented by simply simulating an LTP fill**.
6. Exhaustive Windows 11 interactive-control/persistence and restart acceptance tests, especially controls that currently use delegation or default local state.

**Release classification:** Corrected software research/paper terminal for offline tests and conditional authenticated-data research, not a no-bugs guarantee, not 3,226-stock live coverage certification, not real-money broker execution readiness.
