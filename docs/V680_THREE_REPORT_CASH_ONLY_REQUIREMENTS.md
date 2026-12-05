# v6.8.0 — Unified Three-Report Cash-Equity Requirements & Acceptance Ledger

**Scope conversion, not alteration of source reports.** The three original DOCX source files are shipped unchanged under `reference_reports/`, with byte-level SHA256 checks. All references below are synthesized implementation tasks, not direct quotations. When the original reports disagree, the conflict remains documented; there is no implied empirical validation.

**Sources:** R1 = `AI_Investing_Prompts_v3_Audited_Rebuilt 2.docx` (22 analytical workflows); R2 = `Hybrid Audit of Quant Reports(1).docx` (80-page v7 institutional synthesis, A–F, M0–M11, G0–G9); R3 = `Final_Research_Report(1).docx` (independent 19-page v7, findings F01–F28, P71–P82 and G0–G11). Original v5/v6 documents referred to inside R2/R3 were **not separately attached** to this specific rebuild; their claims are second-hand within the three reviewed sources.

**States:** IMPLEMENTED = executable code and passing relevant offline tests; PARTIAL = real code but restricted scope / unverified inputs / incomplete test evidence; MISSING = no adequate implementation, even if the UI mentions a feature; N/A = explicitly excluded by cash-equity-only and zero-real-orders scope. Test suite does not certify profit, regulatory compliance or market-feed accuracy.

**Scope arbitration:** Keep Indian NSE/BSE *cash shares* as research universe; trading ledger supports only mapped/authenticated NSE EQ paper symbols; no F&O derivative contract, OI, Greeks, option leg, margin or expiry execution. Keep *indices as benchmark research context* only. Cash intraday and holdings (swing/positional) are in scope. All buy/sell actions are paper only. Live broker data, if authenticated, may be read; NO broker order submission.

## A. Unified traceability matrix

