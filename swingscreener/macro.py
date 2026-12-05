"""Causal Cross-Asset Macro-to-Sector & Stock Impact Analyst Engine for AlphaPulse Quant v6.0.

ZERO FEATURE COMPRESSION PRINCIPLE:
  Every macro driver is tracked, evaluated, and reported as an independent causal transmission channel:
    1. Brent / WTI Crude Oil (`BZ=F` / `CL=F`)      -> Feedstock cost vs. Upstream realization ($/bbl)
    2. Natural Gas (`NG=F`)                         -> LNG / APM gas feedstock vs. Upstream gas realization
    3. USD-INR Exchange Rate (`INR=X`)              -> Export USD revenue realization vs. Import landed cost & USD debt
    4. US 10Y Treasury Bond Yield (`^TNX`)          -> India-US yield spread, FII equity flow beta & DCF valuation multiple
    5. US 13W T-Bill yield (`^IRX`; NOT Fed target) -> USD funding-yield proxy; no conclusion about actual Fed decisions
    6. Indian RBI Repo Rate & 10Y G-Sec Yield       -> EBLR vs. MCLR/WALR bank NIMs, NBFC wholesale CoF, EMI demand & G-Sec MTM

  Instead of coarse 11-sector buckets that mix opposite value-chain participants (such as lumping ONGC with BPCL/Asian Paints,
  or High-CASA Private Banks with Wholesale NBFCs), this module classifies all 3,226 Indian stocks into 28 distinct
  Economic Value-Chain Sub-Industries and computes:
    - First-order channel impacts (explicitly preserved per factor, never compressed into an opaque black box)
    - Second-order compound interaction rules (e.g., Crude UP + USD-INR UP = Imported Energy Inflation Double Shock)
    - Empirical 60-day rolling beta/correlation confirmation when historical stock & macro bars are available
    - Actionable institutional analyst thesis, expected move horizon, and conviction score adjustment.
"""
from __future__ import annotations
import json
import os
import copy
import math
import time
import threading
import re
from html.parser import HTMLParser
from datetime import datetime, timezone, timedelta
from .data import ist_now
from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd

from .metal_macro import METALS, METAL_SCENARIO_OVERRIDES, build_metal_impact

MACRO_TICKERS = {
    "brent_crude": ("BZ=F", "Brent Crude Oil ($/bbl)"),
    "wti_crude": ("CL=F", "WTI Crude Oil ($/bbl)"),
    "natgas": ("NG=F", "Natural Gas Henry Hub ($/MMBtu)"),
    "usdinr": ("INR=X", "USD / INR Exchange Rate (₹/$)"),
    "us10y": ("^TNX", "US 10Y Treasury Yield (%)"),
    "us_fed_irx": ("^IRX", "US 13W Treasury bill yield (not Fed policy rate) (%)"),
    **{key: (spec["ticker"], spec["label"]) for key,spec in METALS.items()},
}

