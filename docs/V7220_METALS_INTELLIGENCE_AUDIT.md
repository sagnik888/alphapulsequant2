# AlphaPulse Quant v7.2.20 — Metals Intelligence Integration & Audit

Date: 13 November 2026 (IST). Base: v7.2.19 Unified Master Operational Readiness. This document records **implemented source code** and observed tests, not assurance of real-money trading results.

## Design contract

- Preserve all six original required Macro factors and their 28-value-chain core analysis. Metals are **independent optional observations**; an unavailable metal must not disable a six-factor result or be interpreted as a 0% observed move.
- Include five dated international futures benchmarks, with direct Yahoo + yfinance fallback and a broker-first path only for **exact operator-approved benchmark & unit matches**:

| Key | Yahoo continuous contract | Unit | Structural impact channel |
|---|---|---|---|
| gold | `GC=F` | USD / troy ounce | Jewellery affordability/inventory, gold-backed lenders |
| silver | `SI=F` | USD / troy ounce | Silver-consuming solar/EMS, some jewellery |
| copper | `HG=F` | USD / pound | Copper producers, wire/cable/EV inputs |
| aluminium | `ALI=F` | USD / metric tonne | Aluminium producers, auto/EMS/industrial inputs |
| steel_hrc | `HRC=F` | USD / short ton | US Midwest hot-rolled coil **regional proxy**, not Indian steel/iron ore |

- Never allow an MCX INR contract to masquerade as a USD benchmark. Valid source observations require daily dated bars, distinct days, recent/dense history, finite/realistic prices, enough observations for 5/20-day changes, and a discontinuity sanity gate.
- Calculate 1-day, 5-day, 20-day returns; 60-day only with sufficient actual data. Do not extrapolate missing history. Data-quality status is visible per factor.
- Calculated *illustrative* metal impact points use capped normalized 5-session changes, with signs from 12 transparent producer/consumer value-chain sensitivity assumptions. This is **not** a statistically estimated issuer beta, forecast, win probability or standalone trading signal. A stock's commodity exposure must be independently verified before using it in risk or trade decisions.
- Prevent double-counting FX: benchmark commodity change is expressed in original USD units; core USD/INR channel is separate. Neither spot prices nor simulated shock values authorize trading.
- The dashboard displays metal benchmark prices and 5-session percentage changes, report dates/source qualification, 12 transparent value-chain results, and issuer-role **examples only**. The existing Full Pro terminal remains the single dashboard.
- Hypothetical presets: `gold_rally`, `silver_surge`, `industrial_metals_boom`, `metals_correction`; custom shocks must be explicitly labelled hypothetical and specify each of the six core assumptions (including explicit zeros). Observed mode refuses manual shocks.

## Essential test coverage

`tests/test_v7220_metals_overlay.py` covers optional-gate independence, five metal quote validation paths, missing factor treatment, discontinuity rejection, input source and currency restrictions, producer/consumer impact polarity, scenarios, GET/POST authorization, and frontend visibility. The previously shipped tests are retained and must be rerun rather than inferred from historical reports.

## Verified public reference for instrument definitions

- Yahoo Finance commodity listings: https://finance.yahoo.com/markets/commodities/ (`GC=F`, `SI=F`, `HG=F`).
- Yahoo Aluminium: https://finance.yahoo.com/quote/ALI%3DF/ (delayed COMEX aluminum futures).
- Yahoo steel HRC: https://finance.yahoo.com/quote/HRC%3DF/ and https://www.cmegroup.com/markets/metals/ferrous/hrc-steel.html (US Midwest regional benchmark).

Continuous-futures series can roll, go stale or exhibit changes in liquidity. Public listing does not guarantee a valid 60-day price history or authenticated live entitlement in an installed Windows application. Iron ore is **not** inferred from US HRC; a verified iron-ore source requires a separate instrument-identity adapter.

## Outstanding independent validation

Actual broker/Yahoo refresh on a credentialed user machine; NSE market-wide freshness; real FII/DII session coverage; Windows 11 native first run; comprehensive interactive browser navigation; calibrated metal-earnings response on dated company filings; certified live broker OMS/order reconciliation. No invented data, seeded market prices or unsupported win-rate claim has been added.
