# AlphaPulse Quant v7.2.10 — Automatic Macro Sources and Refresh Audit

**Date:** 12 November 2026  
**Base:** User-provided AlphaPulse Quant v7.2.9 Macro & Flows Source Repair Windows ZIP  
**Scope:** Actual macro source acquisition, dashboard behavior, API authorization, timestamp/session integrity, and backward-compatible research/paper controls.

## Root causes in v7.2.9

1. `fetch_live_macro_indicators(..., force=False)` loaded only memory/disk observations; outbound Yahoo was called exclusively when `force=True`.
2. `api.py` had no scheduled macro-source worker. The dashboard's first request therefore generally had no current observations.
3. The browser intentionally switched to `crude_spike` if the six required factors were incomplete. Although correctly labeled hypothetical, this hid the status of the live acquisition pipeline.
4. There was no broker-first macro series adapter. The stock screener's broker routing does **not** automatically cover international Brent, Henry Hub, U.S. Treasury yield benchmarks, or true spot FX.
5. The general Yahoo daily frame normalized U.S. market sessions to IST dates. An evening U.S. close could consequently appear to be dated the following day in India.
6. Several old tests presumed a SQLite historical cache existed in the source ZIP. The supplied v7.2.9 archive does **not** include that database. The live API accurately reports zero bundled bars.

## Implemented in v7.2.10

- **Automatic nonblocking worker** starts after the local backend launches, with a two-second initial delay and regular refresh attempts every 15 minutes. `MACRO_AUTO_REFRESH=0` disables automatic source access. It is disabled in isolated Python tests to prevent uncontrolled outbound calls.
- **Per-factor broker-first routing** attempts Upstox and then Angel One **only** if an instrument is explicitly mapped as the same benchmark, with the same quote currency/unit and compatible instrument kind. Read-only historical daily data is used; neither broker is assumed to provide every macro instrument.
- **Yahoo fallback** independently attempts `BZ=F`, `CL=F`, `NG=F`, `INR=X`, `^TNX`, and `^IRX` when an appropriate broker historical series is unavailable or fails validation. `^IRX` remains a *U.S. 13-week T-bill yield proxy*, not the Federal Reserve policy target rate.
- **Source provenance** includes last exchange-session date, source identity, provider attempt outcomes, value, and explicit operator-mapping provenance for broker records. Missing/bad values remain blank.
- **Future/stale protection** rejects quotes that lack sufficient genuine dated history, come from future dates, have invalid numeric values, or exceed the daily freshness window. Latest available does not imply real-time. Actual broker or Yahoo entitlements/data-feed reliability cannot be certified offline.
- **Cache recovery** preserves individual previously fetched *still-date-valid* factor observations after a failed refresh with the original date and source, and labels them as recovered rather than re-fetched. Failing a refresh cannot silently fabricate a newer quote.
- **Native market date handling** requests U.S. Yahoo daily data using its own exchange trading-session date rather than converting a late U.S. close into the next calendar date in India.
- **Frontend behavior** leaves the picker at observed/live instead of substituting the crude-shock preset and polls the source status every 15 seconds while the dashboard remains open. Removed the duplicated JavaScript scenario fixture table.
- **Access controls** still require the local operator token for manual `refresh_live=true`; public read-only observed-status requests do not execute external calls. All live broker order mutations stay disabled.
- **Policy exception:** India's RBI repo value remains an explicitly dated official RBI reference, **not** a Yahoo or Indian broker quote. The India 10-year G-sec / India–US yield spread are left unavailable absent genuine matching sources.

## Realistic provider coverage

| Macro factor | Broker-first possible? | Fallback | Important qualification |
|---|---|---|---|
| Brent oil USD/barrel | Only with a genuinely equivalent entitled benchmark | Yahoo `BZ=F` | INR-denominated MCX crude is not the same benchmark |
| WTI oil USD/barrel | Only if exact underlying & unit match | Yahoo `CL=F` | Do not silently convert MCX crude to WTI |
| Henry Hub gas USD/MMBtu | Only with exact benchmark & currency | Yahoo `NG=F` | Indian natural-gas contracts can differ materially |
| USDINR INR/USD spot | Only with actual spot/reference quote | Yahoo `INR=X` | CDS futures must not masquerade as spot FX |
| U.S. 10-year Treasury yield | Usually unavailable from Indian retail broker | Yahoo `^TNX` | Yield is converted to percent where source conventions require it |
| U.S. 13-week T-bill yield | Usually unavailable from Indian retail broker | Yahoo `^IRX` | Not the Fed target policy rate |
| RBI repo rate | Official dated reference | No automatic broker/Yahoo substitute | Independent official RBI source update remains a further integration task |