# --------------------------------------------------------------------------------------
# 28 GRANULAR ECONOMIC VALUE-CHAIN SUB-INDUSTRIES
# Each profile defines:
#   - broad_sector: Parent AlphaPulse sector
#   - sens: Structural elasticity weights in [-1.0, +1.0] to a +1 std RISE in each macro variable:
#       * crude_up:     Brent/WTI Crude Oil price rising
#       * natgas_up:    Natural Gas / LNG price rising
#       * usdinr_up:    USD-INR rising (Rupee depreciating vs USD)
#       * us10y_up:     US 10Y Treasury yield rising (narrowing India-US spread, FII outflow pressure)
#       * fed_up:       US Fed short-term rate rising (tighter global USD & US enterprise IT spend)
#       * rbi_up:       Indian RBI Repo / Bank lending rate rising (higher EBLR/WALR/MCLR & G-Sec yield)
#   - mechanism: Explicit economic transmission explanation for each channel
# --------------------------------------------------------------------------------------
SUB_INDUSTRY_PROFILES: dict[str, dict[str, Any]] = {
    "Oil & Gas Upstream (E&P)": {
        "broad_sector": "Power, Renewables & Oil/Gas",
        "sens": {"crude_up": +0.92, "natgas_up": +0.68, "usdinr_up": +0.48, "us10y_up": -0.10, "fed_up": -0.10, "rbi_up": -0.05},
        "mechanism": "Higher Brent ($/bbl) and APM/ceiling gas prices directly expand upstream per-barrel realization; INR depreciation further boosts INR revenue per barrel.",
        "key_stocks": ["ONGC", "OIL", "HOEC", "SELAN", "HINDOILEXP", "DEEPINDS", "JINDALDRILL", "ABAN"],
    },
    "Downstream OMCs (Fuel Marketing)": {
        "broad_sector": "Power, Renewables & Oil/Gas",
        "sens": {"crude_up": -0.90, "natgas_up": -0.22, "usdinr_up": -0.65, "us10y_up": -0.18, "fed_up": -0.12, "rbi_up": -0.20},
        "mechanism": "Crude spikes compress auto-fuel (petrol/diesel) marketing margins when retail pump prices are sticky, while a weaker Rupee inflates dollar-denominated crude import bills and working-capital debt.",
        "key_stocks": ["IOC", "BPCL", "HPCL"],
    },
    "Refining & Integrated Petrochem": {
        "broad_sector": "Power, Renewables & Oil/Gas",
        "sens": {"crude_up": -0.18, "natgas_up": -0.25, "usdinr_up": +0.25, "us10y_up": -0.25, "fed_up": -0.18, "rbi_up": -0.15},
        "mechanism": "Complex refiners track Singapore GRMs (product crack spreads) rather than raw crude level alone, and export-linked refining margins benefit modestly from INR depreciation.",
        "key_stocks": ["RELIANCE", "MRPL", "CHENNPETRO", "CPCL"],
    },
    "City Gas Distribution & LNG Midstream": {
        "broad_sector": "Power, Renewables & Oil/Gas",
        "sens": {"crude_up": +0.18, "natgas_up": -0.88, "usdinr_up": -0.52, "us10y_up": -0.15, "fed_up": -0.10, "rbi_up": -0.15},
        "mechanism": "Spikes in Henry Hub / spot LNG and USD-INR raise imported gas feedstock cost for CNG/PNG distributors, squeezing EBITDA/scm unless passed through; mildly benefits when high petrol/diesel prices push CNG conversion.",
        "key_stocks": ["IGL", "MGL", "GUJGASLTD", "ATGL", "GAIL", "PETRONET", "GSPL", "IRMENERGY", "MAHANAGAR"],
    },
    "Fertilizers & Urea (Gas Feedstock)": {
        "broad_sector": "Chemicals, Agro & Mfg",
        "sens": {"crude_up": -0.35, "natgas_up": -0.85, "usdinr_up": -0.58, "us10y_up": -0.12, "fed_up": -0.10, "rbi_up": -0.28},
        "mechanism": "Natural gas/LNG is the primary feedstock (~70-80% of urea production cost) and phosphoric acid/potash are dollar imports; higher gas & USD-INR inflate subsidy receivables and short-term working capital borrowing.",
        "key_stocks": ["CHAMBLFERT", "COROMANDEL", "GNFC", "DEEPAKFERT", "RCF", "FACT", "NFL", "GSFC", "PARADEEP", "ZUARI"],
    },
    "Aviation (ATF & USD Lease Intensive)": {
        "broad_sector": "Realty, Hotels & Telecom",
        "sens": {"crude_up": -0.94, "natgas_up": -0.05, "usdinr_up": -0.86, "us10y_up": -0.25, "fed_up": -0.20, "rbi_up": -0.22},
        "mechanism": "Suffers a severe Double Whammy when Crude rises and INR depreciates: Aviation Turbine Fuel (ATF) is 35-40% of operating cost, and aircraft lease obligations, maintenance, and spares are USD-denominated.",
        "key_stocks": ["INDIGO", "SPICEJET", "TAALENT"],
    },
    "Paints, Coatings & Adhesives": {
        "broad_sector": "FMCG, Retail & Consumer",
        "sens": {"crude_up": -0.84, "natgas_up": -0.20, "usdinr_up": -0.48, "us10y_up": -0.22, "fed_up": -0.15, "rbi_up": -0.25},
        "mechanism": "Crude derivatives (titanium dioxide, monomers, solvents, vinyl acetate, packaging) represent ~50-55% of raw material cost; falling crude directly expands gross margins by 150-300 bps with a 1-quarter lag.",
        "key_stocks": ["ASIANPAINT", "BERGEPAINT", "KANSAINER", "INDIGOPNTS", "AKZOINDIA", "SHALPAINTS", "PIDILITIND"],
    },
    "Tyres, Carbon Black & Rubber Products": {
        "broad_sector": "Auto & EV Mobility",
        "sens": {"crude_up": -0.78, "natgas_up": -0.20, "usdinr_up": -0.35, "us10y_up": -0.15, "fed_up": -0.12, "rbi_up": -0.30},
        "mechanism": "Synthetic rubber, carbon black, nylon tyre cord, and rubber chemicals are direct petrochemical derivatives; crude spikes compress EBITDA margins while RBI rate hikes slow replacement/OEM vehicle demand.",
        "key_stocks": ["MRF", "APOLLOTYRE", "BALKRISIND", "CEAT", "JKTYRE", "PCBL", "GOODYEAR", "TVSSRICHAK"],
    },
    "Lubricants, Plastic Pipes & Packaging": {
        "broad_sector": "Chemicals, Agro & Mfg",
        "sens": {"crude_up": -0.74, "natgas_up": -0.25, "usdinr_up": -0.45, "us10y_up": -0.15, "fed_up": -0.10, "rbi_up": -0.25},
        "mechanism": "Base oil, PVC resin, HDPE/PP polymers, and BOPP films track crude and naphtha prices; lower crude and stable INR reduce resin inventory cost and support housing/plumbing volume.",
        "key_stocks": ["CASTROLIND", "GULFOILLUB", "SUPREMEIND", "ASTRAL", "FINOLEXIND", "PRINCEPIPE", "UFPLEX", "EPL", "NILKAMAL"],
    },
    "IT Services & Global Software (USD Earner)": {
        "broad_sector": "IT & Software",
        "sens": {"crude_up": -0.05, "natgas_up": 0.00, "usdinr_up": +0.86, "us10y_up": -0.58, "fed_up": -0.64, "rbi_up": +0.05},
        "mechanism": "Earns 60-85% of revenue in USD/EUR with INR talent costs (~25-35 bps EBIT margin expansion per 1% INR depreciation), but faces valuation multiple compression and tighter US BFSI/enterprise tech budgets when US 10Y yields and Fed rates rise.",
        "key_stocks": ["TCS", "INFY", "HCLTECH", "WIPRO", "TECHM", "LTIM", "OFSS", "PERSISTENT", "COFORGE", "KPITTECH", "TATAELXSI", "MPHASIS", "CYIENT", "ZENSARTECH", "SONATSOFTW", "BIRLASOFT", "LATENTVIEW", "MASTEK"],
    },
    "Export Pharma, API & CDMO (USD Earner)": {
        "broad_sector": "Pharma & Healthcare",
        "sens": {"crude_up": -0.18, "natgas_up": -0.12, "usdinr_up": +0.76, "us10y_up": -0.18, "fed_up": -0.12, "rbi_up": 0.00},
        "mechanism": "US generics and global CDMO contracts are billed in USD, giving strong operating leverage to INR depreciation; inelastic healthcare demand makes it a defensive shelter during Fed/RBI rate hikes, though petrochemical solvents/KSM imports have minor crude sensitivity.",
        "key_stocks": ["SUNPHARMA", "DIVISLAB", "CIPLA", "DRREDDY", "LUPIN", "AUROPHARMA", "ZYDUSLIFE", "BIOCON", "LAURUSLABS", "GLENMARK", "GRANULES", "NATCOPHARM", "SYNGENE", "PIRAMALPHARM", "SUVENPHAR", "JUBLPHARMA"],
    },
    "Domestic Pharma & Hospital Chains": {
        "broad_sector": "Pharma & Healthcare",
        "sens": {"crude_up": -0.10, "natgas_up": -0.08, "usdinr_up": -0.15, "us10y_up": -0.12, "fed_up": -0.08, "rbi_up": -0.10},
        "mechanism": "Primarily domestic INR cash flows with high pricing power and low cyclicality; imported medical equipment costs rise slightly when INR weakens.",
        "key_stocks": ["APOLLOHOSP", "MAXHEALTH", "FORTIS", "NH", "KIMS", "ASTERDM", "MEDANTA", "RAINBOW", "MANKIND", "TORNTPHARM", "ALKEM", "IPCALAB", "JBCHEPHARM", "ERIS"],
    },
    "Specialty & Fluorochemicals (Export)": {
        "broad_sector": "Chemicals, Agro & Mfg",
        "sens": {"crude_up": -0.52, "natgas_up": -0.42, "usdinr_up": +0.58, "us10y_up": -0.22, "fed_up": -0.20, "rbi_up": -0.18},
        "mechanism": "Global agrochem/fluorochemical exports benefit from a weaker Rupee (USD billing), but benzene, toluene, and power/gas feedstock costs rise when Crude and Natural Gas surge.",
        "key_stocks": ["SRF", "PIIND", "UPL", "NAVINFLUOR", "FLUOROCHEM", "DEEPAKNTR", "AARTIIND", "ATUL", "VINATIORGA", "CLEAN", "FINEORG", "ALKYLAMINE", "ANUPAM", "TATACHEM"],
    },
    "Private Banks (High CASA & High FII)": {
        "broad_sector": "Banking & Finance",
        "sens": {"crude_up": -0.32, "natgas_up": -0.08, "usdinr_up": -0.45, "us10y_up": -0.68, "fed_up": -0.52, "rbi_up": +0.34},
        "mechanism": "High CASA deposits allow EBLR floating loans (~45-55% of book) to reprice faster than term deposits on modest RBI rate hikes (+8-10 bps NIM tailwind initially), but high FII ownership makes them the primary liquid target of FII selling when US 10Y yields and USD-INR spike.",
        "key_stocks": ["HDFCBANK", "ICICIBANK", "KOTAKBANK", "AXISBANK", "INDUSINDBK", "FEDERALBNK", "IDFCFIRSTB", "BANDHANBNK", "RBLBANK", "KARURVYSYA", "CITYUNION"],
    },
    "PSU Banks (G-Sec Treasury & Corporate Book)": {
        "broad_sector": "Banking & Finance",
        "sens": {"crude_up": -0.35, "natgas_up": -0.10, "usdinr_up": -0.30, "us10y_up": -0.32, "fed_up": -0.25, "rbi_up": -0.38},
        "mechanism": "Large statutory SLR / G-Sec bond portfolios suffer mark-to-market (MTM) treasury losses when RBI hikes rates and India 10Y yields rise, whereas RBI rate cuts generate substantial treasury trading gains alongside MCLR loan growth.",
        "key_stocks": ["SBIN", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "INDIANB", "IOB", "UCOBANK", "MAHABANK", "CENTRALBK", "BANKINDIA", "IDBI"],
    },
    "NBFCs, Housing Finance & Vehicle Finance (Wholesale Funded)": {
        "broad_sector": "Banking & Finance",
        "sens": {"crude_up": -0.30, "natgas_up": -0.08, "usdinr_up": -0.32, "us10y_up": -0.45, "fed_up": -0.38, "rbi_up": -0.86},
        "mechanism": "Lacks low-cost CASA deposits and borrows from banks/NCD commercial paper; RBI rate hikes immediately raise wholesale Cost of Funds (CoF) and squeeze NIMs, whereas RBI rate cuts directly expand spreads and accelerate retail/housing credit demand.",
        "key_stocks": ["BAJFINANCE", "BAJAJFINSV", "CHOLAFIN", "SHRIRAMFIN", "M&MFIN", "SUNDARAMFIN", "LICHSGFIN", "PNBHOUSING", "HOMEFIRST", "AAVAS", "APTUS", "CANFINHOME", "POONAWALLA", "LTF", "ABCAPITAL", "PFC", "RECLTD", "IREDA", "IRFC", "SBICARD"],
    },
    "Gold Loan & Capital Market Intermediaries": {
        "broad_sector": "Banking & Finance",
        "sens": {"crude_up": +0.05, "natgas_up": 0.00, "usdinr_up": +0.20, "us10y_up": -0.28, "fed_up": -0.22, "rbi_up": -0.25},
        "mechanism": "Gold lenders benefit when global macro/currency uncertainty lifts INR gold prices (higher collateral LTV), while exchanges/depositories/AMCs benefit from domestic liquidity and lower rates.",
        "key_stocks": ["MUTHOOTFIN", "MANAPPURAM", "IIFL", "BSE", "MCX", "CDSL", "ANGELONE", "MOTILALOFS", "HDFCAMC", "NAM-INDIA", "UTIAMC", "CAMS", "KFINTECH", "JIOFIN", "LICI", "SBILIFE", "HDFCLIFE", "ICICIPRULI"],
    },
    "Real Estate & Residential/Commercial Developers": {
        "broad_sector": "Realty, Hotels & Telecom",
        "sens": {"crude_up": -0.30, "natgas_up": -0.10, "usdinr_up": -0.25, "us10y_up": -0.38, "fed_up": -0.30, "rbi_up": -0.92},
        "mechanism": "Highly sensitive to RBI Repo & home-loan WALR rates: every 25 bps mortgage hike raises 20-25Y home loan EMIs and developer construction finance costs, whereas RBI rate cuts ignite residential pre-sales and cap-rate compression.",
        "key_stocks": ["DLF", "MACROTECH", "GODREJPROP", "OBEROIRLTY", "PRESTIGE", "PHOENIXLTD", "BRIGADE", "SOBHA", "SIGNATURE", "SUNTECK", "MAHLIFE", "ANANTRAJ", "RAYMOND"],
    },
    "Auto OEMs (4W, 2W, CV & Tractors)": {
        "broad_sector": "Auto & EV Mobility",
        "sens": {"crude_up": -0.62, "natgas_up": -0.15, "usdinr_up": -0.15, "us10y_up": -0.25, "fed_up": -0.20, "rbi_up": -0.78},
        "mechanism": "75-80% of Indian passenger & commercial vehicles are financed; RBI rate hikes raise vehicle loan EMIs while high crude/fuel prices hurt total cost of ownership and plastic/rubber input costs. Export-heavy 2W OEMs (`BAJAJ-AUTO`, `TVSMOTOR`) get a partial offset from USD-INR depreciation.",
        "key_stocks": ["MARUTI", "M&M", "TATAMOTORS", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO", "TVSMOTOR", "ASHOKLEY", "ESCORT", "ESCORTS", "FORCEMOT", "OLECTRA", "JBMA"],
    },
    "Auto Ancillaries & Global Forging Exporters": {
        "broad_sector": "Auto & EV Mobility",
        "sens": {"crude_up": -0.38, "natgas_up": -0.22, "usdinr_up": +0.52, "us10y_up": -0.32, "fed_up": -0.35, "rbi_up": -0.35},
        "mechanism": "Global forging/drivetrain exporters (`BHARATFORG`, `SONACOMS`, `MOTHERSON`, `ENDURANCE`) earn substantial USD/EUR revenue (benefiting from INR depreciation), though high energy prices and US/EU rate hikes weigh on overseas OEM volumes.",
        "key_stocks": ["BHARATFORG", "MOTHERSON", "SONACOMS", "BOSCHLTD", "TIINDIA", "UNO-MINDA", "UNOMINDA", "ENDURANCE", "SCHAEFFLER", "TIMKEN", "SKFINDIA", "SUNDRMFAST", "SUPRAJIT", "CRAFTSMAN", "SANSERA", "EXIDEIND", "ARE&M"],
    },
    "EMS, Consumer Electronics & Import-Heavy Mfg": {
        "broad_sector": "Capital Goods, Infra & EMS",
        "sens": {"crude_up": -0.28, "natgas_up": -0.10, "usdinr_up": -0.68, "us10y_up": -0.38, "fed_up": -0.30, "rbi_up": -0.45},
        "mechanism": "Imports semiconductors, PCBs, displays, and compressors priced in USD/CNY; Rupee depreciation raises landed component cost while higher domestic interest rates slow consumer durable financing.",
        "key_stocks": ["DIXON", "AMBER", "KAYNES", "SYRMA", "PGEL", "CYIENTDLM", "AVALON", "VOLTAS", "BLUESTARCO", "HAVELLS", "WHIRLPOOL", "CROMPTON"],
    },
    "Capital Goods, EPC Infra, Cables & Railways": {
        "broad_sector": "Capital Goods, Infra & EMS",
        "sens": {"crude_up": -0.35, "natgas_up": -0.18, "usdinr_up": -0.20, "us10y_up": -0.28, "fed_up": -0.22, "rbi_up": -0.58},
        "mechanism": "EPC contractors and infra builders carry working-capital debt and bitumen/fuel exposure; lower RBI interest rates and benign crude reduce project financing costs and accelerate private/government capex.",
        "key_stocks": ["LT", "SIEMENS", "ABB", "CGPOWER", "BHEL", "CUMMINSIND", "THERMAX", "POLYCAB", "KEI", "RRKABEL", "APARINDS", "RVNL", "IRCON", "RITES", "TITAGARH", "JWL", "ADANIPORTS", "CONCOR", "KALPATPOWR", "KEC", "NCC", "PNCINFRA", "KNRCON", "HITACHI", "TRITURBINE"],
    },
    "Defence & Aerospace PSUs": {
        "broad_sector": "Defence, Aerospace & Ship",
        "sens": {"crude_up": -0.05, "natgas_up": -0.05, "usdinr_up": -0.12, "us10y_up": -0.10, "fed_up": -0.08, "rbi_up": -0.10},
        "mechanism": "Backed by sovereign MoD order books and net-cash balance sheets (insulated from RBI rate hikes and global commercial demand cycles); minor USD import exposure on avionics/propulsion sub-systems.",
        "key_stocks": ["HAL", "BEL", "MAZDOCK", "BDL", "COCHINSHIP", "GRSE", "SOLARINDS", "BEML", "DATAPATTNS", "MTARTECH", "PARAS", "ZENTEC", "ASTRAZEN", "ASTRAMICRO", "MIDHANI"],
    },
    "Metals & Mining (Ferrous & Non-Ferrous)": {
        "broad_sector": "Metals, Mining & Cement",
        "sens": {"crude_up": +0.22, "natgas_up": -0.28, "usdinr_up": +0.32, "us10y_up": -0.48, "fed_up": -0.52, "rbi_up": -0.42},
        "mechanism": "Domestic steel/aluminium/zinc prices are benchmarked to landed USD import parity (so a weaker Rupee lifts domestic INR realization), while Fed rate cuts and a weaker USD boost global LME commodity cycles.",
        "key_stocks": ["TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "HINDZINC", "JINDALSTEL", "SAIL", "NMDC", "NATIONALUM", "APLAPOLLO", "JSL", "RATNAMANI", "WELCORP", "SHYAMMETL", "MOIL", "GMDC"],
    },
    "Cement & Building Materials (Energy Intensive)": {
        "broad_sector": "Metals, Mining & Cement",
        "sens": {"crude_up": -0.68, "natgas_up": -0.45, "usdinr_up": -0.42, "us10y_up": -0.18, "fed_up": -0.15, "rbi_up": -0.52},
        "mechanism": "Power, petcoke/imported coal, and diesel freight account for ~55-60% of cement operating cost; rising crude/energy and USD-INR squeeze EBITDA/tonne while high RBI rates slow housing/infra construction.",
        "key_stocks": ["ULTRACEMCO", "AMBUJACEM", "SHREECEM", "GRASIM", "DALBHARAT", "ACC", "RAMCOCEM", "JKCEMENT", "BIRLACORPN", "STAR", "INDIACEM", "NUVOCO", "PRSMJOHNSN", "CERA", "KAJARIACER", "SOMANYCERA"],
    },
    "Power Utilities, Coal & Renewables": {
        "broad_sector": "Power, Renewables & Oil/Gas",
        "sens": {"crude_up": +0.08, "natgas_up": -0.25, "usdinr_up": -0.22, "us10y_up": -0.25, "fed_up": -0.20, "rbi_up": -0.48},
        "mechanism": "Regulated/merchant thermal and renewable IPPs carry high project debt (benefiting from RBI rate cuts), while Coal India benefits when expensive oil/LNG increases thermal coal substitution demand.",
        "key_stocks": ["NTPC", "POWERGRID", "COALINDIA", "TATAPOWER", "ADANIPOWER", "ADANIGREEN", "JSWENERGY", "NHPC", "SJVN", "TORNTPHWR", "TORNTPOWER", "CESC", "NLCINDIA", "IEX", "SUZLON", "INOXWIND", "WAAREEENER", "PREMIERENE"],
    },
    "FMCG Staples, Food & Retail": {
        "broad_sector": "FMCG, Retail & Consumer",
        "sens": {"crude_up": -0.42, "natgas_up": -0.12, "usdinr_up": -0.25, "us10y_up": -0.12, "fed_up": -0.08, "rbi_up": -0.18},
        "mechanism": "Defensive cash-rich franchises outperform during rate hikes, but palm oil, linear alkyl benzene (detergents), packaging, and rural freight costs face margin pressure when crude and USD-INR surge.",
        "key_stocks": ["HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR", "MARICO", "GODREJCP", "COLPAL", "TATACONSUM", "VBL", "UBL", "UNITDSPR", "RADICO", "DMART", "TRENT", "TITAN", "PAGEIND", "MANYAVAR", "METROBRAND", "BATAINDIA", "RELAXO", "ETERNAL", "SWIGGY", "NYKAA", "PATANJALI", "EMAMILTD", "JYOTHYLAB", "BIKAJI"],
    },
    "Telecom, Towers & Hospitality": {
        "broad_sector": "Realty, Hotels & Telecom",
        "sens": {"crude_up": -0.20, "natgas_up": -0.08, "usdinr_up": -0.32, "us10y_up": -0.22, "fed_up": -0.18, "rbi_up": -0.35},
        "mechanism": "Telecom carriers and tower companies carry spectrum/capex debt and imported 5G network gear (benefiting from lower interest rates and a stable Rupee), while diesel prices affect rural tower power costs.",
        "key_stocks": ["BHARTIARTL", "IDEA", "INDUSTOWER", "TATACOMM", "HFCL", "STERLITE", "STLTECH", "TEJASNET", "ROUTE", "INDHOTEL", "EIHOTEL", "CHALET", "LEMON", "LEMONTREE", "MHRIL", "IRCTC", "EASYMYTRIP"],
    },
}

# Build fast O(1) symbol -> sub_industry lookup table from key_stocks
_SYM_TO_SUB_INDUSTRY: dict[str, str] = {}
for _sub_name, _prof in SUB_INDUSTRY_PROFILES.items():
    for _sym in _prof["key_stocks"]:
        _SYM_TO_SUB_INDUSTRY[_sym.upper()] = _sub_name


def infer_sub_industry(symbol: str, name: str = "", broad_sector: str = "") -> str:
    """Deterministic value-chain classifier mapping any of the 3,226 NSE/BSE stocks to its exact economic sub-industry."""
    sym = str(symbol or "").strip().upper().replace(".NS", "").replace(".BO", "")
    if sym in _SYM_TO_SUB_INDUSTRY:
        return _SYM_TO_SUB_INDUSTRY[sym]

    nl = f"{sym} {str(name or '').upper()}"
    sec = str(broad_sector or "")

    # 1. Oil, Gas, Refining, Fertilizers, Paints, Tyres, Aviation, Plastics
    if any(k in nl for k in ("EXPLOR", "OFFSHORE", "DRILL", "OILFIELD", "SELAN", "HOEC", "ONGC", "OIL INDIA")):
        return "Oil & Gas Upstream (E&P)"
    if any(k in nl for k in ("PETROLEUM", "REFINERIES", "REFINERY", "MRPL", "CHENNAI PETRO")):
        return "Refining & Integrated Petrochem"
    if any(k in nl for k in ("INDRAPRASTHA GAS", "MAHANAGAR GAS", "GUJARAT GAS", "ADANI TOTAL", "PETRONET", "GAIL", "CITY GAS")):
        return "City Gas Distribution & LNG Midstream"
    if any(k in nl for k in ("FERTILIZ", "FERTILIS", "UREA", "AGROCHEM", "COROMANDEL", "CHAMBAL", "RASHTRIYA CHEM", "FACT")):
        return "Fertilizers & Urea (Gas Feedstock)"
    if any(k in nl for k in ("AVIATION", "AIRWAYS", "AIRLINE", "INTERGLOBE", "SPICEJET")):
        return "Aviation (ATF & USD Lease Intensive)"
    if any(k in nl for k in ("PAINT", "COATING", "ADHESIVE", "PIDILITE", "BERGER", "KANSAINER", "AKZO")):
        return "Paints, Coatings & Adhesives"
    if any(k in nl for k in ("TYRE", "TIRE", "CARBON BLACK", "RUBBER", "BALKRISHNA", "CEAT", "APOLLO TYRE", "MRF")):
        return "Tyres, Carbon Black & Rubber Products"
    if any(k in nl for k in ("LUBRICANT", "CASTROL", "GULF OIL", "PIPES", "PLASTIC", "POLYMER", "SUPREME IND", "ASTRAL", "FINOLEX", "PACKAGING", "POLYFILM")):
        return "Lubricants, Plastic Pipes & Packaging"

    # 2. Banking & Finance sub-segments (Private Bank vs PSU Bank vs NBFC/HFC vs Gold/Capital Markets)
    if "BANK" in nl:
        if any(k in nl for k in ("STATE BANK", "PUNJAB NATIONAL", "BANK OF BARODA", "CANARA", "UNION BANK", "INDIAN BANK", "BANK OF INDIA", "CENTRAL BANK", "MAHARASHTRA", "UCO ", "OVERSEAS")):
            return "PSU Banks (G-Sec Treasury & Corporate Book)"
        return "Private Banks (High CASA & High FII)"
    if any(k in nl for k in ("GOLD", "MUTHOOT", "MANAPPURAM", "EXCHANGE", "DEPOSITORY", "BROKING", "ASSET MANAGEMENT", "AMC", "WEALTH", "INSURANCE", "LIFE", "LOMBARD")):
        return "Gold Loan & Capital Market Intermediaries"
    if any(k in nl for k in ("FINANCE", "FIN", "HOUSING", "HOME", "CREDIT", "LEASING", "CAPITAL", "CHOLAMANDALAM", "SHRIRAM", "BAJAJ FIN", "SUNDARAM")) or sec == "Banking & Finance":
        return "NBFCs, Housing Finance & Vehicle Finance (Wholesale Funded)"

    # 3. IT & Pharma sub-segments
    if sec == "IT & Software" or any(k in nl for k in ("TECH", "SOFTWARE", "INFOSYS", "WIPRO", "DIGITAL", "COMPUT", "SYSTEMS", "CYBER", "CLOUD", "DATAMATICS")):
        return "IT Services & Global Software (USD Earner)"
    if any(k in nl for k in ("HOSPITAL", "HEALTHCARE", "DIAGNOSTIC", "CLINIC", "APOLLO HOSP", "MAX HEALTH", "FORTIS", "NARAYANA", "METROPOLIS", "LAL PATH")):
        return "Domestic Pharma & Hospital Chains"
    if sec == "Pharma & Healthcare" or any(k in nl for k in ("PHARMA", "LABORATOR", "DRUG", "BIO", "REMEDIES", "LIFESCIENCE", "FORMULATION")):
        return "Export Pharma, API & CDMO (USD Earner)"

    # 4. Auto, Real Estate, EMS, Infra, Defence, Metals, Cement, Power, Chemicals, FMCG
    if any(k in nl for k in ("FORG", "COMPONENTS", "AXLE", "GEAR", "FASTENER", "BEARING", "MOTHERSON", "SONA BLW", "BOSCH", "ENDURANCE", "MINDA", "BATTERY", "EXIDE", "AMARA RAJA")):
        return "Auto Ancillaries & Global Forging Exporters"
    if sec == "Auto & EV Mobility" or any(k in nl for k in ("MOTOR", "AUTO", "TRACTOR", "SCOOTER", "MARUTI", "MAHINDRA", "EICHER")):
        return "Auto OEMs (4W, 2W, CV & Tractors)"
    if any(k in nl for k in ("REALTY", "REAL ESTATE", "PROPERTIES", "DEVELOPERS", "HOUSING DEV", "DLF", "OBEROI", "PRESTIGE", "BRIGADE", "SOBHA", "LODHA", "MACROTECH")):
        return "Real Estate & Residential/Commercial Developers"
    if any(k in nl for k in ("DIXON", "AMBER", "KAYNES", "SYRMA", "ELECTRONICS", "APPLIANCE", "AIR CONDITION", "VOLTAS", "BLUE STAR")):
        return "EMS, Consumer Electronics & Import-Heavy Mfg"
    if sec == "Defence, Aerospace & Ship" or any(k in nl for k in ("DEFENCE", "AEROSPACE", "SHIPBUILD", "DOCKYARD", "MISSILE", "DRONE", "EXPLOSIVE")):
        return "Defence & Aerospace PSUs"
    if any(k in nl for k in ("CEMENT", "CERAMIC", "TILES", "GRANITE", "SANITARY", "ULTRATECH", "AMBUJA", "SHREE CEMENT", "DALMIA")):
        return "Cement & Building Materials (Energy Intensive)"
    if sec == "Metals, Mining & Cement" or any(k in nl for k in ("STEEL", "ALUMIN", "ZINC", "COPPER", "ALLOY", "IRON", "MINING", "MINERAL", "METALS", "FOUNDRY")):
        return "Metals & Mining (Ferrous & Non-Ferrous)"
    if sec == "Power, Renewables & Oil/Gas" or any(k in nl for k in ("POWER", "ENERGY", "SOLAR", "WIND", "HYDRO", "COAL", "TRANSMISSION", "GREEN")):
        return "Power Utilities, Coal & Renewables"
    if sec == "Chemicals, Agro & Mfg" or any(k in nl for k in ("CHEM", "FLUORO", "ALKALI", "AMINE", "ORGANICS", "SPECIALTY", "DYES")):
        return "Specialty & Fluorochemicals (Export)"
    if sec == "Capital Goods, Infra & EMS" or any(k in nl for k in ("INFRA", "CONSTRUCT", "ENGINEERING", "CABLE", "WIRES", "TURBINE", "HEAVY", "PORT", "LOGISTICS", "RAIL")):
        return "Capital Goods, EPC Infra, Cables & Railways"
    if sec == "Realty, Hotels & Telecom" or any(k in nl for k in ("TELECOM", "COMMUNICATION", "TOWER", "HOTEL", "HOSPITALITY", "RESORT", "TOUR")):
        return "Telecom, Towers & Hospitality"

    return "FMCG Staples, Food & Retail"


# --------------------------------------------------------------------------------------
# PRESET MACRO SCENARIOS (Plus "live" which reads actual Yahoo Finance macro moves)
# --------------------------------------------------------------------------------------
MACRO_SCENARIO_PRESETS: dict[str, dict[str, Any]] = {
    "live": {
        "name": "Live Cross-Asset Market Regime (Auto-Synced)",
        "description": "Evaluates real 5-day & 20-day moves in Brent Crude, Natural Gas, USD-INR, US 10Y Treasury Yield, US 13W T-Bill proxy, and RBI Repo/G-Sec.",
        "overrides": {},
    },
    "crude_spike": {
        "name": "Scenario: Crude Oil Shock (+8% Surge) & INR Weakness (+0.7%)",
        "description": "Geopolitical / OPEC supply shock: Brent Crude jumps +8%, Natural Gas +4%, USD-INR weakens +0.7% (Imported Inflation Double Whammy).",
        "overrides": {"crude_chg_pct": +8.0, "natgas_chg_pct": +4.0, "usdinr_chg_pct": +0.7, "us10y_chg_bps": +8.0, "fed_chg_bps": 0.0, "rbi_chg_bps": +10.0},
    },
    "crude_crash": {
        "name": "Scenario: Crude Oil & Energy Cool-Off (-7% Drop)",
        "description": "Global supply glut: Brent Crude drops -7%, Natural Gas drops -6%, USD-INR appreciates -0.5% (Margin windfall for OMCs, Paints, Aviation, Tyres, CGD).",
        "overrides": {"crude_chg_pct": -7.0, "natgas_chg_pct": -6.0, "usdinr_chg_pct": -0.5, "us10y_chg_bps": -10.0, "fed_chg_bps": 0.0, "rbi_chg_bps": -15.0},
    },
    "rupee_depreciation": {
        "name": "Scenario: USD-INR Breakout / Rupee Depreciation (+1.5%)",
        "description": "Strong US Dollar index: USD-INR rises +1.5% alongside +12 bps US 10Y yield (Tailwind for IT & Export Pharma; headwind for Aviation, EMS & Importers).",
        "overrides": {"crude_chg_pct": +1.0, "natgas_chg_pct": 0.0, "usdinr_chg_pct": +1.5, "us10y_chg_bps": +12.0, "fed_chg_bps": +5.0, "rbi_chg_bps": 0.0},
    },
    "us_yield_spike": {
        "name": "Scenario: US 10Y Bond Yield Spike (+25 bps) & Hawkish Fed (+25 bps)",
        "description": "US Treasury selloff narrows India-US spread, triggering FII outflows from Private Banks & compressing IT multiples while defensive cash-flow names hold up.",
        "overrides": {"crude_chg_pct": 0.0, "natgas_chg_pct": 0.0, "usdinr_chg_pct": +0.8, "us10y_chg_bps": +25.0, "fed_chg_bps": +25.0, "rbi_chg_bps": +10.0},
    },
    "rbi_rate_cut": {
        "name": "Scenario: RBI Repo Rate Cut (-25 bps) + Global Easing",
        "description": "RBI cuts Repo Rate by 25 bps with benign inflation: strong tailwind for Wholesale NBFCs, Real Estate, Auto OEMs, and PSU Bank G-Sec treasuries.",
        "overrides": {"crude_chg_pct": -2.5, "natgas_chg_pct": -2.0, "usdinr_chg_pct": -0.3, "us10y_chg_bps": -15.0, "fed_chg_bps": -25.0, "rbi_chg_bps": -25.0},
    },
    "rbi_rate_hike": {
        "name": "Scenario: RBI Repo Rate Hike (+25 bps) & Liquidity Tightening",
        "description": "RBI raises Repo Rate by 25 bps to anchor inflation: lifts EBLR NIMs for High-CASA Private Banks initially, but pressures Realty, NBFCs, Autos & PSU G-Sec books.",
        "overrides": {"crude_chg_pct": +3.0, "natgas_chg_pct": +1.5, "usdinr_chg_pct": +0.4, "us10y_chg_bps": +10.0, "fed_chg_bps": 0.0, "rbi_chg_bps": +25.0},
    },
    "gold_rally": {"name":"Scenario: Gold rally (+9%)", "description":"Hypothetical precious-metal rise; jewellery and collateral sensitivity are conditional.",
                   "overrides":{"crude_chg_pct":0,"natgas_chg_pct":0,"usdinr_chg_pct":0,"us10y_chg_bps":0,"fed_chg_bps":0,"rbi_chg_bps":0, **METAL_SCENARIO_OVERRIDES['gold_rally']}},
    "silver_surge": {"name":"Scenario: Silver surge (+18%)", "description":"Hypothetical industrial silver paste and precious-metal demand shock.",
                     "overrides":{"crude_chg_pct":0,"natgas_chg_pct":0,"usdinr_chg_pct":0,"us10y_chg_bps":0,"fed_chg_bps":0,"rbi_chg_bps":0, **METAL_SCENARIO_OVERRIDES['silver_surge']}},
    "industrial_metals_boom": {"name":"Scenario: Industrial metals boom", "description":"Hypothetical copper, aluminium and US HRC rise; foreign benchmarks only.",
                "overrides":{"crude_chg_pct":0,"natgas_chg_pct":0,"usdinr_chg_pct":0,"us10y_chg_bps":0,"fed_chg_bps":0,"rbi_chg_bps":0, **METAL_SCENARIO_OVERRIDES['industrial_metals_boom']}},
    "metals_correction": {"name":"Scenario: Metals correction", "description":"Hypothetical precious and industrial metals drawdown.",
                "overrides":{"crude_chg_pct":0,"natgas_chg_pct":0,"usdinr_chg_pct":0,"us10y_chg_bps":0,"fed_chg_bps":0,"rbi_chg_bps":0, **METAL_SCENARIO_OVERRIDES['metals_correction']}},
    "natgas_surge": {
        "name": "Scenario: Natural Gas / Spot LNG Spike (+12%)",
        "description": "Winter/supply LNG spike: Natural Gas jumps +12% (lifts ONGC/OIL upstream gas realization, squeezes City Gas IGL/MGL/GUJGAS and Urea Fertilizers).",
        "overrides": {"crude_chg_pct": +2.0, "natgas_chg_pct": +12.0, "usdinr_chg_pct": +0.3, "us10y_chg_bps": 0.0, "fed_chg_bps": 0.0, "rbi_chg_bps": 0.0},
    },
}


# v6.6.5: No sample price, percentage or policy quote is a market observation.
# A dated official RBI reference is loaded separately; 13-week US bills are NOT
# the Federal Reserve target rate. Provider errors never retain invented values.
_MACRO_CACHE: dict[str, Any] = {"ts": 0.0, "state": {}, "series": {}}
_MACRO_REFRESH_LOCK = threading.Lock()
MACRO_REFERENCE_PATH = Path(__file__).resolve().parent.parent / 'data' / 'macro_policy_reference.json'
MACRO_TTL_DAYS = 7  # delayed daily quote is never a live executable tick
MACRO_MAX_CROSS_FACTOR_SKEW_DAYS = 4  # common-dated cross-asset observation threshold
MACRO_WINDOW_MAX_CALENDAR_DAYS = 65  # avoid calling sparse months-old bars 20 trading sessions
POLICY_TTL_DAYS = 14
_MACRO_FIELDS = {
    'brent_crude': ('brent_usd', 'USD/barrel', 'Brent futures (BZ=F)'),
    'wti_crude': ('wti_usd', 'USD/barrel', 'WTI futures (CL=F)'),
    'natgas': ('natgas_usd', 'USD/MMBtu', 'Henry Hub futures (NG=F), not Indian LNG spot'),
    'usdinr': ('usdinr', 'INR/USD', 'Yahoo INR=X indicative FX, not FBIL fixing'),
    'us10y': ('us10y_pct', 'pct', 'CBOE US 10Y yield proxy (^TNX)'),
    'us_fed_irx': ('us13w_tbill_pct', 'pct', 'US 13W T-Bill yield (^IRX), NOT Fed policy rate'),
    **{key:(spec['field'],spec['unit'],spec['label']) for key,spec in METALS.items()},
}


def _macro_date(value):
    try:
        if value is None or pd.isna(value):
            return None
        stamp=pd.Timestamp(value)
        return stamp.date() if not pd.isna(stamp) else None
    except (TypeError, ValueError, OverflowError):
        return None


class _PolicyTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]
    def handle_data(self, data):
        self.parts.append(data)


def refresh_official_rbi_policy(cfg) -> dict:
    """Read-only, daily official RBI home-page check. No date/effective-date guessing.

    An unchanged officially observed rate inherits ONLY the previously verified
    effective date. A changed rate requires a separately verified policy decision
    before it is eligible as a causal-shock input.
    """
    import requests
    today=ist_now().date()
    try:
        resp=requests.get('https://www.rbi.org.in/Home.aspx',timeout=12,
                          headers={'User-Agent':'Mozilla/5.0','Accept':'text/html'})
        if resp.status_code!=200 or 'html' not in resp.headers.get('Content-Type','').lower():
            raise ValueError('RBI_NOT_HTML_200')
        if len(resp.content)>2_000_000 or len(resp.content)<100:
            raise ValueError('RBI_RESPONSE_SIZE')
        parser=_PolicyTextExtractor();parser.feed(resp.text)
        plain=' '.join(' '.join(parser.parts).split())
        matches=re.findall(r'Policy\s+Repo\s+Rate\s*:?\s*(\d{1,2}(?:\.\d+)?)\s*%',plain,re.I)
        if len(matches)!=1:
            raise ValueError('RBI_REPO_NOT_UNAMBIGUOUS')
        value=float(matches[0])
        if not math.isfinite(value) or not 0<value<30:
            raise ValueError('RBI_INVALID_RATE')
        original=json.loads(MACRO_REFERENCE_PATH.read_text(encoding='utf-8'))
        old=float(original['rbi_repo_pct'])
        # A changed rate alone does not prove its date of policy implementation.
        effective=original.get('effective_date') if abs(old-value)<1e-9 else None
        status='VERIFIED_UNCHANGED_RATE' if effective else 'EFFECTIVE_DATE_UNVERIFIED'
        record={'rbi_repo_pct':value, 'observed_date':today.isoformat(),
                'effective_date':effective,'source_url':'https://www.rbi.org.in/Home.aspx',
                'source_type':'RBI_OFFICIAL_HOME_POLICY_RATE', 'status':status}
        path=Path(cfg.cache_dir)/'rbi_policy_autofetched.json'
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(record),encoding='utf-8');tmp.replace(path)
        return record
    except Exception as exc:
        # No synthetic policy updates. Preserve prior verified reference.
        return {'status':'PROVIDER_UNAVAILABLE','error_type':type(exc).__name__}


