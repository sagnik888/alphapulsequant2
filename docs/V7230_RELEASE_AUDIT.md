# AlphaPulse Quant v7.2.30 release audit

## Scope

This release unifies all active runtime, UI, Windows scripts, acceptance checks and immutable-release manifest identities at v7.2.30. Historical v7.2.29 audit artifacts are retained as historical records rather than being relabelled.

## Deterministic Windows tests

The Windows runner enables Python UTF-8 mode. Source-reading tests use explicit UTF-8 decoding. Test policy blocks socket connections, and the macro Yahoo/yfinance fallback is disabled under pytest unless a test explicitly opts in and supplies its own mock. SQLite connections created by the unified-master FIFO test are closed before temporary database cleanup.

## Cost model

`cash_fee_schedule.py` is the one effective-dated cash-equity fee schedule used by the paper OMS and legacy backtest `CostModel` adapter. The schedule identifies its effective date and is explicitly marked pending broker contract-note reconciliation. It must not be represented as a broker-reconciled charge until matching contract-note evidence has been recorded.

## Current-scan gate

Each scan row requires its own fresh, authenticated NSE cash tick received and exchange-stamped within ten seconds and a bar from the latest completed session. Full-scan coverage is reported separately. A missing quote for one symbol leaves that row in research mode. Dated BUY setups and SELL reviews remain visible in the research filters.

## Profitability evidence gate

The `profitability-readiness` quant diagnostic requires evidence for point-in-time prices with corporate-action adjustment, embargoed purged walk-forward with sealed holdout, selection-bias correction, stressed cost/slippage, reconciled portfolio NAV, and at least 180 days / 100 closed fills of reconciled shadow-paper tracking. Its output never certifies profitability, unlocks execution, or makes a live-order claim. The shipped instance has no such evidence and remains research-and-paper only.

## Validation commands

Run `python -m pytest -q`, `python -m compileall -q .`, `node --check` for each static JavaScript file, `node tools/test_operator_frontend_node.js`, and `python tools/verify_release_manifest.py`. On Windows, also run `test.bat`, `First_Run_Diagnostics.bat`, and `Run_Hybrid_Read_Only_Acceptance.bat` against the freshly started local server.

## Intraday and OB/OS shadow shortlist

Run Intraday Scan and open Intraday & OB/OS. A shortlist requires a synchronized completed 15-minute bar, a dated daily snapshot, a sector comparator, and an authenticated last-trade quote. Each horizon displays up to five buy hypotheses and a combined five sell-held or short hypotheses. The authorized capture button includes simulated holdings and freezes each selected hypothesis once per signal bar. An authenticated last price supports the shadow display. Historical bid/ask observations are required to replay execution.

The authenticated `GET /api/equity/shortlist/journal?limit=100&offset=0` endpoint returns frozen records and decision IDs. Capture records before outcomes occur. Forward reconciliation uses a separately dated quote tape and reports unmatched decisions explicitly.

### Offline replay input

`python tools/validate_cash_shortlist.py packet.json --report output/cash_shortlist_model.json` evaluates a normalized, operator-supplied JSON packet. The output path must be new. The runtime uses eligible ridge models from this report in shadow mode for up to 90 days after the training cutoff.

- Supply ordered trading-session dates in `sessions`. Supply source names and SHA-256 references in `source` with keys `name`, `security_master_sha256`, `corporate_actions_sha256`, `quote_tape_sha256`, and `features_sha256`. Retain the named datasets for independent review. The replay checks their reference fields.
- Supply `corporate_actions` with `symbol`, `ex_date`, `published_at`, `share_multiplier` and `cash_per_old_share`. Use one normalized record per symbol and ex-date. Supply as-traded bid and ask prices. Normalize features with information available by each signal. The replay applies actions to open positions across ex-dates.
- Supply `base_friction_bps` and `stress_friction_bps` for execution effects beyond the quoted spread and shared fee estimate. Reconcile fees and modeled slippage against broker evidence before interpreting results. The replay rejects trade dates before the bundled fee schedule.
- Each `candidates` row requires `symbol`, `sector`, `horizon` (`intraday`, `btst`, or `swing`), `side` (`buy`, `sell_held`, or intraday `short_candidate`), `setup`, `signal_at`, `features_available_at`, and `features`. Feature keys are `strength`, `rvol`, `sector_relative_pct`, `stretch_atr`, and `risk_bps`. Include `held_qty` for sell-held comparisons.
- Include `entry_quote`, `exit_quote`, and `marks`. Each quote includes offset-aware `at` and `received_at`, `bid`, `ask`, `bid_size`, and `ask_size`. Supply the first eligible observed quote after each signal, the horizon exit quote, and one close-period liquidation mark per session while a position stays open. BTST uses an executable entry between 15:15 and 15:30 IST and exits in the first 30 minutes of the next supplied session.