| ID | Source(s) | Requirement retained for cash equities | Status | Evidence in v6.8.0 / remaining contract |
|---|---|---|---|---|
| C01 | R1/R2/R3 | Security/issuer master with historically correct ISIN, split, merger, delisting, rebalances | PARTIAL | `indian_stocks_3226_sorted_by_mcap.csv`, mapping; not issuer-effective-dated or survivorship-free |
| C02 | R1/R2/R3 | Historical PIT source revision, publication/receipt separation, audit conflicts | PARTIAL | `cash_fundamental_labs.py`, `equity_research_pro.py` and `hybrid_fundamentals.py` versioned as-of; timestamps operator declared, no exchange feed reconciliation |
| C03 | R1/R2/R3 | Consolidated versus standalone and no fabricated missing accounting facts | IMPLEMENTED | `cash_fundamental_labs.py` separates statement basis, returns missing fields; tests |
| C04 | R1/R2/R3 | Complete filed annual/quarterly statements + XBRL, source-link extraction | MISSING | Source-dated CSV adapter only; no verified XBRL/quarterly ingestion |
| C05 | R2/R3 | Provenance-rich live price identity, quote freshness/age and close comparison | PARTIAL | Authenticated broker tick provenance gate in `api.py`/`cash_equity.py`; no exhaustive data-feed certification |
| C06 | R1/R2/R3 | Separate delayed/research prices from eligible paper-matching prices | IMPLEMENTED | Freshness/authentication NSE quote gate; no Yahoo-based live fill |
| C07 | R1/R2/R3 | One cash-equity instrument master across multiple broker subscriptions | PARTIAL | Cash token map and universe; only 13 mapped NSE paper symbols in current adapter |
| C08 | R2/R3 | Licensed level-2 order book, depth and signed order-flow model | MISSING | Not derivable from OHLCV or EOD delivery; tick LTP is all current match model has |
| C09 | R1/R2/R3 | Corporate action-adjusted PIT history and delisted-stock benchmark panels | MISSING | Basic prices/bars only; survivorship and dividends not fully adjusted |
| C10 | R2/R3 | Market/economic regime: VIX, FX, yields, RBI, crude, source-qualified breadth | PARTIAL | Existing macro and sector models; indicative snapshots, not certified live full chain |
| C11 | R1/R2/R3 | 5–10 year fundamentals quality / sustainable compounding factor track | PARTIAL | `equity_research_pro.py` quality score; insufficient 10-year statement depth |
| C12 | R1/R2/R3 | Early multibagger 2x/3x/5x return prospects, dilution, survival labels | PARTIAL | `cash_fundamental_labs.multibagger_scenario()` arithmetic scenarios only, probabilities NULL |
| C13 | R1/R2/R3 | Cyclical/value turnaround research vs traps | PARTIAL | `equity_research_pro.py` basic PAT/EPS/debt score, no audited debt maturity / balance sheet repair |
| C14 | R1/R2/R3 | Swing/catalyst drift cash-only track with historical trading costs | PARTIAL | Existing technical filters/backtester; PEAD/event-time model missing |
| C15 | R1/R2/R3 | Intraday cash-only track, multiple TFs, VWAP/ORB and strict timestamps | PARTIAL | Technical engines and scanner present; tick/bar parity, fill realism and broker coverage not certified |
| C16 | R2/R3 | 8-factor Beneish M-score based on source-dated non-financial filings | IMPLEMENTED | `cash_fundamental_labs.forensic()`, missing inputs reported; risk flag not fraud verdict; offline fixtures |
| C17 | R1/R2/R3 | Correct 9-factor Piotroski incl. CFO/assets > ROA on same basis | IMPLEMENTED | `cash_fundamental_labs.forensic()`, 9 inputs where present; tests |
| C18 | R2/R3 | Sector-relative Quality-Minus-Junk / factor cohort ranks | MISSING | No industry cohort z-scoring or QMJ implementation |
| C19 | R1/R2/R3 | CFO/PAT, accrual and cash-conversion risk | PARTIAL | Source fields and selected ratios available; no 5/8-year full accrual analysis |
| C20 | R1/R2/R3 | Receivables/inventory, capital WIP, RPT, auditor exits, promoter pledge flags | PARTIAL | Manual accounting columns incl. receivables/pledge; no authenticated disclosure event ingest |
| C21 | R1/R2/R3 | Bank/NBFC specialized accounting (GNPA/NNPA/NIM/CAR, credit costs) | PARTIAL | `cash_fundamental_labs.py` returns specialist required; does **not** misapply industrial scores; specialist engine missing |
| C22 | R1/R2/R3 | Reverse DCF, WACC, DCF per-share equity value and terminal g<WACC | PARTIAL | `cash_fundamental_labs.dcf_scenario()` deterministic assumptions, no sector cost-of-capital derivation or reverse solver |
| C23 | R1/R2/R3 | Historical own/sector median PE, EV/EBITDA and risk-free yield comparison | MISSING | PE numeric field exists but no historical/cohort valuation engine |
| C24 | R1/R2/R3 | Moat, ROIC persistence, earnings reinvestment, management and capital allocation | MISSING | Not supported by available source data; no score from model memory |
| C25 | R1/R2/R3 | Quarterly earnings surprise, analyst revisions and PEAD event timestamp | MISSING | No as-released quarterly consensus+returns joint dataset |
| C26 | R1/R2/R3 | Insider/ownership, concall, guidance and order-win catalyst radar | MISSING | No dated signed exchange+transcript event service |
| C27 | R1/R2/R3 | Dividend capacity, dividend changes and policy/tax impact | MISSING | No full dividend/historical-tax analyzer |
| C28 | R2/R3 | Three mutually exclusive score types: analyst score, calibrated probability, data unavailable | PARTIAL | Heuristic ranks explicitly not probability; no calibrated outcome model |
| C29 | R2/R3 | Triple-barrier labels, censored outcomes, OHLC intrabar tie uncertainty | MISSING | No event-horizon-specific triple barrier labeling |
| C30 | R1/R2/R3 | Purged / embargoed walk-forward, frozen holdout, non-lookahead backtests | PARTIAL | Existing IS/OOS and strict historical annual screen; no full purged overlapping-event test |
| C31 | R2/R3 | Out-of-fold calibration, Brier/reliability, Wilson-LCB net EV | MISSING | Scores explicitly not probabilities; no calibrated event series |
| C32 | R1/R2/R3 | DSR and CSCV/PBO with consistent time/payoff units | MISSING | No DSR / CSCV/PBO engine; reporting benchmark simulations does not prove edge |
| C33 | R1/R2/R3 | Baselines Nifty quality/momentum, buy-hold and cost-matched simple strategies | PARTIAL | Basic benchmark/study; no complete investable factor baseline battery |
| C34 | R1/R2/R3 | Multiplicity registry, negative controls, ablation and shadow challenger | MISSING | No model-trial registry or independent shadow decision stream |
| C35 | R1/R2/R3 | Robust bootstrap with trade clustering, gaps, slippage, stress and ruin risk | PARTIAL | Prior IID bootstrap and risk limits; clustered stress engine missing |
| C36 | R1/R2/R3 | Portfolio-wide issuer/sector/correlation exposure and daily circuit breaker | PARTIAL | Paper cap, sector limit, heat, daily loss checks; correlation/CVaR absent |
| C37 | R1/R2/R3 | Cost-aware cash execution including STT, fees, stamp, turnover | PARTIAL | `cash_equity.fees()` models costs with adjustable assumptions; broker invoice/cost versioning absent |
| C38 | R1/R2/R3 | No annual capital-gains tax conflated with per-order expected return | IMPLEMENTED | Order fee ledger excludes capital-gain slab taxation; annual tax analyzer not provided |
| C39 | R1/R2/R3 | Fully funded paper buys, sell-held only, cash reservation and kill switch | IMPLEMENTED | `cash_equity.py`, `hybrid_core.py`, `api.py`, integration tests |
| C40 | R1/R2/R3 | Paper OMS order IDs, idempotence, explicit pending, simulated fill and cancel | IMPLEMENTED | Persistent SQLite paper-order tables; full-fill limit crosses on qualified later ticks |
| C41 | R1/R2/R3 | Intraday/paper DAY ticket validity; no stale unfilled tickets overnight | IMPLEMENTED | `hybrid.expire_previous_day_cash_orders()`, called on place/close/reconcile; tests |
| C42 | R1/R2/R3 | FIFO buy-lot/entry-fee allocation, net realized P&L and lot history | IMPLEMENTED | `paper_analytics.fifo_report()` and `/api/cash/performance`; accounting fixtures |
| C43 | R1/R2/R3 | Fresh-mark-based unrealized P&L/portfolio NAV/equity curve | PARTIAL | `/api/cash/overview`, `/api/cash/nav/capture`, `paper_analytics.mark_snapshot`; only observed full-quote marks, no continuous archive |
| C44 | R1/R2/R3 | Win/loss, drawdown, closed-trade breakdown and daily ledger | PARTIAL | FIFO report plus observed NAV drawdown; incomplete trade capacity and tracking interval coverage |
| C45 | R1/R2/R3 | Partial fills, bid/ask, depth, slippage, price limits, queue-model and bid crossing | MISSING | Full-fill LTP model; never claim realistic exchange simulation with insufficient feed |
| C46 | R1/R2/R3 | Independent continuous paper stop watchdog and gapped exit simulation | PARTIAL | Tick-triggered reconciliation and protective levels; not high-availability watchdog or exchange stops |
| C47 | R1/R2/R3 | Cash MIS expiry/closeout, settlement T+1, DP holdings and tax-lot corporate events | MISSING | No independently certified MIS/EOD auto-squareoff or depository settlement |
| C48 | R1/R2/R3 | Candidate acceptance/rejection/abstention journal and snapshot reproducibility | PARTIAL | `cash_decision_journal.py` manual no-order journal; future counterfactual outcomes absent |
| C49 | R1/R2/R3 | Model drift PSI/CUSUM, feed drift and latency triggers | MISSING | Some data source health; no population drift/time-series regression alarms |
| C50 | R1/R2/R3 | Single operator unified Pro terminal and source health display | IMPLEMENTED | `/pro` cash research, frontend `cash-labs-v68.js`, `cash-pro.js`; JS syntax verified; Windows click acceptance untested |
| C51 | R1/R2/R3 | Cash-specific fundamental forensic and scenario panels | IMPLEMENTED | New UI tabs + `/api/equity/*`; their research mathematical results are non-predictive |
| C52 | R1/R2/R3 | Exactly one backend authoritative paper accounting ledger | PARTIAL | Cash FIFO ledger and existing risk/positions tables; legacy P&L kept as explicit diagnostic for continuity |
| C53 | R1/R2/R3 | Hash-chained paper audit, compliance attestations and fault recovery | PARTIAL | `hybrid_audit` chain, no multi-process crash replay/independent certification |
| C54 | R1/R2/R3 | Prompt claim-audit, hallucination stress and Prompt-22 golden set | MISSING | Software tests exist, but LLM prompt consistency/evidence parser absent |
| C55 | R1/R2/R3 | Research evidence grades, explicit falsifiers, date/source per number | PARTIAL | Source references, asof, missing fields, journal reason; no thesis red-team automator |
| C56 | R1/R2/R3 | Complete 14-panel v7 UI, 12 services M0–M11, replayable event bus | PARTIAL | Unified legacy terminal has several panels; missing independent canonical M0–M11/data bus and panels |
| C57 | R1/R2/R3 | G0–G11 independent release evidence and end-to-end replay/fault testing | PARTIAL | 188 passing offline tests, JS/Python syntactic checks; no Windows/live-feed/OOS evidence |
| C58 | R1/R2/R3 | Cash-equity broker quote entitlement verification and Indian source rules | PARTIAL | Fail-closed authenticated source check; account entitlements and full effective-dated rule import not tested |
| C59 | R1/R2/R3 | Live broker order API, exchange ACK/reconciliation and regulatory Algo-ID | N/A | **No real broker orders by user design**. Quote-only SmartAPI session may be used |
| C60 | R1/R2/R3 | Futures/options, IV, Greeks, contract expiry, derivative F&O ban and derivative MWPL sizing | N/A | Explicitly excluded; old routes disabled (410); source documents retain their original wording |