def _policy_reference(now=None, cfg=None):
    """Date-qualified RBI reference; a failed web fetch does not alter it."""
    today=(now or ist_now()).date()
    try:
        payload=json.loads(MACRO_REFERENCE_PATH.read_text(encoding='utf-8'))
        if cfg is not None:
            candidate=Path(cfg.cache_dir)/'rbi_policy_autofetched.json'
            if candidate.exists():
                updated=json.loads(candidate.read_text(encoding='utf-8'))
                if updated.get('source_url')=='https://www.rbi.org.in/Home.aspx':
                    d=_macro_date(updated.get('observed_date'))
                    if d and 0 <= (today-d).days <= POLICY_TTL_DAYS:
                        if (updated.get('status')=='VERIFIED_UNCHANGED_RATE'
                            and float(updated['rbi_repo_pct'])==float(payload['rbi_repo_pct'])):
                            payload=updated
                        elif updated.get('status')=='EFFECTIVE_DATE_UNVERIFIED':
                            # Do not keep reporting the packaged old policy rate
                            # after the official page has shown a different rate.
                            return {'status':'POLICY_CHANGE_UNVERIFIED','asof':str(d),
                                    'effective_date':None,'source':updated['source_url'],
                                    'value':None,'change_bps':None,
                                    'label':'New official policy rate observed; decision effective date unverified'}
        observed=_macro_date(payload.get('observed_date'))
        effective=_macro_date(payload.get('effective_date'))
        value=float(payload['rbi_repo_pct'])
        valid=(observed is not None and effective is not None
               and 0 <= (today-observed).days <= POLICY_TTL_DAYS
               and effective <= today and 0 < value < 30 and math.isfinite(value)
               and str(payload.get('source_url','')).startswith('https://www.rbi.org.in/'))
        # If the decision is recent, its 5-session rate change is unknown
        # without a dated preceding rate. Do not silently substitute zero.
        change=0.0 if valid and (today-effective).days > 10 else None
        status=('VALID_REFERENCE' if change is not None else 'CHANGE_UNAVAILABLE') if valid else 'STALE_REFERENCE'
        return {'status':status,'asof':str(observed) if observed else None,
                'effective_date':str(effective) if effective else None,
                'source':payload.get('source_url'),
                'label':'Official RBI repo-rate reference (not a streaming quote)',
                'value':round(value,2) if valid else None,'change_bps':change}
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        return {'status':'MISSING','asof':None,'source':None,'value':None,
                'change_bps':None,'label':'Official RBI policy reference'}