The evaluator compares rules, ridge, boosted stumps and a causal state-space ridge challenger. It purges overlapping labels, applies a session embargo, seals the final 20% of sessions and adjusts daily NAV lower bounds for model comparisons. Reports include costs, stress, coverage, hit rate, expectancy and drawdown. Sell-held outcomes compare exits with continuing to hold. Portfolio NAV uses simulated long and intraday-short positions, available capital and observed marks.

After reviewing and freezing the configuration, use `--open-holdout output/cash_shortlist_model.json` with the same packet and a separate report path. The evaluator checks the original packet digest and variant selection before scoring the held-out sessions.

For a forward packet add each captured `decision_id` to its realized candidate and run `python tools/validate_cash_shortlist.py forward.json --shadow-db output/alphapulse.sqlite3 --report output/cash_shortlist_forward.json`. For fresh leads, match entries after capture and inside the recorded price band and expiry. A tracked cohort needs at least 180 calendar days between recorded decisions and 100 closed simulated trades before it meets the duration and count check. Market-data provenance and profitability need independent validation. The bundled cache cannot supply that proof.

### Exact rules and catalyst comparison

Use `python tools/validate_cash_shortlist.py tape.json --quote-tape --report output/cash_quote_replay.json`. The replay calls the same shortlist function as the tab, including the baseline score, eligibility checks, and sector caps. It uses the latest observed trade for candidate selection and the first observed bid or ask after each decision for simulated entry. Quote receipts and exchange times both matter. The replay requires quoted size and uses the fee schedule plus supplied base and stress slippage. It records missing books and refuses to infer fills from OHLC or last-trade data.

- Supply ordered `sessions`, `corporate_actions`, and `base_friction_bps` and `stress_friction_bps`. In `source` include `name`, `quote_tape_sha256`, `decision_frames_sha256`, and `corporate_actions_sha256` as references to the retained sources.
- Supply `frames` in chronological order. Each contains decision `at`, input `available_at`, `intraday` with its backend `observations` including source and bar timestamps, and `daily` with the dated backend `snapshot`. Optional `holdings` maps symbols to holdings observed at that decision. The replay tests the supplied universe. Live coverage remains subject to the configured broker map.
- Supply `quote_tape` as a symbol-to-book-list map with strictly increasing `received_at`. Each book has `at`, `received_at`, `bid`, `ask`, `bid_size`, and `ask_size`. Enter `last` and `last_at` when a recorded last trade is available. All timestamps include offsets. The replay tracks last-trade age separately from the book.
- Supply `catalysts` with `event_id`, `symbol`, `kind` (`earnings` or `other`), `published_at`, `received_at`, `source_ref`, and a predeclared `signed_score` from −1 to +1. Add `catalyst_tape_sha256` to `source`. A score may represent information available at arrival, such as earnings surprise against a dated consensus. It must come from contemporaneous inputs.

The comparison varies only ranking among eligible setups. It tests earnings, other catalysts, and both against the baseline on the final 20% of supplied sessions. Exit observations follow fixed times: 30 minutes or 15:25 IST for intraday, 09:30 IST the next session for BTST, and 15:15 IST three sessions later for swing. Held trades require dated closing marks. The paired comparison reports stressed net NAV and withholds confidence bounds when observations are unresolved or insufficient.

Direct pytest and `test.bat` run from a disposable workspace copy. Saved runs, the operational database, and local broker sessions and secrets stay outside that copy.

## Local strategy and execution audit

AlphaPulse supports Indian cash-equity research and simulated execution. It has multi-timeframe signals, source freshness checks, paper exposure limits, FIFO accounting, observed-book replay and chronological model comparisons. Its broker order routes reject live execution. Fill quality, exchange stops, partial fills and restart reconciliation still require broker evidence.

Legacy instant paper and multi-source reconciliation can simulate entries or protective exits from delayed quotes and historical cache. Exclude those fills from forward execution evidence. The active shortlist applies sector caps. Its optional pairwise correlation filter is unused by the runtime shortlist.