## B. Six source strategy tracks vs cash scope

| Report topology | Cash implementation | Current evidence | Release gate |
|---|---|---|---|
| Track A — Quality Compounders | `quality` rank + forensic Piotroski/Beneish + valuation scenarios | PARTIAL | 5–10 years verified fundamentals and full factor benchmark needed |
| Track B — Early Multibaggers | `early_growth` rank; 2x/3x/5x deterministic scenarios | PARTIAL | True 2x/3x/5x PIT survival/dilution labels and empirical validation needed |
| Track C — Value/Cyclical Turnaround | `turnaround` + `value` cash research | PARTIAL | Debt-repair, cycle valuation, order conversion, catalyst falsifier studies needed |
| Track D — Swing & Catalyst Drift | existing swing technical engine, source-linked studies | PARTIAL | After-cost PEAD, timestamped filings, purged OOS needed |
| Track E — Cash Intraday | existing scanner, VWAP/ORB and paper trade simulator | PARTIAL | Broker coverage, live bars, spread/depth and timing fidelity needed |
| Track F — F&O | None; deliberately excluded | N/A | Not part of cash-only product |

The extra `value` research score is an *interface choice* within cash Track C, not an assertion that the source framework has seven tracks.

## C. R1: 22 prompts, no forgotten cash-relevant requirements

