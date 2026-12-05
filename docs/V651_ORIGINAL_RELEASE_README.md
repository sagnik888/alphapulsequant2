# AlphaPulse Quant v6.5.1 HYBRID — One Pro Research Terminal

**Build date:** 6 November 2026 IST. **Contents:** Complete source, local frontend, research engines, paper-only OMS, risk and audit modules, optional source-tagged fundamentals screen, Python tests, and Windows launchers. This is a **research and guarded paper-simulation build**, not a production-approved live automated trading platform.

> **Critical:** LIVE/AUTO broker order placement, modification, cancellation and position conversion are **hard-disabled** at the HTTP/API layer. The original v6.3 pathways are not restored. Do not enable live trading by setting environment variables. Real-money trading also requires broker authorization, exchange-approved controls, independent penetration/operational testing and verified instrument/data feeds.

## Install on Windows 11

1. Install **Python 3.11+** and tick **Add Python to PATH**. Internet access is needed for the first install of the Python packages.
2. Extract the entire ZIP into a writable directory, preserving the `AlphaPulse_Quant_v6_5_1_Hybrid_Final` folder.
3. Double-click **`start.bat`**. It automatically creates `.venv`, installs dependencies as needed, and starts the backend on `127.0.0.1:6080`.
4. The browser will open **http://127.0.0.1:6080/pro** only after the v6.5 health endpoint reports that this exact version is running. `start.bat` **fails closed when port 6080 is already occupied** (prevents mistakenly opening an old v6.3/v6.4 dashboard). If you get an occupied-port message, close the older terminal first.
5. In the single Pro Terminal, open **Operations & Access** and paste the operator token from `output/operator_token.txt` (generated at first start). Never share it. Sensitive actions and reads are restricted to local loopback, approved browser origins and the token.
6. To enable supported broker **data/quote** operations, copy `.env.example` to `.env` and fill **your own** Angel One / optional Upstox credentials. Do not share `.env`. Credentials do **not** enable live order submission.
7. Run **`test_v65.bat`** or `python tools/run_offline_tests.py` to run all included offline acceptance tests.

Use `http://127.0.0.1:6080/pro` as the **only application**. The `/tv` and `/classic` paths redirect to individual Pro Terminal views. There are no duplicate full app frontends to maintain.

## What this hybrid integrates

**Retained from v6.4:** unified 11-section frontend, one shared FastAPI server and OHLCV pipeline, S1+S2 technical engines, restricted Pine subset, historical charts/drawings, daily/swing and intraday scanners, backtests, research, sector/flows, broker quote adapters, rate-limit telemetry, cached historical bars, source-aware chart metadata, local token auth, loopback-only access, and hard live-trading lock.

**Rebuilt from v6.3 concepts (do not copy its insecure implementations):** `/api/rms/status` and `/api/audit/logs`, plus hard pretrade paper-RMS constraints, protected immutable SHA256-linked audit records, paper matched-fill ledger, fee-estimated realized P&L and paper positions. All exposed in the Pro Terminal without a second scanner or frontend.

**Hybrid research additions:** `/api/fundamentals/import`, `/api/fundamentals/screen`, `/api/fundamentals/status` for provenance-tagged multi-year annual financial CSVs; security tests, regression tests, and fresh-tick paper fill matching. The fundamentals files are **not** bundled and no stock is ranked on invented financials. Use the empty `static/fundamentals_import_template.csv` template.

**v6.5.1 close-only repair:** Added a token-protected `/api/paper/close` LIMIT route and integrated paper-close form to reduce an existing simulated cash position without possible reversal or additional portfolio gross/stop-risk reservation. Other outstanding orders in the same symbol must be cancelled or filled first. Existing plain BUY/SELL paper intents cannot silently close and reverse positions. These are **hypothetical** closes requiring a subsequent authenticated Angel One tick and manual reconciliation; there is no real broker exit. The daily realized P&L breaker uses the **Asia/Kolkata session date**. The paper matching token map is immutable and can't be altered by editable watchlists; watchlist mutations now require operator authorization.

### Research modules already included

