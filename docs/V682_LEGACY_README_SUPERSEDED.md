# AlphaPulse Quant v6.8.2: verified corrections

This patch re-tests the three original reports against the cash-only code. Cash reconciliation now allocates buy-side fees to outstanding FIFO shares, rejects inconsistent ledger/position quantities from a complete NAV claim, and exposes FIFO net unrealized and closed-trade P&L separately. The Screener importer now **rejects any explicitly provided but unknown stock symbol or ISIN** instead of silently accepting the other identifier. New tests cover both. The 3,226-company CSV remains a historical reference universe and **is not** a live 3,226-stock broker feed. No real order API is enabled. See `docs/V682_FORENSIC_INTEGRATION_REAUDIT.md`.

# AlphaPulse Quant v6.8.2 — Cash Equity Research / Paper Accounting & Identity Patch

**New in this patch:** 3,226-company reference readiness explorer; user-authorized Screener.in **CSV financial-screen snapshot importer**; data-coverage panel. No site login or bulk scraping, no website passwords/cookies stored, no synthetic prices, no real broker orders. Existing API version fields remain at 6.8.0 to preserve automated and frontend compatibility. See `docs/V681_CASH_RESEARCH_SCREENER_IMPORT_AND_READINESS.md` and the full three-report crosswalk.

# AlphaPulse Quant v6.8.0 — Cash Equity Pro Research & Paper Trading

> **A full local Windows/FastAPI/HTML application for Indian NSE cash-equity research and cash-funded PAPER trading.** Live broker order submission is intentionally absent. Simulated fills are not exchange fills. F&O analysis/execution is outside this release.

**New v6.8.2:** strict no-unfillable-order coverage gate, sourced financial snapshot rankings with real controls, after-fee FIFO portfolio reconciliation, corrected IST date handling, synced launcher/build versions and browser/API acceptance subset. See `docs/V682_FORENSIC_INTEGRATION_REAUDIT.md`. The app does **not** provide authenticated quotes for all 3,226 reference companies; current paper-match map is 13 NSE cash symbols and requires a live read-only feed. Trading remains paper-only.

## Installation: Windows 11

1. Extract the ZIP in a fresh directory. Install **Python 3.11+** (Windows PATH checked). Ensure pip can install the included `requirements.txt` on the first run.
2. Double-click **`start.bat`**. ONE backend process binds to `127.0.0.1:6080`. If port 6080 is busy, startup fails rather than launching an old dashboard. Browser opens one terminal: `http://127.0.0.1:6080/pro`. Do not use multiple extracted versions concurrently.
3. For server-run scans or cash paper writes, use the **local operator token** automatically generated at `output/operator_token.txt` upon first run. Click Operations & Access / token prompt. This is *not* a broker login or broker API key; it protects local settings and state changes. Never share it.
4. **Paper account starts with ₹10,00,000** by default, configured through the `PAPER_CAPITAL_INR` environment variable before first startup (e.g. `set PAPER_CAPITAL_INR=2000000` before calling start). Existing seeded accounts do not silently reset on new startups. Do not change it to silently rewrite an existing ledger.
5. To enable broker **READ-ONLY** cash ticks for paper fills/mark-to-market, authorize an Angel One SmartAPI data session through the existing broker interface and subscribe to supported cash tokens. No credentials are shipped. A Yahoo/delayed quote can be used in research, but *cannot* authorize a fill or fresh mark. Without an authenticated market stream, paper orders remain pending and unrealized P&L is unavailable.
6. Use **Cash Paper & P&L** to inspect cash, reserved buying power, positions, ledger, realized/unrealized P&L, session and feed health. **Cash-only BUY** creates exposure; **SELL is closing held shares only**. All tickets use the same backend ledger. See Research tab for four labeled annual-fundamental factor tracks.
7. Tests: `test.bat` or `python -m pytest -q`. API health: `http://127.0.0.1:6080/api/health`. Current retest and independent limitations: `docs/V680_CASH_EQUITY_REAUDIT_AND_RELEASE.md`, `docs/V680_THREE_REPORT_CASH_ONLY_REQUIREMENTS.md`. **206 offline tests pass (193 baseline + 13 new)**; no Windows/authenticated-market acceptance. The three user reports are unmodified under `reference_reports/`.

## Supported cash workflows

