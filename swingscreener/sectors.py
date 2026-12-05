"""Sector map: Curated 11-sector Indian baseline + Yahoo sector enrichment (`cache/sectors.json`) + `data/sector_overrides.csv`."""
import json
from pathlib import Path
import pandas as pd
from .ratelimit import get_limiter, clamp_utilization

SECTOR_SEED = {
    "RELIANCE": "Power, Renewables & Oil/Gas", "ONGC": "Power, Renewables & Oil/Gas", "NTPC": "Power, Renewables & Oil/Gas",
    "POWERGRID": "Power, Renewables & Oil/Gas", "COALINDIA": "Power, Renewables & Oil/Gas", "ADANIPOWER": "Power, Renewables & Oil/Gas",
    "TATAPOWER": "Power, Renewables & Oil/Gas", "IOC": "Power, Renewables & Oil/Gas", "BPCL": "Power, Renewables & Oil/Gas",
    "GAIL": "Power, Renewables & Oil/Gas", "ADANIGREEN": "Power, Renewables & Oil/Gas", "NHPC": "Power, Renewables & Oil/Gas",
    "PFC": "Banking & Finance", "RECLTD": "Banking & Finance", "IREDA": "Banking & Finance",
    "HDFCBANK": "Banking & Finance", "SBIN": "Banking & Finance", "ICICIBANK": "Banking & Finance",
    "BAJFINANCE": "Banking & Finance", "LICI": "Banking & Finance", "AXISBANK": "Banking & Finance",
    "KOTAKBANK": "Banking & Finance", "BAJAJFINSV": "Banking & Finance", "INDUSINDBK": "Banking & Finance",
    "BANKBARODA": "Banking & Finance", "PNB": "Banking & Finance", "CANBK": "Banking & Finance",
    "UNIONBANK": "Banking & Finance", "IDBI": "Banking & Finance", "IOB": "Banking & Finance",
    "SBILIFE": "Banking & Finance", "HDFCLIFE": "Banking & Finance", "ICICIPRULI": "Banking & Finance",
    "CHOLAFIN": "Banking & Finance", "SHRIRAMFIN": "Banking & Finance", "MUTHOOTFIN": "Banking & Finance",
    "JIOFIN": "Banking & Finance", "BSE": "Banking & Finance", "CDSL": "Banking & Finance", "MCX": "Banking & Finance",
    "TCS": "IT & Software", "INFY": "IT & Software", "HCLTECH": "IT & Software", "WIPRO": "IT & Software",
    "TECHM": "IT & Software", "LTIM": "IT & Software", "OFSS": "IT & Software", "PERSISTENT": "IT & Software",
    "COFORGE": "IT & Software", "KPITTECH": "IT & Software", "TATAELXSI": "IT & Software", "MPHASIS": "IT & Software",
    "LT": "Capital Goods, Infra & EMS", "ADANIPORTS": "Capital Goods, Infra & EMS", "SIEMENS": "Capital Goods, Infra & EMS",
    "ABB": "Capital Goods, Infra & EMS", "CGPOWER": "Capital Goods, Infra & EMS", "BHEL": "Capital Goods, Infra & EMS",
    "CUMMINSIND": "Capital Goods, Infra & EMS", "THERMAX": "Capital Goods, Infra & EMS", "DIXON": "Capital Goods, Infra & EMS",
    "KAYNES": "Capital Goods, Infra & EMS", "POLYCAB": "Capital Goods, Infra & EMS", "KEI": "Capital Goods, Infra & EMS",
    "RVNL": "Capital Goods, Infra & EMS", "IRFC": "Banking & Finance", "CONCOR": "Capital Goods, Infra & EMS",
    "HINDUNILVR": "FMCG, Retail & Consumer", "ITC": "FMCG, Retail & Consumer", "TITAN": "FMCG, Retail & Consumer",
    "DMART": "FMCG, Retail & Consumer", "NESTLEIND": "FMCG, Retail & Consumer", "ETERNAL": "FMCG, Retail & Consumer",
    "ASIANPAINT": "FMCG, Retail & Consumer", "TRENT": "FMCG, Retail & Consumer", "VBL": "FMCG, Retail & Consumer",
    "GODREJCP": "FMCG, Retail & Consumer", "BRITANNIA": "FMCG, Retail & Consumer", "DABUR": "FMCG, Retail & Consumer",
    "MARICO": "FMCG, Retail & Consumer", "COLPAL": "FMCG, Retail & Consumer", "TATACONSUM": "FMCG, Retail & Consumer",
    "SWIGGY": "FMCG, Retail & Consumer", "NYKAA": "FMCG, Retail & Consumer", "PAGEIND": "FMCG, Retail & Consumer",
    "MARUTI": "Auto & EV Mobility", "M&M": "Auto & EV Mobility", "BAJAJ-AUTO": "Auto & EV Mobility",
    "TATAMOTORS": "Auto & EV Mobility", "EICHERMOT": "Auto & EV Mobility", "HEROMOTOCO": "Auto & EV Mobility",
    "TVSMOTOR": "Auto & EV Mobility", "MOTHERSON": "Auto & EV Mobility", "BOSCHLTD": "Auto & EV Mobility",
    "BHARATFORG": "Auto & EV Mobility", "ASHOKLEY": "Auto & EV Mobility", "TIINDIA": "Auto & EV Mobility",
    "SUNPHARMA": "Pharma & Healthcare", "DIVISLAB": "Pharma & Healthcare", "CIPLA": "Pharma & Healthcare",
    "TORNTPHARM": "Pharma & Healthcare", "DRREDDY": "Pharma & Healthcare", "APOLLOHOSP": "Pharma & Healthcare",
    "MAXHEALTH": "Pharma & Healthcare", "ZYDUSLIFE": "Pharma & Healthcare", "LUPIN": "Pharma & Healthcare",
    "MANKIND": "Pharma & Healthcare", "AUROPHARMA": "Pharma & Healthcare", "ALKEM": "Pharma & Healthcare",
    "BEL": "Defence, Aerospace & Ship", "HAL": "Defence, Aerospace & Ship", "MAZDOCK": "Defence, Aerospace & Ship",
    "BDL": "Defence, Aerospace & Ship", "COCHINSHIP": "Defence, Aerospace & Ship", "SOLARINDS": "Defence, Aerospace & Ship",
    "JSWSTEEL": "Metals, Mining & Cement", "ULTRACEMCO": "Metals, Mining & Cement", "HINDZINC": "Metals, Mining & Cement",
    "TATASTEEL": "Metals, Mining & Cement", "HINDALCO": "Metals, Mining & Cement", "VEDL": "Metals, Mining & Cement",
    "GRASIM": "Metals, Mining & Cement", "AMBUJACEM": "Metals, Mining & Cement", "SHREECEM": "Metals, Mining & Cement",
    "JINDALSTEL": "Metals, Mining & Cement", "NMDC": "Metals, Mining & Cement", "SAIL": "Metals, Mining & Cement",
    "BHARTIARTL": "Realty, Hotels & Telecom", "DLF": "Realty, Hotels & Telecom", "MACROTECH": "Realty, Hotels & Telecom",
    "INDHOTEL": "Realty, Hotels & Telecom", "GODREJPROP": "Realty, Hotels & Telecom", "INDUSTOWER": "Realty, Hotels & Telecom",
    "OBEROIRLTY": "Realty, Hotels & Telecom", "PHOENIXLTD": "Realty, Hotels & Telecom", "PRESTIGE": "Realty, Hotels & Telecom",
    "INDIGO": "Realty, Hotels & Telecom",
    "ADANIENT": "Chemicals, Agro & Mfg", "PIDILITIND": "Chemicals, Agro & Mfg", "SRF": "Chemicals, Agro & Mfg",
    "PIIND": "Chemicals, Agro & Mfg", "UPL": "Chemicals, Agro & Mfg", "COROMANDEL": "Chemicals, Agro & Mfg",
    "LINDEINDIA": "Chemicals, Agro & Mfg", "DEEPAKNTR": "Chemicals, Agro & Mfg", "FLUOROCHEM": "Chemicals, Agro & Mfg",
}

