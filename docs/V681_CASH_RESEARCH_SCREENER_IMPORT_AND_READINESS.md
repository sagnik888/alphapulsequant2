# AlphaPulse Quant v6.8.1 — Cash Equity Professional Research Patch

Release scope: source-dated Screener.in **user-exported CSV** import; 3,226-issuer research identity/readiness ledger; frontend-to-backend import and read-only coverage integration. Builds on v6.8.0; core API identifiers are intentionally retained for backward compatibility. **Never submits a real broker order.**

## Permission and privacy

No automated login, website crawling, credential import, cookie storage, CAPTCHA bypass, undocumented API calls or bulk copying from Screener.in is included. Screener's site terms may restrict copying and commercial use; use only exports you are authorized to use in the manner your account/license permits. Passwords must not be pasted into the application or shipped in `.env`, test cases, or ZIP. The operator manually imports the authorized CSV. Official NSE/BSE filings should remain preferred for public-announcement timestamps and historical quantitative backtests.

## 3,226 reference universe audit

The source file `indian_stocks_3226_sorted_by_mcap.csv` is historical **AMFI H1 2026** equity-company reference data. Compared to the undated bundled `data/nse_equity_l.csv` snapshot:

| Relationship to bundled NSE snapshot | Rows | Can be automatically promoted to current NSE EQ eligibility? |
|---|---:|---|
| NSE EQ symbol and ISIN match | 2,065 | No. Snapshot currency must be established independently. |
| Match to NSE non-EQ series | 185 | No |
| ISIN match but symbol differs | 149 | No; reconcile corporate-action/name changes |
| ISIN match only with non-EQ | 23 | No |
| Symbol / ISIN conflict | 28 | No; human review |
| No matching NSE row | 776 | No. Some may be BSE-only or require other verification |
| **Total** | **3,226** | **0 automatically certified by an undated file** |

The new `/api/equity/universe/readiness` endpoint reports the reference list with search, market-cap filters, exact identity-state filters, paging, existing annual and forensic record counts and authorized Screener snapshot coverage. It deliberately returns `null` for verified current scan/paper universe sizes, pending qualified quote subscriptions.

## Screener import workflow

1. On Screener.in use its provided export function where your permission/license allows. Prepare a financial-screen table and save it as UTF-8 `.csv`.
2. In the Unified `/pro` terminal select **Research > Screener.in Research Snapshot Import**. Specify the actual source as-of date, not a fabricated publication date.
3. Choose the file and click **Import authorized Screener CSV**. The protected localhost endpoint is `/api/equity/screener-export/import?asof=YYYY-MM-DD`.
4. The importer accepts `Name` / `Company Name`, `NSE Code` / `Symbol`, or `ISIN`, and maps only unambiguous exact reference identifiers. Conflicting symbol/ISIN rows are quarantined, never guessed.
5. Supported optional metrics: market capitalization, CMP, P/E, ROE, ROCE, debt/equity, 3-year sales and profit growth, promoter holding, and dividend yield. Unavailable values remain null.
6. The SQLite table `screener_export_snapshots` stores immutable snapshot hashes, source label, declared date, import time and normalized metric JSON. Repeated uploads are idempotent. A conflicting correction creates a **new** revision, not a silent overwrite.
7. The source is explicitly marked `OPERATOR_EXPORTED_SCREENER_CSV_UNVERIFIED_SNAPSHOT`. It does **not** populate historic PIT filings, intraday OHLCV bars, authenticated market ticks, paper OMS prices, audited fair value or calibrated multibagger probabilities.

**Excel workbook caveat:** Screener company XLSX exports have different multi-sheet layouts from CSV screen exports. The current importer accepts only a flat CSV table; no claim of direct XLSX support or automatic download is made. The generated `static/fundamentals_import_template.csv` and `static/cash_filing_template.csv` remain the higher-quality annual and dated disclosure inputs.

## Regression evidence / frontend checks

- New tests verify accepted/rejected identity matches, input dates, invalid encodings, duplicate imports, immutable same-day revisions, full 3,226 reference completeness, authorization, endpoint responses and new HTML/JS references.
- Baseline paper OMS accounting, P&L, risk restrictions, forensic calculations and dashboard integration tests remain in the previous suite.
- Static control census: 293 HTML `button`, `input`, `select` and `textarea` nodes; 211 carry explicit `id` attributes and all are referenced by static or inline scripts. This **does not prove** every option and toggle has correct state transitions in a real browser session.
- Node.js syntax checks pass for the four cash dashboards' JS files and Python compiles.
- No Windows/Angel One authenticated market stream or full end-to-end GUI interaction was available. Exchange-queue slippage, partial fills, full NSE+BSE live symbol mapping and continuous stop simulation remain unverified.

## Three report do/do-not reconciliation

| Report principle | Action in cash-only AlphaPulse |
|---|---|
| R1: cite real source and as-of; no self-generated current quotes | Preserve dated importer and missing/uncertified states |
| R1: forensic, DCF, competitive/value, journal, hypothesis testing | Existing v6.8 modules partial; do not imply all 22 prompts complete |
| R2: six tracks A–F, sector-aware gates, five layers | Keep A/B/C/D/E cash-only; omit F options and F&O-specific restrictions |
| R2: no circular simulated alpha / dubious Kelly probability | Display factor scores and scenario outputs as heuristics, not calibrated win probabilities |
| R2: PIT revisions, separately graded data, costed trades | Immutable versions retained; source verification and realistic paper fill price still incomplete |
| R3: single terminal, signal journal, independent risk and release gates | Existing `/pro` + SQLite OMS; no uncertified real-order path |
| R3: authoritative master and no undocumented live claims | 3,226 readiness ledger records exceptions; do not promote matches to authenticated eligibility |

**Outstanding priority:** verified live NSE+BSE cash security master, complete historical filings with true exchange broadcast timestamps, authorized market-wide feeds, point-in-time corporate actions, sector-aware quality screens, realistic bid/ask/partial-fill paper OMS, purged/embargoed OOS strategy tests, prompt golden-set validation, full Windows GUI automation. Existing paper simulator remains conservative, not exchange-identical.