| Prompt | Purpose (R1 terminology) | Cash status / implementation |
|---|---|---|
| P01 | Stock screener | PARTIAL — annual and technical + relative financial scoring, full sector cohorts missing |
| P02 | DCF valuation | PARTIAL — assumption-driven DCF added, reverse DCF and source-derived WACC missing |
| P03 | Portfolio risk | PARTIAL — funded RMS + heat/sector; factor covariance and stress missing |
| P04 | Earnings event | MISSING — timestamped earnings surprise and independent event study |
| P05 | Portfolio construction | PARTIAL — cash cap and position limits; no full optimizer |
| P06 | Technical analysis | PARTIAL — broad existing code; live parity not certified |
| P07 | Dividend analysis | MISSING — cash dividends and payout analysis |
| P08 | Competitive strength / moat | MISSING — verified incremental ROIC and advantage history |
| P09 | Strategy / pattern edge tests | PARTIAL — OOS split and research; no purged holdout/multiple-comparison registry |
| P10 | Macro impact | PARTIAL — heuristic macro/sector sensitivity and feed quality gaps |
| P11 | Forensic governance | PARTIAL — M-/F-scores added; documentary pledges/RPT/auditor service missing |
| P12 | Thesis red-team | MISSING — falsifier-backed thesis adversary and pre-mortem |
| P13 | Backtest audit | PARTIAL — test suite and simple OOS; real PIT/holdout absent |
| P14 | Position sizing / ruin | PARTIAL — risk/heat caps; net uncertainty/Kelly ceiling absent |
| P15 | Options analysis | N/A — derivatives deliberately excluded |
| P16 | Journal/behavior analysis | PARTIAL — paper fills and accepted/rejected candidates; behavioral reports missing |
| P17 | Management calls/concall | MISSING — transcript data source and contradiction extraction |
| P18 | Liquidity/execution | PARTIAL — fees and liquidity rules; bid-ask/depth not acquired |
| P19 | Indian tax analysis | MISSING — annual shareholder tax scenarios; per-trade tax not mixed into P&L |
| P20 | Claim/evidence audit | PARTIAL — provenance checks and missingness; no fully automated numeric claim ledger |
| P21 | Retail-algo compliance | N/A for placing broker orders; paper/local permissions and quote rights still PARTIAL |
| P22 | Prompt regression A/B harness | MISSING — no LLM golden-cases, trap and repeat-run implementation |