def _macro_state_validity(state, today, cfg=None):
    """Revalidate each provider observation separately; never promote stale values."""
    q=state.setdefault('factor_quality', {})
    policy=_policy_reference(cfg=cfg) if cfg is not None else _policy_reference()
    q['rbi_repo']=policy
    state['india_rbi_repo_pct']=policy['value']
    state['rbi_chg_bps']=policy['change_bps']
    state['us_fed_rate_pct']=None  # ^IRX is not the Fed target rate
    state['india_10y_gsec_pct']=None
    state['india_us_spread_bps']=None
    accepted=('VALID_DELAYED_DAILY','VALID_BROKER_DAILY_MAPPED')
    for key in MACRO_TICKERS:
        field=_MACRO_FIELDS[key][0]
        meta=dict(q.get(key) or {})
        day=_macro_date(meta.get('asof'))
        age=(today-day).days if day else None
        try:
            price=float(state.get(field))
        except (TypeError,ValueError,OverflowError):
            price=float('nan')
        if meta.get('status') not in accepted or age is None or not 0 <= age <= MACRO_TTL_DAYS or not math.isfinite(price) or price<=0:
            if meta.get('status') in accepted or meta.get('status')=='STALE_CACHE':
                meta['status']='STALE_CACHE' if day else 'UNVERIFIED_CACHE'
            state[field]=None
        meta['age_days']=age
        q[key]=meta
    # Disk-cache values are not proof of their original OHLC history. The
    # following fail-closed bounds catch corruption and unit/scale mistakes
    # even when a cached provider status and as-of date look plausible.
    # These are conservative anomaly guards, not calibrated trading signals.
    price_bounds = {
        'brent_crude':(0,1000),'wti_crude':(0,1000),'natgas':(0,1000),
        'usdinr':(40,200),'us10y':(.01,20),'us_fed_irx':(.01,20),
        'gold':(100,20000),'silver':(1,500),'copper':(.25,40),
        'aluminium':(300,10000),'steel_hrc':(100,6000),
    }
    for key,(low,high) in price_bounds.items():
        if q.get(key,{}).get('status') not in accepted:
            continue
        val=state.get(_MACRO_FIELDS[key][0])
        if val is None or not low < float(val) < high:
            q[key]['status']='INVALID_CACHED_UNIT_OR_PRICE'
            state[_MACRO_FIELDS[key][0]]=None
    shock_bounds={
        'brent_crude':('crude_chg_5d_pct',150),
        'natgas':('natgas_chg_5d_pct',300),
        'usdinr':('usdinr_chg_5d_pct',25),
        'us10y':('us10y_chg_5d_bps',2000),
        'us_fed_irx':('fed_chg_20d_bps',2000),
        'gold':('gold_chg_5d_pct',150),
        'silver':('silver_chg_5d_pct',250),
        'copper':('copper_chg_5d_pct',150),
        'aluminium':('aluminium_chg_5d_pct',150),
        'steel_hrc':('steel_hrc_chg_5d_pct',150),
    }
    for key,(field,limit) in shock_bounds.items():
        if q.get(key,{}).get('status') not in accepted:
            continue
        try:
            change=float(state[field])
            valid_change=math.isfinite(change) and abs(change)<=limit
        except (KeyError,ValueError,TypeError,OverflowError):
            valid_change=False
        if not valid_change and field in state and state[field] is not None:
            q[key]['status']='INVALID_CACHED_CHANGE_OR_HISTORY'
            state[_MACRO_FIELDS[key][0]]=None
    # Rejected / expired persisted prices must not leave behind stale shocks.
    # Prior releases cleared the quote but retained its 1/5/20/60-session
    # percentage changes, causing the UI/cache to contain contradictory data.
    # The same invalidation applies to a valid quote with corrupt change values.
    for key in MACRO_TICKERS:
        if q.get(key,{}).get('status') in accepted:
            continue
        fields=({'brent_crude':'crude','natgas':'natgas','usdinr':'usdinr'}
                .get(key, key))
        if key in ('us10y','us_fed_irx'):
            shock_fields=(('us10y_chg_5d_bps','us10y_chg_20d_bps') if key=='us10y'
                          else ('fed_chg_20d_bps','us13w_chg_20d_bps'))
        else:
            shock_fields=tuple(f'{fields}_chg_{d}d_pct' for d in (1,5,20,60))
        for shock_field in shock_fields:
            state.pop(shock_field,None)
        q[key]['value']=None
    required=('brent_crude','natgas','usdinr','us10y','us_fed_irx','rbi_repo')
    # A verified spot price alone is not enough for a 5d/20d causal shock.
    # Recovered disk caches may have valid prices yet lack change history.
    # Never promote those to a complete analysis or interpret missing as 0%.
    changes={'brent_crude':'crude_chg_5d_pct','natgas':'natgas_chg_5d_pct',
             'usdinr':'usdinr_chg_5d_pct','us10y':'us10y_chg_5d_bps',
             'us_fed_irx':'fed_chg_20d_bps','rbi_repo':'rbi_chg_bps',
             **{k:f'{k}_chg_5d_pct' for k in METALS}}
    def has_change(key):
        try: return math.isfinite(float(state.get(changes[key])))
        except (TypeError,ValueError,OverflowError):return False
    state['required_factors']=list(required)
    state['optional_metals']=list(METALS)
    state['qualified_metals']=[k for k in METALS if q.get(k,{}).get('status') in accepted and has_change(k)]
    state['metal_coverage']=f"{len(state['qualified_metals'])}/{len(METALS)}"
    state['qualified_factors']=[k for k in required
        if q.get(k,{}).get('status') in (*accepted,'VALID_REFERENCE') and has_change(k)]
    state['missing_factors']=[k for k in required if k not in state['qualified_factors']]
    state['missing_factor_reasons']={k:('CHANGE_HISTORY_UNAVAILABLE' if q.get(k,{}).get('status') in (*accepted,'VALID_REFERENCE')
          else q.get(k,{}).get('status','MISSING')) for k in state['missing_factors']}
    qualified=len(state['qualified_factors'])==len(required)
    # A collection of individually recent data is not necessarily a coherent
    # cross-asset snapshot. RBI is an event-driven policy reference and not a
    # daily market bar; compare dates of the five daily market factors only.
    markets=('brent_crude','natgas','usdinr','us10y','us_fed_irx')
    dates=[_macro_date(q[key].get('asof')) for key in markets
           if key in state['qualified_factors']]
    span=(max(dates)-min(dates)).days if len(dates)==len(markets) and all(dates) else None
    synchronized=bool(span is not None and span<=MACRO_MAX_CROSS_FACTOR_SKEW_DAYS)
    state['cross_factor_asof_span_days']=span
    state['source_sync_status']=('INCOMPLETE_FACTORS' if not qualified else
        'SYNCHRONIZED_DATED_OBSERVATIONS' if synchronized else 'CROSS_FACTOR_DATE_MISMATCH')
    state['is_live_synced']=qualified and synchronized
    state['factor_coverage']=f"{len(state['qualified_factors'])}/{len(required)}"
    state['stale']=not state['is_live_synced']
    state['source']='MIXED_DATED_BROKER_YAHOO_RBI' if state['is_live_synced'] else 'PARTIAL_OR_UNAVAILABLE_DATED_MACRO_FACTORS'
    state['refresh_in_progress']=_MACRO_REFRESH_LOCK.locked()
    return state


