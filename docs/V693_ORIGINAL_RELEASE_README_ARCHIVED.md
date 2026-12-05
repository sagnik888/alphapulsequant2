# AlphaPulse Quant v6.9.3 — Cash-Equity Research + Paper Hybrid

**Windows 11 · Unified `/pro` terminal · Indian NSE/BSE cash-equity research · Intraday/swing/positional/multibagger candidate analysis · Funded paper order ledger. NO real broker order submissions.**

This release uses **v6.8.2 as its base** and integrates **ten research-only quantitative methods** inspired by Gemini Argon Equity Cash Pro v6.7.0, rewritten to require real supplied inputs and never create unverified paper fills. It retains v6.8.2's cash balance, reservations, FIFO realized/unrealized P&L, cost estimates, stops/targets, financial revision storage, source-dated Screener CSV imports, 3,226-company historical reference universe, charts and technical/macroeconomic engines.

## Install on Windows

1. Extract the full ZIP into a **new** directory; do not overwrite an older AlphaPulse installation. Install Python 3.11+ and allow dependencies in `requirements.txt` to install.
2. Run **`start.bat`** from the extracted directory. It starts the server at `127.0.0.1:6080` and only opens the browser after the **exact** `6.9.3-cash-equity-hybrid` release identity responds. Shut down older AlphaPulse instances bound to that port first.
3. Open the single terminal at **http://127.0.0.1:6080/pro**. Local privileged operations use an operator token generated on first startup at `output/operator_token.txt`. No token, broker credential, personal account database or `.env` is shipped.
4. For paper fills and fresh position marks, connect a permitted **read-only Angel One cash-equity market-data session**. If not authenticated, orders remain pending and portfolio unrealized P&L may be unavailable. Yahoo and historic price caches are research-only and cannot produce current hypothetical fills.
5. Initial paper account capital defaults to **₹10 lakh**, settable with `PAPER_CAPITAL_INR` **before first account initialization**. It is never silently reset on restarts.
6. Run `test.bat` or `python -m pytest -q`. Verify the packaged source integrity with `python tools/verify_release_manifest.py`.

## New in v6.9.3

- **Quant Validation & Reverse DCF Laboratory** in the existing cash research view: Deflated Sharpe Ratio with consistent daily units; CSCV/PBO; next-open triple-barrier outcome labels with adverse-gap and ambiguous-bar handling; reverse DCF; cash liquidity-impact scenario; Wilson lower-confidence risk ceiling using **net** payoff ratios; CUSUM/PSI drift diagnostics using explicit baselines; and externally supplied independent benchmark comparisons (no mechanical strategy-return multipliers).
- **Ten authenticated FastAPI diagnostic methods** under `/api/equity/quant/{method}` and a measured `/api/equity/quant/status` endpoint. The input is explicit JSON. Missing, non-finite and malformed observations fail closed, and outputs are always labeled research-only.
- **Actual coverage readiness** distinguishes the historical stock reference count, 13-code paper token reference map, current authenticated quote count and saved research facts. All-stock trade/scan certification is **not** implied.
- **Defense-in-depth broker lock:** order placement, cancellation, modification, GTT and position conversion calls are rejected **inside the broker adapter**, in addition to the existing API live-order lock.
- Corrected legacy release manifest regression, launcher health identity, API and UI release metadata. New API, numeric, security and headless UI tests.

## Existing paper trade behavior retained

- Long-only NSE EQ paper LIMIT requests for the currently supported small fixed token subset; user-specified protective stop; funded account and reserved cash; sell-held only; quote crossing from a *later authenticated fresh broker tick* inside the verified market session; fee-estimated hypothetical fills; FIFO net closed-trade P&L; mark-to-market only from fresh accepted quotes; persisted cash/fill/position ledger; session-expiry, risk gating, kill switch and audit trail.
- Stops and targets are **simulated** only; not broker-native/exchange-guaranteed. Last traded price crossing a limit is a model, not an order-book match. All fills are currently full quantity; no authenticated bid/ask depth, queue simulation, partial fills, cash MIS naked shorting, mandatory auto-square-off or full T+1 settlement is certified.
- Historical company universe includes **3,226 reference records**, but **does NOT** establish 3,226 up-to-date quote streams or financially complete, current tradable symbols. BSE cash execution is not certified. No instrument is silently mapped to a fabricated token.