## D. M0–M11 logical modules (R2/R3) adapted without fake microservices

| Report service purpose | Equivalent currently available | Status |
|---|---|---|
| M0 entitlement/auth and rule registry | Local token, quote session, source quality | PARTIAL |
| M1 securities universe and identity | CSV master, equity broker token mapping | PARTIAL |
| M2 immutable raw input | SQLite append-only financial revisions/paper events | PARTIAL; no raw tick/filing Parquet lake |
| M3 PIT source/feature store | Annual bitemporal manual facts and cash technical cache | PARTIAL |
| M4 market-data/microstructure feature service | SmartAPI quote gate, indicators, cash fee model | PARTIAL |
| M5 filter & forensic | Quality, basic financial screen, Piotroski/Beneish | PARTIAL |
| M6 market/event detector | Existing technical and multi-TF scanners | PARTIAL |
| M7 meta-label/probability analyzer | Existing 0–100 heuristic signal scores only | MISSING calibration, true triple barrier |
| M8 backtest/validation/cost gate | Older research/backtest, cash charges | PARTIAL |
| M9 single research terminal | One Pro terminal + cash labs | PARTIAL complete report panel coverage |
| M10 order adapter (report: broker OMS) | **Cash paper OMS only**, never broker submit | IMPLEMENTED paper / N/A live |
| M11 audit, account and governance | SQLite funding ledger/FIFO NAV/audit chain | PARTIAL |