| Function | Where | Actual behavior |
|---|---|---|
| Stock screening / chart / Pine / sectors / macro / backtests | Single `/pro` terminal | Existing technical and macro engines retained; source freshness and partial coverage displayed |
| Quality / Early Growth / Turnaround / Value | Research panel, `/api/equity/research/pro` | Four explainable annual-CSV factor rankers with immutable imported versions; NOT a probability or 2x forecast |
| Cash-funded BUY | Chart BUY, existing Paper OMS, `/api/order/place` | Risk-checked pending simulated LIMIT; cash reserved; no broker order |
| Sell shares | Chart SELL, paper close, `/api/paper/close` | Existing holdings only, pending-limit check; cannot short cash or reverse a position |
| Tick matching | `/api/paper/reconcile`; automatic when qualified ticks arrive | Later <=10s fresh, authenticated NSE-equity broker last trade and valid exchange session; price crossing a limit creates hypothetical fill |
| Protective exit | Paper stops/targets, `/api/paper/protection` | On qualifying tick stream, simulated risk exit, never an exchange-native stop |
| Cashbook and fees | `/api/cash/overview`, `/api/cash/ledger`, `/api/cash/fee-estimate` | Opening seed, cash, reservations, estimated actual-type cash levies, buys/sells, signed movements; one immutable event per paper fill |
| Estimated portfolio P&L | Cash Paper view | Returns NULL if any open holding has no fresh authenticated broker tick; no synthetic/current stale replacement |
| Kill switch, audit | Existing OMS and audit tabs | Blocks new exposures; permits risk-reducing exits; SQLite audit events retained |
| Profit and trade quality | Cash Paper performance | Fee-allocated FIFO net realized closes, win/loss count, expense tracking, observer equity marks/drawdown; no L2/partial fill |
| Filing forensic X-ray | Cash Research laboratory | Immutable manual-sourced full-statement facts, Piotroski F and Beneish M with explicit missing data; specialist flag for financials |
| Investment scenarios | Cash Research laboratory | DCF and 2x/3x/5x deterministic scenario arithmetic; NEVER implies future multibagger probability |
| Decision journal | Cash Research laboratory | Accept/reject/abstain cases with immutable feature hash and reasons; NEVER places an order |
| DAY order expiry | Backend pending intents | Expires prior-date IST pending tickets on next place/close/reconcile; does not run continuously when no operator/tick activity |

## Explicit boundaries / safety

- **Equity cash only.** NSE shares with supported authenticated token map can enter the paper OMS. BSE equities are included in research but **BSE paper execution is not certified**. Hardcoded trusted matching map currently covers 13 NSE cash symbols, not the 3,226-company reference universe. Other symbols must be instrument-master validated and adapter-covered before paper fills are allowed.
- **No broker API order submission** and no real cash movement. Only read-only broker quote services may be used.
- **Not exchange-identical**: broker LTP is not the bid/ask queue; fill quantities are not based on market depth or partial-fills; simulated stops may gap; no guaranteed execution, delivery settlement/DP-account truth, contract-note reconciliation or account-level income-tax calculation.
- **Charges are scenario estimates** based on public NSE / Zerodha cash schedules, not your broker's invoice. Intraday brokerage configuration is editable through `CASH_INTRADAY_BROKERAGE_RATE`; instrument-specific slippage cannot be known without stronger data.
- **Market time**: 09:15–15:30 IST regular NSE cash market. The calendar is supported for 2026; holidays are blocking, including 10 November 2026 (Diwali Balipratipada). User-supplied calendars are not automatically exchange-certified.
- **Fundamentals**: both annual-CSV time-aware imported data and the new source-dated filing-facts importer are available. Filing broadcast/receipt timestamps are **user-declared, not independently exchange verified**. The new input-complete Piotroski F-Score and Beneish M-Score are **research-only warnings for non-financial companies**; QMJ, comprehensive financial/sector accounting, empirical multibagger probability and purged OOS calibration **remain missing**. Do not treat factor grades as probabilities.
- **No fake quotes**: the bundled `haiku_market_cache.sqlite3` contains just 38,003 bars/7 tokens, latest observed 4 November 2026. Historical data can support past-time technical research but cannot be labeled current live coverage.
- **Re-installation and data migration**: this ZIP does not ship personal SQLite output, old balances, or broker credentials. Back up your existing operational SQLite DB consistently *before* migrating. Historical ledger entries are imported with their previously recorded fees and tagged `HISTORICAL_FILLS_RECONSTRUCTED`.

## Documents

- `docs/V680_CASH_EQUITY_REAUDIT_AND_RELEASE.md` and `docs/V680_THREE_REPORT_CASH_ONLY_REQUIREMENTS.md` — this release findings, 60 cash-only requirement checks, source mapping, 22-prompt comparison and G0–G11 release gates.
- `docs/README_ORIGINAL_V665.md` — original application's README, archived for the historical base version. The old claim that paper matching is *operator-only* is superseded: matching is now automatically tick-triggered **when a valid broker stream is active**. It is never exchange-native.
- `reference_reports/` contains **unchanged original DOCX reports**; `docs/UNMODIFIED_SOURCE_REPORT_HASHES.md` contains SHA-256 proofs. Earlier `docs/V66*` are legacy documentation, not acceptance criteria for v6.8.0.

Official references: https://www.nseindia.com/static/market-data/market-timings · https://www.nseindia.com/resources/exchange-communication-holidays · https://zerodha.com/charges/