## Data rules

- No bulk website scraping or saved Screener.in credentials. Use exported CSV only with authorization and preserve its declared as-of, source and import revision; user-declared dates alone are **not** independently verified exchange broadcast timestamps.
- Fundamental value/quality/multibagger ranks are **candidate screens**, not calibrated return forecasts or trading signals.
- DSR, PBO and barrier labels applied to user-supplied data are **descriptive/diagnostic** unless independent source validation, correct as-of data, purged walk-forward, untouched holdout and forward-paper evidence are separately documented.
- Fee rates are broker/exchange **scenario estimates**, not contract notes; income tax and dividends should be accounted for separately by a qualified reviewer.

## Release evidence and outstanding gaps

The v6.9.3 regression suite is rerun in the extracted release, and targeted headless Chromium tests clicked source-coverage, quant-diagnostic, paper-book and error-path controls with no JavaScript exceptions. **This is not a 461-control complete UI audit** and not an authenticated market-feed acceptance test. See `docs/V693_INDEPENDENT_CASH_AUDIT.md` for the current defect matrix, independent evidence and outstanding priorities.

Critical gaps for a future production-grade research/paper terminal: certified current NSE/BSE instruments for the full intended universe; authenticated live quotes/depth and tick history; realistic partial fills, MIS closeout and T+1 corporate-action settlement; source-provenance-complete fundamental archives and advanced sector/issuer forensic rules; genuine out-of-sample factor/catalyst/return validation, calibrated probabilities and independent paper-forward track record; exhaustive browser control/persistence testing. **No claim of superior win rate, profitability, zero bugs or real-trading equivalence is made.**

Original three independent research reports are preserved **byte-for-byte unchanged** under `reference_reports/`.

## v6.9.3 accounting & order-identity hardening

- Full fill↔cash-movement economic reconciliation: quantities, execution prices, fees, gross values and directional cash deltas must agree. Corrupt movements block new paper exposure and simulated matching; the read-only integrity API exposes redacted reason codes.
- NSE `-EQ` delivery suffix normalized on all newly queued paper orders; duplicate historical alias positions are flagged. Historical suffix holdings remain eligible for a close-only order under their original position key.
- Expired DAY orders cannot be amended after the session-date boundary.
- Cash dashboard surfaces reconciliation error details and never retains a green verification status after a failed refresh.
- Additional regression fixtures and a Chromium DOM↔FastAPI test bridge examine new negative paths.

**No release claims are made about 3,226 verified live-tradable stocks, all-control Windows testing, partial-fill/depth execution, independent company fundamentals, calibrated multibagger odds, or forward-paper profitability.** A quote stream, a full approved instrument master and separately validated market data remain external prerequisites.

## v6.9.3 targeted equity-source and validation improvements

- Source-dated Angel One NSE-EQ instrument-master **candidate** importer: validated token syntax, exclusion of NFO/ETFs, cross-reference with bundled NSE EQ/ISIN and 3,226 historical reference list, conflicts quarantined, SHA-256 persisted. **Does not** expand the paper match token map or prove a live quote subscription.
- Explicit source-dated **provisional** T+1 cash-delivery settlement preview; never changes funded balances. No verified clearing/bank holiday calendar and no contract-note settlement attestation.
- Chronological purged/embargoed walk-forward evaluator with held-out event portion and matured training outcomes; **uses supplied events** and is not certified out-of-sample alpha or forward-paper evidence.
- L1 bid/ask/spread and displayed size **partial-fill scenario** that never books a paper fill (the base OMS still full-fills on a qualified LTP tick).
- Read-only intraday MIS closeout dashboard: flags outstanding positions near the cash-market close; does not fabricate forced executions. Explicit broker halt flags reject fresh paper ticks.
- Fixed legitimate exactly-3-year financial-history ranking and tightened Angel One low-level endpoint allowlist to read/auth only.
- 265 passing Python tests, targeted Chromium DOM↔FastAPI workflow tests, 23 interactions, 41 API calls, zero JS exceptions. Full Windows or full-universe acceptance remains unverified.