The service mapping is a logical equivalence, **not** a claim that all twelve stand-alone report-defined microservices are implemented or certified.

## E. Conflicts and distinctions preserved from all three reports

1. R2 lists release gates **G0–G9**, while R3 extends operational gates to **G0–G11**. We adopt the broader *audit ledger* for cash-relevant requirements, marking real broker order controls N/A rather than pretending the app passes them.
2. R2 describes a six-track A–F topology; R3 narrows the practical equity strategy view to five cash-relevant tracks, with derivatives overlay separate. Both are honored by A–E plus F outside project scope.
3. R2 reproduces T1–T10 arithmetic and v5 seed-42 T7 synthetic results; R3 independently reproduces 25 math fixtures. These are **software/mathematical checks**, **not** Indian-market profits, forecasting accuracy or validated win rates.
4. The R1 prompt document demands a source and publication date for every actionable figure. The current `asof` annual CSV still relies on user-supplied dates, and the new filing-import timestamps are not independently validated against NSE/BSE. We mark PIT partial, not 'fully verified'.
5. R2 and R3 caution that Beneish/Piotroski/QMJ are not universal hard rejectors, especially for financial companies. The new forensic module makes them warning analytics and returns specialist-required for banks and NBFCs.
6. R2 fixes dimensional errors (CFO/assets vs ROA) and rejects blanket F&O MWPL cash exclusions. The new stock screen and F-score do **not** exclude cash stocks due to an F&O ban and never mix CFO rupees with ROA percent.
7. The reports demand full bid/ask and true event timestamps for executable outcomes. The present LTP-only paper matcher is a *conditional hypothetical model*, never called an exchange fill or a calibrated winning outcome.
8. R1 and R2 include statutory and annual income-tax workflows. Cash fees are estimated per transaction, while tax-year planning remains missing and separate from per-trade P&L.
9. None of these three reports alone contain an operational broker-connected cash app. Their numbers and release claims cannot certify this rebuilt ZIP; tests must separately establish software correctness and real data lineage.

## F. Evidence matrix G0–G11 (R3; R2 covers G0–G9)

| Gate | Evidence | Current decision |
|---|---|---|
| G0 Numeric/regulatory claims and non-synthetic alpha | Source rules and no claimed alpha | PARTIAL |
| G1 Historical identity/survivorship | ISIN merges/delistings/rebalances as-of | NOT PROVEN |
| G2 Time-aware financial/filing completeness | Immutable versions + date quarantine, no authorized exchange archive | PARTIAL |
| G3 Formula and accounting correctness | Offline F/M-score, DCF, FIFO/NAV fixtures | PASS SOFTWARE FIXTURES ONLY |
| G4 Tick-to-bar market engine fidelity | Multi-TF chart, trusted quote gate; actual exchange session replay | PARTIAL |
| G5 Detector identity and replay | Technical signals present, no complete signal-event lineage | PARTIAL |
| G6 OOS and probabilistic inference | No purged/challenger/calibrated event evidence | FAIL/NOT COMPLETE |
| G7 Cash costs/risk/failures | RMS accounting tests, modeled fees; no broker contract notes/spread | PARTIAL |
| G8 UI state and SQLite persistence | TestClient API integration and JS parse; Windows UI acceptance not run | PARTIAL |
| G9 Forward paper independent record | No sustained authenticated-session paper history submitted | NOT PROVIDED |
| G10 Live broker API compliance (R3 extra) | No real broker orders permitted | N/A by design; quote rights still unverified |
| G11 Certified real OMS (R3 extra) | No broker ACK/fill APIs permitted | N/A by design; paper fault resilience remains partial |

**Release designation: CASH_EQUITY_RESEARCH_AND_CONDITIONAL_PAPER_PREVIEW, NOT real-market-certified or empirically validated profitable software.**
