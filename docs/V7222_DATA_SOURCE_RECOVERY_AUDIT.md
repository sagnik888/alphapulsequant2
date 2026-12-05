# AlphaPulse Quant v7.2.22 — Source Recovery and Data Integrity Audit

Date: 13 November 2026. Base: v7.2.21 Unified Master + Filter Integrity ZIP.

## Scope

Preserved the single Full Pro terminal, cash-equity scanner/research, safeguarded paper-ledger features, existing source adapters, 28-sub-industry core Macro analysis, five optional metal factors, 12 metal value chains and historical SQLite cache. Changes affect Yahoo V8 recovery, market-flow provenance and diagnostic fidelity. **No live broker orders are enabled.**

## Source root-cause and corrections

1. **Yahoo edge failover:** The old Yahoo V8 implementation selected either `query1` or `query2` once and repeatedly retried the same edge. A single edge blocked by 403/404/5xx/transport errors caused the factor acquisition to return empty even if the other official Yahoo edge was reachable. The new code alternates both Yahoo-owned hosts over the bounded retry window, charges every request to the existing provider rate limiter, and returns no observation if all attempts fail. The yfinance fallback and original validation remain intact.
2. **Misleading Yahoo diagnostics:** The old read-only provider probe checked `USDINR=X`, while the production Macro source actually requests `INR=X`. The probe now checks the same ticker as the live factor. This does not establish access to the other ten factors.
3. **NSE probe false failures:** The old NSE connectivity probe made a cold request without exchange-cookie initialization, whereas the actual NSE flow downloader warms an NSE session. The probe now primes an official NSE session for actual network requests. Injected test responses remain isolated and never make extra calls.
4. **Unverified institutional aggregate risk:** A populated legacy FII/DII cache could generate ordinary 5/20-session sums even when one or more contributing observations lacked accepted Upstox/NSE provenance. The API now separately reports `verified_fii_5d`, `verified_dii_5d`, `verified_fii_20d`, `verified_dii_20d` and `rollup_source_quality`. These are unavailable unless all contributing sessions have an accepted source. Legacy totals remain for backwards compatibility and must not be represented as source-certified flows.
5. **Regression coverage:** Added adverse Yahoo 403, transport failure, both-host-unavailable, provenance-complete and provenance-missing, and fail-closed Macro source tests. Tests use controlled fixtures only.

## Actual data availability

The clean local test environment has no authorized broker credentials and cannot make outgoing HTTP requests to NSE, Yahoo or Upstox; direct attempts returned connection errors. Therefore **external data retrieval could not be certified**. No prices or institutional transactions were fabricated or bundled to make the dashboard look populated. A valid installed broker session and accepted provider history are necessary for observed data. An invalid global benchmark must never be silently replaced with a different MCX contract or with a guessed conversion.

The 3,226-row market-cap file is a historical reference universe, *not* an active authenticated 3,226-security feed. The bundled 38,003 historical SQLite bars are not current broker ticks. The real-time quote dashboard reports zero fresh authenticated cash ticks when the broker has not authenticated, which is a correct readiness limitation rather than a price calculation failure.

## Certification boundaries

- Original core Macro and metals overlays are preserved; their live values remain dependent on source freshness, historical continuity and genuine asset units.
- NSE FII/DII official source retrieval is still dependent on upstream access or an Upstox analytics/access token.
- Live prices for an entire stock universe and a true authenticated brokerage streaming session were not established.
- Native Windows 11 cold-start and all interactive browser workflows were not performed on a Windows host. Local HTTP routes and JavaScript syntax were exercised.
- Real-money OMS, independent protective stops, reconciliation, and emergency control certification remain outstanding; orders remain locked.

## Test and release evidence

**Executed:** 639/639 Python regression tests passed across 49 isolated files, zero skipped or failed. Six new source tests passed, and a broader 27-test acquisition/diagnostic set passed. Real loopback HTTP acceptance: 9/9 passed, including Macro, Flows, source diagnostics and protected order route. Static JavaScript parsing: 12/12 scripts passed. The source archive is freshly extracted and hash-verified below. This is not a successful live-feed check. A passing mocked-provider test proves algorithmic handling of that response, not access to or entitlement for the real provider.