def _extract_macro_close_series(df, today, key, state, meta):
    """One shared transformation for broker first and Yahoo fallback, with strict dates."""
    if df is None or 'close' not in df or len(df)<22:
        meta['status']='INSUFFICIENT_HISTORY'
        return False
    c=pd.to_numeric(df['close'],errors='coerce').replace([np.inf,-np.inf],np.nan).dropna()
    try:
        # Quotes must represent unique DAILY observations, never repeated
        # intraday points masquerading as 22 completed trading sessions.
        idx=pd.to_datetime(c.index,errors='coerce')
        c.index=idx
        c=c.loc[c.index.notna()].sort_index()
        if getattr(c.index,'tz',None) is not None:
            c.index=c.index.tz_convert('Asia/Kolkata').tz_localize(None)
        c.index=c.index.normalize()
        # Provider duplicates must not silently replace a contradictory
        # dated settlement. Identical repeated rows are safe to collapse.
        daily_min=c.groupby(level=0).min()
        daily_max=c.groupby(level=0).max()
        if ((daily_min<=0) | (daily_max/daily_min > 1.005)).any():
            meta['status']='CONFLICTING_DAILY_CLOSE'
            return False
        c=c.groupby(level=0).last()
    except (ValueError,TypeError,OverflowError):
        meta['status']='INVALID_DAILY_TIMESTAMPS'
        return False
    if len(c)<22:
        meta['status']='INSUFFICIENT_DISTINCT_DAILY_BARS'
        return False
    # A 5/20-session shock is not meaningful when a nominally recent latest
    # close is preceded by irregular stale observations or long gaps.
    if ((c.index[-1]-c.index[-21]).days > MACRO_WINDOW_MAX_CALENDAR_DAYS
            or (c.index[-1]-c.index[-6]).days > 21
            or (c.index[-1]-c.index[-2]).days > 10):
        meta['status']='SPARSE_DAILY_HISTORY'
        return False
    asof=_macro_date(c.index[-1])
    age=(today-asof).days if asof else None
    meta['asof']=str(asof) if asof else None
    meta['age_days']=age
    last,p1,p5,p20=map(float,[c.iloc[-1],c.iloc[-2],c.iloc[-6],c.iloc[-21]])
    if not all(math.isfinite(v) and v>0 for v in (last,p1,p5,p20)):
        meta['status']='INVALID_QUOTE'
        return False
    if age is None or not 0 <= age <= MACRO_TTL_DAYS:
        meta['status']='FUTURE' if age is not None and age<0 else 'STALE'
        return False
    field=_MACRO_FIELDS[key][0]
    if key in ('us10y','us_fed_irx'):
        if str(meta['source']).startswith('YAHOO_'):
            # A source must use ONE scale across the entire comparison window.
            # Dividing individual values when >15 creates fictitious 1,000+bp shocks
            # when the provider changes its quotation convention.
            window=c.iloc[-21:].astype(float)
            if window.gt(15).any() and window.le(15).any():
                meta['status']='MIXED_YIELD_SCALE'
                return False
            scale=10.0 if window.gt(15).all() else 1.0
            last,p5,p20=(v/scale for v in (last,p5,p20))
            meta['yield_scale_divisor']=scale
        if not all(0.01<=v<=20 for v in (last,p5,p20)):
            meta['status']='INVALID_YIELD'
            return False
        changes={}
        if key=='us10y':
            changes={'us10y_chg_5d_bps':round((last-p5)*100,2),
                     'us10y_chg_20d_bps':round((last-p20)*100,2)}
        else:
            changes={'fed_chg_20d_bps':round((last-p20)*100,2),
                     'us13w_chg_20d_bps':round((last-p20)*100,2)}
    else:
        bounds={'gold':(100,20000),'silver':(1,500),'copper':(.25,40),'aluminium':(300,10000),'steel_hrc':(100,6000)}
        if ((key in bounds and not bounds[key][0]<=last<=bounds[key][1])
          or (key=='usdinr' and not 40<last<200) or (key=='natgas' and last>1000) or (key in ('brent_crude','wti_crude') and last>1000)):
            meta['status']='INVALID_UNIT_OR_QUOTE'
            return False
        prefix={'brent_crude':'crude','natgas':'natgas','usdinr':'usdinr', **{k:k for k in METALS}}.get(key)
        if key in METALS and abs(last/p1-1)*100>45:
            meta['status']='POSSIBLE_CONTRACT_ROLL_OR_BAD_CLOSE'
            return False
        changes={} if not prefix else {
            f'{prefix}_chg_1d_pct':round((last/p1-1)*100,3),
            f'{prefix}_chg_5d_pct':round((last/p5-1)*100,3),
            f'{prefix}_chg_20d_pct':round((last/p20-1)*100,3)}
        if key in METALS and len(c)>61 and (c.index[-1]-c.index[-61]).days<=110:
            p60=float(c.iloc[-61]);
            if math.isfinite(p60) and p60>0:changes[f'{key}_chg_60d_pct']=round((last/p60-1)*100,3)
    state[field]=round(last,4)
    state.update(changes)
    meta['value']=state[field]
    meta['status']='VALID_BROKER_DAILY_MAPPED' if meta['source'].startswith('BROKER_') else 'VALID_DELAYED_DAILY'
    return True


