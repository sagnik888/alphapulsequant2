# AlphaPulse Quant v7.2.2 — Cash Equity Research Upgrade

## Source and scope
Built from the distributed v7.2.1 cash-equity research/paper application. NSE/BSE CASH equities only; broker order mutations remain blocked. The three uploaded DOCX research reports are preserved under `reference_reports/` and unchanged.

## Implemented, independently re-tested
1. **Strict VCP research detector** (`cash_strategy_v722.strict_vcp`): identifies actual confirmed swing-high/swing-low legs, requires at least two non-overlapping progressively shallower contractions, final contraction <=12%, 5-bar/50-bar volume dry-up <=0.75 and close over 20-day pre-breakout pivot on RVOL >=1.5. All limits are *research heuristics*, not empirically optimal cutoffs.
2. **Pocket-pivot structure** (`cash_strategy_v722.pocket_pivot`): exceeds actual max down-day volume during previous 10 bars, rising EMA10, proximity to EMA10 or SMA20, rising bar, no >8% base extension. Absence of down days is UNKNOWN, not a fake zero-volume baseline.
3. **Real 1W+1D+15m calculation** (`cash_strategy_v722.mtf_confluence`): three independently supplied chronological OHLCV datasets and as-of timestamp required; rejects open, stale, off-grid, other-session or future 15m candles. No 15m value is derived from daily data; this is a read-only research diagnostic, not an automatically populated 3,226-stock stream.
4. **Optional structural gates** in `swingscreener.setups.Params`: `require_strict_vcp`, `require_pocket_structure` (default false to preserve the independently unvalidated historical strategy). The daily scanner now adds latest-bar flags `vcp_confirmed` and `pocket_structure_confirmed` only when it has enough observed daily candles; no false historical backtest is generated.
5. **Evidence-conservative scorer**: absent MTF/residual-momentum/ER inputs no longer receive neutral/favorable bonus defaults.
6. **Frontend + API integration**: three new source-gated methods in the existing Quant Laboratory through the protected `/api/equity/quant/{method}` endpoint; no new login, order ledger or background network scraper.
7. **Startup/release version correctness**: backend health and Windows helper both match v7.2.2; release manifest points to V722; date-sensitive historical test fixture fixed without changing store logic.

## Test evidence
- 297/297 Python tests in `tests/test_v6*.py tests/test_v7*.py` (separate completed process)
- 29/29 Python tests in `tests/test_cross_legacy_v6.py` (separate completed process)
- 326/326 total completed assertions across those two runs; combined single-process runner has previously lingered and is not claimed as clean-shutdown certified.
- All shipped `static/*.js` passed Node.js syntax checks.
- New API endpoint: anonymous 401, valid token + missing fields 422, valid/complete strict VCP 200.
- Three methods' HTML option, JavaScript input schema and backend route matched.
- No live authenticated NSE/BSE account or full Windows GUI session was tested in this environment.

## Unresolved limitations — DO NOT MARKET AS COMPLETED
- Full 3,226 reference stocks **not** certified as exchange-verified, price-feed-ready or chart-ready. Last verified paper symbol mappings remain a tiny subset; source master is not automatically an entitled live quote feed.
- The new 15m confluence calculator is available for supplied timestamped bars; it is **not** yet integrated as an automatic full-universe intraday streaming engine.
- Strict VCP and pocket pivot are formula-based confirmation hypotheses. No independent Indian-market forward-paper or OOS validation of higher accuracy/win-rate exists. Neither 0–100 scores nor confirmation flags are win probabilities.
- FPI/FII/DII attribution requires source-published shareholder changes, independently classified participants and effective-dated filings. Existing data proxies must remain labeled inferred/unconfirmed.
- The funded cash paper OMS still uses authenticated last-price full-fill estimates. L1 partial-fill calculations are **read-only research scenarios**; there is no certified exchange-like partial-fill, queue or settlement ledger.
- Market regime/knife filters have research safeguards but no live execution guarantee; exhaustive restart/disconnect/source-failure testing on Windows remains to be done.
- Historical candle and chart identity checks cannot establish market-data coverage in the absence of authorized provider entitlements.

## Safe intended workflow
Research universe -> source-verified price/filing observations -> horizon-appropriate setup and negative gates -> research-only VCP/pocket/MTF diagnostics -> strategy validation -> separately authorized PAPER-only order engine (fresh authenticated quote required). **No broker real orders.**
