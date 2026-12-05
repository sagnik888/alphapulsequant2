# v6.6.0 — Executed acceptance evidence and limitations

**Performed:** 6 Nov 2026. Host: sandbox Python + Node, without live broker credentials, current NSE exchange feed, or Windows interactive GUI. All API broker interactions in this release gate use offline stubs/mocks. Running the package on the user's Windows machine is a separate, still-unperformed acceptance requirement.

## Verified release gates

| Gate | Executed command / method | Result |
|---|---|---|
| Expanded full suite (v6.4 + v6.5.x + restored legacy + new v6.6) | `python -m pytest -q tests --disable-warnings` | **99 passed / 0 failed** in 142.88s |
| Focused recent backend/security/quality suite | `python -m pytest -q tests/test_v65_hybrid_integration.py tests/test_v64_guarded_research.py tests/test_v64_unified_terminal.py tests/test_v66_integrated_release.py --disable-warnings` | **70 passed / 0 failed** in 10.18s |
| JavaScript syntax | `node --check static/hybrid-ui.js` plus `pro-unified.js` and `pro-chart-lite.js` | Passed |
| Python compilation | `python -m compileall -q api.py quality_control.py hybrid_core.py swingscreener tools tests` | Passed |
| Release ZIP CRC / structure and SHA256 source manifest | `zipfile.testzip()` plus `python tools/verify_release_manifest.py` | See packaging verification and printed verification output |

## Specific independent assertions exercised

- Version matching: `/api/health`, `/api/safety`, OpenAPI and Pro frontend advertise v6.6.
- Auth: private read paths (`/api/data/quality`, `/api/universe/coverage`, `/api/paper/mark-to-market`) reject anonymous calls; master import requires token; insecure origins/hostnames rejected.
- Historical corpus: 38,003 bars / 7 instrument tokens; unverified full-market coverage clearly false; unconnected broker has zero fresh quotes.
- Universe: original 3,226 rows preserved; 1,087 reference records unmapped; 1,040 missing numeric cap values displayed null, not synthetic.
- CSV: EQ-only valid symbol and ISIN import; malformed values, duplicate conflicting symbol/ISIN, missing columns and NUL rejected. Imported EQ file does not change immutable broker token mapping or authorize trades.
- Paper entry/exit: idempotent LIMIT order controls; strict paper-only route; authorized later tick required; trusted feed and exchange/receipt time ordering validated; simulated gross exposure/stop heat and paper close-only quantities audited.
- Kill switch: opening new paper orders rejected while active; pending opening fills don't clear; explicit risk-reducing paper closes allowed, and no simulated position reversal; hash audit consistent.
- Mark to market: only trusted fresh quote; stale/untrusted absent values lead to intentionally unavailable total P&L rather than fabricated prices.
- Published reference cash tick: rejects ₹1,500.03 where ₹0.10 step is applicable as a paper approximation. These bands are not live authoritative security-file tick sizes.
- Special session: 8 Nov 2026, 14:20–15:40 IST accepted only when explicitly opt-in; old erroneous 18:15 Sunday interpretation rejected. No assumption that any derivative exchange is open simultaneously.
- Ranking returns cross-sectional percentile but does not transform a heuristic score to a purported calibrated probability/Kelly size.
- Legacy quantitative scanner, event, backtester and existing API paths retained and run under expanded tests.

## Verification does NOT establish

- **No Windows 11 interactive acceptance**: no real Windows login, actual start.bat installation, visual screenshot diff, extension integration or realistic simultaneous dashboard load test.
- **No live broker API/data availability validation**: cannot assert Angel One credential handshakes or permitted websocket subscription capacity; no Upstox production failover proof.
- **No real trade support**: live broker order placement/conversion disabled; `PAPER` fills use simplified last-price limit crossing, not queue/depth/slippage/partial-fills/exchange-matched orders.
- **No production automation**: automatic broker stops, guaranteed liquidation on disconnection, corporate-action adjustment, exchange margin/option Greeks/expiry, full-rate distribution across thousands of securities and crash recovery require further development.
- **No signal-quality certification**: not an independent OOS/walk-forward, adverse-market, data-leakage, survivorship-bias or strategy profitability evaluation. Pine-vs-Python candle-by-candle parity isn't certified.
- **No complete live market**: bundled catalog dated historical; only seven tokens in historical price cache, no broad real-time feed.
- **No guaranteed safe NSE pricing**: reference-band tick is intentionally indicative, security-specific official daily/monthly rules and exchange contract file must override in a future legitimate real-order system.

## Installation acceptance still required on owner's machine

Unzip clean package; launch `start.bat`; verify only http://127.0.0.1:6080/pro is opened; inspect browser console, frontend sections, authorization and state persistence; run `test.bat`; import a legitimate locally downloaded official EQ reference and verify its ISIN coverage; connect **read-only quotes** only after reviewing credential handling; test paper fill/close with an authenticated quote or keep it pending. Never enable broker live order routing in this package.