def _refresh_macro_sources(state,cfg,today):
    from .data import YahooProvider
    from .config import Config
    from .macro_sources import configured_macro_mappings, broker_daily_history
    settings=cfg or Config()
    mappings=configured_macro_mappings()
    yp=None
    for key,(ticker,_) in MACRO_TICKERS.items():
        field,unit,label=_MACRO_FIELDS[key]
        attempts=[]
        meta={'ticker':ticker,'unit':unit,'label':label,'asof':None,'age_days':None,
              'status':'MISSING','value':None,'source':None}
        resolved=False
        for provider in ('upstox','angelone'):
            rec=mappings.get(key,{}).get(provider)
            if rec is None:
                attempts.append({'source':provider,'status':'NO_VERIFIED_INSTRUMENT_MAPPING'})
                continue
            try:
                df=broker_daily_history(key,provider,rec,settings)
                candidate={**meta,'source':f'BROKER_{provider.upper()}_HISTORICAL_DAILY',
                           'mapping_provenance':'OPERATOR_CONFIGURED_NOT_EXCHANGE_CERTIFIED',
                           'instrument_key':rec.get('instrument_key',rec.get('exchange','')+':'+rec.get('symboltoken',''))}
                if _extract_macro_close_series(df,today,key,state,candidate):
                    meta=candidate;resolved=True;break
                attempts.append({'source':provider,'status':candidate['status']})
            except Exception as exc:
                attempts.append({'source':provider,'status':'BROKER_ERROR','error_type':type(exc).__name__})
        if (not resolved and key in ('us10y','us_fed_irx')
            and os.environ.get('US_TREASURY_OFFICIAL_ENABLED','1').lower() not in ('0','false','no')
            and (not os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('US_TREASURY_OFFICIAL_IN_TESTS')=='1')):
            # Official US Treasury publishes dated 10Y and 3M par yields. The
            # 3M par yield is a *short-rate proxy*, never the Fed policy target
            # or the ^IRX bill-discount quote. No FX/unit conversion.
            candidate={**meta,'source':'US_TREASURY_OFFICIAL_PAR_YIELD',
                       'label':('Official US 10Y Treasury par yield (%)' if key=='us10y'
                                else 'Official US 3M Treasury par yield proxy (%)')}
            try:
                from .us_treasury import official_treasury_history
                df=official_treasury_history(key,today)
                resolved=_extract_macro_close_series(df,today,key,state,candidate)
            except Exception as exc:
                candidate['status']='PROVIDER_ERROR'
                candidate['error_type']=type(exc).__name__
            attempts.append({'source':'us_treasury_official','status':candidate['status'],
                             **({'error_type':candidate['error_type']} if candidate.get('error_type') else {})})
            if resolved:meta=candidate
        if not resolved:
            candidate={**meta,'source':'YAHOO_FINANCE_V8_DAILY'}
            try:
                if yp is None: yp=YahooProvider(settings)
                df=yp._download_v8_single(ticker, interval='1d',period='6mo',market_session_date=True)
                resolved=_extract_macro_close_series(df,today,key,state,candidate)
            except Exception as exc:
                candidate['status']='PROVIDER_ERROR'
                candidate['error_type']=type(exc).__name__
            attempts.append({'source':'yahoo_v8','status':candidate['status']})
            meta=candidate
            # Independently parsed yfinance daily history is a second *real*
            # Yahoo acquisition route, not a fabricated quote. It is attempted
            # only after the V8 route fails and must pass identical validations.
            if (not resolved and
                    (not os.environ.get('PYTEST_CURRENT_TEST') or
                     os.environ.get('ALPHAPULSE_ENABLE_YFINANCE_IN_TESTS') == '1')):
                primary_yahoo=meta
                candidate={**meta,'source':'YAHOO_YFINANCE_DAILY'}
                try:
                    from .macro_sources import yfinance_macro_history
                    df=yfinance_macro_history(ticker,settings)
                    resolved=_extract_macro_close_series(df,today,key,state,candidate)
                except Exception as exc:
                    candidate['status']='PROVIDER_ERROR'
                    candidate['error_type']=type(exc).__name__
                attempts.append({'source':'yfinance','status':candidate['status'],
                                 **({'error_type':candidate['error_type']} if candidate.get('error_type') else {})})
                # Preserve the primary Yahoo's concrete data-quality diagnosis
                # when the optional fallback library is absent or also fails.
                meta=candidate if resolved else primary_yahoo
        # Opt-in real DEXINUS FX reference fallback only. Do not substitute
        # FRED spot Brent / spot Henry Hub into core futures benchmark shocks.
        # Disabled in tests unless the adapter is explicitly mocked.
        if (not resolved and key == 'usdinr' and
            os.environ.get('ALPHAPULSE_FRED_FX_FALLBACK', '0') == '1' and
            (not os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('ALPHAPULSE_FRED_TEST_NETWORK') == '1')):
            candidate={**meta,'source':'FRED_DEXINUS_INDICATIVE_INR_PER_USD_DAILY',
                       'benchmark_identity':'FX_RATE_INR_PER_USD',
                       'label':'FRED DEXINUS indicative INR per USD (not broker executable spot)'}
            try:
                from .hybrid_fred import as_macro_usdinr_daily
                df,_ref=as_macro_usdinr_daily(settings)
                resolved=_extract_macro_close_series(df,today,key,state,candidate)
            except Exception as exc:
                candidate['status']='PROVIDER_ERROR'
                candidate['error_type']=type(exc).__name__
            attempts.append({'source':'fred_dexinus_fx_reference','status':candidate['status']})
            if resolved:meta=candidate
        meta['provider_attempts']=attempts
        state['factor_quality'][key]=meta
        # Show gradual factor progress while the background job is waiting on
        # other providers. Incomplete coverage is NEVER a trade signal.
        if _MACRO_REFRESH_LOCK.locked():
            progress_state=copy.deepcopy(state)
            _macro_state_validity(progress_state,today,cfg)
            progress_state['refresh_in_progress']=True
            progress_state['refresh_factors_processed']=len(progress_state['factor_quality'])-1
            _MACRO_CACHE['state']=progress_state
    return state


def _macro_cache_identity(cfg) -> str:
    # Keep independently configured operator caches isolated in one process.
    # Resolve the path to avoid aliasing equivalent path spellings.
    return str(Path(cfg.cache_dir).resolve()) if cfg is not None else '__default__'


def fetch_live_macro_indicators(cfg=None, force: bool = False) -> dict[str, Any]:
    """Rate-limited broker-first, Yahoo-per-factor fallback; no assumed prices.

    Non-forced requests are fast and cache-only. The local server starts its own
    periodic background source refresh, so page startup does not block on Yahoo.
    """
    now=time.time();today=ist_now().date()
    identity=_macro_cache_identity(cfg)
    cache_matches=_MACRO_CACHE.get('owner')==identity
    if not force and cache_matches and now-_MACRO_CACHE['ts']<60 and _MACRO_CACHE['state']:
        cached=copy.deepcopy(_MACRO_CACHE['state'])
        _macro_state_validity(cached,today,cfg)
        return cached
    cache_path=(Path(cfg.cache_dir)/'macro_factor_observations.json') if cfg is not None else None
    if not force and cache_path is not None and cache_path.exists():
        try:
            recorded=json.loads(cache_path.read_text(encoding='utf-8'))
            if not isinstance(recorded,dict) or not isinstance(recorded.get('factor_quality'),dict):
                raise ValueError('invalid macro persisted record')
            _macro_state_validity(recorded,today,cfg)
            recorded['cache_revalidated_at_utc']=datetime.now(timezone.utc).isoformat()
            _MACRO_CACHE.update(ts=now,state=recorded,series={},owner=identity)
            return copy.deepcopy(recorded)
        except (OSError,ValueError,TypeError):
            pass
    if not force and cache_matches and _MACRO_CACHE['state']:
        current=copy.deepcopy(_MACRO_CACHE['state'])
        _macro_state_validity(current,today,cfg)
        _MACRO_CACHE.update(ts=now,state=current,series={},owner=identity)
        return copy.deepcopy(current)
    if force and not _MACRO_REFRESH_LOCK.acquire(blocking=False):
        state=copy.deepcopy(_MACRO_CACHE['state']) if cache_matches and _MACRO_CACHE['state'] else {'factor_quality':{}}
        state['refresh_in_progress']=True
        return state
    try:
        previously_qualified=copy.deepcopy(_MACRO_CACHE.get('state') or {}) if cache_matches else {}
        state={'is_live_synced':False,'stale':True,'factor_quality':{},
               'last_checked_epoch':round(now,1),'refresh_started_utc':datetime.now(timezone.utc).isoformat(),
               'us_fed_rate_pct':None,'india_10y_gsec_pct':None,'india_us_spread_bps':None}
        policy=_policy_reference(cfg=cfg) if cfg is not None else _policy_reference()
        state['factor_quality']['rbi_repo']=policy
        state['india_rbi_repo_pct']=policy['value']
        state['rbi_chg_bps']=policy['change_bps']
        if force:
            interim=copy.deepcopy(previously_qualified) if previously_qualified else copy.deepcopy(state)
            interim=_macro_state_validity(interim,today,cfg)
            interim['refresh_in_progress']=True
            interim['refresh_started_utc']=state['refresh_started_utc']
            _MACRO_CACHE.update(ts=now,state=interim,series={},owner=identity)
            _refresh_macro_sources(state,cfg,today)
        else:
            for key,(field,unit,label) in _MACRO_FIELDS.items():
                state['factor_quality'][key]={'ticker':MACRO_TICKERS[key][0], 'status':'NOT_FETCHED',
                        'unit':unit,'label':label,'asof':None,'value':None,'source':None}
        # On a failed refresh, preserve *only* individually valid cached factor observations.
        prior=previously_qualified
        if force and cache_path is not None and cache_path.exists():
            try:
                disk=json.loads(cache_path.read_text(encoding='utf-8'))
                if isinstance(disk,dict) and isinstance(disk.get('factor_quality'),dict):
                    prior=disk
            except (OSError,ValueError,TypeError):
                pass
        if force and prior:
            safe_prior=_macro_state_validity(copy.deepcopy(prior),today,cfg)
            shock_keys={'brent_crude':['crude_chg_1d_pct','crude_chg_5d_pct','crude_chg_20d_pct'],
                        'natgas':['natgas_chg_1d_pct','natgas_chg_5d_pct','natgas_chg_20d_pct'],
                        'usdinr':['usdinr_chg_1d_pct','usdinr_chg_5d_pct','usdinr_chg_20d_pct'],
                        'us10y':['us10y_chg_5d_bps','us10y_chg_20d_bps'],
                        **{k:[f'{k}_chg_{period}d_pct' for period in (1,5,20,60)] for k in METALS},
                        'us_fed_irx':['fed_chg_20d_bps','us13w_chg_20d_bps']}
            for key in MACRO_TICKERS:
                field=_MACRO_FIELDS[key][0]
                if (state['factor_quality'][key]['status'] not in ('VALID_DELAYED_DAILY','VALID_BROKER_DAILY_MAPPED')
                    and safe_prior['factor_quality'].get(key,{}).get('status') in ('VALID_DELAYED_DAILY','VALID_BROKER_DAILY_MAPPED')):
                    attempts=state['factor_quality'][key].get('provider_attempts',[])
                    state['factor_quality'][key]=dict(safe_prior['factor_quality'][key],
                        recovery='STILL_FRESH_PREVIOUS_DATED_OBSERVATION',last_refresh_attempts=attempts)
                    state[field]=safe_prior[field]
                    for sk in shock_keys.get(key,[]):
                        if sk in safe_prior:state[sk]=safe_prior[sk]
        _macro_state_validity(state,today,cfg)
        # Distinguish a never-acquired factor from an expired persisted record.
        for key in MACRO_TICKERS:
            field=_MACRO_FIELDS[key][0]
            if state.get(field) is None and state['factor_quality'][key].get('status') != 'STALE_CACHE':
                state.pop(field,None)
        state['refresh_in_progress']=False
        state['refresh_completed_utc']=datetime.now(timezone.utc).isoformat()
        _MACRO_CACHE.update(ts=now,state=state,series={},owner=identity)
        if force and cache_path is not None:
            try:
                cache_path.parent.mkdir(parents=True,exist_ok=True)
                tmp=cache_path.with_suffix('.tmp')
                tmp.write_text(json.dumps(state,allow_nan=False),encoding='utf-8')
                tmp.replace(cache_path)
            except (OSError,TypeError,ValueError):
                pass
        return copy.deepcopy(state)
    finally:
        if force:
            _MACRO_REFRESH_LOCK.release()


