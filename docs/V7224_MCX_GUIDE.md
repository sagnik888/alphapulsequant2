# AlphaPulse Quant v7.2.24 — MCX India & US Treasury data setup

## What is implemented

- A **separate** MCX INR commodity intelligence module for `GOLD`, `SILVER`, `COPPER`, `ALUMINIUM`, `CRUDEOIL`, `NATURALGAS`, `STEELREBAR`, each identified by an **exact expiry**. It does not overwrite Brent USD/barrel, Henry Hub USD/MMBtu, COMEX USD quotes, US Midwest HRC or the core Macro factor coverage count.
- MCX **operator-imported** official-format end-of-day FUTCOM Bhavcopy CSV reader: close, previous close (`PCP`), volume, open interest, session date and contract expiry. Does not scrape MCX's website. The operator file is **not cryptographically authenticated** as an exchange publication.
- Optional **authenticated broker** historical daily observations for exact-contract, exact-unit MCX mappings. Set `MCX_BROKER_AUTO=1` and provide a valid `MCX_BROKER_MAP` JSON plus an authorized broker token. Only **dated broker history** is used. An authenticated broker fetch is not a license to redistribute MCX data.
- `GET /api/mcx/india` and `GET /api/data-source/diagnostics` expose provenance, expiry, age and coverage. The Macro & Flows dashboard renders a dedicated MCX India table. `POST /api/mcx/refresh` is local operator-token protected and read-only.
- Official US Treasury year-scoped XML daily **10-year and 3-month par yields**, selected ahead of Yahoo for those two existing Macro channels; a 3-month par yield is **not** the Federal Reserve policy rate nor identical to the ^IRX index. The dashboard's US yield labels are proxies. Yahoo V8/yfinance remain fallback paths.
- The existing local `Refresh_Macro_Metals_Flows.bat` now also attempts allowed MCX inputs and records an independent result in `output/market_feed_refresh_report.json`.

## Getting Indian commodity EOD data

1. Visit the official MCX [Bhavcopy](https://www.mcxindia.com/market-data/bhavcopy) page manually. Obtain a futures (`FUTCOM`) CSV using MCX's offered download/export method, consistent with your usage rights. Do not automatically scrape or harvest the website without the required permission.
2. Place the **unmodified** CSV in `data/mcx_import/` under the extracted AlphaPulse folder. UTF-8 CSV with the displayed human-readable column names is supported. Common fields: `Date, Instrument, Commodity, Expiry Date, Close, PCP, Vol (Lots), OI (Lots)` (additional fields are fine). Certain official UDiFF-format aliases are also recognized, but not every format or XLSX file is supported. This importer does not download web pages.
3. Launch **the existing single** `start.bat` and open the `Macro & Flows` tab. Press **Reload MCX files**. Inspect source status (`IMPORTED_EOD`, `STALE_IMPORTED_EOD`, or `NO_TRADES_...`), as-of date, expiry and quote unit. If a contract is missing, it remains missing.
4. Re-import a new real CSV on later trading days. No sample quotes, fabricated backfills, rolled-price changes, or constant fallback prices are bundled.

## Optional MCX broker daily history

Configured in the local `.env` (not distributed with credentials):

```ini
MCX_BROKER_AUTO=1
MCX_BROKER_MAP={"gold":{"provider":"upstox","instrument_key":"MCX_FO|REPLACE_WITH_ACTUAL_BROKER_INSTRUMENT","commodity":"GOLD","expiry":"2026-12-04","unit":"INR/10g"}}
```

The displayed `instrument_key` is a **nonworking placeholder**, not a real token. Use a genuine contract identifier returned by your broker's instrument master; change expiry and unit when the actual contract rolls. An Angel One mapping must use `provider=angelone`, `exchange=MCX`, exact numeric `symboltoken`, exact `commodity`, `expiry`, and `unit`. Do not configure MCX as a USD benchmark via `MACRO_BROKER_MAP`. Run `Refresh_Macro_Metals_Flows.bat` to retrieve and cache eligible historical observations. The frontend subsequently reads only dated cached observations.

## Quote conventions and qualification

| Commodity | Display unit | Qualification |
|---|---|---|
| Gold (`GOLD`) | ₹ / 10 g | MCX futures contract, not COMEX USD/troy oz |
| Silver (`SILVER`) | ₹ / kg | MCX futures contract, not COMEX USD/troy oz |
| Copper (`COPPER`) | ₹ / kg | MCX futures contract, not COMEX USD/lb |
| Aluminium (`ALUMINIUM`) | ₹ / kg | MCX futures contract, not COMEX USD/metric tonne |
| Crude oil (`CRUDEOIL`) | ₹ / barrel | MCX futures contract, not Brent/WTI physical benchmark |
| Natural gas (`NATURALGAS`) | ₹ / MMBtu | MCX futures contract, not Henry Hub or Asian LNG import |
| Steel rebar (`STEELREBAR`) | INR per contract-specified quote unit (confirm) | MCX rebar, **not** US Midwest HRC; no silent unit assumption |

EOD readiness is seven calendar days, not a live tick. Dates/expiries in the future are rejected. A 1-day change uses `PCP` of the **same contract** or a previous close of the exact expiry contract; it is not calculated across a roll. Zero-volume settlements are tagged. Imported file authenticity remains unverified regardless of freshness. This dataset supplies explanatory **non-actionable** India value-chain observations only; it is not used to certify the six-factor Macro core, or place any order.

## Which external sources are actually automatic?

| Source | Automatic route | Caveat |
|---|---|---|
| MCX website | **No** | Must use operator-downloaded file or permitted/licensed feed |
| Authorized Upstox/Angel MCX broker | Opt-in via exact contract configuration | Requires broker entitlement and working credentials |
| Official US Treasury | Yes, for US 10Y / 3M daily par yield | API/network reachability and publication lag apply |
| Yahoo Finance | Existing V8 with yfinance fallback for cross-asset futures and USD/INR | Unofficial/undocumented access can be blocked or rate-limited; no guaranteed license |
| Investing.com | **No automated scraping** | Only add a vendor adapter after obtaining suitable licensed API/feed access |
| RBI | Existing official dated repo-rate reference | Current level does not prove a 5-day causal policy change |
| NSE/Upstox FII/DII | Existing source-qualified flows engine | Requires current authenticated/source-qualified observations; MCX cannot supply these |

## Operator acceptance

Run `start.bat`, then `Run_Windows_HTTP_Acceptance.bat`. Run `Refresh_Macro_Metals_Flows.bat` on a Windows host able to access upstream providers; inspect the per-factor dates/status in `output/market_feed_refresh_report.json`. No code-only unit test demonstrates live exchange-data reachability, market-data licensing, live order safety or profitability.
