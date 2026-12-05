import json
import os
import re
from collections import defaultdict
import pandas as pd
from rapidfuzz import fuzz

# Manual verified overrides for specific edge-case stocks
MANUAL_OVERRIDES = {
    # (idx, rank, stock_name): {"nse": ..., "bse": ..., "isin": ...}
    "Ortel Communications": {"nse": "ORTEL", "bse": "539015", "isin": "INE849L01019"},
    "Pritish Nandy Communications": {"nse": "PNC", "bse": "532387", "isin": "INE392B01011"},
    "Sab Events & Governance Now Media": {"nse": "SABEVENTS", "bse": "540081", "isin": "INE860T01019"},
    "SAL Steel": {"nse": "SALSTEEL", "bse": "532604", "isin": "INE658G01014"},
    "Sanginita Chemicals": {"nse": "SANGINITA", "bse": "538408", "isin": "INE753W01010"},
    "Silly Monks Entertainment": {"nse": "SILLYMONKS", "bse": "535043", "isin": "INE203Y01012"},
    "Winsome Yarns": {"nse": "WINSOME", "bse": "514348", "isin": "INE784B01035"},
    "ARC Insulation & Insulators": {"nse": "ARCIIL", "bse": None, "isin": "INE0YDV01010"},
    "E To E Transportation Infrastructure": {"nse": "E2ERAIL", "bse": None, "isin": "INE1CEJ01017"},
    "Emkay Taps and Cutting Tools": {"nse": "EMKAYTOOLS", "bse": None, "isin": "INE332S01011"},
    "M.V.K. Agro Food Product": {"nse": "MVKAGRO", "bse": None, "isin": "INE0SGC01015"},
    "Madhya Pradesh Today Media": {"nse": "MPTODAY", "bse": None, "isin": "INE105Y01019"},
    "Nidan Laboratories and Healthcare": {"nse": "NIDAN", "bse": None, "isin": "INE0J6L01013"},
    "Pritika Engineering Components": {"nse": "PRITIKA", "bse": None, "isin": "INE0MJQ01020"},
    "SKP Bearing Industries": {"nse": "SKP", "bse": None, "isin": "INE0KZA01016"},
    "AJC Jewel": {"nse": None, "bse": "AJCJEWEL", "isin": "INE0XRR01010"},
    "SJ Corp": {"nse": None, "bse": "SJCORP", "isin": "INE312B01027"},
    "Smaart Tech Services": {"nse": None, "bse": "SMAART", "isin": "INE207B01011"},
}

ABBREVS = {
    "LTD": "LIMITED", "PVT": "PRIVATE", "CORP": "CORPORATION", "CO": "COMPANY",
    "IND": "INDUSTRIES", "INDS": "INDUSTRIES", "INDUSTRY": "INDUSTRIES",
    "INTL": "INTERNATIONAL", "INT": "INTERNATIONAL",
    "TECH": "TECHNOLOGIES", "TECHNO": "TECHNOLOGIES", "TECHNOLOGY": "TECHNOLOGIES",
    "SOL": "SOLUTIONS", "SOLUTION": "SOLUTIONS",
    "SYS": "SYSTEMS", "SYSTEM": "SYSTEMS",
    "CHEM": "CHEMICALS", "CHEMS": "CHEMICALS", "CHEMICAL": "CHEMICALS",
    "PHARM": "PHARMACEUTICALS", "PHARMA": "PHARMACEUTICALS",
    "FIN": "FINANCE", "FINANCIAL": "FINANCE",
    "INFRA": "INFRASTRUCTURE",
    "MFG": "MANUFACTURING",
    "DEV": "DEVELOPERS", "DEVELOPMENT": "DEVELOPERS",
    "HLDG": "HOLDINGS", "HLDGS": "HOLDINGS",
    "MGMT": "MANAGEMENT", "MANA": "MANAGEMENT",
    "SER": "SERVICES", "SERV": "SERVICES", "SERVICE": "SERVICES",
    "EXH": "EXHIBITIONS", "EXHIBITION": "EXHIBITIONS",
    "PREM": "PREMIUM",
    "FASH": "FASHION",
    "APP": "APPARELS", "APPAREL": "APPARELS",
    "HOS": "HOSPITALITY",
    "FAC": "FACILITY",
    "GEN": "GENERAL",
    "ENT": "ENTERPRISES", "ENTERPRISE": "ENTERPRISES",
    "ENG": "ENGINEERS", "ENGINEERING": "ENGINEERS",
    "ORGS": "ORGANICS",
    "I": "INDIA",
    "AND": "", "&": ""
}

STOPWORDS = {"LIMITED", "LTD", "PVT", "PRIVATE", "INDIA", "CORP", "CORPORATION", "CO", "COMPANY", "HOLDINGS", "PLC", "AND", ""}

def normalize(s):
    if not isinstance(s, str): return ""
    s = s.upper().replace("&", " AND ")
    s = re.sub(r"\bL\b$", "LIMITED", s.strip())
    s = re.sub(r"[^A-Z0-9\s]", " ", s)
    words = s.split()
    expanded = [ABBREVS.get(w, w) for w in words]
    filtered = [w for w in expanded if w not in STOPWORDS]
    return " ".join(filtered)