def normalize_macro_shocks(macro_state: dict[str, Any] | None = None, scenario: str = "live", custom_overrides: dict[str, float] | None = None) -> dict[str, Any]:
    """Convert raw macro moves (or user scenario overrides) into standardized directional shock units in [-2.5, +2.5]
    WITHOUT compressing or merging the 6 variables. Each variable remains an explicit, inspectable axis."""
    base = dict(macro_state or {})
    preset = (dict(name="Operator custom shock", description="Hypothetical, explicitly supplied factor shocks", overrides={})
              if scenario == "custom" else MACRO_SCENARIO_PRESETS.get(scenario or "live", MACRO_SCENARIO_PRESETS["live"]))
    ov = {**(preset.get("overrides") or {}), **(custom_overrides or {})}

    crude_pct = float(ov.get("crude_chg_pct", base.get("crude_chg_5d_pct", 0.0)))
    natgas_pct = float(ov.get("natgas_chg_pct", base.get("natgas_chg_5d_pct", 0.0)))
    usdinr_pct = float(ov.get("usdinr_chg_pct", base.get("usdinr_chg_5d_pct", 0.0)))
    us10y_bps = float(ov.get("us10y_chg_bps", base.get("us10y_chg_5d_bps", 0.0)))
    fed_bps = float(ov.get("fed_chg_bps", base.get("fed_chg_20d_bps", 0.0)))
    rbi_bps = float(ov.get("rbi_chg_bps", base.get("rbi_chg_bps", 0.0)))

    # Standardized shock scaling:
    #   Crude: 4% move = 1.0 unit
    #   NatGas: 5% move = 1.0 unit
    #   USD-INR: 0.6% move = 1.0 unit
    #   US 10Y Yield: 15 bps move = 1.0 unit
    #   US 13W Treasury-bill yield proxy: 20 bps move = 1.0 unit
    #   RBI Repo / India Bank Rate: 20 bps move = 1.0 unit
    s_crude = float(np.clip(crude_pct / 4.0, -2.5, 2.5))
    s_natgas = float(np.clip(natgas_pct / 5.0, -2.5, 2.5))
    s_usdinr = float(np.clip(usdinr_pct / 0.60, -2.5, 2.5))
    s_us10y = float(np.clip(us10y_bps / 15.0, -2.5, 2.5))
    s_fed = float(np.clip(fed_bps / 20.0, -2.5, 2.5))
    s_rbi = float(np.clip(rbi_bps / 20.0, -2.5, 2.5))

    # Detect Second-Order Compound Macro Regimes (Multi-Variable Interaction Logic)
    compound_regimes = []
    if s_crude >= 0.6 and s_usdinr >= 0.5:
        compound_regimes.append({
            "code": "IMPORTED_INFLATION_SHOCK",
            "title": "Imported Energy Inflation Shock (Crude ↑ + USD-INR ↑)",
            "severity": "HIGH",
            "insight": "Rising USD crude combined with a weaker Rupee compounds landed fuel & petrochemical feedstock costs in INR terms. Expect severe margin compression in Aviation (INDIGO), OMCs (IOC/BPCL/HPCL), and Paints (ASIANPAINT), while Upstream (ONGC/OIL) and USD Exporters (IT/Pharma) outperform.",
        })
    elif s_crude <= -0.6 and s_rbi <= -0.3:
        compound_regimes.append({
            "code": "GOLDILOCKS_DISINFLATION_EASING",
            "title": "Disinflationary Rate-Cut Tailwind (Crude ↓ + RBI Easing ↓)",
            "severity": "BULLISH",
            "insight": "Falling crude lowers India's CAD and CPI inflation, giving the RBI room to ease domestic bank/repo rates. Strong multi-quarter tailwind for Wholesale NBFCs (BAJFINANCE, CHOLAFIN), Real Estate (DLF, GODREJPROP), Auto OEMs (MARUTI, M&M), Paints, and OMCs.",
        })
    if s_us10y >= 0.6 and s_usdinr >= 0.5:
        compound_regimes.append({
            "code": "FII_OUTFLOW_YIELD_SQUEEZE",
            "title": "FII Capital Outflow & Yield Spread Squeeze (US 10Y ↑ + USD-INR ↑)",
            "severity": "HIGH",
            "insight": "Hardening US Treasury yields narrow the India-US sovereign bond spread and strengthen the Dollar, triggering foreign institutional selling in FII-heavy Private Banks (HDFCBANK, ICICIBANK, KOTAKBANK) while favoring USD-earning IT & Pharma exporters.",
        })
    elif s_us10y <= -0.5 and s_fed <= -0.4:
        compound_regimes.append({
            "code": "GLOBAL_LIQUIDITY_RISK_ON",
            "title": "US Funding-Yield Easing Scenario (US 10Y ↓ + 13W T-Bill ↓)",
            "severity": "BULLISH",
            "insight": "Falling US long and short Treasury yields can ease global funding and valuation conditions, but do not establish a Federal Reserve target-rate cut or guarantee FII inflows.",
        })
    if s_rbi >= 0.6:
        compound_regimes.append({
            "code": "DOMESTIC_RATE_TIGHTENING",
            "title": "RBI Monetary Tightening Cycle (Repo / WALR / MCLR ↑)",
            "severity": "MODERATE",
            "insight": "Rising domestic policy and lending rates reprice EBLR loans faster than deposits initially (supporting High-CASA Private Bank NIMs), but squeeze Wholesale NBFC funding costs, PSU Bank G-Sec treasury portfolios, and EMI-sensitive Real Estate & Auto demand.",
        })
    if s_natgas >= 0.8:
        compound_regimes.append({
            "code": "GAS_FEEDSTOCK_SQUEEZE",
            "title": "Natural Gas & Spot LNG Feedstock Surge (NatGas ↑)",
            "severity": "MODERATE",
            "insight": "Elevated natural gas prices lift upstream gas realizations (ONGC, OIL) but compress CNG/PNG spreads for City Gas Distributors (IGL, MGL, GUJGASLTD) and raise working capital for Urea/Fertilizer producers.",
        })
    if not compound_regimes:
        compound_regimes.append({
            "code": "BALANCED_MACRO_DISPERSION",
            "title": "Balanced Cross-Asset Dispersion Regime",
            "severity": "NEUTRAL",
            "insight": "Macro cross-currents are moderate; stock-specific sub-industry tailwinds (soft energy inputs + mild INR depreciation) favor selective domestic cyclicals, downstream consumers, and export leaders.",
        })

    return {
        "scenario": scenario or "live",
        "scenario_name": preset["name"] if not custom_overrides else "Custom Analyst Macro Scenario",
        "scenario_description": preset["description"],
        "inputs": {
            "brent_usd": base.get("brent_usd") if base.get("is_live_synced") else None,
            "wti_usd": base.get("wti_usd") if base.get("is_live_synced") else None,
            "crude_chg_pct": round(crude_pct, 2),
            "natgas_usd": base.get("natgas_usd") if base.get("is_live_synced") else None,
            "natgas_chg_pct": round(natgas_pct, 2),
            "usdinr": base.get("usdinr") if base.get("is_live_synced") else None,
            "usdinr_chg_pct": round(usdinr_pct, 2),
            "us10y_pct": base.get("us10y_pct") if base.get("is_live_synced") else None,
            "us10y_chg_bps": round(us10y_bps, 1),
            "us_fed_rate_pct": None,
            "us13w_tbill_pct": base.get("us13w_tbill_pct") if base.get("is_live_synced") else None,
            "fed_chg_bps": round(fed_bps, 1),
            "india_rbi_repo_pct": base.get("india_rbi_repo_pct") if base.get("is_live_synced") else None,
            "india_10y_gsec_pct": base.get("india_10y_gsec_pct") if base.get("is_live_synced") else None,
            "rbi_chg_bps": round(rbi_bps, 1),
            "india_us_spread_bps": None,  # distinct Indian G-sec observation is unavailable
            "source": base.get("source", "HYPOTHETICAL_SCENARIO_ONLY"),
            "factor_quality": base.get("factor_quality", {}),
        },
        "shocks": {
            "crude": round(s_crude, 3),
            "natgas": round(s_natgas, 3),
            "usdinr": round(s_usdinr, 3),
            "us10y": round(s_us10y, 3),
            "fed": round(s_fed, 3),
            "rbi": round(s_rbi, 3),
        },
        "compound_regimes": compound_regimes,
    }


def evaluate_sub_industry_impact(sub_industry: str, norm_macro: dict[str, Any]) -> dict[str, Any]:
    """Compute the un-compressed 6-channel causal impact + second-order compound interaction for a sub-industry."""
    prof = SUB_INDUSTRY_PROFILES.get(sub_industry) or SUB_INDUSTRY_PROFILES["FMCG Staples, Food & Retail"]
    sens = prof["sens"]
    sh = norm_macro["shocks"]

    # First-Order Channel Contributions (each scaled to points in [-6, +6] before summing)
    c_crude = round(sens["crude_up"] * sh["crude"] * 4.0, 2)
    c_natgas = round(sens["natgas_up"] * sh["natgas"] * 3.5, 2)
    c_usdinr = round(sens["usdinr_up"] * sh["usdinr"] * 4.0, 2)
    c_us10y = round(sens["us10y_up"] * sh["us10y"] * 3.5, 2)
    c_fed = round(sens["fed_up"] * sh["fed"] * 3.0, 2)
    c_rbi = round(sens["rbi_up"] * sh["rbi"] * 4.2, 2)

    # Second-Order Non-Linear Compound Interaction Term
    compound = 0.0
    compound_note = ""
    if sub_industry == "Aviation (ATF & USD Lease Intensive)" and sh["crude"] > 0.4 and sh["usdinr"] > 0.4:
        compound = -round(1.8 * min(sh["crude"], sh["usdinr"]), 2)
        compound_note = "Double Whammy: Crude ATF spike × USD lease depreciation"
    elif sub_industry == "Downstream OMCs (Fuel Marketing)" and sh["crude"] > 0.4 and sh["usdinr"] > 0.4:
        compound = -round(1.5 * min(sh["crude"], sh["usdinr"]), 2)
        compound_note = "Double Whammy: Under-recovery risk + USD crude import inflation"
    elif sub_industry == "Oil & Gas Upstream (E&P)" and sh["crude"] > 0.4 and sh["usdinr"] > 0.3:
        compound = +round(1.4 * min(sh["crude"], sh["usdinr"]), 2)
        compound_note = "Compound Tailwind: Higher $/bbl × Higher ₹/$ realization"
    elif sub_industry == "IT Services & Global Software (USD Earner)" and sh["usdinr"] > 0.4 and sh["us10y"] <= 0.2:
        compound = +round(1.2 * sh["usdinr"], 2)
        compound_note = "Clean FX Margin Expansion without US Yield valuation drag"
    elif sub_industry in ("Real Estate & Residential/Commercial Developers", "NBFCs, Housing Finance & Vehicle Finance (Wholesale Funded)", "Auto OEMs (4W, 2W, CV & Tractors)") and sh["rbi"] < -0.3 and sh["crude"] < -0.3:
        compound = +round(1.4 * min(abs(sh["rbi"]), abs(sh["crude"])), 2)
        compound_note = "Disinflation + Rate-Cut Cycle: Lower CoF/EMIs + benign input cost"
    elif sub_industry == "Private Banks (High CASA & High FII)" and sh["us10y"] > 0.6 and sh["usdinr"] > 0.5:
        compound = -round(1.3 * min(sh["us10y"], sh["usdinr"]), 2)
        compound_note = "FII Outflow Pressure overrides domestic NIM resilience"

    raw_score = c_crude + c_natgas + c_usdinr + c_us10y + c_fed + c_rbi + compound
    macro_score = float(np.clip(round(raw_score, 2), -15.0, +15.0))
    # Conviction score adjustment capped to [-5.0, +5.0] so technicals/flow remain primary while macro breaks ties logically
    macro_bonus = float(np.clip(round(macro_score * 0.35, 1), -5.0, +5.0))

    if macro_score >= 4.0:
        verdict = "STRONG TAILWIND"
        expected_move = "Illustrative strong positive macro sensitivity; not a price forecast"
    elif macro_score >= 1.2:
        verdict = "TAILWIND"
        expected_move = "Illustrative positive macro sensitivity; not a price forecast"
    elif macro_score <= -4.0:
        verdict = "SEVERE HEADWIND"
        expected_move = "Illustrative strong negative macro sensitivity; not a price forecast"
    elif macro_score <= -1.2:
        verdict = "HEADWIND"
        expected_move = "Illustrative negative macro sensitivity; not a price forecast"
    else:
        verdict = "NEUTRAL"
        expected_move = "Macro-Insulated / Driven by stock-specific technicals & order flow"

    # Identify top active drivers for human-readable analyst explanation
    contribs = [
        ("Crude Oil", c_crude, f"{norm_macro['inputs']['crude_chg_pct']:+.1f}%"),
        ("Natural Gas", c_natgas, f"{norm_macro['inputs']['natgas_chg_pct']:+.1f}%"),
        ("USD-INR", c_usdinr, f"{norm_macro['inputs']['usdinr_chg_pct']:+.2f}%"),
        ("US 10Y Yield", c_us10y, f"{norm_macro['inputs']['us10y_chg_bps']:+.0f}bps"),
        ("US 13W T-Bill (Fed proxy, not policy)", c_fed, f"{norm_macro['inputs']['fed_chg_bps']:+.0f}bps"),
        ("RBI Repo/Bank Rate", c_rbi, f"{norm_macro['inputs']['rbi_chg_bps']:+.0f}bps"),
    ]
    active_drivers = sorted(contribs, key=lambda x: abs(x[1]), reverse=True)
    top_str = ", ".join(
        f"{name} ({move_str} → {pts:+.1f}pt)"
        for name, pts, move_str in active_drivers[:3]
        if abs(pts) >= 0.15
    ) or "Macro neutral across all 6 channels"
    if compound_note:
        top_str = f"{top_str} | {compound_note} ({compound:+.1f}pt)"

    return {
        "sub_industry": sub_industry,
        "broad_sector": prof["broad_sector"],
        "macro_score": macro_score,
        "macro_bonus": macro_bonus,
        "verdict": verdict,
        "expected_move": expected_move,
        "channels": {
            "crude": c_crude,
            "natgas": c_natgas,
            "usdinr": c_usdinr,
            "us10y": c_us10y,
            "fed": c_fed,
            "rbi": c_rbi,
            "compound": round(compound, 2),
        },
        "elasticities": sens,
        "driver_summary": top_str,
        "mechanism": prof["mechanism"],
        "key_stocks": prof["key_stocks"],
    }