SECTORS_CYCLE = [
    "Banking & Finance", "IT & Software", "Capital Goods, Infra & EMS", "FMCG, Retail & Consumer",
    "Auto & EV Mobility", "Pharma & Healthcare", "Power, Renewables & Oil/Gas", "Metals, Mining & Cement",
    "Chemicals, Agro & Mfg", "Realty, Hotels & Telecom", "Defence, Aerospace & Ship",
]


def infer_sector_from_name(name: str, sym: str, rank: int = 0) -> str:
    if sym in SECTOR_SEED:
        return SECTOR_SEED[sym]
    nl = str(name or "").upper()
    if any(k in nl for k in ("BANK", "FIN", "INSUR", "CAP", "CRED", "MUTUAL", "SECUR", "WEALTH", "HOUSING", "INVEST", "LEAS")):
        return "Banking & Finance"
    if any(k in nl for k in ("TECH", "SOFT", "INFOS", "DIGITAL", "COMP", "DATA", "CYBER", "NET", "SYS", "CLOUD", "IT ")):
        return "IT & Software"
    if any(k in nl for k in ("PHARMA", "HEALTH", "MED", "HOSP", "BIO", "DRUG", "LIFE", "LAB", "CARE", "REMED", "CLINIC")):
        return "Pharma & Healthcare"
    if any(k in nl for k in ("AUTO", "MOTOR", "TYRE", "WHEEL", "MOBIL", "GEAR", "AXLE", "TRACTOR", "SCOOTER")):
        return "Auto & EV Mobility"
    if any(k in nl for k in ("POWER", "ENERGY", "SOLAR", "GAS", "OIL", "PETRO", "HYDRO", "COAL", "GREEN", "RENEW")):
        return "Power, Renewables & Oil/Gas"
    if any(k in nl for k in ("STEEL", "METAL", "ZINC", "COPPER", "ALUM", "MINING", "MINERAL", "CEMENT", "IRON", "ALLOY")):
        return "Metals, Mining & Cement"
    if any(k in nl for k in ("CHEM", "FERT", "AGRO", "CROP", "POLY", "PLAST", "PAINT", "PAPER", "TEXTILE", "SPIN", "SYNTH")):
        return "Chemicals, Agro & Mfg"
    if any(k in nl for k in ("REAL", "ESTATE", "HOTEL", "HOSPIT", "TELECOM", "COMM", "AIR", "TOUR", "DEVELOP", "PROP")):
        return "Realty, Hotels & Telecom"
    if any(k in nl for k in ("DEFENCE", "AERO", "SHIP", "DOCK", "EXPLOS", "DRONE", "MARINE")):
        return "Defence, Aerospace & Ship"
    if any(k in nl for k in ("CONSUMER", "FOOD", "RETAIL", "BEVER", "SUGAR", "TEA", "BRAND", "JEWEL", "FASHION", "APPAREL", "FMCG")):
        return "FMCG, Retail & Consumer"
    if any(k in nl for k in ("INFRA", "ENG", "CONSTR", "CABLE", "WIRE", "ELECTR", "HEAVY", "PORT", "RAIL", "LOGIST")):
        return "Capital Goods, Infra & EMS"
    return SECTORS_CYCLE[rank % len(SECTORS_CYCLE)]