- **Screener & Technical:** Breakout, RS Leader, Pullback, Bounce; VCP, Pocket Pivot, RSI, ADX, MACD, SMA/EMA, supertrend, CMF, MFI, OBV, AVWAP, 15m VWAP and opening-range setups.
- **TradingView study:** Local chart UI, unified signal engine, S1/S2, restricted user Pine subset. Not full TradingView Pine v6 execution parity or TradingView's proprietary frontend.
- **Research & Backtest:** Historical event backtests, costs, sector/macro/flow overlays, contextual mean reversion, research ranking, Top-25 indicator movements (from completed scans, not full-coverage live tick monitoring).
- **Paper OMS & RMS:** Authenticated limit intents, original-request idempotency, amend/cancel, persisted kill switch, single/order-gross/heat/sector/count/daily-loss constraints, audit chaining. Only mapped cash-reference symbols can open paper intents; derivative contracts require a verified contract master not provided here.
- **Paper matching:** On explicit operator reconciliation, only a **subsequent, fresh, authenticated Angel One tick** (verified timestamp, 10-second age, mapped NSE cash symbol) can mark a pending LIMIT paper order as a *simulated* fill at its limit. It does **not** represent a real order-book match, bid/ask spread, partial fill, slippage, stop execution or broker fill. No connected broker feed → paper tickets stay pending.
- **Fundamental candidate screen:** Import source-tagged annual statements and assess 3+ years of revenue/PAT/EPS growth, median ROCE, debt/equity, free cash flow, valuation and shareholding. **Quality score is a transparent rules count, not a probability of becoming a multibagger.** Source authenticity is the user's responsibility; imported data is not independently verified by the system.

## API protection and paper RMS defaults

| Control | Default | Enforcement |
|---|---:|---|
| Paper account size | ₹10,00,000 | Independent of live broker account |
| Max individual intent notional | ₹1,50,000 | Enforced on new/amended paper LIMIT orders |
| Maximum *total* paper gross exposure | 20% | Filled open positions + unfilled paper orders |
| Maximum projected paper stop heat | 6% | Sum actual modeled stop exposure for pending and filled paper positions |
| Max *single* intent stop risk | 1% | Explicit protective stop required |
| Max open distinct instruments | 10 | Filled and pending across symbols |
| Sector concentration | 3 distinct symbols | Uses indicative research sector map; not a verified GICS master |
| Daily realized paper loss breaker | 3% | Blocks new orders when realized simulated loss exceeds threshold |
| Live order operations | Disabled | Hard lock even when broker is connected and admin token exists |

Settings can be adjusted conservatively in `.env`, within validated bounds. All are **paper-only**, not proof of broker-grade, exchange-compliant live risk management.

## Fundamental CSV schema

`symbol,fiscal_year,source,asof,revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct,marketcap_cr`

The first seven columns are mandatory, including a nonempty identifiable source and `asof` date (`YYYY-MM-DD`). `symbol` must be in the mapped reference catalog. Provide at least **three consecutive fiscal years** per symbol; four annual observations are preferable for a 3-year growth CAGR. All values are **source-provided**, not calculated or downloaded by the UI. Use source-specific verified financial documents (official annual reports / filings), and review company/corporate-action changes before comparison. The resulting score is research-only.

## Important limitations / real readiness

- The 3,226-name bundled universe is **a historic reference list**, not an authoritative current tradable file. At comparison time 2,139 entries were mapped and 1,087 unresolved. Refresh official exchange/broker instrument masters before relying on today's tradability.
- The bundled historical chart database has ~38,003 OHLCV bars from only seven instrument tokens; it is *not* a continuous 3,226-stock live feed. Old bars are now consistently labelled stale.
- Full automated fundamental filing ingestion, complete exchange F&O contract/expiry/Greeks verification, calibrated multibagger return prediction, 3,226-name real-time throughput, validated Pine parity and production load/Windows browser acceptance tests are **not complete**.
- Paper fills and close-only exits are simplified last-trade hypotheses requiring explicit reconcile; true execution, partial fills, queue position, bid/ask, margin, short availability, overnight settlement, and automatic stop/target execution are **not implemented**.
- The SHA256-linked audit chain is append-only against normal SQLite UPDATE/DELETE, but a person with OS/filesystem access can still replace/destroy the entire DB; this is not externally anchored regulatory WORM storage.
- Safety regression tests are **offline tests with mocks**, not an independent live-trading/compliance certification. The system must NOT be connected for unattended real-money orders.

**Release data hygiene:** `output/` intentionally ships **without** any SQLite database, operator token, kill-switch state, or user trades. The old v6.3/v6.4 prepopulated fictitious paper trade fixtures are excluded. `haiku_market_cache.sqlite3` is separate explicitly historical market cache. The application recreates its local operational SQLite automatically.

## Test and technical documentation

- Run `python tools/run_offline_tests.py`: the **56-test v6.5.1 release gate**, including retained v6.4 tests.
- Read `docs/V65_VALIDATION.md`: assertions tested vs real-world limitations.
- Read `docs/V65_HYBRID_ARCHITECTURE.md`: end-to-end A–Z pipeline, safety and remaining production gates.
- `docs/V65_RELEASE_SHA256.txt`: all shipped non-manifest files with SHA256 for integrity checks.

**Use v6.5.1 for local research, inspected historical charts, tested code development and limited paper workflow only.**