- Win probability, Kelly sizing and per-setup historical statistics are unavailable in scan responses. The previous values came from fixed formulas and static tables with no traceable results. Archived results suppress those values on read.
- Retail end-of-day observations retain a dated research verdict. The browser expires each current row when its own quote leaves the ten-second window. The bundled earnings dates are marked as estimates and excluded from event-risk inputs. The estimates exporter writes a separate file. Operator-supplied event dates still require provenance checks for historical use.
- Shortlist validation ranks candidates with signal-time fee estimates at the declared notional. Realized fees count in returns. Rerun validation before reusing a shortlist model fitted under the previous model version. The event walk-forward diagnostic splits by signal time and excludes validation outcomes that mature inside the holdout embargo.
- Recomputed the illustrative opening-range breakout on the bundled, unverified five-stock cache. At 25 bps round-trip cost, 182 trades averaged −0.1066% net. The chronological holdout had 76 trades across 35 dates, a 44.74% win rate and +0.0329% net per trade. A five-date block bootstrap gave an approximate 95% interval of −0.2645% to +0.1603% per trade. At 50 bps, the holdout fell to 31.58% and −0.2171%. Portfolio capital, execution depth and broker contract notes are outside this diagnostic.

The next evidence needed is an independently sourced point-in-time universe and observed bid/ask and corporate-action history, an untouched cost-stressed holdout against a simple baseline, and reconciled forward shadow fills. Evaluate net expectancy, drawdown, coverage and slippage alongside hit rate.

## Signal visibility and cached portfolio follow-up

The November 27 scan recorded 3,223 priced rows and 1,181 scan-eligible rows. It had 41 technical BUY verdicts and 18 technical SELL verdicts. Portfolio actions still showed WAIT for triggered rows because the calendar lacked sourced earnings dates. The signal monitor also rendered a generic RESEARCH badge and truncated the snapshot before selecting signals.

The signal tables now rank dated setups before taking the display limit and allow filtering by side. Each setup carries its bar date and source. A BUY requires the latest completed session, a recognized source, an A/B trigger, valid price levels and no known event inside the 14-day window. Missing earnings evidence stays visible as unverified. SELL denotes a bearish review for held shares. Background holdings and account reads report missing authorization without opening a dialog over the signal table. Research lab calculations run from their buttons. The portfolio action and authenticated live shortlist retain their own eligibility checks.

The separate cached portfolio test ran the default cash swing engine on the first 300 entries in the current universe. Yahoo bars covered April 24, 2025 to November 27, 2026. At 5 bps base slippage per leg plus the fee schedule and modeled impact, the full run returned −20.10% with −13.12% annualized CAGR and −26.21% max drawdown over 154 trades. The chronological final 30% window began June 8, 2026. It returned −9.60% at base slippage and −15.00% at 25 bps per leg, over 125 trades in each case. The Nifty benchmark annualized to +21.06% over the same window. This test uses current listings and cached prices, with modeled fees and slippage. It cannot establish a live result or an independently validated strategy edge.

## Signal availability and cached portfolio replay

The November 27, 2026 scan produced 41 dated BUY setups and 18 bearish SELL reviews. The cash-action check identified missing or insufficient event evidence for all 41 buys. The November 28 inspection took place outside exchange hours, with zero fresh authenticated quotes. A 13-symbol reference quote map could never cover the full 3,226-stock catalog. The screener now exposes both dated research filters and checks current eligibility by row. On startup it loads the completed scan ahead of unrelated panels. The server uses the SQLite bootstrap only when a scan is unavailable. A bearish review is a research observation. A sell-held shortlist still requires confirmed paper inventory.

The shipped cash portfolio engine replayed the first 200 names from the current reference catalog against the local Yahoo cache. The requested five years yielded 396 benchmark sessions, from April 23, 2025 to November 27, 2026. Default Grade B, fixed exits, ten positions, and 5 bps base slippage produced −22.7% net total return, −14.87% CAGR, −25.38% maximum drawdown, and 24.8% wins over 141 closed trades. The aligned Nifty price benchmark returned +3.26% annualized. The last 30% of sessions, started flat, lost 16.1% at base costs and 19.2% at 25 bps base slippage. Stop exits accounted for 98 of 141 closed trades. Grade A only, blocking risk-off regimes, and trailing exits each lost money across both tested windows.

This diagnostic uses current constituents and unverified cached bars. Historical constituents, adjustment provenance and execution quotes still need independent verification. The late slice is a chronological replay of fixed settings. It provides no independently sealed holdout evidence.
