# AlphaPulse Quant v6.6.0 — Source Merge / Functional Release Notes

**Master:** AlphaPulse v6.5.1 Hybrid Final Full System.  
**Other audited sources:** v6.5 Hybrid Enterprise Pro (A), v6.5 Hybrid Final 2026-11-06 (C). The v6.5.1 master and C share most of their implementation. No older unsafe live order code was merged.

## Decision matrix: retained, integrated, intentionally not merged

| Domain | Decision | Evidence / behavior |
|---|---|---|
| Frontend | Retain master one-page 11-view Pro Terminal | `/pro` HTML + `static/hybrid-ui.js`; operations sections added for coverage, reference upload, paper MTM; browser-only data, no duplicate quote-polling process |
| Scanner and indicators | Retain master S1/S2, research, backtest | No replacement with older A engines with incompatible interfaces or unproven P&L parity |
| Ranking | Restore A's `rank_percentile` safely | Numeric cross-sectional rank; `est_win_prob` and `kelly_half_pct` remain unavailable/NaN rather than fabricated |
| Enterprise throttling | Restore telemetry names only | `angelone_orders` and `upstox_orders` are rate-budget descriptors, *not* enabled API trading routes |
| Exchange calendar | Restore conservative special-session interface, correct A's timing | NSE/CMTR/76941, 19 Oct 2026, Muhurat 8 Nov cash continuous 14:20–15:40 IST; A's former 18:00–19:00 interval was erroneous. Special sessions disabled by default |
| Paper lifecycle | Retain and strengthen B close-only path | B is superior to A/C for paper position-reduction and auditable close-only tickets |
| Kill switch | Fix opening/closing split | New exposure always blocked when active; strictly paper risk-reducing close-only reconcile allowed. No live-execution paths unlocked |
| Cash limit price | Add indicative NSE reference tick validation | Decimal-safe reference-band check with disclaimer; real per-scrip monthly tick/price band remains missing |
| Broker tick safety | Retain authenticated 10-second quote matching; improve diagnostics | Cannot set execution tick through public browser payload, neither cached history nor stale data is accepted for fills/valuation |
| Universe | ISIN import and evidence-based coverage instead of implied full mapping | `quality_control.py`, `/api/universe/coverage`, `/api/universe/master/import`; imports do not overwrite trusted symbol-token map |
| Market cap | Remove fabricated numeric fallback values | Unknown market-cap numbers stay unknown/null rather than 0 or ₹120 crore |
| Paper mark-to-market | Add verified-source indicative read | `/api/paper/mark-to-market` checks freshness and skips unsupported/missing tick prices |
| Fundamentals | Retain B/C user-provenance annual importer | No fabricated automatic filing feed or implied certainty about multibaggers |
| Startup | Consistent build version and fail-closed port check | `start.bat`, `/api/health`, `tools/open_when_ready.py` must all report v6.6.0 |
| Verification | Extend focused safety suite; activate legacy tests | `tests/test_v66_integrated_release.py` and `tests/test_cross_legacy_v6.py`; complete verification command in README |

## Exchange and safety references

- Official NSE consolidated cash-market circular (`CM/TRADING`): https://nsearchives.nseindia.com/content/circulars/CMTR76941.pdf — Muhurat cash schedule, 8 November 2026, session 14:20–15:40 IST. Date/time applies to cash only; do not extrapolate to other segments.
- NSE circulars / security-master guidance: verify current per-security cash tick size from **official contract/security files**, not merely published price-dependent reference bands or this package.
- Brokers/exchange may impose additional market-data entitlements, order permissions, margin rules, exchange holiday exceptions and 2026 API algo framework requirements. No blanket compliance certification is claimed.

## Known remaining P0 and P1 blockers

**P0 for any real-money deployment:** current broker-authoritative equity/F&O contract master, reliable comprehensive authenticated market data, broker-grade OMS order status/fill/position reconciliation, audited stoploss/target/kill execution across disconnect/restart, current exchange and broker trading permissions and regulatory authorization, realistic backtesting/forward testing, and independent security/reliability tests. **P1:** automatic fundamentals filings with provenance, modern option Greeks/expiry and market microstructure, intraday multi-timeframe Pine parity, continuous streaming universe coverage, load testing, corporate actions, outstanding catalog ISIN gaps, and Windows-specific browser regression on the user's PC.

**This is a complete installation package for currently implemented constrained workflows, not a certification that every requested autonomous trading feature exists.**