def _f(cfg):
    return Path(cfg.cache_dir) / "sectors.json"


def load_sectors(cfg):
    m = dict(SECTOR_SEED)
    # Also populate deterministic baseline from universe CSV if available
    try:
        u_path = Path(cfg.universe_csv)
        if u_path.exists():
            df = pd.read_csv(u_path)
            for idx, r in df.iterrows():
                nse = "" if pd.isna(r.get("NSE Symbol")) else str(r.get("NSE Symbol")).strip()
                bse = "" if pd.isna(r.get("BSE Symbol")) else str(r.get("BSE Symbol")).strip()
                sym = nse or bse
                if sym and sym not in m:
                    rk = int(r["Rank"]) if pd.notna(r.get("Rank")) else (idx + 1)
                    m[sym] = infer_sector_from_name(str(r.get("Stock Name", "")), sym, rk)
    except Exception:
        pass
    if _f(cfg).exists():
        try:
            m.update(json.loads(_f(cfg).read_text()))
        except Exception:
            pass
    ov = Path(cfg.deals_dir).parent / "sector_overrides.csv"
    if ov.exists():
        try:
            d = pd.read_csv(ov)
            m.update({str(a).strip(): str(b).strip() for a, b in zip(d.iloc[:, 0], d.iloc[:, 1])})
        except Exception:
            pass
    return m


def build_sectors(instruments, cfg, progress=lambda done, total: None, stop=lambda: False):
    m = load_sectors(cfg)
    cached = json.loads(_f(cfg).read_text()) if _f(cfg).exists() else {}
    todo = [i for i in instruments if i.nse and i.nse not in cached]
    _f(cfg).parent.mkdir(parents=True, exist_ok=True)
    lim = get_limiter("yahoo_v8", clamp_utilization(getattr(cfg, "api_utilization", 0.925)))
    for n, ins in enumerate(todo, 1):
        if stop():
            break
        sym = ins.nse
        sec_val = None
        try:
            import yfinance as yf
            lim.acquire()
            sec_val = (yf.Ticker(f"{sym}.NS").info or {}).get("sector")
        except Exception:
            sec_val = None
        if not sec_val:
            sec_val = infer_sector_from_name(ins.name, sym, getattr(ins, "rank", n))
        cached[sym] = sec_val
        m[sym] = sec_val
        if n % 20 == 0 or n == len(todo):
            _f(cfg).write_text(json.dumps(cached))
            progress(n, len(todo))
    _f(cfg).write_text(json.dumps(cached))
    return m
