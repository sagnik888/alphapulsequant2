# v6.6.1 Integration, Risk Mathematics and Verification

## Verified architectural boundaries

The Windows launcher starts a **single** FastAPI application (`api.py`) on loopback port 6080, serving the canonical integrated HTML/JavaScript terminal at `/pro`. Its two supplemental JS modules are `static/pro-unified.js` (operator actions and order journal) and `static/hybrid-ui.js` (position risk, fundamental screener and data provenance). The backend calls research modules in `swingscreener/`, quote adapters in `angel.py` and `market.py`, SQLite connection/migration in `api._connect`, paper OMS/RMS in `hybrid_core.py`, source-based fundamentals in `hybrid_fundamentals.py` and the dated-session validator in `swingscreener/sessions.py`. All simulated price fixtures exist **only in tests**.

### APIs and token handling

- Public/read-only: `/api/health`, `/api/safety`, general universe and history/research results (except sensitive account-like views).
- Protected reads: `/api/oms/orders`, `/api/paper/positions`, `/api/paper/fills`, `/api/paper/mark-to-market`, `/api/data/quality`, `/api/audit/verify`, `/api/fundamentals/screen`.
- Protected mutations: `/api/run/<kind>`, `/api/stop[/<kind>]`, `/api/sectors`, `/api/order/place`, `/api/order/modify`, `/api/paper/close`, `/api/paper/protection`, `/api/paper/reconcile`, `/api/fundamentals/import`, `/api/universe/master/import`, `/api/calendar/import`.
- Header: `X-AlphaPulse-Token`, set in the UI in Operations & Access. The HTML scan and study controls use authenticated fetch so authorization does not break the scanner.
- Live order/position conversions disabled irrespective of credentials. This is an internal research/paper trust boundary, not a third-party penetration test.

### Paper-order workflow and invariants

1. Operator supplies NSE cash symbol, qty, buy/sell side, LIMIT price, **mandatory initial stop** and optional target. Local preview is informative; backend RMS is authoritative.
2. Backend verifies symbol/token reference, side, tick alignment, size, exposure, existing position, cost/risk limits and kill switch, then persists a `PAPER_PENDING` intent and ledger audit. The only buy/sell broker-order calls remain disabled.
3. The simulation does *not* fill at placement. On a later explicit `/api/paper/reconcile`, backend demands a fresh authenticated Angel One cash last-trade tick with correct token and timestamps, and simulates a crossing of the limit. It persists fill/fee, signed position quantity, weighted average cost, stop, target and risk.
4. The operator can amend an unfilled pending intent; the entire amended ticket is rechecked against RMS. The operator can tighten a position stop and edit a valid target; the new protection is audited.
5. A subsequent operator reconciliation may simulate an SL/TP exit **only on a trusted tick timestamp newer than the protection update**, not on historical or unrelated quotes. Existing pending order on that symbol suppresses a concurrent protection simulation.
6. Stop-side price assumption is conservative: long stop `min(stop, observed_price)`, short stop `max(stop, observed_price)`. Target assumes requested target, never a better sampled tick. Quantity is bounded to current signed position. All fills/position changes and audit events are persisted in one SQLite transaction. Repeated reconcile on flat position cannot create duplicate closes.
7. The kill switch rejects new opening intents but permits explicit, position-bounded *risk reduction* in paper simulation. It is not a broker emergency-liquidation switch.

### Quantitative definitions

- `signed_qty` >0 long, <0 short; `notional = abs(qty) × price`.
- A long risk stop distance: `max(entry-price_stop, 0)` per share; short: `max(price_stop-entry, 0)`. `heat = Σ |qty_i| × stop_distance_i` in ₹, on simulated positions and queued intents according to RMS.
- When closing signed quantity `q`, theoretical price P&L = `(exit_price - avg_entry_price) × q`; estimated transaction charges on exit = `abs(q) × exit_price × configured_fee_pct / 100`; realized net adds the price P&L less exit fee. Entry fee is already separately booked in position fees and baseline ledger accounting. Avoid treating this toy fee model as certified total net brokerage P&L.
- Fresh-tick unrealized long P&L = `qty × (last_price - avg_entry_price)` (negative qty naturally covers short); missing/expired tick => **unavailable**, not zero.
- Fundamental `ROE median` = median of each comparable observed fiscal-year ROE; `FCF conversion % = 100 × Σ(free_cash_flow) / Σ(PAT)` when comparable years and positive ΣPAT. Invalid/absent financial statement fields are not filled with invented figures.
- Any safe-expression division by zero, `%0`, log of nonpositive, sqrt of negative or non-finite function inputs produces NaN/missing values; math does not replace undefined with fabricated price signals.

### Future NSE session calendar contract

**2026** hard-coded published regular market calendar is supported (including optional Muhurat session). For years beyond the bundled calendar, the research data quality API explicitly states an unsupported/unknown exchange calendar rather than treating an old daily bar as fresh. To add a year, the operator may import a UTF-8 JSON, e.g. below. **Dates in this example are test placeholders only and MUST be replaced with checked NSE calendar dates before actual research use.**

```json
{
  "year": 2027,
  "source_document": "Official NSE CM holiday circular reference to be independently verified",
  "holidays": [],
  "special_sessions": []
}
```

The import validates shape/year/source, writes `data/exchange_calendars/nse_cash_YYYY.json`, and labels it `USER_IMPORTED_REFERENCE_NOT_INDEPENDENTLY_VERIFIED`. **Do not upload an empty 2027 calendar and treat it as factual**. It does not establish F&O expiry days, special trading session times, exchange tick sizes or broker session availability.

### Operational security and migrations

- Existing operational ledger should first be shut down and backed up. The automatic in-place schema migration adds `stoploss` and `target` to older nine-column position schemas, preserves v6.5.2 eleven-column tables and records schema migration 661. SQL inserts name their columns explicitly.
- If SQLite path is unavailable, boot rejects it instead of switching invisibly to a new temporary database.
- Token and ledger are generated at first launch in `output/`; **the distributed ZIP contains only `output/.gitkeep`**. Never commit or share your live operator token, `.env`, `.sqlite3-wal`, or `.sqlite3-shm`.
- Run `python tools/verify_release_manifest.py` to verify all shipped bytes; preserve copied database separately and do not overwrite old operational state before verification.

### Validation status

The offline harness covers SQLite migration, broker-quote mock inputs, conservative price arithmetic, kill-switch, idempotency, route auth, ROE/FCF, formula errors, future-year staleness and HTML/JS contract. No connected NSE/Angel One live test, full load test, licensed feed check, real money orders, exchange compliance audit, actual slippage/partial fill proof, Windows GUI smoke or exact source Pine indicator parity was conducted. Treat those as **explicit blockers** to production live deployment.
