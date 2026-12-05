from dataclasses import dataclass
from typing import Optional
import pandas as pd


@dataclass(frozen=True)
class Instrument:
    key: str
    name: str
    nse: Optional[str]
    bse: Optional[str]
    isin: Optional[str]
    category: str
    mcap_cr: Optional[float]
    rank: int = 0


def _s(v):
    return None if pd.isna(v) or str(v).strip() == "" else str(v).strip()


NSE_EQUITY_L = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"


def refresh_universe(path="data/nse_equity_l.csv"):
    """Download NSE's official equity list (symbol, ISIN). load_universe() uses it to fill NSE symbols that the
    master CSV leaves blank when the ISIN is known."""
    import requests
    from pathlib import Path as P
    from .ratelimit import get_limiter
    get_limiter("nse_archives").acquire()
    r = requests.get(NSE_EQUITY_L, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    P(path).parent.mkdir(parents=True, exist_ok=True)
    P(path).write_bytes(r.content)
    return path


def _isin_map(path):
    from pathlib import Path as P
    if not path or not P(path).exists():
        return {}
    d = pd.read_csv(path, skipinitialspace=True)
    d.columns = [c.strip().upper() for c in d.columns]
    ic = next((c for c in d.columns if "ISIN" in c), None)
    if not ic or "SYMBOL" not in d:
        return {}
    return {str(i).strip(): str(s).strip() for i, s in zip(d[ic], d["SYMBOL"]) if pd.notna(i) and pd.notna(s)}


def load_universe(path: str, equity_l: str = "data/nse_equity_l.csv"):
    """Returns (instruments, unresolved_df, coverage_dict). Rows with no NSE/BSE
    symbol cannot be fetched from any price source and are reported, not guessed."""
    df = pd.read_csv(path)
    mc = pd.to_numeric(df["Market Cap (Rs. Cr.)"], errors="coerce")  # "< 150" tiers -> NaN
    rk = pd.to_numeric(df.get("Rank", pd.Series(range(1, len(df) + 1))), errors="coerce").fillna(0).astype(int)
    inst, bad, filled = [], [], 0
    imap = _isin_map(equity_l)
    for i, r in df.iterrows():
        nse, bse = _s(r["NSE Symbol"]), _s(r["BSE Symbol"])
        if not nse and _s(r["ISIN"]) in imap:
            nse, filled = imap[_s(r["ISIN"])], filled + 1
        key = nse or bse
        if not key:
            bad.append(i)
            continue
        inst.append(Instrument(
            key=key,
            name=str(r["Stock Name"]).strip(),
            nse=nse,
            bse=bse,
            isin=_s(r["ISIN"]),
            category=str(r["SEBI / Market Cap Category"]).strip(),
            mcap_cr=None if pd.isna(mc[i]) else float(mc[i]),
            rank=int(rk[i]) if int(rk[i]) > 0 else (i + 1),
        ))
    unresolved = df.loc[bad]
    cov = {
        "rows": len(df),
        "tradable": len(inst),  # legacy field: reference ticker mapping, NOT certified tradability
        "tradable_field_meaning": "LEGACY_REFERENCE_SYMBOL_MAPPED_NOT_EXCHANGE_OR_FEED_CERTIFIED",
        "reference_mapped": len(inst),
        "exchange_verified_now": None,
        "scan_ready_now": None,
        "paper_ready_now": None,
        "nse_listed": sum(1 for x in inst if x.nse),
        "bse_only": sum(1 for x in inst if not x.nse),
        "unresolved": len(bad),
        "filled_from_nse_list": filled,
        "unresolved_by_category": unresolved["SEBI / Market Cap Category"].value_counts().to_dict(),
    }
    return inst, unresolved, cov