**Mapping format:** Add optional `MACRO_BROKER_MAP` JSON to local `.env`. Each factor mapping must contain `benchmark` (exact factor ID), `unit`, `kind` and either `upstox.instrument_key` or `angelone.exchange` + `angelone.symboltoken`. The adapter never invents broker symbol IDs or claims to verify the actual exchange contract behind an operator-supplied mapping.

**Source API documentation:** https://upstox.com/developer/api-documentation/get-market-data-feed/ and https://smartapi.angelone.in/docs . Broker APIs are limited to entitled supported instruments, not all global macro benchmarks.

## Test boundaries

- Automated tests use **synthetic fixtures exclusively in the test suite**, never inserted as runtime market data.
- Tests cover valid broker selection, invalid benchmark/units rejection, stale broker→Yahoo fallback, no Yahoo call after successful broker factor acquisition, independent factor failure, safe cache reuse, exchange-session date, hypothetical scenario separation, API protection, and internal scheduler cadence.
- There were **no supplied authenticated broker tokens or independent live-market credentials**. A real US-market Yahoo/Upstox/Angel One fetch is **not certified** by mock tests. Provider firewalls, data availability, contract entitlements and rate limits remain external dependencies.
- The original v7.2.9 ZIP **does not include** the historical SQLite bar cache that older documentation mentioned. It is not silently restored or replaced with fictitious history.
- Live-money OMS, exchange-native protective stops, full Windows 11 cold-install and independent strategy profitability remain outside this macro-source change and are **not certified**.

## Installation

Extract the new ZIP into a **clean** folder. For Yahoo fallback only, no broker macro instrument mapping is required. For broker-first macro factors, set real authorized instrument mapping and any relevant broker credentials in your local `.env`, never in the distributed ZIP. Run `start.bat`, open the single `/pro` terminal and inspect each Macro factor's provider, date, status and attempted fallbacks. Successful source retrieval requires actual internet access.

## Final execution evidence

**Focused regressions, from the freshly extracted release:** 32/32 passed (13 new broker-first/auto tests, 11 source-integrity tests, 8 macro/flows repair tests). The new cases include broker candle payload decoding, exact Upstox instrument-key URL encoding, Angel exchange-token routing, native U.S. trading-session dates, source fallback, and automatic scheduler cadence. JavaScript syntax verification with Node passed.

**Real local HTTP smoke:** six routes passed: `/api/health` (200), `/pro` (200), `/api/macro/analyze?scenario=live` (200, honest unverified status without connected data), `/api/macro/analyze?scenario=crude_spike` (200 with 28 hypothetical sub-industries), `/api/macro/analyze?scenario=live&refresh_live=true` (401 without operator authorization) and `/api/flows/status` (200).

**Legacy-system regression result:** 28 legacy test files passed in the first 15-second-per-file run, two long-running files timed out at that artificially short limit, and one file had an expectation that a historical database existed. After allowing up to 140 seconds, `test_v65_hybrid_integration.py` passed 29 tests and `test_cross_legacy_v6.py` passed 24 tests but failed 5. The five failures are legacy expectations of prebundled chart bars and acceptance of unregistered synthetic scanner symbols—not evidence that the new macro adapter itself fails. `test_v721_new_reaudit_fixes.py` passed 6 and skipped 1 cache-dependent live-data workflow because the source ZIP did not bundle that cache. **Do not describe this as a fully passing legacy application regression suite.**

**Fresh-release integrity:** release ZIP source manifest and archive integrity were checked. The independently verified immutable-file checksum count and ZIP filename are in the accompanying release instructions.

**Outstanding external evidence:** no real connected market-data subscription, live broker instruments, local Windows first-run, or independent Yahoo reachability verification was available in the audit environment. The adapter is implemented and fixture-tested, but successful live-market acquisition in the user's environment is conditional on authorization, accurate mapping, internet connectivity, vendor availability and applicable data licensing.