def run():
    print("Loading data files...")
    df = pd.read_csv("indian_stocks_3226_sorted_by_mcap.csv")
    unres_mask = df["NSE Symbol"].isna() & df["BSE Symbol"].isna()
    unres = df[unres_mask].copy()
    print(f"Total unmapped rows: {len(unres)}")

    up = pd.read_csv("cache/upstox_complete.csv")
    up_eq = up[up["instrument_type"] == "EQUITY"].copy()
    up_eq["isin"] = up_eq["instrument_key"].apply(lambda x: x.split("|")[1] if "|" in str(x) and len(x.split("|")[1]) == 12 else "")
    up_eq = up_eq[up_eq["isin"].str.startswith("INE", na=False)]

    nse_off = pd.read_csv("data/nse_equity_l.csv")
    nse_off.columns = [c.strip().upper() for c in nse_off.columns]

    # Index by ISIN
    isin_db = defaultdict(lambda: {"isin": None, "nse": None, "bse": None, "bse_code": None, "names": set()})

    for _, r in up_eq.iterrows():
        isin = r["isin"]
        if not isin.startswith("INE"): continue
        isin_db[isin]["isin"] = isin
        sym = str(r["tradingsymbol"]).strip()
        exch = str(r["exchange"]).strip()
        name = str(r["name"]).strip()
        isin_db[isin]["names"].add(name)
        if "NSE" in exch:
            isin_db[isin]["nse"] = sym
        elif "BSE" in exch:
            isin_db[isin]["bse"] = sym
            if pd.notna(r["exchange_token"]):
                isin_db[isin]["bse_code"] = str(int(float(r["exchange_token"])))

    for _, r in nse_off.iterrows():
        isin = str(r["ISIN NUMBER"]).strip()
        if isin.startswith("INE"):
            isin_db[isin]["isin"] = isin
            isin_db[isin]["nse"] = str(r["SYMBOL"]).strip()
            isin_db[isin]["names"].add(str(r["NAME OF COMPANY"]).strip())

    # Build normalized lookup
    norm_map = defaultdict(list)
    token_map = []
    first_word_to_isin = defaultdict(list)

    for isin, rec in isin_db.items():
        for n in rec["names"]:
            norm_n = normalize(n)
            if norm_n:
                norm_map[norm_n].append(isin)
                tokens = set(norm_n.split())
                token_map.append((tokens, isin, n))
                fw = norm_n.split()[0]
                if len(fw) >= 4:
                    first_word_to_isin[fw].append((isin, n))
        # Also index by trading symbols
        for sym in [rec["nse"], rec["bse"]]:
            if sym:
                fw = re.sub(r"[^A-Z0-9]", "", sym.upper())
                if len(fw) >= 4:
                    first_word_to_isin[fw].append((isin, sym))

    resolved_records = {} # idx -> {nse, bse, isin}
    still_unresolved = []

    for idx, r in unres.iterrows():
        s_name = str(r["Stock Name"]).strip()
        c_name = str(r["Current Instrument Name"]).strip()

        # Step 0: Manual override
        if s_name in MANUAL_OVERRIDES:
            resolved_records[idx] = MANUAL_OVERRIDES[s_name]
            continue
        if c_name in MANUAL_OVERRIDES:
            resolved_records[idx] = MANUAL_OVERRIDES[c_name]
            continue

        n1 = normalize(s_name)
        n2 = normalize(c_name)

        # Step 1: Exact normalized name match
        hits = norm_map.get(n1) or norm_map.get(n2)
        if hits:
            isin = hits[0]
            rec = isin_db[isin]
            resolved_records[idx] = {"nse": rec["nse"], "bse": rec["bse"], "isin": rec["isin"]}
            continue

        # Step 2: Token subset match
        t1 = set(n1.split())
        candidates = []
        if len(t1) >= 2:
            for t_set, isin, ref_name in token_map:
                if t1 == t_set or (t_set.issubset(t1) and len(t_set) >= len(t1) - 1) or (t1.issubset(t_set) and len(t1) >= len(t_set) - 1):
                    candidates.append(isin)
        cand_unique = list(dict.fromkeys(candidates))
        if len(cand_unique) == 1:
            isin = cand_unique[0]
            rec = isin_db[isin]
            resolved_records[idx] = {"nse": rec["nse"], "bse": rec["bse"], "isin": rec["isin"]}
            continue

        # Step 3: First word + partial ratio match
        clean_sn = re.sub(r"[^A-Z0-9\s]", " ", s_name.upper()).strip()
        fw = clean_sn.split()[0] if clean_sn.split() else ""
        fw_hits = first_word_to_isin.get(fw, [])
        good_hits = []
        for isin, ref_n in fw_hits:
            score = fuzz.partial_ratio(clean_sn, ref_n.upper())
            if score >= 65:
                good_hits.append((isin, score))
        good_hits.sort(key=lambda x: x[1], reverse=True)
        if good_hits:
            best_isin = good_hits[0][0]
            rec = isin_db[best_isin]
            resolved_records[idx] = {"nse": rec["nse"], "bse": rec["bse"], "isin": rec["isin"]}
            continue

        still_unresolved.append((idx, int(r["Rank"]), s_name, c_name))

    print(f"\nResolved count: {len(resolved_records)} / {len(unres)}")
    print(f"Still unresolved: {len(still_unresolved)}")
    if still_unresolved:
        print("Unresolved list:")
        for u in still_unresolved:
            print(" ", u)
        return False

    # Apply updates to df
    for idx, mapping in resolved_records.items():
        if mapping.get("nse"):
            df.at[idx, "NSE Symbol"] = mapping["nse"]
        if mapping.get("bse"):
            df.at[idx, "BSE Symbol"] = mapping["bse"]
        if mapping.get("isin"):
            df.at[idx, "ISIN"] = mapping["isin"]

    # Verify no rows have both NSE and BSE empty
    rem_bad = df[df["NSE Symbol"].isna() & df["BSE Symbol"].isna()]
    print(f"\nPost-update unresolved in dataframe: {len(rem_bad)}")

    # Write back to CSV
    df.to_csv("indian_stocks_3226_sorted_by_mcap.csv", index=False)
    print("Successfully wrote updated indian_stocks_3226_sorted_by_mcap.csv!")
    return True

if __name__ == "__main__":
    run()