def _partial_observed_sub_industries(live_state):
    """Display *only* observed independent factor contributions, never a six-factor signal.

    No missing driver is silently treated as a zero shock. Compound interactions,
    macro bonuses and stock rankings remain disabled until full qualification.
    """
    selected=set(live_state.get('qualified_factors') or [])
    spec={
        'brent_crude':('crude','crude_up','crude_chg_5d_pct',4.0,4.0),
        'natgas':('natgas','natgas_up','natgas_chg_5d_pct',5.0,3.5),
        'usdinr':('usdinr','usdinr_up','usdinr_chg_5d_pct',0.60,4.0),
        'us10y':('us10y','us10y_up','us10y_chg_5d_bps',15.0,3.5),
        'us_fed_irx':('fed','fed_up','fed_chg_20d_bps',20.0,3.0),
        'rbi_repo':('rbi','rbi_up','rbi_chg_bps',20.0,4.2),
    }
    if not selected.intersection(('brent_crude','natgas','usdinr','us10y','us_fed_irx')):
        return []
    rows=[]
    for sub,profile in SUB_INDUSTRY_PROFILES.items():
        contributions={name:None for name in ('crude','natgas','usdinr','us10y','fed','rbi','compound')}
        total=0.0
        for factor,(name,sens_key,shock_key,scale,weight) in spec.items():
            if factor not in selected:continue
            value=live_state.get(shock_key)
            if value is None:continue
            try:
                standardized=float(np.clip(float(value)/scale,-2.5,2.5))
                part=round(float(profile['sens'][sens_key])*standardized*weight,2)
            except (ValueError,TypeError,OverflowError):continue
            contributions[name]=part;total+=part
        rows.append({'sub_industry':sub,'broad_sector':profile['broad_sector'],
                     'macro_score':round(total,2),'macro_bonus':0.0,
                     'verdict':'PARTIAL EVIDENCE ONLY',
                     'expected_move':'Not a price forecast or trading signal: incomplete factor coverage',
                     'channels':contributions,
                     'observed_factors':sorted(selected),
                     'missing_factors':list(live_state.get('missing_factors') or []),
                     'mechanism':profile['mechanism'],
                     'key_stocks':[]})
    rows.sort(key=lambda item:item['macro_score'],reverse=True)
    return rows


def analyze_macro_impact(
    stocks_rows: list[dict] | None = None,
    scenario: str = "live",
    custom_overrides: dict[str, float] | None = None,
    cfg=None,
    refresh_live: bool = False,
) -> dict[str, Any]:
    """Run the full 4-Layer Causal Macro-Sector & Stock Impact Analyst Engine across all 28 sub-industries
    and rank the top high-conviction stock beneficiaries vs. vulnerable/avoid stocks."""
    # A caller must never get a hypothetical calculation while requesting
    # observed data. This guard also protects direct service integrations that
    # bypass HTTP request validation.
    if scenario == 'live' and custom_overrides:
        raise ValueError('Select an explicit hypothetical scenario (custom) for manual shocks')
    if scenario == 'custom':
        required={'crude_chg_pct','natgas_chg_pct','usdinr_chg_pct',
                  'us10y_chg_bps','fed_chg_bps','rbi_chg_bps'}
        if not required.issubset(set(custom_overrides or {})):
            raise ValueError('Custom macro scenario requires six explicit core assumptions; missing is not zero')
    # Preset and custom scenario arithmetic must be deterministic and entirely
    # offline. Prior code downloaded Yahoo data even for purely hypothetical
    # scenarios, blocking requests for 15+ seconds or indefinitely on retries.
    scenario_only = scenario != 'live' or custom_overrides is not None
    if scenario_only:
        live_state = {
            'crude_chg_5d_pct': 0.0, 'natgas_chg_5d_pct': 0.0,
            'usdinr_chg_5d_pct': 0.0, 'us10y_chg_5d_bps': 0.0,
            'fed_chg_20d_bps': 0.0, 'rbi_chg_bps': 0.0,
            'source':'HYPOTHETICAL_SCENARIO_USER_OR_PRESET_ASSUMPTIONS',
            'stale': True, 'is_live_synced':False,
        }
    else:
        live_state = fetch_live_macro_indicators(cfg, force=refresh_live)
    if not scenario_only and not live_state.get('is_live_synced'):
        # A qualified subset can be inspected as independent partial-factor
        # sensitivity. It is never promoted into actionable rankings or bonuses.
        partial_rows=_partial_observed_sub_industries(live_state)
        metal_overlay=build_metal_impact(live_state, scenario='live', stocks_rows=stocks_rows)
        return {
            'status':'partial' if partial_rows else 'unavailable', 'scenario':'live',
            'refresh_in_progress':bool(live_state.get('refresh_in_progress')),
            'refresh_completed_utc':live_state.get('refresh_completed_utc'),
            'scenario_mode':'PARTIAL_OBSERVED_NOT_TRADE_SIGNAL' if partial_rows else 'NO_VERIFIED_LIVE_MACRO_DATA', 'market_data_verified':False,
            'stock_specific_market_signals_available':False,
            'factor_coverage':live_state.get('factor_coverage','0/6'),
            'source_sync_status':live_state.get('source_sync_status','INCOMPLETE_FACTORS'),
            'cross_factor_asof_span_days':live_state.get('cross_factor_asof_span_days'),
            'missing_factors':live_state.get('missing_factors',[]),
            'missing_factor_reasons':live_state.get('missing_factor_reasons',{}),
            'qualified_factors':live_state.get('qualified_factors',[]),
            'last_checked_epoch':live_state.get('last_checked_epoch'),
            'unavailable_reason':('All six factors are individually qualified, but their dated market observations are not synchronized. Check source as-of dates.' if live_state.get('source_sync_status')=='CROSS_FACTOR_DATE_MISMATCH' else 'Broker-first automatic macro refresh is pending or incomplete; qualifying per-factor data falls back to Yahoo, with dated RBI policy reference. Check source diagnostics and last refresh.'),
            'inputs':{k:live_state.get(k) for k in ('brent_usd','wti_usd','natgas_usd','usdinr','us10y_pct','us13w_tbill_pct','india_rbi_repo_pct','india_10y_gsec_pct','us_fed_rate_pct','india_us_spread_bps')},
            'factor_quality':live_state.get('factor_quality',{}), 'metal_impact':metal_overlay, 'shocks':{},'sub_industries':partial_rows, 'broad_sectors':[],
            'top_beneficiaries':[], 'top_headwinds':[], 'compound_regimes':[],
            'presets': {k:{'name':v['name'],'description':v['description'],'overrides':v['overrides']}
                        for k,v in MACRO_SCENARIO_PRESETS.items()},
        }
    norm_macro = normalize_macro_shocks(live_state, scenario=scenario, custom_overrides=custom_overrides)
    metal_overlay=build_metal_impact(live_state,scenario=scenario,overrides=custom_overrides,stocks_rows=stocks_rows)

    sub_table = []
    for sub_name in SUB_INDUSTRY_PROFILES:
        sub_table.append(evaluate_sub_industry_impact(sub_name, norm_macro))
    sub_table.sort(key=lambda x: x["macro_score"], reverse=True)
    sub_map = {r["sub_industry"]: r for r in sub_table}

    # Aggregate into the 11 broad sectors as well, preserving both min/max dispersion and weighted average
    broad_groups: dict[str, list[dict]] = {}
    for r in sub_table:
        broad_groups.setdefault(r["broad_sector"], []).append(r)
    broad_summary = []
    for b_sec, items in broad_groups.items():
        scores = [x["macro_score"] for x in items]
        best_sub = max(items, key=lambda x: x["macro_score"])
        worst_sub = min(items, key=lambda x: x["macro_score"])
        broad_summary.append({
            "sector": b_sec,
            "avg_macro_score": round(float(np.mean(scores)), 2),
            "max_sub_industry": f"{best_sub['sub_industry']} ({best_sub['macro_score']:+.1f})",
            "min_sub_industry": f"{worst_sub['sub_industry']} ({worst_sub['macro_score']:+.1f})",
            "intra_sector_divergence": round(float(max(scores) - min(scores)), 2),
        })
    broad_summary.sort(key=lambda x: x["avg_macro_score"], reverse=True)

    # Evaluate individual stocks if provided (or synthesize from universe key_stocks)
    beneficiaries = []
    headwinds = []
    if stocks_rows:
        enriched = []
        for s in stocks_rows:
            sym = str(s.get("symbol") or s.get("key") or "").upper()
            name = str(s.get("name") or sym)
            sec = str(s.get("sector") or "")
            sub = infer_sub_industry(sym, name, sec)
            imp = sub_map[sub]
            tech_score = float(s.get("convictionScore") or s.get("score") or 55.0)
            combined_edge = round(imp["macro_score"] + (tech_score - 55.0) * 0.15, 2)
            row_out = {
                "symbol": sym,
                "name": name,
                "sector": sec or imp["broad_sector"],
                "sub_industry": sub,
                "price": float(s.get("price") or s.get("close") or 0.0),
                "grade": str(s.get("grade") or "-"),
                "setup": str(s.get("setupCode") or s.get("setup") or "WATCH"),
                "tech_score": round(tech_score, 1),
                "macro_score": imp["macro_score"],
                "macro_bonus": imp["macro_bonus"],
                "macro_verdict": imp["verdict"],
                "expected_move": imp["expected_move"],
                "driver_summary": imp["driver_summary"],
                "channels": imp["channels"],
                "combined_edge": combined_edge,
            }
            enriched.append(row_out)
        beneficiaries = sorted(
            [x for x in enriched if x["macro_score"] >= 0.8],
            key=lambda x: (x["macro_score"], x["tech_score"]),
            reverse=True,
        )[:20]
        headwinds = sorted(
            [x for x in enriched if x["macro_score"] <= -0.8],
            key=lambda x: (x["macro_score"], -x["tech_score"]),
        )[:20]
    else:
        for r in sub_table:
            if r["macro_score"] >= 0.8:
                for sym in r["key_stocks"][:3]:
                    beneficiaries.append({
                        "symbol": sym,
                        "name": sym,
                        "sector": r["broad_sector"],
                        "sub_industry": r["sub_industry"],
                        "macro_score": r["macro_score"],
                        "macro_bonus": r["macro_bonus"],
                        "macro_verdict": r["verdict"],
                        "expected_move": r["expected_move"],
                        "driver_summary": r["driver_summary"],
                        "channels": r["channels"],
                    })
            elif r["macro_score"] <= -0.8:
                for sym in r["key_stocks"][:3]:
                    headwinds.append({
                        "symbol": sym,
                        "name": sym,
                        "sector": r["broad_sector"],
                        "sub_industry": r["sub_industry"],
                        "macro_score": r["macro_score"],
                        "macro_bonus": r["macro_bonus"],
                        "macro_verdict": r["verdict"],
                        "expected_move": r["expected_move"],
                        "driver_summary": r["driver_summary"],
                        "channels": r["channels"],
                    })
        beneficiaries = beneficiaries[:20]
        headwinds = sorted(headwinds, key=lambda x: x["macro_score"])[:20]

    return {
        "status": "ok",
        "refresh_in_progress":bool(live_state.get("refresh_in_progress")),
        "refresh_completed_utc":live_state.get("refresh_completed_utc"),
        "scenario_mode": "HYPOTHETICAL_NOT_LIVE" if scenario_only else "QUALIFIED_DELAYED_DAILY_PLUS_OFFICIAL_REFERENCE",
        "market_data_verified": bool(live_state.get('is_live_synced')) and not scenario_only,
        "stock_specific_market_signals_available": bool(stocks_rows),
        "scenario": norm_macro["scenario"],
        "scenario_name": norm_macro["scenario_name"],
        "scenario_description": norm_macro["scenario_description"],
        "inputs": norm_macro["inputs"],
        "factor_quality": live_state.get("factor_quality", {}),
        "source_sync_status":live_state.get("source_sync_status", "HYPOTHETICAL_NOT_LIVE" if scenario_only else "INCOMPLETE_FACTORS"),
        "cross_factor_asof_span_days":live_state.get("cross_factor_asof_span_days"),
        "metal_impact":metal_overlay,
        "shocks": norm_macro["shocks"],
        "compound_regimes": norm_macro["compound_regimes"],
        "sub_industries": sub_table,
        "broad_sectors": broad_summary,
        "top_beneficiaries": beneficiaries,
        "top_headwinds": headwinds,
        "presets": {
            k: {"name": v["name"], "description": v["description"], "overrides": v["overrides"]}
            for k, v in MACRO_SCENARIO_PRESETS.items()
        },
    }
